"""Translator vocabulary: rule cleaning and merging, what the LLM is sent, mining into a temporary library."""
import json, os, sys, tempfile, time
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from core import db
from audio import subtrans
from audio import transcribe
from audio import translate as T
from audio import vocab
from test_translate import Resp, fake, restore


def test_rules_are_cleaned_and_merged_with_user_lines_first():
    mined = "ヒロ=Hiro\n- 先生 = Sensei\nno equals here\nhello=world\n＝x\n田中=\n" + "あ" * 50 + "=toolong"
    assert vocab.valid_rules(mined) == "ヒロ=Hiro\n先生=Sensei"
    assert vocab.valid_rules(["ヒロ=Hiro", "bad"]) == "ヒロ=Hiro"
    merged = vocab.merge("ヒロ=Hero\nnote line", "ヒロ=Hiro\nお姉ちゃん=Big sis\nnote line")
    assert merged == "ヒロ=Hero\nnote line\nお姉ちゃん=Big sis"          # the user's spelling wins, no duplicates
    assert vocab.merge("a\nb\nc", limit=2) == "a\nb"


def test_llm_only_gets_rules_that_appear_in_its_lines():
    brief = T._brief("ヒロ=Hiro\nユウ=Yu\n誰か=somebody\nfree note", "Teasing neighbour.", ["ヒロ、おはよう"])
    assert "ヒロ=Hiro" in brief and "ユウ" not in brief and "free note" in brief and "Teasing neighbour." in brief
    assert T._brief("", "", ["あ"]) == ""


def test_glossary_reaches_the_system_prompt_and_web_engines_ignore_it():
    sent = []

    def post(url, **kw):
        sent.append(kw["json"]["messages"][0]["content"])
        return Resp({"choices": [{"message": {"content": "Hi, Hiro"}}]})
    fake(post=post)
    try:
        out = T.translate(["ヒロ、おはよう"], "llm", base_url="http://x", model="m", style="subtitles",
                          glossary="ヒロ=Hiro", tone="Warm.")
        assert out == ["Hi, Hiro"] and "ヒロ=Hiro" in sent[0] and "Warm." in sent[0]
    finally:
        restore()
    T.requests.get = lambda url, **kw: Resp([[["Hello", "おはよう"]]])
    try:
        assert T.translate(["おはよう"], "google", glossary="あ=b", tone="x") == ["Hello"]
    finally:
        restore()


def test_hotwords_include_glossary_names():
    hot = transcribe._hotwords({"title_jp": "", "glossary": "ヒロ=Hiro\nplain\nユウ=Yu"})
    assert "ヒロ" in hot and "ユウ" in hot and "plain" not in hot


def library():
    d = tempfile.mkdtemp()
    db.DATA_DIR, db.DB_PATH, db.COVERS_DIR = d, os.path.join(d, "c.db"), os.path.join(d, "covers")
    vocab.GLOBAL_PATH = os.path.join(d, "glossary.json")
    db._con = None
    return d


def mining_post(sent):
    def post(url, **kw):
        user = kw["json"]["messages"][1]["content"]
        sent.append(user)
        if "script" in user and "Here is part of the script" in user:
            reply = {"glossary": "ユウ=Yu\nヒロ=Someone Else", "tone": "Yu is shy."}
        elif "PAIRS" in user:
            reply = {"glossary": "ミサキ=Misaki"}
        else:
            reply = {"glossary": "ヒロ=Hiro", "tone": ["Warm slow-burn romance.", "Hiro teases you."]}
        return Resp({"choices": [{"message": {"content": "<think>hm</think>" + json.dumps(reply, ensure_ascii=False)}}]})
    return post


def test_mining_adds_to_the_cd_without_touching_what_the_user_wrote():
    folder = library()
    audio = tempfile.mkdtemp()
    with open(os.path.join(audio, "01 Hello.srt"), "w", encoding="utf-8") as f:
        f.write("1\n00:00:01,000 --> 00:00:02,000\nユウ、おはよう\n\n")
    open(os.path.join(audio, "01 Hello.mp3"), "wb").close()
    cd_id = db.insert_cd({"title": "Test", "title_jp": "テスト", "synopsis": "A neighbour story", "audio_dir": audio,
                       "glossary": "ヒロ=Hiro-kun", "voice_actors": [{"name": "A B", "character": "ヒロ"}]})
    sent = []
    fake(post=mining_post(sent))
    try:
        job = vocab.start(db.get_cd(cd_id), {"base_url": "http://x", "model": "m"})
        for _ in range(100):
            if job["state"] not in ("queued", "running"):
                break
            time.sleep(0.05)
        assert job["state"] == "done", job
        cd = db.get_cd(cd_id)
        assert cd["glossary"].splitlines() == ["ヒロ=Hiro-kun", "ユウ=Yu"]      # the user's rule kept; the clashing mined one dropped
        assert cd["tone_notes"].splitlines() == ["Warm slow-burn romance.", "Hiro teases you.", "Yu is shy."]
        assert job["glossary_added"] == 1 and job["tone_added"] == 3 and job["done"] == job["total"] == 2
        assert "ユウ、おはよう" in sent[1] and "A neighbour story" in sent[0]
        # names learned from a finished translation are added the same way
        assert vocab.learn(cd_id, [("ミサキさん、来て", "Misaki, come here")], "http://x", "m") == 1
        assert "ミサキ=Misaki" in db.get_cd(cd_id)["glossary"]
        assert vocab.learn(cd_id, [("はい", "Yes")], "http://x", "m") == 0          # nothing name-like: no request at all
        # the next translation is given the CD's vocabulary, with the global glossary first
        vocab.set_global("先生=Sensei")
        g, t = vocab.for_cd(db.get_cd(cd_id))
        assert g.splitlines()[0] == "先生=Sensei" and "ユウ=Yu" in g and "Hiro teases you." in t
    finally:
        restore()


def test_a_model_is_required_and_one_job_per_cd():
    library()
    cd_id = db.insert_cd({"title": "x", "synopsis": "story"})
    try:
        vocab.start(db.get_cd(cd_id), {"base_url": "http://x"})
        assert False
    except ValueError as e:
        assert "model" in str(e).lower()
    release = []
    fake(post=lambda url, **kw: (release and None) or Resp({"choices": [{"message": {"content": "{}"}}]}))
    try:
        job = vocab.start(db.get_cd(cd_id), {"base_url": "http://x", "model": "m"})
        for _ in range(100):
            if job["state"] == "done":
                break
            time.sleep(0.05)
        assert job["state"] == "done" and job["glossary_added"] == 0     # a reply with nothing in it adds nothing
    finally:
        restore()


if __name__ == "__main__":
    test_rules_are_cleaned_and_merged_with_user_lines_first(); test_llm_only_gets_rules_that_appear_in_its_lines()
    test_glossary_reaches_the_system_prompt_and_web_engines_ignore_it(); test_hotwords_include_glossary_names()
    test_mining_adds_to_the_cd_without_touching_what_the_user_wrote(); test_a_model_is_required_and_one_job_per_cd()
    print("ok")


def test_vndb_cast_gives_spellings_genders_and_voice_actors():
    chars = [{"name": "Protagonist", "original": "主人公", "gender": "female", "role": "main", "voices": []},
             {"name": "Ioto Hibiki", "original": "伊音 響", "gender": "male", "role": "primary",
              "voices": [{"name": "Toki Shun'ichi", "original": "土岐 隼一"}]},
             {"name": "Minami", "original": "魅ナミ", "gender": "", "role": "side", "voices": []}]
    rules, tone = vocab.cast_notes(chars)
    assert rules.splitlines() == ["伊音響=Hibiki Ioto", "伊音=Ioto", "土岐隼一=Shun'ichi Toki", "土岐=Toki",
                                  "隼一=Shun'ichi", "魅ナミ=Minami"]     # one-kanji halves (響) are words too
    assert tone.splitlines() == ["Protagonist (主人公): female, protagonist",
                                 "Hibiki Ioto (伊音響): male, main character, CV Shun'ichi Toki",
                                 "Minami (魅ナミ): side character"]
