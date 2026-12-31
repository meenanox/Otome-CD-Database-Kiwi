"""core/jobs.py: one list for all background work, so the Activity panel and the restart warning miss none of it."""
import glob
import os
import re
import sys
import threading
import time

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "src"))
import app  # noqa: E402
from audio import convert, dictionary, jiten, summarize, transcribe  # noqa: E402
from core import activity, db, jobs, tag_suggest, uploads, zip_export  # noqa: E402

SOURCES = [p for d in (".", "src/audio", "src/core", "src/importers", "src/meta", "src/scanning") for p in glob.glob(os.path.join(ROOT, d, "*.py"))]


def source(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


@pytest.fixture(autouse=True)
def clean(tmp_path, monkeypatch):
    monkeypatch.setattr(activity, "PATH", str(tmp_path / "activity.json"))
    monkeypatch.setattr(activity, "_log", [])
    jobs._all.clear()
    yield
    jobs._all.clear()


def ended(job):
    for _ in range(500):
        if "finished" in job:
            return job
        time.sleep(0.01)
    raise AssertionError(f"still going: {job}")


def busy():
    return app.Handler.api_get(None, "/api/app/status", {})["busy"]


def while_running(monkeypatch, start, module, name, result=None):
    """Start a job whose slow part waits; returns (what Activity shows meanwhile, the job, its line in the log)."""
    go, there = threading.Event(), threading.Event()

    def slow(*a, **k):
        there.set()
        assert go.wait(10)
        return result(*a, **k) if callable(result) else result
    monkeypatch.setattr(module, name, slow)
    try:
        start()
        assert there.wait(10)
        (shown,), n = activity.feed()["running"], busy()
    finally:
        go.set()
    job = ended(jobs.of()[-1])
    activity._sweep()
    assert n == 1 and busy() == 0
    return shown, job, activity.feed()["log"][0]


# ---------------------------------------------------------------- what the restart warning used to miss

def test_an_upload_is_seen_and_its_key_stays_out_of_the_log(tmp_path, monkeypatch):
    f = tmp_path / "CD.zip"
    f.write_bytes(b"x" * 2_000_000)
    monkeypatch.setattr(uploads, "SETTINGS_PATH", str(tmp_path / "uploads.json"))
    uploads.save_settings({"sendnow": "secret-key-123"})
    monkeypatch.setattr(uploads, "RUN", {"sendnow": lambda *a: uploads._zip_waits(*a)})

    def fails(*a):
        raise uploads.requests.HTTPError("404 for url: https://send.now/api/x?key=secret-key-123")
    shown, job, line = while_running(monkeypatch, lambda: uploads.start("sendnow", str(f)), *_attr(uploads, "_zip_waits"), fails)
    assert shown["title"] == "Uploading CD.zip to Send.now" and shown["pct"] == 0 and shown["can_cancel"]
    assert job["state"] == line["state"] == "error" and "404" in line["detail"]
    assert line["title"] == "Uploading CD.zip to Send.now"      # it failed, so it never was "Uploaded"
    assert "secret-key-123" not in job["error"] + source(activity.PATH)


def _attr(module, name):
    """A made-up function for while_running to replace."""
    if not hasattr(module, name):
        setattr(module, name, None)
    return module, name


def test_a_zip_is_seen(tmp_path, monkeypatch):
    (tmp_path / "cd").mkdir()
    (tmp_path / "cd" / "01.mp3").write_bytes(os.urandom(3 << 20))
    cd_id = db.insert_cd({"title": "Zipped", "audio_dir": str(tmp_path / "cd")})
    monkeypatch.setattr(zip_export, "seven_zip", lambda: None)
    shown, job, line = while_running(monkeypatch, lambda: zip_export.start(cd_id, str(tmp_path / "cd"), "custom", custom="Mine"),
                                     zip_export, "_zip_stdlib", zip_export._zip_stdlib)
    assert shown["title"] == "Making a zip: Mine.zip" and shown["cd_id"] == cd_id and shown["detail"] == "zipping"
    assert line["title"] == "Made a zip: Mine.zip" and line["state"] == "done" and line["detail"] == "1 file · 3 MB"


def test_summaries_tag_suggestions_and_installs_are_seen(tmp_path, monkeypatch):
    cd = {"id": 5, "title": "Honey jam", "audio_dir": str(tmp_path)}
    monkeypatch.setattr(summarize.transcribe, "scan", lambda *a: [{"path": "01.mp3", "transcript": True, "alt_mix": False}])
    shown, _, line = while_running(monkeypatch, lambda: summarize.start(cd, {"model": "m", "base_url": "http://127.0.0.1:1"}),
                                   summarize, "summarize_track", {"track": 1, "summary": "s"})
    assert shown["title"] == "Summarising tracks: Honey jam" and shown["detail"] == "01.mp3"
    assert line["title"] == "Summarised tracks: Honey jam" and line["detail"] == "1/1 track"

    monkeypatch.setattr(tag_suggest, "usable", lambda ctx: True)
    shown, _, line = while_running(monkeypatch, lambda: tag_suggest.start(cd), tag_suggest, "keyword_pass", [])
    assert shown["title"] == "Looking for tags: Honey jam" and line["title"] == "Suggested tags: Honey jam"

    shown, _, line = while_running(monkeypatch, lambda: dictionary.start_install("jitendex"), dictionary, "_download",
                                   lambda *a: (_ for _ in ()).throw(OSError("offline")))
    assert shown["title"].startswith("Installing Jitendex") and shown["detail"] == "Starting…"
    assert line["state"] == "error" and line["detail"] == "offline"
    assert dictionary.active_job("jitendex")["error"] == "offline" and dictionary.active_job() is None

    monkeypatch.setattr(transcribe, "_is_downloaded", lambda repo: False)
    monkeypatch.setattr(transcribe, "_remote_size", lambda *a: 2 << 30)
    shown, _, line = while_running(monkeypatch, lambda: transcribe.install("large-v3"), transcribe, "download")
    assert shown["title"].startswith("Downloading the Whisper model") and shown["pct"] == 0
    assert line["title"].startswith("Downloaded the Whisper model") and line["detail"] == "2.0 GB"


# ---------------------------------------------------------------- the list itself

def test_every_job_is_made_in_the_list_and_has_words_for_the_panel():
    kinds = set()
    for path in SOURCES:
        text = source(path)
        if os.path.basename(path) == "jobs.py":
            continue
        kinds |= set(re.findall(r'jobs\.new\(\s*"([\w-]+)"', text))
        assert not re.search(r"\b_jobs\s*=|_state\s*=\s*\{\"job\"|\"state\": \"(running|queued)\"", text), f"{path} keeps a job of its own"
        if os.path.basename(path) != "tokuten.py":      # it fetches a few covers for a page that is already open
            assert "Thread(target=run," not in text, f"{path}: use jobs.launch"
    kinds = {k for k in kinds if k != "jiten-"} | set(jiten.KINDS)
    assert len(kinds) >= 19, kinds
    for kind in kinds:
        job = jobs.new(kind, total=0, done=0)
        assert activity.describe(job)[1] != kind.replace("-", " ").replace("_", " ").capitalize(), kind


@pytest.mark.filterwarnings("ignore::pytest.PytestUnhandledThreadExceptionWarning")
def test_a_job_that_breaks_off_does_not_run_forever():
    def breaks():
        raise KeyError("gone")
    a, b, c = jobs.new("import"), jobs.new("import"), jobs.new("import")
    jobs.launch(a, breaks)
    jobs.launch(b, lambda: None)                        # ends without a word
    jobs.launch(c, lambda: c.update(state="done"))
    assert ended(a)["state"] == "error" and "gone" in a["error"]
    assert ended(b)["state"] == "error" and b["error"]
    assert ended(c)["state"] == "done" and c["error"] is None
    assert not jobs.running()


def test_looking_jobs_up():
    a = jobs.new("transcribe", "queued", cd_id=1, _remaining=["01"])
    b = jobs.new("transcribe", cd_id=2)
    c = jobs.new("subtrans", cd_id=1)
    assert jobs.active("transcribe") is a and jobs.active("transcribe", 2) is b and jobs.latest(("transcribe", "subtrans"), 1) is c
    assert jobs.get(a["id"], "subtrans") is None and jobs.get(None) is None and jobs.view(None) is None
    assert "_remaining" not in jobs.view(a) and app.Handler.api_get(None, f"/api/jobs/{a['id']}", {}) == jobs.view(a)
    a["state"] = "done"
    assert jobs.active("transcribe") is b and jobs.active("transcribe", 1) is None and jobs.latest("transcribe", 1) is a


def test_stopping():
    called = []
    a = jobs.new("zip_export", cancel=False, _stop=lambda: called.append(1))
    assert not jobs.cancel(jobs.new("scan-add")["id"]) and not jobs.cancel("nope")
    assert jobs.cancel(a["id"]) and a["cancel"] and called == [1]
    a["state"] = "cancelled"
    assert not jobs.cancel(a["id"])
    uploads.cancel(jobs.new("scan", cancel=False)["id"])        # another kind's job isn't this button's
    assert jobs.latest("scan")["cancel"] is False


def test_two_quick_presses_start_one_conversion(monkeypatch):
    """Planning looks at every file; a second press meanwhile used to start a second job on the same files."""
    monkeypatch.setattr(convert, "_ffmpeg", lambda: ("ffmpeg", "ffprobe"))
    pl = {"items": [], "root": "x", "mode": "flac", "preset": "flac", "target": "replace", "out_dir": None, "originals_dir": None}
    monkeypatch.setattr(convert, "plan", lambda *a: (jobs.new("convert"), pl)[1])
    with pytest.raises(convert.ConvertError, match="already running"):
        convert.start("x", "flac")
    assert len(jobs.of("convert")) == 1


def test_a_cd_transcribed_while_the_ratings_are_finishing_is_rated_too(monkeypatch):
    rated = []
    monkeypatch.setattr(jiten, "has_key", lambda: True)
    monkeypatch.setattr(jiten, "parser_version", lambda: 1)
    monkeypatch.setattr(jiten.db, "get_cd", lambda i: {"id": i, "title": f"CD {i}"})
    monkeypatch.setattr(jiten, "rate_cd", lambda cd, parser: rated.append(cd["id"]))
    monkeypatch.setattr(jiten, "refresh_states", lambda **k: None)
    monkeypatch.setattr(jiten, "rescore_all", lambda: jiten.after_transcribe(2) if rated == [1] else None)
    monkeypatch.setattr(jiten, "ratings", lambda: {})
    monkeypatch.setattr(jiten, "_write", lambda s: None)
    jiten.after_transcribe(1)
    first = jobs.latest(jiten.KINDS)
    ended(first)
    ended(jobs.latest(jiten.KINDS))
    assert rated == [1, 2] and len(jobs.of(jiten.KINDS)) == 2
    assert jiten.view_job()["kind"] == "rate" and jiten.view_job()["state"] == "done"
