"""Background work: the one list of everything the app is doing, and has done since it started.

A job is a plain dict that the page reads as it is. Make one with new() and run it with launch(). The Activity
panel, the restart warning and /api/jobs/<id> all read this list, so a job made this way is seen by all three; a
module that starts a thread of its own is seen by none of them.

Every job has id, kind, state, started and error, and finished once it ended. The panel (core/activity.py) also
understands title, cd_id, done + total or pct, phase / current / track / step, and results. A job with "cancel"
in it can be stopped: its worker looks at that flag. Names that start with "_" never leave the server; "_stop" is
called when the job is asked to stop, for a worker that is waiting on something and can't look.
"""
import threading
import time
import uuid

LIVE = ("queued", "running")

lock = threading.RLock()        # hold it to look for a running job and make a new one as one step
_all = {}                       # id -> job, oldest first


def new(kind, state="running", **fields):
    """Make a job and put it on the list."""
    job = {"id": uuid.uuid4().hex[:12], "kind": kind, "state": state, "started": time.time(), "error": None, **fields}
    with lock:
        _all[job["id"]] = job
    return job


def launch(job, work):
    """Run work() in the background. However it ends, the job is over afterwards: one that broke off without
    saying so counts as failed instead of running forever."""
    def run():
        try:
            work()
        except Exception as e:
            if live(job):
                job.update(state="error", error=f"{type(e).__name__}: {e}")
            raise                       # so the console shows where
        finally:
            if live(job):
                job.update(state="error", error="It stopped before it was done.")
            job.setdefault("finished", time.time())

    threading.Thread(target=run, daemon=True).start()


def live(job):
    return job.get("state") in LIVE


def of(kind=None, cd_id=None):
    """The jobs of a kind (or of several, or all), oldest first; cd_id: only that CD's."""
    kinds = (kind,) if isinstance(kind, str) else kind
    with lock:
        return [j for j in _all.values() if (kinds is None or j["kind"] in kinds)
                and (cd_id is None or j.get("cd_id") == cd_id)]


def running():
    return [j for j in of() if live(j)]


def active(kind, cd_id=None):
    """The first job of this kind that is queued or running, or None."""
    return next((j for j in of(kind, cd_id) if live(j)), None)


def latest(kind, cd_id=None):
    """The newest job of this kind, finished or not, or None."""
    found = of(kind, cd_id)
    return found[-1] if found else None


def get(job_id, kind=None):
    job = _all.get(job_id or "")
    return job if job and (kind is None or job["kind"] == kind) else None


def view(job):
    """A job as the page may see it."""
    return {k: v for k, v in job.items() if not k.startswith("_")} if job else None


def cancel(job_id):
    """Ask a job to stop; its worker winds down. False when it has ended or can't be stopped."""
    job = get(job_id)
    if not job or not live(job) or "cancel" not in job:
        return False
    job["cancel"] = True
    if job.get("_stop"):
        job["_stop"]()
    return True
