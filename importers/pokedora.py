"""ポケットドラマCD / pokedora.com (download store, EC-CUBE).

pokedora.com has been in maintenance since Oct 2026, so the catalog builder
reads the Wayback Machine copy and switches to the live site automatically if
it comes back. Product pages: /products/detail.php?product_id=<n>

    h1.item_detail_info_title            title (often with 【出演声優：…】)
    .product_categories                  genre: BLCD / シチュエーションCD /
                                         配信限定シチュエーション / 女性向けドラマCD / …
    #set .item_records .record_title_char  tracks (each track is also its own
                                         product — those are skipped)
    .item_privilege_content              store bonuses (特典)
    h2 内容紹介 / ストーリー・キャラクター紹介   synopsis / characters
    h2 作品情報 .item_detail_extra       出演声優, シリーズ (tag_type=2), レーベル,
                                         関連ワード
    /get_image.php?product_id=<n>&thumb=large   cover

Track lengths, scenario / illustrator / other staff come from the 内容紹介 text
("Track01.ただいま～(03:04)", "Illustration : カズアキ"). Pages carry no release date.

Product list (archive): the Wayback index (CDX, read page by page and resumed —
it is often "Temporarily Offline"), plus links on archived home / genre /
ranking pages, plus every series page of a kept work. Raw product pages are
kept permanently in data/archive/pokedora/<id>.html.gz.

Categorisation: BLCD → "BL"; シチュエーションCD / 配信限定シチュエーション /
女性向けドラマCD → "Otome" or "Women's"; R18 markers → "Adult".
"""
import gzip
import os
import re
import time
from urllib.parse import urlparse, parse_qs, unquote

import requests
from bs4 import BeautifulSoup

from .base import Source, SourceError, audio_bonus_groups
from .rukoji import clean
from .team_e import kanji_order

SITE = "https://pokedora.com"
WAYBACK = "https://web.archive.org"
WAYBACK_TS = "20261004063215"      # last full snapshot before maintenance; the nearest copy is served

# archived pages whose links seed the product list when the archive index is offline
SEED_PAGES = [
    "/", "/?store=bl",
    "/products/list.php?order=3&pageno=&mode=search&name=&xfp=0&genre_tag_id=2&order=3",
    "/products/list.php?order=3&pageno=&mode=search&name=&xfp=0&genre_tag_id=3&order=3",
    "/products/list.php?order=3&pageno=&mode=search&name=&xfp=0&genre_tag_id=6&order=2",
    "/products/list.php?rfg=2", "/products/list.php?rfg=4", "/products/list.php?icon[]=1",
    "/ranking/", "/products/new.php",
]

# genre → (cd_type, audience tag); genres not listed are skipped by the catalog
GENRES = {
    "BLCD": ("Drama CD", "BL"),
    "シチュエーションCD": ("Situation CD", "Otome"),
    "配信限定シチュエーション": ("Situation CD", "Otome"),
    "女性向けドラマCD": ("Drama CD", "Women's"),
}
OTHER_GENRES = {"一般ドラマCD", "オーディオブック", "音楽", "ASMR"}
ADULT_RE = re.compile(r"R-?18|18禁|成人向け|18歳以上")


def product_id(url):
    q = parse_qs(urlparse(unquote(url)).query)
    pid = (q.get("product_id") or [None])[0]
    if not pid:
        m = re.search(r"product_id=(\d+)", url)
        pid = m.group(1) if m else None
    return pid


def clean_title(t):
    t = clean(t)
    t = re.sub(r"\s*【出演(?:声優)?[:：][^】]*】\s*$", "", t)
    return t.strip()


def _section(soup, heading):
    h = soup.find(lambda el: el.name in ("h2", "h3") and clean(el.get_text()) == heading)
    return h.find_parent(class_="item_detail_content") if h else None


def _text_block(sec):
    if not sec:
        return None
    inner = sec.select_one(".item_detail_content_inner") or sec
    # html.parser nests the text after an unclosed <br> inside it, so keep the children
    for br in inner.find_all("br"):
        br.insert_before("\x00")
        br.unwrap()
    lines = [clean(l) for l in inner.get_text().replace("\n", "").split("\x00")]
    text = "\n".join(lines).strip()
    text = re.sub(r"^-{5,}$", "", text, flags=re.M)
    return re.sub(r"\n{3,}", "\n\n", text).strip() or None


TRACK_NO_RE = re.compile(r"^(?:(?:track|tr|t)\s*\.?\s*)?(\d{1,3})(?:[\s_.．:：、]+|(?=[^\d\s]))", re.I)
DURATION_RE = re.compile(r"[（(]\s*(\d{1,3}[:：]\d{2}(?:[:：]\d{2})?)\s*[)）]\s*$")
STAFF_RE = re.compile(r"^(Illustration|Illust|イラスト(?:レーション)?|Scenario|シナリオ|脚本|原作|BGM|音楽|Music|"
                      r"Cast|Character\s*Design|キャラクターデザイン|Director|音響監督|ディレクター)\s*[:：/／]\s*(.+)$", re.I | re.M)
STAFF_ROLES = {"illustration": "illustrator", "illust": "illustrator", "イラスト": "illustrator",
               "イラストレーション": "illustrator", "scenario": "scenario", "シナリオ": "scenario",
               "脚本": "scenario", "原作": "original_author"}


def _track_title(t):
    t = clean(t)
    m = TRACK_NO_RE.match(t)
    return (t[m.end():] if m and t[m.end():].strip() else t).strip()


def _track_durations(text):
    """'Track01.ただいま～(03:04)' lines in the description → {track no: '03:04'}."""
    out = {}
    for line in (text or "").split("\n"):
        line = clean(line)
        m, d = TRACK_NO_RE.match(line), DURATION_RE.search(line)
        if m and d and re.match(r"(?i)t", line):
            out.setdefault(int(m.group(1)), d.group(1).replace("：", ":"))
    return out


def _runtime(durations):
    secs = 0
    for d in durations:
        parts = [int(p) for p in d.split(":")]
        secs += parts[0] * 3600 + parts[1] * 60 + parts[2] if len(parts) == 3 else parts[0] * 60 + parts[1]
    h, rest = divmod(secs, 3600)
    return f"{h}:{rest // 60:02d}:{rest % 60:02d}" if h else f"{rest // 60}:{rest % 60:02d}"


def _characters(text):
    """'名前(CV:声優)' on one line, or '名前(よみ)' followed by a 'CV.声優' line → [(character, va)]."""
    pairs, prev = [], None
    for line in (text or "").split("\n"):
        line = clean(line)
        m = re.match(r"^(.+?)\s*[（(]\s*(?:CV|ＣＶ)\s*[.:：．]?\s*([^)）]+)[)）]", line)
        if m:
            pairs.append((m.group(1).strip(), m.group(2).strip()))
        else:
            m = re.match(r"^(?:CV|ＣＶ)\s*[.:：．]?\s*(.+)$", line)
            if m and prev:
                pairs.append((re.sub(r"\s*[（(][^)）]*[)）]\s*$", "", prev).strip(), m.group(1).strip()))
        if line:
            prev = line
    return pairs


def parse_product(html_text, pid, source_url=None):
    """Product page → record, or None when it isn't a whole work (a single track, music, …)."""
    soup = BeautifulSoup(html_text, "html.parser")
    h1 = soup.select_one("h1.item_detail_info_title") or soup.select_one(".item_detail h1")
    if not h1:
        return None
    raw_title = clean(h1.get_text())
    cats = [clean(s.get_text()) for s in soup.select(".product_categories .product_catgory_el")
            if "bonus" not in " ".join(s.get("class", []))]
    genre = next((c for c in cats if c in GENRES or c in OTHER_GENRES), cats[0] if cats else None)
    crumbs = [clean(li.get_text()) for li in soup.select("#breadcrumb li")]

    rec = {"source": "pokedora", "source_id": str(pid),
           "source_url": source_url or f"{SITE}/products/detail.php?product_id={pid}",
           "title": clean_title(raw_title), "title_jp": clean_title(raw_title), "label": None,
           "voice_actors": [], "tags": [], "tracks": [], "bonuses": [], "links": [],
           "genre": genre, "store": crumbs[1] if len(crumbs) > 2 else None}

    # whole works list their tracks; single-track products don't
    child_ids = []
    for n, a in enumerate(soup.select("#set .item_records .record_title_char"), 1):
        rec["tracks"].append({"no": n, "title": _track_title(a.get_text()), "duration": None})
        if a.get("href"):
            cid = product_id(a["href"])
            if cid and cid != str(pid):
                child_ids.append(cid)
    rec["_children"] = child_ids

    extra = {}
    for row in soup.select(".item_detail_extra"):
        head = row.select_one(".item_detail_extra_header")
        if head:
            extra[clean(head.get_text())] = row.select(".item_detail_extra_content a") or \
                [row.select_one(".item_detail_extra_content")]
    for a in extra.get("出演声優", []) or soup.select(".item_detail_info_desc_content a"):
        if a is None:
            continue
        name = clean(a.get_text())
        if name and not any(v["name"] == name for v in rec["voice_actors"]):
            rec["voice_actors"].append({"name": name, "name_jp": name, "character": None})
    if extra.get("シリーズ") and extra["シリーズ"][0] is not None:
        a = extra["シリーズ"][0]
        rec["series"] = clean(a.get_text())
        m = re.search(r"tag_id=(\d+)", a.get("href") or "")
        if m:
            rec["series_id"] = m.group(1)
    if extra.get("レーベル") and extra["レーベル"][0] is not None:
        rec["label"] = clean(extra["レーベル"][0].get_text())
    keywords = [clean(a.get_text()) for a in extra.get("関連ワード", []) if a is not None]
    if keywords:
        rec["keywords"] = keywords

    chars = _text_block(_section(soup, "ストーリー・キャラクター紹介"))
    rec["characters"] = chars
    rec["synopsis"] = _text_block(_section(soup, "内容紹介"))
    both = "\n".join(filter(None, [rec["synopsis"], chars]))

    # characters → fill character names on the cast
    for character, name in _characters(both):
        for va in rec["voice_actors"]:
            if va["name"].replace(" ", "") == name.replace(" ", "") and not va["character"]:
                va["character"] = character

    # track lengths are only given in the description: "Track01.ただいま～(03:04)"
    durations = _track_durations(both)
    for t in rec["tracks"]:
        t["duration"] = durations.get(t["no"])
    if rec["tracks"] and all(t["duration"] for t in rec["tracks"]):
        rec["runtime"] = _runtime([t["duration"] for t in rec["tracks"]])

    # staff lines: "Illustration : カズアキ", "Scenario：…", "BGM : …"
    credits = []
    for m in STAFF_RE.finditer(both):
        role, name = m.group(1).strip(), clean(m.group(2))
        field = STAFF_ROLES.get(role.lower()) or STAFF_ROLES.get(role)
        if field and not rec.get(field):
            rec[field] = name
        elif not field and {"role": role, "name": name} not in credits:
            credits.append({"role": role, "name": name})
    if credits:
        rec["credits"] = credits

    price = soup.select_one(".product_price")
    if price and re.search(r"\d", price.get_text()):
        rec["price_jpy"] = int(re.sub(r"\D", "", price.get_text()))

    for box in soup.select(".item_privilege_content"):
        store = clean((box.select_one(".privilege_type_label") or box).get_text()) if box.select_one(".privilege_type_label") else None
        title = clean(box.select_one(".privilege_title").get_text()) if box.select_one(".privilege_title") else None
        if title:
            grp = next((b for b in rec["bonuses"] if b["store"] == store), None)
            if not grp:
                grp = {"store": store, "items": []}
                rec["bonuses"].append(grp)
            if title not in grp["items"]:
                grp["items"].append(title)

    rec["bonuses"] = audio_bonus_groups(rec["bonuses"])      # the bonus dramas, not the booklets and cards
    cd_type, audience = GENRES.get(genre, (None, None))
    rec["cd_type"] = cd_type
    if audience:
        rec["tags"].append(audience)
    if ADULT_RE.search(" ".join([raw_title, *cats, *keywords])):
        rec["tags"].append("Adult")
    rec["cover_url"] = f"{SITE}/get_image.php?product_id={pid}&thumb=large"
    rec["cover_alt_urls"] = [f"{WAYBACK}/web/2026im_/{SITE}/get_image.php?product_id={pid}&thumb=large"]
    rec["links"].append({"label": "pokedora", "url": f"{SITE}/products/detail.php?product_id={pid}", "note": None})
    rec["series_order"] = kanji_order(rec["title"]) or _trailing_number(rec["title"])
    return {k: v for k, v in rec.items() if v not in (None, "")}


def _trailing_number(title):
    m = re.search(r"[「『]?[^」』]*?(\d+|[０-９]+)[」』]", title or "")
    if m:
        s = m.group(1).translate(str.maketrans("０１２３４５６７８９", "0123456789"))
        return float(s)
    return None


def describe(rec):
    """One-line name of a work for progress logs: #id 「title」 genre · cast · tracks."""
    cast = "、".join(v["name"] for v in rec.get("voice_actors", [])[:4])
    bits = [f"#{rec.get('source_id')} 「{rec.get('title')}」", rec.get("genre") or "",
            f"CV {cast}" if cast else "", f"{len(rec['tracks'])} tracks" if rec.get("tracks") else ""]
    return " · ".join(b for b in bits if b)


def skip_reason(rec):
    if not rec.get("tracks"):
        return "single track or no track list"
    return f"genre {rec.get('genre') or 'unknown'} not collected"


def is_wanted(rec, genres=None):
    """Default catalog filter: women's genres only."""
    genres = genres or set(GENRES)
    return bool(rec) and rec.get("genre") in genres and len(rec.get("tracks", [])) > 0


class RateLimited(SourceError):
    """The archive or site is refusing for now; not the same as a missing page."""


class PokedoraSource(Source):
    key = "pokedora"
    name = "pokedora (ポケドラ)"
    homepage = SITE
    description = "ポケットドラマCD download store. Read from a local catalog built from the live site " \
                  "or, while it's down, the Wayback Machine."
    supports = ("search", "url", "series", "catalog")
    quick_search = True
    catalog_only = True     # searches need the local catalog
    delay = 4.5         # the Wayback Machine blocks for a while above ~15 requests a minute
    cooldown = 120      # seconds, times the strike count, when the archive rate-limits
    max_wait = 900      # never wait longer than 15 min between tries

    def __init__(self):
        super().__init__()
        self._last = 0.0

    # --- fetching ------------------------------------------------------------
    def _pause(self, delay):
        wait = (self.delay if delay is None else delay) - (time.time() - self._last)
        if wait > 0:
            self.sleep(wait)
        self._last = time.time()

    def live_up(self):
        try:
            r = self.http.get(SITE + "/", timeout=(8, 15))
            return r.status_code == 200 and "maitenance" not in r.text[:5000] and "メンテナンス" not in r.text[:3000]
        except requests.RequestException:
            return False

    def page(self, path, live, delay=None, patient=True):
        """Fetch a pokedora page from the live site or the Wayback Machine.

        Raises RateLimited when the site keeps refusing (try again later) and a
        plain SourceError when the page simply isn't there."""
        url = SITE + path if live else f"{WAYBACK}/web/{WAYBACK_TS}id_/{SITE}{path}"
        backoff = [10, 30, 90] if patient else [4]
        where = "pokedora" if live else "the Wayback Machine"
        for attempt in range(len(backoff) + 1):
            self._pause(delay)
            try:
                r = self.http.get(url, timeout=(12, 60))
            except requests.RequestException as e:
                if attempt == len(backoff):
                    raise RateLimited(f"Couldn't reach {where}: {e}") from e
                self.sleep(backoff[attempt])
                continue
            if r.status_code in (429, 500, 502, 503, 504):
                if attempt < len(backoff):
                    self.sleep(int(r.headers.get("Retry-After") or backoff[attempt]))
                    continue
                raise RateLimited(f"{where} answered {r.status_code}.")
            if r.status_code == 404:
                raise SourceError(f"No copy of pokedora{path}")
            if r.status_code >= 400:
                raise SourceError(f"{where} answered {r.status_code} for {path}")
            r.encoding = "utf-8"
            return r.text
        raise RateLimited("Rate-limited.")

    # --- permanent archive of the raw product pages: a parser fix never needs a re-download
    @staticmethod
    def _cache_path(pid):
        from core import db
        return os.path.join(db.DATA_DIR, "archive", "pokedora", f"{pid}.html.gz")

    def product_page(self, pid, live):
        p = self._cache_path(pid)
        if os.path.exists(p):
            with gzip.open(p, "rt", encoding="utf-8") as f:
                return f.read()
        html = self.page(f"/products/detail.php?product_id={pid}", live=live)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with gzip.open(p + ".tmp", "wt", encoding="utf-8") as f:
            f.write(html)
        os.replace(p + ".tmp", p)
        return html

    # --- catalog --------------------------------------------------------------
    @staticmethod
    def catalog():
        from core import catalogs
        cat = catalogs.Catalog.load("pokedora")
        return cat if cat and cat.records else None

    @staticmethod
    def _out(rec):
        from core import catalogs
        out = catalogs.public(rec)
        out["tags"] = list(rec.get("tags", []))
        out["voice_actors"] = [dict(v) for v in rec.get("voice_actors", [])]
        return out

    def archived_product_ids(self, prog, log=print):
        """Product pages in the Wayback Machine's index (CDX), read page by page.

        The index often answers "Temporarily Offline", so every finished page is
        kept in prog and a failure returns what was found so far."""
        ids = set(prog.get("cdx_ids", []))
        base = {"url": "pokedora.com/products/detail.php", "matchType": "prefix", "fl": "original",
                "collapse": "urlkey", "filter": "statuscode:200"}

        def ask(params, timeout):
            for attempt in range(6):
                try:
                    r = self.http.get(f"{WAYBACK}/cdx/search/cdx", params=params, timeout=timeout)
                    if r.status_code == 200:
                        return r.text
                except requests.RequestException:
                    pass
                log("index", 0, 0, f"archive index not answering, retry {attempt + 1}/6")
                self.sleep(20 * (attempt + 1))
            return None

        if not prog.get("cdx_pages"):
            text = ask(dict(base, showNumPages="true"), 90)
            if text is None or not text.strip().isdigit():
                log("index", 0, 0, "archive index offline; continuing with the other product lists")
                return ids
            prog["cdx_pages"] = int(text.strip())
        pages, page = prog["cdx_pages"], prog.get("cdx_next", 0)
        while page < pages:
            log("index", page + 1, pages, f"archive index page {page + 1} of {pages}")
            text = ask(dict(base, page=page), 180)
            if text is None:
                log("index", page, pages, "archive index stopped answering; continuing (run again to finish it)")
                return ids
            for line in text.split("\n"):
                pid = product_id(line.strip())
                if pid and pid.isdigit():
                    ids.add(int(pid))
            page += 1
            prog["cdx_next"], prog["cdx_ids"] = page, sorted(ids)
            self.sleep(2)
        prog["cdx_complete"] = True
        return ids

    def seed_ids(self, log=print):
        """Product and series ids linked from archived home, genre and ranking pages."""
        pids, series = set(), set()
        for n, path in enumerate(SEED_PAGES, 1):
            strike = 0
            while True:         # a block is waited out, however long it lasts (Stop ends it)
                log("seeds", n, len(SEED_PAGES), f"reading {path}")
                try:
                    html = self.page(path, live=False, patient=False)
                except RateLimited as e:
                    strike += 1
                    wait = min(self.cooldown * strike, self.max_wait)
                    log("waiting", 0, 0, f"{e} Waiting {wait // 60} min (try {strike})")
                    self.sleep(wait)
                    continue
                except SourceError:
                    break
                pids |= {int(p) for p in re.findall(r"product_id=(\d+)", html)}
                series |= set(re.findall(r"tag_type=2(?:&amp;|&)tag_id=(\d+)", html))
                break
        return pids, series

    def series_page_ids(self, sid, live):
        """Every product id on a series page (all of its pages)."""
        found = set()
        for pageno in range(1, 30):
            html = self.page(f"/tags/?tag_type=2&tag_id={sid}" + (f"&pageno={pageno}" if pageno > 1 else ""),
                             live=live, patient=False)
            new = {int(p) for p in re.findall(r"product_id=(\d+)", html)} - found
            found |= new
            if not new or f"pageno={pageno + 1}" not in html:
                break
        return found

    def live_product_ids(self, log=print):
        """Enumerate products from the live site's genre listings."""
        ids = set()
        for gid in (1, 2, 3, 4):
            seen_before = -1
            for pageno in range(1, 1000):
                log("index", pageno, 0, f"live list genre {gid}, page {pageno}")
                html = self.page(f"/products/list.php?mode=search&genre_tag_id={gid}&disp_number=100&pageno={pageno}",
                                 live=True)
                found = {int(p) for p in re.findall(r"detail\.php\?product_id=(\d+)", html)}
                ids |= found
                if len(ids) == seen_before or not found:
                    break
                seen_before = len(ids)
        return sorted(ids, reverse=True)

    def _wait_out(self, err, strikes, cat, save, log):
        """The archive is refusing: save, then wait it out — longer each time, at most max_wait —
        for as long as the block lasts. Stop (or Ctrl+C) ends the wait; progress is saved."""
        save()
        wait = min(self.cooldown * strikes, self.max_wait)
        log("waiting", 0, 0, f"{err} Waiting {wait // 60} min (try {strikes}, "
                             f"{len(cat.records)} CDs saved so far)")
        self.sleep(wait)

    def build_catalog(self, cat, details=False, log=print, should_stop=lambda: False):
        prog = cat.progress
        live = self.live_up()
        log("start", 0, 0, "pokedora is online, reading the live site" if live
            else "pokedora is offline, reading the Wayback Machine copy")
        ids = set(prog.get("ids", []))
        if live and not prog.get("ids_live"):
            ids |= set(self.live_product_ids(log))
            prog["ids_live"] = True
        if not live and not prog.get("cdx_complete"):
            ids |= self.archived_product_ids(prog, log)
        if not live and not prog.get("seeded"):
            pids, sids = self.seed_ids(log)
            ids |= pids
            prog["series_todo"] = sorted(set(prog.get("series_todo", [])) | sids)
            prog["seeded"] = True
        prog["ids"] = sorted(ids)
        cat.save()

        done = set(prog.setdefault("done", []))
        children = set(prog.setdefault("children", []))
        series_done = set(prog.setdefault("series_done", []))
        series_todo = set(prog.get("series_todo", [])) - series_done
        skipped = prog.setdefault("skipped", 0)

        def save():
            prog["ids"], prog["done"], prog["children"] = sorted(ids), sorted(done), sorted(children)
            prog["skipped"], prog["series_done"], prog["series_todo"] = skipped, sorted(series_done), sorted(series_todo)
            cat.save()

        def pending():
            return sorted((p for p in ids if str(p) not in done and str(p) not in children
                           and str(p) not in cat.records), reverse=True)

        strikes, n, index_tries = 0, 0, 0
        while True:
            # newest first, so a work's own tracks (lower ids) are known before we reach them
            todo = pending()
            if not todo and not series_todo:
                # the archive index may have come back while we worked through the other lists
                if live or prog.get("cdx_complete") or index_tries >= 3:
                    break
                index_tries += 1
                ids |= self.archived_product_ids(prog, log)
                continue
            total = len(done) + len(todo)
            for pid in todo[:200]:
                if str(pid) in children:
                    continue
                if should_stop():
                    save()
                    raise KeyboardInterrupt
                n += 1
                try:
                    rec = parse_product(self.product_page(pid, live), pid)
                    strikes = 0
                    missing = None
                except RateLimited as e:
                    strikes += 1
                    self._wait_out(str(e), strikes, cat, save, log)
                    continue
                except SourceError as e:
                    rec, missing = None, str(e)
                done.add(str(pid))
                if rec:
                    children.update(rec.pop("_children", []))
                    if is_wanted(rec):
                        if rec.get("series_id"):
                            cat.series.setdefault(rec["series_id"], {"id": rec["series_id"], "name": rec["series"],
                                                                     "url": f"{SITE}/tags/?tag_type=2&tag_id={rec['series_id']}"})
                            if rec["series_id"] not in series_done:
                                series_todo.add(rec["series_id"])
                        cat.put(pid, rec)
                        what = f"KEPT    {describe(rec)}"
                    else:
                        skipped += 1
                        what = f"skipped {describe(rec)} ({skip_reason(rec)})"
                else:
                    skipped += 1
                    what = f"skipped #{pid}: " + ("no archived copy" if missing else "not a product page")
                log("products", len(done), total,
                    f"{what} · {len(cat.records)} kept, {skipped} skipped")
                if n % 15 == 0:
                    save()
            # series pages list works the archive index may have missed
            for sid in sorted(series_todo)[:20]:
                if should_stop():
                    save()
                    raise KeyboardInterrupt
                name = (cat.series.get(sid) or {}).get("name") or ""
                try:
                    found = self.series_page_ids(sid, live)
                    strikes = 0
                    new = found - ids
                    ids |= found
                    log("series", len(series_done) + 1, len(series_done) + len(series_todo),
                        f"series #{sid} {name}: {len(found)} works listed, {len(new)} new to check")
                except RateLimited as e:
                    strikes += 1
                    self._wait_out(str(e), strikes, cat, save, log)
                    continue
                except SourceError:
                    pass
                series_done.add(sid)
                series_todo.discard(sid)
            save()
        cat.data["complete"] = bool(live or prog.get("cdx_complete"))
        save()
        log("done", 1, 1, f"{len(cat.records)} works kept, {skipped} skipped (tracks, music, other genres)"
            + ("" if cat.data["complete"] else "; the archive index wasn't fully read, run again later to add more"))

    # --- source API ------------------------------------------------------------
    def handles_url(self, url):
        return "pokedora.com" in url

    def check(self):
        return "Live site is up" if self.live_up() else "Live site is down (maintenance) — the catalog uses the archive"

    def search(self, query, releases=True):
        cat = self.catalog()
        if not cat:
            raise SourceError("pokedora has no local catalog yet — build it under Maintenance → Tools & catalogs.")
        series = []
        for s in cat.search_series(query):
            recs = cat.series_records(s["id"])
            if recs:
                series.append({"id": s["id"], "name": s["name"], "name_jp": None, "count": len(recs),
                               "url": s.get("url"), "source": self.key})
        recs = [self._out(r) for r in cat.search_records(query, limit=40)] if releases else []
        return {"series": series, "releases": recs}

    def series_releases(self, series_id):
        cat = self.catalog()
        if not cat or str(series_id) not in cat.series:
            raise SourceError("That pokedora series isn't in the local catalog.")
        s = cat.series[str(series_id)]
        recs = [self._out(r) for r in cat.series_records(series_id)]
        return {"id": s["id"], "name": s["name"], "count": len(recs), "url": s.get("url"), "source": self.key}, recs

    def fetch_url(self, url):
        pid = product_id(url)
        if not pid:
            raise SourceError("Paste a pokedora product link (…/products/detail.php?product_id=…).")
        # offline only: everything comes from the local catalog, never the website
        cat = self.catalog()
        if not cat:
            raise SourceError("pokedora has no local catalog yet — build it under Maintenance → Tools & catalogs.")
        if not cat.get(pid):
            raise SourceError(f"pokedora #{pid} isn't in the local catalog (not archived, a single track, "
                              f"or a genre that isn't collected).")
        return {"kind": "release", "series": None, "releases": [self._out(cat.get(pid))]}
