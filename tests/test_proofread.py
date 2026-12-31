"""Japanese proofreading: fix transcript text only, keep timing/count, save a new run and keep the old one."""
import json, os, sys, tempfile, time
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))
from core import db
d = tempfile.mkdtemp()
db.DATA_DIR, db.COVERS_DIR, db.DB_PATH = d, d + "/covers", d + "/c.db"
os.makedirs(db.COVERS_DIR)
from audio import transcribe
transcribe.TRANSCRIPTS_DIR = d + "/transcripts"
from audio import subtrans
from audio import translate
from audio import proofread

AUDIO = os.path.join(d, "CD")
os.makedirs(AUDIO)
CD = {"id": 1, "title": "Test CD", "audio_dir": AUDIO,
      "glossary": "オイディオの証人ギルド=Odio merchant Guild",
      "voice_actors": [{"character": "Hero", "name": "VA", "name_jp": "声優"}],
      "synopsis": "A merchant guild story.", "tracks": [{"no": 1, "title": "Part 1"}],
      "whisper_prompt": "商人ギルド"}
OPTS = {"base_url": "http://x", "model": "qwen/qwen3-14b"}


def srt(lines):
    return transcribe.to_srt([{"start": i + 1, "end": i + 1.5, "text": t} for i, t in enumerate(lines)])


def make_track(name, lines, model="large-v2"):
    audio = name + ".mp3"
    open(os.path.join(AUDIO, audio), "wb").close()
    path = transcribe._transcript_paths(os.path.join(AUDIO, audio), AUDIO)
    transcribe.save_run(AUDIO, audio, "jp", model, path, text=srt(lines))
    return audio


def save_english(track, text="Hello"):
    path = transcribe._transcript_paths(os.path.join(AUDIO, track), AUDIO, transcribe.TRANSLATION_EXT)
    transcribe.save_run(AUDIO, track, "en", "google", path, text=transcribe.to_srt(
        [{"start": 1, "end": 2, "text": text}]))


def wait(job):
    for _ in range(200):
        if job["state"] not in ("queued", "running"):
            return job
        time.sleep(0.05)
    raise AssertionError("proofreading job did not finish")


def target(user):
    return json.loads(user.split("Lines to proofread:\n", 1)[1].split("\n", 1)[0])


def install(transform):
    prompts = []
    def chat(base, model, user, max_tokens=2048, system="", reasoning=None):
        lines = target(user)
        prompts.append({"base": base, "model": model, "user": user, "system": system, "reasoning": reasoning})
        got = transform(lines, len(prompts))
        return got if isinstance(got, str) else json.dumps({"lines": got}, ensure_ascii=False)
    real = translate._chat
    translate._chat = chat
    return prompts, real


def test_prompt_metadata_glossary_and_run_history():
    track = make_track("01 Prompt", ["オイディオの証人ギルド主催で、", "こんにちは", "またね"])
    save_english(track)
    prompts, real = install(lambda lines, n: ["商人ギルド主催で、" if i == 0 else x for i, x in enumerate(lines)])
    try:
        job = proofread.start(CD, OPTS, [track])
        wait(job)
        assert job["state"] == "done" and job["done"] == 1, job
        res = job["results"][0]
        assert res["ok"] and res["changes"] == 1 and res["english_stale"] is True, res
        assert res["edits"] == [{"line": 1, "start": 1, "end": 1.5,
                                 "before": "オイディオの証人ギルド主催で、",
                                 "after": "商人ギルド主催で、"}], res["edits"]
        assert len(prompts) == 1
        p = prompts[0]
        assert p["base"] == "http://x/v1" and p["reasoning"] == "none"
        assert "machine-transcribed Japanese subtitles" in p["system"]
        assert "audit every glossary entry" in p["system"] and "商人" in p["system"]
        assert "Test CD" in p["user"] and "A merchant guild story." in p["user"]
        assert "証人ギルド" in p["user"] and "merchant Guild" in p["user"]
        # timing and line count unchanged; only the obsolete kanji is replaced
        keeper = transcribe._keeper_path(os.path.join(AUDIO, track), AUDIO)
        cues = transcribe.read_subtitles(keeper)
        assert [(c["start"], c["end"]) for c in cues] == [(1, 1.5), (2, 2.5), (3, 3.5)]
        assert [c["text"] for c in cues] == ["商人ギルド主催で、", "こんにちは", "またね"]
        # the previous Whisper run is kept and the provenance makes the English stale
        rows = transcribe.variants(AUDIO, track)
        names = [v["model"] for v in rows if v["kind"] == "jp"]
        assert "large-v2" in names and any(n.startswith("proofread (qwen-qwen3-14b)") for n in names), names
        assert not any("/" in n for n in names)
        assert next(v for v in rows if v["kind"] == "en")["stale"] is True
        assert not any(v["kind"] == "jp" and v["model"] == "proofread (qwen/qwen3-14b)" for v in rows)
    finally:
        translate._chat = real


def test_bad_reply_retries_and_does_not_save():
    track = make_track("02 Bad", ["あ", "い"])
    prompts, real = install(lambda lines, n: ["only one"])
    try:
        job = proofread.start(CD, OPTS, [track])
        wait(job)
        res = job["results"][0]
        assert job["state"] == "done" and res["ok"]
        assert res["changes"] == 0 and res["skipped_chunks"] == 1 and res["retries"] == 1, res
        assert res["run"] is None
        assert res["edits"] == []
        assert len(prompts) == 2                      # one chunk, one retry
        assert len([v for v in transcribe.variants(AUDIO, track) if v["kind"] == "jp"]) == 1
    finally:
        translate._chat = real


def test_empty_replacement_is_rejected():
    track = make_track("03 Empty", ["あ"])
    prompts, real = install(lambda lines, n: [""])
    try:
        job = proofread.start(CD, OPTS, [track])
        wait(job)
        res = job["results"][0]
        assert res["changes"] == 0 and res["skipped_chunks"] == 1 and len(prompts) == 2, res
    finally:
        translate._chat = real


def test_one_bad_chunk_does_not_stop_the_good_one():
    track = make_track("04 Partial", ["良い", "悪い"])
    old = proofread.CHUNK_CUES
    proofread.CHUNK_CUES = 1
    prompts, real = install(lambda lines, n: ["良い!" ] if lines[0].startswith("良") else "{}")
    try:
        job = proofread.start(CD, OPTS, [track])
        wait(job)
        res = job["results"][0]
        assert res["changes"] == 1 and res["skipped_chunks"] == 1 and res["retries"] == 1, res
        assert [e["line"] for e in res["edits"]] == [1]       # the failed second chunk contributes no entry
        assert (res["edits"][0]["before"], res["edits"][0]["after"]) == ("良い", "良い!")
        keeper = transcribe._keeper_path(os.path.join(AUDIO, track), AUDIO)
        assert [c["text"] for c in transcribe.read_subtitles(keeper)] == ["良い!", "悪い"]
        assert any(v["model"].startswith("proofread (") for v in transcribe.variants(AUDIO, track))
    finally:
        proofread.CHUNK_CUES = old
        translate._chat = real


def test_no_change_saves_nothing():
    track = make_track("05 Same", ["そのまま"])
    prompts, real = install(lambda lines, n: lines)
    try:
        job = proofread.start(CD, OPTS, [track])
        wait(job)
        assert job["results"][0]["changes"] == 0 and job["results"][0]["run"] is None
        assert job["results"][0]["edits"] == []
        assert len([v for v in transcribe.variants(AUDIO, track) if v["kind"] == "jp"]) == 1
    finally:
        translate._chat = real


def test_repeated_proofread_keeps_each_run_and_stales_english():
    track = make_track("06 Repeat", ["ああ"])
    keep = proofread._stamp
    proofread._stamp = lambda: "2026-01-01 00-00-01"
    prompts, real = install(lambda lines, n: [lines[0] + "!"])
    try:
        wait(proofread.start(CD, OPTS, [track]))
        save_english(track)                         # English from the first proofread run
        first = next(v for v in transcribe.variants(AUDIO, track) if v["primary"] and v["kind"] == "jp")
        assert first["model"].startswith("proofread (qwen-qwen3-14b) 2026-01-01")
        save_english(track)
        assert next(v for v in transcribe.variants(AUDIO, track) if v["kind"] == "en")["stale"] is False
        proofread._stamp = lambda: "2026-01-01 00-00-02"
        wait(proofread.start(CD, OPTS, [track]))
        rows = transcribe.variants(AUDIO, track)
        proofread_runs = [v for v in rows if v["kind"] == "jp" and v["model"].startswith("proofread (")]
        assert len(proofread_runs) == 2, proofread_runs
        assert next(v for v in rows if v["kind"] == "en")["stale"] is True
    finally:
        proofread._stamp = keep
        translate._chat = real


def test_chunks_carry_context_and_report_progress():
    cues = [{"start": i, "end": i + 1, "text": f"行{i}"} for i in range(5)]
    old = proofread.CHUNK_CUES
    proofread.CHUNK_CUES = 2
    prompts, real = install(lambda lines, n: lines)
    seen = []
    try:
        out = proofread.proofread_cues(cues, CD, {"path": "x.mp3"}, OPTS, seen.append)
        assert [round(x, 2) for x in seen] == [0.4, 0.8, 1.0]
        assert len(prompts) == 3
        assert "Read-only lines before" not in prompts[0]["user"]
        assert "Read-only lines after" in prompts[0]["user"]
        assert "Read-only lines before" in prompts[1]["user"] and "Read-only lines after" in prompts[1]["user"]
        assert "Read-only lines after" not in prompts[2]["user"]
        assert out["changed"] == 0 and out["skipped_chunks"] == 0
    finally:
        proofread.CHUNK_CUES = old
        translate._chat = real


def test_only_a_standard_srt_is_eligible():
    open(os.path.join(AUDIO, "plain.mp3"), "wb").close()
    with open(os.path.join(AUDIO, "plain.vtt"), "w", encoding="utf-8") as f:
        f.write("WEBVTT\n\n00:00:01.000 --> 00:00:02.000\nテスト\n")
    open(os.path.join(AUDIO, "tagged.mp3"), "wb").close()
    with open(os.path.join(AUDIO, "tagged.ja.srt"), "w", encoding="utf-8") as f:
        f.write(srt(["タグ"]))
    for name in ("plain.mp3", "tagged.mp3"):
        try:
            proofread.start(CD, OPTS, [name])
            assert False, name
        except ValueError as e:
            assert "Japanese .srt" in str(e) and "standard" in str(e)


def test_same_cd_jobs_do_not_race():
    track = make_track("07 Guard", ["あ"])
    real_tr, real_sub, real_pr = transcribe.active_job, subtrans.active_job, proofread.active_job
    try:
        transcribe.active_job = lambda cd_id=None: {"id": "tx"}
        try:
            proofread.start(CD, OPTS, [track])
            assert False
        except RuntimeError as e:
            assert "transcribed" in str(e)
        transcribe.active_job = real_tr
        subtrans.active_job = lambda cd_id=None: {"id": "tr"}
        try:
            proofread.start(CD, OPTS, [track])
            assert False
        except RuntimeError as e:
            assert "translated" in str(e)
        subtrans.active_job = real_sub
        proofread.active_job = lambda cd_id=None: {"id": "pf"}
        for call in (lambda: transcribe.start(CD), lambda: subtrans.start(CD, "llm", OPTS)):
            try:
                call()
                assert False
            except RuntimeError as e:
                assert "proofread" in str(e).lower()
    finally:
        transcribe.active_job, subtrans.active_job, proofread.active_job = real_tr, real_sub, real_pr


def test_parse_accepts_fenced_json_and_bare_array():
    assert proofread._parse('```json\n{"lines": ["甲", "乙"]}\n```', 2) == ["甲", "乙"]
    assert proofread._parse('["甲", "乙"]', 2) == ["甲", "乙"]
    assert proofread._parse('{"lines": ["甲"]}', 2) is None
    assert proofread._parse('not json', 2) is None
