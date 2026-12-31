"""rukojiDB (rukoji.com) importer.

rukoji.com runs on WordPress, so instead of scraping pages we use its public
REST API:

    /wp-json/wp/v2/tags?search=...        series / VA / label tags
    /wp-json/wp/v2/posts?tags=<id>        every release in a series
    /wp-json/wp/v2/posts?slug=<slug>      a single release
    /wp-json/wp/v2/categories             [ Otome R18 ] / [ Otome SFW ] / [ BL ] ...

Tag names carry a prefix ("Series: ", "VA: ", "Label: ", "Scenario: ",
"Illust: ") and their description starts with the Japanese name.
Each post's rendered content holds the "CD Info" block, cast, tracklist,
bonuses, external links and story, which parse_post() reads.
"""
import html
import re
from datetime import datetime
from urllib.parse import urlparse, unquote

from bs4 import BeautifulSoup

from .base import Source, SourceError, audio_bonus_groups

SITE = "https://rukoji.com"
API = SITE + "/wp-json/wp/v2"
POST_FIELDS = "id,slug,link,title,date,modified,tags,categories,content"

# rukoji category slug -> our content tag
CATEGORY_TAGS = {
    "cat-otome": "Adult", "download": "Adult",
    "cat-otome-sfw": "All-Ages", "download-sfw": "All-Ages",
    "cat-boyslove": "BL", "bl-download": "BL",
}
AGE_TAGS = [
    (re.compile(r"all\s*ages|全年齢|sfw", re.I), "All-Ages"),
    (re.compile(r"r-?18|18\+|adult|成人", re.I), "Adult"),
]
TAG_PREFIXES = {"series": "series", "va": "va", "label": "label",
                "scenario": "scenario", "illust": "illust", "illustration": "illust"}
CATALOG_RE = re.compile(r"\b([A-Z]{2,6})\s*-\s*(\d{3,6}[A-Z]?)\b")
NAV_LINK = re.compile(r"^(?:<<|«)|(?:>>|»)$|^(?:previous|next|prev)\b", re.I)
DURATION_RE = re.compile(r"[\(（]\s*(\d{1,3}:\d{2}(?::\d{2})?)\s*[\)）]\s*$")
DATE_FORMATS = ("%B %d, %Y", "%b %d, %Y", "%Y/%m/%d", "%Y-%m-%d", "%d/%m/%Y", "%Y.%m.%d",
                "%B %Y", "%Y年%m月%d日")


def clean(s):
    s = re.sub(r"\s+", " ", html.unescape(s or "")).strip()
    return re.sub(r"\s+([)）\]】])", r"\1", s)


def parse_date(text):
    t = clean(text).replace("Sept ", "Sep ")
    t = re.sub(r"(\d)(st|nd|rd|th)", r"\1", t)
    for fmt in DATE_FORMATS:
        try:
            return datetime.strptime(t, fmt).strftime("%Y-%m-%d")
        except ValueError:
            pass
    m = re.search(r"(\d{4})", t)
    return m.group(1) if m else None


def split_tag(name):
    """'VA: Nakai Kazuya' -> ('va', 'Nakai Kazuya')"""
    name = clean(name)
    if ":" in name:
        prefix, rest = name.split(":", 1)
        kind = TAG_PREFIXES.get(prefix.strip().lower())
        if kind:
            return kind, rest.strip()
    return None, name


def jp_from_description(desc):
    """Tag descriptions start with the Japanese name: '中井和哉\\r\\n<a ...' or '山田シロ / <a ...'

    Some VA tags add other names: '小野友樹 | Aliases: Hiiragi Santa (柊三太)', or carry only
    'Also known as: …' with no Japanese name at all.
    """
    if not desc:
        return None
    first = re.split(r"\r?\n|<", html.unescape(desc), 1)[0]
    first = re.split(r"\s*\|\s*", first.split(" / ")[0])[0].strip()
    if re.match(r"(also known as|aliases?)\s*:", first, re.I):
        return None
    first = re.sub(r"\s*シリーズ$", "", first)
    return first or None


def series_order(slug, title):
    m = re.search(r"(?:case|vol|volume|no|#|disc|part|ep|episode|第)\s*\.?\s*(\d+(?:\.\d+)?)", title or "", re.I)
    if m:
        return float(m.group(1))
    m = re.search(r"(\d+)$", slug or "")
    return float(m.group(1)) if m else None


# ---------------------------------------------------------------- parsing

def _label_pairs(soup):
    """CD Info rows: <div><p>Release:</p></div><div><p>value</p></div>"""
    pairs = {}
    for p in soup.find_all("p"):
        label = clean(p.get_text())
        if not label.endswith(":") or len(label) > 24:
            continue
        col = p.find_parent("div")
        nxt = col.find_next_sibling("div") if col else None
        if not nxt:
            continue
        pairs[label[:-1].strip().lower()] = nxt
    return pairs


def _sections(soup):
    """Blocks headed by 'Cast:' / 'Tracklist:' / 'Bonuses:' / 'External links:' / 'Comments:'."""
    out = {}
    for el in soup.find_all(["h2", "h3", "p", "strong"]):
        text = clean(el.get_text())
        if not text.endswith(":") or len(text) > 30:
            continue
        key = text[:-1].strip().lower()
        if key not in ("cast", "tracklist", "bonuses", "external links", "comments"):
            continue
        block = el.find_parent("div")
        if block and key not in out:
            out[key] = block
    return out


def _after_hr(block):
    """Children of a section block after its <hr>."""
    hr = block.find("hr")
    nodes = list(hr.find_next_siblings()) if hr else list(block.children)
    return [n for n in nodes if getattr(n, "name", None)]


def parse_post(post, tagmap=None, catmap=None):
    """Turn one WordPress post (JSON) into a normalised record."""
    tagmap = tagmap or {}
    catmap = catmap or {}
    content = (post.get("content") or {}).get("rendered") or ""
    content = re.sub(r"^\s*<\?xml[^>]*\?>", "", content)
    soup = BeautifulSoup(content, "html.parser")
    rec = {
        "source": "rukoji",
        "source_id": str(post.get("id")),
        "source_url": post.get("link") or f"{SITE}/posts/{post.get('slug')}/",
        "title": clean((post.get("title") or {}).get("rendered")),
        "voice_actors": [], "tags": [], "tracks": [], "bonuses": [], "links": [],
    }

    # --- taxonomy tags (authoritative for names) -------------------------
    va_names, va_jp = [], {}
    for tid in post.get("tags") or []:
        t = tagmap.get(tid)
        if not t:
            continue
        kind, name = split_tag(t.get("name"))
        jp = jp_from_description(t.get("description"))
        if kind == "series":
            rec["series"], rec["series_jp"] = name, jp
        elif kind == "label":
            rec["label"] = name
        elif kind == "va":
            va_names.append(name)
            va_jp[name] = jp
        elif kind == "scenario":
            rec["scenario"] = name
        elif kind == "illust":
            rec["illustrator"] = name
    for cid in post.get("categories") or []:
        tag = CATEGORY_TAGS.get((catmap.get(cid) or {}).get("slug"))
        if tag and tag not in rec["tags"]:
            rec["tags"].append(tag)

    # Fallback: the tag line is also rendered inside the content.
    if not tagmap:
        for a in soup.find_all("a", rel="tag"):
            kind, name = split_tag(a.get_text())
            if kind == "series":
                rec.setdefault("series", name)
            elif kind == "label":
                rec.setdefault("label", name)
            elif kind == "va" and name not in va_names:
                va_names.append(name)
            elif kind == "scenario":
                rec.setdefault("scenario", name)
            elif kind == "illust":
                rec.setdefault("illustrator", name)

    # --- CD Info block ---------------------------------------------------
    info = _label_pairs(soup)

    def val(*keys):
        for k in keys:
            if k in info:
                return clean(info[k].get_text(" "))
        return None

    if val("release", "release date"):
        rec["release_date"] = parse_date(val("release", "release date"))
    rec["title_jp"] = val("alt name", "japanese title", "original title")
    rec["catalog_no"] = val("p/n", "catalog", "catalog number")
    rec["cd_type"] = val("category", "type")
    rec.setdefault("label", val("label"))
    rec.setdefault("scenario", val("scenario"))
    rec.setdefault("illustrator", val("illustration", "illustrator", "illust"))
    age = val("age", "rating")
    if age:
        for rx, tag in AGE_TAGS:
            if rx.search(age) and tag not in rec["tags"]:
                rec["tags"].append(tag)
    if not rec.get("series"):
        h = soup.find(lambda t: t.name in ("h2", "h3") and clean(t.get_text()).lower() == "series")
        if h:
            a = h.find_next("a")
            if a and not NAV_LINK.search(clean(a.get_text())):   # "<< Previous" / "Next >>" aren't a series
                rec["series"] = clean(a.get_text())

    img = soup.find("img")
    if img and img.get("src"):
        rec["cover_url"] = img["src"]

    # --- sections ----------------------------------------------------------
    sec = _sections(soup)
    cast_chars = {}
    if "cast" in sec:
        for p in _after_hr(sec["cast"]):
            line = clean(p.get_text(" "))
            if not line:
                continue
            if " / " in line:
                char, va = line.rsplit(" / ", 1)
                cast_chars[va.strip()] = char.strip()
            else:
                cast_chars.setdefault(line, None)
                if not va_names and line not in va_names:
                    va_names.append(line)
    for name in va_names:
        rec["voice_actors"].append({"name": name, "name_jp": va_jp.get(name),
                                    "character": cast_chars.get(name)})

    if "tracklist" in sec:
        for i, li in enumerate(sec["tracklist"].find_all("li"), 1):
            text = clean(li.get_text(" "))
            m = DURATION_RE.search(text)
            rec["tracks"].append({"no": i,
                                  "title": DURATION_RE.sub("", text).strip(),
                                  "duration": m.group(1) if m else None})

    if "bonuses" in sec:
        group = None
        for el in _after_hr(sec["bonuses"]):
            if el.name in ("ol", "ul"):
                items = [clean(li.get_text(" ")) for li in el.find_all("li")]
                if group is None:
                    group = {"store": None, "items": []}
                    rec["bonuses"].append(group)
                group["items"] += [i for i in items if i]
                continue
            text = clean(el.get_text(" "))
            if not text:
                continue
            if el.find(["mark", "strong"]):          # store heading, e.g. "Animate"
                group = {"store": text, "items": []}
                rec["bonuses"].append(group)
            else:
                if group is None:
                    group = {"store": None, "items": []}
                    rec["bonuses"].append(group)
                group["items"].append(text)

    if "external links" in sec:
        for li in sec["external links"].find_all("li"):
            a = li.find("a")
            if not a or not a.get("href"):
                continue
            label = clean(a.get_text())
            note = clean(li.get_text(" ").replace(a.get_text(), "", 1)).strip(" ()")
            rec["links"].append({"label": label, "url": a["href"], "note": note or None})

    if "comments" in sec:
        text = clean(sec["comments"].get_text(" "))
        if not rec.get("catalog_no"):
            m = CATALOG_RE.search(text)
            if m:
                rec["catalog_no"] = f"{m.group(1)}-{m.group(2)}"
        m = re.search(r"JAN\s*:?\s*(\d{8,13})", text)
        if m:
            rec["jan"] = m.group(1)
    if rec.get("catalog_no"):
        rec["catalog_no"] = re.sub(r"\s*-\s*", "-", rec["catalog_no"])

    for div_id, field in (("story", "synopsis"), ("chara-intro", "characters")):
        box = soup.find(id=div_id)
        if not box:
            continue
        parts = []
        for p in box.find_all("p"):
            t = p.get_text("\n").strip()
            if not t or t.endswith(":") or t.startswith("No English translation"):
                continue
            parts.append(html.unescape(t))
        if parts:
            rec[field] = "\n\n".join(parts)

    rec["series_order"] = series_order(post.get("slug"), rec["title"])
    rec["bonuses"] = audio_bonus_groups(rec["bonuses"])     # the drama CDs, not the bromides beside them
    if rec.get("title_jp") and rec["title_jp"] != rec.get("title"):
        rec["title_romaji"], rec["title"] = rec.get("title"), rec["title_jp"]
    return {k: v for k, v in rec.items() if v not in (None, "")}


# ---------------------------------------------------------------- source

_MONTHS = r"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*"
_LIST_TITLE = re.compile(r"^\W*(?:[\w ]{0,25})?\b(?:cds?|releases?|drama)\b[^\r\n]{0,30}[–—-]\s*"
                         + _MONTHS + r"\.?\s+\d{4}\W*$", re.I)


def is_release_list(rec):
    """A blog post that lists a month's releases ("Drama CDs – June 2025"), not one CD's page."""
    title = (rec.get("title") or "").strip()
    if _LIST_TITLE.match(title):
        return True
    return not (rec.get("cd_type") or rec.get("voice_actors") or rec.get("catalog_no"))

class RukojiSource(Source):
    key = "rukoji"
    name = "rukoji.com"
    homepage = SITE
    description = "rukojiDB — otome, situation & BL drama CDs (via its WordPress API)."
    supports = ("series", "url", "search")

    def __init__(self):
        super().__init__()
        self._cats = None

    def api(self, path, **params):
        return self.get(f"{API}/{path}", params=params)

    def categories(self):
        if self._cats is None:
            try:
                rows = self.api("categories", per_page=100, _fields="id,name,slug").json()
                self._cats = {c["id"]: c for c in rows}
            except SourceError:
                self._cats = {}
        return self._cats

    def tags_by_id(self, ids):
        ids = sorted({i for i in ids if i})
        out = {}
        for i in range(0, len(ids), 100):
            chunk = ids[i:i + 100]
            rows = self.api("tags", include=",".join(map(str, chunk)), per_page=100,
                            _fields="id,name,slug,description").json()
            out.update({t["id"]: t for t in rows})
        return out

    def _records(self, posts):
        tagmap = self.tags_by_id([t for p in posts for t in p.get("tags") or []])
        cats = self.categories()
        return [parse_post(p, tagmap, cats) for p in posts]

    def check(self):
        self.get(f"{API}/categories", params={"per_page": 1, "_fields": "id"}, timeout=15)
        return "API answered"

    @staticmethod
    def _series_info(tag):
        _, name = split_tag(tag["name"])
        return {"id": str(tag["id"]), "name": name, "name_jp": jp_from_description(tag.get("description")),
                "count": tag.get("count"), "url": tag.get("link") or f"{SITE}/tag/{tag['slug']}/",
                "source": "rukoji"}

    # --- public API ---------------------------------------------------------
    def handles_url(self, url):
        return "rukoji.com" in (urlparse(url).netloc or "")

    def search(self, query, releases=True):
        query = query.strip()
        tags = self.api("tags", search=query, per_page=50,
                        _fields="id,name,slug,count,description,link").json()
        series = [self._series_info(t) for t in tags
                  if split_tag(t["name"])[0] == "series" and t.get("count")]
        if not releases:
            return {"series": series, "releases": []}
        posts = self.api("posts", search=query, per_page=20, _fields=POST_FIELDS).json()
        return {"series": series, "releases": [r for r in self._records(posts) if not is_release_list(r)]}

    def series_releases(self, series_id):
        tag = self.api(f"tags/{series_id}", _fields="id,name,slug,count,description,link").json()
        posts, page = [], 1
        while True:
            r = self.api("posts", tags=series_id, per_page=100, page=page, _fields=POST_FIELDS)
            posts += r.json()
            if page >= int(r.headers.get("X-WP-TotalPages", "1") or 1):
                break
            page += 1
        records = [r for r in self._records(posts) if not is_release_list(r)]
        records.sort(key=lambda r: (r.get("series_order") is None, r.get("series_order") or 0,
                                    r.get("release_date") or "", r["title"]))
        return self._series_info(tag), records

    def changed_since(self, since, max_pages=10):
        """Releases posted or edited on rukoji after `since` (the site's own clock, "YYYY-MM-DDTHH:MM:SS").
        Oldest first, so when there are more than max_pages*100 the rest follow on the next check.
        Notices, guides and monthly release lists are left out. Returns
        {"records", "posted": {source_id: True if first posted after since}, "newest", "total", "truncated"}."""
        posts, page, pages, total = [], 1, 1, 0
        while True:
            r = self.api("posts", modified_after=since, orderby="modified", order="asc",
                         per_page=100, page=page, _fields=POST_FIELDS)
            posts += r.json()
            pages = int(r.headers.get("X-WP-TotalPages", "1") or 1)
            total = int(r.headers.get("X-WP-Total", "0") or 0)
            if page >= pages or page >= max_pages:
                break
            page += 1
        newest = max((p.get("modified") or "" for p in posts), default="") or None
        records, posted = [], {}
        for p, rec in zip(posts, self._records(posts)):
            if is_release_list(rec):
                continue
            records.append(rec)
            posted[rec["source_id"]] = (p.get("date") or "") > since
        return {"records": records, "posted": posted, "newest": newest, "total": total,
                "truncated": pages > max_pages}

    def fetch_url(self, url):
        path = unquote(urlparse(url).path).strip("/").split("/")
        if len(path) >= 2 and path[0] == "tag":
            tags = self.api("tags", slug=path[1], _fields="id,name,slug,count,description,link").json()
            if not tags:
                raise SourceError("That rukoji tag doesn't exist.")
            kind, _ = split_tag(tags[0]["name"])
            if kind not in (None, "series"):
                raise SourceError(f"That's a {kind.upper()} tag — paste a series tag or a release page.")
            info, records = self.series_releases(tags[0]["id"])
            return {"kind": "series", "series": info, "releases": records}
        if len(path) >= 2 and path[0] == "posts":
            posts = self.api("posts", slug=path[1], _fields=POST_FIELDS).json()
            if not posts:
                raise SourceError("Couldn't find that release on rukoji.com.")
            records = [r for r in self._records(posts) if not is_release_list(r)]
            if not records:
                raise SourceError("That rukoji.com post is a list of releases, not a single CD page.")
            return {"kind": "release", "series": None, "releases": records}
        raise SourceError("Paste a rukoji.com release link (/posts/...) or series link (/tag/...).")
