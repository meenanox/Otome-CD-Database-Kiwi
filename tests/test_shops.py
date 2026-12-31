"""Shop/database parsers ported from dramacd-browser (BOOTH, Melonbooks, animate, FANZA, Gyutto,
DiGiket, Chil-Chil, Gamers, Stellaworth, CAnDY BIBInBA, HVDB), run against saved pages. No network."""
import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from importers.shops.animate import AnimateSource
from importers.shops.base import empty_metadata, loose_match, normalize_date, normalize_text
from importers.shops.booth import BoothSource
from importers.shops.candybibinba import CandyBibinbaSource
from importers.shops.chilchil import ChilChilSource
from importers.shops.digiket import DigiketSource
from importers.shops.fanza import FanzaSource
from importers.shops.gamers import GamersSource
from importers.shops.gyutto import GyuttoSource
from importers.shops.hvdb import HvdbSource
from importers.shops.lovecul import LoveculSource
from importers.shops.melon import MelonbooksSource
from importers.shops.stellaworth import StellaworthSource

FIXTURES = Path(__file__).parent / "fixtures" / "shops"


def fixture(name):
    return (FIXTURES / name).read_text(encoding="utf-8")


class NormalizeDateTests(unittest.TestCase):
    def test_formats(self):
        self.assertEqual(normalize_date("2026/09/09 発売"), "2026-09-09")
        self.assertEqual(normalize_date("2009-03-27"), "2009-03-27")
        self.assertEqual(normalize_date("2008年9月1日"), "2008-09-01")
        self.assertIsNone(normalize_date("発売日未定"))
        self.assertIsNone(normalize_date(None))

    def test_spaced_parts(self):
        # Stellaworth's 発売日 cell is "2019年 10月 23日"; the spaces used to stop the date being read
        self.assertEqual(normalize_date("2019年 10月 23日"), "2019-10-23")
        self.assertEqual(normalize_date("2019 / 10 / 23"), "2019-10-23")


class LooseMatchTests(unittest.TestCase):
    def test_normalize_text_folds_space_width_case_symbols(self):
        # spacing collapses
        self.assertEqual(normalize_text("日野 聡"), normalize_text("日野聡"))
        # full-width vs half-width unify, case folds
        self.assertEqual(normalize_text("ＡＢＣ"), "abc")
        # symbols/punctuation dropped
        self.assertEqual(
            normalize_text("ディア♥ヴォーカリスト"),
            normalize_text("ディアヴォーカリスト"),
        )
        self.assertEqual(normalize_text(None), "")

    def test_loose_match_spacing_and_case(self):
        title = "カレと48時間を駆け抜けるCD 「クリミナーレ！T」Vol.1 CV.日野 聡"
        # unspaced cast name matches the spaced one in the haystack
        self.assertTrue(loose_match("日野聡", title))
        # multi-token AND across fields
        self.assertTrue(loose_match("クリミナーレ 日野聡", title))
        # case/width-insensitive
        self.assertTrue(loose_match("ｃｄ", title))
        # a token absent everywhere fails the AND
        self.assertFalse(loose_match("クリミナーレ 鳥海", title))

    def test_loose_match_empty(self):
        self.assertFalse(loose_match("", "anything"))
        self.assertFalse(loose_match("x", ""))
        self.assertFalse(loose_match("   ", "anything"))


class GamersParseTests(unittest.TestCase):
    def setUp(self):
        self.source = GamersSource()

    def test_parse_product(self):
        meta = self.source.parse_product(
            fixture("gamers_product.html"), "https://www.gamers.co.jp/pd/10896456/"
        )
        self.assertEqual(meta["source"], "gamers")
        self.assertIn("超かぐや姫", meta["title"])
        self.assertEqual(meta["release_date"], "2026-09-09")
        self.assertEqual(meta["price"], "21,200円")
        self.assertEqual(meta["catalog_number"], "SNCL-119")
        self.assertIn("techorus-cdn.com", meta["cover_url"])
        self.assertIn("tokuten", meta["extra"])
        self.assertIn("B2布ポスター", meta["extra"]["tokuten"])
        self.assertIn("keywords", meta["extra"])
        self.assertIn("超かぐや姫!", meta["extra"]["keywords"])

    def test_parse_search(self):
        hits = self.source.parse_search(fixture("gamers_search.html"))
        self.assertGreater(len(hits), 10)
        first = hits[0]
        self.assertIn("ドラマCD", first["title"])
        self.assertIn("/pd/", first["url"])
        self.assertTrue(first["url"].startswith("https://www.gamers.co.jp/"))
        self.assertTrue(first["thumbnail"])
        self.assertRegex(first["release_date"], r"^\d{4}-\d{2}-\d{2}$")
        self.assertIn("円", first["price"])


class CandyBibinbaParseTests(unittest.TestCase):
    def setUp(self):
        self.source = CandyBibinbaSource()

    def test_match_url(self):
        self.assertTrue(self.source.matches_url(
            "https://candybibinba.com/product/bodyescape5/"
        ))
        self.assertTrue(self.source.matches_url(
            "https://candybibinba.com/product/bodyescape5"
        ))
        # Slug captured for the canonical rebuild.
        m = self.source._url_re.search("https://candybibinba.com/product/bodyescape5/")
        self.assertEqual(m.group(1), "bodyescape5")
        # Non-product paths (topics/campaign pages) must not match.
        self.assertFalse(self.source.matches_url("https://candybibinba.com/topics/bodyescape5/"))
        self.assertFalse(self.source.matches_url("https://www.dlsite.com/foo"))

    def test_parse_product(self):
        meta = self.source.parse_product(
            fixture("candybibinba_product.html"),
            "https://candybibinba.com/product/bodyescape5/",
        )
        self.assertEqual(meta["source"], "candybibinba")
        # h1 title, no 【出演声優…】 cast bracket.
        self.assertEqual(meta["title"], "BODY ESCAPE -SHIKI Sequel-")
        # CAST row "テトラポット登、他" -> the 他 filler token is dropped.
        self.assertEqual(meta["seiyuu"], ["テトラポット登"])
        # 企画・原作 doubles as the maker; series strips its シリーズ suffix.
        self.assertEqual(meta["maker"], "CAnDY BIBInBA")
        self.assertEqual(meta["series"], "BODY ESCAPE")
        self.assertIn("jacket/bodyescape5.jpg", meta["cover_url"])
        self.assertIn("ダミーヘッドマイク", meta["description"])
        # Release date / price aren't on the page (they live on Pokedora).
        self.assertIsNone(meta["release_date"])
        self.assertIsNone(meta["price"])
        # Structured extras: staff credits, full tracklist, character bios.
        self.assertEqual(meta["extra"]["staff"]["イラスト"], "荒居すすぐ")
        self.assertEqual(len(meta["extra"]["tracks"]), 6)
        self.assertTrue(meta["extra"]["tracks"][0].startswith("1. Introduction"))
        self.assertTrue(any("cv.テトラポット登" in c for c in meta["extra"]["characters"]))
        # The store cross-link out to Pocket Drama CD is captured.
        self.assertEqual(
            meta["extra"]["pokedora_url"],
            "https://pokedora.com/products/detail.php?product_id=128897",
        )


class BoothParseTests(unittest.TestCase):
    def setUp(self):
        self.source = BoothSource()

    def test_parse_product(self):
        meta = self.source.parse_product(
            fixture("booth_product.html"), "https://booth.pm/ja/items/1149620"
        )
        self.assertEqual(meta["source"], "booth")
        self.assertEqual(meta["title"], "ドラマCD")
        self.assertEqual(meta["maker"], "_")
        self.assertEqual(meta["price"], "1,500円")
        self.assertIn("booth.pximg.net", meta["cover_url"])
        self.assertIn("ゆきむら。", meta["description"])
        self.assertEqual(meta["extra"]["shop_url"], "https://ykmrc.booth.pm/")
        self.assertEqual(meta["extra"]["availability"], "OutOfStock")
        self.assertEqual(meta["extra"]["event"], "c95")

    def test_parse_search(self):
        from importers.shops.booth import is_audio_category
        self.assertTrue(is_audio_category("ボイスドラマ・ドラマCD / circle"))
        self.assertTrue(is_audio_category("音楽一般 / circle"))
        self.assertFalse(is_audio_category("3D衣装 / TUMEKIRIYA"))
        self.assertFalse(is_audio_category("漫画・マンガ / PUKKA"))
        hits = self.source.parse_search(fixture("booth_search.html"))
        self.assertGreater(len(hits), 10)
        for h in hits:
            self.assertIn("/items/", h["url"])
            self.assertTrue(h["title"])
        first = hits[0]
        self.assertTrue(first["thumbnail"])
        self.assertIn("¥", first["price"])
        self.assertTrue(first["category"])


class StellaworthParseTests(unittest.TestCase):
    def setUp(self):
        self.source = StellaworthSource()

    def test_parse_product(self):
        meta = self.source.parse_product(
            fixture("stellaworth_product.html"),
            "https://www.stellaworth.co.jp/shop/item.php?item_id=1nkCHY1d11d",
        )
        self.assertEqual(meta["source"], "stellaworth")
        self.assertIn("艶が〜るドラマCD 徳川慶喜", meta["title"])
        self.assertEqual(meta["jan"], "4589645320040")
        self.assertEqual(meta["maker"], "Moon Bear")
        self.assertIsNone(meta["release_date"])  # 未定
        self.assertIn("税込￥4,400", meta["price"])
        self.assertIsNone(meta["cover_url"])  # noimg placeholder skipped
        self.assertEqual(meta["extra"]["category"], "CD / ドラマCD")
        # tokuten box
        self.assertTrue(any("ブロマイド" in t for t in meta["extra"]["tokuten"]))
        self.assertTrue(any("ステラワース特典" in t for t in meta["extra"]["tokuten"]))
        # 【キャスト】 block: ・役名：声優名 lines
        self.assertIn("浪川大輔", meta["seiyuu"])
        self.assertIn("石田彰", meta["seiyuu"])
        self.assertIn("小岩井ことり", meta["seiyuu"])
        self.assertEqual(len(meta["seiyuu"]), 11)
        self.assertIn("艶が〜る", meta["description"])

    def test_parse_search(self):
        hits = self.source.parse_search(fixture("stellaworth_search.html"))
        self.assertGreaterEqual(len(hits), 5)
        first = hits[0]
        self.assertIn("艶が〜るドラマCD", first["title"])
        self.assertEqual(
            first["url"],
            "https://www.stellaworth.co.jp/shop/item.php?item_id=1nkCHY1d11d",
        )
        self.assertIsNone(first["thumbnail"])  # noimg placeholder
        self.assertIsNone(first["release_date"])  # 未定
        self.assertIn("税込￥4,400", first["price"])
        self.assertIn("CD", first["category"])
        self.assertIn("Moon Bear", first["category"])
        # an item with a real cover keeps its thumbnail
        self.assertTrue(any(h["thumbnail"] for h in hits))

    def test_labelled_blocks_are_split(self):
        """【Story】/■トラックリスト/■スタッフ/【キャスト】 are read as fields, not left in one blob."""
        meta = self.source.parse_product(
            fixture("stellaworth_cherish.html"),
            "https://www.stellaworth.co.jp/shop/item.php?item_id=zsKBDLusuLB",
        )
        # the 商品名 row, not the h1's shop prefix
        self.assertEqual(meta["title"], "おとどけカレシ Cherish Vol.3 真田一虎(CV：寺島拓篤)★特典付")
        self.assertEqual(meta["release_date"], "2019-10-23")
        self.assertEqual(meta["jan"], "4560372453256")
        self.assertEqual(meta["maker"], "オトメイトレコード")
        # story only: no tracklist, staff or cast text and no leading date line
        self.assertTrue(meta["description"].startswith("大手の企業でキャリアウーマン"))
        for left in ("■トラックリスト", "First day", "【キャスト】", "寺島拓篤", "2019/10/23"):
            self.assertNotIn(left, meta["description"])
        self.assertEqual(meta["seiyuu"], ["寺島拓篤"])
        self.assertEqual(meta["extra"]["cast"], [{"character": "真田一虎", "name": "寺島拓篤"}])
        self.assertEqual(len(meta["extra"]["tracks"]), 9)
        self.assertEqual(meta["extra"]["tracks"][0], {"no": 1, "title": "First day", "duration": None})
        self.assertIn("Brand New Days", meta["extra"]["tracks"][8]["title"])
        self.assertEqual(meta["extra"]["illustrator"], "小島ちな")
        self.assertEqual(meta["extra"]["scenario"], "晴日 青")
        self.assertIn({"role": "歌唱", "name": "織田かおり"}, meta["extra"]["credits"])

    def test_staff_named_in_a_sentence(self):
        """Pages without a ■スタッフ block name the staff mid-sentence; that still fills the fields."""
        html = ("<article class='itemDetailIntro'><h1>【CD】T</h1><table>"
                "<tr><th>発売日</th><td>2020/01/02</td></tr></table>"
                "<div class='txtNormal'>あらすじ。<br>イラストは人気の”小島ちな（おじま ちな）”が担当。"
                "<br>シナリオは”晴日 青”が担当。</div></article>")
        meta = self.source.parse_product(html, "https://www.stellaworth.co.jp/shop/item.php?item_id=x")
        self.assertEqual(meta["extra"]["illustrator"], "小島ちな")
        self.assertEqual(meta["extra"]["scenario"], "晴日 青")


class AnimateParseTests(unittest.TestCase):
    def setUp(self):
        self.source = AnimateSource()

    def test_parse_product(self):
        meta = self.source.parse_product(
            fixture("animate_product.html"),
            "https://www.animate-onlineshop.jp/pd/3465774/",
        )
        self.assertEqual(meta["source"], "animate")
        self.assertEqual(meta["title"], "【ドラマCD】イヤって言ってもきかないで")
        self.assertEqual(meta["price"], "5,940円")
        self.assertEqual(meta["release_date"], "2026-07-29")
        self.assertEqual(meta["catalog_number"], "CRWS-119")
        self.assertEqual(meta["jan"], "4560317788320")
        self.assertIn("techorus-cdn.com", meta["cover_url"])
        # ≪キャスト≫ block: "役名役 声優名" pairs
        self.assertEqual(meta["seiyuu"], ["阿座上洋平", "坂田将吾"])
        self.assertIn("あらすじ", meta["description"])
        self.assertNotIn("関連ワード", meta["description"])
        self.assertTrue(any("メーカー特典" in t for t in meta["extra"]["tokuten"]))
        self.assertIn("イヤって言ってもきかないで", meta["extra"]["keywords"])
        self.assertIn("予約受付中", meta["extra"]["availability"])

    def test_parse_search(self):
        hits = self.source.parse_search(fixture("animate_search.html"))
        self.assertGreater(len(hits), 10)
        first = hits[0]
        self.assertEqual(first["title"], "【ドラマCD】イヤって言ってもきかないで")
        self.assertTrue(first["url"].endswith("/pd/3465774/"))
        self.assertIn("techorus-cdn.com", first["thumbnail"])
        self.assertEqual(first["price"], "5,940円")
        self.assertEqual(first["release_date"], "2026-07-29")
        self.assertEqual(first["category"], "音楽")


class FanzaParseTests(unittest.TestCase):
    """Fixture is Wayback-archived markup (live site is region-blocked)."""

    def setUp(self):
        self.source = FanzaSource()

    def test_parse_product(self):
        meta = self.source.parse_product(
            fixture("fanza_product.html"),
            "https://www.dmm.co.jp/dc/doujin/-/detail/=/cid=d_203316/",
        )
        self.assertEqual(meta["source"], "fanza")
        self.assertIn("グルメレビューサイト", meta["title"])
        self.assertNotIn("30％OFF", meta["title"])  # campaign badge stripped
        self.assertEqual(meta["maker"], "ラブリテス")
        self.assertEqual(meta["release_date"], "2021-05-29")
        self.assertEqual(meta["price"], "880円")  # circle price, not campaign 616
        self.assertIn("doujin-assets.dmm.co.jp", meta["cover_url"])
        self.assertIn("d_203316", meta["cover_url"])
        self.assertIsNone(meta["series"])  # "----" skipped
        self.assertIn("genres", meta["extra"])
        self.assertIn("妊娠・孕ませ", meta["extra"]["genres"])
        self.assertIn("あらすじ", meta["description"])
        self.assertIn("rating", meta["extra"])
        self.assertTrue(meta["extra"]["rating"].startswith("4.13"))


class LoveculParseTests(unittest.TestCase):
    """Fixtures saved from the live site 2026-11 (product page trimmed of scripts,
    searches cut to their first 10 result tiles)."""

    URL = "https://lovecul.dmm.co.jp/tl/-/detail/=/cid=d_833088/"

    def setUp(self):
        self.source = LoveculSource()

    def test_parse_product(self):
        meta = self.source.parse_product(fixture("lovecul_product.html"), self.URL)
        self.assertEqual(meta["source"], "lovecul")
        self.assertIn("今も昔も寂しがりな絢くん", meta["title"])
        self.assertEqual(meta["maker"], "melisma")
        self.assertEqual(meta["release_date"], "2026-10-31")
        self.assertEqual(meta["series"], "今も昔も")
        self.assertIn("佐和真中", meta["seiyuu"])
        self.assertIn("d_833088", meta["cover_url"])
        self.assertIn("乙女向け", meta["extra"]["genres"])
        self.assertEqual(meta["extra"]["floor"], "tl")
        self.assertEqual(meta["extra"]["tokuten"][0], "「イメチェン絢くん」-4:22")

    def test_bonus_block_stops_at_next_heading(self):
        from importers.shops.lovecul import lovecul_bonus
        desc = "\n".join(["◆らぶカル限定特典", "「A」", "説明", "・B", "◆本編同梱", "「C」"])
        self.assertEqual(lovecul_bonus(desc), ["「A」", "B"])
        self.assertEqual(lovecul_bonus("特典なし"), [])

    def test_parse_search(self):
        tl = self.source.parse_search(fixture("lovecul_search_tl.html"))
        bl = self.source.parse_search(fixture("lovecul_search_bl.html"))
        self.assertEqual(len(tl), 10)
        self.assertEqual(len(bl), 10)
        self.assertEqual(tl[0]["title"], "ハイスペ彼氏の和久井くんは、可哀想で可愛いあなたで抜いている。")
        self.assertEqual(tl[0]["category"], "しらまっと")
        self.assertEqual(tl[0]["price"], "1,650円")
        self.assertIn("d_819743", tl[0]["thumbnail"])
        for h in tl:
            self.assertTrue(h["url"].startswith("https://lovecul.dmm.co.jp/tl/-/detail/=/cid="))
        for h in bl:
            self.assertTrue(h["url"].startswith("https://lovecul.dmm.co.jp/bl/-/detail/=/cid="))

    def test_search_covers_both_floors(self):
        pages = {"/tl/": fixture("lovecul_search_tl.html"), "/bl/": fixture("lovecul_search_bl.html")}
        seen = []

        def fake_get(url, **kw):
            seen.append(url)
            return next(v for k, v in pages.items() if k in url)
        self.source._get = fake_get
        hits = self.source.search("彼氏")
        self.assertEqual(len(hits), 20)
        self.assertIn("/tl/-/list/narrow/=/media=voice/word=%E5%BD%BC%E6%B0%8F/", seen[0])
        self.assertIn("/bl/", seen[1])

    def test_bl_work_is_tagged_bl(self):
        from importers import SOURCES
        src = SOURCES["lovecul"]
        src.parser._get = lambda url, **kw: fixture("lovecul_product.html")
        tl = src.fetch_url(self.URL)["releases"][0]
        self.assertEqual(tl["source_id"], "d_833088")
        self.assertNotIn("BL", tl["tags"])
        self.assertEqual(tl["bonuses"][0]["store"], "Lovecul")
        bl = src.fetch_url(self.URL.replace("/tl/", "/bl/"))["releases"][0]
        self.assertIn("BL", bl["tags"])
        self.assertEqual(bl["source_url"], self.URL.replace("/tl/", "/bl/"))


class MelonbooksParseTests(unittest.TestCase):
    """Melonbooks is switched off (not in SOURCES: its WAF answers 403 to this network); the parser and
    these fixtures are kept so it can be switched back on. Fixtures are Wayback-archived markup."""

    def setUp(self):
        self.source = MelonbooksSource()

    def test_parse_product(self):
        meta = self.source.parse_product(
            fixture("melon_product.html"),
            "https://www.melonbooks.co.jp/detail/detail.php?product_id=200090",
        )
        self.assertEqual(meta["source"], "melon")
        self.assertEqual(meta["title"], "輿水幸子の好き好きプロデューサー")
        self.assertEqual(meta["maker"], "あまみどころ")  # (作品数:24) stripped
        self.assertEqual(meta["extra"]["author"], "あまー")
        # shop 発売日 (2017/01/22) beats event 発行日 (2016/12/31)
        self.assertEqual(meta["release_date"], "2017-01-22")
        self.assertEqual(meta["price"], "628円")
        self.assertTrue(meta["cover_url"].startswith("https://melonbooks.akamaized.net/"))
        self.assertIn("誕生日の幸子", meta["description"])
        self.assertIn("コミックマーケット91", meta["extra"]["event"])
        self.assertIn("THE IDOLM@STER", meta["extra"]["genres"])
        self.assertIn("tags", meta["extra"])

    def test_parse_search(self):
        hits = self.source.parse_search(fixture("melon_search.html"))
        self.assertGreater(len(hits), 10)
        first = hits[0]
        self.assertEqual(first["title"], "恍惚に溺れる")
        self.assertIn("detail.php?product_id=2171429", first["url"])
        self.assertTrue(first["url"].startswith("https://www.melonbooks.co.jp/"))
        self.assertTrue(first["thumbnail"].startswith("https://melonbooks.akamaized.net/"))
        self.assertNotIn("now_printing", first["thumbnail"])
        self.assertEqual(first["price"], "1,980円")
        self.assertIn("Dishwasher1910", first["category"])


class DigiketParseTests(unittest.TestCase):
    def setUp(self):
        self.source = DigiketSource()

    def test_parse_product(self):
        meta = self.source.parse_product(
            fixture("digiket_product.html"),
            "https://www.digiket.com/work/show/_data/ID=ITM0337679/",
        )
        self.assertEqual(meta["source"], "digiket")
        self.assertEqual(meta["title"], "ブスなのにトライアングル！")
        self.assertEqual(meta["maker"], "きみりんこ。")
        self.assertEqual(meta["release_date"], "2026-05-02")  # 登録日
        self.assertEqual(meta["price"], "110円")
        self.assertEqual(meta["cover_url"], "https://img.digiket.net/cg/337/ITM0337679_1.jpg")
        self.assertIn("ヒロインはブス", meta["description"])
        self.assertEqual(meta["extra"]["work_type"], "一般向同人 ビジュアルノベル")
        self.assertIn("恋愛", meta["extra"]["tags"])

    def test_parse_search(self):
        hits = self.source.parse_search(fixture("digiket_search.html"))
        self.assertEqual(len(hits), 3)
        first = hits[0]
        self.assertIn("CV.安野希世乃", first["title"])
        self.assertEqual(first["url"], "https://www.digiket.com/work/show/_data/ID=ITM0263644/")
        self.assertTrue(first["thumbnail"].startswith("https://img.digiket.net/"))
        self.assertEqual(first["price"], "2530円")
        self.assertIn("あまかけプラント", first["category"])


class GyuttoParseTests(unittest.TestCase):
    def setUp(self):
        self.source = GyuttoSource()

    def test_parse_product(self):
        meta = self.source.parse_product(
            fixture("gyutto_product.html"), "https://gyutto.com/i/item282706"
        )
        self.assertEqual(meta["source"], "gyutto")
        self.assertIn("ＡＳＭＲレビュー", meta["title"])
        self.assertEqual(meta["maker"], "#define")
        self.assertEqual(meta["release_date"], "2026-03-27")
        self.assertEqual(meta["cover_url"],
                         "https://gyutto.com/data/item_img/2827/282706/282706.jpg")
        self.assertIsNone(meta["price"])  # price is AJAX-rendered on Gyutto
        self.assertIn("あにまちゃん", meta["description"])
        self.assertEqual(meta["extra"]["age_rating"], "18禁")
        self.assertEqual(meta["extra"]["work_type"], "音声作品")
        self.assertIn("オリジナル", meta["extra"]["genres"])
        self.assertIn("同人", meta["extra"]["category"])

    def test_parse_search(self):
        hits = self.source.parse_search(fixture("gyutto_search.html"))
        self.assertGreaterEqual(len(hits), 30)
        first = hits[0]
        self.assertEqual(first["url"], "http://gyutto.com/i/item270825")
        self.assertIn("耳かき", first["title"])
        self.assertTrue(first["thumbnail"].startswith("https://gyutto.com/data/item_img/"))
        self.assertEqual(first["price"], "2,090円")
        self.assertEqual(first["category"], "あうとどあ仙人")


class HvdbParseTests(unittest.TestCase):
    def setUp(self):
        self.source = HvdbSource()

    def test_parse_product_with_cvs(self):
        meta = self.source.parse_product(
            fixture("hvdb_product.html"), "https://hvdb.me/Dashboard/Details/01637794"
        )
        self.assertEqual(meta["source"], "hvdb")
        self.assertIn("黒髪クール姉", meta["title"])
        self.assertIsNone(meta["title_en"])  # not translated yet
        self.assertEqual(meta["extra"]["product_code"], "RJ01637794")
        self.assertEqual(meta["maker"], "M屋")
        self.assertEqual(meta["extra"]["circle_en"], "mya")
        self.assertEqual(meta["seiyuu"], ["田中"])
        self.assertEqual(meta["cover_url"], "https://hvdb.me/WorkImages/RJ01637794.jpg")
        self.assertIn("ear licking", meta["extra"]["tags"])
        self.assertFalse(meta["extra"]["sfw"])

    def test_parse_product_with_english_title(self):
        meta = self.source.parse_product(
            fixture("hvdb_product_en.html"), "https://hvdb.me/Dashboard/Details/206084"
        )
        self.assertEqual(meta["title"], "#011 あおい/19才(学生)")
        self.assertEqual(meta["title_en"], "#011 Aoi (19y/Student)")
        self.assertEqual(meta["extra"]["product_code"], "RJ206084")
        self.assertEqual(meta["maker"], "妖声堂")
        self.assertEqual(meta["seiyuu"], [])  # N/A filtered out

    def test_search_requires_rj_code(self):
        # search() short-circuits to [] for non-code queries without any network access
        self.assertEqual(self.source.search("耳かき ASMR"), [])


class ChilChilParseTests(unittest.TestCase):
    def setUp(self):
        self.source = ChilChilSource()

    def test_parse_cd_product(self):
        meta = self.source.parse_product(
            fixture("chilchil_cd.html"),
            "https://www.chil-chil.net/goodsDetail/goods_id/23936/",
            23936,
        )
        self.assertEqual(meta["title"], "どうしても触れたくない")
        self.assertEqual(meta["release_date"], "2009-03-27")
        self.assertEqual(meta["jan"], "4961524410477")
        self.assertIn("ムービック", meta["maker"])
        self.assertEqual(meta["series"], "どうしても触れたくない")
        # main couple cast present, ordered, de-duped
        self.assertIn("石川英郎", meta["seiyuu"])
        self.assertIn("野島健児", meta["seiyuu"])
        self.assertIn("森川智之", meta["seiyuu"])
        self.assertEqual(len(meta["seiyuu"]), len(set(meta["seiyuu"])))
        # structured cast detail per story
        detail = meta["extra"]["cast_detail"]
        self.assertGreaterEqual(len(detail), 2)
        roles = {c["role"] for c in detail[0]["cast"]}
        self.assertIn("攻", roles)
        self.assertIn("受", roles)
        other = [c for c in detail[0]["cast"] if c["role"] == "other"]
        self.assertTrue(any(c["actor"] == "桑原敬一" for c in other))
        # synopsis + work info extras
        self.assertIn("外川", meta["description"])
        self.assertEqual(meta["extra"]["work_info"].get("収録時間"), "132 分")
        # The detail page exposes the XL rendition — parser prefers what the
        # page offers over the constructed L fallback.
        self.assertEqual(meta["cover_url"], "https://img.chil-chil.net/goods_img/XL/00023936_XL.jpg")

    def test_parse_manga_product_no_cast(self):
        """Non-CD goods pages still parse the shared fields."""
        meta = self.source.parse_product(
            fixture("chilchil_manga.html"),
            "https://www.chil-chil.net/goodsDetail/goods_id/18653/",
            18653,
        )
        self.assertEqual(meta["title"], "どうしても触れたくない")
        self.assertEqual(meta["release_date"], "2008-09-01")
        self.assertEqual(meta["seiyuu"], [])
        self.assertIn("嶋", meta["description"])
        self.assertIn("大洋図書", meta["maker"])

    def test_parse_search(self):
        hits = self.source.parse_search(fixture("chilchil_search.html"))
        self.assertGreaterEqual(len(hits), 5)
        titles = [h["title"] for h in hits]
        self.assertIn("どうしても触れたくない", titles)
        cd_hits = [h for h in hits if h["category"] == "CD"]
        self.assertTrue(cd_hits, f"expected a CD-category hit, got {[h['category'] for h in hits]}")
        for h in hits:
            self.assertTrue(h["url"].startswith("https://www.chil-chil.net/goodsDetail/"))


class AdapterTests(unittest.TestCase):
    """The parsers wrapped as app sources (importers/shop_sources.py)."""

    def test_registered_and_dispatch(self):
        from importers import SOURCES, source_for_url
        for k in ("booth", "animate", "gamers", "stellaworth", "chilchil", "digiket", "gyutto",
                  "fanza", "lovecul", "candybibinba", "hvdb"):
            self.assertIn(k, SOURCES)
        self.assertEqual(source_for_url("https://ykmrc.booth.pm/items/1149620").key, "booth")
        self.assertEqual(source_for_url("https://www.animate-onlineshop.jp/pd/3465774/").key, "animate")
        self.assertNotIn("search", SOURCES["fanza"].supports)
        self.assertEqual(source_for_url("https://lovecul.dmm.co.jp/bl/-/detail/=/cid=d_662876/").key, "lovecul")
        self.assertIn("search", SOURCES["lovecul"].supports)
        self.assertIn("search", SOURCES["chilchil"].supports)

    def test_fetch_url_makes_a_record(self):
        from importers import SOURCES
        src = SOURCES["gamers"]
        src.parser._get = lambda url, **kw: fixture("gamers_product.html")
        rec = src.fetch_url("https://www.gamers.co.jp/pd/10890803/")["releases"][0]
        self.assertEqual(rec["source"], "gamers")
        self.assertEqual(rec["source_id"], "10890803")
        self.assertEqual(rec["catalog_no"], "SNCL-119")
        self.assertEqual(rec["release_date"], "2026-09-09")
        # this CD's Gamers bonuses are a cloth poster and a bromide: goods, so none are recorded
        self.assertEqual(rec.get("bonuses"), [])
        self.assertTrue(rec["title_jp"])

    def test_search_fetches_top_hits(self):
        from importers import SOURCES
        src = SOURCES["booth"]
        pages = {"search": fixture("booth_search.html"), "item": fixture("booth_product.html")}
        src.parser._get = lambda url, **kw: pages["search"] if "/search/" in url else pages["item"]
        res = src.search("ドラマCD", True)
        self.assertGreater(len(res["releases"]), 4)
        full, light = res["releases"][0], res["releases"][-1]
        self.assertEqual(full["source"], "booth")
        self.assertTrue(full["source_id"].isdigit())
        self.assertTrue(light["source_url"])
        quick = src.search("ドラマCD", False)["releases"]
        self.assertEqual(len(quick), len(res["releases"]))

    def test_chilchil_cast_is_bl(self):
        from importers.shop_sources import to_record
        meta = ChilChilSource().parse_product(fixture("chilchil_cd.html"), "https://www.chil-chil.net/goodsDetail/goods_id/23936/", 23936)
        rec = to_record("chilchil", "Chil-Chil", meta)
        self.assertIn("BL", rec["tags"])
        self.assertTrue(rec["voice_actors"])
        self.assertTrue(all(v["name"] for v in rec["voice_actors"]))

    def test_record_carries_cast_roles_and_staff(self):
        """A 【キャスト】 block says who plays whom, and ■スタッフ who wrote and drew it."""
        from importers.shop_sources import to_record
        meta = StellaworthSource().parse_product(
            fixture("stellaworth_cherish.html"),
            "https://www.stellaworth.co.jp/shop/item.php?item_id=zsKBDLusuLB")
        rec = to_record("stellaworth", "Stellaworth", meta)
        self.assertEqual(rec["voice_actors"], [{"name": "寺島拓篤", "name_jp": "寺島拓篤", "character": "真田一虎"}])
        self.assertEqual((rec["scenario"], rec["illustrator"]), ("晴日 青", "小島ちな"))
        self.assertTrue(rec["synopsis"].startswith("大手の企業で"))
        self.assertEqual(rec["release_date"], "2019-10-23")
        self.assertEqual(len(rec["tracks"]), 9)
        self.assertIn({"role": "歌唱", "name": "織田かおり"}, rec["credits"])

    def test_refresh_reads_a_thin_hit(self):
        """An all-source search brings back names and prices only; refresh reads the product page."""
        from importers.shop_sources import ShopSource
        src = ShopSource("stellaworth", StellaworthSource, "https://www.stellaworth.co.jp/", "test")
        src.parser._get = lambda url, **kw: fixture("stellaworth_cherish.html")
        url = "https://www.stellaworth.co.jp/shop/item.php?item_id=zsKBDLusuLB"
        thin = {"source": "stellaworth", "source_id": "zsKBDLusuLB", "source_url": url,
                "title": "おとどけカレシ Cherish Vol.3 真田一虎(CV：寺島拓篤)★特典付",
                "voice_actors": [], "tags": [], "links": [{"label": "Stellaworth", "url": url, "note": "¥2,640"}]}
        full = src.refresh(thin)
        self.assertTrue(full["synopsis"].startswith("大手の企業で"))
        self.assertEqual(full["release_date"], "2019-10-23")
        self.assertEqual(full["voice_actors"][0]["character"], "真田一虎")
        self.assertEqual(len(full["tracks"]), 9)
        # a record that already has details is not fetched again
        self.assertIs(src.refresh(full), full)


if __name__ == "__main__":
    unittest.main()
