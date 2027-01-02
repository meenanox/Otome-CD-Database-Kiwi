# きくLog — fork name and mark — design

## Intent

The fork is the all-audiences audio collection (drama, situation, ASMR, music). It gets its own
name and mark so it no longer reads as the otome app. The original Otome CD Collection keeps its
name for now; its own rename is a later decision.

## Decisions

- **Name:** display **きくLog** (hiragana きく + Latin Log). ASCII name **KikuLog**. Repo, slug and
  folder **kikulog**.
- **Mark:** a rounded pink tile (`#f9dce4`) with a deep-rose **聞** (`#a83a5c`) in Mochiy Pop One
  and a small gold sparkle. The 聞 is centred on the tile by its ink, not by font metrics. It
  replaces the rabbit in the launcher icon, splash, titlebar, header brand and favicon.
- **Wordmark:** **きく** in Mochiy Pop One (pop hiragana, rose `#c04f6d`) and **Log** in Space
  Grotesk SemiBold (modern, ink; the UI uses the theme's title ink so it stays visible on dark
  themes), set ink-to-ink with no extra tracking. The badge and wordmark make the header lockup;
  the logo is outlined SVG, so it needs no fonts. Both fonts are Google Fonts (SIL OFL).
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
