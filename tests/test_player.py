"""Built-in player: files in a linked folder, their subtitles, and per-track positions."""
import os, sys, tempfile
import pytest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from core import db
from audio import player

SRT = """1
00:00:04,080 --> 00:00:07,040
[SPEAKER_00]: なあ、あんた。

2
00:00:07,940 --> 00:00:09,960
ネス：俺はあんたが欲しいんだ。

3
00:01:02.5 --> 00:01:04,000
<i>[雨の音]</i>
"""
VTT = """WEBVTT

00:33.400 --> 00:34.919 align:start
<v Ash>Hurry up and open the window!

00:00:41.119 --> 00:00:43.220
Jeez!
"""


def test_parse_srt_splits_speakers():
    cues = player.parse_subs(SRT)
    assert [(c["start"], c["end"]) for c in cues] == [(4.08, 7.04), (7.94, 9.96), (62.5, 64.0)]
    assert cues[0]["speaker"] == "SPEAKER_00" and cues[0]["text"] == "なあ、あんた。"
    assert cues[1]["speaker"] == "ネス" and cues[1]["text"] == "俺はあんたが欲しいんだ。"
    assert cues[2]["speaker"] is None and cues[2]["text"] == "[雨の音]"      # a sound cue isn't a speaker


def test_parse_vtt():
    cues = player.parse_subs(VTT)
    assert cues[0] == {"start": 33.4, "end": 34.919, "text": "Hurry up and open the window!", "speaker": "Ash"}
    assert cues[1]["start"] == 41.119


def test_decode_japanese_encodings():
    text = "1\n00:00:01,000 --> 00:00:02,000\nこんにちは\n"
    for raw in (text.encode("utf-8"), b"\xef\xbb\xbf" + text.encode("utf-8"), text.encode("utf-16"), text.encode("cp932")):
        assert player.parse_subs(player.decode(raw))[0]["text"] == "こんにちは"


def test_subtitle_names():
    assert player._sub_label("01 Stopa 1.wav", "01 Stopa 1.srt") == ""
    assert player._sub_label("TRACK 1.flac", "TRACK 1.en.srt") == "en"
    assert player._sub_label("TRACK 1.flac", "TRACK 10.en.srt") is None
    assert player._sub_label("x.wav", "x.wav.vtt") == ""
    assert player._sub_label("PV (1080p).mp4", "PV (1080p).English.srt") == "English"
    assert player.lang_name("English_ASR") == "EN" and player.lang_name("ja") == "JA"


def _tree():
    d = tempfile.mkdtemp()
    for name in ("02 Two.wav", "10 Ten.wav", "01 One.wav", "01 One.ja.srt", "01 One.en.srt", "cover.jpg",
                 os.path.join("Disc 2", "01 Extra.mp3"), "00.Track 3 Hi.flac", "Track 3 Hi.wav.vtt"):
        p = os.path.join(d, name)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "wb") as f:
            f.write(b"\0" * 2048)
    return d


def test_scan_folder_lists_tracks_in_order():
    d = _tree()
    tracks = player.scan_folder(d)
    assert [t["rel"] for t in tracks] == ["00.Track 3 Hi.flac", "01 One.wav", "02 Two.wav", "10 Ten.wav",
                                          os.path.join("Disc 2", "01 Extra.mp3")]
    one = tracks[1]
    assert [s["lang"] for s in one["subs"]] == ["JA", "EN"] and one["mime"] == "audio/wav"
    assert [s["name"] for s in tracks[0]["subs"]] == ["Track 3 Hi.wav.vtt"]     # matched without the "00." and .wav
    assert tracks[4]["folder"] == "Disc 2"
    single = player.scan_folder(os.path.join(d, "02 Two.wav"))     # a CD linked to one loose file
    assert [t["name"] for t in single] == ["02 Two.wav"]


@pytest.fixture(scope="module")
def lib():
    d = tempfile.mkdtemp()
    db.DATA_DIR, db.COVERS_DIR, db.DB_PATH = d, d + "/covers", d + "/c.db"
    os.makedirs(db.COVERS_DIR)
    db._con = None
    folder = _tree()
    return db.insert_cd({"title": "One", "local_path": folder}), folder


def test_files_and_positions(lib):
    cd_id, folder = lib
    cd, tracks = player.files(cd_id)
    assert cd["id"] == cd_id and len(tracks) == 5
    assert player.track_path(cd_id, 1)["path"] == os.path.join(folder, "01 One.wav")
    assert player.track_path(cd_id, 99) is None
    assert player.subtitles(cd_id, 0, 0)["cues"] == []        # the dummy .vtt has no cues
    assert player.save_position(cd_id, "01 One.wav", 61.5, 300)
    assert player.save_position(cd_id, "01 One.wav", 75.25)        # a later save keeps the known length
    assert player.save_position(cd_id, "02 Two.wav", 10)
    pos = player.positions(cd_id)
    assert pos["01 One.wav"]["position"] == 75.25 and pos["01 One.wav"]["duration"] == 300
    assert player.recent()[0]["cd_id"] == cd_id
    assert not player.save_position(99999, "x.wav", 1)
    db.delete_cd(cd_id)
    assert player.positions(cd_id) == {}                       # deleting the CD drops its positions


def test_resolve_refuses_another_drive_without_crashing(tmp_path):
    from audio import transcribe
    other = "Z:/x.mp3" if os.name == "nt" else "/x.mp3"
    assert transcribe.resolve(str(tmp_path), other) is None
