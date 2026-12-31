"""The program folder and the user's library folder are separate.

The desktop app keeps its code in the installed program folder and points OTOME_LIBRARY_DIR at the
library beside it (or at an existing folder). Browser mode uses the repo for both, as before.
"""
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _run(code, **env):
    full = {k: v for k, v in os.environ.items() if not k.startswith("OTOME_")}
    full.update(env)
    out = subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=full, capture_output=True, text=True, check=True)
    return out.stdout.strip().splitlines()


CODE = ("import sys; sys.path.insert(0, 'src'); from core import db; from audio import optional_tools as t; "
        "print(db.ROOT); print(db.LIBRARY_DIR); print(db.DATA_DIR); print(db.JSON_DIR); print(t.BIN)")


def test_browser_mode_uses_the_repo_for_everything():
    root, library, data, jsons, tools = _run(CODE)
    assert root == library == os.path.abspath(ROOT)
    assert data == os.path.join(root, "data")
    assert jsons == os.path.join(root, "data", "JSONS")
    assert tools == os.path.join(root, "tools", "bin")


def test_library_override_moves_writable_folders_not_the_program():
    library = os.path.join(tempfile_temp(), "my library")
    root, lib, data, jsons, tools = _run(CODE, OTOME_LIBRARY_DIR=library)
    assert root == os.path.abspath(ROOT)                    # program files stay in the app
    assert lib == library
    assert data == os.path.join(library, "data")
    assert jsons == os.path.join(library, "data", "JSONS")
    assert tools == os.path.join(library, "tools", "bin")


def test_explicit_data_and_json_overrides_still_win():
    library = os.path.join(tempfile_temp(), "lib")
    d, j = os.path.join(library, "other-data"), os.path.join(library, "other-json")
    _root, _lib, data, jsons, _tools = _run(CODE, OTOME_LIBRARY_DIR=library,
                                            OTOME_DATA_DIR=d, OTOME_JSON_DIR=j)
    assert data == d and jsons == j


def tempfile_temp():
    import tempfile
    return tempfile.mkdtemp()
