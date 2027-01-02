"""The single-file Otome CD Shelf backup can be imported by the full app (core/shelf_import.py)."""
import base64
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))
from core import db, library, listening, shelf_import  # noqa: E402
from scanning import maintenance  # noqa: E402


def png_data_url():
    return "data:image/png;base64," + base64.b64encode(b"\x89PNG\r\n\x1a\n" + b"x" * 200).decode()


def shelf_backup(**kw):
    cd = {
        "id": "shelf-1", "title": "Moonlit Serenade", "altTitle": "月夜のセレナーデ",
        "release": "2024-05-03", "releaseNote": "CD ver.", "label": "Aura",
        "series": "月夜のセレナーデ", "seriesRomaji": "Moonlit Serenade",
        "cast": [{"en": "Satou Takuya", "ja": "佐藤拓也"}],
        "scenario": ["A Writer", "B Writer"], "illustrator": "Teita",
        "category": "Situation CD [SFW]", "cover": "https://example.test/cover.jpg",
        "pn": "ABC-123", "jan": "4900000000000", "synopsis": "A story.",
        "tracks": [{"t": "Track 1", "d": "4:02"}, {"t": "Track 2", "d": ""}],
        "bonuses": ["Animate: Bonus A", "Bonus B"], "url": "https://example.test/cd",
        "tags": ["Cozy"], "owned": True, "fav": True, "rating": 4, "notes": "my note",
        "sourceType": "CD RIP", "listen": "listened",
        "listenLog": [{"s": "listened", "t": 1700000000000}],
        "coverData": png_data_url(),
    }
    cd.update(kw)
    return {"app": "otome-cd-shelf", "version": 1, "cds": [cd]}


@pytest.fixture(autouse=True)
def clean_library():
    con = db.db()
    for table in ("cds",):
        con.execute(f"DELETE FROM {table}")
    con.commit()
    listening._con()
    for table in ("listens", "listen_state"):
        db.db().execute(f"DELETE FROM {table}")
    db.db().commit()
    os.makedirs(db.COVERS_DIR, exist_ok=True)
    yield


def test_the_shelf_shape_is_translated_field_by_field():
    rec = shelf_import.to_backup(shelf_backup())["cds"][0]
    assert rec["title"] == "Moonlit Serenade"
    assert rec["title_jp"] == "月夜のセレナーデ"
    assert rec["release_date"] == "2024-05-03"
    assert rec["series"] == "Moonlit Serenade"
    assert rec["series_jp"] == "月夜のセレナーデ"
    assert rec["cd_type"] == "Situation CD" and rec["audience"] == "All-Ages"
    assert rec["catalog_no"] == "ABC-123" and rec["jan"] == "4900000000000"
    assert rec["voice_actors"] == [{"name": "Satou Takuya", "name_jp": "佐藤拓也"}]
    assert rec["tracks"] == [{"no": 1, "title": "Track 1", "duration": "4:02"},
                             {"no": 2, "title": "Track 2", "duration": None}]
    assert rec["bonuses"] == [{"store": "Animate", "items": ["Bonus A"]},
                              {"store": "", "items": ["Bonus B"]}]
    assert rec["tags"] == ["Cozy"] and rec["formats"] == ["CD"]
    assert rec["owned"] is True and rec["favorite"] is True and rec["rating"] == 4
    assert rec["source"] == "otome-shelf" and rec["source_id"] == "shelf-1"


@pytest.mark.parametrize("title, alt, want_title, want_jp, want_romaji", [
    ("Moonlit Serenade", "月夜のセレナーデ", "Moonlit Serenade", "月夜のセレナーデ", None),
    ("月夜のセレナーデ", "Moonlit Serenade", "Moonlit Serenade", "月夜のセレナーデ", "Moonlit Serenade"),
    ("月夜のセレナーデ", "", "月夜のセレナーデ", "月夜のセレナーデ", None),
])
def test_a_japanese_title_keeps_both_spellings(title, alt, want_title, want_jp, want_romaji):
    rec = shelf_import.to_backup(shelf_backup(title=title, altTitle=alt))["cds"][0]
    assert rec["title"] == want_title
    assert rec["title_jp"] == want_jp
    assert rec.get("title_romaji") == want_romaji


def test_bl_and_adult_categories_become_tags_and_audience():
    rec = shelf_import.to_backup(shelf_backup(category="Situation CD [R18] [BL]"))["cds"][0]
    assert rec["cd_type"] == "Situation CD"
    assert rec["audience"] == "Adult"
    assert "BL" in rec["tags"]


@pytest.mark.parametrize("state, status", [
    ("listened", "finished"), ("listening", "progress"), ("paused", "progress"), ("relistening", "progress"),
])
def test_shelf_listening_becomes_a_full_app_state(state, status):
    backup = shelf_backup(listen=state, listenLog=[{"s": state, "t": 1700000000000}])
    maintenance.import_library(backup)
    cd_id = db.db().execute("SELECT id FROM cds").fetchone()[0]
    assert listening.all_states()[cd_id]["status"] == status


def test_import_adds_the_cd_and_writes_the_embedded_cover():
    r = maintenance.import_library(shelf_backup())
    assert r == {"added": 1, "updated": 0, "skipped": 0}
    cd = db.list_cds()[0]
    assert cd["title"] == "Moonlit Serenade" and cd["title_jp"] == "月夜のセレナーデ"
    assert cd["voice_actors"][0]["name"] == "Satou Takuya"
    assert cd["voice_actors"][0]["name_jp"] == "佐藤拓也"
    assert cd["tracks"][0]["title"] == "Track 1" and cd["tracks"][0]["duration"] == "4:02"
    assert cd["bonuses"][0] == {"store": "Animate", "items": ["Bonus A"]}
    assert cd["tags"] == ["Cozy"] and cd["owned"] and cd["favorite"] and cd["rating"] == 4
    assert cd["notes"] == "my note" and cd["formats"] == ["CD"]
    assert cd["cover_path"] and os.path.isfile(os.path.join(db.COVERS_DIR, cd["cover_path"]))
    assert cd["source"] == "otome-shelf" and "Otome CD Shelf" in library.SOURCE_NAMES.values()


def test_importing_twice_skips_and_overwrite_keeps_the_original_source():
    maintenance.import_library(shelf_backup())
    assert maintenance.import_library(shelf_backup())["skipped"] == 1

    old = db.insert_cd({"title": "Another title", "catalog_no": "CAT-2", "source": "rukoji", "source_id": "99"})
    r = maintenance.import_library(shelf_backup(id="shelf-2", title="Different title", altTitle="",
                                               pn="CAT-2", cover="", coverData=""), replace=True)
    assert r["updated"] == 1
    assert db.get_cd(old)["source"] == "rukoji"


def test_export_with_covers_embeds_the_cover_file():
    cd_id = db.insert_cd({"title": "With cover", "cover_path": "one.png"})
    with open(os.path.join(db.COVERS_DIR, "one.png"), "wb") as f:
        f.write(b"\x89PNG\r\n\x1a\n" + b"x" * 100)
    plain = maintenance.export_library()["cds"][0]
    assert "cover_data" not in plain
    exported = next(c for c in maintenance.export_library(include_covers=True)["cds"] if c["id"] == cd_id)
    assert exported["cover_data"].startswith("data:image/png;base64,")
    assert shelf_import.cover_data_url("one.png").startswith("data:image/png;base64,")


def test_a_shelf_backup_without_titles_is_not_taken_for_a_library_export():
    assert shelf_import.is_shelf({"app": "otome-cd-shelf", "cds": []})
    assert not shelf_import.is_shelf({"app": "otome-cd", "cds": [{"title": "x", "voice_actors": []}]})
    assert shelf_import.to_backup({"app": "otome-cd-shelf", "cds": [{"id": "x"}]})["cds"] == []
