"""Otome CD Collection — self-hosted drama CD database.

Run:  python app.py            (opens your browser)
      python app.py --no-browser --port 8770
"""
import argparse
import base64
import json
import mimetypes
import os
import re
import socket
import sys
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor, wait
import webbrowser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

import requests

import db
import library
import maintenance
import transcribe
import translate_llm
from importers import SOURCES, SourceError, get_source, source_for_url

STATIC = os.path.join(db.ROOT, "static")
SEARCH_POOL = ThreadPoolExecutor(max_workers=8)
SEARCH_BUDGET = 20      # seconds "All sources" waits for any one site


class ApiError(Exception):
    def __init__(self, msg, status=400):
        super().__init__(msg)
        self.status = status


def translate_texts(texts, target="en"):
    """Machine-translate a list of strings with Google's free endpoint."""
    out = []
    for t in texts:
        if not t or not re.search(r"[぀-ヿ㐀-鿿]", t):
            out.append(t)
            continue
        r = requests.get("https://translate.googleapis.com/translate_a/single",
                         params={"client": "gtx", "sl": "ja", "tl": target, "dt": "t", "q": t},
                         timeout=20)
        r.raise_for_status()
        out.append("".join(seg[0] for seg in r.json()[0] if seg and seg[0]))
    return out


class Handler(BaseHTTPRequestHandler):
    server_version = "OtomeCD/1.0"

    def log_message(self, fmt, *args):
        if "/api/jobs/" not in (args[0] if args else ""):
            sys.stderr.write("  %s\n" % (fmt % args))

    # ------------------------------------------------------------ plumbing
    def send_json(self, obj, status=200):
        body = library.dumps(obj).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def send_file(self, path, cache=False):
        if not os.path.isfile(path):
            return self.send_error(HTTPStatus.NOT_FOUND)
        ctype = mimetypes.guess_type(path)[0] or "application/octet-stream"
        if ctype.startswith("text/") or ctype.endswith("javascript"):
            ctype += "; charset=utf-8"
        with open(path, "rb") as f:
            data = f.read()
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "max-age=86400" if cache else "no-cache")
        self.end_headers()
        self.wfile.write(data)

    def send_range(self, path):
        """Stream a file with HTTP Range support, so the audio player can seek."""
        size = os.path.getsize(path)
        start, end = 0, size - 1
        m = re.match(r"bytes=(\d*)-(\d*)", self.headers.get("Range") or "")
        if m and (m.group(1) or m.group(2)):
            if m.group(1):
                start = int(m.group(1))
                end = min(int(m.group(2)), size - 1) if m.group(2) else size - 1
            else:
                start = max(size - int(m.group(2)), 0)
            if start > end:
                self.send_response(416)
                self.send_header("Content-Range", f"bytes */{size}")
                self.end_headers()
                return
        self.send_response(206 if m else 200)
        self.send_header("Content-Type", mimetypes.guess_type(path)[0] or "application/octet-stream")
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(end - start + 1))
        if m:
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        self.end_headers()
        try:
            with open(path, "rb") as f:
                f.seek(start)
                left = end - start + 1
                while left > 0:
                    chunk = f.read(min(left, 1 << 16))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    left -= len(chunk)
        except (ConnectionError, OSError):
            pass        # the player moved on (seek / pause); not an error

    def body(self):
        n = int(self.headers.get("Content-Length") or 0)
        if not n:
            return {}
        try:
            return json.loads(self.rfile.read(n).decode("utf-8"))
        except ValueError:
            raise ApiError("Invalid JSON")

    def route(self, method):
        url = urlparse(self.path)
        path = url.path.rstrip("/") or "/"
        q = {k: v[0] for k, v in parse_qs(url.query).items()}
        try:
            if method == "GET" and not path.startswith("/api/"):
                return self.static(path)
            handler = getattr(self, "api_" + method.lower(), None)
            result = handler(path, q) if handler else None
            if result is None:
                raise ApiError("Not found", 404)
            self.send_json(result)
        except ApiError as e:
            self.send_json({"error": str(e)}, e.status)
        except SourceError as e:
            self.send_json({"error": str(e)}, 502)
        except Exception as e:  # pragma: no cover
            import traceback
            traceback.print_exc()
            self.send_json({"error": f"{type(e).__name__}: {e}"}, 500)

    def do_GET(self):
        self.route("GET")

    def do_POST(self):
        self.route("POST")

    def do_PATCH(self):
        self.route("PATCH")

    def do_DELETE(self):
        self.route("DELETE")

    def static(self, path):
        if path == "/":
            return self.send_file(os.path.join(STATIC, "index.html"))
        if path.startswith("/covers/"):
            name = os.path.basename(path)
            return self.send_file(os.path.join(db.COVERS_DIR, name), cache=True)
        m = re.fullmatch(r"/media/(\d+)", path)
        if m:
            cd = db.get_cd(int(m.group(1)))
            q = {k: v[0] for k, v in parse_qs(urlparse(self.path).query).items()}
            full = cd and cd.get("audio_dir") and transcribe.resolve(cd["audio_dir"], q.get("path") or "")
            if not full or os.path.splitext(full)[1].lower() not in transcribe.AUDIO_EXTS:
                return self.send_error(HTTPStatus.NOT_FOUND)
            return self.send_range(full)
        if path.startswith("/static/"):
            rel = os.path.normpath(path[len("/static/"):])
            if rel.startswith(".."):
                return self.send_error(HTTPStatus.FORBIDDEN)
            return self.send_file(os.path.join(STATIC, rel))
        self.send_error(HTTPStatus.NOT_FOUND)

    # ------------------------------------------------------------ API
    def api_get(self, path, q):
        if path == "/api/cds":
            return {"cds": db.list_cds(), "stats": db.stats()}
        m = re.fullmatch(r"/api/cds/(\d+)", path)
        if m:
            cd = db.get_cd(int(m.group(1)))
            if not cd:
                raise ApiError("No such CD", 404)
            return cd
        if path == "/api/stats":
            return db.stats()
        if path == "/api/maintenance/integrity":
            return maintenance.integrity()
        if path == "/api/maintenance/mojibake":
            return maintenance.scan_mojibake()
        if path == "/api/maintenance/orphan-transcripts":
            return maintenance.orphan_transcripts()
        if path == "/api/maintenance/export":
            return maintenance.export_library()
        if path == "/api/seiyuu/suggestions":
            return {"groups": maintenance.suggest_groups(), "aliases": maintenance.aliases()}
        if path == "/api/sources":
            return {"sources": [s.info() for s in SOURCES.values()]}
        if path == "/api/sources/check":
            ready = [s for s in SOURCES.values() if s.status == "ready"]

            def probe(src):
                t = time.time()
                try:
                    msg, ok = src.check(), True
                except Exception as e:
                    msg, ok = str(e), False
                return {"key": src.key, "ok": ok, "message": msg, "ms": int((time.time() - t) * 1000)}
            futs = [SEARCH_POOL.submit(probe, s) for s in ready]
            done, _ = wait(futs, timeout=45)
            out = [f.result() for f in futs if f in done]
            for s in ready:
                if not any(o["key"] == s.key for o in out):
                    out.append({"key": s.key, "ok": False, "message": "No answer within 45 s", "ms": 45000})
            return {"checks": out}
        if path == "/api/search":
            query = (q.get("q") or "").strip()
            if not query:
                raise ApiError("Type a series or title to search for.")
            if query.startswith("http"):
                return self.preview_url(query)
            key = q.get("source") or "all"
            srcs = [s for s in SOURCES.values() if s.status == "ready"
                    and not (getattr(s, "catalog_only", False) and not s.catalog())] \
                if key == "all" else [get_source(key)]
            series, releases, errors = [], [], []
            # Ask every source at once; a slow site can't hold up the others.
            futures = {SEARCH_POOL.submit(src.search, query, key != "all" or src.quick_search): src
                       for src in srcs}
            done, pending = wait(futures, timeout=SEARCH_BUDGET if key == "all" else 90)
            for fut, src in futures.items():   # keep a stable source order
                if fut in pending:
                    errors.append(f"{src.name} didn't answer within {SEARCH_BUDGET if key == 'all' else 90} s.")
                    continue
                try:
                    res = fut.result()
                except Exception as e:
                    errors.append(str(e) if isinstance(e, SourceError) else f"{src.name}: {e}")
                    continue
                for s in res["series"]:
                    s["source_name"] = src.name
                series += res["series"]
                releases += res["releases"]
            if errors and not series and not releases:
                raise SourceError(" ".join(errors))
            loose = library.make_preview(None, releases, kind="search") if releases else None
            return {"kind": "search", "series": series, "releases": loose, "errors": errors}
        if path == "/api/catalog":
            import catalogs
            out = []
            for src in SOURCES.values():
                if "catalog" in src.supports:
                    cat = catalogs.Catalog.load(src.key)
                    out.append({"source": src.key, "name": src.name,
                                "summary": cat.summary() if cat else None})
            job = library.active_catalog_job() or next(
                (j for j in reversed(list(library._jobs.values())) if j.get("kind") == "catalog"), None)
            return {"catalogs": out, "job": job}
        if path == "/api/crawl":
            return {"job": library.active_crawl() or next(
                (j for j in reversed(list(library._jobs.values())) if j.get("kind") == "crawl"), None)}
        if path == "/api/whisper":
            return {"status": transcribe.status(), "settings": transcribe.get_settings(),
                    "job": transcribe.active_job()}
        m = re.fullmatch(r"/api/cds/(\d+)/audio", path)
        if m:
            cd = self.cd(m.group(1))
            out = {"audio_dir": cd.get("audio_dir"), "tracks": [], "error": None,
                   "job": transcribe.active_job(cd["id"]) or transcribe.latest_job(cd["id"]),
                   "tjob": translate_llm.active_job(cd["id"]) or translate_llm.latest_job(cd["id"]),
                   "busy": transcribe.active_job()}
            if cd.get("audio_dir"):
                try:
                    out["tracks"] = translate_llm.scan(cd["audio_dir"])
                except FileNotFoundError as e:
                    out["error"] = str(e)
            return out
        if path == "/api/translation":
            return {"settings": translate_llm.public_settings(),
                    "providers": {k: v["name"] for k, v in translate_llm.PROVIDERS.items()},
                    "default_urls": {k: v["base_url"] for k, v in translate_llm.PROVIDERS.items()}}
        m = re.fullmatch(r"/api/cds/(\d+)/transcript", path)
        if m:
            cd = self.cd(m.group(1))
            full = cd.get("audio_dir") and transcribe.resolve(cd["audio_dir"], q.get("path") or "")
            if not full:
                raise ApiError("Transcript not found", 404)
            out = {"path": q.get("path"), "segments": transcribe.read_subtitles(full)}
            tr = q.get("translation")
            if tr and translate_llm.find_translation(cd["audio_dir"], q.get("path")) == tr:
                out["translated"] = translate_llm.translated_lines(cd["audio_dir"], q["path"], tr)
            return out
        m = re.fullmatch(r"/api/jobs/(\w+)", path)
        if m:
            job = library.get_job(m.group(1)) or transcribe.get_job(m.group(1)) \
                or translate_llm.get_job(m.group(1))
            if not job:
                raise ApiError("No such job", 404)
            return job
        return None

    def cd(self, cd_id):
        cd = db.get_cd(int(cd_id))
        if not cd:
            raise ApiError("No such CD", 404)
        return cd

    def preview_url(self, url):
        src = source_for_url(url)
        res = src.fetch_url(url)
        return library.make_preview(res["series"], res["releases"], kind=res["kind"])

    def api_post(self, path, q):
        data = self.body()
        if path == "/api/preview":
            if data.get("url"):
                return self.preview_url(data["url"].strip())
            src = get_source(data["source"])
            series, records = src.series_releases(data["series_id"])
            return library.make_preview(series, records)
        if path == "/api/catalog/build":
            key = data.get("source") or "all"
            keys = ["hibiki", "rejet", "otomex", "pokedora"] if key == "all" else [key]
            srcs = [get_source(k) for k in keys]
            for src in srcs:
                if "catalog" not in src.supports:
                    raise ApiError(f"{src.name} has no catalog builder.")
            try:
                return library.start_catalog_build(srcs, details=bool(data.get("details")),
                                                   fresh=bool(data.get("fresh")))
            except RuntimeError as e:
                raise ApiError(str(e), 409)
        if path == "/api/catalog/cancel":
            job = library.active_catalog_job()
            if job:
                job["cancel"] = True
            return {"ok": True}
        if path == "/api/crawl":
            src = get_source(data.get("source") or "otomex")
            if "crawl" not in src.supports:
                raise ApiError(f"{src.name} can't be crawled.")
            return library.start_crawl(src)
        if path == "/api/crawl/cancel":
            job = library.active_crawl()
            if job:
                job["cancel"] = True
            return {"ok": True}
        if path == "/api/import":
            try:
                return library.start_import(data["preview_id"], data.get("keys"),
                                            update_existing=data.get("update_existing", True),
                                            owned=data.get("owned", False))
            except KeyError as e:
                raise ApiError(str(e).strip("'"), 410)
        if path == "/api/cds":
            if not (data.get("title") or "").strip():
                raise ApiError("A title is required.")
            rec = library.manual_record(data)
            cover = data.get("cover_data")
            if cover:
                rec["cover_path"] = save_data_url(cover)
            elif rec.get("cover_url"):
                rec["cover_path"] = library.download_cover(rec["cover_url"], "manual-" + uuid.uuid4().hex[:8])
            return db.get_cd(db.insert_cd(rec))
        if path.startswith("/api/maintenance/") or path.startswith("/api/seiyuu/"):
            return self.maintenance_post(path, data)
        if path == "/api/whisper/settings":
            try:
                return {"settings": transcribe.save_settings(data)}
            except (ValueError, TypeError) as e:
                raise ApiError(str(e))
        if path == "/api/pick-folder":
            return {"path": pick_folder(data.get("initial"))}
        m = re.fullmatch(r"/api/cds/(\d+)/audio", path)
        if m:
            cd = self.cd(m.group(1))
            folder = (data.get("audio_dir") or "").strip().strip('"') or None
            if folder and not os.path.isdir(folder):
                raise ApiError(f"Folder not found: {folder}")
            db.update_cd(cd["id"], {"audio_dir": os.path.abspath(folder) if folder else None})
            return db.get_cd(cd["id"])
        m = re.fullmatch(r"/api/cds/(\d+)/transcribe", path)
        if m:
            cd = self.cd(m.group(1))
            if not cd.get("audio_dir"):
                raise ApiError("Choose this CD's audio folder first.")
            try:
                return transcribe.start(cd, data.get("paths"), data.get("settings"))
            except FileNotFoundError as e:
                raise ApiError(str(e), 404)
            except ValueError as e:
                raise ApiError(str(e))
            except RuntimeError as e:
                raise ApiError(str(e), 409)
        if path == "/api/translation/settings":
            try:
                return {"settings": translate_llm.save_settings(data)}
            except (ValueError, TypeError) as e:
                raise ApiError(str(e))
        m = re.fullmatch(r"/api/cds/(\d+)/translate-audio", path)
        if m:
            cd = self.cd(m.group(1))
            if not cd.get("audio_dir"):
                raise ApiError("Choose this CD's audio folder first.")
            try:
                return translate_llm.start(cd, data.get("paths"), bool(data.get("force")))
            except FileNotFoundError as e:
                raise ApiError(str(e), 404)
            except ValueError as e:
                raise ApiError(str(e))
            except RuntimeError as e:
                raise ApiError(str(e), 409)
        m = re.fullmatch(r"/api/translate-audio/(\w+)/cancel", path)
        if m:
            job = translate_llm.get_job(m.group(1))
            if job:
                job["cancel"] = True
            return {"ok": True}
        m = re.fullmatch(r"/api/transcribe/(\w+)/cancel", path)
        if m:
            job = transcribe.get_job(m.group(1))
            if job:
                job["cancel"] = True
            return {"ok": True}
        m = re.fullmatch(r"/api/cds/(\d+)/translate", path)
        if m:
            cd = db.get_cd(int(m.group(1)))
            if not cd:
                raise ApiError("No such CD", 404)
            if cd["translations"].get("tracks") and not data.get("force"):
                return cd
            texts = [cd.get("title_jp") or ""] + [t.get("title") or "" for t in cd["tracks"]] \
                + [cd.get("synopsis") or ""]
            try:
                tr = translate_texts(texts)
            except requests.RequestException as e:
                raise ApiError(f"Translation service unavailable: {e}", 502)
            n = len(cd["tracks"])
            db.update_cd(cd["id"], {"translations": {"title": tr[0], "tracks": tr[1:1 + n],
                                                     "synopsis": tr[1 + n]}})
            return db.get_cd(cd["id"])
        m = re.fullmatch(r"/api/cds/(\d+)/check", path)
        if m:
            cd = db.get_cd(int(m.group(1)))
            if not cd or not cd.get("source_url"):
                raise ApiError("This CD wasn't imported from an online source.")
            return self.preview_url(cd["source_url"])
        m = re.fullmatch(r"/api/cds/(\d+)/cover", path)
        if m:
            name = save_data_url(data.get("cover_data"))
            db.update_cd(int(m.group(1)), {"cover_path": name})
            return db.get_cd(int(m.group(1)))
        return None

    def maintenance_post(self, path, data):
        dry = data.get("dry_run", True)
        try:
            if path == "/api/maintenance/cleanup-covers":
                return maintenance.cleanup_covers(dry)
            if path == "/api/maintenance/rebuild-indexes":
                return maintenance.rebuild_indexes()
            if path == "/api/maintenance/fix-titles":
                return maintenance.fix_titles(dry)
            if path == "/api/maintenance/fix-mojibake":
                return maintenance.scan_mojibake(apply=True)
            if path == "/api/maintenance/orphan-transcripts":
                return maintenance.orphan_transcripts(dry)
            if path == "/api/maintenance/import":
                return maintenance.import_library(data.get("backup"), bool(data.get("replace")))
            if path == "/api/seiyuu/merge":
                return maintenance.merge(data.get("canonical"), data.get("aliases") or [],
                                         data.get("canonical_jp"), dry)
            if path == "/api/seiyuu/backfill-romanizations":
                return maintenance.backfill_romanizations(dry)
            if path == "/api/seiyuu/pin":
                return maintenance.pin(data.get("canonical_jp"), data.get("canonical_en"))
        except ValueError as e:
            raise ApiError(str(e))
        return None

    def api_patch(self, path, q):
        m = re.fullmatch(r"/api/cds/(\d+)", path)
        if not m:
            return None
        cd_id = int(m.group(1))
        if not db.get_cd(cd_id):
            raise ApiError("No such CD", 404)
        data = self.body()
        upd = {k: v for k, v in data.items() if k in db.EDITABLE_FIELDS}
        for k in ("voice_actors", "tags"):
            if k in data:
                upd[k] = data[k]
        db.update_cd(cd_id, upd)
        return db.get_cd(cd_id)

    def api_delete(self, path, q):
        m = re.fullmatch(r"/api/seiyuu/aliases/(.+)", path)
        if m:
            from urllib.parse import unquote
            if not maintenance.delete_alias(unquote(m.group(1))):
                raise ApiError("No such alias", 404)
            return {"ok": True}
        m = re.fullmatch(r"/api/cds/(\d+)", path)
        if not m:
            return None
        db.delete_cd(int(m.group(1)))
        return {"ok": True}


def save_data_url(data_url):
    m = re.match(r"data:(image/[\w.+-]+);base64,(.+)", data_url or "", re.S)
    if not m:
        raise ApiError("Cover must be an image.")
    ext = mimetypes.guess_extension(m.group(1)) or ".jpg"
    name = f"upload-{uuid.uuid4().hex[:10]}{ext}"
    with open(os.path.join(db.COVERS_DIR, name), "wb") as f:
        f.write(base64.b64decode(m.group(2)))
    return name


def pick_folder(initial=None):
    """Open a folder chooser on this PC (the app runs locally)."""
    try:
        import tkinter
        from tkinter import filedialog
    except ImportError:
        raise ApiError("No folder chooser available — paste the folder path instead.")
    root = tkinter.Tk()
    root.withdraw()
    root.attributes("-topmost", True)
    try:
        path = filedialog.askdirectory(initialdir=initial or None, title="Choose the CD's audio folder")
    finally:
        root.destroy()
    return os.path.normpath(path) if path else None


def free_port(start, host):
    for port in range(start, start + 30):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind((host, port))
                return port
            except OSError:
                continue
    raise SystemExit("No free port found")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--no-browser", action="store_true")
    args = ap.parse_args()
    db.db()
    port = free_port(args.port, args.host)
    url = f"http://{args.host}:{port}/"
    httpd = ThreadingHTTPServer((args.host, port), Handler)
    print(f"\n  Otome CD Collection running at {url}\n  Library: {db.DB_PATH}\n  Ctrl+C to stop.\n")
    # Load otomex's series list in the background so the first search is quick.
    def _warm():
        try:
            SOURCES["otomex"].all_series()
        except Exception as e:
            print(f"  (otomex.net archive not reachable yet: {e})")
    threading.Thread(target=_warm, daemon=True).start()
    if not args.no_browser:
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\n  Stopped.")


if __name__ == "__main__":
    main()
