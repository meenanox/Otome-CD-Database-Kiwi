"""core/zip_export.py: Zip and Export a CD's folder, with a name scheme and an optional password."""
import hashlib
import io
import os
import subprocess
import sys
import tempfile
import time
import zipfile

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))
from core import db, zip_export as zx  # noqa: E402
from scanning import archives  # noqa: E402

tmp = tempfile.mkdtemp()
# This module inserts CDs at import time, so give it its own library first: under pytest conftest.py does
# that, but tests/_run_tests.py and ad-hoc runs don't, and this must never write the real data/collection.db.
db.DATA_DIR = os.path.join(tmp, "data")
db.DB_PATH = os.path.join(db.DATA_DIR, "collection.db")
db.COVERS_DIR = os.path.join(db.DATA_DIR, "covers")
db._con = None
archives.ARCHIVES_DIR = os.path.join(tmp, "arch")
SRC = os.path.join(tmp, "lib", "Corpse†Heart 3rd Night クー CV.豊永利行")
os.makedirs(os.path.join(SRC, "scans"))
FILES = {"01 プロローグ.flac": os.urandom(40000), "02 夜.flac": os.urandom(30000), "scans/cover.jpg": b"jpg" * 500,
         "readme.txt": "テスト".encode("utf-8")}
for rel, data in FILES.items():
    with open(os.path.join(SRC, rel), "wb") as f:
        f.write(data)
CD = db.insert_cd({"title": "Corpse†Heart 3rd Night: クー?", "release_date": "2019-05-22", "catalog_no": "CHCD-0003"})
OUT = os.path.join(tmp, "out")
os.makedirs(OUT)


def wait(job):
    for _ in range(600):
        j = zx.get_job(job["id"])
        if j["state"] != "running":
            return j
        time.sleep(0.05)
    raise AssertionError("job never finished")


def snapshot(folder):
    out = {}
    for d, _, fs in os.walk(folder):
        for f in fs:
            p = os.path.join(d, f)
            out[os.path.relpath(p, folder)] = (os.path.getmtime(p), hashlib.md5(open(p, "rb").read()).hexdigest())
    return out


def test_names():
    cd = db.get_cd(CD)
    assert zx.base_name(cd, "catalog") == "CHCD-0003"
    assert zx.base_name(cd, "title_date") == "Corpse†Heart 3rd Night： クー？ (2019-05-22)"
    assert zx.base_name(cd, "tag", tag="camcf") == "[camcf] Corpse†Heart 3rd Night： クー？"
    assert zx.base_name(cd, "custom", custom="my/rip.zip") == "my／rip"
    assert zx.clean_name("CON") == "_CON" and zx.clean_name("a. . ") == "a"
    for scheme, kw in (("tag", {}), ("custom", {"custom": "  "}), ("nope", {})):
        with pytest.raises(zx.ZipExportError):
            zx.base_name(cd, scheme, **kw)
    with pytest.raises(zx.ZipExportError, match="catalogue"):
        zx.base_name(db.get_cd(db.insert_cd({"title": "x"})), "catalog")


def test_plan_defaults_beside_folder_and_refuses_inside():
    p = zx.plan(CD, SRC, "catalog")
    assert p["out_dir"] == os.path.dirname(SRC) and p["name"] == "CHCD-0003.zip" and p["files"] == 4
    with pytest.raises(zx.ZipExportError, match="outside"):
        zx.plan(CD, SRC, "catalog", out_dir=os.path.join(SRC, "scans"))
    with pytest.raises(zx.ZipExportError, match="isn't there"):
        zx.plan(CD, os.path.join(tmp, "missing"), "catalog", out_dir=OUT)


def test_zip_without_password_keeps_source_and_never_overwrites():
    before = snapshot(SRC)
    j = wait(zx.start(CD, SRC, "custom", custom="plain", out_dir=OUT))
    assert j["state"] == "done", j
    with zipfile.ZipFile(j["path"]) as z:
        assert {i.filename: z.read(i) for i in z.infolist() if not i.is_dir()} == FILES
    assert snapshot(SRC) == before
    j2 = wait(zx.start(CD, SRC, "custom", custom="plain", out_dir=OUT))
    assert j2["state"] == "done" and os.path.basename(j2["path"]) == "plain (2).zip"
    assert not [f for f in os.listdir(OUT) if f.endswith(".tmp")]


@pytest.mark.skipif(not zx.seven_zip(), reason="needs 7-Zip")
@pytest.mark.parametrize("enc", ["aes256", "zipcrypto"])
def test_zip_with_password(enc):
    before = snapshot(SRC)
    j = wait(zx.start(CD, SRC, "title_date", out_dir=OUT, password="p@ss -word!", encryption=enc))
    assert j["state"] == "done", j
    assert j["name"] in ("Corpse†Heart 3rd Night： クー？ (2019-05-22).zip", "Corpse†Heart 3rd Night： クー？ (2019-05-22) (2).zip") and "password" in j and j["password"] is True
    assert "p@ss" not in repr(j)
    with zipfile.ZipFile(j["path"]) as z:
        names = {i.filename for i in z.infolist() if not i.is_dir()}
        assert names == set(FILES)
        assert all(i.flag_bits & 0x1 for i in z.infolist() if not i.is_dir())     # encrypted
        if enc == "zipcrypto":
            assert z.read("readme.txt", pwd="p@ss -word!".encode("utf-8")) == FILES["readme.txt"]
    exe = zx.seven_zip()
    bad = subprocess.run([exe, "t", "-pwrong", j["path"]], capture_output=True, stdin=subprocess.DEVNULL)
    assert bad.returncode != 0
    ok = subprocess.run([exe, "t", "-pp@ss -word!", j["path"]], capture_output=True, stdin=subprocess.DEVNULL)
    assert ok.returncode == 0
    assert snapshot(SRC) == before


def test_archive_source_is_unpacked_copy_and_archive_untouched():
    arc = os.path.join(tmp, "lib", "cd.zip")
    with zipfile.ZipFile(arc, "w") as z:
        for rel, data in FILES.items():
            z.writestr("inner/" + rel, data)
    st = os.stat(arc)
    sha = hashlib.md5(open(arc, "rb").read()).hexdigest()
    j = wait(zx.start(CD, arc, "custom", custom="from-archive", out_dir=OUT))
    assert j["state"] == "done", j
    with zipfile.ZipFile(j["path"]) as z:
        names = {i.filename for i in z.infolist() if not i.is_dir()}
    assert names == {"inner/" + r for r in FILES}, names          # no .extracted marker
    assert os.stat(arc).st_mtime == st.st_mtime and hashlib.md5(open(arc, "rb").read()).hexdigest() == sha


def test_non_ascii_password_is_refused():
    with pytest.raises(zx.ZipExportError, match="English letters"):
        zx.start(CD, SRC, "catalog", out_dir=OUT, password="パスワード")


def test_password_without_7zip_is_refused(monkeypatch):
    monkeypatch.setattr(zx, "seven_zip", lambda: None)
    with pytest.raises(zx.ZipExportError, match="7-Zip"):
        zx.start(CD, SRC, "catalog", out_dir=OUT, password="x")


def test_split_option_makes_parts_when_over_the_limit(monkeypatch):
    monkeypatch.setattr(zx, "SPLIT_BYTES", 50000)
    p = zx.plan(CD, SRC, "custom", custom="split", out_dir=OUT, split=True)
    assert p["split"] is True and p["split_bytes"] == 50000
    j = wait(zx.start(CD, SRC, "custom", custom="split", out_dir=OUT, split=True))
    assert j["state"] == "done", j
    parts = j["parts"]
    assert len(parts) > 1 and [x["name"] for x in parts] == [f"split.zip.{i:03d}" for i in range(1, len(parts) + 1)]
    assert all(x["size"] <= 50000 for x in parts) and sum(x["size"] for x in parts) == j["size"]
    assert not os.path.exists(os.path.join(OUT, "split.zip"))
    with open(parts[0]["path"], "rb") as f:
        data = f.read()
    for x in parts[1:]:
        with open(x["path"], "rb") as f:
            data += f.read()
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        assert {i.filename: z.read(i) for i in z.infolist() if not i.is_dir()} == FILES
    assert not [f for f in os.listdir(OUT) if f.endswith(".tmp")]


def test_split_option_leaves_a_small_zip_as_one_file():
    j = wait(zx.start(CD, SRC, "custom", custom="small", out_dir=OUT, split=True))
    assert j["state"] == "done", j
    assert len(j["parts"]) == 1 and j["path"].endswith("small.zip") and os.path.isfile(j["path"])


# ---------------------------------------------------------------- several CDs → one zip

def _many_setup():
    a = os.path.join(tmp, "lib", "UNDER DOLL vol1")
    b = os.path.join(tmp, "lib", "UNDER DOLL vol2")
    for d, tag in ((a, b"A"), (b, b"B")):
        os.makedirs(os.path.join(d, "bonus"), exist_ok=True)
        for rel in ("01.mp3", "bonus/fs.mp3"):
            with open(os.path.join(d, rel), "wb") as f:
                f.write(tag * 3000)
    ca = db.insert_cd({"title": "UNDER:DOLL 1", "release_date": "2020-01-01", "catalog_no": "UD-1", "audio_dir": a})
    cb = db.insert_cd({"title": "UNDER:DOLL 2", "audio_dir": b})
    none = db.insert_cd({"title": "no folder"})
    dup = db.insert_cd({"title": "same folder", "audio_dir": a})
    return a, b, ca, cb, none, dup


def test_many_plan_names_and_skips():
    a, b, ca, cb, none, dup = _many_setup()
    p = zx.plan_many([ca, cb, none, dup], "UNDER:DOLL", "folder", out_dir=OUT)
    assert p["name"].startswith("UNDER：DOLL") and [i["inner"] for i in p["items"]] == ["UNDER DOLL vol1", "UNDER DOLL vol2"]
    assert {k["cd_id"] for k in p["skipped"]} == {none, dup} and p["files"] == 4
    assert zx.plan_many([ca, cb], "x")["out_dir"] == os.path.dirname(a)       # the folder both share
    p = zx.plan_many([ca, cb], "x", "catalog", out_dir=OUT)
    assert [i["inner"] for i in p["items"]] == ["UD-1 UNDER：DOLL 1", "UNDER：DOLL 2"]
    with pytest.raises(zx.ZipExportError, match="name"):
        zx.plan_many([ca], "  ", out_dir=OUT)
    with pytest.raises(zx.ZipExportError, match="outside"):
        zx.plan_many([ca], "x", out_dir=os.path.join(a, "bonus"))
    with pytest.raises(zx.ZipExportError, match="None of"):
        zx.plan_many([none], "x", out_dir=OUT)


def test_many_without_password():
    a, b, ca, cb, *_ = _many_setup()
    before = snapshot(a), snapshot(b)
    j = wait(zx.start_many([ca, cb], "together", "title_date", out_dir=OUT))
    assert j["state"] == "done", j
    with zipfile.ZipFile(j["path"]) as z:
        names = {i.filename for i in z.infolist() if not i.is_dir()}
    assert names == {"UNDER：DOLL 1 (2020-01-01)/01.mp3", "UNDER：DOLL 1 (2020-01-01)/bonus/fs.mp3",
                     "UNDER：DOLL 2/01.mp3", "UNDER：DOLL 2/bonus/fs.mp3"}
    assert (snapshot(a), snapshot(b)) == before


@pytest.mark.skipif(not zx.seven_zip(), reason="needs 7-Zip")
def test_many_with_password_leaves_folders_intact():
    a, b, ca, cb, *_ = _many_setup()
    before = snapshot(a), snapshot(b)
    j = wait(zx.start_many([ca, cb], "locked", "folder", out_dir=OUT, password="pw"))
    assert j["state"] == "done", j
    with zipfile.ZipFile(j["path"]) as z:
        infos = [i for i in z.infolist() if not i.is_dir()]
        assert {i.filename for i in infos} == {"UNDER DOLL vol1/01.mp3", "UNDER DOLL vol1/bonus/fs.mp3",
                                               "UNDER DOLL vol2/01.mp3", "UNDER DOLL vol2/bonus/fs.mp3"}
        assert all(i.flag_bits & 0x1 for i in infos)
    assert (snapshot(a), snapshot(b)) == before


def test_many_includes_archive_cd():
    arc = os.path.join(tmp, "lib", "packed.zip")
    with zipfile.ZipFile(arc, "w") as z:
        z.writestr("t.mp3", b"zz" * 100)
    a, b, ca, *_ = _many_setup()
    cz = db.insert_cd({"title": "Packed", "audio_dir": arc})
    j = wait(zx.start_many([ca, cz], "with-archive", "folder", out_dir=OUT))
    assert j["state"] == "done", j
    with zipfile.ZipFile(j["path"]) as z:
        names = {i.filename for i in z.infolist() if not i.is_dir()}
    assert "packed/t.mp3" in names and not any(n.endswith(archives.DONE) for n in names)


def test_subtitles_only_skips_an_archive_that_has_none():
    """An archive CD's audio only appears after unpacking, so plan_many can't drop it: the run must, or a
    subtitles-only zip would (with 7-Zip) pack the whole audio folder and fail its own check."""
    arc = os.path.join(tmp, "lib", "no-subs.zip")
    with zipfile.ZipFile(arc, "w") as z:
        z.writestr("t.mp3", b"zz" * 100)
    a, b, ca, *_ = _many_setup()
    with open(os.path.join(a, "bonus", "01.srt"), "w", encoding="utf-8") as f:
        f.write("1\n00:00:01,000 --> 00:00:02,000\nこんにちは\n")
    cz = db.insert_cd({"title": "Packed no subs", "audio_dir": arc})
    j = wait(zx.start_many([ca, cz], "subs-only", "folder", out_dir=OUT, subs="jp"))
    assert j["state"] == "done", j
    assert j["cds"] == 1 and any(k["cd_id"] == cz for k in j["skipped"])
    with zipfile.ZipFile(j["path"]) as z:
        names = {i.filename for i in z.infolist() if not i.is_dir()}
    assert names == {"UNDER DOLL vol1/bonus/01.srt"}, names      # no audio from the archive
