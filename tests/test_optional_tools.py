"""Optional tools: finding them, the status list, and FFmpeg copies for the player."""
import os, struct, sys, tempfile
import pytest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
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
