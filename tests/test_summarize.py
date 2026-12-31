"""Track summaries: local-LLM prompt, JSON parsing, saved files, continuity between tracks."""
import json, os, sys, tempfile, time
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))
from core import db
d = tempfile.mkdtemp()
db.DATA_DIR, db.COVERS_DIR, db.DB_PATH = d, d + "/covers", d + "/c.db"
os.makedirs(db.COVERS_DIR)
from audio import transcribe
transcribe.TRANSCRIPTS_DIR = d + "/transcripts"
from audio import summarize
from audio import translate

AUDIO = os.path.join(d, "濡羽の家")
os.makedirs(AUDIO)
for n, line in (("01 A", "おはよう、うーちゃん"), ("02 B", "またね")):
    open(os.path.join(AUDIO, n + ".mp3"), "w").close()
    with open(os.path.join(AUDIO, n + ".srt"), "w", encoding="utf-8") as f:
        f.write(f"1\n00:00:01,000 --> 00:00:02,000\n{line}\n")
open(os.path.join(AUDIO, "03 C.mp3"), "w").close()      # no transcript: skipped
CD = {"id": 1, "title": "Nureba no Ie", "audio_dir": AUDIO, "synopsis": "A quiet house.",
      "voice_actors": [{"character": "Yuki", "name": "Ono Yuuki"}]}

prompts = []


def fake_chat(base, model, user, max_tokens=2048, system=""):
    prompts.append(user)
    if "02 B" in user:
        return "<think>hm</think>He says goodbye."                 # plain text, no JSON
    return '```json\n{"summary": "Yuki wakes the listener.", "characters": ["Yuki"], "mood": "gentle", "listener": "half asleep; he teases her", "terms": {"うーちゃん": "pet name"}}\n```'


def wait(job):
    for _ in range(100):
        if job["state"] not in ("queued", "running"):
            return
        time.sleep(0.05)
    raise AssertionError("job did not finish")


real = translate._chat
translate._chat = fake_chat
try:
    job = summarize.start(CD, {"base_url": "http://127.0.0.1:1234", "model": "m"})
    wait(job)
    assert job["state"] == "done" and job["done"] == 2 and all(r["ok"] for r in job["results"]), job
    a = summarize.read(AUDIO, "01 A.mp3")
    assert a["summary"] == "Yuki wakes the listener." and a["terms"] == {"うーちゃん": "pet name"} and a["model"] == "m"
    assert summarize.read(AUDIO, "02 B.mp3")["summary"] == "He says goodbye."
    assert summarize.read(AUDIO, "03 C.mp3") is None
    assert os.path.isfile(os.path.join(AUDIO, "01 A.summary.json"))
    # context: cast and story in every prompt, and track 2 sees track 1's summary
    assert "Yuki (CV Ono Yuuki)" in prompts[0] and "A quiet house." in prompts[0]
    assert "Yuki wakes the listener." in prompts[1] and "Earlier tracks" not in prompts[0]
    # an otome / situation CD is heard by a heroine; a BL CD isn't
    assert summarize.LISTENER in prompts[0] and '"listener"' in prompts[0]
    assert a["listener"] == "half asleep; he teases her"
    bl = summarize.build_prompt(dict(CD, tags=["BL"]), "01 A.mp3", "x", [])
    assert summarize.LISTENER not in bl and '"listener"' not in bl
    # nothing left to do, unless forced
    try:
        summarize.start(CD, {"base_url": "http://127.0.0.1:1234", "model": "m"})
        raise SystemExit("restarted with nothing to do")
    except ValueError as e:
        assert "Redo" in str(e)
    job = summarize.start(CD, {"base_url": "http://127.0.0.1:1234", "model": "m"}, ["02 B.mp3"], force=True)
    wait(job)
    assert job["total"] == 1 and job["done"] == 1
    # a dead server stops the job with its message
    def down(*a, **k):
        raise translate.TranslateError("The LLM server said: 500")
    translate._chat = down
    job = summarize.start(CD, {"base_url": "http://127.0.0.1:1234", "model": "m"}, force=True)
    wait(job)
    assert job["state"] == "error" and "500" in job["error"] and job["done"] == 0
finally:
    translate._chat = real

for bad in ({"base_url": "nope", "model": "m"}, {"base_url": "http://x"}):
    try:
        summarize.start(CD, bad)
        raise SystemExit("accepted " + json.dumps(bad))
    except (ValueError, translate.TranslateError):
        pass

# subtitle translation keeps only the recent lines and glossary/tone, not a whole-track summary
from audio import subtrans
seen = []
real_tr = translate.translate
translate.translate = lambda texts, engine, **kw: (seen.append(kw.get("tone")), ["EN"] * len(texts))[1]
db.DATA_DIR = d
cd_id = db.insert_cd({"title": "Nureba no Ie", "audio_dir": AUDIO, "voice_actors": [], "tags": []})
try:
    sj = subtrans.start(dict(db.get_cd(cd_id)), "llm", {"base_url": "http://127.0.0.1:1234", "model": "m"},
                        ["01 A.mp3"], force=True, learn=False)
    wait(sj)
    assert sj["state"] == "done", sj
finally:
    translate.translate = real_tr
assert seen and not any(t and "What happens in this track" in t for t in seen), seen
print("ok")
