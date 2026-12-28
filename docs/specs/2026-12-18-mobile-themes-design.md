# Mobile colour themes — design

Date: 2026-12-18. Applies to **Otome Lite** (`mobile/web/` screens, the Android shell in
`mobile/android/`). The PC app already has its own theme picker; this is the phone's.

## Intent

The phone app only had one look: white with rose accents, and plum in dark mode. Let the user pick
from a family of named colour themes instead, so the app doesn't always look white/pink.

## Goals

- Six palettes: **Rose** (the current look), **Wisteria**, **Ocean**, **Matcha**, **Ember**, **Nocturne**.
- Every palette has a light and a dark variant; light/dark still follows the phone's system setting.
- A picker in the app (Appearance section on the Connect screen) with colour swatches and the current choice marked.
- The choice is remembered on that device.
- The Android shell's status/navigation bar area follows the theme (no rose/plum strip around a blue page).
- iPhone web version gets the same picker; its browser theme colour follows too.

## Non-goals

- No custom colour picker or per-element colours; themes are fixed, tested palettes.
- No manual light/dark override; the system setting still decides (each theme has both variants).
- No change to the PC desktop app, the iPhone setup page, or the app's layout.

## Approaches considered

1. **CSS variable overrides keyed by `data-theme` on `<html>`** (chosen). One palette block per theme in
   `app.css`, light and dark. The app already drives every colour through semantic variables, so only
   the token values change; layout and components stay untouched. An inline script in `index.html`
   sets the attribute before first paint, so the saved theme doesn't flash Rose while loading.
2. **Palette objects in JS, applied as inline custom properties on the root element.** Avoids extra CSS,
   but needs a JS listener for system dark-mode changes and can flash the default theme before scripts run.
3. **Separate stylesheets per theme.** More files and a load block for the theme; no benefit here.

## Design

- `app.css`: base `:root` stays Rose (light), the existing dark media query stays Rose (dark). Then
  `:root[data-theme="…"]` blocks (and their dark twins in the media query) replace the palette tokens:
  backgrounds, cards, lines, ink/muted, accent trio (`--rose*`), covers, hover, nav, glass menu
  colours, and `--star-off`. Green/star semantic colours stay shared. Muted shades were darkened in
  the light palettes so secondary text keeps ≥4.5:1 contrast.
- `index.html`: a tiny head script reads `localStorage["lite.theme"]` and sets the attribute pre-paint;
  adds `<meta name="theme-color">`.
- `app.js`: `THEMES` list, `setTheme(id)` (applies attribute, saves `lite.theme`), `syncChrome()`
  (updates `theme-color` and, on Android, calls the new `Py.setChrome(bg, dark)` bridge so the shell
  matches). The Appearance picker lives on the Connect screen (Android and iPhone branches).
- `MainActivity.java`: `Bridge.setChrome(String bg, boolean dark)` recolours the WebView/frame/window
  background and switches light/dark system-bar icons.
- No server-side changes; the theme is per-device local storage, not synced to the PC.
