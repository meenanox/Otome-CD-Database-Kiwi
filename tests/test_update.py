"""update.py: copying a GitHub zip over the app, keeping the library, and removing files the update dropped."""
import io, json, os, sys, tempfile, zipfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))
import update


def gh_zip(files):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("meenanox-Otome-abc1234/", b"")
        for rel, data in files.items():
            z.writestr("meenanox-Otome-abc1234/" + rel, data)
    buf.seek(0)
    return zipfile.ZipFile(buf)


root = tempfile.mkdtemp()
def put(rel, data):
    path = os.path.join(root, *rel.split("/"))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(data)
def get(rel):
    with open(os.path.join(root, *rel.split("/")), encoding="utf-8") as f:
        return f.read()

put("app.py", "old app")
put("src/core/gone.py", "dropped upstream")
put("old/only.py", "dropped upstream, whole folder")
put("mine.txt", "user's own file, never listed")
put("data/collection.db", "the library")
put("data/JSONS/exports/x.json", "export")
put("data/LOGS/old.log", "old log")
put("tools/dist/old.bin", "old build")
put(update.REJET, json.dumps([{"name": "Old", "status": "owned"}]))

zf = gh_zip({"app.py": "new app", "src/core/db.py": "db", "src/core/new.py": "new",
             "docs/notes.md": "docs", "data/collection.db": "EMPTY", "data/LOGS/a.log": "x",
             ".gitignore": "data/", "docs/sessions/S.md": "notes", ".claude/launch.json": "{}",
             "tools/dist/new.exe": "build",
             update.REJET: json.dumps([{"name": "Criminale", "status": "owned"}])})
old_files = ["app.py", "src/core/gone.py", "old/only.py", "data/collection.db",
             "data/LOGS/old.log", "tools/dist/old.bin"]
files, written, removed = update.install(zf, root, old_files)

assert get("app.py") == "new app" and get("src/core/db.py") == "db" and get("src/core/new.py") == "new"
assert get("docs/notes.md") == "docs"
assert get("data/collection.db") == "the library"                    # the library is never written
assert get("data/JSONS/exports/x.json") == "export"
assert get("data/LOGS/old.log") == "old log" and not os.path.exists(os.path.join(root, "data", "LOGS", "a.log"))
assert get("tools/dist/old.bin") == "old build" and not os.path.exists(os.path.join(root, "tools", "dist", "new.exe"))
assert get(update.REJET) == json.dumps([{"name": "Old", "status": "owned"}])
assert not os.path.exists(os.path.join(root, ".gitignore")) and not os.path.exists(os.path.join(root, "docs", "sessions"))
assert not os.path.exists(os.path.join(root, "src", "core", "gone.py"))
assert not os.path.exists(os.path.join(root, "old"))                 # emptied folder removed too
assert get("mine.txt").startswith("user's")
assert json.loads(update.strip_rejet_status(json.dumps([{"name": "Criminale", "status": "owned"}]).encode())) == [{"name": "Criminale"}]
assert files == sorted(["app.py", "src/core/db.py", "src/core/new.py", "docs/notes.md"]) and written == 4 and removed == 2

# a second run with the same zip changes nothing
files2, written2, removed2 = update.install(zf, root, files)
assert files2 == files and written2 == 0 and removed2 == 0

assert update.kept("data/x") and update.kept("data/LOGS/x") and update.kept("tools/dist/x") and update.kept(".gitignore")
assert update.kept("docs/sessions/x") and not update.kept("docs/x") and not update.kept("database.py")
print("ok")
