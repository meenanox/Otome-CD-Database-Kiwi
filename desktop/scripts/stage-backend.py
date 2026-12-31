"""Stage only the program files the Python server needs under tools/build/backend.

Never copies data/, LOGS/, personal JSONS, tokens or the owner's library. Tracked code is copied
from the current working tree (so uncommitted changes being built are included). The shared
catalog seed is built separately by build-seed.py.
"""
import json
import os
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DEST = ROOT / "tools" / "build" / "backend"

PREFIXES = ("src/core/", "src/audio/", "src/importers/", "src/scanning/", "src/meta/",
            "src/static/", "src/mobile/web/", "src/mobile/pc/", "src/bats/", "src/requirements.txt",
            "tools/")
ROOT_FILES = {"app.py"}


def tracked():
    # Include new files in the working tree, not only what is already in the index.
    out = subprocess.run(["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
                         cwd=ROOT, check=True, capture_output=True).stdout
    return [p.decode("utf-8") for p in out.split(b"\0") if p]


def wanted(rel):
    return rel in ROOT_FILES or rel.startswith(PREFIXES)


def copy_file(rel):
    src = ROOT / rel
    if not src.is_file():
        return 0
    dest = DEST / rel
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dest)
    return 1


def main():
    if DEST.exists():
        shutil.rmtree(DEST)
    DEST.mkdir(parents=True)
    count = sum(copy_file(rel) for rel in tracked() if wanted(rel))

    # The phone app offered by Pair mobile: only the release named by latest.json.
    latest = ROOT / "tools" / "dist" / "mobile" / "latest.json"
    if latest.is_file():
        info = json.loads(latest.read_text(encoding="utf-8-sig"))
        apk = ROOT / "tools" / "dist" / "mobile" / os.path.basename(info.get("file", ""))
        dest = DEST / "dist" / "mobile"
        dest.mkdir(parents=True, exist_ok=True)
        shutil.copy2(latest, dest / "latest.json")
        if apk.is_file():
            shutil.copy2(apk, dest / apk.name)
        else:
            print("WARNING: the APK named by latest.json was not found; Pair mobile's download will be missing.")

    version = json.loads((ROOT / "desktop" / "package.json").read_text(encoding="utf-8"))["version"]
    commit = subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True).stdout.strip()
    (DEST / "version.json").write_text(json.dumps({"version": version, "commit": commit}, indent=1), encoding="utf-8")
    # keep the package version visible to the app without copying package.json
    print(f"Staged {count} program files + phone APK and version.json in {DEST}")


if __name__ == "__main__":
    main()
