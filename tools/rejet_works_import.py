"""Turn a Rejet series tracker's catalog_data.js (window.REJET_CATALOG = {...}) into
JSONS/rejet_works_catalog.json, the offline copy of rejet.jp/works that the REJET catalog
is seeded from (covers, blurbs, prices, official sites).

Usage: python tools/rejet_works_import.py <catalog_data.js> [out.json]
"""
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "JSONS", "rejet_works_catalog.json")


def read_js(text):
    """The object literal assigned in the .js file (it is plain JSON)."""
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end < start:
        raise ValueError("No catalog object in the file.")
    data = json.loads(text[start:end + 1])
    if not isinstance(data.get("series"), dict):
        raise ValueError("The catalog has no \"series\".")
    return data


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        return 1
    with open(sys.argv[1], encoding="utf-8-sig") as f:
        data = read_js(f.read())
    out = sys.argv[2] if len(sys.argv) > 2 else OUT
    with open(out, "w", encoding="utf-8", newline="\n") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    items = sum(len(s.get("items") or []) for s in data["series"].values())
    print(f"{len(data['series'])} series, {items} works (scraped {data.get('scraped')}) → {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
