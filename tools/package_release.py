"""Build the shareable zip: the committed app plus the catalogs that are meant to be shared.

    python tools/package_release.py [--all] [out_zip]

Writes tools/dist/release/Otome-CD-Collection.zip (one "Otome CD Collection/" folder inside).
It holds the committed files at HEAD (so personal library files and other ignored files never
go in) minus personal session notes, plus:

    data/JSONS/pokedora_all_cds.json, data/JSONS/stellaplayer_all_cds.json   the raw scrapes
    data/scrape_covers/pokedora_covers/                             pokedora covers
    data/catalogs/catalogs.db                                       only the SHARED sources
    data/catalogs/pokedora.json      the women's pokedora export (tools/pokedora_scrape.py
                                     --export), imported by the app on first launch
    version.json                     HEAD's commit and file list, so update.py knows what
                                     it is updating from (push HEAD first, or it can't compare)

The otomex and hibiki scrapes are left out unless --all is given: then
catalogs.db keeps every source but "myimport" (your own import snapshot), and the
otomex and HIBIKIFORUM scrapes and the otomex covers go in too. The friend's Rejet
list has its per-series ownership "status" removed (the app never reads it).
"""
import io
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PREFIX = "Otome CD Collection/"
SHARED = ("rejet", "stellaplayer", "pokedora")       # catalogs.db sources that ship
EXTRA = ("data/JSONS/pokedora_all_cds.json", "data/JSONS/stellaplayer_all_cds.json")
COVER_DIRS = ("data/scrape_covers/pokedora_covers",)
# --all: everything but your own import snapshot
ALL_SHARED = SHARED + ("otomex", "hibiki")
ALL_EXTRA = EXTRA + ("data/JSONS/otomex_all_cds.json", "data/JSONS/hibikiforum_all_cds.json")
ALL_COVER_DIRS = COVER_DIRS + ("data/scrape_covers/otomex_covers",)
# local file → path in the zip; a catalog JSON in data/catalogs/ is imported on first launch
IMPORTS = {"data/JSONS/exports/pokedora_women_catalog.json": "data/catalogs/pokedora.json"}
EXCLUDE = (":!docs/sessions", ":!.claude", ":!.gitignore")
REJET = "data/JSONS/rejet_unshared_catalog.json"


def committed_zip():
    out = subprocess.run(["git", "archive", "--format=zip", "HEAD", "--", "."] + list(EXCLUDE),
                         cwd=ROOT, check=True, capture_output=True).stdout
    return zipfile.ZipFile(io.BytesIO(out))


def rejet_without_status(raw):
    series = json.loads(raw)
    for s in series:
        s.pop("status", None)
    return json.dumps(series, ensure_ascii=False, indent=2).encode("utf-8")


def shared_catalogs(dest, shared=SHARED):
    """Copy catalogs.db keeping only the shared sources."""
    src = sqlite3.connect(f"file:{os.path.join(ROOT, 'data', 'catalogs', 'catalogs.db')}?mode=ro", uri=True)
    out = sqlite3.connect(dest)
    src.backup(out)
    src.close()
    marks = ",".join("?" * len(shared))
    for table in ("catalog_records", "catalog_series", "catalog_meta"):
        out.execute(f"DELETE FROM {table} WHERE source NOT IN ({marks})", shared)
    out.commit()
    out.execute("PRAGMA journal_mode=DELETE")
    out.execute("VACUUM")
    kept = out.execute("SELECT source, COUNT(*) FROM catalog_records GROUP BY source").fetchall()
    out.close()
    return kept


def main():
    args = sys.argv[1:]
    full = "--all" in args
    args = [a for a in args if a != "--all"]
    shared, extra, cover_dirs = (ALL_SHARED, ALL_EXTRA, ALL_COVER_DIRS) if full else (SHARED, EXTRA, COVER_DIRS)
    out_zip = args[0] if args else os.path.join(ROOT, "tools", "dist", "release", "Otome-CD-Collection.zip")
    os.makedirs(os.path.dirname(out_zip), exist_ok=True)
    tmp = tempfile.mkdtemp()
    try:
        db_copy = os.path.join(tmp, "catalogs.db")
        kept = shared_catalogs(db_copy, shared)
        with committed_zip() as src, zipfile.ZipFile(out_zip, "w", zipfile.ZIP_DEFLATED) as z:
            files = []
            for info in src.infolist():
                if info.is_dir():
                    continue
                data = src.read(info)
                if info.filename == REJET:
                    data = rejet_without_status(data)
                z.writestr(PREFIX + info.filename, data)
                files.append(info.filename)
            head = subprocess.run(["git", "log", "-1", "--format=%H %cs", "HEAD"], cwd=ROOT, check=True,
                                  capture_output=True, text=True).stdout.split()
            z.writestr(PREFIX + "version.json", json.dumps(
                {"commit": head[0], "date": head[1], "files": sorted(files)}, indent=1))
            for rel in extra:
                z.write(os.path.join(ROOT, rel), PREFIX + rel)
            for rel, dest in IMPORTS.items():
                if os.path.exists(os.path.join(ROOT, rel)):
                    z.write(os.path.join(ROOT, rel), PREFIX + dest)
            for rel in cover_dirs:
                for name in sorted(os.listdir(os.path.join(ROOT, rel))):
                    z.write(os.path.join(ROOT, rel, name), f"{PREFIX}{rel}/{name}")
            z.write(db_copy, PREFIX + "data/catalogs/catalogs.db")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print(f"{out_zip}  ({os.path.getsize(out_zip) // 1024} KB)")
    print("catalogs shipped:", ", ".join(f"{s} {n}" for s, n in kept))


if __name__ == "__main__":
    main()
