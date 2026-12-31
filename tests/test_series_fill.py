"""Series for CDs whose source gives none: same CD on another site, HIBIKIFORUM titles, the CD's folder."""
import os, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))
from core import db
db.DATA_DIR = tempfile.mkdtemp()
from importers import hibiki
from meta import series_fill


def test_work_key_ignores_shop_additions():
    k = series_fill.work_key
    assert k("花の嫁入り －甘酒奇譚 白蛇録－／河村眞人【ステラワース限定版】") == k("花の嫁入り -甘酒奇譚 白蛇録-") == k("花の嫁入り ―甘酒奇譚 白蛇録―")
    assert k("パンデモニウム Volume1 悪魔に魅入られた青年 黒江聖(CV：河村眞人)") == k("パンデモニウム volume 1 悪魔に魅入られた青年 黒江聖")
    assert k("花の嫁入り -甘酒奇譚 白蛇録-") != k("花の嫁入り -麦酒奇譚 閻魔録-")
    assert k("MAKARE 97% / ~Ma wa Kitarite~") == "makare97mawakitarite"      # a spaced "/" is part of the title


def test_hibiki_title_series():
    recs = {
        "p1": {"title": "Pandemonium volume 1 Akuma ni Miirareta Seinen", "title_jp": "パンデモニウム volume 1 悪魔", "label": "GOLD", "series_order": 1},
        "p2": {"title": "Pandemonium volume 2 Shisai Rafael Grunge", "title_jp": "パンデモニウム volume 2 司祭", "label": "GOLD", "series_order": 2},
        "h1": {"title": "Hana no Yomeiri ―Seishu Kitan Youko Roku―", "label": "iris quartz"},
        "h2": {"title": "Hana no Yomeiri ―Amazake Kitan Shirohebi Roku―", "label": "iris quartz"},
        "x1": {"title": "Hana no Yomeiri ―Other―", "label": "another label"},      # same name, other label: alone
        "d1": {"title": "Drama CD ―A―", "label": "L"}, "d2": {"title": "Drama CD ―B―", "label": "L"},
        "s1": {"title": "Solo Title", "label": "L"}, "s2": {"title": "Solo Title", "label": "L"},       # editions, not volumes
        "c1": {"title": "Chain Vol.1", "series": "Chain", "series_id": "chain"},
    }
    series = {"chain": {"id": "chain", "name": "Chain"}}
    assert hibiki.title_series(recs, series) == 4
    assert recs["p1"]["series"] == recs["p2"]["series"] == "Pandemonium" and recs["p1"]["series_jp"] == "パンデモニウム"
    assert recs["h1"]["series"] == "Hana no Yomeiri" and recs["h1"]["series_id"] == recs["h2"]["series_id"]
    assert not any(recs[k].get("series") for k in ("x1", "d1", "d2", "s1", "s2"))
    assert recs["c1"]["series"] == "Chain" and series[recs["p1"]["series_id"]]["from"] == "titles"


def test_series_from_folder():
    root = tempfile.mkdtemp()
    disc = os.path.join(root, "MY PURCHASES", "パンデモニウム", "パンデモニウム volume1 悪魔", "パンデモニウム volume1 悪魔")
    os.makedirs(disc)
    cd = {"title": "パンデモニウム Volume1 悪魔に魅入られた青年", "audio_dir": disc}
    assert series_fill.from_folder(cd, roots=[root])["series"] == "パンデモニウム"     # not the volume's own folder
    other = os.path.join(root, "Audio Drama", "花の嫁入り -甘酒奇譚 白蛇録-")
    os.makedirs(other)
    assert series_fill.from_folder({"title": "花の嫁入り -甘酒奇譚 白蛇録-", "audio_dir": other}, roots=[root]) is None
    # never the Main Collection folder itself
    top = os.path.join(root, "Criminale!")
    vol = os.path.join(top, "Vol.1")
    os.makedirs(vol)
    assert series_fill.from_folder({"title": "Criminale! Vol.1", "audio_dir": vol}, roots=[top]) is None
    assert series_fill.from_folder({"title": "Criminale! Vol.1", "audio_dir": vol}, roots=[root])["series"] == "Criminale!"


def test_series_key_ignores_brackets_and_shop_suffix():
    k = series_fill.series_key
    assert k("『やさしい楽園』") == k("やさしい楽園")
    assert k("渇愛軍人 特典トラック付") == k("渇愛軍人") == k("渇愛軍人【限定版】")
    assert k("Sleepless Night Sheep~") == k("Sleepless Night Sheep")


def test_starts_with_series_needs_a_word_break():
    s = series_fill.starts_with_series
    assert s("Beat#Mix vol.1 浦紬 晃哉", "beatmix")
    assert s("イケメン相続01_春菜ヒカル", "イケメン相続")
    assert s("グリム街の王子様 Vol.1 レッドフッド", "グリム街の王子様")
    assert not s("禁忌のドキュメンタリー リュシオルの姫", "禁忌のドキュメンタ")      # cut mid-word
    assert not s("Beat#Mix", "beatmix")                                              # the title is the series


def test_from_prefix_prefers_library_and_bracketed_titles():
    lib = {series_fill.series_key("ラクリモサ-七つの罪-"): ("ラクリモサ-七つの罪-", None)}
    cat = {series_fill.series_key("カレと迎えるメリーバッド官能シチュエーションCD"): ("カレと迎えるメリーバッド官能シチュエーションCD", None)}
    cd = {"title": "カレと迎えるメリーバッド官能シチュエーションCD「ラクリモサ-七つの罪(あい)-」 Vol.6 暴食の章"}
    assert series_fill.from_prefix(cd, (lib, cat))["series"] == "ラクリモサ-七つの罪-"
    assert series_fill.from_prefix(cd, ({}, cat))["series"] == "カレと迎えるメリーバッド官能シチュエーションCD"


def test_title_stem_and_shared_stems():
    st = series_fill.title_stem
    assert st("Enemy Coupling Vol. 01") == st("Enemy Coupling vol. 03") == "Enemy Coupling"
    assert st("ぼくらのうさぎちゃん vol,2 泰寿") == "ぼくらのうさぎちゃん"
    assert st("あたし聖女様、今、娼館にいるの〜JBとの熱い夜編〜") == "あたし聖女様、今、娼館にいるの"
    cds = [{"id": 1, "title": "Enemy Coupling Vol. 01"}, {"id": 2, "title": "Enemy Coupling vol. 03"},
           {"id": 3, "title": "ボイスドラマ「A」"}, {"id": 4, "title": "ボイスドラマ「B」"},          # generic: not a series
           {"id": 5, "title": "Solo Work 【簡体中文版】"}, {"id": 6, "title": "Solo Work"}]           # one work twice
    out = series_fill.from_shared_stems(cds)
    assert set(out) == {1, 2} and out[1]["series"] == "Enemy Coupling"


def test_split_series_keeps_the_plain_spelling():
    groups = series_fill.split_series({("『やさしい楽園』", None): 3, ("やさしい楽園", None): 1,
                                       ("渇愛軍人 特典トラック付", None): 2, ("渇愛軍人", None): 2, ("Other", None): 4})
    assert {g["into"] for g in groups} == {"やさしい楽園", "渇愛軍人"}


def test_missing_order_reads_volumes_but_skips_franchises():
    cds = [{"id": 1, "title": "Corpse†Heart 2nd Night", "series": "Corpse†Heart"},
           {"id": 2, "title": "Corpse†Heart 3rd Night", "series": "Corpse†Heart", "series_order": 3},
           {"id": 3, "title": "リュシオルの姫 第5日目", "series": "リュシオルの姫"},
           {"id": 4, "title": "リュシオルの姫 第1日目", "series": "リュシオルの姫", "series_order": 1},
           {"id": 5, "title": "Solo Vol.2", "series": "Solo"}]                                       # a series of one
    cds += [{"id": 100 + i, "title": f"Big Vol.{i}", "series": "Big"} for i in range(series_fill.UMBRELLA)]
    assert {(i["id"], i["order"]) for i in series_fill.missing_order(cds)} == {(1, 2), (3, 5)}
