"""The iPhone version of the phone app (mobile/web/web.js): the PC's https listener and certificate
(core/mobile_tls.py), the screens it serves, the set-up page, and the shopping calls it does for iPhones."""
import json
import os
import ssl
import sys
import threading
from http.server import ThreadingHTTPServer
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "src"))

import app  # noqa: E402
from core import db, mobile_sync as ms, mobile_tls, pricewatch, shopping  # noqa: E402

pytest.importorskip("cryptography")


@pytest.fixture
def tls_dir(tmp_path, monkeypatch):
    folder = str(tmp_path / "mobile_tls")
    monkeypatch.setattr(mobile_tls, "FOLDER", folder)
    for name, file in (("CA_KEY", "ca.key"), ("CA_CERT", "ca.crt"), ("KEY", "server.key"), ("CERT", "server.crt")):
        monkeypatch.setattr(mobile_tls, name, os.path.join(folder, file))
    return folder


@pytest.fixture
def servers(tls_dir, monkeypatch):
    """The plain phone listener and its https twin, as Pair mobile opens them."""
    plain = ThreadingHTTPServer(("127.0.0.1", 0), app.Handler)
    tls = app.TLSServer(("127.0.0.1", 0), app.Handler, mobile_tls.context(["192.168.1.20"]))
    for s in (plain, tls):
        threading.Thread(target=s.serve_forever, daemon=True).start()
    monkeypatch.setitem(app.MOBILE, "on", True)
    monkeypatch.setitem(app.MOBILE, "port", plain.server_port)
    monkeypatch.setitem(app.MOBILE, "tls_port", tls.server_port)
    yield f"http://127.0.0.1:{plain.server_port}", f"https://127.0.0.1:{tls.server_port}"
    plain.shutdown()
    tls.shutdown()


@pytest.fixture(autouse=True)
def fresh():
    con = db.db()
    ms._con()
    pricewatch._con()
    shopping._con()
    for t in ("wish_offers", "wish_links", "wishlist", "price_log", "cds"):
        con.execute(f"DELETE FROM {t}")
    con.commit()
    if os.path.exists(ms._state_file()):
        os.remove(ms._state_file())


def fetch(url, body=None, token=None, ctx=None):
    req = Request(url, data=None if body is None else json.dumps(body).encode(),
                  headers={"Content-Type": "application/json", **({"X-Otome-Token": token} if token else {})},
                  method="GET" if body is None else "POST")
    try:
        with urlopen(req, timeout=10, context=ctx) as r:
            return r.status, r.headers.get("Content-Type", ""), r.read()
    except HTTPError as e:
        return e.code, e.headers.get("Content-Type", ""), e.read()


def trusting():
    """An https client that trusts only this PC's authority, as a set-up iPhone does."""
    return ssl.create_default_context(cafile=mobile_tls.CA_CERT)


def test_certificate_follows_the_pc_address(tls_dir):
    from cryptography import x509
    assert mobile_tls.ensure(["192.168.1.20"]) is True
    assert mobile_tls.ensure(["192.168.1.20"]) is False                 # nothing changed: kept
    ca = open(mobile_tls.CA_CERT, "rb").read()
    assert mobile_tls.ensure(["192.168.1.31"]) is True                  # a new address: a new certificate...
    assert open(mobile_tls.CA_CERT, "rb").read() == ca                  # ...from the same authority
    cert = x509.load_pem_x509_certificate(open(mobile_tls.CERT, "rb").read())
    san = cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    assert {str(i) for i in san.get_values_for_type(x509.IPAddress)} == {"127.0.0.1", "192.168.1.31"}
    assert mobile_tls.local_name() in san.get_values_for_type(x509.DNSName)
    days = (cert.not_valid_after_utc - cert.not_valid_before_utc).days
    assert days <= 398                                                  # Apple's limit for server certificates
    ca_cert = x509.load_pem_x509_certificate(ca)
    assert ca_cert.extensions.get_extension_for_class(x509.BasicConstraints).value.ca


def test_https_serves_the_screens_to_a_trusting_iphone(servers):
    plain, secure = servers
    status, ctype, body = fetch(secure + "/mobile/web/", ctx=trusting())
    assert status == 200 and "text/html" in ctype and b"web.js" in body and b"manifest.json" in body
    for name in ("web.js", "app.js", "sw.js", "manifest.json", "icon-180.png"):
        assert fetch(f"{secure}/mobile/web/{name}", ctx=trusting())[0] == 200, name
    assert fetch(secure + "/mobile/web/..%2Fapp.py", ctx=trusting())[0] in (401, 404)      # never the file
    assert fetch(secure + "/mobile/web/phone.html", ctx=trusting())[0] == 404          # only the screens' folder
    with pytest.raises(Exception):                                     # not trusted yet: no connection
        urlopen(secure + "/mobile/web/", timeout=5, context=ssl.create_default_context())


def test_setup_page_and_certificate_over_plain_http(servers):
    plain, secure = servers
    status, ctype, body = fetch(plain + "/mobile/ca.crt")
    assert status == 200 and "x509-ca-cert" in ctype and body.startswith(b"-----BEGIN CERTIFICATE-----")
    status, _, body = fetch(plain + "/mobile/iphone")
    assert status == 200 and b"Certificate Trust Settings" in body
    where = json.loads(fetch(plain + "/mobile/where")[2])
    assert where["tls_port"] == app.MOBILE["tls_port"] and where["name"] == mobile_tls.local_name()


def test_shopping_calls_for_iphones(servers, monkeypatch):
    plain, secure = servers
    code = json.loads(fetch(plain + "/mobile/pc/state")[2])["code"]
    token = json.loads(fetch(plain + "/mobile/pair", {"code": code, "device": "iPhone (web)"})[2])["token"]
    cd = db.insert_cd({"title": "Midnight Tea Party", "voice_actors": [{"name": "Ono"}]})
    pricewatch.add(cd)
    status, _, body = fetch(secure + "/mobile/shop/wishlist", token=token, ctx=trusting())
    items = json.loads(body)["items"]
    assert status == 200 and [(i["pc_id"], i["cd_id"]) for i in items] == [(cd, cd)]
    seen = {}
    monkeypatch.setattr("core.secondhand.search", lambda q, vas=(), force=False, **kw: seen.update(q=q, vas=list(vas)) or {"query": q, "stores": []})
    status, _, body = fetch(secure + "/mobile/shop/secondhand", {"cd_id": cd}, token=token, ctx=trusting())
    assert status == 200 and seen == {"q": "Midnight Tea Party", "vas": ["Ono"]}
    assert fetch(secure + "/mobile/shop/wishlist", ctx=trusting())[0] == 401            # paired iPhones only


def test_web_files_are_in_the_phone_bundle_too():
    """The Android app ships the same folder; web.js steps aside there (window.Py is the app's bridge)."""
    web = open(os.path.join(ROOT, "src", "mobile", "web", "web.js"), encoding="utf-8").read()
    assert "if (window.Py) return;" in web
    html = open(os.path.join(ROOT, "src", "mobile", "web", "index.html"), encoding="utf-8").read()
    assert html.index("web.js") < html.index("app.js")


def test_missing_package_installs_itself(monkeypatch):
    """Friends never type pip: the app installs 'cryptography' itself, per user when Windows says no."""
    import subprocess
    calls, have = [], {"it": False}

    class Done:
        def __init__(self, code):
            self.returncode, self.stderr, self.stdout = code, "Access is denied" if code else "", ""

    def run(cmd, **kw):
        calls.append(cmd)
        if "--user" in cmd:
            have["it"] = True
            return Done(0)
        return Done(1)                      # the main install folder isn't writable
    monkeypatch.setattr(subprocess, "run", run)
    monkeypatch.setattr(mobile_tls, "available", lambda: have["it"])
    assert mobile_tls.install() is True
    assert [("--user" in c) for c in calls] == [False, True] and mobile_tls.INSTALL["state"] == "done"
    have["it"] = False
    monkeypatch.setattr(subprocess, "run", lambda cmd, **kw: Done(1))
    assert mobile_tls.install() is False
    assert mobile_tls.INSTALL == {"state": "failed", "error": "Access is denied"}
