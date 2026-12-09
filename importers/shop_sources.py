"""Shop and database sites as ordinary sources: BOOTH, Melonbooks, animate, FANZA,
Lovecul, Gyutto, DiGiket, Chil-Chil, Gamers, Stellaworth, CAnDY BIBInBA and HVDB.

The page parsing lives in importers/shops/ (ported from dramacd-browser); this
wraps each parser in the Source interface so a pasted product link, Add CD
search and Search for metadata all work with them. Search fetches the full
product page for the first few hits (one page per hit), so these count as slow
searches.
"""
import re

from .base import Source, SourceError
from .shops.animate import AnimateSource
from .shops.base import SourceError as ShopError
from .shops.booth import BoothSource
from .shops.candybibinba import CandyBibinbaSource
from .shops.chilchil import ChilChilSource
from .shops.digiket import DigiketSource
from .shops.fanza import FanzaSource
from .shops.gamers import GamersSource
from .shops.gyutto import GyuttoSource
from .shops.hvdb import HvdbSource
from .shops.lovecul import LoveculSource
from .shops.melon import MelonbooksSource
from .shops.stellaworth import StellaworthSource

JAPANESE = re.compile(r"[぀-ヿ㐀-鿿]")
SEARCH_FETCH = 4        # full product pages fetched per search

# key, parser, homepage, description
SHOPS = (
    ("booth", BoothSource, "https://booth.pm/",
     "BOOTH: circle-direct doujin drama CDs and voice dramas. Paste an item link or search."),
    ("melonbooks", MelonbooksSource, "https://www.melonbooks.co.jp/",
     "Melonbooks: physical doujin CDs with circle and event details. The site often blocks requests from outside Japan."),
    ("animate", AnimateSource, "https://www.animate-onlineshop.jp/",
     "animate online shop: commercial drama CDs with store bonuses (特典)."),
    ("gamers", GamersSource, "https://www.gamers.co.jp/",
     "Gamers: commercial drama CDs with Gamers-only bonuses."),
    ("stellaworth", StellaworthSource, "https://www.stellaworth.co.jp/",
     "Stellaworth: otome and BL CD shop known for its own bonus tracks and goods."),
    ("chilchil", ChilChilSource, "https://www.chil-chil.net/",
     "Chil-Chil: BL drama CD database with cast per story, JAN and runtime."),
    ("digiket", DigiketSource, "https://www.digiket.com/",
     "DiGiket: older doujin voice works, often still listed after DLsite delisted them."),
    ("gyutto", GyuttoSource, "https://gyutto.com/",
     "Gyutto: doujin download shop, another place delisted voice works survive."),
    ("fanza", FanzaSource, "https://www.dmm.co.jp/dc/doujin/",
     "FANZA Doujin: doujin voice works. Item links only; the site only answers from Japan."),
    ("lovecul", LoveculSource, "https://lovecul.dmm.co.jp/",
     "Lovecul (らぶカル): DMM's TL / otome and BL doujin voice works, with Lovecul-only bonuses. Paste a link or search."),
    ("candybibinba", CandyBibinbaSource, "https://candybibinba.com/",
     "CAnDY BIBInBA label site: full track lists, characters and staff. Item links only."),
    ("hvdb", HvdbSource, "https://hvdb.me/",
     "HVDB: English titles and romaji CV names for DLsite voice works; search by RJ code."),
)


def _strs(v):
    if isinstance(v, str):
        return [s.strip() for s in re.split(r"[\n、,／/]", v) if s.strip()]
    if isinstance(v, (list, tuple)):
        return [str(x.get("title") or x.get("name") or "") if isinstance(x, dict) else str(x) for x in v if x]
    return []


def to_record(key, label, meta):
    """A parser's metadata dict as the app's record shape (see importers/base.py)."""
    ex = meta.get("extra") or {}
    title = (meta.get("title") or meta.get("title_en") or "").strip()
    rec = {
        "source": key, "source_url": meta.get("source_url"), "title": title,
        "title_jp": title if JAPANESE.search(title) else None,
        "title_en": meta.get("title_en"),
        "release_date": meta.get("release_date"),
        "catalog_no": meta.get("catalog_number") or ex.get("product_code"),
        "jan": meta.get("jan"), "label": meta.get("maker"), "series": meta.get("series"),
        "synopsis": meta.get("description"), "cover_url": meta.get("cover_url"),
        "scenario": ex.get("scenario"), "illustrator": ex.get("illustrator"),
        "voice_actors": [], "tags": [], "links": [{"label": label, "url": meta.get("source_url"), "note": meta.get("price") or ""}],
    }
    romaji = ex.get("romaji") if isinstance(ex.get("romaji"), list) else None
    # 【キャスト】 blocks say which character each actor plays; a plain list of names doesn't
    roles = {str(c.get("name") or "").strip(): (c.get("character") or None)
             for c in ex.get("cast") or [] if isinstance(c, dict)}
    for i, name in enumerate(meta.get("seiyuu") or []):
        name = str(name).strip()
        if not name:
            continue
        en = romaji[i] if romaji and i < len(romaji) and romaji[i] else None
        rec["voice_actors"].append({"name": en or name, "name_jp": name if JAPANESE.search(name) else None,
                                    "character": roles.get(name)})
    if ex.get("credits"):
        rec["credits"] = [{"role": str(c.get("role") or "").strip(), "name": str(c.get("name") or "").strip()}
                          for c in ex["credits"] if isinstance(c, dict) and c.get("name")]
    if ex.get("tokuten"):
        rec["bonuses"] = [{"store": label, "items": _strs(ex["tokuten"])}]
    tracks = _strs(ex.get("tracks"))
    if tracks:
        rec["tracks"] = [{"no": i + 1, "title": t, "duration": None} for i, t in enumerate(tracks)]
    if ex.get("characters"):
        rec["characters"] = "\n".join(_strs(ex["characters"])) if not isinstance(ex["characters"], str) else ex["characters"]
    genres = _strs(ex.get("genres")) or _strs(ex.get("tags"))
    if genres:
        rec["genres"] = genres
    if key == "chilchil" or ex.get("floor") == "bl":
        rec["tags"].append("BL")
    if "18" in str(ex.get("age_rating") or ""):
        rec["tags"].append("Adult")
    rec["source_id"] = _source_id(meta.get("source_url")) or title
    return rec


def _source_id(url):
    for _, cls, _, _ in SHOPS:
        m = cls._url_re.search(url or "") if cls._url_re else None
        if m:
            return m.group(1)
    return None


class ShopSource(Source):
    supports = ("url",)
    quick_search = False

    def __init__(self, key, parser_cls, homepage, description):
        super().__init__()
        self.parser = parser_cls()
        self.key, self.name, self.homepage, self.description = key, self.parser.label, homepage, description
        if self.parser.supports_search:
            self.supports = ("url", "search")

    def handles_url(self, url):
        return self.parser.matches_url(url)

    def refresh(self, record):
        """A shop's search results are little more than a title and a price (an all-source search
        fetches no product pages), so read the record's own page before it is saved. A record that
        already carries details — a hit fetched in full, or a series page — comes back unchanged."""
        if record.get("synopsis") or record.get("tracks") or record.get("voice_actors") or record.get("bonuses"):
            return record
        url = record.get("source_url")
        if not url or not self.parser.matches_url(url):
            return record
        try:
            full = self._fetch(url)
        except SourceError:
            return record            # the thin hit is still better than nothing
        merged = dict(record)
        for k, v in full.items():
            if v not in (None, "", [], {}):
                merged[k] = v
        if not merged.get("title"):
            merged["title"] = record.get("title")
        return merged

    def _fetch(self, url):
        try:
            return to_record(self.key, self.name, self.parser.fetch_by_url(url))
        except ShopError as e:
            raise SourceError(str(e)) from e

    def fetch_url(self, url):
        return {"kind": "release", "series": None, "releases": [self._fetch(url)]}

    def search(self, query, releases=True):
        if not self.parser.supports_search:
            raise SourceError(f"{self.name} can't be searched; paste an item link instead.")
        try:
            hits = self.parser.search(query) or []
        except ShopError as e:
            raise SourceError(str(e)) from e
        out = []
        for i, h in enumerate(hits):
            if releases and i < SEARCH_FETCH:
                try:
                    out.append(self._fetch(h["url"]))
                    continue
                except SourceError:
                    pass                # keep the hit itself
            out.append({"source": self.key, "source_id": _source_id(h.get("url")) or h.get("url"),
                        "source_url": h.get("url"), "title": h.get("title") or "",
                        "title_jp": h.get("title") if JAPANESE.search(h.get("title") or "") else None,
                        "release_date": h.get("release_date"), "cover_url": h.get("thumbnail"),
                        "voice_actors": [], "tags": [],
                        "links": [{"label": self.name, "url": h.get("url"), "note": h.get("price") or ""}]})
        return {"series": [], "releases": out}


def shop_sources():
    return [ShopSource(*s) for s in SHOPS]
