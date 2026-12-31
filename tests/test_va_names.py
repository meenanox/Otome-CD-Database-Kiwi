"""Voice actor name directory (rukoji.com/va/) and how the library uses it."""
import os, sys, tempfile, json
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))
from core import db
db.DATA_DIR = tempfile.mkdtemp()
db.ROOT = db.DATA_DIR
db.COVERS_DIR = os.path.join(db.DATA_DIR, "covers")
db.DB_PATH = os.path.join(db.DATA_DIR, "collection.db")
from core import va_names
from importers.rukoji import jp_from_description

HERE = os.path.dirname(os.path.abspath(__file__))
with open(os.path.join(HERE, "fixtures", "rukoji_va_index.html"), encoding="utf-8") as f:
    PAGE = f.read()


def test_parse_index():
    people = {p["name"]: p for p in va_names.parse_index(PAGE)}
    assert "Sidebar link" not in people and len(people) == 9
    assert people["Abe Atsushi"]["name_jp"] == "阿部敦" and people["Abe Atsushi"]["slug"] == "abe-atsushi"
    assert [a["name"] for a in people["Abe Atsushi"]["aliases"]] == ["Teratake Jun", "Kannagi Hakana"]
    assert people["Azakami Youhei"]["aliases"] == []
    assert people["Shimono Hiro"]["aliases"] == [{"name": "Baiki Ruto", "name_jp": "刃衣斬人"}]
    assert people["Kenn Example"]["aliases"] == [{"name": "KENN", "name_jp": None},
                                                 {"name": "金剛山寿一", "name_jp": "金剛山寿一"}]


def test_index_mistakes_ignored():
    d = va_names.Directory(va_names.parse_index(PAGE))
    assert d.resolve({"name": "Miki Shinichirou", "name_jp": "三木眞一郎"})["name_jp"] == "三木眞一郎"
    assert d.resolve({"name": "Hoshi Souichirou", "name_jp": None})["name_jp"] is None
    va = {"name": "保志総一朗", "name_jp": "保志総一朗"}
    assert d.resolve(va) is va                  # listed for two people: not used to pick one
    # a source's own spelling is kept unless it's another person's name
    assert d.resolve({"name": "Abe Atsushi", "name_jp": "阿部 敦"})["name_jp"] == "阿部敦"
    assert d.resolve({"name": "Satou Takuya", "name_jp": "佐藤拓哉"})["name_jp"] == "佐藤拓哉"


def test_rukoji_descriptions():
    assert jp_from_description("小野友樹 | Aliases: Hiiragi Santa (柊三太)\r\n<a href='x'>Official website</a>") == "小野友樹"
    assert jp_from_description("Also known as: Sugisaki Kazuya (杉崎和哉)") is None
    assert jp_from_description("中井和哉\r\n<a href='x'>Official website</a>") == "中井和哉"


def test_library_uses_directory():
    # a library made before the directory existed, with rukoji's alias text in a Japanese name
    db.insert_cd({"title": "Old", "voice_actors": [{"name": "Ono Yuuki", "name_jp": "小野友樹|Aliases:HiiragiSanta(柊三太)"}]})
    os.makedirs(os.path.join(db.DATA_DIR, "catalogs"), exist_ok=True)
    with open(va_names.path(), "w", encoding="utf-8") as f:
        json.dump({"people": va_names.parse_index(PAGE)}, f, ensure_ascii=False)
    db._con = None                                          # next start-up repairs names
    get = lambda i: [(v["name"], v["name_jp"], v["credited_as"]) for v in db.get_cd(i)["voice_actors"]]
    assert get(1) == [("Ono Yuuki", "小野友樹", None)]
    cd = db.insert_cd({"title": "R18 CD", "voice_actors": [
        {"name": "Hiiragi Santa", "name_jp": "柊三太", "character": "A"},       # alias → Ono Yuuki
        {"name": "Satou Takuya", "name_jp": "堀内賢雄"},                         # wrong kanji from a source
        {"name": "土門熱", "name_jp": "土門熱"},                                  # Japanese-only alias
        {"name": "堀内賢雄", "name_jp": "堀内賢雄"},                              # Japanese-only name
        {"name": "金剛山寿一"},                                                  # alias with no reading
        {"name": "Someone New", "name_jp": "新人"}]})                           # not in the directory
    assert get(cd) == [("Ono Yuuki", "小野友樹", "Hiiragi Santa"), ("Satou Takuya", "佐藤拓也", None),
                       ("Horiuchi Kenyuu", "堀内賢雄", None), ("Kenn Example", "健例", "金剛山寿一"),
                       ("Someone New", "新人", None)]                            # Domon = Satou: same person, once
    # editing a CD sends the alias name back, which links to the same person again
    db.update_cd(cd, {"voice_actors": [{"name": "Hiiragi Santa", "name_jp": None}]})
    assert get(cd) == [("Ono Yuuki", "小野友樹", "Hiiragi Santa")]


if __name__ == "__main__":
    test_parse_index(); test_index_mistakes_ignored(); test_rukoji_descriptions(); test_library_uses_directory(); print("OK")
