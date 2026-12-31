"""English names for the JP / EN switch: va_names.english over the DLsite directory, rukoji and VNDB (no network)."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))
from core import va_names


def test_english(monkeypatch):
    dl = {"冬ノ熊肉": {"name_jp": "冬ノ熊肉", "romaji": "Fuyuno Kumaniku", "is_alias": True, "mainstream_jp": "熊谷健太郎",
                      "mainstream_romaji": "Kumagai Kentarou", "confidence": "confirmed"},
          "六条銀": {"name_jp": "六条銀", "is_alias": True, "mainstream_jp": "野田てつろう", "confidence": "fan list"}}
    vndb = {"遊佐浩二": {"aliases": [{"name": "遊佐 浩二", "latin": "Yusa Kouji", "ismain": True}]},
            "刺草ネトル": {"aliases": [{"name": "北山 恭祐", "latin": "Kitayama Kyousuke", "ismain": True},
                                     {"name": "刺草 ネトル", "latin": "Irakusa Netoru"}]}}
    monkeypatch.setattr(va_names, "_dlsite", lambda: dl)
    monkeypatch.setattr(va_names, "_vndb", lambda: vndb)
    monkeypatch.setattr(va_names, "directory", lambda: None)

    assert va_names.english({"name": "Ono Yuuki", "name_jp": "小野友樹"}) == {"name_en": "Ono Yuuki"}
    e = va_names.english({"name": "冬ノ熊肉"})
    assert e["name_en"] == "Fuyuno Kumaniku" and e["pen"]["jp"] == "熊谷健太郎" and e["pen"]["sure"]
    e = va_names.english({"name": "六条 銀"})              # a fan-list-only link is shown as unconfirmed
    assert "name_en" not in e and e["pen"]["sure"] is False
    assert va_names.english({"name": "遊佐浩二 ※"}) == {"name_en": "Yusa Kouji"}
    e = va_names.english({"name": "刺草ネトル"})
    assert e["name_en"] == "Irakusa Netoru" and e["pen"] == {"jp": "北山恭祐", "en": "Kitayama Kyousuke",
                                                             "source": "VNDB", "trust": "stated", "sure": True}
    assert va_names.english({"name": "くっきーたん"})["name_en"] == "Kukkiitan"
    assert va_names.missing_english(["遊佐浩二", "謎の人", "Ono Yuuki"]) == ["謎の人"]
    assert va_names.missing_english(["遊佐浩二", "謎の人"], unasked=True) == ["謎の人"]
    vndb["謎の人"] = None
    assert va_names.missing_english(["謎の人"], unasked=True) == [] and va_names.missing_english(["謎の人"]) == ["謎の人"]
