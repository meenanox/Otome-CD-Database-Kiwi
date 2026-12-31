"""The PC side of Mobile Lite (core/mobile_sync.py and app.py --mobile), over real HTTP."""
import json
import os
import sys
import threading
from http.server import ThreadingHTTPServer
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src", "mobile", "android", "app", "src", "main", "python"))

import app  # noqa: E402
from core import db, mobile_sync as ms, mobile_tasks, pricewatch, shopping  # noqa: E402
from phone import store  # noqa: E402


@pytest.fixture
def server(monkeypatch):
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), app.Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    monkeypatch.setitem(app.MOBILE, "on", True)
    monkeypatch.setitem(app.MOBILE, "port", httpd.server_port)
    yield f"http://127.0.0.1:{httpd.server_port}"
    httpd.shutdown()


@pytest.fixture(autouse=True)
def fresh():
    con = db.db()
    ms._con()
    pricewatch._con()
    shopping._con()
    for t in ("mobile_review", "wish_offers", "wish_links", "wishlist", "price_log", "shop_log", "shop_items", "cds"):
        con.execute(f"DELETE FROM {t}")
    con.commit()
    if os.path.exists(ms._state_file()):
        os.remove(ms._state_file())


def http(base, path, body=None, token=None):
    req = Request(base + path, data=None if body is None else json.dumps(body).encode(),
                  headers={"Content-Type": "application/json", **({"X-Otome-Token": token} if token else {})},
                  method="GET" if body is None else "POST")
    try:
        with urlopen(req, timeout=10) as r:
            return r.status, json.loads(r.read() or b"null")
    except HTTPError as e:
        return e.code, json.loads(e.read() or b"null")


def paired(base):
    code = http(base, "/mobile/pc/state")[1]["code"]
    status, out = http(base, "/mobile/pair", {"code": code, "device": "Test phone"})
    assert status == 200
    return out["token"]


def test_pairing_takes_the_code_once_and_wrong_codes_count(server):
    code = http(server, "/mobile/pc/state")[1]["code"]
    assert http(server, "/mobile/pair", {"code": "000000" if code != "000000" else "111111"})[0] == 403
    token = http(server, "/mobile/pair", {"code": code, "device": "Pixel"})[1]["token"]
    assert http(server, "/mobile/pair", {"code": code})[0] == 403          # used up
    assert http(server, "/mobile/hello")[0] == 401
    assert http(server, "/mobile/hello", token="not-it")[0] == 401
    assert http(server, "/mobile/hello", token=token)[0] == 200
    assert [d["name"] for d in http(server, "/mobile/pc/state")[1]["devices"]] == ["Pixel"]
    assert token not in open(ms._state_file(), encoding="utf-8").read()   # only a hash is kept
    for _ in range(ms.MAX_TRIES):
        http(server, "/mobile/pair", {"code": "x"})
    assert ms._code["code"] is None                                       # too many tries closes the code


def test_other_devices_reach_only_the_phone_calls(server, monkeypatch):
    token = paired(server)
    monkeypatch.setattr(app.Handler, "from_this_pc", lambda self: False)
    assert http(server, "/api/cds")[0] == 403
    assert http(server, "/mobile/pc/state")[0] == 403
    assert http(server, "/mobile/hello", token=token)[0] == 200


def test_task_calls_need_the_paired_phone_and_reach_the_task_service(server, monkeypatch):
    assert http(server, "/mobile/tasks")[0] == 401
    token = paired(server)
    monkeypatch.setattr(mobile_tasks, "status", lambda: {"jobs": [], "transcribe": {"ready": True},
                                                         "translate": {"ready": False}})
    assert http(server, "/mobile/tasks", token=token) == (200, {"jobs": [], "transcribe": {"ready": True},
                                                                "translate": {"ready": False}})
    monkeypatch.setattr(mobile_tasks, "candidates", lambda: {"cds": [{"id": 1, "title": "Tea"}]})
    assert http(server, "/mobile/tasks/cds", token=token)[1] == {"cds": [{"id": 1, "title": "Tea"}]}
    seen = []
    monkeypatch.setattr(mobile_tasks, "start", lambda cd_id, task: seen.append((cd_id, task)) or {"job": {"id": "x"}})
    assert http(server, "/mobile/tasks/start", {"cd_id": 7, "task": "translate"}, token=token)[1] == {"job": {"id": "x"}}
    assert seen == [(7, "translate")]
    monkeypatch.setattr(mobile_tasks, "cancel", lambda job_id: {"ok": True, "id": job_id})
    assert http(server, "/mobile/tasks/cancel", {"id": "abc"}, token=token)[1] == {"ok": True, "id": "abc"}


def test_without_mobile_nothing_changes(server, monkeypatch):
    monkeypatch.setitem(app.MOBILE, "on", False)
    assert http(server, "/mobile/hello")[0] == 404
    assert http(server, "/mobile/pc/state")[1]["on"] is False     # the Phone page still opens here, to turn it on
    assert http(server, "/api/cds")[0] == 200


def test_pair_mobile_button_opens_and_closes_the_network(server, monkeypatch):
    """Maintenance > Pair mobile: a second listener on all addresses answers only the phone's calls."""
    lan_ip = next(iter(ms.lan_addresses()), None)
    if not lan_ip:
        pytest.skip("no network address on this PC")
    monkeypatch.setitem(app.MOBILE, "on", False)
    port = int(server.rsplit(":", 1)[1])
    monkeypatch.setattr(app, "SERVER", {"host": "127.0.0.1", "port": port, "lan": None})
    assert http(server, "/api/mobile/on", {})[1]["ok"]
    try:
        assert app.MOBILE["on"] and ms.network_remembered()
        lan = f"http://{lan_ip}:{app.MOBILE['port']}"
        assert http(lan, "/api/cds")[0] == 403                 # the library stays on this PC
        assert http(lan, "/mobile/hello")[0] == 401            # phone calls answer (with a key)
        assert http(lan, "/mobile/pc/state")[0] == 403         # the Phone page doesn't
        assert http(server, "/api/cds")[0] == 200
    finally:
        assert http(server, "/mobile/pc/off", {})[1]["ok"]
    assert not app.MOBILE["on"] and not ms.network_remembered()
    import time
    time.sleep(0.5)
    with pytest.raises(OSError):
        urlopen(f"http://{lan_ip}:{app.MOBILE['port']}/mobile/hello", timeout=2)


def test_phone_and_pc_keep_the_same_index_fields():
    assert ms.INDEX_FIELDS == store.INDEX_FIELDS and ms.PHONE_EDITABLE == store.PHONE_EDITABLE


def payload(**kw):
    base = {"since": "", "outbox_ids": [1, 2], "adds": [], "edits": [], "wish_removes": [], "shop_removes": [],
            "wishlist": [], "price_log": [], "shop_items": [], "shop_log": []}
    return {**base, **kw}


def test_sync_applies_phone_changes_and_returns_the_index(server):
    token = paired(server)
    a = db.insert_cd({"title": "Midnight Tea Party", "source": "rukoji", "source_id": "1"})
    b = db.insert_cd({"title": "Clockwork Butler", "source": "rukoji", "source_id": "2"})
    later = "2999-01-01T00:00:00+00:00"
    status, out = http(server, "/mobile/sync", {"payload": payload(
        edits=[{"pc_id": a, "fields": {"rating": [5, later], "notes": ["lovely", later]}},
               {"pc_id": b, "fields": {"rating": [1, "2000-01-01T00:00:00+00:00"]}}],      # the PC changed it since
        wishlist=[{"pc_id": b, "max_price": 1500, "added_at": later, "links": []}],
        price_log=[{"pc_id": b, "store": "dlsite-girls", "price": 1320, "list_price": 1650, "pct": 20,
                    "seen_at": "2026-11-06T01:00:00+00:00"}],
        shop_items=[{"store": "dlsite-girls", "url": "https://www.dlsite.com/girls/work/=/product_id/RJ01000009.html",
                     "title": "RJ01000009", "added_at": later}],
    )}, token=token)
    assert status == 200 and out["ack"] == [1, 2]
    assert (db.get_cd(a)["rating"], db.get_cd(a)["notes"], db.get_cd(b)["rating"]) == (5, "lovely", 0)
    assert out["counts"]["skipped_edits"] == 1
    assert pricewatch.item(b)["max_price"] == 1500 and len(pricewatch.item(b)["history"]) == 1
    assert len(shopping.listing()["items"]) == 1
    assert sorted(r["title"] for r in out["index"]) == ["Clockwork Butler", "Midnight Tea Party"]
    assert set(out["index"][0]) == {"pc_id", "listen", "jiten", "adult", *ms.INDEX_FIELDS}
    # the PC's lists come back whole (the phone's additions already in them), for the phone to mirror
    assert [(w["pc_id"], w["max_price"]) for w in out["lists"]["wishlist"]] == [(b, 1500)]
    assert [p["price"] for p in out["lists"]["price_log"]] == [1320]
    assert [i["url"] for i in out["lists"]["shop_items"]] == [
        "https://www.dlsite.com/girls/work/=/product_id/RJ01000009.html"]
    pricewatch.add(a, max_price=900)                           # wished on the PC: goes to the phone too
    assert {w["pc_id"] for w in ms.lists()["wishlist"]} == {a, b}
    again = http(server, "/mobile/sync", {"payload": payload(price_log=[{"pc_id": b, "store": "dlsite-girls",
                 "price": 1320, "seen_at": "2026-11-06T01:00:00+00:00"}])}, token=token)[1]
    assert again["counts"]["prices"] == 0                      # the same reading only once


def raw(base, path, headers=None):
    with urlopen(Request(base + path, headers=headers or {}), timeout=10) as r:
        return r.status, dict(r.headers), r.read()


def test_home_details_tracks_and_streaming(server, tmp_path):
    token = paired(server)
    folder = tmp_path / "Snowfall Shrine"
    folder.mkdir()
    (folder / "01 Prologue.mp3").write_bytes(b"ID3" + bytes(range(256)) * 40)
    (folder / "01 Prologue.srt").write_text("1\n00:00:00,000 --> 00:00:02,000\nお嬢様\n", encoding="utf-8")
    (folder / "02 Bonus.ape").write_bytes(b"MAC " + b"\0" * 100)
    cover = os.path.join(db.COVERS_DIR, "snow.jpg")
    os.makedirs(db.COVERS_DIR, exist_ok=True)
    with open(cover, "wb") as f:
        f.write(b"\xff\xd8jpeg")
    cd_id = db.insert_cd({"title": "Snowfall Shrine", "cover_path": "snow.jpg", "local_path": str(folder)})
    db.update_cd(cd_id, {"audio_dir": str(folder)})
    other = db.insert_cd({"title": "No audio"})

    details = http(server, f"/mobile/cd/{cd_id}", token=token)[1]
    assert details["has_audio"] and details["has_cover"] and "audio_dir" not in details and "local_path" not in details
    assert http(server, "/mobile/playable", token=token)[1]["ids"] == [cd_id]
    tracks = http(server, f"/mobile/tracks/{cd_id}", token=token)[1]["tracks"]
    assert [(t["name"], t["playable"], bool(t["transcript"])) for t in tracks] == \
        [("01 Prologue.mp3", True, True), ("02 Bonus.ape", False, False)]
    from urllib.parse import quote
    segs = http(server, f"/mobile/transcript/{cd_id}?path={quote(tracks[0]['transcript'])}", token=token)[1]["segments"]
    assert [s["text"] for s in segs] == ["お嬢様"]
    assert http(server, f"/mobile/tracks/{other}", token=token)[1]["tracks"] == []

    key = http(server, "/mobile/media-key", token=token)[1]["key"]
    status, headers, body = raw(server, f"/mobile/m/{key}/audio/{cd_id}?path=01%20Prologue.mp3", {"Range": "bytes=3-9"})
    assert (status, headers["Content-Type"], body) == (206, "audio/mpeg", bytes(range(7)))
    assert raw(server, f"/mobile/m/{key}/cover/{cd_id}")[2] == b"\xff\xd8jpeg"
    assert http(server, f"/mobile/m/{key}/audio/{cd_id}?path=02%20Bonus.ape")[0] == 404
    assert http(server, f"/mobile/m/{key}/audio/{cd_id}?path=..%2F..%2Fsecret.mp3")[0] == 404
    assert http(server, f"/mobile/m/not-a-key/cover/{cd_id}")[0] == 401
    forged = key.rsplit("-", 1)[0] + "-" + "0" * 32
    assert http(server, f"/mobile/m/{forged}/cover/{cd_id}")[0] == 401
    old = key.split("-", 1)
    assert http(server, f"/mobile/m/1-{old[1]}/cover/{cd_id}")[0] == 401     # expired (and the signature no longer fits)
    assert http(server, f"/mobile/cd/{cd_id}")[0] == 401                      # details still need the pairing key


def test_phone_client_pairs_and_checks_in(server, monkeypatch):
    from phone import pc
    pc.forget()
    assert pc.status() == {"paired": False, "online": False}
    code = http(server, "/mobile/pc/state")[1]["code"]
    with pytest.raises(ValueError):
        pc.connect(server.replace("http://", ""), "999999" if code != "999999" else "000000")
    out = pc.connect(server.replace("http://", ""), code)
    assert out["online"] and out["paired"] and out["cds"] == 0
    assert pc.media_base().startswith(server + "/mobile/m/")
    pc.forget()
    assert pc.status()["paired"] is False


def test_phone_reviews_its_own_additions(server):
    from phone import api, pc
    pc.forget()
    pc.connect(server.replace("http://", ""), http(server, "/mobile/pc/state")[1]["code"])
    device = ms.device_for(store.meta("pc_token"))
    db.insert_cd({"title": "Clockwork Butler", "catalog_no": "KDSD-00002", "source": "rukoji", "source_id": "2"})
    ms.apply(device, payload(adds=[
        {"ref": 1, "record": {"source": "dlsite-girls", "source_id": "RJ1", "title": "Snowfall Shrine"}, "user": {}},
        {"ref": 2, "record": {"source": "team-e", "source_id": "kdsd-2", "title": "Clockwork Butler",
                              "catalog_no": "KDSD-00002", "synopsis": "New story text"}, "user": {}}]))
    other = ms.pair(ms.pairing_code(new=True)["code"], "Someone else's phone")["token"]
    ms.apply(ms.device_for(other), payload(adds=[{"ref": 9, "record": {"source": "x", "source_id": "9", "title": "Theirs"},
                                                  "user": {}}]))
    revs = json.loads(api.call("pc_reviews"))["data"]
    # the same check + Add CD's preview makes (here: the other phone's addition isn't listed)
    assert [(r["title"], r["status"]) for r in revs] == [("Snowfall Shrine", "new"), ("Clockwork Butler", "in_library")]
    assert revs[1]["existing_title"] == "Clockwork Butler" and revs[1]["label"] == "Already in the library"
    assert json.loads(api.call("pc_decide", json.dumps({"id": revs[0]["id"], "accept": True})))["data"]["status"] == "accepted"
    assert json.loads(api.call("pc_decide", json.dumps({"id": revs[1]["id"], "accept": False})))["data"]["status"] == "rejected"
    assert json.loads(api.call("pc_reviews"))["data"] == []
    assert db.find_existing({"source": "dlsite-girls", "source_id": "RJ1"})
    assert db.get_cd(db.find_existing({"catalog_no": "KDSD-00002"})).get("synopsis") in (None, "")   # the no left it alone
    pc.forget()


def test_phone_app_updates_come_from_the_pc(server, monkeypatch, tmp_path):
    from phone import api, pc
    monkeypatch.setattr(db, "ROOT", str(tmp_path))
    pc.forget()
    pc.connect(server.replace("http://", ""), http(server, "/mobile/pc/state")[1]["code"])
    assert json.loads(api.call("pc_app", json.dumps({"code": 100})))["data"] == {"version": None, "size": None, "newer": False}
    dist = tmp_path / "tools" / "dist" / "mobile"
    dist.mkdir(parents=True)
    (dist / "OtomeLite-0.2.0.apk").write_bytes(b"PK\x03\x04apk")
    (dist / "latest.json").write_text(json.dumps({"version": "0.2.0", "code": 200, "file": "OtomeLite-0.2.0.apk"}))
    assert json.loads(api.call("pc_app", json.dumps({"code": 200})))["data"]["newer"] is False   # same version
    up = json.loads(api.call("pc_app", json.dumps({"code": 100})))["data"]
    assert up["newer"] and up["version"] == "0.2.0" and up["url"].startswith(server + "/mobile/m/")
    status, headers, body = raw(server, up["url"].replace(server, ""))
    assert (status, headers["Content-Type"], body) == (200, "application/vnd.android.package-archive", b"PK\x03\x04apk")
    assert http(server, "/mobile/m/expired/app/OtomeLite-0.2.0.apk")[0] == 401
    pc.forget()


def test_phone_adds_wait_for_review_then_come_back(server):
    token = paired(server)
    rec = {"source": "dlsite-girls", "source_id": "RJ01000001", "title": "Snowfall Shrine", "catalog_no": None}
    out = http(server, "/mobile/sync", {"payload": payload(
        adds=[{"ref": 7, "record": rec, "user": {"owned": True, "rating": 4}},
              {"ref": 8, "record": {**rec, "source_id": "RJ01000002", "title": "Not this one"}, "user": {}}],
        wishlist=[{"ref": 7, "max_price": 900, "added_at": "2999-01-01", "links": []}])}, token=token)[1]
    assert out["index"] == [] and out["reviewed"] == []
    pending = http(server, "/mobile/review", token=token)[1]["reviews"]
    assert [(r["record"]["title"], r["compare"]["status"]) for r in pending] == \
        [("Snowfall Shrine", "new"), ("Not this one", "new")]
    assert http(server, "/mobile/decide", {"id": pending[0]["id"], "accept": True}, token=token)[1]["status"] == "accepted"
    assert http(server, "/mobile/pc/decide", {"id": pending[1]["id"], "accept": False})[1]["status"] == "rejected"
    cd = db.get_cd(db.find_existing(rec))
    assert (cd["owned"], cd["rating"]) == (True, 4) and pricewatch.item(cd["id"])["max_price"] == 900
    out = http(server, "/mobile/sync", {"payload": payload()}, token=token)[1]
    assert [r["title"] for r in out["index"]] == ["Snowfall Shrine"]
    assert sorted((r["ref"], r["status"]) for r in out["reviewed"]) == [(7, "accepted"), (8, "rejected")]
    assert http(server, "/mobile/pc/state")[1]["reviews"] == []
