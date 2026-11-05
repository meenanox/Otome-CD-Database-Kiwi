"""What the phone screens call (Mobile Lite M3).

One entry point, call(method, args) -> JSON, answered on the phone. From M5 the app can
send some methods to the PC instead when it's on home Wi-Fi; the screens don't change.
"""
import json
import os
import sys
import time

_last_search = []       # full records of the last search, so "Add" can save one


def init(files_dir):
    """Point the shared code at the phone's storage. Runs before anything imports core."""
    os.environ["OTOME_DATA_DIR"] = os.path.join(files_dir, "data")
    os.environ["OTOME_JSON_DIR"] = os.path.join(files_dir, "json")


def call(method, args_json="{}"):
    started = time.time()
    try:
        if method not in METHODS:
            raise ValueError(f"Unknown call {method}")
        out = {"ok": True, "data": METHODS[method](**json.loads(args_json or "{}"))}
    except Exception as e:
        out = {"ok": False, "error": str(e) or type(e).__name__, "kind": type(e).__name__}
    out["ms"] = round((time.time() - started) * 1000)
    return json.dumps(out, ensure_ascii=False, default=str)


# ---------------------------------------------------------------- status

def status():
    import importers
    from phone import store
    pc_only_loaded = sorted(m for m in sys.modules if m.startswith(
        ("scanning", "audio", "meta", "tools", "importers.otomex", "importers.hibiki",
         "importers.myimport", "importers.otome18x")))
    return {"sources": [{"key": s.key, "name": s.name, "search": "search" in s.supports}
                        for s in importers.SOURCES.values()],
            "pc_only": list(importers.PC_ONLY), "pc_modules_loaded": pc_only_loaded,
            "store": store.summary()}


# ---------------------------------------------------------------- library

def _cd_row(cd, pc_ids, wished):
    return {"id": cd["id"], "title": cd["title"], "title_jp": cd.get("title_jp"), "series": cd.get("series"),
            "catalog_no": cd.get("catalog_no"), "cover_url": cd.get("cover_url"), "owned": cd["owned"],
            "favorite": cd["favorite"], "rating": cd.get("rating") or 0,
            "cast": [v["name"] for v in cd.get("voice_actors") or []][:4],
            "added_here": cd["id"] not in pc_ids, "wished": cd["id"] in wished}


def _marks():
    from core import db
    from phone import store
    con = store._con()
    from core import pricewatch
    pricewatch._con()
    return ({r[0] for r in con.execute("SELECT cd_id FROM pc_ids")},
            {r[0] for r in con.execute("SELECT cd_id FROM wishlist")}, db)


def library(query="", show="all"):
    pc_ids, wished, db = _marks()
    q = db.norm(query) if query else ""
    rows = []
    for cd in db.list_cds():
        if q and not any(q in db.norm(cd.get(f) or "") for f in ("title", "title_jp", "series", "catalog_no")):
            continue
        row = _cd_row(cd, pc_ids, wished)
        if (show == "owned" and not row["owned"]) or (show == "wanted" and row["owned"]) \
                or (show == "added" and not row["added_here"]):
            continue
        rows.append(row)
    return rows


def cd(id):
    pc_ids, wished, db = _marks()
    found = db.get_cd(int(id))
    if not found:
        raise ValueError("That CD isn't on the phone any more")
    return found | _cd_row(found, pc_ids, wished)


def edit(id, fields):
    from phone import store
    store.edit(int(id), fields)
    return cd(id)


def wish(id, on=True):
    from core import pricewatch
    from phone import store
    if on:
        pricewatch.add(int(id))
    else:
        store.wish_remove(int(id))
    return cd(id)


def bought(id):
    from phone import store
    store.bought(int(id))
    return cd(id)


# ---------------------------------------------------------------- shopping

def wishlist():
    import importers
    from core import db, pricewatch
    out = pricewatch.listing()
    for item in out["items"]:          # the phone shows web covers; the PC's cover files aren't here
        found = db.get_cd(item["cd_id"])
        item["cover_url"] = found and found.get("cover_url")
        for link in item["links"]:
            src = importers.SOURCES.get(link["store"])
            link["store_name"] = src.name if src else link["store"]
    return out


def shopping_list():
    from core import shopping
    return shopping.listing()


def shop_add(text):
    from core import shopping
    return shopping.add(text)


def shop_remove(id):
    from phone import store
    store.shop_remove(int(id))
    return shopping_list()


# ---------------------------------------------------------------- add (series search)

def search(source, query):
    global _last_search
    from importers import get_source
    from phone import store
    res = get_source(source).search(query, releases=True)
    _last_search = res.get("releases") or []
    keep = ("title", "title_jp", "series", "catalog_no", "release_date", "cover_url", "source_url")
    return {"series": res.get("series") or [],
            "releases": [{k: r.get(k) for k in keep if r.get(k)} |
                         {"cast": [v.get("name") for v in r.get("voice_actors") or []][:4],
                          "i": i, **store.check(r)}
                         for i, r in enumerate(_last_search)]}


def add_result(i):
    from phone import store
    return store.add(_last_search[int(i)]) | {"summary": store.summary()}


METHODS = {f.__name__: f for f in (status, library, cd, edit, wish, bought, wishlist, shopping_list,
                                    shop_add, shop_remove, search, add_result)}
