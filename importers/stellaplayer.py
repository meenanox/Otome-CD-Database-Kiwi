"""ステラプレイヤー (stellaplayer.jp) — Stellaworth's download store.

The site is a static Next.js shell: every page asks one public GraphQL API for
its data, so instead of scraping pages we ask it too (no login needed):

    POST https://api.stellaplayer.jp/graphql
        products(page, first <= 100, filter)   list / keyword search (title, cast)
        product(id)                            a single release; aliased, many per call
        categories                             ドラマ / シチュエーション / 歌・サントラ / ラジオ・トーク

Introspection is off; the field names come from the site's own queries.
Every field can be asked for in the list query, so the whole store (~2,300
products) is 23 requests.

Each product has creators[] tagged with creator_group_id (1 CV, 2 シナリオ,
3 イラスト), series[], genres[], top_category (GIRLS / BL / GENERAL),
audio_tracks (names only, no lengths) and its description as blocks
(headline / text / youtube / image) for the product and its bonus.
is_adult is never set, so "Adult" comes from the description (18歳以上推奨 …).
There's no series filter: series import looks the series up in an index
built from a lean pass over the list.

    python -m importers.stellaplayer             every product, raw, to stellaplayer_all_cds.json
    python -m importers.stellaplayer --fresh     start over instead of resuming
    python tools/build_catalog.py stellaplayer         that file -> the offline catalog

Once the catalog is built, search, links and series are answered from it
without the web; a newer dump file is converted again automatically.
"""
import json
import os
import re
import time
from datetime import datetime, timedelta, timezone
from urllib.parse import urlparse

import requests

from .base import Source, SourceError, audio_bonuses, unreachable
from .dlsite import CV_RE
from .rukoji import clean, series_order

SITE = "https://www.stellaplayer.jp"
API = "https://api.stellaplayer.jp/graphql"
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DUMP_FILE = os.path.join(ROOT, "JSONS", "stellaplayer_all_cds.json")
PAGE_SIZE = 100                 # the API refuses more

PRODUCT_FIELDS = """
    id name sale_status preorder_starts_at release_schedule publish_starts_at current_price
    is_adult is_online_only is_monopoly top_category contents_size
    has_original_bonus has_maker_bonus has_set_purchase_bonus
    audio_tracks sample_audios converted_descriptions_blocks converted_featured_images
    brand { id name } category { id name } series { id name } genres { id name }
    creators { id name creator_group_id }
"""
LIST_QUERY = """query($page: Int, $first: Int, $filter: ProductsFilter!) {
  products(page: $page, first: $first, filter: $filter) {
    data { %s }
    paginatorInfo { total lastPage currentPage }
  }
}""" % PRODUCT_FIELDS
SERIES_SCAN_QUERY = """query($page: Int) {
  products(page: $page, first: 100, filter: {order_field: PUBLISH_STARTS_AT, order_direction: ASC}) {
    data { id series { id name } }
    paginatorInfo { lastPage }
  }
}"""

VOICE_ACTOR, SCENARIO_WRITER, ILLUSTRATOR = "1", "2", "3"
CD_TYPES = {"ドラマ": "Drama CD", "シチュエーション": "Situation CD", "歌・サントラ": "Music", "ラジオ・トーク": "Talk CD"}
ADULT_RE = re.compile(r"R-?18|18禁|18歳以上|成人向け")
STORY_RE = re.compile(r"ストーリー|あらすじ|イントロダクション|物語|story", re.I)
CHARA_RE = re.compile(r"キャラクター|登場人物|キャスト|character", re.I)
CV_LINE_RE = re.compile(r"^\s*(?:(.{1,30}?)[\s　]+)?(?:CV|cv|ＣＶ|Cv)\s*[.:：．・]?\s*(.+?)\s*$")
READING_RE = re.compile(r"\s*[（(][ぁ-ゖー・\s]+[）)]\s*$")
PRODUCT_URL_RE = re.compile(r"/product/(\d+)")
SERIES_TTL = 3600


def squash(s):
    return re.sub(r"[\s　]+", "", s or "")


def release_date(p):
    rs = p.get("release_schedule") or ""
    if re.match(r"\d{4}-\d{2}-\d{2}", rs):
        return rs[:10]
    ps = p.get("publish_starts_at")
    if ps:          # UTC; the store is in Japan
        t = datetime.strptime(ps[:19], "%Y-%m-%dT%H:%M:%S").replace(tzinfo=timezone.utc)
        return (t + timedelta(hours=9)).strftime("%Y-%m-%d")
    return None


def blocks(p, part="product"):
    return (((p.get("converted_descriptions_blocks") or {}).get(part) or {}).get("blocks")) or []


def sections(bl):
    """Description blocks -> [(heading, [text, ...])]; text before any headline has heading ''."""
    out = [("", [])]
    for b in bl:
        if b.get("type") == "headline":
            out.append((clean(b.get("title")), []))
        elif b.get("type") == "text" and (b.get("text") or "").strip():
            out[-1][1].append(b["text"].strip())
    return [(h, t) for h, t in out if h or t]


def characters_from(text):
    """'有森七星（ありもりななせ）\\ncv.彩和矢', 'ロキ　cv.熊谷健太郎' and '七星（CV：彩和矢）'
    -> {squashed VA name: character}"""
    cast = {}
    lines = [l.strip() for l in text.splitlines()]
    for i, line in enumerate(lines):
        m = CV_LINE_RE.match(line)
        if not m:
            continue
        char = m.group(1)
        if not char:        # the character is on the line above
            prev = next((l for l in reversed(lines[:i]) if l), "")
            char = prev if prev and not CV_LINE_RE.match(prev) and len(prev) <= 40 else None
        if char:
            cast.setdefault(squash(m.group(2)), READING_RE.sub("", char).strip(" ・●■◆"))
    for m in CV_RE.finditer(text):
        cast.setdefault(squash(m.group(2)), m.group(1))
    return cast


def parse_product(p):
    """One GraphQL product (as the list or detail query returns it) -> normalised record."""
    pid = str(p["id"])
    rec = {"source": "stellaplayer", "source_id": pid, "source_url": f"{SITE}/product/{pid}",
           "title": clean(p.get("name")), "voice_actors": [], "tags": [], "tracks": [], "bonuses": [],
           "links": []}
    rec["title_jp"] = rec["title"]
    rec["release_date"] = release_date(p)
    rec["label"] = clean((p.get("brand") or {}).get("name")) or None
    category = clean((p.get("category") or {}).get("name"))
    rec["cd_type"] = CD_TYPES.get(category, category or None)
    if p.get("series"):
        rec["series"] = clean(p["series"][0]["name"])
        rec["series_id"] = str(p["series"][0]["id"])
        rec["series_order"] = series_order(None, rec["title"])
    rec["genres"] = [clean(g["name"]) for g in p.get("genres") or [] if g.get("name")]

    secs = sections(blocks(p))
    whole = "\n".join(t for _, ts in secs for t in ts)
    story = [t for h, ts in secs if not h or STORY_RE.search(h) for t in ts]
    chars = [t for h, ts in secs if h and CHARA_RE.search(h) for t in ts]
    rec["synopsis"] = "\n\n".join(story) or None
    rec["characters"] = "\n\n".join(chars) or None
    if re.search(r"ダミーヘッド|バイノーラル", whole):
        rec["dummy_head"] = True

    cast = characters_from(whole)
    people = {VOICE_ACTOR: [], SCENARIO_WRITER: [], ILLUSTRATOR: []}
    for c in p.get("creators") or []:
        name = clean(c.get("name"))
        group = people.get(str(c.get("creator_group_id")))
        if name and group is not None and name not in group:
            group.append(name)
    rec["voice_actors"] = [{"name": n, "name_jp": n, "character": cast.get(squash(n))}
                           for n in people[VOICE_ACTOR]]
    rec["scenario"] = "、".join(people[SCENARIO_WRITER]) or None
    rec["illustrator"] = "、".join(people[ILLUSTRATOR]) or None

    adult = bool(p.get("is_adult")) or bool(ADULT_RE.search(whole))
    bl = p.get("top_category") == "BL" or "BL" in rec["genres"]
    rec["tags"] = ["Adult" if adult else "All-Ages"] + (["BL"] if bl else [])

    visible = [t for t in (p.get("audio_tracks") or {}).get("tracks") or [] if not t.get("hidden")]
    rec["tracks"] = [{"no": n, "title": clean(t.get("name")), "duration": None}
                     for n, t in enumerate(visible, 1)]

    bonus = sections(blocks(p, "bonus"))
    items = audio_bonuses([h for h, _ in bonus if h] or [ts[0].splitlines()[0] for _, ts in bonus if ts])
    if items:
        rec["bonuses"] = [{"store": "ステラプレイヤー", "items": items}]

    images = p.get("converted_featured_images") or {}
    rec["cover_url"] = images.get("800x800_png") or images.get("800x800_webp") or next(iter(images.values()), None)

    rec["links"].append({"label": "ステラプレイヤー", "url": rec["source_url"], "note": None})
    for b in blocks(p):
        if b.get("type") == "youtube" and b.get("url"):
            rec["links"].append({"label": "YouTube", "url": b["url"], "note": None})
    return {k: v for k, v in rec.items() if v not in (None, "", [])} | {
        "voice_actors": rec["voice_actors"], "tags": rec["tags"], "tracks": rec["tracks"],
        "bonuses": rec["bonuses"], "links": rec["links"]}


def load_dump(path=DUMP_FILE):
    """The raw products saved by dump(), or None when there is no dump yet."""
    if not os.path.exists(path):
        return None
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def convert(raw):
    """Raw dump -> (records by id, series by id) for the offline catalog."""
    products = raw.get("products") if isinstance(raw, dict) else None
    if not isinstance(products, list):
        raise SourceError("That file doesn't look like a stellaplayer dump (no 'products' list).")
    records, series = {}, {}
    for p in products:
        rec = parse_product(p)
        records[rec["source_id"]] = rec
        if rec.get("series_id"):
            s = series.setdefault(rec["series_id"], {"id": rec["series_id"], "name": rec["series"],
                                                     "url": f"{SITE}/archive", "count": 0})
            s["count"] += 1
    return records, series


# ---------------------------------------------------------------- source

class StellaPlayerSource(Source):
    key = "stellaplayer"
    name = "ステラプレイヤー"
    homepage = SITE
    description = "Stellaworth's download store — situation & drama works (GIRLS / BL / 一般), via its " \
                  "GraphQL API, or offline from a local catalog once built."
    supports = ("series", "url", "search", "catalog")
    delay = 0.5
    dump_file = DUMP_FILE

    def __init__(self):
        super().__init__()
        self._series = None     # (built_at, {series_id: {"name", "ids"}})
        self._last = 0.0

    def gql(self, query, **variables):
        wait = self.delay - (time.time() - self._last)
        if wait > 0:
            self.sleep(wait)
        self._last = time.time()
        try:
            r = self.http.post(API, json={"query": query, "variables": variables}, timeout=40,
                               headers={"Origin": SITE, "Referer": SITE + "/"})
        except requests.RequestException as e:
            raise SourceError(unreachable(self.name)) from e
        if r.status_code >= 400:
            raise SourceError(unreachable(self.name))
        try:
            d = r.json()
        except ValueError as e:
            raise SourceError(f"{self.name} sent something that isn't JSON") from e
        if d.get("errors"):
            raise SourceError(f"{self.name}: {d['errors'][0].get('message')}")
        return d["data"]

    def products(self, page=1, first=PAGE_SIZE, **filter):
        return self.gql(LIST_QUERY, page=page, first=first, filter=filter)["products"]

    def products_by_id(self, ids):
        """Raw products for ids, 50 per request (aliased product(id) calls); unknown ids are skipped."""
        out = []
        ids = [str(i) for i in ids]
        for i in range(0, len(ids), 50):
            chunk = ids[i:i + 50]
            # one fragment, not the field list per alias: large request bodies get a 403
            q = "{ %s } fragment F on Product { %s }" % (
                " ".join(f'p{n}: product(id: "{pid}") {{ ...F }}' for n, pid in enumerate(chunk) if pid.isdigit()),
                PRODUCT_FIELDS)
            d = self.gql(q)
            out += [d[k] for k in sorted(d, key=lambda k: int(k[1:])) if d[k]]
        return out

    def series_index(self, log=None):
        """{series_id: {"name", "ids"}} for the whole store, from a lean pass over the list (cached)."""
        if self._series and time.time() - self._series[0] < SERIES_TTL:
            return self._series[1]
        index, page, last = {}, 1, 1
        while page <= last:
            if log:
                log(f"Reading the series list — page {page}/{last}")
            d = self.gql(SERIES_SCAN_QUERY, page=page)["products"]
            last = d["paginatorInfo"]["lastPage"]
            for p in d["data"]:
                for s in p.get("series") or []:
                    e = index.setdefault(str(s["id"]), {"name": clean(s["name"]), "ids": []})
                    e["ids"].append(str(p["id"]))
            page += 1
        self._series = (time.time(), index)
        return index

    def _series_info(self, sid, name, count=None):
        return {"id": str(sid), "name": name, "name_jp": name, "count": count,
                "url": f"{SITE}/archive", "source": self.key}

    # --- offline catalog -------------------------------------------------------
    def _fill(self, cat, raw):
        records, series = convert(raw)
        for rid, rec in records.items():
            cat.put(rid, rec, merge=False)
        cat.series.update(series)
        cat.progress["converted"] = raw.get("scraped_at")
        cat.data["complete"] = bool(raw.get("complete"))
        cat.save()

    def catalog(self):
        """The offline catalog, converted again first when the dump file is newer; None if never built."""
        from core import catalogs
        saved = catalogs.saved_at(self.key)
        if saved and os.path.exists(self.dump_file) and saved < os.path.getmtime(self.dump_file):
            raw = load_dump(self.dump_file)
            if raw and raw.get("complete"):
                self._fill(catalogs.Catalog.open_for_build(self.key), raw)
        cat = catalogs.Catalog.load(self.key) if saved else None
        return cat if cat and cat.records else None

    def build_catalog(self, cat, details=False, log=print, should_stop=lambda: False):
        """Convert stellaplayer_all_cds.json into the catalog. The API is read first only when the
        file is missing or unfinished, or when "start over" was asked for (progress was reset)."""
        raw = load_dump(self.dump_file)
        refresh = cat.records and "converted" not in cat.progress
        if not raw or not raw.get("complete") or refresh:
            log("download", 0, 0, f"reading {SITE} → {os.path.basename(self.dump_file)}")
            self.stop_check = should_stop
            try:
                raw = self.dump(self.dump_file, log=lambda msg: log("download", 0, 0, msg.strip()))
            finally:
                self.stop_check = lambda: False
        log("convert", 0, 1, f"converting {len(raw['products'])} products")
        self._fill(cat, raw)
        log("done", 1, 1, f"{len(cat.records)} works, {len(cat.series)} series")

    @staticmethod
    def _out(rec):
        from core import catalogs
        out = catalogs.public(rec)
        out["tags"] = list(rec.get("tags", []))
        out["voice_actors"] = [dict(v) for v in rec.get("voice_actors", [])]
        return out

    # --- public API ---------------------------------------------------------
    def check(self):
        total = self.products(first=1)["paginatorInfo"]["total"]
        cat = self.catalog()
        return f"The API is up ({total} products)" + (f"; offline catalog has {len(cat.records)}" if cat else "")

    def handles_url(self, url):
        return "stellaplayer.jp" in (urlparse(url).netloc or "")

    def search(self, query, releases=True):
        query = query.strip()
        cat = self.catalog()
        if cat:
            series = [self._series_info(s["id"], s["name"], s.get("count")) for s in cat.search_series(query)]
            hit = cat.get(query) if query.isdigit() else None
            recs = [self._out(r) for r in ([hit] if hit else cat.search_records(query, limit=40))] if releases else []
            return {"series": series, "releases": recs}
        m = PRODUCT_URL_RE.search(query)
        if m or query.isdigit():
            raw = self.products_by_id([m.group(1) if m else query])
        else:
            raw = self.products(first=40, keyword=query)["data"]
        series = {}
        for p in raw:
            for s in p.get("series") or []:
                series.setdefault(str(s["id"]), self._series_info(s["id"], clean(s["name"])))
        if self._series:        # counts are free once the index exists
            for sid, info in series.items():
                info["count"] = len(self._series[1].get(sid, {}).get("ids", [])) or None
        return {"series": list(series.values()),
                "releases": [parse_product(p) for p in raw] if releases else []}

    def series_releases(self, series_id):
        cat = self.catalog()
        if cat and str(series_id) in cat.series:
            s = cat.series[str(series_id)]
            recs = [self._out(r) for r in cat.series_records(series_id)]
            return self._series_info(series_id, s["name"], len(recs)), recs
        entry = self.series_index().get(str(series_id))
        if not entry:
            raise SourceError(f"{self.name} has no series {series_id}.")
        records = [parse_product(p) for p in self.products_by_id(entry["ids"])]
        records.sort(key=lambda r: (r.get("series_order") is None, r.get("series_order") or 0,
                                    r.get("release_date") or "", r["title"]))
        return self._series_info(series_id, entry["name"], len(records)), records

    def fetch_url(self, url):
        m = PRODUCT_URL_RE.search(urlparse(url).path)
        if not m:
            raise SourceError("Paste a stellaplayer.jp product link (…/product/1234).")
        cat = self.catalog()
        rec = cat.get(m.group(1)) if cat else None
        if rec:
            return {"kind": "release", "series": None, "releases": [self._out(rec)]}
        raw = self.products_by_id([m.group(1)])         # newer than the catalog: ask the site
        if not raw:
            raise SourceError("Couldn't find that product on stellaplayer.jp.")
        return {"kind": "release", "series": None, "releases": [parse_product(raw[0])]}

    # --- raw dump ------------------------------------------------------------
    def dump(self, path=DUMP_FILE, fresh=False, log=print):
        """Every product, exactly as the API sends it, into one JSON file.

        Pages are read oldest first, so new releases land at the end and a stopped
        run resumes from the next page. Saved after every page."""
        old = None if fresh else load_dump(path)
        data = old if old and not old.get("complete") else {
            "source": SITE, "api": API, "scraped_at": None, "complete": False,
            "next_page": 1, "total": None, "products": []}
        if old and old.get("complete") and not fresh:
            data["products"] = old["products"]      # re-read every page, updating products in place
        have = {str(p["id"]): n for n, p in enumerate(data["products"])}
        page, last = data["next_page"], None
        while last is None or page <= last:
            d = self.products(page=page, order_field="PUBLISH_STARTS_AT", order_direction="ASC")
            last, data["total"] = d["paginatorInfo"]["lastPage"], d["paginatorInfo"]["total"]
            for p in d["data"]:
                pid = str(p["id"])
                if pid in have:
                    data["products"][have[pid]] = p
                else:
                    have[pid] = len(data["products"])
                    data["products"].append(p)
            page += 1
            data["next_page"] = page
            data["complete"] = page > last
            data["scraped_at"] = datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")
            self._save(path, data)
            log(f"  page {page - 1}/{last}  {len(data['products'])}/{data['total']} products")
        return data

    @staticmethod
    def _save(path, data):
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False)
        os.replace(tmp, path)


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(description="Dump every stellaplayer.jp product to a local JSON file.")
    ap.add_argument("--out", default=DUMP_FILE)
    ap.add_argument("--fresh", action="store_true", help="start over instead of resuming")
    args = ap.parse_args(argv)
    print(f"Dumping {SITE} → {args.out}")
    try:
        data = StellaPlayerSource().dump(args.out, fresh=args.fresh)
    except KeyboardInterrupt:
        print("Stopped — run again to resume.")
        return 1
    print(f"Done: {len(data['products'])} products.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
