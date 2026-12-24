"""Optional tools: programs some features use when they're installed, and an installer for them.

Nothing here is required. Each tool is found on PATH, in the app's tools\\bin folder, or where
winget puts it (the running app doesn't see PATH changes made after it started). Install with
install_tools.bat (a menu) or `python -m audio.optional_tools install ffmpeg` (or 7zip, winrar); it uses winget, in a window you
can watch, and asks before installing anything.

To add a tool later: add an entry to TOOLS.
"""
import glob
import hashlib
import os
import shutil
import subprocess
import sys
import threading

from audio import containers

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BIN = os.path.join(ROOT, "tools", "bin")

TOOLS = {
    "ffmpeg": {
        "name": "FFmpeg",
        "exe": "ffmpeg",
        "winget": "Gyan.FFmpeg",
        "used_for": "Plays APE, WMA, WavPack, TTA and DSF files (and OGG in older Safari) by converting them "
                    "once to FLAC or MP3 when first played. Your files aren't changed. Also used by Maintenance → Convert audio.",
        "manual": "https://www.gyan.dev/ffmpeg/builds/ — download the essentials zip and put ffmpeg.exe in tools\\bin",
    },
    "7zip": {
        "name": "7-Zip",
        "exe": "7z",
        "winget": "7zip.7zip",
        "scope": None,      # machine-wide installer only (Windows asks for permission)
        "dirs": ["7-Zip", os.path.join("Programs", "7-Zip")],
        "used_for": "Unpacks .7z and .rar CDs (.zip works without it). Free. You only need this or WinRAR.",
        "manual": "https://www.7-zip.org/ — install it, or put 7z.exe and 7z.dll in tools\\bin",
    },
    "winrar": {
        "name": "WinRAR",
        "exe": "UnRAR",
        "winget": "RARLab.WinRAR",
        "scope": None,
        "dirs": ["WinRAR"],
        "instead_of": "7zip",   # the installer menu skips it when 7-Zip is there
        "used_for": "Unpacks .rar CDs. Trial software — 7-Zip is free and does the same job here. "
                    "You only need this or 7-Zip.",
        "manual": "https://www.win-rar.com/ — install it; the app uses UnRAR.exe from its folder",
    },
}
_found = {}


def find(key):
    """Full path of a tool's program, or None."""
    if key in _found and _found[key] and os.path.exists(_found[key]):
        return _found[key]
    t = TOOLS[key]
    exe = t["exe"] + (".exe" if os.name == "nt" else "")
    hits = [shutil.which(t["exe"]), os.path.join(BIN, exe)]
    for base in (os.environ.get("ProgramFiles"), os.environ.get("ProgramFiles(x86)"), os.environ.get("LOCALAPPDATA")):
        hits += [os.path.join(base, d, exe) for d in t.get("dirs", []) if base]
    local = os.environ.get("LOCALAPPDATA")
    if local and t.get("winget"):
        hits.append(os.path.join(local, "Microsoft", "WinGet", "Links", exe))
        hits += sorted(glob.glob(os.path.join(local, "Microsoft", "WinGet", "Packages", t["winget"] + "_*", "**", exe),
                                 recursive=True), reverse=True)
    path = next((h for h in hits if h and os.path.isfile(h)), None)
    _found[key] = path
    return path


def status():
    return [{"key": k, "name": t["name"], "used_for": t["used_for"], "path": find(k), "installed": bool(find(k)),
             "can_install": os.name == "nt"} for k, t in TOOLS.items()]


def open_installer(key=None):
    """Open install_tools.bat in its own console window, so you see and answer it yourself."""
    if os.name != "nt":
        raise RuntimeError("The installer is for Windows. Install the tool with your package manager instead.")
    if key == "whisper":        # subtitles: its own installer (faster-whisper, then a choice of models)
        subprocess.Popen(["cmd", "/c", "start", "Install Whisper transcription",
                          os.path.join(ROOT, "bats", "install", "install-whisper.bat")], cwd=ROOT)
        return
    if key and key not in TOOLS:
        raise KeyError(key)
    _found.pop(key, None)
    subprocess.Popen(["cmd", "/c", "start", "Install optional tools", os.path.join(ROOT, "bats", "install", "install_tools.bat")]
                     + ([key] if key else []), cwd=ROOT)


# ---------------------------------------------------------------- ffmpeg: convert for the player

LOSSLESS = {".ape", ".wv", ".tta", ".dsf", ".aiff", ".aif", ".alac", ".wav", ".flac"}
_conv_locks = {}
_conv_lock = threading.Lock()


def converted(path, cache_dir):
    """A browser-playable copy of an audio file (FLAC for lossless sources, MP3 otherwise), made once
    with ffmpeg and kept in cache_dir. Returns (path, mime)."""
    ffmpeg = find("ffmpeg")
    if not ffmpeg:
        raise RuntimeError("FFmpeg isn't installed (Maintenance → Tools & catalogs).")
    st = os.stat(path)
    lossless = os.path.splitext(path)[1].lower() in LOSSLESS
    ext, mime = (".flac", "audio/flac") if lossless else (".mp3", "audio/mpeg")
    key = hashlib.sha1(f"{path}|{st.st_size}|{st.st_mtime}".encode("utf-8")).hexdigest()[:20]
    out = os.path.join(cache_dir, key + ext)
    with _conv_lock:
        lock = _conv_locks.setdefault(key, threading.Lock())
    with lock:      # the player can ask for the same file several times while it's converting
        if not os.path.exists(out):
            os.makedirs(cache_dir, exist_ok=True)
            tmp = out + ".part" + ext
            codec = ["-c:a", "flac"] if lossless else ["-c:a", "libmp3lame", "-b:a", "256k"]
            r = _encode(ffmpeg, path, codec, tmp)
            if r.returncode or not os.path.exists(tmp):
                # an .mp3 that is really another container behind an ID3 tag (audio.containers): convert that
                with containers.unwrap(path) as src:
                    if src != path:
                        r = _encode(ffmpeg, src, codec, tmp)
            if r.returncode or not os.path.exists(tmp):
                if os.path.exists(tmp):
                    os.remove(tmp)
                raise RuntimeError(f"FFmpeg couldn't convert {os.path.basename(path)}: {r.stderr.strip()[-300:]}")
            os.replace(tmp, out)
    return out, mime


def _encode(ffmpeg, src, codec, out):
    return subprocess.run([ffmpeg, "-nostdin", "-v", "error", "-y", "-i", src, "-vn", "-map_metadata", "-1"]
                          + codec + [out], capture_output=True, text=True, encoding="utf-8", errors="replace",
                          timeout=1800, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


# ---------------------------------------------------------------- installer (install_tools.bat)

def _ask(q):
    try:
        return input(q + " [y/N] ").strip().lower() in ("y", "yes")
    except EOFError:
        return False


def install(key):
    t = TOOLS[key]
    print(f"\n== {t['name']} ==\n{t['used_for']}")
    have = find(key)
    if have:
        print(f"Already installed: {have}")
        return True
    if not shutil.which("winget"):
        print("winget (Windows Package Manager) isn't available on this PC.")
        print("Install it from the Microsoft Store (\"App Installer\"), or install by hand:\n  " + t["manual"])
        return False
    if not _ask(f"Install {t['name']} with winget (package {t['winget']})?"):
        print("Skipped.")
        return False
    # winget shows the package's licence and source agreements and asks you to accept them
    scope = t.get("scope", "user")
    code = subprocess.call(["winget", "install", "--id", t["winget"], "-e"] + (["--scope", scope] if scope else []))
    _found.pop(key, None)
    path = find(key)
    if path:
        print(f"\nInstalled: {path}\nRestart the app (close run.bat and open it again) to use it.")
        return True
    print(f"\nwinget finished with code {code}, but {t['exe']} wasn't found. Install by hand:\n  {t['manual']}")
    return False


def main(argv):
    keys = [a for a in argv if a in TOOLS]
    if argv and argv[0] == "install":
        keys = [a for a in argv[1:] if a in TOOLS] or list(TOOLS)
    print("Optional tools for Otome CD Collection — nothing here is required.\n")
    for s in status():
        print(f"  {s['name']:<10} {'installed: ' + s['path'] if s['installed'] else 'not installed'}")
        print(f"             {s['used_for']}")
    todo = keys or [k for k, t in TOOLS.items() if not find(k) and not (t.get("instead_of") and find(t["instead_of"]))]
    if not todo:
        print("\nEverything is installed.")
        return 0
    for k in todo:
        install(k)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
