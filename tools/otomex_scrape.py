"""Scrape every archived otomex.net CD page into one local JSON file, with covers.

    python tools\\otomex_scrape.py              continue (or start) the scrape in Firefox
    python tools\\otomex_scrape.py --show       same, with the Firefox window visible
    python tools\\otomex_scrape.py --requests   same, without a browser (plain HTTP)
    python tools\\otomex_scrape.py --limit 5    read only 5 more CD pages (a test run)
    python tools\\otomex_scrape.py --status     show progress and stop

Output, in the app folder:
    otomex_all_cds.json     every CD (title, type, series, release date, メーカー,
                            genre, price, illustrator, scenario, cast with
                            characters, tracks, links, the raw data table and
                            page text). It is shaped like an app catalog: copy it
                            to data\\catalogs\\otomex.json and the app imports it.
    otomex_covers\\<id>.jpg  the cover, when the CD has one (cover_file in the JSON)

The list of CDs comes from the Wayback Machine's index (CDX), which holds ~3,100
otomex.net/cd/<n> pages; the site's own list pages are only partly archived.
Saved after every CD, so it can be stopped at any time (Ctrl+C or close the
window) and run again later to continue.

archive.org allows only ~15 requests a minute, so this goes one archive request
every 5 seconds, waits 10 minutes when told to slow down (429), and stops if
archive.org says this computer is flagged — wait a few hours before rerunning.
"""
import argparse
import json
import os
import re
import sys
import time
from datetime import datetime, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "src"))

import requests                                          # noqa: E402
from bs4 import BeautifulSoup                           # noqa: E402

from importers.base import USER_AGENT, SourceError      # noqa: E402
from importers.otomex import SITE, WAYBACK, OtomexArchiveSource, parse_cd  # noqa: E402
from importers.rukoji import clean                      # noqa: E402

OUT = os.path.join(ROOT, "data", "JSONS", "otomex_all_cds.json")
COVERS = os.path.join(ROOT, "data", "scrape_covers", "otomex_covers")
YEARS = ("2017", "2019", "2015", "2014", "2012")    # snapshot years to try, most complete first
PACE = 5.0              # seconds between archive.org requests
SLOW_DOWN_WAIT = 600    # after a 429 / 503
TRACK_HEAD = re.compile(r"トラック|収録内容|収録曲|track", re.I)
TS_RE = re.compile(r"/web/(\d{14})")

_last = [0.0]
http = requests.Session()
http.headers.update({"User-Agent": USER_AGENT, "Accept-Language": "ja,en;q=0.8"})


class Blocked(Exception):
    pass


def now():
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def log(msg):
    print(f"  {datetime.now():%H:%M:%S}  {msg}", flush=True)


def pace():
    wait = PACE - (time.time() - _last[0])
    if wait > 0:
        time.sleep(wait)
    _last[0] = time.time()


# ---------------------------------------------------------------- file

def load():
    try:
        with open(OUT, encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return {"source": "otomex", "built": None, "complete": False,
                "progress": {"from": f"{SITE} via the Wayback Machine", "started": now(),
                             "ids": None, "missing": {}},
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


# ---------------------------------------------------------------- fetching

class Firefox:
    def __init__(self, show=False):
        from selenium import webdriver
        from selenium.webdriver.firefox.options import Options
        opts = Options()
        if not show:
            opts.add_argument("-headless")
        opts.set_preference("permissions.default.image", 2)     # page images aren't needed
        self.driver = webdriver.Firefox(options=opts)
        self.driver.set_page_load_timeout(90)

    def get(self, url):
        """→ (status or None, final url, html). Firefox doesn't report the status code."""
        from selenium.common.exceptions import WebDriverException
        try:
            self.driver.get(url)
        except WebDriverException as e:
            raise requests.ConnectionError(str(e).splitlines()[0]) from e
        return None, self.driver.current_url, self.driver.page_source

    def close(self):
        self.driver.quit()


class Plain:
    def get(self, url):
        r = http.get(url, timeout=(15, 90))
        r.encoding = "utf-8"
        return r.status_code, r.url, r.text

    def close(self):
        pass


def kind(status, html):
    """What came back: 'page', 'slow', 'blocked', 'missing' or 'error'."""
    text = BeautifulSoup(html or "", "html.parser").get_text(" ")[:3000].lower()
    if "abusive" in text or "flagged" in text:
        return "blocked"
    if status in (429, 503, 502, 504) or "too many requests" in text:
        return "slow"
    if status in (404, 403, 410) or "not archived that url" in text or "hrm." in text:
        return "missing"
    if status and status >= 400:
        return "error"
    return "page"


def fetch(browser, url):
    """→ (final url, html) or None if there is no copy. Waits out rate limits."""
    errors = 0
    while True:
        pace()
        try:
            status, final, html = browser.get(url)
        except requests.RequestException as e:
            errors += 1
            pause = min(60 * errors, 600)
            log(f"no answer ({type(e).__name__}); trying again in {pause // 60 or 1} min")
            time.sleep(pause)
            continue
        k = kind(status, html)
        if k == "blocked":
            raise Blocked("archive.org says this computer is flagged as bot traffic")
        if k == "slow":
            log(f"archive.org says slow down; waiting {SLOW_DOWN_WAIT // 60} min, then continuing")
            time.sleep(SLOW_DOWN_WAIT)
            continue
        if k == "missing":
            return None
        if k == "error":
            errors += 1
            if errors >= 3:
                return None
            time.sleep(30)
            continue
        return final, html


# ---------------------------------------------------------------- one CD

def extras(html):
    """The raw data table, tracks and page text, beyond what parse_cd keeps."""
    soup = BeautifulSoup(html, "html.parser")
    content = soup.select_one("#content") or soup
    table, tracks = {}, []
    for tr in content.select("table.item-datatable tr"):
        th, td = tr.find("th"), tr.find("td")
        if th and td:
            v = clean(td.get_text(" "))
            table[clean(th.get_text())] = None if v in ("", "--", "-") else v
    for head in content.find_all(re.compile(r"^h[1-6]$|^dt$|^th$")):
        if TRACK_HEAD.search(head.get_text()):
            box = head.find_next(["ol", "ul", "table", "p", "dd", "td"])
            if box:
                for br in box.find_all("br"):
                    br.replace_with("\n")
                for line in box.get_text("\n").split("\n"):
                    line = clean(line)
                    if line and line not in tracks:
                        tracks.append(line)
    m = re.search(r"最終更新日時[：:]\s*([\d\-/: ]+)", content.get_text(" "))
    return table, tracks, (m.group(1).strip() if m else None), content.get_text("\n", strip=True)


def read_cd(browser, cid):
    """The CD from the first snapshot year that has a real CD page, or None."""
    for year in YEARS:
        got = fetch(browser, f"{WAYBACK}/web/{year}id_/{SITE}/cd/{cid}")
        if not got:
            return None         # the archive picks the nearest copy, so no copy in one year means none at all
        final, html = got
        try:
            rec = parse_cd(html, cid)
        except SourceError:
            continue            # a later "site closed" page etc. — try another year
        table, tracks, updated, text = extras(html)
        if not table and "cd-title" not in html:
            continue            # an archived error page ("Service Unavailable") — try another year
        m = TS_RE.search(final)
        rec["snapshot"] = m.group(1) if m else year
        rec["source_url"] = f"{WAYBACK}/web/{rec['snapshot']}/{SITE}/cd/{cid}"
        rec["type"] = table.get("タイプ")
        rec["genre"] = table.get("ジャンル")
        rec["price"] = next((v for k, v in table.items() if k.startswith("販売価格")), None)
        rec["release_date_text"] = table.get("発売日")
        if tracks:
            rec["tracks"] = [{"no": i, "title": t, "duration": None} for i, t in enumerate(tracks, 1)]
        rec["page_updated"] = updated
        rec["_table"], rec["_page_text"], rec["_detailed"] = table, text, True
        return {k: v for k, v in rec.items() if v not in (None, "")}
    return None


def save_cover(rec):
    """Download the cover; → relative file path, or '' if there's none."""
    for url in [rec.get("cover_url")] + rec.get("cover_alt_urls", []):
        if not url:
            continue
        if "web.archive.org" in url:
            pace()
        try:
            r = http.get(url, timeout=(15, 60))
        except requests.RequestException:
            continue
        # Amazon answers a missing image with a 1x1 gif
        if r.status_code != 200 or not r.headers.get("Content-Type", "").startswith("image") or len(r.content) < 1500:
            continue
        ext = {"image/png": ".png", "image/gif": ".gif", "image/webp": ".webp"}.get(
            r.headers["Content-Type"].split(";")[0], ".jpg")
        os.makedirs(COVERS, exist_ok=True)
        name = f"{rec['source_id']}{ext}"
        with open(os.path.join(COVERS, name), "wb") as f:
            f.write(r.content)
        rec["cover_url"] = url
        return f"otomex_covers/{name}"
    return ""


# ---------------------------------------------------------------- scrape

def scrape(data, browser, limit=None):
    prog = data["progress"]
    if not prog.get("ids"):
        log("reading the archive's list of otomex CD pages…")
        prog["ids"] = [str(i) for i in OtomexArchiveSource().archived_ids(live=True)]
        log(f"{len(prog['ids'])} CD pages in the archive")
        save(data)
    todo = [c for c in prog["ids"] if c not in data["records"] and c not in prog["missing"]]
    if limit:
        todo = todo[:limit]
    for n, cid in enumerate(todo, 1):
        rec = read_cd(browser, cid)
        if rec is None:
            prog["missing"][cid] = "no archived CD page"
            log(f"CD {n}/{len(todo)} #{cid}  (no copy in the archive)")
        else:
            rec["cover_file"] = save_cover(rec)
            data["records"][cid] = rec
            if rec.get("series_id"):
                data["series"].setdefault(rec["series_id"], {
                    "id": rec["series_id"], "name": rec["series"],
                    "url": f"{WAYBACK}/web/2017/{SITE}/cd/series/{rec['series_id']}"})
            cast = "、".join(v["name"] for v in rec.get("voice_actors", [])[:3])
            log(f"CD {n}/{len(todo)} #{cid} {rec['title'][:40]}" + (f" · CV {cast}" if cast else "")
                + ("" if rec["cover_file"] else "  (no cover)"))
        save(data)
    if not [c for c in prog["ids"] if c not in data["records"] and c not in prog["missing"]]:
        data["complete"] = True
        save(data)


def status(data):
    prog, recs = data["progress"], data["records"]
    ids = prog.get("ids") or []
    print(f"\n  {OUT}")
    print(f"  started {prog.get('started')}, last saved {data.get('built')}")
    print(f"  CD pages in the archive: {len(ids) or 'not read yet'}")
    print(f"  saved: {len(recs)}  ·  with cover: {sum(1 for r in recs.values() if r.get('cover_file'))}"
          f"  ·  no archived copy: {len(prog.get('missing', {}))}"
          f"  ·  left: {len([c for c in ids if c not in recs and c not in prog.get('missing', {})])}")
    by = {}
    for r in recs.values():
        for t in r.get("tags") or ["(untagged)"]:
            by[t] = by.get(t, 0) + 1
    if by:
        print("  " + "  ·  ".join(f"{k}: {v}" for k, v in sorted(by.items())))
    print()


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--status", action="store_true", help="show progress and stop")
    ap.add_argument("--requests", action="store_true", help="fetch without Firefox")
    ap.add_argument("--show", action="store_true", help="show the Firefox window")
    ap.add_argument("--limit", type=int, help="read at most this many CD pages, then stop")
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
    log("done" if data["complete"] else "stopped at the limit — run again to continue")
    return 0


if __name__ == "__main__":
    sys.exit(main())
