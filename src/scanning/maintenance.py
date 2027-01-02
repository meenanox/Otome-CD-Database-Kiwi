"""Library upkeep behind the Maintenance tab: integrity checks, cover and
transcript cleanup, title/mojibake repair, CV-name dedupe and JSON backup.

Every destructive action takes dry_run (default True) and returns a preview.
"""
from scanning import archives, fixnames
import hashlib
import json
import os
import re
import shutil
import unicodedata

from core import db, facts
from audio import transcribe

CJK = re.compile(r"[぀-ヿ㐀-鿿]")
SAMPLE = 25
TITLE_FIELDS = ("title", "title_jp", "title_en", "series", "series_jp", "label")
TEXT_FIELDS = TITLE_FIELDS + ("scenario", "illustrator", "synopsis", "characters", "catalog_no")


def _is_latin(s):
    return bool(s) and not CJK.search(s)


# ---------------------------------------------------------------- integrity

def _cover_files():
    try:
        return {n for n in os.listdir(db.COVERS_DIR) if os.path.isfile(os.path.join(db.COVERS_DIR, n))}
    except OSError:
        return set()


def _key_dirs():
    base = transcribe.TRANSCRIPTS_DIR
    try:
        return [n for n in os.listdir(base) if os.path.isdir(os.path.join(base, n))]
    except OSError:
        return []


def _orphan_transcript_dirs():
    with db._lock:
        keys = {transcribe._dir_key(archives.effective(r[0])) for r in db.db().execute(
            "SELECT audio_dir FROM cds WHERE audio_dir IS NOT NULL AND audio_dir != ''")}
    return [n for n in _key_dirs() if n not in keys]


PATH_FIELDS = ("audio_dir", "local_path")


def _root(p):
    """The drive (D:\\) or network share (\\\\nas\\music) a path lives on; "/" elsewhere."""
    drive = os.path.splitdrive(os.path.abspath(p))[0]
    return drive + os.sep if drive else os.sep


def _online(root):
    return os.path.isdir(root)


def _scan_paths():
    """CD folders / archives / files that don't exist, split into those on a drive that's there
    (really gone) and those on a drive that isn't (unplugged or offline: left alone until it's back)."""
    with db._lock:
        rows = db.db().execute(f"SELECT id, title, {', '.join(PATH_FIELDS)} FROM cds").fetchall()
    online, gone, offline = {}, [], {}
    for r in rows:
        for f in PATH_FIELDS:
            p = r[f]
            if not p or os.path.exists(p):
                continue
            root = _root(p)
            if root not in online:
                online[root] = _online(root)
            if online[root]:
                gone.append({"id": r["id"], "title": r["title"], "field": f, "path": p})
            else:
                offline.setdefault(root, set()).add(r["id"])
    return gone, [{"root": k, "cds": len(v)} for k, v in sorted(offline.items())]


def invalid_paths(dry_run=True):
    """Forget audio folders / linked paths that no longer exist. Paths on a drive that isn't
    connected right now are skipped, so unplugging a drive never unlinks its CDs. A cleared
    audio folder falls back to the CD's linked path when that one still exists."""
    gone, offline = _scan_paths()
    if not dry_run and gone:
        with db.transaction() as con:
            for g in gone:
                con.execute(f"UPDATE cds SET {g['field']} = NULL WHERE id = ?", (g["id"],))
            con.execute("UPDATE cds SET audio_dir = local_path WHERE audio_dir IS NULL AND local_path IS NOT NULL")
    return {"dry_run": dry_run, "count": len(gone), "cds": len({g["id"] for g in gone}),
            "items": gone, "offline": offline}


def integrity():
    with db._lock:
        con = db.db()
        rows = con.execute("SELECT id, title, catalog_no, cover_path FROM cds").fetchall()
        orphan_va = con.execute(
            "SELECT COUNT(*) FROM voice_actors WHERE id NOT IN (SELECT va_id FROM cd_voice_actors)").fetchone()[0]
        orphan_tag = con.execute(
            "SELECT COUNT(*) FROM tags WHERE id NOT IN (SELECT tag_id FROM cd_tags)").fetchone()[0]
    by_cat = {}
    for r in rows:
        k = db.norm_catalog(r["catalog_no"])
        if k:
            by_cat.setdefault(k, []).append(r)
    dup = [{"catalog_no": v[0]["catalog_no"], "ids": [x["id"] for x in v], "titles": [x["title"] for x in v]}
           for v in by_cat.values() if len(v) > 1]
    refs = {r["cover_path"] for r in rows if r["cover_path"]}
    files = _cover_files()
    missing = [{"id": r["id"], "title": r["title"], "cover_path": r["cover_path"]}
               for r in rows if r["cover_path"] and r["cover_path"] not in files]
    stale = sorted(files - refs)
    gone, offline = _scan_paths()
    return {
        "total": len(rows),
        "duplicate_catalog": {"count": len(dup), "sample": dup[:SAMPLE]},
        "missing_covers": {"count": len(missing), "sample": missing[:SAMPLE]},
        "stale_covers": {"count": len(stale), "sample": stale[:SAMPLE]},
        "missing_paths": {"count": len(gone), "sample": gone[:SAMPLE]},
        "offline_drives": offline,
        "orphan_voice_actors": orphan_va,
        "orphan_tags": orphan_tag,
        "orphan_transcripts": len(_orphan_transcript_dirs()),
        "orphan_archives": orphan_archives()["count"],
        "cv_groups": len(suggest_groups()),
        "mojibake": len(scan_mojibake()["items"]),
        "ignored": len(db.list_ignored()),
        "split_works": split_works(True)["works"],
    }


def cleanup_covers(dry_run=True):
    """Delete cover files nothing points at and forget cover refs whose file is gone
    (cover_url stays, so a re-check can fetch them again)."""
    with db.transaction() as con:
        rows = con.execute("SELECT id, title, cover_path FROM cds WHERE cover_path IS NOT NULL AND cover_path != ''").fetchall()
        files = _cover_files()
        refs = {r["cover_path"] for r in rows}
        refs |= {r[0] for r in con.execute("SELECT cover_path FROM deleted_cds")}       # they can still be put back
        stale = sorted(files - refs)
        missing = [r for r in rows if r["cover_path"] not in files]
        if not dry_run:
            for r in missing:
                con.execute("UPDATE cds SET cover_path = NULL WHERE id = ?", (r["id"],))

            def remove_stale():
                for n in stale:
                    try:
                        os.remove(os.path.join(db.COVERS_DIR, n))
                    except OSError:
                        pass
            db.after_commit(remove_stale)
    return {"dry_run": dry_run, "stale_files": len(stale), "cleared_refs": len(missing),
            "sample": stale[:SAMPLE], "sample_missing": [r["title"] for r in missing[:SAMPLE]]}


def rebuild_indexes():
    """Drop voice actors / tags nothing uses, rebuild indexes, refresh query stats."""
    with db.transaction() as con:
        va = con.execute("DELETE FROM voice_actors WHERE id NOT IN (SELECT va_id FROM cd_voice_actors)").rowcount
        tg = con.execute("DELETE FROM tags WHERE id NOT IN (SELECT tag_id FROM cd_tags)").rowcount
        con.execute("REINDEX")
        con.execute("ANALYZE")
    return {"removed_voice_actors": va, "removed_tags": tg}


# ---------------------------------------------------- transcripts workspace

def orphan_transcripts(dry_run=True):
    """Transcript folders in data/transcripts whose audio folder no CD points at."""
    orphans = _orphan_transcript_dirs()
    out = []
    for n in orphans:
        p = os.path.join(transcribe.TRANSCRIPTS_DIR, n)
        files = sum(len(f) for _, _, f in os.walk(p))
        out.append({"key": n, "files": files})
    if not dry_run:
        for o in out:
            shutil.rmtree(os.path.join(transcribe.TRANSCRIPTS_DIR, o["key"]), ignore_errors=True)
    return {"dry_run": dry_run, "folders": out, "count": len(out)}


def _dir_size(p):
    return sum(os.path.getsize(os.path.join(d, f)) for d, _, fs in os.walk(p) for f in fs)


def orphan_archives(dry_run=True):
    """Unpacked copies in data/archives that no CD's audio points at any more (archive moved,
    replaced or unlinked). Deleting one only frees space; the archive itself is untouched."""
    with db._lock:
        used = {os.path.normcase(os.path.abspath(archives.effective(p))) for r in db.db().execute(
            "SELECT audio_dir, local_path FROM cds") for p in r if p}
    try:
        names = [n for n in os.listdir(archives.ARCHIVES_DIR) if os.path.isdir(os.path.join(archives.ARCHIVES_DIR, n))]
    except OSError:
        names = []
    out = []
    for n in names:
        p = os.path.join(archives.ARCHIVES_DIR, n)
        if os.path.normcase(os.path.abspath(p)) not in used:
            out.append({"key": n, "mb": round(_dir_size(p) / 1048576, 1)})
    if not dry_run:
        for o in out:
            shutil.rmtree(os.path.join(archives.ARCHIVES_DIR, o["key"]), ignore_errors=True)
    return {"dry_run": dry_run, "folders": out, "count": len(out), "mb": round(sum(o["mb"] for o in out), 1)}


# ------------------------------------------------- works split into parts

def _work_folder(path, roots):
    """The work folder a part sub-folder (本編SE有り, 特典, …) belongs to, or None when its parent isn't one work."""
    from scanning import folderparts
    parent = os.path.dirname(os.path.normpath(path))
    while folderparts.is_part(os.path.basename(parent), numbered=False) and os.path.dirname(parent) != parent:
        parent = os.path.dirname(parent)
    if os.path.normcase(parent) in roots or os.path.dirname(parent) == parent or not os.path.isdir(parent):
        return None
    try:
        dirs = [e for e in os.scandir(parent) if e.is_dir(follow_symlinks=False)]
    except OSError:
        return None
    audio_dirs = [d for d in dirs if folderparts.has_audio(d.path)]
    # one work only when every sub-folder with audio is a part (a collection root has whole works in it)
    return parent if audio_dirs and folderparts.one_work([d.name for d in audio_dirs], numbered=False) else None


def _move_stored_transcripts(old_dir, new_dir):
    """Transcripts kept in data/transcripts for a sub-folder move under the work folder's key."""
    src = os.path.join(transcribe.TRANSCRIPTS_DIR, transcribe._dir_key(old_dir))
    if not os.path.isdir(src):
        return
    dst = os.path.join(transcribe.TRANSCRIPTS_DIR, transcribe._dir_key(new_dir), os.path.relpath(old_dir, new_dir))
    for dp, _, fns in os.walk(src):
        for fn in fns:
            target = os.path.join(dst, os.path.relpath(os.path.join(dp, fn), src))
            if not os.path.exists(target):
                os.makedirs(os.path.dirname(target), exist_ok=True)
                shutil.move(os.path.join(dp, fn), target)
    shutil.rmtree(src, ignore_errors=True)


def split_works(dry_run=True):
    """Main Collection entries made from a work's part sub-folders (with SE / without SE, main story, bonus…):
    each group becomes one CD pointing at the work folder. Only entries Main Collection created are changed;
    ratings, notes, favourites, formats and tags are kept."""
    from core import collection
    from scanning import scanner
    roots = {os.path.normcase(os.path.normpath(r)) for r in collection.get_settings().get("directories") or []}
    cds = db.list_cds()
    by_dir = {os.path.normcase(os.path.normpath(c["audio_dir"])): c for c in cds if c.get("audio_dir")}
    groups = {}
    for cd in cds:
        p = cd.get("audio_dir")
        if cd.get("source") != "folder" or not p or archives.is_archive(p):
            continue
        work = _work_folder(p, roots)
        if work:
            groups.setdefault(work, []).append(cd)
    plan = []
    for work, members in sorted(groups.items()):
        owner = by_dir.get(os.path.normcase(work))          # a CD for the whole work already exists
        if owner:
            keep = owner
        else:
            fake = [type("D", (), {"name": os.path.basename(os.path.normpath(c["audio_dir"]))})() for c in members]
            keep = members[fake.index(scanner._main_part(fake))]
        remove = [c for c in members if c["id"] != keep["id"]]
        plan.append({"work": work, "title": collection.clean_title(os.path.basename(work), collection.find_code(os.path.basename(work))),
                     "keep": keep["id"], "parts": [os.path.basename(os.path.normpath(c["audio_dir"])) for c in members],
                     "merged": [c["title"] for c in remove]})
        if dry_run:
            continue
        everyone = [keep] + remove
        data = {"audio_dir": os.path.abspath(work),
                "owned": any(c.get("owned") for c in everyone), "favorite": any(c.get("favorite") for c in everyone),
                "rating": max(c.get("rating") or 0 for c in everyone),
                "notes": "\n".join(dict.fromkeys(c["notes"] for c in everyone if (c.get("notes") or "").strip())),
                "formats": list(dict.fromkeys(f for c in everyone for f in c.get("formats") or [])),
                "tags": list(dict.fromkeys(t for c in everyone for t in c.get("tags") or [])),
                "audience": facts.strictest(c.get("audience") for c in everyone),
                "voice_actors": keep.get("voice_actors") or []}
        if keep.get("local_path") or any(c.get("local_path") for c in remove):
            data["local_path"] = os.path.abspath(work)
        if not owner:
            old = os.path.basename(os.path.normpath(keep["audio_dir"]))
            code = collection.find_code(os.path.basename(work))
            if keep["title"] == collection.clean_title(old, collection.find_code(old)):   # never renamed by hand
                data["title"] = plan[-1]["title"]
                if JAPANESE_TITLE.search(data["title"]):
                    data["title_jp"] = data["title"]
            if code and not keep.get("catalog_no"):
                data["catalog_no"] = code
            sid = (keep.get("source_id") or "").replace("\\", "/")
            depth = os.path.relpath(keep["audio_dir"], work).count(os.sep) + 1
            data["source_id"] = sid.rsplit("/", depth)[0] if sid.count("/") >= depth else os.path.abspath(work).replace(os.sep, "/")
            if not keep.get("cover_path"):
                data["cover_path"] = next((c["cover_path"] for c in remove if c.get("cover_path")), None)
        db.merge_cds(keep["id"], [c["id"] for c in remove], {k: v for k, v in data.items() if v is not None})
        for c in everyone:
            if os.path.normcase(c["audio_dir"]) != os.path.normcase(work):
                _move_stored_transcripts(c["audio_dir"], work)
    return {"dry_run": dry_run, "works": len(plan), "cds_removed": sum(len(p["merged"]) for p in plan),
            "plan": plan[:SAMPLE]}


JAPANESE_TITLE = re.compile(r"[぀-ヿ㐀-鿿]")


# ------------------------------------------------------ titles and mojibake

_ODD_SPACE = re.compile("[​‌‍﻿ ]")


def _tidy(s):
    s = _ODD_SPACE.sub(lambda m: " " if m.group(0) == " " else "", s)
    s = unicodedata.normalize("NFC", s)
    return re.sub(r"[ \t]{2,}", " ", s).strip()


def fix_titles(dry_run=True):
    """Strip stray/double spaces, zero-width characters and non-breaking spaces from titles."""
    changes = []
    with db.transaction() as con:
        for r in con.execute(f"SELECT id, {', '.join(TITLE_FIELDS)} FROM cds").fetchall():
            fix = {f: _tidy(r[f]) for f in TITLE_FIELDS if r[f] and _tidy(r[f]) != r[f]}
            if fix:
                changes.append({"id": r["id"], "fields": {f: [r[f], v] for f, v in fix.items()}})
                if not dry_run:
                    sets = ", ".join(f"{f} = ?" for f in fix)
                    con.execute(f"UPDATE cds SET {sets} WHERE id = ?", [*fix.values(), r["id"]])
    return {"dry_run": dry_run, "count": len(changes), "sample": changes[:SAMPLE]}


def rukoji_titles(dry_run=True):
    """rukoji CDs imported with the page heading (romaji) as their title: make the "Alt name" (Japanese) the
    title and keep the heading as the romaji title. CDs imported without an Alt name are looked up on rukoji.
    A title you edited yourself is left alone."""
    changes, skipped, errors = [], [], []
    cds = [c for c in db.list_cds() if c.get("source") == "rukoji" and not c.get("title_romaji")]
    fetch = [c for c in cds if not c.get("title_jp") or c["title_jp"] == c["title"]]
    fetched = {}
    if fetch:
        from importers import SOURCES
        src = SOURCES["rukoji"]
        ids = [c["source_id"] for c in fetch if str(c.get("source_id") or "").isdigit()]
        for i in range(0, len(ids), 100):
            try:
                posts = src.api("posts", include=",".join(ids[i:i + 100]), per_page=100, _fields="id,title,content").json()
            except Exception as e:
                errors.append(f"rukoji didn't answer: {e}")
                break
            from importers.rukoji import parse_post
            for p in posts:
                rec = parse_post(p)
                fetched[str(p.get("id"))] = (rec.get("title_jp"), rec.get("title_romaji"))
    for c in cds:
        jp, romaji = c.get("title_jp"), c["title"]
        if c in fetch:
            got = fetched.get(str(c.get("source_id")))
            if not got or not got[0] or not got[1]:
                continue            # no Alt name on rukoji either (or not reachable): nothing to swap
            jp, romaji = got
        if not jp or jp == romaji:
            continue
        if "title" in (c.get("edited") or []):
            skipped.append(c["title"])
            continue
        changes.append({"id": c["id"], "before": c["title"], "title": jp, "romaji": romaji})
        if not dry_run:
            db.update_cd(c["id"], {"title": jp, "title_jp": jp, "title_romaji": romaji})
    return {"dry_run": dry_run, "count": len(changes), "items": changes, "skipped": skipped, "errors": errors}


_MOJI_MARKS = re.compile(r"[縺繧繝郢驕蜿荳譁]")
_MOJI_LATIN = re.compile("(?:Ã.|ã[-¿]|â€|�)")


def _demojibake_utf8(s):
    """s when it is UTF-8 text read as cp932 / Latin-1 / cp1252 (縺ゅ＞… / ã‚ã„…), else None."""
    if not s:
        return None
    looks = len(_MOJI_MARKS.findall(s)) >= 2 or bool(_MOJI_LATIN.search(s))
    if not looks:
        return None
    for enc in ("cp932", "latin-1", "cp1252"):
        try:
            fixed = s.encode(enc).decode("utf-8")
        except (UnicodeEncodeError, UnicodeDecodeError):
            continue
        if "�" not in fixed and fixed != s and CJK.search(fixed):
            return fixed
    return None


def _demojibake(s):
    """Best guess at the original text, or None when s doesn't look garbled. UTF-8 read as cp932 / Latin-1
    is only one way to garble text; the other is a Western code page, which is what a Windows zip does
    (πÇÉ… for UTF-8 names, é╠… for Shift-JIS ones). fixnames owns that second rule, so a repaired field
    comes back as the same text the repaired file name does."""
    fixed = _demojibake_utf8(s)
    if fixed:
        return unicodedata.normalize("NFC", fixed)
    r = fixnames.fix_name(s)            # already NFC: it has to match the file name on disk
    return r[0] if r else None


JSON_FIELDS = ("tracks", "bonuses")


def _demojibake_json(raw):
    """(the repaired JSON text, [(garbled, repaired), …]) for the strings inside tracks / bonuses."""
    try:
        data = json.loads(raw or "[]")
    except (TypeError, ValueError):
        return None, []
    pairs = []

    def walk(v):
        if isinstance(v, str):
            fixed = _demojibake(v)
            if fixed:
                pairs.append((v, fixed))
                return fixed
            return v
        if isinstance(v, list):
            return [walk(x) for x in v]
        if isinstance(v, dict):
            return {k: walk(x) for k, x in v.items()}
        return v

    return json.dumps(walk(data), ensure_ascii=False), pairs


def scan_mojibake(apply=False):
    """Fields that look like text read with the wrong code page (縺ゅ＞… / ã‚ã„… / πÇÉ… / é╠…), with the
    repair. Garbled track titles and bonus lines are repaired inside their JSON too."""
    items = []
    with db.transaction() as con:
        rows = con.execute("SELECT id, title, " + ", ".join(TEXT_FIELDS[1:] + JSON_FIELDS) + " FROM cds").fetchall()
        for r in rows:
            for f in TEXT_FIELDS:
                fixed = _demojibake(r[f])
                if fixed:
                    items.append({"id": r["id"], "title": r["title"], "field": f, "before": r[f], "after": fixed})
                    if apply:
                        con.execute(f"UPDATE cds SET {f} = ? WHERE id = ?", (fixed, r["id"]))
            for f in JSON_FIELDS:
                fixed, pairs = _demojibake_json(r[f])
                items += [{"id": r["id"], "title": r["title"], "field": f, "before": a, "after": b}
                          for a, b in pairs]
                if pairs and apply:
                    con.execute(f"UPDATE cds SET {f} = ? WHERE id = ?", (fixed, r["id"]))
        for r in con.execute("SELECT id, name, name_jp FROM voice_actors").fetchall():
            for f in ("name", "name_jp"):
                fixed = _demojibake(r[f])
                if fixed:
                    items.append({"id": r["id"], "title": "voice actor", "field": f, "before": r[f], "after": fixed})
                    if apply:
                        try:
                            con.execute(f"UPDATE voice_actors SET {f} = ? WHERE id = ?", (fixed, r["id"]))
                        except Exception:
                            pass            # the fixed spelling already exists; merge it in CV names instead
    return {"applied": apply, "items": items, "count": len(items)}


# ---------------------------------------------------------------- CV names

def inventory():
    with db._lock:
        rows = db.db().execute(
            """SELECT va.id, va.name, va.name_jp, COUNT(cva.cd_id) AS uses
               FROM voice_actors va LEFT JOIN cd_voice_actors cva ON cva.va_id = va.id
               GROUP BY va.id ORDER BY va.name COLLATE NOCASE""").fetchall()
    return [{"id": r["id"], "name": r["name"], "name_jp": r["name_jp"], "uses": r["uses"]} for r in rows]


def suggest_groups():
    """Voice actors that look like one person: same JP name, or romanizations that fold together.
    Not those you said are two (meta/names.py, keep_apart)."""
    from meta import names
    vas = inventory()
    keys = []
    for v in vas:
        latin = db.romaji_key(v["name"]) if _is_latin(v["name"]) else ""
        keys.append([k for k in ("jp:" + v["name_jp"].replace(" ", "") if v["name_jp"] else "", "en:" + latin if latin else "") if k])
    groups = []
    for members in names.groups(vas, names.alike(keys), names.told_apart("voice")):
        jps = sorted({m["name_jp"].replace(" ", "") for m in members if m["name_jp"]})
        groups.append({"members": members, "total_uses": sum(m["uses"] for m in members),
                       "jp_names": jps, "jp_consistent": len(jps) <= 1})
    groups.sort(key=lambda g: (not g["jp_consistent"], -g["total_uses"]))
    return groups


def _links(con, va_ids):
    marks = ",".join("?" * len(va_ids))
    return con.execute(
        f"""SELECT cva.cd_id, cva.va_id, cva.character, cva.position, cds.title
            FROM cd_voice_actors cva JOIN cds ON cds.id = cva.cd_id
            WHERE cva.va_id IN ({marks})""", list(va_ids)).fetchall()


def _merge(con, canonical, aliases, canonical_jp, dry_run, record=True):
    canonical = (canonical or "").strip()
    if not canonical:
        raise ValueError("Choose the spelling to keep.")
    alias_names = {a.strip() for a in aliases if a and a.strip() and a.strip().lower() != canonical.lower()}
    alias_rows = [con.execute("SELECT id, name, name_jp FROM voice_actors WHERE name = ?", (a,)).fetchone()
                  for a in sorted(alias_names)]
    alias_rows = [r for r in alias_rows if r]
    canon = con.execute("SELECT id, name, name_jp FROM voice_actors WHERE name = ?", (canonical,)).fetchone()
    if not alias_rows and not canon:
        return {"dry_run": dry_run, "cds_changed": 0, "merged": 0, "preview": []}
    links = _links(con, [r["id"] for r in alias_rows]) if alias_rows else []
    preview = [{"cd_id": l["cd_id"], "title": l["title"],
                "before": next(r["name"] for r in alias_rows if r["id"] == l["va_id"]), "after": canonical}
               for l in links]
    if not dry_run:
        jp = (canonical_jp or "").replace(" ", "") or (canon and canon["name_jp"]) or next(
            (r["name_jp"] for r in alias_rows if r["name_jp"]), None)
        if canon:
            canon_id = canon["id"]
        elif alias_rows:           # nothing has the kept spelling yet: rename the most-used alias
            canon_id = alias_rows[0]["id"]
            con.execute("UPDATE voice_actors SET name = ? WHERE id = ?", (canonical, canon_id))
            alias_rows = alias_rows[1:]
        else:
            canon_id = con.execute("INSERT INTO voice_actors(name, name_jp) VALUES (?, ?)", (canonical, jp)).lastrowid
        for l in links:
            if l["va_id"] == canon_id:
                continue
            con.execute("INSERT OR IGNORE INTO cd_voice_actors(cd_id, va_id, character, position) VALUES (?,?,?,?)",
                        (l["cd_id"], canon_id, l["character"], l["position"]))
        for r in alias_rows:
            con.execute("DELETE FROM voice_actors WHERE id = ?", (r["id"],))   # links cascade
        if jp:
            con.execute("UPDATE voice_actors SET name_jp = ? WHERE id = ? AND (name_jp IS NULL OR name_jp = '')",
                        (jp, canon_id))
        if record:
            for a in alias_names:
                con.execute("""INSERT INTO va_aliases(alias, canonical_en, canonical_jp) VALUES (?,?,?)
                               ON CONFLICT(alias) DO UPDATE SET canonical_en = excluded.canonical_en,
                               canonical_jp = COALESCE(excluded.canonical_jp, va_aliases.canonical_jp)""",
                            (a, canonical, jp))
    return {"dry_run": dry_run, "canonical": canonical, "merged": len(alias_rows) + (0 if canon else 0),
            "cds_changed": len({l["cd_id"] for l in links}), "preview": preview[:SAMPLE]}


def _romaji_map(con):
    """JP name → romanization: pins first, then the most-used Latin spelling in the library."""
    m = {}
    for r in con.execute("""SELECT va.name, va.name_jp, COUNT(cva.cd_id) AS n FROM voice_actors va
                            LEFT JOIN cd_voice_actors cva ON cva.va_id = va.id
                            WHERE va.name_jp IS NOT NULL AND va.name_jp != '' GROUP BY va.id ORDER BY n"""):
        if _is_latin(r["name"]):
            m[r["name_jp"].replace(" ", "")] = r["name"]     # ascending, so the most used wins
    for r in con.execute("SELECT canonical_en, canonical_jp FROM va_aliases WHERE alias = canonical_en AND canonical_jp IS NOT NULL"):
        m[r["canonical_jp"]] = r["canonical_en"]
    return m


def backfill_romanizations(dry_run=True):
    """Voice actors saved under their Japanese name get the romanization the library already uses
    for that exact name."""
    with db.transaction() as con:
        rmap = _romaji_map(con)
        plan = []
        for r in con.execute("SELECT id, name, name_jp FROM voice_actors").fetchall():
            if _is_latin(r["name"]):
                continue
            jp = (r["name_jp"] or r["name"]).replace(" ", "")
            en = rmap.get(jp)
            if en and en != r["name"]:
                plan.append((r["name"], en, jp))
        cds, preview = set(), []
        for jp_name, en, jp in plan:
            res = _merge(con, en, [jp_name], jp, dry_run)
            cds.update(p["cd_id"] for p in res["preview"])
            preview += res["preview"]
        return {"dry_run": dry_run, "names": len(plan), "cds_changed": len(cds), "preview": preview[:SAMPLE]}


def pin(canonical_jp, canonical_en):
    """Lock a JP name to one romanization: used by imports from now on, and applied to what's there."""
    jp = (canonical_jp or "").replace(" ", "").strip()
    en = (canonical_en or "").strip()
    if not jp or not en:
        raise ValueError("Give both the Japanese name and the spelling to use.")
    with db.transaction() as con:
        con.execute("""INSERT INTO va_aliases(alias, canonical_en, canonical_jp) VALUES (?,?,?)
                       ON CONFLICT(alias) DO UPDATE SET canonical_en = excluded.canonical_en,
                       canonical_jp = excluded.canonical_jp""", (en, en, jp))
        others = [r["name"] for r in con.execute(
            "SELECT name FROM voice_actors WHERE (REPLACE(name_jp, ' ', '') = ? OR name = ?) AND name != ?",
            (jp, jp, en))]
        res = _merge(con, en, others, jp, False)
        return {"canonical_jp": jp, "canonical_en": en, "cds_changed": res["cds_changed"]}


def aliases():
    with db._lock:
        return [dict(r) for r in db.db().execute(
            "SELECT alias, canonical_en, canonical_jp FROM va_aliases ORDER BY canonical_en COLLATE NOCASE, alias")]


def delete_alias(alias):
    with db.transaction() as con:
        n = con.execute("DELETE FROM va_aliases WHERE alias = ?", (alias,)).rowcount
        return n > 0


# ------------------------------------------------------------------ backup

def export_library(include_covers=False):
    """Every CD with its cast, tags and your own fields (cover images stay in data/covers)."""
    from core import listening
    from meta import names
    cds = db.list_cds()
    history = listening.export_by_cd()
    for cd in cds:
        if cd["id"] in history:
            cd["listening"] = history[cd["id"]]
    if include_covers:
        # the shelf app is one HTML file: it can only see pictures embedded in the JSON
        from core import shelf_import
        for cd in cds:
            url = shelf_import.cover_data_url(cd.get("cover_path"))
            if url:
                cd["cover_data"] = url
    from core import diary
    return {"app": "otome-cd", "version": 1, "exported_at": db.now(),
            "cds": cds, "va_aliases": aliases(), "diary": diary.export_all(),
            "joined_names": [{k: j[k] for k in ("kind", "scope", "canonical", "aliases")} for j in reversed(names.joins())]}


def _import_joins(con, joins):
    """The names joined in the other library, but for any you already decided on here."""
    from meta import names
    for j in joins if isinstance(joins, list) else ():
        try:
            mine = db.joined_names(con).get((j["kind"], j.get("scope") or ""), {})
            if not {j["canonical"], *j["aliases"]} & {*mine, *mine.values()}:
                names.join(j["kind"], j["canonical"], j["aliases"], j.get("scope") or "")
        except (ValueError, KeyError, TypeError) as e:
            print(f"[restore ] a joined name in the file isn't one: {e}")


def import_library(data, replace=False):
    """Restore a backup. Matching CDs are skipped, or overwritten with replace=True."""
    from core import shelf_import
    shelf = shelf_import.is_shelf(data)
    if shelf:
        data = shelf_import.to_backup(data)
    if not isinstance(data, dict) or not isinstance(data.get("cds"), list):
        raise ValueError("That isn't an Otome CD backup file.")
    added = updated = skipped = 0
    id_map = {}
    with db.transaction() as con:
        for a in data.get("va_aliases") or []:
            if a.get("alias") and a.get("canonical_en"):
                con.execute("""INSERT OR IGNORE INTO va_aliases(alias, canonical_en, canonical_jp) VALUES (?,?,?)""",
                            (a["alias"], a["canonical_en"], a.get("canonical_jp")))
        _import_joins(con, data.get("joined_names"))
    for cd in data["cds"]:
        if not isinstance(cd, dict) or not (cd.get("title") or "").strip():
            skipped += 1
            continue
        rec = {k: v for k, v in cd.items() if k in db.EDITABLE_FIELDS or k in ("source", "source_id", "cover_path", "source_checked")}
        rec["voice_actors"] = [{k: v.get(k) for k in ("name", "name_jp", "character", "credited_as")}
                               for v in cd.get("voice_actors") or [] if isinstance(v, dict)]
        rec["tags"] = cd.get("tags") or []
        if rec.get("cover_path") and not os.path.isfile(os.path.join(db.COVERS_DIR, os.path.basename(rec["cover_path"]))):
            rec["cover_path"] = None
        existing = db.find_existing(rec)
        if existing and not replace:
            skipped += 1
            target = existing
        elif existing:
            if shelf and (old := db.get_cd(existing)) and old.get("source"):
                rec.pop("source", None)          # a CD already here keeps the source it came from
                rec.pop("source_id", None)
            if shelf and (cd.get("_cover_data") or cd.get("cover_url")):
                cover = shelf_import.cover_for_import(cd)
                if cover:
                    rec["cover_path"] = cover
            db.update_cd(existing, rec)
            db.mark_edited(existing, cd.get("edited") or [])
            updated += 1
            target = existing
        else:
            if shelf and (cd.get("_cover_data") or cd.get("cover_url")):
                cover = shelf_import.cover_for_import(cd)
                if cover:
                    rec["cover_path"] = cover
            target = db.insert_cd(rec)
            db.mark_edited(target, cd.get("edited") or [])
            added += 1
        if cd.get("id") is not None:
            id_map[cd["id"]] = target
        if cd.get("listening"):
            # listening history rides along (its rows are idempotent, so restoring twice adds nothing)
            from core import listening
            listening.import_for_cd(target, cd["listening"])
    if data.get("diary"):
        from core import diary
        diary.import_all(data["diary"], id_map)
    return {"added": added, "updated": updated, "skipped": skipped}
