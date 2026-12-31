"""Check rukoji.com for releases posted or edited since the last check.

The checkpoint is rukoji's own `modified` time of the newest post seen (the site's clock, so no
timezone guessing), kept in data/rukoji_updates.json. It moves forward when the preview is
imported, or straight away when there was nothing to import, so closing the preview without
importing shows the same releases next time.
"""
import json
import os
import threading
from datetime import datetime, timedelta

from core import db, library

FIRST_CHECK_DAYS = 30
_lock = threading.Lock()

# order in the preview: what you're most likely to want first
GROUPS = ("in_your_series", "updated", "new_series", "in_library")
GROUP_LABELS = {"in_your_series": "New in a series you have", "updated": "Edited since you imported them",
                "new_series": "Not in a series you have (unticked)", "in_library": "Already up to date"}


def state_file():
    return os.path.join(db.DATA_DIR, "rukoji_updates.json")


def _read():
    try:
        with open(state_file(), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def _write(state):
    with _lock:
        path = state_file()
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path + ".tmp", "w", encoding="utf-8") as f:
            json.dump(state, f, indent=1)
        os.replace(path + ".tmp", path)


def status():
    st = _read()
    default = (datetime.now() - timedelta(days=FIRST_CHECK_DAYS)).strftime("%Y-%m-%dT00:00:00")
    return {"since": st.get("since") or default, "first": not st.get("since"),
            "checked_at": st.get("checked_at")}


def save_checkpoint(since):
    if since:
        _write({**_read(), "since": since, "checked_at": datetime.now().isoformat(timespec="seconds")})


def _norm(s):
    return " ".join((s or "").lower().split())


def library_series():
    rows = db.db().execute("SELECT DISTINCT series, series_jp FROM cds").fetchall()
    return {_norm(v) for r in rows for v in r if v}


def group_of(item, have):
    if item["status"] == "in_library":
        return "in_library"
    if item["status"] == "changed":
        return "updated"
    r = item["record"]
    if {_norm(r.get("series")), _norm(r.get("series_jp"))} & have:
        return "in_your_series"
    return "new_series"      # a new post, or an old one just edited, either way nothing you collect yet


def check(src, since=None):
    """Preview of rukoji releases changed after `since` (default: the saved checkpoint)."""
    since = (since or status()["since"]).strip()
    if len(since) == 10:                 # a plain date from the date picker
        since += "T00:00:00"
    res = src.changed_since(since)
    p = library.make_preview(None, res["records"], kind="updates")
    have = library_series()
    for it in p["items"]:
        it["group"] = group_of(it, have)
        if it["group"] == "new_series":
            it["untick"] = True          # a whole new series is your call, not a default
    p["items"].sort(key=lambda it: GROUPS.index(it["group"]))
    p["groups"] = {g: sum(1 for it in p["items"] if it["group"] == g) for g in GROUPS}
    p["group_labels"] = GROUP_LABELS
    p["since"], p["newest"] = since, res["newest"] or since
    p["skipped_posts"] = res["total"] - len(res["records"]) if not res["truncated"] else None
    p["truncated"] = res["truncated"]
    actionable = sum(1 for it in p["items"] if it["status"] in ("new", "changed"))
    if not actionable and not res["truncated"]:
        save_checkpoint(p["newest"])     # nothing to import, so this window is done
        p["checkpoint_saved"] = True
    else:
        library.on_import(p["preview_id"], lambda: save_checkpoint(p["newest"]))
    return p
