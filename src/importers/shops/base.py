"""Shared base for the shop/database parsers in this package (BOOTH, animate,
FANZA, Gyutto, DiGiket, Chil-Chil, Gamers, Stellaworth, CAnDY BIBInBA, HVDB;
melon.py is here too but switched off — see its docstring).

Ported from a friend's dramacd-browser (metadata_sources/). Each parser is a
URL matcher + a pure parse_product(html, url) / parse_search(html) pair, so
tests run against saved pages; fetching is plain synchronous requests here.
importers/shop_sources.py turns them into the app's normal Source records.
"""
import re
import unicodedata

import requests

HEADERS = {
    "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                   "(KHTML, like Gecko) Chrome/130.0 Safari/537.36"),
    "Accept-Language": "ja,en;q=0.8",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
}
REQUEST_TIMEOUT = 30
_META_CHARSET = re.compile(rb"""<meta[^>]+charset=["']?([\w-]+)""", re.I)


class SourceError(Exception):
    """Fetch/parse failure with a user-facing message."""


def empty_metadata(source, source_url):
    """The shape every parse_product returns; site extras go under `extra`."""
    return {
        "source": source, "source_url": source_url,
        "title": None, "title_en": None, "release_date": None,    # YYYY-MM-DD
        "seiyuu": [], "description": None, "cover_url": None,
        "price": None, "jan": None, "catalog_number": None,
        "maker": None, "series": None, "extra": {},
    }


# CV credits inside free text: "CV：名前" / "（CV. 名前）" / "CV.日野 聡"
CV_RE = re.compile(r"[（(]?\s*(?:CV|ＣＶ|ｃｖ|cv)\s*[.．:：]\s*([^（）()\n<>【】､、/／]+)")


def normalize_text(text):
    """Width-fold, drop spaces/punctuation/symbols, casefold: for loose matching."""
    if not text:
        return ""
    return "".join(ch for ch in unicodedata.normalize("NFKC", text)
                   if unicodedata.category(ch)[0] not in ("Z", "P", "S", "C")).casefold()


def loose_match(query, *haystacks):
    hay = "".join(normalize_text(h) for h in haystacks if h)
    tokens = [t for t in (normalize_text(tok) for tok in (query or "").split()) if t]
    return bool(hay and tokens) and all(t in hay for t in tokens)


def normalize_date(text):
    """First YYYY/MM/DD-ish date in text -> YYYY-MM-DD. Shops space the parts out
    ("2019年 10月 23日"), so the separators may have whitespace around them."""
    if not text:
        return None
    m = re.search(r"(\d{4})\s*[/\-年.]\s*(\d{1,2})\s*[/\-月.]\s*(\d{1,2})", text)
    return f"{int(m.group(1)):04d}-{int(m.group(2)):02d}-{int(m.group(3)):02d}" if m else None


def _decode(r):
    """Shift_JIS / EUC-JP shops often send no charset header; read it from the page."""
    if "charset" in (r.headers.get("Content-Type") or "").lower():
        return r.text
    m = _META_CHARSET.search(r.content[:4096])
    enc = m.group(1).decode("ascii") if m else (r.apparent_encoding or "utf-8")
    try:
        return r.content.decode(enc, errors="replace")
    except LookupError:
        return r.content.decode("utf-8", errors="replace")


class MetadataSource:
    name = "base"
    label = "Base"
    url_example = ""
    supports_search = False
    _url_re = None
    # static consent cookies (adult gate / age check), never credentials
    cookies = None

    def matches_url(self, url):
        return bool(self._url_re and self._url_re.search(url or ""))

    def _headers(self):
        if not self.cookies:
            return HEADERS
        return {**HEADERS, "Cookie": "; ".join(f"{k}={v}" for k, v in self.cookies.items())}

    def _request(self, method, url, **kw):
        try:
            r = requests.request(method, url, headers=self._headers(), allow_redirects=True,
                                 timeout=REQUEST_TIMEOUT, **kw)
        except requests.RequestException as exc:
            raise SourceError(f"{self.label}: unreachable") from exc
        if r.status_code != 200:
            # the status code and the URL are dropped on purpose: this text ends up in a search result
            # list next to a dozen other sites, where "HTTP 403 for https://…" is noise (see importers.base)
            raise SourceError(f"{self.label}: unreachable")
        return _decode(r)

    def _get(self, url, **kw):
        return self._request("GET", url, **kw)

    def _post(self, url, data):
        return self._request("POST", url, data=data)

    def fetch_by_url(self, url):
        raise NotImplementedError

    def search(self, query):
        raise NotImplementedError(f"{self.label} does not support search")
