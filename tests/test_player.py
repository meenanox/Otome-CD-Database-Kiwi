"""Player tab helpers: subtitle text decoding, audio content types, and /media paths."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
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
