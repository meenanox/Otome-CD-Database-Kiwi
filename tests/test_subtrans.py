"""English subtitles: cues keep their timing, the LLM sees context, .en.srt is written beside the audio."""
import json, os, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))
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


def test_names_are_not_learned_from_unsure_lines():
    old = transcribe.read_review
    transcribe.read_review = lambda audio_dir, path: [{"start": 1.0, "text": "アッデル……。", "p": 0.39}]
    try:
        cues = [{"start": 1.0, "end": 2.0, "text": "アッデル……。"},
                {"start": 3.0, "end": 4.0, "text": "桜庭君、待って"}]
        english = [{"text": "Adel..."}, {"text": "Sakuraba-kun, wait"}]
        assert subtrans._learning_pairs("d", {"path": "01.mp3"}, cues, english) == \
            [("桜庭君、待って", "Sakuraba-kun, wait")]
    finally:
        transcribe.read_review = old


def test_plain_script_without_timing_is_refused():
    try:
        subtrans.timed_cues([{"start": None, "end": None, "text": "あ"}])
        assert False
    except ValueError as e:
        assert "timing" in str(e)
    assert subtrans.timed_cues([{"start": 5, "end": None, "text": "あ"}])[0]["end"] == 5 + subtrans.FALLBACK_LENGTH


def test_fit_lines_splits_without_losing_words():
    text = "People who vanished turned up deep in the mountains with no memory"
    out = subtrans.fit_lines(text)
    lines = out.split("\n")
    assert len(lines) == 2
    assert " ".join(lines) == text                       # nothing dropped, nothing added
    assert max(len(l) for l in lines) <= subtrans.LINE
    assert abs(len(lines[0]) - len(lines[1])) < 15       # balanced, not one word on the second line
    # a cue that already fits is left exactly as it was
    assert subtrans.fit_lines("See? You can feel my grip clearly.") == "See? You can feel my grip clearly."
    # the model's own line break is re-flowed, not kept
    assert subtrans.fit_lines("Odd.\nThen how about this?") == "Odd. Then how about this?"
    # too long for two lines: the words still all survive
    long = " ".join(["word"] * 40)
    assert " ".join(subtrans.fit_lines(long).split("\n")) == long


def test_narration_runs_are_flagged_and_hinted_to_the_model():
    cues = [{"start": 0, "end": 1, "text": "昔、旧校舎の建っている場所には天狗の塚があったんだ。"},
            {"start": 1, "end": 2, "text": "校舎を建てるときに邪魔になるからって理由で、"},
            {"start": 2, "end": 3, "text": "その塚をよそへ動かした。"},
            {"start": 3, "end": 4, "text": "[SPEAKER_00]: なあ、知ってるか?"},
            {"start": 4, "end": 5, "text": "夜、一人で校舎に残っていると、神隠しにあっちまうんだよ。"}]
    assert subtrans.narration_flags(cues) == [True, True, True, False, False]

    sent = []
    fake(post=llm_post(sent))
    try:
        subtrans.translate_cues(cues, "llm", {"base_url": "http://x", "model": "m"})
        assert "narrator telling the story" in sent[0][0]
        assert "Line 1–3 of this batch" in sent[0][0]
        # a lone speechless line among dialogue is not called narration
        lone = [{"start": 0, "end": 1, "text": "行った。"}, {"start": 1, "end": 2, "text": "そうだね。"}]
        assert subtrans.narration_flags(lone) == [False, False]
    finally:
        restore()
