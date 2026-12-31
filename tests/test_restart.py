"""The ⏻ Restart app button: core/restart.py, and the two calls the page makes.

The restart itself replaces the process (os.execv), so the tests never let it run for real: they stub
execv, and the route is only checked for refusing to restart a listener that isn't the app's own.
"""
import json
import os
import sys
import threading
import time
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))

from core import restart


def test_a_request_is_noticed_and_can_be_cancelled():
    restart.cancel()
    assert restart.requested() is False
    assert restart.request() is True
    assert restart.requested() is True
    restart.cancel()
    assert restart.requested() is False


def test_the_command_is_the_same_interpreter_and_script(monkeypatch):
    monkeypatch.setattr(sys, "argv", ["app.py", "--port", "8779", "--no-browser"])
    cmd = restart.command()
    assert cmd[0] == sys.executable
    assert os.path.isabs(cmd[1]) and os.path.basename(cmd[1]) == "app.py"
    assert cmd[2:] == ["--port", "8779", "--no-browser"]


def test_perform_swaps_the_process_image(monkeypatch):
    seen = {}
    monkeypatch.setattr(restart.os, "execv", lambda path, argv: seen.update(path=path, argv=argv))
    monkeypatch.delenv(restart.RELAUNCH_ENV, raising=False)
    monkeypatch.setattr(sys, "argv", ["app.py", "--port", "8779"])
    assert restart.perform() is True
    assert seen["path"] == sys.executable
    script = seen["argv"][1]
    assert script.strip('"').endswith("app.py")
    if os.name == "nt":
        # os.execv joins the arguments itself and quotes nothing: a path with spaces must bring its own
        # quotes, or the fresh process starts as "python D:\CLAUDE" and the app is gone
        assert script.startswith('"') == script.endswith('"') == (" " in script)
        assert restart._quoted(r"D:\my apps\app.py") == r'"D:\my apps\app.py"'
        assert seen["argv"][2] == "--port"
    # the fresh process must not open another browser tab: the page is already there
    assert os.environ.get(restart.RELAUNCH_ENV) == "1"


def test_perform_falls_back_to_a_new_window(monkeypatch):
    def boom(path, argv):
        raise OSError("no exec from here")
    started, exited = {}, {}
    monkeypatch.setattr(restart.os, "execv", boom)
    monkeypatch.setattr(restart.subprocess, "Popen", lambda argv, **kw: started.update(argv=argv, kw=kw))
    monkeypatch.setattr(restart.os, "_exit", lambda code: exited.update(code=code))
    assert restart.perform([sys.executable, os.path.abspath("app.py")]) is None
    assert started["argv"][1].endswith("app.py") and exited["code"] == 0


def test_newest_change_only_counts_python_files(tmp_path):
    old = tmp_path / "app.py"
    old.write_text("")
    notes = tmp_path / "notes.txt"
    notes.write_text("")
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_new.py").write_text("")      # tests aren't loaded by the running app
    now = time.time()
    os.utime(old, (now - 100, now - 100))
    os.utime(notes, (now + 60, now + 60))
    os.utime(tmp_path / "tests" / "test_new.py", (now + 90, now + 90))
    assert restart.newest_change(str(tmp_path)) == pytest.approx(now - 100, abs=2)


def test_status_describes_the_running_copy(monkeypatch):
    monkeypatch.setattr(restart, "STARTED", time.time() - 30)
    monkeypatch.setattr(restart, "code_changed", lambda *a, **k: False)
    restart.cancel()
    s = restart.status(8779, busy=2)
    assert s["port"] == 8779 and s["busy"] == 2 and s["pid"] == os.getpid()
    assert 29 <= s["uptime_s"] <= 33 and s["code_changed"] is False and s["restarting"] is False


def test_supervised_runs_are_restarted_by_run_bat(monkeypatch):
    monkeypatch.delenv(restart.SUPERVISED_ENV, raising=False)
    assert restart.supervised() is False
    monkeypatch.setenv(restart.SUPERVISED_ENV, "1")
    assert restart.supervised() is True


def test_leave_way_exits_with_the_code_run_bat_waits_for(monkeypatch):
    monkeypatch.setenv(restart.SUPERVISED_ENV, "1")
    with pytest.raises(SystemExit) as e:
        restart.leave_way()
    assert e.value.code == restart.EXIT_CODE


def test_leave_way_replaces_the_process_when_nothing_is_watching(monkeypatch):
    monkeypatch.delenv(restart.SUPERVISED_ENV, raising=False)
    called = {}
    monkeypatch.setattr(restart, "perform", lambda: called.setdefault("ran", True))
    restart.leave_way()
    assert called["ran"] is True


# ---------------------------------------------------------------- the page's two calls
@pytest.fixture()
def server():
    import app
    srv = ThreadingHTTPServer(("127.0.0.1", 0), app.Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{srv.server_port}", srv
    finally:
        srv.shutdown()


def test_status_route(server):
    base, _ = server
    d = json.load(urllib.request.urlopen(base + "/api/app/status"))
    assert d["pid"] == os.getpid() and d["started"] <= time.time()
    assert set(d) >= {"started", "uptime_s", "code_changed", "busy", "restarting"}


def test_restart_route_will_not_restart_a_listener_that_is_not_the_app(server):
    base, _ = server      # the fixture's server is not marked main_listener, like the phone's listener
    req = urllib.request.Request(base + "/api/app/restart", data=b"{}", method="POST",
                                 headers={"Content-Type": "application/json"})
    with pytest.raises(urllib.error.HTTPError) as e:
        urllib.request.urlopen(req)
    assert e.value.code == 409
    assert restart.requested() is False
