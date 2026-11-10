"""Convert audio > Scan imported: which CDs still have WAVs, and the batch job over several CD folders."""
import os
import time

import pytest

from audio import convert, optional_tools


def _wav(path, seconds=0.3):
    import array
    import wave
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(8000)
        w.writeframes(array.array("h", [(i * 37) % 2000 - 1000 for i in range(int(8000 * seconds))]).tobytes())


def test_scan_lists_cds_with_wavs_once(tmp_path):
    a, b, gone = tmp_path / "A", tmp_path / "B", tmp_path / "gone"
    _wav(str(a / "01.wav"))
    _wav(str(a / "Disc 2" / "01.wav"))
    (b).mkdir()
    (b / "01.flac").write_bytes(b"x")
    cds = [{"id": 1, "title": "A", "audio_dir": str(a)},
           {"id": 2, "title": "A again", "audio_dir": str(a)},          # same folder linked twice
           {"id": 3, "title": "A disc 2", "audio_dir": str(a / "Disc 2")},  # inside A: A covers it
           {"id": 4, "title": "B", "audio_dir": str(b)},                # no WAVs
           {"id": 5, "title": "Gone", "audio_dir": str(gone)},
           {"id": 6, "title": "Not linked"}]
    out = convert.scan_library(cds)
    assert [r["cd_id"] for r in out] == [1]
    assert out[0]["files"] == 2 and out[0]["bytes"] > 0


@pytest.mark.skipif(not optional_tools.find("ffmpeg"), reason="needs FFmpeg")
def test_start_library_converts_checks_and_replaces(tmp_path):
    a, b = tmp_path / "A", tmp_path / "B"
    _wav(str(a / "01.wav"))
    _wav(str(b / "sub" / "02.wav"))
    renamed = []
    job = convert.start_library([{"id": 1, "title": "A", "folder": str(a)}, {"id": 2, "title": "B", "folder": str(b)}],
                                on_converted=lambda *r: renamed.append(r))
    for _ in range(300):
        if job["state"] != "running":
            break
        time.sleep(0.1)
    assert job["state"] == "done" and job["converted"] == 2 and not job["failed"]
    assert (a / "01.flac").exists() and not (a / "01.wav").exists()
    assert (tmp_path / "A (converted originals)" / "01.wav").exists()
    assert (tmp_path / "B (converted originals)" / "sub" / "02.wav").exists()
    assert sorted(renamed) == [(1, "01.wav", "01.flac"), (2, os.path.join("sub", "02.wav"), os.path.join("sub", "02.flac"))]
