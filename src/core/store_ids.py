"""Store product ids a CD can be recognised by in any source.

The same CD often has a DLsite code, a pokedora product id, a FANZA id or an Amazon ASIN,
and two sources that share one of them are describing the same release, whatever their
titles say. Ids are written "kind:value", e.g. "dlsite:RJ223122", "pokedora:133091".

Nothing here contacts a store: ids are read from links, source ids and catalogue numbers
that are already stored, so matching on a pokedora id works while pokedora itself is
unreachable.
"""
import re
import unicodedata

_URL_IDS = [
    ("pokedora-r", re.compile(r"r\.pokedora\.com/[^\s\"'<>\]]*?input_dorama=(\d+)", re.I)),
    ("pokedora", re.compile(r"(?<![\w.])pokedora\.com/products/detail\.php\?(?:[^\s\"'<>\]]*?&)?product_id=(\d+)", re.I)),
    ("dlsite", re.compile(r"dlsite\.com/[^\s\"'<>\]]*?product_id/((?:RJ|BJ|VJ)\d{6,8})", re.I)),
    ("fanza", re.compile(r"dmm\.co\.jp/[^\s\"'<>\]]*?(?:/detail/(?:=/cid=)?|cid=)([a-z0-9_]+)", re.I)),
    ("asin", re.compile(r"amazon\.co\.jp/(?:[^\s\"'<>\]]*?/)?(?:dp|ASIN|gp/product)/([A-Z0-9]{10})", re.I)),
]
DLSITE_CODE = re.compile(r"(?<![A-Z0-9])((?:RJ|BJ|VJ)\d{6,8})(?![0-9])")
LABELS = {"pokedora": "pokedora no.", "pokedora-r": "pokedora no.", "dlsite": "DLsite no.",
          "fanza": "FANZA no.", "asin": "Amazon no."}
_SOURCE_KINDS = {"pokedora": "pokedora", "dlsite-girls": "dlsite", "dlsite-garumani": "dlsite"}


def _norm(kind, value):
    value = str(value).strip()
    return f"{kind}:{value.upper() if kind in ('dlsite', 'asin') else value.lower() if kind == 'fanza' else value}"


def from_urls(urls):
    out = set()
    for url in urls:
        for kind, rx in _URL_IDS:
            for m in rx.finditer(url or ""):
                out.add(_norm(kind, m.group(1)))
    return out


def from_text(text):
    """DLsite codes written in a folder name or tag ("RJ223122 愛執の檻")."""
    t = unicodedata.normalize("NFKC", text or "").upper()
    return {_norm("dlsite", m) for m in DLSITE_CODE.findall(t)}


def of(d):
    """Every store id a library CD or a catalog record carries."""
    if not d:
        return set()
    ids = set(d.get("ids") or ())
    urls = [d.get("source_url")] + [l.get("url") for l in d.get("links") or [] if isinstance(l, dict)]
    ids |= from_urls(u for u in urls if u)
    kind = _SOURCE_KINDS.get(d.get("source"))
    if kind and d.get("source_id"):
        ids.add(_norm(kind, d["source_id"]))
    cat = unicodedata.normalize("NFKC", d.get("catalog_no") or "").strip().upper()
    if DLSITE_CODE.fullmatch(cat):
        ids.add(_norm("dlsite", cat))
    return ids


def label(store_id):
    return LABELS.get(store_id.split(":", 1)[0], "store no.")
