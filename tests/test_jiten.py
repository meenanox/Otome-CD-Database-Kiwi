"""Jiten (audio/jiten.py): ratings from parsed lines and known states, the cache, pre-study picks, settings.
Jiten itself is faked: nothing here reaches the internet."""
import json
import math
import os
import struct
import sys
import wave

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))
from core import db  # noqa: E402
from audio import jiten  # noqa: E402

# word ids in the fake Jiten: 1 known, 2 unknown and common, 3 unknown and rare, 4 a name, 5 blacklisted,
# 6 an unknown interjection, 7 unknown and common (the second word of a line)
WORDS = {
    1: {"spelling": "今日", "reading": "今日[きょう]", "freq": 95, "pos": ["noun"], "state": [2]},
    2: {"spelling": "牙", "reading": "牙[きば]", "freq": 8090, "pos": ["noun"], "state": [0]},
    3: {"spelling": "怨霊", "reading": "怨[おん]霊[りょう]", "freq": 40000, "pos": ["noun"], "state": [0]},
    4: {"spelling": "アズサ", "reading": "アズサ", "freq": 9000, "pos": ["given name or forename"], "state": [0]},
    5: {"spelling": "ね", "reading": "ね", "freq": 3, "pos": ["particle"], "state": [3]},
    6: {"spelling": "ねぇ", "reading": "ねぇ", "freq": 435, "pos": ["interjection"], "state": [0]},
    7: {"spelling": "血", "reading": "血[ち]", "freq": 699, "pos": ["noun"], "state": [0]},
}
# each line's words, by the text they're found in
LINES = {"今日は牙だね": [1, 2, 5], "今日": [1], "アズサ、今日": [4, 1], "ねぇ、怨霊の牙と血": [6, 3, 2, 7], "♪": []}


class FakeJiten:
    def __init__(self):
        self.parsed, self.lookups = [], []

    def __call__(self, path, body=None, key=None, method=None, timeout=60):
        if path == "/api/reader/parse":
            self.parsed.append(list(body["text"]))
            tokens, vocab = [], {}
            for text in body["text"]:
                line, at = [], 0
                for wid in LINES.get(text, []):
                    w = WORDS[wid]
                    start = text.find(w["spelling"], at)
                    line.append({"wordId": wid, "readingIndex": 0, "start": start, "end": start + len(w["spelling"])})
                    at = start + len(w["spelling"])
                    vocab[wid] = {"wordId": wid, "readingIndex": 0, "spelling": w["spelling"], "reading": w["reading"],
                                  "frequencyRank": w["freq"], "partsOfSpeech": w["pos"],
                                  "meaningsChunks": [["meaning of " + w["spelling"]]], "knownState": w["state"]}
                tokens.append(line)
            return {"tokens": tokens, "vocabulary": list(vocab.values())}
        if path == "/api/reader/lookup-vocabulary":
            self.lookups.append(body["words"])
            return {"result": [WORDS[w]["state"] for w, _ in body["words"]]}
        if path == "/api/reader/version":
            return {"parseVersion": "2.0"}
        raise AssertionError(path)


@pytest.fixture(autouse=True)
def fake(tmp_path, monkeypatch):
    monkeypatch.setattr(jiten, "SETTINGS_PATH", str(tmp_path / "jiten.json"))
    jiten.save_settings({"api_key": "ak_testtesttest"})
    f = FakeJiten()
    monkeypatch.setattr(jiten, "call", f)
    for w in WORDS.values():
        w["state"] = {1: [2], 5: [3]}.get(next(k for k, v in WORDS.items() if v is w), [0])
    return f


def tone(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(8000)
        w.writeframes(b"".join(struct.pack("<h", int(3000 * math.sin(n / 9))) for n in range(8000)))


def srt(path, lines):
    path.write_text("\n".join(f"{i + 1}\n00:00:0{i},000 --> 00:00:0{i},900\n{t}\n" for i, t in enumerate(lines)),
                    encoding="utf-8")


def add_cd(folder, tracks):
    """tracks: {file name: [lines]}"""
    for name, lines in tracks.items():
        tone(folder / name)
        srt(folder / (os.path.splitext(name)[0] + ".srt"), lines)
    con = db.db()
    cur = con.execute("INSERT INTO cds(title, audio_dir, added_at) VALUES (?,?,?)",
                      (f"CD {folder.name}", str(folder), db.now()))
    con.commit()
    return db.get_cd(cur.lastrowid)


def test_labels_follow_the_settings():
    s = jiten.get_settings()
    assert [jiten.label(n, s) for n in (100, 80, 79, 60, 59, 40, 39, None)] == \
        ["easy", "easy", "comfortable", "comfortable", "stretch", "stretch", "hard", None]


def test_settings_check_and_hide_the_key():
    pub = jiten.public()
    assert pub["has_key"] and pub["key_hint"] == "…test" and "api_key" not in pub
    with pytest.raises(ValueError):
        jiten.save_settings({"easy": 50, "comfortable": 70})
    with pytest.raises(ValueError):
        jiten.save_settings({"api_key": "not a key!"})
    jiten.save_settings({"api_key": ""})
    assert not jiten.has_key()


def test_rating_counts_words_and_lines(tmp_path, fake):
    cd = add_cd(tmp_path, {"01 Track.wav": ["今日は牙だね", "今日", "アズサ、今日", "♪"],
                           "02 キャストトーク.wav": ["ねぇ、怨霊の牙と血"]})
    r = jiten.rate_cd(cd)
    t1 = r["tracks"]["01 Track.wav"]
    # 今日 ×3 known, 牙 unknown; the particle is blacklisted and the name doesn't count
    assert (t1["word_cov"], t1["line_comp"], t1["new"], t1["new_common"]) == (75, 67, 1, 1)
    assert t1["label"] == "comfortable" and t1["story"]
    # the cast talk is rated but left out of the CD's numbers
    assert r["tracks"]["02 キャストトーク.wav"]["story"] is False
    assert (r["word_cov"], r["line_comp"], r["new"], r["rated"], r["total"]) == (75, 67, 1, 2, 2)
    assert jiten.ratings()[cd["id"]]["label"] == "comfortable"


def test_transcripts_are_sent_once_and_states_refresh_by_id(tmp_path, fake):
    cd = add_cd(tmp_path, {"01 Track.wav": ["今日は牙だね", "今日"]})
    jiten.rate_cd(cd)
    jiten.rate_cd(cd)
    assert len(fake.parsed) == 1
    WORDS[2]["state"] = [1]             # 牙 is learned on Jiten
    jiten.refresh_states()
    assert fake.lookups and len(fake.parsed) == 1
    r = jiten.rate_cd(cd)
    assert (r["word_cov"], r["line_comp"], r["new"], r["label"]) == (100, 100, 0, "easy")


def test_preview_picks_common_words_on_short_clean_lines(tmp_path, fake, monkeypatch):
    cd = add_cd(tmp_path, {"01 Track.wav": ["今日は牙だね", "ねぇ、怨霊の牙と血"]})
    monkeypatch.setattr(jiten, "in_anki", lambda words: {"血"})
    p = jiten.preview(cd["id"])
    words = {w["spelling"]: w for w in p["words"]}
    # the interjection and the rare word are left out, 血 is already in Anki
    assert set(words) == {"牙"} and p["in_anki"] == ["血"]
    # 牙 is learned from the line where it's the only new word
    assert words["牙"]["use"]["text"] == "今日は牙だね" and words["牙"]["use"]["others"] == 0
    assert words["牙"]["count"] == 2 and words["牙"]["reading"] == "きば"
    assert p["tag"] == "OtomeCD::PRESTUDY::CD_" + tmp_path.name
    rare = jiten.preview(cd["id"], common_only=False)
    assert {w["spelling"] for w in rare["words"]} == {"牙", "怨霊"}


def test_ruby_reading():
    assert jiten._ruby_reading("随[ずい]分[ぶん]") == "ずいぶん"
    assert jiten._ruby_reading("ねぇ") == "ねぇ"
    assert jiten._ruby_reading("お前[まえ]") == "おまえ"


def test_make_deck_adds_new_notes_only_and_never_touches_existing_ones(tmp_path, fake, monkeypatch):
    from audio import anki
    cd = add_cd(tmp_path, {"01 Track.wav": ["今日は牙だね", "ねぇ、怨霊の牙と血"]})
    monkeypatch.setattr(anki, "SETTINGS_PATH", str(tmp_path / "anki.json"))
    calls = []

    def fake_anki(action, settings=None, **params):
        calls.append((action, params))
        if action == "addNote":
            if params["note"]["fields"]["Expression"] == "血":
                raise anki.AnkiError("AnkiConnect: cannot create note because it is a duplicate")
            return 1
        return {"modelFieldNames": ["Expression", "Sentence"], "findNotes": []}.get(action)
    monkeypatch.setattr(anki, "call", fake_anki)
    monkeypatch.setattr(anki, "build_pick", lambda *a, **k: {
        "fields": {"Expression": k["headword"][0], "Sentence": a[3][a[4]]["text"]}, "model": "Lapis",
        "expression": k["headword"][0], "tags": ["CD::x", "Track01"], "deck": "", "info": {}})
    words = jiten.preview(cd["id"], common_only=False)["words"]
    assert sorted(w["spelling"] for w in words) == ["怨霊", "牙", "血"]     # 血 turns out to be a duplicate in Anki
    monkeypatch.setattr(anki, "can_make_or_raise", lambda: None)
    jiten.make_deck(cd["id"], words)
    for _ in range(100):
        if jiten.deck_job()["state"] != "running":
            break
        import time; time.sleep(0.05)
    j = jiten.deck_job()
    assert j["state"] == "done" and sorted(j["made"]) == ["怨霊", "牙"]
    assert j["skipped"] == [{"word": "血", "why": "already in Anki"}]
    adds = [p["note"] for a, p in calls if a == "addNote"]
    assert all(n["deckName"] == "MiningGroups::OTOME-PRESTUDY" and n["options"]["allowDuplicate"] is False for n in adds)
    assert all("OtomeCD::PRESTUDY::CD_" + tmp_path.name in n["tags"] for n in adds)
    # nothing that changes or moves an existing note is ever called
    assert not {a for a, _ in calls} & {"updateNoteFields", "addTags", "changeDeck"}
