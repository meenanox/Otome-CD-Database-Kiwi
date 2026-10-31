"""LLM transcript translation: reply parsing, alignment, chunking, files and a
full job against a fake provider (no network, no API key)."""
import json, os, sys, tempfile, time
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import db
d = tempfile.mkdtemp()
db.DATA_DIR = d
import transcribe
transcribe.TRANSCRIPTS_DIR = d + "/transcripts"
import translate_llm as tl
from json_extract import loads_robust
tl.SETTINGS_PATH = d + "/llm.json"

AUDIO = os.path.join(d, "濡羽の家")
os.makedirs(AUDIO)
for name in ("01 A.mp3", "02 B.mp3"):
    open(os.path.join(AUDIO, name), "w").close()
with open(os.path.join(AUDIO, "01 A.srt"), "w", encoding="utf-8") as f:
    f.write("1\n00:00:01,000 --> 00:00:02,000\nおはよう\n\n2\n00:00:03,000 --> 00:00:04,000\n「うーちゃん」だよ\n\n"
            "3\n00:00:05,000 --> 00:00:06,000\nまたね\n")
with open(os.path.join(AUDIO, "02 B.txt"), "w", encoding="utf-8") as f:
    f.write("こんにちは\nさようなら\n")

CD = {"id": 1, "title": "Test", "audio_dir": AUDIO, "synopsis": "story", "tags": ["Otome"],
      "voice_actors": [{"character": "Yuki", "name": "A B", "name_jp": "甲乙"}]}


def test_json_extract():
    assert loads_robust('<think>hm</think>```json\n[{"a": 1}]\n```') == [{"a": 1}]
    assert loads_robust('Here: {"text": "He called her "Uu-chan" daily"} ok')["text"] == 'He called her "Uu-chan" daily'
    try:
        loads_robust("no json here")
        assert False
    except ValueError:
        pass


def test_parse_and_align():
    rows = tl.parse_reply('{"segments": [{"segment_index": 0, "text": "a"}, {"index": 1, "translation": "b"}]}')
    assert [(r["index"], r["text"]) for r in rows] == [(0, "a"), (1, "b")]
    assert [r["text"] for r in tl.parse_reply('{"1": "x", "2": "y"}')] == ["x", "y"]
    assert [(r["index"], r["text"]) for r in tl.parse_reply("1. hi\n2) there")] == [(1, "hi"), (2, "there")]
    # exact, shifted-by-one, positional (no indexes) and a lone multi-line row
    assert tl.align([5, 6], [{"index": 5, "text": "a"}, {"index": 6, "text": "b"}])[1] == "direct"
    got, mode = tl.align([5, 6], [{"index": 0, "text": "a"}, {"index": 1, "text": "b"}])
    assert got == {5: "a", 6: "b"} and mode == "offset(+5)"
    assert tl.align([5, 6], [{"index": None, "text": "a"}, {"index": None, "text": "b"}])[0] == {5: "a", 6: "b"}
    assert tl.align([5, 6], [{"index": None, "text": "a\nb"}])[0] == {5: "a", 6: "b"}
    got, mode = tl.align([5, 6, 7], [{"index": 5, "text": "a"}])
    assert got == {5: "a"} and mode == "partial"


def test_chunks_and_settings():
    segs = [{"index": i, "text": "x" * 40} for i in range(10)]
    assert [len(c) for c in tl.build_chunks(segs, 1000, 4)] == [4, 4, 2]
    assert [len(c) for c in tl.build_chunks(segs, 25, 99)] == [2, 2, 2, 2, 2]
    s = tl.save_settings({"model": "m", "api_key": "secret", "max_tokens": 99999, "junk": 1})
    assert s["model"] == "m" and s["max_tokens"] == 4000 and s["has_api_key"] and "api_key" not in s
    tl.save_settings({"api_key": ""})
    assert tl.get_settings()["api_key"] == "secret"          # blank keeps the key
    tl.save_settings({"clear_api_key": True})
    assert tl.get_settings()["api_key"] == ""
    for bad in ({"provider": "nope"}, {"target_code": "Eng lish"}):
        try:
            tl.save_settings(bad)
            assert False
        except ValueError:
            pass


def fake_chat(settings, prompt):
    """Echo every requested segment back as 'EN:<text>' (numbering from 0)."""
    payload = json.loads(prompt.split("SEGMENTS TO TRANSLATE:\n")[1].split("\n\nReturn")[0])
    assert "Yuki (CV 甲乙)" in prompt and "story" in prompt
    return "```json\n" + json.dumps([{"segment_index": p["segment_index"], "text": "EN:" + p["text"]}
                                     for p in payload], ensure_ascii=False) + "\n```"


def wait(job):
    for _ in range(100):
        if job["state"] not in ("queued", "running"):
            return
        time.sleep(0.05)
    raise AssertionError("job did not finish")


def test_job_end_to_end():
    tl.save_settings({"model": "m", "api_key": "k", "target_code": "en"})
    real = tl._CHAT["openai"]
    tl._CHAT["openai"] = fake_chat
    try:
        job = tl.start(CD)
        wait(job)
        assert job["state"] == "done" and job["done"] == 2 and all(r["ok"] for r in job["results"]), job
        tracks = {t["path"]: t for t in tl.scan(AUDIO)}
        assert tracks["01 A.mp3"]["translation"] == "01 A.en.srt"
        assert tracks["02 B.mp3"]["translation"] == "02 B.en.txt"
        assert "EN:おはよう" in open(os.path.join(AUDIO, "01 A.en.srt"), encoding="utf-8").read()
        # the .en files never look like transcripts of other tracks
        assert tracks["01 A.mp3"]["transcript"] == "01 A.srt"
        # timed lines pair up by start time; untimed ones by position
        assert tl.translated_lines(AUDIO, "01 A.srt", "01 A.en.srt") == ["EN:おはよう", "EN:「うーちゃん」だよ", "EN:またね"]
        assert tl.translated_lines(AUDIO, "02 B.txt", "02 B.en.txt") == ["EN:こんにちは", "EN:さようなら"]
        try:
            tl.start(CD)
            assert False
        except ValueError as e:
            assert "Nothing to translate" in str(e)
    finally:
        tl._CHAT["openai"] = real


def test_failed_chunk_keeps_partial():
    calls = {"n": 0}

    def flaky(settings, prompt):
        calls["n"] += 1
        if "またね" in prompt:
            raise RuntimeError("refused")           # not retryable
        return fake_chat(settings, prompt)

    segs = transcribe.read_subtitles(os.path.join(AUDIO, "01 A.srt"))
    s = dict(tl.get_settings(), max_lines=2)
    real = tl._CHAT["openai"]
    tl._CHAT["openai"] = flaky
    try:
        done, failures = tl.translate_segments(CD, segs, s)
    finally:
        tl._CHAT["openai"] = real
    assert done == {0: "EN:おはよう", 1: "EN:「うーちゃん」だよ"} and len(failures) == 1 and calls["n"] == 2


def test_not_configured():
    tl.save_settings({"model": ""})
    try:
        tl.start(CD, force=True)
        assert False
    except ValueError as e:
        assert "model" in str(e)


if __name__ == "__main__":
    test_json_extract(); test_parse_and_align(); test_chunks_and_settings()
    test_job_end_to_end(); test_failed_chunk_keeps_partial(); test_not_configured()
    print("ok")
