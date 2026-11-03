"""Build a local catalog of a source's CDs (data/catalogs/<source>.json).

    python tools/build_catalog.py                     all catalogs: hibiki (from your file), stellaplayer, rejet, otomex
    python tools/build_catalog.py stellaplayer        from JSONS/stellaplayer_all_cds.json (downloads it first if missing)
    python tools/build_catalog.py otomex              list pages + series + every CD page (hours)
    python tools/build_catalog.py otomex --fresh      start over instead of resuming
    python tools/build_catalog.py names               only the voice actor name list (rukoji.com/va/)

Safe to stop with Ctrl+C or by closing the window — run it again to resume.
Once built, searching and importing from that source no longer needs the web
(except for downloading covers).
"""
import argparse
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))     # app modules live one folder up

from core import catalogs
from importers import SOURCES

CATALOG_ORDER = ["hibiki", "stellaplayer", "rejet", "otomex"]      # quickest first


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("source", nargs="?", default="all",
                    choices=["all", "names"] + CATALOG_ORDER)
    ap.add_argument("--details", action="store_true", help="also read every CD page (slow)")
    ap.add_argument("--fresh", action="store_true", help="read the whole site again from the start (CDs already saved are kept)")
    ap.add_argument("--offline", action="store_true", help="rejet: only load the offline copies in JSONS/ (rejet_works_catalog.json, rejet_unshared_catalog.json), no web")
    args = ap.parse_args()
    status = 0
    if args.source in ("all", "names"):
        status = build_names()
        if args.source == "names":
            return status
    for key in (CATALOG_ORDER if args.source == "all" else [args.source]):
        status = build_one(SOURCES[key], args) or status
        if status == 1:
            break
    return status


def build_names():
    """Voice actor names and aliases, used to match the same person across sources."""
    from core import va_names
    print(f"\n  Voice actor names → {va_names.path()}")
    try:
        va_names.build(log=lambda msg: print("  " + msg))
        return 0
    except Exception as e:      # not needed for the catalogs, so carry on
        print(f"  Couldn't download the voice actor list: {e}")
        return 2


def build_one(src, args):
    cat = catalogs.Catalog.open_for_build(src.key, fresh=args.fresh)     # never wipes saved CDs
    print(f"\n  Building the {src.name} catalog → {catalogs.location(src.key)}")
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
        if args.offline and src.key == "rejet":
            src.build_catalog(cat, details=args.details, log=log, offline=True)
        else:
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
