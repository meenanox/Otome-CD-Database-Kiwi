"""Registry of online sources the app can import from and compare against.

pokedora (importers/pokedora.py) is left out until its Wayback scrape works; add
PokedoraSource() back to SOURCES (and "pokedora" to the catalog lists) to use it again."""
from .base import Source, SourceError
from .rukoji import RukojiSource
from .team_e import TeamEntertainmentSource
from .otomex import OtomexArchiveSource
from .rejet import RejetSource
from .hibiki import HibikiForumSource
from .myimport import MyImportSource
from .dlsite import DLsiteSource, DLsiteGarumaniSource
from .stellaplayer import StellaPlayerSource
from .skitdolce import SkitDolceSource
from .otome18x import Otome18xSource
from .shop_sources import shop_sources


SOURCES = {s.key: s for s in (RukojiSource(), TeamEntertainmentSource(), OtomexArchiveSource(),
                              RejetSource(), HibikiForumSource(), MyImportSource(),
                              DLsiteSource(), DLsiteGarumaniSource(), StellaPlayerSource(),
                              SkitDolceSource(), Otome18xSource(), *shop_sources())}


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
    raise SourceError("No importer recognises that link yet (supported: rukoji.com, team-e.co.jp, otomex.net, rejet.jp, hibikiforum.net, dlsite.com, stellaplayer.jp, skitdolce.jp, wikiwiki.jp/otome18x, booth.pm, melonbooks.co.jp, animate-onlineshop.jp, gamers.co.jp, stellaworth.co.jp, chil-chil.net, digiket.com, gyutto.com, dmm.co.jp, lovecul.dmm.co.jp, candybibinba.com, hvdb.me).")
