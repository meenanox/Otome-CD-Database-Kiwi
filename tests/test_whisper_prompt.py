"""Drafting the Whisper prompt from a CD's metadata."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))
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
          "glossary": "流斗=Ryuto\nヒフミ=Hifumi\nhello=world"}
    # 流斗 is kanji the catalogue never spells itself, so it is left out (it may be a mishearing);
    # a kana-only glossary term can't be that kind of trap and is kept (see test_vocab's 急行車 case).
    assert names(cd, ["佐久間 海斗"]) == ["片桐龍司", "片桐", "龍司", "ヒフミ", "佐久間海斗", "佐久間", "海斗", "小野友樹"]
    assert "流斗" not in names(cd)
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


def test_split_long_lines():
    from audio import transcribe
    short = {"start": 0.0, "end": 1.0, "text": "見てろ。"}
    assert transcribe.split_long([short]) == [short]
    text = "俺はリジィ。この学校で俺を知らない奴はいねえ。あんたも覚えておいたほうがいいぜ。"
    out = transcribe.split_long([{"start": 10.0, "end": 16.0, "text": text}])
    assert [s["text"] for s in out] == ["俺はリジィ。この学校で俺を知らない奴はいねえ。", "あんたも覚えておいたほうがいいぜ。"]
    assert out[0]["start"] == 10.0 and out[-1]["end"] == 16.0 and out[0]["end"] == out[1]["start"]
    # no punctuation, only the space Whisper leaves between sentences; then a comma-only sentence
    out = transcribe.split_long([{"start": 0.0, "end": 9.0, "text": "ここは俺の部屋みたいなもんだ 授業だけ受けてんのもつまんねーから 学校の最上階を借りてんだよ"}])
    assert [s["text"] for s in out] == ["ここは俺の部屋みたいなもんだ 授業だけ受けてんのもつまんねーから", "学校の最上階を借りてんだよ"]
    long = "最初もなんかこう、尊大でね、ちょっと王子様というかリーダーっぽくもあるんだけど、若干のヤンキー臭もするという"
    out = transcribe.split_long([{"start": 0.0, "end": 8.0, "text": long}])
    assert "".join(s["text"] for s in out) == long and all(len(s["text"]) <= transcribe.LINE_CHARS for s in out)
    # word timestamps: the cut lands on the end of the last word of the first line
    words = [{"w": "俺は", "s": 0.0, "e": 0.5}, {"w": "リジィ。", "s": 0.5, "e": 1.2}, {"w": "この学校で俺を知らない奴はいねえ。", "s": 2.0, "e": 4.0},
             {"w": "あんたも覚えておいたほうがいいぜ。", "s": 5.0, "e": 7.0}]
    out = transcribe.split_long([{"start": 0.0, "end": 7.0, "text": text, "words": words}])
    assert out[0]["end"] == 4.0 and out[1]["start"] == 4.0 and out[1]["words"] == words[3:]
