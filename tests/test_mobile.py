"""Mobile Lite guards (docs/specs/2026-11-05-mobile-lite-design.md).

- The phone bundle (src/mobile/shared_python.txt) imports on its own, without PC-only modules.
- Every PC source is either on the phone or named PC-only.
- The data-folder override the phone uses changes nothing when it isn't set.
- On the mobile-build branch, the desktop UI (src/static/) is identical to main.
"""
import json
import os
import shutil
import subprocess
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))
sys.path.insert(0, os.path.join(ROOT, "src", "mobile"))
import build_shared_python  # noqa: E402

PC_ONLY_MODULES = ("importers.otomex", "importers.hibiki", "importers.myimport",
                   "importers.otome18x", "importers.pokedora", "scanning", "audio", "meta", "tools")

PHONE_CHECK = """
import json, sys
sys.path.insert(0, ".")
import importers, core.pricewatch, core.shopping, core.secondhand, core.genre_tags
loaded = sorted(m for m in sys.modules if m.split(".")[0] in ("importers", "core", "scanning", "audio", "meta", "tools"))
print(json.dumps({"sources": sorted(importers.SOURCES), "pc_only": list(importers.PC_ONLY),
                  "loaded": loaded, "genres": len(core.genre_tags.names())}))
"""


def _run(code, cwd, **env):
    full = {k: v for k, v in os.environ.items() if not k.startswith("OTOME_")} | env
    r = subprocess.run([sys.executable, "-I", "-c", code], cwd=cwd, env=full,
                       capture_output=True, text=True, encoding="utf-8")
    assert r.returncode == 0, r.stderr
    return r.stdout


@pytest.fixture(scope="module")
def phone(tmp_path_factory):
    out = tmp_path_factory.mktemp("phone")
    py, assets = build_shared_python.build(str(out / "bundle"))
    res = json.loads(_run(PHONE_CHECK, py, OTOME_DATA_DIR=str(out / "data"),
                          OTOME_JSON_DIR=os.path.join(assets, "json")))
    return res, out


def test_phone_bundle_imports_without_pc_only_modules(phone):
    res, _ = phone
    bad = [m for m in res["loaded"] if m.startswith(PC_ONLY_MODULES)]
    assert not bad, f"phone bundle pulled in PC-only modules: {bad}"


def test_phone_bundle_writes_only_to_its_data_dir(phone):
    res, out = phone
    assert res["genres"] > 0, "dlsite_genres.json asset wasn't found through OTOME_JSON_DIR"
    assert not os.path.exists(os.path.join(out, "bundle", "python", "data"))


def test_every_pc_source_is_on_the_phone_or_pc_only(phone):
    from importers import SOURCES
    res, _ = phone
    phone_keys, pc_only = set(res["sources"]), set(res["pc_only"])
    assert not phone_keys & pc_only
    assert set(SOURCES) - phone_keys - pc_only == set(), \
        "new PC source: add it to the phone's importers/__init__.py or to PC_ONLY"
    assert phone_keys | pc_only >= set(SOURCES)


def test_data_dir_override_only_when_set(tmp_path):
    code = "import sys; sys.path.insert(0, 'src'); from core import db; print(db.DATA_DIR); print(db.JSON_DIR)"
    plain = _run(code, ROOT).splitlines()
    assert plain == [os.path.join(ROOT, "data"), os.path.join(ROOT, "data", "JSONS")]
    moved = _run(code, ROOT, OTOME_DATA_DIR=str(tmp_path / "d"), OTOME_JSON_DIR=str(tmp_path / "j")).splitlines()
    assert moved == [str(tmp_path / "d"), str(tmp_path / "j")]


def _git(*args):
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True)


@pytest.mark.skipif(shutil.which("git") is None, reason="git not installed")
def test_desktop_ui_unchanged_on_mobile_build():
    branch = _git("rev-parse", "--abbrev-ref", "HEAD").stdout.strip()
    if branch != "mobile-build":
        pytest.skip("only guards the mobile-build branch")
    if _git("rev-parse", "--verify", "--quiet", "main").returncode:
        pytest.skip("no local main branch to compare with")
    # Only what mobile-build itself changed (committed or not) since it last met main;
    # main's own newer UI work isn't this branch's doing.
    base = _git("merge-base", "main", "HEAD").stdout.strip()
    changed = _git("diff", "--name-only", base, "--", "src/static/").stdout.splitlines()
    assert not changed, f"mobile-build must not change the desktop UI: {changed}"
