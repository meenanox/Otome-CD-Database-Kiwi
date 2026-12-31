"""Offline albums: the PC's download plan and file serving (core/mobile_sync.py, app.py) and the
phone's record of copied files (mobile/.../phone/downloads.py)."""
import json
import math
import os
import struct
import sys
import threading
import wave
from http.server import ThreadingHTTPServer
from urllib.error import HTTPError
from urllib.parse import quote
from urllib.request import Request, urlopen

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src", "mobile", "android", "app", "src", "main", "python"))

import app  # noqa: E402
from audio import optional_tools  # noqa: E402
from core import db, mobile_sync as ms  # noqa: E402
from phone import api, downloads, pc, store  # noqa: E402


def tone(path, seconds=3):
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(22050)
        w.writeframes(b"".join(struct.pack("<h", int(5000 * math.sin(n / 10))) for n in range(22050 * seconds)))


@pytest.fixture
def home(monkeypatch, tmp_path):
    """A running PC with --mobile, a CD with three tracks and subtitles, and this test as its paired phone."""
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), app.Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    monkeypatch.setitem(app.MOBILE, "on", True)
    con = db.db()
    store._con()
    downloads._con()
    for t in ("dl_files", "dl_cds", "pc_ids", "phone_meta", "cds"):
        con.execute(f"DELETE FROM {t}")
    con.commit()
    if os.path.exists(ms._state_file()):
        os.remove(ms._state_file())
    folder = tmp_path / "Snowfall Shrine"
    folder.mkdir()
    tone(folder / "01 Prologue.wav")
    (folder / "01 Prologue.srt").write_text("1\n00:00:00,000 --> 00:00:02,000\nお嬢様\n", encoding="utf-8")
    (folder / "01 Prologue.en.srt").write_text("1\n00:00:00,000 --> 00:00:02,000\nMy lady\n", encoding="utf-8")
    (folder / "02 Tea.mp3").write_bytes(b"ID3" + bytes(range(256)) * 20)
    (folder / "03 Bonus.ape").write_bytes(b"MAC " + b"\0" * 400)
    cd_id = db.insert_cd({"title": "Snowfall Shrine: Night/Day?"})
    db.update_cd(cd_id, {"audio_dir": str(folder)})
    con.execute("INSERT INTO pc_ids(cd_id, pc_id) VALUES (?, ?)", (cd_id, cd_id))     # phone and PC share this DB
    con.commit()
    base = f"http://127.0.0.1:{httpd.server_port}"
    pc.forget()
    code = ms.pairing_code(new=True)["code"]
    pc.connect(base.replace("http://", ""), code)
    yield base, cd_id
    pc.forget()
    httpd.shutdown()


def call(method, **args):
    r = json.loads(api.call(method, json.dumps(args)))
    assert r["ok"], r.get("error")
    return r["data"]


def fetch(url):
    try:
        with urlopen(Request(url), timeout=120) as r:
            return r.status, r.headers.get("Content-Type"), r.read()
    except HTTPError as e:
        return e.code, None, e.read()


def test_plan_lists_tracks_subtitles_and_both_sizes(home):
    _, cd_id = home
    p = call("dl_plan", id=cd_id)
    by = {t["name"]: t for t in p["tracks"]}
    assert set(by) == {"01 Prologue.wav", "02 Tea.mp3", "03 Bonus.ape"}
    assert sorted(by["01 Prologue.wav"]["subtitles"]) == ["01 Prologue.en.srt", "01 Prologue.srt"]
    assert by["01 Prologue.wav"]["size_original"] > by["01 Prologue.wav"]["size_phone"] > 0
    assert by["03 Bonus.ape"]["playable"] is False and p["ffmpeg"] == bool(optional_tools.find("ffmpeg"))
    assert all(t["on_phone"] is None for t in p["tracks"])


def test_queue_names_files_and_folders_for_any_phone(home):
    _, cd_id = home
    call("dl_queue", id=cd_id, paths=["01 Prologue.wav", "03 Bonus.ape"], mode="original")
    with db._lock:
        rows = db.db().execute("SELECT kind, filename, mode FROM dl_files ORDER BY track, kind, filename").fetchall()
        folder = db.db().execute("SELECT folder FROM dl_cds").fetchone()[0]
    assert folder == "Snowfall Shrine Night Day"                      # : / ? aren't allowed in file names
    assert [tuple(r) for r in rows] == [
        ("audio", "01 Prologue.wav", "original"), ("sub", "01 Prologue.en.srt", "original"),
        ("sub", "01 Prologue.srt", "original"),
        ("audio", "03 Bonus.opus", "phone")]                          # can't play APE: always a phone copy
    assert call("dl_status")["queued"] == 4


def test_files_come_through_the_media_key_and_nothing_else(home):
    base, cd_id = home
    call("dl_queue", id=cd_id, paths=["02 Tea.mp3", "01 Prologue.wav"], mode="original")
    seen = []
    while (f := call("dl_next")):
        status, ctype, body = fetch(f["url"])
        assert status == 200, body
        seen.append((f["filename"], f["folder"], ctype.split(";")[0]))
        call("dl_done", id=f["id"], uri=f"content://test/{f['id']}", size=len(body))
    assert ("02 Tea.mp3", "OtomePlayer/Snowfall Shrine Night Day", "audio/mpeg") in seen
    assert ("01 Prologue.srt", "OtomePlayer/Snowfall Shrine Night Day", "text/plain") in seen
    local = call("dl_tracks", id=cd_id)
    prologue = next(t for t in local if t["name"] == "01 Prologue.wav")
    assert [s["text"] for s in prologue["segments"]] == ["お嬢様"]      # read-along lines kept on the phone
    assert call("dl_status")["cds"][str(cd_id)]["tracks"] == 2
    assert [r["id"] for r in call("offline_list")] == [cd_id]
    key = pc.media_base().rsplit("/", 1)[1]
    assert fetch(f"{base}/mobile/m/{key}/file/{cd_id}?path={quote('../../secret.wav')}")[0] == 404
    assert fetch(f"{base}/mobile/m/nope/file/{cd_id}?path=02%20Tea.mp3")[0] == 401
    gone = call("dl_remove", id=cd_id)
    assert len(gone["uris"]) == 4 and call("dl_status")["cds"] == {}


def test_files_deleted_outside_the_app_stop_counting(home):
    _, cd_id = home
    call("dl_queue", id=cd_id, paths=["02 Tea.mp3"], mode="original")
    f = call("dl_next")
    call("dl_done", id=f["id"], uri="content://test/x", size=10)
    assert call("dl_saved") == ["content://test/x"]
    call("dl_missing", uris=["content://test/x"])
    assert call("dl_status")["cds"] == {} and call("dl_next") is None


@pytest.mark.skipif(not optional_tools.find("ffmpeg"), reason="FFmpeg not installed")
def test_phone_copies_are_made_once_and_leave_the_original_alone(home, tmp_path):
    base, cd_id = home
    original = tmp_path / "Snowfall Shrine" / "01 Prologue.wav"
    before = original.read_bytes()
    call("dl_queue", id=cd_id, paths=["01 Prologue.wav"], mode="phone")
    f = call("dl_next")
    assert f["filename"] == "01 Prologue.opus" and "as=phone" in f["url"]
    status, ctype, body = fetch(f["url"])
    assert (status, ctype) == (200, "audio/ogg") and body[:4] == b"OggS" and len(body) < len(before)
    assert original.read_bytes() == before
    cache = os.path.join(db.DATA_DIR, "cache", "phone_copies")
    made = os.listdir(cache)
    assert fetch(f["url"])[2] == body and os.listdir(cache) == made        # reused, not made again


def test_english_lines_and_summary_come_along(home, tmp_path):
    _, cd_id = home
    (tmp_path / "Snowfall Shrine" / "01 Prologue.summary.json").write_text(
        json.dumps({"summary": "She is welcomed at the shrine.", "mood": "warm"}), encoding="utf-8")
    streamed = {t["name"]: t for t in call("pc_tracks", id=cd_id)["tracks"]}
    assert streamed["01 Prologue.wav"]["translation"] == "01 Prologue.en.srt"
    assert streamed["01 Prologue.wav"]["summary"]["mood"] == "warm"
    assert streamed["02 Tea.mp3"]["summary"] is None
    call("dl_queue", id=cd_id, paths=["01 Prologue.wav"], mode="original")
    while (f := call("dl_next")):
        call("dl_done", id=f["id"], uri=f"content://test/{f['id']}", size=1)
    prologue = call("dl_tracks", id=cd_id)[0]
    assert [s["text"] for s in prologue["segments"]] == ["お嬢様"]
    assert [s["text"] for s in prologue["segments_en"]] == ["My lady"]      # English read-along, offline too
    assert prologue["summary"]["summary"] == "She is welcomed at the shrine."


def test_phones_with_the_old_table_get_the_new_columns(home):
    with db._lock:
        con = db.db()
        for name, _ in downloads.LATER_COLUMNS:                         # as a 0.1.6 phone has it
            con.execute(f"ALTER TABLE dl_files DROP COLUMN {name}")
        db._ready["con"] = None                                         # the updated app starts for the first time
        cols = {r[1] for r in downloads._con().execute("PRAGMA table_info(dl_files)")}
    assert {"translation", "segments_en", "summary"} <= cols


def test_subtitles_made_or_changed_on_the_pc_reach_downloaded_tracks(home, tmp_path):
    _, cd_id = home
    folder = tmp_path / "Snowfall Shrine"
    call("dl_queue", id=cd_id, paths=["01 Prologue.wav", "02 Tea.mp3"], mode="original")
    while (f := call("dl_next")):
        call("dl_done", id=f["id"], uri=f"content://test/{f['id']}", size=1)
    assert call("dl_refresh", id=cd_id) == {"changed": 0, "queued": 0}      # nothing new on the PC
    # later on the PC: Tea gets transcribed, and the Prologue's lines are corrected
    (folder / "02 Tea.srt").write_text("1\n00:00:00,000 --> 00:00:01,000\nお茶をどうぞ\n", encoding="utf-8")
    ja = folder / "01 Prologue.srt"
    ja.write_text("1\n00:00:00,000 --> 00:00:02,000\nお嬢様、おかえりなさい\n", encoding="utf-8")
    os.utime(ja, (ja.stat().st_mtime + 5,) * 2)
    r = call("dl_refresh", id=cd_id)
    assert r == {"changed": 2, "queued": 2}
    again = []
    while (f := call("dl_next")):                                            # copied again, over the old file
        again.append(f["filename"])
        call("dl_done", id=f["id"], uri=f"content://test/{f['id']}", size=1)
    assert sorted(again) == ["01 Prologue.srt", "02 Tea.srt"]
    by = {t["name"]: t for t in call("dl_tracks", id=cd_id)}
    assert [s["text"] for s in by["01 Prologue.wav"]["segments"]] == ["お嬢様、おかえりなさい"]
    assert [s["text"] for s in by["02 Tea.mp3"]["segments"]] == ["お茶をどうぞ"]
    assert [s["text"] for s in by["01 Prologue.wav"]["segments_en"]] == ["My lady"]
    assert call("dl_refresh") == {"changed": 0, "queued": 0}                 # every CD, and now up to date
