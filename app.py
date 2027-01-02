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
import subprocess
import sys
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor, wait
import webbrowser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer as _ThreadingHTTPServer
from urllib.parse import parse_qs, quote, unquote, urlparse
import socketserver


class ThreadingHTTPServer(_ThreadingHTTPServer):
    """The standard server, minus its name lookup at start-up: HTTPServer.server_bind asks the network
    for this PC's full name (socket.getfqdn), which for 0.0.0.0 can stall for many seconds on Windows
    and made Pair mobile hang. Nothing here uses server_name."""
    request_queue_size = 128   # Python's 5 refuses some of the page's scripts when a load asks for them all at once

    def server_bind(self):
        socketserver.TCPServer.server_bind(self)
        host, port = self.server_address[:2]
        self.server_name, self.server_port = str(host), port


class TLSServer(ThreadingHTTPServer):
    """The https listener for the iPhone version (core/mobile_tls.py). The TLS handshake runs in each
    request's own thread, so a slow or refusing phone never holds up the others."""

    def __init__(self, address, handler, ctx):
        self.ctx = ctx
        super().__init__(address, handler)

    def get_request(self):
        sock, addr = self.socket.accept()
        return self.ctx.wrap_socket(sock, server_side=True, do_handshake_on_connect=False), addr

    def finish_request(self, request, client_address):
        try:
            request.settimeout(20)
            request.do_handshake()
            request.settimeout(None)
        except (OSError, ValueError):
            return          # an iPhone that doesn't trust the certificate yet, or a dropped connection
        super().finish_request(request, client_address)

    def handle_error(self, request, client_address):
        pass                # TLS noise (phones closing connections) isn't worth a traceback

# Code packages live in src/ so the repository root stays small.
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "src"))

import requests

from core import activity
from core import backup
from scanning import archives
from meta import bulkmeta
from core import collection
from meta import cover_search
from core import db
from scanning import dupes
from core import jobs
from core import library
from core import rescan
from core import restart
from core import diary, listening
from core import rukoji_updates
from core import suggest
from core import tag_suggest

from core import pricewatch
from core import secondhand
from core import shopping
from core import mobile_tasks
from scanning import maintenance
from scanning import misc_tokuten
from scanning import fixnames
from meta import metadata
from meta import names
from meta import series_fill
from audio import convert
from core import zip_export
from core import uploads
from core import forum_post
from audio import player
from scanning import scanner
from audio import optional_tools as tools
from meta import official_tokuten
from meta import tokuten
from audio import translate
from audio import subtrans
from audio import summarize
from audio import proofread
from audio import vocab
from audio import anki
from audio import dictionary
from audio import jiten
from audio import transcribe
from meta import vndb
from importers import SOURCES, SourceError, get_source, source_for_url
from importers.base import short_error, site_query

STATIC = os.path.join(db.SRC_DIR, "static")
# Mobile Lite: the phone app's calls under /mobile/. Off until Maintenance > Pair mobile (or --mobile)
# turns it on; it then stays on at later starts until turned off on the Phone page. While on,
# other devices on the network can reach only those calls. core/mobile_sync.py.
MOBILE = {"on": False, "port": None, "tls_port": None}
SERVER = {"host": None, "port": None, "lan": None, "tls": None}  # the main listener, the network one Pair mobile opens, its https twin
_mobile_lock = threading.Lock()
MOBILE_PAGE = os.path.join(db.SRC_DIR, "mobile", "pc", "phone.html")
MOBILE_WEB = os.path.join(db.SRC_DIR, "mobile", "web")     # the phone app's screens; iPhones run them from here
SEARCH_POOL = ThreadPoolExecutor(max_workers=8)
CONVERTED_DIR = os.path.join(db.DATA_DIR, "cache", "converted")     # FFmpeg copies the Player tab can play

THUMB_DIR = os.path.join(db.DATA_DIR, "cache", "thumbs")        # downsized covers for the grid, made on first request
THUMB_WIDTHS = (160, 320, 480, 640)
_thumb_lock = threading.Lock()


def cover_thumb(full, want):
    """Path of a JPEG copy of the cover `full` no wider than `want` (snapped up to a fixed step); the original if it is
    already small, missing, or cannot be read. Copies are cached by name, width and the original's modified time."""
    try:
        w = next((x for x in THUMB_WIDTHS if x >= want), THUMB_WIDTHS[-1])
        st = os.stat(full)
        out = os.path.join(THUMB_DIR, f"{os.path.basename(full)}.{w}.{int(st.st_mtime)}.jpg")
        if os.path.isfile(out):
            return out
        from PIL import Image
        with _thumb_lock:
            if os.path.isfile(out):
                return out
            with Image.open(full) as im:
                if im.width <= w and st.st_size < 200_000:
                    return full
                im.draft("RGB", (w * 2, w * 2))
                im = im.convert("RGBA") if "A" in im.getbands() or im.mode == "P" else im.convert("RGB")
                im.thumbnail((w, w * 3), Image.LANCZOS)
                if im.mode == "RGBA":
                    bg = Image.new("RGB", im.size, (255, 255, 255))
                    bg.paste(im, mask=im.getchannel("A"))
                    im = bg
                os.makedirs(THUMB_DIR, exist_ok=True)
                tmp = out + ".tmp"
                im.save(tmp, "JPEG", quality=82, optimize=True)
                os.replace(tmp, out)
        return out
    except Exception:
        return full
SEARCH_BUDGET = 20      # seconds "All sources" waits for any one site


def media_file(cd, rel):
    """Full path of one of a CD's audio files (rel is relative to its folder), or None."""
    full = cd and cd.get("audio_dir") and transcribe.resolve(cd["audio_dir"], rel or "")
    if full:
        full = archives.real(full)       # a kept archive unpacks only this track, to a temporary file
    ext = full and os.path.splitext(full)[1].lower()
    return full if ext and (ext in transcribe.AUDIO_EXTS or ext in transcribe.VIDEO_EXTS) else None


class ApiError(Exception):
    def __init__(self, msg, status=400):
        super().__init__(msg)
        self.status = status


class Handler(BaseHTTPRequestHandler):
    server_version = "OtomeCD/1.0"

    def log_message(self, fmt, *args):
        request = str(args[0]) if args else ""
        status = str(args[1]) if len(args) > 1 else ""
        # the page polls these every second while a job runs; the job prints its own progress
        polling = request.startswith("GET /api/jobs/") or request.startswith("GET /api/catalog ") \
            or request.startswith("GET /api/activity ") or request.startswith("GET /media/") \
            or request.startswith("GET /misc/") or request.startswith("GET /misc-thumb/") \
            or request.startswith("GET /mobile/m/")     # the player streams in pieces; the phone's media keys stay out of the console
        ok = status.startswith(("2", "3"))
        if request.startswith("GET /covers/") and ok:      # cover thumbnails: dozens per page load, nothing to read in them
            return
        if not ((polling or request.startswith("GET /api/")) and ok):     # the work itself is logged by the jobs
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

    def send_file(self, path, cache=False, ctype=None):
        if not os.path.isfile(path):
            return self.send_error(HTTPStatus.NOT_FOUND)
        ctype = ctype or mimetypes.guess_type(path)[0] or "application/octet-stream"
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

    def send_range(self, path, ctype, headers=None):
        """Stream a file, honouring Range requests so the player can seek without loading it whole."""
        try:
            size = os.path.getsize(path)
        except OSError:
            return self.send_error(HTTPStatus.NOT_FOUND)
        start, end, status = 0, size - 1, 200
        m = re.fullmatch(r"bytes=(\d*)-(\d*)", (self.headers.get("Range") or "").strip())
        if m and (m.group(1) or m.group(2)):
            if m.group(1):
                start, end = int(m.group(1)), int(m.group(2)) if m.group(2) else size - 1
            else:
                start = max(0, size - int(m.group(2)))
            end = min(end, size - 1)
            if start > end:
                self.send_response(416)
                self.send_header("Content-Range", f"bytes */{size}")
                self.end_headers()
                return
            status = 206
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(end - start + 1))
        if status == 206:
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        self.send_header("Cache-Control", "no-cache")
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        left = end - start + 1
        try:
            with open(path, "rb") as f:
                f.seek(start)
                while left > 0:
                    chunk = f.read(min(262144, left))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    left -= len(chunk)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass        # the player seeked or skipped and dropped this request

    MAX_BODY = 64 * 1024 * 1024
    # A Shelf backup with every cover embedded can be much bigger than an ordinary request; the import is a
    # one-off migration, so give that one path room to carry the pictures.
    MAX_IMPORT_BODY = 512 * 1024 * 1024

    def body(self):
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            raise ApiError("Bad Content-Length")
        limit = self.MAX_IMPORT_BODY if urlparse(self.path).path.rstrip("/") == "/api/maintenance/import" else self.MAX_BODY
        if n < 0 or n > limit:
            raise ApiError("Request too large", 413)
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
            if self.from_this_pc() and not self.local_origin_ok(method):
                raise ApiError("Blocked: this request didn't come from the app's own page", 403)
            outside = not self.from_this_pc() and (MOBILE["on"] or getattr(self.server, "mobile_only", False))
            if path.startswith("/mobile/") or path == "/mobile" or outside:
                result = self.mobile(method, path)
                if result is not False:
                    self.send_json(result)
                return
            if method == "GET" and not path.startswith("/api/"):
                return self.static(path)
            handler = getattr(self, "api_" + method.lower(), None)
            result = handler(path, q) if handler else None
            if result is None:
                raise ApiError("Not found", 404)
            if result is not False:     # False: the handler already sent a file
                self.send_json(result)
        except ApiError as e:
            self.send_json({"error": str(e)}, e.status)
        except SourceError as e:
            self.send_json({"error": str(e)}, 502)
        except Exception as e:  # pragma: no cover
            import traceback
            traceback.print_exc()
            self.send_json({"error": f"{type(e).__name__}: {e}"}, 500)

    # ------------------------------------------------------------ Mobile Lite (once Pair mobile is on)
    def from_this_pc(self):
        return self.client_address[0] in ("127.0.0.1", "::1", "::ffff:127.0.0.1")

    LOCAL_NAMES = ("127.0.0.1", "localhost", "::1")

    @classmethod
    def _hostname(cls, value):
        """Hostname part of a Host header or Origin/Referer URL ('' if unreadable)."""
        value = (value or "").strip()
        if "://" in value:
            return (urlparse(value).hostname or "").lower()
        return (urlparse("//" + value).hostname or "").lower()

    def local_origin_ok(self, method):
        """Requests from this PC must be addressed to the loopback name (blocks DNS rebinding), and
        state-changing ones must come from the app's own page, not another website (blocks CSRF)."""
        if self._hostname(self.headers.get("Host")) not in self.LOCAL_NAMES:
            return False
        origin = self.headers.get("Origin")
        if method != "GET" and origin is not None:
            return self._hostname(origin) in self.LOCAL_NAMES
        return True

    def mobile(self, method, path):
        """The phone app's calls, and the PC's own Phone page (pairing code, phones, reviews)."""
        from core import mobile_sync as ms
        phone_page = path in ("/mobile", "/mobile/pc") or path.startswith("/mobile/pc/")
        if not MOBILE["on"] and not (phone_page and self.from_this_pc()):
            raise ApiError("Not found", 404)
        if not path.startswith("/mobile/") and path != "/mobile":
            raise ApiError("Only the phone app's calls are open to the network", 403)
        data = self.body() if method == "POST" else {}
        if phone_page:
            if not self.from_this_pc():
                raise ApiError("The Phone page only opens on this PC", 403)
            if path in ("/mobile", "/mobile/pc"):
                self.send_file(MOBILE_PAGE)
                return False
            if path == "/mobile/pc/state":
                from core import mobile_tls
                return {**ms.pairing_code(), "on": MOBILE["on"], "addresses": ms.lan_addresses(), "port": MOBILE["port"],
                        "tls_port": MOBILE.get("tls_port"), "tls_ok": mobile_tls.available(),
                        "tls_install": mobile_tls.INSTALL,
                        "devices": ms.devices(), "reviews": ms.reviews()}
            if path == "/mobile/pc/on" and method == "POST":
                mobile_on()
                return {"ok": True}
            if path == "/mobile/pc/off" and method == "POST":
                mobile_off()
                return {"ok": True}
            if path == "/mobile/pc/code" and method == "POST":
                return ms.pairing_code(new=True)
            if path == "/mobile/pc/forget" and method == "POST":
                ms.forget(data.get("id"))
                return {"ok": True}
            if path == "/mobile/pc/decide" and method == "POST":
                return ms.decide(data.get("id"), bool(data.get("accept")))
            raise ApiError("Not found", 404)
        raw = urlparse(self.path).path          # `path` has lost its trailing slash
        if raw == "/mobile/web" and method == "GET":
            self.send_response(301)
            self.send_header("Location", "/mobile/web/")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return False
        m = re.fullmatch(r"/mobile/web/([\w-]+\.[\w]+)?", raw)
        if m and method == "GET":       # the iPhone version: the phone app's own screens, as a web app
            name = m.group(1) or "index.html"
            full = os.path.join(MOBILE_WEB, name)
            if os.path.dirname(os.path.abspath(full)) != os.path.abspath(MOBILE_WEB) or not os.path.isfile(full):
                raise ApiError("Not found", 404)
            self.send_file(full)
            return False
        if path in ("/mobile/ca.crt", "/mobile/iphone.crt") and method == "GET":
            from core import mobile_tls
            if not mobile_tls.available():
                raise ApiError("The PC is still getting a piece it needs for iPhones: try again in a minute", 503)
            data = mobile_tls.ca_pem()
            self.send_response(200)
            self.send_header("Content-Type", "application/x-x509-ca-cert")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Content-Disposition", 'attachment; filename="Otome-CD-Collection.crt"')
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)
            return False
        if path == "/mobile/iphone" and method == "GET":    # setup steps, opened in Safari over plain http
            self.send_file(os.path.join(MOBILE_WEB, "iphone.html"))
            return False
        if path == "/mobile/where" and method == "GET":     # the setup page asks where the https address is
            from core import mobile_tls
            return {"tls_port": MOBILE.get("tls_port"), "port": MOBILE["port"], "name": mobile_tls.local_name(),
                    "ca": mobile_tls.ca_name() if mobile_tls.available() else None}
        if path == "/mobile/pair" and method == "POST":
            try:
                return ms.pair(data.get("code"), data.get("device"))
            except PermissionError as e:
                raise ApiError(str(e), 403)
        m = re.fullmatch(r"/mobile/m/([\w-]+)/app/[\w.-]+\.apk", path)
        if m:                   # the phone app's update, opened in the phone's browser
            rel = ms.app_release()
            if not ms.media_key_ok(m.group(1)):
                raise ApiError("This link has expired", 401)
            if not rel:
                raise ApiError("No app build on this PC", 404)
            with open(rel["path"], "rb") as f:
                data = f.read()
            self.send_response(200)
            self.send_header("Content-Type", "application/vnd.android.package-archive")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Content-Disposition", f'attachment; filename="{os.path.basename(rel["path"])}"')
            self.end_headers()
            self.wfile.write(data)
            return False
        m = re.fullmatch(r"/mobile/m/([\w-]+)/file/(\d+)", path)
        if m:                   # offline albums: one track (original or phone copy) or subtitle file
            if not ms.media_key_ok(m.group(1)):
                raise ApiError("This link has expired", 401)
            q = {k: v[0] for k, v in parse_qs(urlparse(self.path).query).items()}
            full = ms.subtitle_or_audio(m.group(2), q.get("path"))
            if not full:
                raise ApiError("No such file", 404)
            if q.get("as") in ("phone", "aac") and not full.lower().endswith(ms.SUB_EXTS):
                try:
                    full = ms.phone_copy(full, "aac" if q.get("as") == "aac" else "opus")
                except RuntimeError as e:
                    raise ApiError(str(e), 503)
                self.send_range(full, "audio/mp4" if full.endswith(".m4a") else "audio/ogg")
            elif full.lower().endswith(ms.SUB_EXTS):
                self.send_range(full, "text/plain; charset=utf-8")
            else:
                self.send_range(full, player.mime(full))
            return False
        m = re.fullmatch(r"/mobile/m/([\w-]+)/(cover|audio)/(\d+)", path)
        if m:                   # the phone's <img>/<audio>: a media key in the path instead of the header
            if not ms.media_key_ok(m.group(1)):
                raise ApiError("This link has expired", 401)
            if m.group(2) == "cover":
                full = ms.cover_file(m.group(3))
                if not full:
                    raise ApiError("No cover", 404)
                self.send_file(full, cache=True)
                return False
            q = {k: v[0] for k, v in parse_qs(urlparse(self.path).query).items()}
            full = ms.media_file(m.group(3), q.get("path"))
            if not full:
                raise ApiError("No such track", 404)
            self.send_range(full, player.mime(full))
            return False
        device = ms.device_for(self.headers.get("X-Otome-Token"))
        if not device:
            raise ApiError("This phone isn't paired with this PC", 401)
        try:
            if path == "/mobile/hello":
                return ms.hello()
            if path == "/mobile/index":
                return {"index": ms.index()}
            if path == "/mobile/sync" and method == "POST":
                return ms.apply(device, data.get("payload") or {})
            if path == "/mobile/review":
                return {"reviews": ms.reviews(device_id=device)}
            if path == "/mobile/decide" and method == "POST":
                return ms.decide(data.get("id"), bool(data.get("accept")))
            if path == "/mobile/media-key":
                return {"key": ms.media_key(device), "hours": ms.MEDIA_HOURS}
            if path == "/mobile/playable":
                return {"ids": ms.playable_ids()}
            if path == "/mobile/app":
                rel = ms.app_release()
                return {k: v for k, v in rel.items() if k != "path"} if rel else {"version": None, "code": 0}
            if path == "/mobile/tasks":
                return mobile_tasks.status()
            if path == "/mobile/tasks/cds":
                return mobile_tasks.candidates()
            if path == "/mobile/tasks/start" and method == "POST":
                try:
                    return mobile_tasks.start(data.get("cd_id"), data.get("task"))
                except FileNotFoundError as e:
                    raise ApiError(str(e), 404)
                except translate.TranslateError as e:
                    raise ApiError(str(e))
                except RuntimeError as e:
                    raise ApiError(str(e), 409)
            if path == "/mobile/tasks/cancel" and method == "POST":
                return mobile_tasks.cancel(data.get("id"))
            if path == "/mobile/dict/line" and method == "POST":
                return ms.dict_line(data.get("text"))
            if path == "/mobile/dict/lines" and method == "POST":
                return ms.dict_lines(data.get("texts"))
            if path == "/mobile/anki/card" and method == "POST":
                return ms.anki_card(data)
            m = re.fullmatch(r"/mobile/download-plan/(\d+)", path)
            if m:
                return ms.download_plan(m.group(1))
            # the iPhone version can't read shop sites itself (Safari won't let a page do that), so at
            # home this PC does the shopping calls for it: lists, price checks, the second-hand search
            if path.startswith("/mobile/shop/"):
                return ms.web_shop(path[len("/mobile/shop/"):], data, method)
            m = re.fullmatch(r"/mobile/(cd|tracks|transcript)/(\d+)", path)
            if m:
                q = {k: v[0] for k, v in parse_qs(urlparse(self.path).query).items()}
                if m.group(1) == "cd":
                    return ms.cd_details(m.group(2))
                if m.group(1) == "tracks":
                    return ms.tracks(m.group(2))
                return ms.transcript(m.group(2), q.get("path"))
        except ValueError as e:
            raise ApiError(str(e))
        raise ApiError("Not found", 404)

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
            full = os.path.join(db.COVERS_DIR, name)
            w = parse_qs(urlparse(self.path).query).get("w", [""])[0]
            if w.isdigit():         # ?w=480: a small cached copy for grids, instead of the full-size original
                full = cover_thumb(full, int(w))
            return self.send_file(full, cache=True)
        if path.startswith("/tokuten-cover/"):
            return self.send_file(os.path.join(tokuten.COVER_DIR, os.path.basename(path)), cache=True)
        m = re.fullmatch(r"/misc/(\d+)", path)
        if m:
            cd = db.get_cd(int(m.group(1)))
            q = {k: v[0] for k, v in parse_qs(urlparse(self.path).query).items()}
            full = misc_tokuten.resolve(cd, q.get("path"))
            if not full:
                return self.send_error(HTTPStatus.NOT_FOUND)
            if q.get("download"):       # anything, as a download: never rendered on the app's origin
                name = quote(os.path.basename(full))
                return self.send_range(full, "application/octet-stream",
                                       {"Content-Disposition": f"attachment; filename*=UTF-8''{name}",
                                        "X-Content-Type-Options": "nosniff"})
            if not misc_tokuten.inline_ok(full):      # .html/.svg/… are download-only, never inline
                return self.send_error(HTTPStatus.NOT_FOUND)
            return self.send_range(full, misc_tokuten.mime(full), {"X-Content-Type-Options": "nosniff"})
        m = re.fullmatch(r"/misc-thumb/(\d+)", path)
        if m:
            cd = db.get_cd(int(m.group(1)))
            q = {k: v[0] for k, v in parse_qs(urlparse(self.path).query).items()}
            full = misc_tokuten.resolve(cd, q.get("path"))
            out = misc_tokuten.thumb(full, q.get("w") or 480) if full else None
            if not out:
                return self.send_error(HTTPStatus.NOT_FOUND)
            return self.send_file(out, cache=True, ctype="image/webp")
        m = re.fullmatch(r"/media/(\d+)", path)
        if m:
            cd = db.get_cd(int(m.group(1)))
            q = {k: v[0] for k, v in parse_qs(urlparse(self.path).query).items()}
            full = media_file(cd, q.get("path"))
            if not full:
                return self.send_error(HTTPStatus.NOT_FOUND)
            if q.get("convert"):        # made by POST /api/media/<id>/convert first, so this is instant
                try:
                    full, ctype = tools.converted(full, CONVERTED_DIR)
                except (RuntimeError, OSError, subprocess.SubprocessError):
                    return self.send_error(HTTPStatus.SERVICE_UNAVAILABLE)
                return self.send_range(full, ctype)
            return self.send_range(full, player.mime(full))     # fixed table: Windows' registry types vary
        if path.startswith("/static/"):
            root = os.path.abspath(STATIC)
            full = os.path.abspath(os.path.join(root, unquote(path[len("/static/"):]).lstrip("/\\")))
            try:
                inside = os.path.commonpath([full, root]) == root
            except ValueError:      # another drive (C:/...)
                inside = False
            if not inside:
                return self.send_error(HTTPStatus.FORBIDDEN)
            return self.send_file(full)
        self.send_error(HTTPStatus.NOT_FOUND)

    # ------------------------------------------------------------ API
    def shopping_post(self, action, data):
        try:
            if action == "add":
                return shopping.add(data.get("text") or "")
            item_id = int(data.get("id") or 0)
            if action == "remove":
                shopping.remove(item_id)
                return {"ok": True}
            if action == "update":
                return shopping.update(item_id, data.get("max_price"), data.get("note"))
            if action == "refresh":
                return shopping.refresh(item_id)
        except ValueError as e:
            raise ApiError(str(e))
        raise ApiError("Not found", 404)

    def secondhand_post(self, action, data):
        """Second-hand search runs only when this is called (a button press); nothing schedules it."""
        if action != "search":
            raise ApiError("Not found", 404)
        try:
            query, vas = data.get("query") or "", []
            if data.get("cd_id"):
                cd = db.get_cd(int(data["cd_id"]))
                if not cd:
                    raise ValueError("That CD isn't in the library")
                query, vas = cd["title"], [v["name"] for v in cd.get("voice_actors") or [] if v.get("name")]
            elif data.get("title"):
                query = data["title"]
            return secondhand.search(query, vas, force=bool(data.get("force")), with_mercari=bool(data.get("mercari")))
        except ValueError as e:
            raise ApiError(str(e))

    def wishlist_post(self, action, data):
        try:
            cd_id = int(data.get("cd_id") or 0)
            if action == "add":
                return pricewatch.add(cd_id, data.get("max_price") or 0)
            if action == "remove":
                pricewatch.remove(cd_id)
                return {"ok": True}
            if action == "max":
                return pricewatch.set_max(cd_id, data.get("max_price") or 0)
            if action == "link":
                return pricewatch.add_link(cd_id, data.get("url"))
            if action == "unlink":
                return pricewatch.remove_link(cd_id, data.get("store"))
            if action == "refresh":
                return pricewatch.refresh(cd_id)
        except ValueError as e:
            raise ApiError(str(e))
        raise ApiError("Not found", 404)

    def jiten_post(self, path, data):
        """📖 Learning: Jiten key, ratings, pre-study decks, Anki → Jiten."""
        try:
            if path == "/api/jiten/settings":
                return {"settings": jiten.save_settings(data)}
            if path == "/api/jiten/test":
                return jiten.test(data.get("key") or None)
            if path == "/api/jiten/rate":
                ids = [int(i) for i in data.get("ids") or []] or None
                return {"job": jiten.start("rate", ids)}
            if path == "/api/jiten/refresh":
                return {"job": jiten.start("refresh")}
            if path == "/api/jiten/prestudy/preview":
                return jiten.preview(data.get("cd_id") or 0, data.get("track") or None,
                                     max(1, min(200, int(data.get("limit") or 40))),
                                     data.get("common_only", True) is not False, max(1, int(data.get("min_count") or 1)))
            if path == "/api/jiten/prestudy/make":
                return {"job": jiten.make_deck(data.get("cd_id") or 0, data.get("words"))}
            if path == "/api/jiten/anki-sync":
                return jiten.anki_to_jiten(dry_run=bool(data.get("dry_run")))
        except ValueError as e:
            raise ApiError(str(e))
        except RuntimeError as e:
            raise ApiError(str(e), 409)
        except (jiten.JitenError, anki.AnkiError) as e:
            raise ApiError(str(e), 502 if "reach" in str(e) or "answering" in str(e) else 400)
        raise ApiError("Unknown Jiten action", 404)

    @staticmethod
    def logged_mine(cd, data, res):
        """A card mined from the Player goes in the Diary's learning log (once per Anki note)."""
        if res and res.get("matched") and res.get("note_id"):
            diary.log_learning("mined", cd["id"], data.get("path"), res.get("expression"),
                               {"note_id": res["note_id"]}, ext_id=f"anki-{res['note_id']}")
        return res

    def diary_get(self, path, q):
        """Diary: the calendar, a CD's entries, Summary review."""
        try:
            if path == "/api/diary/calendar":
                return {"days": diary.calendar(q.get("from") or "", q.get("to") or "")}
            if path == "/api/diary/summary":
                return diary.summary(q.get("kind") or "month", q.get("year") or 0, q.get("month"))
            if path == "/api/diary/session":
                return {"session": diary.get_session(q.get("uid") or "")}
            if path == "/api/diary/periods":
                return {"years": diary.periods(), "months": diary.months()}
            if path == "/api/diary/entries":
                return diary.entries()
            m = re.fullmatch(r"/api/diary/cd/(\d+)", path)
            if m:
                return diary.cd_page(int(m.group(1)))
        except (ValueError, TypeError) as e:
            raise ApiError(str(e))
        raise ApiError("Not found", 404)

    def api_get(self, path, q):
        if path == "/api/app/status":
            # what the page needs to offer a restart: when this copy started, and whether the .py files
            # have changed since (i.e. it is running old code)
            return restart.status(SERVER.get("port"), busy=len(jobs.running()))
        if path.startswith("/api/diary/"):
            return self.diary_get(path, q)
        if path == "/api/cds":
            return {"cds": listening.attach(db.list_cds()), "hidden_cds": listening.attach(db.list_cds(hidden=True)),
                    "stats": db.stats(), "continue": listening.continue_listening()}
        if path == "/api/cds/match":        # adding by hand: a CD the library already has under this number or title
            rec = {k: (q.get(k) or "").strip() for k in ("title", "title_jp", "catalog_no")}
            found = db.find_existing(rec)
            cd = db.get_cd(found) if found else None
            if not cd or cd.get("hidden"):
                return {"match": None}
            cat = db.norm_catalog(rec["catalog_no"])
            return {"match": {"id": cd["id"], "title": cd["title"], "catalog_no": cd.get("catalog_no"), "owned": bool(cd.get("owned")),
                              "by": "catalog" if cat and cat == db.norm_catalog(cd.get("catalog_no")) else "title"}}
        if path == "/api/backup":
            return backup.status()
        if path == "/api/listening/last":
            return {"last": listening.last_played()}
        m = re.fullmatch(r"/api/cds/(\d+)/misc-tokuten", path)
        if m:
            cd = db.get_cd(int(m.group(1)))
            if not cd:
                raise ApiError("No such CD", 404)
            return misc_tokuten.listing(cd)
        m = re.fullmatch(r"/api/cds/(\d+)", path)
        if m:
            cd = db.get_cd(int(m.group(1)))
            if not cd:
                raise ApiError("No such CD", 404)
            return cd
        if path == "/api/maintenance/integrity":
            return maintenance.integrity()
        if path == "/api/maintenance/mojibake":
            return maintenance.scan_mojibake()
        if path == "/api/maintenance/orphan-transcripts":
            return maintenance.orphan_transcripts()
        if path == "/api/maintenance/orphan-archives":
            return maintenance.orphan_archives()
        if path == "/api/maintenance/invalid-paths":
            return maintenance.invalid_paths()
        if path == "/api/maintenance/split-works":
            return maintenance.split_works()
        if path == "/api/maintenance/fix-series":
            return series_fill.fix_series_plan()
        if path == "/api/maintenance/export":
            return maintenance.export_library(include_covers=q.get("covers") in ("1", "true", "yes"))
        if path == "/api/maintenance/rukoji-updates":
            return rukoji_updates.status()
        if path == "/api/convert":
            return convert.options()
        if path == "/api/names":
            try:
                return names.listing(q.get("kind"))
            except ValueError as e:
                raise ApiError(str(e))
        if path == "/api/seiyuu/suggestions":
            from core import va_names
            vas = [r[0] for r in db.db().execute("SELECT name FROM voice_actors")]
            return {"groups": maintenance.suggest_groups(), "aliases": maintenance.aliases(),
                    "joined": [j for j in names.joins() if j["kind"] == "voice"],
                    "missing_en": va_names.missing_english(vas),
                    "unasked_en": len(va_names.missing_english(vas, unasked=True))}
        if path == "/api/tokuten":
            return tokuten.listing()
        if path == "/api/wishlist":
            return pricewatch.listing()
        if path == "/api/shopping":
            return shopping.listing()
        if path == "/api/tokuten/check-folders":
            return tokuten.check_folders(False)
        if path == "/api/tokuten/obtained":
            return {"obtained": tokuten.obtained(int(q.get("cd_id") or 0))}
        if path == "/api/tokuten/vndb/search":
            try:
                return {"games": vndb.search(q.get("q"))}
            except vndb.VndbError as e:
                raise ApiError(str(e), 502)
        if path == "/api/tokuten/find":
            url = (q.get("url") or "").strip()
            try:
                if not url and q.get("vndb_id"):
                    url = vndb.game(q["vndb_id"]).get("official_url") or ""
                key = q.get("vndb_id") or (q.get("game_title") or "").lower()
                known = [e["title"] for e in tokuten.listing()["entries"] if (e["vndb_id"] or e["game_title"].lower()) == key]
                return official_tokuten.find(url, known)
            except (ValueError, vndb.VndbError) as e:
                raise ApiError(str(e), 502)
        if path == "/api/tokuten/vndb/game":
            try:
                return vndb.game(q.get("id"))
            except vndb.VndbError as e:
                raise ApiError(str(e), 502)
        if path == "/api/ignored":
            return {"ignored": db.list_ignored()}
        if path == "/api/stats":
            return db.stats()
        if path == "/api/activity":
            return activity.feed() | {"backup": backup.health()}
        if path == "/api/suggest/options":
            cd = db.get_cd(int(q.get("cd_id") or 0))
            if not cd:
                raise ApiError("No such CD", 404)
            return {"options": suggest.options(cd)}
        if path == "/api/duplicates":
            return {"groups": dupes.scan(), "decided": len(dupes.decided())}
        if path == "/api/tools":
            return {"tools": tools.status()}
        m = re.fullmatch(r"/api/scan/(\w+)/cover/(\d+)", path)
        if m:
            try:
                f = scanner.cover_file(m.group(1), m.group(2))
            except (KeyError, IndexError):
                f = None
            if not f:
                raise ApiError("No cover", 404)
            self.send_file(f)
            return False
        if path == "/api/tags":
            return {"tags": db.list_tags()}
        if path == "/api/sources":
            return {"sources": [s.info() for s in SOURCES.values()]}
        if path == "/api/translate/engines":
            return {"web": [{"key": k, "name": v} for k, v in translate.WEB_ENGINES.items()],
                    "presets": translate.LLM_PRESETS}
        if path == "/api/glossary":
            return {"glossary": vocab.get_global()}
        if path == "/api/translate/detect":
            return {"servers": translate.detect_servers()}
        if path == "/api/translate/models":
            try:
                models = translate.list_models(q.get("url"))
                return {"models": models, "suggested": translate.suggest_model(models)}
            except translate.TranslateError as e:
                raise ApiError(str(e), 502)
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
            # -Sub Title- would read as "without Sub" to a site; ～ vs ~ would miss its listing
            futures = {SEARCH_POOL.submit(src.search, site_query(query), key != "all" or src.quick_search): src
                       for src in srcs}
            done, pending = wait(futures, timeout=SEARCH_BUDGET if key == "all" else 90)
            for fut, src in futures.items():   # keep a stable source order
                if fut in pending:
                    errors.append(f"{src.name} didn't answer within {SEARCH_BUDGET if key == 'all' else 90} s.")
                    continue
                try:
                    res = fut.result()
                except Exception as e:
                    errors.append(short_error(e, src.name))
                    continue
                for s in res["series"]:
                    s["source_name"] = src.name
                series += res["series"]
                releases += res["releases"]
            if errors and not series and not releases:
                raise SourceError(" ".join(errors))
            loose = library.make_preview(None, releases, kind="search") if releases else None
            return {"kind": "search", "series": series, "releases": loose, "errors": errors}
        if path == "/api/cover-search":
            try:
                results, errors = cover_search.search(q.get("q"), int(q.get("page") or 1), q.get("source") or "all")
                return {"results": results, "errors": errors}
            except cover_search.CoverSearchError as e:
                raise ApiError(str(e), 502)
        if path == "/api/catalog":
            from core import catalogs
            out = []
            for src in SOURCES.values():
                if "catalog" in src.supports:
                    cat = catalogs.Catalog.load(src.key)
                    out.append({"source": src.key, "name": src.name,
                                "summary": cat.summary() if cat else None})
            return {"catalogs": out, "job": jobs.latest("catalog")}
        if path == "/api/whisper":
            return {"status": transcribe.status(), "settings": transcribe.get_settings(),
                    "job": jobs.view(transcribe.active_job())}
        if path == "/api/collection":
            return {"settings": collection.get_settings(), "job": jobs.latest("collection"),
                    "metadata": collection.fetch_metadata_status(), "bulk": bulkmeta.status(),
                    "meta_job": bulkmeta.job_view()}
        if path == "/api/uploads/settings":    # Maintenance → Tools & catalogs → Upload hosts
            return {"hosts": uploads.public()}
        if path == "/api/anki/status":
            return anki.status()
        if path == "/api/jiten/settings":   # 📖 Learning → Setup
            return {"settings": jiten.public(), "job": jiten.view_job(), "deck_job": jiten.deck_job()}
        if path == "/api/jiten/ratings":    # difficulty badges: every rated CD (refreshes known states about daily)
            if not jiten.has_key():
                return {"ratings": {}, "job": jiten.view_job(), "enabled": False}
            jiten.maybe_refresh()
            return {"ratings": {str(k): v for k, v in jiten.ratings().items()}, "job": jiten.view_job(),
                    "enabled": True, "settings": jiten.public()}
        if path == "/api/jiten/known":      # the user's Jiten totals (words / kanji known), for 📖 Learning
            if not jiten.has_key():
                return {"enabled": False}
            try:
                return {"enabled": True, "known": jiten.known_totals(force=q.get("force") == "1")}
            except jiten.JitenError as e:
                return {"enabled": True, "error": str(e)}
        if path == "/api/jiten/cd":         # one CD's rating with its tracks
            return {"rating": jiten.cd_rating(int(q.get("id") or 0)) if jiten.has_key() else None}
        if path == "/api/jiten/prestudy/job":
            return {"job": jiten.deck_job()}
        if path == "/api/dict/status":
            return dictionary.status()
        if path == "/api/transcribe/jobs":
            return {"jobs": [jobs.view(j) for j in transcribe.recent_jobs()]}
        if path == "/api/transcription/overview":
            # ?ids=1,2,3 asks about just those CDs (the Library's re-transcribe check, when the full scan
            # hasn't finished yet); no ids keeps the whole library, which is what the tabs read.
            ids = {int(x) for x in (q.get("ids") or "").split(",") if x.strip().isdigit()}
            cds = db.list_cds()
            if ids:
                cds = [c for c in cds if c["id"] in ids]
            return {"cds": transcribe.overview(cds)}
        m = re.fullmatch(r"/api/cds/(\d+)/audio", path)
        if m:
            cd = self.cd(m.group(1))
            out = {"audio_dir": cd.get("audio_dir"), "tracks": [], "error": None,
                   "job": jobs.view(transcribe.active_job(cd["id"]) or transcribe.latest_job(cd["id"])),
                   "tjob": subtrans.active_job(cd["id"]) or subtrans.latest_job(cd["id"]),
                   "pjob": proofread.active_job(cd["id"]) or proofread.latest_job(cd["id"]),
                   "vjob": vocab.active_job(cd["id"]) or vocab.latest_job(cd["id"]),
                   "sjob": summarize.active_job(cd["id"]) or summarize.latest_job(cd["id"]),
                   "busy": jobs.view(transcribe.active_job())}
            if cd.get("audio_dir"):
                try:
                    archives.folder(cd["audio_dir"], unpack=True)    # an archive is unpacked once, on first open
                    out["tracks"] = transcribe.add_lengths(cd["audio_dir"], transcribe.scan(cd["audio_dir"]))
                    for t in out["tracks"]:
                        t["summary"] = summarize.read(cd["audio_dir"], t["path"]) if t["transcript"] else None
                    marks = listening.track_marks(cd["id"], out["tracks"])
                    for t in out["tracks"]:
                        t["listen"] = marks[t["path"]]
                except FileNotFoundError as e:
                    out["error"] = str(e)
            out["listen"] = listening.summary(cd["id"])
            return out
        m = re.fullmatch(r"/api/cds/(\d+)/variants", path)
        if m:       # the keeper plus every kept run of one track, with the model that made each
            cd = self.cd(m.group(1))
            if not cd.get("audio_dir"):
                raise ApiError("Choose this CD's audio folder first.")
            track = q.get("path") or ""
            if not track:
                raise ApiError("Which track?")
            try:
                return {"path": track, "variants": transcribe.variants(cd["audio_dir"], track)}
            except (OSError, ValueError) as e:
                raise ApiError(str(e))
        m = re.fullmatch(r"/api/cds/(\d+)/transcript", path)
        if m:
            cd = self.cd(m.group(1))
            full = cd.get("audio_dir") and transcribe.resolve(cd["audio_dir"], q.get("path") or "")
            if not full:
                raise ApiError("Transcript not found", 404)
            return {"path": q.get("path"), "segments": transcribe.read_subtitles(full)}
        m = re.fullmatch(r"/api/cds/(\d+)/review", path)
        if m:       # lines the last transcription of a track was unsure of (Compare SRTs marks them)
            cd = self.cd(m.group(1))
            return {"lines": transcribe.read_review(cd["audio_dir"], q.get("path") or "") if cd.get("audio_dir") else []}
        m = re.fullmatch(r"/api/jobs/(\w+)", path)
        if m:
            job = jobs.view(jobs.get(m.group(1)))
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
        if path == "/api/app/restart":
            # the answer goes out first, then the server loop stops and main() replaces the process
            if not getattr(self.server, "main_listener", False):
                raise ApiError("Restart from the app's own window (the address it printed), not the phone's.", 409)
            restart.request()
            threading.Timer(restart.DELAY, self.server.shutdown).start()
            return {"ok": True, "restarting": True}
        if path == "/api/listens":
            # one stretch of the Player playing a track (sent every ~30 s while it plays, and when it stops)
            try:
                out = listening.record(data["cd_id"], data.get("track") or "", data["ext_id"], data.get("heard_s") or 0,
                                       data.get("length_s"), bool(data.get("reached_end")), data.get("started_at"),
                                       None, "pc", data.get("resume_t"))
            except (KeyError, TypeError, ValueError) as e:
                raise ApiError(f"Bad listen: {e}")
            if out is None:
                raise ApiError("No such CD", 404)
            return {"listen": out}
        if path == "/api/backup/now":
            try:
                return {"made": backup.make("manual"), **backup.status()}
            except (OSError, ValueError) as e:
                raise ApiError(f"Backup failed: {e}", 409)
        if path == "/api/backup/settings":
            try:
                return backup.configure(data.get("folder"), data.get("enabled"), bool(data.get("same_drive_ok")))
            except (OSError, ValueError) as e:
                raise ApiError(str(e))
        if path == "/api/backup/restore":
            try:
                return backup.restore(data.get("name"))
            except (OSError, ValueError) as e:
                raise ApiError(str(e), 409)
        if path == "/api/backup/before":
            # the page asks for one before it edits or deletes many CDs one request at a time
            ids = data.get("ids")
            return backup.before_status(data.get("action") or "bulk-edit", [int(i) for i in ids] if ids else None)
        if path == "/api/backup/open":
            folder = backup.settings()["folder"]
            if not os.path.isdir(folder):
                raise ApiError("The backup folder doesn't exist yet (no backup has been made)", 404)
            os.startfile(folder) if hasattr(os, "startfile") else None
            return {"ok": True}
        if path == "/api/diary/session":
            try:
                return {"session": diary.save_session(data.get("session"), base=data.get("base"))}
            except diary.Conflict as c:             # edited on the phone or in another window meanwhile
                return {"conflict": c.current}
            except (ValueError, TypeError) as e:
                raise ApiError(str(e))
        if path == "/api/diary/cd-notes":
            try:
                return {"ok": True, "updated_at": diary.set_learning_notes(data.get("cd_id") or 0, data.get("notes"), data.get("base"))}
            except diary.Conflict as c:
                return {"conflict": c.current}
            except (ValueError, TypeError) as e:
                raise ApiError(str(e))
        if path == "/api/diary/session/delete":
            try:
                return {"session": diary.delete_session(data.get("uid") or "")}
            except ValueError as e:
                raise ApiError(str(e))
        if path == "/api/listening/hide-continue":
            # ✕ on a Continue listening cover: off the row until the CD is played again
            try:
                out = listening.hide_continue(int(data.get("id")))
            except (TypeError, ValueError) as e:
                raise ApiError(str(e))
            if out is None:
                raise ApiError("No such CD", 404)
            return {"listen": out}
        if path == "/api/listening/status":
            try:
                out = listening.set_override(data.get("ids") or [], data.get("status"))
            except ValueError as e:
                raise ApiError(str(e))
            return {"listen": {str(k): v for k, v in out.items()}}
        if path == "/api/anki/settings":
            try:
                return {"settings": anki.save_settings(data)}
            except ValueError as e:
                raise ApiError(str(e))
        if path == "/api/anki/past":        # Learning → Setup: cards mined before the Diary kept a log
            try:
                return anki.past_mining(dry_run=bool(data.get("dry_run")))
            except anki.AnkiError as e:
                raise ApiError(str(e), 502 if "answering" in str(e) else 400)
        if path.startswith("/api/jiten/"):
            return self.jiten_post(path, data)
        if path == "/api/dict/install":     # Maintenance → Dictionaries & mining
            try:
                return dictionary.start_install(data.get("pack"))
            except ValueError as e:
                raise ApiError(str(e))
            except RuntimeError as e:
                raise ApiError(str(e), 409)
        if path == "/api/dict/remove":
            try:
                return dictionary.remove(data.get("pack"))
            except ValueError as e:
                raise ApiError(str(e))
        if path == "/api/dict/line":        # Player word picker: a line's words and their dictionary entries
            return dictionary.line((data.get("text") or "")[:400])
        if path == "/api/dict/lines":       # Player Learning mode: several lines' words at once, as they scroll into view
            return {"lines": [dictionary.line(str(t or "")[:400]) for t in (data.get("texts") or [])[:40]]}
        if path == "/api/anki/pick":        # Player word picker: the chosen word becomes a whole card
            cd = self.cd(data.get("cd_id") or 0)
            full = media_file(cd, data.get("path"))
            ja = data.get("transcript") and transcribe.resolve(cd.get("audio_dir") or "", data["transcript"])
            if not full or not ja:
                raise ApiError("That track or its subtitles aren't in this CD's folder any more — open the CD again.")
            en = data.get("translation") and transcribe.resolve(cd["audio_dir"], data["translation"])
            try:
                return self.logged_mine(cd, data, anki.mine_pick(
                    cd, full, data.get("path"), transcribe.read_subtitles(ja), data.get("line"),
                    data.get("start"), data.get("end"), transcribe.read_subtitles(en) if en else None,
                    data.get("index"), "app" if data.get("source") == "app" else "web"))
            except anki.AnkiError as e:
                raise ApiError(str(e), 502 if "answering" in str(e) else 400)
        if path == "/api/anki/mine":        # Player: fill in the card Yomitan just made from one of this track's lines
            cd = self.cd(data.get("cd_id") or 0)
            full = media_file(cd, data.get("path"))
            if not full:
                raise ApiError("That track isn't in this CD's folder any more — open the CD again.")
            sub = lambda rel: rel and transcribe.resolve(cd["audio_dir"], rel)
            ja, en = sub(data.get("transcript")), sub(data.get("translation"))
            if not ja:
                raise ApiError("This track has no Japanese subtitles to match the card against.")
            try:
                return self.logged_mine(cd, data, anki.mine(
                    cd, full, data.get("path"), transcribe.read_subtitles(ja),
                    transcribe.read_subtitles(en) if en else None, data.get("t"), data.get("index"),
                    "app" if data.get("source") == "app" else "web", bool(data.get("auto")), data.get("note_id")))
            except anki.AnkiError as e:
                raise ApiError(str(e), 502 if "answering" in str(e) else 400)
        if path == "/api/activity/clear":
            activity.clear()
            return {"ok": True}
        if path == "/api/activity/cancel":
            return {"ok": jobs.cancel(data.get("id"))}
        if path == "/api/mobile/on":            # Maintenance > Pair mobile; the Phone page (/mobile) takes it from there
            mobile_on()
            return {"ok": True, "port": MOBILE["port"]}
        if path.startswith("/api/maintenance/") or path.startswith("/api/seiyuu/"):
            return self.maintenance_post(path, data)
        if path.startswith("/api/names/"):      # one name in several spellings (meta/names.py)
            return self.names_post(path[11:], data)
        if path in ("/api/convert/plan", "/api/convert/start"):
            # Maintenance > Convert audio: WAV -> FLAC, or lossless -> Opus/MP3 (audio/convert.py)
            args = (data.get("root"), data.get("mode"), data.get("preset") or "flac", data.get("target") or "replace",
                    data.get("out_dir"))
            try:
                if path.endswith("/plan"):
                    return convert.summary(convert.plan(*args))
                return convert.start(*args, originals=data.get("originals") or "move")
            except convert.ConvertError as e:
                raise ApiError(str(e))
        if path in ("/api/zip-export/plan", "/api/zip-export/start"):
            # CD detail > Zip and Export: zip a folder's contents, optionally with a password (core/zip_export.py)
            args = (data.get("cd_id"), data.get("source"), data.get("scheme"), data.get("tag"), data.get("custom"),
                    data.get("out_dir") or None)
            try:
                if path.endswith("/plan"):
                    return zip_export.plan(*args, password=data.get("password"), subs=data.get("subs"),
                                           split=bool(data.get("split")))
                return zip_export.start(*args, password=data.get("password"), encryption=data.get("encryption") or "aes256",
                                        subs=data.get("subs"), split=bool(data.get("split")))
            except zip_export.ZipExportError as e:
                raise ApiError(str(e))
        if path in ("/api/zip-export/plan-many", "/api/zip-export/start-many"):
            # Library > select CDs > Zip selected: several CDs' folders into one zip, one top folder per CD
            args = (data.get("cd_ids") or [], data.get("name"), data.get("inner") or "folder", data.get("out_dir") or None)
            extra = dict(subs=data.get("subs"), name_scheme=data.get("name_scheme") or "custom", tag=data.get("tag"),
                         split=bool(data.get("split")))
            try:
                if path.endswith("/plan-many"):
                    return zip_export.plan_many(*args, password=data.get("password"), **extra)
                return zip_export.start_many(*args, password=data.get("password"),
                                             encryption=data.get("encryption") or "aes256", **extra)
            except zip_export.ZipExportError as e:
                raise ApiError(str(e))
        if path.startswith("/api/post/"):
            # Zip and Export > Create post: a BBCode forum post for one CD or several (core/forum_post.py)
            try:
                if path == "/api/post/data":
                    return forum_post.data_many(data.get("cd_ids") or []) if data.get("cd_ids") else forum_post.data(data.get("cd_id"))
                if path == "/api/post/render":
                    urls, host = data.get("urls") or [], data.get("host") or ""
                    if data.get("kind") == "many":
                        return {"text": forum_post.render_many(data.get("template"), data.get("slide"), data.get("values"),
                                                               data.get("items"), urls, host, bool(data.get("cover_links")))}
                    return {"text": forum_post.render(data.get("template"), data.get("values"), data.get("header"),
                                                      data.get("characters"), urls, host)}
                if path == "/api/post/template":
                    kind = data.get("kind") or "one"
                    return {"text": forum_post.save_template(kind, data["text"]) if "text" in data else forum_post.template(kind),
                            "default": forum_post.DEFAULTS.get(kind, "")}
                if path == "/api/post/save":
                    return forum_post.save(data.get("text"), data.get("out_dir"), data.get("name"))
                if path == "/api/post/reveal":
                    if not forum_post.was_saved(data.get("path") or ""):
                        raise ApiError("That post wasn't saved here.", 404)
                    try:
                        scanner.open_folder(data["path"])
                    except FileNotFoundError as e:
                        raise ApiError(str(e), 404)
                    return {"ok": True}
            except forum_post.PostError as e:
                raise ApiError(str(e))
            raise ApiError("No such post action.", 404)
        if path.startswith("/api/uploads/"):
            # Zip and Export / Create post > ⬆ Upload: the zip into a new folder on one of the upload hosts
            try:
                if path == "/api/uploads/settings":
                    return {"hosts": uploads.save_settings(data.get("keys") or {})}
                if path == "/api/uploads/start":     # only a zip this app made (a Zip and Export job)
                    job = zip_export.get_job(data.get("zip_job") or "")
                    if not job or job["state"] != "done":
                        raise ApiError("Make the zip first.", 404)
                    paths = [p["path"] for p in job.get("parts") or [{"path": job["path"]}]]
                    return uploads.start(data.get("host"), paths, data.get("folder"))
                if path == "/api/uploads/cancel":
                    return uploads.cancel(data.get("job"))
                if path == "/api/uploads/retry":
                    return uploads.retry(data.get("job"))
            except uploads.UploadError as e:
                raise ApiError(str(e))
            raise ApiError("No such upload action.", 404)
        if path == "/api/zip-export/cancel":
            return zip_export.cancel()
        if path == "/api/zip-export/reveal":
            job = zip_export.get_job(data.get("job") or "")
            if not job or job["state"] != "done":
                raise ApiError("That zip isn't ready.", 404)
            try:
                scanner.open_folder(job["path"])
            except FileNotFoundError as e:
                raise ApiError(str(e), 404)
            return {"ok": True}
        if path == "/api/convert/library/scan":
            # Maintenance > Convert audio > Scan imported: CDs whose folders still hold WAVs
            return {"cds": convert.scan_library(db.list_cds()), "ready": convert.options()["ready"]}
        if path == "/api/convert/library/start":
            cds = convert.library_targets(db.list_cds(), data.get("cd_ids"))
            try:
                return convert.start_library(cds, originals=data.get("originals") or "move",
                                             on_converted=listening.renamed_track)
            except convert.ConvertError as e:
                raise ApiError(str(e))
        if path == "/api/convert/fix":
            # a finished job's "Convert anyway": float / u-law / ADPCM WAVs it skipped go into FLAC too
            try:
                return convert.start_fix(data.get("job") or "", on_converted=listening.renamed_track)
            except convert.ConvertError as e:
                raise ApiError(str(e))
        if path == "/api/convert/cancel":
            job = convert.active_job()
            if job:
                job["cancel"] = True
            return {"ok": True}
        if path.startswith("/api/secondhand/"):
            return self.secondhand_post(path[len("/api/secondhand/"):], data)
        if path.startswith("/api/shopping/"):
            return self.shopping_post(path[len("/api/shopping/"):], data)
        if path.startswith("/api/wishlist/"):
            return self.wishlist_post(path[len("/api/wishlist/"):], data)
        if path.startswith("/api/tokuten/"):
            try:
                if path == "/api/tokuten/add":
                    return tokuten.add(data)
                if path == "/api/tokuten/transcribe-cd":
                    return tokuten.transcription_cd(int(data.get("id") or 0))
                if path == "/api/tokuten/scan-folder":
                    return tokuten.scan_folder(data.get("path"))
                if path == "/api/tokuten/add-folders":
                    return tokuten.add_folders(data)
                if path == "/api/tokuten/open-folder":
                    row = next((e for e in tokuten.listing()["entries"] if e["id"] == int(data.get("id") or 0)), None)
                    if not row or not row["folder"]:
                        raise ValueError("This tokuten has no folder.")
                    try:
                        scanner.open_folder(row["folder"])
                    except FileNotFoundError as e:
                        raise ApiError(str(e), 404)
                    return {"ok": True}
                if path == "/api/tokuten/obtained":
                    return tokuten.set_obtained(int(data.get("cd_id") or 0), data.get("store"), data.get("item"),
                                                bool(data.get("obtained")))
                if path == "/api/tokuten/check-folders":
                    return tokuten.check_folders(True)
                if path == "/api/tokuten/update":
                    return tokuten.update(int(data.get("id") or 0), data)
                if path == "/api/tokuten/delete":
                    tokuten.delete(int(data.get("id") or 0))
                    return {"ok": True}
            except (ValueError, TypeError) as e:
                raise ApiError(str(e))
        if path == "/api/preview":
            if data.get("url"):
                return self.preview_url(data["url"].strip())
            src = get_source(data["source"])
            series, records = src.series_releases(data["series_id"])
            return library.make_preview(series, records)
        if path == "/api/catalog/build":
            key = data.get("source") or "all"
            keys = ["hibiki", "stellaplayer", "rejet", "otomex", "otome18x"] if key == "all" else [key]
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
        if path == "/api/import":
            try:
                return library.start_import(data["preview_id"], data.get("keys"),
                                            update_existing=data.get("update_existing", True),
                                            owned=data.get("owned", False))
            except KeyError as e:
                raise ApiError(str(e).strip("'"), 410)
        if path == "/api/tools/install":
            try:
                tools.open_installer(data.get("key"))
            except KeyError:
                raise ApiError("Unknown tool.")
            except (RuntimeError, OSError) as e:
                raise ApiError(str(e))
            return {"ok": True}
        if path == "/api/scan":
            try:
                return scanner.start_scan(data.get("path"), data.get("sources"), data.get("web"))
            except ValueError as e:
                raise ApiError(str(e))
        if path == "/api/scan/pick":
            return {"path": scanner.pick_folder()}
        if path == "/api/scan/cancel":
            job = library.get_job(data.get("job_id") or "")
            if job:
                job["cancel"] = True
            return {"ok": True}
        if path == "/api/metadata/search":
            if not data.get("ids"):
                raise ApiError("Select at least one CD.")
            return metadata.start_search(data["ids"], online=bool(data.get("online", True)))
        if path == "/api/metadata/find":
            try:
                return metadata.search_manual(data.get("job_id"), data.get("cd_id"), data.get("q"),
                                              online=bool(data.get("online", True)))
            except KeyError as e:
                raise ApiError(str(e).strip("'"), 410)
            except ValueError as e:
                raise ApiError(str(e))
        if path == "/api/metadata/cancel":
            job = library.get_job(data.get("job_id") or "")
            if job:
                job["cancel"] = True
            return {"ok": True}
        if path == "/api/metadata/apply":
            backup.before("metadata")
            try:
                return metadata.start_apply(data.get("job_id"), data.get("choices") or [],
                                            merge_same=bool(data.get("merge_same", True)))
            except KeyError as e:
                raise ApiError(str(e).strip("'"), 410)
        if path in ("/api/scan/series", "/api/scan/search", "/api/scan/add"):
            try:
                if path == "/api/scan/series":
                    return scanner.set_series(data["scan_id"], data["group"], data.get("series"))
                if path == "/api/scan/search":
                    return scanner.search_item(data["scan_id"], data["item"], data.get("q") or "")
                return scanner.start_add(data["scan_id"], data.get("picks") or [], bool(data.get("set_format", True)))
            except KeyError as e:
                raise ApiError(str(e).strip("'"), 410)
        m = re.fullmatch(r"/api/cds/(\d+)/misc-(open|folder)", path)
        if m:
            cd = db.get_cd(int(m.group(1)))
            if not cd:
                raise ApiError("No such CD", 404)
            if m.group(2) == "folder":
                folder, state = misc_tokuten.root(cd)
                if state != "ok":
                    raise ApiError("This CD's folder isn't there to open." if state == "missing"
                                   else "This CD has no folder of its own.", 404)
                try:
                    scanner.open_folder(folder)
                except FileNotFoundError as e:
                    raise ApiError(str(e), 404)
                return {"ok": True}
            full = misc_tokuten.resolve(cd, data.get("path") or "")
            if not full:
                raise ApiError("That file isn't there any more.", 404)
            try:
                misc_tokuten.open_file(full)
            except ValueError as e:
                raise ApiError(str(e), 400)
            except OSError as e:
                raise ApiError(f"Couldn't open that file: {e}", 400)
            return {"ok": True}
        m = re.fullmatch(r"/api/cds/(\d+)/open-folder", path)
        if m:
            cd = db.get_cd(int(m.group(1)))
            if not cd or not cd.get("local_path"):
                raise ApiError("This CD has no folder on this PC.")
            try:
                scanner.open_folder(cd["local_path"])
            except FileNotFoundError as e:
                raise ApiError(str(e), 404)
            return {"ok": True}
        m = re.fullmatch(r"/api/cds/(\d+)/open-audio-folder", path)
        if m:
            cd = db.get_cd(int(m.group(1)))
            if not cd or not cd.get("audio_dir"):
                raise ApiError("This CD has no linked audio folder.")
            try:
                scanner.open_folder(cd["audio_dir"])
            except FileNotFoundError as e:
                raise ApiError(str(e), 404)
            return {"ok": True}
        if path == "/api/suggest":
            out = suggest.suggest(int(data.get("cd_id") or 0), data.get("answers") or {},
                                  data.get("include_unowned", True) is not False)
            if out is None:
                raise ApiError("No such CD", 404)
            return {"suggestions": out}
        if path == "/api/duplicates/not":
            return {"decided": dupes.remember_not_duplicates(data.get("ids") or [])}
        if path == "/api/duplicates/forget":
            dupes.forget_decisions()
            return {"decided": 0}
        if path == "/api/duplicates/merge":
            backup.before("merge", [int(i) for i in data.get("ids") or []])
            try:
                kept, folders = dupes.merge_ex(data.get("ids") or [], data.get("keep"), data.get("choices"),
                                               data.get("delete_folders"))
            except ValueError as e:
                raise ApiError(str(e), 409)
            activity.record("merge", f"Merged {len(data.get('ids') or [])} duplicates", kept["title"], cd_id=kept["id"])
            return dict(kept, folder_report=folders)
        if path == "/api/cds/delete":
            gone = db.delete_cds(data.get("ids") or [], ignore=bool(data.get("ignore")))
            for cd in gone:
                activity.record("delete", "Deleted a CD", cd["title"])
            return {"deleted": gone}
        if path == "/api/cds/restore":          # Undo
            back = db.restore_cds(data.get("ids") or [])
            for cd in back:
                activity.record("delete", "Put a deleted CD back", cd["title"], cd_id=cd["id"])
            return {"restored": back}
        if path == "/api/cds":
            cover = data.pop("cover_data", None)
            try:
                rec = library.manual_record(data)
            except ValueError as e:
                raise ApiError(str(e))
            if not rec.get("title"):
                raise ApiError("A title is required.")
            if cover:
                rec["cover_path"] = save_data_url(cover)
            elif rec.get("cover_url"):
                # typed in by you, so never treated as a repeated "no image" placeholder
                rec["cover_path"] = library.download_cover(rec["cover_url"], "manual-" + uuid.uuid4().hex[:8],
                                                           picked=True)
            cd = db.get_cd(db.insert_cd(rec))
            activity.record("add", "Added a CD by hand", cd["title"], cd_id=cd["id"])
            return cd
        if path == "/api/whisper/install":     # Transcription → Model → Download
            try:
                return {"install": transcribe.install(data.get("key") or ""), "status": transcribe.status()}
            except (ValueError, RuntimeError) as e:
                raise ApiError(str(e))
        if path == "/api/whisper/settings":
            try:
                return {"settings": transcribe.save_settings(data)}
            except (ValueError, TypeError) as e:
                raise ApiError(str(e))
        if path == "/api/pick-folder":
            return {"path": pick_folder(data.get("initial"), data.get("title"), bool(data.get("archive")))}
        if path == "/api/collection/directory":
            try:
                return {"settings": collection.set_directories(data.get("directories", data.get("directory")))}
            except ValueError as e:
                raise ApiError(str(e))
        if path == "/api/collection/options":
            try:
                return {"settings": collection.set_options(data.get("archive_mode"),
                                                           data.get("unpack_archives"),
                                                           data.get("delete_archives"))}
            except ValueError as e:
                raise ApiError(str(e))
        if path == "/api/collection/scan":
            try:
                return collection.start_scan()
            except ValueError as e:
                raise ApiError(str(e))
        if path == "/api/collection/cancel":
            job = collection.active_job()
            if job:
                job["cancel"] = True
            return {"ok": True}
        if path == "/api/collection/metadata":
            return bulkmeta.start(retry=bool(data.get("retry")), limit=data.get("limit") or bulkmeta.DEFAULT_LIMIT)
        if path == "/api/collection/metadata/cancel":
            job = bulkmeta.active_job()
            if job:
                job["cancel"] = True
            return {"ok": True}
        m = re.fullmatch(r"/api/media/(\d+)/convert", path)
        if m:
            # formats the browser can't play (APE, WMA, WavPack…): FFmpeg makes a copy once, kept in data\cache
            full = media_file(self.cd(m.group(1)), data.get("path"))
            if not full:
                raise ApiError("That track isn't in this CD's folder any more — open the CD again.")
            try:
                tools.converted(full, CONVERTED_DIR)
            except subprocess.TimeoutExpired:
                raise ApiError(f"FFmpeg took too long converting {os.path.basename(full)}.")
            except (RuntimeError, OSError) as e:
                raise ApiError(str(e))
            return {"ok": True}
        m = re.fullmatch(r"/api/cds/(\d+)/audio", path)
        if m:
            cd = self.cd(m.group(1))
            folder = (data.get("audio_dir") or "").strip().strip('"') or None
            if folder and archives.is_archive(folder):
                try:
                    archives.folder(folder, unpack=True)      # keep mode: just its lightweight view
                except archives.ArchiveError as e:
                    raise ApiError(str(e))
            elif folder and not os.path.isdir(folder):
                raise ApiError(f"Folder or archive not found: {folder}")
            db.update_cd(cd["id"], {"audio_dir": os.path.abspath(folder) if folder else None})
            return db.get_cd(cd["id"])
        m = re.fullmatch(r"/api/cds/(\d+)/transcribe", path)
        if m:
            cd = self.cd(m.group(1))
            if not cd.get("audio_dir"):
                raise ApiError("Choose this CD's audio folder first.")
            try:
                return jobs.view(transcribe.start(cd, data.get("paths"), data.get("settings"), data.get("prompt"),
                                                  force=bool(data.get("force"))))
            except FileNotFoundError as e:
                raise ApiError(str(e), 404)
            except ValueError as e:
                raise ApiError(str(e))
            except RuntimeError as e:
                raise ApiError(str(e), 409)
        m = re.fullmatch(r"/api/cds/(\d+)/variants/(promote|delete)", path)
        if m:       # "Use" / "Delete" in the track's Subtitles list
            cd = self.cd(m.group(1))
            if not cd.get("audio_dir"):
                raise ApiError("Choose this CD's audio folder first.")
            if transcribe.active_job(cd["id"]) or subtrans.active_job(cd["id"]):
                raise ApiError("Wait for this CD's transcription or translation to finish first.", 409)
            track, name = data.get("path") or "", data.get("file") or ""
            try:
                if m.group(2) == "promote":
                    keeper = transcribe.promote_variant(cd["audio_dir"], track, name)
                    return {"keeper": keeper, "variants": transcribe.variants(cd["audio_dir"], track)}
                gone = transcribe.delete_variant(cd["audio_dir"], track, name)
                return {"deleted": gone, "variants": transcribe.variants(cd["audio_dir"], track)}
            except FileNotFoundError as e:
                raise ApiError(str(e), 404)
            except (OSError, ValueError) as e:
                raise ApiError(str(e))
        m = re.fullmatch(r"/api/cds/(\d+)/transcript/save", path)
        if m:       # Compare SRTs: hand edits to a track's Japanese or English .srt
            cd = self.cd(m.group(1))
            full = cd.get("audio_dir") and transcribe.resolve(cd["audio_dir"], data.get("path") or "")
            if not full:
                raise ApiError("Subtitle file not found", 404)
            try:
                return {"path": data.get("path"), "segments": transcribe.save_subtitles(full, data.get("segments"))}
            except OSError as e:
                raise ApiError(f"Couldn't save: {e}")
            except ValueError as e:
                raise ApiError(str(e))
        m = re.fullmatch(r"/api/cds/(\d+)/transcript/delete", path)
        if m:
            cd = self.cd(m.group(1))
            if not cd.get("audio_dir"):
                raise ApiError("Choose this CD's audio folder first.")
            if transcribe.active_job(cd["id"]) or subtrans.active_job(cd["id"]):
                raise ApiError("Wait for this CD's transcription or translation to finish first.", 409)
            try:
                return {"deleted": transcribe.delete_transcript(cd["audio_dir"], data.get("path") or "")}
            except FileNotFoundError as e:
                raise ApiError(str(e), 404)
            except (ValueError, OSError) as e:
                raise ApiError(str(e))
        m = re.fullmatch(r"/api/cds/(\d+)/whisper-prompt", path)
        if m:      # "Search metadata": draft the names / pronouns prompt (not saved until the user keeps it)
            return transcribe.draft_prompt(self.cd(m.group(1)))
        m = re.fullmatch(r"/api/cds/(\d+)/vndb-view", path)
        if m:      # what's saved from VNDB for this CD (no network)
            return vocab.vndb_view(self.cd(m.group(1)), data.get("vndb_id"))
        m = re.fullmatch(r"/api/cds/(\d+)/vndb-primer", path)
        if m:      # the VNDB story + characters as plain text to copy
            try:
                return {"text": vocab.primer(self.cd(m.group(1)), data.get("vndb_id"))}
            except ValueError as e:
                raise ApiError(str(e))
            except vndb.VndbError as e:
                raise ApiError(str(e), 502)
        m = re.fullmatch(r"/api/cds/(\d+)/vndb-pull", path)
        if m:      # "Pull from VNDB": the game's story + characters into the CD's glossary / voice notes
            try:
                cd = self.cd(m.group(1))
                done = vocab.pull_vndb(cd, data.get("vndb_id"))
                return dict(done, **vocab.vndb_view(cd, data.get("vndb_id")))
            except ValueError as e:
                raise ApiError(str(e))
            except vndb.VndbError as e:
                raise ApiError(str(e), 502)
        m = re.fullmatch(r"/api/transcribe/(\w+)/cancel", path)
        if m:
            job = transcribe.get_job(m.group(1))
            if job:
                job["cancel"] = True
            return {"ok": True}
        m = re.fullmatch(r"/api/cds/(\d+)/subtranslate", path)
        if m:
            cd = self.cd(m.group(1))
            if not cd.get("audio_dir"):
                raise ApiError("Choose this CD's audio folder first.")
            opts = {k: data.get(k) for k in ("api_key", "base_url", "model") if data.get(k)}
            mine_opts = {"base_url": data.get("mine_base_url") or opts.get("base_url"), "model": data.get("mine_model")}                 if data.get("mine_model") else None          # a separate LLM for the mining step
            try:
                job = subtrans.start(cd, data.get("engine") or "llm", opts, data.get("paths"), bool(data.get("force")),
                                     data.get("learn") is not False, bool(data.get("mine")),
                                     bool(data.get("transcribe")), mine_opts)
            except FileNotFoundError as e:
                raise ApiError(str(e), 404)
            except (ValueError, translate.TranslateError) as e:
                raise ApiError(str(e))
            except RuntimeError as e:
                raise ApiError(str(e), 409)
            mobile_tasks.remember_translate(data.get("engine") or "llm", opts)     # the phone's next Translate uses this
            return job
        m = re.fullmatch(r"/api/cds/(\d+)/proofread", path)
        if m:
            cd = self.cd(m.group(1))
            if not cd.get("audio_dir"):
                raise ApiError("Choose this CD's audio folder first.")
            opts = {k: data.get(k) for k in ("base_url", "model") if data.get(k)}
            try:
                return proofread.start(cd, opts, data.get("paths"))
            except FileNotFoundError as e:
                raise ApiError(str(e), 404)
            except (ValueError, translate.TranslateError) as e:
                raise ApiError(str(e))
            except RuntimeError as e:
                raise ApiError(str(e), 409)
        if path == "/api/glossary":
            return {"glossary": vocab.set_global(data.get("glossary"))}
        m = re.fullmatch(r"/api/cds/(\d+)/tags/suggest", path)
        if m:
            try:
                return tag_suggest.start(self.cd(m.group(1)), {k: data.get(k) for k in ("base_url", "model") if data.get(k)})
            except ValueError as e:
                raise ApiError(str(e))
        m = re.fullmatch(r"/api/cds/(\d+)/tags/suggested", path)
        if m:       # accept some suggestions, turn others down
            cd = self.cd(m.group(1))
            if data.get("accept"):
                db.add_suggested_tags(cd["id"], data["accept"])
            if data.get("reject"):
                db.reject_tags(cd["id"], data["reject"])
            return db.get_cd(cd["id"])
        m = re.fullmatch(r"/api/cds/(\d+)/tags/unsuggest", path)
        if m:
            cd = self.cd(m.group(1))
            db.remove_suggested_tag(cd["id"], int(data.get("tag_id") or 0))
            return db.get_cd(cd["id"])
        m = re.fullmatch(r"/api/cds/(\d+)/summarize", path)
        if m:
            cd = self.cd(m.group(1))
            if not cd.get("audio_dir"):
                raise ApiError("Choose this CD's audio folder first.")
            try:
                return summarize.start(cd, {k: data.get(k) for k in ("base_url", "model") if data.get(k)},
                                       data.get("paths"), bool(data.get("force")))
            except FileNotFoundError as e:
                raise ApiError(str(e), 404)
            except (ValueError, translate.TranslateError) as e:
                raise ApiError(str(e))
            except RuntimeError as e:
                raise ApiError(str(e), 409)
        m = re.fullmatch(r"/api/summarize/(\w+)/cancel", path)
        if m:
            job = summarize.get_job(m.group(1))
            if job:
                job["cancel"] = True
            return {"ok": True}
        m = re.fullmatch(r"/api/cds/(\d+)/vocab/mine", path)
        if m:
            cd = self.cd(m.group(1))
            opts = {k: data.get(k) for k in ("base_url", "model") if data.get(k)}
            try:
                return vocab.start(cd, opts)
            except (ValueError, translate.TranslateError) as e:
                raise ApiError(str(e))
            except RuntimeError as e:
                raise ApiError(str(e), 409)
        m = re.fullmatch(r"/api/vocab/(\w+)/cancel", path)
        if m:
            job = vocab.get_job(m.group(1))
            if job:
                job["cancel"] = True
            return {"ok": True}
        m = re.fullmatch(r"/api/subtranslate/(\w+)/cancel", path)
        if m:
            job = subtrans.get_job(m.group(1))
            if job:
                job["cancel"] = True
            return {"ok": True}
        m = re.fullmatch(r"/api/proofread/(\w+)/cancel", path)
        if m:
            job = proofread.get_job(m.group(1))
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
            engine = data.get("engine") or "auto"
            opts = {k: data.get(k) for k in ("api_key", "base_url", "model") if data.get(k)}
            try:
                tr = translate.translate(texts, engine, **opts)
            except translate.TranslateError as e:
                raise ApiError(str(e), 502)
            n = len(cd["tracks"])
            db.update_cd(cd["id"], {"translations": {"title": tr[0], "tracks": tr[1:1 + n],
                                                     "synopsis": tr[1 + n],
                                                     "engine": translate.engine_name(engine, opts)}})
            mobile_tasks.remember_translate(engine, opts)     # the phone's next Translate uses this
            return db.get_cd(cd["id"])
        m = re.fullmatch(r"/api/cds/(\d+)/check", path)
        if m:
            cd = db.get_cd(int(m.group(1)))
            if not cd or not cd.get("source_url"):
                raise ApiError("This CD wasn't imported from an online source.")
            return self.preview_url(cd["source_url"])
        m = re.fullmatch(r"/api/cds/(\d+)/rescan", path)
        if m:       # "Rescan folder for files": add files (and page tracks) the tracklist is missing
            cd = self.cd(m.group(1))
            try:
                return rescan.rescan(cd)
            except FileNotFoundError as e:
                raise ApiError(str(e), 404)
            except (OSError, ValueError) as e:
                raise ApiError(str(e))
        m = re.fullmatch(r"/api/cds/(\d+)/cover", path)
        if m:
            if data.get("cover_url"):     # picked from "Find cover online"
                name = library.download_cover(data["cover_url"], f"picked-{m.group(1)}-{uuid.uuid4().hex[:8]}",
                                              [u for u in [data.get("cover_alt")] if u], picked=True)
                if not name:
                    raise ApiError("That image couldn't be downloaded — try another one.", 502)
            else:
                name = save_data_url(data.get("cover_data"))
            db.update_cd(int(m.group(1)), {"cover_path": name})
            db.mark_edited(int(m.group(1)), ["cover"])
            return db.get_cd(int(m.group(1)))
        return None

    def api_patch(self, path, q):
        m = re.fullmatch(r"/api/cds/(\d+)", path)
        if not m:
            return None
        cd_id = int(m.group(1))
        if not db.get_cd(cd_id):
            raise ApiError("No such CD", 404)
        data = self.body()
        try:
            upd = library.typed(data)
        except ValueError as e:
            raise ApiError(str(e))
        before = db.get_cd(cd_id)
        db.update_cd(cd_id, upd)
        after = db.get_cd(cd_id)
        cast = lambda cd: sorted((v["name"], v["character"] or "", v["credited_as"] or "") for v in cd["voice_actors"])
        same = lambda f: cast(before) == cast(after) if f == "voice_actors" else \
            library._cmp_value(f, before.get(f)) == library._cmp_value(f, after.get(f))
        db.mark_edited(cd_id, [f for f in {*upd, "audience", "cd_type"} if f in db.SOURCE_FIELDS + ("voice_actors",) and not same(f)])
        return db.get_cd(cd_id)

    # bulk actions that rewrite many CDs: a safety backup (core/backup.py) right before they apply
    BACKUP_BEFORE = {"/api/maintenance/fix-titles": "tidy-titles", "/api/maintenance/rukoji-titles": "rukoji-titles",
                     "/api/maintenance/fix-mojibake": "mojibake", "/api/maintenance/split-works": "split-works",
                     "/api/maintenance/fix-series": "fix-series", "/api/maintenance/fix-track-names": "fix-track-names",
                     "/api/seiyuu/backfill-romanizations": "cv-romanizations"}

    def names_post(self, what, data):
        kind, scope, dry = data.get("kind"), data.get("scope") or "", bool(data.get("dry_run"))
        try:
            if what == "join":
                if not dry:
                    backup.before("join-names")
                out = names.join(kind, data.get("canonical"), data.get("aliases") or [], scope, dry)
                if not dry:
                    activity.record("merge", f"Joined spellings of {out['canonical']}", f"{', '.join(data['aliases'])} · {out['cds']} CDs")
                return out
            if what == "apart":
                out = names.apart(data.get("id"))
                activity.record("merge", f"Took {', '.join(out['aliases'])} and {out['canonical']} apart", f"{out['cds']} CDs")
                return out
            if what == "keep-apart":
                return names.keep_apart(kind, data.get("names"), scope, bool(data.get("undo")))
        except ValueError as e:
            raise ApiError(str(e))
        return None

    def maintenance_post(self, path, data):
        dry = data.get("dry_run", True)
        if path in self.BACKUP_BEFORE and (not dry or path in ("/api/maintenance/fix-mojibake", "/api/maintenance/fix-series")):
            backup.before(self.BACKUP_BEFORE[path])
        if path == "/api/maintenance/import" and data.get("replace"):
            backup.before("restore-json")
        try:
            if path == "/api/maintenance/cleanup-covers":
                return maintenance.cleanup_covers(dry)
            if path == "/api/maintenance/rebuild-indexes":
                return maintenance.rebuild_indexes()
            if path == "/api/maintenance/fix-titles":
                return maintenance.fix_titles(dry)
            if path == "/api/maintenance/rukoji-titles":
                return maintenance.rukoji_titles(dry)
            if path == "/api/maintenance/fix-mojibake":
                return maintenance.scan_mojibake(apply=True)
            if path == "/api/maintenance/orphan-transcripts":
                return maintenance.orphan_transcripts(dry)
            if path == "/api/maintenance/orphan-archives":
                return maintenance.orphan_archives(dry)
            if path == "/api/maintenance/invalid-paths":
                return maintenance.invalid_paths(dry)
            if path == "/api/maintenance/split-works":
                return maintenance.split_works(dry)
            if path == "/api/maintenance/fix-track-names":
                return fixnames.fix_track_names(dry, data.get("cd_id"))
            if path == "/api/maintenance/fix-series":
                return series_fill.fix_series_apply(data.get("fill") or [], data.get("merge") or [], data.get("order") or [])
            if path == "/api/maintenance/rukoji-updates":
                return rukoji_updates.check(get_source("rukoji"), data.get("since"))
            if path == "/api/maintenance/import":
                return maintenance.import_library(data.get("backup"), bool(data.get("replace")))
            if path == "/api/seiyuu/backfill-romanizations":
                return maintenance.backfill_romanizations(dry)
            if path == "/api/seiyuu/lookup-romaji":     # EN names for Japanese-only voice actors (va_names.english)
                from core import va_names
                vas = [r[0] for r in db.db().execute("SELECT name FROM voice_actors")]
                return va_names.lookup_vndb(va_names.missing_english(vas, unasked=True), log=library.console)
            if path == "/api/seiyuu/pin":
                return maintenance.pin(data.get("canonical_jp"), data.get("canonical_en"))
        except ValueError as e:
            raise ApiError(str(e))
        return None

    def api_delete(self, path, q):
        from urllib.parse import unquote
        m = re.fullmatch(r"/api/seiyuu/aliases/(.+)", path)
        if m:
            if not maintenance.delete_alias(unquote(m.group(1))):
                raise ApiError("No such alias", 404)
            return {"ok": True}
        m = re.fullmatch(r"/api/ignored/(.+)", path)
        if m:
            if not db.unignore(unquote(m.group(1))):
                raise ApiError("Not on the ignore list", 404)
            return {"ok": True}
        return None


def save_data_url(data_url):
    m = re.match(r"data:(image/[\w.+-]+);base64,(.+)", data_url or "", re.S)
    if not m:
        raise ApiError("Cover must be an image.")
    ext = mimetypes.guess_extension(m.group(1)) or ".jpg"
    name = f"upload-{uuid.uuid4().hex[:10]}{ext}"
    with open(os.path.join(db.COVERS_DIR, name), "wb") as f:
        f.write(base64.b64decode(m.group(2)))
    return name


def pick_folder(initial=None, title=None, archive=False):
    """Open a folder (or, with archive=True, an archive file) chooser on this PC (the app runs locally)."""
    try:
        import tkinter
        from tkinter import filedialog
    except ImportError:
        raise ApiError("No folder chooser available — paste the folder path instead.")
    root = tkinter.Tk()
    root.withdraw()
    root.attributes("-topmost", True)
    try:
        if archive:
            exts = " ".join("*" + e for e in sorted(archives.ARCHIVE_EXTS))
            start = initial if initial and os.path.isdir(initial) else os.path.dirname(initial or "")
            path = filedialog.askopenfilename(initialdir=start or None, title=title or "Choose the CD's archive",
                                              filetypes=[("Archives", exts), ("All files", "*.*")])
        else:
            path = filedialog.askdirectory(initialdir=initial or None, title=title or "Choose the CD's audio folder")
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


def mobile_on(remember=True):
    """Open the phone app's calls to the home network: Maintenance > Pair mobile, or --mobile.

    The main listener stays on 127.0.0.1; a second one on all addresses (same port when Windows
    allows it) answers only /mobile/ calls. Remembered, so later starts turn it on again."""
    from core import mobile_sync
    with _mobile_lock:
        if not MOBILE["on"]:
            port = SERVER["port"]
            if SERVER["host"] != "0.0.0.0":
                try:
                    lan = ThreadingHTTPServer(("0.0.0.0", port), Handler)
                except OSError:
                    lan = ThreadingHTTPServer(("0.0.0.0", free_port(port + 1, "0.0.0.0")), Handler)
                lan.mobile_only = True
                threading.Thread(target=lan.serve_forever, daemon=True, name="mobile-lan").start()
                SERVER["lan"], port = lan, lan.server_port
            MOBILE.update(on=True, port=port)
            _start_tls()
            mobile_sync.start_discovery(lambda: MOBILE["port"] if MOBILE["on"] else None)
            addrs = ", ".join(f"{a}:{port}" for a in mobile_sync.lan_addresses()) or f"this PC, port {port}"
            print(f"  Phone app: on for your home network ({addrs}).\n"
                  f"  Pairing code {mobile_sync.pairing_code()['code']}; phones and reviews at "
                  f"http://127.0.0.1:{SERVER['port']}/mobile\n")
        if remember:
            mobile_sync.remember_network(True)


TLS_PORT = 8780         # the iPhone version's https address; kept the same so its saved data stays put


def _start_tls():
    """The https twin of the phone listener, for the iPhone version (core/mobile_tls.py). Skipped, with a
    note, when the 'cryptography' package is missing; Android phones don't need it."""
    from core import mobile_sync, mobile_tls
    if not mobile_tls.available():
        # nobody should have to type pip: get the missing piece in the background, then open the address
        def get_then_start():
            print("  iPhone version: getting one more piece it needs (a minute or so)...")
            if mobile_tls.install() and MOBILE["on"] and not SERVER["tls"]:
                _start_tls()
            elif not mobile_tls.available():
                print(f"  iPhone version: off. Couldn't install the 'cryptography' package: {mobile_tls.INSTALL['error']}")
        threading.Thread(target=get_then_start, daemon=True, name="mobile-tls-install").start()
        return
    try:
        ctx = mobile_tls.context(mobile_sync.lan_addresses())
        try:
            tls = TLSServer(("0.0.0.0", TLS_PORT), Handler, ctx)
        except OSError:
            tls = TLSServer(("0.0.0.0", free_port(TLS_PORT + 1, "0.0.0.0")), Handler, ctx)
    except Exception as e:      # never let the iPhone side stop Pair mobile
        print(f"  iPhone version: off ({e}).")
        return
    tls.mobile_only = True
    threading.Thread(target=tls.serve_forever, daemon=True, name="mobile-tls").start()
    SERVER["tls"], MOBILE["tls_port"] = tls, tls.server_port

    def watch():                # a new address on the home network: a new certificate for it
        while SERVER["tls"] is tls:
            time.sleep(600)
            try:
                mobile_tls.reload(ctx, mobile_sync.lan_addresses())
            except Exception:
                pass
    threading.Thread(target=watch, daemon=True, name="mobile-tls-watch").start()
    print(f"  iPhone version: https://{mobile_tls.local_name() or 'this-pc'}:{tls.server_port}/mobile/web/ "
          f"(set-up steps: http://<this PC>:{MOBILE['port']}/mobile/iphone)\n")


def mobile_off():
    """Close the phone app's calls again (the Phone page's Turn off), and stop turning them on at start."""
    from core import mobile_sync
    with _mobile_lock:
        was_on, MOBILE["on"] = MOBILE["on"], False
        lan, SERVER["lan"] = SERVER["lan"], None
        tls, SERVER["tls"], MOBILE["tls_port"] = SERVER["tls"], None, None
        mobile_sync.remember_network(False)
    for srv in (lan, tls):
        if srv:
            threading.Thread(target=lambda s=srv: (s.shutdown(), s.server_close()), daemon=True).start()
    if was_on:
        print("  Phone app: off.\n")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--port", type=int, default=8779)   # not 8765: that is AnkiConnect's port
    ap.add_argument("--host", default=None)
    ap.add_argument("--no-browser", action="store_true")
    ap.add_argument("--ready-file", default=None,
                    help="write the listening URL, port and PID here once the app is ready (the desktop shell reads it)")
    ap.add_argument("--mobile", action="store_true",
                    help="turn the phone app on at start (same as Maintenance > Pair mobile)")
    args = ap.parse_args()
    host = args.host or "127.0.0.1"
    db.db()
    archives.cleanup()          # remove last run's single-track temp files and rebuildable views
    port = free_port(args.port, host)
    url = f"http://{'127.0.0.1' if host == '0.0.0.0' else host}:{port}/"
    httpd = ThreadingHTTPServer((host, port), Handler)
    httpd.main_listener = True          # /api/app/restart only restarts the app from this one
    SERVER.update(host=host, port=port)
    activity.start()
    threading.Thread(target=transcribe.resume_interrupted, daemon=True).start()   # jobs the last run didn't finish
    threading.Thread(target=listening.recheck, daemon=True).start()
    db.purge_deleted()
    backup.start()          # the day's backup, a few seconds after start-up, to another drive
    print(f"\n  Otome CD Collection running at {url}\n  Library: {db.DB_PATH}\n  Ctrl+C to stop.\n")
    from core import mobile_sync
    if args.mobile or mobile_sync.network_remembered():
        mobile_on(remember=args.mobile)
    if args.ready_file:
        ready = {"url": url, "port": port, "pid": os.getpid(), "library": db.LIBRARY_DIR}
        tmp = args.ready_file + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(ready, f)
        os.replace(tmp, args.ready_file)
    if not args.no_browser and not os.environ.get(restart.RELAUNCH_ENV):
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\n  Stopped.")
    httpd.server_close()
    if restart.requested():             # Maintenance / the ⋯ menu: swap this process for a fresh one
        print("\n  Restarting…")
        restart.leave_way()             # exits (run.bat starts it again) or replaces the process


if __name__ == "__main__":
    main()
