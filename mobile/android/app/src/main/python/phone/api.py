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
        print(f"call {method} failed: {e!r} (cause: {e.__cause__!r})", file=sys.stderr)   # logcat: python.stderr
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

def _cd_row(cd, pc_ids, wished, listens=None, jitens=None):
    # pc_id: at home the list loads the PC's cover file for it (many CDs have no web cover, only the PC's file)
    return {"listen": (listens or {}).get(cd["id"]), "jiten": (jitens or {}).get(cd["id"]),
            "id": cd["id"], "title": cd["title"], "title_jp": cd.get("title_jp"),
            "title_romaji": cd.get("title_romaji"), "title_en": cd.get("title_en"),
            "series": cd.get("series"), "series_jp": cd.get("series_jp"),
            "series_order": cd.get("series_order"), "label": cd.get("label"),
            "catalog_no": cd.get("catalog_no"), "added_at": cd.get("added_at"),
            "cover_url": cd.get("cover_url"), "owned": cd["owned"],
            "favorite": cd["favorite"], "rating": cd.get("rating") or 0,
            "cast": [v["name"] for v in cd.get("voice_actors") or []][:4],
            "pc_id": pc_ids.get(cd["id"]),
            "added_here": cd["id"] not in pc_ids, "wished": cd["id"] in wished}


def _marks():
    from core import db
    from phone import store
    con = store._con()
    from core import pricewatch
    pricewatch._con()
    return (dict(con.execute("SELECT cd_id, pc_id FROM pc_ids").fetchall()),
            {r[0] for r in con.execute("SELECT cd_id FROM wishlist")}, db)


def library(query="", show="all"):
    pc_ids, wished, db = _marks()
    from phone import store
    listens, jitens = store.listen_states(), store.jiten_states()
    q = db.norm(query) if query else ""
    rows = []
    for cd in db.list_cds():
        if q and not any(q in db.norm(cd.get(f) or "") for f in (
                "title", "title_jp", "title_romaji", "title_en", "series", "series_jp", "label", "catalog_no")):
            continue
        row = _cd_row(cd, pc_ids, wished, listens, jitens)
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
    from phone import store
    return found | _cd_row(found, pc_ids, wished, store.listen_states(), store.jiten_states())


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

def _wish_item(item):
    import importers
    from core import db
    from phone import pc
    found = db.get_cd(item["cd_id"])   # a web cover, or the PC's cover file when at home
    item["cover_url"] = found and found.get("cover_url")
    item["pc_id"] = pc.pc_id(item["cd_id"])
    def name(store):
        src = importers.SOURCES.get(store)
        return src.name if src else store
    for row in [*item["links"], *item["history"], item.get("best") or {}]:
        if row.get("store"):
            row["store_name"] = name(row["store"])
    return item


def wishlist():
    from core import pricewatch
    out = pricewatch.listing()
    out["items"] = [_wish_item(i) for i in out["items"]]
    return out


def refresh_wish(id):
    """Check one wishlist CD's stores now (the screen goes through stale ones one by one)."""
    from core import pricewatch
    return _wish_item(pricewatch.refresh(int(id)))


def refresh_shop(id):
    from core import shopping
    return shopping.refresh(int(id))


def secondhand(query="", cd_id=None, force=False, mercari=False):
    """Second-hand search: only ever run from a button press, like on the PC."""
    from core import db, secondhand as sh
    vas = []
    if cd_id:
        found = db.get_cd(int(cd_id))
        if not found:
            raise ValueError("That CD isn't on the phone any more")
        query, vas = found["title"], [v["name"] for v in found.get("voice_actors") or [] if v.get("name")]
    return sh.search(query, vas, force=bool(force), with_mercari=bool(mercari and _renderer))


# Mercari only shows results once its page has run in a browser. On the PC that's Playwright;
# here the app hands over a hidden WebView (MainActivity.MercariReader). core/mercari.py keeps its
# own pacing and block handling; only the page-loading step is swapped.
_renderer = None


def set_renderer(reader):
    global _renderer
    from core import mercari
    _renderer = reader

    def render(url, error):
        html = str(reader.render(url))
        if mercari.looks_blocked(html):
            raise mercari.Blocked("challenge page")
        currency = foreign_currency(html)
        if currency:
            raise error(f"Mercari showed prices in {currency}, not yen (it goes by where you are), "
                        f"so they're left out. Use the Mercari link to look by hand.")
        return html
    mercari._render = render


def foreign_currency(html):
    """The currency Mercari priced the results in, when it isn't yen (it converts for visitors abroad)."""
    import re
    m = re.search(r'data-testid="item-tile-price"[^>]*>(.*?)</span></span>', html, re.S)
    if not m:
        return None
    text = re.sub(r"<[^>]+>", " ", m.group(1))
    if "¥" in text or "￥" in text or "円" in text:
        return None
    sym = re.search(r"[A-Z]{1,3}\$|[A-Z]{3}|[€£$]", text)
    return sym.group(0) if sym else "another currency"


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

def _results(series, records, source, title=None):
    """Releases as the Add screen shows them, each marked new / in_library / added_away."""
    global _last_search
    from phone import store
    _last_search = records or []
    keep = ("title", "title_jp", "series", "catalog_no", "release_date", "cover_url", "source_url")
    return {"source": source, "title": title, "series": series or [],
            "releases": [{k: r.get(k) for k in keep if r.get(k)} |
                         {"cast": [v.get("name") for v in r.get("voice_actors") or []][:4],
                          "i": i, **store.check(r)}
                         for i, r in enumerate(_last_search)]}


def search(source, query):
    """A series search on one live source, or, when the query is a link or an RJ/BJ code, that page."""
    from core import shopping
    query = query.strip()
    if "://" in query or shopping.CODE_RE.match(query):
        return link(query)
    from importers import get_source
    res = get_source(source).search(query, releases=True)
    return _results(res.get("series"), res.get("releases"), source)


def link(url):
    """Import from a pasted link or a bare DLsite RJ/BJ code (the code becomes its DLsite page)."""
    from importers import source_for_url
    from core import shopping
    url = url.strip()
    if shopping.CODE_RE.match(url):
        hit = shopping.normalise(url)
        url = hit[1] if hit else url
    src = source_for_url(url)
    res = src.fetch_url(url)
    info = res.get("series") or {}
    return _results([], res.get("releases"), src.key, title=info.get("name"))


def series(source, id):
    """Every release in one series from a search result."""
    from importers import get_source
    info, records = get_source(source).series_releases(id)
    return _results([], records, source, title=info.get("name"))


def add_result(i):
    from phone import store
    return store.add(_last_search[int(i)]) | {"summary": store.summary()}


def add_all_new():
    """Add every release from the last search or series that isn't in the library yet."""
    from phone import store
    added = [i for i, r in enumerate(_last_search) if store.check(r)["status"] == "new" and store.add(r)]
    return {"added": len(added), "summary": store.summary()}


# ---------------------------------------------------------------- at home: the PC

def pc_status():
    from phone import pc
    return pc.status()


def pc_find():
    from phone import pc
    return pc.find()


def pc_connect(address, code):
    from phone import pc
    out = pc.connect(address, code)
    out["sync"] = pc.sync()            # the library list comes straight away
    return out


def pc_forget():
    from phone import pc
    pc.forget()
    return pc.status()


def pc_sync():
    from phone import pc
    return pc.sync()


def _on_pc(id):
    from phone import pc
    pc_id = pc.pc_id(id)
    if pc_id is None:
        raise ValueError("This CD was added on the phone; it's on the PC once you've added it there")
    return pc, pc_id


def pc_cd(id):
    """The full CD from the PC (tracklist, synopsis, cast...), with where its cover loads from."""
    pc, pc_id = _on_pc(id)
    out = pc.call(f"/mobile/cd/{pc_id}")
    if out.get("has_cover"):
        out["pc_cover"] = f"{pc.media_base()}/cover/{pc_id}"
    return out


def player_list():
    """Library CDs whose audio the PC has, as library rows."""
    from phone import pc
    ids = set(pc.call("/mobile/playable")["ids"])
    with db_lock():
        from phone import store
        mapped = dict(store._con().execute("SELECT pc_id, cd_id FROM pc_ids").fetchall())
    local = {mapped[i] for i in ids if i in mapped}
    return [row for row in library() if row["id"] in local]


def db_lock():
    from core import db
    return db._lock


def pc_tracks(id):
    from urllib.parse import quote
    pc, pc_id = _on_pc(id)
    out = pc.call(f"/mobile/tracks/{pc_id}", timeout=pc.SLOW)
    base = pc.media_base()
    for t in out["tracks"]:
        t["src"] = f"{base}/audio/{pc_id}?path={quote(t['path'])}" if t["playable"] else None
    return out


def pc_reviews():
    """CDs this phone added that wait for a yes or no, as the PC compares them with its library."""
    from phone import pc
    labels = {"new": "New to the library", "changed": "Already in the library; details differ",
              "in_library": "Already in the library", "ignored": "You deleted this from the library before"}
    out = []
    for r in pc.call("/mobile/review")["reviews"]:
        rec, cmp = r["record"], r.get("compare") or {}
        out.append({"id": r["id"], "ref": r["ref"], "title": rec.get("title"), "series": rec.get("series"),
                    "catalog_no": rec.get("catalog_no"), "cover_url": rec.get("cover_url"),
                    "source": rec.get("source"), "status": cmp.get("status"),
                    "label": labels.get(cmp.get("status"), cmp.get("status") or ""),
                    "existing_title": cmp.get("existing_title"),
                    "diff": [d["label"] for d in cmp.get("diff") or []]})
    return out


def pc_decide(id, accept):
    """Yes: the PC imports it (as + Add CD would). No: it leaves the phone at the next sync."""
    from phone import pc
    return pc.call("/mobile/decide", {"id": int(id), "accept": bool(accept)}, timeout=pc.SLOW)


def pc_app(code=0):
    """Whether the PC has a newer build of this app (code = the running app's versionCode)."""
    from phone import pc
    rel = pc.call("/mobile/app")
    newer = bool(rel.get("version")) and int(rel.get("code") or 0) > int(code or 0)
    out = {"version": rel.get("version"), "size": rel.get("size"), "newer": newer}
    if newer:
        out["url"] = f"{pc.media_base()}/app/OtomeLite-{rel['version']}.apk"
    return out


def pc_tasks():
    """The PC's transcription/translation jobs, and which engines are ready for new ones."""
    from phone import pc
    return pc.call("/mobile/tasks")


def pc_task_cds():
    """CDs on the PC with an audio folder linked: the ones a command can start."""
    from phone import pc
    return pc.call("/mobile/tasks/cds", timeout=pc.SLOW)


def pc_task_start(pc_id, task):
    """Start filling in a CD's missing Japanese or English subtitles on the PC."""
    from phone import pc
    return pc.call("/mobile/tasks/start", {"cd_id": int(pc_id), "task": task}, timeout=pc.SLOW)


def pc_task_cancel(id):
    """Ask a running PC transcription or translation to stop."""
    from phone import pc
    return pc.call("/mobile/tasks/cancel", {"id": id})


def pc_transcript(id, path):
    from urllib.parse import quote
    pc, pc_id = _on_pc(id)
    return pc.call(f"/mobile/transcript/{pc_id}?path={quote(path)}", timeout=pc.SLOW)


# ---------------------------------------------------------------- Anki mining (phone/anki.py)

def set_anki(droid, cache_dir=None):
    from phone import anki
    anki.set_droid(droid, cache_dir)


def anki_status():
    from phone import anki
    return anki.status() | {"later": len(anki.later_list())}


def dict_line(text):
    """The word picker: a line's words and their dictionary entries, from the PC's dictionaries."""
    from phone import pc
    return pc.call("/mobile/dict/line", {"text": (text or "")[:400]}, timeout=pc.SLOW)


def dict_lines(texts):
    """Learning mode: a batch of lines split into words by the PC (its splitter and dictionaries)."""
    from phone import pc
    return pc.call("/mobile/dict/lines", {"texts": [str(t or "")[:400] for t in (texts or [])[:40]]}, timeout=pc.SLOW)


def anki_mine(id, path, transcript, line, text, start, end, translation=None, index=None):
    """The picked word as a whole card: built on the PC with its Anki settings, added to AnkiDroid here."""
    from phone import anki
    anki._need()                         # before the PC cuts the clip: say what's missing on the phone first
    pc, pc_id = _on_pc(id)
    card = pc.call("/mobile/anki/card", {"cd_id": pc_id, "path": path, "transcript": transcript,
                                         "translation": translation, "index": index, "line": line, "text": text,
                                         "start": start, "end": end}, timeout=60)
    return anki.add_card(card)


def later_add(item):
    from phone import anki
    return anki.later_add(item)


def later_list():
    from phone import anki
    return anki.later_list()


def later_remove(key):
    from phone import anki
    return anki.later_remove(key)


# ---------------------------------------------------------------- offline albums (phone/downloads.py)

def dl_plan(id):
    from phone import downloads
    return downloads.plan(int(id))


def dl_queue(id, paths, mode):
    from phone import downloads
    return downloads.queue(int(id), paths, mode)


def dl_next():
    from phone import downloads
    return downloads.next_file()


def dl_done(id, uri, size):
    from phone import downloads
    return downloads.done(id, uri, size)


def dl_failed(id, error):
    from phone import downloads
    return downloads.failed(id, error)


def dl_retry():
    from phone import downloads
    return downloads.retry()


def dl_status():
    from phone import downloads
    return downloads.status() | {"cds": downloads.cds()}


def dl_remove(id, track=None):
    from phone import downloads
    return downloads.remove(int(id), track)


def dl_saved():
    from phone import downloads
    return downloads.saved_uris()


def dl_missing(uris):
    from phone import downloads
    return downloads.forget_missing(uris)


def dl_refresh(id=None):
    """At home: subtitles made or changed on the PC reach the downloaded tracks (one CD, or all)."""
    from phone import downloads
    return downloads.refresh(int(id)) if id is not None else downloads.refresh_all()


def dl_tracks(id):
    from phone import downloads
    return downloads.local_tracks(int(id))


def listen(id, track, ext_id, heard_s, length_s=None, reached_end=False, started_at=None, resume_t=None):
    """One stretch of the Player playing a track; the PC gets it on the next sync."""
    from phone import store
    store.listen(int(id), track, ext_id, heard_s, length_s, reached_end, started_at, resume_t)
    return {"ok": True}


def offline_list():
    """Library rows for CDs with tracks on the phone (the Player away from home)."""
    from phone import downloads
    have = downloads.cds()
    return [row | {"downloaded": have[row["id"]]} for row in library() if row["id"] in have]


def continue_list():
    """Continue listening: CDs in progress, the newest listen first, from the PC's index with the phone's own
    unsent listens laid over it. A CD stays until it's finished or taken off (here or on the PC); playing it
    again after that brings it back. Each row says where to pick up and whether it's on the phone."""
    from phone import downloads, store
    have = downloads.cds()
    mine, hides = store.local_listens(), store.cont_hides()
    out = []
    for row in library():
        pc = row["listen"] or {}
        here = mine.get(row["id"])
        status = pc.get("status") or "unheard"
        if status == "finished" or (status == "unheard" and not here):
            continue
        last = max(pc.get("last_at") or "", here["at"] if here else "")
        res = pc.get("resume") or None
        if here and here["t"] is not None and (not res or (res.get("at") or "") <= here["at"]):
            res = {"track": here["track"], "t": here["t"], "at": here["at"]}
        hidden = max(pc.get("cont_hidden") or "", hides.get(row["id"]) or "")
        if hidden and hidden > last:          # a listen in the same second as the removal wins, as on the PC
            continue
        out.append(row | {"last": last, "resume": res, "on_phone": row["id"] in have})
    out.sort(key=lambda r: r["last"], reverse=True)
    return out


def cont_hide(id):
    from phone import store
    store.cont_hide(int(id))
    return {"ok": True}


# ---------------------------------------------------------------- price alerts (phone/alerts.py)

def alerts_status():
    from phone import alerts
    return {"on": alerts.enabled()}


def alerts_set(on):
    from phone import alerts
    return alerts.set_enabled(bool(on))


def alerts_seen():
    """The Shop tab is showing fresh prices: nothing on it needs a notification later."""
    from phone import alerts
    return alerts.seen() if alerts.enabled() else {"seen": 0}


def alerts_run():
    """The daily job (PriceAlerts.java): check stale prices, return the notifications to show."""
    from phone import alerts
    return alerts.run()


# ---------------------------------------------------------------- Diary (phone/diary.py)

def _diary_cds(ids):
    """Title, cover and R18 flag of the CDs a calendar or session mentions."""
    from core import db
    from phone import store
    pc_ids = dict(store._con().execute("SELECT cd_id, pc_id FROM pc_ids").fetchall())
    adult = store.adult_ids()
    out = {}
    for i in {i for i in ids if i}:
        cd = db.get_cd(int(i))
        if cd:
            out[str(cd["id"])] = {"id": cd["id"], "title": cd["title"], "cover_url": cd.get("cover_url"),
                                  "pc_id": pc_ids.get(cd["id"]), "rating": cd.get("rating") or 0,
                                  "adult": cd["id"] in adult, "label": cd.get("label")}
    return out


def diary_month(start, end):
    from phone import diary
    days = diary.month(start, end)
    ids = [c["cd_id"] for x in days.values() for c in x["cds"]]
    ids += [l.get("cd_id") for x in days.values() for l in x["learning"]]
    ids += [it.get("cd_id") for x in days.values() for s in x["sessions"] for it in s["items"]]
    return {"days": days, "cds": _diary_cds(ids)}


def diary_save(session):
    from phone import diary
    s = diary.save(session)
    return {"session": s, "cds": _diary_cds([it.get("cd_id") for it in s["items"]])}


def diary_delete(uid):
    from phone import diary
    return {"session": diary.delete(uid)}


def diary_cd(id):
    from phone import diary
    return diary.cd_page(int(id))


def diary_notes(id, notes):
    from phone import diary
    diary.set_notes(int(id), notes)
    return {"ok": True}


def diary_session(uid):
    from phone import diary
    s = diary.get(uid)
    return {"session": s, "cds": _diary_cds([it.get("cd_id") for it in (s or {}).get("items") or []])}


METHODS = {f.__name__: f for f in (alerts_status, alerts_set, alerts_seen, alerts_run,
                                    dl_plan, dl_queue, dl_next, dl_done, dl_failed, dl_retry, dl_status, dl_remove,
                                    dl_saved, dl_missing, dl_tracks, dl_refresh, offline_list,
status, library, cd, edit, wish, bought, wishlist, refresh_wish, shopping_list,
                                    refresh_shop, shop_add, shop_remove, secondhand, search, link, series,
                                    add_result, add_all_new, pc_status, pc_find, pc_connect, pc_forget, pc_sync,
                                    pc_cd, player_list, pc_tracks, pc_transcript, pc_reviews, pc_decide, pc_app,
                                    pc_tasks, pc_task_cds, pc_task_start, pc_task_cancel,
                                    anki_status, dict_line, dict_lines, anki_mine, later_add, later_list, later_remove,
                                    listen, diary_month, diary_save, diary_delete, diary_cd,
                                    diary_notes, diary_session,
                                    continue_list, cont_hide)}
