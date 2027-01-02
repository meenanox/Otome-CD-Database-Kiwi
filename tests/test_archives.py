"""archives.py: link a CD to a .zip / .7z, unpack once, scan like a folder."""
import os
import shutil
import subprocess
import sys
import tempfile
import zipfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))
tmp = tempfile.mkdtemp()
from core import db as _db
_db.DATA_DIR = os.path.join(tmp, "data")
os.makedirs(_db.DATA_DIR, exist_ok=True)
from core import collection as _collection
_collection.set_options(archive_mode="unzip")
from scanning import archives
from audio import transcribe

archives.ARCHIVES_DIR = os.path.join(tmp, "arch")


def make_zip(path):
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("憑かれた男/01 憑かれた男.mp3", b"x")
        z.writestr("憑かれた男/01 憑かれた男.srt", "1\n00:00:01,000 --> 00:00:02,000\nhi\n")
        z.writestr("02 Birthday.wav", b"x")


z = os.path.join(tmp, "cd.zip")
make_zip(z)
assert archives.is_archive(z) and not archives.is_archive(tmp)
# lists never unpack on their own: an archive nobody opened yet just reports it
try:
    transcribe.scan(z)
    raise SystemExit("scan unpacked an archive by itself")
except archives.ArchiveError as e:
    assert "unpacked" in str(e)
d = archives.extract(z)
assert d == archives.effective(z) and os.path.isfile(os.path.join(d, "02 Birthday.wav"))
tracks = {t["name"]: t for t in transcribe.scan(z)}
assert set(tracks) == {"01 憑かれた男.mp3", "02 Birthday.wav"}, tracks
assert tracks["01 憑かれた男.mp3"]["transcript"] and not tracks["02 Birthday.wav"]["transcript"]
assert transcribe.resolve(z, os.path.join("憑かれた男", "01 憑かれた男.mp3"))
assert not transcribe.resolve(z, os.path.join("..", "cd.zip"))
assert archives.folder(z) == d

# zip-slip is refused
evil = os.path.join(tmp, "evil.zip")
with zipfile.ZipFile(evil, "w") as zf:
    zf.writestr("../../escape.mp3", b"x")
try:
    archives.extract(evil)
    raise SystemExit("zip-slip not rejected")
except archives.ArchiveError:
    pass
assert not os.path.exists(archives.effective(evil))

tool = archives.find_tool()
if tool and tool[0] == "7z":
    src = os.path.join(tmp, "src")
    os.makedirs(src)
    open(os.path.join(src, "01 Track.flac"), "wb").write(b"x")
    sz = os.path.join(tmp, "cd7.7z")
    subprocess.run([tool[1], "a", "-bso0", sz, os.path.join(src, "*")], check=True)
    archives.extract(sz)
    assert [t["name"] for t in transcribe.scan(sz)] == ["01 Track.flac"]
else:
    print("7-Zip not installed; skipped .7z check")

shutil.rmtree(tmp, ignore_errors=True)
print("ok")
