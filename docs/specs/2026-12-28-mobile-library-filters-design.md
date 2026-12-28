# Phone Library sort and title search — design

Date: 2026-12-28. Applies to **Otome Lite** (`mobile/web/` screens and the Android/iPhone
data paths behind them). The PC Library already has newest-added and series ordering, and
its search covers the alternate title spellings.

## Intent

Make the phone's Library easier to browse when it holds the whole collection: order it by
when CDs were added, by series or by label, and find a CD by its Japanese, romaji or English
title.

## Goals

- A Sort control in the Library with: **Title A–Z**, **Newest added**, **Series**, **Label**.
- The choice is remembered on the phone.
- Search matches `title`, `title_jp`, `title_romaji` and `title_en`, plus the existing series,
  catalogue number and the newly available label.
- Works in the Android app and the iPhone web version, at home and away (the phone's own
  library index answers both).

## Non-goals

- No change to the PC desktop Library.
- No per-field filters (series picker, label picker, year, etc.).
- Sorting does not hide or reorder **Continue listening**.
- No new grouping mode; sorting only orders the list.

## Approaches considered

1. **Sort in the phone's screens, with the extra fields carried in the library index** (chosen).
   The PC already sends the slim library copy to the phone; add `title_en`, `label` and
   `added_at` (and keep existing `title_romaji`, `series_order`). The phone sorts the rows
   it already has, so changing the order is instant and works offline. Search stays where
   it is: the phone's `library()` on Android, the mirrored `web.js` version on iPhone.
2. **Ask the PC to sort, or sort in `phone/api.py`.** Sends a new sort argument through the
   sync/API layer. More moving parts and a round trip for what is a few thousand rows; the
   phone index is already complete.
3. **Group by series/label instead of sorting.** Useful later, but the request is ordering,
   and grouping changes the list structure rather than the order.

## Design

- `core/mobile_sync.py` and `phone/store.py`: the shared `INDEX_FIELDS` gains `title_en`,
  `label` and `added_at`. The PC's `index()` already reads every CD field, so no new query
  is needed. `phone/store.load_index()` writes `added_at` directly (it is not one of the
  editable/import fields handled by `db.insert_cd` / `db.update_cd`).
- `phone/api.py`: `_cd_row()` returns the fields the list needs to sort/search; `library()`
  searches all four title spellings, `series`, `series_jp`, `label` and `catalog_no`.
- `mobile/web/web.js` (iPhone): `row()` carries the same fields, and its local `library()`
  filter searches the same field list, so the iPhone behaves like the Android app.
- `mobile/web/app.js`:
  - `state.libSort` (saved in `lite` local storage) with values `title`, `added`, `series`,
    `label`; default `title`.
  - A Sort `<select>` in the Library's chip bar. Changing it re-renders the list from the top.
  - Client-side comparators: newest `added_at` first; series name then `series_order` then
    release date; label then title; missing series/label go last. Title fallback everywhere.
  - The search placeholder notes that the title can be in Japanese, romaji or English.
- `mobile/web/app.css`: a small style for the Sort control in the chip bar.
- No server/Python desktop changes beyond the sync index fields.

## Testing

- Existing index-field equality test keeps PC and phone in step.
- Add a store test that `label`, `title_en`, `title_romaji` and `added_at` survive a sync.
- Add phone API checks that a query matches Japanese, romaji and English titles and the label.
- Existing mobile web/sync tests must stay green.
