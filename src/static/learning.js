/* 📖 Learning: Learn (the Player's page in Learning mode), Difficulty, Pre-study and Setup.
   Loaded after app.js and audio.js (window.OtomeApp, window.OtomeAudio). Back end: audio/jiten.py. */
(() => {
"use strict";
const { ask, $, $$, esc, api, toast, state, store, showView, views, coverSrc, NOTE_SVG, renderDicts, loadJiten,
  diffPill, diffStats, DIFF, cmpStr, cdMatches, pollActivity } = window.OtomeApp;
const root = $("#viewLearning");
const TABS = [["learn", "Learn", "The whole transcript with every word clickable: click one to look it up and mine it"],
  ["difficulty", "Difficulty", "How hard each CD is for you, from your Jiten known words"],
  ["prestudy", "Pre-study", "Learn a CD's new words in Anki before you listen"],
  ["setup", "Setup", "Jiten key, Anki mining and dictionaries"]];
const L = { built: false, tab: store.get("otome.learnTab", "learn"), timer: 0, deckTimer: 0, diffFilter: "",
  pre: { cd: 0, track: "", limit: 40, common: true, data: null, busy: false, picked: new Set(),
    picking: true, q: "", show: "", more: 0 } };   // picking: the cover grid is open; show: "" | "rated" | "none" | a label
if (!TABS.some(t => t[0] === L.tab)) L.tab = "learn";
const out = () => $("#lrnOut", root);
const cdById = id => state.cds.find(c => c.id === id);
const pct = (a, b) => b ? Math.round(100 * a / b) : 0;
// Jiten's tracks are keyed by their path; the file name is what people recognise
const fileName = p => (p || "").split(/[\\/]/).pop();

function build() {
  L.built = true;
  root.innerHTML = `<div class="lrn">
    <nav class="mtabs lrn-tabs" aria-label="Learning">${TABS.map(([k, label, tip]) =>
      `<button data-ltab="${k}" title="${esc(tip)}">${label}</button>`).join("")}
      <span class="lrn-known" id="lrnKnown" hidden></span>
      <button class="help-btn" data-tour-open="learning" title="How to set up Jiten and Anki, and mine a word" aria-label="Learning guide">?</button></nav>
    <div class="lrn-learn" id="lrnLearn"></div>
    <div class="lrn-out" id="lrnOut"></div></div>`;
  $(".lrn-tabs", root).addEventListener("click", e => {
    const b = e.target.closest("[data-ltab]");
    if (b) setTab(b.dataset.ltab);
    else if (e.target.closest("#lrnKnown")) loadKnown(true);
  });
  root.addEventListener("click", onClick);
  root.addEventListener("change", onChange);
}

async function setTab(tab, opts = {}) {
  L.tab = tab; store.set("otome.learnTab", tab);
  document.body.dataset.ltab = tab;
  for (const b of $$("[data-ltab]", root)) b.classList.toggle("on", b.dataset.ltab === tab);
  const learn = tab === "learn";
  $("#lrnLearn", root).hidden = !learn;
  out().hidden = learn;
  root.classList.toggle("is-learn-tab", learn);
  clearTimeout(L.timer);
  if (learn) return window.OtomeAudio.enterLearn($("#lrnLearn", root), opts.cd ? { cd: opts.cd } : {});
  window.OtomeAudio.leaveLearn();
  if (tab === "difficulty") return renderDifficulty();
  if (tab === "prestudy") { if (opts.cd) { L.pre.cd = opts.cd; L.pre.track = ""; L.pre.data = null; L.pre.picking = false; } return renderPrestudy(); }
  return renderSetup();
}

// ---------------------------------------------------------------- known words (Jiten's own totals)
const num = n => n == null ? "—" : n >= 1e6 ? (n / 1e6).toFixed(1).replace(/\.0$/, "") + "M" : n.toLocaleString("en-US");
const ago = t => {
  const s = Math.max(0, Date.now() / 1000 - t);
  return s < 90 ? "just now" : s < 5400 ? `${Math.round(s / 60)} min ago` : s < 129600 ? `${Math.round(s / 3600)} h ago` : `${Math.round(s / 86400)} days ago`;
};
async function loadKnown(force = false) {
  let r;
  try { r = await api(`/api/jiten/known${force ? "?force=1" : ""}`, { timeout: 30000 }); } catch { r = null; }
  L.known = r && r.enabled ? r : null;
  paintKnown();
}
function paintKnown() {
  const chip = $("#lrnKnown", root), k = L.known && L.known.known;
  if (chip) {
    chip.hidden = !L.known;
    chip.innerHTML = !L.known ? "" : k ? `<b>${num(k.words)}</b> words known` : `Jiten: ${esc(L.known.error || "")}`;
    chip.title = k ? `Your known words on Jiten${k.name ? ` (${k.name})` : ""}, checked ${ago(k.at)}. Click to check again.` : "Click to try again";
  }
  const box = $("#lrnKnownCard", root);
  if (box) box.innerHTML = knownCard();
}
function knownCard() {
  if (!L.known) return "";
  const k = L.known.known;
  if (!k) return `<div class="lrn-job bad">Couldn't read your known words from Jiten: ${esc(L.known.error || "")}</div>`;
  const s = k.split, stat = (label, v, tip = "") => `<div class="jk-stat"${tip ? ` title="${esc(tip)}"` : ""}><span>${label}</span><b>${num(v)}</b></div>`;
  return `<div class="jk-card">
    <div class="jk-stats">
      ${stat("Words known", k.words, `Young ${s.young.toLocaleString("en-US")} · Mature ${s.mature.toLocaleString("en-US")} · Mastered ${s.mastered.toLocaleString("en-US")} · Word sets ${s.wordSetMastered.toLocaleString("en-US")}`)}
      ${k.kanji != null ? stat("Kanji known", k.kanji) : ""}
      ${k.characters != null ? stat("Characters", k.characters) : ""}
      ${k.titles != null ? stat("Titles finished", k.titles) : ""}
    </div>
    <p class="hint jk-split">Young ${num(s.young)} · Mature ${num(s.mature)} · Mastered ${num(s.mastered)} · Word sets ${num(s.wordSetMastered)}
      — from <a href="https://jiten.moe" target="_blank" rel="noopener">Jiten</a>${k.name ? ` (${esc(k.name)})` : ""}, checked ${ago(k.at)}.
      <button class="link-btn" data-act="known">Check again</button></p></div>`;
}

views.learning = {
  show(opts = {}) {
    if (!L.built) build();
    setTab(opts.tab || L.tab, opts);
    if (!L.known || Date.now() / 1000 - ((L.known.known || {}).at || 0) > 600) loadKnown();
  },
  hide() {
    document.body.dataset.ltab = "";
    clearTimeout(L.timer);
    window.OtomeAudio.leaveLearn();
  },
};

const needKey = () => `<div class="lrn-card"><h3>Connect Jiten first</h3>
  <p class="hint">Difficulty ratings and pre-study decks use your known words on <a href="https://jiten.moe" target="_blank" rel="noopener">Jiten</a>.
    Make an API key in Jiten's settings and paste it into Setup.</p>
  <button class="btn primary" data-go-tab="setup">Open Setup</button></div>`;

// ---------------------------------------------------------------- Difficulty
function jobLine(j) {
  if (!j || j.state === "idle") return "";
  if (j.state === "running") return `<div class="lrn-job"><span class="spin"></span> ${esc(j.step || "Working…")}
    ${j.total ? `<span class="muted">${j.done} of ${j.total}</span>` : ""}
    <span class="muted lrn-job-bg">Runs in the background: you can leave this page and follow it in Activity.</span>
    ${j.total ? `<div class="tx-prog"><div style="width:${pct(j.done, j.total)}%"></div></div>` : ""}</div>`;
  if (j.state === "error") return `<div class="lrn-job bad">${esc(j.error || "Something went wrong")}</div>`;
  return "";
}
async function renderDifficulty() {
  clearTimeout(L.timer);
  const box = out();
  let r;
  try { r = await api("/api/jiten/ratings", { timeout: 20000 }); } catch (e) { box.innerHTML = `<div class="err">${esc(e.message)}</div>`; return; }
  if (L.tab !== "difficulty") return;
  if (!r.enabled) { box.innerHTML = needKey(); return; }
  state.jiten = { enabled: true, ratings: r.ratings || {}, job: r.job };
  const rated = state.cds.filter(c => (r.ratings[c.id] || {}).label).map(c => [c, r.ratings[c.id]]);
  const unrated = state.cds.filter(c => c.audio_dir && !(r.ratings[c.id] || {}).label).length;
  const counts = Object.fromEntries(Object.keys(DIFF).map(k => [k, rated.filter(([, x]) => x.label === k).length]));
  const shown = rated.filter(([, x]) => !L.diffFilter || x.label === L.diffFilter)
    .sort((a, b) => b[1].line_comp - a[1].line_comp || b[1].word_cov - a[1].word_cov || cmpStr(a[0].title, b[0].title));
  const last = r.settings && r.settings.last_refresh ? window.OtomeApp.fmtWhen(r.settings.last_refresh * 1000) : "never";
  const running = r.job && r.job.state === "running";
  box.innerHTML = `<div class="lrn-head">
      <div><h2>Difficulty for you</h2><p class="hint">How much of each CD you'd understand, from your known words on Jiten.
        A track is <b>Easy</b> when you know every word in most of its lines. Known words last checked: ${esc(last)}.</p></div>
      <div class="lrn-head-btns">
        <button class="btn primary" data-act="rate" ${running ? "disabled" : ""} title="Send new transcripts to Jiten and rate every CD with transcripts">Rate my library</button>
        <button class="btn" data-act="refresh" ${running ? "disabled" : ""} title="Check your known words again (no transcripts are sent)">Refresh known words</button></div></div>
    <div id="lrnKnownCard">${knownCard()}</div>
    ${jobLine(r.job)}
    <div class="lrn-chips">
      <button class="chip${L.diffFilter ? "" : " on"}" data-diff-filter="">All ${rated.length}</button>
      ${Object.entries(DIFF).map(([k, l]) => `<button class="chip diff-chip diff-${k}${L.diffFilter === k ? " on" : ""}" data-diff-filter="${k}">${l} ${counts[k]}</button>`).join("")}
      ${unrated ? `<span class="muted">${unrated} CD${unrated === 1 ? "" : "s"} with audio not rated yet (no transcript, or not rated)</span>` : ""}</div>
    ${shown.length ? `<div class="lrn-list">${shown.map(([c, x]) => {
      const src = coverSrc(c);
      return `<div class="lrn-row">
        <div class="lrn-cover">${src ? `<img loading="lazy" src="${esc(src)}" alt="">` : NOTE_SVG}</div>
        <div class="lrn-info"><b>${esc(c.title)}</b>
          <div class="diff-line"><div class="diff-bar diff-${x.label}"><i style="width:${x.word_cov}%"></i></div>
            <small>${esc(diffStats(x))} <span class="muted">(${x.new_common} common)</span></small></div></div>
        ${diffPill(x)}
        <div class="lrn-row-btns"><button class="btn" data-learn-cd="${c.id}" title="Open in Learn">📖 Learn</button>
          <button class="btn" data-pre-cd="${c.id}" title="Make a pre-study deck of its new words">Pre-study…</button></div></div>`;
    }).join("")}</div>`
      : `<p class="hint">${rated.length ? "No CDs with that rating." : "Nothing rated yet. Transcribe some CDs, then press Rate my library."}</p>`}`;
  if (running) L.timer = setTimeout(() => { renderDifficulty(); }, 2000);
  else if (r.job && r.job.state === "done" && L.wasRunning) { loadJiten(); loadKnown(true); }
  L.wasRunning = running;
}

// ---------------------------------------------------------------- Pre-study
function preCds() {
  const rated = (state.jiten && state.jiten.ratings) || {};
  return state.cds.filter(c => c.audio_dir).sort((a, b) => !!(rated[b.id] || {}).label - !!(rated[a.id] || {}).label || cmpStr(a.title, b.title));
}
const PICK_PAGE = 60;
// the CD picker: a search box, rating chips and a grid of covers, instead of one very long dropdown
function prePickable() {
  const p = L.pre, rated = state.jiten.ratings || {};
  return preCds().filter(c => {
    const lab = (rated[c.id] || {}).label || "";
    if (p.show === "rated" ? !lab : p.show === "none" ? lab : p.show && lab !== p.show) return false;
    return !p.q.trim() || cdMatches(c, p.q);
  });
}
function prePicker() {
  const p = L.pre, rated = state.jiten.ratings || {}, all = preCds();
  const n = k => all.filter(c => { const l = (rated[c.id] || {}).label || ""; return k === "rated" ? l : k === "none" ? !l : l === k; }).length;
  const chip = (k, label, cls = "") => `<button class="chip${cls}${p.show === k ? " on" : ""}" data-pre-show="${k}">${label} ${k ? n(k) : all.length}</button>`;
  return `<div class="lrn-card pre-pick">
    <div class="pre-pick-top">
      <input id="preQ" class="pre-q" aria-label="Search your CDs" type="search" placeholder="Search title, cast, character, label, series…" value="${esc(p.q)}" autocomplete="off">
      ${p.cd ? `<button class="btn" data-act="pickclose">Cancel</button>` : ""}</div>
    <div class="lrn-chips">${chip("", "All")}${chip("rated", "Rated")}
      ${Object.entries(DIFF).map(([k, l]) => chip(k, l, ` diff-chip diff-${k}`)).join("")}${chip("none", "Not rated")}</div>
    <div id="preGrid">${preGrid()}</div></div>`;
}
function preGrid() {
  const p = L.pre, rated = state.jiten.ratings || {}, list = prePickable(), max = PICK_PAGE + p.more;
  if (!list.length) return `<p class="hint">No CDs match.</p>`;
  return `<div class="pre-grid">${list.slice(0, max).map(c => {
    const src = coverSrc(c), r = rated[c.id];
    return `<button class="pre-tile${c.id === p.cd ? " on" : ""}" data-pre-pick="${c.id}" title="${esc(c.title)}">
      <span class="pre-tile-cover">${src ? `<img loading="lazy" src="${esc(src)}" alt="">` : NOTE_SVG}
        ${r && r.label ? diffPill(r).replace('class="diff-pill', 'class="diff-pill on-cover') : `<span class="pre-unrated">Not rated</span>`}</span>
      <span class="pre-tile-t">${esc(c.title)}</span>
      ${r && r.label ? `<small class="muted">${r.new} new · ${r.line_comp}% of lines</small>` : ""}</button>`;
  }).join("")}</div>
  ${list.length > max ? `<p class="pre-more"><button class="btn" data-act="pickmore">Show more (${list.length - max} left)</button></p>` : ""}`;
}
function preChosen(c) {
  const r = (state.jiten.ratings || {})[c.id], src = coverSrc(c);
  return `<div class="pre-chosen">
    <div class="lrn-cover">${src ? `<img src="${esc(src)}" alt="">` : NOTE_SVG}</div>
    <div class="pre-chosen-t"><b>${esc(c.title)}</b>
      <span>${r && r.label ? `${diffPill(r)} <small class="muted">${esc(diffStats(r))}</small>` : `<small class="muted">Not rated yet</small>`}</span></div>
    <button class="btn" data-act="pick">Change CD</button></div>`;
}
async function renderPrestudy() {
  const box = out(), p = L.pre;
  if (!state.jiten.enabled) { box.innerHTML = needKey(); return; }
  const cd = p.cd && cdById(p.cd);
  if (!cd) { p.cd = 0; p.picking = true; }
  let tracks = [];
  if (cd && !p.picking) {
    try { const r = (await api(`/api/jiten/cd?id=${p.cd}`)).rating; tracks = Object.entries((r && r.tracks) || {}).sort((a, b) => cmpStr(a[0], b[0])); } catch { /* no tracks list */ }
  }
  if (L.tab !== "prestudy") return;
  const d = p.data;
  box.innerHTML = `<div class="lrn-head"><div><h2>Pre-study deck</h2>
      <p class="hint">The common words of a CD you don't know yet, each on a line where it's (ideally) the only new word, made into
        Anki cards like your mined ones: the actor's line as audio, the cover, the source. Words you already have in Anki are skipped
        and your existing cards are never changed.</p></div></div>
    ${p.picking ? prePicker() : `<div class="lrn-card">
      ${preChosen(cd)}
      <div class="lrn-form">
      <label class="field"><span>Tracks</span><select id="preTrack"><option value="">Every story track</option>
        ${tracks.map(([path, t]) => `<option value="${esc(path)}" ${path === p.track ? "selected" : ""}>${esc(fileName(path))}${t.label ? ` · ${DIFF[t.label]} · ${t.new} new` : ""}</option>`).join("")}</select></label>
      <label class="field"><span>Up to</span><input id="preLimit" type="number" min="1" max="200" value="${p.limit}"></label>
      <label class="pl-anki-check"><input type="checkbox" id="preCommon" ${p.common ? "checked" : ""}> Common words only</label>
      <button class="btn primary" data-act="find" ${p.busy ? "disabled" : ""}>${p.busy ? "Finding words…" : "Find words"}</button>
    </div></div>
    <div id="preDeckJob"></div>
    ${d ? preList(d) : ""}`}`;
  if (p.picking) { const q = $("#preQ", box); if (q && !q.dataset.touched) q.focus({ preventScroll: true }); }
  else pollDeck();
}
function preList(d) {
  const p = L.pre;
  if (!d.words.length) return `<p class="hint">No new words to study${d.in_anki.length ? ` (${d.in_anki.length} are already in Anki)` : ""}. ${p.common ? "Try with Common words only off." : ""}</p>`;
  const n = d.words.filter((w, i) => p.picked.has(i)).length;
  const mark = u => esc(u.text.slice(0, u.start)) + `<b>${esc(u.text.slice(u.start, u.end))}</b>` + esc(u.text.slice(u.end));
  return `<div class="lrn-card">
    <div class="pre-summary"><span><b>${d.words.length}</b> words from ${d.total_unknown} new ones · deck <b>${esc(d.deck)}</b> · tag <code>${esc(d.tag)}</code></span>
      ${d.in_anki.length ? `<span class="muted" title="${esc(d.in_anki.join("、"))}">${d.in_anki.length} already in Anki, skipped</span>` : ""}
      <span class="pre-btns"><button class="link-btn" data-act="all">All</button> <button class="link-btn" data-act="none">None</button>
        <button class="btn primary" data-act="make" ${n ? "" : "disabled"}>Create ${n} card${n === 1 ? "" : "s"}</button></span></div>
    <table class="pre-table"><thead><tr><th></th><th>Word</th><th>Meaning</th><th>Line</th><th>Track</th></tr></thead><tbody>
    ${d.words.map((w, i) => `<tr class="${p.picked.has(i) ? "" : "off"}">
      <td><input type="checkbox" data-pick="${i}" ${p.picked.has(i) ? "checked" : ""} aria-label="Include ${esc(w.spelling)}"></td>
      <td><b class="pre-word">${esc(w.spelling)}</b><br><small>${esc(w.reading)}</small>
        <br><small class="muted" title="Jiten frequency rank · times on this CD">#${w.freq ?? "?"} · ×${w.count}</small></td>
      <td class="muted">${esc((w.meanings || []).join("; "))}</td>
      <td class="pre-line">${mark(w.use)}${w.use.others ? ` <small class="muted">+${w.use.others} new</small>` : ""}</td>
      <td class="muted"><small>${esc(w.use.track_no ? "Track " + String(w.use.track_no).padStart(2, "0") : fileName(w.use.track))}</small></td></tr>`).join("")}
    </tbody></table></div>`;
}
async function findWords() {
  const p = L.pre;
  p.track = $("#preTrack", root).value;
  p.limit = Math.max(1, Math.min(200, +$("#preLimit", root).value || 40)); p.common = $("#preCommon", root).checked;
  p.busy = true; p.data = null; renderPrestudy();
  try {
    p.data = await api("/api/jiten/prestudy/preview", { method: "POST", timeout: 300000,
      body: { cd_id: p.cd, track: p.track, limit: p.limit, common_only: p.common } });
    p.picked = new Set(p.data.words.map((_, i) => i));
  } catch (e) { toast(e.message, true); }
  p.busy = false;
  if (L.tab === "prestudy") renderPrestudy();
}
async function makeDeck() {
  const p = L.pre, d = p.data;
  const words = d.words.filter((_, i) => p.picked.has(i));
  if (!words.length) return;
  try {
    await api("/api/jiten/prestudy/make", { method: "POST", body: { cd_id: d.cd.id, words } });
    toast(`Making ${words.length} cards… (follow it in Activity)`);
    pollActivity();
    pollDeck();
  } catch (e) { toast(e.message, true); }
}
async function pollDeck() {
  clearTimeout(L.deckTimer);
  const box = $("#preDeckJob", root);
  if (!box) return;
  let j;
  try { j = (await api("/api/jiten/prestudy/job")).job; } catch { return; }
  if (!j || j.state === "idle") { box.innerHTML = ""; return; }
  if (j.state === "running") {
    box.innerHTML = `<div class="lrn-job"><span class="spin"></span> Making cards for ${esc(j.title)}: ${j.done} of ${j.total}
      <div class="tx-prog"><div style="width:${pct(j.done, j.total)}%"></div></div></div>`;
    L.deckTimer = setTimeout(pollDeck, 1200);
    return;
  }
  if (j.state === "error") { box.innerHTML = `<div class="lrn-job bad">${esc(j.error)}</div>`; return; }
  const sk = j.skipped || [], why = new Map();      // the same reason is said once, with its words
  sk.forEach(s => why.set(s.why, [...(why.get(s.why) || []), s.word]));
  const reasons = [...why].map(([w, words]) => `<li>${esc(w)} <span class="muted">(${esc(words.join("、"))})</span></li>`).join("");
  if (!j.made.length) {
    box.innerHTML = `<div class="lrn-job bad"><b>No cards were made for ${esc(j.title)}.</b><ul>${reasons}</ul></div>`;
    return;
  }
  box.innerHTML = `<div class="lrn-job ok">Made ${j.made.length} card${j.made.length === 1 ? "" : "s"} for ${esc(j.title)} in <b>${esc(j.deck || "")}</b>.
    ${sk.length ? `<details><summary>${sk.length} skipped</summary><ul>${reasons}</ul></details>` : ""}</div>`;
  if (L.deckToast !== j.made.length + "|" + j.title && j.done === j.total) {
    if (L.deckToast !== undefined) toast(`Pre-study deck ready: ${j.made.length} cards`);
    L.deckToast = j.made.length + "|" + j.title;
  }
}

// ---------------------------------------------------------------- Setup
async function renderSetup() {
  const box = out();
  let r;
  try { r = await api("/api/jiten/settings"); } catch (e) { box.innerHTML = `<div class="err">${esc(e.message)}</div>`; return; }
  if (L.tab !== "setup") return;
  const s = r.settings, v = k => esc(String(s[k] ?? ""));
  box.innerHTML = `<div class="lrn-card" id="jitenBox">
      <h3 class="tools-h">Jiten</h3>
      <p class="hint"><a href="https://jiten.moe" target="_blank" rel="noopener">Jiten</a> knows which Japanese words you know. With your API key
        the app rates how hard each CD is for you and finds the words for pre-study decks. Make a key on Jiten: Settings → API keys.
        It stays on this PC (data\\jiten.json) and is never sent to the phone.</p>
      <div class="pl-anki-grid">
        <label class="field"><span>API key ${s.has_key ? `<span class="pill ready">saved ${esc(s.key_hint)}</span>` : `<span class="pill planned">not set</span>`}</span>
          <input id="jkKey" type="password" autocomplete="off" placeholder="${s.has_key ? "Paste a new key to replace it" : "ak_…"}"></label>
        <label class="field"><span>Pre-study deck</span><input id="jkDeck" value="${v("prestudy_deck")}"></label>
        <label class="field" title="Jiten's frequency rank: words ranked this or better count as common"><span>Common = rank up to</span><input id="jkRank" type="number" min="1" value="${v("common_rank")}"></label>
      </div>
      <details class="pl-anki-more"><summary>Labels (share of lines where you know every word)</summary><div class="pl-anki-grid">
        <label class="field"><span>Easy from (%)</span><input id="jkEasy" type="number" min="0" max="100" value="${v("easy")}"></label>
        <label class="field"><span>Comfortable from (%)</span><input id="jkComf" type="number" min="0" max="100" value="${v("comfortable")}"></label>
        <label class="field"><span>Stretch from (%)</span><input id="jkStretch" type="number" min="0" max="100" value="${v("stretch")}"></label>
      </div><p class="hint">Below Stretch is Hard.</p></details>
      <div class="pl-anki-btns"><button class="btn primary" data-act="jsave">Save</button>
        <button class="btn" data-act="jtest" ${s.has_key ? "" : "disabled"}>Test key</button>
        ${s.has_key ? `<button class="link-btn" data-act="jforget">Remove key</button>` : ""}<span id="jkMsg" class="muted"></span></div>
      ${s.has_key ? `<div class="lrn-sync"><h4>Send my Anki words to Jiten</h4>
        <p class="hint">Marks the words of the Anki cards you've reviewed (${esc(s.sync_query)}) as known on Jiten, so the ratings
          match what you really know. This changes your Jiten account; nothing is removed there.</p>
        <button class="btn" data-act="sync">Count my Anki words…</button> <span id="jkSync" class="muted"></span></div>` : ""}
    </div>
    <div class="lrn-card" id="setupAnki"></div>
    <div class="lrn-card"><h3 class="tools-h">Words you mined before</h3>
      <p class="hint">The Diary notes every word you mine. Words mined earlier are still on your Anki cards: this adds them to
        your calendar and Summary review, on the day each card was made. Anki must be open; nothing changes there.</p>
      <div class="pl-anki-btns"><button class="btn" data-act="pastmined">Look in Anki…</button><span id="pmMsg" class="muted" role="status"></span></div></div>
    <div class="lrn-card" id="dictBox"></div>`;
  window.OtomeAudio.mountAnki($("#setupAnki", root));
  renderDicts();
}
async function saveJiten(extra = {}) {
  const val = id => $(id, root).value;
  const body = { prestudy_deck: val("#jkDeck"), common_rank: val("#jkRank"), easy: val("#jkEasy"),
    comfortable: val("#jkComf"), stretch: val("#jkStretch"), ...extra };
  const key = val("#jkKey").trim();
  if (key) body.api_key = key;
  if (key) {
    const t = await api("/api/jiten/test", { method: "POST", body: { key } });
    if (!t.ok) throw new Error(t.error);
  }
  await api("/api/jiten/settings", { method: "POST", body });
}
async function syncAnki(btn) {
  const msg = $("#jkSync", root);
  btn.disabled = true; msg.textContent = "Reading your Anki cards…";
  try {
    const dry = await api("/api/jiten/anki-sync", { method: "POST", timeout: 600000, body: { dry_run: true } });
    if (!dry.resolved) { msg.textContent = `Found ${dry.found} words in Anki, but none matched Jiten's dictionary.`; return; }
    if (!await ask(`Mark ${dry.resolved} words from your Anki cards as known on your Jiten account?\n(${dry.found} words found in Anki; ${dry.resolved} matched Jiten's dictionary.)`, "Mark as known")) { msg.textContent = ""; return; }
    msg.textContent = "Sending…";
    const r = await api("/api/jiten/anki-sync", { method: "POST", timeout: 600000, body: {} });
    msg.textContent = `Marked ${r.sent} words as known on Jiten. Refreshing the ratings…`;
    await api("/api/jiten/refresh", { method: "POST" }).catch(() => {});
    loadKnown(true);
  } catch (e) { msg.textContent = ""; toast(e.message, true); }
  finally { btn.disabled = false; }
}
async function pastMined(btn) {
  const msg = $("#pmMsg", root), n = (k, one, many = one + "s") => `${k} ${k === 1 ? one : many}`;
  btn.disabled = true; msg.textContent = "Reading your Anki cards…";
  try {
    const past = dry => api("/api/anki/past", { method: "POST", timeout: 600000, body: { dry_run: dry } }), r = await past(true);
    const left = r.unknown ? ` ${n(r.unknown, "card")} left out: ${r.unknown === 1 ? "its" : "their"} CD isn't in your library, or two CDs share its name.` : "";
    if (!r.words) { msg.textContent = (r.known ? "The Diary has them all already." : "No cards mined with this app found in Anki.") + left; return; }
    if (!await ask(`Add ${n(r.words, "word")} from ${n(r.cds, "CD")} to your Diary?${left ? "\n" + left.trim() : ""}`, "Add them")) { msg.textContent = ""; return; }
    const done = await past(false);
    msg.textContent = `Added ${n(done.words, "word")} from ${n(done.cds, "CD")} to your Diary.${left}`;
  } catch (e) { msg.textContent = ""; toast(e.message, true); }
  finally { btn.disabled = false; }
}

// ---------------------------------------------------------------- events
async function onClick(e) {
  const go = e.target.closest("[data-go-tab]");
  if (go) return setTab(go.dataset.goTab);
  const f = e.target.closest("[data-diff-filter]");
  if (f) { L.diffFilter = f.dataset.diffFilter; return renderDifficulty(); }
  const lc = e.target.closest("[data-learn-cd]");
  if (lc) return setTab("learn", { cd: +lc.dataset.learnCd });
  const pc = e.target.closest("[data-pre-cd]");
  if (pc) return setTab("prestudy", { cd: +pc.dataset.preCd });
  const pp = e.target.closest("[data-pre-pick]");
  if (pp) { Object.assign(L.pre, { cd: +pp.dataset.prePick, track: "", data: null, picking: false }); return renderPrestudy(); }
  const ps = e.target.closest("[data-pre-show]");
  if (ps) {
    L.pre.show = ps.dataset.preShow; L.pre.more = 0;
    $$("[data-pre-show]", root).forEach(b => b.classList.toggle("on", b === ps));
    $("#preGrid", root).innerHTML = preGrid();
    return;
  }
  const pick = e.target.closest("[data-pick]");
  if (pick) {
    const i = +pick.dataset.pick;
    pick.checked ? L.pre.picked.add(i) : L.pre.picked.delete(i);
    pick.closest("tr").classList.toggle("off", !pick.checked);
    const n = L.pre.picked.size, mk = $("[data-act=make]", root);
    if (mk) { mk.textContent = `Create ${n} card${n === 1 ? "" : "s"}`; mk.disabled = !n; }
    return;
  }
  const b = e.target.closest("[data-act]");
  if (!b) return;
  const act = b.dataset.act;
  try {
    if (act === "rate" || act === "refresh") {
      await api(`/api/jiten/${act}`, { method: "POST", body: {} });
      L.wasRunning = true;
      pollActivity();
      return renderDifficulty();
    }
    if (act === "known") return loadKnown(true);
    if (act === "find") return findWords();
    if (act === "pick" || act === "pickclose") { L.pre.picking = act === "pick"; return renderPrestudy(); }
    if (act === "pickmore") { L.pre.more += PICK_PAGE; $("#preGrid", root).innerHTML = preGrid(); return; }
    if (act === "make") return makeDeck();
    if (act === "all" || act === "none") {
      L.pre.picked = new Set(act === "all" ? L.pre.data.words.map((_, i) => i) : []);
      return renderPrestudy();
    }
    if (act === "jsave") {
      b.disabled = true;
      await saveJiten();
      toast("Jiten settings saved");
      loadKnown(true);
      document.dispatchEvent(new CustomEvent("otome:jiten-changed"));
      return renderSetup();
    }
    if (act === "jtest") {
      const t = await api("/api/jiten/test", { method: "POST", body: {} });
      $("#jkMsg", root).textContent = t.ok ? `The key works${t.expires ? ` (expires ${t.expires})` : ""}.` : t.error;
      return;
    }
    if (act === "jforget") {
      if (!await ask("Remove the Jiten API key from this PC? Ratings stay, but won't update until you add a key again.", "Remove", true)) return;
      await api("/api/jiten/settings", { method: "POST", body: { api_key: "" } });
      L.known = null; paintKnown();
      document.dispatchEvent(new CustomEvent("otome:jiten-changed"));
      return renderSetup();
    }
    if (act === "sync") return syncAnki(b);
    if (act === "pastmined") return pastMined(b);
  } catch (err) { b.disabled = false; toast(err.message, true); }
}
function onChange(e) {
  if (e.target.id === "preTrack") { L.pre.track = e.target.value; L.pre.data = null; }
}
// searching only redraws the grid, so the box keeps its focus
root.addEventListener("input", e => {
  if (e.target.id !== "preQ") return;
  e.target.dataset.touched = "1";
  L.pre.q = e.target.value; L.pre.more = 0;
  $("#preGrid", root).innerHTML = preGrid();
});
document.addEventListener("otome:jiten", () => {
  if (document.body.dataset.view === "learning" && L.tab === "difficulty") renderDifficulty();
});
})();
