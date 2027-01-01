"""The phone's importers/__init__.py: only sources that search live online and need no
scraped data, so they work away from home.

The PC's importers/__init__.py registers every source, including ones built from catalog
or scraped files; the phone ships this file in its place (mobile/build_shared_python.py).
Every PC source must be either registered here or named in PC_ONLY (tests/test_mobile.py).
"""
from .base import Source, SourceError
from .rukoji import RukojiSource
from .team_e import TeamEntertainmentSource
from .dlsite import DLsiteSource, DLsiteGarumaniSource, DLsiteManiaxSource, DLsiteBlSource
from .stellaplayer import StellaPlayerSource
from .skitdolce import SkitDolceSource
from .shop_sources import shop_sources

# Sources that stay on the PC: they need catalog or scraped data the phone doesn't carry.
PC_ONLY = ("otomex", "rejet", "hibiki", "myimport", "otome18x")

SOURCES = {s.key: s for s in (RukojiSource(), TeamEntertainmentSource(), DLsiteSource(),
                              DLsiteGarumaniSource(), DLsiteManiaxSource(), DLsiteBlSource(),
                              StellaPlayerSource(), SkitDolceSource(), *shop_sources())}


def get_source(key):
    src = SOURCES.get(key)
    if not src:
        raise SourceError(f"'{key}' only works on the PC" if key in PC_ONLY else f"Unknown source '{key}'")
    if src.status != "ready":
        raise SourceError(f"{src.name} isn't hooked up yet.")
    return src


def source_for_url(url):
    for src in SOURCES.values():
        if src.status == "ready" and src.handles_url(url):
            return src
    raise SourceError("No source on the phone recognises that link. Some sites only work on the PC.")
