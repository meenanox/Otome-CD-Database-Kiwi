"""core/uploads.py: the host keys (kept here, shown only as …last4) and the streamed upload bodies."""
import os
import sys

import pytest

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
