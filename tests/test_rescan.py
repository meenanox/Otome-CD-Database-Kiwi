"""core/rescan.py: adding files that appeared in a CD's folder later to its tracklist."""
import os, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))
from core import db
d = tempfile.mkdtemp()
db.DATA_DIR, db.COVERS_DIR = d, os.path.join(d, "covers")
db.DB_PATH = os.path.join(d, "c.db")
os.makedirs(db.COVERS_DIR)
from core import rescan

_counter = [0]


def make(files, tracks, name=None):
    """A CD with its own folder; files are paths relative to it."""
    _counter[0] += 1
    name = name or f"CD {_counter[0]}"
    folder = os.path.join(d, name.replace("/", "_"))
    for rel in files:
        p = os.path.join(folder, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        open(p, "wb").close()
    os.makedirs(folder, exist_ok=True)
    return db.get_cd(db.insert_cd({"title": name, "audio_dir": folder, "tracks": tracks}))


def with_page(tracks, error=None):
    """Stub the source-page read; returns what to put back in a finally block."""
    real = rescan._page_tracks
    rescan._page_tracks = lambda cd: ([dict(t) for t in tracks], error)
    return real


def test_files_and_page_tracks_are_merged_additively():
    c = make(["01 出会い.mp3", "02 告白.mp3", "05.mp3", os.path.join("特典", "01 特典ボイス.mp3")],
             [{"no": 1, "title": "出会い", "duration": "3:00"}, {"no": 2, "title": "告白"},
              {"no": 3, "title": "雨", "duration": "4:05"}, {"no": 5, "title": "番外"}])
    real = with_page([{"no": 1, "title": "出会い", "duration": "3:00"}, {"no": 2, "title": "告白"},
                      {"no": 3, "title": "雨", "duration": "4:05"}, {"no": 4, "title": "ページだけ", "duration": "2:30"},
                      {"no": 5, "title": "番外"}])
    try:
        out = rescan.rescan(c)
    finally:
        rescan._page_tracks = real
    titles = [t["title"] for t in out["cd"]["tracks"]]
    # title, not number: the bonus file is numbered 01 but is not track 1
    assert titles == ["出会い", "告白", "雨", "番外", "ページだけ", "01 特典ボイス"], titles
    assert (out["added_page"], out["added_files"], out["already"], out["files"]) == (1, 1, 3, 4)
    assert out["page_ok"] is True and out["page_error"] is None
    added = out["cd"]["tracks"][-1]
    assert added["from_folder"] is True and added["no"] == 7
    assert out["cd"]["tracks"][0] == {"no": 1, "title": "出会い", "duration": "3:00"}   # untouched
    assert out["cd"]["tracks"][3] == {"no": 5, "title": "番外"}


def test_a_page_that_cannot_be_read_still_adds_the_files():
    c = make(["03 新ボイス.mp3"], [{"no": 1, "title": "出会い"}])
    real = with_page([], error="ConnectionError: offline")
    try:
        out = rescan.rescan(c)
    finally:
        rescan._page_tracks = real
    assert out["page_ok"] is False and "offline" in out["page_error"]
    assert out["added_files"] == 1 and out["cd"]["tracks"][-1]["from_folder"] is True


def test_a_number_prefix_is_not_a_title_match():
    c = make(["01 特典ボイス.mp3"], [{"no": 1, "title": "出会い"}, {"no": 2, "title": "告白"}])
    out = rescan.rescan(c)
    assert out["added_files"] == 1 and [t["title"] for t in out["cd"]["tracks"]][-1] == "01 特典ボイス"


def test_a_file_matches_a_longer_official_title():
    c = make(["01 出会い.mp3"], [{"no": 1, "title": "第1話 出会い"}])
    out = rescan.rescan(c)
    assert out["added_files"] == 0 and out["already"] == 1
    assert [t["title"] for t in out["cd"]["tracks"]] == ["第1話 出会い"]


def test_format_twins_are_added_once():
    c = make(["01 出会い.wav", "01 出会い.mp3"], [])
    out = rescan.rescan(c)
    assert out["files"] == 1 and out["added_files"] == 1
    assert len(out["cd"]["tracks"]) == 1 and out["cd"]["tracks"][0]["title"] == "01 出会い"


def test_nothing_new_writes_nothing():
    c = make(["01 出会い.mp3"], [{"no": 1, "title": "出会い"}])
    before = db.get_cd(c["id"])["updated_at"]
    out = rescan.rescan(c)
    assert out["added_files"] == 0 and out["added_page"] == 0 and out["already"] == 1
    assert db.get_cd(c["id"])["updated_at"] == before


def test_a_cd_without_a_folder_is_refused():
    c = db.get_cd(db.insert_cd({"title": "No folder"}))
    try:
        rescan.rescan(c)
        assert False, "a CD without a folder was rescanned"
    except FileNotFoundError:
        pass


def test_the_route_returns_the_updated_cd():
    import json, threading, urllib.request
    from http.server import ThreadingHTTPServer
    c = make(["09 新しいファイル.mp3"], [{"no": 1, "title": "出会い"}])
    import app
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), app.Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        req = urllib.request.Request(f"http://127.0.0.1:{httpd.server_address[1]}/api/cds/{c['id']}/rescan",
                                     data=b"{}", method="POST", headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=30) as r:
            body = json.loads(r.read())
        assert body["added_files"] == 1 and body["cd"]["tracks"][-1]["from_folder"] is True
    finally:
        httpd.shutdown()


if __name__ == "__main__":
    for fn in (test_files_and_page_tracks_are_merged_additively, test_a_page_that_cannot_be_read_still_adds_the_files,
               test_a_number_prefix_is_not_a_title_match, test_a_file_matches_a_longer_official_title,
               test_format_twins_are_added_once, test_nothing_new_writes_nothing, test_a_cd_without_a_folder_is_refused,
               test_the_route_returns_the_updated_cd):
        fn()
    print("ok")
