"""Scrape the archived pokedora.com into one local JSON file, with covers.

    python tools\\pokedora_scrape.py              continue (or start) the scrape in Firefox
    python tools\\pokedora_scrape.py --show       same, with the Firefox window visible
    python tools\\pokedora_scrape.py --requests   same, without a browser (plain HTTP)
    python tools\\pokedora_scrape.py --limit 5    read only 5 more products (a test run)
    python tools\\pokedora_scrape.py --status     show progress and stop

Output, in the app folder:
    pokedora_all_cds.json      every work, sorted into the site's sections: store
                               (一般 / BL / オトナ向け / オトナBL) and genre
                               (シチュエーションCD, BLCD, 女性向けドラマCD, 一般ドラマCD,
                               ASMR, …), with title, series, label, cast with
                               characters, tracks with lengths, staff, price,
                               store bonuses, keywords, synopsis and characters.
                               Shaped like an app catalog (source "pokedora").
    pokedora_covers\\<id>.jpg   the cover (cover_file in the JSON)
    data\\archive\\pokedora\\     every raw product page, so a parser fix never
                               needs a re-download

Only snapshots from January 2025 onwards (WINDOW) are used: the archive
captured few product pages in the last months before maintenance, so the
newest copy of most works is from 2025. Each product's newest copy is read
first; when it isn't a real product page (maintenance, age check, error) the
older copies in the window are tried.
A work's own tracks are separate products on pokedora: they are listed inside
the work and not saved again.

The product list comes from the Wayback index (CDX), which often answers
"Temporarily Offline": each index page is retried and kept once read. Saved
after every product, so it can be stopped at any time and run again to continue.
One archive request every 8 seconds, a 10-minute wait when told to slow down,
and a full stop if archive.org says this computer is flagged.
"""
import argparse
import gzip
import json
import os
import re
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tools"))

import requests                                          # noqa: E402

import otomex_scrape                                     # noqa: E402
from importers.pokedora import SITE, WAYBACK, describe, parse_product, product_id  # noqa: E402
from otomex_scrape import (Blocked, Firefox, Plain, fetch, http, log, now, pace)  # noqa: E402

# Covers come from the archive too, and each is answered with a redirect to the
# nearest copy (two requests), so pace slower than otomex to stay under ~15 a minute.
otomex_scrape.PACE = 8.0

OUT = os.path.join(ROOT, "JSONS", "pokedora_all_cds.json")
COVERS = os.path.join(ROOT, "data", "scrape_covers", "pokedora_covers")
PAGES = os.path.join(ROOT, "data", "archive", "pokedora")
WINDOW = ("20250101", None)             # from Jan 2025 to the newest copy
ADULT_STORES = {"オトナ向け", "オトナBL"}
BL_STORES = {"BL", "オトナBL"}


# ---------------------------------------------------------------- file

def load():
    try:
        with open(OUT, encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return {"source": "pokedora", "built": None, "complete": False,
                "progress": {"from": f"{SITE} via the Wayback Machine, snapshots {WINDOW[0]}–{WINDOW[1] or 'latest'}",
                             "started": now(), "index_pages": None, "index_done": [],
                             "captures": {}, "children": [], "missing": {}},
                "series": {}, "records": {}}


def save(data):
    data["built"] = now()
    tmp = OUT + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    for attempt in range(60):
        try:
            os.replace(tmp, OUT)     # never leaves a half-written file behind
            return
        except PermissionError:      # the file is open elsewhere (viewer, antivirus) — wait for it
            if attempt == 0:
                log(f"{os.path.basename(OUT)} is open in another program; waiting to save…")
            time.sleep(5)
    raise PermissionError(f"Couldn't save {OUT}: close any program that has it open, then run again.")


# ---------------------------------------------------------------- the archive index

def cdx(params, what):
    """One CDX answer as text, retried while the index is 'Temporarily Offline'. None if it never answers."""
    params = dict(params, url="pokedora.com/products/detail.php", matchType="prefix", **{"from": WINDOW[0]})
    if WINDOW[1]:
        params["to"] = WINDOW[1]
    for attempt in range(10):
        pace()
        try:
            r = http.get(f"{WAYBACK}/cdx/search/cdx", params=params, timeout=(15, 240))
            if r.status_code == 200 and "Temporarily Offline" not in r.text[:500]:
                return r.text
            why = f"answered {r.status_code}" if r.status_code != 200 else "is temporarily offline"
        except requests.RequestException as e:
            why = f"didn't answer ({type(e).__name__})"
        wait = min(30 * (attempt + 1), 300)
        log(f"archive index {why} ({what}); trying again in {wait // 60 or 1} min")
        time.sleep(wait)
    return None


def read_index(data):
    """Every archived product page in the window → progress['captures'] {id: [[timestamp, url], …]}."""
    prog = data["progress"]
    if not prog.get("index_pages"):
        text = cdx({"showNumPages": "true"}, "page count")
        if text is None or not text.strip().isdigit():
            log("the archive index isn't answering; run again later")
            return False
        prog["index_pages"] = int(text.strip())
        save(data)
    pages, caps = prog["index_pages"], prog["captures"]
    for page in range(pages):
        if page in prog["index_done"]:
            continue
        text = cdx({"page": page, "fl": "timestamp,original", "filter": "statuscode:200"},
                   f"page {page + 1} of {pages}")
        if text is None:
            log(f"index page {page + 1} still offline; skipping it for now (run again to retry it)")
            continue
        new = 0
        for line in text.splitlines():
            parts = line.split(" ", 1)
            pid = product_id(parts[1]) if len(parts) == 2 else None
            if not (pid and pid.isdigit() and parts[0].isdigit()):
                continue
            have = caps.setdefault(pid, [])
            if not any(ts == parts[0] for ts, _ in have):
                have.append([parts[0], parts[1].strip()])
                new += 1
        prog["index_done"].append(page)
        log(f"index page {page + 1} of {pages}: {new} copies · {len(caps)} products so far")
        save(data)
    return len(prog["index_done"]) == pages


# ---------------------------------------------------------------- one product

def keep_page(pid, html):
    os.makedirs(PAGES, exist_ok=True)
    p = os.path.join(PAGES, f"{pid}.html.gz")
    with gzip.open(p + ".tmp", "wt", encoding="utf-8") as f:
        f.write(html)
    os.replace(p + ".tmp", p)


def categorise(rec):
    """Tags from the store section as well as the genre: BL stores → BL, オトナ stores → Adult."""
    store, tags = rec.get("store"), rec.setdefault("tags", [])
    if store in BL_STORES and "BL" not in tags:
        tags[:] = [t for t in tags if t not in ("Otome", "Women's")] + ["BL"]
    if store in ADULT_STORES and "Adult" not in tags:
        tags.append("Adult")
    if not tags:
        tags.append("General")          # 一般ドラマCD, ASMR, audiobooks, music
    rec["section"] = " / ".join(filter(None, [store, rec.get("genre")])) or None
    rec["kind"] = "work" if rec.get("tracks") else "single"


def read_product(browser, pid, captures):
    """The product from its newest copy in the window that is a real product page, or None."""
    for ts, url in sorted(captures, reverse=True):
        got = fetch(browser, f"{WAYBACK}/web/{ts}id_/{url}")
        if not got:
            continue
        final, html = got
        rec = parse_product(html, pid)
        if rec is None:
            continue            # maintenance, age check or an error page — try an older copy
        keep_page(pid, html)
        m = re.search(r"/web/(\d{14})", final)
        rec["snapshot"] = m.group(1) if m else ts
        rec["archived_url"] = f"{WAYBACK}/web/{rec['snapshot']}/{SITE}/products/detail.php?product_id={pid}"
        rec["_detailed"] = True
        categorise(rec)
        return rec
    return None


def save_cover(rec):
    """Download the archived cover; → relative file path, or '' if the archive has none."""
    pid = rec["source_id"]
    url = f"{WAYBACK}/web/{rec['snapshot']}im_/{SITE}/get_image.php?product_id={pid}&thumb=large"
    for attempt in range(3):
        pace()
        try:
            r = http.get(url, timeout=(15, 90))
        except requests.RequestException:
            time.sleep(30)
            continue
        if r.status_code == 429 and ("abusive" in r.text or "flagged" in r.text):
            raise Blocked("archive.org says this computer is flagged as bot traffic")
        if r.status_code in (429, 503):
            log("archive.org says slow down (cover); waiting 10 min")
            time.sleep(600)
            continue
        ctype = r.headers.get("Content-Type", "")
        if r.status_code != 200 or not ctype.startswith("image") or len(r.content) < 1500:
            return ""
        ext = {"image/png": ".png", "image/gif": ".gif", "image/webp": ".webp"}.get(ctype.split(";")[0], ".jpg")
        os.makedirs(COVERS, exist_ok=True)
        with open(os.path.join(COVERS, pid + ext), "wb") as f:
            f.write(r.content)
        rec["cover_url"], rec["cover_alt_urls"] = url, [f"{SITE}/get_image.php?product_id={pid}&thumb=large"]
        return f"pokedora_covers/{pid}{ext}"
    return ""


# ---------------------------------------------------------------- scrape

def pending(data):
    prog = data["progress"]
    skip = set(prog["children"]) | set(prog["missing"]) | set(data["records"])
    return sorted((p for p in prog["captures"] if p not in skip), key=int, reverse=True)


def scrape(data, browser, limit=None):
    prog = data["progress"]
    index_complete = read_index(data)
    children = set(prog["children"])
    todo = pending(data)
    if limit:
        todo = todo[:limit]
    for n, pid in enumerate(todo, 1):
        if pid in children:
            continue            # one of the tracks of a work already saved
        rec = read_product(browser, pid, prog["captures"][pid])
        if rec is None:
            prog["missing"][pid] = "no readable copy in the window"
            log(f"{n}/{len(todo)} #{pid}  (no readable copy)")
        else:
            new_children = [c for c in rec.pop("_children", []) if c != pid]
            children.update(new_children)
            prog["children"] = sorted(children, key=int)
            rec["cover_file"] = save_cover(rec)
            data["records"][pid] = rec
            if rec.get("series_id"):
                data["series"].setdefault(rec["series_id"], {
                    "id": rec["series_id"], "name": rec["series"],
                    "url": f"{SITE}/tags/?tag_type=2&tag_id={rec['series_id']}"})
            log(f"{n}/{len(todo)} {describe(rec)} · {rec.get('section')}" + ("" if rec["cover_file"] else "  (no cover)"))
        save(data)
    data["complete"] = index_complete and not pending(data)
    save(data)


def status(data):
    prog, recs = data["progress"], data["records"]
    left = pending(data)
    print(f"\n  {OUT}")
    print(f"  started {prog.get('started')}, last saved {data.get('built')}")
    print(f"  archive index: {len(prog['index_done'])}/{prog.get('index_pages') or '?'} pages read, "
          f"{len(prog['captures'])} products in the window")
    print(f"  saved: {len(recs)} ({sum(1 for r in recs.values() if r.get('kind') == 'work')} works)"
          f"  ·  with cover: {sum(1 for r in recs.values() if r.get('cover_file'))}"
          f"  ·  tracks of saved works: {len(prog['children'])}"
          f"  ·  no readable copy: {len(prog['missing'])}  ·  left to check: {len(left)}")
    by = {}
    for r in recs.values():
        key = r.get("section") or "(unknown)"
        by[key] = by.get(key, 0) + 1
    for k, v in sorted(by.items(), key=lambda kv: -kv[1]):
        print(f"    {v:5}  {k}")
    print()


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--status", action="store_true", help="show progress and stop")
    ap.add_argument("--requests", action="store_true", help="fetch without Firefox")
    ap.add_argument("--show", action="store_true", help="show the Firefox window")
    ap.add_argument("--limit", type=int, help="read at most this many products, then stop")
    args = ap.parse_args()
    data = load()
    if args.status:
        status(data)
        return 0
    log(f"saving to {OUT}  (Ctrl+C stops safely; run again to continue)")
    browser = Plain() if args.requests else Firefox(show=args.show)
    try:
        scrape(data, browser, args.limit)
    except KeyboardInterrupt:
        save(data)
        log("stopped — run again to continue")
        return 1
    except Blocked as e:
        save(data)
        log(f"stopped: {e}. Wait a few hours, then run again to continue.")
        return 2
    finally:
        browser.close()
    status(data)
    log("done" if data["complete"] else "stopped before the end — run again to continue")
    return 0


if __name__ == "__main__":
    sys.exit(main())
