"""Upload a made zip to a file host from Zip and Export / Create post: Gofile, Send.now, Buzzheavier, 1fichier,
Pixeldrain, Vikingfile.

Each upload makes a folder named after the item on the host and puts the file in it. The keys (Gofile account
token, Send.now API key, Buzzheavier account ID, 1fichier API key, Pixeldrain API key, Vikingfile account hash — the
code vikingfile signs you in with, it has no e-mail/password) are set in Maintenance → Tools & catalogs and kept in
data/uploads.json; they are never logged, never sent to the page (only their last 4 characters) and never sent
to the phone. Big files are streamed from disk, never read into memory:
    Gofile        multipart POST to upload.gofile.io, into a new public folder under the account's root
    Send.now      chunked upload (PUT parts, then import_file) into a new folder of the account
    Buzzheavier   raw PUT to w.buzzheavier.com/{folder}/{name}, into a new folder under the account's root
    1fichier      multipart POST to the upload node it names, into a new folder of the account (3 API calls a
                  second at most; repeated failed calls get the IP banned for a while, so nothing is retried)
    Pixeldrain    raw PUT to pixeldrain.com/api/file/{name}, then a new list named after the item holding it
                  (pixeldrain's filesystem folders need a paid plan; a list is the public page a free account gets)
    Vikingfile    multipart POST to the upload server it names, with the item's name as the upload's folder path
                  (vikingfile makes the folder from the path, and has no folder link to hand back)
"""
import json
import os
import re
import threading
import time
import uuid

import requests

from core import db

SETTINGS_PATH = os.path.join(db.DATA_DIR, "uploads.json")
HOSTS = {
    "gofile": {"name": "Gofile", "key": "gofile_token", "label": "Account token",
               "where": "https://gofile.io/myprofile"},
    "sendnow": {"name": "Send.now", "key": "sendnow_key", "label": "API key",
                "where": "https://send.now/?op=my_account#settings"},
    "buzzheavier": {"name": "Buzzheavier", "key": "buzzheavier_account", "label": "Account ID",
                    "where": "https://buzzheavier.com/settings"},
    "1fichier": {"name": "1fichier", "key": "1fichier_key", "label": "API key",
                 "where": "https://1fichier.com/console/params.pl"},
    "pixeldrain": {"name": "Pixeldrain", "key": "pixeldrain_key", "label": "API key",
                   "where": "https://pixeldrain.com/user/api_keys"},
    "vikingfile": {"name": "Vikingfile", "key": "vikingfile_hash", "label": "Account hash",
                   "where": "https://vikingfile.com/login"},
}
UA = "OtomeCDCollection/1.0"
CHUNK = 50 * 1024 * 1024          # Send.now parts (its site uses up to 95 MB)
BLOCK = 1024 * 1024               # read size while streaming
TIMEOUT = (20, 600)               # connect, read (a big part can take a while to be answered)
_lock = threading.Lock()
_jobs = {}


class UploadError(Exception):
    pass


class Cancelled(Exception):
    pass


# ---------------------------------------------------------------- settings

def get_settings():
    s = {h["key"]: "" for h in HOSTS.values()}
    try:
        with open(SETTINGS_PATH, encoding="utf-8") as f:
            s.update({k: str(v) for k, v in json.load(f).items() if k in s})
    except (OSError, ValueError):
        pass
    return s


def _write(s):
    os.makedirs(db.DATA_DIR, exist_ok=True)
    tmp = SETTINGS_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(s, f, indent=2)
    os.replace(tmp, SETTINGS_PATH)


def public(s=None):
    """For the page: which hosts have a key, and its last 4 characters."""
    s = s or get_settings()
    out = []
    for hid, h in HOSTS.items():
        k = s.get(h["key"], "")
        out.append({"id": hid, "name": h["name"], "label": h["label"], "where": h["where"],
                    "has_key": bool(k), "key_hint": ("…" + k[-4:]) if k else ""})
    return out


def save_settings(data):
    """{host_id: key}; an empty value removes that key, a missing host is left as it is."""
    s = get_settings()
    for hid, v in (data or {}).items():
        if hid not in HOSTS:
            continue
        v = str(v or "").strip()
        if v and not re.fullmatch(r"[\w\-.=+/]{8,200}", v):
            raise UploadError(f"That doesn't look like a {HOSTS[hid]['name']} {HOSTS[hid]['label'].lower()}.")
        s[HOSTS[hid]["key"]] = v
    _write(s)
    return public(s)


def _key(host):
    if host not in HOSTS:
        raise UploadError("Unknown file host.")
    k = get_settings()[HOSTS[host]["key"]]
    if not k:
        raise UploadError(f"Add your {HOSTS[host]['name']} {HOSTS[host]['label'].lower()} under "
                          "Maintenance → Tools & catalogs first.")
    return k


def _session():
    s = requests.Session()
    s.headers["User-Agent"] = UA
    return s


def _json(r, host):
    try:
        return r.json()
    except ValueError:
        raise UploadError(f"{HOSTS[host]['name']} answered with something that isn't JSON (HTTP {r.status_code}).")


def _why(e):
    """What actually went wrong, in words. requests calls every socket-level failure a
    "ConnectionError"; the reason sits in the innermost error it wraps."""
    inner, seen = e, {id(e)}
    while True:
        nxt = getattr(inner, "__cause__", None) or getattr(inner, "__context__", None)
        if nxt is None or id(nxt) in seen:
            break
        seen.add(id(nxt))
        inner = nxt
    text = (str(inner) or str(e) or type(e).__name__).splitlines()[0].strip()
    if ">: " in text:              # urllib3 hides the reason behind its connection object's repr
        text = text.rsplit(">: ", 1)[1]
    for needle, words, hint in (
            ("getaddrinfo failed", "the name didn't resolve — DNS isn't answering",
             "a VPN that is connecting or dropping does this"),
            ("name or service not known", "the name didn't resolve — DNS isn't answering",
             "a VPN that is connecting or dropping does this"),
            ("connection refused", "the server refused the connection", ""),
            ("actively refused", "the server refused the connection", ""),
            ("forcibly closed", "the connection was cut", "a VPN that just dropped does this"),
            ("remote end closed connection", "the server closed the connection without answering",
             "it often works when tried again"),
            ("reset by peer", "the connection was reset", ""),
            ("timed out", "the connection timed out", "a VPN that is connecting does this"),
            ("no route to host", "there is no route to that server", ""),
            ("network is unreachable", "the network was unreachable", "")):
        if needle in text.lower():
            return words + (f" ({hint})" if hint else "")
    return text[:120]


def _retry(fn, tries=3, pause=2):
    """Run a request again when the connection itself fails (the host dropped it); the last error is
    raised when every try failed. Only for small API calls and the final import, never for a part the
    host may already have taken in full."""
    for i in range(tries):
        try:
            return fn()
        except (requests.ConnectionError, requests.Timeout):
            if i + 1 >= tries:
                raise
            time.sleep(pause * (i + 1))


# ---------------------------------------------------------------- streaming bodies with progress

class _Reader:
    """A file-like body for requests: reads the file (or a slice of it) block by block, counting bytes and
    stopping as soon as the job is cancelled. __len__ gives requests the Content-Length."""

    def __init__(self, job, path, start=0, length=None, head=b"", tail=b""):
        self.job, self.f = job, open(path, "rb")
        self.f.seek(start)
        self.left = (os.path.getsize(path) - start) if length is None else length
        self.head, self.tail = head, tail
        self.total = len(head) + self.left + len(tail)

    def __len__(self):
        return self.total

    def read(self, n=-1):
        if self.job.get("cancel"):
            raise Cancelled()
        n = BLOCK       # http.client asks for 8 KB at a time; bigger blocks upload far faster
        if self.head:
            out, self.head = self.head[:n], self.head[n:]
            return out
        if self.left > 0:
            out = self.f.read(min(n, self.left))
            self.left -= len(out)
            if not out:
                self.left = 0
            self.job["sent"] += len(out)
            self.job["pct"] = int(self.job["sent"] * 100 / max(1, self.job["size"]))
            return out
        out, self.tail = self.tail[:n], self.tail[n:]
        if not out:
            self.f.close()
        return out

    def close(self):
        self.f.close()


def _multipart(job, path, field, filename, fields=None):
    """A streamed multipart/form-data body: (reader, content-type)."""
    b = uuid.uuid4().hex
    head = b"".join(f'--{b}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode()
                    for k, v in (fields or {}).items())
    safe = filename.replace('"', "'").replace("\r", " ").replace("\n", " ")
    head += (f'--{b}\r\nContent-Disposition: form-data; name="{field}"; filename="{safe}"\r\n'
             f"Content-Type: application/octet-stream\r\n\r\n").encode()
    return _Reader(job, path, head=head, tail=f"\r\n--{b}--\r\n".encode()), f"multipart/form-data; boundary={b}"


# ---------------------------------------------------------------- the hosts
# Each host uploads every part into one folder (a split zip), and returns (folder_url, [file urls]).

def _each(job, paths):
    """The files in order, with the current one on the job for the progress line."""
    for i, path in enumerate(paths, 1):
        job["current"], job["file_no"] = os.path.basename(path), i
        yield path


def _gofile(job, paths, folder_name):
    key, s = _key("gofile"), _session()
    s.headers["Authorization"] = f"Bearer {key}"
    job["phase"] = "folder"
    r = _json(s.get("https://api.gofile.io/accounts/getid", timeout=TIMEOUT), "gofile")
    if r.get("status") != "ok":
        raise UploadError(f"Gofile didn't accept the token ({r.get('status')}).")
    acc = _json(s.get(f"https://api.gofile.io/accounts/{r['data']['id']}", timeout=TIMEOUT), "gofile")
    if acc.get("status") != "ok":
        raise UploadError(f"Gofile: couldn't read the account ({acc.get('status')}).")
    fo = _json(s.post("https://api.gofile.io/contents/createFolder", timeout=TIMEOUT,
                      json={"parentFolderId": acc["data"]["rootFolder"], "folderName": folder_name, "public": True}),
               "gofile")
    if fo.get("status") != "ok":
        raise UploadError(f"Gofile: couldn't make the folder ({fo.get('status')}).")
    job["folder_url"] = f"https://gofile.io/d/{fo['data']['code']}"
    job["phase"] = "uploading"
    urls = []
    for path in _each(job, paths):
        body, ctype = _multipart(job, path, "file", os.path.basename(path), {"folderId": fo["data"]["id"]})
        try:
            r = _json(s.post("https://upload.gofile.io/uploadfile", data=body, headers={"Content-Type": ctype},
                             timeout=TIMEOUT), "gofile")
        finally:
            body.close()
        if r.get("status") != "ok":
            raise UploadError(f"Gofile refused the upload ({r.get('status')}).")
        urls.append(r["data"].get("downloadPage") or job["folder_url"])
    return job["folder_url"], urls


def _sendnow_api(s, call, key, **params):
    r = _retry(lambda: s.get(f"https://send.now/api/{call}", params={"key": key, **params}, timeout=TIMEOUT))
    r = _json(r, "sendnow")
    if str(r.get("status")) != "200":
        raise UploadError(f"Send.now: {r.get('msg') or 'error'} ({call}).")
    return r


def _sendnow(job, paths, folder_name):
    key, s = _key("sendnow"), _session()
    job["phase"] = "folder"
    fld = _sendnow_api(s, "folder/create", key, name=folder_name, parent_id=0)["result"]["fld_id"]
    try:
        code = _sendnow_api(s, "folder/id", key, fld_id=fld).get("fld_id")
        job["folder_url"] = f"https://send.now/s/{code}" if code else ""
    except UploadError:
        job["folder_url"] = ""
    urls = []
    for path in _each(job, paths):
        up = _sendnow_api(s, "upload/chunk", key)
        sid = str(uuid.uuid4().int)[:16]
        headers = {"X-Upload-SID": sid}
        if up.get("upload_token"):
            headers["X-Upload-Token"] = up["upload_token"]
        job["phase"] = "uploading"
        size, pos = os.path.getsize(path), 0
        while pos < size or (size == 0 and pos == 0):
            n = min(CHUNK, size - pos)
            for attempt in range(3):       # a failed part is sent again; it replaces the earlier try
                sent = job["sent"]
                body = _Reader(job, path, start=pos, length=n)
                try:
                    r = s.put(up["chunk_url"], data=body, timeout=TIMEOUT,
                              headers={**headers, "Content-Range": f"bytes {pos}-{pos + n - 1}/*"})
                    if r.ok and "OK" in r.text:
                        break
                    err = f"HTTP {r.status_code}"
                except requests.RequestException as e:
                    err = _why(e)
                finally:
                    body.close()
                job["sent"] = sent
                if attempt == 2:
                    raise UploadError(f"Send.now refused a part of the file ({err}).")
                time.sleep(3)
            pos += n
            if size == 0:
                break
        job["phase"] = "finishing"
        s.close()                       # the upload node may close the connection after the last part
        s = _session()
        sess = _sendnow_api(s, "upload/chunk", key).get("sess_id") or up["sess_id"]    # sess_id lasts about an hour
        data = {
            "op": "import_file", "sid": sid, "sess_id": sess, "fname": os.path.basename(path),
            "file_public": 1, "to_folder": fld}
        r = _json(_retry(lambda: s.post(up["api_url"], timeout=TIMEOUT, data=data)), "sendnow")
        if r.get("status") != "OK" or not r.get("file_code"):
            raise UploadError(f"Send.now didn't keep the file: {r.get('error') or r.get('msg') or 'no reason given'}.")
        urls.append((r.get("links") or {}).get("download_link") or f"https://send.now/{r['file_code']}")
    return job["folder_url"], urls


def _buzzheavier(job, paths, folder_name):
    key, s = _key("buzzheavier"), _session()
    s.headers["Authorization"] = f"Bearer {key}"
    job["phase"] = "folder"
    r = s.get("https://buzzheavier.com/api/fs", timeout=TIMEOUT)
    if r.status_code in (401, 403):
        raise UploadError("Buzzheavier didn't accept the account ID.")
    root = ((_json(r, "buzzheavier").get("data") or {}).get("id"))
    if not root:
        raise UploadError("Buzzheavier: couldn't find your root folder.")
    r = s.post(f"https://buzzheavier.com/api/fs/{root}", json={"name": folder_name}, timeout=TIMEOUT)
    fld = (_json(r, "buzzheavier").get("data") or {}).get("id")
    if not fld:
        raise UploadError(f"Buzzheavier: couldn't make the folder (HTTP {r.status_code}).")
    job["folder_url"] = f"https://buzzheavier.com/{fld}"
    job["phase"] = "uploading"
    urls = []
    for path in _each(job, paths):
        body = _Reader(job, path)
        try:
            name = requests.utils.quote(os.path.basename(path), safe="")
            r = s.put(f"https://w.buzzheavier.com/{fld}/{name}", data=body, timeout=TIMEOUT,
                      headers={"Content-Type": "application/octet-stream"})
        finally:
            body.close()
        fid = (_json(r, "buzzheavier").get("data") or {}).get("id")
        if not r.ok or not fid:
            raise UploadError(f"Buzzheavier refused the upload (HTTP {r.status_code}).")
        urls.append(f"https://buzzheavier.com/{fid}")
    return job["folder_url"], urls


def _1fichier(job, paths, folder_name):
    key, s = _key("1fichier"), _session()
    s.headers["Authorization"] = f"Bearer {key}"
    job["phase"] = "folder"
    r = s.post("https://api.1fichier.com/v1/folder/mkdir.cgi", json={"name": folder_name[:250], "folder_id": 0},
               timeout=TIMEOUT)
    if r.status_code in (401, 403):
        raise UploadError("1fichier didn't accept the API key.")
    fo = _json(r, "1fichier")
    if fo.get("status") != "OK" or not fo.get("folder_id"):
        raise UploadError(f"1fichier: couldn't make the folder ({fo.get('message') or r.status_code}).")
    urls = []
    for path in _each(job, paths):
        time.sleep(0.5)                 # 3 calls a second at most
        up = _json(s.post("https://api.1fichier.com/v1/upload/get_upload_server.cgi", json={}, timeout=TIMEOUT),
                   "1fichier")
        if not up.get("url") or not up.get("id"):
            raise UploadError(f"1fichier: no upload server ({up.get('message') or 'no reason given'}).")
        job["phase"] = "uploading"
        body, ctype = _multipart(job, path, "file[]", os.path.basename(path), {"did": fo["folder_id"]})
        try:
            r = s.post(f"https://{up['url']}/upload.cgi", params={"id": up["id"]}, data=body, allow_redirects=False,
                       headers={"Content-Type": ctype}, timeout=TIMEOUT)
        finally:
            body.close()
        if r.status_code not in (200, 302):
            raise UploadError(f"1fichier refused the upload (HTTP {r.status_code}).")
        job["phase"] = "finishing"
        r = _json(s.get(f"https://{up['url']}/end.pl", params={"xid": up["id"]}, headers={"JSON": "1"}, timeout=TIMEOUT),
                  "1fichier")
        links = r.get("links") or []
        if not links or not links[0].get("download"):
            raise UploadError("1fichier took the file but gave no link back.")
        urls.append(links[0]["download"])
    return "", urls


def _pixeldrain(job, paths, folder_name):
    """The file into the account, then a new list named after the item holding it: that list is the public page
    (pixeldrain's own folders live in its filesystem, which a free account can't use)."""
    key, s = _key("pixeldrain"), _session()
    s.headers["Authorization"] = f"Bearer {key}"
    job["phase"] = "uploading"
    ids, urls = [], []
    for path in _each(job, paths):
        name = requests.utils.quote(os.path.basename(path), safe="")
        body = _Reader(job, path)
        try:
            r = s.put(f"https://pixeldrain.com/api/file/{name}", data=body, timeout=TIMEOUT,
                      headers={"Content-Type": "application/octet-stream"})
        finally:
            body.close()
        if r.status_code in (401, 403):
            raise UploadError("Pixeldrain didn't accept the API key.")
        d = _json(r, "pixeldrain")
        if r.status_code >= 400 or not d.get("id"):
            raise UploadError(f"Pixeldrain refused the upload ({d.get('message') or r.status_code}).")
        ids.append(d["id"])
        urls.append(f"https://pixeldrain.com/u/{d['id']}")
    job["phase"] = "folder"
    try:
        li = _json(s.post("https://pixeldrain.com/api/list", timeout=TIMEOUT,
                          json={"title": folder_name, "files": [{"id": i} for i in ids]}), "pixeldrain")
        if li.get("id"):
            job["folder_url"] = f"https://pixeldrain.com/l/{li['id']}"
    except UploadError:
        pass                        # no list is a shame, not a failure: the file link works on its own
    return job["folder_url"], urls


def _vikingfile(job, paths, folder_name):
    """One streamed multipart POST to the upload server it names, with the item's name as the folder path."""
    key, s = _key("vikingfile"), _session()
    job["phase"] = "folder"
    srv = _json(s.get("https://vikingfile.com/api/get-server", timeout=TIMEOUT), "vikingfile").get("server")
    if not srv:
        raise UploadError("Vikingfile gave no upload server to use.")
    job["phase"] = "uploading"
    urls = []
    for path in _each(job, paths):
        body, ctype = _multipart(job, path, "file", os.path.basename(path), {"user": key, "path": folder_name})
        try:
            r = s.post(srv, data=body, headers={"Content-Type": ctype}, timeout=TIMEOUT)
        finally:
            body.close()
        d = _json(r, "vikingfile")
        url = d.get("url") or ""
        if r.status_code >= 400 or not url.startswith("http"):
            raise UploadError(f"Vikingfile refused the upload ({d.get('error') or d.get('message') or r.status_code}).")
        urls.append(url)
    return "", urls                 # vikingfile has no public folder link


RUN = {"gofile": _gofile, "sendnow": _sendnow, "buzzheavier": _buzzheavier, "1fichier": _1fichier,
       "pixeldrain": _pixeldrain, "vikingfile": _vikingfile}


# ---------------------------------------------------------------- jobs

def folder_name(path):
    return os.path.splitext(os.path.basename(path))[0][:200] or "Upload"


def get_job(job_id):
    j = _jobs.get(job_id)
    return {k: v for k, v in j.items() if not k.startswith("_")} if j else None


def cancel(job_id):
    j = _jobs.get(job_id or "")
    if j and j["state"] == "running":
        j["cancel"] = True
    return {"ok": True}


def start(host, path, name=None):
    """Upload a file, or the parts of a split zip, to a host in one folder named `name`."""
    _key(host)
    paths = [path] if isinstance(path, (str, os.PathLike)) else list(path or [])
    paths = [os.fspath(p) for p in paths]
    if not paths or any(not os.path.isfile(p) for p in paths):
        raise UploadError("That file isn't there any more.")
    with _lock:
        if any(j["state"] == "running" and j["host"] == host and j["paths"] == paths for j in _jobs.values()):
            raise UploadError(f"That file is already being uploaded to {HOSTS[host]['name']}.")
        job = {"id": uuid.uuid4().hex[:12], "kind": "upload", "state": "running", "host": host,
               "host_name": HOSTS[host]["name"], "paths": paths, "path": paths[0],
               "name": os.path.basename(paths[0]) if len(paths) == 1 else
               f"{os.path.basename(paths[0])[:-4]} (+{len(paths) - 1} parts)",
               "file_count": len(paths), "current": "", "file_no": 0,
               "folder": (name or "").strip() or folder_name(paths[0]),
               "size": sum(os.path.getsize(p) for p in paths), "sent": 0,
               "pct": 0, "phase": "starting", "cancel": False, "url": "", "urls": [], "folder_url": "",
               "started": time.time()}
        _jobs[job["id"]] = job

    def run():
        try:
            folder_url, urls = RUN[host](job, paths, job["folder"])
            job.update(url=(urls[0] if urls else ""), urls=urls, folder_url=folder_url or "", pct=100, state="done")
        except Cancelled:
            job["state"] = "cancelled"
        except UploadError as e:
            job["state"], job["error"] = "error", str(e)
        except requests.RequestException as e:
            job["state"] = "error"
            job["error"] = "cancelled" if job["cancel"] else f"Couldn't reach {HOSTS[host]['name']}: {_why(e)}."
            if job["cancel"]:
                job["state"] = "cancelled"
        except Exception as e:      # shown in the dialog
            job["state"], job["error"] = "error", f"{type(e).__name__}: {e}"
        finally:
            job["finished"] = time.time()

    threading.Thread(target=run, daemon=True).start()
    return get_job(job["id"])


def retry(job_id):
    """Try a failed or stopped upload again, with the same host, folder and files."""
    j = _jobs.get(job_id or "")
    if not j:
        raise UploadError("That upload isn't there any more.")
    if j["state"] not in ("error", "cancelled"):
        raise UploadError("Only a failed or stopped upload can be tried again.")
    return start(j["host"], j["paths"], j["folder"])
