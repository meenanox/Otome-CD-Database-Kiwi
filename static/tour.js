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
    { sel: "#collectionBtn", title: "Main Collection",
      body: "Point the app at the folder where your CDs live. It keeps an eye on it, so new folders show up as owned and can be played straight away." },
    { sel: "#q", title: "Search",
      body: "Find anything by title, voice actor, label, series or catalogue number. Japanese and romaji both work." },
    { sel: ".filters .frow.wrap", title: "Filter, sort and group",
      body: "Narrow the library by label, series, voice actor, type or tag, and switch between grid and list view. <b>Reset</b> clears everything." },
    { sel: "#list", title: "Your CDs",
      body: "Click a cover to open its details — tracks, cast, rating, notes and links. <b>Shift+click</b> several covers to edit or delete them together." },
    { sel: '[data-nav="voices"]', title: "Voices",
      body: "Every voice actor in your collection, with how many characters they play and how much of their work you've heard. Click one to open a folder of all their CDs." },
    { sel: '[data-nav="player"]', title: "Player",
      body: "Listen to owned CDs with the transcript following along. The player stays at the bottom while you browse." },
    { sel: '[data-nav="transcribe"]', title: "Transcription",
      body: "Make subtitles for a CD with Whisper, and translate them if you like. They're saved next to the audio. The <b>?</b> on that page shows you how, step by step." },
    { sel: '[data-nav="tokuten"]', title: "Tokuten",
      body: "Every store bonus CD in your library, grouped by game, marked as have or want." },
    { sel: '[data-nav="shopping"]', title: "Shopping",
      body: "Your wishlist, second-hand finds and any shop links you want watched for price drops and sales." },
    { sel: '[data-nav="maintenance"]', title: "Maintenance ⚙",
      body: "Library health checks and fixes, voice-actor name cleanup, deleted CDs, backups, optional tools like FFmpeg and the local catalogs." },
    { sel: "#activityBtn", title: "Activity",
      body: "Imports, scans and other long jobs run in the background. This shows what's running and what has finished." },
    { sel: "#themeBtn", title: "Make it yours",
      body: "This button, next to the tabs, picks a colour theme from any tab. The interface size is in the Library's filters. That's it — enjoy your collection! You can replay this tour any time with the <b>?</b> button at the top." },
  ] },
  transcribe: { view: "transcribe", steps: [
    { title: "How to make subtitles (.srt)",
      body: "Whisper listens to each track on your PC and writes timed Japanese subtitles as an <b>.srt</b> file. The Player shows them as a transcript that follows the audio. Here's how, step by step." },
    { sel: "#viewTranscribe .tx-lib", title: "1. Pick a CD",
      body: "Choose a CD from your library on the left. It starts on <b>Owned</b> (CDs you own or have files for); <b>All</b> shows the whole library. <b>With audio</b> shows only CDs linked to a folder; <b>Needs SRT</b> shows the ones still missing subtitles." },
    { sel: "#viewTranscribe .tx-head", title: "2. Link its audio folder",
      body: "Whisper needs the CD's audio files. Press <b>Choose folder…</b> or paste the folder path. Already linked? The folder is shown here, and you can open or change it." },
    { sel: "#txBar .field", title: "3. Choose a model",
      body: "Bigger models are more accurate but slower. The note beside it says whether it runs on your GPU (fast) or the CPU (slow). Only installed models can be picked — add more with <b>install-whisper.bat</b>." },
    { sel: "#txBar [data-opts]", title: "Options (optional)",
      body: "The defaults work well. Keep <b>Save .srt next to the audio</b> on so other players find the subtitles too, and <b>Hint names from this CD</b> on so character names are spelled right." },
    { sel: "#viewTranscribe .tx-tracks", title: "4. Tick the tracks",
      body: "Tracks marked <b>No SRT</b> are ticked for you. Tick or untick any track, or use <b>Select … without SRT</b>. Tracks marked <b>SRT</b> are already done." },
    { sel: "#txActions", title: "5. Transcribe",
      body: "Press <b>Transcribe … selected</b>. Each track shows its progress, and you can keep using the app meanwhile. <b>Stop</b> cancels; finished tracks keep their .srt." },
    { sel: "#txEn", title: "6. Subtitle Translation (optional)",
      body: "Once tracks have Japanese subtitles, press <b>Translate…</b> to make English ones with a web service or a local LLM (LM Studio, Ollama). They're saved as <i>track.en.srt</i>. With a local LLM you can also write track summaries and keep a glossary of names." },
    { sel: "#txQueue", title: "Queue & recent runs",
      body: "Everything running or waiting, plus how the last runs went. Click a title to jump to that CD." },
    { sel: "#viewTranscribe .tx-batch", title: "Lots of CDs at once",
      body: "Tick the boxes beside several CDs on the left, then press <b>Transcribe missing in … CDs</b>. They're queued and done one after another." },
    { title: "7. Listen with subtitles",
      body: "When a track says <b>SRT</b>, press <b>▶ Play</b> to hear it in the Player with the transcript following along — in Japanese, English or both. The .srt also works in VLC and other media players." },
  ] },
};

let tour = null, i = 0, root = null, spot = null, card = null;

const visible = el => el && el.offsetParent !== null && el.offsetHeight > 0;
function start(name = "main") {
  if (root || !TOURS[name]) return;
  tour = TOURS[name];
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
  const back = tour === TOURS.main ? $("#tourBtn") : $("[data-tour-open]");
  if (back) back.focus();
}
function go(n) {
  const steps = tour.steps;
  // skip steps whose target isn't on screen (e.g. no CD chosen yet, or hidden by the current layout)
  while (n > 0 && n < steps.length - 1 && steps[n].sel && !visible($(steps[n].sel))) n += n > i ? 1 : -1;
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
