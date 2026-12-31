"""女性向けシチュエーションCD Wiki* (wikiwiki.jp/otome18x) — 18+ women's situation CDs.

A fan wiki with one page per CD, all written from the same template, so pages are
read as wiki source (::cmd/source?page=…) rather than as rendered HTML:

    **製品情報
    -タイトル：…          -シリーズ：[[… シリーズ]]   -発売日：2026/03/31
    -価格：1,500円＋税(品番/JAN：…)                    -対象：18歳以上
    -発売元：[[label]]   -P：[[…]]　D：[[…]]　シナリオ：[[…]]　イラスト：[[…]]
    -キャスト：[[VA]](character)   -ジャンル：[[tag]]…   -収録時間：1:15:47
    #region(トラックリスト) |1　title&br;2　title…| #endregion
    -特典：・shop：item       -備考：links to DLsite / pokedora / FANZA
    #amazon(ASIN)
    **レビュー  - INTRODUCTION / - STORY / - キャラクター：…

The wiki keeps no covers, but most pages link the CD's DLsite or Amazon listing, and
those give one (img.dlsite.jp / Amazon's image CDN; neither needs pokedora). The
DLsite / pokedora / FANZA / Amazon ids on a page are kept as the record's "ids", so a
library CD already linked to one of them is matched by id (core/store_ids.py).

Catalog build (resumable). The wiki answers about 5 page reads a minute and then 429
("アクセス確認中") for a while, so pages are read every 10 s and a 429 is waited out —
the ~5,000 CD and series pages take most of a day. Pages whose name matches a CD in
your library are read first, so those are covered after the first few minutes.
    1. pages    – ::cmd/list (every page name) and the 声優 / staff / brand / genre index
                  pages, whose links are people and tags, not CDs
    2. read     – every other page's source: CD pages become records, シリーズ pages give
                  each series' running order
    3. series   – series names and order applied to the CDs
"""
import html
import re
import time
from urllib.parse import quote, unquote, urlparse

import requests
from bs4 import BeautifulSoup

from core import genre_tags, store_ids
from .base import Source, SourceError, audio_bonus_groups
from .team_e import kanji_order

SITE = "https://wikiwiki.jp/otome18x/"
NAME = "女性向けシチュエーションCD Wiki"
NO_CATALOG = f"The {NAME} has no local catalog yet — build it under Maintenance → Tools & catalogs."

# index pages whose links are people, labels and tags (never CDs)
NOT_CD_INDEXES = [f"声優　{k}行" for k in "あかさたなはまやらわ"] + \
    ["声優個人", "シナリオ一覧", "プロデューサー一覧", "ディレクター一覧", "イラスト一覧", "ジャンル", "ブランド"]
META_PAGE = re.compile(r"^(?:FrontPage|MenuBar|SideBar|RecentChanges|RecentCreated|RecentDeleted|InterWikiName|"
                       r"発売予定|発売日未定|発売済み|声優　|声優個人|.*一覧$|ジャンル$|ブランド$|小ネタ$|テンプレ|砂場|"
                       r"簡易掲示板|ヘルプ|人気100|今日100|[あかさたなはまやらわ]行$|タイトルその他|:)")
STAFF_ROLES = {"P": "Producer", "D": "Director", "EP": "Executive Producer", "AP": "Assistant Producer"}


def page_url(page):
    return SITE + quote(page, safe="()!*'")


def page_name(url):
    """wikiwiki.jp/otome18x/<page> (or ::cmd/…?page=<page>) → the page name."""
    p = urlparse(url.strip())
    if "wikiwiki.jp" not in p.netloc or not p.path.startswith("/otome18x"):
        return None
    m = re.search(r"(?:^|&)page=([^&]+)", p.query)
    if m:
        return unquote(m.group(1).replace("+", " "))
    name = unquote(p.path[len("/otome18x/"):]).strip()
    return name or None


# ---------------------------------------------------------------- wiki markup

_LINK = re.compile(r"\[\[([^\[\]]*?)\]\]")


def link_target(inner):
    """[[text>target]] / [[page]] → (text, target)."""
    inner = html.unescape(inner)
    if ">" in inner:
        text, target = inner.split(">", 1)
        return text.strip(), target.strip()
    return inner.strip(), inner.strip()


def plain(s):
    """Wiki markup → text: links become their text, &br; a newline, decoration goes."""
    s = s or ""
    s = _LINK.sub(lambda m: link_target(m.group(1))[0], s)
    s = re.sub(r"&br;", "\n", s)
    s = re.sub(r"&(?:color|size|font)\([^)]*\)\{(.*?)\};", r"\1", s)
    s = re.sub(r"&aname\([^)]*\)\{\};|&ref\([^)]*\);", "", s)
    s = s.replace("''", "").replace("%%", "")
    return html.unescape(s)


def clean(s):
    return re.sub(r"[ \t　]+", " ", plain(s)).strip(" 　")


def page_links(text):
    """Page names a page links to (not URLs, anchors or interwiki searches), in order."""
    out = []
    for m in _LINK.finditer(text or ""):
        _, target = link_target(m.group(1))
        if not target or target.startswith(("#", "http")) or re.match(r"^[^/]+:", target):
            continue
        target = target.split("#")[0].strip()
        if target and target not in out:
            out.append(target)
    return out


def live_lines(text):
    """Source lines without wiki comments (//…)."""
    return [l.rstrip() for l in (text or "").replace("\r", "").split("\n") if not l.lstrip().startswith("//")]


# ---------------------------------------------------------------- one CD page

FIELD = re.compile(r"^-\s*([^：:\s]{1,12})\s*[：:]\s?(.*)$")
DATE = re.compile(r"(\d{4})\s*[/年.\-]\s*(\d{1,2})\s*[/月.\-]\s*(\d{1,2})")
CATNO = re.compile(r"(?<![A-Z0-9])([A-Z]{2,6}-\d{2,6}(?:[~〜～]\d+)?)")


def is_cd_page(text):
    return any(FIELD.match(l) and FIELD.match(l).group(1) == "タイトル" for l in live_lines(text))


def _fields(lines):
    """The 製品情報 bullets: {name: [lines]}, continuation lines kept with their field."""
    fields, cur, region = {}, None, None
    for line in lines:
        if line.startswith("**") and fields:
            break       # 製品情報 is over (レビュー, 関連 …)
        if line.startswith("#region"):
            region = re.search(r"\((.*)\)", line)
            region = region.group(1) if region else "region"
            fields.setdefault(region, [])
            continue
        if line.startswith("#endregion"):
            region = None
            continue
        if region:
            fields[region].append(line)
            continue
        m = FIELD.match(line)
        if m:
            cur = m.group(1)
            fields[cur] = [m.group(2)] if m.group(2).strip() else []
        elif cur and line.strip() and not line.startswith("#"):
            fields[cur].append(line)
    return fields


def _date(text):
    m = DATE.search(text or "")
    return f"{int(m.group(1)):04d}-{int(m.group(2)):02d}-{int(m.group(3)):02d}" if m else None


def _runtime(text):
    m = re.search(r"(\d+):(\d{2})(?::(\d{2}))?", text or "")
    if not m:
        return None
    if m.group(3):
        h, mi, s = int(m.group(1)), int(m.group(2)), int(m.group(3))
    else:
        h, mi, s = 0, int(m.group(1)), int(m.group(2))
    total = h * 60 + mi
    return f"{total}:{s:02d}" if total or s else None


def _tracks(lines):
    out, items = [], []
    for line in lines:
        line = line.strip()
        if not line.startswith("|"):
            if re.match(r"^\d+", line):
                items.append(line)
            continue
        cells = [c for c in line.strip("|").split("|")]
        if len(cells) >= 2 and re.fullmatch(r"\s*\d+\s*", plain(cells[0])):
            items.append(f"{cells[0].strip()}　{cells[1]}" + (f" ({cells[2].strip()})" if len(cells) > 2 and cells[2].strip() else ""))
        else:
            items += plain("|".join(cells)).split("\n")
    for item in items:
        item = clean(item)
        m = re.match(r"^(\d+)[\s.．:：、)）]*(.+)$", item)
        if not m:
            continue
        title, dur = m.group(2).strip(), None
        d = re.search(r"[(（]\s*(\d{1,3}:\d{2}(?::\d{2})?)\s*[)）]\s*$", title)
        if d:
            dur, title = d.group(1), title[:d.start()].strip()
        out.append({"no": int(m.group(1)), "title": title, "duration": dur})
    return out


def _people(value):
    """[[name]](note) pairs → [(name, note)]; plain text when nothing is linked."""
    out = []
    for m in re.finditer(r"\[\[([^\[\]]*?)\]\]\s*(?:[(（]([^()（）]*)[)）])?", value):
        name = link_target(m.group(1))[0]
        if name and name not in ("？", "?"):
            out.append((html.unescape(name), clean(m.group(2)) if m.group(2) else None))
    if not out:
        for name in re.split(r"[\s　、,／/]+", clean(value)):
            if name and name not in ("？", "?", "-"):
                out.append((name, None))
    return out


def _staff(value):
    """'P：[[a]]　D：[[b]]　シナリオ：[[c]]' (all on one line) → [(role, name)]."""
    out = []
    parts = re.split(r"(?:^|[\s　])([^\s　：:\[\]]{1,12})[：:]", "　" + value)
    for role, names in zip(parts[1::2], parts[2::2]):
        for name, _ in _people(names):
            out.append((role, name))
    return out


def _bonuses(lines):
    out = []
    for line in lines:
        text = clean(line)
        if not text:
            continue
        if text.startswith(("・", "･")):
            store, sep, item = text.lstrip("・･ ").partition("：")
            if not sep:
                store, item = "", store
            out.append({"store": store.strip(), "items": [item.strip()] if item.strip() else []})
        elif out:
            out[-1]["items"].append(text.lstrip("○◯●・ "))
    return [b for b in out if b["store"] or b["items"]]


def _review(lines):
    """レビュー bullets → (synopsis, characters)."""
    start = next((i for i, l in enumerate(lines) if l.startswith("**") and "レビュー" in l), None)
    if start is None:
        return None, None
    blocks, cur = [], None
    for line in lines[start + 1:]:
        if line.startswith(("**", "#comment", "#pcomment")):
            break
        if line.startswith("#"):
            continue
        m = re.match(r"^-\s*(.*)$", line)
        if m:
            cur = [clean(m.group(1)), []]
            blocks.append(cur)
        elif cur is not None and clean(line):
            cur[1].append(clean(line))
    story, chars = [], []
    for head, body in blocks:
        if not head and not body:
            continue
        if re.search(r"キャラクター|ヒロイン|登場人物|CHARACTER", head, re.I):
            name = re.sub(r"^(?:キャラクター|CHARACTER)\s*[：:]?\s*", "", head, flags=re.I)
            chars.append("\n".join(filter(None, [name] + body)))
        else:
            text = "\n".join(body) if re.fullmatch(r"[A-Za-z ]{2,20}|あらすじ|ストーリー|紹介文?", head) else \
                "\n".join(filter(None, [head] + body))
            if text:
                story.append(text)
    return "\n\n".join(story) or None, "\n\n".join(chars) or None


def parse_page(text, page):
    """One CD page's wiki source → record, or None when the page isn't a CD."""
    lines = live_lines(text)
    if not is_cd_page(text):
        return None
    f = _fields(lines)
    val = lambda k: " ".join(f.get(k) or []).strip()
    title = clean(val("タイトル")) or page
    rec = {"source": "otome18x", "source_id": page, "source_url": page_url(page),
           "title": title, "title_jp": title, "cd_type": "Situation CD", "tags": ["Women's"],
           "voice_actors": [], "tracks": [], "bonuses": [], "links": [], "credits": []}

    series = _people(val("シリーズ")) if val("シリーズ") and "[[" in val("シリーズ") else []
    series = [s for s in series if s[0]]
    if series:
        m = _LINK.search(val("シリーズ"))
        rec["series_id"] = link_target(m.group(1))[1] if m else series[0][0]
        rec["series"] = rec["series_jp"] = re.sub(r"\s*シリーズ$", "", series[0][0])
    rec["release_date"] = _date(val("発売日"))
    price = plain(val("価格"))
    m = CATNO.search(price)
    if m:
        rec["catalog_no"] = m.group(1)
    m = re.search(r"JAN\s*[：:]?\s*(\d{13})", price)
    if m:
        rec["jan"] = m.group(1)
    if "18歳" in val("対象") or "R18" in val("対象").upper():
        rec["tags"].append("Adult")
    label = _people(val("発売元"))
    if label:
        rec["label"] = label[0][0]

    staff = []
    for k, v in f.items():      # "-P：[[a]]　D：[[b]]　シナリオ：…" is one bullet named P
        if k in ("P", "D", "EP", "AP", "シナリオ", "イラスト", "脚本", "原作"):
            staff += _staff(f"{k}：{' '.join(v)}")
    seen = set()
    for role, name in staff:
        if (role, name) in seen:
            continue
        seen.add((role, name))
        if role in ("シナリオ", "脚本") and not rec.get("scenario"):
            rec["scenario"] = name
        elif role == "イラスト" and not rec.get("illustrator"):
            rec["illustrator"] = name
        elif role == "原作":
            rec.setdefault("original_author", name)
        else:
            rec["credits"].append({"role": STAFF_ROLES.get(role, role), "name": name})

    for name, char in _people(val("キャスト")):
        if not any(v["name"] == name for v in rec["voice_actors"]):
            rec["voice_actors"].append({"name": name, "name_jp": name, "character": char})

    genres = []
    for line in f.get("ジャンル") or []:
        for m in _LINK.finditer(line):
            g = link_target(m.group(1))[0]
            if g and g not in genres:
                genres.append(g)
    if genres:
        rec["genres"] = genres[:40]
        rec["genre_tags"] = [genre_tags.from_name(g) for g in genres[:40]]

    rec["runtime"] = _runtime(val("収録時間"))
    rec["tracks"] = _tracks(f.get("トラックリスト") or [])
    rec["bonuses"] = audio_bonus_groups(_bonuses(f.get("特典") or []))

    # links: every URL on the page (stores, official site), and the Amazon listing
    for m in _LINK.finditer(text):
        label_text, target = link_target(m.group(1))
        if target.startswith("http") and not any(l["url"] == target for l in rec["links"]):
            rec["links"].append({"label": label_text or urlparse(target).netloc, "url": target, "note": None})
    for asin in re.findall(r"#amazon\(\s*([A-Z0-9]{10})\s*[,)]", text):
        rec["links"].append({"label": "Amazon", "url": f"https://www.amazon.co.jp/dp/{asin}", "note": None})
    rec["links"].append({"label": NAME, "url": page_url(page), "note": None})
    rec["ids"] = sorted(store_ids.of(rec))
    if re.search(r"ダミーヘッド|バイノーラル", text) and not re.search(r"ダミーヘッド(?:マイク)?(?:不使用|未使用|なし)", text):
        rec["dummy_head"] = True

    rec["synopsis"], rec["characters"] = _review(lines)
    covers = []
    for sid in rec["ids"]:
        kind, value = sid.split(":", 1)
        if kind == "dlsite":
            prefix, n = value[:2], int(value[2:])
            folder = f"{prefix}{(n + 999) // 1000 * 1000:0{len(value) - 2}d}"
            floor = {"RJ": "doujin", "BJ": "books", "VJ": "professional"}[prefix]
            covers.append(f"https://img.dlsite.jp/modpub/images2/work/{floor}/{folder}/{value}_img_main.jpg")
    covers += [f"https://m.media-amazon.com/images/P/{s.split(':', 1)[1]}.09.LZZZZZZZ.jpg"
               for s in rec["ids"] if s.startswith("asin:")]
    # the first DLsite link on the page is the main work; later ones are usually bonus tracks
    first = next((store_ids.from_urls([l["url"]]) for l in rec["links"] if "dlsite.com" in l["url"]), set())
    covers.sort(key=lambda u: not any(i.split(":", 1)[1] in u for i in first))
    if covers:
        rec["cover_url"], rec["cover_alt_urls"] = covers[0], covers[1:]
    order = kanji_order(title)
    if order is not None:
        rec["series_order"] = order
    return {k: v for k, v in rec.items() if v not in (None, "", [])} | {"tags": rec["tags"]}


def parse_series_page(text):
    """A シリーズ page → (CD page names in the order listed, description)."""
    lines = live_lines(text)
    titles = []
    for line in lines:
        if line.startswith("**"):
            break
        if re.match(r"^-+\s*\[\[", line):
            for name in page_links(line)[:1]:
                if name not in titles:
                    titles.append(name)
    desc = None
    start = next((i for i, l in enumerate(lines) if l.startswith("**")), None)
    if start is not None:
        body = [clean(l) for l in lines[start + 1:] if not l.startswith(("#", "**")) and "http" not in l]
        desc = "\n".join(l.lstrip("- ") for l in body if l.strip("- ")) or None
    return titles, (desc[:1500] if desc else None)


def parse_page_list(html_text):
    """::cmd/list → every page name, in the wiki's order."""
    soup = BeautifulSoup(html_text, "html.parser")
    out = []
    for a in soup.select("a[href]"):
        href = a["href"].replace("https://wikiwiki.jp", "")
        if not href.startswith("/otome18x/") or "::cmd" in href or "#" in href:
            continue
        name = unquote(href[len("/otome18x/"):])
        if name and name not in out:
            out.append(name)
    return out


# ---------------------------------------------------------------- source

class Otome18xSource(Source):
    key = "otome18x"
    name = NAME
    homepage = SITE
    description = "Fan wiki of 18+ women's situation CDs: staff, cast and characters, runtime, track lists, " \
                  "shop bonuses, and the DLsite / pokedora / Amazon ids each CD is sold under."
    supports = ("series", "url", "search", "catalog")
    quick_search = True
    catalog_only = True     # searches read the local catalog; only a pasted link reads the wiki
    delay = 10              # the wiki allows about 5 page reads a minute, then answers 429 for a while

    def __init__(self):
        super().__init__()
        self.http.headers["Accept-Language"] = "ja,en;q=0.8"
        self._last = 0.0

    # --- fetching ------------------------------------------------------------
    def fetch(self, url, delay=None, patient=False):
        wait = (self.delay if delay is None else delay) - (time.time() - self._last)
        if wait > 0:
            self.sleep(wait)
        backoff = [30, 60, 120, 300, 600] if patient else [20]
        for attempt in range(len(backoff) + 1):
            self._last = time.time()
            try:
                r = self.http.get(url, timeout=(15, 60) if patient else (10, 25))
            except requests.RequestException as e:
                if attempt == len(backoff):
                    raise SourceError(f"Couldn't reach {NAME}: {e}") from e
                self.sleep(backoff[attempt])
                continue
            if r.status_code in (429, 500, 502, 503, 504) and attempt < len(backoff):
                self.sleep(int(r.headers.get("Retry-After") or 0) or backoff[attempt])
                continue
            if r.status_code == 404:
                return None
            if r.status_code >= 400:
                raise SourceError(f"{NAME} answered {r.status_code}")
            r.encoding = "utf-8"
            return r.text
        raise SourceError(f"{NAME} is asking us to slow down; try again later.")

    def source_of(self, page, delay=None, patient=False):
        """A page's wiki source, or None when the page doesn't exist."""
        h = self.fetch(f"{SITE}::cmd/source?page={quote(page)}", delay=delay, patient=patient)
        if h is None:
            return None
        pre = BeautifulSoup(h, "html.parser").find("pre")
        return pre.get_text() if pre else None

    # --- local catalog ---------------------------------------------------------
    @staticmethod
    def catalog():
        from core import catalogs
        cat = catalogs.Catalog.load("otome18x")
        return cat if cat and cat.records else None

    @staticmethod
    def _from_catalog(rec):
        from core import catalogs
        out = catalogs.public(rec)
        out["tags"] = list(rec.get("tags", []))
        out["voice_actors"] = [dict(v) for v in rec.get("voice_actors", [])]
        return out

    def check(self):
        cat = self.catalog()
        if not cat:
            raise SourceError(NO_CATALOG)
        return f"Local catalog has {len(cat.records)} CDs"

    def _series_info(self, cat, sid):
        s = cat.series[sid]
        return {"id": sid, "name": s["name"], "name_jp": s.get("description"),
                "count": len(cat.series_records(sid)), "url": s.get("url"), "source": self.key}

    # --- public API --------------------------------------------------------------
    def handles_url(self, url):
        return "wikiwiki.jp/otome18x" in url

    def search(self, query, releases=True):
        cat = self.catalog()
        if not cat:
            raise SourceError(NO_CATALOG)
        series = [self._series_info(cat, s["id"]) for s in cat.search_series(query) if cat.series_records(s["id"])]
        recs = [self._from_catalog(r) for r in cat.search_records(query, limit=40)] if releases else []
        return {"series": series, "releases": recs}

    def series_releases(self, series_id):
        cat = self.catalog()
        if cat and str(series_id) in cat.series and cat.series_records(series_id):
            return self._series_info(cat, str(series_id)), \
                [self._from_catalog(r) for r in cat.series_records(series_id)]
        raise SourceError(NO_CATALOG if not cat else "That series isn't in the local catalog.")

    def fetch_url(self, url):
        page = page_name(url)
        if not page:
            raise SourceError("Paste a wikiwiki.jp/otome18x/<title> link.")
        cat = self.catalog()
        if cat and page in cat.series and cat.series_records(page):
            info, recs = self.series_releases(page)
            return {"kind": "series", "series": info, "releases": recs}
        if cat and cat.get(page):
            return {"kind": "release", "series": None, "releases": [self._from_catalog(cat.get(page))]}
        text = self.source_of(page)     # not in the catalog (new page): read it from the wiki
        if text is None:
            raise SourceError(f"{NAME} has no page called 「{page}」.")
        rec = parse_page(text, page)
        if not rec:
            raise SourceError(f"「{page}」 isn't a CD page (it may be a series, voice actor or label page).")
        return {"kind": "release", "series": None, "releases": [rec]}

    def build_catalog(self, cat, details=False, log=print, should_stop=lambda: False):
        build_catalog(self, cat, log=log, should_stop=should_stop)


# ================================================================ catalog builder

def build_catalog(src, cat, log=print, should_stop=lambda: False, delay=None):
    prog = cat.progress
    done = prog.setdefault("pages", {})       # page -> "cd" | "series" | "other" | "missing"
    fetch = lambda page: src.source_of(page, delay=delay, patient=True)

    def stop():
        if should_stop():
            cat.save()
            raise KeyboardInterrupt

    # ---- 1. which pages to read
    if not prog.get("todo"):
        log("pages", 0, 0, "reading the page list")
        h = src.fetch(SITE + "::cmd/list", delay=delay, patient=True)
        names = parse_page_list(h or "")
        if not names:
            raise SourceError(f"{NAME}'s page list came back empty.")
        skip = set()
        for n, index in enumerate(NOT_CD_INDEXES, 1):
            stop()
            log("pages", n, len(NOT_CD_INDEXES), f"skipping the pages linked from {index}")
            # the index pages link people, labels and genres; the CDs are linked one level further down
            skip |= set(page_links(fetch(index) or ""))
        prog["todo"] = [p for p in names if p not in skip and not META_PAGE.match(p)]
        prog["skipped"] = len(names) - len(prog["todo"])
        cat.save()
    todo = sorted((p for p in prog["todo"] if p not in done), key=priority(prog["todo"]))

    # ---- 2. read every page
    total = len(prog["todo"])
    for page in todo:
        stop()
        n = len(done) + 1
        if page in done:
            continue
        try:
            text = fetch(page)
        except SourceError as e:
            log("read", n, total, f"skipped 「{page}」: {e}")
            continue
        if text is None:
            done[page] = "missing"
        elif is_cd_page(text):
            try:
                rec = parse_page(text, page)
            except Exception as e:      # one odd page shouldn't stop the build
                log("read", n, total, f"couldn't read 「{page}」: {e}")
                done[page] = "other"
                continue
            rec["_detailed"] = True
            cat.put(page, rec, merge=False)
            done[page] = "cd"
            cast = "、".join(v["name"] for v in rec.get("voice_actors", [])[:3])
            log("read", n, total, f"「{rec['title']}」" + (f" · CV {cast}" if cast else ""))
        elif page.endswith("シリーズ"):
            titles, desc = parse_series_page(text)
            if titles:
                cat.series[page] = {"id": page, "name": re.sub(r"\s*シリーズ$", "", page), "description": desc,
                                    "titles": titles, "url": page_url(page)}
                done[page] = "series"
                log("read", n, total, f"series 「{page}」 ({len(titles)})")
            else:
                done[page] = "other"
        else:
            done[page] = "other"
        if n % 10 == 0:
            if n % 100 == 0:
                link_series(cat)    # so a stopped build's CDs already have their series
            cat.save()
    cat.save()

    # ---- 3. series names and order
    link_series(cat)
    cat.data["complete"] = True
    cat.save()
    log("done", 1, 1, f"{len(cat.records)} CDs, {len(cat.series)} series")


def priority(pages):
    """Sort key for the pages still to read: CDs that look like ones in the library first, then
    series pages, then the rest in the wiki's order."""
    from core import catalogs, db
    keys = set()
    try:
        for cd in db.list_cds():
            for t in (cd.get("title_jp"), cd.get("title")):
                k = catalogs.squash(t)
                if len(k) >= 4:
                    keys.add(k)
    except Exception:       # no library (tests, a fresh install)
        pass
    order = {p: i for i, p in enumerate(pages)}

    def key(page):
        k = catalogs.squash(page)
        mine = len(k) >= 4 and any(k in t or t in k for t in keys) if keys else False
        return (not mine, not page.endswith("シリーズ"), order.get(page, 0))
    return key


def link_series(cat):
    """Give each CD its series (from the series page that lists it) and its place in that list."""
    for sid, s in cat.series.items():
        for pos, page in enumerate(s.get("titles") or [], 1):
            rec = cat.get(page)
            if not rec:
                continue
            if not rec.get("series_id") or rec["series_id"] == sid:
                rec["series_id"], rec["series"] = sid, s["name"]
                rec.setdefault("series_jp", s["name"])
                if rec.get("series_order") is None:
                    rec["series_order"] = pos
    for rec in cat.records.values():
        if rec.get("series_id") and rec["series_id"] not in cat.series:
            name = re.sub(r"\s*シリーズ$", "", rec["series_id"])
            cat.series[rec["series_id"]] = {"id": rec["series_id"], "name": name, "description": None,
                                            "titles": [], "url": page_url(rec["series_id"])}
