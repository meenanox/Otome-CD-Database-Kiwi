"""Restart the app in place, so a code change doesn't mean closing the window and starting again.

The page asks for a restart, the server loop stops, and the app then leaves the way it was started:

* started by run.bat (the usual case, SUPERVISED_ENV set) — it exits with EXIT_CODE and the batch file
  starts a fresh process in the same console window, over and over, so there is never a second window
  and never a "press any key" prompt sitting under the running app;
* started some other way (`python app.py` in a console) — it replaces its own process image
  (``os.execv``) with the same command line, so the console, the port and the page stay put.

Either way SQLite needs no goodbye (the database runs in WAL mode, so this is no different from the app
being closed) and the jobs in memory are gone afterwards, exactly as on a normal restart.
"""
import os
import subprocess
import sys
import threading
import time

STARTED = time.time()               # when this process started serving
RELAUNCH_ENV = "OTOME_RESTARTED"    # set for a restarted process: the browser tab is already open
SUPERVISED_ENV = "OTOME_SUPERVISED"  # set by run.bat, which restarts the app when it exits with EXIT_CODE
EXIT_CODE = 75                      # "restart me": anything else is a normal stop (run.bat pauses instead)
DELAY = 0.4                         # seconds between answering the request and stopping the server
SKIP_DIRS = {"data", "logs", "jsons", "desktop", "docs", "tests", "tools", "node_modules", "mobile",
             ".git", ".pytmp", "pytmp", ".pytest_cache", "__pycache__", ".impeccable", ".claude", ".tmp"}

_lock = threading.Lock()
_requested = threading.Event()


def request():
    """Ask for a restart; the server loop stops as soon as it can and main() does the rest."""
    with _lock:
        _requested.set()
    return True


def requested():
    return _requested.is_set()


def supervised():
    """True when run.bat is driving: it starts the app again when it exits with EXIT_CODE."""
    return os.environ.get(SUPERVISED_ENV) == "1"


def leave_way():
    """Act on a requested restart. Never returns: either exit and let run.bat start a fresh process in
    this same window, or replace this process image itself."""
    if supervised():
        sys.stdout.flush()
        sys.stderr.flush()
        sys.exit(EXIT_CODE)
    perform()


def cancel():
    """Forget an unfulfilled request (a restart that didn't happen, or a test)."""
    with _lock:
        _requested.clear()


def command():
    """The command that starts the app again: this interpreter, this script (absolute), same arguments."""
    script = os.path.abspath(sys.argv[0])
    if not os.path.isfile(script):            # not started as a script (imported, or a launcher)
        script = os.path.join(os.getcwd(), "app.py")
    return [sys.executable, script, *sys.argv[1:]]


def _quoted(arg):
    """os.execv on Windows joins the arguments with spaces and no quoting of its own, so the paths have
    to be quoted here — this project lives in "D:\\CLAUDE PROJECTS\\CLAUDE-OTOME 1"."""
    if os.name != "nt" or not arg:
        return arg
    return f'"{arg}"' if any(c in arg for c in " \t") else arg


def perform(argv=None):
    """Replace this process with a fresh copy. Returns True only if execv was faked (tests); on success
    in real life the process image is swapped and this never returns."""
    argv = list(argv or command())
    sys.stdout.flush()
    sys.stderr.flush()
    os.environ[RELAUNCH_ENV] = "1"
    try:
        os.execv(argv[0], [_quoted(a) for a in argv])
        return True             # unreachable in practice: execv only returns when it is stubbed
    except OSError as e:
        # execv isn't possible here (a locked interpreter, an odd launcher): start a detached copy and
        # step out of the way, so the user still ends up with a running app.
        print(f"\n  Couldn't restart in place ({e}); starting a new window instead.")
        flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        subprocess.Popen(argv, cwd=os.path.dirname(argv[1]) or None, creationflags=flags, close_fds=True)
        os._exit(0)


# ---------------------------------------------------------------- "does this need a restart?"
def newest_change(root=None):
    """The newest modification time among the app's own Python files — what a restart would reload.
    Templates and scripts don't count: the page reads those from disk on every load."""
    root = root or os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    newest = 0.0
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d.lower() not in SKIP_DIRS]
        for name in filenames:
            if not name.endswith(".py"):
                continue
            try:
                newest = max(newest, os.path.getmtime(os.path.join(dirpath, name)))
            except OSError:
                pass
    return newest


_cache = {"at": 0.0, "changed": False}


def code_changed(ttl=5.0):
    """True when a .py file is newer than this process: the page went and edited the app, and the
    running copy is still the old one."""
    now = time.time()
    if now - _cache["at"] > ttl:
        _cache.update(at=now, changed=newest_change() > STARTED)
    return _cache["changed"]


def status(port=None, busy=0):
    """What the page shows about the running copy (and what it waits on after asking for a restart)."""
    return {"started": STARTED, "uptime_s": int(time.time() - STARTED), "pid": os.getpid(),
            "python": sys.version.split()[0], "port": port, "busy": busy,
            "code_changed": code_changed(), "restarting": requested()}
