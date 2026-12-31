"""Base class every online source ("repository") implements.

A source turns an external site into normalised *records* — plain dicts with
the keys below — so the rest of the app never cares where data came from.

    source, source_id, source_url
    title, title_jp, release_date (YYYY-MM-DD), catalog_no, jan
    label, series, series_jp, series_order
    cd_type         the kind of CD in the site's own words; core/facts.py makes it one of KINDS
    runtime         "64:12", "64 min", "63:52 / 62:00" for two discs
    tags            ["All-Ages" | "Adult" | "BL", ...]; the first two become the audience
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


# A site that didn't answer, said no or errored: one short phrase for the results. The status code and
# the URL used to be in the message too, which turned a search over a dozen sites into a wall of
# "HTTP 403 for https://…"; that detail now stays with the exception that was raised (`from e`), for
# whoever reads the console.
UNREACHABLE = "unreachable"


def unreachable(name):
    """The one-line failure message for a source: "FANZA: unreachable"."""
    return f"{name}: {UNREACHABLE}"


def short_error(exc, name=""):
    """One short line for a source that failed, whatever it failed with. A SourceError already carries a
    message written for a reader; anything else (a requests exception, a parse crash) is a puzzle nobody
    wants in a results list, so it becomes "unreachable"."""
    text = str(exc).strip()
    if type(exc).__name__ == "SourceError" and len(text) <= 60 and not re.search(r"https?://|\bHTTP \d", text):
        return text
    return unreachable(name) if name else UNREACHABLE


# ---------------------------------------------------------------- store bonuses
# A shop's 特典 box mixes the drama CDs you want with posters, bromides, badges, booklets and lottery
# prizes. Only listenable bonuses are kept (see audio_bonuses); the goods are dropped on import.
BONUS_RUNTIME = re.compile(r"\d{1,3}[:：]\d{2}")     # "(16:37)": a drama CD always quotes its length
BONUS_AUDIO = re.compile(
    r"(?<![A-Za-z])CD|ＤＬ|(?<![A-Za-z])DL|ダウンロード|配信|音声|ボイス|ドラマ|トーク|ラジオ|コメント|"
    r"ストーリー|ソング|唄|歌|ASMR|BGM|MP3|WAV|FLAC", re.I)
BONUS_GOODS = re.compile(
    r"クリアファイル|ポスター|ブロマイド|カード|色紙|アクスタ|アクリル|バッジ|タペストリー|ファイル|"
    r"下敷き|しおり|ステッカー|シール|タオル|Tシャツ|トート|バッグ|キーホルダー|チャーム|ストラップ|"
    r"ラバー|コースター|ペーパー|ブックレット|小冊子|冊子|壁紙|写真|フォト|プリント|グッズ|抽選|"
    r"サイン|直筆|パネル|ぬいぐるみ|フィギュア|うちわ|扇子|ポーチ|ジグソー|イラスト|絵柄|ジャケット|"
    r"表紙|フェア|応募|キャンペーン|スタンプ|(?<![A-Za-z])SS(?![a-z])", re.I)


def is_audio_bonus(text):
    """Is this store bonus something you can listen to? A quoted runtime ("(16:37)") says yes. Otherwise the
    last thing the item names decides: shops write "ジャケット絵柄の缶バッジ＋書き下ろしミニドラマCD" for a
    bonus CD, and "連動特典として【書き下ろしSS収録小冊子】をプレゼント" for a booklet. An item that names
    neither ("悪戯") is kept — the stores often list a drama by its title alone."""
    text = str(text or "")
    if not text.strip():
        return False
    if BONUS_RUNTIME.search(text):
        return True
    audio = max((m.start() for m in BONUS_AUDIO.finditer(text)), default=-1)
    goods = max((m.start() for m in BONUS_GOODS.finditer(text)), default=-1)
    return audio >= goods


def audio_bonuses(items):
    """The bonuses worth keeping out of a 特典 list, in order."""
    return [i for i in items or [] if is_audio_bonus(i)]


def audio_bonus_groups(groups):
    """[{store, items}] with the goods-only items dropped and any store left with nothing dropped too.
    A store heading with no items under it stays: some sites put the drama's own name there."""
    out = []
    for g in groups or []:
        items = g.get("items") or []
        kept = audio_bonuses(items)
        if items and not kept:
            continue
        out.append({**g, "items": kept})
    return out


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
            raise SourceError(unreachable(self.name)) from e
        if r.status_code >= 400:
            raise SourceError(unreachable(self.name))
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
