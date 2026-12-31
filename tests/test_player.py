"""Player tab helpers: subtitle text decoding, audio content types, and /media paths."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))
from audio import player


def test_decode_japanese_encodings():
    text = "1\n00:00:01,000 --> 00:00:02,000\nこんにちは\n"
    for raw in (text.encode("utf-8"), b"\xef\xbb\xbf" + text.encode("utf-8"), text.encode("utf-16"), text.encode("cp932")):
        assert player.decode(raw) == text


def test_mime_is_fixed_per_extension():
    assert player.mime("x.FLAC") == "audio/flac" and player.mime("x.opus") == "audio/ogg"
    assert player.mime("x.m4a") == "audio/mp4" and player.mime("x.mkv") == "video/x-matroska"


def test_resolve_refuses_another_drive_without_crashing(tmp_path):
    from audio import transcribe
    other = "Z:/x.mp3" if os.name == "nt" else "/x.mp3"
    assert transcribe.resolve(str(tmp_path), other) is None


def test_media_file_takes_formats_ffmpeg_converts(tmp_path):
    import app
    for name in ("01.ape", "02.wv", "03.mp3", "notes.txt"):
        (tmp_path / name).write_bytes(b"x")
    cd = {"audio_dir": str(tmp_path)}
    assert app.media_file(cd, "01.ape") and app.media_file(cd, "02.wv") and app.media_file(cd, "03.mp3")
    assert app.media_file(cd, "notes.txt") is None and app.media_file(cd, "../x.mp3") is None
    assert app.media_file({}, "03.mp3") is None


def test_media_converts_a_format_browsers_cant_play(tmp_path, monkeypatch):
    """POST /api/media/<id>/convert makes the FFmpeg copy; /media/<id>?convert=1 then streams it."""
    import json, subprocess, threading, urllib.request
    from http.server import ThreadingHTTPServer
    import pytest
    import app
    from audio import optional_tools as tools
    ffmpeg = tools.find("ffmpeg")
    if not ffmpeg:
        pytest.skip("FFmpeg isn't installed")
    subprocess.run([ffmpeg, "-v", "error", "-f", "lavfi", "-i", "sine=duration=1", "-c:a", "wavpack",
                    str(tmp_path / "01 Track.wv")], check=True)
    monkeypatch.setattr(app.db, "get_cd", lambda i: {"id": i, "audio_dir": str(tmp_path)})
    monkeypatch.setattr(app, "CONVERTED_DIR", str(tmp_path / "cache"))
    srv = ThreadingHTTPServer(("127.0.0.1", 0), app.Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_port}"
    try:
        req = urllib.request.Request(base + "/api/media/1/convert", json.dumps({"path": "01 Track.wv"}).encode(),
                                     {"Content-Type": "application/json"})
        assert json.load(urllib.request.urlopen(req)) == {"ok": True}
        r = urllib.request.urlopen(base + "/media/1?path=01%20Track.wv&convert=1")
        assert r.headers["Content-Type"] == "audio/flac" and r.read(4) == b"fLaC"
        assert len(os.listdir(tmp_path / "cache")) == 1
    finally:
        srv.shutdown()
