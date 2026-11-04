"""core/zip_export.py: Zip and Export a CD's folder, with a name scheme and an optional password."""
import hashlib
import os
import subprocess
import sys
import tempfile
import time
import zipfile

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from core import db, zip_export as zx  # noqa: E402
from scanning import archives  # noqa: E402

tmp = tempfile.mkdtemp()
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
