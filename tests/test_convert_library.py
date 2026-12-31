"""Convert audio > Scan imported: which CDs still have WAVs, and the batch job over several CD folders."""
import os
import subprocess
import sys
import time

import pytest

from audio import convert, optional_tools

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@pytest.fixture(autouse=True)
def _logs_apart(tmp_path_factory, monkeypatch):
    monkeypatch.setattr(convert, "LOG_DIR", str(tmp_path_factory.mktemp("logs")))


def test_logs_go_to_the_running_library(tmp_path):
    """A second library (OTOME_DATA_DIR) once wrote its logs into the main one's data folder."""
    out = subprocess.run([sys.executable, "-c", "import sys; sys.path.insert(0, 'src'); from audio import convert; print(convert.LOG_DIR)"],
                         cwd=ROOT, check=True,
                         capture_output=True, text=True, env={**os.environ, "OTOME_DATA_DIR": str(tmp_path)}).stdout
    assert out.strip() == str(tmp_path / "convert_logs")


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


def test_library_targets_only_the_chosen_cds(tmp_path):
    for n in "ABC":
        (tmp_path / n).mkdir()
    cds = [{"id": 1, "title": "A", "audio_dir": str(tmp_path / "A")},
           {"id": 2, "title": "B", "audio_dir": str(tmp_path / "B")},
           {"id": 3, "title": "C", "local_path": str(tmp_path / "C")},
           {"id": 4, "title": "Gone", "audio_dir": str(tmp_path / "gone")}]
    out = convert.library_targets(cds, [3, "1", 4, 99])
    assert [(c["id"], c["title"]) for c in out] == [(1, "A"), (3, "C")]
    assert out[1]["folder"] == os.path.abspath(str(tmp_path / "C"))
    assert convert.library_targets(cds, None) == [] and convert.library_targets(cds, []) == []


@pytest.mark.skipif(not optional_tools.find("ffmpeg"), reason="needs FFmpeg")
def test_start_library_only_touches_the_selected_cds(tmp_path):
    for n in "ABC":
        _wav(str(tmp_path / n / "01.wav"))
    cds = [{"id": i, "title": n, "audio_dir": str(tmp_path / n)} for i, n in enumerate("ABC", 1)]
    job = convert.start_library(convert.library_targets(cds, [1, 3]), originals="keep")
    for _ in range(300):
        if job["state"] != "running":
            break
        time.sleep(0.1)
    assert job["state"] == "done" and job["converted"] == 2 and job["cds"] == [1, 3]
    assert (tmp_path / "A" / "01.flac").exists() and (tmp_path / "C" / "01.flac").exists()
    assert sorted(os.listdir(tmp_path / "B")) == ["01.wav"]            # not chosen: untouched
    assert (tmp_path / "A" / "01.wav").exists()                         # originals="keep"
    assert not (tmp_path / "B (converted originals)").exists()


@pytest.mark.skipif(not optional_tools.find("ffmpeg"), reason="needs FFmpeg")
def test_start_library_zips_each_cds_originals_beside_it(tmp_path):
    for n in "AB":
        _wav(str(tmp_path / n / "01.wav"))
    job = convert.start_library([{"id": 1, "title": "A", "folder": str(tmp_path / "A")},
                                 {"id": 2, "title": "B", "folder": str(tmp_path / "B")}], originals="zip")
    for _ in range(300):
        if job["state"] != "running":
            break
        time.sleep(0.1)
    assert job["state"] == "done" and job["converted"] == 2, job["problems"]
    assert sorted(job["zips"]) == [str(tmp_path / "A (converted originals).zip"), str(tmp_path / "B (converted originals).zip")]
    assert sorted(os.listdir(tmp_path)) == ["A", "A (converted originals).zip", "B", "B (converted originals).zip"]
    assert sorted(os.listdir(tmp_path / "A")) == ["01.flac"]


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
