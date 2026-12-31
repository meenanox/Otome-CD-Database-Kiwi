"""Import-file catalog (otome-cd-import snapshot)."""
import os, sys, tempfile, json, time
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))
from core import db
d = tempfile.mkdtemp()
db.DATA_DIR, db.COVERS_DIR, db.DB_PATH = d, d + "/covers", d + "/c.db"
os.makedirs(db.COVERS_DIR)
from core import catalogs
catalogs.CATALOG_DIR = d + "/catalogs"
from core import library
from importers.myimport import MyImportSource, convert

SNAP = {
    "series": [{"id": 1, "name_jp": "LIP ON MY PRINCE", "name_en": None, "publisher": "Rejet", "type_tag": None, "category": "x"},
               {"id": 2, "name_jp": "DIABOLIK LOVERS", "name_en": "DIABOLIK LOVERS", "publisher": "Rejet", "type_tag": None, "category": "y"}],
    "cds": [
        {"id": 1, "series_id": 1, "ext_id": "rejet:1", "title_jp": "LIP ON MY PRINCE VOL.8 ツバキ CV.吉野裕行", "title_en": None,
         "release_date": "2016-03-23", "date_quality": "official", "kind": "cd", "official_series": "LIP ON MY PRINCE",
         "cover_path": None, "link": None, "source_url": "https://rejet.jp/works/?cat=37", "notes": None, "flags": ""},
        {"id": 2, "series_id": 2, "ext_id": "dl:s1", "title_jp": "ドS吸血CD・逆巻アヤト", "title_en": "DIABOLIK LOVERS Do-S Kyuuketsu",
         "release_date": "2011-12-21", "date_quality": "inferred", "kind": "tokuten", "tokuten_of": "Do-S Kyuuketsu Vol.1",
         "official_series": None, "cover_path": "covers/../../secret.png", "link": "javascript:alert(1)", "source_url": None,
         "notes": None, "flags": "no_cover"}],
    "tracks": [{"id": 1, "cd_id": 2, "title_en": "Track 1", "title_jp": "トラック1", "cv": "x",
                "audio_url": "https://soundcloud.com/a", "post_url": "https://x.tumblr.com/post/1"}],
    "user_cds": [{"cd_id": 1, "status": "owned", "have_audio": None, "notes": None},
                 {"cd_id": 2, "status": "wanted", "have_audio": 1, "notes": None}],
}

def test_convert_and_import():
    data = convert(SNAP, d)
    a, b = data["records"]["rejet:1"], data["records"]["dl:s1"]
    assert a["owned_hint"] and a["voice_actors"][0]["name"] == "吉野裕行" and a["series"] == "LIP ON MY PRINCE"
    assert b["cd_type"] == "Bonus CD" and b["tags"] == ["Wanted"] and "Do-S Kyuuketsu Vol.1" in b["synopsis"]
    assert "inferred" in b["synopsis"] and b["tracks"][0]["title"] == "トラック1"
    assert [l["url"] for l in b["links"]] == ["https://x.tumblr.com/post/1"]      # javascript: link and audio dropped
    assert "cover_file" not in b                                                 # path outside the folder ignored
    with open(d + "/cds.json", "w", encoding="utf-8") as f:
        json.dump(SNAP, f)
    src = MyImportSource()
    assert src.search("吉野")["releases"][0]["source_id"] == "rejet:1"
    pid = library.make_preview(None, [src._out(src.catalog().get("rejet:1"))])["preview_id"]
    job = library.start_import(pid)
    for _ in range(50):
        if job["state"] == "done":
            break
        time.sleep(0.05)
    assert db.get_cd(job["results"][0]["id"])["owned"] is True

if __name__ == "__main__":
    test_convert_and_import(); print("OK")
