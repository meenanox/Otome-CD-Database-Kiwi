"""Store bonuses (特典) and the one-word failure messages.

A shop's bonus box lists the drama CDs you want next to posters, bromides, badges and booklets, so only
the listenable ones are recorded. And a site that fails says "unreachable": the results list is a dozen
shops side by side, not a log of HTTP codes and URLs.
"""
import os
import sys

import pytest
import requests

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))

from importers.base import (Source, SourceError, audio_bonus_groups, audio_bonuses,  # noqa: E402
                            is_audio_bonus, short_error)
from importers.shop_sources import to_record  # noqa: E402
from importers.shops import base as shop_base  # noqa: E402
from importers.shops.stellaworth import StellaworthSource  # noqa: E402

FIXTURES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "shops")


# ---------------------------------------------------------------- what counts as a bonus CD
@pytest.mark.parametrize("text", [
    "特典CD「冷えた身体を温めて」(18:41)",
    "特典音声「ゆうわくりっぷ編」(17:11)",
    "キャストフリートーク",
    "キャストフリートークDLカード 00:00",
    "ミニドラマ＆フリートークCD",
    "ドラマCD『男子会 of Prince フェル、ニコ、ヴィーノ編』",
    "オムニバスストーリー 0:00",
    "Side Rouge ～Case of Rei～ 24:44",          # a drama named only by its title, with its length
    "ステラワース特典「湯浴み」",                  # a drama named only by its title
    "悪戯",
    "BGM (tracks 2-9)",
    # a CD bundled with goods is still worth having
    "特典CD「満月の下の水中で…」(17:21)＋キャスト直筆サイン色紙(予約購入者抽選3名様)",
    "ジャケット絵柄40mmスクエア缶バッジ ＋ ステラワース限定書き下ろしミニドラマCD「メンバー紹介」",
])
def test_audio_bonuses_are_kept(text):
    assert is_audio_bonus(text)


@pytest.mark.parametrize("text", [
    "B2布ポスター",
    "ポートレート(6PWサイズブロマイド）",
    "イラストカード",
    "キャラクターチャーム",
    "ジャケット絵ブロマイド+書き下ろしSSペーパー",
    "抽選特典：出演声優直筆サイン色紙（寄せ書き）",
    "スマートフォン用壁紙(ジャケット絵柄様)",
    "ブックレットPDFデータ",
    "SS「あかつき」",
    # an all-volumes bonus: it lists the drama CDs you must buy, and the gift is a booklet and clear file
    "連動特典「おとどけカレシ Cherish 全5巻」: ドラマCD おとどけカレシ Cherish "
    "おとどけカレシ Cherish Vol.1 安良城大牙(CV：近藤隆) 上記ご購入いただくと、連動特典として"
    "【描き下ろしイラスト表紙＆書き下ろしSS収録小冊子＋描き下ろしイラストA4クリアファイル】をプレゼント！",
])
def test_goods_are_dropped(text):
    assert not is_audio_bonus(text)


def test_empty_is_not_a_bonus():
    assert not is_audio_bonus("")
    assert not is_audio_bonus(None)


def test_audio_bonuses_keeps_order_and_blanks():
    items = ["ポスター", "キャストフリートーク", "", "ドラマCD「A」(12:00)"]
    assert audio_bonuses(items) == ["キャストフリートーク", "ドラマCD「A」(12:00)"]


def test_a_store_with_only_goods_disappears():
    groups = [{"store": "Gamers", "items": ["B2布ポスター", "ポートレート(6PWサイズブロマイド）"]},
              {"store": "Animate", "items": ["ドラマCD「A」(12:00)", "スマートフォン用壁紙"]},
              {"store": "Stellaworth", "items": []},        # a heading with the drama's name in the store field
              {"store": None, "items": ["キャストコメント"]}]
    assert audio_bonus_groups(groups) == [
        {"store": "Animate", "items": ["ドラマCD「A」(12:00)"]},
        {"store": "Stellaworth", "items": []},
        {"store": None, "items": ["キャストコメント"]},
    ]


def test_record_from_a_shop_drops_the_goods():
    """The Stellaworth Cherish page's bonus boxes are a bromide with a signing prize, an all-volumes booklet
    and a fair entry: no bonus drama at all, so the CD keeps an empty Bonuses list."""
    with open(os.path.join(FIXTURES, "stellaworth_cherish.html"), encoding="utf-8") as f:
        meta = StellaworthSource().parse_product(f.read(), "https://www.stellaworth.co.jp/shop/item.php?item_id=x")
    assert meta["extra"]["tokuten"]                       # the page does list bonuses …
    assert not to_record("stellaworth", "Stellaworth", meta)["bonuses"]   # … none of them a CD


# ---------------------------------------------------------------- what a failure looks like
class _Resp:
    def __init__(self, status=200):
        self.status_code, self.headers, self.content = status, {}, b""


class _Blocked(shop_base.MetadataSource):
    """A shop parser whose request the site refuses."""
    name, label = "shop", "Gamers"


def test_a_refused_shop_request_says_unreachable(monkeypatch):
    monkeypatch.setattr(shop_base.requests, "request", lambda *a, **k: _Resp(403))
    with pytest.raises(shop_base.SourceError) as e:
        _Blocked()._get("https://www.gamers.co.jp/pd/1/")
    assert str(e.value) == "Gamers: unreachable"
    assert "403" not in str(e.value) and "http" not in str(e.value)


def test_a_broken_shop_request_says_unreachable(monkeypatch):
    def boom(*a, **k):
        raise requests.ConnectionError("HTTPSConnectionPool(host='www.gamers.co.jp', port=443) …")
    monkeypatch.setattr(shop_base.requests, "request", boom)
    with pytest.raises(shop_base.SourceError) as e:
        _Blocked()._get("https://www.gamers.co.jp/pd/1/")
    assert str(e.value) == "Gamers: unreachable"


def test_a_source_that_answers_with_an_error_says_unreachable(monkeypatch):
    src = Source()
    src.name = "DLsite"
    monkeypatch.setattr(src.http, "get", lambda *a, **k: _Resp(500))
    with pytest.raises(SourceError) as e:
        src.get("https://www.dlsite.com/")
    assert str(e.value) == "DLsite: unreachable"


def test_a_source_that_cannot_be_reached_says_unreachable(monkeypatch):
    src = Source()
    src.name = "DLsite"

    def boom(*a, **k):
        raise requests.ConnectionError("Max retries exceeded with url: /girls/")
    monkeypatch.setattr(src.http, "get", boom)
    with pytest.raises(SourceError) as e:
        src.get("https://www.dlsite.com/girls/")
    assert str(e.value) == "DLsite: unreachable"


def test_short_error_keeps_a_message_written_for_a_reader():
    assert short_error(SourceError("That rukoji tag doesn't exist."), "rukoji") == "That rukoji tag doesn't exist."
    # anything else — a requests crash, a parse bug — is behind one word per site
    assert short_error(RuntimeError("offline"), "DOWN") == "DOWN: unreachable"
    assert short_error(ValueError("invalid literal for int() with base 10: 'x'"), "Otomex") == "Otomex: unreachable"
    assert short_error(SourceError("HTTP 403 for https://a/b"), "X") == "X: unreachable"
