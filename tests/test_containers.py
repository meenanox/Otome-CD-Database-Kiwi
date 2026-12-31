"""audio/containers.py: reading an audio file whose name hides what it really holds.

Rips and downloaders sometimes leave an ID3 tag glued onto a container that is not MP3 at all
(an AAC-in-MP4 file named .mp3, the case that made a track fail to transcribe). These make the
tag/payload split, then check that both the decoder and FFmpeg use the real container.
"""
import os, subprocess, sys, tempfile
import pytest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))
from core import db
d = tempfile.mkdtemp()
db.DATA_DIR = d
from audio import containers, optional_tools, transcribe
transcribe.TRANSCRIPTS_DIR = os.path.join(d, "transcripts")

needs_ffmpeg = pytest.mark.skipif(not optional_tools.find("ffmpeg"), reason="FFmpeg isn't installed")


def tagged(payload, size=1000):
    """`payload` behind an ID3v2.3 tag whose body is `size` empty bytes."""
    header = b"ID3\x03\x00\x00" + bytes([(size >> 21) & 0x7F, (size >> 14) & 0x7F, (size >> 7) & 0x7F, size & 0x7F])
    return header + b"\x00" * size + payload


def test_the_tag_ends_where_its_header_says():
    assert containers.id3_end(tagged(b"")[:10]) == 10 + 1000
    assert containers.id3_end(tagged(b"", size=200000)[:10]) == 10 + 200000
    assert containers.id3_end(b"RIFF....") is None            # no tag at all
    assert containers.id3_end(b"") is None


def test_the_real_container_is_found_behind_the_tag(tmp_path):
    p = tmp_path / "x.mp3"
    p.write_bytes(tagged(b"\x00\x00\x00\x20ftypisom" + b"\x00" * 20))
    assert containers.payload(str(p)) == (10 + 1000, ".mp4")


def test_a_real_mp3_has_nothing_behind_its_tag(tmp_path):
    p = tmp_path / "x.mp3"
    p.write_bytes(tagged(b"\xff\xfb\x90\x00" + b"\x00" * 200))
    assert containers.payload(str(p)) is None


def test_a_file_without_a_tag_is_left_alone(tmp_path):
    p = tmp_path / "x.mp3"
    p.write_bytes(b"\xff\xfb\x90\x00" + b"\x00" * 200)
    assert containers.payload(str(p)) is None
    with containers.unwrap(str(p)) as src:
        assert src == str(p)


def test_unwrap_copies_the_payload_and_deletes_the_copy(tmp_path):
    body = b"\x00\x00\x00\x20ftypisom" + b"payload" * 50
    p = tmp_path / "x.mp3"
    p.write_bytes(tagged(body))
    with containers.unwrap(str(p)) as src:
        assert src != str(p)
        with open(src, "rb") as f:
            assert f.read() == body
        copied = src
    assert not os.path.exists(copied)


def _tone(path, seconds=1):
    subprocess.run([optional_tools.find("ffmpeg"), "-v", "error", "-y", "-f", "lavfi", "-i",
                    f"sine=frequency=440:duration={seconds}", "-c:a", "aac", path], check=True)


@needs_ffmpeg
def test_load_audio_reads_a_file_that_is_really_an_mp4(tmp_path):
    pytest.importorskip("av")                           # comes with Whisper, not with FFmpeg
    real = tmp_path / "tone.m4a"
    _tone(str(real))
    fake = tmp_path / "tone.mp3"
    fake.write_bytes(tagged(real.read_bytes()))
    with pytest.raises(ValueError):                     # as an MP3 it can't be decoded
        transcribe._pcm(str(fake))
    audio = transcribe.load_audio(str(fake))
    assert 0.9 < len(audio) / 16000 < 1.2               # the AAC payload, at Whisper's 16 kHz


def test_a_file_that_cannot_be_read_says_so_in_words(tmp_path):
    pytest.importorskip("av")
    bad = tmp_path / "damaged.mp3"
    bad.write_bytes(tagged(b"\x00" * 5000))
    with pytest.raises(ValueError) as e:
        transcribe.load_audio(str(bad))
    assert "damaged.mp3" in str(e.value) and "damaged" in str(e.value)
