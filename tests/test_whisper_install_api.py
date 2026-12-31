"""POST /api/whisper/install — the Transcription tab's Download button, over real HTTP.

The download itself is stubbed everywhere below: these tests are about the route, the refusals and the
payload the panel polls, never about reaching Hugging Face.
"""
import json, os, sys, threading, urllib.error, urllib.request
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))
from http.server import ThreadingHTTPServer
import app
from audio import transcribe
from core import jobs


def serve():
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), app.Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd, "http://127.0.0.1:%d" % httpd.server_address[1]


def post(url, body):
    req = urllib.request.Request(url, data=json.dumps(body).encode(), method="POST",
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=15) as r:
        return r.status, json.loads(r.read())


def test_unknown_model_is_refused_as_a_400():
    httpd, base = serve()
    real = transcribe._is_downloaded
    transcribe._is_downloaded = lambda repo: False
    try:
        try:
            post(base + "/api/whisper/install", {"key": "nope"})
            assert False, "an unknown model key was accepted"
        except urllib.error.HTTPError as e:
            assert e.code == 400, e.code
            assert "Unknown model" in json.loads(e.read())["error"]
    finally:
        transcribe._is_downloaded = real
        httpd.shutdown()


def test_installed_model_starts_nothing_and_status_carries_the_install_state():
    httpd, base = serve()
    real = transcribe._is_downloaded
    transcribe._is_downloaded = lambda repo: True
    jobs._all.clear()
    try:
        status, body = post(base + "/api/whisper/install", {"key": "large-v2"})
        assert status == 200
        assert body["install"]["state"] == "idle"      # nothing to do, and no worker thread started
        assert body["status"]["install"]["state"] == "idle"
        assert {m["key"] for m in body["status"]["models"]} == set(transcribe.MODELS)
    finally:
        transcribe._is_downloaded = real
        httpd.shutdown()


def test_model_keys_map_to_the_hugging_face_repo_they_download():
    try:
        from faster_whisper.utils import _MODELS
    except ImportError:
        return
    assert transcribe._hf_repo("large-v2") == _MODELS["large-v2"]
    assert transcribe._hf_repo("Systran/faster-whisper-large-v3") == "Systran/faster-whisper-large-v3"
    assert transcribe._hf_repo(transcribe.MODELS["kotoba-v2"]["repo"]) == transcribe.MODELS["kotoba-v2"]["repo"]


if __name__ == "__main__":
    test_unknown_model_is_refused_as_a_400()
    test_installed_model_starts_nothing_and_status_carries_the_install_state()
    test_model_keys_map_to_the_hugging_face_repo_they_download()
    print("ok")
