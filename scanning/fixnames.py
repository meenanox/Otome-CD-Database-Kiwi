"""Fix track names: file and folder names that are Japanese text read with the wrong code page.

A zip extracted without its UTF-8 flag leaves names like  πÇÉπâñπâ│…  (UTF-8 read as cp437) where the
real name is  【ブン…. A Windows zip goes the other way and leaves Shift-JIS read as cp437 (é╠…). Re-encoding
with the code page it was read as gives the original back exactly, so the repair is deterministic; the CD's
catalogue tracklist is only used to say how sure we are.

The CD's own folder is a name like any other: when it is garbled this renames it too, and the library, its
transcript store and the listening history move with it.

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
# cp437 puts these where Shift-JIS had its lead bytes, and no real file name is made of them
_GRAPHIC = re.compile("[─-╿░-▓Α-ω]")
# kana or an ideograph, but not the halfwidth forms a decorative line of ─ decodes to
_JAPANESE = re.compile("[ぁ-ゖァ-ヺ一-龯]")
# code pages a UTF-8 / Shift-JIS name is typically misread as
_MISREAD = ("cp437", "cp1252", "latin-1")


def _solid(garbled, fixed):
    """Is this the only plausible reading? Kana in the result always is; so is a cp437 graphic in the
    original (no real name has ─ ┤ or Greek in it). Failing both, the result has to be pure Japanese: an
    accented Latin name that happens to decode to two kanji is not one."""
    if KANA.search(fixed):
        return True
    if _GRAPHIC.search(garbled):
        return bool(_JAPANESE.search(fixed))
    return not re.search("[A-Za-z]", fixed) and sum(1 for c in fixed if "一" <= c <= "龯") >= 2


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
            if enc == "cp932" and not (src == "cp437" and _solid(name, fixed)):
                continue        # Shift-JIS is a looser guess: only the Windows-zip case, and only when it is firm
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


def _same(a, b):
    return bool(a) and os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))


def _like(prefix):
    """A LIKE prefix that only matches at a folder boundary (escape char is the default backslash)."""
    return os.path.normpath(prefix).replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


def _own_folder(cd, base, others=()):
    """The CD's own folder, when that folder name is garbled. Only a real folder: an archive-backed CD is
    read from an unpacked copy, and renaming that belongs to unpacking, not to this."""
    name = os.path.basename(os.path.normpath(base))
    fixed = fix_name(name) if _same(base, cd.get("audio_dir")) else None
    if not fixed:
        return None
    me = os.path.normcase(os.path.abspath(base))
    under = me + os.sep
    if any(o != me and o.startswith(under) for o in others):
        skip = "another CD's folder is inside this one"
    elif os.path.exists(os.path.join(os.path.dirname(os.path.normpath(base)), fixed[0])):
        skip = "a folder with that name already exists"
    else:
        skip = None
    return {"cd_id": cd["id"], "title": cd["title"], "kind": "folder", "own": True, "rel": name, "before": name,
            "after": fixed[0], "enc": fixed[1], "confirmed": None, "skip": skip}


def _plan_cd(cd, base, others=()):
    # a garbled catalogue tracklist still has to confirm a renamed file, so repair what we compare against
    titles = [_norm(_fixed(t.get("title") or "")) for t in (db.get_cd(cd["id"]).get("tracks") or [])]
    own = _own_folder(cd, base, others)
    items, taken = ([own] if own else []), set()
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
                              else ("Shift-JIS guess without a matching catalogue title"
                                    if enc == "cp932" and sure is False and not _solid(n, new) else None)})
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


def _rename_folder(cd, base, store, item):
    """Rename the CD's own audio folder, taking its transcript store and every stored path with it.
    Only an item _own_folder made: a garbled folder inside the CD keeps its own name in place."""
    if not item.get("own"):
        return
    dst = os.path.join(os.path.dirname(os.path.normpath(base)), item["after"])
    os.rename(base, dst)
    new_store = os.path.join(transcribe.TRANSCRIPTS_DIR, transcribe._dir_key(dst))
    if os.path.isdir(store) and not os.path.exists(new_store):
        os.rename(store, new_store)
    patch = {"audio_dir": dst}
    if _same(cd.get("local_path"), base):
        patch["local_path"] = dst
    if (cd.get("source_id") or "") == item["before"]:
        patch["source_id"] = item["after"]      # a folder import's source id is the folder name
    try:
        db.update_cd(cd["id"], patch)
    except Exception:
        os.rename(dst, base)                    # nothing may point at a folder that moved: put it back
        raise
    _rekey_parses(base, dst)


def _rekey_parses(old, new):
    """The Jiten parse cache is keyed by the transcript's absolute path: carry a CD's rows along."""
    from core import listening
    pre = _like(os.path.normpath(old) + os.sep)
    with db._lock:
        con = listening._con()
        if not con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='jiten_parse'").fetchone():
            return                  # Jiten was never used, so there is no cache to move
        try:
            con.execute("UPDATE jiten_parse SET path = ? || substr(path, ?) WHERE path LIKE ? ESCAPE '\\'",
                        (new, len(os.path.normpath(old)) + 1, pre))
            con.commit()
        except Exception:
            con.execute("DELETE FROM jiten_parse WHERE path LIKE ? ESCAPE '\\'", (pre,))   # a clash: just re-parse
            con.commit()


def fix_track_names(dry_run=True, cd_id=None):
    """Preview (or apply) the repair across every CD's audio folder, or just one CD's. A CD whose own folder
    name is garbled is renamed too, and the library, its transcript store and its history follow it."""
    items, done, errors = [], 0, []
    pairs = _cds(cd_id)
    bases = [os.path.normcase(os.path.abspath(b)) for _, b in pairs]
    for cd, base in pairs:
        plan = _plan_cd(cd, base, bases)
        items += plan
        if dry_run or not plan:
            continue
        store = os.path.join(transcribe.TRANSCRIPTS_DIR, transcribe._dir_key(base))
        own = next((i for i in plan if i.get("own")), None)
        skipped = {os.path.join(base, i["rel"]) for i in plan if i["skip"] and i["kind"] != "folder"}
        try:
            done += _rename_tree(base, skipped)
            _rename_tree(store)
            _update_db(cd, base, store)
            if own and not own["skip"]:
                _rename_folder(cd, base, store, own)
                done += 1
        except OSError as e:
            errors.append(f"{cd['title']}: {e}")
    return {"dry_run": dry_run, "count": len(items) if dry_run else done, "found": len(items),
            "cds": len({i["cd_id"] for i in items}), "items": items[:400], "errors": errors,
            "unsure": sum(1 for i in items if i["kind"] == "file" and i["confirmed"] is False and not i["skip"]),
            "blocked": sum(1 for i in items if i["skip"])}
