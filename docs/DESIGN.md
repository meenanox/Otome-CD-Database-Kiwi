---
name: Otome CD Collection
description: A soft rose-and-cream collector's catalogue for drama CDs, with serif titles and gently lifted cards.
colors:
  rose: "#c04f6d"
  rose-deep: "#a83f5c"
  rose-soft: "#fbe6ea"
  rose-ink: "#a63d5f"
  mauve: "#9d6aa0"
  cream: "#f6efdd"
  cream-ink: "#876a2e"
  lavender: "#ede8fb"
  lavender-ink: "#6656b0"
  green: "#26774a"
  green-soft: "#e6f5ec"
  star: "#a56f12"
  link: "#2449c4"
  paper: "#fdfaf9"
  panel: "#faf4f3"
  card: "#ffffff"
  line: "#eee3e2"
  line-strong: "#e2d4d3"
  ink: "#2f2228"
  ink-soft: "#5b4a52"
  muted: "#8c7d83"
  danger: "#c0392b"
typography:
  title:
    fontFamily: "Libre Baskerville, Georgia, Times New Roman, Noto Sans JP, serif"
    fontSize: "24px"
    fontWeight: 700
    lineHeight: 1.15
    letterSpacing: "0.2px"
  heading:
    fontFamily: "Libre Baskerville, Georgia, Times New Roman, Noto Sans JP, serif"
    fontSize: "18px"
    fontWeight: 700
  body:
    fontFamily: "Segoe UI, system-ui, Helvetica Neue, Arial, Noto Sans JP, Yu Gothic UI, Meiryo, sans-serif"
    fontSize: "15px"
    fontWeight: 400
  label:
    fontFamily: "Segoe UI, system-ui, Noto Sans JP, sans-serif"
    fontSize: "12px"
    fontWeight: 500
    letterSpacing: "0.09em"
rounded:
  sm: "8px"
  md: "10px"
  lg: "12px"
  xl: "14px"
  pill: "999px"
spacing:
  xs: "6px"
  sm: "10px"
  md: "16px"
  lg: "18px"
  xl: "32px"
components:
  button-primary:
    backgroundColor: "{colors.rose}"
    textColor: "{colors.card}"
    rounded: "{rounded.md}"
    padding: "9px 16px"
  button-secondary:
    backgroundColor: "{colors.card}"
    textColor: "{colors.ink}"
    rounded: "{rounded.md}"
    padding: "9px 16px"
  button-secondary-hover:
    textColor: "{colors.rose}"
  card:
    backgroundColor: "{colors.card}"
    rounded: "{rounded.xl}"
  chip:
    backgroundColor: "{colors.rose-soft}"
    textColor: "{colors.rose-ink}"
    rounded: "{rounded.pill}"
    padding: "3px 11px"
  input:
    backgroundColor: "{colors.card}"
    textColor: "{colors.ink}"
    rounded: "{rounded.md}"
    height: "46px"
---

# Design System: Otome CD Collection

## Overview

**Creative North Star: "The Collector's Vanity"**

A private dressing-table shelf where treasured CDs are laid out to be admired and kept in order. The surface is warm paper (#fdfaf9) with rose accents; covers are the loudest thing on screen, and the interface sits around them in soft pinks, creams and quiet serif titles. Density is real, since this is a catalogue with many fields, filters and tools, but it stays calm and orderly.

The mood is soft, romantic and orderly. Rose is the voice of the product, used for actions, selection and focus. Cream marks series and system tags, lavender marks sources, green marks owned. The app ships alternate themes (New Year, Plum, Ocean and Sepia) that swap the same variables, so every color is a role first and a hue second.

**Key Characteristics:**
- Rose-tinted neutrals; no pure gray or black.
- Serif for titles and group headings, humanist sans for everything else, with Noto Sans JP always in the stack.
- Rounded corners (10 to 14px) and pill chips.
- Soft rose-tinted shadows with a small lift on hover.
- Theme-swappable through CSS variables on `:root`.

## Colors

A rose-and-cream palette on warm off-white, with status colors kept small.

### Primary
- **Rose text** uses `--rose-ink`, never `--rose`; text on solid rose uses `--on-rose`. Keep text at 4.5:1 or better in every theme.
- **Dusty Rose** (#c04f6d): actions, selection, focus rings, active tab, hearts. Primary buttons use a vertical gradient from #c04f6d to #ab3f5f with a rose glow.
- **Deep Rose** (#a83f5c): pressed and secondary emphasis. **Rose Ink** (#a63d5f): rose text on tinted backgrounds, such as label chips and active selects.
- **Blush** (#fbe6ea): selected segments, hover wash, label chips.

### Secondary
- **Mauve** (#9d6aa0): the logo glyph and occasional accent.
- **Cream** (#f6efdd) with **Cream Ink** (#876a2e): series chips and system tags.
- **Lavender** (#ede8fb) with **Lavender Ink** (#6656b0): source badges.

### Tertiary
- **Owned Green** (#26774a) on **Mint** (#e6f5ec): the owned state only.
- **Star Amber** (#a56f12): ratings. Empty stars are outlines.
- **Link Blue** (#2449c4): external links.

### Neutral
- **Paper** (#fdfaf9) page background; **Panel** (#faf4f3) filter bars and side panels; **Card White** (#ffffff) cards and fields.
- **Hairline** (#eee3e2) and **Strong Hairline** (#e2d4d3): borders and dividers.
- **Plum Ink** (#2f2228) text; **Soft Ink** (#5b4a52) secondary text; **Muted Mauve-Gray** (#8c7d83) captions and placeholders.

### Named Rules
**The Role-First Rule.** Always use the semantic variable (`--rose`, `--cream`, `--green`), never a literal hex, so themes keep working.
**The Green Means Owned Rule.** Green is reserved for owned and success states.
**The Muted Floor Rule.** `--muted` (#8c7d83) falls under 4.5:1 on white and pink backgrounds. Use it only for non-essential or large text, and darken it for anything a user must read.

## Typography

**Title and Heading Font:** Libre Baskerville (with Georgia, Noto Sans JP)
**Body Font:** Segoe UI / system-ui (with Noto Sans JP, Yu Gothic UI, Meiryo)

**Character:** A bookish serif for names and headings gives the catalogue a printed-liner-notes feel; the plain system sans keeps dense forms and tables quick to scan. Japanese text always falls through to Noto Sans JP.

### Hierarchy
- **Title** (700, 24px, 1.15, +0.2px): the app name in the header.
- **Heading** (700, 18 to 19px): group headings, section headers, table CD titles at 15.5px serif.
- **Body** (400, 15px): base text; fields run at 16px.
- **Label** (500, 12px, +0.09em, uppercase): field captions above inputs.
- **Caption** (14px, muted): subtitles and secondary meta.

### Named Rules
**The Serif-For-Names Rule.** Serif is for CD titles, group headings and empty-state headlines; never for buttons, inputs or dense table cells beyond the title column.

## Layout

A full-width page with a gradient header (14px 32px padding), a panel-colored filter band, then a results area with 32px gutters. Cards flow in an auto-fill grid with a 220px minimum and 18px gaps; list and table views share the same gutters. The header folds by its own width (container queries, so the Size setting counts): under 1560px the nav tightens and the sub-tabs take their own row, and under 1060px the nav becomes a full-width, horizontally scrollable bar below the header. No text is set below 12px, apart from the small raised counts on listening badges. Further breakpoints at 860, 640 and 600px stack columns and hide action labels. Spacing rhythm is 6, 10, 14, 16, 18, 32px. The Android Lite app uses its own narrower web UI with a bottom nav.

## Elevation & Depth

Hybrid: borders carry structure, soft shadows carry lift. Surfaces rest on a hairline border plus a faint two-layer shadow; interaction adds a lift.

### Shadow Vocabulary
- **Rest** (`0 1px 2px rgba(80,40,50,.05), 0 6px 18px rgba(80,40,50,.06)`): cards and panels.
- **Hover lift** (`0 2px 4px rgba(80,40,50,.06), 0 12px 26px rgba(80,40,50,.10)` plus `translateY(-2px)`): cards on hover.
- **Primary glow** (`0 4px 12px rgba(185,72,106,.28)`): primary buttons.
- **Focus ring** (`0 0 0 3px rgba(192,79,109,.12)` with a rose border): inputs and selects.

### Named Rules
**The Rose-Shadow Rule.** Shadows are tinted with the theme's rose (or its theme equivalent), never neutral black, except on tiny overlays like the owned dot.

## Shapes

Gently curved, never sharp, never fully geometric. Controls are 10px, cards 14px, large buttons and panels 12px, small items 8px. Tags, chips, badges and toggle knobs are fully pill-shaped (999px). Borders are 1px hairlines; dashed hairlines mark "add" affordances. Covers are always square (1:1) and cropped with object-fit cover.

In CSS the scale is `--r-sm` (8px), `--r-md` (10px), `--r-lg` (12px), `--r-xl` (14px) and `--r-pill` (999px). Use these instead of literal radii. Round things such as the owned dot and toggle knobs keep `50%`. The shared danger red is `--danger` (#c0392b), and small controls floating over a cover use `--shadow-float`.

## Components

### Buttons
- **Shape:** 10px radius; large variant 12px.
- **Primary:** rose gradient with white text and a rose glow; hover brightens by 5%; disabled drops to 55% opacity.
- **Secondary:** white field, strong hairline; hover turns border and text rose.
- **Ghost / link buttons:** transparent, muted text, rose on hover.
- **Danger:** the one literal color, #c0392b, for destructive confirmations.

### Chips and Tags
- **Chips:** pill, 3px 11px, 13px text; label chips rose-soft, series chips cream, plain tags a neutral tint.
- **Tags:** 34px minimum height, system tags cream, user tags blend rose into the tag tint, add-tag is dashed.
- **Badges:** pill with 15px text; owned is mint with a green border, source is lavender.

### Cards
- **Corner:** 14px. **Background:** white. **Border:** 1px hairline. **Shadow:** rest, lifting on hover. A square cover leads; an owned dot floats at the top-left of the cover.

### Inputs / Fields
- 46px tall (50px for the main search), 10px radius, strong hairline, white field. Focus shifts the border to rose with a 3px rose halo. Selects use a custom chevron and gain a rose border when active.

### Navigation
- A row of text tabs under the header with separators; the active tab uses rose. At 900px it spans the full width and scrolls horizontally.

### Toggle knob
- A 32x18px pill switch; off is strong hairline, on is rose, the knob slides 14px.

### Header
- A soft pink vertical gradient (#fdf0f2 to #fdf7f7), a serif title, a muted subtitle with the count in bold rose ink.

## Do's and Don'ts

### Do:
- **Do** use the semantic CSS variables so the New Year, Plum, Ocean and Sepia themes keep working.
- **Do** keep rose for actions, selection and focus; keep green for owned.
- **Do** put covers first and let chrome stay quiet around them.
- **Do** keep Noto Sans JP in every font stack.
- **Do** pair text on tinted backgrounds with the darker ink variant (Rose Ink, Cream Ink, Lavender Ink).

### Don't:
- **Don't** use pure gray or pure black; every neutral leans warm rose.
- **Don't** use sharp corners; stay between 8 and 14px, or pill.
- **Don't** use neutral black drop shadows on cards.
- **Don't** set required reading text in `--muted` on white or pink; it fails 4.5:1.
- **Don't** use infinite pulse animations for decoration; reserve motion for genuinely live state.
