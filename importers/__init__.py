"""Registry of online sources the app can import from and compare against."""
from .base import Source, SourceError
from .rukoji import RukojiSource
from .team_e import TeamEntertainmentSource
from .otomex import OtomexArchiveSource
from .pokedora import PokedoraSource
from .rejet import RejetSource
from .hibiki import HibikiForumSource
from .myimport import MyImportSource
from .dlsite import DLsiteSource, DLsiteGarumaniSource
from .stellaplayer import StellaPlayerSource


SOURCES = {s.key: s for s in (RukojiSource(), TeamEntertainmentSource(), OtomexArchiveSource(), PokedoraSource(),
                              RejetSource(), HibikiForumSource(), MyImportSource(),
                              DLsiteSource(), DLsiteGarumaniSource(), StellaPlayerSource())}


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
    raise SourceError("No importer recognises that link yet (supported: rukoji.com, team-e.co.jp, otomex.net, pokedora.com, rejet.jp, hibikiforum.net, dlsite.com, stellaplayer.jp).")
