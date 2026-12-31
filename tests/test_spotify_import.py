"""Spotify album catalogues (tools/spotify_import.py)."""
import datetime, os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))
from tools import spotify_import as sp


def row(album, aid, date, total, no, title, artists, disc="1"):
    return {"album": album, "album_type": "", "release_date": date, "total_tracks": str(total), "disc": disc,
            "track_no": str(no), "title": title, "artists": artists, "duration_s": "200", "album_id": aid, "track_id": f"{aid}-{no}"}


ROWS = [
    row("Paradox Live Stage Battle \"DESIRE\"", "A", "2020-03-31", 2, 2, "Voice Drama DESIRE - Part1", "Bae"),
    row("Paradox Live Stage Battle \"DESIRE\"", "A", "2020-03-31", 2, 1, "BaNG!!!", "朱雀野アレン(CV.梶原岳人); 燕夏準(CV.村瀬歩); 他"),
    row("Paradox Live EP", "B", "2024-02-01", 3, 1, "Song", "Bae"),                    # 1 of 3 tracks
    row("Paradox Live EP", "B", "2024-02-02", 3, 2, "Song 2", "Bae"),                  # date differs
    row("Hypnotherapy Sleep", "C", "2021-01-01", 1, 1, "Relax", "Someone"),           # search noise
]


def test_albums():
    out = {a["album_id"]: a for a in sp.albums(ROWS, "paralive", recheck_ids={"A", "C"}, today=datetime.date(2026, 10, 28))}
    a, b, c = out["A"], out["B"], out["C"]
    assert a["flags"] == [] and a["cd_type"] == "Drama CD" and [t["track_no"] for t in a["tracks"]] == ["1", "2"]
    assert a["cast"] == [{"name": "梶原岳人", "name_jp": "梶原岳人", "character": "朱雀野アレン"},
                         {"name": "村瀬歩", "name_jp": "村瀬歩", "character": "燕夏準"}]
    assert b["cd_type"] == "Music" and b["release_date"] is None
    assert {"incomplete_tracklist", "mixed_dates", "bad_date", "not_in_recheck"} <= set(b["flags"])
    assert "not_this_franchise" in c["flags"]


def test_franchise_check_hypmic():
    r = [row("Buster Bros!!! Generation", "H", "2017-10-25", 1, 1, "俺が一郎",
             "Hypnosis Mic -D.R.B.- (Buster Bros!!!); ヒプノシスマイク -D.R.B- (山田一郎)")]
    a = sp.albums(r, "hypmic")[0]
    assert a["flags"] == [] and a["cd_type"] == "Music" and a["cast"] == []      # characters only, no voice actors invented


if __name__ == "__main__":
    test_albums(); test_franchise_check_hypmic(); print("OK")
