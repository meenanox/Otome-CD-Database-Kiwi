"""English subtitles: cues keep their timing, the LLM sees context, .en.srt is written beside the audio."""
import json, os, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from audio import subtrans
from audio import transcribe
from audio import translate as T
from test_translate import Resp, fake, restore

JA = "1\n00:00:01,000 --> 00:00:02,500\nおはよう\n\n2\n00:00:03,000 --> 00:00:04,000\n[SPEAKER_00]: 今日も\nいい天気ですね\n\n"


def llm_post(sent):
    def post(url, **kw):
        user = kw["json"]["messages"][1]["content"]
        sent.append((kw["json"]["messages"][0]["content"], user))
        last = user.split("\n")[-1]
        if "JSON array" in user:
            reply = json.dumps([f"EN:{t}" for t in json.loads(last)], ensure_ascii=False)
        else:
            reply = f"EN:{last}"
        return Resp({"choices": [{"message": {"content": reply}}]})
    return post


def test_cues_keep_timing_and_chunks_carry_context():
    sent = []
    fake(post=llm_post(sent))
    old = subtrans.CHUNK
    subtrans.CHUNK = 2
    try:
        cues = [{"start": i, "end": i + 0.5, "text": f"行{i}"} for i in range(5)]
        out = subtrans.translate_cues(cues, "llm", {"base_url": "http://x", "model": "m"})
        assert [(c["start"], c["end"]) for c in out] == [(i, i + 0.5) for i in range(5)]
        assert out[3]["text"] == "EN:行3"
        assert len(sent) == 3                                    # 2 + 2 + 1 cues
        assert "dialogue subtitles" in sent[0][0]                # the subtitle prompt, not the metadata one
        assert "Earlier lines" not in sent[0][1] and "行0" in sent[1][1].split("Translate")[0]
    finally:
        subtrans.CHUNK = old
        restore()


def test_progress_and_cancel():
    fake(post=llm_post([]))
    old = subtrans.CHUNK
    subtrans.CHUNK = 1
    try:
        seen = []
        cues = [{"start": i, "end": i + 1, "text": "あ"} for i in range(4)]
        subtrans.translate_cues(cues, "llm", {"base_url": "http://x", "model": "m"}, seen.append)
        assert seen == [0.25, 0.5, 0.75, 1.0]
        try:
            subtrans.translate_cues(cues, "llm", {"base_url": "http://x", "model": "m"}, should_stop=lambda: True)
            assert False
        except InterruptedError:
            pass
    finally:
        subtrans.CHUNK = old
        restore()


def test_track_is_written_beside_audio_and_scan_finds_it():
    fake(post=llm_post([]))
    try:
        with tempfile.TemporaryDirectory() as d:
            for name in ("01 Hello.mp3",):
                open(os.path.join(d, name), "wb").close()
            with open(os.path.join(d, "01 Hello.srt"), "w", encoding="utf-8") as f:
                f.write(JA)
            track = transcribe.scan(d)[0]
            assert track["translation"] is None
            res = subtrans.translate_track(d, track, "llm", {"base_url": "http://x", "model": "m"})
            assert res["cues"] == 2 and os.path.basename(res["file"]) == "01 Hello.en.srt"
            segs = transcribe.read_subtitles(res["file"])
            assert [(s["start"], s["end"]) for s in segs] == [(1.0, 2.5), (3.0, 4.0)]
            assert segs[1]["text"] == "EN:今日も いい天気ですね"      # speaker tag dropped, two lines joined
            again = transcribe.scan(d)[0]
            assert again["translation"] == "01 Hello.en.srt" and again["transcript"] == "01 Hello.srt"
    finally:
        restore()


def test_plain_script_without_timing_is_refused():
    try:
        subtrans.timed_cues([{"start": None, "end": None, "text": "あ"}])
        assert False
    except ValueError as e:
        assert "timing" in str(e)
    assert subtrans.timed_cues([{"start": 5, "end": None, "text": "あ"}])[0]["end"] == 5 + subtrans.FALLBACK_LENGTH
