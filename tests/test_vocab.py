"""Translator vocabulary: rule cleaning and merging, what the LLM is sent, mining into a temporary library."""
import json, os, sys, tempfile, time
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))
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
    # an echoed format line, the key names, and a rule that translates a word to itself are not rules
    assert vocab.valid_rules("日本語=English\nglossary=glossary\nヒフミ=Hifumi") == "ヒフミ=Hifumi"
    merged = vocab.merge("ヒロ=Hero\nnote line", "ヒロ=Hiro\nお姉ちゃん=Big sis\nnote line")
    assert merged == "ヒロ=Hero\nnote line\nお姉ちゃん=Big sis"          # the user's spelling wins, no duplicates
    assert vocab.merge("a\nb\nc", limit=2) == "a\nb"


def test_window_mining_keeps_only_terms_that_come_back():
    rules = "七斬り学園=Nanakiri Academy\n悲鳴=Hime\n旧校舎の神隠し=The vanishing\nアニメイト=Animate"
    text = ("七斬り学園で昔から噂されている七不思議。旧校舎の神隠しの話だ。七斬り学園の旧校舎の神隠しは今も続く。"
            "悲鳴が聞こえた。")
    assert vocab.recurring(rules, text) == "七斬り学園=Nanakiri Academy\n旧校舎の神隠し=The vanishing"
    # a name the catalogue spells is worth a rule even when the script says it once
    assert vocab.recurring("ユウ=Yu\n悲鳴=Hime", text, keep="テスト ユウの夜") == "ユウ=Yu"


def test_a_mined_rule_that_only_spells_the_sound_is_dropped():
    """神隠し=Kamikakushi translates nothing, and a translator that obeys it writes romaji into English dialogue."""
    from core import romaji
    cd = {"title_jp": "超密着！取り憑かれCD 「幽幻ロマンチカ」 第壱の謎 鴉天狗 ヒフミ",
          "voice_actors": [{"name": "Kenichirou Oohashi", "name_jp": "大橋賢一郎"}]}
    rules = ("神隠し=Kamikakushi\n七不思議=Nana Fushigi\nヒフミ=Hifumi\n鴉天狗 ヒフミ=Karasu Tengu Hifumi\n"
             "大橋賢一郎=Oohashi Kenichirou\n神隠し=spirited away")
    kept, dropped = vocab.sound_only(rules, cd)
    if not romaji.title("神隠し"):                  # no word splitter: no readings, so nothing is dropped
        assert (kept, dropped) == (rules, [])
        return
    assert dropped == ["神隠し=Kamikakushi", "七不思議=Nana Fushigi"]       # terms: the meaning is missing
    assert kept.splitlines() == ["ヒフミ=Hifumi",                          # a character named in the catalogue entry
                                 "鴉天狗 ヒフミ=Karasu Tengu Hifumi",        # …however the model spaced it
                                 "大橋賢一郎=Oohashi Kenichirou",           # a voice actor: romaji is the right answer
                                 "神隠し=spirited away"]


def test_mining_asks_for_a_meaning_and_never_for_a_sound():
    for how in (vocab.MINE_SYSTEM, vocab.RULES_HOW, vocab.SCRIPT_RULES):
        assert "神隠し=spirited away" in how and "Kamikakushi" in how
    assert "romaji" in vocab.RULES_HOW
    assert "spirited away" in T.SUBTITLE_PROMPT and "kamikakushi" in T.SUBTITLE_PROMPT


def test_mining_reply_is_read_however_the_model_tidies_it():
    good = json.dumps({"glossary": "ヒフミ=Hifumi\n幽幻ロマンチカ=Yuugen Romantica",
                       "tone": "Hifumi teases. The listener is the heroine."}, ensure_ascii=False)
    assert vocab._parse_reply(good) == {"glossary": "ヒフミ=Hifumi\n幽幻ロマンチカ=Yuugen Romantica",
                                        "tone": "Hifumi teases. The listener is the heroine."}
    # a model that answers with the rules under "tone" and nothing under "glossary"
    swapped = json.dumps({"glossary": "", "tone": "ヒフミ=Hifumi\nA teasing tengu."}, ensure_ascii=False)
    assert vocab._parse_reply(swapped) == {"glossary": "ヒフミ=Hifumi", "tone": "A teasing tengu."}
    # a one-paragraph tone answer is split into one fact per line
    para = ("Hifumi speaks roughly and teases the listener. The heroine is the listener. "
            "The mood is eerie and romantic, with possession as its theme, and the night school setting carries it.")
    assert len(vocab.tone_lines(para).splitlines()) == 3
    # not JSON at all: no rules, no tone, and no exception
    assert vocab._parse_reply("I could not do that.") == {"glossary": "", "tone": ""}


def test_llm_only_gets_rules_that_appear_in_its_lines():
    brief = T._brief("ヒロ=Hiro\nユウ=Yu\n誰か=somebody\nfree note", "Teasing neighbour.", ["ヒロ、おはよう"])
    assert "ヒロ=Hiro" in brief and "ユウ" not in brief and "free note" in brief and "Teasing neighbour." in brief
    assert T._brief("", "", ["あ"]) == ""


def test_mining_asks_for_voices_and_never_for_the_mood():
    """The notes are instructions: telling a translation model 'the mood is eerie' changed nothing, telling it
    'calls her 人間, never sincere' did (measured on hy-mt2-7b)."""
    how = vocab.TONE_HOW
    assert "one line per speaker" in how and "俺" in how and "あんた" in how and "never write about the mood" in how
    assert "Narrator:" in how and "Listener:" in how
    # the shape the user asked for, given to the model as a finished line, and the shapes that get thrown away
    assert "ヒフミ (Hifumi): arrogant" in how and "The narrator speaks formally to the audience" in how
    assert "Mood/Theme" in how


def test_voices_come_from_the_script_not_from_the_catalogue_entry():
    """A catalogue entry names the cast but never quotes them, so a model asked for voices there invents them: sugoi
    gave ヒフミ 君 / 〜だよ / わはは, when the script has あんた / 〜ぜ / ふっふ."""
    assert "a catalogue entry holds no dialogue" in vocab.TONE_HOW_META
    cd = {"title_jp": "幽幻ロマンチカ", "tracks": [], "glossary": "", "characters": ""}
    catalogue = vocab._prompt(cd, "", "", None)
    script = vocab._prompt(cd, "", "", "なあ、知ってるか?")
    assert vocab.TONE_HOW_META in catalogue and vocab.TONE_HOW not in catalogue
    assert vocab.TONE_HOW in script


def test_voice_notes_that_describe_the_work_are_dropped():
    """Mining 《幽幻ロマンチカ》/ザクロ answered with one line per track title — "The senior student speaks
    suspiciously to the audience", "The voice actor … speaks in a normal tone" — so the field showed prose a
    translator cannot follow. Only "Speaker: … how they talk, in their Japanese" lines are kept."""
    good = ("ヒフミ (Hifumi): arrogant, teasing crow tengu — 俺 for himself, あんた／人間 for you, 〜ぜ／〜ねえ "
            "endings, laughs ふっふ; never sincere, never polite.\n"
            "Listener: the heroine, addressed as あんた or 人間 and never named.\n"
            "Narrator: neutral third-person storytelling in the past tense.")
    junk = ("The narrator speaks formally to the audience, introducing the story.\n"
            "The protagonist is female, she is the love interest of ザクロ\n"
            "The mysterious fox character speaks teasingly to the audience.\n"
            "The senior student speaks suspiciously and formally to the audience.\n"
            "The voice actor portraying the protagonist speaks in a normal tone.")
    kept, dropped = vocab.valid_tone(good + "\n" + junk)
    assert kept.splitlines() == good.splitlines()
    assert len(dropped) == 5
    # a heading with a colon is still a description of the work, and a bullet is not part of the note
    kept, dropped = vocab.valid_tone("Mood/Theme: Dramatic, possessive.\n"
                                     "Listener's role: the object whose routine is being ended.\n"
                                     "- ザクロ (Zakuro): teasing, 俺 for himself, お前 for you")
    assert kept == "ザクロ (Zakuro): teasing, 俺 for himself, お前 for you" and len(dropped) == 2
    # a speaker with nothing Japanese quoted is a guess, not evidence; Listener and Narrator are the exceptions
    kept, dropped = vocab.valid_tone("Zakuro: teasing and formal.\nNarrator: past tense, no I.")
    assert kept == "Narrator: past tense, no I." and dropped == ["Zakuro: teasing and formal."]


def test_voice_notes_are_sent_as_instructions_and_background_is_kept_apart():
    brief = T._brief("", "ヒフミ (Hifumi): 俺 for himself, never polite.\nStory of the game X: a girl meets a tengu.",
                     ["あんたはどうされたい?"])
    voice, _, background = brief.partition("Background of the work")
    assert "Voice notes — how each person talks" in voice and "Keep every speaker's voice the same" in voice
    assert "never polite" in voice and "a girl meets a tengu" not in voice
    assert "a girl meets a tengu" in background and "never polite" not in background
    # a note quotes the Japanese ("俺", "ふっふ"); without this the model copies it into the line it is translating
    assert "Never copy their Japanese" in voice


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


def test_a_video_end_card_is_not_mined_or_learned_as_a_name():
    """【はじめしゃちょーエンディング】 is Whisper's YouTube memory: it must not become a glossary name."""
    library()
    audio = tempfile.mkdtemp()
    with open(os.path.join(audio, "01 Hello.srt"), "w", encoding="utf-8") as f:
        f.write("1\n00:00:01,000 --> 00:00:02,000\nユウ、おはよう\n\n"
                "2\n00:00:08,000 --> 00:00:09,000\n【はじめしゃちょーエンディング】\n\n")
    open(os.path.join(audio, "01 Hello.mp3"), "wb").close()
    cd_id = db.insert_cd({"title": "Test", "audio_dir": audio})
    assert vocab._script(db.get_cd(cd_id)) == "【01 Hello.mp3】\nユウ、おはよう"
    assert vocab.learn(cd_id, [("【はじめしゃちょーエンディング】", "[Hajime Shacho Ending]")],
                       "http://x", "m") == 0


def test_a_mined_kanji_term_reaches_whisper_only_when_the_catalogue_spells_it():
    """Feeding a mined term back as a Whisper prompt teaches it the mishearing (急行車 for 旧校舎)."""
    from audio import whisper_prompt
    cd = {"title_jp": "超密着！取り憑かれCD 「幽幻ロマンチカ」 第壱の謎 鴉天狗 ヒフミ",
          "series_jp": "幽幻ロマンチカ", "tracks": [{"title": "旧校舎の神隠し"}],
          "glossary": "急行車=Kyuukyousha\n鴉天狗=Karasu Tengu\nヒフミ=Hifumi\n七斬り学園=Nanakiri\n西裏の山奥=Nishiura"}
    names = [n for n, _ in whisper_prompt.gather(cd)]
    assert "ヒフミ" in names                     # kana-only: safe, a name can't be a kanji homophone
    assert "鴉天狗" in names                     # kanji the catalogue itself spells
    assert "急行車" not in names                 # kanji only the transcript has: probably a mishearing
    assert "七斬り学園" not in names and "西裏の山奥" not in names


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
        if "Here is part of the script" in user:
            reply = {"glossary": "ユウ=Yu\nヒロ=Someone Else",
                     "tone": "ユウ (Yu): shy, short polite lines — おはよう, never 〜ぜ"}
        elif "PAIRS" in user:
            reply = {"glossary": "ミサキ=Misaki"}
        else:
            # a catalogue entry names the cast but never quotes them: asked for voices the model invents one per track
            reply = {"glossary": "ヒロ=Hiro",
                     "tone": ["The narrator speaks formally to the audience, introducing the story.",
                              "The senior student speaks suspiciously and formally to the audience."]}
        return Resp({"choices": [{"message": {"content": "<think>hm</think>" + json.dumps(reply, ensure_ascii=False)}}]})
    return post


def test_mining_adds_to_the_cd_without_touching_what_the_user_wrote():
    folder = library()
    audio = tempfile.mkdtemp()
    with open(os.path.join(audio, "01 Hello.srt"), "w", encoding="utf-8") as f:
        # the mined term has to come back in the extract, or window mining drops it as a passing word
        f.write("1\n00:00:01,000 --> 00:00:02,000\nユウ、おはよう\n\n"
                "2\n00:00:03,000 --> 00:00:04,000\nユウ、待って\n\n")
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
        # only the script's voice note is kept; the catalogue entry's invented ones are thrown away and counted
        assert cd["tone_notes"].splitlines() == ["ユウ (Yu): shy, short polite lines — おはよう, never 〜ぜ"]
        assert job["glossary_added"] == 1 and job["tone_added"] == 1 and job["done"] == job["total"] == 2
        assert job["tone_skipped"] == 2 and job["skipped_notes"][0].startswith("The narrator speaks formally")
        assert "ユウ、おはよう" in sent[1] and "A neighbour story" in sent[0]
        # names learned from a finished translation are added the same way
        assert vocab.learn(cd_id, [("ミサキさん、来て", "Misaki, come here")], "http://x", "m") == 1
        assert "ミサキ=Misaki" in db.get_cd(cd_id)["glossary"]
        assert vocab.learn(cd_id, [("はい", "Yes")], "http://x", "m") == 0          # nothing name-like: no request at all
        # the next translation is given the CD's vocabulary, with the global glossary first
        vocab.set_global("先生=Sensei")
        g, t = vocab.for_cd(db.get_cd(cd_id))
        assert g.splitlines()[0] == "先生=Sensei" and "ユウ=Yu" in g and "ユウ (Yu): shy" in t
    finally:
        restore()


def test_mining_leaves_out_the_rules_that_only_spell_a_sound():
    """A run that comes back with 神隠し=Kamikakushi saves nothing for it, and says how many it dropped."""
    from core import romaji
    if not romaji.title("神隠し"):          # without the word splitter there are no readings, so nothing is dropped
        return
    library()
    audio = tempfile.mkdtemp()
    with open(os.path.join(audio, "01 Hello.srt"), "w", encoding="utf-8") as f:
        f.write("1\n00:00:01,000 --> 00:00:02,000\n神隠しにあっちまうんだよ。\n\n")
    open(os.path.join(audio, "01 Hello.mp3"), "wb").close()
    cd_id = db.insert_cd({"title": "Test", "title_jp": "テスト ヒフミの夜", "synopsis": "A school story",
                          "audio_dir": audio})
    reply = {"glossary": "神隠し=Kamikakushi\nヒフミ=Hifumi", "tone": ""}
    fake(post=lambda url, **kw: Resp({"choices": [{"message": {"content": json.dumps(reply, ensure_ascii=False)}}]}))
    try:
        job = vocab.start(db.get_cd(cd_id), {"base_url": "http://x", "model": "m"})
        for _ in range(100):
            if job["state"] not in ("queued", "running"):
                break
            time.sleep(0.05)
        assert job["state"] == "done", job
        cd = db.get_cd(cd_id)
        assert cd["glossary"] == "ヒフミ=Hifumi"        # the name survives, the romaji term does not
        assert job["glossary_skipped"] == 1 and job["skipped_rules"] == ["神隠し=Kamikakushi"]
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


def test_story_terms_and_vndb_story_cleaning(monkeypatch=None):
    from audio import whisper_prompt
    assert whisper_prompt.story_terms("王国ルミナスでルミナスの姫がクリスタルを探す。クリスタル、ルミナス。") == ["ルミナス", "クリスタル"]
    from meta import vndb
    rows = [{"title": "T", "alttitle": "題", "description": "A tale.\n[spoiler]She dies[/spoiler]\n[From [url=x]Site[/url]]",
             "tags": [{"name": "Magic", "rating": 2, "spoiler": 0}, {"name": "Twist", "rating": 3, "spoiler": 2}]}]
    orig = vndb._post
    vndb._post = lambda *a, **k: rows
    try:
        s = vndb.story("v1")
    finally:
        vndb._post = orig
    assert "dies" not in s["description"] and s["description"].startswith("A tale.") and s["tags"] == ["Magic"]


def test_given_name_order_for_the_primer():
    assert vocab._given("Ioto Hibiki", "伊音 響") == "Hibiki"
    assert vocab._given("John Smith", "ジョン・スミス") == "John"
    assert vocab._given("Minami", "魅ナミ") == "Minami"
