"""Anki mining: a Yomitan card is matched to its line, then gets the clip, cover, source, tags and deck."""
import os
import subprocess
import sys
import tempfile
import time

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))
from audio import anki
from audio import optional_tools as tools

SEGS = [{"start": 1.0, "end": 2.5, "text": "おはよう"},
        {"start": 3.0, "end": 5.0, "text": "だけど、押し通らせてもらうわ！ 覚悟して。"},
        {"start": 6.0, "end": 7.0, "text": "はい"},
        {"start": 8.0, "end": 9.5, "text": "だけど、押し通らせてもらうわ！"}]
EN = [{"start": 1.0, "end": 2.5, "text": "Morning"}, {"start": 3.0, "end": 5.0, "text": "But I'll push through!"},
      {"start": 6.0, "end": 7.0, "text": "Yes"}, {"start": 8.0, "end": 9.5, "text": "Push through!"}]


@pytest.fixture(autouse=True)
def settings_file(tmp_path, monkeypatch):
    monkeypatch.setattr(anki, "SETTINGS_PATH", str(tmp_path / "anki.json"))


class FakeAnki:
    """Enough of AnkiConnect for mine(): notes by id, and a log of what was called."""

    def __init__(self, notes):
        self.notes = {n["noteId"]: n for n in notes}
        self.log = []

    def __call__(self, action, settings=None, **p):
        self.log.append((action, p))
        if action == "findNotes":
            return list(self.notes)
        if action == "notesInfo":
            return [self.notes[i] for i in p["notes"] if i in self.notes]
        if action in ("storeMediaFile",):
            return p["filename"]
        return None

    def calls(self, action):
        return [p for a, p in self.log if a == action]


def note(nid, sentence, mod=None, **fields):
    f = {k: {"value": "", "order": i} for i, k in enumerate(
        ("Expression", "Sentence", "SentenceAudio", "Picture", "MiscInfo"))}
    f["Expression"]["value"], f["Sentence"]["value"] = "押し通る", sentence
    for k, v in fields.items():
        f[k] = {"value": v}
    return {"noteId": nid, "modelName": "Lapis", "fields": f, "cards": [nid * 10], "tags": ["yomitan"],
            "mod": int(time.time()) if mod is None else mod}


def test_matching_ignores_markup_punctuation_and_speaker_line():
    assert anki.match_line("だけど、<b>押し通らせて</b>もらうわ！", SEGS, t=3.5) == 1
    assert anki.match_line("だけど、<b>押し通らせて</b>もらうわ！", SEGS, t=8.2) == 3     # nearest the playhead
    assert anki.match_line("レイン<br>だけど、<b>押し通らせて</b>もらうわ", SEGS, t=9) == 3   # GSM "speaker<br>line"
    assert anki.match_line("覚悟して。", SEGS) == 1                                  # Yomitan cut the line at 。
    assert anki.match_line("はい", SEGS) is None                                    # too short to trust
    assert anki.match_line("全然違う文です", SEGS) is None


def test_tags_and_track_numbers():
    cd = {"id": 7, "title": 'Diabolik Lovers "Vol. 3"  逆巻アヤト'}
    assert anki.tags_for(cd, 3) == ["CD::Diabolik_Lovers_Vol._3_逆巻アヤト", "Track03", "OtomeAudioWeb"]
    assert anki.tags_for(cd, 12, "app")[-2:] == ["Track12", "OtomeAudioApp"]
    assert anki.track_number("Disc1/03 プロローグ.mp3") == 3
    assert anki.track_number("CD1 Track 07.flac") == 7
    assert anki.track_number("プロローグ.mp3", 5) == 5


def test_mine_fills_the_matching_card(monkeypatch):
    fake = FakeAnki([note(1, "全然違う"), note(2, "だけど、<b>押し通らせて</b>もらうわ！"),
                     note(3, "だけど、押し通らせてもらうわ！", mod=int(time.time()) - 7200)])     # too old
    monkeypatch.setattr(anki, "call", fake)
    monkeypatch.setattr(anki, "clip", lambda *a: b"mp3")
    monkeypatch.setattr(anki, "cover_bytes", lambda cd: b"jpg")
    cd = {"id": 7, "title": "Test CD"}
    r = anki.mine(cd, "x.mp3", "03 Track.mp3", SEGS, EN, t=3.2, track_index=3)
    assert r["matched"] and r["note_id"] == 2 and r["line_index"] == 1
    upd = fake.calls("updateNoteFields")[0]["note"]
    assert upd["id"] == 2
    assert upd["fields"]["SentenceAudio"] == "[sound:otome_7_tr03_3000.mp3]"
    assert upd["fields"]["Picture"] == '<img src="otome_cover_7.jpg">'
    assert upd["fields"]["MiscInfo"] == "Test CD<br>Track 03 · 03 Track · 0:03<br>EN: But I&#x27;ll push through!"
    assert fake.calls("addTags")[0] == {"notes": [2], "tags": "CD::Test_CD Track03 OtomeAudioWeb"}
    assert fake.calls("changeDeck")[0] == {"cards": [20], "deck": "MiningGroups::OTOME-AUDIO"}
    assert {p["filename"] for p in fake.calls("storeMediaFile")} == {"otome_7_tr03_3000.mp3", "otome_cover_7.jpg"}
    # already-mined cards are left out of the search
    assert "-tag:OtomeAudioWeb" in fake.calls("findNotes")[0]["query"]


def test_auto_finds_nothing_quietly_but_the_button_explains(monkeypatch):
    monkeypatch.setattr(anki, "call", FakeAnki([note(1, "全然違う")]))
    assert anki.mine({"id": 1, "title": "x"}, "x.mp3", "01.mp3", SEGS, auto=True) == {"matched": False}
    with pytest.raises(anki.AnkiError, match="Yomitan"):
        anki.mine({"id": 1, "title": "x"}, "x.mp3", "01.mp3", SEGS)


def test_settings_are_checked():
    s = anki.save_settings({"deck": "Mine::CDs", "pad_before": "9", "url": "127.0.0.1:8765", "bogus": 1})
    assert s["deck"] == "Mine::CDs" and s["pad_before"] == 3.0 and s["url"] == "http://127.0.0.1:8765"
    assert "bogus" not in anki.get_settings()
    with pytest.raises(ValueError):
        anki.save_settings({"model": " "})


def test_something_else_on_the_port_is_reported():
    """This app used to sit on AnkiConnect's port: its {"error": "Not found"} must not look like Anki."""
    import http.server
    import threading

    class H(http.server.BaseHTTPRequestHandler):
        def do_POST(self):
            self.rfile.read(int(self.headers.get("Content-Length") or 0))    # unread, Windows may drop the connection
            body = b'{"error": "Not found"}'
            self.send_response(404)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):
            pass

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        with pytest.raises(anki.AnkiError, match="Something other than AnkiConnect"):
            anki.call("version", {"url": f"http://127.0.0.1:{srv.server_port}"})
    finally:
        srv.shutdown()
    with pytest.raises(anki.AnkiError, match="isn't answering"):
        anki.call("version", {"url": "http://127.0.0.1:9"})


@pytest.mark.skipif(not tools.find("ffmpeg"), reason="FFmpeg isn't installed")
def test_clip_cuts_the_line_with_padding():
    d = tempfile.mkdtemp()
    src = os.path.join(d, "tone.mp3")
    subprocess.run([tools.find("ffmpeg"), "-v", "error", "-f", "lavfi", "-i", "sine=frequency=440:duration=10",
                    "-c:a", "libmp3lame", src], check=True)
    data = anki.clip(src, 3.0, 4.0, {"pad_before": 0.25, "pad_after": 0.4})
    out = os.path.join(d, "clip.mp3")
    with open(out, "wb") as f:
        f.write(data)
    from audio import transcribe
    assert 1.4 < transcribe.track_length(out) < 1.9


LAPIS_FIELDS = ["Expression", "ExpressionFurigana", "ExpressionReading", "ExpressionAudio", "SelectionText",
                "MainDefinition", "Sentence", "SentenceFurigana", "SentenceAudio", "Picture", "Glossary", "Frequency",
                "FreqSort", "MiscInfo"]
LAPIS_FORMAT = {"name": "WORD", "deck": "MiningGroups::MINING", "model": "Lapis", "type": "term", "fields": {
    "Expression": {"value": "{expression}"}, "ExpressionAudio": {"value": "{audio}"},
    "MainDefinition": {"value": "{glossary-plain}"}, "Sentence": {"value": "{cloze-prefix}<b>{cloze-body}</b>{cloze-suffix}"},
    "SentenceFurigana": {"value": "{sentence-furigana}"}, "SentenceAudio": {"value": ""}, "Picture": {"value": ""},
    "MiscInfo": {"value": ""}, "SelectionText": {"value": "{popup-selection-text}"}}}


def fake_yomitan(asked):
    def y(path, body, settings=None):
        asked.append((path, body))
        if path == "ankiCardFormats":
            return [{"name": "GRAMMAR", "type": "term", "fields": {}}, LAPIS_FORMAT]
        assert path == "ankiFields"
        return {"fields": [{"expression": "押し通る", "glossary-plain": "to force through", "cloze-body": "押し通らせて",
                            "audio": "[sound:yomitan_audio_1.mp3]", "sentence-furigana": "junk", "popup-selection-text": ""}],
                "audioMedia": [{"ankiFilename": "yomitan_audio_1.mp3", "content": "QUJD"}]}
    return y


def fake_call(log, dup=False):
    def call(action, settings=None, **p):
        log.append((action, p))
        if action == "modelFieldNames":
            return LAPIS_FIELDS
        if action == "addNote":
            if dup:
                raise anki.AnkiError("AnkiConnect: cannot create note because it is a duplicate")
            return 99
        if action == "findNotes":
            return [42]
        if action == "findCards":
            return [420]
        return None
    return call


def picked(monkeypatch, engine, dup=False):
    log, asked = [], []
    monkeypatch.setattr(anki, "call", fake_call(log, dup))
    monkeypatch.setattr(anki, "yomitan", fake_yomitan(asked))
    monkeypatch.setattr(anki, "clip", lambda *a: b"mp3")
    monkeypatch.setattr(anki, "cover_bytes", lambda cd: b"jpg")
    # picked 押し通ら in line 1 ("だけど、押し通らせてもらうわ！ 覚悟して。"): characters 4-8
    r = anki.mine_pick({"id": 7, "title": "Test CD"}, "x.mp3", "03 Track.mp3", SEGS, 1, 4, 8, EN, 3, engine=engine)
    return r, log, asked


def test_picked_word_through_yomitan_makes_the_whole_card(monkeypatch):
    r, log, asked = picked(monkeypatch, "yomitan")
    assert r["note_id"] == 99 and r["expression"] == "押し通る" and not r["updated"]
    ask = asked[-1][1]
    assert ask["text"] == "押し通ら" and "cloze-body" in ask["markers"] and ask["includeMedia"]
    note = next(p for a, p in log if a == "addNote")["note"]
    f = note["fields"]
    assert note["deckName"] == "MiningGroups::OTOME-AUDIO" and note["modelName"] == "Lapis"
    assert f["Sentence"] == "だけど、<b>押し通らせて</b>もらうわ！ 覚悟して。"      # Yomitan matched past the pick
    assert f["MainDefinition"] == "to force through" and f["ExpressionAudio"] == "[sound:yomitan_audio_1.mp3]"
    assert f["SentenceFurigana"] == "" and f["SentenceAudio"] == "[sound:otome_7_tr03_3000.mp3]"
    assert f["Picture"] == '<img src="otome_cover_7.jpg">' and "EN: But I" in f["MiscInfo"]
    assert note["tags"] == ["CD::Test_CD", "Track03", "OtomeAudioWeb"]
    assert "yomitan_audio_1.mp3" in {p["filename"] for a, p in log if a == "storeMediaFile"}


def test_picked_word_from_the_built_in_dictionary(monkeypatch):
    from audio import dictionary
    entry = {"expr": "押し通る", "reading": "おしとおる", "deftags": "", "dict": "Jitendex.org [test]",
             "glossary": ["to force one's way through"]}
    monkeypatch.setattr(dictionary, "installed", lambda pack: True)
    monkeypatch.setattr(dictionary, "entry_for", lambda line, a, b: {"start": 4, "end": 10, "entry": entry, "freq": 42150})
    r, log, asked = picked(monkeypatch, "builtin")
    assert not asked and r["expression"] == "押し通る"
    f = next(p for a, p in log if a == "addNote")["note"]["fields"]
    assert f["Sentence"] == "だけど、<b>押し通らせて</b>もらうわ！ 覚悟して。"       # the endings go in the bold part
    assert f["ExpressionFurigana"] == "押[お]し 通[とお]る" and f["ExpressionReading"] == "おしとおる"
    assert "force one&#x27;s way through" in f["MainDefinition"] and 'data-dictionary="Jitendex.org [test]"' in f["Glossary"]
    assert f["Frequency"] == f["FreqSort"] == "42150" and "ExpressionAudio" not in f


def test_auto_falls_back_to_built_in_when_yomitan_is_off(monkeypatch):
    from audio import dictionary
    monkeypatch.setattr(dictionary, "installed", lambda pack: False)

    def off(*a, **k):
        raise anki.AnkiError("Yomitan isn't answering")
    r = None
    with pytest.raises(anki.AnkiError, match="Install the dictionaries first"):
        log = []
        monkeypatch.setattr(anki, "call", fake_call(log))
        monkeypatch.setattr(anki, "yomitan", off)
        anki.mine_pick({"id": 7, "title": "T"}, "x.mp3", "01.mp3", SEGS, 1, 4, 8, engine="auto")
    assert r is None


def test_a_word_already_in_anki_gets_this_line(monkeypatch):
    r, log, asked = picked(monkeypatch, "yomitan", dup=True)
    assert r["updated"] and r["note_id"] == 42
    upd = next(p for a, p in log if a == "updateNoteFields")["note"]
    assert set(upd["fields"]) == {"Sentence", "SentenceAudio", "Picture", "MiscInfo"}
    assert next(p for a, p in log if a == "changeDeck") == {"cards": [420], "deck": "MiningGroups::OTOME-AUDIO"}


def test_yomitan_api_off_says_how_to_turn_it_on(monkeypatch):
    monkeypatch.setattr(anki, "get_settings", lambda: {**anki.DEFAULTS, "yomitan_url": "http://127.0.0.1:9"})
    with pytest.raises(anki.AnkiError, match="Enable Yomitan API"):
        anki.mine_pick({"id": 7, "title": "T"}, "x.mp3", "01.mp3", SEGS, 1, 4, 8, engine="yomitan")


@pytest.mark.parametrize("answer", [{"parseVersion": "1"}, ["text"], "text"])
def test_something_else_on_yomitans_port_is_reported_in_words(monkeypatch, answer):
    monkeypatch.setattr(anki, "yomitan", lambda path, body, s=None: answer)
    with pytest.raises(anki.AnkiError, match="Yomitan"):
        anki.card_format(anki.get_settings())


def test_no_dictionary_or_ffmpeg_is_said_before_any_card(monkeypatch):
    from audio import dictionary
    monkeypatch.setattr(anki.tools, "find", lambda name: None)
    with pytest.raises(anki.AnkiError, match="FFmpeg"):
        anki.can_make_or_raise()
    monkeypatch.setattr(anki.tools, "find", lambda name: name)
    monkeypatch.setattr(dictionary, "installed", lambda pack: False)

    def closed(path, body, s=None):
        raise anki.AnkiError("Yomitan isn't answering.")
    monkeypatch.setattr(anki, "yomitan", closed)
    with pytest.raises(anki.AnkiError, match="needs a dictionary"):
        anki.can_make_or_raise()
    monkeypatch.setattr(dictionary, "installed", lambda pack: True)
    anki.can_make_or_raise()


# ---------------------------------------------------------------- words mined before the Diary kept a log

def test_past_mining_goes_into_the_diary_once(monkeypatch):
    from core import db, diary
    diary._con()
    cds = {}
    for title, jp in (("Old Promise", "古い約束"), ("Two of a kind", None), ("Two of a kind", None)):
        cds[title] = db.insert_cd({"title": title, "title_jp": jp, "source": "manual"})
    cd = cds["Old Promise"]
    diary.log_learning("mined", cd, None, "知ってる", {}, device="phone")            # mined on the phone: no card number here

    def card(nid, word, *tags):
        return {**note(nid, "だけど", Expression=word), "tags": ["yomitan", *tags]}

    day = 1_700_000_000_000                                                         # 14 November 2023
    fake = FakeAnki([card(day, "<b>囁く</b>", "CD::Old_Promise", "Track03", "OtomeAudioWeb"),
                     card(day + 1, "吐息", "CD::古い約束", "OtomeAudioApp"),         # made while the CD had its Japanese title
                     card(day + 2, "知ってる", "CD::Old_Promise", "OtomeAudioApp"),
                     card(day + 3, "予習", "CD::Old_Promise", "OtomeAudioWeb", "OtomeCD::PRESTUDY::Old_Promise"),
                     card(day + 4, "迷子", "CD::Sold_Long_Ago", "OtomeAudioWeb"),
                     card(day + 5, "双子", "CD::Two_of_a_kind", "OtomeAudioWeb"),
                     card(day + 6, "札なし", "OtomeAudioWeb")])
    monkeypatch.setattr(anki, "call", fake)
    words = lambda: {r[0]: diary.local_day(r[1]) for r in db.db().execute(
        "SELECT word, at FROM learning_log WHERE cd_id = ? AND ext_id IS NOT NULL", (cd,))}
    found = {"words": 2, "cds": 1, "known": 1, "unknown": 3}
    assert anki.past_mining(dry_run=True) == found and words() == {}                # only counting
    assert anki.past_mining() == found and set(words()) == {"囁く", "吐息"}
    assert set(words().values()) <= {"2023-11-14", "2023-11-15"}                    # the card's own day (this PC's time zone)
    assert anki.past_mining() == {"words": 0, "cds": 0, "known": 3, "unknown": 3}
    assert diary.summary("month", 2023, 11)["words"] == 2 and "2023-11" in diary.months()
    assert {a for a, _ in fake.log} == {"findNotes", "notesInfo"}                   # nothing is changed in Anki
