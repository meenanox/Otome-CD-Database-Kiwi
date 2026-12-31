---
name: add-metadata-source
description: Add a new website (shop, label site, fan wiki, database) to the Otome CD Collection app as a metadata source, so a pasted product link, + Add CD search, Search for metadata, Fetch MetaData and folder scans can all use it. Use this whenever the user wants to add, connect, hook up or "support" a site such as a store (BOOTH/Melonbooks/animate style), a label's own site, a DLsite-like download shop, a wiki or a database, asks why links from some site aren't recognised, or wants an offline catalog built from a site. Also use it when fixing or extending an existing importer in importers/ or importers/shops/, because the same wiring checklist applies.
---

# Adding a metadata source

Every site becomes a `Source` that returns plain **record** dicts. Nothing else in
the app cares where a record came from, so a source is done when (1) it returns
correct records, (2) it is registered, and (3) the few places that name sources
by key know about it. The record fields are listed in the docstring at the top of
`importers/base.py`. Read it before writing a parser.

## 1. Look at the site first and pick a pattern

Fetch a product page, a search results page and (if any) a series/list page with
plain `requests` from this PC before writing code. Write down:

- the product URL shape and the stable id in it (this becomes `source_id`)
- whether search exists, and its URL
- the encoding (Shift_JIS/EUC-JP shops often send no charset header)
- whether it refuses foreign IPs or scripts (403, empty page, captcha)
- whether there's an 18+ gate (usually a consent cookie such as `age_check=1`)
- whether it lists other stores' ids (DLsite RJ/BJ, FANZA cid, ASIN, pokedora id)

Then choose one of these:

| Pattern | When | Example to copy |
|---|---|---|
| **A. Shop parser** | One product page = one CD, search optional, no series pages. This is the usual case. | `importers/shops/lovecul.py` (search), `candybibinba.py` (links only) |
| **B. Full Source** | The site has series/label pages worth importing as a whole, or its own id scheme other code uses | `importers/skitdolce.py`, `importers/dlsite.py` |
| **C. Catalog source** | A fan wiki/archive that's slow or rate-limited: scrape it once into a local catalog, then search offline | `importers/otome18x.py`, `importers/otomex.py` |

If the markup matches a site we already parse (Lovecul = FANZA), subclass that
parser and override only what differs.

## 2. Write the parser

**Pattern A** goes in `importers/shops/<key>.py`. It subclasses
`shops.base.MetadataSource`:
- `name` (key), `label` (display name), `url_example`, `supports_search`, and
  `_url_re`, whose **group 1 is the product id** (`shop_sources._source_id` uses it)
- `fetch_by_url(url)`: canonicalise the URL, then `self._get()`, then `parse_product()`
- `parse_product(html, url)`: start from `empty_metadata()`. Site extras go under
  `extra`: `tokuten`, `tracks`, `characters`, `genres`, `romaji`, `floor`,
  `age_rating`, `product_code`. `to_record()` already maps those keys.
- `parse_search(html)`: returns a list of `{source, title, url, thumbnail, release_date, price, category}`
- Keep `parse_*` pure (html in, dict out) so tests run on saved pages.
- Use the helpers: `normalize_date`, `CV_RE` for "CV：名前" credits, `loose_match`.
- An age gate is handled with a class-level `cookies = {...}` holding **static
  consent cookies only, never credentials or session logins**.

**Pattern B/C** subclass `importers.base.Source` and set `key`, `name`,
`homepage`, `description`, `supports` (a subset of `series`, `url`, `search`,
`catalog`) and `quick_search`. Implement only what's in `supports`:
`handles_url`, `search(query, releases=True)` returning `{"series": [...], "releases": [...]}`,
`series_releases(id)`, `fetch_url(url)` returning `{"kind", "series", "releases"}`,
and `check()`. Use `self.get()` (it raises `SourceError` with a readable message)
and `self.sleep()` (it ends when the user presses Stop).
Catalog sources also need `catalog()`, `build_catalog(cat, details, log, should_stop)`,
`catalog_only = True` if searches should never touch the live site, and a
resumable builder that stores its progress in `cat.progress`. Follow `otome18x.build_catalog`.

### Record rules (these bugs have all happened before)
- `source_id` must be stable and come from the URL id, not the title. Re-imports and dedupe rely on it.
- Set `title_jp` only when the title contains kana/kanji (`JAPANESE` regex in `shop_sources.py`).
- `release_date` is always `YYYY-MM-DD`.
- `tags`: add `"BL"` / `"Adult"` from the site's floor or rating. Don't guess.
- `bonuses` is `[{"store": <display name>, "items": [...]}]`, so a store bonus goes to the Bonuses tab, not the synopsis.
- `links[0]` is the product page, with the price or "sold out" in `note`.
- Leave a field as `None` when the page doesn't say. A wrong value is worse than an empty one.
- Strip shop decoration from synopses (official-site links, 「公式HP」 lines, shipping notes).

### Search rules
- Callers already pass the query through `base.site_query()` (wave dashes and edge dashes become spaces). Don't do it again.
- `quick_search = False` (or shop sources, which fetch the first `SEARCH_FETCH` hits) when one search costs several page reads. Searching "all sources" then skips the full fetch.
- If a site has several floors (TL/BL, girls/garumani), search each one and only raise an error if **every** floor failed.

### Network etiquette (not negotiable)
- Never work around a 429, a "flagged as bot" page, a captcha or a geo-block. Back off, stop and say so in the `SourceError` message.
- Rate-limited sites get a fixed `delay` between requests (otome18x uses 10 s, Wayback scrapes 5 s), plus Retry-After/backoff like `Otome18xSource.fetch`.
- If the site only answers from Japan, say that in `description` and in the error. The user runs a Japanese VPN only for pokedora; don't assume it's on.

## 3. Register and wire it in

Check off every item, because each one has been missed at least once:

1. **Register**
   - Pattern A: add a tuple to `SHOPS` in `importers/shop_sources.py` (key, parser class, homepage, one-sentence description) and import the class there.
   - Pattern B/C: import the class in `importers/__init__.py` and add an instance to `SOURCES`.
2. **Link error text**: add the domain to the "supported:" list in `source_for_url()` in `importers/__init__.py`.
3. **Display name**: the "<Source> entry" links added on a cross-source match and in Duplicates come from `core.library.source_label()`, which falls back to the source's `name` (or the parser's `label` for shops). Give it a good `name` and you're done. Add a `SOURCE_NAMES` entry only to override that name, e.g. "otomex.net (archive)".
4. **Store ids**: if the site's URLs carry an id other sources share, or its pages list DLsite/FANZA/ASIN/pokedora ids, update `core/store_ids.py` (`_URL_IDS`, `LABELS`, `_SOURCE_KINDS`). Catalog records can also carry an `ids` list (`"dlsite:RJ223122"`), which makes a shared id a strong match in scans and Search for metadata.
5. **Catalog sources only**: add the key to the build-all lists in `tools/build_catalog.py` (`CATALOG_ORDER` and the docstring), `app.py` (`/api/catalog/build`, the `keys = [...]` line) and `bats/metadata/build_catalog.bat`. Decide whether `tools/package_release.py` should ship the catalog.
6. **Optional, ask the user first**: `meta/cover_search.py` (cover lookup), `core/pricewatch.py` and the `STORE_NAMES` maps in `static/shopping.js` / `static/wishlist.js` (price watching), and `meta/bulkmeta.py` (Fetch MetaData order).
7. **README**: add the source to the "Shop and database sources" section (or its own section), including any limits: links only, Japan only, catalog build time.

The Sources tab, the folder-scan catalog picker and the search dropdowns all read
`SOURCES`, so they need no UI change.

## 4. Test with saved pages

- Save real pages as fixtures: `tests/fixtures/shops/<key>_product.html` and `<key>_search.html` (Pattern A), or `tests/fixtures/<key>_*.html` otherwise. Trim scripts and cut search pages to about 10 results, and say so in the test class docstring with the month the pages were saved.
- Pattern A tests go in a new `class <Name>ParseTests(unittest.TestCase)` in `tests/test_shops.py`. Others get `tests/test_<key>.py` (plain pytest functions, like `test_skitdolce.py`).
- Cover: `parse_product` field by field (title, maker/label, date, CVs, cover, bonuses, tags), `parse_search` (count, first hit, URL shape), multi-floor search with a fake `_get`, and one end-to-end `SOURCES["<key>"].fetch_url()` with `parser._get` stubbed to check `source_id`, tags and bonuses on the final record.
- Tests never touch the network.
- Run: `python tests/test_shops.py` or `python -m pytest tests/test_<key>.py -q`, then the whole suite with `python -m pytest tests -q` (or `src\bats\tests\run_tests.bat`). `tests/conftest.py` gives each module its own database.

## 5. Check it live, then commit

1. Start the app with the `otome` preview config (`.claude/launch.json`, port 8770).
2. Sources tab: **Check** on the new source answers.
3. **From a link**: paste a real product URL. Check that the preview shows title, cast, tracks, bonuses and cover correctly.
4. If it supports search: **+ Add CD**, search a title known to be on the site.
5. Report anything the site refused (geo-block, 403) rather than calling it done.

Commit message style used in this repo: a plain-English feature subject, e.g.
`Add Lovecul (lovecul.dmm.co.jp) as a metadata source`, then a short body saying
what the site gives, its limits (Japan only, links only, rate limit), and where
its bonuses/tags land.
