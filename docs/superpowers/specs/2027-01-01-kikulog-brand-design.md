# きくLog — fork name and mark — design

## Intent

The fork is the all-audiences audio collection (drama, situation, ASMR, music). It gets its own
name and mark so it no longer reads as the otome app. The original Otome CD Collection keeps its
name for now; its own rename is a later decision.

## Decisions

- **Name:** display **きくLog** (hiragana きく + Latin Log). ASCII name **KikuLog**. Repo, slug and
  folder **kikulog**.
- **Mark:** a stylised **聞** kanji (門 + 耳, "to hear / listen") is the default mascot/icon. It
  replaces the rabbit in the launcher icon, splash, titlebar, header brand and favicon. The
  wordmark きくLog sits beside it in the UI. Proposed look: a rounded-square tile in the app's
  plum/rose with a heavy cream 聞, legible at 16 px; the glyph can be brushed or a clean mincho.
  If a brush style is too busy at 16 px, the small icon uses a clean heavy face.
- **Rabbit as alternate:** keep `rabbit.ico`, the rabbit brand SVG and the bunny alternates in the
  repo as an alternate brand kit. Not deleted; not the default. A user-facing switch can come later
  if wanted.
- **Where the fork lives:** a new sibling working folder `D:\CLAUDE PROJECTS\KIKULOG`, copied from
  this checkout. This checkout stays Otome CD Collection with its library untouched. The fork's new
  library defaults to a KikuLog folder. Pushing to a new GitHub repo and changing the update feed
  come later; the old update feed must not be inherited as the fork's.

## First pass (user-facing identity only)

Rename the window/page title, desktop product/installer/shortcut/About, splash, titlebar, brand
logo, desktop .ico and web favicon, README/docs headline, default library folder, and the backup /
user-agent strings that show the old name to the user.

Leave for later: internal identifiers (localStorage keys, source keys, Anki tags/deck names, phone
app name and signing, update URL/repo), and the original app's name.

## Out of scope

The DLsite all-floor widening has its own design
(`2027-01-01-dlsite-live-all-floors-design.md`); this doc covers name, mark and fork setup only.
