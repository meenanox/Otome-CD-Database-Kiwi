"""Reading tokuten dramas off a game's official product page (no network)."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))
from meta import official_tokuten as o

PAGE = """<html><body><nav>TOP</nav><main>
<h2>特装版</h2><p>CONTENT</p>
<p>★</p><p>「Confidential Audio Archives -音声資料-」</p><p>ボイスドラマCD『Episode.0』</p><p>【出演】</p><p>アクセル（CV.石川界人）</p>
<p>★</p><p>オリジナルサウンドトラックDLカード</p>
<p>アニメイト</p><p>アニメイト限定セット</p>
<p>◆</p><p>アニメイト限定小冊子ストリーミング</p>
<p>◆</p><p>録り下ろしドラマストリーミング</p><p>【１】録り下ろしドラマストリーミング</p><p>『The Ultimate Detective Ashley Trivia Quiz!』</p><p>【出演】</p><p>アクセル（cv.石川界人）</p><p>ジャン（cv.鈴木崚汰）</p>
<p>◆</p><p>ミニフォト3枚</p><p>アニメイト特典</p>
<p>◆</p><p>録り下ろしドラマストリーミング</p><p>『The Ultimate Detective Ashley Trivia Quiz!』</p>
<p>ステラワース</p><p>キャラ別特装版セット</p>
<p>◆</p><p>ステラセット特典CD「Sweet Memories」</p><p>【出演】</p><p>ユアン(CV.岡本信彦)</p>
<p>ティーム</p><p>ストア</p><p>ティームストア特装版</p>
<p>◆</p><p>ボイスドラマコード「The Friendly Eleven」</p>
</main></body></html>"""


def test_store_dramas_are_found_per_shop():
    got = {(i["store"], i["title"]) for i in o.parse_page(PAGE)}
    assert ("アニメイト", "The Ultimate Detective Ashley Trivia Quiz!") in got
    assert ("ステラワース", "Sweet Memories") in got
    assert ("ティームストア", "The Friendly Eleven") in got


def test_edition_drama_and_noise():
    items = o.parse_page(PAGE)
    assert any(i["title"] == "Episode.0" and i["edition"] == "特装版" and not i["store"] for i in items)
    assert not any("サウンドトラック" in i["title"] or "小冊子" in i["title"] for i in items)
    assert len([i for i in items if i["store"] == "アニメイト"]) == 1      # listed twice on the page, kept once
    quiz = next(i for i in items if i["store"] == "アニメイト")
    assert quiz["note"] == "CV: 石川界人, 鈴木崚汰"


PAGE2 = """<body><p>特</p><p>装版特典</p><p>ドラマＣＤ</p><p>「今夜は乾杯！」</p><p>五右衛門</p><p>(CV.八代 拓)</p><p>【あらすじ】</p><p>あらすじ文</p>
<p>★</p><p>アニメイト限定セット</p><p>録りおろしドラマストリーミングコード</p><p>「悩めるお年頃！」</p><p>(CV.斉藤壮馬)</p>
<p>★</p><p>ご購入はこちらebtenDXパック</p><p>ドラマCD「一名様ご案内！」</p><p>(CV.古川 慎)</p>
<p>★</p><p>アニメイト限定特典小冊子（描きおろし）</p></body>"""


def test_pages_without_bullets_per_item():
    got = {(i["store"], i["edition"], i["title"]) for i in o.parse_page(PAGE2)}
    assert ("", "特装版特典", "今夜は乾杯！") in got
    assert ("アニメイト", "アニメイト限定セット", "悩めるお年頃！") in got
    assert ("ebten", "ebtenDXパック", "一名様ご案内！") in got
    assert len(got) == 3


PAGE3 = """<body><p>特装版セット内容</p><p>特典小冊子</p><p>キャラクタークリアカード5枚セット</p><p>ドラマCD『彼女への贈り物』</p>
<p>アニメイト</p><p>店舗特典ドラマストリーミングコードカード</p><p>『錬金術で恋愛占い』</p>
<p>アニメイト限定セット</p><p>アニメイト限定小冊子</p><p>ストリーミングコードカード</p><p>【1】録り下ろしドラマストリーミング</p><p>『伯爵一日代理』</p>
<p>ebtenDXパック</p><p>缶バッジ6種セット</p><p>CDジャケットサイズイラストカード1種</p><p>店舗特典ドラマCD</p><p>『館の七不思議？』</p></body>"""


def test_goods_are_not_editions_and_drama_cards_count():
    got = {(i["store"], i["edition"], i["title"]) for i in o.parse_page(PAGE3)}
    assert ("", "特装版", "彼女への贈り物") in got                      # not "キャラクタークリアカード5枚セット"
    assert ("アニメイト", "", "錬金術で恋愛占い") in got                 # a ドラマ…コードカード is still a drama
    assert ("アニメイト", "アニメイト限定セット", "伯爵一日代理") in got   # not "アニメイト限定小冊子"
    assert ("ebten", "ebtenDXパック", "館の七不思議？") in got          # not "缶バッジ6種セット"
    assert len(got) == 4
