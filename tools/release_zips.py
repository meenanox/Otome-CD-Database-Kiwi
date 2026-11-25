"""Build the two GitHub release zips.

    python tools/release_zips.py [version] [out_dir]
    python tools/release_zips.py --patch <earlier Otome-CD-Collection-*.zip> [version] [out_dir]

  Otome-CD-Collection-<version>.zip     the app as it is in this working folder (committed AND
                                        uncommitted files), without the database builds, the
                                        scrapers, whisper / ffmpeg / 7-Zip (tools/bin), tests,
                                        the phone app's source and your library (data/).
  Otome-CD-Catalogs-<version>.zip       only your offline catalogs: data/catalogs/catalogs.db
                                        (every public source, never your own import), the otomex + pokedora covers, the VA
                                        name directory and the REJET lists. Unzip it over the app
                                        folder (same "Otome CD Collection/" folder inside).

  --patch: Otome-CD-Collection-<version>-update.zip with only the files that are new or changed
  since that earlier app zip, from what's COMMITTED here (unfinished edits stay out). Unzip it over
  the app folder. It leaves version.json alone, so update.bat still knows which release it came from.

Neither holds collection.db, transcripts, subtitles, audio or covers of your library.
The friend's Rejet list has its per-series ownership "status" removed, as in package_release.py.
"""
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import zipfile
from datetime import date

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PREFIX = "Otome CD Collection/"

# --- app zip: left out of what git knows about --------------------------------------------
# mobile/web/ ships: the PC serves those screens to iPhones (the iPhone version)
APP_EXCLUDE_DIRS = (".claude/", ".impeccable/", "docs/", "tests/", "mobile/android/", "mobile/dev/",
                    "bats/scrape/", "bats/metadata/", "bats/tests/", "JSONS/spotify/")
APP_EXCLUDE_FILES = {
    ".gitignore", "mobile/README.md", "mobile/build_release.py", "mobile/build_shared_python.py",
    "mobile/shared_python.txt", "mobile/version.txt", "DESIGN.md", "PRODUCT.md",
    "bats/install/install-whisper.bat", "bats/install/requirements-whisper.txt",
    # database builds: scrapers, exporters and the raw catalog files they make
    "tools/build_catalog.py", "tools/build_db.py", "tools/build_dlsite_genres.py", "tools/export_html.py",
    "tools/otomex_scrape.py", "tools/pokedora_scrape.py", "tools/rejet_works_import.py",
    "tools/spotify_import.py", "tools/package_release.py", "tools/release_zips.py",
    "JSONS/dl_catalog.json",
}
# these go in the catalogs zip instead
CATALOG_JSONS = ("JSONS/rejet_unshared_catalog.json", "JSONS/rejet_works_catalog.json")
CATALOG_COVER_DIRS = ("data/scrape_covers/otomex_covers", "data/scrape_covers/pokedora_covers")
CATALOG_DATA = ("data/catalogs/va_names.json",)
CATALOG_DATA_DIRS = ("data/catalogs/dlsite_va",)
REJET_SHARED = "JSONS/rejet_unshared_catalog.json"
PERSONAL = ("myimport",)      # catalog sources that are yours (wanted / owned marks): never shipped


def git(*args):
    return subprocess.run(["git", *args], cwd=ROOT, check=True, capture_output=True).stdout


def app_files():
    """Tracked + untracked-but-not-ignored files that exist on disk, as forward-slash paths."""
    raw = git("ls-files", "-z", "--cached", "--others", "--exclude-standard").decode("utf-8")
    out = []
    for rel in sorted(set(filter(None, raw.split("\0")))):
        if not os.path.isfile(os.path.join(ROOT, rel)):
            continue                                    # deleted in the working tree
        if rel in APP_EXCLUDE_FILES or rel in CATALOG_JSONS or rel.startswith(APP_EXCLUDE_DIRS):
            continue
        out.append(rel)
    return out


def strip_status(path):
    series = json.load(open(path, encoding="utf-8"))
    for s in series:
        s.pop("status", None)
    return json.dumps(series, ensure_ascii=False, indent=2).encode("utf-8")


def build_app(out_zip):
    files = app_files()
    head = git("log", "-1", "--format=%H %cs", "HEAD").decode().split()
    with zipfile.ZipFile(out_zip, "w", zipfile.ZIP_DEFLATED) as z:
        for rel in files:
            z.write(os.path.join(ROOT, rel), PREFIX + rel)
        z.writestr(PREFIX + "version.json", json.dumps({"commit": head[0], "date": head[1], "files": files}, indent=1))
    return len(files)


def catalog_db_copy(dest):
    """A clean single-file copy of catalogs.db (folds in the -wal file)."""
    src = sqlite3.connect(f"file:{os.path.join(ROOT, 'data', 'catalogs', 'catalogs.db')}?mode=ro", uri=True)
    out = sqlite3.connect(dest)
    src.backup(out)
    src.close()
    for table in ("catalog_records", "catalog_series", "catalog_meta"):     # your own import = wants/ownership
        out.execute(f"DELETE FROM {table} WHERE source IN ({','.join('?' * len(PERSONAL))})", PERSONAL)
    out.commit()
    out.execute("PRAGMA journal_mode=DELETE")
    out.execute("VACUUM")
    kept = out.execute("SELECT source, COUNT(*) FROM catalog_records GROUP BY source ORDER BY 1").fetchall()
    ok = out.execute("PRAGMA integrity_check").fetchone()[0]
    out.close()
    if ok != "ok":
        sys.exit("catalogs.db failed its integrity check: " + ok)
    return kept


README = """Otome CD Collection - offline catalogs
=======================================

Unzip this over your Otome CD Collection folder (the folder that holds run.bat):
the zip already has an "Otome CD Collection" folder inside, so merge it in.

What it adds
  data/catalogs/catalogs.db      every offline catalog (otomex, REJET, HIBIKIFORUM, StellaPlayer,
                                 otome18x), already built
  data/catalogs/va_names.json    voice-actor name directory
  data/catalogs/dlsite_va/       DLsite voice-actor pen names
  data/scrape_covers/            otomex + pokedora cover images
  JSONS/rejet_*.json             the REJET lists

It never touches data/collection.db (your library). If you already have a catalogs.db it is replaced.
Close the app before unzipping.
"""


def build_catalogs(out_zip):
    tmp = tempfile.mkdtemp()
    try:
        db_copy = os.path.join(tmp, "catalogs.db")
        kept = catalog_db_copy(db_copy)
        with zipfile.ZipFile(out_zip, "w", zipfile.ZIP_DEFLATED) as z:
            z.write(db_copy, PREFIX + "data/catalogs/catalogs.db")
            for rel in CATALOG_DATA:
                z.write(os.path.join(ROOT, rel), PREFIX + rel)
            for rel in CATALOG_JSONS:
                p = os.path.join(ROOT, rel)
                if rel == REJET_SHARED:
                    z.writestr(PREFIX + rel, strip_status(p))
                else:
                    z.write(p, PREFIX + rel)
            for rel in CATALOG_DATA_DIRS + CATALOG_COVER_DIRS:
                for base, _dirs, names in os.walk(os.path.join(ROOT, rel)):
                    for n in sorted(names):
                        full = os.path.join(base, n)
                        z.write(full, PREFIX + os.path.relpath(full, ROOT).replace(os.sep, "/"))
            z.writestr(PREFIX + "README-catalogs.txt", README)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return kept


def _excluded(rel):
    return rel in APP_EXCLUDE_FILES or rel in CATALOG_JSONS or rel.startswith(APP_EXCLUDE_DIRS)


CRLF, LF = b"\r\n", b"\n"


def committed(rel):
    """A file as committed at HEAD, with the line endings this checkout uses for it (Windows .bat files
    need CRLF): the file on disk when it has no uncommitted changes, else HEAD's copy."""
    full = os.path.join(ROOT, rel)
    clean = subprocess.run(["git", "diff", "--quiet", "HEAD", "--", rel], cwd=ROOT).returncode == 0
    if clean and os.path.isfile(full):
        with open(full, "rb") as f:
            return f.read()
    data = git("show", f"HEAD:{rel}")
    if os.path.isfile(full):
        with open(full, "rb") as f:
            crlf_here = CRLF in f.read()
        if crlf_here and CRLF not in data:
            data = data.replace(LF, CRLF)
    return data


def build_patch(old_zip, out_zip):
    """The files new or changed since an earlier app zip (see the module notes). Returns (changed, gone)."""
    def same(a, b):
        return a.replace(CRLF, LF) == b.replace(CRLF, LF)
    with zipfile.ZipFile(old_zip) as z:
        old = {n[len(PREFIX):]: z.read(n) for n in z.namelist()
               if n.startswith(PREFIX) and not n.endswith("/") and n != PREFIX + "version.json"}
    listed = git("ls-tree", "-r", "-z", "--name-only", "HEAD").decode("utf-8").split(chr(0))
    now = [r for r in listed if r and not _excluded(r)]
    changed = []
    with zipfile.ZipFile(out_zip, "w", zipfile.ZIP_DEFLATED) as z:
        for rel in now:
            data = committed(rel)
            if rel in old and same(old[rel], data):
                continue
            z.writestr(PREFIX + rel, data)
            changed.append(rel)
        gone = sorted(set(old) - set(now))
        head = git("log", "-1", "--format=%h %cs", "HEAD").decode().split()
        lines = [f"Otome CD Collection update ({head[1]}, {head[0]}), for {os.path.basename(old_zip)}.", "",
                 "Close the app, then unzip this over your Otome CD Collection folder and say Yes to replacing",
                 "files. Your library (the data folder) isn't touched. Start the app again with run.bat.", "",
                 f"New or changed ({len(changed)}):", *[f"  {r}" for r in changed]]
        if gone:
            lines += ["", "No longer used (safe to delete, harmless to keep):", *[f"  {r}" for r in gone]]
        z.writestr(PREFIX + "UPDATE-README.txt", "\r\n".join(lines) + "\r\n")
    return changed, gone


def main():
    if len(sys.argv) > 2 and sys.argv[1] == "--patch":
        old_zip = sys.argv[2]
        version = sys.argv[3] if len(sys.argv) > 3 else date.today().strftime("%Y.%m.%d")
        out_dir = sys.argv[4] if len(sys.argv) > 4 else os.path.join(ROOT, "dist", "release")
        os.makedirs(out_dir, exist_ok=True)
        out = os.path.join(out_dir, f"Otome-CD-Collection-{version}-update.zip")
        changed, gone = build_patch(old_zip, out)
        print(f"{out}  {len(changed)} new or changed files, {os.path.getsize(out) / 1e6:.1f} MB"
              + (f"; {len(gone)} no longer used" if gone else ""))
        return
    version = sys.argv[1] if len(sys.argv) > 1 else date.today().strftime("%Y.%m.%d")
    out_dir = sys.argv[2] if len(sys.argv) > 2 else os.path.join(ROOT, "dist", "release")
    os.makedirs(out_dir, exist_ok=True)
    app_zip = os.path.join(out_dir, f"Otome-CD-Collection-{version}.zip")
    cat_zip = os.path.join(out_dir, f"Otome-CD-Catalogs-{version}.zip")
    n = build_app(app_zip)
    print(f"{app_zip}  {n} files, {os.path.getsize(app_zip) / 1e6:.1f} MB")
    kept = build_catalogs(cat_zip)
    print(f"{cat_zip}  {os.path.getsize(cat_zip) / 1e6:.1f} MB; catalogs:", ", ".join(f"{s} {c}" for s, c in kept))


if __name__ == "__main__":
    main()
