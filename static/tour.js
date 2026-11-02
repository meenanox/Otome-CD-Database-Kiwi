// First-run tour: a card that walks through the main parts of the app, lighting up each one in turn.
// Shown once per browser (otome.tourDone); the ? button in the header replays it.
(function () {
"use strict";
const { $, esc, store } = window.otome;
const DONE_KEY = "otome.tourDone";

// sel: what to light up (skipped if it isn't on screen); no sel = a centred card
const STEPS = [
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
  { sel: '[data-nav="tokuten"]', title: "Tokuten",
    body: "Every store bonus CD in your library, grouped by game, marked as have or want." },
  { sel: '[data-nav="player"]', title: "Player",
    body: "Listen to owned CDs with the transcript following along. The player stays at the bottom while you browse." },
  { sel: '[data-nav="transcribe"]', title: "Transcription",
    body: "Make subtitles for a CD with Whisper, and translate them if you like. They're saved next to the audio." },
  { sel: '[data-nav="shopping"]', title: "Shopping",
    body: "Your wishlist, second-hand finds and any shop links you want watched for price drops and sales." },
  { sel: '[data-nav="maintenance"]', title: "Maintenance",
    body: "Library health checks and fixes, voice-actor name cleanup, deleted CDs and backups." },
  { sel: "#activityBtn", title: "Activity",
    body: "Imports, scans and other long jobs run in the background. This shows what's running and what has finished." },
  { sel: ".theme-row", title: "Make it yours",
    body: "Pick a colour theme. That's it — enjoy your collection! You can replay this tour any time with the <b>?</b> button at the top." },
];

let i = 0, root = null, spot = null, card = null;

const visible = el => el && el.offsetParent !== null && el.getClientRects().length;
function start() {
  if (root) return;
  // the tour talks about the library, so start there
  if (document.body.dataset.view !== "library") $('[data-nav="library"]').click();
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
  store.set(DONE_KEY, true);
  document.removeEventListener("keydown", onKey, true);
  window.removeEventListener("resize", place);
  root.remove();
  root = spot = card = null;
  $("#tourBtn").focus();
}
function go(n) {
  // skip steps whose target isn't on screen (e.g. hidden by the current layout)
  while (n > 0 && n < STEPS.length - 1 && STEPS[n].sel && !visible($(STEPS[n].sel))) n += n > i ? 1 : -1;
  if (n < 0) return;
  if (n >= STEPS.length) return end();
  i = n;
  render();
}
function render() {
  const s = STEPS[i], last = i === STEPS.length - 1;
  card.innerHTML = `
    <p class="tour-step">${i + 1} / ${STEPS.length}</p>
    <h2 id="tourTitle">${esc(s.title)}</h2>
    <p class="tour-body">${s.body}</p>
    <div class="tour-dots">${STEPS.map((_, k) => `<i class="${k === i ? "on" : ""}"></i>`).join("")}</div>
    <div class="tour-actions">
      ${last ? "" : `<button class="link-btn" data-tour="skip">Skip tour</button>`}
      <span class="spacer"></span>
      ${i ? `<button class="btn" data-tour="back">Back</button>` : ""}
      <button class="btn primary" data-tour="next">${last ? "Done" : i ? "Next" : "Show me around"}</button>
    </div>`;
  const el = s.sel && $(s.sel);
  if (el && visible(el) && el.offsetHeight < innerHeight) el.scrollIntoView({ block: "nearest" });
  place();
  card.querySelector('[data-tour="next"]').focus();
}
// put the spotlight over the target and the card beside it (below if there's room, else above)
function place() {
  if (!root) return;
  const s = STEPS[i], el = s.sel && $(s.sel);
  const target = el && visible(el);
  root.classList.toggle("centred", !target);
  if (!target) { spot.removeAttribute("style"); card.removeAttribute("style"); return; }
  const pad = 6, vw = innerWidth, vh = innerHeight;
  const r = el.getBoundingClientRect();
  // a huge target (the CD grid) only needs its visible top lit
  const top = Math.max(r.top, 0), bottom = Math.min(r.bottom, vh);
  Object.assign(spot.style, { left: r.left - pad + "px", top: top - pad + "px",
    width: r.width + pad * 2 + "px", height: bottom - top + pad * 2 + "px" });
  const cw = card.offsetWidth, ch = card.offsetHeight, gap = 14;
  let y = bottom + pad + gap;
  if (y + ch > vh - 12) y = top - pad - gap - ch;
  if (y < 12) y = Math.min(vh - ch - 12, top + 40);   // no room either side: overlap the target
  const x = Math.min(Math.max(12, r.left + r.width / 2 - cw / 2), vw - cw - 12);
  Object.assign(card.style, { left: x + "px", top: y + "px" });
}
function onKey(e) {
  if (!root) return;
  if (e.key === "Escape") { e.stopPropagation(); e.preventDefault(); end(); }
  else if (e.key === "ArrowRight") { e.preventDefault(); go(i + 1); }
  else if (e.key === "ArrowLeft") { e.preventDefault(); go(i - 1); }
}
document.addEventListener("click", e => {
  const act = root && e.target.closest("[data-tour]")?.dataset.tour;
  if (act === "next") go(i + 1);
  else if (act === "back") go(i - 1);
  else if (act === "skip") end();
});
$("#tourBtn").addEventListener("click", start);

// first visit: wait for the library to render so the spotlight lands on real content
if (!store.get(DONE_KEY, false)) window.addEventListener("load", () => setTimeout(start, 600));
})();
