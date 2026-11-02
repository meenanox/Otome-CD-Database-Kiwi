"""Series for CDs whose source gives none: same CD on another site, HIBIKIFORUM titles, the CD's folder."""
import os, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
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
