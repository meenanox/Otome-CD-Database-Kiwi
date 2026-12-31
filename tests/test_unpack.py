"""Main Collection's "Include archives": .zip / .7z / .rar are unpacked next to themselves and imported,
password-protected ones are skipped, and with "Delete" on the archive goes to the Recycle Bin."""
import os, subprocess, sys, tempfile, time, zipfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))
from core import db
d = tempfile.mkdtemp()
db.DATA_DIR, db.COVERS_DIR, db.DB_PATH = d, d + "/covers", d + "/c.db"
os.makedirs(db.COVERS_DIR)
from core import collection
from scanning import archives

root = os.path.join(d, "Audio Drama")
os.makedirs(root)


def make_zip(path, names):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with zipfile.ZipFile(path, "w") as z:
        for n in names:
            z.writestr(n, b"x" * 100)


# a zip holding one folder: no "Work\Work"; the inner name is kept when only it has the DLsite code
make_zip(os.path.join(root, "ドラマCD 01.zip"), ["RJ01234567 ドラマCD 01/01.mp3", "RJ01234567 ドラマCD 01/02.mp3"])
# loose tracks in the zip: they go in a folder named after it
make_zip(os.path.join(root, "Series", "Vol.2.zip"), ["01.mp3", "02.mp3"])
# a work imported earlier that was only an archive
only = os.path.join(root, "Only archive")
make_zip(os.path.join(only, "audio.zip"), ["01.mp3", "02.mp3"])
collection.save_settings(directories=[root])
early = db.insert_cd({"title": "Only archive", "audio_dir": only, "source": "folder", "source_id": "Only archive",
                      "voice_actors": [], "tags": []})
# and a password-protected one (7-Zip makes it, when installed)
tool = archives.find_tool()
locked = os.path.join(root, "Locked.7z")
if tool and tool[0] == "7z":
    src = os.path.join(d, "src")
    os.makedirs(src)
    open(os.path.join(src, "01.mp3"), "wb").write(b"x" * 100)
    subprocess.run([tool[1], "a", "-psecret", "-mhe=on", locked, os.path.join(src, "01.mp3")], capture_output=True, check=True)
    assert archives.needs_password(locked) is True
assert archives.needs_password(os.path.join(root, "Series", "Vol.2.zip")) is False


def scan():
    job = collection.start_scan()
    while job["state"] == "running":
        time.sleep(0.05)
    assert job["state"] == "done", job
    return job


# off by default: nothing is unpacked
job = scan()
assert job["unpacked"] == 0 and os.path.isfile(os.path.join(root, "Series", "Vol.2.zip"))

collection.set_options(unpack_archives=True, delete_archives=True)
job = scan()
assert job["unpacked"] == 3, job
assert job["password"] == (1 if os.path.exists(locked) else 0) and job["deleted"] == 3, job
work = os.path.join(root, "RJ01234567 ドラマCD 01")
assert sorted(os.listdir(work)) == [".unpacked-from", "01.mp3", "02.mp3"]
assert sorted(os.listdir(os.path.join(root, "Series", "Vol.2"))) == [".unpacked-from", "01.mp3", "02.mp3"]
assert not os.path.exists(os.path.join(root, "ドラマCD 01.zip"))            # in the Recycle Bin
if os.path.exists(locked):
    assert job["password_files"] == ["Locked.7z"] and not os.path.exists(os.path.join(root, "Locked"))
dirs = {os.path.normcase(c["audio_dir"]): c for c in db.list_cds()}
assert os.path.normcase(work) in dirs and dirs[os.path.normcase(work)]["catalog_no"] == "RJ01234567"
# folders imported by the first scan when they held only an archive get the unpacked tracks
assert [t["title"] for t in db.get_cd(early)["tracks"]] == ["01", "02"]
assert [t["title"] for t in dirs[os.path.normcase(os.path.join(root, "Series"))]["tracks"]] == ["01", "02"]
assert not any(n.endswith(".unpacking") for _, dns, _ in os.walk(root) for n in dns)

# nothing left to do on a re-scan
assert scan()["unpacked"] == 0

# with Delete off, an archive unpacked before is left alone and a folder of the same name is never touched
collection.set_options(delete_archives=False)
make_zip(os.path.join(root, "Again.zip"), ["01.mp3", "02.mp3"])
os.makedirs(os.path.join(root, "Taken"))
open(os.path.join(root, "Taken", "mine.txt"), "w").close()
make_zip(os.path.join(root, "Taken.zip"), ["01.mp3"])
job = scan()
assert job["unpacked"] == 1 and os.path.isfile(os.path.join(root, "Again.zip"))
assert os.listdir(os.path.join(root, "Taken")) == ["mine.txt"]
assert collection.unpack_archive(os.path.join(root, "Again.zip"))[0] == "done before"
print("ok")
