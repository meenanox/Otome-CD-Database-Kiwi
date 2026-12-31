"""core/uploads.py: the host keys (kept here, shown only as …last4) and the streamed upload bodies."""
import os
import sys
import time

import pytest
import requests

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))
from core import uploads  # noqa: E402


@pytest.fixture
def settings(tmp_path, monkeypatch):
    monkeypatch.setattr(uploads, "SETTINGS_PATH", str(tmp_path / "uploads.json"))
    monkeypatch.setattr(uploads.db, "DATA_DIR", str(tmp_path))
    return tmp_path


def test_keys_are_saved_but_only_hinted(settings):
    out = uploads.save_settings({"gofile": "abcdefghijklmnop1234", "nosuchhost": "x"})
    go = next(h for h in out if h["id"] == "gofile")
    assert go["has_key"] and go["key_hint"] == "…1234"
    assert "abcdefghijklmnop1234" not in repr(out)
    assert uploads.get_settings()["gofile_token"] == "abcdefghijklmnop1234"
    assert not next(h for h in out if h["id"] == "sendnow")["has_key"]
    uploads.save_settings({"gofile": ""})
    assert uploads.get_settings()["gofile_token"] == ""


def test_bad_key_refused(settings):
    with pytest.raises(uploads.UploadError):
        uploads.save_settings({"sendnow": "has spaces in it"})


def test_every_host_has_its_own_key_and_a_way_in(settings):
    out = uploads.save_settings({"pixeldrain": "5f45f184-64bb-4eaa-be19-4a5f0459db49"})
    assert set(uploads.RUN) == set(uploads.HOSTS)          # no host is listed without a way to upload to it
    assert {h["id"] for h in out} >= {"gofile", "sendnow", "buzzheavier", "1fichier", "pixeldrain", "vikingfile"}
    assert all(h["name"] and h["label"] and h["where"].startswith("http") for h in out)
    px = next(h for h in out if h["id"] == "pixeldrain")
    assert px["has_key"] and px["key_hint"] == "…db49"
    assert uploads.get_settings()["vikingfile_hash"] == ""  # a missing host is left alone


def test_upload_needs_a_key(settings, tmp_path):
    f = tmp_path / "a.zip"
    f.write_bytes(b"x")
    with pytest.raises(uploads.UploadError, match="Maintenance"):
        uploads.start("gofile", str(f))


def _drain(r):
    out = b""
    while True:
        b = r.read(8192)
        if not b:
            return out
        out += b


def test_reader_slice_and_progress(tmp_path):
    f = tmp_path / "big.bin"
    data = os.urandom(3 * uploads.BLOCK + 17)
    f.write_bytes(data)
    job = {"sent": 0, "size": len(data), "pct": 0, "cancel": False}
    r = uploads._Reader(job, str(f), start=5, length=uploads.BLOCK + 3)
    assert len(r) == uploads.BLOCK + 3
    assert _drain(r) == data[5:5 + uploads.BLOCK + 3]
    assert job["sent"] == uploads.BLOCK + 3


def test_multipart_body(tmp_path):
    f = tmp_path / "Title (2024).zip"
    f.write_bytes(b"ZIPDATA")
    job = {"sent": 0, "size": 7, "pct": 0, "cancel": False}
    r, ctype = uploads._multipart(job, str(f), "file", f.name, {"folderId": "abc"})
    body = _drain(r)
    b = ctype.split("boundary=")[1]
    assert len(body) == len(r)
    assert body.startswith(f"--{b}\r\n".encode()) and body.endswith(f"\r\n--{b}--\r\n".encode())
    assert b'name="folderId"\r\n\r\nabc\r\n' in body
    assert b'filename="Title (2024).zip"' in body and b"\r\n\r\nZIPDATA\r\n" in body
    assert job["pct"] == 100


def test_cancel_stops_reading(tmp_path):
    f = tmp_path / "a.bin"
    f.write_bytes(b"x" * 10)
    job = {"sent": 0, "size": 10, "pct": 0, "cancel": True}
    with pytest.raises(uploads.Cancelled):
        uploads._Reader(job, str(f)).read()


def _chained(inner):
    """A requests.ConnectionError wrapping `inner`, the way urllib3 raises them."""
    try:
        raise inner
    except Exception as cause:
        try:
            raise requests.ConnectionError("HTTPSConnectionPool(host='x', port=443): Max retries exceeded") from cause
        except requests.ConnectionError as wrapped:
            return wrapped


def test_a_failed_connection_says_what_went_wrong():
    """requests only says "ConnectionError"; the message should say what actually happened."""
    import socket
    assert "DNS isn't answering" in uploads._why(_chained(socket.gaierror(11001, "getaddrinfo failed")))
    cut = _chained(ConnectionResetError(10054, "An existing connection was forcibly closed by the remote host"))
    assert "the connection was cut" in uploads._why(cut)
    refused = _chained(ConnectionRefusedError(10061, "No connection could be made because the target machine "
                                                      "actively refused it"))
    assert "refused the connection" in uploads._why(refused)
    plain = requests.ConnectionError("HTTPSConnectionPool(host='x', port=443): Max retries exceeded")
    assert "Max retries" in uploads._why(plain)


def test_a_dropped_connection_says_so():
    import http.client
    dropped = _chained(http.client.RemoteDisconnected("Remote end closed connection without response"))
    assert "closed the connection without answering" in uploads._why(dropped)


class _Json:
    def __init__(self, data):
        self.data = data

    def json(self):
        return self.data


def test_sendnow_api_retries_a_dropped_connection(monkeypatch):
    """Send.now's upload node sometimes closes a connection without an answer: the API call is made again."""
    import http.client

    calls = []

    class Flaky:
        def get(self, url, params=None, timeout=None):
            calls.append((url, params))
            if len(calls) == 1:
                raise _chained(http.client.RemoteDisconnected("Remote end closed connection without response"))
            return _Json({"status": "200", "fld_id": 7})

    monkeypatch.setattr(uploads.time, "sleep", lambda s: None)
    r = uploads._sendnow_api(Flaky(), "folder/id", "KEY", fld_id=5)
    assert r["fld_id"] == 7
    assert len(calls) == 2


def test_sendnow_api_gives_up_after_three_tries(monkeypatch):
    calls = []

    class AlwaysDropped:
        def get(self, url, params=None, timeout=None):
            calls.append(url)
            raise _chained(requests.ConnectionError("Remote end closed connection without response"))

    monkeypatch.setattr(uploads.time, "sleep", lambda s: None)
    with pytest.raises(requests.ConnectionError):
        uploads._sendnow_api(AlwaysDropped(), "upload/chunk", "KEY")
    assert len(calls) == 3


def test_an_upload_that_cannot_connect_explains_itself(settings, tmp_path, monkeypatch):
    f = tmp_path / "a.zip"
    f.write_bytes(b"x")
    uploads.save_settings({"gofile": "abcdefghijklmnop1234"})

    def boom(job, path, folder):
        import socket
        raise _chained(socket.gaierror(11001, "getaddrinfo failed"))

    monkeypatch.setitem(uploads.RUN, "gofile", boom)
    job = uploads.start("gofile", str(f))
    for _ in range(200):
        job = uploads.get_job(job["id"])
        if job["state"] != "running":
            break
        time.sleep(0.02)
    assert job["state"] == "error"
    assert job["error"].startswith("Couldn't reach Gofile: the name didn't resolve")
    assert "ConnectionError" not in job["error"]


def _wait(job):
    for _ in range(200):
        job = uploads.get_job(job["id"])
        if job["state"] != "running":
            return job
        time.sleep(0.02)
    raise AssertionError("upload never finished")


def test_split_parts_go_up_together_and_a_failed_upload_can_be_retried(settings, tmp_path, monkeypatch):
    a, b = tmp_path / "show.zip.001", tmp_path / "show.zip.002"
    a.write_bytes(b"AAAA")
    b.write_bytes(b"BBBB")
    uploads.save_settings({"gofile": "abcdefghijklmnop1234"})
    calls = []

    def run(job, paths, folder):
        calls.append((list(paths), folder))
        if len(calls) == 1:
            raise uploads.UploadError("the host dropped the connection")
        return "https://gofile.io/d/x", [f"https://gofile.io/d/{os.path.basename(p)}" for p in paths]

    monkeypatch.setitem(uploads.RUN, "gofile", run)
    job = _wait(uploads.start("gofile", [str(a), str(b)], "Show"))
    assert job["state"] == "error" and job["paths"] == [str(a), str(b)] and job["folder"] == "Show"
    again = _wait(uploads.retry(job["id"]))
    assert again["state"] == "done" and again["id"] != job["id"]
    assert again["urls"] == ["https://gofile.io/d/show.zip.001", "https://gofile.io/d/show.zip.002"]
    assert calls[-1] == ([str(a), str(b)], "Show")
    with pytest.raises(uploads.UploadError, match="failed or stopped"):
        uploads.retry(again["id"])
