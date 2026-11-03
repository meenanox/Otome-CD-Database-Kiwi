"""TEAM Entertainment (team-e.co.jp) importer.

The site is an old WordPress install without a JSON API, so this scrapes HTML:

    /titlelist/                    every series ("関連作品"), one page
    /titlelist/<slug>/             a series' discography (.cd_box_inner items)
    /<catalogue-no>/               a release page, e.g. /kdsd-00881/
    /?s=<query>                    site search (same item markup)

Release pages give: release date (.release_area), cover (.cd_img_box img),
series links (h5 rel=tag), artists "キャラ（CV.声優）" linking to
/artist/<romaji-slug>/, catalogue number, format icons (drama / character
song / album), story & staff (.main_text_box), store bonuses and the
tracklist (.cd_track_box).
"""
import re
import time
from urllib.parse import urljoin, urlparse, unquote, quote_plus

from bs4 import BeautifulSoup

from core import db
from .base import Source, SourceError
from .rukoji import clean

SITE = "https://www.team-e.co.jp"
LABEL = "TEAM Entertainment"
CV_RE = re.compile(r"^(.*?)[（(]\s*(?:CV|cv|ＣＶ)\s*[.:：．・\s]*\s*(.+?)\s*[）)]\s*$")
CATALOG_SLUG_RE = re.compile(r"^[a-z]{2,6}-?\d{3,6}[a-z]?$", re.I)
NOT_RELEASE = {"titlelist", "artist", "release", "information", "title", "banner", "music-downloads",
               "mintlip", "otoreco", "sp", "digrock", "company", "contact", "privacy-policy", "team-e"}


def romaji_from_slug(slug):
    """'/artist/ono-yuki/' -> 'Ono Yuki' (TEAM writes artist slugs in romaji)."""
    slug = unquote(slug or "").strip("/").split("/")[-1]
    if not slug or not re.fullmatch(r"[a-z0-9\-_.]+", slug, re.I):
        return None
    return " ".join(w.capitalize() for w in re.split(r"[-_]+", slug) if w)


def kind_from_icons(el):
    icons = {c for s in el.select(".format_icon") for c in s.get("class", []) if c.startswith("format_")}
    if "format_drama" in icons:
        return "Drama CD"
    if "format_charason" in icons:
        return "Character CD"
    if icons & {"format_album", "format_single", "format_download", "format_streaming"}:
        return "Music"
    return None


def parse_release(html_text, url, series_hint=None):
    soup = BeautifulSoup(html_text, "html.parser")
    box = soup.select_one(".products_box") or soup
    slug = urlparse(url).path.strip("/").split("/")[-1].lower()
    rec = {"source": "team-e", "source_id": slug, "source_url": f"{SITE}/{slug}/", "label": LABEL,
           "voice_actors": [], "tags": [], "tracks": [], "bonuses": [], "links": []}

    # title / series / artists
    text_box = box.select_one(".cd_text_box") or box
    h3 = text_box.find("h3")
    if h3:
        for s in h3.select(".product-title"):
            s.extract()
        rec["title"] = clean(h3.get_text())
    if not rec.get("title"):
        rec["title"] = clean((soup.title.get_text() if soup.title else slug).split("–")[0])
    rec["title_jp"] = rec["title"]

    series = []
    h5 = text_box.find("h5")
    if h5:
        for a in h5.find_all("a"):
            sslug = urlparse(a.get("href", "")).path.strip("/").split("/")[-1]
            series.append((sslug, clean(a.get_text())))
    if series:
        pick = next((s for s in series if series_hint and s[0] == series_hint[0]), series[0])
        rec["series"] = pick[1]
        rec["series_slug"] = pick[0]

    h4 = text_box.find("h4")
    if h4:
        for a in h4.find_all("a"):
            text = clean(a.get_text())
            m = CV_RE.match(text)
            romaji = romaji_from_slug(a.get("href"))
            if m:
                rec["voice_actors"].append({"name": romaji or m.group(2), "name_jp": m.group(2),
                                            "character": m.group(1).strip() or None})
            elif text:
                rec["voice_actors"].append({"name": romaji or text, "name_jp": text, "character": None})

    rec["cd_type"] = kind_from_icons(text_box)

    # date / catalogue
    rel = box.select_one(".release_area")
    if rel:
        m = re.search(r"(\d{4})[./年-](\d{1,2})[./月-](\d{1,2})", rel.get_text())
        if m:
            rec["release_date"] = f"{m.group(1)}-{int(m.group(2)):02d}-{int(m.group(3)):02d}"
    for sp in box.select(".date_cd_box span"):
        t = clean(sp.get_text())
        if CATALOG_SLUG_RE.match(t):
            rec["catalog_no"] = t.upper()
            break
    if not rec.get("catalog_no") and CATALOG_SLUG_RE.match(slug):
        rec["catalog_no"] = slug.upper()

    img = box.select_one(".cd_img_box img")
    if img and img.get("src"):
        rec["cover_url"] = urljoin(SITE, img["src"])

    # story, staff, bonuses
    main = box.select_one(".main_text_box")
    catch = box.select_one(".catchcopy_text")
    story, staff_lines = [], []
    if main:
        for camp in main.select(".campaign"):
            camp.extract()
        lines = []
        for p in main.find_all("p"):
            for br in p.find_all("br"):
                br.replace_with("\n")
            lines += [clean(l) for l in p.get_text().split("\n")]
            lines.append("")
        section = "intro"
        group = None
        for line in lines:
            head = re.fullmatch(r"【(.+?)】", line)
            is_section = head and (section != "bonus" or head.group(1) in ("あらすじ", "Staff", "STAFF", "スタッフ"))
            if is_section:
                key = head.group(1)
                if "あらすじ" in key or "ストーリー" in key:
                    section = "story"
                elif key.lower() in ("staff", "スタッフ"):
                    section = "staff"
                elif "特典" in key:
                    section = "bonus"
                else:
                    section = "other"
                continue
            if section == "bonus":
                if head:
                    group = {"store": head.group(1), "items": []}
                    rec["bonuses"].append(group)
                    continue
                if not line or re.fullmatch(r"[—\-－ー─━=＝]+", line) or line.startswith(("※", "http", "▼", "bit.ly")):
                    continue
                if "特典" in line:
                    if group is None:
                        group = {"store": None, "items": []}
                        rec["bonuses"].append(group)
                    group["items"].append(line)
            elif section in ("intro", "story"):
                if line:
                    story.append((section, line))
                elif story and story[-1][1] != "":
                    story.append((section, ""))
            elif section == "staff" and line:
                staff_lines.append(line)
        story_only = [l for s, l in story if s == "story"]
        chosen = story_only or [l for _, l in story]
        text = "\n".join(chosen).strip()
        text = re.sub(r"\n{3,}", "\n\n", text)
        if catch and not story_only:
            text = clean(catch.get_text()) + ("\n\n" + text if text else "")
        if text:
            rec["synopsis"] = text
        staff = " ／ ".join(staff_lines)
        for field, keys in (("illustrator", "イラスト|ジャケットイラスト|キャラクターデザイン"),
                            ("scenario", "シナリオ|脚本")):
            m = re.search(rf"(?:{keys})\s*[：:]\s*([^／/\n]+)", staff)
            if m:
                rec[field] = m.group(1).strip()

    # tracklist: numbers live in <span class="txt_orange">01.</span>
    tbox = box.select_one(".cd_track_box")
    if tbox:
        for au in tbox.find_all("audio"):
            au.extract()
        for sp in tbox.select(".txt_orange"):
            if re.fullmatch(r"\s*\d{1,3}\s*[.．]?\s*", sp.get_text()):
                sp.replace_with("\n§TRACK§")
        for br in tbox.find_all("br"):
            br.replace_with("\n")
        raw = tbox.get_text()
        parts = raw.split("§TRACK§")[1:] if "§TRACK§" in raw else raw.split("\n")
        n = 0
        for part in parts:
            t = clean(part.replace("\n", " "))
            if not t:
                continue
            n += 1
            m = re.search(r"[（(](\d{1,3}:\d{2})[）)]\s*$", t)
            rec["tracks"].append({"no": n, "title": t[:m.start()].strip() if m else t,
                                  "duration": m.group(1) if m else None})

    # shop + official links
    seen = set()
    for a in box.select(".ec_banner a, .link_text_box a"):
        href = a.get("href") or ""
        if href.startswith("//"):
            href = "https:" + href
        if not href.startswith("http") or href in seen:
            continue
        seen.add(href)
        label = clean(a.get_text()) or (a.get("class") or [""])[-1].replace("shop_banner", "").strip().capitalize() \
            or urlparse(href).netloc
        if "amazon" in href:
            label = "Amazon"
        elif "animate" in href:
            label = "Animate"
        rec["links"].append({"label": label, "url": href, "note": None})

    rec["series_order"] = kanji_order(rec["title"])
    return {k: v for k, v in rec.items() if v not in (None, "")}


KANJI = {"〇": 0, "零": 0, "一": 1, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}


def kanji_number(s):
    if s.isdigit():
        return int(s)
    s = s.translate(str.maketrans("０１２３４５６７８９", "0123456789"))
    if s.isdigit():
        return int(s)
    total, cur = 0, 0
    for ch in s:
        if ch in KANJI:
            cur = KANJI[ch]
        elif ch == "十":
            total += (cur or 1) * 10
            cur = 0
        elif ch == "百":
            total += (cur or 1) * 100
            cur = 0
        else:
            return None
    return total + cur


def kanji_order(title):
    m = re.search(r"第\s*([0-9０-９〇零一二三四五六七八九十百]+)\s*(?:巻|弾|話|章|夜|幕|期)", title or "")
    if m:
        return kanji_number(m.group(1))
    m = re.search(r"(?:vol|volume|case|no|disc|track)\s*\.?\s*(\d+)", title or "", re.I)
    return float(m.group(1)) if m else None


def parse_list_items(html_text):
    """Release links from a series page or search results, with list-level kind."""
    soup = BeautifulSoup(html_text, "html.parser")
    out = []
    for item in soup.select(".cd_box_inner"):
        a = item.select_one("h3 a") or item.find("a")
        if not a or not a.get("href"):
            continue
        slug = urlparse(a["href"]).path.strip("/").split("/")[-1]
        if not slug or slug in NOT_RELEASE:
            continue
        out.append({"url": urljoin(SITE, a["href"]), "slug": slug.lower(), "title": clean(a.get_text()),
                    "kind": kind_from_icons(item)})
    return out


class TeamEntertainmentSource(Source):
    key = "team-e"
    name = "TEAM Entertainment"
    homepage = SITE + "/titlelist/"
    description = "Official TEAM Entertainment catalogue (Otomate Records, MintLip, Astre…)."
    supports = ("series", "url", "search")
    delay = 0.35            # be polite between page fetches
    quick_search = False

    def __init__(self):
        super().__init__()
        self._series = None

    def page(self, path_or_url):
        url = path_or_url if path_or_url.startswith("http") else SITE + path_or_url
        r = self.get(url)
        r.encoding = r.apparent_encoding if not r.encoding or r.encoding.lower() == "iso-8859-1" else r.encoding
        return r.text

    def all_series(self):
        if self._series is None:
            soup = BeautifulSoup(self.page("/titlelist/"), "html.parser")
            seen, out = set(), []
            for a in soup.select("a[href*='/titlelist/']"):
                path = urlparse(a["href"]).path.strip("/").split("/")
                if len(path) != 2 or path[0] != "titlelist":
                    continue
                slug = unquote(path[1])
                name = clean(a.get_text())
                if not name or slug in seen:
                    continue
                seen.add(slug)
                out.append({"id": slug, "name": name, "name_jp": None, "count": None,
                            "url": f"{SITE}/titlelist/{path[1]}/", "source": self.key})
            self._series = out
        return self._series

    def fetch_release(self, url, series_hint=None):
        time.sleep(self.delay)
        return parse_release(self.page(url), url, series_hint)

    def _releases(self, items, series_hint=None, limit=None):
        records, seen = [], set()
        for it in items:
            if it["slug"] in seen:
                continue
            seen.add(it["slug"])
            if limit and len(records) >= limit:
                break
            rec = self.fetch_release(it["url"], series_hint)
            rec.setdefault("cd_type", it.get("kind"))
            records.append(rec)
        return records

    # --- public API ---------------------------------------------------------
    def handles_url(self, url):
        return "team-e.co.jp" in (urlparse(url).netloc or "")

    def search(self, query, releases=True):
        q = db.norm(query)      # ～ = ~, dashes and spaces ignored
        series = [s for s in self.all_series()
                  if q and (q in db.norm(s["name"]) or q in db.norm(s["id"]))]
        if not releases:
            return {"series": series[:30], "releases": []}
        items = [i for i in parse_list_items(self.page(f"/?s={quote_plus(query)}")) if i["kind"] != "Music"]
        return {"series": series[:30], "releases": self._releases(items, limit=12)}

    def series_releases(self, series_id):
        slug = series_id
        info = next((s for s in self.all_series() if s["id"] == slug), None) or \
            {"id": slug, "name": slug, "url": f"{SITE}/titlelist/{quote_plus(slug)}/", "source": self.key}
        items, seen_first = [], set()
        for n in range(1, 11):
            path = f"/titlelist/{quote_plus(slug)}/" + (f"page/{n}/" if n > 1 else "")
            try:
                batch = parse_list_items(self.page(path))
            except SourceError:
                break
            new = [i for i in batch if i["slug"] not in seen_first]
            if not new:
                break
            seen_first.update(i["slug"] for i in new)
            items += new
        records = self._releases(items, series_hint=(slug, info["name"]))
        records.sort(key=lambda r: (r.get("series_order") is None, r.get("series_order") or 0,
                                    r.get("release_date") or "", r["title"]))
        info = dict(info, count=len(records))
        return info, records

    def fetch_url(self, url):
        path = unquote(urlparse(url).path).strip("/").split("/")
        if len(path) >= 2 and path[0] == "titlelist":
            info, records = self.series_releases(path[1])
            return {"kind": "series", "series": info, "releases": records}
        if len(path) == 1 and path[0] and path[0] not in NOT_RELEASE:
            return {"kind": "release", "series": None, "releases": [self.fetch_release(url)]}
        raise SourceError("Paste a TEAM Entertainment release page (e.g. team-e.co.jp/kdsd-00881/) "
                          "or a series page (team-e.co.jp/titlelist/…/).")
