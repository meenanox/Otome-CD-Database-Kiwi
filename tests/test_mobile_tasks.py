"""Phone-started PC tasks (core/mobile_tasks.py): job views, starts, cancellation and the
remembered translation setup that phone-started Translate uses."""
import json
import sys
import os

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "src"))

from audio import subtrans, transcribe  # noqa: E402
from core import db, mobile_tasks  # noqa: E402


def job(kind="transcribe", **values):
    out = {"id": "job-1", "kind": kind, "cd_id": 4, "title": "Midnight Tea Party", "state": "queued",
           "done": 0, "total": 3, "track": None, "track_progress": 0, "results": [],
           "error": None, "cancel": False, "started": 100.0}
    out.update(values)
    return out


@pytest.fixture(autouse=True)
def remember(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DATA_DIR", str(tmp_path))
    monkeypatch.setattr(transcribe, "get_settings", lambda: {"model": "large-v2"})
    monkeypatch.setattr(transcribe, "is_installed", lambda key: True)
    monkeypatch.setattr(transcribe, "MODELS", {"large-v2": {"name": "Whisper large-v2"}})
    yield


def test_status_lists_live_first_then_recent_and_hides_the_api_key(monkeypatch):
    running = job("transcribe", id="tx-live", state="running", started=200.0, done=1)
    queued = job("subtrans", id="tr-live", state="queued", started=100.0, engine="Local LLM (local-model)")
    done = job("transcribe", id="tx-done", state="done", started=50.0, finished=150.0, results=[{"ok": True}, {"ok": False}])
    failed = job("subtrans", id="tr-failed", state="error", started=60.0, finished=300.0, error="server down")
    monkeypatch.setattr(transcribe, "jobs", lambda limit=12: [done, running])
    monkeypatch.setattr(subtrans, "jobs", lambda limit=12: [queued, failed])
    mobile_tasks.remember_translate("llm", {"base_url": "http://127.0.0.1:1234/v1", "model": "local-model",
                                            "api_key": "super-secret"})

    out = mobile_tasks.status()

    assert [j["id"] for j in out["jobs"]] == ["tr-live", "tx-live", "tr-failed", "tx-done"]
    assert out["jobs"][0]["task"] == "translate" and out["jobs"][1]["task"] == "transcribe"
    assert (out["jobs"][3]["ok"], out["jobs"][3]["failed"]) == (1, 1)
    assert out["translate"] == {"ready": True, "label": "Local LLM (local-model)"}
    assert out["transcribe"] == {"ready": True, "label": "Whisper large-v2"}
    assert "super-secret" not in json.dumps(out)


def test_status_says_translate_needs_a_pc_run_first(monkeypatch):
    monkeypatch.setattr(transcribe, "jobs", lambda limit=12: [])
    monkeypatch.setattr(subtrans, "jobs", lambda limit=12: [])
    out = mobile_tasks.status()
    assert out["jobs"] == []
    assert out["translate"]["ready"] is False and "once" in out["translate"]["hint"].lower()


def test_start_transcribe_and_translate_use_the_pc_defaults(monkeypatch):
    cd = {"id": 4, "title": "Midnight Tea Party", "audio_dir": "D:/audio/tea"}
    monkeypatch.setattr(db, "get_cd", lambda cd_id: cd if cd_id == 4 else None)
    seen = {}

    def tx_start(album):
        seen["transcribe"] = album
        return job()

    def tr_start(album, engine, opts, **kw):
        seen["translate"] = (album, engine, opts, kw)
        return job("subtrans", state="queued", engine="Local LLM (local-model)")

    monkeypatch.setattr(transcribe, "start", tx_start)
    monkeypatch.setattr(subtrans, "start", tr_start)
    mobile_tasks.remember_translate("llm", {"base_url": "http://127.0.0.1:1234/v1", "model": "local-model"})

    tx = mobile_tasks.start(4, "transcribe")
    tr = mobile_tasks.start(4, "translate")

    assert tx["job"]["task"] == "transcribe" and seen["transcribe"] is cd
    album, engine, opts, kw = seen["translate"]
    assert album is cd and engine == "llm" and opts == {"base_url": "http://127.0.0.1:1234/v1", "model": "local-model"}
    assert kw == {"force": False, "learn": True, "mine": True, "transcribe_first": True}
    assert tr["job"]["task"] == "translate" and tr["job"]["state"] == "queued"


def test_start_refuses_what_cannot_run(monkeypatch):
    monkeypatch.setattr(db, "get_cd", lambda cd_id: {"id": 4, "title": "No folder"} if cd_id == 4 else None)
    with pytest.raises(ValueError, match="audio folder"):
        mobile_tasks.start(4, "transcribe")
    with pytest.raises(ValueError, match="isn't in the PC's library"):
        mobile_tasks.start(9, "transcribe")
    monkeypatch.setattr(db, "get_cd", lambda cd_id: {"id": 4, "title": "No folder", "audio_dir": "D:/audio"})
    with pytest.raises(ValueError, match="Translate something on the PC once"):
        mobile_tasks.start(4, "translate")
    with pytest.raises(ValueError, match="Unknown task"):
        mobile_tasks.start(4, "rewrite")


def test_cancel_marks_a_live_job_and_refuses_a_finished_one(monkeypatch):
    live = job()
    monkeypatch.setattr(transcribe, "get_job", lambda job_id: live if job_id == "job-1" else None)
    monkeypatch.setattr(subtrans, "get_job", lambda job_id: None)
    out = mobile_tasks.cancel("job-1")
    assert live["cancel"] is True and out["ok"] is True
    live.update(state="done")
    with pytest.raises(ValueError, match="already finished"):
        mobile_tasks.cancel("job-1")
    with pytest.raises(ValueError, match="isn't on the PC"):
        mobile_tasks.cancel("missing")


def test_candidates_are_only_cds_with_audio_sorted_by_title(monkeypatch):
    monkeypatch.setattr(db, "list_cds", lambda: [
        {"id": 1, "title": "Zeta", "audio_dir": "D:/z"},
        {"id": 2, "title": "No audio", "audio_dir": None},
        {"id": 3, "title": "Alpha", "series": "Tea", "catalog_no": "TEA-1", "audio_dir": "D:/a"},
    ])
    assert mobile_tasks.candidates() == {"cds": [
        {"id": 3, "title": "Alpha", "series": "Tea", "catalog_no": "TEA-1"},
        {"id": 1, "title": "Zeta", "series": "", "catalog_no": ""},
    ]}
