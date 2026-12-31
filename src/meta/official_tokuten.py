"""Find a game's tokuten dramas on its official site.

Game sites list what each shop adds to a pre-order on their product page (製品情報, 特装版, 店舗別特典):
a heading for the shop or edition, then ◆ / ★ bullets for each bonus, and for a drama its 『title』, 【出演】
cast and 【内容】. This reads those pages as plain text, so it doesn't depend on any one site's markup, and
returns the audio bonuses (drama CDs, voice drama codes, streaming dramas) as tokuten candidates:
{title, store, edition, cast, note, url}.
"""
import re
import unicodedata
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup

USER_AGENT = "Mozilla/5.0 (OtomeCDBrowser)"
MARKERS = "◆★◇☆■●▼▶◎"
STORES = [
    ("アニメイト", r"アニメイト|animate"),
    ("ステラワース", r"ステラワース|stellaworth"),
    ("ステラプレイヤー", r"ステラプレイヤー"),
    ("ティームストア", r"ティーム\s*ストア|team\s*store|ティームEC"),
    ("ebten", r"ebten"),
    ("WonderGOO", r"wonder\s*goo"),
    ("アリスNET", r"アリス\s*NET"),
    ("あみあみ", r"あみあみ"),
    ("Amazon", r"amazon"),
    ("楽天ブックス", r"楽天"),
    ("ゲーマーズ", r"ゲーマーズ|gamers"),
    ("とらのあな", r"とらのあな"),
    ("メロンブックス", r"メロンブックス"),
    ("HMV", r"HMV"),
    ("ソフマップ", r"ソフマップ"),
    ("ポケットドラマCD", r"ポケットドラマ|ポケドラ"),
    ("びっく宝島", r"びっく宝島"),
    ("ネオ・ウィング", r"ネオ[・･]?\s*ウィング|neowing"),
    ("らぶカル", r"らぶカル"),
    ("セブンネット", r"セブンネット"),
    ("TSUTAYA", r"TSUTAYA|ツタヤ"),
    ("DMM", r"DMM"),
    ("公式通販", r"公式通販|公式ショップ|公式ストア"),
]
STORE_RES = [(n, re.compile(p, re.I)) for n, p in STORES]
HEAD_RE = re.compile(r"特典|特装|限定|セット|通販|フェア|予約|通常版|豪華版|パック|ストア|同梱|店舗", re.I)
AUDIO_RE = re.compile(r"ドラマ|ボイス|CD|音声|音源|Voice", re.I)
NOT_DRAMA = re.compile(r"サウンドトラック|OST|主題歌|ソング|壁紙|小冊子|ブックレット|カード$", re.I)
# goods that come with a set (cards, badges, booklets…): never a drama, and never the set's / edition's name
GOODS_RE = re.compile(r"カード|バッジ|ブロマイド|アクリル|クリアファイル|ポスター|タペストリー|ステッカー|しおり|色紙|クロス|フォト|"
                      r"イラスト|小冊子|ペーパー|フィギュア|キーチェーン|スタンド|壁紙|パネル|タオル|ジャケット|ブックレット|台本|"
                      r"ポーチ|キーホルダー|ラバー|缶|チャーム|ポストカード", re.I)


def _is_audio(line):
    """A line naming an audio bonus. "ドラマストリーミングコードカード" is a drama even though it's a card; "CDジャケット
    サイズイラストカード" isn't."""
    if re.search(r"ドラマ|ボイス|音声|朗読", line):
        return not re.search(r"サウンドトラック|OST|主題歌|ソング|台本", line, re.I)
    return bool(AUDIO_RE.search(line)) and not NOT_DRAMA.search(line) and not GOODS_RE.search(line)


def _edition_name(line):
    return re.sub(r"(?:セット)?の?内容$", "", line).strip() or line


QUOTED = re.compile(r"[『「“]([^』」”\n]{2,120})[』」”]")
LINK_RE = re.compile(r"product|info|goods|item|special|edition|tokuten|bonus|benefit|limited|package|shop|store|特典|特装|限定|製品|商品|店舗|購入", re.I)
GUESS = ("product/", "info/", "products/", "goods/", "special/", "tokuten/", "bonus/", "benefit/")
MAX_PAGES = 12


def _norm(text):
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", text or "")).lower()


def store_of(text):
    for name, rx in STORE_RES:
        if rx.search(text or "") or rx.search(re.sub(r"\s+", "", text or "")):
            return name
    return ""


def _lines(html):
    soup = BeautifulSoup(html, "html.parser")
    for t in soup(["script", "style", "noscript", "nav", "header", "footer"]):
        t.decompose()
    out = []
    for raw in soup.get_text("\n").splitlines():
        line = raw.strip().replace("　", " ").strip()
        if not line:
            continue
        if line[0] in MARKERS and len(line) > 1:        # "◆録り下ろし…" -> marker + text
            out += [line[0], line[1:].strip()]
        else:
            out.append(line)
    merged, i = [], 0
    while i < len(out):                                 # a shop name split over two lines (ティーム / ストア)
        if i + 1 < len(out) and len(out[i]) <= 12 and len(out[i + 1]) <= 12 and out[i] not in MARKERS and out[i + 1] not in MARKERS \
                and not store_of(out[i]) and not store_of(out[i + 1]) and not re.search(r"[『「“]", out[i]) \
                and store_of(out[i] + out[i + 1]):
            merged.append(out[i] + out[i + 1]); i += 2
        else:
            merged.append(out[i]); i += 1
    joined, i = [], 0
    while i < len(merged):
        if len(merged[i]) == 1 and merged[i] not in MARKERS and i + 1 < len(merged) and merged[i + 1] not in MARKERS:
            joined.append(merged[i] + merged[i + 1]); i += 2
        else:
            joined.append(merged[i]); i += 1
    return joined


def _is_head(lines, i):
    line = lines[i]
    return (line not in MARKERS and len(line) <= 40 and not line.startswith("※") and not re.search(r"[。、]", line)
            and (i == 0 or lines[i - 1] not in MARKERS)
            and bool(store_of(line) or HEAD_RE.search(line))
            and (i + 1 < len(lines) and lines[i + 1] in MARKERS
                 # a shop name, then the edition's name, then the bullets
                 or (store_of(line) and len(line) <= 20 and i + 2 < len(lines) and lines[i + 2] in MARKERS)))


def _cast(block):
    names = re.findall(r"[（(]\s*c\.?v\.?\s*[:：.]?\s*([^）)]+)[）)]", "\n".join(block), re.I)
    return [re.sub(r"\s+", "", n) for n in names]


EDITION_RE = re.compile(r"特装版|限定版|BOX|ボックス|予約特典|通常版|豪華版|早期|店舗特典|フェア|セット")
TITLE_LINE = re.compile(r"^[『「“](.{2,120})[』」”]$")


def _parse_by_title_lines(lines):
    """Pages without bullets: a line naming the bonus (ドラマCD, ドラマストリーミングコード…) followed by its
    「title」 on the next line, under a heading for the shop or edition."""
    store, edition, items = "", "", []
    for i, line in enumerate(lines):
        line = re.sub(r"^ご購入はこちら", "", line)
        inline = re.match(r"^(?:[^「『]{0,12})(?:ドラマ|ボイス)[^「『]{0,10}[「『]([^」』]{2,120})[」』]", line)
        if line.startswith("※"):          # a footnote; the page's text can run the next shop's name onto it (…のみ。ebten)
            line = line.rsplit("。", 1)[1].strip() if "。" in line else ""
        if not line or line in MARKERS or (len(line) > 30 and not inline):
            continue
        audio = _is_audio(line)
        if inline and audio:
            items.append({"title": inline.group(1).strip(), "store": store, "edition": edition, "cast": [], "note": ""})
            continue
        if audio and (re.search(r"ドラマ|CD", line)):
            m = next((TITLE_LINE.match(lines[k]) for k in (i + 1, i + 2) if k < len(lines) and TITLE_LINE.match(lines[k])), None)
            if m:
                items.append({"title": m.group(1).strip(), "store": store, "edition": edition, "cast": [], "note": ""})
                j, cast = i + 3, []
                while j < len(lines) and len(cast) < 8 and not lines[j].startswith("【"):
                    c = re.search(r"[（(]\s*c\.?v\.?\s*[:：.]?\s*([^）)]+)[）)]", lines[j], re.I)
                    if c:
                        cast.append(re.sub(r"\s+", "", c.group(1)))
                    elif lines[j] in MARKERS:
                        break
                    j += 1
                items[-1]["cast"] = cast
                items[-1]["note"] = ("CV: " + ", ".join(dict.fromkeys(cast))) if cast else ""
            continue
        if audio:
            continue
        sname = store_of(line)
        if sname:
            prev, store = store, sname
            rest = next(rx for n, rx in STORE_RES if n == sname).sub("", re.sub(r"\s+", "", line))
            rest = re.sub(r"^店舗特典|^(?:\.co\.jp|限定|特典|有償特典|店舗特典)+$", "", rest)
            at_start = next(rx for n, rx in STORE_RES if n == sname).match(re.sub(r"\s+", "", line))
            if rest and GOODS_RE.search(rest):      # "アニメイト限定小冊子": goods in that shop's set, not a new set
                edition = edition if sname == prev else ""
            else:
                edition = _edition_name(line) if rest and at_start and HEAD_RE.search(rest) else ""
        elif len(line) <= 24 and EDITION_RE.search(line) and not re.search(r"[。、]|円", line) and not GOODS_RE.search(line):
            edition = _edition_name(line)
            store = "" if re.search(r"特装版|限定版|BOX|ボックス|予約特典|通常版|豪華版", line) else store
    return items


def parse_page(html, default_edition=""):
    """Audio bonuses listed on one page of a game's site."""
    lines = _lines(html)
    by_title = _parse_by_title_lines(lines)
    page_has_tokusou = any("特装版" in l for l in lines)
    store, edition = "", default_edition or ("特装版" if page_has_tokusou else "")
    items, i = [], 0
    while i < len(lines):
        if _is_head(lines, i):
            s = store_of(lines[i])
            if s:
                same, store = s == store, s
                rest = next(rx for n, rx in STORE_RES if n == s).sub("", re.sub(r"\s+", "", lines[i]))
                edition = "" if re.fullmatch(r"(?:\.co\.jp|限定|特典|有償特典|店舗特典)*", rest) else \
                    (edition if GOODS_RE.search(rest) and same else _edition_name(lines[i]))
            elif not GOODS_RE.search(lines[i]):
                edition = _edition_name(lines[i])
            i += 1
            continue
        if lines[i] in MARKERS:
            j = i + 1
            while j < len(lines) and lines[j] not in MARKERS and not _is_head(lines, j):
                j += 1
            block = lines[i + 1:j]
            text = "\n".join(block)
            if block and _is_audio(block[0]):
                q = next((m for l in block if re.search(r"ドラマ|CD", l) for m in [QUOTED.search(l)] if m), None) or QUOTED.search(text)
                if q or re.search(r"ドラマ|CD", block[0]):
                    title = (q.group(1) if q else block[0]).strip()
                    cast = _cast(block)
                    items.append({"title": title, "store": store, "edition": edition,
                                  "cast": cast, "note": ("CV: " + ", ".join(dict.fromkeys(cast))) if cast else ""})
            i = j
            continue
        i += 1
    seen, out = set(), []
    for it in items + by_title:
        k = (it["store"], _norm(it["title"]))
        if k not in seen:
            seen.add(k)
            out.append(it)
    return out


def _fetch(url):
    """(html, final url): a game's link often redirects (VNDB's cendrillon_phalika -> cendrillon_palika), and the
    pages under it have to be built from where it ended up."""
    r = requests.get(url, headers={"User-Agent": USER_AGENT}, timeout=15)
    r.raise_for_status()
    if not r.encoding or r.encoding.lower() == "iso-8859-1":
        r.encoding = r.apparent_encoding
    return r.text, r.url


def _get(url):
    return _fetch(url)[0]


def _product_links(html, base):
    host = urlparse(base).netloc
    found = []
    for a in BeautifulSoup(html, "html.parser").find_all("a", href=True):
        u = urljoin(base, a["href"]).split("#")[0]
        p = urlparse(u)
        if p.scheme in ("http", "https") and p.netloc == host and u.rstrip("/") != base.rstrip("/") \
                and LINK_RE.search(p.path + " " + a.get_text(" ")) and u not in found:
            found.append(u)
    return found


def find(official_url, known_titles=()):
    """Read the official page and its product pages. Returns {url, pages, items}; items carry exists=True when the
    tokuten (same title) is already in known_titles."""
    if not re.match(r"^https?://", official_url or ""):
        raise ValueError("This game has no official page link yet. Add one first (or link it to VNDB).")
    try:
        home, official_url = _fetch(official_url)
    except requests.RequestException as e:
        raise ValueError(f"Couldn't open the official page: {e}")
    pages = [official_url]
    base = official_url if official_url.endswith("/") else official_url + "/"
    linked = _product_links(home, official_url)
    # /info/ and /product/ are where the shop bonuses usually are, even when the top page doesn't link them
    first = [urljoin(base, g) for g in ("info/", "product/")]
    todo = list(dict.fromkeys([u for u in first if u.rstrip("/") not in {x.rstrip("/") for x in linked}] + linked))
    if len(linked) < 2:
        todo += [urljoin(base, g) for g in GUESS if urljoin(base, g) not in todo]
    items = [dict(it, url=official_url) for it in parse_page(home)]
    done = {official_url.rstrip("/")}
    i = 0
    while i < len(todo) and len(pages) < MAX_PAGES:
        u = todo[i]; i += 1
        if u.rstrip("/") in done:
            continue
        done.add(u.rstrip("/"))
        try:
            html, final = _fetch(u)
        except requests.RequestException:
            continue
        pages.append(final)
        items += [dict(it, url=final) for it in parse_page(html)]
        # one level deeper for listing pages: /info/ -> /info/shop.php, /info/limited.php …
        if re.search(r"info|product|goods|tokuten|bonus|benefit|edition", urlparse(final).path, re.I)                 and urlparse(final).path.rstrip("/").count("/") <= urlparse(base).path.rstrip("/").count("/") + 1:
            here = urlparse(final).path.rsplit("/", 1)[0] + "/"
            deeper = [v for v in _product_links(html, final)
                      if urlparse(v).path.startswith(here) and v.rstrip("/") not in done and v not in todo]
            todo[i:i] = deeper                  # read these before the other top-level pages
    seen, out = set(), []
    known = {_norm(t) for t in known_titles}
    with_store = {_norm(it["title"]) for it in items if it["store"]}
    for it in items:
        k = (it["store"], _norm(it["title"]))
        if k in seen or (not it["store"] and k[1] in with_store):
            continue
        seen.add(k)
        it["exists"] = _norm(it["title"]) in known
        out.append(it)
    return {"url": official_url, "pages": pages, "items": out}
