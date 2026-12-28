// Tours: a card that walks through part of the app, lighting up each piece in turn.
// "main" is the first-run tour, shown once per browser (otome.tourDone) and replayed by the ? in the header;
// the others are how-tos opened from a ? button on their own page (otome.startTour(name)).
(function () {
"use strict";
const { $, esc, store } = window.otome;
const DONE_KEY = "otome.tourDone";

// sel: what to light up (skipped if it isn't on screen); no sel = a centred card
// view: the tab the tour talks about, switched to when it starts; done: a key set once it's finished or skipped
const TOURS = {
  main: { view: "library", done: DONE_KEY, steps: [
    { title: "Welcome to Otome MyCD ♡",
      body: "This is your drama CD collection: what you own, what you want, and what you're listening to. Here's a quick look around — it takes about a minute." },
    { sel: "#addBtn", title: "Add CDs",
      body: "Start here. Search a series by name, paste a shop or wiki link, scan a folder of CDs already on your PC, or type one in by hand." },
    { sel: "#addBtn", title: "Main Collection",
      body: "Inside <b>+ Add CD</b>, top right, you'll find <b>Main Collection</b> (and a ⧉ duplicate scanner). Point the app at the folder where your CDs live. It keeps an eye on it, so new folders show up as owned and can be played straight away." },
    { sel: "#q", title: "Search",
      body: "Find anything by title, voice actor, label, series or catalogue number. Japanese and romaji both work." },
    { sel: ".filters .main-row", title: "Sort and filter",
      body: "Sort the list and switch between grid and list here. <b>Filters</b> opens series, voice actor, type, label, tag, owned, listened, favorites, grouping and more. Whatever is on shows as a chip you can remove, and <b>Reset</b> clears them all." },
    { sel: "#list", title: "Your CDs",
      body: "Click a cover to open its details — tracks, cast, rating, notes and links. <b>Shift+click</b> several covers to edit or delete them together." },
    { sel: '[data-nav="voices"]', title: "Voices",
      body: "Every voice actor in your collection, with how many characters they play and how much of their work you've heard. Click one to open a folder of all their CDs." },
    { sel: '#groupNav [data-group="listen"]', title: "Listen",
      body: "The <b>Player</b> plays owned CDs with the transcript following along. It stays at the bottom while you browse. Your listening <b>Diary</b> lives under <b>Library</b>." },
    { sel: '#groupNav [data-group="study"]', title: "Study",
      body: "<b>Learning</b> rates how hard each CD is and builds Anki cards. <b>Transcription</b> makes subtitles with Whisper (and translates them) and saves them next to the audio. The <b>?</b> on that page shows you how, step by step." },
    { sel: '#groupNav [data-group="shop"]', title: "Shop",
      body: "<b>Shopping</b> holds your wishlist, second-hand finds and shop links watched for price drops. <b>Tokuten</b> lists every store bonus CD grouped by game, marked as have or want." },
    { sel: '[data-nav="maintenance"]', title: "Maintenance ⚙",
      body: "Library health checks and fixes, voice-actor name cleanup, deleted CDs, backups, optional tools like FFmpeg and the local catalogs." },
    { sel: "#activityBtn", title: "Activity",
      body: "Imports, scans and other long jobs run in the background. This shows what's running and what has finished." },
    { sel: "#themeBtn", title: "Make it yours",
      body: "This button, next to the tabs, picks a colour theme, the interface size and the CD page layout from any tab. That's it — enjoy your collection! You can replay this tour any time from the <b>⋯</b> menu at the top." },
  ] },
  transcribe: { view: "transcribe", steps: [
    { title: "How to make subtitles (.srt)",
      body: "Whisper listens to each track on your PC and writes timed Japanese subtitles as an <b>.srt</b> file. The Player shows them as a transcript that follows the audio. Here's how, step by step." },
    { sel: "#viewTranscribe .tx-lib", title: "1. Pick a CD",
      body: "Choose a CD from your library on the left. It starts on <b>Needs SRT</b> (CDs with audio still missing subtitles); <b>Has SRT</b> shows the finished ones. <b>All</b> shows the whole library." },
    { sel: "#viewTranscribe .tx-head", title: "2. Link its audio folder",
      body: "Whisper needs the CD's audio files. Press <b>Choose folder…</b> or paste the folder path. Already linked? The folder is shown here, and you can open or change it." },
    { sel: "#txBar .field", title: "3. Choose a model",
      body: "Bigger models are more accurate but slower. The note beside it says whether it runs on your GPU (fast) or the CPU (slow). Pick one that isn't installed yet and a <b>Download</b> button appears right under the list: the app fetches it, shows the progress, and selects it when it's done." },
    { sel: "#txBar [data-opts]", title: "Options (optional)",
      body: "The defaults work well. Keep <b>Save .srt next to the audio</b> on so other players find the subtitles too, and <b>Hint names from this CD</b> on so character names are spelled right." },
    { sel: "#viewTranscribe .tx-tracks", title: "4. Tick the tracks",
      body: "Tracks marked <b>No SRT</b> are ticked for you. Tick or untick any track, or use <b>Select … without SRT</b>. A track's subtitles are shown as language tags: <b>JP</b> for Japanese subtitles, <b>EN</b> when it has English ones too." },
    { sel: "#txActions", title: "5. Transcribe",
      body: "Press <b>Transcribe … selected</b>. Each track shows its progress, and you can keep using the app meanwhile. <b>Stop</b> cancels; finished tracks keep their .srt." },
    { sel: "#txEn", title: "6. Subtitle Translation (optional)",
      body: "Once tracks have Japanese subtitles, press <b>Translate…</b> to make English ones with a web service or a local LLM (LM Studio, Ollama). They're saved as <i>track.en.srt</i>. With a local LLM you can proofread the Japanese first (<b>Proofread</b> on ticked tracks or <b>✎ Proofread Japanese</b> in a track's ⋯ menu); the last proofreading panel then shows every changed line before and after. You can also write track summaries and keep a glossary of names." },
    { sel: "#txQueue", title: "Queue & recent runs",
      body: "Everything running or waiting, plus how the last runs went. Click a title to jump to that CD." },
    { sel: "#viewTranscribe .tx-batch", title: "Lots of CDs at once",
      body: "Tick the boxes beside several CDs on the left, then press <b>Transcribe missing in … CDs</b>. They're queued and done one after another." },
    { title: "7. Listen with subtitles",
      body: "When a track has a <b>JP</b> tag, press <b>▶ Play</b> to hear it in the Player with the transcript following along — in Japanese, English or both. The .srt also works in VLC and other media players." },
  ] },
  // ltab: the Learning sub-tab the step is on (switched to, then the tour waits for it to draw)
  learning: { view: "learning", steps: [
    { title: "Learning Japanese with your CDs",
      body: "📖 Learning turns any CD with Japanese subtitles into study material: click a word to look it up, and send it to Anki as a card with the actor's line as audio. Three things to set up, then you're mining:<br><b>1.</b> your Jiten API key<br><b>2.</b> Anki with AnkiConnect<br><b>3.</b> mining a word in Learn" },
    { ltab: "setup", sel: "#jitenBox", title: "1. Make a Jiten API key",
      body: "<a href=\"https://jiten.moe\" target=\"_blank\" rel=\"noopener\">jiten.moe</a> keeps track of the words you know. Sign in there, open <b>Settings → API keys</b> and create a key. It starts with <code>ak_</code>. Copy it." },
    { sel: "#jkKey", title: "Paste it and Save",
      body: "Paste the key here and press <b>Save</b>. It's checked with Jiten as it saves, and the pill turns to <b>saved</b>. <b>Test key</b> checks it again later. The key stays on this PC and never goes to the phone." },
    { sel: "#jitenBox .lrn-sync", title: "Optional: send your Anki words",
      body: "Already studying in Anki? This marks the words of your reviewed cards as known on Jiten, so the difficulty ratings match what you really know. It asks before changing anything." },
    { sel: "#setupAnki", wait: true, title: "2. Install AnkiConnect",
      body: "Mining needs Anki on this PC with the AnkiConnect add-on. In Anki: <b>Tools → Add-ons → Get Add-ons…</b>, enter code <code>2055176203</code>, then restart Anki. Keep Anki open while you mine: the pill up top says <b>Connected</b> once the app can reach it." },
    { sel: "#setupAnki .pl-anki-grid", wait: true, title: "Deck and note type",
      body: "Pick the <b>Deck</b> new cards go into and your <b>Note type</b> (Lapis by default), then <b>Save</b> and <b>Check connection</b>. A red pill means the note type or some fields weren't found; the field names are under <b>Fields and address</b>." },
    { sel: "#dictBox", wait: true, title: "A dictionary for look-ups",
      body: "Words are looked up in a dictionary installed here (Jitendex), or by Yomitan if you turn on its API: Yomitan's settings → General → <b>Enable Yomitan API</b>. Either works; Yomitan uses your own card format and pitch dictionaries." },
    { ltab: "learn", sel: "#plCd", title: "3. Open a CD in Learn",
      body: "Back on <b>Learn</b>, choose a CD here and a track below. It needs Japanese subtitles; make them on the Transcription tab if it has none. The audio plays just like in the Player." },
    { sel: "#plLines", title: "Click a word",
      body: "The whole transcript is shown with every word clickable. Click one you don't know: its line opens above as a <b>⛏ Pick a word</b> card, with the reading and meanings. The audio keeps playing." },
    { title: "Mine it",
      body: "On the pick card, check it's the word you meant: click a neighbour to choose that instead, or <b>Shift+click</b> to widen the selection when a word was split apart. Then press <b>⛏ Mine 「word」</b>. The card gets the word, reading, meanings, this line's audio, the CD cover, the source and the English line, tagged with the CD and track." },
    { sel: "#plMine", title: "Mining with Yomitan instead",
      body: "Prefer Yomitan? Shift-hover a word and add it with Alt+E as usual, then press <b>⛏ Fill Yomitan card</b> (or <b>M</b>) to put this line's audio, cover and source on that card. With <b>Fill in Yomitan's new cards automatically</b> on in Setup, it happens by itself." },
    { title: "You're ready ♡",
      body: "Your mined cards are in Anki. With the Jiten key in, <b>Difficulty</b> rates how hard each CD is for you, and <b>Pre-study</b> makes cards of a CD's new words before you listen. Replay this guide with the <b>?</b> on the Learning page." },
  ] },
};

let tour = null, i = 0, root = null, spot = null, card = null, opener = null, moving = false;

const visible = el => el && el.offsetParent !== null && el.offsetHeight > 0;
const sleep = ms => new Promise(r => setTimeout(r, ms));
// switch to the step's sub-tab, and give a step that's drawn after a fetch a moment to appear
async function prepare(s) {
  if (s.ltab && document.body.dataset.ltab !== s.ltab) { const b = $(`[data-ltab="${s.ltab}"]`); if (b) b.click(); }
  if (!s.sel || !(s.ltab || s.wait)) return;
  for (let t = 0; t < 25 && !visible($(s.sel)); t++) await sleep(100);
}
function start(name = "main") {
  if (root || !TOURS[name]) return;
  tour = TOURS[name];
  opener = document.activeElement;
  if (document.body.dataset.view !== tour.view) $(`[data-nav="${tour.view}"]`).click();
  scrollTo(0, 0);
  root = document.createElement("div");
  root.className = "tour";
  root.innerHTML = `<div class="tour-spot"></div><section class="tour-card" role="dialog" aria-modal="true" aria-labelledby="tourTitle"></section>`;
  document.body.append(root);
  spot = root.querySelector(".tour-spot");
  card = root.querySelector(".tour-card");
  i = 0;
  render();
  document.addEventListener("keydown", onKey, true);
  window.addEventListener("resize", place);
}
function end() {
  if (!root) return;
  if (tour.done) store.set(tour.done, true);
  document.removeEventListener("keydown", onKey, true);
  window.removeEventListener("resize", place);
  root.remove();
  root = spot = card = null;
  const back = tour === TOURS.main ? $("#moreMenuBtn") : visible(opener) ? opener : null;
  if (back) back.focus();
}
async function go(n) {
  if (moving || !root) return;
  const steps = tour.steps, dir = n > i ? 1 : -1;
  moving = true;
  try {
    // skip steps whose target isn't on screen (e.g. no CD chosen yet, or hidden by the current layout)
    while (n >= 0 && n < steps.length) {
      await prepare(steps[n]);
      if (!root) return;
      if (n === 0 || n === steps.length - 1 || !steps[n].sel || visible($(steps[n].sel))) break;
      n += dir;
    }
  } finally { moving = false; }
  if (n < 0) return;
  if (n >= steps.length) return end();
  i = n;
  render();
}
function render() {
  const steps = tour.steps, s = steps[i], last = i === steps.length - 1;
  card.innerHTML = `
    <p class="tour-step">${i + 1} / ${steps.length}</p>
    <h2 id="tourTitle">${esc(s.title)}</h2>
    <p class="tour-body">${s.body}</p>
    <div class="tour-dots">${steps.map((_, k) => `<i class="${k === i ? "on" : ""}"></i>`).join("")}</div>
    <div class="tour-actions">
      ${last ? "" : `<button class="link-btn" data-tour="skip">${tour.done ? "Skip tour" : "Close"}</button>`}
      <span class="spacer"></span>
      ${i ? `<button class="btn" data-tour="back">Back</button>` : ""}
      <button class="btn primary" data-tour="next">${last ? "Done" : i ? "Next" : tour.done ? "Show me around" : "Show me how"}</button>
    </div>`;
  const el = s.sel && $(s.sel);
  if (el && visible(el) && el.offsetHeight * uiZoom() < innerHeight) el.scrollIntoView({ block: "nearest" });
  place();
  card.querySelector('[data-tour="next"]').focus();
}
// put the spotlight over the target and the card beside it (below if there's room, else above)
function place() {
  if (!root) return;
  const s = tour.steps[i], el = s.sel && $(s.sel);
  const target = el && visible(el);
  root.classList.toggle("centred", !target);
  if (!target) { spot.removeAttribute("style"); card.removeAttribute("style"); return; }
  // rects and the window are in screen pixels; style values are divided by the page zoom (Size)
  const z = uiZoom(), pad = 6 * z, vw = innerWidth, vh = innerHeight;
  const r = el.getBoundingClientRect();
  const px = v => v / z + "px";
  // a huge target (the CD grid) only needs its visible top lit
  const top = Math.max(r.top, 0), bottom = Math.min(r.bottom, vh);
  Object.assign(spot.style, { left: px(r.left - pad), top: px(top - pad),
    width: px(r.width + pad * 2), height: px(bottom - top + pad * 2) });
  const cw = card.offsetWidth * z, ch = card.offsetHeight * z, gap = 14 * z;
  let y = bottom + pad + gap;
  if (y + ch > vh - 12) y = top - pad - gap - ch;
  if (y < 12) y = Math.min(vh - ch - 12, top + 40);   // no room either side: overlap the target
  const x = Math.min(Math.max(12, r.left + r.width / 2 - cw / 2), vw - cw - 12);
  Object.assign(card.style, { left: px(x), top: px(y) });
}
function onKey(e) {
  if (!root) return;
  if (e.key === "Escape") { e.stopPropagation(); e.preventDefault(); end(); }
  else if (e.key === "ArrowRight") { e.preventDefault(); go(i + 1); }
  else if (e.key === "ArrowLeft") { e.preventDefault(); go(i - 1); }
}
document.addEventListener("click", e => {
  const open = e.target.closest("[data-tour-open]");
  if (open) return start(open.dataset.tourOpen);
  const act = root && e.target.closest("[data-tour]")?.dataset.tour;
  if (act === "next") go(i + 1);
  else if (act === "back") go(i - 1);
  else if (act === "skip") end();
});
$("#tourBtn").addEventListener("click", () => start("main"));
window.otome.startTour = start;

// first visit: wait for the library to render so the spotlight lands on real content
if (!store.get(DONE_KEY, false)) window.addEventListener("load", () => setTimeout(start, 600));
})();
