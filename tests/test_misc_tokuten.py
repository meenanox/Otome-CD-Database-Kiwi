"""Misc Tokutens: reading the non-audio extras out of a CD's folder, and serving them."""
import json
import os
import sys
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))
from core import db  # noqa: E402
from scanning import archives, misc_tokuten  # noqa: E402


def write(folder, name, data=b"x"):
    path = os.path.join(folder, name)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(data)
    return path


def cd_for(folder, **extra):
    return {"id": 1, "title": "Test", "audio_dir": str(folder), **extra}


def names(out):
    return [it["name"] for it in out["items"]]


def kinds(out):
    return {it["name"]: it["kind"] for it in out["items"]}


def test_listing_finds_documents_images_video_and_other(tmp_path):
    write(tmp_path, "booklet.pdf")
    write(tmp_path, "photo.JPG")
    write(tmp_path, "story.docx")
    write(tmp_path, "clip.mp4")
    write(tmp_path, "pack.zip")
    write(tmp_path, "README")
    out = misc_tokuten.listing(cd_for(tmp_path))
    assert out["state"] == "ok" and not out["truncated"]
    assert kinds(out) == {"booklet.pdf": "pdf", "photo.JPG": "image", "story.docx": "doc",
                          "clip.mp4": "video", "pack.zip": "archive", "README": "other"}
    assert out["items"][0]["name"] == "booklet.pdf"                 # booklets first
    assert out["counts"] == {"files": 6, "booklets": 1, "documents": 1, "images": 1, "videos": 1, "other": 2, "voice": 0}
    assert all(it["view"] is (it["kind"] in ("image", "pdf", "video")) for it in out["items"])


def test_texts_subtitles_junk_and_covers_are_not_listed(tmp_path):
    for name in ("notes.txt", "subs.srt", "subs.vtt", "Thumbs.db", "desktop.ini", ".unpacked-from", "cover.jpg", "Folder.png"):
        write(tmp_path, name)
    out = misc_tokuten.listing(cd_for(tmp_path))
    assert out["items"] == [] and out["state"] == "ok"


def test_cover_is_excluded_by_identity_at_the_root(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "COVERS_DIR", str(tmp_path / "covers"))
    os.makedirs(db.COVERS_DIR)
    root = tmp_path / "cd"
    data = b"\x89PNG\r\n\x1a\nfake image bytes"
    write(root, "25c3d1b492845734a870261f56b85942.jpg", data)
    write(root, "page.jpg", b"a different picture")
    write(db.COVERS_DIR, "picked-1.jpg", data)
    out = misc_tokuten.listing(cd_for(root, cover_path="picked-1.jpg"))
    assert [it["path"] for it in out["items"]] == ["page.jpg"]      # the cover copy is gone, the other image stays
    # …but an image inside 特典 is never treated as the cover
    write(root / "特典", "page.jpg", data)
    out = misc_tokuten.listing(cd_for(root, cover_path="picked-1.jpg"))
    assert [it["path"] for it in out["items"]] == ["page.jpg", "特典/page.jpg"]


def test_voice_tokuten_markers_and_folders(tmp_path):
    write(tmp_path, "01 Track.mp3")                                 # the CD itself
    write(tmp_path, "500DL達成記念.mp3")
    write(tmp_path, "ボーナス「おまけ」.flac")
    write(tmp_path, "お負け トーク.mp3")
    write(tmp_path, "特典/track.mp3")
    write(tmp_path, "本編/drama.mp3")                               # not a tokuten
    out = misc_tokuten.listing(cd_for(tmp_path))
    voice = sorted(n for n, k in kinds(out).items() if k == "voice")
    assert voice == ["500DL達成記念.mp3", "track.mp3", "お負け トーク.mp3", "ボーナス「おまけ」.flac"]
    assert "01 Track.mp3" not in names(out) and "drama.mp3" not in names(out)
    assert out["counts"]["voice"] == 4


def test_the_cd_folders_own_name_does_not_mark_every_track(tmp_path):
    folder = tmp_path / "特典まとめ"
    write(folder, "01.mp3")
    out = misc_tokuten.listing(cd_for(folder))
    assert out["items"] == []                                      # the root's name is not part of rel


def test_a_voice_tokuten_in_two_formats_is_one_row(tmp_path):
    write(tmp_path, "ボーナス「夜」.wav")
    write(tmp_path, "ボーナス「夜」.mp3")
    out = misc_tokuten.listing(cd_for(tmp_path))
    assert names(out) == ["ボーナス「夜」.mp3"]


def test_listing_is_capped(tmp_path, monkeypatch):
    monkeypatch.setattr(misc_tokuten, "MAX_ITEMS", 3)
    for i in range(5):
        write(tmp_path, f"page{i}.pdf")
    out = misc_tokuten.listing(cd_for(tmp_path))
    assert len(out["items"]) == 3 and out["truncated"]


def test_states_missing_single_file_and_no_folder(tmp_path):
    assert misc_tokuten.listing(cd_for(tmp_path / "gone"))["state"] == "missing"
    one = write(tmp_path, "only.mp3")
    assert misc_tokuten.listing(cd_for(one))["state"] == "single-file"
    assert misc_tokuten.listing({"audio_dir": ""})["state"] == "no-folder"
    assert misc_tokuten.listing({"audio_dir": None})["state"] == "no-folder"


def test_archive_locked_and_wrapper_folder(tmp_path, monkeypatch):
    monkeypatch.setattr(archives, "ARCHIVES_DIR", str(tmp_path / "unpacked"))
    z = tmp_path / "cd.7z"
    z.write_bytes(b"not really an archive")
    assert misc_tokuten.listing(cd_for(z))["state"] == "archive-locked"
    dest = archives.effective(str(z))
    os.makedirs(os.path.join(dest, "cd folder"))
    write(os.path.join(dest, "cd folder"), "booklet.pdf")
    with open(os.path.join(dest, archives.DONE), "w") as f:
        f.write("x")
    out = misc_tokuten.listing(cd_for(z))
    assert out["state"] == "ok" and names(out) == ["booklet.pdf"]   # the wrapper is not repeated


def test_resolve_stays_inside_the_folder(tmp_path):
    write(tmp_path, "booklet.pdf")
    write(tmp_path.parent, "outside.pdf")
    cd = cd_for(tmp_path)
    assert misc_tokuten.resolve(cd, "booklet.pdf")
    assert misc_tokuten.resolve(cd, "../outside.pdf") is None
    assert misc_tokuten.resolve(cd, str(tmp_path / "booklet.pdf")) is None
    assert misc_tokuten.resolve(cd, "") is None
    if hasattr(os, "symlink"):
        outside = tmp_path.parent / "outside"
        outside.mkdir(exist_ok=True)
        (outside / "booklet.pdf").write_bytes(b"x")
        try:
            os.symlink(outside, tmp_path / "link")
        except OSError:
            pass
        else:
            assert misc_tokuten.resolve(cd, "link/booklet.pdf") is None


def test_inline_allow_list():
    for name in ("a.jpg", "a.PNG", "a.webp", "a.pdf", "a.mp3", "a.mp4", "a.m4a", "a.flac"):
        assert misc_tokuten.inline_ok(name), name
    for name in ("a.html", "a.svg", "a.txt", "a.docx", "a.zip", "a.js"):
        assert not misc_tokuten.inline_ok(name), name


def test_mime_types():
    assert misc_tokuten.mime("a.webp") == "image/webp"
    assert misc_tokuten.mime("a.avif") == "image/avif"
    assert misc_tokuten.mime("a.jpeg") == "image/jpeg"
    assert misc_tokuten.mime("a.pdf") == "application/pdf"
    assert misc_tokuten.mime("a.mp3") == "audio/mpeg"


def test_open_never_launches_an_executable(tmp_path):
    for name in ("evil.exe", "run.bat", "x.ps1", "x.js", "x.lnk"):
        with pytest.raises(ValueError):
            misc_tokuten.open_file(str(tmp_path / name))


def test_thumbnail_is_made_and_cached(tmp_path, monkeypatch):
    pytest.importorskip("PIL")
    from PIL import Image
    monkeypatch.setattr(db, "DATA_DIR", str(tmp_path / "data"))
    src = tmp_path / "page.png"
    Image.new("RGB", (900, 1400), (200, 40, 70)).save(src)
    out = misc_tokuten.thumb(str(src), 120)
    assert out and os.path.isfile(out)
    with Image.open(out) as im:
        assert max(im.size) <= 120
    again = misc_tokuten.thumb(str(src), 120)
    assert again == out and len(os.listdir(os.path.dirname(out))) == 1
    assert misc_tokuten.thumb(str(tmp_path / "gone.png"), 120) is None


# ---------------------------------------------------------------- the HTTP routes

@pytest.fixture
def server(tmp_path, monkeypatch):
    folder = tmp_path / "cd"
    write(folder, "booklet.pdf", b"%PDF-1.4 test")
    write(folder, "photo.jpg", b"not really a jpeg")
    write(folder, "notes.txt", b"plain")
    write(tmp_path, "secret.txt", b"secret")
    cd = cd_for(folder)
    monkeypatch.setattr(db, "COVERS_DIR", str(tmp_path / "covers"))
    monkeypatch.setattr(db, "DATA_DIR", str(tmp_path / "data"))
    import app
    monkeypatch.setattr(app.db, "get_cd", lambda i: cd if i == 1 else None)
    opened = []
    monkeypatch.setattr(misc_tokuten, "open_file", lambda p: opened.append(p))
    monkeypatch.setattr(app.scanner, "open_folder", lambda p: opened.append(p))
    srv = ThreadingHTTPServer(("127.0.0.1", 0), app.Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{srv.server_port}", opened
    finally:
        srv.shutdown()


def get(url):
    try:
        r = urllib.request.urlopen(url)
        return r, r.read()
    except urllib.error.HTTPError as e:
        return e, e.read()


def test_listing_route(server):
    base, _ = server
    r, body = get(base + "/api/cds/1/misc-tokuten")
    assert r.status == 200
    out = json.loads(body)
    assert out["state"] == "ok" and names(out) == ["booklet.pdf", "photo.jpg"]


def test_misc_route_inline_and_download(server):
    base, _ = server
    r, body = get(base + "/misc/1?path=booklet.pdf")
    assert r.status == 200 and r.headers["Content-Type"] == "application/pdf" and body == b"%PDF-1.4 test"
    assert r.headers["X-Content-Type-Options"] == "nosniff"
    r, _ = get(base + "/misc/1?path=notes.txt")                 # not a browser-safe type
    assert r.status == 404
    r, body = get(base + "/misc/1?path=notes.txt&download=1")   # …but a download is fine
    assert r.status == 200 and body == b"plain"
    assert "attachment" in r.headers["Content-Disposition"]
    r, _ = get(base + "/misc/1?path=../secret.txt")
    assert r.status == 404


def test_thumb_route(server):
    pytest.importorskip("PIL")
    base, _ = server
    r, _ = get(base + "/misc-thumb/1?path=photo.jpg&w=120")
    assert r.status == 404                                      # not an image Pillow can read
    r, _ = get(base + "/misc-thumb/1?path=missing.jpg&w=120")
    assert r.status == 404


def test_open_and_folder_routes(server):
    base, opened = server
    req = urllib.request.Request(base + "/api/cds/1/misc-open", json.dumps({"path": "booklet.pdf"}).encode(),
                                 {"Content-Type": "application/json"})
    assert json.load(urllib.request.urlopen(req)) == {"ok": True}
    assert opened and opened[-1].endswith("booklet.pdf")
    req = urllib.request.Request(base + "/api/cds/1/misc-folder", b"{}", {"Content-Type": "application/json"})
    assert json.load(urllib.request.urlopen(req)) == {"ok": True}
    assert os.path.isdir(opened[-1])
    req = urllib.request.Request(base + "/api/cds/1/misc-open", json.dumps({"path": "../x.pdf"}).encode(),
                                 {"Content-Type": "application/json"})
    with pytest.raises(urllib.error.HTTPError) as e:
        urllib.request.urlopen(req)
    assert e.value.code == 404
