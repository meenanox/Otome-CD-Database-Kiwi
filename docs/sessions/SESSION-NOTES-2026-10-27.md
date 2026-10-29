# Otome CD database — session 1: building the starter data (27 Oct 2026)

First of two sessions on 27 Oct, done in Claude **chat** (Claude Project
"New-otome-cd-try"). Session 2 (`SESSION-2026-10-27-2.md`) built the app that
uses this data.

Project folder: `C:\Users\camcf\Downloads\CLAUDE-OTOME 1`
Repo: [meenanox/Otome-CD-Database-Kiwi](https://github.com/meenanox/Otome-CD-Database-Kiwi)

## Goal
Turn two scraped datasets into one starter database for the self-hosted
Otome / Drama CD tool.

## Inputs
- **DIABOLIK LOVERS catalogue** (2 RAR volumes): `dl_catalog.json` — 9 seasons,
  154 items, 65 grouped entities, Japanese titles, dates, cover mappings and
  455 fan-translation track refs. Also ~300 covers (`DL_Covers_for_Sirus.zip`)
  and working papers about a personal audio collection (not imported).
- **Rejet scrape** (`Rejet Catalog Scrape.rar`): 37 series, 231 entries from
  rejet.jp (title, release date, product type, official series, source URL).
  The `rejet_catalog_00-35.json` files are chunks of
  `rejet_unshared_catalog.json`; the `.ps1` is the scraper.

## Decisions
- Import **all 154** Diabolik Lovers items, including the 125 tokutens.
- Owned / wanted kept apart from catalogue facts (`user_cds` table).
- Fan-translation / audio links kept in their own `tracks` table.

## What was built
`tools/build_db.py` reads `raw/*.json` and writes `data/otome_cd.sqlite` and
`data/cds.json`.
- **383 CDs, 38 series, 455 tracks** (229 Rejet + 154 DL; 2 exact Rejet
  duplicates dropped).
- Tables: `series`, `cds`, `tracks`, `user_cds`.
- Dates in ISO form; `date_quality` = official / inferred / jiten (115 DL dates
  inferred from a parent CD or game).
- Rejet status: Need collection → wanted, Owned - unshared → owned, anything
  else → unclear.

## Where it ended up (checked 28 Oct)
| File | In the folder |
| --- | --- |
| `tools/build_db.py` | yes |
| `raw/dl_catalog.json`, `raw/rejet_unshared_catalog.json` | yes |
| `data/cds.json`, `data/otome_cd.sqlite` | yes (but `data\` is not on GitHub) |
| `Rejet Catalog Scrape.rar` | yes, in the folder root |
| Covers (71 MB zip) | **no** — no `covers\` folder yet |

Session 2 replaced the "wire up a Flask/FastAPI app" idea: the app is plain
Python, and this data comes in through the **My import file** source, which
reads `data\cds.json`. `otome_cd.sqlite` is not used by the app.

## Still open
- **Covers:** unzip the 71 MB covers zip into a `covers` folder inside the app
  folder; the import picks them up from there.
- 11 Rejet series scraped 0 entries (Dear Girl Stories, Overnightz,
  Paradise o'Whisper, 嘘月シャングリラ, etc.) — re-run the scraper.
- 10 CDs have no release date.
- No All-Ages / Adult / BL tag on any series.
- 4 Rejet rows in the wrong series (Sound Collection entries) — re-parent.
- Per-character versions of one release (e.g. FORBIDDEN STAR) are separate rows.
- Lost Eden Vol.3 Tsukinami "cover" is an HTML page — re-source it.
- Only 65 of 154 DL items have a confident cover; the rest have candidates.
- Rejet rows have no covers, cast or tracks — fill by importing the same CDs
  from rukoji / REJET / HIBIKIFORUM in the app.
