"""Update this copy of the app to the latest version on GitHub.

    python update.py           download and install the newest version
    python update.py --check   only say whether an update is available

A git checkout is updated with `git pull --ff-only`. A copy unpacked from the
release zip downloads the branch from GitHub and copies it over this folder.
Your library is never touched: data/, LOGS/ and JSONS/exports/ are skipped.
Files that an update removed from the app are deleted (only ones an earlier
install or update put there, listed in version.json).

The repository is public, so no account or token is needed. A token is still
used when one is found, because it lifts GitHub's limit of 60 requests an hour
(unauthenticated) to 5,000 — taken from (first found): the OTOME_GITHUB_TOKEN or
GITHUB_TOKEN environment variable, data/github_token.txt, or `gh auth token`.
A token GitHub rejects is dropped and the update carries on without it.
"""
import io
import json
import os
import shutil
import subprocess
import sys
import zipfile

ROOT = os.path.dirname(os.path.abspath(__file__))
REPO = "meenanox/Otome-CD-Database-Kiwi"
BRANCH = "main"
API = f"https://api.github.com/repos/{REPO}"
VERSION_FILE = os.path.join(ROOT, "version.json")
TOKEN_FILE = os.path.join(ROOT, "data", "github_token.txt")
# never written or deleted by an update (same as what the release zip leaves out)
KEEP = ("data/", "LOGS/", "JSONS/exports/", ".git/", ".claude/", "docs/sessions/", "dist/", ".gitignore")
REJET = "JSONS/rejet_unshared_catalog.json"     # shipped without its per-series "status"


def kept(rel):
    return rel.startswith(KEEP) or rel in KEEP


# where a token file may be: data\github_token.txt, next to update.bat, or with Windows' hidden extra ".txt"
TOKEN_FILES = [os.path.join(d, "github_token" + ext) for d in (os.path.join(ROOT, "data"), ROOT)
               for ext in (".txt", ".txt.txt", "")]


def token():
    """(token, where it came from), or (None, None)."""
    for name in ("OTOME_GITHUB_TOKEN", "GITHUB_TOKEN"):
        if os.environ.get(name, "").strip():
            return os.environ[name].strip(), f"the {name} setting"
    for path in TOKEN_FILES:
        if os.path.isfile(path):
            with open(path, encoding="utf-8-sig", errors="replace") as f:
                t = "".join(f.read().split())        # stray spaces / line breaks from pasting
            if t:
                return t, os.path.relpath(path, ROOT)
    if shutil.which("gh"):
        r = subprocess.run(["gh", "auth", "token"], capture_output=True, text=True)
        if r.returncode == 0 and r.stdout.strip():
            return r.stdout.strip(), "the GitHub CLI"
    return None, None


def session():
    import requests
    s = requests.Session()
    s.headers["Accept"] = "application/vnd.github+json"
    s.headers["User-Agent"] = "OtomeCD-updater"
    s.token_from = None
    t, where = token()
    if t:
        s.headers["Authorization"] = f"Bearer {t}"
        s.token_from = where
    return s


def get(s, url, **kw):
    """GET, dropping a token GitHub rejects: the repository is public, so it isn't needed."""
    r = s.get(url, **kw)
    if r.status_code == 401 and s.headers.get("Authorization"):
        print(f"The token from {s.token_from} was rejected; the repository is public, so carrying on without it.")
        s.headers.pop("Authorization", None)
        s.token_from = None
        r = s.get(url, **kw)
    return r


def fail(s, resp, what):
    code = resp.status_code
    if code == 403 and resp.headers.get("X-RateLimit-Remaining") == "0":
        sys.exit("GitHub's hourly request limit was reached (60 without a token).\n"
                 "Try again later, or save a token from any GitHub account as\n"
                 f"  {TOKEN_FILE}\n(one line, just the token) and run this again to raise the limit to 5,000.")
    if code == 404:
        sys.exit(f"Couldn't {what}: GitHub has no {REPO} branch {BRANCH} (HTTP 404).")
    if code == 401:
        sys.exit(f"Couldn't {what}: GitHub refused the request (HTTP 401).")
    sys.exit(f"Couldn't {what} (HTTP {code}).")


def installed():
    try:
        with open(VERSION_FILE, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def latest(s):
    r = get(s, f"{API}/commits/{BRANCH}", timeout=30)
    if r.status_code != 200:
        fail(s, r, "check GitHub for the latest version")
    c = r.json()
    return c["sha"], c["commit"]["message"].splitlines()[0], c["commit"]["committer"]["date"][:10]


def relation(s, have, sha):
    """'behind' when GitHub has newer commits, 'identical', 'ahead' (this copy is newer), or None if unknown."""
    if not have:
        return None
    if have == sha:
        return "identical"
    r = get(s, f"{API}/compare/{have}...{sha}", timeout=30)
    if r.status_code != 200:
        return None
    return {"ahead": "behind", "behind": "ahead", "identical": "identical"}.get(r.json().get("status"))


def changes(s, have, sha):
    r = get(s, f"{API}/compare/{have}...{sha}", timeout=30)
    if r.status_code != 200:
        return []
    return [c["commit"]["message"].splitlines()[0] for c in r.json().get("commits", [])]


def strip_rejet_status(raw):
    series = json.loads(raw)
    for x in series:
        x.pop("status", None)
    return json.dumps(series, ensure_ascii=False, indent=2).encode("utf-8")


def install(zf, root, old_files):
    """Copy the zip's files into root, delete files the old version had and this one doesn't. Returns the file list."""
    names = [i for i in zf.infolist() if not i.is_dir()]
    prefix = names[0].filename.split("/", 1)[0] + "/"      # GitHub zips hold one "owner-repo-sha/" folder
    files, written = [], 0
    for info in names:
        rel = info.filename[len(prefix):]
        if not rel or kept(rel):
            continue
        data = zf.read(info)
        if rel == REJET:
            data = strip_rejet_status(data)
        dest = os.path.join(root, *rel.split("/"))
        files.append(rel)
        try:
            with open(dest, "rb") as f:
                if f.read() == data:
                    continue
        except OSError:
            pass
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        with open(dest, "wb") as f:
            f.write(data)
        written += 1
    removed = 0
    for rel in set(old_files) - set(files):
        path = os.path.join(root, *rel.split("/"))
        if not kept(rel) and os.path.isfile(path):
            os.remove(path)
            removed += 1
            parent = os.path.dirname(path)
            while parent != root and os.path.isdir(parent) and not os.listdir(parent):
                os.rmdir(parent)
                parent = os.path.dirname(parent)
    return sorted(files), written, removed


def pip_install():
    print("Checking requirements...")
    subprocess.run([sys.executable, "-m", "pip", "install", "-q", "--disable-pip-version-check",
                    "-r", os.path.join(ROOT, "requirements.txt")])


def git_update(check):
    if subprocess.run(["git", "fetch", "-q", "origin", BRANCH], cwd=ROOT).returncode:
        sys.exit("git fetch failed - see the message above.")
    behind = subprocess.run(["git", "rev-list", "--count", f"HEAD..origin/{BRANCH}"], cwd=ROOT,
                            capture_output=True, text=True).stdout.strip()
    if behind == "0":
        print("Already up to date.")
        return
    print(f"{behind} new change(s) on GitHub:")
    subprocess.run(["git", "log", "--oneline", f"HEAD..origin/{BRANCH}"], cwd=ROOT)
    if check:
        return
    if subprocess.run(["git", "pull", "--ff-only", "origin", BRANCH], cwd=ROOT).returncode:
        sys.exit("git pull couldn't fast-forward (local changes or commits?). Nothing was changed.")
    pip_install()
    print("Updated. Restart run.bat to use the new version.")


def main():
    check = "--check" in sys.argv[1:]
    if os.path.isdir(os.path.join(ROOT, ".git")) and shutil.which("git"):
        return git_update(check)
    s = session()
    sha, msg, date = latest(s)
    have = installed()
    state = relation(s, have.get("commit"), sha)
    if state == "identical":
        print(f"Already up to date ({sha[:7]}, {date}).")
        return
    if state == "ahead":
        print("This copy is newer than GitHub's version. Nothing to do.")
        return
    print(f"Latest version on GitHub: {sha[:7]} ({date}) {msg}")
    if state == "behind":
        new = changes(s, have["commit"], sha)
        print(f"{len(new)} new change(s):")
        for line in new[-30:]:
            print("  -", line)
    if check:
        return
    print("Downloading...")
    r = get(s, f"{API}/zipball/{sha}", timeout=300)
    if r.status_code != 200:
        fail(s, r, "download the update")
    with zipfile.ZipFile(io.BytesIO(r.content)) as zf:
        files, written, removed = install(zf, ROOT, have.get("files", []))
    with open(VERSION_FILE, "w", encoding="utf-8") as f:
        json.dump({"commit": sha, "date": date, "files": files}, f, indent=1)
    print(f"{written} file(s) updated, {removed} removed.")
    pip_install()
    print("Updated. Restart run.bat to use the new version.")


if __name__ == "__main__":
    main()
