/* Player and Transcription tabs. Loaded after app.js, which exposes window.OtomeApp. */
(() => {
"use strict";
const { ask, smooth } = window.OtomeApp;
const { $, $$, esc, api, toast, state, store, coverSrc, altTitle, NOTE_SVG, showView, views, linkFolder, pickAndLink, loadOverview, trCfg, saveTr, fmtSize, renameView } = window.OtomeApp;

const fmtClock = s => {
  if (s == null || !isFinite(s)) return "0:00";
  s = Math.floor(s);
  const h = Math.floor(s / 3600), m = Math.floor(s % 3600 / 60), sec = String(s % 60).padStart(2, "0");
  return h ? `${h}:${String(m).padStart(2, "0")}:${sec}` : `${m}:${sec}`;
};
const live = j => !!j && (j.state === "running" || j.state === "queued");
const cdById = id => state.cds.find(c => c.id === id) || (state.hiddenCds || []).find(c => c.id === id);
const LANG_TITLE = { JP: "Japanese", EN: "English", ZH: "Chinese", KO: "Korean" };
// one pill per language a track has — JP, EN, ZH … (its colour comes from the srt-<lang> class)
const srtTags = t => (t.langs || (t.transcript ? ["JP"] : [])).map(c =>
  `<span class="pill ready srt-${esc(c.toLowerCase())}" title="${esc(LANG_TITLE[c] || c)} subtitles">${esc(c)}</span>`).join(" ");
const typing = e => /^(INPUT|TEXTAREA|SELECT)$/.test(e.target.tagName) && e.target.type !== "range";

// ------------------------------------------------------------ shared: audio element, track data, jobs
const audio = new Audio();
audio.preload = "metadata";

const trackCache = {};      // cd id -> /api/cds/:id/audio
async function fetchAudio(cdId) {
  const d = await api(`/api/cds/${cdId}/audio`, { timeout: 60000 });
  trackCache[cdId] = d;
  return d;
}

const J = { jobs: [], timer: null, whisper: null };
const jobsFor = cdId => J.jobs.filter(j => j.cd_id === cdId);
const liveJobFor = cdId => jobsFor(cdId).find(live);
async function loadWhisper() {
  try { J.whisper = await api("/api/whisper", { timeout: 60000 }); } catch { /* shown as unavailable */ }
  return J.whisper;
}
async function pollJobs() {
  clearTimeout(J.timer);
  const before = new Map(J.jobs.filter(live).map(j => [j.id, j.results.length]));
  try {
    const { jobs } = await api("/api/transcribe/jobs", { timeout: 20000 });
    J.jobs = jobs;
    const finished = jobs.filter(j => !live(j) && before.has(j.id));
    const progressed = jobs.filter(j => before.has(j.id) && j.results.length !== before.get(j.id));
    for (const j of finished) {
      const ok = j.results.filter(r => r.ok).length, bad = j.results.length - ok;
      toast(`${j.title}: transcribed ${ok} track${ok === 1 ? "" : "s"}${bad ? ` · ${bad} failed` : ""}`, !!bad);
    }
    $("#mainNav [data-nav=transcribe]").classList.toggle("busy", jobs.some(live));
    document.dispatchEvent(new CustomEvent("otome:jobs", { detail: { finished, progressed } }));
    if (finished.length) { loadWhisper(); loadOverview(); }
  } catch { /* the next poll retries */ }
  if (J.jobs.some(live)) J.timer = setTimeout(pollJobs, 1500);
}

// ================================================================== PLAYER
// lines/starts are what the view shows (Japanese, English or Japanese with English under it); twins[i] is
// the English text under lines[i] in "both"; ja/en are the two transcripts as loaded
const P = { root: $("#viewPlayer"), built: false, cdId: null, path: null, lines: [], starts: [], twins: [], ja: [], en: [],
  idx: -1, follow: true, mode: "read", lang: "both", size: 30, userScroll: 0, seeking: false, token: 0, raf: 0, resume: null,
  saved: 0 };
// the vocabulary the translator is given: this CD's glossary + voice notes (mined by the LLM, editable) and a global glossary
const S = { job: null, timer: 0 };      // track summaries (summarize.py), started from the English subtitles section
const V = { job: null, timer: 0, global: null, globalOpen: false, learn: store.get("otome.learnNames", true) !== false };
const PR = { job: null, timer: 0 };     // Japanese proofreading (proofread.py), a separate action before translating

function buildPlayer() {
  P.built = true;
  P.root.innerHTML = `<div class="pl">
    <aside class="pl-side">
      <label class="field"><span>CD</span><select id="plCd" aria-label="CD to play"></select></label>
      <div class="pl-cover" id="plCover"></div>
      <div class="pl-meta" id="plMeta"></div>
      <ol class="pl-tracks" id="plTracks"></ol>
      <div class="pl-grip" id="plGrip" role="separator" aria-orientation="vertical" title="Drag to resize the track list (double-click to reset)"></div>
    </aside>
    <section class="pl-main">
      <div class="pl-top">
        <div class="pl-now"><b id="plNow">Nothing playing</b><small id="plNowSub"></small></div>
        <div class="pl-tools">
          <span class="pl-seg" role="group" aria-label="View">
            <button id="plModeListen" data-mode="listen" title="One large line at a time">Listen</button>
            <button id="plModeRead" data-mode="read" title="The whole transcript, following the audio">Read along</button>
          </span>
          <button id="plLearnBtn" class="pl-learn-btn" title="Open this track in 📖 Learning: every word clickable, to look it up and mine it. The audio keeps playing.">📖 Learn</button>
          <button id="plToTx" class="pl-learn-btn" title="Open this CD in Transcription (Study)">📝 Transcribe</button>
          <button id="plLang" class="pl-lang-btn" title="Subtitle language: click to switch" hidden></button>
          <button id="plMine" class="pl-mine" title="Added a card with Yomitan? This puts the current line on it (M): its audio, the cover and the source">⛏ Fill Yomitan card</button>
          <span class="pl-aa">
            <button id="plAa" aria-haspopup="true" aria-expanded="false" title="Text size and scrolling">Aa</button>
            <div class="pl-aa-menu" id="plAaMenu" role="menu" hidden>
              <div class="pl-aa-row"><span>Text size</span>
                <button id="plSmaller" title="Smaller text" aria-label="Smaller text">A−</button>
                <button id="plBigger" title="Larger text" aria-label="Larger text">A+</button></div>
              <button id="plFollow" class="pl-aa-follow on" title="Keep the current line centred">Follow the current line</button>
            </div>
          </span>
          <details class="tx-menu pl-keys"><summary title="Keyboard shortcuts" aria-label="Keyboard shortcuts">Shortcuts</summary><div class="tx-menu-pop"><dl>
            ${[["Space", "Play or pause"], ["← →", "5 seconds back or forward"], ["Shift + ← →", "15 seconds"], ["[ ]", "Previous or next line"],
              ["P N", "Previous or next track"], ["F", "Full screen"], ["M", "Fill the Yomitan card (Learning)"]].map(([k, t]) => `<dt>${k.split(" ").map(x => x === "+" ? "+" : `<kbd>${x}</kbd>`).join(" ")}</dt><dd>${t}</dd>`).join("")}</dl></div></details>
          <button id="plFull" title="Full screen (F)">⛶ Full screen</button>
        </div>
      </div>
      <div class="pl-job" id="plJob" hidden></div>
      <div class="pl-pick" id="plPick" hidden></div>
      <details class="pl-sum" id="plSum" hidden></details>
      <div class="pl-lines" id="plLines"></div>
      <div class="pl-listen" id="plListen" hidden></div>
      <footer class="pl-bar">
        <div class="pl-ctl">
          <button id="plPrev" title="Previous track (P)" aria-label="Previous track">⏮</button>
          <button id="plBack" class="pl-skip" title="Back 10 seconds" aria-label="Back 10 seconds">−10</button>
          <button id="plPlay" class="big" title="Play / pause (Space)" aria-label="Play">▶</button>
          <button id="plFwd" class="pl-skip" title="Forward 10 seconds" aria-label="Forward 10 seconds">+10</button>
          <button id="plNext" title="Next track (N)" aria-label="Next track">⏭</button>
          <button id="plAuto" class="pl-auto" aria-pressed="false" title="Autoplay next: when a track ends, start the next one. Only for this CD.">Autoplay next</button>
        </div>
        <span class="pl-time" id="plCur">0:00</span>
        <input id="plSeek" type="range" min="0" max="1000" value="0" aria-label="Seek">
        <span class="pl-time" id="plDur">0:00</span>
        <label class="pl-rate"><select id="plRate" aria-label="Speed">${[0.75, 1, 1.25, 1.5, 1.75, 2].map(r => `<option value="${r}">${r}×</option>`).join("")}</select></label>
        <input id="plVol" type="range" min="0" max="1" step="0.05" value="1" aria-label="Volume" title="Volume">
      </footer>
    </section>
  </div>`;
  const q = s => $(s, P.root);

  {   // drag the edge of the track list to resize it; remembered
    const pl = q(".pl"), side = q(".pl-side"), grip = q("#plGrip"), KEY = "otome.plSideW";
    const clamp = w => Math.max(220, Math.min(640, Math.round(w)));
    const apply = w => { if (w) pl.style.setProperty("--pl-w", clamp(w) + "px"); else pl.style.removeProperty("--pl-w"); };
    apply(store.get(KEY, 0));
    grip.addEventListener("pointerdown", e => {
      e.preventDefault();
      const zoom = side.getBoundingClientRect().width / (side.offsetWidth || 1) || 1, x0 = e.clientX, w0 = side.offsetWidth;
      grip.setPointerCapture(e.pointerId); grip.classList.add("drag"); document.body.style.userSelect = "none";
      const move = ev => apply(w0 + (ev.clientX - x0) / zoom);
      const up = () => {
        grip.removeEventListener("pointermove", move); grip.removeEventListener("pointerup", up); grip.removeEventListener("pointercancel", up);
        grip.classList.remove("drag"); document.body.style.userSelect = "";
        store.set(KEY, clamp(side.offsetWidth));
      };
      grip.addEventListener("pointermove", move); grip.addEventListener("pointerup", up); grip.addEventListener("pointercancel", up);
    });
    grip.addEventListener("dblclick", () => { apply(0); store.set(KEY, 0); });
  }
  q("#plCd").addEventListener("change", e => openPlayerCd(+e.target.value));
  q("#plToTx").addEventListener("click", () => showView("transcribe", { cd: P.cdId, path: P.path }));
  q("#plTracks").addEventListener("click", e => {
    const b = e.target.closest("button[data-path]");
    if (b) playTrack(b.dataset.path);
  });
  q("#plPlay").addEventListener("click", togglePlay);
  q("#plPrev").addEventListener("click", () => stepTrack(-1));
  q("#plNext").addEventListener("click", () => stepTrack(1));
  q("#plAuto").addEventListener("click", () => setAutoNext(P.cdId, !autoNext(P.cdId)));
  q("#plBack").addEventListener("click", () => { audio.currentTime = Math.max(0, audio.currentTime - 10); syncLine(true); });
  q("#plFwd").addEventListener("click", () => { audio.currentTime += 10; syncLine(true); });
  q("#plSeek").addEventListener("input", e => {
    P.seeking = true;
    const d = audio.duration;
    if (isFinite(d)) { q("#plCur").textContent = fmtClock(e.target.value / 1000 * d); }
  });
  q("#plSeek").addEventListener("change", e => {
    if (isFinite(audio.duration)) audio.currentTime = e.target.value / 1000 * audio.duration;
    P.seeking = false;
    syncLine(true);
  });
  // defaultPlaybackRate too: loading the next track resets playbackRate to it
  q("#plRate").addEventListener("change", e => { audio.playbackRate = audio.defaultPlaybackRate = +e.target.value; savePlayer(); });
  q("#plVol").addEventListener("input", e => { audio.volume = +e.target.value; savePlayer(); });
  q("#plSmaller").addEventListener("click", () => setSize(P.size - 4));
  q("#plBigger").addEventListener("click", () => setSize(P.size + 4));
  q("#plFollow").addEventListener("click", () => setFollow(!P.follow));
  for (const b of $$("[data-mode]", P.root)) b.addEventListener("click", () => setMode(b.dataset.mode));
  q("#plLang").addEventListener("click", () => setLang(LANG_NEXT[P.lang] || "ja"));
  q("#plListen").addEventListener("click", e => { if (e.target.closest("[data-go]")) showView("transcribe", { cd: P.cdId, path: P.path }); });
  q("#plFull").addEventListener("click", toggleFull);
  q("#plMine").addEventListener("click", () => mineLine());
  q("#plLearnBtn").addEventListener("click", () => showView("learning", { tab: "learn" }));
  const aa = q("#plAaMenu"), aaBtn = q("#plAa");
  const aaShow = on => { aa.hidden = !on; aaBtn.setAttribute("aria-expanded", String(on)); aaBtn.classList.toggle("on", on); };
  aaBtn.addEventListener("click", e => { e.stopPropagation(); aaShow(aa.hidden); });
  document.addEventListener("click", e => { if (!aa.hidden && !e.target.closest(".pl-aa")) aaShow(false); });
  document.addEventListener("keydown", e => { if (e.key === "Escape" && !OtomeFocus.escTop && !aa.hidden) aaShow(false); });
  q("#plPick").addEventListener("click", pickerClick);
  const lines = q("#plLines");
  lines.addEventListener("click", e => {
    const w = P.mode === "learn" && e.target.closest("[data-lw]");
    if (w) { const at = lineAtEl(w); if (at) return openPicker(at.i, +w.dataset.lw); }
    const l = e.target.closest(".pl-line[data-t]");
    if (l) { audio.currentTime = +l.dataset.t; if (audio.paused) audio.play().catch(() => {}); syncLine(true); }
    const go = e.target.closest("[data-go]");
    if (go) showView("transcribe", { cd: P.cdId, path: P.path });
  });
  for (const ev of ["wheel", "touchmove"]) lines.addEventListener(ev, () => { P.userScroll = Date.now(); }, { passive: true });
  document.addEventListener("fullscreenchange", () => {
    const on = document.fullscreenElement === P.root;
    P.root.classList.toggle("full", on);
    const b = $("#plFull", P.root); if (b) b.textContent = on ? "✕ Exit full screen" : "⛶ Full screen";
  });

  const saved = store.get("otome.player", {});
  P.size = saved.size || 30; P.follow = saved.follow !== false;
  audio.playbackRate = audio.defaultPlaybackRate = saved.rate || 1; audio.volume = saved.vol ?? 1;
  q("#plRate").value = String(audio.playbackRate); q("#plVol").value = audio.volume;
  P.mode = saved.mode === "listen" ? "listen" : "read";      // Learning is only ever on inside 📖 Learning
  P.lang = ["ja", "en", "both"].includes(saved.lang) ? saved.lang : "both";
  setSize(P.size); setFollow(P.follow); setMode(P.mode);
  P.resume = saved.cd ? saved : null;
  ankiStatus();
  clearInterval(A.timer);
  A.timer = setInterval(ankiTick, 3000);
}

function savePlayer() {
  store.set("otome.player", { cd: P.cdId, path: P.path, t: audio.currentTime || 0, rate: audio.playbackRate,
    vol: audio.volume, size: P.size, follow: P.follow, mode: P.mode === "learn" ? home.mode || "read" : P.mode, lang: P.lang });
}
// ---- Anki mining (audio/anki.py): Yomitan makes the card (Shift-hover a word, Alt+E); this fills in the line's
// audio, the CD cover, the source and the English line, tags it and moves it to the CD deck. With "automatically"
// on, the Player looks for such a card every few seconds while a subtitled track is open.
const A = { st: null, open: false, busy: false, timer: 0, offline: 0, box: null };   // box: Learning → Setup's Anki panel
async function ankiStatus() {
  try { A.st = await api("/api/anki/status", { timeout: 20000 }); } catch (e) { A.st = { error: e.message, connected: false }; }
  A.offline = A.st.connected ? 0 : Date.now();
  renderAnkiChip();
  if (A.open) renderAnki();
  return A.st;
}
function renderAnkiChip() {
  const b = P.built && $("#plMine", P.root), st = A.st;
  if (!b || !st) return;
  const auto = st.settings && st.settings.auto;
  b.classList.toggle("live", !!(st.connected && auto));
  b.classList.toggle("off", !st.connected);
  b.title = !st.connected ? `Anki isn't connected: ${st.error || ""} (click Anki for settings)`
    : `Put this line on the card you just added with Yomitan (M)${auto ? " — new cards are filled in automatically" : ""}`;
}
function ankiPayload(auto) {
  const t = currentTrack(), list = (trackCache[P.cdId] || {}).tracks || [];
  if (!t) return null;
  return { cd_id: P.cdId, path: t.path, transcript: t.transcript, translation: t.translation || null, auto,
    t: audio.currentTime || 0, index: list.findIndex(x => x.path === t.path) + 1, source: "web" };
}
async function mineLine(auto = false) {
  if (!inLearn()) return;
  const body = ankiPayload(auto), t = currentTrack();
  if (!body) { if (!auto) toast("Play a track first.", true); return; }
  if (!t.transcript) { if (!auto) toast("This track has no Japanese subtitles yet — transcribe it first.", true); return; }
  if (A.busy) { if (!auto) toast("Still adding the last card — a moment…"); return; }
  A.busy = true;
  const b = $("#plMine", P.root);
  if (!auto && b) b.classList.add("busy");
  try {
    const r = await api("/api/anki/mine", { method: "POST", body, timeout: 60000 });
    if (r.matched) {
      toast(`⛏ ${r.expression || "Card"} → Anki${r.deck ? ` (${r.deck.split("::").pop()})` : ""}: ${r.line}`);
      if (lang() !== "en" && body.path === P.path) {
        const el = $(`.pl-line[data-i="${r.line_index}"]`, P.root);
        if (el) { el.classList.add("mined"); setTimeout(() => el.classList.remove("mined"), 2500); }
      }
    }
    if (A.st && !A.st.connected) ankiStatus();
  } catch (e) {
    if (!auto) toast(e.message, true);
    else if (/answering/.test(e.message)) {
      A.st = { ...(A.st || {}), connected: false, error: e.message };
      A.offline = Date.now();
      renderAnkiChip();
    }
  } finally {
    A.busy = false;
    if (b) b.classList.remove("busy");
  }
}
// automatic: every 3 s while the Player shows a subtitled track; when Anki is closed, look again every 30 s
function ankiTick() {
  const st = A.st;
  if (!P.built || view() !== "player" || !inLearn() || document.hidden || !st || !st.settings || !st.settings.auto) return;
  if (!st.connected) { if (Date.now() - A.offline > 30000) ankiStatus(); return; }
  const t = currentTrack();
  if (t && t.transcript) mineLine(true);
}
// ---- word picker (📖 Learning → Learn only): click a word → the line opens as words → pick one →
// ⛏ Mine makes the whole card (looked up with Yomitan's API when it's on, else the built-in dictionaries),
// with the line's audio, the CD cover, the source and the tags. The plain Player doesn't mine.
const K = { line: -1, data: null, sel: null, resume: false, busy: false };
const inLearn = () => P.root.classList.contains("in-learning");
function lineAtEl(el) {
  const ln = el && el.closest(".pl-line[data-i], .pl-cur");
  if (!ln || lang() === "en" || !P.ja.length) return null;
  const i = ln.classList.contains("pl-cur") ? P.idx : +ln.dataset.i;
  return i >= 0 && P.ja[i] ? { i, el: ln } : null;
}
// tok: the word clicked in Learning mode (its line is already split); else the first word with a dictionary entry.
// follow: the audio moved on to this line (Learning), so it keeps playing
async function openPicker(i, tok = -1, follow = false) {
  const seg = P.ja[i];
  if (!seg) return;
  K.line = i; K.data = null; K.sel = null;
  if (!follow && !audio.paused) { K.resume = true; audio.pause(); }
  const box = $("#plPick", P.root);
  box.hidden = false;
  let d = LW.cache.get(seg.text);
  if (!d) {
    renderPicker("Splitting the line…");
    try { d = await api("/api/dict/line", { method: "POST", body: { text: seg.text }, timeout: 30000 }); }
    catch (e) { if (K.line === i) renderPicker(e.message); return; }
    LW.cache.set(seg.text, d);
    if (K.line !== i) return;
  }
  K.data = d;
  const first = tok >= 0 && d.tokens[tok] ? tok : d.tokens.findIndex(t => t.kind === "word" && t.match);
  if (first >= 0) pickToken(first, false);
  renderPicker();
  markLearnSel();
}
// ---- Learning mode: the Read along transcript with every Japanese line split into clickable words. Lines are
// split as they scroll near the view, a batch at a time (/api/dict/lines), and kept for the session.
const LW = { cache: new Map(), obs: null, want: new Set(), timer: 0, busy: false };
function learnChips(i) {
  const seg = P.ja[i], d = seg && LW.cache.get(seg.text);
  const el = d && $(`.pl-line[data-i="${i}"] .pl-jt`, P.root);
  if (!el || el.dataset.split) return;
  el.dataset.split = "1";
  el.innerHTML = d.tokens.map((t, n) => t.kind === "punct" ? esc(t.text)
    : `<span class="lw ${t.kind}${t.match ? "" : " none"}" data-lw="${n}">${esc(t.text)}</span>`).join("");
}
function markLearnSel() {
  for (const x of $$(".lw.sel", P.root)) x.classList.remove("sel");
  if (P.mode !== "learn" || !K.sel || !K.data) return;
  for (const x of $$(`.pl-line[data-i="${K.line}"] [data-lw]`, P.root)) {
    const t = K.data.tokens[+x.dataset.lw];
    if (t && t.start >= K.sel.start && t.end <= K.sel.end) x.classList.add("sel");
  }
}
function learnObserve() {
  if (LW.obs) { LW.obs.disconnect(); LW.obs = null; }
  LW.want.clear();
  if (P.mode !== "learn" || !P.ja.length || P.lines !== P.ja) return;
  LW.obs = new IntersectionObserver(ents => {
    for (const en of ents) if (en.isIntersecting) { LW.want.add(+en.target.dataset.i); LW.obs.unobserve(en.target); }
    clearTimeout(LW.timer); LW.timer = setTimeout(learnFlush, 60);
  }, { root: $("#plLines", P.root), rootMargin: "600px 0px" });
  for (const el of $$(".pl-line[data-i]", P.root)) LW.obs.observe(el);
}
async function learnFlush() {
  if (LW.busy || !LW.want.size) return;
  const all = [...LW.want].sort((a, b) => Math.abs(a - P.idx) - Math.abs(b - P.idx));
  const ready = all.filter(i => P.ja[i] && LW.cache.has(P.ja[i].text));
  for (const i of ready) { learnChips(i); LW.want.delete(i); }
  const todo = all.filter(i => P.ja[i] && !LW.cache.has(P.ja[i].text)).slice(0, 25);
  for (const i of all) if (!P.ja[i]) LW.want.delete(i);
  if (!todo.length) return;
  const token = P.token;
  LW.busy = true;
  try {
    const texts = [...new Set(todo.map(i => P.ja[i].text))];
    const r = await api("/api/dict/lines", { method: "POST", body: { texts }, timeout: 60000 });
    texts.forEach((t, n) => r.lines[n] && LW.cache.set(t, r.lines[n]));
    if (token === P.token && P.mode === "learn") for (const i of todo) { learnChips(i); LW.want.delete(i); }
  } catch (e) {
    LW.want.clear();
    toast(/not found|404/i.test(e.message) ? "Restart the app to use Learning mode." : e.message, true);
  } finally { LW.busy = false; }
  if (LW.want.size && token === P.token) LW.timer = setTimeout(learnFlush, 0);
}
function closePicker(resume = true) {
  K.line = -1; K.data = null; K.sel = null;
  const box = $("#plPick", P.root);
  if (box) box.hidden = true;
  markLearnSel();
  if (resume && K.resume) audio.play().catch(() => {});
  K.resume = false;
}
// a word's match can cover several pieces (押し通ら+せ+て): the selection is that span of the line
function pickToken(n, render = true) {
  const t = K.data.tokens[n];
  if (!t || t.kind === "punct") return;
  K.sel = t.match ? { start: t.match.start, end: t.match.end, m: t.match, n } : { start: t.start, end: t.end, m: null, n };
  if (render) { renderPicker(); markLearnSel(); }
}
function renderPicker(msg) {
  const box = $("#plPick", P.root), seg = P.ja[K.line];
  if (!box || !seg) return;
  const d = K.data, sel = K.sel;
  const head = `<div class="pk-h"><b>⛏ Pick a word</b><small>${seg.start != null ? fmtClock(seg.start) : ""}</small>
    <button class="link-btn" data-pk="close" aria-label="Close">✕</button></div>`;
  if (!d) { box.innerHTML = head + `<p class="muted">${esc(msg || "")}</p>`; return; }
  const chips = d.tokens.map((t, n) => {
    if (t.kind === "punct") return `<span class="pk-p">${esc(t.text)}</span>`;
    const on = sel && t.start >= sel.start && t.end <= sel.end;
    return `<button class="pk-w ${t.kind}${on ? " on" : ""}${t.match ? "" : " none"}" data-pk-t="${n}">${esc(t.text)}</button>`;
  }).join("");
  const m = sel && sel.m, yt = A.st && A.st.yomitan;
  const can = !!sel && (m || yt);
  const preview = !sel ? `<p class="muted">Tap a word.</p>`
    : m ? `<div class="pk-def"><div class="pk-word"><b lang="ja">${esc(m.expr)}</b>${m.reading && m.reading !== m.expr ? `<span lang="ja">【${esc(m.reading)}】</span>` : ""}
        ${m.freq ? `<span class="pill planned" title="JPDB frequency rank">#${m.freq.toLocaleString("en-US")}</span>` : ""}
        ${(m.tags || "").includes("★") ? `<span class="pill ready" title="Common word">★</span>` : ""}</div>
        <ol>${m.gloss.map(g => `<li>${esc(g)}</li>`).join("")}</ol></div>`
    : `<p class="muted">${!d.dictionary ? (yt ? "Yomitan will look this up." : "No dictionary yet: install Jitendex in Maintenance → Tools &amp; catalogs → Dictionaries &amp; mining (or turn on the Yomitan API).")
        : "Not in the dictionary." }</p>`;
  box.innerHTML = head + `<div class="pk-line" lang="ja">${chips}</div>
    ${!d.splitter ? `<p class="hint">Install the word splitter (Maintenance) to pick whole words instead of single characters.</p>` : ""}
    ${preview}
    <div class="pk-btns"><button class="btn primary" data-pk="mine" ${can && !K.busy ? "" : "disabled"}>${K.busy ? "Adding…" : `⛏ Mine ${sel ? "「" + esc(m ? m.expr : seg.text.slice(sel.start, sel.end)) + "」" : ""}`}</button></div>`;
}
async function pickerClick(e) {
  const t = e.target.closest("[data-pk-t]");
  if (t && K.data) {
    const n = +t.dataset.pkT;
    // Shift (or a second tap right next to the selection) widens it: for words the dictionary splits apart
    if (e.shiftKey && K.sel) {
      const tok = K.data.tokens[n];
      K.sel = { start: Math.min(K.sel.start, tok.start), end: Math.max(K.sel.end, tok.end), m: null, n };
      renderPicker(); return markLearnSel();
    }
    return pickToken(n);
  }
  const b = e.target.closest("[data-pk]");
  if (!b) return;
  if (b.dataset.pk === "close") return closePicker();
  if (b.dataset.pk === "mine" && K.sel && !K.busy) {
    const body = ankiPayload(false), line = K.line;
    K.busy = true; renderPicker();
    try {
      const r = await api("/api/anki/pick", { method: "POST", timeout: 60000,
        body: { ...body, line, start: K.sel.start, end: K.sel.end } });
      toast(`⛏ ${r.expression} → Anki (${(r.deck || "").split("::").pop()})${r.updated ? " — already there, so it got this line" : ""}`);
      const el = $(`.pl-line[data-i="${line}"]`, P.root);
      if (el) { el.classList.add("mined"); setTimeout(() => el.classList.remove("mined"), 2500); }
      K.busy = false;
      closePicker();
    } catch (err) { K.busy = false; renderPicker(); toast(err.message, true); }
  }
}
document.addEventListener("keydown", e => { if (e.key === "Escape" && !OtomeFocus.escTop && K.line >= 0 && view() === "player") closePicker(); });

// Learning → Setup shows the Anki settings in box
function mountAnki(box) {
  if (A.box !== box) {
    A.box = box;
    box.addEventListener("click", ankiClick);
  }
  A.open = true;
  renderAnki(); ankiStatus();
}
function renderAnki() {
  const box = A.box, st = A.st;
  if (!box || !A.open) return;
  if (!st) { box.innerHTML = `<p class="muted">Checking Anki…</p>`; return; }
  const s = st.settings || {}, v = k => esc(String(s[k] ?? ""));
  const badge = !st.connected ? `<span class="pill bad">Not connected</span> <small>${esc(st.error || "")}</small>`
    : `<span class="pill ready">Connected</span>${!st.deck_ok ? ` <small>The deck is made with the first card.</small>` : ""}
       ${!st.model_ok ? ` <span class="pill bad">No note type “${v("model")}”</span>` : ""}
       ${(st.missing_fields || []).length ? ` <span class="pill bad">Missing fields: ${esc(st.missing_fields.join(", "))}</span>` : ""}`;
  const opts = (id, list) => `<datalist id="${id}">${(list || []).map(x => `<option value="${esc(x)}">`).join("")}</datalist>`;
  box.innerHTML = `<div class="pl-anki-h"><b>⛏ Anki mining</b> ${badge}
      ${st.ffmpeg === false ? ` <span class="pill bad">FFmpeg isn't installed (Maintenance → Tools)</span>` : ""}
</div>
    <p class="muted">In <b>Learn</b>, click a word in the transcript and press ⛏ Mine: the card gets the word, its reading and
      definitions, this line's audio, the CD cover, the source and the English line, tagged <i>CD::title</i>, <i>Track03</i> and
      <i>OtomeAudioWeb</i>, in the deck below. Cards you add with Yomitan yourself (Shift-hover, Alt+E) get the same treatment;
      press <b>⛏ Fill Yomitan card</b> (or M) if one doesn't by itself.</p>
    <p>Words are looked up with ${st.yomitan ? `<span class="pill ready">Yomitan (API on)</span> — your own card format, dictionaries and pitch`
      : `<span class="pill planned">the built-in dictionaries</span> <small>(Dictionaries &amp; mining, below).
        With Firefox open and Yomitan's settings → General → <i>Enable Yomitan API</i> on, Yomitan does it instead, with your pitch dictionaries.</small>`}</p>
    <div class="pl-anki-grid">
      <label class="field"><span>Deck</span><input id="akDeck" list="akDecks" value="${v("deck")}"></label>
      <label class="field"><span>Note type</span><input id="akModel" list="akModels" value="${v("model")}"></label>
      <label class="field"><span>Audio before (s)</span><input id="akPadB" type="number" min="0" max="3" step="0.05" value="${v("pad_before")}"></label>
      <label class="field"><span>Audio after (s)</span><input id="akPadA" type="number" min="0" max="3" step="0.05" value="${v("pad_after")}"></label>
      <label class="pl-anki-check"><input type="checkbox" id="akAuto" ${s.auto ? "checked" : ""}> Fill in Yomitan's new cards automatically</label>
      <label class="field"><span>Look words up with</span><select id="akEngine">
        ${[["auto", "Yomitan when it's on, else built-in"], ["builtin", "Built-in dictionaries"], ["yomitan", "Yomitan only"]]
          .map(([k, l]) => `<option value="${k}" ${s.engine === k ? "selected" : ""}>${l}</option>`).join("")}</select></label>
    </div>
    <details class="pl-anki-more"><summary>Fields and address</summary><div class="pl-anki-grid">
      <label class="field"><span>Sentence field</span><input id="akFSent" value="${v("field_sentence")}"></label>
      <label class="field"><span>Audio field</span><input id="akFAudio" value="${v("field_audio")}"></label>
      <label class="field"><span>Picture field</span><input id="akFPic" value="${v("field_picture")}"></label>
      <label class="field"><span>Source field</span><input id="akFMisc" value="${v("field_misc")}"></label>
      <label class="field"><span>AnkiConnect address</span><input id="akUrl" value="${v("url")}"></label>
      <label class="field"><span>Yomitan API address</span><input id="akYUrl" value="${v("yomitan_url")}"></label>
      <label class="field"><span>Yomitan card format</span><input id="akFmt" value="${v("card_format")}"></label>
    </div></details>
    ${opts("akDecks", st.decks)}${opts("akModels", st.models)}
    <div class="pl-anki-btns"><button class="btn primary" data-anki="save">Save</button>
      <button class="btn" data-anki="check">Check connection</button></div>`;
}
async function ankiClick(e) {
  const b = e.target.closest("[data-anki]");
  if (!b) return;
  if (b.dataset.anki === "check") return ankiStatus();
  const val = id => $(id, A.box).value;
  try {
    await api("/api/anki/settings", { method: "POST", body: { deck: val("#akDeck"), model: val("#akModel"),
      pad_before: val("#akPadB"), pad_after: val("#akPadA"), auto: $("#akAuto", A.box).checked,
      field_sentence: val("#akFSent"), field_audio: val("#akFAudio"), field_picture: val("#akFPic"),
      field_misc: val("#akFMisc"), url: val("#akUrl"), yomitan_url: val("#akYUrl"), card_format: val("#akFmt"),
      engine: val("#akEngine") } });
    toast("Anki settings saved");
    ankiStatus();
  } catch (err) { toast(err.message, true); }
}

function setSize(n) {
  P.size = Math.max(16, Math.min(72, n));
  $("#plLines", P.root).style.setProperty("--pl-size", P.size + "px");
  $("#plListen", P.root).style.setProperty("--pl-size", P.size + "px");
  savePlayer();
}
function setFollow(on) {
  P.follow = on;
  $("#plFollow", P.root).classList.toggle("on", on);
  if (on) { P.userScroll = 0; scrollToLine(P.idx, true); }
  savePlayer();
}
function setMode(m) {
  const was = P.mode;
  P.mode = ["listen", "learn"].includes(m) ? m : "read";
  P.root.classList.toggle("is-listen", P.mode === "listen");
  P.root.classList.toggle("is-learn", P.mode === "learn");
  $("#plLines", P.root).hidden = P.mode === "listen";
  $("#plListen", P.root).hidden = P.mode !== "listen";
  for (const b of $$("[data-mode]", P.root)) b.classList.toggle("on", b.dataset.mode === P.mode);
  renderListen();
  // leaving Learning puts the plain lines back; entering it splits them as they come into view
  if (was !== P.mode && (was === "learn" || P.mode === "learn")) {
    applyLang();
    P.idx = -1;
    renderSummary();
    if (P.lines.length) renderPlayerLines();
  }
  if (P.mode !== "listen") scrollToLine(P.idx, true);
  savePlayer();
}
// Listen view: the current line large, the next one underneath
function renderListen() {
  const box = $("#plListen", P.root);
  if (!box || P.mode !== "listen") return;
  const t = currentTrack();
  if (!t) { box.innerHTML = `<p class="pl-hint">${P.cdId ? "Pick a track." : ""}</p>`; return; }
  if (!P.lines.length) {
    box.innerHTML = t.transcript ? `<p class="pl-hint">Loading transcript…</p>` :
      `<div class="pl-hint"><p>No transcript for this track yet.</p><button class="btn primary" data-go>Transcribe it…</button></div>`;
    return;
  }
  const cur = P.lines[P.idx], next = P.lines[P.idx + 1];
  const tw = (n, tag) => P.twins[n] ? `<${tag}>${esc(P.twins[n])}</${tag}>` : "";
  box.innerHTML = cur ? `<p class="pl-cur">${esc(cur.text)}${tw(P.idx, "em")}</p>${next ? `<p class="pl-next">${esc(next.text)}${tw(P.idx + 1, "small")}</p>` : ""}`
    : `<p class="pl-hint">${audio.paused ? "Press play — the lines appear here as they are spoken." : ""}</p>`;
}
function toggleFull() {
  if (document.fullscreenElement) document.exitFullscreen();
  else if (P.root.requestFullscreen) P.root.requestFullscreen().catch(() => toast("Full screen isn't available here.", true));
}

function fillPlayerCds(extra) {
  const sel = $("#plCd", P.root);
  const cds = state.cds.filter(c => c.audio_dir).sort((a, b) => a.title.localeCompare(b.title, "en", { numeric: true, sensitivity: "base" }));
  // a game tokuten's CD is kept out of the library (hidden); list it while it's the one being played
  const tk = (state.hiddenCds || []).filter(c => c.audio_dir && (c.id === extra || c.id === P.cdId));
  sel.innerHTML = [...tk, ...cds].map(c => `<option value="${c.id}">${esc(c.title)}</option>`).join("");
  cds.unshift(...tk);
  if (P.cdId && cds.some(c => c.id === P.cdId)) sel.value = P.cdId;
  return cds;
}

function renderPlayerEmpty() {
  P.root.innerHTML = "";
  P.built = false;
  P.root.innerHTML = `<div class="empty pl-empty"><h3>Nothing to play yet</h3>
    <p>Open a CD in the Library and link the folder that holds its audio files. It will appear here, with its transcript following along.</p>
    <button class="btn primary big" data-nav-go="library">Go to the Library</button></div>`;
}
P.root.addEventListener("click", e => { if (e.target.closest("[data-nav-go]")) showView("library"); });

// the CD most recently picked in either the Player or Transcription, so the two tabs open on the same one
var lastCd = null;
async function openPlayerCd(cdId) {
  const cd = cdById(cdId);
  if (!cd) return;
  lastCd = cdId;
  if (document.body.dataset.view === "player") renameView("#player/" + cdId);
  if (P.cdId !== cdId) {
    audio.pause(); audio.removeAttribute("src");
    P.cdId = cdId; P.path = null; P.lines = []; P.starts = []; P.ja = []; P.en = []; P.twins = []; P.idx = -1; P.token++;
  }
  $("#plCd", P.root).value = cdId;
  renderAutoNext();
  const src = coverSrc(cd);
  $("#plCover", P.root).innerHTML = src ? `<img src="${esc(src)}" alt="">` : NOTE_SVG;
  $("#plMeta", P.root).innerHTML = `<h2>${esc(cd.title)}</h2>${altTitle(cd) ? `<p class="jp">${esc(altTitle(cd))}</p>` : ""}
    ${(cd.voice_actors || []).length ? `<p class="va">${esc(cd.voice_actors.map(v => v.name).join(", "))}</p>` : ""}`;
  renderPlayerNow();
  $("#plTracks", P.root).innerHTML = `<li class="hint">Loading tracks…</li>`;
  try { await fetchAudio(cdId); } catch (e) { toast(e.message, true); }
  if (P.cdId !== cdId) return;
  renderPlayerTracks();
  renderPlayerLines();
  renderPlayerJob();
  renderSummary();
}

// hovering a track name: its file, and which subtitles / summary it has
const trackTip = t => [t.path, (t.langs || (t.transcript ? ["JP"] : [])).length
  ? "Subtitles: " + (t.langs || ["JP"]).map(c => LANG_TITLE[c] || c).join(", ") : "No subtitles yet",
  t.summary ? "Has a track summary" : ""].filter(Boolean).join("\n");
function renderPlayerTracks() {
  const d = trackCache[P.cdId], box = $("#plTracks", P.root);
  if (!d) return;
  if (d.error) { box.innerHTML = `<li class="err">${esc(d.error)}</li>`; return; }
  if (!d.tracks.length) { box.innerHTML = `<li class="hint">No audio files found in this folder.</li>`; return; }
  const draw = () => box.innerHTML = d.tracks.map(t => `<li class="${t.path === P.path ? "on" : ""}${t.listen && t.listen.played ? " heard" : ""}"><button type="button" data-path="${esc(t.path)}"${t.path === P.path ? ' aria-current="true"' : ""}>
    <span class="pl-ix" aria-hidden="true">${t.path === P.path && !audio.paused ? "❚❚" : "▶"}</span>
    <span class="pl-tn" title="${esc(trackTip(t))}">${t.folder ? `<small>${esc(t.folder)}\\</small>` : ""}${esc(t.name)}</span>
    ${listenMark(t)}
    ${t.transcript ? "" : `<span class="pl-tags"><span class="pill planned" title="No Japanese subtitles yet: make them on the Transcription tab">no subtitles</span></span>`}</button></li>`).join("");
  OtomeFocus.keep(box, draw);        // starting a track redraws the list; the keyboard stays on it
}
function renderPlayerNow() {
  const t = currentTrack();
  $("#plNow", P.root).textContent = t ? t.name : "Nothing playing";
  $("#plNowSub", P.root).textContent = t ? (cdById(P.cdId) || {}).title || "" : "Pick a track to start";
  renderSummary();
}
const sumKey = () => inLearn() ? "otome.sumOpenLearn" : "otome.sumOpen";
function renderSummary() {
  const box = $("#plSum", P.root), t = currentTrack(), s = t && t.summary;
  if (!box) return;
  if (!box.dataset.wired) {
    box.dataset.wired = "1";
    box.addEventListener("toggle", () => { if (!box.hidden) store.set(sumKey(), box.open); });
  }
  box.open = store.get(sumKey(), false) === true;
  box.hidden = !s;
  if (!s) return;
  const terms = Object.entries(s.terms || {});
  box.innerHTML = `<summary>Track summary${s.mood ? ` · <i>${esc(s.mood)}</i>` : ""}</summary>
    <p>${esc(s.summary)}</p>
    ${s.listener ? `<p class="muted">Listener: ${esc(s.listener)}</p>` : ""}
    ${(s.characters || []).length ? `<p class="muted">With ${esc(s.characters.join(", "))}</p>` : ""}
    ${terms.length ? `<p class="muted">${terms.map(([k, v]) => `<b>${esc(k)}</b> ${esc(v)}`).join(" · ")}</p>` : ""}`;
}
// a track's listening mark: ✓ heard (with a count past once), a bar for how much was heard so far, and
// "extra" on cast talks / comments, which a CD is finished without
function listenMark(t) {
  const l = t.listen;
  if (!l) return "";
  const extra = l.extra ? `<span class="pill lh-extra" title="Cast talk or comment: not needed to finish the CD">extra</span>` : "";
  if (l.played) return `${extra}<span class="lh-tick" title="Heard${l.played > 1 ? ` ${l.played} times` : ""}">✓${l.played > 1 ? `<small>${l.played}</small>` : ""}</span>`;
  if (l.part > 0.02) return `${extra}<span class="lh-part" title="${Math.round(l.part * 100)}% heard"><i style="width:${Math.round(l.part * 100)}%"></i></span>`;
  return extra;
}
const currentTrack = () => ((trackCache[P.cdId] || {}).tracks || []).find(t => t.path === P.path);

function renderPlayerLines() {
  const box = $("#plLines", P.root), t = currentTrack();
  if (!t) { box.innerHTML = `<div class="pl-hint"><p>${P.cdId ? "Pick a track." : ""}</p></div>`; return; }
  if (!P.lines.length) {
    box.innerHTML = t.transcript ? `<div class="pl-hint"><p>Loading transcript…</p></div>` :
      `<div class="pl-hint"><p>No transcript for this track yet.</p>
        <button class="btn primary" data-go>Transcribe it…</button></div>`;
    return;
  }
  box.innerHTML = `<div class="pl-pad"></div>` + P.lines.map((l, i) =>
    `<p class="pl-line" data-i="${i}" ${l.start != null ? `data-t="${l.start}"` : ""}><span class="pl-ts">${l.start != null ? fmtClock(l.start) : ""}</span><span class="pl-tx"><span class="pl-jt">${esc(l.text)}</span>${P.twins[i] ? `<em>${esc(P.twins[i])}</em>` : ""}</span></p>`).join("") + `<div class="pl-pad"></div>`;
  P.idx = -1;
  syncLine(true);
  renderListen();
  learnObserve();
  // Learning starts with the picker open on the line at the playhead (the first one for a new track), so it is
  // ready to click along without opening it first
  if (P.mode === "learn" && K.line < 0 && P.lines === P.ja) openPicker(Math.max(0, P.idx), -1, true);
}
async function loadLines() {
  const t = currentTrack(), token = ++P.token;
  P.ja = []; P.en = []; applyLang(); P.idx = -1;
  if (t && t.transcript) {
    const get = p => api(`/api/cds/${P.cdId}/transcript?path=${encodeURIComponent(p)}`).then(r => r.segments);
    try {
      // English is optional: a missing or unreadable one never hides the Japanese
      const [ja, en] = await Promise.all([get(t.transcript), t.translation ? get(t.translation).catch(() => []) : []]);
      if (token !== P.token) return;
      P.ja = ja; P.en = en;
      applyLang();      // plain-text scripts have no times: their lines start at Infinity
    } catch (e) { toast(e.message, true); }
  }
  if (token === P.token) renderPlayerLines();
}
// Japanese, English, or both — whichever the toggle asks for and the track has
// Learn shows the Japanese lines only; the Player keeps its own JP / EN choice
const lang = () => P.mode === "learn" || inLearn() ? "ja" : P.lang;
function applyLang() {
  const has = P.en.length > 0, ja = lang() !== "en" || !has;
  P.lines = ja ? P.ja : P.en;
  P.starts = P.lines.map(s => s.start == null ? Infinity : s.start);
  P.twins = [];
  if (ja && has && lang() === "both") {
    // the English cues come from the Japanese ones, so they pair up by position; hand-made files pair by time
    const starts = P.en.map(s => s.start == null ? Infinity : s.start);
    P.twins = P.lines.map((l, i) => {
      if (P.en.length === P.ja.length) return P.en[i].text;
      let lo = 0, hi = starts.length - 1, at = -1;
      while (lo <= hi) { const mid = (lo + hi) >> 1; if (starts[mid] <= (l.start ?? Infinity) + 0.05) { at = mid; lo = mid + 1; } else hi = mid - 1; }
      return at >= 0 ? P.en[at].text : "";
    });
  }
  const btn = $("#plLang", P.root);
  if (btn) {
    btn.hidden = !has;
    const now = LANG_LABEL[P.lang] || LANG_LABEL.both, next = LANG_LABEL[LANG_NEXT[P.lang] || "ja"];
    btn.textContent = now;
    btn.title = `Subtitle language: ${now}. Click for ${next}`;
    btn.setAttribute("aria-label", `Subtitle language: ${now}. Click to switch to ${next}`);
  }
}
// one button cycles the subtitle language: Japanese → Japanese with English → English → Japanese
const LANG_NEXT = { ja: "both", both: "en", en: "ja" };
const LANG_LABEL = { ja: "日本語", both: "JP + EN", en: "English" };
function setLang(lang) {
  P.lang = lang;
  applyLang();
  P.idx = -1;
  renderPlayerLines();
  M.line = "";
  savePlayer();
}

// browsers can't play these at all: FFmpeg (Maintenance → Tools) makes a playable copy once. Anything else that
// fails to load (OGG in older Safari, an odd WMA) tries the same conversion from the "error" handler below.
const NEEDS_CONVERT = /\.(ape|wv|tta|dsf|wma)$/i;
function playTrack(path, { t = 0, autoplay = true } = {}) {
  if (K.line >= 0 && P.path !== path) closePicker(false);
  if (P.path === path && audio.src) { if (autoplay) togglePlay(); return; }
  P.path = path; P.idx = -1; P.load = { t, autoplay };
  if (NEEDS_CONVERT.test(path)) convertTrack(path); else setSource(path, false);
  renderPlayerNow(); renderPlayerTracks();
  loadLines();
  savePlayer();
}
function setSource(path, converted) {
  const { t, autoplay } = P.load;
  audio.src = `/media/${P.cdId}?path=${encodeURIComponent(path)}${converted ? "&convert=1" : ""}`;
  // only if this is still the track: another click before it loaded must not jump the new one to t
  if (t) audio.addEventListener("loadedmetadata", () => { if (P.path === path) audio.currentTime = t; }, { once: true });
  if (autoplay) audio.play().catch(() => {});     // a file that won't play reports through the "error" event
}
async function convertTrack(path) {
  if (P.converting === path) return;
  P.converting = path;
  audio.removeAttribute("src"); audio.load();     // stop the previous track while this one converts
  const slow = setTimeout(() => { if (P.path === path) toast("Converting this track so the browser can play it…"); }, 800);
  try {
    await api(`/api/media/${P.cdId}/convert`, { method: "POST", body: { path }, timeout: 1800000 });
    if (P.path === path) setSource(path, true);
  } catch (e) {
    if (P.path === path) toast(e.message, true);
  } finally {
    clearTimeout(slow);
    if (P.converting === path) P.converting = null;
  }
}
function togglePlay() {
  if (!P.path) {
    const first = ((trackCache[P.cdId] || {}).tracks || [])[0];
    if (first) playTrack(first.path);
    return;
  }
  if (audio.paused) audio.play().catch(() => {}); else audio.pause();
}
function stepTrack(dir) {
  const list = (trackCache[P.cdId] || {}).tracks || [];
  const i = list.findIndex(t => t.path === P.path);
  const next = list[i + dir];
  if (next) playTrack(next.path);
  else if (dir < 0 && i >= 0) audio.currentTime = 0;
}
// Autoplay next is remembered per CD: on for a CD whose tracks run on into each other, off (stop after each
// track) for the rest. Kept in this browser's storage as {cdId: true}.
const autoNext = cd => cd != null && !!store.get("otome.autoNext", {})[cd];
function setAutoNext(cd, on) {
  if (cd == null) return;
  const all = store.get("otome.autoNext", {});
  if (on) all[cd] = true; else delete all[cd];
  store.set("otome.autoNext", all);
  renderAutoNext();
}
function renderAutoNext() {
  const b = P.built && $("#plAuto", P.root);
  if (!b) return;
  const on = autoNext(P.cdId);
  b.classList.toggle("on", on);
  b.setAttribute("aria-pressed", String(on));
}
function stepLine(dir) {
  const i = Math.max(0, Math.min(P.lines.length - 1, (P.idx < 0 ? 0 : P.idx) + dir));
  const l = P.lines[i];
  if (l && l.start != null) { audio.currentTime = l.start; syncLine(true); }
}

// which line is at the playhead
function lineAt(t) {
  const s = P.starts;
  let lo = 0, hi = s.length - 1, ans = -1;
  while (lo <= hi) {
    const mid = (lo + hi) >> 1;
    if (s[mid] <= t + 0.05) { ans = mid; lo = mid + 1; } else hi = mid - 1;
  }
  return ans;
}
function syncLine(force = false) {
  if (!P.lines.length) return;
  const i = lineAt(audio.currentTime);
  if (i === P.idx && !force) return;
  P.idx = i;
  renderListen();
  // Learning: an open picker moves on with the audio, so you can click along line by line
  if (P.mode === "learn" && K.line >= 0 && !K.busy && i >= 0 && i !== K.line && P.lines === P.ja) openPicker(i, -1, true);
  const box = $("#plLines", P.root);
  for (const el of $$(".pl-line.on, .pl-line.near", box)) el.classList.remove("on", "near");
  if (i < 0) return;
  for (let k = Math.max(0, i - 2); k <= Math.min(P.lines.length - 1, i + 2); k++) {
    const el = $(`.pl-line[data-i="${k}"]`, box);
    if (el) el.classList.add(k === i ? "on" : "near");
  }
  scrollToLine(i, force);
}
function scrollToLine(i, force) {
  if (i < 0 || !P.follow) return;
  if (!force && Date.now() - P.userScroll < 3000) return;     // they're reading elsewhere
  const box = $("#plLines", P.root), el = $(`.pl-line[data-i="${i}"]`, box);
  if (!el) return;
  box.scrollTo({ top: el.offsetTop - box.clientHeight / 2 + el.offsetHeight / 2, behavior: force ? "auto" : smooth() });
}

function tick() {
  P.raf = 0;
  if (view() !== "player") return;
  const d = audio.duration, t = audio.currentTime;
  $("#plCur", P.root).textContent = fmtClock(t);
  $("#plDur", P.root).textContent = fmtClock(d);
  if (!P.seeking && isFinite(d) && d > 0) $("#plSeek", P.root).value = Math.round(t / d * 1000);
  syncLine();
  if (Date.now() - P.saved > 5000) { P.saved = Date.now(); savePlayer(); }
  if (!audio.paused) P.raf = requestAnimationFrame(tick);
}
const view = () => { const v = document.body.dataset.view; return v === "learning" && document.body.dataset.ltab === "learn" ? "player" : v; };
function kick() { if (!P.raf && P.built) P.raf = requestAnimationFrame(tick); }

audio.addEventListener("play", () => {
  kick();
  $("#navDot").hidden = false;
  if (P.built) { $("#plPlay", P.root).textContent = "❚❚"; renderPlayerTracks(); }
});
audio.addEventListener("pause", () => {
  $("#navDot").hidden = true;
  if (P.built) { $("#plPlay", P.root).textContent = "▶"; renderPlayerTracks(); tick(); savePlayer(); }
});
audio.addEventListener("loadedmetadata", () => { if (P.built) tick(); });
audio.addEventListener("ended", () => { if (autoNext(P.cdId)) stepTrack(1); });
// tick() (which saves every 5 s) only runs on the Player tab: closing the app while listening elsewhere keeps the spot too
window.addEventListener("pagehide", () => { if (P.built && P.path) savePlayer(); });
document.addEventListener("visibilitychange", () => { if (document.hidden && P.built && P.path) savePlayer(); });
audio.addEventListener("error", () => {
  const src = audio.getAttribute("src");
  if (!src) return;
  // 4 = the browser doesn't support it (a network or decode error isn't helped by converting)
  if (audio.error?.code === 4 && !src.includes("&convert=1") && P.path && P.load) return convertTrack(P.path);
  toast("Couldn't play that file.", true);
});

// ---- Listening history (core/listening.py): each stretch of playing one track is sent every 30 s while it
// plays and when it stops. Only seconds actually played count as heard (a set of covered seconds, so seeking
// forward or replaying a part doesn't add to it); the PC decides whether the track counts as played.
const LH = { s: null, timer: 0 };
const LH_SEND_MS = 30000, LH_BREAK_MS = 5 * 60000, LH_MIN_HEARD = 5, LH_END_S = 30;
const lhId = () => `pc-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 8)}`;
function lhStart() {
  if (!P.cdId || !P.path) return;
  const s = LH.s;
  if (s && s.cd === P.cdId && s.track === P.path && !(s.pausedAt && Date.now() - s.pausedAt > LH_BREAK_MS)) {
    s.pausedAt = 0; s.last = audio.currentTime; return;
  }
  if (s) lhSend(true);
  LH.s = { cd: P.cdId, track: P.path, ext: lhId(), started: new Date().toISOString(), cover: new Set(),
           last: audio.currentTime, end: false, pausedAt: 0, sentHeard: -1, len: null };
}
function lhTick() {
  const s = LH.s;
  if (!s || audio.paused || audio.seeking || s.cd !== P.cdId || s.track !== P.path) return;
  const t = audio.currentTime, d = t - s.last;
  // a normal step forward at up to 2× speed; anything bigger is a seek, which isn't hearing
  if (d > 0 && d < 3) for (let k = Math.floor(s.last); k < Math.floor(t); k++) s.cover.add(k);
  s.last = t;
  if (isFinite(audio.duration) && audio.duration > 0) {
    s.len = audio.duration;
    if (t >= audio.duration - LH_END_S && s.cover.size) s.end = true;
  }
}
async function lhSend(final = false, beacon = false) {
  const s = LH.s;
  if (!s) return;
  if (final) LH.s = null;
  if (s.cover.size < LH_MIN_HEARD && !s.end) return;          // a click through a track isn't a listen
  if (s.cover.size === s.sentHeard && !final) return;
  s.sentHeard = s.cover.size;
  const here = s.cd === P.cdId && s.track === P.path;
  const body = { cd_id: s.cd, track: s.track, ext_id: s.ext, heard_s: s.cover.size, length_s: s.len, reached_end: s.end,
                 started_at: s.started, resume_t: here ? audio.currentTime : null };
  if (beacon && navigator.sendBeacon) {
    navigator.sendBeacon("/api/listens", new Blob([JSON.stringify(body)], { type: "application/json" }));
    return;
  }
  try {
    const { listen } = await api("/api/listens", { method: "POST", body, timeout: 30000 });
    lhApply(s.cd, listen);
  } catch { /* the next send carries the same stretch again */ }
}
function lhApply(cdId, listen) {
  if (!listen) return;
  const cd = cdById(cdId), before = cd && cd.listen;
  if (cd) cd.listen = listen;
  document.dispatchEvent(new CustomEvent("otome:listen", { detail: { cd: cdId, listen } }));
  // a track newly counted as played: re-read the tick marks (they cover the track's copies too)
  if (listen.played || !before || before.heard !== listen.heard || before.status !== listen.status) {
    if (trackCache[cdId]) fetchAudio(cdId).then(() => { if (P.cdId === cdId && P.built) renderPlayerTracks(); }).catch(() => {});
  }
}
audio.addEventListener("play", () => {
  lhStart();
  clearInterval(LH.timer);
  LH.timer = setInterval(() => { lhTick(); lhSend(); }, LH_SEND_MS);
});
audio.addEventListener("timeupdate", lhTick);
audio.addEventListener("seeked", () => { if (LH.s) LH.s.last = audio.currentTime; });
audio.addEventListener("pause", () => {
  clearInterval(LH.timer);
  lhTick();
  if (LH.s) { LH.s.pausedAt = Date.now(); lhSend(); }
});
// "ended" may also move on to the next track (Autoplay next, above): this stretch is done and reached the end
audio.addEventListener("ended", () => { if (LH.s) { LH.s.end = true; lhSend(true); } });
window.addEventListener("pagehide", () => { lhTick(); lhSend(true, true); });

// ---- English subtitles (Transcription tab): translate each track's transcript with a local LLM server or a
// web service. The engine settings are the Library's Translate options (same saved config).
const enTracks = () => ((trackCache[T.enCd] || {}).tracks || []);
function renderEnHead() {
  const sec = $("#txEn", T.root);
  if (!sec) return;
  const tracks = enTracks(), subs = tracks.filter(t => t.transcript), done = tracks.filter(t => (t.langs || []).some(c => c !== "JP"));
  sec.hidden = !T.enCd || !tracks.length;
  const busy = live(T.tr.job) || live(S.job);
  $("#txEnSum", T.root).textContent = !subs.length ? "Make Japanese subtitles first — they're what gets translated."
    : `${done.length} of ${subs.length} subtitled track${subs.length === 1 ? "" : "s"} translated`;
  const b = $("#txTrBtn", T.root);
  b.hidden = busy;
  b.textContent = T.tr.open ? "Hide" : "Translate…";
}
function renderTr() {
  const box = $("#txTr", T.root);
  if (!box) return;
  renderEnHead();
  const s = T.tr, c = trCfg, j = s.job, running = live(j), summing = live(S.job);
  const proving = live(PR.job) && PR.job.cd_id === T.enCd;
  box.hidden = !s.open && !running && !summing;
  if (!box.hidden && T.enScroll) { T.enScroll = false; requestAnimationFrame(() => $("#txEn", T.root).scrollIntoView({ block: "start", behavior: smooth() })); }
  if (box.hidden) { renderVoc(); return; }
  const e = s.engines || { web: [], presets: [] };
  const opts = (list, val) => list.map(o => `<option value="${esc(o.key)}" ${o.key === val ? "selected" : ""}>${esc(o.name)}</option>`).join("");
  const models = s.models === null ? `<option>Looking for models…</option>` : !s.models.length ? `<option value="">No models found</option>`
    : s.models.map(m => `<option value="${esc(m)}" ${m === c.model ? "selected" : ""}>${esc(m)}</option>`).join("");
  const bad = j && j.results.filter(r => !r.ok);
  const status = !j ? "" : running
    ? `<span class="pl-pulse"></span><span>${j.state === "queued" ? esc(j.phase || "Queued…") : j.phase ? `Collecting glossary and voice notes · ${esc(j.phase)}` : `Translating ${esc(j.track || "")} · ${Math.round(100 * (j.track_progress || 0))}% · track ${Math.min(j.done + 1, j.total)}/${j.total}`}</span>`
    : j.state === "error" ? `<span class="tr-err">${esc(j.error)}</span>`
    : `<span>${j.state === "cancelled" ? "Stopped" : "Done"}: ${j.results.length - bad.length} translated${bad.length ? ` · ${bad.length} skipped (${esc(bad[0].error)})` : ""}${minedNote(j)}</span>`;
  box.innerHTML = `
    <div class="pl-tr-row">
      <label><input type="radio" name="pltrkind" data-tr="kind" value="llm" ${c.kind === "llm" ? "checked" : ""}> Local LLM <small>LM Studio, Ollama…</small></label>
      <label><input type="radio" name="pltrkind" data-tr="kind" value="web" ${c.kind === "web" ? "checked" : ""}> Web <small>Google, MyMemory, DeepL</small></label>
    </div>
    ${c.kind === "llm" ? `<div class="pl-tr-row">
      <label>Server <select data-tr="preset">${opts(e.presets, c.preset)}<option value="custom" ${e.presets.some(p => p.key === c.preset) ? "" : "selected"}>Other…</option></select></label>
      <label class="grow">Address <input data-tr="base_url" value="${esc(c.base_url)}" spellcheck="false"></label>
      <label class="grow">Model <select data-tr="model" ${s.models && s.models.length ? "" : "disabled"}>${models}</select></label>
      <button class="link-btn" data-act="tr-models">↻ Refresh</button>
    </div>
    ${s.err ? `<p class="tr-err">${esc(s.err)} Start the server (in LM Studio: Developer → Start Server) and press Refresh.</p>` : ""}`
    : `<div class="pl-tr-row">
      <label>Service <select data-tr="web">${opts(e.web, c.web)}</select></label>
      ${c.web === "deepl" ? `<label class="grow">DeepL API key <input type="password" data-tr="deepl_key" value="${esc(c.deepl_key)}" autocomplete="off"></label>` : ""}
    </div>`}
    <div class="pl-tr-row">
      <label>Translate <select data-tr="scope"><option value="missing" ${s.scope === "missing" ? "selected" : ""}>every track without English</option><option value="selected" ${s.scope === "selected" ? "selected" : ""}>only the ticked tracks</option></select></label>
      <label><input type="checkbox" data-tr="force" ${s.force ? "checked" : ""}> Redo ones that already have English</label>
      <button class="btn primary" data-act="tr-run" ${running || proving ? "disabled" : ""}>Translate</button>
      ${running ? `<button class="btn ghost" data-act="tr-cancel">Stop</button>` : `<button class="link-btn" data-act="tr-close">Close</button>`}
    </div>
    ${status ? `<div class="pl-tr-status">${status}</div>` : ""}
    <p class="pl-tr-note">Saved as <i>track.en.srt</i> next to the audio, with the same timing. A local model needs a minute or two per track.</p>
    ${c.kind === "llm" ? `<div class="pl-tr-row">
      <span>Track summaries (same tracks and Redo setting as above)</span>
      <button class="btn" data-act="sum-run" ${summing ? "disabled" : ""}>Summarize</button>
      ${summing ? `<button class="btn ghost" data-act="sum-cancel">Stop</button>` : ""}
    </div>
    ${sumStatus() ? `<div class="pl-tr-status">${sumStatus()}</div>` : ""}
    <p class="pl-tr-note">The model writes a short English summary of each transcribed track (shown above the subtitles, saved as <i>track.summary.json</i>). Translating afterwards gives the model that summary, so it knows the scene.</p>` : ""}`;
  renderVoc();
}

// ---- vocabulary: glossary + voice notes for the translator
// a mined rule whose English side only spells the Japanese sound translates nothing, so the server drops it
const soundNote = j => (j && j.glossary_skipped ? ` <span class="muted" title="A rule whose English side only spells the Japanese sound (神隠し=Kamikakushi) translates nothing, so it was dropped: without it the model writes 'spirited away'.">· ${j.glossary_skipped} sound-only rule${j.glossary_skipped === 1 ? "" : "s"} dropped${j.skipped_rules && j.skipped_rules.length ? ` (${esc(j.skipped_rules[0])})` : ""}</span>` : "")
  + (j && j.tone_skipped ? ` <span class="muted" title="A voice note that describes the work instead of a speaker — the mood, the audience, one line per track title, a voice actor's tone — tells the translator nothing to follow, so it was dropped instead of saved.">· ${j.tone_skipped} voice note${j.tone_skipped === 1 ? "" : "s"} dropped${j.skipped_notes && j.skipped_notes.length ? ` (${esc(j.skipped_notes[0])})` : ""}</span>` : "");
function vocStatus(j) {
  if (!j) return "";
  if (live(j)) return `<span class="pl-pulse"></span><span>${j.state === "queued" ? "Queued…" : esc(j.phase || "Working…")} · step ${Math.min(j.done + 1, j.total)}/${j.total}</span>`;
  if (j.state === "error") return `<span class="tr-err">${esc(j.error)}</span>`;
  return `<span>${j.state === "cancelled" ? "Stopped" : "Done"}: ${j.glossary_added} new glossary line${j.glossary_added === 1 ? "" : "s"}, ${j.tone_added} voice note${j.tone_added === 1 ? "" : "s"}</span>`
    + soundNote(j)
    + (j.vndb_error ? ` <span class="tr-err">VNDB characters skipped: ${esc(j.vndb_error)}</span>` : "");
}
function renderVoc() {
  const box = $("#txVoc", T.root);
  if (!box) return;
  // shown whenever the local LLM is the engine (not only with Translate… open), so the glossary is always editable
  box.hidden = trCfg.kind !== "llm";
  if (box.hidden) return;
  const cd = cdById(T.enCd) || {}, running = live(V.job);
  if (V.global === null) loadGlobalGlossary();
  // someone typing in one of the boxes: never rebuild under them, but still fill in the other boxes and the
  // status as mining / name-learning adds to them (a focused button or checkbox doesn't count as typing)
  const typing = document.activeElement;
  if (box.contains(typing) && typing.matches("textarea, input:not([type=checkbox])")) {
    const vals = { glossary: cd.glossary || "", tone_notes: cd.tone_notes || "", global: V.global || "" };
    for (const t of box.querySelectorAll("textarea[data-voc]")) if (t !== typing && t.value !== vals[t.dataset.voc]) t.value = vals[t.dataset.voc];
    const st = $("#txVocStatus", box);
    if (st) st.innerHTML = vocStatus(V.job);
    const btn = box.querySelector('[data-act="voc-mine"], [data-act="voc-stop"]');
    if (btn && (btn.dataset.act === "voc-stop") !== running) btn.outerHTML = running
      ? `<button class="btn ghost" data-act="voc-stop">Stop</button>`
      : `<button class="btn" data-act="voc-mine" title="Reads this CD's catalogue details and its transcripts with the model chosen above">✦ Mine details + script</button>`;
    return;
  }
  box.innerHTML = `
    <div class="pl-voc-grid">
      <label>Glossary <small>日本語=English, one per line. Names and terms the translator must keep, with the meaning on the English side (神隠し=spirited away, never Kamikakushi); mined for you, yours to edit.</small>
        <textarea data-voc="glossary" rows="6" spellcheck="false" placeholder="例:  ヒロ=Hiro">${esc(cd.glossary || "")}</textarea></label>
      <label>Voice notes <small>How each person talks: register, the words they use for themselves and for you, their laugh. One line per speaker — the translator follows them literally. Made from the script; the catalogue entry only gives the names.</small>
        <textarea data-voc="tone_notes" rows="6" spellcheck="false" placeholder="ヒフミ (Hifumi): arrogant, teasing crow tengu — 俺 for himself, あんた／人間 for you, 〜ぜ／〜ねえ endings, laughs ふっふ; never sincere, never polite.">${esc(cd.tone_notes || "")}</textarea></label>
    </div>
    <div class="pl-tr-row">
      ${running ? `<button class="btn ghost" data-act="voc-stop">Stop</button>` : `<button class="btn" data-act="voc-mine" title="Reads this CD's catalogue details and its transcripts with the model chosen above">✦ Mine details + script</button>`}
      <label><input type="checkbox" data-voc="learn" ${V.learn ? "checked" : ""}> Learn names as it translates</label>
      <span class="pl-tr-status" id="txVocStatus">${vocStatus(V.job)}</span>
    </div>
    <details ${V.globalOpen ? "open" : ""}><summary>Global glossary <small>for every CD, ahead of this one's</small></summary>
      <textarea data-voc="global" rows="4" spellcheck="false" placeholder="ロマーナ=Romana">${esc(V.global || "")}</textarea></details>
    <p class="pl-tr-note">Sent to the local LLM with each batch of lines: only the glossary rules whose term appears in them, and the voice notes with every batch. The web services can't use it. What you type is never overwritten by mining.</p>`;
}
async function loadGlobalGlossary() {
  V.global = "";
  try { V.global = (await api("/api/glossary")).glossary; } catch { /* the box just stays empty */ }
  const t = $('#txVoc [data-voc="global"]', T.root);
  if (t && document.activeElement !== t) t.value = V.global;
}
async function onVocChange(e) {
  const k = e.target.dataset.voc;
  if (!k) return;
  if (k === "learn") { V.learn = e.target.checked; store.set("otome.learnNames", V.learn); return; }
  try {
    if (k === "global") V.global = (await api("/api/glossary", { method: "POST", body: { glossary: e.target.value } })).glossary;
    else {
      const upd = await api(`/api/cds/${T.enCd}`, { method: "PATCH", body: { [k]: e.target.value } });
      Object.assign(cdById(T.enCd) || {}, { glossary: upd.glossary, tone_notes: upd.tone_notes });
    }
  } catch (err) { toast(err.message, true); }
}
function onVocClick(e) {
  const b = e.target.closest("[data-act]");
  if (!b) return;
  if (b.dataset.act === "voc-mine") mineVoc();
  else if (b.dataset.act === "voc-stop" && V.job) api(`/api/vocab/${V.job.id}/cancel`, { method: "POST", body: {} }).catch(() => {});
}
async function mineVoc() {
  const c = trCfg;
  if (!c.model || (T.tr.models && !T.tr.models.includes(c.model)))
    return toast("Pick a model first — start your LLM server and press Refresh.", true);
  try {
    V.job = await api(`/api/cds/${T.enCd}/vocab/mine`, { method: "POST", body: { base_url: c.base_url, model: c.model } });
    pollVoc();
  } catch (err) { toast(err.message, true); }
  renderVoc();
}
// pull the CD's saved glossary / voice notes back from the server (mining and name-learning change them behind the page)
async function refreshVocCd() {
  const cdId = T.enCd;
  try {
    const fresh = await api(`/api/cds/${cdId}`);
    Object.assign(cdById(cdId) || {}, { glossary: fresh.glossary, tone_notes: fresh.tone_notes });
  } catch { /* keep what we have */ }
  if (T.enCd === cdId) renderVoc();
}
function pollVoc() {
  const before = V.job, cdId = T.enCd;
  clearTimeout(V.timer);
  if (!before) return;
  V.timer = setTimeout(async () => {
    let j;
    try { j = await api(`/api/jobs/${before.id}`, { timeout: 20000 }); } catch { return; }
    if (T.enCd !== cdId) return;
    V.job = j;
    const st = $("#txVocStatus", T.root);
    if (st) st.innerHTML = vocStatus(j);
    if (j.done !== before.done || !live(j)) await refreshVocCd();
    if (live(j)) pollVoc();
    else { renderVoc(); toast(j.state === "error" ? j.error : `Vocabulary: ${j.glossary_added} new glossary line${j.glossary_added === 1 ? "" : "s"}`, j.state === "error"); }
  }, 1500);
}
async function loadTrModels(force = false) {
  const s = T.tr;
  if (!s.engines) {
    try { s.engines = await api("/api/translate/engines"); }
    catch { s.engines = { web: [{ key: "auto", name: "Auto" }], presets: [] }; }
    renderTr();
  }
  if (trCfg.kind !== "llm" || (!force && s.models && s.modelsFor === trCfg.base_url)) return;
  const url = s.modelsFor = trCfg.base_url;
  s.models = null; s.err = ""; renderTr();
  let models = [], err = "";
  try { models = (await api(`/api/translate/models?url=${encodeURIComponent(url)}`, { timeout: 15000 })).models; }
  catch (e) { err = e.message; }
  if (s.modelsFor !== url) return;      // the address changed while we were asking
  s.models = models; s.err = err;
  if (models.length && !models.includes(trCfg.model)) { trCfg.model = models[0]; saveTr(); }
  renderTr();
}
function onTrChange(e) {
  const k = e.target.dataset.tr, s = T.tr;
  if (!k) return;
  const v = e.target.type === "checkbox" ? e.target.checked : e.target.value;
  if (k === "scope") s.scope = v;
  else if (k === "force") s.force = v;
  else {
    if (k === "preset") {
      const p = (s.engines ? s.engines.presets : []).find(x => x.key === v);
      trCfg.preset = v;
      if (p) trCfg.base_url = p.url;
    } else if (k === "base_url") {
      trCfg.base_url = v.trim();
      const p = (s.engines ? s.engines.presets : []).find(x => x.url === trCfg.base_url.replace(/\/$/, ""));
      trCfg.preset = p ? p.key : "custom";
    } else trCfg[k] = v;
    saveTr();
  }
  renderTr();
  if (k === "kind" || k === "preset" || k === "base_url") loadTrModels(k !== "kind");
}
function onTrClick(e) {
  const b = e.target.closest("[data-act]");
  if (!b) return;
  if (b.dataset.act === "tr-models") loadTrModels(true);
  else if (b.dataset.act === "tr-run") startTr();
  else if (b.dataset.act === "tr-close") { T.tr.open = false; renderTr(); }
  else if (b.dataset.act === "tr-cancel" && T.tr.job) api(`/api/subtranslate/${T.tr.job.id}/cancel`, { method: "POST", body: {} }).catch(() => {});
  else if (b.dataset.act === "sum-run") startSum();
  else if (b.dataset.act === "sum-cancel" && S.job) api(`/api/summarize/${S.job.id}/cancel`, { method: "POST", body: {} }).catch(() => {});
}
function sumStatus() {
  const j = S.job;
  if (!j) return "";
  const bad = j.results.filter(r => !r.ok);
  return live(j) ? `<span class="pl-pulse"></span><span>${j.state === "queued" ? "Queued…" : `Summarising ${esc(j.track || "")} · track ${Math.min(j.done + 1, j.total)}/${j.total}`}</span>`
    : j.state === "error" ? `<span class="tr-err">${esc(j.error)}</span>`
    : `<span>${j.state === "cancelled" ? "Stopped" : "Done"}: ${j.results.length - bad.length} summarised${bad.length ? ` · ${bad.length} skipped (${esc(bad[0].error)})` : ""}</span>`;
}
async function startSum() {
  const s = T.tr, c = trCfg;
  if (!c.model || (s.models && !s.models.includes(c.model)))
    return toast("Pick a model first — start your LLM server and press Refresh.", true);
  const body = { base_url: c.base_url, model: c.model, force: s.force };
  if (s.scope === "selected") {
    const paths = enTracks().filter(t => T.sel.has(t.path) && t.transcript).map(t => t.path);
    if (!paths.length) return toast("Tick tracks that have Japanese subtitles first.", true);
    body.paths = paths;
  }
  try {
    S.job = await api(`/api/cds/${T.enCd}/summarize`, { method: "POST", body });
    pollSum();
  } catch (err) { toast(err.message, true); }
  renderTr();
}
function pollSum() {
  const before = S.job, cdId = T.enCd;
  clearTimeout(S.timer);
  if (!before) return;
  S.timer = setTimeout(async () => {
    let j;
    try { j = await api(`/api/jobs/${before.id}`, { timeout: 20000 }); } catch { return; }
    if (T.enCd !== cdId) return;
    S.job = j;
    if (j.results.length !== before.results.length || !live(j)) {
      await loadTxData();
      if (P.built && P.cdId === cdId) { renderPlayerTracks(); renderSummary(); }
    }
    renderTr();
    if (live(j)) pollSum();
    else toast(j.state === "error" ? j.error : `Summaries: ${j.results.filter(r => r.ok).length} track${j.results.filter(r => r.ok).length === 1 ? "" : "s"} done`, j.state === "error");
  }, 1500);
}
// what was learned before translating (Translate selection mines glossary + voice notes first)
const minedNote = j => (j.tx_error ? ` · ${esc(j.tx_error)}` : "") + (!j.mine ? "" : j.vocab_error ? ` · glossary not collected (${esc(j.vocab_error)})`
  : ` · ${j.glossary_added} new glossary line${j.glossary_added === 1 ? "" : "s"}, ${j.tone_added} voice note${j.tone_added === 1 ? "" : "s"}` + soundNote(j));
// the request for /subtranslate from the saved Translate options; null (after a toast) when no model is picked
function trBody(mine) {
  const s = T.tr, c = trCfg;
  if (c.kind === "llm" && (!c.model || (s.models && !s.models.includes(c.model)))) {
    toast("Pick a model first — open Translate… below, start your LLM server and press Refresh.", true);
    return null;
  }
  const body = c.kind === "web" ? { engine: c.web, api_key: c.web === "deepl" ? c.deepl_key : undefined }
    : { engine: "llm", base_url: c.base_url, model: c.model };
  // quick (Translate selection): transcribe tracks with no Japanese subtitles first, then mine, then translate
  return Object.assign(body, { force: s.force, learn: V.learn, mine: !!mine, transcribe: !!mine });
}
// the app was started before Translate selection could transcribe: its server still turns unscripted tracks away
// (the page itself is read fresh from disk, so it can be newer than the server)
const STALE_TR = "Restart the app so Translate can transcribe CDs without subtitles first (it was started before this update).";
// quick = Translate selection: the ticked tracks, with glossary + voice notes collected first
async function startTr(quick = false) {
  if (live(PR.job) && PR.job.cd_id === T.cdId) {
    return toast("Proofreading this CD is still running — wait for it to finish.", true);
  }
  const s = T.tr, body = trBody(quick);
  if (!body) return;
  if (quick) {
    if (!T.sel.size) return toast("Tick the tracks to translate first.", true);
    body.paths = [...T.sel];
  } else if (s.scope === "selected") {
    const paths = enTracks().filter(t => T.sel.has(t.path) && t.transcript).map(t => t.path);
    if (!paths.length) return toast("Tick tracks that have Japanese subtitles first.", true);
    body.paths = paths;
  }
  try {
    s.job = await api(`/api/cds/${T.enCd}/subtranslate`, { method: "POST", body });
    pollTr();
    if (s.job.tx_job) { await pollJobs(); renderTxList(); renderTxWork(); renderTxQueue(); }     // transcribing first
  } catch (err) { toast(quick && /no transcript to translate/i.test(err.message) ? STALE_TR : err.message, true); }
  renderTr();
}
function pollTr() {
  const s = T.tr, before = s.job, cdId = T.enCd;
  clearTimeout(s.timer);
  if (!before) return;
  s.timer = setTimeout(async () => {
    let j;
    try { j = await api(`/api/jobs/${before.id}`, { timeout: 20000 }); } catch { return; }
    if (T.enCd !== cdId) return;
    s.job = j;
    const seen = new Set(before.results.filter(r => r.ok).map(r => r.path));
    const mine = P.cdId === cdId && j.results.some(r => r.ok && r.path === P.path && !seen.has(r.path));
    // the glossary / voice-note mining that runs before translating fills the boxes step by step
    const newTrack = j.results.length !== before.results.length || !live(j);
    if (newTrack || j.phase !== before.phase || j.done !== before.done) refreshVocCd();      // also names learned from the track just translated
    if (newTrack) {
      await loadTxData();
      if (P.built && P.cdId === cdId) {
        renderPlayerTracks();
        if (mine) loadLines();      // the track being played just got its English
      }
    }
    renderTr();
    if (!live(j)) renderTxActions();
    if (live(j)) pollTr();
    else toast(j.state === "error" ? j.error : `English subtitles: ${j.results.filter(r => r.ok).length} track${j.results.filter(r => r.ok).length === 1 ? "" : "s"} done`, j.state === "error");
  }, 1500);
}

// ---- Japanese proofreading (proofread.py): separate from translation, uses the Translate options' local LLM
function proofreadOpts() {
  const c = trCfg, s = T.tr;
  if (c.kind !== "llm") {
    toast("Proofreading needs the local LLM — choose Local LLM in Translate options.", true);
    return null;
  }
  if (!c.model || (s.models && !s.models.includes(c.model))) {
    toast("Pick a model first — open Translate… below, start your LLM server and press Refresh.", true);
    return null;
  }
  return { base_url: c.base_url, model: c.model };
}
async function startProofread(paths) {
  const opts = proofreadOpts();
  if (!opts) return;
  if (!paths || !paths.length) return toast("Tick tracks that have Japanese subtitles first.", true);
  if (live(PR.job) && PR.job.cd_id === T.cdId) return toast("This CD is already being proofread.", true);
  try {
    PR.job = await api(`/api/cds/${T.cdId}/proofread`, { method: "POST", body: { ...opts, paths } });
    renderTxActions();
    pollProofread();
  } catch (err) { toast(err.message, true); }
}
function pollProofread() {
  const before = PR.job, cdId = before && before.cd_id;
  clearTimeout(PR.timer);
  if (!before) return;
  PR.timer = setTimeout(async () => {
    let j;
    try { j = await api(`/api/jobs/${before.id}`, { timeout: 20000 }); } catch { return; }
    if (T.cdId !== cdId || !PR.job || PR.job.id !== before.id) return;
    PR.job = j;
    const settled = !live(j);
    if (j.done !== before.done || settled) {
      await loadTxData();
      if (T.cdId !== cdId) return;
      if (P.built && P.cdId === cdId) {
        renderPlayerTracks();
        const changed = new Set(j.results.filter(r => r.ok && r.changes).map(r => r.path));
        if (changed.has(P.path)) loadLines();
      }
    }
    renderTxActions();
    if (live(j)) return pollProofread();
    const done = j.results.filter(r => r.ok);
    const changed = done.reduce((n, r) => n + (r.changes || 0), 0);
    const changedTracks = done.filter(r => r.changes).length;
    const stale = done.filter(r => r.english_stale).length;
    const failed = j.results.filter(r => !r.ok).length;
    const skipped = (j.skipped || []).length;
    let msg;
    if (j.state === "error") msg = j.error || "Proofreading failed.";
    else if (j.state === "cancelled") msg = "Proofreading stopped.";
    else {
      msg = changed ? `Proofreading: ${changed} line${changed === 1 ? "" : "s"} changed in ${changedTracks} track${changedTracks === 1 ? "" : "s"}`
                    : "Proofreading: no changes";
      if (stale) msg += ` · ${stale} English track${stale === 1 ? "" : "s"} need re-translating`;
      if (skipped) msg += ` · ${skipped} skipped${j.skipped && j.skipped[0] ? ` (${j.skipped[0].reason})` : ""}`;
      if (failed) msg += ` · ${failed} failed`;
    }
    toast(msg, j.state === "error" || failed > 0);
    PR.job = null;
    renderTxActions();
  }, 1500);
}

function renderPlayerJob() {
  const box = $("#plJob", P.root);
  if (!box) return;
  const j = P.cdId && liveJobFor(P.cdId);
  if (!j) { box.hidden = true; return; }
  const pct = Math.round(100 * (j.track_progress || 0));
  box.hidden = false;
  box.innerHTML = `<span class="pl-pulse"></span><span>${j.state === "queued" ? "Transcription queued…" :
    `Transcribing ${esc(j.track || "")} · ${pct}% · track ${Math.min(j.done + 1, j.total)}/${j.total}`}
    <small>— new lines appear here as each track finishes</small></span>
    <button class="link-btn" data-go-tx>Open Transcription</button>`;
}
P.root.addEventListener("click", e => { if (e.target.closest("[data-go-tx]")) showView("transcribe", { cd: P.cdId }); });

document.addEventListener("otome:jobs", async e => {
  if (!P.built || !P.cdId) return;
  renderPlayerJob();
  const mine = [...e.detail.progressed, ...e.detail.finished].some(j => j.cd_id === P.cdId);
  if (!mine) return;
  const had = (currentTrack() || {}).transcript;
  try { await fetchAudio(P.cdId); } catch { return; }
  renderPlayerTracks();
  if (!had && (currentTrack() || {}).transcript) loadLines();
});
document.addEventListener("otome:cds", () => { if (P.built && view() === "player") fillPlayerCds(); });

document.addEventListener("keydown", e => {
  if (view() !== "player" || typing(e) || e.ctrlKey || e.metaKey || e.altKey || OtomeFocus.top()) return;
  const k = e.key;
  if (k === " " && e.target.closest("button:focus-visible, summary:focus-visible, a:focus-visible")) return;     // Space presses the button you tabbed to
  const act = {
    " ": togglePlay, ArrowLeft: () => { audio.currentTime = Math.max(0, audio.currentTime - (e.shiftKey ? 15 : 5)); },
    ArrowRight: () => { audio.currentTime += e.shiftKey ? 15 : 5; },
    "[": () => stepLine(-1), "]": () => stepLine(1), n: () => stepTrack(1), N: () => stepTrack(1),
    p: () => stepTrack(-1), P: () => stepTrack(-1), f: toggleFull, F: toggleFull, m: () => mineLine(), M: () => mineLine(),
  }[k];
  if (!act) return;
  e.preventDefault(); act(); syncLine(true);
});

views.player = {
  async show(opts = {}) {
    const linked = state.cds.filter(c => c.audio_dir);
    if (!linked.length) {
      if (!state.cds.length) { P.pending = opts; P.root.innerHTML = `<div class="loading">Loading…</div>`; P.built = false; return; }
      return renderPlayerEmpty();
    }
    if (!P.built) buildPlayer();
    linked.push(...fillPlayerCds(opts.cd).filter(c => !linked.includes(c)));
    let cdId = opts.cd;
    let resume = null;
    // Continue listening (Library) opens a CD at its saved spot
    const spot = id => { const l = (cdById(id) || {}).listen; return l && l.resume ? { cd: id, path: l.resume.track, t: l.resume.t } : null; };
    if (cdId && opts.resume) resume = spot(cdId);
    if (!cdId && !P.cdId && !(lastCd && linked.some(c => c.id === lastCd))) {
      // the newest spot from any device (listening history), else the one this browser kept from before it
      let last = null;
      try { last = (await api("/api/listening/last", { timeout: 15000 })).last; } catch { /* use the local one */ }
      for (const r of [last, P.resume]) {
        if (r && linked.some(c => c.id === r.cd)) { cdId = r.cd; resume = r; break; }
      }
    }
    P.resume = null;
    if (!cdId && !resume && lastCd && lastCd !== P.cdId && linked.some(c => c.id === lastCd)) cdId = lastCd;   // picked in Transcription
    if (!cdId) cdId = P.cdId && linked.some(c => c.id === P.cdId) ? P.cdId : linked[0].id;
    if (!linked.some(c => c.id === cdId)) { toast("That CD has no audio folder linked yet.", true); cdId = linked[0].id; }
    await openPlayerCd(cdId);
    if (resume && resume.path && currentTrack_exists(resume.path)) playTrack(resume.path, { t: resume.t || 0, autoplay: false });
    kick(); tick();
    if (!audio.paused || P.path) syncLine(true);
  },
  hide() { savePlayer(); },
};
// 📖 Learning → Learn borrows the Player's page: it moves into slot in Learning mode, and back to its own
// place for the Player. The audio element isn't in the page, so playback carries on either way.
const home = { parent: P.root.parentNode, next: P.root.nextSibling, mode: null };
async function enterLearn(slot, opts = {}) {
  if (P.root.parentNode !== slot) { slot.appendChild(P.root); }
  P.root.hidden = false;
  P.root.classList.add("in-learning");
  await views.player.show(opts);
  if (!P.built) return;
  if (P.mode !== "learn") home.mode = P.mode;
  setMode("learn");
}
function leaveLearn() {
  if (P.root.parentNode === home.parent) return;
  home.parent.insertBefore(P.root, home.next);
  P.root.classList.remove("in-learning");
  if (K.line >= 0) closePicker(false);
  if (P.built) renderSummary();
  P.root.hidden = document.body.dataset.view !== "player";
  if (P.built && P.mode === "learn") setMode(home.mode || "read");
  else if (P.built) { applyLang(); P.idx = -1; renderPlayerLines(); }   // back to the Player's own JP / EN choice
  savePlayer();
}
const playerShow = views.player.show;
views.player.show = function (opts = {}) {
  if (document.body.dataset.view === "player") leaveLearn();
  return playerShow.call(this, opts);
};
window.OtomeAudio = { enterLearn, leaveLearn, mountAnki, audio, cdById, pollJobs,
  liveCdIds: () => J.jobs.filter(live).map(j => j.cd_id) };
const currentTrack_exists = path => ((trackCache[P.cdId] || {}).tracks || []).some(t => t.path === path);
// state.cds can arrive after the tab was opened straight from the URL; in 📖 Learning → Learn the page then
// still has to switch into Learning mode (clickable words, the pick card), not stay a plain Player
document.addEventListener("otome:cds", () => {
  if (view() !== "player" || P.built) return;
  const o = P.pending || {};
  P.pending = null;
  if (P.root.classList.contains("in-learning")) enterLearn(P.root.parentNode, o);
  else views.player.show(o);
});

// ================================================================== TRANSCRIPTION
const T = { root: $("#viewTranscribe"), built: false, cdId: null, data: null, sel: new Set(), batch: new Set(),
  filter: null, q: "", opts: false, pending: null, liveHere: false,
  // English subtitles section: works on the CD chosen here (enCd), ticked tracks or every track without English
  tr: { open: false, models: null, modelsFor: "", err: "", engines: null, scope: "missing", force: false, job: null, timer: 0 },
  enCd: null, enKey: "", enScroll: false };

function buildTranscribe() {
  T.built = true;
  T.root.innerHTML = `<div class="tx">
    <aside class="tx-lib">
      <div class="tx-lib-h"><h2>Library</h2><span class="muted" id="txCount"></span>
        <button class="knob-btn tx-t-btn" id="txShowT" aria-pressed="false" title="Also show how many tracks of each CD have translated subtitles">
          <span class="knob"></span><span>Show translated</span></button></div>
      <input id="txQ" aria-label="Filter your CDs" class="tx-q" type="search" placeholder="Filter your CDs…" autocomplete="off">
      <div class="seg2" id="txFilter" role="group" aria-label="Filter">
        <button data-f="todo" class="on" title="CDs with an audio folder that still have tracks without subtitles">Needs subtitles</button><button data-f="done" title="CDs where every track already has subtitles">Has subtitles</button><button data-f="">All</button>
      </div>
      <div class="tx-list" id="txList"></div>
      <div class="tx-batch" id="txBatchBar" hidden>
        <button class="btn translate" id="txTrBatch" disabled title="Translate every track without English in the ticked CDs: tracks without Japanese subtitles are transcribed first, and each CD's glossary and voice notes are collected just before its turn">Translate selection</button>
        <span class="tx-batch-st" id="txTrBatchSt" hidden></span>
        <button class="btn primary" id="txBatch" disabled>Transcribe missing…</button>
        <button class="link-btn" id="txClear" hidden>Clear</button>
      </div>
    </aside>
    <section class="tx-main">
      <div class="tx-bar" id="txBar"></div>
      <div id="txOpts"></div>
      <div class="tx-work" id="txWork"></div>
      <section class="tx-vndb" id="txVndb"></section>
      <section class="tx-en" id="txEn" hidden>
        <div class="tx-en-h"><h3>🌐 Subtitle Translation</h3><span class="muted" id="txEnSum"></span>
          <button class="btn" id="txTrBtn">Translate…</button></div>
        <div class="pl-tr" id="txTr" hidden></div>
        <div class="pl-tr pl-voc" id="txVoc" hidden></div>
      </section>
      <div class="tx-queue" id="txQueue"></div>
    </section>
    <div class="trk-menu" id="txMenu" hidden></div>
    <div id="txCmp"></div>
  </div>`;
  const q = s => $(s, T.root);
  q("#txQ").addEventListener("input", e => { T.q = e.target.value.trim().toLowerCase(); renderTxList(); });
  q("#txFilter").addEventListener("click", e => {
    const b = e.target.closest("button"); if (!b) return;
    T.filter = b.dataset.f; store.set("otome.txFilter2", T.filter); renderTxList();
  });
  q("#txList").addEventListener("click", e => {
    const row = e.target.closest(".tx-cd");
    if (!row) return;
    const id = +row.dataset.id;
    if (e.target.closest("input[type=checkbox]")) {
      e.target.checked ? T.batch.add(id) : T.batch.delete(id);
      return renderTxBatch();
    }
    selectTxCd(id);
  });
  q("#txClear").addEventListener("click", () => { T.batch.clear(); renderTxList(); });
  q("#txShowT").addEventListener("click", () => { T.showT = !T.showT; store.set("otome.txShowT", T.showT); renderTxList(); });
  q("#txBatch").addEventListener("click", runBatch);
  q("#txTrBatch").addEventListener("click", runTrBatch);
  q("#txTrBatchSt").addEventListener("click", e => {
    if (e.target.closest("[data-trb-stop]")) TB.jobs.filter(live).forEach(j => api(`/api/subtranslate/${j.id}/cancel`, { method: "POST", body: {} }).catch(() => {}));
  });
  q("#txBar").addEventListener("change", onTxSetting);
  q("#txOpts").addEventListener("change", onTxSetting);
  const toggleOpts = e => {
    if (e.target.closest("[data-opts]")) { T.opts = !T.opts; T.optsAnim = T.opts; renderTxBar(); }
    else if (e.target.closest("[data-tour-open]") && T.opts) { T.opts = false; renderTxBar(); }   // the how-to points at the Options button
  };
  q("#txBar").addEventListener("click", toggleOpts);
  q("#txBar").addEventListener("click", e => {      // Model → Download (the bar is redrawn every poll, so delegate)
    const b = e.target.closest("[data-winstall]");
    if (b && !b.disabled) startInstall(b.dataset.winstall);
  });
  document.addEventListener("click", e => { for (const d of $$("details.tx-menu[open]", T.root)) if (!d.contains(e.target)) d.open = false; });
  q("#txOpts").addEventListener("click", toggleOpts);
  document.addEventListener("keydown", e => { if (e.key === "Escape" && !OtomeFocus.escTop && T.opts && view() === "transcribe") { T.opts = false; renderTxBar(); } });
  q("#txWork").addEventListener("click", onWorkClick);
  q("#txMenu").addEventListener("click", e => {
    const b = e.target.closest("[data-menu]");
    if (!b || b.disabled) return;
    closeTrackMenu();
    const path = $("#txMenu", T.root).dataset.path;
    if (b.dataset.menu === "compare") openCompare(path);
    else if (b.dataset.menu === "proofread") startProofread([path]);
    else if (b.dataset.menu === "redo") transcribePaths(cdById(T.cdId), [path]);
    else if (b.dataset.menu === "delete") deleteTranscript(path);
  });
  document.addEventListener("click", e => { if (!e.target.closest("#txMenu, [data-act=more]")) closeTrackMenu(); });
  document.addEventListener("scroll", closeTrackMenu, true);
  q("#txCmp").addEventListener("click", onCmpClick);
  q("#txCmp").addEventListener("input", onCmpInput);
  document.addEventListener("keydown", e => {
    if (e.key !== "Escape" || OtomeFocus.escTop || view() !== "transcribe") return;
    closeTrackMenu();
    if (C.open) closeCompare();
  });
  window.addEventListener("beforeunload", e => { if (C.open && (C.dirty.ja || C.dirty.en)) e.preventDefault(); });
  q("#txWork").addEventListener("input", e => { if (T.pr && e.target.matches("[data-pr]")) T.pr.text = e.target.value; });
  q("#txWork").addEventListener("change", e => { if (T.pr && e.target.matches("[data-pr-keep]")) T.pr.keep = e.target.checked; });
  q("#txTrBtn").addEventListener("click", () => { T.tr.open = !T.tr.open; renderTr(); if (T.tr.open) loadTrModels(); });
  q("#txTr").addEventListener("click", onTrClick);
  q("#txTr").addEventListener("change", onTrChange);
  q("#txVndb").addEventListener("click", onVndbClick);
  q("#txVoc").addEventListener("change", onVocChange);
  q("#txVoc").addEventListener("click", onVocClick);
  q("#txVoc").addEventListener("toggle", e => { if (e.target.matches("details")) V.globalOpen = e.target.open; }, true);
  q("#txWork").addEventListener("change", e => {
    const t = e.target;
    if (t.dataset.track !== undefined) { t.checked ? T.sel.add(t.dataset.track) : T.sel.delete(t.dataset.track); renderTxActions(); }
    if (t.dataset.all !== undefined) {
      T.sel = t.checked ? new Set(((T.data || {}).tracks || []).map(x => x.path)) : new Set();
      renderTxWork();
    }
  });
  q("#txWork").addEventListener("submit", e => {
    const f = e.target.closest("[data-paste]");
    if (!f) return;
    e.preventDefault();
    const dir = f.dir.value.trim();
    if (dir) linkTx(dir);
  });
  q("#txQueue").addEventListener("click", async e => {
    const stop = e.target.closest("[data-stop]");
    if (stop) { await api(`/api/transcribe/${stop.dataset.stop}/cancel`, { method: "POST", body: {} }); pollJobs(); return; }
    const sel = e.target.closest("[data-cd]");
    if (sel) selectTxCd(+sel.dataset.cd);
  });
  T.filter = store.get("otome.txFilter2", "todo");
  T.showT = store.get("otome.txShowT", true);
}

async function onTxSetting(e) {
  const k = e.target.dataset.wopt;
  if (!k) return;
  const v = e.target.type === "checkbox" ? e.target.checked : e.target.tagName === "SELECT" ? e.target.value : +e.target.value;
  try {
    const r = await api("/api/whisper/settings", { method: "POST", body: { [k]: v } });
    J.whisper.settings = r.settings;
    if (k === "prefer_nosfx" && T.cdId) await loadTxData();
  } catch (err) { toast(err.message, true); }
  renderTxBar(); renderTxWork();
}

function txStatus(cd) {
  const ov = state.overview[cd.id], job = liveJobFor(cd.id);
  if (!cd.audio_dir) return { cls: "none", text: "No audio folder yet" };
  if (job) return { cls: "busy", text: job.state === "queued" ? "Queued…" : `Transcribing ${job.done}/${job.total}` };
  if (!ov) return { cls: "", text: "Scanning…" };
  if (ov.error) return { cls: "err", text: ov.error };
  if (!ov.tracks) return { cls: "none", text: "No audio files found" };
  return { cls: ov.missing ? "todo" : "ok", text: ov.missing ? `Subtitles ${ov.done}/${ov.tracks}` : `All ${ov.tracks} tracks have subtitles`,
    pct: ov.tracks ? ov.done / ov.tracks : 0, tText: `Translated ${ov.translated || 0}/${ov.tracks}`, tPct: ov.tracks ? (ov.translated || 0) / ov.tracks : 0 };
}
function renderTxList() {
  const box = $("#txList", T.root);
  if (!box) return;
  if (T.filter == null || T.filter === "owned" || T.filter === "linked") T.filter = "todo";      // old saved filters: you can only transcribe what has audio
  $$("#txFilter button", T.root).forEach(b => b.classList.toggle("on", b.dataset.f === (T.filter || "")));
  $("#txShowT", T.root).setAttribute("aria-pressed", String(!!T.showT));
  let cds = state.cds;
  if (T.filter === "done") cds = cds.filter(c => c.audio_dir && state.overview[c.id] && state.overview[c.id].tracks && !state.overview[c.id].missing);
  if (T.filter === "todo") cds = cds.filter(c => c.audio_dir && (!state.overview[c.id] || state.overview[c.id].missing));
  if (T.q) cds = cds.filter(c => [c.title, c.title_jp, c.series, c.label, c.catalog_no].join(" ").toLowerCase().includes(T.q));
  cds = [...cds].sort((a, b) => (!!b.audio_dir - !!a.audio_dir) || a.title.localeCompare(b.title, "en", { numeric: true, sensitivity: "base" }));
  $("#txCount", T.root).textContent = `${cds.length} CD${cds.length === 1 ? "" : "s"}`;
  const CAP = 250;
  box.innerHTML = !state.cds.length ? `<p class="hint">Your library is empty — add CDs in the Library tab first.</p>` :
    !cds.length ? `<p class="hint">No CDs match.${T.filter ? " Try the “All” filter." : ""}</p>` :
    cds.slice(0, CAP).map(cd => {
      const st = txStatus(cd), src = coverSrc(cd);
      return `<div class="tx-cd ${cd.id === T.cdId ? "on" : ""}" data-id="${cd.id}" role="button" tabindex="0" data-kb>
        <input type="checkbox" ${T.batch.has(cd.id) ? "checked" : ""} ${cd.audio_dir ? "" : "disabled"} aria-label="Select ${esc(cd.title)} for batch">
        ${src ? `<img class="thumb" loading="lazy" src="${esc(src)}" alt="">` : `<div class="thumb"></div>`}
        <div class="tx-cd-t"><div class="t">${esc(cd.title)}</div>
          <div class="s ${st.cls}">${esc(st.text)}${T.showT && st.tText ? ` · <span class="t-count">${esc(st.tText)}</span>` : ""}</div>
          ${T.showT && st.tPct != null ? `<div class="tx-prog t" title="${esc(st.tText)} tracks"><div style="width:${Math.round(st.tPct * 100)}%"></div></div>` : ""}
          ${st.pct != null ? `<div class="tx-prog"><div style="width:${Math.round(st.pct * 100)}%"></div></div>` : ""}</div></div>`;
    }).join("") + (cds.length > CAP ? `<p class="hint">Showing the first ${CAP} — type in the filter to narrow it.</p>` : "");
  renderTxBatch();
}
function renderTxBatch() {
  const n = T.batch.size, b = $("#txBatch", T.root);
  b.disabled = !n;
  b.textContent = n ? `Transcribe missing in ${n} CD${n === 1 ? "" : "s"}` : "Transcribe missing…";
  $("#txBatchBar", T.root).hidden = !n && !TB.jobs.length;
  $("#txClear", T.root).hidden = !n;
  const tb = $("#txTrBatch", T.root), busy = TB.jobs.some(live);
  tb.disabled = !n || busy;
  tb.textContent = busy ? "Translating…" : n ? `Translate ${n} CD${n === 1 ? "" : "s"}` : "Translate selection";
  renderTrBatchSt();
}

// ---- Translate selection (Library side): every track without English in each ticked CD. The server runs one
// translation at a time, and each job collects its CD's glossary + voice notes right before translating it.
const TB = { jobs: [], timer: 0 };
function renderTrBatchSt() {
  const box = $("#txTrBatchSt", T.root);
  if (!box) return;
  const jobs = TB.jobs, cur = jobs.find(j => j.state === "running") || jobs.find(j => live(j) && j.phase);
  box.hidden = !jobs.length;
  if (!jobs.length) return;
  const fin = jobs.filter(j => !live(j)).length;
  box.innerHTML = jobs.some(live)
    ? `<span class="pl-pulse"></span><span>CD ${Math.min(fin + 1, jobs.length)}/${jobs.length} · ${cur ? `${esc(cur.title)} · ${cur.phase ? `${cur.state === "queued" ? "" : "glossary + voice: "}${esc(cur.phase)}` : `track ${Math.min(cur.done + 1, cur.total)}/${cur.total}`}` : "Queued…"}</span>
       <button class="link-btn" data-trb-stop>Stop</button>`
    : `<span>Translated ${jobs.reduce((n, j) => n + j.results.filter(r => r.ok).length, 0)} tracks in ${jobs.length} CD${jobs.length === 1 ? "" : "s"}</span>`;
}
async function runTrBatch() {
  const body = trBody(true);
  if (!body) return;
  const jobs = [], errs = [];
  let skipped = 0, stale = false;
  for (const id of T.batch) {
    try { jobs.push(await api(`/api/cds/${id}/subtranslate`, { method: "POST", body })); }
    catch (err) {
      if (/already has English|already have English/i.test(err.message)) skipped++;
      else if (/no transcript to translate/i.test(err.message)) stale = true;
      else errs.push(`${(cdById(id) || {}).title || id}: ${err.message}`);
    }
  }
  if (errs.length) console.warn("Translate batch errors", errs);
  toast([jobs.length && `Translating ${jobs.length} CD${jobs.length === 1 ? "" : "s"}`, skipped && `${skipped} with nothing to translate`,
    errs.length && `${errs.length} failed (${errs[0]})`].filter(Boolean).join(" · ") || "Nothing to do", !!errs.length);
  if (stale) toast(STALE_TR, true);      // last, so it's the toast left showing
  TB.jobs = jobs;
  if (jobs.some(j => j.tx_job)) { await pollJobs(); renderTxList(); renderTxQueue(); }     // some are transcribing first
  const here = jobs.find(j => j.cd_id === T.enCd);
  if (here) { T.tr.job = here; pollTr(); renderTr(); renderTxActions(); }
  renderTxBatch();
  pollTrBatch();
}
function pollTrBatch() {
  clearTimeout(TB.timer);
  if (!TB.jobs.some(live)) return;
  TB.timer = setTimeout(async () => {
    const before = TB.jobs;
    TB.jobs = await Promise.all(before.map(j => live(j) ? api(`/api/jobs/${j.id}`, { timeout: 20000 }).catch(() => j) : j));
    if (TB.jobs.some((j, i) => j.results.length !== before[i].results.length || live(j) !== live(before[i]))) loadOverview();   // SRT-T counts
    if (!TB.jobs.some(live)) {
      const ok = TB.jobs.reduce((n, j) => n + j.results.filter(r => r.ok).length, 0), bad = TB.jobs.filter(j => j.state === "error");
      toast(`English subtitles: ${ok} track${ok === 1 ? "" : "s"} in ${TB.jobs.length} CD${TB.jobs.length === 1 ? "" : "s"}${bad.length ? ` · ${bad[0].title}: ${bad[0].error}` : ""}`, !!bad.length);
    }
    renderTxBatch();
    pollTrBatch();
  }, 2000);
}

async function runBatch() {
  const ids = [...T.batch];
  let started = 0, nothing = 0; const errs = [];
  for (const id of ids) {
    try { await api(`/api/cds/${id}/transcribe`, { method: "POST", body: {} }); started++; }
    catch (err) {
      if (/already has a transcript|Every track/i.test(err.message)) nothing++;
      else errs.push(`${(cdById(id) || {}).title || id}: ${err.message}`);
    }
  }
  T.batch.clear();
  toast([started && `Queued ${started} CD${started === 1 ? "" : "s"}`, nothing && `${nothing} already complete`, errs.length && `${errs.length} failed`].filter(Boolean).join(" · ") || "Nothing to do", !!errs.length);
  if (errs.length) console.warn("Batch errors", errs);
  await pollJobs();
  renderTxList(); renderTxQueue(); renderTxWork();
}

async function selectTxCd(id, preselect) {
  lastCd = id;
  T.cdId = id; T.data = null; T.sel = new Set();
  renderTxList(); renderTxWork();
  await loadTxData(preselect);
  const row = $(`.tx-cd[data-id="${id}"]`, T.root);
  if (row) row.scrollIntoView({ block: "nearest" });
}
async function loadTxData(preselect) {
  const id = T.cdId;
  if (!id) return;
  try {
    const d = await fetchAudio(id);
    if (T.cdId !== id) return;
    T.data = d;
    if (T.enCd !== id) {
      T.enCd = id; T.enKey = "";
      T.tr.job = null; clearTimeout(T.tr.timer);
      S.job = null; clearTimeout(S.timer);
      V.job = null; clearTimeout(V.timer);
      PR.job = null; clearTimeout(PR.timer);
      if (live(d.tjob)) { T.tr.job = d.tjob; pollTr(); }
      if (live(d.pjob)) { PR.job = d.pjob; pollProofread(); }
      if (live(d.vjob)) { V.job = d.vjob; pollVoc(); }
      if (live(d.sjob)) { S.job = d.sjob; pollSum(); }
    }
    const keep = new Set([...T.sel].filter(p => d.tracks.some(t => t.path === p)));
    T.sel = preselect ? new Set([preselect]) : keep.size ? keep : new Set(d.tracks.filter(t => !t.transcript && !t.alt_mix).map(t => t.path));
  } catch (e) { toast(e.message, true); }
  renderTxWork();
}
async function linkTx(dir) {
  try { await linkFolder(T.cdId, dir); await loadTxData(); renderTxList(); }
  catch (err) { toast(err.message, true); }
}

T.root.addEventListener("click", async e => {
  const b = e.target.closest("[data-whisper-install]"); if (!b) return;
  b.disabled = true;
  try { await api("/api/tools/install", { method: "POST", body: { key: "whisper" } }); toast("The installer is open in its own window."); }
  catch (err) { toast(/unknown tool/i.test(err.message) ? "Restart the app first, then press this again." : err.message, true); }
  b.disabled = false;
});
function whisperReady() {
  const w = J.whisper;
  if (!w) return { ok: false, why: "loading" };
  if (!w.status.installed) return { ok: false, why: "install" };
  const cur = w.status.models.find(m => m.key === w.settings.model);
  if (!w.status.models.some(m => m.downloaded)) return { ok: false, why: "nomodel" };
  if (!cur || !cur.downloaded) return { ok: false, why: "pick" };
  return { ok: true };
}
function renderTxBar() {
  const bar = $("#txBar", T.root), w = J.whisper;
  if (!bar) return;
  if (!w) { bar.innerHTML = `<span class="hint" style="margin:0">Checking Whisper…</span>`; $("#txOpts", T.root).innerHTML = ""; return; }
  const ws = w.status, st = w.settings, models = ws.models;
  const busy = J.jobs.some(live);
  if (!ws.installed) {
    bar.innerHTML = `<div class="err" style="margin:0;width:100%"><b>Making subtitles needs a one-time install.</b>
        <p>The app uses a free speech recogniser called Whisper (about 1 GB, plus a model you choose). It runs on this PC. The installer opens in its own window; when it has finished, restart the app.</p>
        <button class="btn primary" data-whisper-install>Open the installer</button>
        ${ws.error && !/ModuleNotFoundError|No module named/i.test(ws.error) ? `<details><summary>Technical details</summary>${esc(ws.error)}</details>` : ""}</div>`;
    $("#txOpts", T.root).innerHTML = ""; return;
  }
  const cur = models.find(m => m.key === st.model);
  const inst = ws.install || { state: "idle" };
  const liveI = inst.state === "downloading" || inst.state === "converting";
  const mine = liveI && inst.key === st.model;
  const pct = mine && inst.total ? Math.min(100, Math.round(1000 * inst.done / inst.total) / 10) : 0;
  const converting = mine && /convert/i.test(inst.phase || "");
  let download = "";
  if (mine) {          // the model in the dropdown is the one being fetched: show it here, not in a corner
    download = `<div style="margin:0;width:100%"><p class="hint" style="margin:0 0 4px">${esc(inst.phase || "Downloading…")}
        ${inst.done ? fmtSize(inst.done) : ""}${inst.total ? ` / ${fmtSize(inst.total)}` : ""}${converting ? "" : inst.total ? ` · ${pct}%` : ""}</p>
      <div class="progress"><div style="width:${converting || !inst.total ? 100 : pct}%"></div></div></div>`;
  } else if (liveI) {   // another model is downloading; this one can still be picked
    const other = models.find(m => m.key === inst.key);
    download = `<p class="hint" style="margin:0;width:100%">Downloading ${esc(other ? other.name : inst.key)}…</p>`;
  } else if (inst.state === "error" && inst.key === st.model) {
    download = `<div class="err" style="margin:0;width:100%">Download failed: ${esc(inst.error)}
      <button class="btn" data-winstall="${esc(st.model)}">Try again</button></div>`;
  } else if (cur && !cur.downloaded) {
    download = `<div style="margin:0;width:100%"><p class="hint" style="margin:0 0 4px">${esc(cur.name)} isn't installed.
      Download it once and the app keeps it.</p>
      <button class="btn" data-winstall="${esc(cur.key)}">Download ${esc(cur.size)}</button></div>`;
  } else if (!models.some(m => m.downloaded)) {
    download = `<div class="err" style="margin:0;width:100%">No Whisper model is installed yet — pick one above and press Download.</div>`;
  }
  bar.innerHTML = `<label class="field"><span>Model</span><select data-wopt="model" ${busy ? "disabled" : ""}>${models.map(m =>
      `<option value="${esc(m.key)}" ${m.key === st.model ? "selected" : ""}>${esc(m.name)}${m.downloaded ? "" : " (not installed)"}</option>`).join("")}</select></label>
    <p class="tx-note" title="${esc(cur ? cur.note : "")}">Runs on ${ws.device === "cuda" && st.device !== "cpu" ? "your GPU" : "the CPU (slow)"} · Japanese → Japanese · <b>.srt ${st.next_to_audio ? "next to the audio" : "in the app's data folder"}</b></p>
    <button class="btn opts-btn ${T.opts ? "on" : ""}" data-opts aria-expanded="${!!T.opts}">⚙ Options</button>
    <button class="btn help-btn" data-tour-open="transcribe" title="How to make subtitles, step by step" aria-label="How to make subtitles">?</button>
    ${download}`;
  // progress polls redraw the bar every second while a job runs; rebuilding an unchanged panel would close an
  // open dropdown (Run on) and drop focus, so only replace it when its contents actually change
  const box = $("#txOpts", T.root), html = T.opts ? optionsHTML(st) : "";
  const key = html.replace("a-opts slide", "a-opts ");   // the slide-in class alone isn't a change
  if (key !== T.optsHtml || !box.firstChild !== !html) { box.innerHTML = html; T.optsHtml = key; }
}
async function startInstall(key) {
  try {
    const r = await api("/api/whisper/install", { method: "POST", body: { key } });
    if (r.status) J.whisper = { ...(J.whisper || {}), status: r.status };
    renderTxBar();
    watchInstall(key);
  } catch (e) { toast(e.message, true); }
}
// one poll a second until the download ends, then pick the model that was just installed
function watchInstall(key) {
  clearInterval(T.instTimer);
  T.instTimer = setInterval(async () => {
    let r;
    try { r = await api("/api/whisper", { timeout: 30000 }); }
    catch (e) { clearInterval(T.instTimer); T.instTimer = 0; toast(e.message, true); return; }
    J.whisper = { ...(J.whisper || {}), status: r.status, settings: r.settings };
    const inst = r.status.install || {};
    renderTxBar();
    if (inst.state === "downloading" || inst.state === "converting") return;
    clearInterval(T.instTimer); T.instTimer = 0;
    if (inst.state === "done") {
      try {
        const s = await api("/api/whisper/settings", { method: "POST", body: { model: key } });
        J.whisper.settings = s.settings;
      } catch { /* installed but not selected: the dropdown still offers it */ }
      toast("Model installed — it's selected now.");
    } else if (inst.state === "error") toast(inst.error || "Download failed.", true);
    renderTxBar(); renderTxWork();
  }, 1000);
}

function optionsHTML(st) {
  const have = ((J.whisper || {}).status || {}).models || [];
  const mine = have.find(m => m.key === st.model);
  const words = !mine || mine.words !== false;      // a distilled model can't align words at all
  const chk = (k, label, note, off) => `<label class="a-opt${off ? " off" : ""}"><input type="checkbox" data-wopt="${k}" ${st[k] ? "checked" : ""} ${off ? "disabled" : ""}>
    <span><b>${label}</b><small>${note}</small></span></label>`;
  const anim = T.optsAnim; T.optsAnim = false;   // slide in only when just opened, not on every setting change
  return `<div class="a-scrim" data-opts></div>
  <aside class="a-opts ${anim ? "slide" : ""}" role="dialog" aria-label="Transcription options">
    <div class="a-opts-h"><b>Transcription options</b><button class="icon-btn" data-opts aria-label="Close options">✕</button></div>
    <label class="a-opt"><span class="a-num"><b>Run on</b><select data-wopt="device">
        <option value="auto" ${st.device !== "cpu" ? "selected" : ""}>GPU when available</option>
        <option value="cpu" ${st.device === "cpu" ? "selected" : ""}>CPU only</option></select></span>
      <span><small>CPU only leaves the graphics card to other apps (LM Studio, games) while you transcribe, but is several times slower.</small></span></label>
    ${chk("free_gpu", "Free the GPU when done", "Unloads the Whisper model once nothing is left to transcribe, so other apps get the video memory back. The next job takes a few seconds longer to start.")}
    ${chk("next_to_audio", "Save .srt next to the audio (recommended)", "Writes <i>track.srt</i> beside <i>track.mp3</i> in the CD's own folder. Off keeps them in the app's data\\transcripts folder instead.")}
    ${chk("vad_filter", "Skip silence (VAD filter)", "Cuts pauses, breathing and music before decoding. Fewer made-up lines and less timestamp drift, but on a drama CD whose music runs under the dialogue it also clips that dialogue (measured: 87% of a track's script kept, against 96% with this off and the guards on).")}
    ${chk("word_timestamps", "Word-level timestamps", words ? "Aligns every word, so lines start and end on the speech itself. A little slower." : "Not available with this model: it's a distilled one with no alignment heads, so lines fall on Whisper's own segmentation.", !words)}
    ${chk("guards", "Check for invented lines", "Whisper sometimes writes text over silence or music: YouTube-style credits (ご視聴ありがとうございました), copies of the prompt, and lines it was barely sure of. Credits and prompt copies are removed; a barely-heard line is kept and marked as unsure in Compare subtitles, so a quiet passage shows up as a line to check, not a gap. Turns on word timings while transcribing.")}
    ${chk("condition_on_previous_text", "Condition on previous text", "Uses earlier lines as context. Smoother, but mistakes snowball and timings drift on long tracks. kotoba recommends off.")}
    <label class="a-opt"><span class="a-num"><b>Beam size: ${st.beam_size}</b><input type="range" min="1" max="10" data-wopt="beam_size" value="${st.beam_size}"></span>
      <span><small>Higher can be more accurate but slower. Use 1–3 if output repeats itself. Default 5.</small></span></label>
    <label class="a-opt ${st.vad_filter ? "" : "off"}"><span class="a-num"><b>Batch size</b><input type="number" min="0" max="32" data-wopt="batch_size" value="${st.batch_size}" ${st.vad_filter ? "" : "disabled"}></span>
      <span><small>8–16 decodes several pieces at once (much faster on a GPU), but on a drama CD it skips any dialogue running under music: 68% of a track's script kept, against 96% at 0. ${st.vad_filter ? "Needs “Skip silence”." : "<b>Turn on “Skip silence” to use this</b> — it is ignored while that is off."} 0 = off.</small></span></label>
    <label class="a-opt"><span class="a-num"><b>Concurrent tracks</b><input type="number" min="1" max="5" data-wopt="concurrency" value="${st.concurrency}"></span>
      <span><small>Tracks transcribed at the same time, 1–5. Default 1; raise it only on a strong GPU with plenty of VRAM / RAM, since each extra track costs memory.</small></span></label>
    ${chk("hotwords", "Hint names from this CD", "Shows Whisper a short line of the CD's character names, terms and pronouns (its <i>Whisper prompt</i>) before every 30 s, so it writes 龍司 rather than りゅうじ. Only names the catalogue itself spells: a kanji term that only the transcript has may be a mishearing, and hinting it would keep it.")}
    <label class="a-opt ${st.hotwords ? "" : "off"}"><input type="checkbox" data-wopt="ask_prompt" ${st.ask_prompt ? "checked" : ""} ${st.hotwords ? "" : "disabled"}>
      <span><b>Review the prompt before each run</b><small>${st.hotwords
        ? "Pressing Transcribe first shows the prompt, with <b>Search metadata</b> to draft it from the title, cast, character profiles, synopsis, glossary and VNDB. Off uses the saved prompt (or a fresh draft) straight away."
        : "Needs “Hint names from this CD” — there is no prompt to review while hinting is off."}</small></span></label>
    ${chk("prefer_nosfx", "Prefer the no-SFX mix", "When a track exists with and without sound effects, transcribe the voice-only copy.")}
  </aside>`;
}

function renderTxWork() {
  const box = $("#txWork", T.root);
  if (!box) return;
  const cd = cdById(T.cdId);
  if (!cd) {
    const sec = $("#txEn", T.root); if (sec) sec.hidden = true;
    const vn = $("#txVndb", T.root); if (vn) vn.innerHTML = "";    // never leave the last CD's VNDB panel up
    T.enKey = "";
    box.innerHTML = `<div class="empty"><h3>Choose a CD</h3><p>Pick one from your library to see its tracks, link its audio folder and create <b>.srt</b> subtitles.</p></div>`;
    return;
  }
  renderVndb(cd);
  const src = coverSrc(cd), folder = cd.audio_dir, d = T.data;
  const hideEn = () => { const sec = $("#txEn", T.root); if (sec) sec.hidden = true; T.enKey = ""; };
  const head = `<div class="tx-head">
      <div class="tx-cover">${src ? `<img src="${esc(src)}" alt="">` : NOTE_SVG}</div>
      <div class="tx-title"><h2>${esc(cd.title)}</h2>${altTitle(cd) ? `<p class="jp">${esc(altTitle(cd))}</p>` : ""}
        ${folder ? `<div class="a-folder"><span class="a-path" title="${esc(folder)}">📁 ${esc(folder)}</span>
          <span class="a-btns"><details class="tx-menu"><summary class="icon-btn" title="Folder actions" aria-label="Folder actions">⋯</summary><div class="tx-menu-pop">
            <button data-act="open">Open containing folder</button><button data-act="recheck" title="Look in the folder again for subtitle files added since it was opened">Check for subtitles</button><button data-act="pick">Change folder…</button><button data-act="unlink">Unlink</button></div></details></span></div>` :
          `<p class="hint" style="margin:6px 0 10px">Link the folder with this CD's audio files. Subtitles are written there.</p>
           <button class="btn primary" data-act="pick">Choose folder…</button>`}
        ${folder ? "" : `<form class="a-paste" data-paste><input name="dir" aria-label="Folder path" placeholder="…or paste a folder path, e.g. D:\\Drama CDs\\Honey jam 04"><button class="btn ghost">Link</button></form>`}
      </div></div>`;
  if (!folder) { box.innerHTML = head; hideEn(); return; }
  if (!d) { box.innerHTML = head + `<p class="hint">Scanning folder…</p>`; hideEn(); return; }
  if (d.error) { box.innerHTML = head + `<div class="err">${esc(d.error)}</div>`; hideEn(); return; }
  if (!d.tracks.length) { box.innerHTML = head + `<p class="hint">No audio files found in this folder.</p>`; hideEn(); return; }

  const job = liveJobFor(cd.id) || null, last = job || jobsFor(cd.id)[0];
  const pj = d.pjob && !live(d.pjob) && (d.pjob.results.length || d.pjob.error) ? d.pjob : null;
  const rows = d.tracks.map(t => {
    const here = job && job.track === t.path;
    const queued = job && !here && !t.transcript;   // approximate: part of a running job's todo list
    const chip = here ? `<span class="pill planned" data-pct="${esc(t.path)}">${Math.round(100 * (job.track_progress || 0))}%</span>` :
      t.transcript ? srtTags(t) :
      t.format_of ? `<span class="pill planned" title="Same track as ${esc(t.format_of)} in another format — that copy is the one transcribed">${esc((t.name.split(".").pop() || "").toUpperCase())} copy</span>` :
      t.alt_mix ? `<span class="pill planned" title="The other mix of this track is the one transcribed (Options → Prefer the no-SFX mix)">${t.nosfx ? "No-SFX copy" : "SFX copy"}</span>` :
      `<span class="pill missing">${queued ? "Waiting" : "No subtitles"}</span>`;
    return `<tr class="${here ? "on" : ""}">
      <td><input type="checkbox" data-track="${esc(t.path)}" ${T.sel.has(t.path) ? "checked" : ""} ${job ? "disabled" : ""} aria-label="Select ${esc(t.name)}"></td>
      <td class="nm" title="${esc(t.path)}">${t.folder ? `<small>${esc(t.folder)}\\</small>` : ""}${esc(t.name)}</td>
      <td class="len">${t.duration ? fmtClock(t.duration) : ""}</td>
      <td>${chip}</td>
      <td class="srt">${t.transcript ? esc(t.transcript) : ""}</td>
      <td class="act"><button class="link-btn" data-act="play" data-path="${esc(t.path)}" title="Play with its transcript">▶ Play</button><button class="icon-btn trk-more" data-act="more" data-path="${esc(t.path)}" title="More for this track" aria-label="More for ${esc(t.name)}" aria-haspopup="menu">⋯</button></td></tr>`;
  }).join("");
  const enKey = `${cd.id}:${d.tracks.length}`;
  if (enKey !== T.enKey) { T.enKey = enKey; renderTr(); } else renderEnHead();
  box.innerHTML = head + `<div class="tx-actions" id="txActions"></div>
    <table class="tx-tracks"><thead><tr>
      <th><input type="checkbox" data-all ${T.sel.size === d.tracks.length ? "checked" : ""} ${job ? "disabled" : ""} aria-label="Select all tracks"></th>
      <th>Track</th><th class="len">Length</th><th>Subtitles</th><th>File</th><th></th></tr></thead><tbody>${rows}</tbody></table>
    ${last && !live(last) && (last.results.length || last.error) ? `<div class="crawl a-job"><div class="crawl-h"><b>${last.state === "done" ? "Last run finished" : last.state === "cancelled" ? "Last run stopped" : "Last run failed"}</b>
        <span class="muted">${last.done}/${last.total}</span></div>
      ${last.results.filter(r => r.ok).map(r => `<p class="hint">${esc(r.path)}: ${r.segments} lines in ${r.seconds} s</p>`).join("")}
      ${last.error ? `<p class="err">${esc(last.error)}</p>` : ""}
      ${last.results.filter(r => !r.ok).map(r => `<p class="err">${esc(r.path)}: ${esc(r.error)}</p>`).join("")}</div>` : ""}
    ${pj ? `<div class="crawl a-job"><div class="crawl-h"><b>${pj.state === "done" ? "Last proofreading finished" : pj.state === "cancelled" ? "Last proofreading stopped" : "Last proofreading failed"}</b>
        <span class="muted">${pj.done}/${pj.total}</span></div>
      ${pj.results.filter(r => r.ok).map(r => `<p class="hint">${esc(r.path)}: ${r.changes ? `${r.changes} of ${r.lines} line${r.lines === 1 ? "" : "s"} changed` : "no changes"}${r.skipped_chunks ? ` · ${r.skipped_chunks} chunk${r.skipped_chunks === 1 ? "" : "s"} skipped` : ""}${r.english_stale ? " · English now stale" : ""}</p>${proofChanges(r)}`).join("")}
      ${pj.skipped && pj.skipped.length ? `<p class="hint">Skipped: ${pj.skipped.map(s => `${esc(s.path)} (${esc(s.reason)})`).join("; ")}</p>` : ""}
      ${pj.error ? `<p class="err">${esc(pj.error)}</p>` : ""}
      ${pj.results.filter(r => !r.ok).map(r => `<p class="err">${esc(r.path)}: ${esc(r.error)}</p>`).join("")}</div>` : ""}`;
  renderTxActions();
}
function proofChanges(r) {
  const edits = r.edits || [];
  if (!edits.length) return "";
  const rows = edits.map(e => `<li class="pf-item">
      <span class="pf-at">${esc(fmtClock(e.start))}</span>
      <div class="pf-text">
        <div class="pf-before"><span class="pf-tag">Before</span>${esc(e.before)}</div>
        <div class="pf-after"><span class="pf-tag">After</span>${esc(e.after)}</div>
      </div></li>`).join("");
  return `<details class="pf-diff" open><summary>Before / after <span class="muted">${edits.length} changed line${edits.length === 1 ? "" : "s"}</span></summary>
      <ol class="pf-list">${rows}</ol></details>`;
}
function renderTxActions() {
  const box = $("#txActions", T.root), d = T.data, cd = cdById(T.cdId);
  if (!box || !d || !cd) return;
  const job = liveJobFor(cd.id), rd = whisperReady();
  const prf = live(PR.job) && PR.job.cd_id === cd.id ? PR.job : null;
  const trRunning = live(T.tr.job) && T.tr.job.cd_id === cd.id;
  const n = T.sel.size;
  const missing = d.tracks.filter(t => !t.transcript && !t.alt_mix).length;
  const proofSel = d.tracks.filter(t => T.sel.has(t.path) && t.transcript && /\.srt$/i.test(t.transcript) && !t.format_of && !t.alt_mix).length;
  if (!job && !prf && T.pr && T.pr.cd === cd.id) { box.innerHTML = promptPanel(cd); return; }
  box.innerHTML = job ? `<button class="btn ghost" data-act="stop" data-job="${esc(job.id)}">Stop</button>
      <span class="hint" style="margin:0">${job.state === "queued" ? "Waiting for the other transcription to finish…" : esc(job.phase || `Transcribing ${job.track || ""}`)}</span>` :
    prf ? `<button class="btn ghost" data-act="prf-stop" data-job="${esc(prf.id)}">Stop</button>
      <span class="hint" style="margin:0">${prf.state === "queued" ? "Proofreading queued…" : prf.track ? `Proofreading ${esc(prf.track)} · ${Math.round(100 * (prf.track_progress || 0))}% · track ${Math.min(prf.done + 1, prf.total)}/${prf.total}` : "Proofreading…"}</span>` :
    !n ? (missing ? `<button class="link-btn" data-act="sel-missing">Select ${missing} without subtitles</button>` : "") :
    `<div class="tx-selbar"><b>${n} selected</b>
      <button class="btn primary" data-act="run" ${rd.ok ? "" : "disabled"}>Transcribe</button>
      <button class="btn translate" data-act="tr-sel" ${live(T.tr.job) ? "disabled" : ""} title="Translate the ticked tracks with the Translate options below: tracks without Japanese subtitles are transcribed first, then this CD's glossary and voice notes are collected">${live(T.tr.job) ? "Translating…" : "Translate"}</button>
      <button class="btn" data-act="prf-sel" ${live(T.tr.job) || !proofSel ? "disabled" : ""} title="Proofread the ticked tracks' Japanese subtitles with the local LLM selected below: fixes clear misheard kanji and names, keeps the old version in Compare">Proofread</button>
      ${missing ? `<button class="link-btn" data-act="sel-missing">Select ${missing} without subtitles</button>` : ""}
      <button class="link-btn" data-act="sel-none">Clear</button></div>`;
  const cb = $("input[data-all]", T.root);
  if (cb) cb.checked = n === d.tracks.length;
}
async function onWorkClick(e) {
  const b = e.target.closest("[data-act]");
  if (!b) return;
  const menu = b.closest("details.tx-menu"); if (menu) menu.open = false;
  const cd = cdById(T.cdId);
  switch (b.dataset.act) {
    case "open": try { await api(`/api/cds/${cd.id}/open-audio-folder`, { method: "POST", body: {} }); } catch (err) { toast(err.message, true); } return;
    case "pick": { const r = await pickAndLink(cd, b); if (r) { await loadTxData(); renderTxList(); } return; }
    case "recheck": {
      const before = (T.data?.tracks || []).filter(t => t.transcript).length;
      b.disabled = true;
      try {
        await loadTxData();
        const wanted = (T.data?.tracks || []).filter(t => !t.alt_mix);
        const done = wanted.filter(t => t.transcript).length;
        state.overview[cd.id] = { tracks: wanted.length, done, missing: wanted.length - done, error: null,
          translated: wanted.filter(t => (t.langs || []).some(c => c !== "JP")).length };
        renderTxList();
        const found = (T.data?.tracks || []).filter(t => t.transcript).length - before;
        toast(found > 0 ? `Found subtitles for ${found} more track${found === 1 ? "" : "s"}.` : `No new subtitles. ${done}/${wanted.length} tracks have one.`);
      } catch (err) { toast(err.message, true); }
      finally { if (b.isConnected) b.disabled = false; }
      return;
    }
    case "unlink":
      if (!await ask("Unlink this folder? No audio files or transcripts are deleted.", "Unlink")) return;
      try { await linkFolder(cd.id, null); T.data = null; renderTxList(); renderTxWork(); } catch (err) { toast(err.message, true); }
      return;
    case "play": return showView("player", { cd: cd.id, track: b.dataset.path });
    case "more": return trackMenu(b);
    case "sel-missing": T.sel = new Set(T.data.tracks.filter(t => !t.transcript && !t.alt_mix).map(t => t.path)); return renderTxWork();
    case "sel-none": T.sel = new Set(); return renderTxWork();
    case "tr-sel": T.enScroll = true; await startTr(true); return renderTxActions();
    case "prf-sel": {
      const paths = T.data.tracks.filter(t => T.sel.has(t.path) && t.transcript && /\.srt$/i.test(t.transcript) && !t.format_of && !t.alt_mix).map(t => t.path);
      if (!paths.length) return toast("Tick tracks that have Japanese subtitles first.", true);
      return startProofread(paths);
    }
    case "prf-stop": if (b.dataset.job) await api(`/api/proofread/${b.dataset.job}/cancel`, { method: "POST", body: {} }).catch(() => {}); return;
    case "stop": await api(`/api/transcribe/${b.dataset.job}/cancel`, { method: "POST", body: {} }); return pollJobs();
    case "run": {
      const paths = [...T.sel];
      const again = T.data.tracks.filter(t => T.sel.has(t.path) && t.transcript).length;
      if (again && !await ask(`${again} selected track${again === 1 ? " already has" : "s already have"} a transcript. Transcribe ${again === 1 ? "it" : "them"} again and write a new .srt?`, "Transcribe again")) return;
      return transcribePaths(cd, paths);
    }
    case "pr-search": return searchPrompt(cd);
    case "pr-vndb": return pullVndb(cd);
    case "pr-vndb-copy": return copyVndbPrimer(cd);
    case "pr-cancel": T.pr = null; return renderTxActions();
    case "pr-run": case "pr-none": {
      const pr = T.pr, none = b.dataset.act === "pr-none", text = pr.text.trim();
      if (!none && pr.keep && text !== (cd.whisper_prompt || "")) {
        try {
          const upd = await api(`/api/cds/${cd.id}`, { method: "PATCH", body: { whisper_prompt: text } });
          Object.assign(cd, { whisper_prompt: upd.whisper_prompt });
        } catch (err) { toast(err.message, true); }
      }
      T.pr = null;
      return runTranscribe(cd, pr.paths, none ? { settings: { hotwords: false } } : { prompt: text });
    }
  }
}

// ---- Compare subtitles: a track's Japanese and English subtitles side by side, cue by cue, editable by hand
const C = { open: false, cdId: null, path: "", t: null, shown: "", subOf: "", ja: [], en: [], rows: [], dirty: { ja: false, en: false }, busy: false,
  q: "", audio: null, stopAt: null };
const cueTime = s => s == null ? "" : `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}.${String(Math.floor((s % 1) * 10))}`;
// pair the cues: translations are made cue for cue, so equal counts pair by position; otherwise by start time
function pairCues(ja, en) {
  if (!en.length || ja.length === en.length) return ja.map((_, i) => ({ j: i, e: en.length ? i : null }));
  const rows = [];
  let i = 0, k = 0;
  while (i < ja.length || k < en.length) {
    const a = ja[i], b = en[k];
    if (a && b && Math.abs((a.start ?? 0) - (b.start ?? 0)) <= 0.35) rows.push({ j: i++, e: k++ });
    else if (a && (!b || (a.start ?? 0) < (b.start ?? 0))) rows.push({ j: i++, e: null });
    else rows.push({ j: null, e: k++ });
  }
  return rows;
}
function trackMenu(btn) {
  const menu = $("#txMenu", T.root), t = ((T.data || {}).tracks || []).find(x => x.path === btn.dataset.path);
  if (!menu || !t) return;
  if (!menu.hidden && menu.dataset.path === t.path) return closeTrackMenu();
  menu.dataset.path = t.path;
  const busy = !!liveJobFor(T.cdId) || (live(PR.job) && PR.job.cd_id === T.cdId);
  const translating = live(T.tr.job) && T.tr.job.cd_id === T.cdId;
  const own = t.transcript && !t.format_of;
  const isSrt = /\.srt$/i.test(t.transcript || "");
  menu.innerHTML = `<button data-menu="compare" ${t.transcript ? "" : "disabled"}>⇆ Compare / switch subtitles${t.transcript ? "<small>Every kept run, by model</small>" : "<small>No subtitles yet</small>"}</button>
    <button data-menu="proofread" ${own && isSrt && !busy && !translating ? "" : "disabled"}>✎ Proofread Japanese${!own || !isSrt ? `<small>${t.format_of ? "Shared with another format of this track" : "Needs a standard Japanese .srt"}</small>` : busy || translating ? "<small>Wait for the current job to finish</small>" : "<small>LLM fixes clear misheard kanji and names</small>"}</button>
    <button data-menu="redo" ${busy ? "disabled" : ""}>↻ ${t.transcript ? "Re-transcribe" : "Transcribe"}${busy ? "<small>Wait for the current job to finish</small>" : t.transcript ? "<small>Writes a new .srt over this one</small>" : ""}</button>
    <button data-menu="delete" class="danger" ${own && !busy ? "" : "disabled"}>✕ Delete transcript${!t.transcript ? "<small>No subtitles yet</small>" : t.format_of ? "<small>Shared with another format of this track</small>" : ""}</button>`;
  menu.hidden = false;
  const r = btn.getBoundingClientRect(), z = parseFloat(getComputedStyle(document.documentElement).getPropertyValue("--z")) || 1;
  const w = menu.offsetWidth, h = menu.offsetHeight;
  menu.style.left = `${Math.max(8, r.right / z - w)}px`;
  menu.style.top = `${r.bottom / z + h + 8 > innerHeight / z ? r.top / z - h - 4 : r.bottom / z + 4}px`;
}
function closeTrackMenu() { const m = $("#txMenu", T.root); if (m) m.hidden = true; }
async function openCompare(path) {
  const tracks = (T.data || {}).tracks || [];
  const t = tracks.find(x => x.path === path);
  if (!t || !t.transcript) return;
  // A format copy (the .mp3 of a .wav) shows the subtitles of the copy it follows (format_of) when it has none of
  // its own: the English .en.srt and the kept runs live beside that copy, not beside the mp3. Compare, edit, Use
  // and drop on the path that owns the subtitles, else the English side is looked for in the wrong folder.
  const base = t.format_of && tracks.find(x => x.path === t.format_of);
  const owner = base && t.transcript === base.transcript ? base : t;
  Object.assign(C, { open: true, cdId: T.cdId, path: owner.path, t, shown: t.path, subOf: owner === t ? "" : owner.name,
    ja: [], en: [], rows: [], dirty: { ja: false, en: false }, busy: true, q: "", slide: true,
    review: [], onlyUnsure: false, variants: [], side: { ja: t.transcript, en: t.translation || null } });
  renderCompare();
  try {          // the kept runs: keeper first, so "what the app uses" is the default on both sides
    const r = await api(`/api/cds/${C.cdId}/variants?path=${encodeURIComponent(owner.path)}`);
    if (C.path !== owner.path) return;
    C.variants = r.variants || [];
    const keeperJp = C.variants.find(v => v.primary && v.kind === "jp");
    const keeperEn = C.variants.find(v => v.primary && v.kind === "en");
    C.side.ja = keeperJp ? keeperJp.file : (owner.transcript || t.transcript);
    C.side.en = keeperEn ? keeperEn.file : (owner.translation || t.translation || null);
  } catch { /* no variants (older subtitles, or an unreadable folder): the keeper alone still compares */ }
  await loadSides();
}
// load the two chosen files, keeping them paired by time. `sides` limits which one is re-fetched, so switching
// one side never throws away unsaved edits on the other.
async function loadSides(sides = ["ja", "en"]) {
  const cdId = C.cdId, path = C.path, ja = C.side.ja, en = C.side.en;
  C.busy = true; renderCompare();
  const get = p => api(`/api/cds/${cdId}/transcript?path=${encodeURIComponent(p)}`).then(r => r.segments);
  try {
    const [segsJa, segsEn, rv] = await Promise.all([
      sides.includes("ja") ? (ja ? get(ja) : []) : C.ja,
      sides.includes("en") ? (en ? get(en).catch(() => []) : []) : C.en,
      api(`/api/cds/${cdId}/review?path=${encodeURIComponent(path)}`).then(r => r.lines).catch(() => [])]);
    if (C.path !== path || C.side.ja !== ja || C.side.en !== en) return;   // a new choice was made meanwhile
    Object.assign(C, { ja: segsJa, en: segsEn, rows: pairCues(segsJa, segsEn), review: rv });
  } catch (err) { toast(err.message, true); }
  C.busy = false;
  renderCompare();
}
// after Use/Delete the kept list changed: reload it and fall back to the keeper for anything that vanished
async function refreshVariants(reload = true) {
  try {
    const r = await api(`/api/cds/${C.cdId}/variants?path=${encodeURIComponent(C.path)}`);
    C.variants = r.variants || [];
  } catch { return; }
  const keeper = kind => (C.variants.find(v => v.primary && v.kind === kind) || {}).file || null;
  const moved = [];
  for (const kind of ["ja", "en"]) {
    // "— none —" is a choice, not a vanished file
    const stillThere = C.side[kind] == null || C.variants.some(v => v.file === C.side[kind]);
    if (!stillThere) { C.side[kind] = keeper(kind); moved.push(kind); }
  }
  if (reload && moved.length) await loadSides(moved); else renderCompare();
}
async function closeCompare(force) {
  if (!C.open) return;
  if (!force && (C.dirty.ja || C.dirty.en) && !await ask("Close without saving your edits?", "Close", true)) return;
  if (!C.open) return;
  C.open = false;
  if (C.audio) C.audio.pause();
  renderCompare();
}
const editable = p => /\.srt$/i.test(p || "");
function cmpSaveLabel() {
  const n = +C.dirty.ja + +C.dirty.en;
  const b = $("#txCmp [data-cmp=save]", T.root);
  if (b) { b.disabled = !n || C.busy; b.textContent = C.busy && n ? "Saving…" : n ? `Save ${n === 2 ? "both files" : C.dirty.ja ? "Japanese" : "English"}` : "Saved"; }
  const r = $("#txCmp [data-cmp=revert]", T.root);
  if (r) r.disabled = !n || C.busy;
}
const variantOf = (kind, file) => ((C.variants || []).find(v => v.kind === kind && v.file === file)) || null;
function sideOptions(kind, sel) {
  return (C.variants || []).filter(v => v.kind === kind).map(v =>
    `<option value="${esc(v.file)}" ${v.file === sel ? "selected" : ""}>${esc(v.model || "unknown")}${v.primary ? " ★ keeper" : ""}${v.stale ? " · from older JP" : ""}${v.at ? ` · ${esc(String(v.at).slice(0, 10))}` : ""}</option>`).join("");
}
function sideLabel(kind) {
  const v = variantOf(kind, C.side[kind]);
  if (v) return `${esc(v.model || "unknown")}${v.primary ? " ★" : ""}`;
  return C.side[kind] ? esc(String(C.side[kind]).split(/[\\/]/).pop()) : "— none —";
}
function cmpSourceBar() {
  const group = kind => {
    const cur = variantOf(kind, C.side[kind]);
    const list = (C.variants || []).filter(v => v.kind === kind);
    if (!list.length) return "";
    return `<label class="cmp-src-l">${kind === "ja" ? "Japanese" : "English"}
        <select data-cmp="side" data-kind="${kind}" ${C.busy ? "disabled" : ""}>${kind === "en" ? `<option value="" ${C.side.en ? "" : "selected"}>— none —</option>` : ""}${sideOptions(kind, C.side[kind])}</select></label>
      ${cur && !cur.primary ? `<button class="link-btn" data-cmp="use" data-kind="${kind}" title="Use this run as the one the app shows, rates and mines">★ Use</button>` : ""}
      ${cur && !cur.primary ? `<button class="link-btn" data-cmp="drop" data-kind="${kind}" title="Throw this kept run away">✕</button>` : ""}`;
  };
  const ja = group("ja"), en = group("en");
  if (!ja && !en) return "";
  return `<div class="cmp-src">${ja}${ja && en ? `<span class="cmp-src-sep"></span>` : ""}${en}</div>`;
}
function renderCompare() {
  const box = $("#txCmp", T.root);
  if (!box) return;
  if (!C.open) { box.innerHTML = ""; return; }
  const t = C.t, hasEn = !!C.side.en, anim = C.slide; C.slide = false;
  const ro = { ja: !editable(C.side.ja), en: !editable(C.side.en) };
  const q = C.q.toLowerCase();
  const unsure = unsureCue();
  const cell = (side, i) => {
    if (i == null) return `<div class="cmp-gap">—</div>`;
    const c = C[side][i], u = side === "ja" && unsure(c);
    const why = !u ? "" : u.why === "quiet" ? "kept, not dropped — a barely-heard line alone between pauses"
                                            : "Whisper was unsure of this line";
    return `<textarea data-side="${side}" data-i="${i}" rows="1" spellcheck="false" ${ro[side] ? "readonly" : ""} ${u ? `class="unsure" title="${why} (${Math.round(u.p * 100)}% sure) — listen and check it"` : ""}>${esc(c.text)}</textarea>`;
  };
  const nUnsure = C.ja.filter(c => unsure(c)).length;
  const rows = C.rows.filter(r => (!q || [r.j != null && C.ja[r.j].text, r.e != null && C.en[r.e].text].some(x => x && x.toLowerCase().includes(q)))
    && (!C.onlyUnsure || (r.j != null && unsure(C.ja[r.j]))));
  box.innerHTML = `<div class="a-scrim" data-cmp="close"></div>
  <aside class="a-opts srt-cmp ${anim ? "slide" : ""}" role="dialog" aria-label="Compare subtitles">
    <div class="a-opts-h"><b>Compare subtitles</b><button class="icon-btn" data-cmp="close" aria-label="Close">✕</button></div>
    <p class="cmp-track" title="${esc(t.path)}">${esc(t.name)}${C.subOf ? ` <small class="muted" title="${esc(C.path)}">· subtitles of ${esc(C.subOf)}</small>` : ""}</p>
    ${cmpSourceBar()}
    <div class="cmp-bar">
      <input type="search" data-cmp="q" placeholder="Find in either language…" value="${esc(C.q)}" autocomplete="off">
      <span class="muted">${C.busy && !C.ja.length ? "Loading…" : `${C.ja.length} JP cue${C.ja.length === 1 ? "" : "s"}${hasEn ? ` · ${C.en.length} EN` : ""}${q || C.onlyUnsure ? ` · ${rows.length} shown` : ""}`}</span>
      ${nUnsure ? `<label class="cmp-unsure" title="Lines Whisper was barely sure of in its last run"><input type="checkbox" data-cmp="unsure" ${C.onlyUnsure ? "checked" : ""}> Only ${nUnsure} unsure</label>` : ""}
    </div>
    <div class="cmp-grid ${hasEn ? "" : "solo"}">
      <div class="cmp-h"></div><div class="cmp-h">Japanese <small>${sideLabel("ja")}</small></div>
      ${hasEn ? `<div class="cmp-h">English <small>${sideLabel("en")}</small></div>` : ""}
      ${rows.map(r => {
        const c = r.j != null ? C.ja[r.j] : C.en[r.e];
        return `<button class="cmp-t" data-cmp="play" data-s="${c.start ?? ""}" data-e="${c.end ?? ""}" title="Play this line" ${c.start == null ? "disabled" : ""}>▶ ${cueTime(c.start)}</button>
          ${cell("ja", r.j)}${hasEn ? cell("en", r.e) : ""}`;
      }).join("")}
    </div>
    ${hasEn ? "" : `<p class="hint">No English subtitles for this track yet — translate it to compare.</p>`}
    <div class="cmp-foot">
      <button class="btn primary" data-cmp="save" disabled>Saved</button>
      <button class="btn ghost" data-cmp="revert" disabled>Undo edits</button>
      <small>${ro.ja || (hasEn && ro.en) ? "Only .srt files can be edited; the others are shown read-only. " : ""}Clear a line to delete it. The first save keeps the original as <i>.srt.bak</i>.</small>
    </div>
  </aside>`;
  $$("#txCmp textarea", T.root).forEach(fitArea);
  cmpSaveLabel();
}
// the review entry (last transcription's unsure lines) a Japanese cue matches, by start time or text
function unsureCue() {
  const rv = C.review || [];
  if (!rv.length) return () => null;
  return c => rv.find(x => (c.start != null && Math.abs(x.start - c.start) < 0.35) || x.text === c.text) || null;
}
// a cue box as tall as its (wrapped) text
function fitArea(t) { t.style.height = "auto"; t.style.height = `${t.scrollHeight + 2}px`; }
function playCue(b) {
  const s = parseFloat(b.dataset.s), e = parseFloat(b.dataset.e);
  if (isNaN(s)) return;
  if (!C.audio) {
    C.audio = new Audio();
    C.audio.addEventListener("timeupdate", () => { if (C.stopAt != null && C.audio.currentTime >= C.stopAt) { C.audio.pause(); C.stopAt = null; } });
    C.audio.addEventListener("error", () => toast("Couldn't play that file here — use ▶ Play on the track.", true));
  }
  if (!audio.paused) audio.pause();      // the main player
  const src = `/media/${C.cdId}?path=${encodeURIComponent(C.path)}`;
  if (!C.audio.src.endsWith(src)) C.audio.src = src;
  C.stopAt = isNaN(e) ? null : e + 0.15;
  const go = () => { C.audio.currentTime = Math.max(0, s - 0.1); C.audio.play().catch(() => {}); };
  C.audio.readyState >= 1 ? go() : C.audio.addEventListener("loadedmetadata", go, { once: true });
}
async function saveCompare() {
  if (C.busy) return;
  C.busy = true; cmpSaveLabel();
  const cdId = C.cdId, path = C.path, shown = C.shown;
  try {
    for (const side of ["ja", "en"]) {
      if (!C.dirty[side] || !C.side[side]) continue;
      const file = C.side[side];          // the file being shown, keeper or kept run
      const r = await api(`/api/cds/${cdId}/transcript/save`, { method: "POST", body: { path: file, segments: C[side] } });
      if (C.path !== path) return;
      C[side] = r.segments; C.dirty[side] = false;
    }
    C.rows = pairCues(C.ja, C.en);
    toast("Subtitles saved.");
    if (P.cdId === cdId && (P.path === path || P.path === shown)) loadLines();       // the player shows the edited lines
  } catch (err) { toast(err.message, true); }
  C.busy = false;
  if (C.open && C.path === path) renderCompare();
}
async function onCmpClick(e) {
  const b = e.target.closest("[data-cmp]");
  if (!b) return;
  const a = b.dataset.cmp;
  if (a === "close") closeCompare();
  else if (a === "play") playCue(b);
  else if (a === "save") saveCompare();
  else if (a === "unsure") { C.onlyUnsure = b.checked; renderCompare(); }
  else if (a === "revert") { if (await ask("Undo every unsaved edit?", "Undo edits", true)) openCompare(C.path); }
  else if (a === "use") useSide(b.dataset.kind);
  else if (a === "drop") dropSide(b.dataset.kind);
}
// "★ Use": make the run on screen the keeper — what the player, Jiten, mining and the phone read
async function useSide(kind) {
  const v = variantOf(kind, C.side[kind]);
  if (!v || v.primary) return;
  if ((C.dirty.ja || C.dirty.en) && !await ask("Switch the kept subtitle without saving your edits first?", "Switch", true)) return;
  C.busy = true; renderCompare();
  try {
    await api(`/api/cds/${C.cdId}/variants/promote`, { method: "POST", body: { path: C.path, file: v.name } });
    const r = await api(`/api/cds/${C.cdId}/variants?path=${encodeURIComponent(C.path)}`);
    C.variants = r.variants || [];
    const keeper = C.variants.find(x => x.primary && x.kind === kind);
    if (keeper) C.side[kind] = keeper.file;
    C.dirty[kind] = false;
    toast(kind === "ja" ? "This Japanese subtitle is the one the app uses now." : "This English subtitle is the one the app uses now.");
    loadTxData();                       // the track's "has SRT" and the player's lines follow the keeper
  } catch (e) { toast(e.message, true); }
  C.busy = false;
  await loadSides();
}
async function dropSide(kind) {
  const v = variantOf(kind, C.side[kind]);
  if (!v || v.primary) return;
  if (!await ask(`Throw away the ${v.model || "kept"} ${kind === "ja" ? "Japanese" : "English"} subtitle?`, "Throw away", true)) return;
  try {
    await api(`/api/cds/${C.cdId}/variants/delete`, { method: "POST", body: { path: C.path, file: v.name } });
    toast("Kept subtitle deleted.");
    await refreshVariants();            // falls back to the keeper if the chosen run was the one removed
    loadTxData();
  } catch (e) { toast(e.message, true); }
}
async function onCmpInput(e) {
  const t = e.target;
  if (t.dataset.cmp === "q") {
    C.q = t.value.trim();
    clearTimeout(C.qt);
    C.qt = setTimeout(() => { renderCompare(); const i = $("#txCmp [data-cmp=q]", T.root); if (i) { i.focus(); i.setSelectionRange(i.value.length, i.value.length); } }, 200);
    return;
  }
  if (t.dataset.cmp === "side") {           // comparing another kept run
    const kind = t.dataset.kind;
    if (C.dirty[kind] && !await ask("Load another subtitle without saving your edits to this one?", "Load", true)) { renderCompare(); return; }
    C.side[kind] = t.value || null;
    C.dirty[kind] = false;
    loadSides([kind]);
    return;
  }
  if (!t.dataset.side) return;
  C[t.dataset.side][+t.dataset.i].text = t.value;
  C.dirty[t.dataset.side] = true;
  fitArea(t);
  cmpSaveLabel();
}

// the Transcribe button and a track's ⋯ → Re-transcribe: ask for the prompt first when that option is on
function transcribePaths(cd, paths) {
  const st = J.whisper?.settings || {};
  if (st.hotwords && st.ask_prompt) {
    T.pr = { cd: cd.id, paths, text: cd.whisper_prompt || "", names: null, keep: true, busy: false };
    renderTxActions();
    searchPrompt(cd, !!cd.whisper_prompt);        // nothing saved yet: draft one straight away (else just learn if it has a VNDB game)
    return;
  }
  return runTranscribe(cd, paths, {});
}
async function deleteTranscript(path) {
  const cd = cdById(T.cdId), t = ((T.data || {}).tracks || []).find(x => x.path === path);
  if (!cd || !t || !t.transcript) return;
  if (!await ask(`Delete the Japanese transcript of “${t.name}”?\n\n${t.transcript}\n\nIt goes to the Recycle Bin. ${t.translation ? "The English translation is kept." : ""}`, "Delete", true)) return;
  try {
    await api(`/api/cds/${cd.id}/transcript/delete`, { method: "POST", body: { path } });
    await loadTxData();
    const wanted = (T.data?.tracks || []).filter(x => !x.alt_mix), done = wanted.filter(x => x.transcript).length;
    if (state.overview[cd.id]) Object.assign(state.overview[cd.id], { done, missing: wanted.length - done });
    renderTxList(); renderTxWork();
    toast("Transcript moved to the Recycle Bin.");
  } catch (err) { toast(err.message, true); }
}
async function runTranscribe(cd, paths, extra) {
  try {
    await api(`/api/cds/${cd.id}/transcribe`, { method: "POST", body: { paths, ...extra } });
    await pollJobs();
    renderTxList(); renderTxWork(); renderTxQueue();
  } catch (err) { toast(err.message, true); renderTxActions(); }
}
const PR_SOURCES = { title: "title", "title-cv": "title (CV)", cast: "cast list", characters: "character profile",
  glossary: "glossary", VNDB: "VNDB", synopsis: "synopsis", recurring: "recurring word", "voice actor": "voice actor" };
// ---- the VNDB game panel under the track list: always there, shows what's saved, pulls on demand
const VN = { cd: null, data: null, id: "", open: false, busy: false, msg: "" };
async function renderVndb(cd) {
  const box = $("#txVndb", T.root);
  if (!box) return;
  if (VN.cd !== cd.id) {
    Object.assign(VN, { cd: cd.id, data: null, id: store.get("otome.vndb." + cd.id, "") || "", msg: "", busy: false });
    drawVndb(cd);
    try { VN.data = await api(`/api/cds/${cd.id}/vndb-view`, { method: "POST", body: { vndb_id: VN.id } }); } catch { VN.data = null; }
    if (VN.cd !== cd.id) return;
    // a tokuten already linked to a VNDB game: read it straight away, no searching (once per CD per visit)
    if (VN.data?.linked && !VN.id && (VN.data.games || []).some(g => !g.pulled)) return pullVndbPanel(cd, true);
  }
  drawVndb(cd);
}
function drawVndb(cd) {
  const box = $("#txVndb", T.root);
  if (!box || VN.cd !== cd.id) return;
  if (box.contains(document.activeElement) && document.activeElement.matches("input")) return;   // never rebuild under typing
  const games = VN.data?.games || [], linked = VN.data?.linked;
  const gameHtml = games.map(g => {
    const s = g.story || {}, cs = g.characters || [];
    if (!g.pulled) return `<p class="hint">${esc(g.vndb_id)}: nothing pulled yet. Press <b>Pull from VNDB</b>.</p>`;
    return `<div class="vn-game"><h4>${esc([s.title_jp, s.title].filter(Boolean).join(" / ") || g.vndb_id)} <small class="muted">${esc(g.vndb_id)}</small></h4>
      ${s.description ? `<p class="vn-story" style="white-space:pre-wrap">${esc(s.description)}</p>` : `<p class="hint">VNDB has no story text for this game.</p>`}
      ${(s.tags || []).length ? `<p class="hint">Tags: ${esc(s.tags.join(", "))}</p>` : ""}
      <table class="vn-chars"><thead><tr><th>Japanese</th><th>Romaji</th><th>Gender</th><th>Role</th><th>Voice</th></tr></thead><tbody>
      ${cs.map(c => `<tr><td>${esc(c.original)}</td><td>${esc(c.name)}</td><td>${esc(c.gender)}</td><td>${esc(c.role)}</td><td>${esc((c.voices || []).map(v => v.original || v.name).join("、"))}</td></tr>`).join("")}
      </tbody></table></div>`;
  }).join("");
  box.innerHTML = `<details open><summary><b>🎮 VNDB game</b> <small class="muted">story, character names and vocab for the transcript and translator${linked ? " · linked tokuten" : ""}</small></summary>
    <div class="pl-tr-row">
      <input data-vn="id" aria-label="VNDB id or link" value="${esc(VN.id)}" placeholder="${linked ? "using the linked game " + (VN.data?.ids || []).join(", ") + " · or type another VNDB id / link" : "VNDB id or link, e.g. v1234 or https://vndb.org/v1234"}" size="42" spellcheck="false">
      <button class="btn primary" data-vn-act="pull" ${VN.busy ? "disabled" : ""}>${VN.busy ? "Pulling…" : "⬇ Pull from VNDB"}</button>
      <button class="btn ghost" data-vn-act="copy" ${VN.busy ? "disabled" : ""} title="Copy the story and 'X is called Y.' lines as plain text">📋 Copy as text</button>
      <span class="pl-tr-status">${esc(VN.msg)}</span>
    </div>
    ${gameHtml}
    <p class="pl-tr-note">Pulling saves the character names (Japanese spellings, genders, voice actors) to this CD's glossary and the story to its voice notes, and the transcription prompt uses them too. Spoilers are left out.</p></details>`;
}
async function onVndbClick(e) {
  const b = e.target.closest("[data-vn-act]"), cd = cdById(T.cdId);
  if (!b || !cd || VN.busy) return;
  const input = $("[data-vn=id]", $("#txVndb", T.root));
  VN.id = (input?.value || "").trim();
  store.set("otome.vndb." + cd.id, VN.id);
  if (b.dataset.vnAct === "copy") {
    try {
      const r = await api(`/api/cds/${cd.id}/vndb-primer`, { method: "POST", body: { vndb_id: VN.id }, timeout: 60000 });
      await navigator.clipboard.writeText(r.text);
      VN.msg = "Copied.";
    } catch (err) { VN.msg = err.message; }
    return drawVndb(cd);
  }
  return pullVndbPanel(cd, false);
}
async function pullVndbPanel(cd, auto) {
  VN.busy = true; VN.msg = auto ? "Reading the linked game from VNDB…" : ""; drawVndb(cd);
  try {
    const r = await api(`/api/cds/${cd.id}/vndb-pull`, { method: "POST", body: { vndb_id: VN.id }, timeout: 90000 });
    if (VN.cd !== cd.id) return;
    VN.data = r;
    VN.msg = `${r.characters} characters${r.story ? " and the story" : ""} read · ${r.glossary_added} glossary rule(s), ${r.tone_added} voice note(s) added.`;
    try { const fresh = await api(`/api/cds/${cd.id}`); Object.assign(cd, { glossary: fresh.glossary, tone_notes: fresh.tone_notes }); } catch { /* keep */ }
    if (T.enCd === cd.id) renderVoc();
  } catch (err) { VN.msg = err.message; }
  if (VN.cd === cd.id) { VN.busy = false; drawVndb(cd); }
}
async function copyVndbPrimer(cd) {
  try {
    const r = await api(`/api/cds/${cd.id}/vndb-primer`, { method: "POST", body: {}, timeout: 60000 });
    await navigator.clipboard.writeText(r.text);
    toast("VNDB story and characters copied as text.");
  } catch (err) { toast(err.message, true); }
}
async function pullVndb(cd) {
  const pr = T.pr;
  if (!pr || pr.busy) return;
  pr.busy = true; renderTxActions();
  try {
    const r = await api(`/api/cds/${cd.id}/vndb-pull`, { method: "POST", body: {}, timeout: 60000 });
    toast(`VNDB: ${r.characters} character${r.characters === 1 ? "" : "s"}${r.story ? " and the story" : ""} read · ${r.glossary_added} glossary rule${r.glossary_added === 1 ? "" : "s"} and ${r.tone_added} voice note${r.tone_added === 1 ? "" : "s"} added.`);
  } catch (err) { toast(err.message, true); pr.busy = false; if (T.pr === pr) renderTxActions(); return; }
  pr.busy = false;
  return searchPrompt(cd);      // redraft the prompt from the fresh VNDB names and story
}
async function searchPrompt(cd, keepText) {
  const pr = T.pr;
  if (!pr || pr.busy) return;
  pr.busy = true; renderTxActions();
  try {
    const r = await api(`/api/cds/${cd.id}/whisper-prompt`, { method: "POST", body: {}, timeout: 30000 });
    if (T.pr !== pr) return;
    Object.assign(pr, { names: r.names, thin: r.thin, vndb: r.vndb });
    if (!keepText) pr.text = r.prompt;
  } catch (err) { toast(err.message, true); }
  finally { pr.busy = false; if (T.pr === pr) renderTxActions(); }
}
function promptPanel(cd) {
  const pr = T.pr, n = pr.paths.length;
  const found = pr.names ? (pr.names.length ? `<div class="pr-names">${pr.names.map(x =>
      `<span class="pill" title="Found in the ${esc(PR_SOURCES[x.source] || x.source)}">${esc(x.name)}<small> · ${esc(PR_SOURCES[x.source] || x.source)}</small></span>`).join("")}</div>` : "") +
    (pr.thin ? `<p class="hint" style="margin:6px 0 0">No character names in this CD's metadata. Type them in (as written in Japanese), or fill in the CD's cast / character profile first.</p>` : "") : "";
  return `<div class="pr-box">
    <div class="pr-h"><b>Whisper prompt</b><span class="muted">${cd.whisper_prompt ? "saved for this CD" : "not saved yet"}</span></div>
    <p class="hint" style="margin:4px 0 8px">Shown to Whisper before every 30 s of audio. It copies the spelling of these names, terms and pronouns, so write them exactly as the CD does (kanji / katakana). Keep it short: a sentence or two.</p>
    <textarea data-pr rows="3" spellcheck="false" placeholder="ドラマCD『作品名』。登場人物：名前、名前。呼び方：俺、お前、あなた。" ${pr.busy ? "disabled" : ""}>${esc(pr.text)}</textarea>
    ${found}
    <div class="pr-btns">
      <button class="btn primary" data-act="pr-run" ${pr.busy ? "disabled" : ""}>Transcribe ${n} track${n === 1 ? "" : "s"}</button>
      <button class="btn" data-act="pr-search" ${pr.busy ? "disabled" : ""}>${pr.busy ? "Searching…" : "Search metadata"}</button>
      ${pr.vndb ? `<button class="btn" data-act="pr-vndb" ${pr.busy ? "disabled" : ""} title="Reads this game's story, character names (Japanese spellings, genders) and voice actors from VNDB, saves them to this CD's glossary and notes, then redrafts the prompt">⬇ Pull from VNDB</button>
      <button class="btn ghost" data-act="pr-vndb-copy" title="Copies the game's story and 'X is called Y. Z is male.' lines as plain text, to paste into another translator">📋 Copy as text</button>` : ""}
      <label class="pr-keep"><input type="checkbox" data-pr-keep ${pr.keep ? "checked" : ""}> Remember for this CD</label>
      <span style="flex:1"></span>
      <button class="link-btn" data-act="pr-none" ${pr.busy ? "disabled" : ""} title="Transcribe without any prompt">Run without a prompt</button>
      <button class="link-btn" data-act="pr-cancel">Cancel</button>
    </div></div>`;
}

function renderTxQueue() {
  const box = $("#txQueue", T.root);
  if (!box) return;
  const jobs = J.jobs;
  if (!jobs.length) { box.innerHTML = ""; return; }
  box.innerHTML = `<h3>Queue &amp; recent runs</h3>` + jobs.map(j => {
    const isLive = live(j), pct = j.total ? Math.round(100 * (j.done + (j.track_progress || 0)) / j.total) : 0;
    const ok = j.results.filter(r => r.ok).length, bad = j.results.length - ok;
    const label = j.state === "queued" ? "Queued" : j.state === "running" ? "Running" : j.state === "done" ? "Done" : j.state === "cancelled" ? "Stopped" : "Failed";
    return `<div class="q-job ${j.state}">
      <div class="q-h"><a role="link" tabindex="0" data-kb data-cd="${j.cd_id}" class="q-t">${esc(j.title)}</a><span class="pill ${isLive ? "planned" : bad || j.state === "error" ? "missing" : "ready"}">${label}</span>
        <span class="muted">${j.done}/${j.total}${bad ? ` · ${bad} failed` : ""}</span>
        ${isLive ? `<button class="link-btn" data-stop="${esc(j.id)}">Stop</button>` : ""}</div>
      ${isLive ? `<div class="progress"><div style="width:${pct}%" data-q="${esc(j.id)}"></div></div>
        <p class="hint">${j.phase ? esc(j.phase) : j.track ? `Now: ${esc(j.track)} · ${Math.round(100 * (j.track_progress || 0))}%` : "Waiting…"}</p>` :
        j.error ? `<p class="err">${esc(j.error)}</p>` : ""}</div>`;
  }).join("");
}

document.addEventListener("otome:jobs", async e => {
  if (!T.built) return;
  renderTxBar(); renderTxQueue(); renderTxList();
  if (!T.cdId) return;
  const mine = [...e.detail.progressed, ...e.detail.finished].some(j => j.cd_id === T.cdId);
  const j = liveJobFor(T.cdId), flipped = !!j !== T.liveHere;
  T.liveHere = !!j;
  if (mine || flipped) await loadTxData();
  else if (j) {   // cheap in-place update while a track is decoding
    const p = $(`[data-pct="${CSS.escape(j.track || "")}"]`, T.root);
    if (p) p.textContent = `${Math.round(100 * (j.track_progress || 0))}%`;
  }
});
document.addEventListener("otome:cds", () => {
  if (!T.built || view() !== "transcribe") return;
  if (T.pending && cdById(T.pending.cd)) { const o = T.pending; T.pending = null; selectTxCd(o.cd, o.path); }
  else if (!T.cdId) { const first = state.cds.find(c => c.audio_dir); if (first) selectTxCd(first.id); }
  renderTxList();
});
document.addEventListener("otome:overview", () => { if (T.built && view() === "transcribe") renderTxList(); });

views.transcribe = {
  async show(opts = {}) {
    if (!T.built) buildTranscribe();
    renderTxList(); renderTxQueue();
    const wasNew = J.whisper == null;
    renderTxBar();
    if (opts.cd && !cdById(opts.cd)) T.pending = opts;
    const first = state.cds.find(c => c.audio_dir);
    const cdId = opts.cd && cdById(opts.cd) ? opts.cd
      : lastCd && cdById(lastCd) && cdById(lastCd).audio_dir ? lastCd
      : T.cdId || (P.cdId && cdById(P.cdId) ? P.cdId : first && first.id);
    if (cdId) await selectTxCd(cdId, opts.path); else renderTxWork();
    await Promise.all([loadWhisper(), pollJobs()]);
    renderTxBar(); renderTxQueue(); renderTxList(); renderTxWork();
    if (wasNew) loadOverview();
  },
};

// the Library's "play" buttons and the Transcription tab's ▶ can name a track
const origShow = views.player.show;
views.player.show = async function (opts = {}) {
  await origShow.call(this, opts);
  if (!opts.track || !P.built || P.cdId !== opts.cd || !currentTrack_exists(opts.track)) return;
  if (P.path === opts.track) { if (audio.paused) audio.play().catch(() => {}); } else playTrack(opts.track);
};

// ---- floating mini player: follows you to Library / Transcription while a track is loaded
const mini = document.createElement("div");
mini.className = "mini"; mini.hidden = true;
mini.innerHTML = `<div class="mini-grip" title="Drag to move"></div>
  <div class="mini-cover"></div>
  <button class="mini-info" title="Back to the Player"><b class="mini-t"></b><small class="mini-s"></small></button>
  <button class="mini-b" data-m="prev" title="Previous track">⏮</button>
  <button class="mini-b mini-pp" data-m="play" title="Play / pause">▶</button>
  <button class="mini-b" data-m="next" title="Next track">⏭</button>
  <button class="mini-b mini-more" data-m="more" title="Show more upcoming lines (up to 5)">≡1</button>
  <button class="mini-b" data-m="pop" title="Pop out above other windows" hidden>⧉</button>
  <button class="mini-b" data-m="x" title="Close">✕</button>
  <div class="mini-seekrow"><span class="mini-cur">0:00</span>
    <input class="mini-seek" type="range" min="0" max="1000" value="0" aria-label="Seek">
    <span class="mini-dur">0:00</span></div>
  <div class="mini-line"></div>`;
document.body.appendChild(mini);
const MINI_LINES = "otome.miniLines";
let miniN = 1;
try { miniN = Math.min(5, Math.max(1, +localStorage.getItem(MINI_LINES) || 1)); } catch {}
const M = { dismissed: false, pip: null, line: "", seeking: false };
const mq = s => mini.querySelector(s);
function updateMini() {
  const t = currentTrack(), cd = cdById(P.cdId);
  const show = !!(P.path && t && view() !== "player" && !M.dismissed);
  mini.hidden = !show && !M.pip;
  if (!t || !cd) return;
  mq(".mini-t").textContent = t.name;
  mq(".mini-s").textContent = cd.title || "";
  const src = coverSrc(cd), cv = mq(".mini-cover");
  if (cv.dataset.src !== (src || "")) { cv.dataset.src = src || ""; cv.innerHTML = src ? `<img src="${esc(src)}" alt="">` : NOTE_SVG; }
  mq(".mini-pp").textContent = audio.paused ? "▶" : "❚❚";
  mq(".mini-more").textContent = "≡" + miniN;
  // the Player's own tick (and so P.idx) only runs while its page is showing, so find the line from the playhead here
  const cur = P.starts && P.starts.length ? lineAt(audio.currentTime) : P.idx;
  const first = Math.max(cur, 0), shown = (P.lines || []).slice(first, first + miniN);
  const key = `${first}|${cur}|${miniN}|${shown.length}|${P.cdId}|${P.path}|${lang()}|${P.twins.length}`;
  if (key !== M.line) {
    M.line = key;
    mq(".mini-line").innerHTML = shown.map((l, i) =>
      `<p class="${first + i === cur ? "now" : "next"}">${esc(l.text)}${P.twins[first + i] ? `<em>${esc(P.twins[first + i])}</em>` : ""}</p>`).join("");
    keepMiniInView();
  }
  const d = audio.duration;
  if (!M.seeking && isFinite(d) && d > 0) mq(".mini-seek").value = Math.round(audio.currentTime / d * 1000);
  mq(".mini-cur").textContent = fmtClock(audio.currentTime || 0);
  mq(".mini-dur").textContent = isFinite(d) && d > 0 ? fmtClock(d) : "–:––";
}

// drag the card anywhere (grip, cover-free padding, caption); position is remembered
const MINI_POS = "otome.miniPos";
function placeMini(x, y) {     // screen pixels (as from clientX / getBoundingClientRect)
  const z = uiZoom(), w = mini.offsetWidth * z, h = mini.offsetHeight * z;
  x = Math.min(Math.max(0, x), Math.max(0, innerWidth - w));
  y = Math.min(Math.max(0, y), Math.max(0, innerHeight - h));
  Object.assign(mini.style, { left: x / z + "px", top: y / z + "px", right: "auto", bottom: "auto" });
  return [x, y];
}
try { const p = JSON.parse(localStorage.getItem(MINI_POS) || "null"); if (p) mini.dataset.pos = "1", requestAnimationFrame(() => placeMini(p[0], p[1])); } catch {}
function keepMiniInView() {
  if (!mini.dataset.pos || mini.hidden || mini.classList.contains("in-pip")) return;
  const r = mini.getBoundingClientRect(); placeMini(r.left, r.top);
}
addEventListener("resize", keepMiniInView);
mini.addEventListener("pointerdown", e => {
  if (mini.classList.contains("in-pip") || e.button !== 0 || e.target.closest("button, input")) return;
  const r = mini.getBoundingClientRect(), dx = e.clientX - r.left, dy = e.clientY - r.top;
  mini.setPointerCapture(e.pointerId); mini.classList.add("dragging");
  const move = ev => { mini.dataset.pos = "1"; placeMini(ev.clientX - dx, ev.clientY - dy); };
  const up = () => {
    mini.classList.remove("dragging");
    mini.removeEventListener("pointermove", move); mini.removeEventListener("pointerup", up); mini.removeEventListener("pointercancel", up);
    try { const b = mini.getBoundingClientRect(); localStorage.setItem(MINI_POS, JSON.stringify([b.left, b.top])); } catch {}
  };
  mini.addEventListener("pointermove", move); mini.addEventListener("pointerup", up); mini.addEventListener("pointercancel", up);
});
mq(".mini-seek").addEventListener("pointerdown", () => { M.seeking = true; });
mq(".mini-seek").addEventListener("change", () => { M.seeking = false; });
mq(".mini-seek").addEventListener("input", e => {
  if (isFinite(audio.duration)) audio.currentTime = e.target.value / 1000 * audio.duration;
});
mini.addEventListener("click", async e => {
  if (e.target.closest(".mini-info, .mini-cover")) { if (M.pip) M.pip.close(); showView("player"); return; }
  const b = e.target.closest("[data-m]");
  if (!b) return;
  if (b.dataset.m === "play") togglePlay();
  else if (b.dataset.m === "prev") stepTrack(-1);
  else if (b.dataset.m === "next") stepTrack(1);
  else if (b.dataset.m === "more") {
    miniN = miniN % 5 + 1;
    try { localStorage.setItem(MINI_LINES, miniN); } catch {}
    M.line = "";
  }
  else if (b.dataset.m === "x") { audio.pause(); M.dismissed = true; }
  else if (b.dataset.m === "pop") {
    if (M.pip) { M.pip.close(); return; }
    try {
      // The desktop app (Electron) exposes Document Picture-in-Picture but has no window to host it.
      // A same-origin about:blank popup works there: the desktop shell opens this named popup as a
      // small always-on-top window, the stylesheets are copied in and the mini element is moved over.
      const w = M.pip = window.otomeDesktop
        ? window.open("about:blank", "otome-mini-player", "popup,width=540,height=235")
        : await documentPictureInPicture.requestWindow({ width: 525, height: 190 });
      if (!w) throw new Error("pop-out window was blocked");
      for (const sheet of document.styleSheets) {
        if (!sheet.href) continue;
        const l = w.document.createElement("link");
        l.rel = "stylesheet"; l.href = sheet.href; w.document.head.appendChild(l);
      }
      w.document.title = "Otome mini player";
      w.document.documentElement.dataset.theme = document.documentElement.dataset.theme || "";
      w.document.body.className = "mini-pip";
      w.document.body.appendChild(mini);
      mini.classList.add("in-pip");
      w.addEventListener("pagehide", () => {
        M.pip = null; mini.classList.remove("in-pip"); document.body.appendChild(mini); updateMini();
      });
    } catch (err) { M.pip = null; toast("Couldn't open the pop-out player.", true); }
  }
  updateMini();
});
if ("documentPictureInPicture" in window || window.otomeDesktop) mq('[data-m="pop"]').hidden = false;
addEventListener("pagehide", () => { try { if (M.pip) M.pip.close(); } catch { /* ignore */ } });
for (const ev of ["play", "pause", "loadedmetadata", "timeupdate", "emptied"]) audio.addEventListener(ev, () => {
  if (ev === "play") M.dismissed = false;
  updateMini();
});
new MutationObserver(updateMini).observe(document.body, { attributes: true, attributeFilter: ["data-view"] });

// pick up a job that was already running when the page loaded
loadWhisper().then(pollJobs);
})();
