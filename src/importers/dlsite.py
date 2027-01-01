"""DLsite importer: every audio floor, read live.

Four floors share one code path:

    /girls/         DLsite Girls — doujin voice works (RJ…)
    /girls-drama/   がるまに — commercial drama / situation CDs (BJ…)
    /bl-drama/      がるまに BL — BL drama CDs and voice works (BJ…)
    /maniax/        DLsite Maniax — doujin voice / ASMR / situation works (RJ…),
                    including the /home/ all-ages view

DLsite has no public catalogue API, but its own pages call these:

    /<floor>/fsr/ajax/=/keyword/<q>/work_type_category/audio/per_page/30/
        search results as {"search_result": <html>, "page_info": {count}}
    /<floor>/fsr/ajax/=/title_id/<TITLE…>/…    every work in a series ("title")
    /<floor>/product/info/ajax?product_id=A,B  batch info: title_id/name/volume,
                                               age_category, options (BL, OTM…)
    /<floor>/work/=/product_id/<id>.html       the work page: outline table
                                               (販売日, シリーズ名, 声優, シナリオ,
                                               イラスト, ジャンル), description, cover

Only audio works (ボイス・ASMR, 音楽) are searched, so manga and games on the
same floor never show up.
"""
import json
import re
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import quote, urlparse

from bs4 import BeautifulSoup

from core import db, genre_tags
from .base import Source, SourceError
from .rukoji import clean

SITE = "https://www.dlsite.com"
PID_RE = re.compile(r"\b([RBV]J\d{6,8})\b", re.I)
GENRE_ID = re.compile(r"/genre/(\d+)")
TITLE_RE = re.compile(r"title_id/(TITLE\d+)", re.I)
HEADING_RE = re.compile(r"^\s*(?:[◆◇■□●○★☆▼▽◎♦♢]+|【.+】|〓|＜.+＞$|<.+>$|―+.+―+$|-{2,}|=+)")
# "Track1(08:14)", "トラック02：title", "tr.3 title" — anywhere in the description
TRACK_RE = re.compile(r"^\W*(?:tr(?:ack)?\.?|トラック|TRACK)\s*([0-9０-９]{1,2})\s*"
                      r"(?:[(（]\s*(\d{1,3}:\d{2}(?::\d{2})?)\s*[)）])?\s*[:：.．、)）\]」_\-－ 　]?\s*(.*)$", re.I)
# "1：title", "01. title" — only inside a track-list section
NUM_RE = re.compile(r"^\W*([0-9０-９]{1,2})\s*[:：.．、)）\]」_\-－ 　]\s*(.+)$")
DUR_RE = re.compile(r"[\s（(【\[]*(?:約)?(\d{1,3})\s*[:：分]\s*(\d{1,2})\s*秒?[)）】\]]*\s*$")
ZEN = str.maketrans("０１２３４５６７８９", "0123456789")
CV_RE = re.compile(r"([^\s　「」『』、,／/：:（）()]{1,20})\s*[（(]\s*(?:CV|cv|ＣＶ|声)\s*[.:：．・]?\s*([^）)]{1,20}?)\s*[）)]")
NOT_GENRES = {"このTLにキュン♡2026 受賞作品"}
# floor in a DLsite URL -> the source that owns its works
FLOOR_SOURCES = {"girls": "dlsite-girls", "girls-drama": "dlsite-garumani",
                 "bl-drama": "dlsite-bl", "maniax": "dlsite-maniax", "home": "dlsite-maniax"}
# product-info site_id -> the name shown when a work is opened from the wrong source
SITE_NAMES = {"home": "DLsite Maniax", "maniax": "DLsite Maniax", "girls": "DLsite Girls",
              "girlsdrama": "DLsite がるまに", "bldrama": "DLsite がるまに BL"}


def product_id(url_or_id):
    m = PID_RE.search(url_or_id or "")
    return m.group(1).upper() if m else None


def floor_of(url, pid=None):
    """The DLsite floor a work link names; a link with no floor falls back to the id prefix."""
    path = urlparse(url or "").path
    for floor in ("girls-drama", "bl-drama", "maniax", "home", "girls"):
        if f"/{floor}/" in path:
            return floor
    return "girls-drama" if (pid or "").startswith("BJ") else "girls"


def keyword(query):
    """fsr keyword path segment: DLsite refuses %20 (403) but takes '+' between words."""
    return "+".join(quote(w, safe="") for w in query.split())


def _date(text):
    m = re.search(r"(\d{4})年(\d{1,2})月(\d{1,2})日", text or "")
    return f"{m.group(1)}-{int(m.group(2)):02d}-{int(m.group(3)):02d}" if m else None


def _lines(el):
    for br in el.find_all("br"):
        br.replace_with("\n")
    return [clean(l) for l in el.get_text("\n").split("\n")]


def _sections(lines, head=""):
    """Split description lines into (heading, [lines]) blocks at ◆／■／【…】 style headings."""
    out, body, prev = [], [], ""
    for line in lines:
        if line and HEADING_RE.match(line) and len(line) <= 40 and not TRACK_RE.match(line) \
                and not TRACK_RE.match(prev):     # "Track1(08:14)" then "【title】" is a track, not a heading
            name = re.sub(r"^[◆◇■□●○★☆▼▽◎♦♢※〓\s]+|[【】＜＞<>―\-=]", "", line).strip()
            if name:
                out.append((head, body))
                head, body = name, []
            else:       # a bare divider ("-----", "◆◆◆") names nothing: the text after it still belongs to the heading before
                body.append(line)
        else:
            body.append(line)
        prev = line or prev
    out.append((head, body))
    return [(h, b) for h, b in out if h or any(b)]


def _text(lines):
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


def _dur(text):
    """'08:14' -> '8:14', '約146分' -> '146:00'; anything else -> None."""
    text = (text or "").translate(ZEN).replace("：", ":")
    m = re.search(r"(\d{1,3}(?::\d{2}){1,2})", text) or re.search(r"(\d{1,4})\s*分(?:\s*(\d{1,2})\s*秒)?", text)
    if not m:
        return None
    if ":" in m.group(1):
        parts = [int(x) for x in m.group(1).split(":")]
    else:
        parts = [int(m.group(1)), int(m.group(2) or 0)]
    return ":".join([str(parts[0])] + [f"{x:02d}" for x in parts[1:]])


def parse_tracks(lines, numbered=False):
    """Tracks from description lines. numbered=True also accepts bare "1：title" lines."""
    tracks, want_title = [], False
    for line in lines:
        m = TRACK_RE.match(line)
        if m:
            no, dur, title = m.group(1), m.group(2), m.group(3)
        elif numbered and (m := NUM_RE.match(line)) and not re.match(r"^\d+[.:]\d", line.strip()):
            no, dur, title = m.group(1), None, m.group(2)
        else:
            if want_title and line:
                tracks[-1]["title"] = line.strip("【】「」 ")
                want_title = False
            continue
        no = int(no.translate(ZEN))
        title = title.strip()
        d = DUR_RE.search(title) if not dur else None
        if d:
            dur, title = f"{d.group(1)}:{d.group(2)}", title[:d.start()].strip()
        if tracks and no <= tracks[-1]["no"]:
            break       # a second numbered list (bonus contents, notes) — keep the first
        tracks.append({"no": no, "title": title.strip("【】「」 "), "duration": _dur(dur)})
        want_title = not tracks[-1]["title"]
    return [t for t in tracks if t["title"]]


def description(soup):
    """A work page's description as ([(heading, lines)], all lines). Blocks split at
    DLsite's own headings (.work_parts, or section.c-productContent since the 2026 redesign), then at
    ◆／【】 headings written in the text."""
    parts = soup.select(".work_parts_container .work_parts") or soup.select("[itemprop=description]") \
        or soup.select("section.c-productContent")
    secs, raw = [], []
    for part in parts:
        h = part.select_one(".work_parts_heading, .headline")
        head = clean(h.get_text()) if h else ""
        if h:
            h.extract()
        for tl in part.select(".c-productContent__trackList"):
            tl.extract()        # read as tracks by parse_work, not as description text
        lines = _lines(part)
        raw += lines
        secs += _sections(lines, head)
    return secs, raw


def author_roles(soup):
    """{author name: role} from the page's embedded data (a flat list whose dicts hold indexes into it):
    "画" marks the artist of a がるまに work, "" its writer."""
    tag = soup.select_one("script#__NUXT_DATA__")
    try:
        data = json.loads(tag.string or "") if tag else []
    except ValueError:
        return {}
    at = lambda i: data[i] if isinstance(i, int) and not isinstance(i, bool) and 0 <= i < len(data) else None
    return {at(d.get("author_name")): at(d.get("author_role_omission_name")) or ""
            for d in data if isinstance(d, dict) and "author_role_omission_name" in d and isinstance(at(d.get("author_name")), str)}


def parse_work(html_text, url, info=None):
    """A work page (+ its /product/info/ajax entry) -> record."""
    soup = BeautifulSoup(html_text, "html.parser")
    pid = product_id(url)
    floor = floor_of(url, pid)
    rec = {"source": FLOOR_SOURCES[floor], "source_id": pid,
           "source_url": f"{SITE}/{floor}/work/=/product_id/{pid}.html", "catalog_no": pid,
           "voice_actors": [], "tags": [], "tracks": [], "bonuses": [], "links": []}

    name = soup.select_one("#work_name")
    rec["title"] = clean(name.get_text()) if name else clean((soup.title.get_text() if soup.title else pid).split("|")[0])
    rec["title_jp"] = rec["title"]

    rows = {}
    for tr in soup.select("#work_maker tr, #work_outline tr"):
        if tr.th and tr.td:
            rows[clean(tr.th.get_text())] = tr.td
    for item in soup.select(".c-productInfo__item"):       # the 2026 redesign: <dl> rows instead of tables
        k, v = item.select_one(".c-productInfo__key"), item.select_one(".c-productInfo__value")
        if k and v:
            rows.setdefault(clean(k.get_text()), v)
    maker = rows.get("サークル名") or rows.get("ブランド名")
    if maker:
        rec["label"] = clean((maker.select_one(".maker_name a, .c-productInfo__makerName") or maker).get_text())
    rec["release_date"] = _date(rows["販売日"].get_text()) if "販売日" in rows else None
    if "シリーズ名" in rows:
        rec["series"] = clean(rows["シリーズ名"].get_text())
    for field, key in (("scenario", "シナリオ"), ("illustrator", "イラスト")):
        if key in rows:
            names = [clean(a.get_text()) for a in rows[key].find_all("a")] or [clean(rows[key].get_text())]
            if key == "シナリオ" and "(画)" in rows[key].get_text():
                # がるまに books layout: "author / artist(画)" in one row
                names = names[:1]
                rec.setdefault("illustrator", clean(rows[key].find_all("a")[-1].get_text())
                               if len(rows[key].find_all("a")) > 1 else None)
            elif key == "シナリオ" and len(names) > 1:
                # the redesigned page lists author and artist alike; only its embedded data says who draws
                roles = author_roles(soup)
                artists = [n for n in names if roles.get(n) == "画"]
                if artists:
                    names = [n for n in names if n not in artists]
                    rec.setdefault("illustrator", "、".join(artists))
            rec[field] = "、".join(n for n in names if n)
    if "音楽" in rows:
        rec["credits"] = [{"role": "音楽", "name": clean(a.get_text())} for a in rows["音楽"].find_all("a")
                          if clean(a.get_text())] or [{"role": "音楽", "name": clean(rows["音楽"].get_text())}]
    if "声優" in rows:
        for a in rows["声優"].find_all("a") or [rows["声優"]]:
            for n in re.split(r"\s*[/／、,]\s*", clean(a.get_text())):
                if n:
                    rec["voice_actors"].append({"name": n, "name_jp": n, "character": None})
    if "ジャンル" in rows:
        found = [(m.group(1) if (m := GENRE_ID.search(a.get("href") or "")) else None, clean(a.get_text()))
                 for a in rows["ジャンル"].find_all("a")]
        found = [(gid, g) for gid, g in found if g and g not in NOT_GENRES]
        rec["genres"] = [g for _, g in found]
        rec["genre_tags"] = [genre_tags.dlsite(gid, g) if gid else genre_tags.from_name(g) for gid, g in found]
    kind = clean(rows["作品形式"].get_text()) if "作品形式" in rows else ""
    rec["cd_type"] = "Music" if "音楽" in kind else "Situation CD"

    age = rows.get("年齢指定")
    adult = bool(age and age.select_one(".icon_ADL, .label_r18"))
    other = rows.get("その他")
    bl = bool(other and (other.select_one(".icon_BL") or other.select_one('a[href*="coupling_option/BL"]')))
    if info:
        adult = adult or info.get("age_category") == 3
        bl = bl or "BL" in (info.get("options") or "").split("#")
        if info.get("title_id"):
            rec["series"] = info.get("title_name") or rec.get("series")
            rec["series_id"] = info["title_id"]
            rec["series_order"] = info.get("title_volumn")
    rec["tags"] = ["Adult" if adult else "All-Ages"] + (["BL"] if bl else [])

    og = soup.select_one('meta[property="og:image"]')
    cover = soup.select_one(".product-slider-data div[data-src]")
    if cover:
        rec["cover_url"] = "https:" + cover["data-src"] if cover["data-src"].startswith("//") else cover["data-src"]
    elif og and og.get("content"):
        rec["cover_url"] = og["content"]

    new_tracks = [(it.select_one(".c-productContent__trackItemTitle"), it.select_one(".c-productContent__trackItemTime"))
                  for it in soup.select(".c-productContent__trackListItem")]
    secs, lines = description(soup)
    if secs:
        whole = "\n".join(lines)

        def section(pattern, avoid=None):
            hits = [b for h, b in secs if re.search(pattern, h, re.I)]
            if avoid:       # a heading naming both ("キャラクター&ストーリー紹介") is the fallback, not the first pick
                clear = [b for h, b in secs if re.search(pattern, h, re.I) and not re.search(avoid, h, re.I)]
                hits = clear or hits
            return next(iter(hits), None)
        story_re, chars_re = r"あらすじ|ストーリー|story|物語", r"キャラ|character|登場人物|プロフィール"
        story = section(story_re, avoid=chars_re)
        # the characters run on under sub-headings ("年齢:23歳", "性格", "本作のヒロイン") until a heading for something else
        stop_re = r"track|トラック|information|企画|制作|クレジット|スタッフ|公式|特典|introduction|ポイント|ストーリー|story|シナリオ|イラスト|https?:"
        chars = None
        for i, (h, b) in enumerate(secs):
            if re.search(chars_re, h, re.I):
                chars = list(b)
                for h2, b2 in secs[i + 1:]:
                    if re.search(stop_re, h2, re.I) or (story_re and re.search(story_re, h2, re.I)):
                        break
                    chars += ([h2] if h2 else []) + b2
                break
        if not story:       # no story heading: the first block of prose, past the promo, URL, track and character blocks
            promo = re.compile(r"体験版|フォロー|SNS|https?|URL|ご紹介|特典|ダウンロード|収録|フリートーク|公式|サークル|クレジット|制作|スタッフ|声優|キャスト|track|トラック|キャラ|character|information|introduction", re.I)
            prose = lambda b: len(_text(b)) >= 40 and not any(re.search(r"https?://|^\s*URL", l) for l in b)
            story = next((b for h, b in secs if not re.search(promo, h) and prose(b) and not re.search(chars_re, h, re.I)), None) \
                or next(b for _, b in secs)
        rec["synopsis"] = _text(story)[:3000]
        if chars:
            rec["characters"] = _text(chars)
        items = soup.select(".work_tracklist_item")
        if items:
            rec["tracks"] = [{"no": n, "title": clean(it.select_one(".title").get_text()),
                              "duration": _dur(clean(it.select_one(".time").get_text()) or None)
                              if it.select_one(".time") else None}
                             for n, it in enumerate(items, 1) if it.select_one(".title")]
        elif any(t for t, _ in new_tracks):
            rec["tracks"] = [{"no": n, "title": clean(t.get_text()), "duration": _dur(clean(d.get_text()) or None) if d else None}
                             for n, (t, d) in enumerate(new_tracks, 1) if t]
        else:
            listed = section(r"トラック|track|収録内容|収録|チャプター|内容")
            rec["tracks"] = (parse_tracks(listed, numbered=True) if listed else []) or parse_tracks(lines)
        cast = {m.group(2).replace(" ", "").replace("　", ""): m.group(1) for m in CV_RE.finditer(whole)}
        for va in rec["voice_actors"]:
            va["character"] = cast.get(va["name_jp"].replace(" ", "").replace("　", ""))
        for field, keys in (("scenario", "シナリオ|脚本"), ("illustrator", "イラスト|キャラクターデザイン")):
            if not rec.get(field):
                m = re.search(rf"^(?:{keys})\s*[：:]\s*(.+)$", whole, re.M)
                if m:
                    rec[field] = m.group(1).strip()
        dummy = re.search(r"ダミーヘッド|バイノーラル", whole)
        if dummy:
            rec["dummy_head"] = True

    rec["links"].append({"label": "DLsite", "url": rec["source_url"], "note": None})
    return {k: v for k, v in rec.items() if v not in (None, "", [])} | {
        "voice_actors": rec["voice_actors"], "tags": rec["tags"], "tracks": rec["tracks"],
        "bonuses": rec["bonuses"], "links": rec["links"]}


def parse_list(html_text):
    """Product ids from an fsr search_result fragment, in page order."""
    out = []
    for pid in re.findall(r'data-list_item_product_id="(\w+)"', html_text):
        if pid not in out:
            out.append(pid)
    return out


class DLsiteSource(Source):
    key = "dlsite-girls"
    name = "DLsite Girls"
    floor = "girls"
    site_ids = frozenset({"girls"})
    homepage = SITE + "/girls/"
    description = "DLsite's women's floor: doujin situation / ASMR voice works (RJ…), searched live."
    supports = ("series", "url", "search")
    delay = 0.15
    search_limit = 12

    def ajax(self, path):
        r = self.get(f"{SITE}/{self.floor}{path}", cookies={"adultchecked": "1", "locale": "ja-jp"})
        try:
            return r.json()
        except ValueError as e:
            raise SourceError(f"{self.name} sent something that isn't JSON for {path}") from e

    def owned(self, ids, infos):
        """The ids whose product info puts them on this source's floors (unknown site kept)."""
        return [i for i in ids if not (infos.get(i) or {}).get("site_id")
                or infos[i]["site_id"] in self.site_ids]

    def find(self, filters, pages=1):
        """Product ids for an fsr filter path like 'keyword/xyz', audio works only."""
        ids, count = [], 0
        for page in range(1, pages + 1):
            d = self.ajax(f"/fsr/ajax/=/language/jp/{filters}/work_type_category/audio/order/release_d/"
                          f"per_page/100/page/{page}/" if pages > 1 else
                          f"/fsr/ajax/=/language/jp/{filters}/work_type_category/audio/per_page/30/")
            count = (d.get("page_info") or {}).get("count") or 0
            batch = parse_list(d.get("search_result") or "")
            ids += [i for i in batch if i not in ids]
            if not batch or len(ids) >= count:
                break
        return ids, count

    def product_info(self, ids):
        out = {}
        for i in range(0, len(ids), 50):
            chunk = ids[i:i + 50]
            d = self.ajax(f"/product/info/ajax?product_id={','.join(chunk)}&cdn_cache_min=1")
            out.update(d if isinstance(d, dict) else {})
        return out

    def fetch_release(self, pid, info=None):
        self.sleep(self.delay)
        if info is None:
            info = self.product_info([pid]).get(pid)
        site = (info or {}).get("site_id")
        if site and site not in self.site_ids:
            raise SourceError(f"{pid} is on {SITE_NAMES.get(site, 'another DLsite floor')}, not {self.name}.")
        url = f"{SITE}/{self.floor}/work/=/product_id/{pid}.html"
        r = self.get(url, cookies={"adultchecked": "1", "locale": "ja-jp"})
        if 'id="work_name"' not in r.text:
            raise SourceError(f"{pid} isn't on {self.name} (it may have been removed).")
        rec = parse_work(r.text, url, info)
        if not rec.get("label") and not rec.get("release_date"):
            # every work page names its circle and sale date; filling a CD from one that doesn't would give it
            # a title and nothing else
            if "お住いの国・地域からは" in r.text:
                raise SourceError(f"{self.name} hides {pid} outside Japan (only its title is shown). "
                                  f"Try again over a Japanese connection.")
            raise SourceError(f"{self.name}'s page for {pid} couldn't be read (its layout may have changed).")
        rec["source"] = self.key
        self.add_english_genres(rec, url)
        return rec

    def add_english_genres(self, rec, url):
        """Genres DLsite's list doesn't know yet get their English name from the English page (same ids)."""
        missing = [t for t in rec.get("genre_tags") or [] if t["key"].startswith("dlsite:") and not t["name_en"]]
        if not missing:
            return
        try:
            r = self.get(url, cookies={"adultchecked": "1", "locale": "en-us"})
        except SourceError:
            return                      # English is optional; the Japanese tags are already saved
        soup = BeautifulSoup(r.text, "html.parser")
        en = {m.group(1): clean(a.get_text()) for a in soup.select("#work_outline .main_genre a, .c-productInfo__value a")
              if (m := GENRE_ID.search(a.get("href") or ""))}
        for t in missing:
            gid = t["key"].split(":", 1)[1]
            if en.get(gid):
                t["name_en"] = en[gid]
                genre_tags.learn(gid, t["name_jp"], en[gid])

    def fetch_many(self, ids, infos):
        """Work pages for ids, a few at a time (DLsite is a CDN; order is kept)."""
        with ThreadPoolExecutor(4) as pool:
            return list(pool.map(lambda i: self.fetch_release(i, infos.get(i)), ids))

    def _series_entries(self, infos):
        seen = {}
        for inf in infos.values():
            tid = inf.get("title_id")
            if tid and tid not in seen:
                name = inf.get("title_name") or tid
                # English and Japanese editions are separate series with the same name
                if not re.search(r"[぀-ヿ一-鿿]", inf.get("work_name") or "あ"):
                    name += " (English edition)"
                seen[tid] = {"id": tid, "name": name, "name_jp": None,
                             "count": inf.get("title_work_count"), "source": self.key,
                             "url": f"{SITE}/{self.floor}/fsr/=/title_id/{tid}/"}
        return list(seen.values())

    # --- public API ---------------------------------------------------------
    def check(self):
        _, count = self.find("keyword/" + keyword("ドラマ"))
        return f"Search is up ({count} audio works match 「ドラマ」)"

    def handles_url(self, url):
        p = urlparse(url)
        if "dlsite.com" not in (p.netloc or ""):
            return False
        if any(f"/{f}/" in p.path for f in ("girls", "girls-drama", "bl-drama", "maniax", "home")):
            return FLOOR_SOURCES[floor_of(url)] == self.key
        pid = product_id(url)       # a floor-less link: pick by id prefix
        if not pid:
            return False
        if self.key == "dlsite-girls":
            return pid.startswith("RJ")
        if self.key == "dlsite-garumani":
            return pid.startswith("BJ")
        return False

    def search(self, query, releases=True):
        pid = product_id(query)
        ids = [pid] if pid else self.find("keyword/" + keyword(query))[0]
        if not ids:
            return {"series": [], "releases": []}
        infos = self.product_info(ids)
        ids = self.owned(ids, infos)
        if not ids:
            return {"series": [], "releases": []}
        # DLsite also matches descriptions and tags; when some hits name the query in
        # their title or series, keep just those (a voice actor search matches none, so keeps all)
        q = db.norm(query)      # ～ = ~, dashes and spaces ignored
        named = [i for i in ids if q and q in db.norm((infos.get(i, {}).get("work_name") or "")
                                                     + (infos.get(i, {}).get("title_name") or ""))]
        if named:
            ids, infos = named, {i: infos[i] for i in named if i in infos}
        recs = self.fetch_many(ids[:self.search_limit], infos) if releases else []
        return {"series": self._series_entries(infos), "releases": recs}

    def series_releases(self, series_id):
        ids, _ = self.find(f"title_id/{series_id}", pages=10)
        if not ids:
            raise SourceError(f"{self.name} has no audio works in series {series_id}.")
        infos = self.product_info(ids)
        records = self.fetch_many(ids, infos)
        records.sort(key=lambda r: (r.get("series_order") is None, r.get("series_order") or 0,
                                    r.get("release_date") or "", r["title"]))
        info = (self._series_entries(infos) or [{"id": series_id, "name": series_id, "source": self.key}])[0]
        return dict(info, count=len(records)), records

    def fetch_url(self, url):
        m = TITLE_RE.search(url)
        if m:
            info, records = self.series_releases(m.group(1).upper())
            return {"kind": "series", "series": info, "releases": records}
        pid = product_id(url)
        if pid:
            return {"kind": "release", "series": None, "releases": [self.fetch_release(pid)]}
        raise SourceError(f"Paste a {self.name} work link (…/work/=/product_id/RJ….html) "
                          f"or a series link (…/fsr/=/title_id/TITLE…/).")


class DLsiteGarumaniSource(DLsiteSource):
    key = "dlsite-garumani"
    name = "DLsite がるまに"
    floor = "girls-drama"
    site_ids = frozenset({"girlsdrama"})
    homepage = SITE + "/girls-drama/"
    description = "DLsite がるまに: commercial drama CDs and situation CDs as downloads (BJ…), searched live."


class DLsiteManiaxSource(DLsiteSource):
    key = "dlsite-maniax"
    name = "DLsite Maniax"
    floor = "maniax"
    site_ids = frozenset({"maniax", "home"})
    homepage = SITE + "/maniax/"
    description = "DLsite's doujin floor: voice, ASMR and situation works (RJ…), searched live."


class DLsiteBlSource(DLsiteSource):
    key = "dlsite-bl"
    name = "DLsite がるまに BL"
    floor = "bl-drama"
    site_ids = frozenset({"bldrama"})
    homepage = SITE + "/bl-drama/"
    description = "DLsite がるまに BL: BL drama CDs and voice works (BJ…), searched live."
