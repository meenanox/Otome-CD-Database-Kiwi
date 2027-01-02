# Otome CD Shelf ↔ Otome CD Collection library compatibility

## Why this exists

People who started with the single-file **Otome CD Shelf** app keep their CDs in a browser
backup file (`app: "otome-cd-shelf"`). People on the full Python / `.exe` app keep them in a
full-app export (`app: "otome-cd"`). Today the two Import buttons only read their own file, so
moving a library means retyping or losing fields.

The request (2027-01-02): let a library move **both ways**, carrying everything the two apps can
represent. This is a migration aid, not a new storage format.

## What success looks like

- In the full app, **Maintenance → Move the library (JSON) → Import JSON** reads an Otome CD Shelf
  backup as well as its own export. Matching CDs are skipped unless *Overwrite existing* is ticked.
- In the HTML app, **⚙ → Restore** reads a full-app export as well as its own backup. Restore
  keeps its current behaviour: it replaces the browser collection.
- Titles (romaji + Japanese), series, cast, tracks, bonuses, tags, catalogue numbers, synopsis,
  owned/favourite/rating/notes, listening status, source page and covers survive the move.
- Anything that has no equivalent is listed below; the import never fails the whole file because
  one field is missing.
- The HTML app stays a single file with no server or build step.

## Approaches considered

1. **Convert inside the existing import paths** (chosen). Auto-detect the other app's `app` value.
   One click in each direction, no new file type. The full app additionally gets an *Export for
   Otome CD Shelf* button because its normal JSON export deliberately leaves covers in
   `data/covers`.
2. **A third shared "transfer" format.** Cleaner on paper, but every user would export again and
   both apps would still need converters. Rejected.
3. **One direction only.** Rejected: the user asked for both.

## Field mapping

### Shelf → full app (`otome-cd-shelf` → `otome-cd`)

| Otome CD Shelf | Otome CD Collection |
| --- | --- |
| `title` | `title`; when the shelf title is Japanese and `altTitle` is its romaji, `altTitle` becomes `title` and the original goes to `title_jp` |
| `altTitle` | `title_jp` (when the shelf title stays `title`, `altTitle` is the Japanese title) |
| `release` | `release_date` |
| `label` | `label` |
| `series` (Japanese) | `series_jp` |
| `seriesRomaji` | `series` |
| `cast` (`[{en,ja}]`) | `voice_actors` (`name` = romaji, `name_jp` = Japanese) |
| `scenario` (list) | `scenario` (text, comma-joined) |
| `illustrator` | `illustrator` |
| `category` (`"Situation CD [SFW]"`) | `cd_type`, `audience` and a `BL` tag via `facts.kind_of` |
| `pn` | `catalog_no` |
| `jan` | `jan` |
| `synopsis` | `synopsis` |
| `tracks` (`[{t,d}]`) | `tracks` (`[{no,title,duration}]`) |
| `bonuses` (strings) | `bonuses` (`[{store,items}]`); `"Store: item"` is split the same way the edit form does |
| `tags` | `tags` |
| `owned`, `fav` | `owned`, `favorite` |
| `rating`, `notes` | `rating`, `notes` |
| `sourceType` (`CD RIP` / `WEB RIP`) | `formats` (`["CD"]` / `["WEB RIP"]`) |
| `url` | `source_url` |
| `cover` | `cover_url` |
| `coverData` | saved as a file in `data/covers` → `cover_path` |
| `listen` / `listenLog` | listening state (see below) |
| `id` | new records get `source = "otome-shelf"`, `source_id = id`, shown as "Otome CD Shelf" |
| `addedAt` | not imported (the full app keeps its own added time) |

CDs that already exist are matched by the full app's normal rules (source id, catalogue number,
title). On *Overwrite*, a record that already has its own source attribution keeps it.

### Full app → Shelf (`otome-cd` → `otome-cd-shelf`)

| Otome CD Collection | Otome CD Shelf |
| --- | --- |
| `title` / `title_romaji` / `title_en` / `title_jp` | shelf `title` (romaji/display) + `altTitle` (Japanese), choosing the romaji title when the full-app title is Japanese |
| `release_date` | `release` |
| `label` | `label` |
| `series` / `series_jp` | `seriesRomaji` / `series` |
| `voice_actors` (`name`, `name_jp`) | `cast` (`{en,ja}`); `character`/`credited_as` have no shelf field |
| `scenario` (text) | `scenario` (list, split on comma/semicolon) |
| `illustrator` | `illustrator` |
| `cd_type` + `audience` (+ `BL` tag) | `category` (`"Situation CD [SFW]"`, `"[R18]"`, `"[BL]"`) |
| `catalog_no` | `pn` |
| `jan` | `jan` |
| `synopsis` | `synopsis` |
| `tracks` | shelf `tracks` |
| `bonuses` | shelf `bonuses` (`"Store: item"` / plain item) |
| `tags` + `genres` | shelf `tags` |
| `owned`, `favorite` | `owned`, `fav` |
| `rating`, `notes` | `rating`, `notes` |
| `formats` | `sourceType` |
| `source_url` | `url` |
| `cover_url` | `cover` |
| `cover_data` (only from the new export button) | `coverData` |
| `listening` | `listen` + `listenLog` |
| `added_at` | `addedAt` |
| `id` | shelf `id = "py-" + id` |

### Covers

- **Shelf → full app:** an embedded `coverData` data URL is written to `data/covers` under a
  content-hash name. If there is no embedded image but there is a cover URL, that URL is
  downloaded once for a CD that is added or overwritten. A failed download leaves the cover
  blank; it never stops the import.
- **Full app → Shelf:** the normal export still does not include covers. A new
  **Export for Otome CD Shelf** button exports the same JSON plus a `cover_data` data URL per CD
  (read from `data/covers`). The HTML app's Restore uses it for `coverData`. If that button is
  not used, only `cover_url` can travel.

### Listening

- Shelf `listened` → full-app `finished` (override + a finished marker).
- Shelf `listening`, `paused`, `relistening` → full-app `progress` (one listen marker so a later
  rescan does not turn it back to unheard).
- Shelf empty → no state.
- Full-app `finished` → shelf `listened`; `progress` → `listening`; `unheard` → empty. Shelf
  `listenLog` gets the current state with the full app's last-listened time.

## Deliberately left behind

These have no matching field in the other app, so they stay where they are:

- wishlist flags, price limits, shops and price history (both apps keep shopping separately);
- local folder links / audio folders (a browser cannot be handed a Windows path);
- HTML theme, language, label toggle, VA spelling pairs and other `settings`;
- HTML `releaseNote`, `cnTitle`, `seriesCn`, `synopsisCn` and local folder scan fields;
- full-app `characters`, `credits`, `runtime`, `subseries`, `series_order`, `translations`,
  `glossary`, `tone_notes`, `whisper_prompt`, `audio_dir`, `local_path` and extra links.

## Files

Full app:

- `src/core/shelf_import.py` — detect and convert Shelf backups, save embedded covers.
- `src/scanning/maintenance.py` — `import_library` accepts both; `export_library(include_covers=False)`.
- `app.py` — `/api/maintenance/export?covers=1`.
- `src/static/app.js` — new export button, import timeout, hint text.
- `tests/test_shelf_compat.py` — mapping, import, cover and export tests.

HTML app:

- `Otome CD DB 0.9.8.html` — detection + converter in `Store.parseImport`, Restore hint.
- A small Node test script for the converter (the app itself stays one file).

## Testing

- Python tests run against the usual temp library, using the two real backups kept in
  `data/JSONS/exports/` and `Downloads` only as read-only samples. No network is used; cover URL
  downloads are monkeypatched.
- The HTML converter is exercised with Node by extracting its marked block and feeding it a
  full-app export and a Shelf backup.
- Manual check in a scratch library: import the 36-CD Shelf backup, confirm counts, titles,
  covers, listening and notes, then export back to a Shelf-shaped file and restore it in the
  HTML app.
