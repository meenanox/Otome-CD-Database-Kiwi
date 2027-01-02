// Tours: a card that walks through part of the app, lighting up each piece in turn.
// "main" is the first-run tour, shown once per browser (otome.tourDone) and replayed by the ? in the header;
// the others are how-tos opened from a ? button on their own page (otome.startTour(name)).
(function () {
"use strict";
const { $, esc, store, api } = window.otome;
const DONE_KEY = "otome.tourDone";
const SETUP_KEY = "otome.setupDone";       // the first-run import/blank choice was made

// sel: what to light up (skipped if it isn't on screen); no sel = a centred card
// view: the tab the tour talks about, switched to when it starts; done: a key set once it's finished or skipped
const TOURS = {
  main: { view: "library", done: DONE_KEY, steps: [
    { sel: "#addBtn", title: "Welcome! Start by adding CDs",
      body: "Search a series by name, paste a shop or wiki link, scan a folder, or type one in by hand. Already have CDs on this PC? <b>Main Collection</b>, inside this window, watches the folder they live in." },
    { sel: ".filters .main-row", title: "Find them again",
      body: "Search by title, voice actor, label, series or catalogue number, in Japanese or romaji. Sort, group and filter here too." },
    { sel: "#list", title: "Your CDs",
      body: "Click a cover for its tracks, cast, rating and notes. Press <b>Select</b> to choose several and edit or delete them together." },
    { sel: "#groupNav", title: "Everything else",
      body: () => store.get("otome.menuLayout", "standard") === "classic"
        ? "<b>Collection</b> holds your CDs, the Player and Browse. <b>My Log</b> holds Diary, Learning and Transcribe. <b>Shopping</b> watches prices, <b>Tokutens</b> holds store bonuses, and <b>Settings</b> has backups and fixes."
        : "<b>Listen</b> plays your CDs with the transcript following along. <b>Study</b> makes subtitles and Anki cards. <b>Shop</b> watches prices and store bonuses. <b>⚙</b> has backups and fixes." },
    { sel: "#themeBtn", title: "Make it yours",
      body: "Pick a colour theme, the text size, the CD page layout and the menu layout. You can see this tour again from the <b>⋯</b> menu at the top." },
  ] },
  transcribe: { view: "transcribe", steps: [
    { title: "How to make subtitles (.srt)",
      body: "Whisper listens to each track on your PC and writes timed Japanese subtitles as an <b>.srt</b> file. The Player shows them as a transcript that follows the audio. Here's how, step by step." },
    { sel: "#viewTranscribe .tx-lib", title: "1. Pick a CD",
      body: "Choose a CD from your library. It starts on <b>Needs subtitles</b> (CDs with audio still missing subtitles); <b>Has subtitles</b> shows the finished ones. <b>All</b> shows the whole library." },
    { sel: "#viewTranscribe .tx-head", title: "2. Link its audio folder",
      body: "Whisper needs the CD's audio files. Press <b>Choose folder…</b> or paste the folder path. Already linked? The folder is shown here, and you can open or change it." },
    { sel: "#txBar .field", title: "3. Choose a model",
      body: "Bigger models are more accurate but slower. The note beside it says whether it runs on your GPU (fast) or the CPU (slow). Pick one that isn't installed yet and a <b>Download</b> button appears right under the list: the app fetches it, shows the progress, and selects it when it's done." },
    { sel: "#txBar [data-opts]", title: "Options (optional)",
      body: "The defaults work well. Keep <b>Save .srt next to the audio</b> on so other players find the subtitles too, and <b>Hint names from this CD</b> on so character names are spelled right." },
    { sel: "#viewTranscribe .tx-tracks", title: "4. Tick the tracks",
      body: "Tracks marked <b>No subtitles</b> are ticked for you. Tick or untick any track, or use <b>Select … without subtitles</b>. A track's subtitles are shown as language tags: <b>JP</b> for Japanese subtitles, <b>EN</b> when it has English ones too." },
    { sel: "#txActions", title: "5. Transcribe",
      body: "Press <b>Transcribe … selected</b>. Each track shows its progress, and you can keep using the app meanwhile. <b>Stop</b> cancels; finished tracks keep their .srt." },
    { sel: "#txEn", title: "6. Subtitle Translation (optional)",
      body: "Once tracks have Japanese subtitles, press <b>Translate…</b> to make English ones with a web service or a local LLM (LM Studio, Ollama). They're saved as <i>track.en.srt</i>. With a local LLM you can proofread the Japanese first (<b>Proofread</b> on ticked tracks or <b>✎ Proofread Japanese</b> in a track's ⋯ menu); the last proofreading panel then shows every changed line before and after. You can also write track summaries and keep a glossary of names." },
    { sel: "#txQueue", title: "Queue & recent runs",
      body: "Everything running or waiting, plus how the last runs went. Click a title to jump to that CD." },
    { sel: "#viewTranscribe .tx-batch", title: "Lots of CDs at once",
      body: "Tick the boxes beside several CDs in the list, then press <b>Transcribe missing in … CDs</b>. They're queued and done one after another." },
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

// A first-run setup card before the main tour. It reuses the same backup importer as Maintenance,
// so both older apps arrive with their own fields intact.
const SETUP = { setup: true };
const setup = { mode: "choose", kind: "", busy: false, result: null, error: "" };
const SETUP_CHOICES = [
  ["python", "PY", "Import from Python Otome-CD app", "Use a JSON export from the original Python + browser app."],
  ["html", "HTML", "Import from HTML app", "Use a backup from Otome CD Shelf, the single-file HTML app."],
  ["blank", "NEW", "Begin blank", "Start without importing. Add CDs yourself whenever you're ready."],
];

let tour = null, steps = [], i = 0, root = null, spot = null, card = null, opener = null, moving = false;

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
  steps = name === "main" && !store.get(DONE_KEY, false) && !store.get(SETUP_KEY, false)
    ? [SETUP, ...tour.steps] : tour.steps;
  Object.assign(setup, { mode: "choose", kind: "", busy: false, result: null, error: "" });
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
  if (back) queueMicrotask(() => back.focus());      // after focus.js has let go of the page
}
async function go(n) {
  if (moving || !root) return;
  const dir = n > i ? 1 : -1;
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
  const s = steps[i], last = i === steps.length - 1;
  card.classList.toggle("wide", !!s.setup);
  if (s.setup) return drawSetup();
  const body = typeof s.body === "function" ? s.body() : s.body;
  card.innerHTML = `
    <p class="tour-step">${i + 1} / ${steps.length}</p>
    <h2 id="tourTitle">${esc(s.title)}</h2>
    <p class="tour-body">${body}</p>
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
function drawSetup() {
  const choosing = setup.mode === "choose", done = setup.mode === "done";
  const who = setup.kind === "python" ? "Python Otome-CD app" : "HTML app";
  const title = choosing ? "Welcome! Bring your CDs with you"
    : done ? "Your library is ready"
    : `Import from ${who}`;
  let body;
  if (choosing) {
    body = `<p class="tour-body">How would you like to start? Importing copies the collection into this library.
      You can also do this later under <b>Maintenance → Backup</b>.</p>
      <div class="tour-setup" role="group" aria-label="Ways to start">
        ${SETUP_CHOICES.map(([value, tag, label, note]) => `<button type="button" class="tour-choice" data-tour-setup="${value}">
          <span class="tour-choice-tag" aria-hidden="true">${tag}</span>
          <span class="tour-choice-text"><b>${esc(label)}</b><small>${esc(note)}</small></span>
          <span class="tour-choice-go" aria-hidden="true">→</span></button>`).join("")}
      </div>`;
  } else if (done) {
    const r = setup.result || {};
    const parts = [];
    if (r.added) parts.push(`${r.added} CD${r.added === 1 ? "" : "s"} added`);
    if (r.updated) parts.push(`${r.updated} updated`);
    if (r.skipped) parts.push(`${r.skipped} already here`);
    body = `<p class="tour-body">${parts.length ? esc(parts.join(", ")) + "." : "The import finished."}
      ${r.added || r.updated ? "Your CDs are now in the library." : "There was nothing new to add."}</p>
      <p class="tour-setup-note">You can import another backup at any time from <b>Maintenance → Backup</b>.</p>`;
  } else if (setup.kind === "python") {
    body = `<p class="tour-body">Use the JSON export from the original Python + browser app. It brings over CD details,
      cast, tags, ratings, notes and listening history. Covers and audio files stay where they are.</p>
      <ol class="tour-setup-steps">
        <li>Open the Python app and go to <b>Maintenance → Backup</b>.</li>
        <li>Under <b>Move the library (JSON)</b>, press <b>Export JSON</b>.</li>
        <li>Save the <code>otome-cd-backup-….json</code> file.</li>
        <li>Choose that file below.</li>
      </ol>`;
  } else {
    body = `<p class="tour-body">Use the backup from Otome CD Shelf, the single-file HTML app. CDs, covers, notes and
      listening progress come with it.</p>
      <ol class="tour-setup-steps">
        <li>Open Otome CD Shelf in your browser.</li>
        <li>Click <b>⚙</b>, then choose <b>Backup</b>. A <code>.json</code> file downloads.</li>
        <li>Choose that backup file below.</li>
      </ol>`;
  }
  const panel = choosing || done ? "" : `<div class="tour-setup-panel">
      <div class="tour-setup-pick">
        <button type="button" class="btn primary" data-tour-setup="pick" ${setup.busy ? "disabled" : ""}>${setup.busy ? "Importing…" : "Choose backup file…"}</button>
        <input type="file" accept=".json,application/json" data-setup-file hidden>
      </div>
      ${setup.error ? `<p class="err tour-setup-err" role="alert">${esc(setup.error)}</p>` : ""}
      <p class="tour-setup-note">Your current library is kept; CDs already in it are skipped.</p>
    </div>`;
  card.innerHTML = `
    <p class="tour-step">${i + 1} / ${steps.length}</p>
    <h2 id="tourTitle">${esc(title)}</h2>
    ${body}
    ${panel}
    <div class="tour-dots">${steps.map((_, k) => `<i class="${k === i ? "on" : ""}"></i>`).join("")}</div>
    <div class="tour-actions">
      <button class="link-btn" data-tour="skip">${tour.done ? "Skip tour" : "Close"}</button>
      <span class="spacer"></span>
      ${done ? `<button class="btn primary" data-tour-setup="continue">Continue the tour</button>`
        : choosing ? "" : `<button class="btn" data-tour-setup="back">Back</button>`}
    </div>`;
  place();
  const focus = done ? card.querySelector('[data-tour-setup="continue"]')
    : choosing ? card.querySelector(".tour-choice")
    : setup.busy ? null : card.querySelector('[data-tour-setup="pick"]');
  if (focus) focus.focus();
}
async function importBackup(file) {
  setup.busy = true;
  setup.error = "";
  drawSetup();
  try {
    let backup;
    try { backup = JSON.parse(await file.text()); }
    catch { setup.error = "That file isn't valid JSON."; return; }
    setup.result = await api("/api/maintenance/import", {
      method: "POST", body: { backup, replace: false }, timeout: 600000,
    });
    setup.mode = "done";
    store.set(SETUP_KEY, true);
    try {
      await window.OtomeApp.reload();
      await window.OtomeApp.loadOverview();
    } catch { /* the import succeeded; the main list can catch up on its next refresh */ }
  } catch (err) {
    setup.error = err.message || "The import failed.";
  } finally {
    setup.busy = false;
    if (root) drawSetup();
  }
}
// put the spotlight over the target and the card beside it (below if there's room, else above)
function place() {
  if (!root) return;
  const s = steps[i], el = s.sel && $(s.sel);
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
  else if (e.key === "ArrowRight" || e.key === "ArrowLeft") {
    e.preventDefault();
    if (!steps[i].setup) go(i + (e.key === "ArrowRight" ? 1 : -1));
  }
}
document.addEventListener("click", e => {
  const open = e.target.closest("[data-tour-open]");
  if (open) return start(open.dataset.tourOpen);
  const choice = root && e.target.closest("[data-tour-setup]")?.dataset.tourSetup;
  if (choice) {
    if (choice === "pick") { card.querySelector("[data-setup-file]")?.click(); return; }
    if (setup.busy) return;
    if (choice === "back") { setup.mode = "choose"; setup.kind = ""; setup.error = ""; setup.result = null; return drawSetup(); }
    if (choice === "continue") return go(i + 1);
    if (choice === "blank") { store.set(SETUP_KEY, true); return go(i + 1); }
    setup.mode = "how"; setup.kind = choice; setup.error = ""; return drawSetup();
  }
  const act = root && e.target.closest("[data-tour]")?.dataset.tour;
  if (act === "next") go(i + 1);
  else if (act === "back") go(i - 1);
  else if (act === "skip") end();
});
document.addEventListener("change", e => {
  if (root && e.target.matches("[data-setup-file]") && e.target.files[0]) importBackup(e.target.files[0]);
});
$("#tourBtn").addEventListener("click", () => start("main"));
window.otome.startTour = start;

// first visit: wait for the library to render so the spotlight lands on real content
if (!store.get(DONE_KEY, false)) window.addEventListener("load", () => setTimeout(start, 600));
})();
