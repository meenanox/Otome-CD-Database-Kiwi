"""Voice actor name directory, from rukoji.com's Voice Actors Index (https://rukoji.com/va/).

The index lists each voice actor as "Romaji (日本語)" with any other names they use
(often on R18 releases) underneath. It's downloaded once into
data/catalogs/va_names.json; after that every import is checked against it offline:

- an alias ("Hiiragi Santa") is linked to the person (Ono Yuuki), credited as the alias;
- a known person always gets their own Japanese name, even if a source paired the
  romaji with someone else's (Satou Takuya / 堀内賢雄);
- a Japanese-only name (otomex, pokedora…) gets the person's romaji name.
"""
import html
import json
import os
import re

INDEX_URL = "https://rukoji.com/va/"
NAME_JP = re.compile(r"^(.*?)\s*[(（]([^()（）]+)[)）]\s*$")       # "Abe Atsushi (阿部敦)"
_cache = {"mtime": None, "dir": None}


def path():
    from core import db
    return os.path.join(db.DATA_DIR, "catalogs", "va_names.json")


def _split(text):
    m = NAME_JP.match(html.unescape(text or "").strip())
    if not m:
        return None
    return {"name": re.sub(r"\s+", " ", m.group(1)).strip(), "name_jp": m.group(2).replace(" ", "").strip()}


def parse_index(page):
    """Index page HTML → [{"name", "name_jp", "slug", "aliases": [{"name", "name_jp"}]}]."""
    from bs4 import BeautifulSoup
    soup = BeautifulSoup(page, "html.parser")
    root = soup.select_one(".va-index") or soup
    people = []
    for a in root.select('p > a[href*="/tag/"]'):
        person = _split(a.get_text())
        if not person:
            continue
        person["slug"] = a["href"].rstrip("/").split("/")[-1]
        person["aliases"] = []
        box = a.find_parent("p").parent
        if box is not root and len(box.select('p > a[href*="/tag/"]')) == 1:     # this person's own block
            lines = [li.get_text() for li in box.select("li")]
            lines += [p.get_text() for p in box.find_all("p") if re.match(r"\s*(also known as|aliases?)\s*:", p.get_text(), re.I)]
            for line in lines:
                for part in re.sub(r"^\s*(also known as|aliases?)\s*:\s*", "", line, flags=re.I).split(";"):
                    alias, part = _split(part), html.unescape(part).strip()
                    if not alias and part:      # one name only: "KENN" or "金剛山寿一"
                        jp = re.search(r"[぀-ヿ㐀-鿿]", part)
                        alias = {"name": part, "name_jp": part.replace(" ", "") if jp else None}
                    if alias:
                        person["aliases"].append(alias)
        people.append(person)
    return people


def build(log=print):
    """Download the index and save it. Returns the number of voice actors."""
    import requests
    from importers.base import USER_AGENT
    r = requests.get(INDEX_URL, timeout=30, headers={"User-Agent": USER_AGENT})
    r.raise_for_status()
    people = parse_index(r.text)
    if not people:
        raise RuntimeError("The rukoji voice actor index had no names in it — the page may have changed.")
    os.makedirs(os.path.dirname(path()), exist_ok=True)
    with open(path(), "w", encoding="utf-8") as f:
        json.dump({"source": INDEX_URL, "people": people}, f, ensure_ascii=False, indent=1)
    log(f"{len(people)} voice actors, {sum(len(p['aliases']) for p in people)} other names")
    from core import db
    with db._lock:      # fix Japanese names already in the library
        db._repair_va_names(db.db())
        db.db().commit()
    return len(people)


class Directory:
    """The index has its own mistakes (Miki Shinichirou listed as 保志総一朗), so it is used
    cautiously: a Japanese name listed for two people is ignored, and a source's Japanese
    name is only replaced when it's missing, junk, or another listed person's."""

    def __init__(self, people):
        from core import db
        self.by_romaji, self.by_jp = {}, {}
        jp_count = {}
        for p in people:
            jp_count[p["name_jp"]] = jp_count.get(p["name_jp"], 0) + 1
        for p in people:
            jp = p["name_jp"] if jp_count[p["name_jp"]] == 1 else None
            main = {"name": p["name"], "name_jp": jp}
            self.by_romaji[db.romaji_key(p["name"])] = (main, None)
            if jp:
                self.by_jp[jp] = (main, None)
            for a in p.get("aliases") or []:
                if not db.JAPANESE.search(a["name"]):
                    self.by_romaji.setdefault(db.romaji_key(a["name"]), (main, a["name"]))
                if a.get("name_jp"):
                    self.by_jp.setdefault(a["name_jp"], (main, a["name"]))

    def _junk(self, jp):
        return not jp or re.search(r"[A-Za-z|:]", jp)

    def resolve(self, va):
        """{"name", "name_jp", …} → same dict with the person's own names and "credited_as" for an alias."""
        from core import db
        name = (va.get("name") or "").strip()
        name_jp = (va.get("name_jp") or "").replace(" ", "") or None
        hit = None
        if name and not db.JAPANESE.search(name):
            hit = self.by_romaji.get(db.romaji_key(name))
        elif name or name_jp:                       # Japanese-only credit
            hit = self.by_jp.get(name_jp or name.replace(" ", ""))
        if not hit:
            return va
        main, alias = hit
        owner = self.by_jp.get(name_jp)
        if alias or self._junk(name_jp) or (owner and owner[0] is not main):
            name_jp = main["name_jp"]               # the alias's or someone else's: use the person's own
        out = dict(va, name=main["name"], name_jp=name_jp)
        if alias or va.get("credited_as"):
            out["credited_as"] = alias or va.get("credited_as")
        return out


def directory():
    """The saved directory (reloaded when the file changes), or None if it hasn't been built."""
    try:
        mtime = os.path.getmtime(path())
    except OSError:
        return None
    if _cache["mtime"] != mtime:
        try:
            with open(path(), encoding="utf-8") as f:
                _cache["dir"] = Directory(json.load(f).get("people") or [])
        except (OSError, ValueError):
            _cache["dir"] = None
        _cache["mtime"] = mtime
    return _cache["dir"]


def resolve(va):
    d = directory()
    return d.resolve(va) if d else va


# ---------------------------------------------------------------- English names for the JP/EN switch
# Japanese-only credits (DLsite, otomex, pokedora…) get a romaji name to show in EN mode. Sources, best first:
# the DLsite がるまに directory (tools/dlsite_va_scrape.py: pen-name romaji and who is behind it, with a trust
# label), the rukoji index above, and VNDB staff records (looked up from Maintenance > CV names). Nothing here
# changes the library; it only labels what is shown.
TRUSTED = ("checked", "confirmed", "single source", "fan lists agree")    # pen-name links shown as fact
_json_cache = {}


def dlsite_dir():
    from core import db
    return os.path.join(db.DATA_DIR, "catalogs", "dlsite_va")


def _load(path):
    try:
        mtime = os.path.getmtime(path)
    except OSError:
        return {}
    hit = _json_cache.get(path)
    if not hit or hit[0] != mtime:
        try:
            with open(path, encoding="utf-8") as f:
                hit = (mtime, json.load(f))
        except (OSError, ValueError):
            hit = (mtime, {})
        _json_cache[path] = hit
    return hit[1]


def jp_key(name):
    """Japanese name as the directories store it: no spaces, no trailing ※ marks."""
    return re.sub(r"[\s　・･※*＊]", "", name or "")


def _dlsite():
    data = _load(os.path.join(dlsite_dir(), "dlsite_va_names.json"))
    if "_by" not in data:
        data["_by"] = {jp_key(r["name_jp"]): r for r in data.get("voice_actors") or []}
    return data["_by"]


def _vndb():
    return _load(os.path.join(dlsite_dir(), "vndb_cache.json"))


def _vndb_names(staff, k):
    """(romaji of this name, (main jp, main romaji) when the name is someone's other name) from a VNDB record."""
    if not isinstance(staff, dict) or not staff.get("aliases"):
        return None, None
    aliases = staff["aliases"]
    same = [a for a in aliases if jp_key(a.get("name")) == k]
    main = next((a for a in aliases if a.get("ismain")), None)
    mine = next((a for a in same if a.get("ismain")), same[0] if same else None)
    if not mine:
        return None, None
    pen = (jp_key(main["name"]), main.get("latin")) if main and main is not mine and jp_key(main["name"]) != k else None
    return mine.get("latin"), pen


def english(va):
    """{"name", "name_jp", "credited_as"} → {"name_en", "pen"}: the romaji to show in EN mode and, for a pen
    name, who it belongs to ({"jp", "en", "trust", "source"}). Empty dict when there is nothing to add."""
    from core import db
    name = (va.get("name") or "").strip()
    out = {}
    if name and not db.JAPANESE.search(name):
        out["name_en"] = name
    k = jp_key(name if db.JAPANESE.search(name) else va.get("name_jp"))
    if not k:
        return out
    rec = _dlsite().get(k)
    if rec:
        if rec.get("romaji"):
            out.setdefault("name_en", rec["romaji"])
        if rec.get("is_alias") and rec.get("mainstream_jp") and rec.get("confidence"):
            trust = rec["confidence"]
            out["pen"] = {"jp": rec["mainstream_jp"], "en": rec.get("mainstream_romaji"), "source": "DLsite directory",
                          "trust": trust, "sure": any(trust.startswith(t) for t in TRUSTED)}
    d = directory()
    hit = d.by_jp.get(k) if d else None
    if hit:
        main, alias = hit
        if alias and not db.JAPANESE.search(alias):
            out.setdefault("name_en", alias)
        elif not alias:
            out.setdefault("name_en", main["name"])
        if alias and "pen" not in out:
            out["pen"] = {"jp": main.get("name_jp"), "en": main["name"], "source": "rukoji", "trust": "stated", "sure": True}
    latin, pen = _vndb_names(_vndb().get(k), k)
    if latin:
        out.setdefault("name_en", latin)
    if pen and "pen" not in out:
        out["pen"] = {"jp": pen[0], "en": pen[1], "source": "VNDB", "trust": "stated", "sure": True}
    pen = out.get("pen")
    if pen and pen.get("en") and out.get("name_en") and db.same_person(pen["en"], out["name_en"]):
        del out["pen"]          # one person, two spellings (中澤まさとも / 中澤匡智): not a pen name
    if "name_en" not in out and re.fullmatch(r"[ぁ-ゖァ-ヺー]+", k):     # kana only: spell it out (くっきーたん)
        try:        # the phone app doesn't ship tools/
            from tools.dlsite_va_scrape import kana_romaji
        except ImportError:
            return out
        if kana_romaji(k):
            out["name_en"] = kana_romaji(k)
    return out


def missing_english(names, unasked=False):
    """The Japanese-only names (from the library) that no directory gives a romaji name yet;
    unasked=True: only those VNDB hasn't been asked about."""
    from core import db
    return sorted({jp_key(n) for n in names if n and db.JAPANESE.search(n) and jp_key(n)
                   and not english({"name": n}).get("name_en") and not (unasked and jp_key(n) in _vndb())})


def lookup_vndb(names, log=print):
    """Ask VNDB about these Japanese names (20 a request, at VNDB's pace); answers go into the shared cache."""
    from tools import dlsite_va_scrape as s
    cache = s.load(s.VNDB_CACHE, {})
    todo = {jp_key(n): {"name_jp": jp_key(n)} for n in names if jp_key(n) and jp_key(n) not in cache}
    if todo:
        s.vndb_lookup(todo, cache)
    _json_cache.pop(s.VNDB_CACHE, None)
    found = sum(1 for k in todo if english({"name": k}).get("name_en"))
    log(f"VNDB: {found} of {len(todo)} names found")
    return {"asked": len(todo), "found": found}
