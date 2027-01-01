# DLsite live import across all audio floors — design

## Intent

きくLog (the fork of Otome CD Collection; see the brand design) should find audio works of every
audience on DLsite, not just `/girls/` and `/girls-drama/`. This first step widens the live DLsite
importer to all audio floors. It does not build an offline DLsite catalogue, and it does not fork or
rename the app yet.

## Scope

In:

- Add live sources for DLsite's doujin floor (`/maniax/`, male/general audience, plus the `/home/`
  all-ages view) and がるまに BL (`/bl-drama/`).
- Keep the existing `dlsite-girls` and `dlsite-garumani` sources and their keys unchanged.
- Route product links and codes to the owning source; "All sources" search includes all four floors.
- Audio only: the importer already searches `work_type_category/audio`; books, manga, soft and pro
  are not sources.

Out (later):

- Offline DLsite-wide catalogue (approach 1), FANZA, drdb/swsem integration.
- Removal of the otome catalogues, a new audience-target field. Name, mark and fork setup live in the
  brand design.

## What we found (2027-01-01)

DLsite audio counts: maniax 80,870, girls 25,050, girls-drama 2,708, bl-drama 485. `/home/` is the
all-ages view of the doujin floor (12,102 audio) and its works also answer on `/maniax/`; maniax's
audio search includes them. Work pages load on any floor; the product-info AJAX carries `site_id`
naming the owning floor: `home`, `maniax`, `girls`, `girlsdrama`, `bldrama`.

## Approaches

1. Build our own DLsite-wide offline catalogue (seedable from dojinvoice_db) — deferred.
2. Depend on the fan indexes (drdb, swsem) at runtime — not chosen.
3. Widen the live importer and search across floors — chosen for size.

## Design

1. New sources in `src/importers/dlsite.py`, registered in `importers/__init__.py`:
   - `dlsite-maniax`, name "DLsite Maniax", floor `maniax`, owns `site_id` {`maniax`, `home`},
     homepage `/maniax/`.
   - `dlsite-bl`, name "DLsite がるまに BL", floor `bl-drama`, owns {`bldrama`}, homepage
     `/bl-drama/`.
   - Existing: `dlsite-girls` owns {`girls`}; `dlsite-garumani` owns {`girlsdrama`}.
2. Ownership: after product info is read, a source keeps/fetches only works whose `site_id` it owns
   (a missing `site_id` is allowed). Keyword-search result ids are filtered the same way. Exact code
   search across "All sources" therefore returns the work once, from the owning source; importing a
   link from the wrong floor raises a `SourceError` instead of saving it under the wrong source.
3. URLs: `handles_url` resolves `/maniax/` and `/home/` to `dlsite-maniax` and `/bl-drama/` to
   `dlsite-bl`, keeping `/girls/` and `/girls-drama/` as now. The existing prefix fallback
   (RJ→girls, BJ→garumani) stays for floor-less URLs. Parsing is unchanged; work pages already
   resolve on every floor.
4. `parse_work` learns the new floor names for its source inference; `fetch_release` still sets
   `rec["source"] = self.key`.
5. No schema change; the new source keys are new values only. Existing library rows stay valid.
6. Tests: URL routing for the four floors (including `/home/`), `site_id` ownership filtering, and
   the existing parse fixtures still pass.

## Risks and calls

- "All sources" search now fans out to two more DLsite sources, so response time grows. Accepted for
  now; the per-source cap stays.
- A floor-less DLsite link still routes by id prefix (RJ→girls, BJ→garumani), so it can name the
  wrong source for male/BL works; floor URLs and code search work. A `site_id`-based resolver for
  such links can come later.
- One known work per new floor should be checked against live DLsite after implementation.

## Left to the builder

Implementation, tests, README/docs source list wording, and the live check.
