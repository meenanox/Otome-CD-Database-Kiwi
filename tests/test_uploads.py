"""core/uploads.py: the host keys (kept here, shown only as …last4) and the streamed upload bodies."""
import os
import sys
import time

import pytest
import requests

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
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
