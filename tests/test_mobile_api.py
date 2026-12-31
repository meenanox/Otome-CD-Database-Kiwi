"""The calls the phone screens make (mobile/android/app/src/main/python/phone/api.py), minus live search."""
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src", "mobile", "android", "app", "src", "main", "python"))

from core import db  # noqa: E402
from phone import api, store  # noqa: E402


def call(method, **args):
    r = json.loads(api.call(method, json.dumps(args)))
    assert r["ok"], r.get("error")
    return r["data"]


def test_screens_round_trip():
    store.load_index([{"pc_id": 1, "title": "Midnight Tea Party", "series": "Tea", "catalog_no": "KDSD-00001",
                       "source": "rukoji", "source_id": "10", "cover_url": "https://example.org/c.jpg",
                       "source_url": "https://www.dlsite.com/girls/work/=/product_id/RJ01000001.html"}])
    rows = call("library")
    assert [r["title"] for r in rows] == ["Midnight Tea Party"] and rows[0]["added_here"] is False
    assert call("library", query="tea") and not call("library", query="nothing like it")
    cd_id = rows[0]["id"]

    assert call("edit", id=cd_id, fields={"rating": 4, "notes": "lovely"})["rating"] == 4
    assert call("wish", id=cd_id, on=True)["wished"] is True
    w = call("wishlist")
    assert w["items"][0]["cover_url"] == "https://example.org/c.jpg"
    assert [l["store"] for l in w["items"][0]["links"]] == ["dlsite-girls"]      # picked up from the CD's link
    assert call("library", show="wanted") and not call("library", show="owned")
    assert call("bought", id=cd_id)["owned"] is True
    assert call("wishlist")["items"] == []

    assert call("shop_add", text="RJ01000002")["added"]
    item = call("shopping_list")["items"][0]
    assert call("shop_remove", id=item["id"])["items"] == []

    p = store.pending()
    assert p["edits"][0]["fields"]["owned"][0] is True and p["wish_removes"] == [1] and p["shop_removes"]


def test_library_search_finds_every_title_spelling_and_the_label():
    store.load_index([{"pc_id": 901, "title": "夜会", "title_jp": "夜会", "title_romaji": "Yakai",
                       "title_en": "Midnight Tea", "series": "Tea", "series_jp": "ティー",
                       "series_order": 2, "label": "Lune", "catalog_no": "LUNE-1",
                       "added_at": "2026-01-02T03:04:05+00:00"}])
    for q in ("夜会", "yakai", "midnight", "lune"):
        rows = [r for r in call("library", query=q) if r["pc_id"] == 901]
        assert rows, q
    row = [r for r in call("library", query="lune") if r["pc_id"] == 901][0]
    assert row["title_romaji"] == "Yakai" and row["title_en"] == "Midnight Tea"
    assert (row["label"], row["series_order"], row["added_at"]) == ("Lune", 2, "2026-01-02T03:04:05+00:00")


class FakeSource:
    key = "dlsite-girls"

    def __init__(self):
        self.urls = []

    def fetch_url(self, url):
        self.urls.append(url)
        return {"kind": "series", "series": {"name": "Snowfall Shrine"},
                "releases": [{"source": "dlsite-girls", "source_id": f"RJ0100000{n}", "title": f"Snowfall Shrine {n}"}
                             for n in (1, 2)]}

    def series_releases(self, series_id):
        return {"name": "Clockwork"}, [{"source": "rukoji", "source_id": "77", "title": "Clockwork Butler"}]


def test_add_by_code_link_or_series(monkeypatch):
    import importers
    fake = FakeSource()
    monkeypatch.setattr(importers, "source_for_url", lambda url: fake)
    monkeypatch.setattr(importers, "get_source", lambda key: fake)
    res = call("search", source="rukoji", query="rj01000001")         # a code in the search box is a link
    assert fake.urls == ["https://www.dlsite.com/girls/work/=/product_id/RJ01000001.html"]
    assert res["title"] == "Snowfall Shrine" and [r["status"] for r in res["releases"]] == ["new", "new"]
    assert call("add_all_new")["added"] == 2
    assert [r["status"] for r in call("link", url="https://www.dlsite.com/girls/fsr/x")["releases"]] == \
        ["added_away", "added_away"]
    res = call("series", source="rukoji", id="5")
    assert res["title"] == "Clockwork" and res["releases"][0]["status"] == "new"
    assert call("add_result", i=0)["status"] == "added"


def test_mercari_pages_come_from_the_phone_browser(monkeypatch):
    from core import mercari, secondhand
    monkeypatch.setattr(mercari, "_render", mercari._render)       # put the PC's reader back afterwards
    monkeypatch.setattr(mercari, "_last", 0.0)
    cell = ('<li data-testid="item-cell"><a href="/item/m123"><img alt="Snowfall Shrine CD のサムネイル">'
            '<span data-testid="item-tile-price">¥1,200</span></a></li>')

    class Reader:
        pages = [f"<html><ul>{cell}</ul></html>", "<html>アクセスが集中しています</html>"]

        def render(self, url):
            return self.pages.pop(0)

    api.set_renderer(Reader())
    items = secondhand.parse_mercari(mercari.render_html("https://jp.mercari.com/search?keyword=x"))
    assert [(i["title"], i["price"]) for i in items] == [("Snowfall Shrine CD", 1200)]
    monkeypatch.setattr(mercari, "_last", 0.0)
    try:
        mercari.render_html("https://jp.mercari.com/search?keyword=y", ValueError)
        raise AssertionError("a challenge page should pause Mercari")
    except ValueError as e:
        assert "pausing" in str(e)
    finally:
        mercari._blocked_until = 0.0


def test_mercari_prices_abroad_are_refused_not_misread():
    nz = ('<li data-testid="item-cell"><span data-testid="item-tile-price" class="x"><span class="y">'
          '<span class="a">NZ$</span><span class="b">23.90</span></span></span></li>')
    yen = '<span data-testid="item-tile-price"><span><span>¥</span><span>2,300</span></span></span>'
    assert api.foreign_currency(nz) == "NZ$"
    assert api.foreign_currency(yen) is None
    assert api.foreign_currency("<html>no results</html>") is None


def test_errors_come_back_as_messages():
    r = json.loads(api.call("cd", json.dumps({"id": 999999})))
    assert r == {"ok": False, "error": "That CD isn't on the phone any more", "kind": "ValueError", "ms": r["ms"]}
    assert json.loads(api.call("no_such_call"))["error"] == "Unknown call no_such_call"
    assert db.get_cd(999999) is None


def test_pc_command_calls_forward_to_the_pc(monkeypatch):
    from phone import pc as pcmod
    seen = []

    def fake(path, body=None, timeout=None):
        seen.append((path, body))
        return {"ok": True}

    monkeypatch.setattr(pcmod, "call", fake)
    assert call("pc_tasks") == {"ok": True}
    assert call("pc_task_cds") == {"ok": True}
    assert call("pc_task_start", pc_id=12, task="translate") == {"ok": True}
    assert call("pc_task_cancel", id="abc") == {"ok": True}
    assert seen == [("/mobile/tasks", None), ("/mobile/tasks/cds", None),
                    ("/mobile/tasks/start", {"cd_id": 12, "task": "translate"}),
                    ("/mobile/tasks/cancel", {"id": "abc"})]
