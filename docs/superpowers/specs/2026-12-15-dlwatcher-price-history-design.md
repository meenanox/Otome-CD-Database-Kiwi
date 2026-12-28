# DLWatcher historical prices in price checks

## Intent

The Shopping list and Library wishlist already track the price this app has
seen on each check. Add DLWatcher's longer DLsite sale history to those checks,
so the current price can be judged against the all-time low and past sale
periods, not only against readings made since the item was added.

## Goals

- Fetch DLWatcher's public product JSON for every DLsite link when its price is
  checked, in both the Shopping list and the Library wishlist.
- Cache one snapshot per DLsite work and reuse it from either list.
- Show the all-time low and its dates, the tracked sale count, sale days in the
  last year, the latest sale, and DLWatcher's recent sale records.
- Draw a price step chart for the last **1 month, 6 months, 1 year and 2 years**.
  The chosen range is remembered between items and visits.
- Mark a current best offer as "all-time low" when it matches or beats
  DLWatcher's all-time low.
- Keep the app's own price log separate and clearly labelled as what this app
  has seen.
- A DLWatcher error or missing record must never stop the live DLsite price
  from being read.

## Non-goals

- No price display in the library; prices stay in Shopping and Wishlist.
- No change to non-DLsite stores.
- No extra button to fetch history.
- No scraping DLWatcher product pages or rebuilding a complete list of every
  sale that ever happened. Only the public JSON is used.

## Approaches considered

1. **Public JSON, cached, with chart (chosen).** One request per DLsite check,
   shared storage, a historical-low badge and the four chart ranges. Reliable
   and uses the same data DLWatcher itself shows.
2. **Historical-low badge only.** Smaller, but loses sale frequency and the
   price movement the user asked to see.
3. **Scrape/reconstruct a complete sale list.** The public JSON only exposes the
   five most recent sale periods, so this would mean scraping the page or
   inferring periods from a normalized graph. More fragile and not needed for
   the requested chart.

## Data

- New `core/dlwatcher.py`:
  - parses a product JSON into a normalized history: regular price, all-time
    low, latest sale, sale count, last-year sale days, recent sale periods,
    graph points as date + yen, and the DLWatcher page URL;
  - converts DLWatcher timestamps to Japan dates, as shown on its site;
  - turns the yearly graph's normalized points into date + yen using the
    regular price;
  - fetches the JSON over the existing `requests` dependency.
- New table `dlwatcher_cache(code PRIMARY KEY, data TEXT, fetched_at TEXT)` in
  the price-watch schema. It is keyed by DLsite work code, so an item in both
  lists shares one snapshot.
- `pricewatch.fetch_page` reads the live DLsite offer first, then tries
  DLWatcher and attaches the history to that offer. `record` in both lists saves
  it. Existing cached history stays if the next fetch fails or has no record.
- Read paths attach `dl_history` to a Shopping item and to each DLsite link on a
  Wishlist item.
- The "all-time low" flag is true when the current price is at or below
  DLWatcher's lowest price and that low is below the regular price.

## UI

- New shared `static/dlhistory.js`, loaded before the Shopping and Wishlist
  scripts, renders the history block and the chart for both lists.
- The block appears above the app's own history and contains:
  - "DLsite sale history" with a link to the DLWatcher page;
  - all-time low, discount and dates;
  - sale count and last-year sale days;
  - range buttons `1M · 6M · 1Y · 2Y` and the step chart;
  - the recent sale periods, newest first;
  - a note that this is DLWatcher data, separate from the app's own checks.
- Default range is 1 year.
- Cards show "★ all-time low" when the flag is set; otherwise the existing
  local "★ lowest I've seen" tag keeps its current meaning.
- The existing local section is renamed "App price history".

## Limits

- DLWatcher's JSON gives the last five sale periods, not every old period.
  The chart shows whatever its yearly graph covers; it does not claim to be
  complete back to release.
- If DLWatcher has no record for a work, the history block is hidden and the
  normal price check remains unchanged.

## Tests

- Parser: the sample JSON fields, JST date conversion, graph-to-yen conversion,
  and missing fields.
- Persistence: recording a DLsite reading stores the history, both list read
  paths return it, and a failed later fetch keeps the previous snapshot.
- Flags: current price at/below the DLWatcher low sets the all-time-low flag;
  a higher price does not; non-DLsite items are unaffected.

## Size

Small project: two backends, one new backend module, one new shared frontend
module, schema addition, CSS and tests.
