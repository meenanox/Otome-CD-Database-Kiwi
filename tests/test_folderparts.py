"""Part sub-folders (SE / no-SE versions, main story, bonus, images, scripts) stay with their work
in both Main Collection and Scan folder to add."""
import os, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))
from core import db
d = tempfile.mkdtemp()
db.DATA_DIR, db.COVERS_DIR, db.DB_PATH = d, d + "/covers", d + "/c.db"
os.makedirs(db.COVERS_DIR)
from core import collection
from scanning import folderparts
from scanning import scanner


def make(root, tree):
    for rel in tree:
        p = os.path.join(root, *rel.split("/"))
        os.makedirs(os.path.dirname(p), exist_ok=True)
        open(p, "w").close()


root = os.path.join(d, "Audio Drama")
make(root, [
    # the user's first example: main story with SE, without SE, bonus, and an image folder
    "佐渡さんはドS調教インテリやくざ/本編SE有り/01 a.wav", "佐渡さんはドS調教インテリやくざ/本編SE有り/02 b.wav",
    "佐渡さんはドS調教インテリやくざ/本編SE無し/01 a.wav", "佐渡さんはドS調教インテリやくざ/本編SE無し/02 b.wav",
    "佐渡さんはドS調教インテリやくざ/特典/x.wav", "佐渡さんはドS調教インテリやくざ/えっちなスチル/1.png",
    "佐渡さんはドS調教インテリやくざ/RJ01306223_img_main.jpg",
    # the second: a download-count bonus, illustrations, script and an "about this work" text folder
    "忠犬メンヘラSP小太郎くん/本編/TRACK1.wav", "忠犬メンヘラSP小太郎くん/本編/TRACK2.wav",
    "忠犬メンヘラSP小太郎くん/300+500DL特典/特典TRACK.wav", "忠犬メンヘラSP小太郎くん/イラスト/a.png",
    "忠犬メンヘラSP小太郎くん/台本/本編.txt", "忠犬メンヘラSP小太郎くん/作品について/about.txt",
    # format folders with SE versions
    "Honey jam/01_MP3版（SEあり）/01.mp3", "Honey jam/01_MP3版（SEあり）/02.mp3", "Honey jam/02_WAV版（SEなし）/01.wav",
    # a series folder: its volumes are separate works
    "Criminale!/Season 1/01.mp3", "Criminale!/Season 1/02.mp3", "Criminale!/Season 2/01.mp3", "Criminale!/Season 2/02.mp3",
    # a work and its Voice Box, side by side, each in mp3 and wav
    "1720448 Dotokareshi 02/DK/ドウテイカレシ02/ドウテイカレシ02_mp3/tr01.mp3",
    "1720448 Dotokareshi 02/DK/ドウテイカレシ02/ドウテイカレシ02_mp3/tr02.mp3",
    "1720448 Dotokareshi 02/DK/ドウテイカレシ02/ドウテイカレシ02_wav/tr01.wav",
    "1720448 Dotokareshi 02/DK/ドウテイカレシ02_Voice Box/ドウテイカレシ02_Voice Box_mp3/VB01.mp3",
    "1720448 Dotokareshi 02/DK/ドウテイカレシ02_Voice Box/ドウテイカレシ02_Voice Box_wav/VB01.wav",
    # but "Foo" and "Foo 2" / "Foo_Vol.3" are volumes
    "Foo series/Foo/01.mp3", "Foo series/Foo/02.mp3", "Foo series/Foo 2/01.mp3", "Foo series/Foo 2/02.mp3",
    "Foo series/Foo_Vol.3/01.mp3", "Foo series/Foo_Vol.3/02.mp3",
])

SADO, KOTA, HONEY = (os.path.join(root, n) for n in ("佐渡さんはドS調教インテリやくざ", "忠犬メンヘラSP小太郎くん", "Honey jam"))
SEASONS = {os.path.join(root, "Criminale!", f"Season {i}") for i in (1, 2)}
DK = os.path.join(root, "1720448 Dotokareshi 02", "DK")
SEASONS |= {os.path.join(root, "Foo series", n) for n in ("Foo", "Foo 2", "Foo_Vol.3")}

works = {p for p, _ in collection.walk_works(root, set())}
assert works == {SADO, KOTA, HONEY, DK} | SEASONS, sorted(os.path.relpath(w, root) for w in works)

items = {i["path"]: i for i in scanner.walk(root)}
assert set(items) == {SADO, KOTA, HONEY, DK} | SEASONS, sorted(os.path.relpath(w, root) for w in items)
# the track list comes from the main story, with SE, not the no-SE copy or the bonus
assert [os.path.relpath(t, SADO) for t in items[SADO]["audio"]] == [os.path.join("本編SE有り", "01 a.wav"),
                                                                    os.path.join("本編SE有り", "02 b.wav")]
assert [os.path.basename(t) for t in items[KOTA]["audio"]] == ["TRACK1.wav", "TRACK2.wav"]
assert len(items[HONEY]["audio"]) == 2
# the main story's tracks, not the Voice Box's
assert [os.path.basename(t) for t in items[DK]["audio"]] == ["tr01.mp3", "tr02.mp3", "tr01.wav"]
assert folderparts.one_work(["X", "X_Voice Box", "特典"]) and folderparts.one_work(["X", "X - おまけボイス集"])
for names in (["X", "X 2"], ["X", "X_Vol.2"], ["X", "X_後編"], ["X", "X II"], ["X", "Y_Voice Box"], ["X", "X2"]):
    assert not folderparts.one_work(names), names

for name in ("本編SE有り", "SEなし", "noSE", "効果音なし", "水音なし", "特典", "DL特典", "おまけ", "omake",
             "キャストトーク", "えっちなスチル", "台本", "作品について", "img", "Disc 1", "wav", "__MACOSX"):
    assert folderparts.is_part(name, numbered=False), name
for name in ("Season 2", "Criminale!", "Vol.4 唯斗", "Kyuuketsu Darling case.1", "Rose", "1 Criminale! X"):
    assert not folderparts.is_part(name, numbered=False), name
assert folderparts.is_part("20_リリース") and not folderparts.is_part("20_リリース", numbered=False)

# ---- repairing a library the old scan split up
from scanning import maintenance
from audio import transcribe
transcribe.TRANSCRIPTS_DIR = os.path.join(d, "transcripts")
collection.save_settings(directories=[root])
make(root, ["特典まとめ/09 黒の王 全巻購入特典/01.wav"])      # a loose bonus folder in the collection root
sub = lambda n: os.path.join(SADO, n)
split = lambda n, **kw: db.insert_cd({"title": n, "audio_dir": sub(n), "source": "folder", "owned": True,
                                     "source_id": "佐渡さんはドS調教インテリやくざ/" + n, "voice_actors": [], "tags": ["Folder import"], **kw})
se, nose, still = split("本編SE有り"), split("本編SE無し", rating=4, notes="best one"), split("えっちなスチル")
loose = db.insert_cd({"title": "09 黒の王 全巻購入特典", "audio_dir": os.path.join(root, "特典まとめ", "09 黒の王 全巻購入特典"),
                      "source": "folder", "source_id": "x", "voice_actors": [], "tags": []})
matched = db.insert_cd({"title": "Honey jam 04", "audio_dir": os.path.join(HONEY, "01_MP3版（SEあり）"), "source": "otomex",
                        "source_id": "1050", "voice_actors": [], "tags": []})
stored = os.path.join(transcribe.TRANSCRIPTS_DIR, transcribe._dir_key(sub("本編SE無し")))
os.makedirs(stored)
open(os.path.join(stored, "01 a.srt"), "w").close()

pv = maintenance.split_works(True)
assert pv["works"] == 1 and pv["cds_removed"] == 2, pv
assert db.get_cd(nose) and db.get_cd(still)                  # a preview changes nothing
maintenance.split_works(False)
kept = db.get_cd(se)
assert kept["audio_dir"] == os.path.abspath(SADO) and kept["title"] == "佐渡さんはドS調教インテリやくざ"
assert kept["source_id"] == "佐渡さんはドS調教インテリやくざ" and kept["rating"] == 4 and kept["notes"] == "best one"
assert db.get_cd(nose) is None and db.get_cd(still) is None
# untouched: the loose bonus in the root, and a CD matched to a catalog
assert db.get_cd(loose)["audio_dir"].endswith("09 黒の王 全巻購入特典")
assert db.get_cd(matched)["audio_dir"].endswith("01_MP3版（SEあり）")
# a transcript kept in data/transcripts follows the work, and the scan now sees it
moved = os.path.join(transcribe.TRANSCRIPTS_DIR, transcribe._dir_key(os.path.abspath(SADO)), "本編SE無し", "01 a.srt")
assert os.path.isfile(moved) and not os.path.exists(stored)
assert maintenance.split_works(True)["works"] == 0
# and a rescan doesn't add the work again
assert os.path.normcase(os.path.abspath(SADO)) in collection.known_dirs()
print("ok")
