"""Tokuten (store bonus) tracker behind the Tokuten tab.

Every CD's ``bonuses`` list ([{store, items: [...]}], filled by importers or by
hand) is shown as one row per bonus item. For each row you can mark whether you
have it or want it, and link the library CD that holds its audio (a CD typed
"Tokuten (特典)", or one with 特典 / tokuten in its title), so a bonus can be
played from the Player. The marks live in their own table, so re-importing a CD
never wipes them; a bonus that disappears from its CD keeps its mark until it
comes back.
"""
import re

import db

STATUSES = ("have", "want", "")
TOKUTEN_RE = re.compile(r"特典|tokuten", re.I)

SCHEMA = """
CREATE TABLE IF NOT EXISTS bonus_status (
    cd_id         INTEGER NOT NULL REFERENCES cds(id) ON DELETE CASCADE,
    store         TEXT NOT NULL DEFAULT '',
    item          TEXT NOT NULL,
    status        TEXT NOT NULL DEFAULT '',     -- have | want | '' (not marked)
    tokuten_cd_id INTEGER REFERENCES cds(id) ON DELETE SET NULL,
    note          TEXT DEFAULT '',
    PRIMARY KEY (cd_id, store, item)
);
"""


def _con():
    con = db.db()
    con.executescript(SCHEMA)
    return con


def is_tokuten_cd(cd):
    return any(TOKUTEN_RE.search(s or "") for s in
               [cd.get("cd_type"), cd.get("title"), cd.get("title_jp"), cd.get("title_en"), *(cd.get("tags") or [])])


def listing():
    """Every bonus item in the library with its mark, plus the library's bonus CDs."""
    cds = db.list_cds()
    by_id = {c["id"]: c for c in cds}
    with db._lock:
        marks = {(r["cd_id"], r["store"], r["item"]): dict(r) for r in _con().execute("SELECT * FROM bonus_status")}
    rows, linked = [], set()
    for cd in cds:
        for b in cd.get("bonuses") or []:
            store = (b.get("store") or "").strip()
            for item in b.get("items") or []:
                item = str(item or "").strip()
                if not item:
                    continue
                m = marks.get((cd["id"], store, item), {})
                tk = by_id.get(m.get("tokuten_cd_id"))
                if tk:
                    linked.add(tk["id"])
                rows.append({
                    "cd_id": cd["id"], "cd_title": cd["title"], "cd_title_jp": cd.get("title_jp"),
                    "series": cd.get("series"), "cover_path": cd.get("cover_path"), "owned": cd.get("owned"),
                    "release_date": cd.get("release_date"), "store": store, "item": item,
                    "status": m.get("status") or "", "note": m.get("note") or "",
                    "tokuten_cd_id": tk["id"] if tk else None, "tokuten_title": tk["title"] if tk else None,
                    "tokuten_audio": bool(tk and (tk.get("audio_dir") or tk.get("local_path"))),
                })
    bonus_cds = [{"id": c["id"], "title": c["title"], "series": c.get("series"), "owned": c.get("owned"),
                  "audio": bool(c.get("audio_dir") or c.get("local_path")), "linked": c["id"] in linked}
                 for c in cds if is_tokuten_cd(c)]
    stores = {}
    for r in rows:
        stores[r["store"]] = stores.get(r["store"], 0) + 1
    return {"bonuses": rows, "bonus_cds": bonus_cds,
            "stores": sorted(stores.items(), key=lambda kv: (-kv[1], kv[0].lower())),
            "counts": {"total": len(rows), "have": sum(r["status"] == "have" for r in rows),
                       "want": sum(r["status"] == "want" for r in rows)}}


def set_mark(cd_id, store, item, status=None, tokuten_cd_id=False, note=None):
    """Update one bonus's mark; arguments left out keep their value (tokuten_cd_id=None unlinks)."""
    store, item = (store or "").strip(), (item or "").strip()
    if not item:
        raise ValueError("Which bonus?")
    if status is not None and status not in STATUSES:
        raise ValueError("Status must be have, want or empty.")
    with db._lock:
        con = _con()
        if not con.execute("SELECT 1 FROM cds WHERE id = ?", (cd_id,)).fetchone():
            raise ValueError("No such CD")
        if tokuten_cd_id not in (False, None) and not con.execute("SELECT 1 FROM cds WHERE id = ?", (tokuten_cd_id,)).fetchone():
            raise ValueError("The linked bonus CD isn't in the library.")
        con.execute("INSERT OR IGNORE INTO bonus_status(cd_id, store, item) VALUES (?, ?, ?)", (cd_id, store, item))
        sets, vals = [], []
        if status is not None:
            sets.append("status = ?"); vals.append(status)
        if tokuten_cd_id is not False:
            sets.append("tokuten_cd_id = ?"); vals.append(tokuten_cd_id)
        if note is not None:
            sets.append("note = ?"); vals.append(note)
        if sets:
            con.execute(f"UPDATE bonus_status SET {', '.join(sets)} WHERE cd_id = ? AND store = ? AND item = ?",
                        vals + [cd_id, store, item])
        con.commit()
        r = con.execute("SELECT * FROM bonus_status WHERE cd_id = ? AND store = ? AND item = ?",
                        (cd_id, store, item)).fetchone()
        return dict(r)
