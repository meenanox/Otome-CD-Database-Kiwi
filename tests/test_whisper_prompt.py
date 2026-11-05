"""Drafting the Whisper prompt from a CD's metadata."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from audio import whisper_prompt as wp


def names(cd, cast=None):
    return [n for n, _ in wp.gather(cd, cast)]


def test_name_in_title():
    assert wp.title_names("UNDER:DOLL 02.シオン") == [("title", "シオン")]
    d = wp.draft({"title": "UNDER:DOLL 02.シオン"})
    assert d["prompt"].startswith("ドラマCD『UNDER:DOLL』。登場人物：シオン。")
    got = names({"title": "Corpse†Heart 1st Night リジィ CV.木村良平"})
    assert got[:2] == ["リジィ", "木村良平"]
    assert names({"title": "Corpse†Heart 4th Night キルミ CV.下野 紘"})[:2] == ["キルミ", "下野紘"]   # actors aren't split


def test_profiles_synopsis_and_listener():
    cd = {"title": "Kyuuketsu Darling case.2", "series_jp": "吸血ダーリン",
          "characters": "ウィリアム・エドワーズ（William Edwards）\n\n担当編集（あなた）\n不良（ワル）として名を馳せ",
          "synopsis": "お嬢様（あなた）の専属の執事。ウィリアムくんは優しい。"}
    got = names(cd)
    assert got[:3] == ["ウィリアム・エドワーズ", "ウィリアム", "エドワーズ"]
    assert not {"嬢様", "嬢", "担当編集", "不良"} & set(got)
    d = wp.draft(cd)
    assert "お嬢様" in d["pronouns"] and "俺" in d["pronouns"]
    assert d["prompt"].startswith("ドラマCD『吸血ダーリン』。登場人物：ウィリアム・エドワーズ、")


def test_cast_glossary_vndb_and_no_names():
    cd = {"title": "x", "voice_actors": [{"character": "片桐 龍司", "name_jp": "小野友樹"}],
          "glossary": "流斗=Ryuto\nhello=world"}
    assert names(cd, ["佐久間 海斗"]) == ["片桐龍司", "片桐", "龍司", "流斗", "佐久間海斗", "佐久間", "海斗", "小野友樹"]
    d = wp.draft({"title": "Some CD"})
    assert d["thin"] and d["prompt"] == "ドラマCD『Some CD』。呼び方：俺、僕、お前、君、あなた。"


def test_prompt_fits():
    many = [f"名前{i:02d}号" for i in range(40)]
    out = wp.compose("作品", many, ["俺"], ["テルミナ"])
    assert len(out) <= wp.MAX_CHARS and out.endswith("呼び方：俺。") and "名前00号" in out


def test_prompt_for_order(monkeypatch):
    from audio import transcribe
    cd = {"id": 1, "title": "UNDER:DOLL 02.シオン", "whisper_prompt": "保存済み。"}
    assert transcribe.prompt_for(cd, "今回だけ。") == "今回だけ。"
    assert transcribe.prompt_for(cd) == "保存済み。"
    assert "シオン" in transcribe.prompt_for({**cd, "whisper_prompt": ""})

    class Tok:
        def encode(self, s):
            return type("E", (), {"ids": list(s)})()
    m = type("M", (), {"hf_tokenizer": Tok()})()
    cut = transcribe.fit_prompt(m, "登場人物：" + "、".join(["ああああ"] * 40) + "。", limit=40)
    assert len(" " + cut) <= 40 and cut.endswith("あ。")
