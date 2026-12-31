"""Checks on the Rejet scrape (tools/rejet_validate.py)."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))
from tools import rejet_validate as rv

RAW = [
    {"series": "LIP ON MY PRINCE", "status": "Owned — unshared", "category": "Drama CD series", "entries": [
        {"title": "Rejet Sound Collection 「Beautiful World」", "release": "2014年7月23日", "officialSeries": "サウンドコレクション"},
        {"title": "LIP ON MY PRINCE VOL.8 ツバキ CV.吉野裕行", "release": "2016年03月23日", "officialSeries": "LIP ON MY PRINCE"}]},
    {"series": "オズと秘密の愛", "status": "Need collection", "category": "Drama CD series", "entries": [
        {"title": "Rejet Sound Collection 「Beautiful World」", "release": "2014年7月23日", "officialSeries": "サウンドコレクション"}]},
    {"series": "サウンドコレクション", "status": "Owned — unshared", "category": "Drama CD series", "entries": [
        {"title": "Rejet Sound Collection vol.2 「LOVE GEYSER」", "release": "2015年9月30日", "officialSeries": "未分類"}]},
    {"series": "TOKYOヤマノテBOYS", "status": "Need collection", "category": "Tokutens only", "entries": [
        {"title": "TOKYOヤマノテBOYSドラマCD RED HOT ICECREAM", "release": "2011年8月26日", "officialSeries": "TOKYOヤマノテBOYS"}]},
]


def test_merge_listings():
    m = rv.merge_listings(RAW)
    assert len(m) == 4                                   # the cross-listed CD appears once
    bw, lip, lg, tk = m
    assert bw["series"] == "サウンドコレクション" and bw["status"] == "unclear"
    assert "cross_listed" in bw["flags"] and "status_conflict" in bw["flags"]
    assert lip["status"] == "owned" and lip["flags"] == []
    assert lg["series"] == "サウンドコレクション" and lg["status"] == "owned" and "uncategorised_on_site" in lg["flags"]
    assert tk["status"] == "wanted" and "from_tokuten_list" in tk["flags"]


def test_kinds_and_dates():
    assert rv.kind_of("TOKYOヤマノテBOYS オリジナル・サウンドトラック") == "music"
    assert rv.kind_of("FORBIDDEN★STAR SYRUP 1st(ヤシロver.)") == "music"
    assert rv.kind_of("「パラダイスo’ウィスパー」 Vol.1＆Vol.2 アニメイト連動購入特典ドラマCD") == "tokuten"
    assert rv.cd_type_of("TOKYOヤマノテBOYSドラマCD RED HOT ICECREAM", "cd") == "Drama CD"
    assert rv.cd_type_of("貴女の日常を終わらせるCD「-陰陽師幻夜録-」 Vol.6", "cd") == "Situation CD"
    assert rv.jp_date("発売日：2012年12月19日") == "2012-12-19" and rv.jp_date("2016年2月30日") is None
    assert rv.date_flags("1999-01-01") == ["date_out_of_range"] and rv.date_flags(None) == ["bad_date"]
    assert rv.date_flags("2016-02-24") == []


def test_parse_cv():
    assert rv.parse_cv("(非)日常系CD「オオカミ君ち。」VOL.6 ルキア CV.梶 裕貴") == ["梶裕貴"]
    assert rv.parse_cv("Vol.4 エル＆アール CV.KENN＆CV.鈴木裕斗") == ["KENN", "鈴木裕斗"]
    assert rv.parse_cv("オズと秘密の愛 最後の扉 cv.平川大輔 近藤 隆 下野 紘 高橋直純") == ["平川大輔", "近藤隆", "下野紘", "高橋直純"]
    assert rv.parse_cv("第六幕 朝霧 声：緑川 光") == ["緑川光"]
    assert rv.parse_cv("ダミーヘッド官能ロック Vol.1 イザヤ CV.羽多野 渉") == ["羽多野渉"]


def test_match_hibiki():
    hib = {"a": {"label": "Rejet", "release_date": "2016-11-13", "title_jp": "ダミーヘッド官能ロック 「THANATOS NiGHT」 Vol.1 イザヤ"},
           "b": {"label": "Rejet", "release_date": "2016-03-23", "title_jp": "LIP ON MY PRINCE VOL.8 ツバキ",
                 "voice_actors": [{"name": "Yoshino Hiroyuki", "name_jp": "吉野裕行"}]},
           "c": {"label": "Rejet", "release_date": "2016-03-23", "title_jp": "LIP ON MY PRINCE VOL.7 ハル",
                 "voice_actors": [{"name_jp": "鳥海浩輔"}]}}
    assert rv.match_hibiki("LIP ON MY PRINCE VOL.8 ツバキ CV.吉野裕行", "2016-03-23", "LIP ON MY PRINCE", hib) == ("b", [], None)
    k, flags, note = rv.match_hibiki("ダミーヘッド官能ロック 「THANATOS NiGHT」 Vol.1 イザヤ CV.羽多野 渉", "2016-11-23", "THANATOS NiGHT", hib)
    assert k is None and flags == ["date_conflict"] and "2016-11-13" in note       # official date kept, conflict reported
    k, flags, _ = rv.match_hibiki("LIP ON MY PRINCE VOL.8 ツバキ CV.別人", "2016-03-23", "LIP ON MY PRINCE", hib)
    assert k == "b" and flags == ["cast_mismatch"]


def test_gap_fill():
    hib = {"x": {"title_jp": "耳が溶けちゃう❤神の囁きCD 「パラダイスo’ウィスパー」 Vol.1 セツナ", "release_date": "2015-10-28"},
           "y": {"title_jp": "DIABOLIK LOVERS ドS吸血CD Vol.8", "release_date": "2013-11-27"}}
    assert [k for k, _ in rv.gap_fill("パラダイスo'ウィスパー", hib)] == ["x"]
    assert rv.gap_fill("-8-", hib) == []                 # too short to match safely


if __name__ == "__main__":
    for f in (test_merge_listings, test_kinds_and_dates, test_parse_cv, test_match_hibiki, test_gap_fill):
        f()
    print("OK")
