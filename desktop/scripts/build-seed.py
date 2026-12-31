"""Build the shared offline catalog seed for a brand-new desktop library.

Mirrors tools/package_release.py: shared catalog sources only, raw scrapes, covers and the
women's pokedora export. Never includes the owner's library, import snapshot, tokens or logs.
"""
import os
import shutil
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SEED = ROOT / "tools" / "build" / "seed"
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))
from tools import package_release as pr  # noqa: E402


def copy(src, dest):
    src = Path(src)
    if not src.exists():
        return False
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    if src.is_dir():
        shutil.copytree(src, dest, dirs_exist_ok=True)
    else:
        shutil.copy2(src, dest)
    return True


def main():
    full = "--all" in sys.argv[1:]
    shared, extra, cover_dirs = ((pr.ALL_SHARED, pr.ALL_EXTRA, pr.ALL_COVER_DIRS) if full
                                 else (pr.SHARED, pr.EXTRA, pr.COVER_DIRS))
    if SEED.exists():
        shutil.rmtree(SEED)
    SEED.mkdir(parents=True)

    # shareable catalogs (the .gitignore keeps raw scrapes/personal exports out; includes genre/tag tables)
    out = pr.subprocess.run(["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard", "--", "data/JSONS"],
                            cwd=ROOT, check=True, capture_output=True).stdout
    for raw in out.split(b"\0"):
        if not raw:
            continue
        rel = raw.decode("utf-8")
        src = ROOT / rel
        if not src.is_file():
            continue
        dest = SEED / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        if rel == pr.REJET:
            dest.write_bytes(pr.rejet_without_status(src.read_bytes()))
        else:
            shutil.copy2(src, dest)

    for rel in extra:
        if not copy(ROOT / rel, SEED / rel):
            print("  (not present, skipped)", rel)
    for rel, dest in pr.IMPORTS.items():
        copy(ROOT / rel, SEED / dest)
    for rel in cover_dirs:
        src = ROOT / rel
        if src.is_dir():
            dest = SEED / rel
            dest.mkdir(parents=True, exist_ok=True)
            for f in sorted(src.iterdir()):
                if f.is_file():
                    shutil.copy2(f, dest / f.name)

    # the shared catalogs, filtered from the local catalog database
    db_dest = SEED / "data" / "catalogs" / "catalogs.db"
    db_dest.parent.mkdir(parents=True, exist_ok=True)
    kept = pr.shared_catalogs(db_dest, shared)

    # make sure no lock/journal or personal file slipped in
    for junk in SEED.rglob("*-wal"):
        junk.unlink()
    for junk in SEED.rglob("*-shm"):
        junk.unlink()
    size = sum(p.stat().st_size for p in SEED.rglob("*") if p.is_file())
    print(f"Seed ready at {SEED} ({size / 1024 / 1024:.0f} MB)")
    print("catalogs:", ", ".join(f"{s} {n}" for s, n in kept))


if __name__ == "__main__":
    main()
