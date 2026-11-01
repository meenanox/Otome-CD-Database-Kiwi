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
