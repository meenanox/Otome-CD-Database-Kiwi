"""PC tasks the phone can start and watch (docs/specs/2026-12-28-mobile-pc-command-design.md).

The phone is only a remote control: transcription and translation keep their own queues in
audio/transcribe.py and audio/subtrans.py, and run on the PC whether or not the phone stays
connected. This module gives the phone one small view of those jobs, the CDs that can be
started, and the translation setup last used on the PC (engine + options, including a key,
which is never sent back to the phone).
"""
import json
import os
import threading

from core import db

LIVE = ("queued", "running")
MAX_JOBS = 20           # live jobs plus this many recent finished ones
TRANSLATE_FILE = "mobile_translate.json"
_TRANSLATE_KEYS = ("api_key", "base_url", "model")
_lock = threading.Lock()


def _translate_path():
    return os.path.join(db.DATA_DIR, TRANSLATE_FILE)


def _task_of(job):
    return "translate" if job.get("kind") == "subtrans" else "transcribe"


def _ok_count(job):
    return sum(1 for r in job.get("results") or [] if r.get("ok"))


def _view(job):
    results = job.get("results") or []
    ok = _ok_count(job)
    return {"id": job.get("id"), "task": _task_of(job), "cd_id": job.get("cd_id"),
            "title": job.get("title") or "", "state": job.get("state"),
            "done": job.get("done") or 0, "total": job.get("total") or 0,
            "track": job.get("track"), "track_progress": job.get("track_progress") or 0,
            "phase": job.get("phase"), "error": job.get("error"),
            "engine": job.get("engine"), "ok": ok, "failed": len(results) - ok,
            "started": job.get("started"), "finished": job.get("finished")}


def status():
    """Live PC jobs first (oldest first), then recently finished ones (newest first), plus what can run."""
    from audio import subtrans, transcribe
    jobs = list(transcribe.jobs(MAX_JOBS)) + list(subtrans.jobs(MAX_JOBS))
    live = sorted((j for j in jobs if j.get("state") in LIVE), key=lambda j: j.get("started") or 0)
    done = sorted((j for j in jobs if j.get("state") not in LIVE),
                  key=lambda j: j.get("finished") or j.get("started") or 0, reverse=True)
    settings = transcribe.get_settings()
    model = settings["model"]
    translation = translate_settings()
    return {"jobs": [_view(j) for j in (live + done)[:MAX_JOBS]],
            "transcribe": {"ready": transcribe.is_installed(model),
                           "label": transcribe.MODELS.get(model, {}).get("name") or model},
            "translate": _translate_status(translation)}


def _translate_status(settings):
    if not settings:
        return {"ready": False, "label": "",
                "hint": "Translate something on the PC once, so the phone knows which engine and model to use."}
    from audio import translate
    return {"ready": True, "label": translate.engine_name(settings["engine"], settings["opts"])}


def translate_settings():
    """The last translation setup used on the PC, or None. Nothing about it is sent to the phone but a label."""
    try:
        with open(_translate_path(), encoding="utf-8") as f:
            saved = json.load(f)
    except (OSError, ValueError):
        return None
    engine = saved.get("engine") or "auto"
    opts = {k: v for k, v in (saved.get("opts") or {}).items() if k in _TRANSLATE_KEYS and v}
    if engine == "llm" and not (opts.get("base_url") and opts.get("model")):
        return None
    return {"engine": engine, "opts": opts}


def remember_translate(engine, opts):
    """Called after the PC starts a translation, so phone-started jobs use the same engine and model."""
    saved = {"engine": engine or "auto", "opts": {k: v for k, v in (opts or {}).items()
                                                 if k in _TRANSLATE_KEYS and v}}
    try:
        os.makedirs(db.DATA_DIR, exist_ok=True)
        with _lock:
            path = _translate_path()
            tmp = path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(saved, f, ensure_ascii=False)
            os.replace(tmp, path)
    except OSError:
        pass            # remembering is a convenience; the translation itself already started


def candidates():
    """CDs whose audio folder is linked on the PC: the only ones a phone command can start."""
    cds = [{"id": c["id"], "title": c.get("title") or "", "series": c.get("series") or "",
            "catalog_no": c.get("catalog_no") or ""}
           for c in db.list_cds() if c.get("audio_dir")]
    cds.sort(key=lambda c: (c["title"].casefold(), c["id"]))
    return {"cds": cds}


def start(cd_id, task):
    """Start filling in a CD's missing subtitles, or its missing English translation."""
    from audio import subtrans, transcribe
    try:
        cd = db.get_cd(int(cd_id))
    except (TypeError, ValueError):
        cd = None
    if not cd:
        raise ValueError("That CD isn't in the PC's library any more")
    if not cd.get("audio_dir"):
        raise ValueError("Link this CD's audio folder on the PC first.")
    if task == "transcribe":
        return {"job": _view(transcribe.start(cd))}
    if task == "translate":
        settings = translate_settings()
        if not settings:
            raise ValueError("Translate something on the PC once, so the phone knows which engine and model to use.")
        job = subtrans.start(cd, settings["engine"], settings["opts"], force=False, learn=True,
                             mine=True, transcribe_first=True)
        return {"job": _view(job)}
    raise ValueError("Unknown task")


def cancel(job_id):
    """Ask a queued/running transcribe or translate job to stop."""
    from audio import subtrans, transcribe
    job = transcribe.get_job(job_id) or subtrans.get_job(job_id)
    if job is None:
        raise ValueError("That task isn't on the PC any more")
    if job.get("state") not in LIVE:
        raise ValueError("That task has already finished.")
    job["cancel"] = True
    return {"ok": True, "job": _view(job)}
