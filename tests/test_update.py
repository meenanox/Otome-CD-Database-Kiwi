"""update.py: copying a GitHub zip over the app, keeping data/, removing files the update dropped."""
import io, json, os, sys, tempfile, zipfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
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
put("core/gone.py", "dropped upstream")
put("old/only.py", "dropped upstream, whole folder")
put("mine.txt", "user's own file, never listed")
put("data/collection.db", "the library")
put("JSONS/exports/x.json", "export")

zf = gh_zip({"app.py": "new app", "core/db.py": "db", "data/collection.db": "EMPTY", "LOGS/a.log": "x",
             ".gitignore": "data/", "docs/sessions/S.md": "notes", ".claude/launch.json": "{}",
             update.REJET: json.dumps([{"name": "Criminale", "status": "owned"}])})
files, written, removed = update.install(zf, root, ["app.py", "core/gone.py", "old/only.py", "data/collection.db"])

assert get("app.py") == "new app" and get("core/db.py") == "db"
assert get("data/collection.db") == "the library"                    # data/ never written
assert not os.path.exists(os.path.join(root, "LOGS"))
assert not os.path.exists(os.path.join(root, ".gitignore")) and not os.path.exists(os.path.join(root, "docs"))
assert not os.path.exists(os.path.join(root, "core", "gone.py"))
assert not os.path.exists(os.path.join(root, "old"))                 # emptied folder removed too
assert get("mine.txt").startswith("user's") and get("JSONS/exports/x.json") == "export"
assert json.loads(get(update.REJET)) == [{"name": "Criminale"}]      # status stripped
assert files == sorted(["app.py", "core/db.py", update.REJET]) and written == 3 and removed == 2

# a second run with the same zip changes nothing
files2, written2, removed2 = update.install(zf, root, files)
assert files2 == files and written2 == 0 and removed2 == 0

assert update.kept("data/x") and update.kept(".gitignore") and not update.kept("database.py")
print("ok")
