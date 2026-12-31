"""DLsite がるまに voice actor directory: credit splitting, alias claims and confidence (no network)."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))
from tools import dlsite_va_scrape as s

# ---- kana -> romaji
assert s.kana_romaji("くまがい けんたろう") == "Kumagai Kentarou"
assert s.kana_romaji("いわなか\xa0むつき") == "Iwanaka Mutsuki"
assert s.kana_romaji("じゅんいちろう") == "Jun'ichirou" and s.kana_romaji("はっとり") == "Hattori"
assert s.kana_romaji("ちゃすけ") == "Chasuke" and s.kana_romaji("熊") is None

# ---- credits
works = {
    "BJ1": {"date": "2026-10-30", "bl": False, "tl": True,
            "cast": [{"id": "26442", "name": "冬ノ熊肉"}, {"id": "1", "name": "猿飛総司 / 謎 太郎"}]},
    "BJ2": {"date": "2024-01-02", "bl": True, "tl": False, "cast": [{"id": "26442", "name": "冬ノ熊肉"}]},
    "BJ3": {"date": "2025-05-05", "cast": [{"id": "9", "name": "恋津田蓮也"}]},
}
names = s.credits(works)
assert set(names) == {"冬ノ熊肉", "猿飛総司", "謎太郎", "恋津田蓮也"}, names
e = names["冬ノ熊肉"]
assert e["works"] == ["BJ1", "BJ2"] and e["first"] == "2024-01-02" and e["last"] == "2026-10-30" and e["bl"] == 1

vndb = {
    "冬ノ熊肉": {"id": "s10610", "gender": "m", "aliases": [
        {"name": "熊谷 健太郎", "latin": "Kumagai Kentarou", "ismain": True},
        {"name": "冬ノ 熊肉", "latin": "Fuyuno Kumaniku", "ismain": False}]},
    "恋津田蓮也": {"id": "s22650", "gender": "m", "aliases": [
        {"name": "恋津田 蓮也", "latin": "Koitsuda Renya", "ismain": True}]},
    "猿飛総司": None,
    "謎太郎": {"ambiguous": ["s1", "s2"]},
}
rukoji = {"猿飛総司": ({"name_jp": "小松昌平", "romaji": "Komatsu Shouhei"}, "Sarutobi Souji")}
um = {"冬ノ熊肉": {"alias_jp": "冬ノ熊肉", "alias_reading": "ふゆのくまにく", "mainstream_jp": "熊谷健太郎",
                 "mainstream_romaji": "Kumagai Kentarou", "url": "u1"},
      "恋津田蓮也": {"alias_jp": "恋津田蓮也", "alias_reading": "こいつだれんや", "mainstream_jp": "岩中睦樹",
                  "mainstream_romaji": "Iwanaka Mutsuki", "url": "u2", "page_inconsistent": ["村上聡"]},
      "猿飛総司": {"alias_jp": "猿飛総司", "mainstream_jp": "別人", "mainstream_romaji": "Betsu Jin", "url": "u3"}}

# database + fan site agree -> confirmed
r = s.resolve_one("冬ノ熊肉", names["冬ノ熊肉"], vndb, {}, {}, {}, um)
assert r["romaji"] == "Fuyuno Kumaniku" and r["is_alias"] is True and r["confidence"] == "confirmed", r
assert r["mainstream_jp"] == "熊谷健太郎" and r["mainstream_romaji"] == "Kumagai Kentarou" and r["gender"] == "male"
assert r["work_count"] == 2 and r["dlsite_creator_ids"] == ["26442"]

# only the fan site links it; VNDB lists it as its own person -> fan guess, noted, copy slip carried
r = s.resolve_one("恋津田蓮也", names["恋津田蓮也"], vndb, {}, {}, {}, um)
assert r["romaji"] == "Koitsuda Renya" and r["confidence"] == "fan guess" and r["mainstream_jp"] == "岩中睦樹", r
assert "vndb" in r["note"] and "村上聡" in r["claims"][0]["note"]

# rukoji and the fan site disagree -> conflict, the stated source wins
r = s.resolve_one("猿飛総司", names["猿飛総司"], vndb, rukoji, {}, {}, um)
assert r["confidence"] == "conflict" and r["mainstream_jp"] == "小松昌平" and r["romaji"] == "Sarutobi Souji", r
assert {c["source"] for c in r["claims"]} == {"rukoji", "urameigi"}

# a hand-checked override settles the conflict
over = {"猿飛総司": {"mainstream_jp": "小松 昌平", "mainstream_romaji": "Komatsu Shouhei", "source_url": "x"}}
r = s.resolve_one("猿飛総司", names["猿飛総司"], vndb, rukoji, {}, over, um)
assert r["confidence"] == "checked (sources disagreed)" and r["mainstream_jp"] == "小松昌平", r

# nothing but the library -> romaji only, no link
r = s.resolve_one("謎太郎", names["謎太郎"], vndb, {}, {"謎太郎": "Nazo Tarou"}, {}, um)
assert r["romaji"] == "Nazo Tarou" and r["sources"] == ["library"] and r["vndb_ambiguous"] == ["s1", "s2"], r
assert r["is_alias"] is None and r["confidence"] is None

# web finds: a plain statement counts as stated
over = {"謎太郎": {"romaji": "Nazo Tarō", "web": [{"mainstream_jp": "本名", "url": "w", "guess": False}]}}
r = s.resolve_one("謎太郎", names["謎太郎"], vndb, {}, {}, over, um)
assert r["romaji"] == "Nazo Tarō" and r["confidence"] == "single source" and r["mainstream_jp"] == "本名", r

# two names for one person are not a conflict once each claim names their main name
names["佐和真中"] = {"name_jp": "佐和真中", "dlsite_ids": set(), "works": ["BJ9"], "bl": 0, "tl": 0, "first": None, "last": None}
v2 = {"佐和真中": {"id": "s1", "gender": "m", "aliases": [{"name": "中澤 匡智", "latin": "Nakazawa Masatomo", "ismain": True},
                                                       {"name": "佐和 真中", "latin": "Sawa Manaka"}]}}
ru2 = {"佐和真中": ({"name_jp": "中澤まさとも", "romaji": "Nakazawa Masatomo"}, "Sawa Manaka")}
canon = {"中澤まさとも": "中澤匡智", "中澤匡智": "中澤匡智", "佐和真中": "中澤匡智"}
r = s.resolve_one("佐和真中", names["佐和真中"], v2, ru2, {}, {}, {}, canon=canon)
assert r["confidence"] == "confirmed" and r["mainstream_jp"] == "中澤匡智", r
assert r["mainstream_romaji"] == "Nakazawa Masatomo"
assert next(c for c in r["claims"] if c["source"] == "rukoji")["as_named"] == "中澤まさとも"

# Wikipedia: a reading gives romaji and gender; an article mentioning the pen name backs a fan guess
wiki = {"恋津田蓮也": None,
        "上田堪大": {"title": "上田堪大", "reading": "うえだ かんだい", "gender": "male", "person": True, "redirected": False}}
names["上田堪大"] = dict(names["佐和真中"], name_jp="上田堪大")
r = s.resolve_one("上田堪大", names["上田堪大"], {}, {}, {}, {}, {}, wiki=wiki)
assert r["romaji"] == "Ueda Kandai" and r["gender"] == "male" and r["is_alias"] is False, r
r = s.resolve_one("恋津田蓮也", names["恋津田蓮也"], vndb, {}, {}, {}, um, wiki=wiki,
                  mentions={("恋津田蓮也", "岩中睦樹"): True}, romaji_of={"岩中睦樹": "Iwanaka Mutsuki"})
assert r["confidence"] == "confirmed" and {c["source"] for c in r["claims"]} == {"urameigi", "wikipedia"}, r
assert r["mainstream_romaji"] == "Iwanaka Mutsuki"

print("ok")
