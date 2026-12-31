# Classic menu layout — design

Date: 2026-12-29. Applies to the desktop web UI (`static/`).

## Intent

Offer an opt-in **Classic** layout alongside the current Standard one. Classic regroups
the existing screens under five top tabs and presents both navigation levels as
centered rows of folder tabs. Page-level tab rows are centered by the same mode.

## Top tabs and their screens (Classic)

- **Collection** → Player, Browse
- **My Log** → Diary, Learning, Transcribe
- **Shopping** (standalone)
- **Tokutens** (standalone)
- **Settings** (standalone)

Clicking a top tab opens its main screen: Collection → the library, My Log → Diary,
Shopping → the shopping list, Tokutens → Tokuten, Settings → Maintenance. The second
row switches between the screens listed under Collection and My Log. Shopping,
Tokutens and Settings need no second row.

## Goals

- A saved, per-browser choice: **Menus: Standard | Classic** in the theme menu.
- Classic top tabs are Collection · My Log · Shopping · Tokutens · Settings, with the
  second row showing the screens above as folder tabs, one size smaller.
- The tab stack is horizontally centered on the page. At roomy widths the header is one
  row: brand, language and theme controls at the left; the tab stack in the centre;
  actions at the right. When the window is too narrow for that, the tab stack moves to
  its own full-width rows and stays centered, with language and theme beside the brand.
- The screens' own tab rows are centered (in both layouts): Learning's
  Learn/Difficulty/Pre-study/Setup, Diary's Calendar/Entries/Summary review,
  Maintenance's Health/CV names/Tools/Convert/Backup, and Shopping's
  Shopping list/Library wishlist/Second-hand. Right-side controls (the Learning help
  button, Diary's Blur R18, Maintenance's Pair mobile) stay at the right.
- Every view, URL, Back/Forward step, busy dot and existing element id keeps working.
- Standard's navigation stays the default and is visually unchanged; the page-level
  tab rows get the same centering as above.
- The main tour's "Everything else" step names the tabs of the active layout.

## Non-goals

- No new screens and no change to a screen's own contents.
- No change to the CD page's own Classic/Tabs setting or to the phone app's navigation.
- No change to Standard's tab labels or grouping.

## Approaches

1. **Duplicate a second Classic nav in the HTML and toggle it with CSS.** Simple to
   style, but two sets of buttons must stay in sync and every handler has to cover both.
2. **One set of nav elements, remapped per layout in JS and styled per layout in CSS
   (chosen).** Standard and Classic use the same buttons, event handlers, views and
   busy indicators; the layout only decides the top tabs, which screens sit in the
   second row, their labels/order, and the CSS that places them.

## Design

- `MENU_LAYOUTS` in `static/app.js` holds each layout's top tabs, which section each
  screen belongs to, each section's primary screen, the few label overrides
  (Transcription ↔ Transcribe) and whether a top tab remembers its last screen.
  Standard keeps its existing sections and last-screen behaviour; Classic opens the
  primary screen above.
- `applyMenuLayout` rebuilds the top tabs, remaps `data-group` and the label overrides
  on the existing secondary buttons, lists Player before Browse in Classic, records the
  mode on `body[data-layout]` and re-marks the current screen. Switching layout keeps
  the current view.
- Three wrappers keep the layouts independent: `.top-inner` around the header row,
  `.top-left` around brand + language + theme, and `.nav-stack` around the two navs.
  All three are `display: contents` in Standard. In Classic `.top-inner` is a grid
  (`1fr auto 1fr`) centering the tab stack; at a 1500px container it switches to
  wrapping flex and gives the tab stack its own full-width, centered line.
- CSS keys off `body[data-layout="classic"]`: the secondary row becomes smaller folder
  tabs centered under the top row; Classic-only section rules show Collection's and
  My Log's screens and hide the screens that are now top tabs. The page-level tab rows
  listed above are centered in both layouts, with their right-side controls moved out
  of flow to the right edge.
- Choice key: `otome.menuLayout` (`standard` | `classic`) in localStorage, read before
  the first route is applied.
- Only semantic theme variables are used.

## Left to the builder

- Exact paddings of the Classic rows, checked in the browser at wide and narrow widths
  in the default theme.
