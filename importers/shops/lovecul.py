"""らぶカル / Lovecul (lovecul.dmm.co.jp) metadata source.

DMM's women's doujin store: TL / otome voice works under /tl/, BL under /bl/.
Product URLs:
    https://lovecul.dmm.co.jp/tl/-/detail/=/cid={cid}/
    https://lovecul.dmm.co.jp/bl/-/detail/=/cid={cid}/
The product page is the same markup as FANZA Doujin, so parsing is shared with
fanza.py. Unlike the main FANZA domain it answers from outside Japan (checked
2026-11). Search uses the store's narrow-list URL, voice works only:
    /tl/-/list/narrow/=/media=voice/word={query}/"""
import re
from urllib.parse import quote

from bs4 import BeautifulSoup

from .base import SourceError
from .fanza import FanzaSource

BASE = "https://lovecul.dmm.co.jp"
FLOORS = ("tl", "bl")
SEARCH_LIMIT = 20       # hits kept per floor


class LoveculSource(FanzaSource):
    name = "lovecul"
    label = "Lovecul"
    url_example = "https://lovecul.dmm.co.jp/tl/-/detail/=/cid=d_833088/"
    supports_search = True
    _url_re = re.compile(r"lovecul\.dmm\.co\.jp/(?:tl|bl)/-/detail/=/cid=([a-z0-9_]+)", re.I)
    _floor_re = re.compile(r"lovecul\.dmm\.co\.jp/(tl|bl)/", re.I)

    # ------------------------------------------------------------- fetch
    def fetch_by_url(self, url: str) -> dict:
        m, f = self._url_re.search(url or ""), self._floor_re.search(url or "")
        if not m:
            raise SourceError(f"{self.label}: not a product URL: {url}")
        canonical = f"{BASE}/{f.group(1).lower()}/-/detail/=/cid={m.group(1)}/"
        return self.parse_product(self._get(canonical), canonical)

    def search(self, query: str) -> list[dict]:
        hits, errors = [], []
        for floor in FLOORS:
            url = f"{BASE}/{floor}/-/list/narrow/=/media=voice/word={quote(query)}/"
            try:
                hits += self.parse_search(self._get(url))[:SEARCH_LIMIT]
            except SourceError as e:
                errors.append(e)
        if errors and not hits:
            raise errors[0]
        return hits

    # ------------------------------------------------------------- parse
    def parse_product(self, html: str, source_url: str) -> dict:
        meta = super().parse_product(html, source_url)
        meta["source"] = self.name
        f = self._floor_re.search(source_url or "")
        if f:
            meta["extra"]["floor"] = f.group(1).lower()
        tokuten = lovecul_bonus(meta.get("description"))
        if tokuten:
            meta["extra"]["tokuten"] = tokuten
        return meta

    def parse_search(self, html: str) -> list[dict]:
        soup = BeautifulSoup(html, "html.parser")
        hits = []
        for li in soup.select("li.productList__item"):
            a = li.select_one(".tileListTtl__txt a[href]")
            if not a or not self._url_re.search(a["href"]):
                continue
            img = li.select_one(".tileListImg img")
            title = a.get_text(" ", strip=True) or (img.get("alt", "").strip() if img else "")
            circle = li.select_one(".tileListTtl__txt--author a")
            price = li.select_one(".c_txt_price strong") or li.select_one(".c_txt_price")
            hits.append({
                "source": self.name,
                "title": title,
                "url": a["href"],
                "thumbnail": img.get("src") if img else None,
                "release_date": None,
                "price": price.get_text(strip=True) if price else None,
                "category": circle.get_text(strip=True) if circle else None,
            })
        return hits


def lovecul_bonus(desc):
    """Lovecul-only bonus items from the description. Circles write them as
    "◆'らぶカル限定特典'付き" followed by 「Track title」 lines, up to the next ◆ heading."""
    if not desc or "らぶカル限定" not in desc:
        return []
    items, inside = [], False
    for line in desc.splitlines():
        line = line.strip()
        if "らぶカル限定" in line:
            inside = True
            continue
        if inside and line.startswith(("◆", "■", "【", "☆", "★")):
            break
        if inside and line.startswith(("「", "・", "『")):
            items.append(line.lstrip("・").strip())
    return items
