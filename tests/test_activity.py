"""Activity log: finished jobs are written once, running ones are read live, and the log survives a reload."""
import os, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))
from core import db
d = tempfile.mkdtemp()
db.DATA_DIR, db.COVERS_DIR, db.DB_PATH = d, d + "/covers", d + "/c.db"
from core import activity
from core import jobs
activity.PATH = os.path.join(d, "activity.json")

job = {"id": "t1", "kind": "transcribe", "cd_id": 7, "title": "Honey jam", "state": "running", "model": "large-v3",
       "total": 3, "done": 1, "track": "01.mp3", "results": [{"ok": True}], "started": 100.0}
jobs._all["t1"] = job
jobs._all["i1"] = {"id": "i1", "kind": "import", "state": "done", "total": 2, "done": 2,
                       "results": [{"action": "added"}, {"action": "updated"}]}

activity._sweep()
feed = activity.feed()
assert [e["id"] for e in feed["running"]] == ["t1"], feed
assert feed["running"][0]["detail"] == "01.mp3" and feed["running"][0]["done"] == 1
assert [e["title"] for e in feed["log"]] == ["Imported 2 CDs"], feed["log"]
assert feed["log"][0]["detail"] == "1 added · 1 updated"

job.update(state="done", done=3, results=[{"ok": True}] * 2 + [{"ok": False}], finished=200.0)
activity._sweep()
activity._sweep()                                   # written once, not on every pass
log = activity.feed()["log"]
assert [e["id"] for e in log] == ["t1", "i1"], log
assert log[0]["title"] == "Transcribed Honey jam" and log[0]["detail"] == "2/3 tracks · large-v3"
assert log[0]["cd_id"] == 7 and log[0]["finished"] == 200.0
assert not activity.feed()["running"]

activity.record("delete", "Deleted a CD", "Old CD")
activity._log.clear()
activity._load()
assert [e["title"] for e in activity.feed()["log"]] == ["Deleted a CD", "Transcribed Honey jam", "Imported 2 CDs"]

activity.clear()
assert activity.feed()["log"] == []
print("ok")

# the ✕ in the panel: only running jobs whose worker checks a cancel flag can be stopped
jobs._all["t2"] = {"id": "t2", "kind": "transcribe", "title": "Stop me", "state": "running", "cancel": False,
                          "total": 2, "done": 0, "results": []}
jobs._all["i2"] = {"id": "i2", "kind": "import", "state": "running", "total": 1, "done": 0, "results": []}   # no cancel flag
run = {e["id"]: e for e in activity.feed()["running"]}
assert run["t2"]["can_cancel"] and not run["t2"]["stopping"] and not run["i2"]["can_cancel"]
assert jobs.cancel("t2") and jobs._all["t2"]["cancel"] is True
assert {e["id"]: e for e in activity.feed()["running"]}["t2"]["stopping"]
assert not jobs.cancel("i2") and not jobs.cancel("t1") and not jobs.cancel("nope")
