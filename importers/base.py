"""Base class every online source ("repository") implements.

A source turns an external site into normalised *records* — plain dicts with
the keys below — so the rest of the app never cares where data came from.

    source, source_id, source_url
    title, title_jp, release_date (YYYY-MM-DD), catalog_no, jan
    label, series, series_jp, series_order, cd_type
    tags            ["All-Ages" | "Adult" | "BL", ...]
    scenario, illustrator
    voice_actors    [{"name", "name_jp", "character"}]
    tracks          [{"no", "title", "duration"}]
    bonuses         [{"store", "items": [..]}]
    links           [{"label", "url", "note"}]
    synopsis, characters, cover_url

To add a new site: subclass Source, implement the methods it supports, and
register an instance in importers/__init__.py.
"""
import re
import time

import requests

WAVES = "~〜～∼⁓〰"             # one character to a reader, spelled six ways across sites
_EDGE_DASH = re.compile(r"(?:^|(?<=\s))[\-‐‑–—―－]+|[\-‐‑–—―－]+(?=\s|$)")


def site_query(query):
    """A typed search as a website should get it: 〜/～/~ and dashes around a word become spaces.
    "-Charming Book-" would otherwise mean "without Charming" to WordPress and most shop searches,
    and "A～B" misses a listing written "A~B". Dashes inside a word (DIG-ROCK, KDSD-00881) stay."""
    q = re.sub(f"[{WAVES}]", " ", query or "")
    q = " ".join(_EDGE_DASH.sub(" ", q).split())
    return q or (query or "").strip()


USER_AGENT = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/130.0 Safari/537.36 OtomeCDCollection/1.0")


class SourceError(Exception):
    pass


class Source:
    key = ""            # short id stored in the DB
    name = ""           # display name
    homepage = ""
    status = "ready"    # "ready" or "planned"
    description = ""
    supports = ()       # subset of ("series", "url", "search")
    quick_search = True # False when search() needs many page fetches

    def __init__(self):
        self.http = requests.Session()
        self.http.headers.update({"User-Agent": USER_AGENT, "Accept-Language": "en,ja;q=0.8"})

    # --- helpers --------------------------------------------------------
    stop_check = staticmethod(lambda: False)    # set by a background job; True = Stop was pressed

    def sleep(self, seconds):
        """time.sleep that ends early (KeyboardInterrupt) when the running job is stopped."""
        end = time.time() + seconds
        while True:
            if self.stop_check():
                raise KeyboardInterrupt
            left = end - time.time()
            if left <= 0:
                return
            time.sleep(min(left, 0.5))

    def get(self, url, **kw):
        kw.setdefault("timeout", 25)
        try:
            r = self.http.get(url, **kw)
        except requests.RequestException as e:
            raise SourceError(f"Couldn't reach {self.name}: {e}") from e
        if r.status_code >= 400:
            raise SourceError(f"{self.name} answered {r.status_code} for {url}")
        return r

    # --- what each source may implement --------------------------------
    def handles_url(self, url):
        return False

    def search(self, query, releases=True):
        """Return {"series": [{id,name,name_jp,count,url}], "releases": [record]}"""
        raise SourceError(f"{self.name} doesn't support search yet")

    def series_releases(self, series_id):
        """Return (series_info, [record, ...])."""
        raise SourceError(f"{self.name} doesn't support series import yet")

    def fetch_url(self, url):
        """Return {"kind": "release"|"series", "series": info|None, "releases": [record]}"""
        raise SourceError(f"{self.name} doesn't support URL import yet")

    def refresh(self, record):
        """Fill in a search hit before it is saved. Search results are always full records here, so
        there is nothing to do; a shop that answers with titles only overrides this (shop_sources)."""
        return record

    def check(self):
        """Quick reachability test for the Sources tab; return a short message or raise SourceError."""
        self.get(self.homepage, timeout=15)
        return "Site answered"

    def info(self):
        return {"key": self.key, "name": self.name, "homepage": self.homepage,
                "status": self.status, "description": self.description,
                "supports": list(self.supports)}
