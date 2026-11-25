"""Fix track names: file and folder names that are Japanese text read with the wrong code page.

A zip extracted without its UTF-8 flag leaves names like  πÇÉπâñπâ│…  (UTF-8 read as cp437) where the
real name is  【ブン…. Re-encoding with the code page it was read as gives the original back exactly, so the
repair is deterministic; the CD's catalogue tracklist is only used to say how sure we are.

Renaming a file also moves everything keyed on its path: the .srt beside it, the transcripts / summaries
kept in data/transcripts, listening history and resume position, and the cached Jiten parse.
"""
import os
import re
import unicodedata

from core import db
from audio import transcribe
from scanning import archives

CJK = re.compile(r"[぀-ヿ㐀-鿿＀-￯]")
KANA = re.compile(r"[぀-ヿ]")
_BAD = re.compile("[�\x00-\x1f]")
# code pages a UTF-8 / Shift-JIS name is typically misread as
_MISREAD = ("cp437", "cp1252", "latin-1")


def fix_name(name):
    """(repaired name, how) for a garbled file/folder name, or None when it looks fine."""
    if not name or name.isascii() or CJK.search(name):
        return None
    for src in _MISREAD:
        try:
            raw = name.encode(src)
        except UnicodeEncodeError:
            continue
        for enc in ("utf-8", "cp932"):
            try:
                fixed = raw.decode(enc)
            except UnicodeDecodeError:
                continue
            if enc == "cp932" and not (src == "cp437" and KANA.search(fixed)):
                continue        # Shift-JIS is a looser guess: only the Windows-zip case, and only with kana in it
            if fixed != name and CJK.search(fixed) and not _BAD.search(fixed):
                return unicodedata.normalize("NFC", fixed), enc
    return None


def _fixed(name):
    r = fix_name(name)
    return r[0] if r else name


def fix_rel(rel):
    """A relative path (either separator) with every garbled part repaired."""
    sep = "\\" if "\\" in rel else "/"
    return sep.join(_fixed(p) for p in rel.split(sep))


def _norm(s):
    return re.sub(r"[\W_]+", "", unicodedata.normalize("NFKC", str(s or "")).lower())


def _stem_title(name):
    stem = os.path.splitext(name)[0]
    return _norm(re.sub(r"^\s*(?:track\s*)?\d{1,3}[\s._\-)）]+", "", stem))


def _confirmed(fixed_name, titles):
    """The repaired name matches one of the catalogue's track titles (ignoring the track number)."""
    s = _stem_title(fixed_name)
    if len(s) < 2:
        return False
    return any(t and (t in s or s in t) for t in titles)


def _cds(cd_id=None):
    out = []
    for c in db.list_cds():
        if cd_id and c["id"] != cd_id:
            continue
        if not c.get("audio_dir"):
            continue
        base = archives.effective(c["audio_dir"])
        if os.path.isdir(base):
            out.append((c, base))
    return out


def _plan_cd(cd, base):
    titles = [_norm(t.get("title")) for t in (db.get_cd(cd["id"]).get("tracks") or [])]
    items, taken = [], set()
    for root, dirs, files in os.walk(base):
        for kind, names in (("file", files), ("folder", dirs)):
            for n in names:
                r = fix_name(n)
                if not r:
                    continue
                new, enc = r
                rel = os.path.relpath(os.path.join(root, n), base)
                key = os.path.normcase(os.path.join(root, new))
                clash = key in taken or os.path.exists(os.path.join(root, new))
                taken.add(key)
                sure = _confirmed(new, titles) if kind == "file" else None
                items.append({"cd_id": cd["id"], "title": cd["title"], "kind": kind, "rel": rel, "before": n, "after": new,
                              "enc": enc, "confirmed": sure, "skip": "a file with that name already exists" if clash
                              else ("Shift-JIS guess without a matching catalogue title" if enc == "cp932" and sure is False else None)})
    return items


def _rename_tree(top, skip=()):
    """Rename every garbled name under top, files first and deepest folders first (so a folder's own name
    changes after its contents). Entries in skip, or whose repaired name is taken, stay. Returns how many moved."""
    n = 0
    if not os.path.isdir(top):
        return 0
    for root, dirs, files in os.walk(top, topdown=False):
        for name in files + dirs:
            new = _fixed(name)
            src, dst = os.path.join(root, name), os.path.join(root, new)
            if new == name or src in skip or os.path.exists(dst):
                continue
            os.rename(src, dst)
            n += 1
    return n


def _update_db(cd, base, store):
    """Point listening history and the Jiten parse cache at the repaired paths."""
    def moved(root, rel):
        """The repaired path, but only when that file really is there now (a skipped one keeps its name)."""
        new = fix_rel(rel or "")
        return new if new != rel and os.path.exists(os.path.join(root, new)) else rel

    from core import listening
    with db._lock:
        con = listening._con()          # creates the tables if listening was never used
        for (tid, track) in con.execute("SELECT id, track FROM listens WHERE cd_id = ?", (cd["id"],)).fetchall():
            new = moved(base, track)
            if new != track:
                con.execute("UPDATE listens SET track = ? WHERE id = ?", (new, tid))
        row = con.execute("SELECT resume_track FROM listen_state WHERE cd_id = ?", (cd["id"],)).fetchone()
        if row and row[0] and moved(base, row[0]) != row[0]:
            con.execute("UPDATE listen_state SET resume_track = ? WHERE cd_id = ?", (moved(base, row[0]), cd["id"]))
        try:
            for root in (base, store):
                pre = os.path.normpath(root) + os.sep
                for (p,) in con.execute("SELECT path FROM jiten_parse WHERE path LIKE ? ESCAPE '\\'",
                                        (pre.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%",)).fetchall():
                    new = os.path.join(os.path.normpath(root), moved(root, os.path.relpath(p, root)))
                    if new != p:
                        con.execute("DELETE FROM jiten_parse WHERE path = ?", (new,))
                        con.execute("UPDATE jiten_parse SET path = ? WHERE path = ?", (new, p))
        except Exception:
            pass            # no Jiten cache yet
        con.commit()


def fix_track_names(dry_run=True, cd_id=None):
    """Preview (or apply) the repair across every CD's audio folder, or just one CD's."""
    items, done, errors = [], 0, []
    for cd, base in _cds(cd_id):
        plan = _plan_cd(cd, base)
        items += plan
        if dry_run or not plan:
            continue
        store = os.path.join(transcribe.TRANSCRIPTS_DIR, transcribe._dir_key(base))
        skipped = {os.path.join(base, i["rel"]) for i in plan if i["skip"]}
        try:
            done += _rename_tree(base, skipped)
            _rename_tree(store)
            _update_db(cd, base, store)
        except OSError as e:
            errors.append(f"{cd['title']}: {e}")
    return {"dry_run": dry_run, "count": len(items) if dry_run else done, "found": len(items),
            "cds": len({i["cd_id"] for i in items}), "items": items[:400], "errors": errors,
            "unsure": sum(1 for i in items if i["kind"] == "file" and i["confirmed"] is False and not i["skip"]),
            "blocked": sum(1 for i in items if i["skip"])}
