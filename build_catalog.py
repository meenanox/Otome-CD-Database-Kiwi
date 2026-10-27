"""Build a local catalog of a source's CDs (data/catalogs/<source>.json).

    python build_catalog.py                     all catalogs: hibiki (from your file), rejet, otomex, pokedora
    python build_catalog.py otomex              list pages + series + gaps (~30–60 min)
    python build_catalog.py otomex --details    also every CD page: characters, illustrator (hours)
    python build_catalog.py otomex --fresh      start over instead of resuming

Safe to stop with Ctrl+C or by closing the window — run it again to resume.
Once built, searching and importing from that source no longer needs the web
(except for downloading covers).
"""
import argparse
import sys
import time

import catalogs
from importers import SOURCES

CATALOG_ORDER = ["hibiki", "rejet", "otomex", "pokedora"]      # quickest first


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("source", nargs="?", default="all",
                    choices=["all"] + CATALOG_ORDER)
    ap.add_argument("--details", action="store_true", help="also read every CD page (slow)")
    ap.add_argument("--fresh", action="store_true", help="ignore the saved progress and start over")
    args = ap.parse_args()
    status = 0
    for key in (CATALOG_ORDER if args.source == "all" else [args.source]):
        status = build_one(SOURCES[key], args) or status
        if status == 1:
            break
    return status


def build_one(src, args):
    cat = catalogs.Catalog(src.key) if args.fresh else catalogs.Catalog.open_for_build(src.key)
    print(f"\n  Building the {src.name} catalog → {catalogs.path_for(src.key)}")
    if cat.records:
        print(f"  Resuming: {len(cat.records)} CDs already saved.")
    print("  Ctrl+C stops safely; run again to continue.\n")
    started, last = time.time(), [""]

    def log(phase, done, total, msg):
        line = f"  [{phase:8}] {done}/{total}  {msg}" if total else f"  [{phase:8}] {msg}"
        if line != last[0]:
            print(line[:150], flush=True)
            last[0] = line

    try:
        src.build_catalog(cat, details=args.details, log=log)
    except KeyboardInterrupt:
        cat.save()
        print(f"\n  Stopped. {len(cat.records)} CDs saved so far — run again to resume.")
        return 1
    except Exception as e:      # one site failing shouldn't stop the others
        cat.save()
        print(f"\n  {src.name} failed: {e}\n  {len(cat.records)} CDs saved; run again later to resume.")
        return 2
    s = cat.summary()
    print(f"\n  {src.name}: done in {int((time.time() - started) / 60)} min — {s['records']} CDs, "
          f"{s['series']} series, {s['with_cover']} with covers.  Tags: {s['tags']}")
    return 0

if __name__ == "__main__":
    sys.exit(main())
