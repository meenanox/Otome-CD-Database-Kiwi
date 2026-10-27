# Otome CD Collection

A self-hosted database for otome / situation / BL drama CDs. Runs locally in your
browser, stores everything on your PC, and imports releases from online
repositories: rukoji.com, TEAM Entertainment (team-e.co.jp), the closed otomex.net
catalogue, pokedora (ポケドラ), REJET's works list, HIBIKIFORUM (from your own
scraped JSON file) and DLsite's women's floors (DLsite Girls and がるまに).

## Start

1. Install Python 3.10+ (tick **Add python.exe to PATH**).
2. Double-click **run.bat**. The first run installs `requests` and `beautifulsoup4`.
   (Manual: `pip install -r requirements.txt` then `python app.py`.)
3. Your browser opens at `http://127.0.0.1:8765/`. If that port is busy
   (e.g. Anki uses 8765), the next free port is picked and printed.

Options: `python app.py --port 8770 --no-browser`

## Adding CDs (+ Add CD)

| Tab | What it does |
| --- | --- |
| **By series** | Search a series name across all sources (or pick one), choose the series, and see every release. Each one is compared with your library first. |
| **From a link** | Paste a release link (rukoji `/posts/...`, TEAM `team-e.co.jp/kdsd-00881/`) for one CD, or a series link (rukoji `/tag/...`, TEAM `/titlelist/...`) for the whole series. |
| **Manual entry** | Type a CD in by hand (cover upload or URL, voice actors, tracklist). |
| **Sources** | Which repositories are connected, and **Import whole archive** for otomex.net. |

Every release in a preview gets a status:

- **New** — not in your library; selected by default.
- **In library** — already there and identical; unselected.
- **Updates available** — matched (by source entry, catalogue number or title) but
  some fields differ. Click it to see the differences. Importing updates the
  source fields only; **owned, formats, rating and notes are never overwritten.**

Inside a CD, **Compare with source** re-checks that CD against its rukoji entry.

## Browsing

- Search matches title, Japanese title, VA (romaji or Japanese), label, series,
  catalogue number, scenario writer, illustrator, notes.
- Filters: label, series, voice actor, type (tags: All-Ages / Adult / BL), owned.
- Sort by title, release, series order, recently added, rating. Group by series,
  label, voice actor, year or type. Grid or list view.
- In a CD: toggle **In my collection**, mark **CD** / **WEB RIP**, rate, add notes,
  click label/series/tag/VA to filter, **Translate** machine-translates the
  Japanese title, tracklist and story (cached after the first time). The ⚙
  next to it picks how: a web service (Auto, Google, MyMemory, or DeepL with
  your own free API key) or a **local LLM** — LM Studio, Ollama, KoboldCpp,
  Jan, text-generation-webui or any OpenAI-compatible server. Start the
  server, pick a model from the list, press Translate.

## Where data lives

```
data/collection.db   all CDs, voice actors, tags
data/covers/         downloaded / uploaded cover images
```
Back up those two and you've backed up your library.

## How the rukoji importer works

rukoji.com is WordPress, so the importer uses its JSON API
(`/wp-json/wp/v2/tags`, `/posts?tags=<series id>`) rather than scraping pages.
Series, label, VA, scenario and illustrator come from rukoji's tags (VA tag
descriptions give the Japanese names), the content tag (All-Ages / Adult / BL)
from its categories, and the CD Info / tracklist / bonuses / links / story are
parsed from each entry by `importers/rukoji.py`.

## How the TEAM Entertainment importer works

team-e.co.jp has no data feed, so `importers/team_e.py` reads the HTML:
`/titlelist/` for the series list, `/titlelist/<series>/` for its discography,
and each release page for date, cover, catalogue number, characters + voice
actors (`バルト（CV.小野友樹）`, romaji from the artist link), staff, story,
store bonuses and tracklist. Pages are fetched one at a time with a short pause,
so a series takes a few seconds. Music-only releases on a series page (theme
song albums etc.) are shown but left unticked.

Voice actors are matched across sources by their Japanese name, so
"Kimura Ryohei" (TEAM) and "Kimura Ryouhei" (rukoji) become one person.

## How the DLsite importer works

Two sources, searched live: **DLsite Girls** (`/girls/`, doujin voice works,
`RJ…`) and **DLsite がるまに** (`/girls-drama/`, commercial drama / situation
CDs as downloads, `BJ…`). `importers/dlsite.py` uses the same JSON calls the
site's own pages make: `/fsr/ajax/` for search and series (only audio works,
so manga and games never show up), `/product/info/ajax` for series (title id,
volume), age rating and BL flag, then each work page for date, circle/brand,
voice actors, scenario, illustrator, genres, cover, story and tracklist.
Tracklists come from DLsite's own track block when there is one, otherwise
from the description text (`Track1(08:14)`, `◆トラックリスト` sections), so a
few works whose tracklist is only an image come in without one.

Paste a work link (`…/work/=/product_id/RJ….html`) or a series link
(`…/fsr/=/title_id/TITLE…/`) under **From a link**. English editions are
separate series on DLsite and are marked "(English edition)".

## Local catalogs (otomex, pokedora, REJET)

Three sources are scraped **once** into files on your PC and then searched
offline, so imports from them are instant:

| Catalog | File | What's read | Kept |
| --- | --- | --- | --- |
| otomex.net | `data/catalogs/otomex.json` | archived list pages 乙女向け / BL / 女性向け, series pages, gaps | all ~3,100 CDs |
| pokedora | `data/catalogs/pokedora.json` | every product page (live site, or the Wayback copy while it's in maintenance) | BLCD, シチュエーションCD, 配信限定シチュエーション, 女性向けドラマCD — single tracks, music and other genres skipped |
| REJET | `data/catalogs/rejet.json` | every series on rejet.jp/works (Wayback copy while /works is down) | CD and 配信 releases — games, DVDs, books skipped |

Build them with **build_catalog.bat** (all three; or `build_catalog.bat otomex`
for one) or **Add CD → Sources → Build all catalogs**. Builds save after every
page: stop any time and run again to resume. Rough times: REJET minutes,
otomex 30–60 min, pokedora several hours (it has many product pages).
`build_catalog.bat otomex --details` additionally reads every otomex CD page for
character names and illustrators.

Covers aren't downloaded while building — only when you import a CD. Missing or
placeholder covers ("no image" pictures, or the same picture showing up for
several different CDs) are left blank so you can add your own with
**Change cover**.

### HIBIKIFORUM from a scraped file

Put `hibikiforum_all_cds.json` (shape `{"source", "scraped_at", "cds": [...]}`)
in the app folder or in `data\catalogs\`. The app converts it automatically
into `data\catalogs\hibiki.json` the first time you search, and again whenever
you drop in a newer file. Tags: BLCD → BL, Situation CD → Otome, R-18 → Adult;
series are rebuilt from the wiki's Prev CD / Next CD links. Only the
`_all_cds` file is needed — `hibikiforum_cds.json` is a subset of it.

### Your own import file (otome-cd-import.zip)

The snapshot from `otome-cd-import.zip` (`data\cds.json`, also accepted in
`data\imports\`) shows up as the **My import file** source: a searchable
reference catalog of its Rejet works and DIABOLIK LOVERS items. Nothing enters
your library until you import it. Store-bonus discs are typed **Bonus CD**,
CDs you marked wanted get a **Wanted** tag, owned ones switch on
"In my collection" when imported, and "have audio" is ignored. Covers are used
only if the image exists under the app folder (`covers\…`). `tools\build_db.py`
from the zip only rebuilds that snapshot and never touches `collection.db`.

Rebuild the snapshot (after changing anything in `raw\`) with:

```
python tools\build_db.py raw raw\dl_catalog.json data data\catalogs\hibiki.json
```

It also writes `data\import_report.md`, which lists every row a check flagged.
The scraped data isn't trusted as-is:

- **Rejet scrape** (`raw\rejet_unshared_catalog.json`, checks in
  `tools\rejet_validate.py`): a CD found under several series searches appears
  once, in its official series, and its owned / wanted status becomes *unclear*
  when the listings disagree or it was found under another series. Singles,
  albums, OSTs and BEST discs are typed **Music**. "Tokutens only" series keep
  their Wanted mark, but their rows are regular releases, not Bonus CDs. Each row
  is compared with HIBIKIFORUM: matching pages add their link, type and cast (when
  the cast agrees), a different date is noted (the official date is kept), and
  series the scrape found empty are filled from it.
- **Spotify catalogues** (`raw\spotify\hypmic.csv`, `paralive.csv`, optional
  `*_recheck.csv`; checks in `tools\spotify_import.py`): one CD per Spotify
  release, tagged **All-Ages**. Releases with a Drama Track / Voice Drama part
  are typed Drama CD, the rest Music. Every release is checked for being part of
  the franchise, a complete tracklist, a single plausible release date, and
  presence in the recheck (missing ones are kept with a note).

## otomex.net through the Wayback Machine

otomex.net (closed) listed ~2,000 drama CDs from 2011–2015. `importers/otomex.py`
reads the archived pages from web.archive.org:

- **By series** searches otomex's series index (all sources are searched together).
- **From a link** accepts `otomex.net/cd/1050`, `otomex.net/cd/series/176`, or the
  same pages as `web.archive.org/web/…` links.
- **Sources → Import whole archive** walks every archived CD page in the
  background (about 15 pages a minute so archive.org doesn't block you, so
  roughly 2–3 hours). A badge in the header shows progress; you can stop it,
  and starting again skips what's already imported.

Each CD is categorised with otomex's own genre: 乙女向け → **Otome**,
BL → **BL**, 女性向け → **Women's**, plus **Adult** when the page marks it
18歳以上推奨. Its ジャンル line decides **Situation CD** vs **Drama CD** and is kept
as the description. Series, maker (→ label), illustrator, cast with characters,
release date and the Amazon cover come along too.

### When the same CD is on more than one site

A CD is matched across sites by catalogue number or Japanese title. If it's
already in your library from another site, an import only **fills in missing
details** (shown as "Adds details") and adds the other site's page as a link —
titles, voice actor spellings and other existing data are kept.

## Adding another source

Subclass `Source` in `importers/base.py`, implement `search`, `series_releases`
and/or `fetch_url` returning records in the documented shape, and register it in
`importers/__init__.py`. The comparison and import pipeline (`library.py`) works
for every source automatically.

## Troubleshooting

- **"Couldn't reach rukoji.com"** — check your connection; the site may be down.
- **Wayback Machine slow or refusing** — archive.org rate-limits busy clients; the
  importer waits and retries. If it keeps failing, try again later.
- **Covers missing** — the import still succeeds; use *Change cover* (hover the
  cover in the CD view) to upload one.
- **Parser tests** — run any of `tests/test_*.py` (rukoji, TEAM, otomex, otomex catalog,
  pokedora, REJET)
  check the parsers against saved sample pages. If a site changes its layout,
  these are the files to update.
