"""Checks and clean-up for the Rejet scrape (rejet_unshared_catalog.json).

The scrape came from searching rejet.jp for each series name, so it can't be
trusted as-is:
  - one CD can turn up under several searches (with different owned/wanted marks)
  - a search can return CDs of another series (officialSeries tells the truth)
  - "Tokutens only" series got their regular releases, not bonus discs
  - music (singles, albums, OSTs) is mixed in with drama / situation CDs

Used by build_db.py. Every function is pure, so tests can call them directly.
HIBIKIFORUM (data/catalogs/hibiki.json) is the second opinion: dates are
compared, a matching wiki page adds its link, type and cast, and series the
scrape returned empty are filled from it. The official site's date always wins.
"""
import datetime
import re
import unicodedata

STATUS = {"Need collection": "wanted", "Owned — unshared": "owned"}     # anything else → unclear
UNCATEGORISED = "未分類"
MUSIC_RE = re.compile(r"シングル|single|album|アルバム|サウンドトラック|sound\s*collection|best\b|ベスト|"
                      r"主題歌|ED曲|OP曲|テーマソング|SONGシリーズ|おうたCD|キャラクターソング|"
                      r"Shining Stage|ツアー\s*ライブ|ver\.?[)）]|ver[)）]|通常版|豪華版|金盤|銀盤", re.I)
TOKUTEN_RE = re.compile(r"特典")
SITUATION_RE = re.compile(r"CD\s*[「『]|シチュエーション|ドS|吸血CD|添い寝|囁き")
EARLIEST = "2005-01-01"         # REJET was founded in 2005


def norm(s):
    s = unicodedata.normalize("NFKC", s or "").lower().replace("’", "'")
    return re.sub(r"[\s​-‏・·☆★♪♥❤!！?？~〜～\-–—_.,、。:：;；'\"()（）\[\]【】「」『』/]+", "", s)


def jp_date(s):
    m = re.search(r"(\d{4})年(\d{1,2})月(\d{1,2})日", s or "")
    if not m:
        return None
    try:
        return datetime.date(int(m[1]), int(m[2]), int(m[3])).isoformat()
    except ValueError:
        return None


def date_flags(d, today=None):
    if not d:
        return ["bad_date"]
    latest = ((today or datetime.date.today()) + datetime.timedelta(days=400)).isoformat()
    return [] if EARLIEST <= d <= latest else ["date_out_of_range"]


def kind_of(title):
    if TOKUTEN_RE.search(title or ""):
        return "tokuten"
    return "music" if MUSIC_RE.search(title or "") else "cd"


def cd_type_of(title, kind):
    if kind == "music":
        return "Music"
    if kind == "tokuten":
        return "Bonus CD"
    if re.search(r"ドラマCD|ドラマＣＤ", title or ""):
        return "Drama CD"
    return "Situation CD" if SITUATION_RE.search(title or "") else "Drama CD"


# --- voice actors from a title ---------------------------------------------------
CV_MARK = re.compile(r"(?:CV|ＣＶ|cv|ｃｖ)\s*[.:：．]?\s*|声\s*[：:]\s*")
CJK_NAME = re.compile(r"^[぀-ヿ㐀-鿿々ー]{1,5}$")
NOT_NAME = re.compile(r"版|盤|編|限定|特典|vol|第", re.I)


def parse_cv(text):
    """'… CV.梶 裕貴' → ['梶裕貴'];  'CV.KENN＆CV.鈴木裕斗' → ['KENN', '鈴木裕斗'];
    'cv.平川大輔 近藤 隆 下野 紘' → ['平川大輔', '近藤隆', '下野紘']."""
    text = unicodedata.normalize("NFKC", text or "")
    parts = CV_MARK.split(text)[1:]
    names = []
    for part in parts:
        part = re.split(r"[」』）)【】\[\]]", part)[0]
        for chunk in re.split(r"[＆&、,/／]", part):
            toks = chunk.split()
            if not toks:
                continue
            keep = [toks[0]]
            for t in toks[1:]:          # more names only while the words still look like names
                if not CJK_NAME.match(t) or NOT_NAME.search(t):
                    break
                keep.append(t)
            merged, joined = [], False
            for t in keep:              # '梶' '裕貴' → '梶裕貴' (family / given name split by a space)
                if merged and not joined and CJK_NAME.match(t) and CJK_NAME.match(merged[-1]) and \
                        len(merged[-1]) <= 3 and len(merged[-1]) + len(t) <= 5:
                    merged[-1] += t
                    joined = True
                else:
                    merged.append(t)
                    joined = False
            for n in merged:
                n = n.strip(" .・")
                if n and not NOT_NAME.search(n) and n not in names:
                    names.append(n)
    return names


# --- the scrape --------------------------------------------------------------------
def merge_listings(raw):
    """Raw series list → unique entries in first-seen order, each with every series
    search it turned up in. Returns [{"entry", "series", "status", "flags", "found_in"}]."""
    order, seen = [], {}
    for s in raw:
        for e in s.get("entries") or []:
            key = (e.get("title"), e.get("release"))
            if key not in seen:
                seen[key] = {"entry": e, "listings": []}
                order.append(key)
            seen[key]["listings"].append(s)
    out = []
    for key in order:
        e, listings = seen[key]["entry"], seen[key]["listings"]
        flags = []
        official = (e.get("officialSeries") or "").strip()
        if not official or official == UNCATEGORISED:
            flags.append("uncategorised_on_site")
            official = listings[0]["series"]
        on_series = [s for s in listings if norm(s["series"]) == norm(official)]
        statuses = {STATUS.get(s["status"], "unclear") for s in listings}
        if not on_series:
            flags.append("cross_listed")
        if len(statuses) > 1:
            flags.append("status_conflict")
        status = statuses.pop() if len(statuses) == 1 and on_series else "unclear"
        if any(s.get("category") == "Tokutens only" for s in listings):
            flags.append("from_tokuten_list")
        out.append({"entry": e, "series": official, "status": status, "flags": flags,
                    "found_in": [s["series"] for s in listings],
                    "category": (on_series or listings)[0].get("category")})
    return out


# --- HIBIKIFORUM cross-check -----------------------------------------------------------
def _vol(t):
    m = re.search(r"vol\.?\s*0*(\d+)", unicodedata.normalize("NFKC", t or ""), re.I)
    return int(m.group(1)) if m else None


def _hib_cast(r):
    return {unicodedata.normalize("NFKC", v.get("name_jp") or "").replace(" ", "")
            for v in r.get("voice_actors", [])} - {""}


def rejet_records(hibiki):
    return {k: r for k, r in (hibiki or {}).items() if (r.get("label") or "").lower() == "rejet"}


def title_core(t):
    """Title without the 'CV.○○' / '声：○○' tail — what HIBIKIFORUM usually calls the page."""
    return norm(CV_MARK.split(unicodedata.normalize("NFKC", t or ""))[0])


def _score(title, series, r):
    ht = (r.get("title_jp") or "") + " " + (r.get("title") or "")
    sc = 5 if len(title_core(title)) >= 6 and title_core(title) == title_core(r.get("title_jp")) else 0
    cv = set(parse_cv(title))
    if cv and cv & _hib_cast(r):
        sc += 2
    v = _vol(title)
    if v is not None and _vol(ht) == v:
        sc += 1
    key = norm(series)[:5]
    if key and key in norm(ht):
        sc += 2
    return sc


def match_hibiki(title, date, series, hib_rejet):
    """→ (record key or None, flags, note). Same date + enough shared details is a match;
    the same series/vol/voice actor on another date is reported as a date conflict."""
    same_day = [(_score(title, series, r), k) for k, r in hib_rejet.items() if r.get("release_date") == date]
    same_day.sort(reverse=True)
    if same_day:
        top = same_day[0][0]
        unique = len(same_day) == 1 or same_day[1][0] < top
        if top >= 4 or (top >= 3 and unique):
            k = same_day[0][1]
            r = hib_rejet[k]
            cv = set(parse_cv(title))
            if cv and _hib_cast(r) and not cv <= _hib_cast(r):
                return k, ["cast_mismatch"], f"HIBIKIFORUM lists a different cast ({', '.join(sorted(_hib_cast(r)))})"
            return k, [], None
    core = title_core(title)
    if len(core) >= 6:
        for k, r in hib_rejet.items():
            if r.get("release_date") and r["release_date"] != date and title_core(r.get("title_jp")) == core:
                return None, ["date_conflict"], f"HIBIKIFORUM gives release date {r['release_date']}"
    v, cv, key = _vol(title), set(parse_cv(title)), norm(series)[:5]
    if v is not None and cv and key:
        for k, r in hib_rejet.items():
            ht = (r.get("title_jp") or "") + " " + (r.get("title") or "")
            if r.get("release_date") and r.get("release_date") != date and key in norm(ht) \
                    and _vol(ht) == v and cv & _hib_cast(r):
                return None, ["date_conflict"], f"HIBIKIFORUM gives release date {r['release_date']}"
    return None, [], None


def gap_fill(series_name, hib_rejet):
    """HIBIKIFORUM Rejet CDs whose Japanese title contains the whole series name."""
    key = norm(series_name)
    if len(key) < 4:
        return []
    hits = [(k, r) for k, r in hib_rejet.items() if key in norm(r.get("title_jp"))]
    return sorted(hits, key=lambda kr: (kr[1].get("release_date") or "", kr[1].get("title_jp") or ""))
