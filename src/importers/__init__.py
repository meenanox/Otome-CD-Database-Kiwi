"""Registry of online sources the app can import from and compare against.

Two parsers are kept but not registered: pokedora (importers/pokedora.py) until its Wayback scrape
works, and Melonbooks (importers/shops/melon.py), switched off on 2026-12-10 because its WAF answers 403
to this network. Add them back to SOURCES (and "pokedora"/"melonbooks" to the catalog and price-watch
lists) to use them again."""
from .base import Source, SourceError
from .rukoji import RukojiSource
from .team_e import TeamEntertainmentSource
from .otomex import OtomexArchiveSource
from .rejet import RejetSource
from .hibiki import HibikiForumSource
from .myimport import MyImportSource
from .dlsite import DLsiteSource, DLsiteGarumaniSource, DLsiteManiaxSource, DLsiteBlSource
from .stellaplayer import StellaPlayerSource
from .skitdolce import SkitDolceSource
from .otome18x import Otome18xSource
from .shop_sources import shop_sources


SOURCES = {s.key: s for s in (RukojiSource(), TeamEntertainmentSource(), OtomexArchiveSource(),
                              RejetSource(), HibikiForumSource(), MyImportSource(),
                              DLsiteSource(), DLsiteGarumaniSource(), DLsiteManiaxSource(),
                              DLsiteBlSource(), StellaPlayerSource(), SkitDolceSource(),
                              Otome18xSource(), *shop_sources())}


def get_source(key):
    src = SOURCES.get(key)
    if not src:
        raise SourceError(f"Unknown source '{key}'")
    if src.status != "ready":
        raise SourceError(f"{src.name} isn't hooked up yet.")
    return src


def source_for_url(url):
    for src in SOURCES.values():
        if src.status == "ready" and src.handles_url(url):
            return src
    raise SourceError("No importer recognises that link yet (supported: rukoji.com, team-e.co.jp, otomex.net, rejet.jp, hibikiforum.net, dlsite.com, stellaplayer.jp, skitdolce.jp, wikiwiki.jp/otome18x, booth.pm, animate-onlineshop.jp, gamers.co.jp, stellaworth.co.jp, chil-chil.net, digiket.com, gyutto.com, dmm.co.jp, lovecul.dmm.co.jp, candybibinba.com, hvdb.me).")
