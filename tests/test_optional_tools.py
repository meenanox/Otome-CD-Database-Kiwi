"""Optional tools: finding them, the status list, and FFmpeg copies for the player."""
import os, struct, sys, tempfile
import pytest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))
from audio import optional_tools as tools


def _wav(path, seconds=1, rate=8000):
    frames = b"\0\0" * rate * seconds
    with open(path, "wb") as f:
        f.write(b"RIFF" + struct.pack("<I", 36 + len(frames)) + b"WAVEfmt " + struct.pack("<IHHIIHH", 16, 1, 1, rate, rate * 2, 2, 16)
                + b"data" + struct.pack("<I", len(frames)) + frames)


def test_status_lists_every_tool():
    st = {s["key"]: s for s in tools.status()}
    assert set(st) == set(tools.TOOLS)
    assert {"name", "used_for", "installed", "path", "can_install"} <= set(st["ffmpeg"])


def test_finds_a_tool_in_the_app_folder(monkeypatch):
    d = tempfile.mkdtemp()
    exe = os.path.join(d, "ffmpeg" + (".exe" if os.name == "nt" else ""))
    open(exe, "wb").close()
    monkeypatch.setattr(tools, "BIN", d)
    monkeypatch.setattr(tools.shutil, "which", lambda name: None)
    monkeypatch.setenv("LOCALAPPDATA", tempfile.mkdtemp())     # no winget copy
    tools._found.clear()
    assert tools.find("ffmpeg") == exe
    tools._found.clear()


def test_missing_tool_is_reported(monkeypatch):
    monkeypatch.setattr(tools, "BIN", tempfile.mkdtemp())
    monkeypatch.setattr(tools.shutil, "which", lambda name: None)
    monkeypatch.setenv("LOCALAPPDATA", tempfile.mkdtemp())
    tools._found.clear()
    assert tools.find("ffmpeg") is None
    with pytest.raises(RuntimeError):
        tools.converted(__file__, tempfile.mkdtemp())
    tools._found.clear()


@pytest.mark.skipif(not tools.find("ffmpeg"), reason="FFmpeg isn't installed")
def test_converted_copy_is_made_once():
    d = tempfile.mkdtemp()
    src = os.path.join(d, "track.wav")
    _wav(src)
    cache = os.path.join(d, "cache")
    out, mime = tools.converted(src, cache)
    assert mime == "audio/flac" and out.endswith(".flac") and os.path.getsize(out) > 0
    stamp = os.path.getmtime(out)
    assert tools.converted(src, cache) == (out, mime) and os.path.getmtime(out) == stamp     # cached
    assert os.listdir(cache) == [os.path.basename(out)]                                     # no .part left


@pytest.mark.skipif(not tools.find("ffmpeg"), reason="FFmpeg isn't installed")
def test_a_file_whose_tag_hides_an_mp4_is_still_converted():
    """An .mp3 that is really AAC in MP4 (an ID3 tag glued on top) can't be read as MPEG, so the
    copy is made from the container the tag hides."""
    import subprocess
    d = tempfile.mkdtemp()
    real = os.path.join(d, "tone.m4a")
    subprocess.run([tools.find("ffmpeg"), "-v", "error", "-y", "-f", "lavfi", "-i", "sine=duration=1",
                    "-c:a", "aac", real], check=True)
    fake = os.path.join(d, "tone.mp3")
    with open(real, "rb") as f:
        payload = f.read()
    with open(fake, "wb") as f:                 # ID3v2.3 header claiming a 1000-byte body, then the MP4
        f.write(b"ID3\x03\x00\x00\x00\x00\x07\x68" + b"\x00" * 1000 + payload)
    out, mime = tools.converted(fake, os.path.join(d, "cache"))
    assert mime == "audio/mpeg" and out.endswith(".mp3") and os.path.getsize(out) > 0
