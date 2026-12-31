"""Build data/JSONS/dlsite_genres.json: DLsite genre id -> {"jp", "en"}.

DLsite's genre list pages are the same in both languages and keyed by one id, so the
Japanese and English names are paired by that id. Run again to pick up new genres.

    python tools/build_dlsite_genres.py
"""
import json, os, re, sys, time

import requests

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "data", "JSONS", "dlsite_genres.json")
FLOORS = ("girls", "girls-drama", "maniax", "home")     # girls first: its names win if floors disagree
LINK = re.compile(r'/genre/(\d+)[/"][^>]*>\s*([^<]+?)\s*<')


def names(floor, locale):
    r = requests.get(f"https://www.dlsite.com/{floor}/genre/list",
                     cookies={"adultchecked": "1", "locale": locale},
                     headers={"User-Agent": "Mozilla/5.0"}, timeout=30)
    r.raise_for_status()
    return dict(LINK.findall(r.text))


def main():
    out = {}
    for floor in FLOORS:
        for lang, locale in (("jp", "ja-jp"), ("en", "en-us")):
            for gid, name in names(floor, locale).items():
                if out.setdefault(gid, {}).setdefault(lang, name) != name:
                    print(f"  {floor}: genre {gid} is {name!r} here but {out[gid][lang]!r} elsewhere (kept the latter)")
            time.sleep(0.5)
    out = {k: out[k] for k in sorted(out)}
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=0)
    both = sum(1 for v in out.values() if "jp" in v and "en" in v)
    print(f"{len(out)} genres ({both} with both languages) -> {OUT}")


if __name__ == "__main__":
    sys.exit(main())
