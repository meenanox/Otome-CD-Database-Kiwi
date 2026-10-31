"""DLsite (dlsite.com) importer.

DLsite sells voice / drama-CD downloads on several storefronts (girls = 女性向け,
bl = BL, maniax = R18 general, home = all-ages). Every work has a product code
(RJ01234567, older ones RJ123456) that is the same on every storefront, so the
code is the identity we import and match on:

    /<site>/api/=/product.json?workno=RJ…     one work as JSON (works from any storefront)
    /<site>/work/=/product_id/RJ….html        its page: description, cast, tracklist
    /<site>/fsr/=/language/jp/keyword/…       search results (HTML)
    /<site>/fsr/=/language/jp/title_id/SRI…   every work in a series

The record's catalog_no is the product code, so a folder named after the code,
a link to the product page or the same work imported from another site all find
this CD (see db.find_existing).
"""
import html
import re
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import quote_plus, urlparse

from bs4 import BeautifulSoup

from .base import Source, SourceError

SITE = "https://www.dlsite.com"
SITES = ("girls", "bl")             # storefronts searched for drama CDs and voice works
ALL_SITES = SITES + ("maniax", "home")
AUDIO_TYPES = {"SOU", "MUS"}        # ボイス・ASMR, 音楽 — everything else (manga, games…) isn't a CD
CODE_RE = re.compile(r"(?<![A-Za-z0-9])((?:RJ|RE|BJ|VJ)\d{6,8})(?!\d)", re.I)
SERIES_RE = re.compile(r"(?<![A-Za-z0-9])(SRI\d{6,12})(?!\d)", re.I)
MAX_SEARCH = 20


def find_codes(text):
    """Every DLsite product code in some text (a folder name, a URL…), upper-cased and in order."""
    seen = []
    for m in CODE_RE.finditer(text or ""):
        code = m.group(1).upper()
        if code not in seen:
            seen.append(code)
    return seen


def clean(s):
    """Unescaped, single-spaced and NFC: pages mix composed ジ with シ + combining mark."""
    return re.sub(r"[ \t　]+", " ", unicodedata.normalize("NFC", html.unescape(s or ""))).strip()


def work_url(code, site="girls"):
    return f"{SITE}/{site}/work/=/product_id/{code}.html"


def cover_url(work):
    img = work.get("image_main") or {}
    url = img.get("url") or work.get("image_thumb")
    return ("https:" + url) if url and url.startswith("//") else url


# ---------------------------------------------------------------- parsing

def parse_page(page_html):
    """Description, cast with characters, and tracklist from a product page."""
    soup = BeautifulSoup(page_html or "", "html.parser")
    out = {"synopsis": None, "cast": {}, "tracks": []}
    for block in soup.select(".work_parts"):
        head = block.select_one(".work_parts_heading")
        area = block.select_one(".work_parts_area")
        if not area:
            continue
        title = clean(head.get_text()) if head else ""
        if "type_tracklist" in (block.get("class") or []):
            for item in area.select(".work_tracklist_item"):
                name = item.select_one(".title")
                time = item.select_one(".time")
                if name and clean(name.get_text()):
                    out["tracks"].append({"no": len(out["tracks"]) + 1, "title": clean(name.get_text()),
                                          "duration": clean(time.get_text()) if time else None})
        elif title == "作品内容" and not out["synopsis"]:
            for br in area.find_all("br"):
                br.replace_with("\n")
            text = re.sub(r"\n{3,}", "\n\n", area.get_text())
            out["synopsis"] = "\n".join(l.strip() for l in text.splitlines()).strip() or None
        elif "キャスト" in title or "出演" in title:
            for br in area.find_all("br"):
                br.replace_with("\n")
            for line in area.get_text().splitlines():
                m = re.match(r"^\s*([^:：\n]{1,40})[:：]\s*(.+?)\s*$", line)
                if m and not re.match(r"(?:企画|シナリオ|脚本|原画|イラスト|キャラクターデザイン|音楽|制作|収録|編集|ミックス|録音|スタッフ)", m.group(1)):
                    out["cast"][clean(m.group(2))] = clean(m.group(1))
    return out


def parse_work(work, page=None):
    """One product.json entry (+ optional parsed product page) → a normalised record."""
    code = work.get("workno") or work.get("product_id")
    if not code:
        raise SourceError("That DLsite answer had no product code.")
    site = work.get("site_id") or "girls"
    creators = work.get("creaters") or {}
    names = lambda key: [clean(p["name"]) for p in creators.get(key) or [] if p.get("name")]
    page = page or {}
    cast = page.get("cast") or {}
    title = clean(work.get("work_name") or work.get("product_name"))
    rec = {"source": "dlsite", "source_id": code, "source_url": work_url(code, site),
           "title": title, "title_jp": title, "catalog_no": code,
           "label": clean(work.get("maker_name")) or None,
           "series": clean(work.get("title_name")) or None, "series_id": work.get("title_id") and f"{site}:{work['title_id']}",
           "release_date": (work.get("regist_date") or "")[:10] or None,
           "scenario": " / ".join(names("scenario_by")) or None,
           "illustrator": " / ".join(names("illust_by")) or None,
           "synopsis": page.get("synopsis") or clean(work.get("intro_s")) or None,
           "tracks": page.get("tracks") or [], "bonuses": [], "tags": [],
           "cover_url": cover_url(work), "links": [{"label": "DLsite", "url": work_url(code, site), "note": code}]}
    if work.get("title_volumn"):
        try:
            rec["series_order"] = float(work["title_volumn"])
        except (TypeError, ValueError):
            pass
    rec["voice_actors"] = [{"name": n, "name_jp": n, "character": cast.get(n)} for n in names("voice_by")]
    is_bl = bool(work.get("is_bl")) or site == "bl"
    drama = bool(work.get("is_drama_work")) or "ドラマ" in title
    rec["cd_type"] = "Drama CD" if drama else "Situation CD"
    if work.get("work_type") == "MUS":
        rec["cd_type"] = "Music CD"
    rec["tags"].append("BL" if is_bl else "Otome")
    rec["tags"].append("All-Ages" if work.get("age_category") == 1 else "Adult")
    return {k: v for k, v in rec.items() if v not in (None, "", [])}


# ---------------------------------------------------------------- source

class DLsiteSource(Source):
    key = "dlsite"
    name = "DLsite"
    homepage = SITE + "/girls/"
    description = "DLsite voice works and drama CDs (女性向け and BL stores). Identified by product code " \
                  "(RJ…), so a code in a link or folder name finds the CD."
    supports = ("search", "url", "series")
    quick_search = False        # a search fetches the page of every hit

    def __init__(self):
        super().__init__()
        self.http.cookies.set("adultchecked", "1", domain=".dlsite.com")    # skip the age gate for R18 pages
        self.http.headers["Accept-Language"] = "ja,en;q=0.8"

    def handles_url(self, url):
        return "dlsite.com" in (urlparse(url).netloc or url).lower()

    # --- fetching ------------------------------------------------------------
    def _json(self, url):
        try:
            return self.get(url).json()
        except ValueError as e:
            raise SourceError("DLsite didn't answer with data (it may be blocking requests).") from e

    def work(self, code, with_page=True):
        """Full record for one product code."""
        data = self._json(f"{SITE}/girls/api/=/product.json?workno={code}")
        if not data:
            raise SourceError(f"DLsite has no work {code}.")
        w = data[0]
        if w.get("work_type") not in AUDIO_TYPES:
            raise SourceError(f"{code} is {w.get('work_type_string') or w.get('work_type')}, not an audio work.")
        page = None
        if with_page:
            try:
                page = parse_page(self.get(work_url(code, w.get("site_id") or "girls")).text)
            except SourceError:
                page = None     # the API alone still makes a usable record
        return parse_work(w, page)

    def _listing(self, site, path):
        html_text = self.get(f"{SITE}/{site}/fsr/=/language/jp/{path}").text
        return list(dict.fromkeys(m.upper() for m in re.findall(r'data-list_item_product_id="([A-Za-z]{2}\d+)"', html_text)))

    def _works(self, codes):
        with ThreadPoolExecutor(max_workers=4) as pool:
            def one(code):
                try:
                    return self.work(code)
                except SourceError:
                    return None     # a non-audio hit or one failed page shouldn't sink the list
            return [r for r in pool.map(one, codes) if r]

    # --- Source API ----------------------------------------------------------
    def search(self, query, releases=True):
        query = (query or "").strip()
        codes = find_codes(query)
        if not codes:
            # '+' not '%20': DLsite's firewall answers 403 for an encoded space in the path
            path = f"keyword/{quote_plus(query)}/work_type_category%5B0%5D/audio/per_page/{MAX_SEARCH}"
            for site in SITES:
                codes += [c for c in self._listing(site, path) if c not in codes]
        recs = self._works(codes[:MAX_SEARCH])
        series = {}
        for r in recs:
            if r.get("series_id") and r["series_id"] not in series:
                series[r["series_id"]] = {"id": r["series_id"], "name": r["series"], "name_jp": r["series"],
                                          "count": None, "url": None, "source": self.key}
        return {"series": list(series.values()), "releases": recs if releases else []}

    def series_releases(self, series_id):
        site, _, title_id = str(series_id).partition(":")
        if not title_id or not SERIES_RE.fullmatch(title_id) or site not in ALL_SITES:
            raise SourceError("That isn't a DLsite series id.")
        codes = self._listing(site, f"title_id/{title_id}/order/release/per_page/100")
        recs = self._works(codes)
        recs.sort(key=lambda r: (r.get("series_order") is None, r.get("series_order") or 0,
                                 r.get("release_date") or "", r.get("title") or ""))
        name = next((r["series"] for r in recs if r.get("series")), title_id)
        return {"id": series_id, "name": name, "count": len(recs), "source": self.key}, recs

    def fetch_url(self, url):
        series = SERIES_RE.search(url)
        parsed = urlparse(url if "//" in url else "//" + url)
        site = next((p for p in parsed.path.split("/") if p in ALL_SITES), "girls")
        if series and "/title_id/" in url:
            info, recs = self.series_releases(f"{site}:{series.group(1).upper()}")
            return {"kind": "series", "series": info, "releases": recs}
        codes = find_codes(url)
        if not codes:
            raise SourceError("Paste a DLsite work link (…/work/=/product_id/RJ….html) or a series link.")
        return {"kind": "release", "series": None, "releases": [self.work(codes[0])]}

    def check(self):
        self.get(f"{SITE}/girls/api/=/product.json?workno=RJ01000419", timeout=15)
        return "Site answered"
