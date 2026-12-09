"""Stellaworth (stellaworth.co.jp) metadata source.

Otome/BLCD specialty shop known for original tokuten — the tokuten box is
the main reason to fetch from here. Shift_JIS-era PHP shop. Product URLs:
    https://www.stellaworth.co.jp/shop/item.php?item_id={alnum-id}
Search: GET /shop/search_result.php?name={query} — the query must be
Shift_JIS percent-encoded (the site predates UTF-8 forms).

The product text (.txtNormal) is one blob of labelled blocks — 【Story】,
■トラックリスト, ■スタッフ, 【キャスト】 — so it is split into the story, the
tracklist, the staff credits and the cast (with character names) instead of
being stored as one synopsis. The title comes from the 商品名 row, not the
<h1>, which carries the shop's own 【CD】 / 【DVD】 prefix.
"""
import re
from urllib.parse import quote, urljoin

from bs4 import BeautifulSoup

from .base import CV_RE as _CV_RE
from .base import MetadataSource, SourceError, empty_metadata, normalize_date

BASE = "https://www.stellaworth.co.jp"

# A block label on a line of its own: 【キャスト】 / ■トラックリスト / 【Story】
_LABEL = re.compile(r"^\s*(?:[【\[［]\s*([^】\]］]{1,16}?)\s*[】\]］]|[■▼◆●○◇□△▽]\s*(.{1,20}?))\s*[:：]?\s*$")
# 役名（CV：声優） / 役名(CV.声優) — checked before "役名：声優", which would see "役名（CV" as the role
_CAST_PAREN = re.compile(r"^(.{1,40}?)\s*[（(]\s*(?:CV|ＣＶ|cv)\s*[.:：]\s*(.+?)\s*[）)]?\s*$", re.I)
_CAST_CV = re.compile(r"^(?:CV|ＣＶ)\s*[.:：]\s*(.+)$", re.I)
_CAST_ROLE = re.compile(r"^([^：:]{1,30}?)\s*[：:]\s*(.+)$")
_TRACK = re.compile(r"^\s*0*(\d{1,3})\s*(?:[.．、:：\-−ー–―]|\s)\s*(\S.*)$")
_DURATION = re.compile(r"[（(](\d{1,3}:\d{2})[）)]\s*$")
_DATE_ONLY = re.compile(r"^\s*\d{4}\s*[/\-.年]\s*\d{1,2}\s*[/\-.月]\s*\d{1,2}\s*日?\s*$")
_STAFF_LINE = re.compile(r"^\s*([^：:]{1,14})\s*[：:]\s*(.+)$")
# a cast line that is just a name (no role, no "CV", no "(C)…"): letters, spaces and a middle dot only
_BARE_NAME = re.compile(r"^[A-Za-z\u3040-\u30ff\u4e00-\u9fff][A-Za-z\u3040-\u30ff\u4e00-\u9fff 　・･＝=]*$")
_STAFF_FIELD = {"イラスト": "illustrator", "ジャケットイラスト": "illustrator", "イラストレーター": "illustrator",
                "キャラクターデザイン": "illustrator", "シナリオ": "scenario", "脚本": "scenario",
                "シナリオライター": "scenario"}


def _kind(label):
    """Which part of a product page a block label names."""
    t = re.sub(r"[\s　・:：]", "", label or "").lower()
    if not t:
        return "other"
    if "あらすじ" in t or "ストーリー" in t or t.startswith(("story", "あとがき")):
        return "story"
    if "キャスト" in t or t.startswith(("cast", "出演")):
        return "cast"
    if "トラック" in t or "収録" in t or t.startswith(("track", "contents", "試聴")):
        return "tracks"
    if "スタッフ" in t or t.startswith(("staff", "クレジット")):
        return "staff"
    # "◆イラストレーター / 黒裄" — a heading with its value on the next line
    if "イラストレーター" in t or "キャラクターデザイン" in t or t in ("イラスト", "ジャケットイラスト"):
        return "illustrator"
    if "シナリオ" in t or "脚本" in t:
        return "scenario"
    return "other"


def split_sections(text):
    """[(kind, [lines])] in page order. The text before the first label is ("intro", …)."""
    out = [("intro", [])]
    for line in (text or "").splitlines():
        line = line.strip()
        m = _LABEL.match(line)
        if m:
            out.append((_kind(m.group(1) or m.group(2) or ""), []))
            continue
        out[-1][1].append(line)
    return out


def _lines(sections, *kinds):
    return [l for kind, lines in sections if kind in kinds for l in lines if l]


def _clean_name(name):
    """A name without furigana, notes, a "CV." prefix or decorations:
    "小島ちな（おじま ちな）" -> "小島ちな", "CV.細谷佳正★特典付" -> "細谷佳正"."""
    name = re.split(r"[★☆]", name or "")[0]
    name = re.sub(r"[（(][^）)]*[）)]", "", name)
    name = re.sub(r"^(?:CV|ＣＶ)\s*[.．:：]\s*", "", name.strip(), flags=re.I)
    return name.strip(" 　・･:：,，、/／■□◆◇●○※★☆『』「」")


def _first_line(sections, kind):
    for line in _lines(sections, kind):
        name = _clean_name(line)
        if name:
            return name
    return None


def story_text(sections):
    """The 【Story】 block if the page has one, else the opening text without its "2019/10/23" line."""
    story = _lines(sections, "story")
    if story:
        return "\n".join(story).strip()
    return "\n".join(l for l in _lines(sections, "intro") if not _DATE_ONLY.match(l)).strip()


def cast_list(sections):
    """[{"character", "name"}] from a 【キャスト】 block ("・役名：声優", "役名（CV：声優）",
    "役名：CV.声優", or just the names, one per line)."""
    out, seen = [], set()
    for line in _lines(sections, "cast"):
        line = line.strip(" 　・･◆●○-–—")
        if not line or len(line) > 160:
            continue
        char = name = None
        m = _CAST_PAREN.match(line)
        if m:
            char, name = m.group(1), m.group(2)
        else:
            m = _CAST_CV.match(line)
            if m:
                name = m.group(1)
            else:
                m = _CAST_ROLE.match(line)
                if m:
                    char, name = m.group(1), m.group(2)
                elif _BARE_NAME.match(line) and len(line) <= 24:
                    name = line        # a plain list of names under ■出演キャスト
        name = _clean_name(name)
        if not name or name.lower() in seen:
            continue
        seen.add(name.lower())
        out.append({"character": _clean_name(char) or None, "name": name})
    return out


def tracks_list(sections):
    """[{"no", "title", "duration"}] from a ■トラックリスト block."""
    out = []
    for line in _lines(sections, "tracks"):
        m = _TRACK.match(line)
        if not m:
            continue
        title = m.group(2).strip()
        dur = _DURATION.search(title)
        if dur:
            title = title[:dur.start()].strip()
        if title:
            out.append({"no": len(out) + 1, "title": title, "duration": dur.group(1) if dur else None})
    return out


def staff_credits(sections):
    """(illustrator, scenario, [{"role", "name"}]) from a ■スタッフ block of "役割：名前" lines."""
    illustrator = scenario = None
    credits = []
    for line in _lines(sections, "staff"):
        m = _STAFF_LINE.match(line)
        if not m:
            continue
        role, name = m.group(1).strip(), _clean_name(m.group(2))
        if not name:
            continue
        field = _STAFF_FIELD.get(role)
        if field == "illustrator" and not illustrator:
            illustrator = name
        elif field == "scenario" and not scenario:
            scenario = name
        elif not field:                     # 主題歌, 歌唱, 劇伴…: kept as the CD's other credits
            credits.append({"role": role, "name": name})
    return illustrator, scenario, credits


def staff_in_prose(text):
    """(illustrator, scenario) for pages that name them in a sentence instead of a staff block:
    "イラストは…を中心に活躍する”小島ちな（おじま ちな）”が" -> "小島ちな"."""
    found = {}
    for field, word in (("illustrator", "イラスト"), ("scenario", "シナリオ")):
        m = re.search(rf"{word}[^。\n]{{0,60}}?[”\"「『]([^”\"」』\n]{{2,24}})[”\"」』]", text or "")
        if m:
            found[field] = _clean_name(m.group(1))
    return found.get("illustrator"), found.get("scenario")


class StellaworthSource(MetadataSource):
    name = "stellaworth"
    label = "Stellaworth"
    url_example = "https://www.stellaworth.co.jp/shop/item.php?item_id=1nkCHY1d11d"
    supports_search = True
    _url_re = re.compile(r"stellaworth\.co\.jp/shop/item\.php\?(?:[^#\s]*&)?item_id=([A-Za-z0-9]+)", re.I)

    # ------------------------------------------------------------- fetch
    def fetch_by_url(self, url: str) -> dict:
        m = self._url_re.search(url or "")
        if not m:
            raise SourceError(f"{self.label}: not an item URL: {url}")
        canonical = f"{BASE}/shop/item.php?item_id={m.group(1)}"
        html = self._get(canonical)
        return self.parse_product(html, canonical)

    def search(self, query: str) -> list[dict]:
        q = quote(query.encode("shift_jis", errors="ignore"))
        url = (f"{BASE}/shop/search_result.php?item=&name={q}&lc=&sc=&br=&kw="
               f"&al=0&ryf=&rmf=&rdf=&ryt=&rmt=&rdt=&pl=&ei=0&dt=0&pageID=1")
        html = self._get(url)
        return self.parse_search(html)

    # ------------------------------------------------------------- parse
    def parse_product(self, html: str, source_url: str) -> dict:
        soup = BeautifulSoup(html, "html.parser")
        meta = empty_metadata(self.name, source_url)

        intro = soup.select_one("article.itemDetailIntro") or soup

        h1 = intro.select_one("h1")
        if h1:
            meta["title"] = h1.get_text(strip=True)

        # Spec table: 商品ID / JANコード / 種別 / 商品名 / メーカー / 発売日 / 販売価格
        date_row = False
        for tr in intro.select("table tr"):
            th, td = tr.find("th"), tr.find("td")
            if not th or not td:
                continue
            key = th.get_text(strip=True)
            val = td.get_text(" ", strip=True)
            if key == "JANコード" and re.fullmatch(r"\d{8,14}", val):
                meta["jan"] = val
            elif key == "商品名" and val:
                meta["title"] = val            # the h1 carries the shop's own 【CD】 / 【DVD】 prefix
            elif key == "メーカー":
                meta["maker"] = val or None
            elif key == "発売日":
                date_row = True
                meta["release_date"] = normalize_date(val)  # 未定 -> None
            elif key == "販売価格":
                meta["price"] = val or None  # "税抜￥4,000（税込￥4,400）"
            elif key == "種別":
                cats = [a.get_text(strip=True) for a in td.find_all("a")] or ([val] if val else [])
                if cats:
                    meta["extra"]["category"] = " / ".join(cats)
            elif key == "商品ID":
                meta["extra"]["item_id"] = val

        img = intro.select_one("h1 ~ span img[src], span img[src]")
        if img and "noimg" not in img["src"]:
            meta["cover_url"] = urljoin(source_url, img["src"])

        # Tokuten box: <strong>ステラワース特典</strong> + bonus text
        tokuten = []
        for p in intro.select(".specialInfo dd p"):
            label = p.find("strong")
            label_text = label.get_text(strip=True) if label else ""
            if label:
                label.extract()
            body = p.get_text(" ", strip=True)
            text = f"{label_text}: {body}" if label_text and body else (label_text or body)
            if text:
                tokuten.append(text)
        if tokuten:
            meta["extra"]["tokuten"] = list(dict.fromkeys(tokuten))

        desc_el = intro.select_one(".txtNormal")
        if desc_el:
            raw = desc_el.get_text("\n", strip=True)
            sections = split_sections(raw)
            meta["description"] = story_text(sections) or None
            cast = cast_list(sections)
            if not cast:       # some pages write the cast inline instead of a 【キャスト】 block
                cast = [{"character": None, "name": _clean_name(n)} for n in _CV_RE.findall(raw)]
                cast = [c for c in cast if c["name"]]
            if cast:
                meta["seiyuu"] = [c["name"] for c in cast]
                meta["extra"]["cast"] = cast
            tracks = tracks_list(sections)
            if tracks:
                meta["extra"]["tracks"] = tracks
            illustrator, scenario, credits = staff_credits(sections)
            # "◆イラストレーター" with the name on the next line
            illustrator = illustrator or _first_line(sections, "illustrator")
            scenario = scenario or _first_line(sections, "scenario")
            if not illustrator or not scenario:
                prose_ill, prose_scen = staff_in_prose("\n".join(_lines(sections, "intro", "other")))
                illustrator, scenario = illustrator or prose_ill, scenario or prose_scen
            if illustrator:
                meta["extra"]["illustrator"] = illustrator
            if scenario:
                meta["extra"]["scenario"] = scenario
            if credits:
                meta["extra"]["credits"] = credits
            if not date_row:        # no 発売日 row: the page often opens with "2019/10/23"
                first = raw.split("\n")[0] if raw else ""
                if _DATE_ONLY.match(first):
                    meta["release_date"] = normalize_date(first)

        if not meta["seiyuu"]:
            # Rejet and some games put the CV straight in the product name: "… VOL.2 ナイキ CV.細谷佳正"
            names = [n for n in (_clean_name(x) for x in _CV_RE.findall(meta.get("title") or "")) if n]
            if names:
                meta["seiyuu"] = names
                meta["extra"]["cast"] = [{"character": None, "name": n} for n in names]

        return meta

    def parse_search(self, html: str) -> list[dict]:
        soup = BeautifulSoup(html, "html.parser")
        hits = []
        for li in soup.select("ul.listItem > li"):
            a = li.select_one("dt strong a[href*='item.php']")
            if not a or not a.get_text(strip=True):
                continue
            hit = {
                "source": self.name,
                "title": a.get_text(strip=True),
                "url": urljoin(f"{BASE}/shop/", a["href"]),
                "thumbnail": None,
                "release_date": None,
                "price": None,
                "category": None,
            }
            img = li.select_one("dt span img[src]")
            if img and "noimg" not in img["src"]:
                hit["thumbnail"] = urljoin(f"{BASE}/shop/", img["src"])
            cat = li.select_one("dt em")
            if cat and cat.get_text(strip=True):
                hit["category"] = cat.get_text(strip=True)
            maker = None
            for p in li.select("dd p"):
                text = p.get_text(" ", strip=True)
                if text.startswith("発売日"):
                    hit["release_date"] = normalize_date(text)
                elif text.startswith("価格"):
                    hit["price"] = text.split("：", 1)[-1].strip() or None
                elif text.startswith("メーカー"):
                    maker = text.split("：", 1)[-1].strip() or None
            if maker:
                hit["category"] = f"{hit['category']} / {maker}" if hit["category"] else maker
            hits.append(hit)
        return hits
