"""DLsite がるまに (girls-drama) voice actor name directory.

Collects every 声優 credit on DLsite's girls-drama floor, then links each credited
name (often a pen name used on R18 works, e.g. 冬ノ熊肉) to its romaji spelling and,
where it is an alias, to the voice actor's mainstream name (熊谷健太郎 / Kumagai Kentarou).
The result is a lookup table for fixing irregular name matches in imports.

    python tools/dlsite_va_scrape.py list       # every audio work id on the floor
    python tools/dlsite_va_scrape.py fetch      # cast of each work (resumable, cached)
    python tools/dlsite_va_scrape.py resolve    # romaji + mainstream names, writes the database
    python tools/dlsite_va_scrape.py all        # the three in order
    python tools/dlsite_va_scrape.py unresolved # names still missing romaji, most-credited first

Sources, in order of trust:
  1. data/catalogs/dlsite_va/overrides.json — hand-checked answers (web searches), always win
  2. VNDB staff API — aliases grouped under one person, with romaji and gender
  3. rukoji's voice actor index (data/catalogs/va_names.json) — otome/BL CD actors and their aliases
  4. the app's own library (voice_actors table) — romaji already paired with a Japanese name

Only male voice actors are kept in the main list: VNDB gender "m", anyone in rukoji's
(male) index, or an override marked male. Names with no gender information are kept
too, flagged gender "unknown", since nearly all がるまに cast are men; known women are
written to a separate list.

Output: data/catalogs/dlsite_va/dlsite_va_names.json (+ .csv beside it).
"""
import csv
import json
import os
import re
import sqlite3
import sys
import time
from concurrent.futures import ThreadPoolExecutor

import requests

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "src"))
from importers.base import USER_AGENT  # noqa: E402

SITE = "https://www.dlsite.com/girls-drama"
OUT = os.path.join(ROOT, "data", "catalogs", "dlsite_va")
IDS = os.path.join(OUT, "work_ids.json")
WORKS = os.path.join(OUT, "works.json")
VNDB_CACHE = os.path.join(OUT, "vndb_cache.json")
OVERRIDES = os.path.join(OUT, "overrides.json")
DB_JSON = os.path.join(OUT, "dlsite_va_names.json")
DB_CSV = os.path.join(OUT, "dlsite_va_names.csv")
VNDB = "https://api.vndb.org/kana/staff"
SPLIT = re.compile(r"\s*[/／、,，]\s*")

http = requests.Session()
http.headers.update({"User-Agent": USER_AGENT})
http.cookies.update({"adultchecked": "1", "locale": "ja-jp"})


def load(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def save(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def key(name):
    """Comparison key for a Japanese name: no spaces, full-width normalised."""
    return re.sub(r"[\s　・･]", "", name or "")


def get(url, tries=4):
    for n in range(tries):
        try:
            r = http.get(url, timeout=30)
            if r.status_code == 200:
                return r
            if r.status_code in (404, 410):
                return None
        except requests.RequestException:
            pass
        time.sleep(2 * (n + 1))
    raise RuntimeError(f"gave up on {url}")


# ---------------------------------------------------------------- 1. work ids

def cmd_list():
    ids, page, count = [], 1, None
    while True:
        r = get(f"{SITE}/fsr/ajax/=/language/jp/work_type_category/audio/order/release_d/per_page/100/page/{page}/")
        d = r.json()
        count = (d.get("page_info") or {}).get("count") or 0
        batch = []
        for pid in re.findall(r'data-list_item_product_id="(\w+)"', d.get("search_result") or ""):
            if pid not in batch:
                batch.append(pid)
        new = [p for p in batch if p not in ids]
        ids += new
        print(f"page {page}: {len(ids)}/{count}")
        if not batch or not new or len(ids) >= count:
            break
        page += 1
        time.sleep(0.5)
    save(IDS, ids)
    print(f"{len(ids)} work ids -> {IDS}")


# ---------------------------------------------------------------- 2. cast per work

def fetch_one(pid):
    r = get(f"{SITE}/api/=/product.json?workno={pid}")
    if r is None:
        return pid, {"missing": True}
    try:
        d = (r.json() or [None])[0]
    except ValueError:
        d = None
    if not d:
        return pid, {"missing": True}
    cast = ((d.get("creaters") or {}).get("voice_by")) or []
    return pid, {
        "title": d.get("work_name"),
        "date": (d.get("regist_date") or "")[:10],
        "maker": d.get("maker_name"),
        "bl": bool(d.get("is_bl")), "tl": bool(d.get("is_tl")),
        "adult": d.get("age_category") == 3,
        "cast": [{"id": c.get("id"), "name": c.get("name")} for c in cast if c.get("name")],
    }


def cmd_fetch(workers=4):
    ids = load(IDS, [])
    if not ids:
        sys.exit("run `list` first")
    works = load(WORKS, {})
    todo = [p for p in ids if p not in works]
    print(f"{len(works)} cached, {len(todo)} to fetch")
    done = 0
    with ThreadPoolExecutor(workers) as pool:
        for pid, rec in pool.map(fetch_one, todo):
            works[pid] = rec
            done += 1
            if done % 100 == 0:
                save(WORKS, works)
                print(f"  {done}/{len(todo)}")
    save(WORKS, works)
    print(f"{len(works)} works -> {WORKS}")


# ---------------------------------------------------------------- 3. resolve names

def credits(works):
    """{name_key: {"name_jp", "dlsite_ids", "works": [...], "bl", "tl", ...}}"""
    names = {}
    for pid, w in works.items():
        for c in w.get("cast") or []:
            for part in SPLIT.split(c["name"].strip()):       # "A / B" in one credit
                if not part:
                    continue
                k = key(part)
                e = names.setdefault(k, {"name_jp": part.strip(), "dlsite_ids": set(), "works": [],
                                         "bl": 0, "tl": 0, "first": None, "last": None})
                if c.get("id"):
                    e["dlsite_ids"].add(c["id"])
                e["works"].append(pid)
                e["bl"] += w.get("bl", False)
                e["tl"] += w.get("tl", False)
                d = w.get("date") or None
                if d:
                    e["first"] = min(filter(None, [e["first"], d]))
                    e["last"] = max(filter(None, [e["last"], d]))
    return names


def vndb_lookup(names, cache):
    """Fill cache[name_key] = staff record or None, 20 names per request."""
    todo = [k for k in names if k not in cache]
    print(f"VNDB: {len(todo)} names to look up ({len(cache)} cached)")

    def query(chunk):
        body = {"filters": ["or"] + [["search", "=", names[k]["name_jp"]] for k in chunk],
                "fields": "id,gender,lang,aliases.aid,aliases.name,aliases.latin,aliases.ismain",
                "results": 100}
        for n in range(6):
            r = http.post(VNDB, json=body, timeout=30)
            if r.status_code == 429:
                time.sleep(30)
                continue
            r.raise_for_status()
            time.sleep(1.6)     # VNDB allows 200 requests / 5 min
            d = r.json()
            return d.get("results") or [], bool(d.get("more"))
        raise RuntimeError("VNDB kept rate-limiting")

    for i in range(0, len(todo), 20):
        chunk = todo[i:i + 20]
        results, more = query(chunk)
        found = {}

        def collect(rs):
            for staff in rs:
                for a in staff.get("aliases") or []:
                    found.setdefault(key(a["name"]), []).append(staff)
        collect(results)
        if more:        # too many fuzzy hits: ask again one by one for the names not matched yet
            for k in chunk:
                if k not in found:
                    collect(query([k])[0])
        for k in chunk:
            hits = found.get(k) or []
            uniq = {s["id"]: s for s in hits}
            cache[k] = list(uniq.values())[0] if len(uniq) == 1 else (
                {"ambiguous": sorted(uniq)} if uniq else None)
        save(VNDB_CACHE, cache)
        print(f"  {min(i + 20, len(todo))}/{len(todo)}")


def rukoji_index():
    d = load(os.path.join(ROOT, "data", "catalogs", "va_names.json"), {})
    out = {}
    for p in d.get("people") or []:
        main = {"name_jp": p["name_jp"], "romaji": p["name"]}
        out.setdefault(key(p["name_jp"]), (main, None))
        for a in p.get("aliases") or []:
            if a.get("name_jp"):
                out.setdefault(key(a["name_jp"]), (main, a.get("name") if a.get("name") != a.get("name_jp") else None))
    return out


def library_index():
    out = {}
    path = os.path.join(ROOT, "data", "collection.db")
    if not os.path.exists(path):
        return out
    con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        for name, jp in con.execute("SELECT name, name_jp FROM voice_actors WHERE name_jp IS NOT NULL"):
            if name and jp and name.isascii():
                out.setdefault(key(jp), name)
    finally:
        con.close()
    return out


def flip(latin):
    """VNDB / rukoji romaji is 'Family Given' already; keep it."""
    return re.sub(r"\s+", " ", latin or "").strip() or None


# ---------------------------------------------------------------- kana -> romaji

_K = dict(zip("あいうえおかきくけこさしすせそたちつてとなにぬねのはひふへほまみむめもやゆよらりるれろわをん"
              "がぎぐげござじずぜぞだぢづでどばびぶべぼぱぴぷぺぽぁぃぅぇぉゔ",
              "a i u e o ka ki ku ke ko sa shi su se so ta chi tsu te to na ni nu ne no ha hi fu he ho "
              "ma mi mu me mo ya yu yo ra ri ru re ro wa wo n ga gi gu ge go za ji zu ze zo da ji zu de do "
              "ba bi bu be bo pa pi pu pe po a i u e o vu".split()))
_YOON = {"ゃ": "a", "ゅ": "u", "ょ": "o"}


def kana_romaji(kana):
    """'くまがい けんたろう' -> 'Kumagai Kentarou' (VNDB style: long vowels written out)."""
    kana = "".join(chr(ord(c) - 0x60) if "ァ" <= c <= "ヶ" else c for c in (kana or "").strip())
    words = []
    for w in re.split(r"[\s　・]+", kana):
        out, i = "", 0
        while i < len(w):
            c, nxt = w[i], w[i + 1] if i + 1 < len(w) else ""
            if c == "っ":
                r = _K.get(nxt, "")
                out += ("t" if r.startswith("ch") else r[:1]) if r else ""
            elif nxt in _YOON and c in _K:
                base = _K[c]
                out += (base[:-1] if base in ("shi", "chi", "ji") else base[:-1] + "y") + _YOON[nxt]
                i += 1
            elif c == "ー":
                out += out[-1:] if out and out[-1] in "aiueo" else ""
            elif c == "ん":
                out += "n'" if nxt and _K.get(nxt, "x")[0] in "aiueoy" else "n"
            elif c in _K:
                out += _K[c]
            else:
                return None     # not pure kana
            i += 1
        if out:
            words.append(out[:1].upper() + out[1:])
    return " ".join(words) or None


# ---------------------------------------------------------------- urameigi (fan guesses)

UM_SITE = "https://urameigi-otome-drama-cd-18.com/"
UM_DIR = os.path.join(OUT, "urameigi")
UM_INDEX = os.path.join(OUT, "urameigi.json")
# "裏名義「冬ノ熊肉」の表名義…", "裏名義の天野晴の…", "裏名義声優の若松洋介の…", "裏名義「利一翔（りいち かける）」の…"
UM_TITLE = re.compile(r"裏名義(?:声優)?\s*の?\s*[「『]?\s*(.+?)\s*(?:[（(]([ぁ-ゖァ-ヶー\s　]+)[）)])?\s*[」』]?\s*の\s*表名義")
# on text kept one line per run: "表名義は、\n「安元洋貴（やすもと ひろき）」", "表名義は\n熊谷健太郎（…）\nと推測",
# "表名義は、\n「中島ヨシキ」", "表名義は、\n【ランズベリー・アーサー】"
_SP = "[ 　\xa0]*"
#   also "表源氏名は", "表の名義は", "旧芸名は", "「福里達典？（…）」", "小野友樹「（おの ゆうき）」",
#   "「福間 竣兵\n（ふくま しゅんぺい）」"
UM_OMOTE = re.compile(r"(?:表の?(?:名義|芸名|源氏名)|旧芸名)は[、,]?\n?(?:[^\n]{0,24}\n)??" + _SP + r"[「『【]?" + _SP +
                      r"([^「」『』【】（()。、？?！!\n]{2,16}?)" + _SP + r"[？?]*" + _SP + r"「?\n?" + _SP +
                      r"(?:[（(]([ぁ-ゖァ-ヶー\s　]+)[）)])?" + _SP + r"(?:[」』】]|\n)")
UM_BRACKETED = re.compile(r"^[「『【]" + _SP + r"([^「」『』【】（()\n]{2,16}?)" + _SP +
                          r"(?:[（(]([ぁ-ゖァ-ヶー\s　]+)[）)])?" + _SP + r"[」』】]")
UM_NOT_A_NAME = re.compile(r"教え|紹介|不明|謎|秘密|わから|○|▼|誰|します|ので|男子|女子|した$|する$|[なのかよねだ]$")


def cmd_urameigi(delay=4.0):
    """Crawl every person page on urameigi (slowly, cached), then parse them."""
    import hashlib
    from urllib.parse import unquote, urljoin
    from bs4 import BeautifulSoup
    os.makedirs(UM_DIR, exist_ok=True)

    def page(url):
        f = os.path.join(UM_DIR, hashlib.md5(url.encode()).hexdigest() + ".html")
        if os.path.exists(f):
            with open(f, encoding="utf-8") as fh:
                return fh.read()
        time.sleep(delay)
        r = get(url)
        text = r.content.decode("utf-8", "replace") if r is not None else ""
        with open(f, "w", encoding="utf-8") as fh:
            fh.write(text)
        return text

    def links(url, html_text):
        soup = BeautifulSoup(html_text, "html.parser")
        out = set()
        for a in soup.find_all("a", href=True):
            u = urljoin(url, a["href"]).split("#")[0]
            if u.startswith(UM_SITE) and "フォルダー" in unquote(u) and u.endswith(".html"):
                out.add(u)
        return out

    seen, queue = set(), [UM_SITE]
    while queue:            # home -> kana folders -> person pages (and any person page they link)
        url = queue.pop(0)
        if url in seen:
            continue
        seen.add(url)
        print(f"  {len(seen):3} {unquote(url)[len(UM_SITE):]}", flush=True)
        queue += sorted(links(url, page(url)) - seen)

    people, skipped = {}, []
    for url in sorted(seen):        # the kana index tables also list pen names that have no page
        if url.endswith("index.html"):
            for rec in parse_urameigi_index(page(url), unquote(url)):
                people.setdefault(key(rec["alias_jp"]), []).append(rec)
    for k in people:
        people[k] = people[k][:1]   # a person page, when there is one, replaces its index row
    for url in sorted(seen):
        if url.endswith("index.html") or url == UM_SITE:
            continue
        rec = parse_urameigi(page(url), unquote(url))
        if rec:
            pages = people.setdefault(key(rec["alias_jp"]), [])     # a pen name can have two pages
            pages[:] = [p for p in pages if not p.get("from_index")]
            if all(p["mainstream_jp"] != rec["mainstream_jp"] for p in pages):
                pages.append(rec)
        else:
            skipped.append(unquote(url))
    save(UM_INDEX, people)
    print(f"{len(people)} pen names with a guessed mainstream name -> {UM_INDEX}")
    if skipped:
        print(f"{len(skipped)} pages had no 表名義 line:\n  " + "\n  ".join(skipped))


def parse_urameigi_index(html_text, url):
    """A kana index page's table: 裏名義 row ("鷹鳶福朗（たかとびふくろう）", several split by <br>)
    then 表名義 row ("半澤敦史？" — a trailing ？ marks the site's own doubt)."""
    from bs4 import BeautifulSoup
    soup = BeautifulSoup(html_text, "html.parser")
    out = []
    for tr in soup.select("tr.ura-name"):
        nxt = tr.find_next_sibling("tr")
        if not (tr.td and nxt and nxt.td):
            continue
        main = clean_text(nxt.td.get_text())
        unsure = bool(re.search(r"[？?]", main))
        main = re.sub(r"[（(][^）)]*[）)]|[？?]", "", main).strip()      # "土岐隼一（ときしゅんいち）" -> the name
        if not main or UM_NOT_A_NAME.search(main) or not re.search(r"[一-龥ぁ-ゖァ-ヶ]", main):
            continue
        for br in tr.td.find_all("br"):
            br.replace_with("\n")
        for line in re.split(r"\n+", tr.td.get_text()):
            line = clean_text(line)
            m = re.match(r"^(.+?)\s*(?:[（(]([^）)]*)[）)])?$", line)
            if not m or not m.group(1):
                continue
            reading = m.group(2) if m.group(2) and re.fullmatch(r"[ぁ-ゖァ-ヶー\s　]+", m.group(2)) else None
            out.append({"alias_jp": m.group(1), "alias_reading": reading, "mainstream_jp": key(main),
                        "mainstream_reading": None, "mainstream_romaji": None, "url": url,
                        "from_index": True, "site_unsure": unsure or None, "page_inconsistent": None})
    return out


def clean_text(t):
    return re.sub(r"\s+", " ", (t or "").replace("\xa0", " ")).strip()


def parse_urameigi(html_text, url):
    from bs4 import BeautifulSoup
    soup = BeautifulSoup(html_text, "html.parser")
    for t in soup(["script", "style"]):
        t.decompose()
    title = soup.title.get_text() if soup.title else ""
    m = UM_TITLE.search(title)
    if not m:
        return None
    alias = m.group(1).strip()
    lines = re.sub(r"[ \t　\xa0]*\n\s*", "\n", soup.get_text("\n"))       # one line per text run
    text = lines.replace("\n", "")
    om = None
    for x in UM_OMOTE.finditer(lines):
        if key(x.group(1)) == key(alias):
            continue
        if not UM_NOT_A_NAME.search(x.group(1)):
            om = x
            break
        if re.search(r"誰|[？?]", x.group(0)):        # "表名義は誰か？" — a question; the answer comes later
            continue
        # "表名義は、\n超絶かっこよくて歌ウマな\n【ランズベリー・アーサー】": the name is a bracketed line below
        for line in lines[x.end():].split("\n")[:4]:
            b = UM_BRACKETED.match(line.strip())
            if b and not UM_NOT_A_NAME.search(b.group(1)):
                om = b
                break
        if om:
            break
    if not om:
        return None
    reading = m.group(2) and re.match(r"(.+)", m.group(2)) or \
        re.search(re.escape(alias) + r"\s*[（(]([ぁ-ゖァ-ヶー\s　]+)[）)]", text)
    main_jp = key(om.group(1))
    # pages are templated by hand: another person named in a heading is a copy slip worth flagging
    heads = " ".join(h.get_text() for h in soup.find_all(["h2", "h3"]))
    others = sorted({key(n) for n in re.findall(r"(?:声優)?([一-龥々]{1,3}[一-龥々ぁ-ゖ]{1,3})の(?:参加作品|表名義判定)", heads)
                     if main_jp not in key(n) and key(alias) not in key(n)})
    return {"alias_jp": alias, "alias_reading": reading.group(1).strip() if reading else None,
            "mainstream_jp": main_jp, "mainstream_reading": (om.group(2) or "").strip() or None,
            "mainstream_romaji": kana_romaji(om.group(2)) if om.group(2) else None,
            "url": url, "page_inconsistent": others or None}


def urameigi_index():
    return load(UM_INDEX, {})


# ---------------------------------------------------------------- fan-compiled pen name lists

LISTS_DIR = os.path.join(OUT, "lists")
LISTS_INDEX = os.path.join(OUT, "lists.json")
LIST_PAGES = {      # name -> (url, how to read it); douban blocks scripts, so its list is a saved text file
    "yume-otome": ("https://yume-otome.com/urameigi_voice-actor/", "table"),
    "machari-life": ("https://machari-life.com/seiyuuramei/", "table"),
    "douban": ("https://www.douban.com/note/687536056/", "text"),
}
UNSURE = re.compile(r"[？?]|待验证|待驗證|存疑")
# simplified / variant characters seen in these lists -> the Japanese form, for comparing names only
_FOLD = str.maketrans("聪树滨辉涉彥內宫黑银綠濑步啟髙﨑濱邊邉齋齊鐵將國廣澤瀨眞櫻龍黃",
                      "聡樹浜輝渉彦内宮黒銀緑瀬歩啓高崎浜辺辺斎斉鉄将国広沢瀬真桜竜黄")


def loose(name):
    """Comparison key that also folds character variants: 村上聪 = 村上聡, 髙坂篤志 = 高坂篤志."""
    return key(name).translate(_FOLD)


def _split_names(text):
    return [n.strip() for n in re.split(r"[、,，・/]", text or "") if n.strip()]


def cmd_lists():
    """Read the pen-name lists into {loose pen name: [{"list", "mainstream_jp", "url", "guess"}]}."""
    from bs4 import BeautifulSoup
    os.makedirs(LISTS_DIR, exist_ok=True)
    out, counts = {}, {}

    def add(lst, url, main, pens):
        main_guess = bool(UNSURE.search(main))
        main = re.sub(r"[（(][^）)]*[）)]|[？?]", "", main).strip()
        for pen in pens:
            guess = main_guess or bool(UNSURE.search(pen))
            pen = re.sub(r"[（(][^）)]*[）)]|[？?]", "", pen).strip()
            if not pen or not main or loose(pen) == loose(main):
                continue
            out.setdefault(loose(pen), []).append({"list": lst, "pen_jp": pen, "mainstream_jp": key(main),
                                                   "url": url, "guess": guess})
            counts[lst] = counts.get(lst, 0) + 1

    for lst, (url, kind) in LIST_PAGES.items():
        if kind == "table":
            f = os.path.join(LISTS_DIR, lst + ".html")
            try:
                r = get(url)
                html_text = r.text if r is not None else ""
                if html_text:
                    with open(f, "w", encoding="utf-8") as fh:
                        fh.write(html_text)
            except RuntimeError:
                html_text = ""
            if not html_text and os.path.exists(f):
                html_text = open(f, encoding="utf-8").read()
            soup = BeautifulSoup(html_text, "html.parser")
            for tr in soup.select("table tr"):
                cells = [c.get_text(" ", strip=True) for c in tr.find_all(["td", "th"])]
                if len(cells) >= 2 and "表名" not in cells[0]:
                    add(lst, url, cells[0], _split_names(cells[1]))
        else:
            f = os.path.join(LISTS_DIR, lst + ".txt")
            if not os.path.exists(f):
                print(f"  {lst}: no saved list at {f}")
                continue
            for line in open(f, encoding="utf-8"):
                line = line.strip()
                if not line or line.startswith("#"):
                    continue
                parts = re.split(r"\s*[＝=]\s*", line)
                if len(parts) >= 2:
                    add(lst, url, parts[0], [p for part in parts[1:] for p in _split_names(part)])
    save(LISTS_INDEX, out)
    print("lists: " + ", ".join(f"{k} {v} pairs" for k, v in counts.items()) + f" -> {LISTS_INDEX}")


def lists_index():
    return load(LISTS_INDEX, {})


# ---------------------------------------------------------------- Japanese Wikipedia

WIKI = "https://ja.wikipedia.org/w/api.php"
WIKI_CACHE = os.path.join(OUT, "wiki_cache.json")
WIKI_UA = {"User-Agent": "OtomeCDCollection/1.0 (personal catalogue tool; python-requests)"}
PERSON_CAT = re.compile(r"声優|俳優|男優|女優|タレント|歌手|ナレーター")


def _wiki(params):
    for n in range(5):
        try:
            r = requests.get(WIKI, params=dict(params, action="query", format="json", formatversion=2),
                             headers=WIKI_UA, timeout=30)
            if r.status_code == 200:
                return r.json().get("query") or {}
        except requests.RequestException:
            pass
        time.sleep(3 * (n + 1))
    raise RuntimeError("Wikipedia unreachable")


def wiki_lookup(titles, cache):
    """cache[key] = {"title", "reading", "gender", "person", "redirected"} or None. 20 titles a request."""
    todo = sorted({t for t in titles if key(t) not in cache})
    print(f"Wikipedia: {len(todo)} names to look up ({len(cache)} cached)")
    for i in range(0, len(todo), 20):
        chunk = todo[i:i + 20]
        q = _wiki({"titles": "|".join(chunk), "redirects": 1, "prop": "extracts|categories", "exintro": 1,
                   "explaintext": 1, "exlimit": 20, "cllimit": "max", "clshow": "!hidden"})
        back = {}       # final page title -> the title we asked for
        for m in q.get("normalized") or []:
            back[m["to"]] = m["from"]
        for m in q.get("redirects") or []:
            back[m["to"]] = back.get(m["from"], m["from"])
        for p in q.get("pages") or []:
            asked = back.get(p["title"], p["title"])
            if p.get("missing") or p.get("invalid"):
                cache[key(asked)] = None
                continue
            cats = " ".join(c["title"] for c in p.get("categories") or [])
            text = p.get("extract") or ""
            reading = re.match(r"^[^（(\n]{1,20}[（(]([ぁ-ゖァ-ヶー\s　]+)[、,，）)]", text)
            gender = ("male" if re.search(r"男性声優|男優|男性歌手|男性タレント", cats) else
                      "female" if re.search(r"女性声優|女優|女性歌手|女性タレント|AV女優", cats) else None)
            cache[key(asked)] = {"title": p["title"], "reading": reading.group(1).strip() if reading else None,
                                 "gender": gender, "person": bool(PERSON_CAT.search(cats)),
                                 "disambiguation": "曖昧さ回避" in cats,
                                 "redirected": key(p["title"]) != key(asked), "intro": text[:400]}
        for t in chunk:
            cache.setdefault(key(t), None)
        save(WIKI_CACHE, cache)
        time.sleep(1)


def wiki_mentions(pairs, cache):
    """For (pen name, mainstream name) pairs: does the mainstream actor's article mention the pen name?
    cache["mentions"][main_key] = [pen-name-like strings found]; checked by plain substring."""
    texts = cache.setdefault("_fulltext", {})
    todo = sorted({m for _, m in pairs if m not in texts and (cache.get(m) or {}).get("person")})
    print(f"Wikipedia: {len(todo)} articles to read for pen-name mentions")
    for m in todo:
        q = _wiki({"titles": cache[m]["title"], "prop": "extracts", "explaintext": 1})
        pages = q.get("pages") or []
        texts[m] = key((pages[0].get("extract") if pages else "") or "")
        save(WIKI_CACHE, cache)
        time.sleep(1)
    return {(a, m): (a in texts.get(m, "")) for a, m in pairs}


# ---------------------------------------------------------------- 3b. one name

SOURCE_KIND = {"override": "checked", "vndb": "stated", "rukoji": "stated", "web": "stated",
               "wikipedia": "stated", "list": "list", "urameigi": "guess", "web-guess": "guess", "list-guess": "guess"}


def _rk(romaji):
    """Spelling-proof romaji key: 'Okitsu Kazuyuki' = 'Okitsukazuyuki', 'Satou' = 'Sato'."""
    r = re.sub(r"[^a-z]", "", (romaji or "").lower())
    return r.replace("ou", "o").replace("oo", "o").replace("uu", "u").replace("ei", "e")


def confidence(claims):
    """claims: [{"source", "mainstream_jp", ...}] -> (chosen claim or None, confidence label).

    Kinds: checked (override) > stated (VNDB, rukoji, Wikipedia, a plain web statement) >
    list (fan-compiled pen name lists, which copy each other) > guess (urameigi, hedged entries)."""
    if not claims:
        return None, None
    by = {}
    for c in claims:
        g = loose(c["mainstream_jp"])
        # a one-character slip of the same name (大谷祐貴 / 大谷裕貴) joins the better-sourced spelling's group
        twin = next((m for m in by if len(m) == len(g) >= 3 and sum(x != y for x, y in zip(m, g)) == 1), None)
        if twin and SOURCE_KIND[c["source"]] != "stated":
            c["as_named"] = c.get("as_named") or c["mainstream_jp"]
            c["mainstream_jp"] = by[twin][0]["mainstream_jp"]
            g = twin
        by.setdefault(g, []).append(c)
    for cs in by.values():          # the group's spelling: a stated source's, if any
        best_name = next((c["mainstream_jp"] for c in cs if SOURCE_KIND[c["source"]] in ("checked", "stated")),
                         cs[0]["mainstream_jp"])
        for c in cs:
            if c["mainstream_jp"] != best_name:
                c["as_named"] = c.get("as_named") or c["mainstream_jp"]
                c["mainstream_jp"] = best_name

    def kinds(cs):
        return {SOURCE_KIND[c["source"]] for c in cs}

    def label(cs):
        k, n = kinds(cs), len({(c["source"], c.get("list")) for c in cs})
        if "stated" in k:
            return "confirmed" if n >= 2 else "single source"
        if "list" in k:
            return "fan lists agree" if n >= 2 else "fan list"
        return "fan guess (several)" if n >= 2 else "fan guess"

    checked = [c for c in claims if c["source"] == "override"]
    if checked:
        return checked[0], "checked (sources disagreed)" if len(by) > 1 else "checked"
    if len(by) == 1:
        cs = next(iter(by.values()))
        return cs[0], label(cs)
    rank = {"stated": 3, "list": 2, "guess": 1}
    groups = sorted(by.values(), key=lambda cs: (max(rank[SOURCE_KIND[c["source"]]] for c in cs), len(cs)), reverse=True)
    best, rest = groups[0], [c for cs in groups[1:] for c in cs]
    best_top = max(rank[SOURCE_KIND[c["source"]]] for c in best)
    rest_top = max(rank[SOURCE_KIND[c["source"]]] for c in rest)
    if best_top > rest_top and len(best) >= 2:      # every dissenter is weaker than a well-backed answer
        return best[0], label(best) + " (a weaker source disagrees)"
    return best[0], "conflict"


def resolve_one(k, e, vndb, rukoji, library, overrides, urameigi=None, wiki=None, canon=None, mentions=None,
                romaji_of=None, lists=None):
    """canon: {name_key: main name_key} from VNDB/rukoji alias groups, so claims naming the same
    person by two of their names agree. mentions: {(pen, main): bool} from Wikipedia article text.
    romaji_of: {main name_key: romaji} for mainstream names (VNDB, rukoji, Wikipedia readings)."""
    return _resolve(k, e, vndb, rukoji, library, overrides, urameigi, wiki or {}, canon or {}, mentions or {},
                    romaji_of or {}, lists or {})


def _resolve(k, e, vndb, rukoji, library, overrides, urameigi, wiki, canon, mentions, romaji_of, lists):
    rec = {"name_jp": e["name_jp"], "romaji": None, "is_alias": None,
           "mainstream_jp": None, "mainstream_romaji": None, "confidence": None, "gender": "unknown",
           "sources": [], "claims": [], "vndb_id": None, "dlsite_creator_ids": sorted(e["dlsite_ids"]),
           "work_count": len(e["works"]), "bl_works": e["bl"], "tl_works": e["tl"],
           "first_release": e["first"], "last_release": e["last"], "sample_works": e["works"][:5]}
    claims, own_name = rec["claims"], set()     # own_name: sources that list it as someone's main name

    v = vndb.get(k)
    if v and "ambiguous" not in v:
        al = v.get("aliases") or []
        main = next((a for a in al if a.get("ismain")), None)
        mine = [a for a in al if key(a["name"]) == k]      # one kanji spelling can carry two readings
        me = main if main in mine else (mine[0] if mine else None)
        if me:
            rec["romaji"] = flip(me.get("latin")) or (me["name"] if me["name"].isascii() else None)
            rec["vndb_id"] = v["id"]
            rec["sources"].append("vndb")
            if main and key(main["name"]) != k:
                claims.append({"source": "vndb", "mainstream_jp": key(main["name"]),
                               "mainstream_romaji": flip(main.get("latin")),
                               "url": f"https://vndb.org/{v['id']}"})
            else:
                own_name.add("vndb")
            rec["gender"] = {"m": "male", "f": "female"}.get(v.get("gender"), "unknown")
            others = [{"name_jp": key(a["name"]), "romaji": flip(a.get("latin"))}
                      for a in al if a is not me and not a.get("ismain")]
            if others:
                rec["other_names"] = others
    elif v and "ambiguous" in v:
        rec["vndb_ambiguous"] = v["ambiguous"]

    r = rukoji.get(k)
    if r:
        main, alias_romaji = r
        rec["sources"].append("rukoji")
        if rec["gender"] == "unknown":
            rec["gender"] = "male"
        if key(main["name_jp"]) != k:
            claims.append({"source": "rukoji", "mainstream_jp": key(main["name_jp"]),
                           "mainstream_romaji": main["romaji"], "url": "https://rukoji.com/va/"})
            rec["romaji"] = rec["romaji"] or alias_romaji
        else:
            own_name.add("rukoji")
            rec["romaji"] = rec["romaji"] or main["romaji"]

    pages = (urameigi or {}).get(k) or []
    for u in [pages] if isinstance(pages, dict) else pages:
        if "urameigi" not in rec["sources"]:
            rec["sources"].append("urameigi")
        c = {"source": "urameigi", "mainstream_jp": u["mainstream_jp"],
             "mainstream_romaji": u["mainstream_romaji"], "url": u["url"]}
        notes = []
        if u.get("page_inconsistent"):
            notes.append("page also names " + "、".join(u["page_inconsistent"]))
        known = romaji_of.get(u["mainstream_jp"])
        if known and u["mainstream_romaji"] and _rk(known) != _rk(u["mainstream_romaji"]):
            notes.append(f"page's reading ({u['mainstream_romaji']}) is not {u['mainstream_jp']}'s ({known})")
        if notes:
            c["note"] = "; ".join(notes)
        claims.append(c)
        if not rec["romaji"] and u.get("alias_reading"):
            rec["romaji"] = kana_romaji(u["alias_reading"])
            rec["romaji_from"] = "urameigi reading"

    w = wiki.get(k)
    if w and w["person"] and not w.get("disambiguation"):
        rec["sources"].append("wikipedia")
        if w["redirected"]:         # the pen name redirects to an actor's article
            claims.append({"source": "wikipedia", "mainstream_jp": key(w["title"]),
                           "mainstream_romaji": kana_romaji(((wiki.get(key(w["title"])) or w).get("reading"))),
                           "url": f"https://ja.wikipedia.org/wiki/{e['name_jp']}", "note": "redirect"})
        else:
            own_name.add("wikipedia")
            if not rec["romaji"] and w.get("reading"):
                rec["romaji"] = kana_romaji(w["reading"])
                rec["romaji_from"] = "wikipedia reading"
        if rec["gender"] == "unknown" and w.get("gender"):
            rec["gender"] = w["gender"]

    seen_lists = set()
    for c in (lists or {}).get(loose(k)) or []:    # fan-compiled lists
        tag = (c["list"], loose(c["mainstream_jp"]))
        if tag in seen_lists:
            continue
        seen_lists.add(tag)
        if "lists" not in rec["sources"]:
            rec["sources"].append("lists")
        claims.append({"source": "list-guess" if c.get("guess") else "list", "list": c["list"],
                       "mainstream_jp": c["mainstream_jp"], "mainstream_romaji": None, "url": c["url"]})

    if not rec["romaji"] and library.get(k):
        rec["romaji"] = library[k]
        rec["sources"].append("library")
    if not rec["romaji"] and kana_romaji(e["name_jp"]):     # a name written in kana reads as itself
        rec["romaji"] = kana_romaji(e["name_jp"])
        rec["romaji_from"] = "kana name"

    for c in list(claims):          # the mainstream actor's own article names this pen name
        m = c["mainstream_jp"]
        if mentions.get((k, m)) and not any(x["source"] == "wikipedia" and x["mainstream_jp"] == m for x in claims):
            claims.append({"source": "wikipedia", "mainstream_jp": m, "mainstream_romaji": None,
                           "url": f"https://ja.wikipedia.org/wiki/{(wiki.get(m) or {}).get('title', m)}",
                           "note": "pen name mentioned in the article"})

    o = overrides.get(k) or overrides.get(e["name_jp"])
    if o:
        rec["sources"].append("override")
        for f in ("romaji", "gender", "note"):
            if o.get(f) is not None:
                rec[f] = o[f]
        for wc in o.get("web") or []:       # web search finds: {"mainstream_jp", "mainstream_romaji", "url", "guess"}
            claims.append({"source": "web-guess" if wc.get("guess") else "web",
                           "mainstream_jp": key(wc["mainstream_jp"]), "mainstream_romaji": wc.get("mainstream_romaji"),
                           "url": wc.get("url"), "note": wc.get("note")})
        if o.get("mainstream_jp"):          # a hand-checked final answer
            claims.append({"source": "override", "mainstream_jp": key(o["mainstream_jp"]),
                           "mainstream_romaji": o.get("mainstream_romaji"), "url": o.get("source_url")})
        if o.get("is_alias") is False:
            claims.clear()
            own_name.add("override")

    for c in claims:                # name each person by their main name before comparing
        main = canon.get(c["mainstream_jp"]) or canon.get(loose(c["mainstream_jp"]))
        if main and main != c["mainstream_jp"] and main != k:
            c["as_named"], c["mainstream_jp"] = c["mainstream_jp"], main
    claims[:] = [c for c in claims if loose(c["mainstream_jp"]) != loose(k)]
    chosen, conf = confidence(claims)
    only = (o or {}).get("only_name") or []         # sources saying this credit is the person's only name
    if chosen and only and not conf.startswith(("confirmed", "checked")):
        conf = "disputed"
        rec["only_name_sources"] = only
    if chosen:
        rec["is_alias"] = True
        rec["mainstream_jp"] = chosen["mainstream_jp"]
        # prefer a database's romaji over one converted from a kana reading
        same = [c for c in claims if c["mainstream_jp"] == chosen["mainstream_jp"]]
        rec["mainstream_romaji"] = (
            next((c["mainstream_romaji"] for c in same if c["source"] in ("override", "vndb", "rukoji")
                  and c.get("mainstream_romaji") and "as_named" not in c), None)
            or romaji_of.get(chosen["mainstream_jp"]) or romaji_of.get(loose(chosen["mainstream_jp"]))
            or next((c["mainstream_romaji"] for c in same if c.get("mainstream_romaji") and "as_named" not in c), None))
        rec["confidence"] = conf
        if own_name:
            rec["note"] = f"listed as its own main name by {'/'.join(sorted(own_name))}"
    elif own_name:
        rec["is_alias"] = False
    return rec


def cmd_resolve():
    works = load(WORKS, {})
    if not works:
        sys.exit("run `fetch` first")
    names = credits(works)
    vndb = load(VNDB_CACHE, {})
    vndb_lookup(names, vndb)
    rukoji, library, overrides, um = rukoji_index(), library_index(), load(OVERRIDES, {}), urameigi_index()
    lists = lists_index()

    def main_of_vndb(v):
        if v and "ambiguous" not in v:
            return next((a for a in v.get("aliases") or [] if a.get("ismain")), None)

    # every mainstream name any source puts forward, so it can be looked up too
    pairs = set()
    for k in names:
        m = main_of_vndb(vndb.get(k))
        if m and key(m["name"]) != k:
            pairs.add((k, key(m["name"])))
        if k in rukoji and key(rukoji[k][0]["name_jp"]) != k:
            pairs.add((k, key(rukoji[k][0]["name_jp"])))
        for u in um.get(k) or []:
            pairs.add((k, u["mainstream_jp"]))
        for c in lists.get(loose(k)) or []:
            pairs.add((k, c["mainstream_jp"]))
        o = overrides.get(k) or {}
        for wc in o.get("web") or []:
            pairs.add((k, key(wc["mainstream_jp"])))
        if o.get("mainstream_jp"):
            pairs.add((k, key(o["mainstream_jp"])))
    mains = {m for _, m in pairs}
    vndb_lookup({m: {"name_jp": m} for m in mains if m not in names}, vndb)

    canon, romaji_of = {}, {}
    for v in vndb.values():
        m = main_of_vndb(v)
        if m:
            for a in v.get("aliases") or []:
                canon.setdefault(key(a["name"]), key(m["name"]))
            if m.get("latin"):
                romaji_of.setdefault(key(m["name"]), flip(m["latin"]))
    for kk in list(canon):              # variant spellings find the same person
        canon.setdefault(loose(kk), canon[kk])
    for k, (main, _) in rukoji.items():
        canon.setdefault(k, key(main["name_jp"]))
        romaji_of.setdefault(key(main["name_jp"]), main["romaji"])

    wiki = load(WIKI_CACHE, {})
    wiki_lookup(list(names) + sorted(mains), wiki)
    for m in mains:
        w = wiki.get(m)
        if w and w.get("person") and w.get("reading"):
            romaji_of.setdefault(m, kana_romaji(w["reading"]))
    for k in names:                 # a pen name that redirects to an actor's page is a claim too
        w = wiki.get(k)
        if w and w.get("person") and w.get("redirected"):
            pairs.add((k, key(w["title"])))
    mentions = wiki_mentions(pairs, wiki)
    wiki_pages = {k: v for k, v in wiki.items() if not k.startswith("_")}

    recs = [resolve_one(k, e, vndb, rukoji, library, overrides, um, wiki_pages, canon, mentions, romaji_of, lists)
            for k, e in names.items()]
    recs.sort(key=lambda r: -r["work_count"])
    male = [r for r in recs if r["gender"] != "female"]
    female = [r for r in recs if r["gender"] == "female"]
    # urameigi pen names never credited on the floor are still useful for matching other shops
    extra = [{"name_jp": u["alias_jp"], "romaji": kana_romaji(u.get("alias_reading")), "mainstream_jp": u["mainstream_jp"],
              "mainstream_romaji": u["mainstream_romaji"], "confidence": "fan guess", "url": u["url"]}
             for kk, us in um.items() if kk not in names for u in us]
    data = {
        "source": SITE + "/",
        "built": time.strftime("%Y-%m-%d"),
        "works_scanned": len(works),
        "note": ("romaji is 'Family Given'. mainstream_* is set when name_jp is a pen name; 'claims' lists every "
                 "source's answer. confidence: checked (hand-verified) > confirmed (2+ sources agree, at least one "
                 "a database or a plain statement) > single source > fan guess (voice-based guesses such as "
                 "urameigi's); conflict = sources name different people."),
        "voice_actors": male,
        "urameigi_not_on_dlsite": extra,
        "excluded_female": [{"name_jp": r["name_jp"], "romaji": r["romaji"], "work_count": r["work_count"]} for r in female],
    }
    save(DB_JSON, data)
    with open(DB_CSV, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["name_jp", "romaji", "is_alias", "mainstream_jp", "mainstream_romaji", "confidence", "gender",
                    "work_count", "first_release", "last_release", "sources", "claims", "vndb_id", "dlsite_creator_ids"])
        for r in male:
            w.writerow([r["name_jp"], r["romaji"] or "", {True: "yes", False: "no"}.get(r["is_alias"], ""),
                        r["mainstream_jp"] or "", r["mainstream_romaji"] or "", r["confidence"] or "", r["gender"],
                        r["work_count"], r["first_release"] or "", r["last_release"] or "", "+".join(r["sources"]),
                        "; ".join(f"{c['source']}={c['mainstream_jp']}" for c in r["claims"]),
                        r["vndb_id"] or "", " ".join(r["dlsite_creator_ids"])])
    print(f"{len(recs)} names credited on {len(works)} works")
    print(f"  kept {len(male)} (male {sum(r['gender'] == 'male' for r in male)}, unknown "
          f"{sum(r['gender'] == 'unknown' for r in male)}); excluded {len(female)} female")
    print(f"  romaji: {sum(1 for r in male if r['romaji'])}   linked to a mainstream name: "
          f"{sum(bool(r['is_alias']) for r in male)}")
    confs = {}
    for r in male:
        if r["confidence"]:
            confs[r["confidence"]] = confs.get(r["confidence"], 0) + 1
    print("  confidence: " + ", ".join(f"{c} {n}" for c, n in sorted(confs.items(), key=lambda x: -x[1])))
    print(f"  urameigi pen names not credited on the floor: {len(extra)}")
    print(f"  -> {DB_JSON}\n  -> {DB_CSV}")


def cmd_unresolved(limit=60):
    data = load(DB_JSON, {})
    rows = [r for r in data.get("voice_actors") or [] if not r["romaji"]]
    print(f"{len(rows)} names without romaji")
    for r in rows[:limit]:
        print(f"{r['work_count']:4}  {r['name_jp']}  {r.get('vndb_ambiguous') or ''}")


def cmd_compare():
    """Pen names where sources disagree, or where the only link is a fan guess."""
    data = load(DB_JSON, {})
    rows_all = data.get("voice_actors") or []
    labels = sorted({r["confidence"] for r in rows_all if r.get("confidence")},
                    key=lambda c: (not c.startswith("conflict"), "disagrees" not in c, c))
    for label in labels:
        if label == "confirmed":
            continue
        rows = [r for r in rows_all if r.get("confidence") == label]
        print(f"\n== {label}: {len(rows)}")
        for r in rows:
            print(f"{r['work_count']:4}  {r['name_jp']} ({r['romaji'] or '?'})  -> " +
                  " | ".join(f"{c['source']}: {c['mainstream_jp']}" + (f" [{c['note']}]" if c.get("note") else "")
                             for c in r["claims"]))


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "all"
    if cmd in ("list", "all"):
        cmd_list()
    if cmd in ("fetch", "all"):
        cmd_fetch()
    if cmd in ("urameigi", "all"):
        cmd_urameigi()
    if cmd in ("lists", "all"):
        cmd_lists()
    if cmd in ("resolve", "all"):
        cmd_resolve()
    if cmd == "unresolved":
        cmd_unresolved(int(sys.argv[2]) if len(sys.argv) > 2 else 60)
    if cmd == "compare":
        cmd_compare()
