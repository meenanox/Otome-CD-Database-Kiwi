/* Diary: a calendar of what you listened to and learned, one entry per CD (From–To) with its own diary page,
   Entries (everything you wrote, searchable) and Summary review. Loaded after app.js (window.OtomeApp).
   Back end: core/diary.py. Design: docs/specs/2026-11-09-diary-design.md */
(() => {
"use strict";
const { $, $$, esc, api, toast, toastAction, state, store, views, coverSrc, NOTE_SVG, openDetail, showView, plural, fmtDate, ask,
        shownTitle, fmtSecs, vaShown, seriesShown, labelShown, searchText, searchWords, goHash, renameView } = window.OtomeApp;

const root = $("#viewDiary");
const TABS = [["calendar", "Calendar"], ["entries", "Entries"], ["summary", "Summary review"]];
const isTab = t => TABS.some(([k]) => k === t);
const D = {
  built: false, tab: store.get("otome.diaryTab", "calendar"), mode: store.get("otome.diaryMode", "month"),
  r18: !!store.get("otome.diaryBlur", false), day: today(), days: {}, range: null,
  per: Object.assign({ kind: "month", year: new Date().getFullYear(), month: new Date().getMonth() + 1 },
                     store.get("otome.diaryPeriod", {})),
  years: null, months: new Set(), jump: 0, q: "", series: null,
  entry: null,                                       // {s, i, job}: the diary page that's open, s.items[i] being its CD
  list: { data: null, q: "", what: "", stars: "", sort: "new", shown: 40, y: 0 },
  sum: null, asked: {},                              // the Summary on screen; the newest question per screen
};
const WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
const MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];
const SCALES = [["spice", "Spice", "🌶️"], ["fluff", "Fluff", "🩷"], ["angst", "Angst", "💧"], ["comedy", "Comedy", "😆"]];
const FIRST_DAY = "1980-01-01";                      // as in core/diary.py
let loaded = state.cds.length > 0;                   // the page can open before the library has arrived

// ---------------------------------------------------------------- helpers
function today() { return iso(new Date()); }
function iso(d) { return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`; }
function parse(s) { const [y, m, d] = s.split("-").map(Number); return new Date(y, m - 1, d); }
function addDays(s, n) { const d = parse(s); d.setDate(d.getDate() + n); return iso(d); }
function addMonths(s, n) { const d = parse(s), last = new Date(d.getFullYear(), d.getMonth() + n + 1, 0); return iso(new Date(last.getFullYear(), last.getMonth(), Math.min(d.getDate(), last.getDate()))); }
function monday(s) { const d = parse(s); return addDays(s, -((d.getDay() + 6) % 7)); }
const isDay = s => /^\d{4}-\d{2}-\d{2}$/.test(s || "") && iso(parse(s)) === s;
const clone = x => JSON.parse(JSON.stringify(x));
const cdById = id => state.cds.find(c => c.id === id) || (state.hiddenCds || []).find(c => c.id === id);
const isAdult = cd => !!cd && cd.audience === "Adult";
// a hover text that would give away what Blur R18 hides stays empty
const tip = (cd, text) => D.r18 && isAdult(cd) ? "" : text;
const fileName = p => (p || "").split(/[\\/]/).pop().replace(/\.[^.]+$/, "");
const uid = () => [...crypto.getRandomValues(new Uint8Array(8))].map(b => b.toString(16).padStart(2, "0")).join("");
// always English, like the rest of the page, whatever language the browser is in
const DAYS = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"];
const fullDay = s => { const d = parse(s); return `${d.getDate()} ${MONTHS[d.getMonth()]} ${d.getFullYear()}`; };
const longDay = s => `${DAYS[parse(s).getDay()]} ${fullDay(s)}`;
const shortDay = fmtDate;
const range = s => s.end_day && s.end_day !== s.day ? `${shortDay(s.day)} – ${shortDay(s.end_day)}` : shortDay(s.day);
function cover(cd, cls = "dy-cv") {
  const src = cd && coverSrc(cd);
  return `<span class="${cls}${isAdult(cd) ? " adult" : ""}">${src ? `<img src="${esc(src)}" alt="" loading="lazy" draggable="false">` : NOTE_SVG}</span>`;
}
function titleOf(cd, fallback, html) {
  if (!cd) return loaded ? `<span class="muted">${html || esc(fallback || "Removed CD")} · no longer in library</span>` : `<span class="muted">${esc(fallback || "…")}</span>`;
  return `<span class="${isAdult(cd) ? "adult-t" : ""}" data-r18="${esc("R18 CD" + (cd.label ? " · " + labelShown(cd) : ""))}">${html || esc(shownTitle(cd))}</span>`;
}
function stars(n, act, label = "stars") {
  return `<span class="dy-stars" role="group" aria-label="${label}">${[1, 2, 3, 4, 5].map(i =>
    `<button data-act="${act}" data-v="${i}" class="${i <= (n || 0) ? "on" : ""}" aria-pressed="${i === (n || 0)}" aria-label="${i} star${i > 1 ? "s" : ""}">★</button>`).join("")}</span>`;
}
const starsRO = n => n ? `<span class="dy-st" role="img" aria-label="${plural(n, "star")}">${"★".repeat(n)}</span>` : "";
// a calendar entry's CD item (entries hold one CD; older sessions may hold several)
const cdItems = s => s.items.map((it, i) => [it, i]).filter(([it]) => it.kind === "cd" || it.kind === "track");
const nameOf = (it, cd) => it.kind === "track" ? esc(it.title || fileName(it.track)) : titleOf(cd, it.title);
// an entry begun from a day's own plays: those are real listens, so there's nothing to tick
const heardOn = (s, it) => !!(it && it.data && it.data.heard_day === s.day);
const scalesOf = it => (it && it.data && it.data.scales) || {};

// ---------------------------------------------------------------- saving
// Every entry, and every CD's learning notes, is a job with its own line: one request at a time, always sending the
// newest text. What the PC doesn't have yet is also kept in the browser, so a closed tab or a stopped app loses
// nothing: it goes out when the page is opened again. Each save says which copy it started from (base); when that
// was changed on the phone or in another window meanwhile, the two are put together instead of one replacing the other.
const Q = new Map();
const KEPT = "otome.diaryUnsaved";
const post = (path, body) => api(path, { method: "POST", body });
const entryJob = (s, base) => ({ key: "e:" + s.uid, s, base, path: "/api/diary/session",
  body: j => ({ session: j.s, base: j.base ? j.base.updated_at : undefined }), send: sendEntry, pack: j => ({ s: j.s, base: j.base, sent: j.sent }) });
const notesJob = (cd_id, notes, at) => ({ key: "n:" + cd_id, cd_id, notes, base: { notes, updated_at: at || "" }, path: "/api/diary/cd-notes",
  body: j => ({ cd_id: j.cd_id, notes: j.notes, base: j.base.updated_at }), send: sendNotes, pack: j => ({ cd_id: j.cd_id, notes: j.notes, base: j.base, sent: j.sent }) });
const same = s => JSON.stringify([s.day, s.end_day || null, s.notes || "", s.items.map(i => [i.uid, i.stars || null, i.notes || "", scalesOf(i)])]);

function keep(job) {
  const all = store.get(KEPT, null) || {};
  if (job.dirty || job.busy) all[job.key] = job.pack(job); else delete all[job.key];
  if (Object.keys(all).length) store.set(KEPT, all); else { try { localStorage.removeItem(KEPT); } catch { /* private mode */ } }
}
// something changed. wait: typing is saved in a moment, a click at once; lib: the library should hear of it too
function touch(job, { wait = 700, lib = false } = {}) {
  Q.set(job.key, job);
  job.dirty = true;
  job.lib = job.lib || lib;
  if (job.draft) {                                   // the first word or star makes it a real entry
    job.draft = false;
    if (D.entry && D.entry.job === job) { renameView(address()); paintEntry(); }
  }
  keep(job);
  say(job, "Saving…");
  clearTimeout(job.timer);
  if (!wait) return push(job);
  job.timer = setTimeout(() => push(job), wait);
}
function push(job) {
  clearTimeout(job.timer);
  if (job.busy) return job.busy;                     // that round goes on until nothing is left to save
  if (!job.dirty) return Promise.resolve(true);
  return job.busy = (async () => {
    try {
      while (job.dirty) { job.dirty = false; await job.send(job); }
      job.error = null; job.tries = 0;
      say(job, "Saved");
      return true;
    } catch (e) {
      job.dirty = true; job.error = e; job.tries = (job.tries || 0) + 1;
      say(job, "Not saved yet");
      // the app doesn't answer: again by itself, less and less often. A refusal waits for the user
      if (!e.status || e.status >= 500) job.timer = setTimeout(() => push(job), Math.min(60, 4 * job.tries) * 1000);
      return false;
    } finally {
      job.busy = null;
      if (!job.dirty) Q.delete(job.key);
      keep(job); unsavedBar();
      if (!job.dirty && job.lib) { job.lib = false; tellLibrary(job.s ? job.s.items.map(i => i.cd_id) : []); }
    }
  })();
}
const flush = () => Promise.all([...Q.values()].map(push));
// stop saving this one (it's about to be deleted) and wait for a save already on its way
async function drop(job) {
  clearTimeout(job.timer); job.dirty = false;
  if (job.busy) await job.busy;
  clearTimeout(job.timer); job.dirty = false; job.error = null;
  Q.delete(job.key); keep(job); unsavedBar();
}
function tellLibrary(ids) { document.dispatchEvent(new CustomEvent("otome:diary", { detail: { cds: ids.filter(Boolean) } })); }
function say(job, text) {
  const E = D.entry;
  const box = !E ? null : E.job === job ? $("#dySaved", root) : E.notes === job ? $("#dyLnSaved", root) : null;
  if (box) { box.textContent = text; box.classList.toggle("bad", text.startsWith("Not")); }
}
function unsavedBar() {
  const box = $("#dyUnsaved", root), bad = [...Q.values()].filter(j => j.error);
  if (!box) return;
  box.hidden = !bad.length;
  if (!bad.length) return;
  const refused = bad.find(j => j.error.status && j.error.status < 500);
  box.innerHTML = `<span><b>Not saved yet.</b> ${esc((refused || bad[0]).error.message)} What you wrote is kept in this browser${refused ? "" : " and saved as soon as the app answers"}.</span>
    <button class="btn ghost sm" data-act="save-again">Try again</button>${refused ? `<button class="link-btn danger" data-act="save-drop">Throw it away</button>` : ""}`;
}

async function sendEntry(job) {
  const sent = clone(job.s), body = { ...job.body(job), session: sent };
  const before = job.sent;
  job.sent = sent;
  const r = await post(job.path, body);
  if (r.conflict) { joinEntry(job, r.conflict, before); return; }
  const s = job.s, now = r.session;
  job.base = clone(now);
  s.updated_at = now.updated_at;
  if ((s.end_day || null) === (sent.end_day || null)) s.end_day = now.end_day;
  now.items.forEach((it, i) => { const m = s.items[i]; if (m && m.uid === it.uid && !!m.listened === !!sent.items[i].listened) m.listened = it.listened; });
  putLocal(s);
  if (D.entry && D.entry.job === job) paintEntry();
}
async function sendNotes(job) {
  const sent = job.notes, before = job.sent;
  const body = job.body(job);
  job.sent = sent;
  const r = await post(job.path, body);
  if (!r.conflict) { job.base = { notes: sent, updated_at: r.updated_at }; return; }
  const base = before === r.conflict.notes ? r.conflict : job.base;       // our own save, whose answer got lost
  const joined = joinText(job.notes, r.conflict.notes, base.notes);
  if (joined !== job.notes) {
    job.notes = joined;
    const box = D.entry && D.entry.notes === job && $("#dyLearnNotes", root);
    if (box) { box.value = joined; grow(box); }
    toast("Your learning notes were changed somewhere else too. Both texts are kept.");
  }
  job.base = r.conflict; job.dirty = true;
}
// two versions of a text that both started from base
function joinText(mine, theirs, base) {
  mine = mine || ""; theirs = theirs || ""; base = base || "";
  if (mine === theirs || theirs === base) return mine;
  if (mine === base) return theirs;
  if (mine.includes(theirs)) return mine;
  if (theirs.includes(mine)) return theirs;
  if (base && mine.startsWith(base) && theirs.startsWith(base)) return `${mine.trimEnd()}\n\n${theirs.slice(base.length).trim()}`;
  return `${mine.trimEnd()}\n\n${theirs.trim()}`;
}
// the stored entry isn't the one this edit started from: what wasn't touched here follows it, texts written in both stay
function joinEntry(job, theirs, before) {
  const s = job.s, was = same(s);
  const base = before && same(before) === same(theirs) ? theirs : job.base || theirs;
  const eq = (a, b) => JSON.stringify(a ?? null) === JSON.stringify(b ?? null);
  const pick = (o, k, b, t) => { if (eq(o[k], (b || {})[k])) o[k] = t[k]; };
  if (eq([s.day, s.end_day], [base.day, base.end_day])) { s.day = theirs.day; s.end_day = theirs.end_day; }
  pick(s, "time", base, theirs);
  s.notes = joinText(s.notes, theirs.notes, base.notes);
  for (const t of theirs.items) {
    const m = s.items.find(x => x.uid === t.uid), b = base.items.find(x => x.uid === t.uid);
    if (!m) { if (!b) s.items.push(clone(t)); continue; }
    for (const k of ["stars", "listened", "title", "cd_id"]) pick(m, k, b, t);
    m.notes = joinText(m.notes, t.notes, (b || {}).notes);
    const sc = { ...scalesOf(m) };
    for (const [k] of SCALES) if (eq(sc[k], scalesOf(b)[k])) sc[k] = scalesOf(t)[k];
    m.data = { ...(t.data || {}), ...(m.data || {}), scales: sc };
  }
  s.deleted = false;
  job.base = clone(theirs); job.dirty = true;
  if (theirs.deleted) toast("This entry had been deleted somewhere else. What you just changed keeps it.");
  else if (same(theirs) !== was) toast("This entry was changed somewhere else too. Both versions are kept.");
  if (D.entry && D.entry.job === job) { fillTexts(); paintEntry(); }
}
// leaving the page: the last words go out on their own (and stay in the browser until the PC is known to have them)
function lastCall() {
  leaveTyping();
  for (const j of Q.values()) {
    if (!j.dirty) continue;
    const body = JSON.stringify(j.body(j));
    j.sent = j.s ? clone(j.s) : j.notes;
    keep(j);
    try { fetch(j.path, { method: "POST", body, headers: { "Content-Type": "application/json" }, keepalive: true }).catch(() => {}); } catch { /* it's kept */ }
  }
}
window.addEventListener("pagehide", lastCall);
document.addEventListener("visibilitychange", () => { if (document.visibilityState === "hidden") flush(); });
// what an earlier visit couldn't save
function recover() {
  for (const x of Object.values(store.get(KEPT, null) || {})) {
    const job = x.s ? entryJob(x.s, x.base) : Object.assign(notesJob(x.cd_id, x.notes, ""), { base: x.base });
    job.sent = x.sent;
    touch(job, { wait: 0, lib: !!x.s });
  }
}

// ---------------------------------------------------------------- shell, and where this is
const address = () => { const E = D.entry;
  return "#diary" + (!E ? (D.tab === "calendar" ? "" : "/" + D.tab) : E.job.draft ? `/new/${E.s.items[E.i].cd_id}/${E.s.day}` : `/entry/${E.s.uid}`); };
function build() {
  D.built = true;
  if (!isTab(D.tab)) D.tab = "calendar";
  root.innerHTML = `<div class="dy">
    <div class="dy-head">
      <nav class="mtabs dy-tabs" aria-label="Diary">${TABS.map(([k, l]) => `<button data-dtab="${k}">${l}</button>`).join("")}</nav>
      <label class="dy-blur" title="Blur covers, titles and notes of CDs tagged Adult"><span>Blur R18</span>
        <span class="switch sm"><input type="checkbox" id="dyBlur" ${D.r18 ? "checked" : ""} aria-label="Blur R18"><span></span></span></label>
    </div>
    <div id="dyUnsaved" class="err dy-unsaved" role="alert" hidden></div>
    <div id="dyBody"></div></div>`;
  root.classList.toggle("r18", D.r18);
  root.addEventListener("click", onClick);
  root.addEventListener("keydown", onKey);
  root.addEventListener("input", onInput);
  root.addEventListener("change", onChange);
  root.addEventListener("focusout", e => { if (e.target.dataset.typing && e.target.isConnected) commitDate(e.target); });
  root.addEventListener("dragstart", onDragStart);
  root.addEventListener("dragend", () => $$(".dy-cell.over", root).forEach(c => c.classList.remove("over")));
  root.addEventListener("dragover", e => { const z = e.target.closest(".dy-cell"); if (z) { e.preventDefault(); e.dataTransfer.dropEffect = "copy"; z.classList.add("over"); } });
  root.addEventListener("dragleave", e => { const z = e.target.closest(".dy-cell"); if (z && !z.contains(e.relatedTarget)) z.classList.remove("over"); });
  root.addEventListener("drop", onDrop);
  root.addEventListener("pointerover", onPoint);
  root.addEventListener("focusin", onPoint);
  document.addEventListener("click", e => { const j = $(".dy-jump[open]", root); if (j && e.target.isConnected && !j.contains(e.target)) j.open = false; });
  unsavedBar();
}
function draw() {
  $$("[data-dtab]", root).forEach(b => { const on = b.dataset.dtab === D.tab; b.classList.toggle("on", on); if (on) b.setAttribute("aria-current", "page"); else b.removeAttribute("aria-current"); });
  if (D.entry) return renderEntry();
  if (D.tab === "summary") return renderSummary();
  if (D.tab === "entries") return showEntries();
  return loadCalendar();
}
function setTab(t) {
  leaveEntry();
  D.tab = isTab(t) ? t : "calendar";
  D.list.y = 0;
  store.set("otome.diaryTab", D.tab);
  goHash(address());
  return draw();
}
// the library or its language changed: draw again what shows it, never the boxes being typed in
function live() {
  if (!D.built || root.hidden) return;
  if (D.entry) return paintEntry();
  if (D.tab === "calendar") drawCalendar();
  if (D.tab === "entries" && D.list.data) drawList();
  if (D.tab === "summary" && D.sum) drawSummary();
}
document.addEventListener("otome:cds", () => {
  const first = !loaded;
  loaded = true;
  if (first && D.entry && !root.hidden) renderEntry(); else live();
});
document.addEventListener("otome:lang", live);
const newest = key => { const n = D.asked[key] = (D.asked[key] || 0) + 1; return () => D.asked[key] === n; };

// ---------------------------------------------------------------- calendar
function rangeFor() {
  if (D.mode === "week") { const s = monday(D.day); return [s, addDays(s, 6)]; }
  const d = parse(D.day), first = iso(new Date(d.getFullYear(), d.getMonth(), 1));
  const last = iso(new Date(d.getFullYear(), d.getMonth() + 1, 0));
  return [monday(first), addDays(monday(last), 6)];
}
const onCalendar = () => D.tab === "calendar" && !D.entry;
async function loadCalendar() {
  const [from, to] = D.range = rangeFor(), mine = newest("calendar");
  if (onCalendar()) drawCalendar();
  loadPeriods();
  try {
    await flush();
    const r = await api(`/api/diary/calendar?from=${from}&to=${to}`);
    if (!mine()) return;
    D.days = r.days || {};
    for (const j of Q.values()) if (j.s) putLocal(j.s);        // not on the PC yet, but written
  } catch (e) { toast(e.message, true); }
  if (onCalendar()) drawCalendar();
}
async function loadPeriods() {
  try { const r = await api("/api/diary/periods"); D.years = r.years; D.months = new Set(r.months); } catch { /* the pickers do without */ }
  const pop = $(".dy-jump", root);
  if (pop && !pop.open) OtomeFocus.keep(root, () => { pop.outerHTML = jumpHTML(); });
}
// the calendar in memory follows an edit without waiting for the PC's answer
function putLocal(s) {
  for (const x of Object.values(D.days)) if (x.sessions) x.sessions = x.sessions.filter(y => y.uid !== s.uid);
  if (s.deleted || !D.range) return;
  const last = s.end_day && s.end_day < D.range[1] ? s.end_day : s.end_day ? D.range[1] : s.day;
  for (let d = s.day > D.range[0] ? s.day : D.range[0]; d <= last && d <= D.range[1]; d = addDays(d, 1))
    (D.days[d] = D.days[d] || { cds: [], finished: [], learning: [], sessions: [] }).sessions.push(s);
}
function title() {
  const d = parse(D.day);
  if (D.mode === "month") return `${MONTHS[d.getMonth()]} ${d.getFullYear()}`;
  const s = parse(monday(D.day)), e = parse(addDays(monday(D.day), 6));
  return `${s.getDate()} ${MONTHS[s.getMonth()].slice(0, 3)} – ${e.getDate()} ${MONTHS[e.getMonth()].slice(0, 3)} ${e.getFullYear()}`;
}
// the month's name opens a small window with every month of a year, the ones with something in them marked
function jumpHTML(open = false) {
  const y = D.jump = open && D.jump || parse(D.day).getFullYear(), now = new Date().getFullYear(), at = D.day.slice(0, 7);
  const years = []; for (let i = Math.max(now + 1, y); i >= Math.min(+FIRST_DAY.slice(0, 4), y); i--) years.push(i);
  return `<details class="tx-menu dy-jump" ${open ? "open" : ""}><summary id="dyJump" title="Go to another month"><h2>${esc(title())}</h2><span aria-hidden="true">▾</span></summary>
    <div class="tx-menu-pop"><div class="dy-jump-y"><button class="icon-btn" data-act="jump-year" data-v="${y - 1}" aria-label="Previous year">‹</button>
      <select data-f="jump-year" aria-label="Year">${years.map(i => `<option ${i === y ? "selected" : ""}>${i}</option>`).join("")}</select>
      <button class="icon-btn" data-act="jump-year" data-v="${y + 1}" aria-label="Next year">›</button></div>
    <div class="dy-jump-m">${MONTHS.map((m, i) => { const k = `${y}-${String(i + 1).padStart(2, "0")}`, has = D.months.has(k);
      return `<button data-act="jump" data-v="${k}" class="${k === at ? "on" : ""}${has ? " has" : ""}" aria-label="${m} ${y}${has ? ", has something in it" : ""}">${m.slice(0, 3)}</button>`; }).join("")}</div></div></details>`;
}
function drawCalendar() {
  const body = $("#dyBody", root), inside = root.contains(document.activeElement);
  const [from, to] = D.range || rangeFor(), month = parse(D.day).getMonth();
  if (!$("#dyGrid", body)) body.innerHTML = `<div class="dy-cal-head" id="dyCalHead"></div>
    <div class="dy-main">
      <div class="dy-cal">
        <div class="dy-grid" id="dyGrid" role="grid" aria-label="Calendar"></div>
        <p class="hint dy-legend">To write about a CD, choose a day, find the CD beside the calendar and click it. Dragging it onto a day works too. Click a cover to open its diary page.
          <span class="dy-done">✓</span> finished · <span class="dy-has">✎</span> has an entry · 📖 words learned</p>
      </div>
      <div class="dy-side">
        <div class="dy-add">
          <h3>Add to your diary</h3>
          <input type="search" id="dyFind" placeholder="Search a series or title" value="${esc(D.q)}" aria-label="Search a series or title" autocomplete="off">
          <div id="dyFound"></div>
        </div>
        <div class="dy-day" id="dyDay"></div>
      </div>
    </div>`;
  const head = $("#dyCalHead", body), open = $(".dy-jump[open]", head);
  if (!open) OtomeFocus.keep(head, () => { head.innerHTML = `
      <button class="icon-btn" data-act="prev" aria-label="Previous ${D.mode}">‹</button>
      ${jumpHTML()}
      <button class="icon-btn" data-act="next" aria-label="Next ${D.mode}">›</button>
      <button class="btn ghost sm" data-act="today">Today</button>
      <span class="seg dy-mode"><button data-act="mode" data-v="month" class="${D.mode === "month" ? "on" : ""}" aria-pressed="${D.mode === "month"}">Month</button><button data-act="mode" data-v="week" class="${D.mode === "week" ? "on" : ""}" aria-pressed="${D.mode === "week"}">Week</button></span>`; });
  $(".dy-cal", body).className = "dy-cal " + D.mode;
  const weeks = [];
  for (let d = from; d <= to; d = addDays(d, 7)) weeks.push(`<div class="dy-wk" role="row">${[0, 1, 2, 3, 4, 5, 6].map(n => { const x = addDays(d, n);
    return dayCell(x, D.mode === "month" && parse(x).getMonth() !== month); }).join("")}</div>`);
  const grid = $("#dyGrid", body), at = document.activeElement, onDay = grid.contains(at) && at.closest(".dy-cell");
  grid.innerHTML = `<div class="dy-wk" role="row">${WEEKDAYS.map(w => `<div class="dy-wd" role="columnheader">${w}</div>`).join("")}</div>${weeks.join("")}`;
  if (onDay || (inside && document.activeElement === document.body)) focusDay();       // also back from an entry
  drawFound(); drawDay();
}
const focusDay = () => $(".dy-cell.sel", root)?.focus({ preventScroll: true });
function drawFound() { const box = $("#dyFound", root); if (box) OtomeFocus.keep(box, () => { box.innerHTML = foundHTML(); }); }
function drawDay() { const box = $("#dyDay", root); if (box) OtomeFocus.keep(box, () => { box.innerHTML = dayPanel(); }); }
function selectDay(d) {
  const month = parse(D.day).getMonth(), seen = D.range && d >= D.range[0] && d <= D.range[1] && (D.mode === "week" || parse(d).getMonth() === month);
  D.day = d;
  if (!seen) return loadCalendar();
  $$(".dy-cell", root).forEach(c => { const on = c.dataset.d === d; c.classList.toggle("sel", on); c.tabIndex = on ? 0 : -1; c.setAttribute("aria-selected", on); });
  drawFound(); drawDay();
}
// what a day shows: entries first (covers you wrote about), then what was only played
function dayCds(d) {
  const x = D.days[d] || {}, out = new Map();
  for (const s of x.sessions || []) for (const [it, i] of cdItems(s)) { const k = it.cd_id || `gone-${s.uid}-${i}`; if (!out.has(k)) out.set(k, { cd_id: it.cd_id, entry: s.uid, i }); }
  for (const c of x.cds || []) if (!out.has(c.cd_id)) out.set(c.cd_id, { cd_id: c.cd_id, entry: null });
  return [...out.values()];
}
const entryOn = (day, cdId) => { for (const s of (D.days[day] || {}).sessions || []) { const hit = cdItems(s).find(([it]) => it.cd_id === cdId); if (hit) return [s, hit[1]]; } return null; };
const playedOn = (day, cdId) => ((D.days[day] || {}).cds || []).some(c => c.cd_id === cdId && (c.heard_s > 0 || !c.logged));
function dayCell(d, outside) {
  const x = D.days[d] || {}, cds = dayCds(d), fin = new Set(x.finished || []), learned = (x.learning || []).length > 0;
  const max = D.mode === "week" ? 12 : 4, wrote = cds.filter(c => c.entry).length;
  const about = [longDay(d), cds.length && plural(cds.length, "CD"), wrote && `${wrote} with an entry`, learned && "words learned"].filter(Boolean).join(", ");
  return `<div class="dy-cell${outside ? " out" : ""}${d === D.day ? " sel" : ""}${d === today() ? " now" : ""}" data-act="day" data-d="${d}" role="gridcell"
      tabindex="${d === D.day ? 0 : -1}" aria-selected="${d === D.day}" aria-label="${esc(about)}">
    <span class="dy-num">${parse(d).getDate()}<span class="dy-marks">${learned ? "📖" : ""}</span></span>
    <span class="dy-covers">${cds.slice(0, max).map(c => { const cd = c.cd_id && cdById(c.cd_id);
      return `<button class="dy-cvw${c.entry ? " has" : ""}" tabindex="-1" data-act="cover" data-cd="${c.cd_id || ""}" data-entry="${c.entry || ""}" data-i="${c.i ?? ""}" data-d="${d}" title="${esc(tip(cd, cd ? shownTitle(cd) : ""))}">${cover(cd)}${fin.has(c.cd_id) ? `<span class="dy-done">✓</span>` : ""}${c.entry ? `<span class="dy-has">✎</span>` : ""}</button>`; }).join("")}
      ${cds.length > max ? `<span class="dy-more">+${cds.length - max}</span>` : ""}</span></div>`;
}

// ---------------------------------------------------------------- finding CDs to add
const seriesOf = cd => (cd.series || "").trim();
function foundHTML() {
  if (D.series != null) {
    const cds = state.cds.filter(c => seriesOf(c) === D.series)
      .sort((a, b) => (a.series_order ?? 1e9) - (b.series_order ?? 1e9) || (a.release_date || "").localeCompare(b.release_date || ""));
    return `<div class="dy-found-head"><button class="link-btn" data-act="series-back">‹ All results</button><b>${esc(cds[0] ? seriesShown(cds[0]) : D.series)}</b><span class="muted sm">${plural(cds.length, "CD")}</span></div>
      <div class="dy-minis">${cds.map(mini).join("")}</div>`;
  }
  if (D.q.trim().length < 2) return `<p class="hint">Type part of a series or CD title, then click a CD to add it to ${esc(shortDay(D.day))}, or drag it onto any day.</p>`;
  const words = searchWords(D.q), hit = (...v) => { const text = searchText(v.filter(Boolean).join(" ")); return words.every(w => text.includes(w)); };
  const series = new Map();
  for (const c of state.cds) if (seriesOf(c) && hit(c.series, c.series_jp, c.series_reading)) series.set(seriesOf(c), (series.get(seriesOf(c)) || []).concat(c));
  const all = state.cds.filter(c => hit(c.title, c.title_jp, c.title_en, c.title_romaji, c.series, c.series_jp, c.series_reading, c.catalog_no)), cds = all.slice(0, 24);
  if (!series.size && !cds.length) return `<p class="hint">Nothing in your library matches “${esc(D.q)}”.</p>`;
  return `${series.size ? `<div class="sec sm">Series</div><div class="dy-series">${[...series].slice(0, 12).map(([s, list]) =>
      `<button class="dy-ser" data-act="series" data-s="${esc(s)}">${cover(list.find(c => coverSrc(c)) || list[0])}<span><b>${esc(seriesShown(list[0]))}</b><small>${plural(list.length, "CD")}</small></span></button>`).join("")}</div>` : ""}
    ${cds.length ? `<div class="sec sm">CDs</div><div class="dy-minis">${cds.map(mini).join("")}</div>` : ""}
    ${all.length > cds.length ? `<p class="hint">The first ${cds.length} of ${all.length}. Type more to narrow them down.</p>` : ""}`;
}
function mini(cd) {
  const have = entryOn(D.day, cd.id);
  return `<div class="dy-mini${isAdult(cd) ? " adult" : ""}" role="button" tabindex="0" data-kb draggable="true" data-drag='${esc(JSON.stringify({ cd_id: cd.id }))}' title="${have ? `Open its entry on ${esc(shortDay(D.day))}` : `Click to add it to ${esc(shortDay(D.day))}, or drag it onto a day`}" data-act="mini" data-cd="${cd.id}">
    ${cover(cd, "dy-mcv")}<span class="dy-mt">${titleOf(cd)}</span></div>`;
}

// ---------------------------------------------------------------- the selected day
// "20 s", "12 min", "1 h 05 min": how long you listened
function heardFor(s) {
  s = Math.round(s || 0);
  if (s < 60) return `${s} s`;
  const m = Math.round(s / 60);
  return m < 60 ? `${m} min` : `${Math.floor(m / 60)} h ${String(m % 60).padStart(2, "0")} min`;
}
// "24:13", "1:02:05": a track's length
function clock(s) {
  s = Math.round(s || 0);
  const h = Math.floor(s / 3600), m = Math.floor(s % 3600 / 60), ss = String(s % 60).padStart(2, "0");
  return h ? `${h}:${String(m).padStart(2, "0")}:${ss}` : `${m}:${ss}`;
}
// a track path → its number ("01") and a name without the number: "01_プロローグ.flac" → ["01", "プロローグ"]
function trackLabel(path, i) {
  const name = fileName(path), m = name.match(/^(?:track\s*|tr\.?\s*|disc\s*\d+[-_ ]+)?(\d{1,3})(?:[\s._\-–)]+|$)(.*)$/i);
  return m ? [m[1].padStart(2, "0"), (m[2] || "").trim() || name] : [String(i + 1).padStart(2, "0"), name];
}
const byTrack = (a, b) => a.track.localeCompare(b.track, "ja", { numeric: true });
// one line saying what this day's listening of a CD amounted to
function heardLine(c, finished) {
  const tr = (c.tracks || []).filter(t => t.heard_s > 0 || t.played).sort(byTrack);
  if (!tr.length) return c.logged ? "Logged in the diary" : finished ? "Marked finished" : "";
  const full = tr.filter(t => t.played), part = tr.filter(t => !t.played);
  const all = (c.tracks || []).slice().sort(byTrack);
  const nm = t => `Track ${+trackLabel(t.track, all.indexOf(t))[0]}`;
  if (tr.length === 1) {
    const t = tr[0];
    if (t.played) return `Played ${nm(t)} all the way through`;
    return t.length_s ? `Only ${heardFor(t.heard_s)} of ${nm(t)} (${Math.round(100 * t.heard_s / t.length_s)}%)` : `Only ${heardFor(t.heard_s)} of ${nm(t)}`;
  }
  if (!part.length) return `Played ${plural(full.length, "track")} in full`;
  if (!full.length) return `Dipped into ${plural(part.length, "track")}`;
  return `${plural(full.length, "track")} in full, ${part.length} started`;
}
function trackRows(c) {
  const all = (c.tracks || []).slice().sort(byTrack);
  const rows = all.filter(t => t.heard_s > 0 || t.played).map(t => {
    const [n, name] = trackLabel(t.track, all.indexOf(t));
    const pct = t.played ? 100 : t.length_s ? Math.min(100, Math.max(2, 100 * t.heard_s / t.length_s)) : null;
    const amt = t.length_s ? `${t.played && t.heard_s >= t.length_s * 0.9 ? clock(t.length_s) : heardFor(t.heard_s)} <i>/ ${clock(t.length_s)}</i>` : heardFor(t.heard_s);
    return `<li class="dy-lt${t.played ? " done" : ""}" title="${esc(fileName(t.track))}">
      <span class="dy-lt-n">${esc(n)}</span>
      <span class="dy-lt-mid"><span class="dy-lt-name">${esc(name)}${t.phone ? ` <span class="dy-lt-dev" title="Heard on the phone">📱</span>` : ""}</span>
        <span class="dy-prog${pct == null ? " unk" : ""}"><span style="width:${pct == null ? 100 : pct.toFixed(1)}%"></span></span></span>
      <span class="dy-lt-amt">${t.played ? `<b class="dy-ok">✓</b> ` : ""}${amt}</span></li>`;
  });
  if (!rows.length) return "";
  if (rows.length <= 6) return `<ol class="dy-lts">${rows.join("")}</ol>`;
  return `<ol class="dy-lts">${rows.slice(0, 5).join("")}</ol>
    <details class="dy-more-t"><summary>${plural(rows.length - 5, "more track")}</summary><ol class="dy-lts">${rows.slice(5).join("")}</ol></details>`;
}
function dayPanel() {
  const x = D.days[D.day] || {}, fin = new Set(x.finished || []);
  const plays = new Map((x.cds || []).map(c => [c.cd_id, c]));
  // a card per diary entry, and one per CD that was only played; the day's plays show on the CD's first card
  const cards = [], shown = new Set();
  const add = (cd_id, entry) => { cards.push({ cd_id, entry, first: !cd_id || !shown.has(cd_id) }); if (cd_id) shown.add(cd_id); };
  for (const s of x.sessions || []) for (const [it, i] of cdItems(s)) add(it.cd_id, { s, it, i });
  for (const c of x.cds || []) if (!shown.has(c.cd_id)) add(c.cd_id, null);
  for (const id of fin) if (!shown.has(id)) add(id, null);
  const total = (x.cds || []).reduce((a, c) => a + (c.heard_s || 0), 0);
  const words = (x.learning || []).filter(l => l.kind === "words").reduce((a, l) => a + l.words.length, 0);
  const n = cards.filter(c => c.first).length;
  const facts = [total ? `<b>${heardFor(total)}</b> listened` : "", n ? plural(n, "CD") : "",
                 fin.size ? `<span class="dy-ok">${fin.size} finished</span>` : "", words ? plural(words, "word") + " mined" : ""].filter(Boolean);

  const cardHTML = cards.map(k => {
    const cd = k.cd_id ? cdById(k.cd_id) : null, p = k.first && plays.get(k.cd_id) || {}, e = k.entry;
    const done = k.first && fin.has(k.cd_id), L = (cd && cd.listen) || {};
    const line = heardLine(p, done);
    const when = p.from ? (p.to && p.to !== p.from ? `${p.from}–${p.to}` : p.from) : "";
    const status = !k.first ? `<span class="dy-pill">Another entry</span>`
      : done ? `<span class="dy-pill ok">✓ Finished today</span>`
      : L.status === "finished" ? `<span class="dy-pill">Finished before</span>`
      : L.total ? `<span class="dy-pill prog">${L.heard}/${L.total} tracks overall</span>` : "";
    const name = e ? nameOf(e.it, cd) : titleOf(cd);
    const meta = [when, p.heard_s ? heardFor(p.heard_s) : ""].filter(Boolean).join(" · ");
    const note = e ? (e.it.notes || e.s.notes || "").trim().split("\n")[0].slice(0, 80) : "";
    const foot = e
      ? `<button class="dy-lc-entry" data-act="open-entry" data-uid="${e.s.uid}" data-i="${e.i}">✎ Diary entry${e.s.end_day && e.s.end_day !== e.s.day ? ` · ${esc(range(e.s))}` : ""}${e.it.stars ? " " + starsRO(e.it.stars) : ""}${note ? `<span class="dy-lc-note">“${esc(note)}”</span>` : ""}<span class="dy-chev" aria-hidden="true">›</span></button>`
      : k.cd_id ? `<button class="btn ghost sm" data-act="write" data-cd="${k.cd_id}">+ Write an entry</button>` : "";
    return `<article class="dy-lc${isAdult(cd) ? " adult" : ""}" ${k.cd_id && !e ? `draggable="true" data-drag='${esc(JSON.stringify({ cd_id: k.cd_id }))}'` : ""}>
      <div class="dy-lc-head">${cover(cd, "dy-cv dy-lc-cv")}
        <div class="dy-lc-t"><b>${name}</b>
          ${meta || status ? `<div class="dy-lc-meta">${meta ? `<span>${esc(meta)}</span>` : ""}${status}</div>` : ""}
          ${line ? `<div class="dy-lc-line">${esc(line)}</div>` : ""}</div></div>
      ${trackRows(p)}
      <div class="dy-lc-foot">${foot}</div></article>`;
  }).join("");
  const learn = (x.learning || []).map(l => { const cd = cdById(l.cd_id);
    return `<div class="dy-chip dy-learn${isAdult(cd) ? " adult" : ""}" title="${esc(tip(cd, (l.words || []).join("、")))}"><span class="dy-lic">📖</span>
      <span class="dy-chip-t">${l.kind === "words" ? plural(l.words.length, "word") + " mined" : "Pre-study deck · " + plural(l.cards, "card")}${cd ? ` · ${titleOf(cd)}` : ""}</span></div>`; }).join("");
  return `<div class="dy-day-head"><div><h3>${esc(longDay(D.day))}</h3></div></div>
    ${facts.length ? `<div class="dy-day-facts">${facts.join("<span>·</span>")}</div>` : ""}
    ${cardHTML ? `<div class="dy-lcs">${cardHTML}</div>` : ""}
    ${learn ? `<div class="sec sm">Learning</div><div class="dy-tray">${learn}</div>` : ""}
    ${!cardHTML && !learn ? `<p class="hint">Nothing on this day yet. Find a CD in the search above and click it to add it here.</p>` : ""}`;
}

// ---------------------------------------------------------------- opening and leaving entries
function findSession(u) {
  const held = Q.get("e:" + u);
  if (held) return held.s;
  for (const x of Object.values(D.days)) { const s = (x.sessions || []).find(s => s.uid === u); if (s) return s; }
  return null;
}
function blank(cdId, day, played) {
  const cd = cdById(cdId);
  return { uid: uid(), day, end_day: null, time: "", notes: "", items: [{ uid: uid(), kind: "cd", cd_id: cdId, title: cd ? cd.title : "",
    stars: cd && cd.rating ? cd.rating : null, notes: "", listened: false, data: played ? { heard_day: day } : {} }] };
}
// job: this page's line to the PC (see saving); from an address the step in the history is there already
function openPage(job, i, routed) {
  if (D.tab === "entries" && !D.entry && !routed) D.list.y = window.scrollY;       // where Back returns to
  leaveEntry();
  if (D.tab === "summary") D.tab = "calendar";
  const s = job.s;
  D.entry = { s, i: s.items[i] ? i : 0, job };
  if (D.day < s.day || D.day > (s.end_day || s.day)) D.day = s.day;
  if (routed) renameView(address()); else goHash(address());
  draw();
  window.scrollTo(0, 0);
}
function openEntry(s, i = 0, routed = false) {
  const held = Q.get("e:" + s.uid);                  // its last words may still be on their way
  openPage(held || entryJob(clone(s), clone(s)), i, routed);
}
// a CD put on a day: saved straight away. Its entry there opens instead when it has one, unless another is asked for
function addEntry(cdId, day, again = false, routed = false) {
  const have = !again && entryOn(day, cdId);
  if (have) return openEntry(have[0], have[1]);
  const job = entryJob(blank(cdId, day, playedOn(day, cdId)), null);
  openPage(job, 0, routed);
  return touch(job, { wait: 0, lib: true });
}
// a page for a CD that was only played: looking at it leaves nothing behind, the first change makes it an entry
function openDraft(cdId, day, routed = false, played = playedOn(day, cdId)) {
  const job = entryJob(blank(cdId, day, played), null);
  job.draft = true;
  openPage(job, 0, routed);
}
function leaveTyping() { const el = document.activeElement; if (el && el.dataset && el.dataset.typing && root.contains(el)) commitDate(el); }
function leaveEntry() {
  leaveTyping();
  flush();
  D.entry = null;
}
function closeEntry() {
  const y = D.list.y;
  leaveEntry();
  goHash(address());
  const done = draw();
  window.scrollTo(0, D.tab === "entries" ? y : 0);
  return done;
}
// an entry that may be outside the loaded month (from Entries, the CD's page, another entry or an address)
async function openByUid(u, { item, cd, routed = false } = {}) {
  let s = findSession(u), why;
  if (!s) {
    try {
      s = (await api(`/api/diary/session?uid=${encodeURIComponent(u)}`)).session;
      why = s ? "That entry was deleted." : "That entry isn't in the diary.";
    } catch (err) { why = err.message; }
    if (!s || s.deleted) {
      toast(why, true);
      if (routed) { leaveEntry(); renameView(address()); draw(); }
      return;
    }
  }
  const i = s.items.findIndex(x => item ? x.uid === item : cd ? x.cd_id === cd : x.kind === "cd" || x.kind === "track");
  openEntry(s, Math.max(0, i), routed);
}

function onDragStart(e) {
  const el = e.target.closest("[data-drag]");
  if (el) { e.dataTransfer.setData("application/x-otome-diary", el.dataset.drag); e.dataTransfer.setData("text/plain", ""); e.dataTransfer.effectAllowed = "copy"; }
}
function onDrop(e) {
  const z = e.target.closest(".dy-cell");
  if (!z) return;
  e.preventDefault();
  z.classList.remove("over");
  const raw = e.dataTransfer.getData("application/x-otome-diary");
  if (raw) addEntry(JSON.parse(raw).cd_id, z.dataset.d);
}

// ---------------------------------------------------------------- clicks, keys, typing
async function onClick(e) {
  const tab = e.target.closest("[data-dtab]");
  if (tab) return setTab(tab.dataset.dtab);
  const el = e.target.closest("[data-act]");
  // a blurred R18 item: the first click shows just that one
  const bl = e.target.closest(".adult, .adult-t");
  if (bl && D.r18 && !bl.classList.contains("shown")) { bl.classList.add("shown"); if (!el || el.dataset.act === "mini") return; }
  if (!el) return;
  const a = el.dataset.act;
  if (a === "prev" || a === "next") {
    const k = a === "prev" ? -1 : 1, d = parse(D.day);
    D.day = D.mode === "week" ? addDays(D.day, 7 * k) : iso(new Date(d.getFullYear(), d.getMonth() + k, 1));
    return loadCalendar();
  }
  if (a === "today") { D.day = today(); return loadCalendar(); }
  if (a === "mode") { D.mode = el.dataset.v; store.set("otome.diaryMode", D.mode); return loadCalendar(); }
  if (a === "jump-year") return showJumpYear(+el.dataset.v, `[data-act="jump-year"][aria-label="${el.getAttribute("aria-label")}"]`);
  if (a === "jump") { $(".dy-jump", root).open = false; D.day = el.dataset.v + "-01"; await loadCalendar(); return $(".dy-jump summary", root)?.focus({ preventScroll: true }); }
  if (a === "cover") {
    D.day = el.dataset.d;
    if (el.dataset.entry) { const s = findSession(el.dataset.entry); return s && openEntry(s, +el.dataset.i); }
    return openDraft(+el.dataset.cd, el.dataset.d);
  }
  if (a === "day") return selectDay(el.dataset.d);
  if (a === "series") { D.series = el.dataset.s; return drawFound(); }
  if (a === "series-back") { D.series = null; return drawFound(); }
  if (a === "mini") return addEntry(+el.dataset.cd, D.day);
  if (a === "write") return openDraft(+el.dataset.cd, D.day);
  if (a === "open-entry") { const s = findSession(el.dataset.uid); return s ? openEntry(s, +el.dataset.i) : openByUid(el.dataset.uid); }
  if (a === "save-again") return flush();
  if (a === "save-drop") return throwAway();
  if (D.entry) return entryClick(el, a);
  return listClick(el, a);
}
async function throwAway() {
  for (const j of [...Q.values()].filter(j => j.error && j.error.status && j.error.status < 500)) {
    const text = j.s ? j.s.items.map(i => i.notes).filter(Boolean).join("\n") || j.s.notes : j.notes;
    if (!await ask(`Throw away what couldn't be saved?${text ? "\n" + text.slice(0, 600) : ""}`, "Throw it away", true)) continue;
    await drop(j);
    const E = D.entry;                               // the page goes back to what is saved
    if (E && E.job === j && !j.base) await closeEntry();
    else if (E && (E.job === j || E.notes === j)) { const y = window.scrollY; openEntry(E.job === j ? j.base : E.s, E.i, true); window.scrollTo(0, y); }
  }
}
function showJumpYear(y, focus) {
  D.jump = y;
  const j = $(".dy-jump", root);
  j.outerHTML = jumpHTML(true);
  $(focus, root)?.focus({ preventScroll: true });
}
const MOVES = { ArrowLeft: d => addDays(d, -1), ArrowRight: d => addDays(d, 1), ArrowUp: d => addDays(d, -7), ArrowDown: d => addDays(d, 7),
  Home: monday, End: d => addDays(monday(d), 6), PageUp: d => addMonths(d, -1), PageDown: d => addMonths(d, 1) };
function onKey(e) {
  const t = e.target;
  if (t.matches(".dy-cell") && !e.ctrlKey && !e.metaKey && !e.altKey) {
    const go = MOVES[e.key];
    if (go) { e.preventDefault(); selectDay(go(t.dataset.d)); return focusDay(); }
    if (e.key === "Enter" || e.key === " ") { e.preventDefault(); return selectDay(t.dataset.d); }
  }
  // a date being typed is "changed" at every digit (year 0002, 0020…): it counts once the box is left or Enter is pressed
  if (t.matches("input[type=date]")) {
    if (e.key === "Enter") { e.preventDefault(); return commitDate(t); }
    if (e.key !== "Tab" && e.key !== "Escape" && e.key !== "Shift") t.dataset.typing = "1";
  }
}
function onInput(e) {
  const t = e.target, E = D.entry;
  if (t.id === "dyFind") { D.q = t.value; D.series = null; return drawFound(); }
  if (t.id === "dyListQ") { D.list.q = t.value; D.list.shown = 40; return drawList(); }
  if (!E) return;
  if (t.dataset.f === "notes") { E.s.items[E.i].notes = t.value; grow(t); touch(E.job); }
  if (t.dataset.f === "snotes") { E.s.notes = t.value; grow(t); touch(E.job); }
  if (t.dataset.f === "lnotes" && E.notes) { E.notes.notes = t.value; grow(t); touch(E.notes); }
}
function onChange(e) {
  const t = e.target;
  if (t.id === "dyBlur") {
    D.r18 = t.checked;
    store.set("otome.diaryBlur", D.r18);
    root.classList.toggle("r18", D.r18);
    $$(".shown", root).forEach(x => x.classList.remove("shown"));
    return live();
  }
  if (t.dataset.f === "jump-year") return showJumpYear(+t.value, '[data-f="jump-year"]');
  if (t.dataset.l) { D.list[t.dataset.l] = t.value; D.list.shown = 40; return drawList(); }
  if (t.type === "date") return t.dataset.typing ? null : commitDate(t);
  if (D.entry) return entryChange(t);
}

// ---------------------------------------------------------------- a CD's diary page
const STATUS = { finished: ["Finished", "ok"], progress: ["In progress", "prog"], unheard: ["Not heard yet", ""] };
// a text box as tall as what's in it
function grow(el) { if (!el || !el.offsetParent) return; const y = window.scrollY; el.style.height = "auto"; el.style.height = Math.max(el.scrollHeight + 2, 110) + "px"; if (window.scrollY !== y) window.scrollTo(0, y); }
function renderEntry() {
  const body = $("#dyBody", root), E = D.entry;
  if (!body || !E) return;
  const s = E.s, it = s.items[E.i] || null, cd = it && it.cd_id ? cdById(it.cd_id) : null;
  E.cd = cd ? cd.id : null; E.notes = null;
  body.innerHTML = `<div class="dy-page${isAdult(cd) ? " adult" : ""}">
    <button class="link-btn dy-back" data-act="back">← ${D.tab === "entries" ? "Entries" : "Calendar"}</button>
    <div class="dy-hero" id="dyHero"></div>
    <div class="dy-cols">
      <section class="dy-panel dy-mine">
        <h3>My diary</h3>
        <div id="dyCtl"></div>
        ${it ? `<label class="dy-lbl" for="dyNotes">Notes <span class="dy-saved" id="dySaved" role="status"></span></label>
        <textarea id="dyNotes" data-f="notes" rows="5" placeholder="My thoughts…"></textarea>` : ""}
        ${(s.notes || "").trim() || !it ? `<label class="dy-lbl" for="dySNotes">Notes on the whole session${it ? "" : ` <span class="dy-saved" id="dySaved" role="status"></span>`}</label>
        <textarea id="dySNotes" data-f="snotes" rows="3"></textarea>` : ""}
        <div id="dyOther"></div>
        <div class="dy-page-foot" id="dyFoot"></div>
      </section>
      <div class="dy-right">
        <section class="dy-panel"><h3>📖 Learning</h3><div id="dyLearn"><p class="hint">Loading…</p></div></section>
        <section class="dy-panel"><h3>Parts</h3><div id="dyParts"><p class="hint">Loading…</p></div></section>
      </div>
    </div></div>`;
  fillTexts();
  paintEntry();
  if (E.job.error) say(E.job, "Not saved yet");
  if (document.activeElement === document.body) $(".dy-back", body)?.focus({ preventScroll: true });
  if (cd) { fillLearning(E, cd); fillParts(E, cd); }
  else $("#dyLearn", body).innerHTML = $("#dyParts", body).innerHTML = `<p class="hint">${loaded ? "This CD isn't in your library any more." : "Loading…"}</p>`;
}
function fillTexts() {
  const E = D.entry, it = E.s.items[E.i];
  for (const [id, text] of [["#dyNotes", it && it.notes], ["#dySNotes", E.s.notes]]) {
    const box = $(id, root);
    if (box && box.value !== (text || "")) { const at = box.selectionStart; box.value = text || ""; if (document.activeElement === box) box.setSelectionRange(at, at); }
    grow(box);
  }
}
// drawing between a press and its release would swallow the click: it waits for the release
let pressed = false, owed = false;
document.addEventListener("pointerdown", () => { pressed = true; }, true);
for (const k of ["pointerup", "pointercancel", "change", "keydown", "blur"]) window.addEventListener(k, () => {
  pressed = false;
  if (owed) { owed = false; setTimeout(paintEntry, 30); }
}, true);
function setHTML(el, html) { if (el.drawn !== html) OtomeFocus.keep(el, () => { el.innerHTML = el.drawn = html; }); }
// everything on the page but its text boxes: they keep what's being typed, the keyboard keeps its place
function paintEntry() {
  const E = D.entry, hero = $("#dyHero", root), ctl = $("#dyCtl", root), foot = $("#dyFoot", root);
  if (!E || !ctl) return;
  if (pressed) { owed = true; return; }
  const s = E.s, it = s.items[E.i] || null, cd = it && it.cd_id ? cdById(it.cd_id) : null, draft = E.job.draft;
  if (loaded && (cd ? cd.id : null) !== E.cd) return renderEntry();                  // the CD was deleted, or is back
  const typing = document.activeElement;
  if (typing && typing.dataset && typing.dataset.typing) return;                      // a half-typed date stays
  $(".dy-page", root).classList.toggle("adult", isAdult(cd));
  const listen = (cd && cd.listen) || { status: "unheard" }, [stLabel, stCls] = STATUS[listen.status] || STATUS.unheard, scales = scalesOf(it);
  const series = cd ? seriesShown(cd).split("›").map(x => x.trim()).filter(Boolean) : [];
  const cast = cd ? (cd.voice_actors || []).slice(0, 4).map(v => `${v.character ? esc(v.character) + " — " : ""}${esc(vaShown(v))}`).join(" · ") : "";
  setHTML(hero, `${cover(cd, "dy-hcv")}
      <div class="dy-hero-t">
        ${series.length ? `<div class="dy-crumbs">${series.map(esc).join(" <span>›</span> ")}</div>` : ""}
        <h2>${it ? nameOf(it, cd) : "Session notes"}</h2>
        <div class="dy-pills">${cd && cd.owned ? `<span class="pill ok">✓ Owned</span>` : ""}${isAdult(cd) ? `<span class="pill">R18</span>` : ""}
          ${cd && cd.release_date ? `<span class="muted sm">${esc(fmtDate(cd.release_date))}</span>` : ""}${cd && cd.length_s ? `<span class="muted sm"> · ${esc(fmtSecs(cd.length_s))}</span>` : ""}</div>
        ${cast ? `<div class="dy-cast">${cast}</div>` : ""}
        ${cd ? `<button class="btn ghost sm" data-act="open-cd">Open in library</button>` : ""}
      </div>`);
  setHTML(ctl, `
        ${cd ? `<div class="dy-status"><b class="${stCls}">${stLabel}</b>
          <select data-f="status" aria-label="Listening status"><option value="auto" ${!listen.override ? "selected" : ""}>Set automatically</option>
            <option value="finished" ${listen.override === "finished" ? "selected" : ""}>Mark finished</option><option value="unheard" ${listen.override === "unheard" ? "selected" : ""}>Mark unheard</option></select></div>` : ""}
        <div class="dy-dates"><label>From<input type="date" data-f="day" value="${s.day}" min="${FIRST_DAY}"></label>
          <label>To<input type="date" data-f="end" value="${s.end_day || s.day}" min="${s.day}"></label></div>
        ${it ? `<div class="dy-rate">${cd ? `<button class="dy-heart${cd.favorite ? " on" : ""}" data-act="fav" aria-pressed="${!!cd.favorite}" aria-label="Favourite">${cd.favorite ? "♥" : "♡"}</button>` : ""}
          ${stars(it.stars, "star", "Rating")}</div>
        <div class="dy-scales">${SCALES.map(([k, label, ico]) => `<div class="dy-scale"><span>${label}</span><span class="dy-ico" role="group" aria-label="${label}">${[1, 2, 3, 4, 5].map(n =>
          `<button data-act="scale" data-k="${k}" data-v="${n}" class="${n <= (scales[k] || 0) ? "on" : ""}" aria-pressed="${n === (scales[k] || 0)}" aria-label="${label} ${n} of 5">${ico}</button>`).join("")}</span></div>`).join("")}</div>` : ""}
        ${cd ? (heardOn(s, it) ? `<p class="muted sm">✓ played in the app on ${esc(shortDay(s.day))}</p>`
          : `<label class="m-check sm"><input type="checkbox" data-f="listened" ${it.listened ? "checked" : ""}> Count as listened (dated ${esc(shortDay(s.end_day || s.day))})</label>`) : ""}
        ${draft ? `<p class="dy-draft">Not in your diary yet. Write or rate something and it's kept.</p>` : ""}`);
  setHTML(foot, draft ? "" : `${cd ? `<button class="link-btn" data-act="relisten">+ New entry (relisten)</button>` : "<span></span>"}
          <button class="link-btn danger" data-act="del-entry">Delete entry</button>`);
}
const MANY_WORDS = 120;
async function fillLearning(E, cd) {
  let r;
  try { r = await api(`/api/diary/cd/${cd.id}`); }
  catch (e) { const box = D.entry === E && $("#dyLearn", root); if (box) box.innerHTML = `<div class="err">${esc(e.message)}</div>`; return; }
  const box = $("#dyLearn", root), other = $("#dyOther", root);
  if (D.entry !== E || !box) return;
  E.notes = Q.get("n:" + cd.id) || notesJob(cd.id, r.learning_notes || "", r.notes_at);
  const word = w => `<span title="${esc([w.day && shortDay(w.day), w.track && fileName(w.track)].filter(Boolean).join(" · "))}">${esc(w.word)}</span>`;
  box.innerHTML = `${r.words.length ? `<p class="muted sm">${plural(r.words.length, "new word")} mined from this CD</p>
      <div class="dy-words">${r.words.slice(0, MANY_WORDS).map(word).join("")}</div>
      ${r.words.length > MANY_WORDS ? `<button class="link-btn inline sm" data-act="more-words">Show ${r.words.length - MANY_WORDS} more</button>` : ""}`
      : `<p class="hint">No words mined from this CD yet. Mine them in 📖 Learning or the Player's word picker.</p>`}
    ${r.decks.length ? `<p class="muted sm">${r.decks.map(d => `Pre-study deck · ${plural(d.data.cards || 0, "card")}`).join(" · ")}</p>` : ""}
    <label class="dy-lbl" for="dyLearnNotes">Learning notes <span class="dy-saved" id="dyLnSaved" role="status"></span></label>
    <textarea id="dyLearnNotes" data-f="lnotes" rows="4" placeholder="Grammar, phrases, things to look up…">${esc(E.notes.notes)}</textarea>`;
  E.moreWords = () => { $(".dy-words", box).insertAdjacentHTML("beforeend", r.words.slice(MANY_WORDS).map(word).join("")); $("[data-act=more-words]", box).remove(); };
  grow($("#dyLearnNotes", box));
  if (E.notes.error) say(E.notes, "Not saved yet");
  const others = r.entries.filter(x => x.session !== E.s.uid && x.kind === "cd");
  if (other && others.length) other.innerHTML = `<div class="dy-lbl">Other entries for this CD</div><div class="dy-others">${others.map(x =>
    `<button class="link-btn" data-act="open-other" data-uid="${x.session}">${esc(range(x))}${x.stars ? " " + starsRO(x.stars) : ""}</button>`).join("")}</div>`;
}
async function fillParts(E, cd) {
  let tracks = [];
  if (cd.audio_dir) { try { tracks = (await api(`/api/cds/${cd.id}/audio`)).tracks || []; } catch { tracks = []; } }
  const box = $("#dyParts", root);
  if (D.entry !== E || !box) return;
  if (tracks.length) {
    box.innerHTML = `<ol class="dy-parts">${tracks.map(t => { const l = t.listen || {};
      return `<li class="${l.extra ? "extra" : ""}"><span>${esc(t.title || fileName(t.path))}</span><span class="muted sm">${l.played ? `<span class="dy-ok">✓</span>` : l.part ? Math.round(l.part * 100) + "%" : ""}${t.length ? " " + clock(t.length) : ""}</span></li>`; }).join("")}</ol>`;
  } else if ((cd.tracks || []).length) {
    box.innerHTML = `<ol class="dy-parts">${cd.tracks.map(t => `<li><span>${esc(t.title)}</span><span class="muted sm">${esc(t.duration || "")}</span></li>`).join("")}</ol>`;
  } else box.innerHTML = `<p class="hint">No tracklist yet.</p>`;
}
async function entryClick(el, a) {
  const E = D.entry, s = E.s, it = s.items[E.i], cd = it && it.cd_id ? cdById(it.cd_id) : null;
  if (a === "back") return closeEntry();
  if (a === "open-cd" && cd) return openDetail(cd.id);
  if (a === "open-other") return openByUid(el.dataset.uid, { cd: it.cd_id });
  if (a === "more-words") return E.moreWords();
  if (a === "star") {
    const v = +el.dataset.v;
    it.stars = it.stars === v ? null : v;
    touch(E.job, { wait: 0, lib: true });
    return paintEntry();
  }
  if (a === "scale") {
    const k = el.dataset.k, v = +el.dataset.v, sc = { ...scalesOf(it) };
    sc[k] = sc[k] === v ? 0 : v;
    it.data = { ...(it.data || {}), scales: sc };
    touch(E.job, { wait: 250 });
    return paintEntry();
  }
  if (a === "fav" && cd) {
    try { await api(`/api/cds/${cd.id}`, { method: "PATCH", body: { favorite: !cd.favorite } }); cd.favorite = !cd.favorite; }
    catch (err) { return toast(err.message, true); }
    tellLibrary([cd.id]);
    return paintEntry();
  }
  if (a === "relisten" && cd) { await dayData(today()); return addEntry(cd.id, today(), true); }
  if (a === "del-entry") return deleteEntry(E);
}
// today may be outside the month that's loaded; whether the CD was played that day decides what its entry says
async function dayData(day) {
  if (D.range && day >= D.range[0] && day <= D.range[1]) return;
  try { D.days = { ...D.days, ...(await api(`/api/diary/calendar?from=${day}&to=${day}`)).days }; } catch { /* the entry does without */ }
}
async function deleteEntry(E) {
  const s = E.s, wrote = [...s.items.map(i => i.notes), s.notes].some(t => (t || "").trim());
  if (wrote && !await ask("Delete this diary entry and what you wrote in it?", "Delete", true)) return;
  await drop(E.job);
  const copy = clone(s);
  let after;
  try {
    // a session holding only this CD goes; from an older multi-CD session just this CD leaves
    const r = s.items.length > 1 ? await post("/api/diary/session", { session: { ...copy, items: copy.items.filter((_, i) => i !== E.i) } })
                                 : await post("/api/diary/session/delete", { uid: s.uid });
    after = r.session;
  } catch (err) { touch(E.job); return toast(`${err.message} Nothing was deleted.`, true); }
  putLocal(after);
  tellLibrary(copy.items.map(i => i.cd_id));
  await closeEntry();
  toastAction("Entry deleted", "Undo", async () => {
    const back = entryJob({ ...copy, deleted: false }, after);
    if (await touch(back, { wait: 0, lib: true })) toast("Entry restored");
    if (!D.entry && !root.hidden) draw();
  }, 10000, () => {}).focus();
}
function commitDate(el) {
  const E = D.entry, f = el.dataset.f, v = el.value;
  delete el.dataset.typing;
  if (!E || (f !== "day" && f !== "end")) return;
  const s = E.s, was = f === "day" ? s.day : s.end_day || s.day;
  if (v === was) return;
  const no = !v ? "" : v < FIRST_DAY || v > addDays(today(), 366) ? `The year ${+v.slice(0, 4)} can't be right.` : f === "end" && v < s.day ? "“To” can't be before “From”." : null;
  if (no !== null) { el.value = was; if (no) toast(no, true); return; }
  if (f === "day") {
    const len = s.end_day ? Math.round((parse(s.end_day) - parse(s.day)) / 864e5) : 0;
    for (const x of s.items) if (heardOn(s, x)) x.listened = false;
    s.day = v;
    s.end_day = len ? addDays(s.day, len) : null;        // moving From keeps the entry's length
    D.day = s.day;
  } else s.end_day = v > s.day ? v : null;
  touch(E.job, { wait: 0, lib: true });
  paintEntry();
}
async function entryChange(t) {
  const E = D.entry, it = E.s.items[E.i];
  if (t.dataset.f === "listened") { it.listened = t.checked; touch(E.job, { wait: 0, lib: true }); return paintEntry(); }
  if (t.dataset.f === "status" && it.cd_id) {
    let r;
    try { r = await api("/api/listening/status", { method: "POST", body: { ids: [it.cd_id], status: t.value } }); }
    catch (err) { toast(err.message, true); return paintEntry(); }
    const cd = cdById(it.cd_id);
    if (cd && r.listen[it.cd_id]) cd.listen = r.listen[it.cd_id];
    tellLibrary([it.cd_id]);
    return paintEntry();
  }
}

// ---------------------------------------------------------------- Entries: everything you wrote, to read and search
const WHAT = [["", "Everything"], ["notes", "With notes"], ["learn", "Learning notes"]];
const RATED = [["", "Any rating"], ["5", "★★★★★"], ["4", "★★★★ and up"], ["3", "★★★ and up"], ["low", "★★ and below"], ["none", "Not rated"]];
const SORTS = [["new", "Newest first"], ["old", "Oldest first"], ["best", "Highest rated"]];
async function showEntries() {
  const body = $("#dyBody", root), L = D.list, mine = newest("entries");
  const pick = (key, list, label) => `<select data-l="${key}" aria-label="${label}">${list.map(([v, t]) => `<option value="${v}" ${v === L[key] ? "selected" : ""}>${t}</option>`).join("")}</select>`;
  body.innerHTML = `<div class="dy-lbar"><input type="search" id="dyListQ" placeholder="Search your notes, titles, series, voices" value="${esc(L.q)}" aria-label="Search your diary" autocomplete="off">
      ${pick("what", WHAT, "What to show")}${pick("stars", RATED, "Rating")}${pick("sort", SORTS, "Order")}</div>
    <p class="hint dy-lcount" id="dyCount" role="status"></p>
    <div id="dyList">${L.data ? "" : `<p class="hint">Loading…</p>`}</div>`;
  if (L.data) drawList();
  try {
    await flush();
    const r = await api("/api/diary/entries");
    if (!mine()) return;
    L.data = r;
  } catch (e) { if (!L.data && $("#dyList", root)) $("#dyList", root).innerHTML = `<div class="err">${esc(e.message)}</div>`; return; }
  if (D.tab === "entries" && !D.entry) drawList();
}
const cdText = cd => cd ? [cd.title, cd.title_jp, cd.title_en, cd.title_romaji, cd.series, cd.series_jp, cd.series_reading, cd.label, cd.label_reading, cd.catalog_no,
  ...(cd.voice_actors || []).flatMap(v => [v.name, v.name_en, v.name_jp, v.character])] : [];
// the text with the searched words marked
function marked(text, words) {
  if (!words.length) return esc(text);
  const re = new RegExp(`(${words.map(w => w.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")).join("|")})`, "gi");
  return text.split(re).map((p, i) => i % 2 ? `<mark>${esc(p)}</mark>` : esc(p)).join("");
}
function listRows() {
  const L = D.list, words = searchWords(L.q);
  const byId = new Map([...state.cds, ...(state.hiddenCds || [])].map(c => [c.id, c]));
  const rows = [...L.what === "learn" ? [] : L.data.entries.map(r => ({ ...r, note: [r.notes, r.session_notes].map(t => (t || "").trim()).filter(Boolean).join("\n\n") })),
                ...L.data.learning.map(r => ({ ...r, learn: true, note: r.notes.trim() }))].map(r => ({ ...r, cd: byId.get(r.cd_id) || null }));
  const rated = { "": () => true, 5: r => r.stars === 5, 4: r => r.stars >= 4, 3: r => r.stars >= 3, low: r => r.stars && r.stars <= 2, none: r => !r.stars && !r.learn }[L.stars];
  const out = rows.filter(r => (L.what !== "notes" || (r.note && !r.learn)) && rated(r)
    && (!words.length || (text => words.every(w => text.includes(w)))(searchText([r.note, r.title, r.track && fileName(r.track), ...cdText(r.cd)].filter(Boolean).join(" ")))));
  const late = (a, b) => b.day.localeCompare(a.day);
  return [out.sort(L.sort === "old" ? (a, b) => late(b, a) : L.sort === "best" ? (a, b) => (b.stars || 0) - (a.stars || 0) || late(a, b) : late), words];
}
function drawList() {
  const box = $("#dyList", root), L = D.list;
  if (!box || !L.data) return;
  const [rows, words] = listRows(), total = L.data.entries.length + L.data.learning.length;
  $("#dyCount", root).textContent = !total ? "" : rows.length === total ? `${total} ${total === 1 ? "entry" : "entries"}` : `${rows.length} of ${total} entries`;
  let month = "";
  const html = rows.slice(0, L.shown).map(r => {
    const m = r.day.slice(0, 7), head = L.sort !== "best" && m !== month ? `<h3 class="dy-lm">${MONTHS[+m.slice(5) - 1]} ${+m.slice(0, 4)}</h3>` : "";
    month = m;
    return head + listCard(r, words);
  }).join("");
  OtomeFocus.keep(root, () => { box.innerHTML = !total ? `<div class="lrn-card"><p class="hint">Nothing written yet. Choose a day in the Calendar and click a CD to write about it.</p></div>`
    : !rows.length ? `<p class="hint">Nothing matches. <button class="link-btn inline" data-act="list-clear">Show everything</button></p>`
    : html + (rows.length > L.shown ? `<button class="btn ghost dy-lmore" data-act="list-more">Show ${Math.min(40, rows.length - L.shown)} more</button>` : ""); });
  if (document.activeElement === document.body && L.last) box.querySelector(`[data-act="list-open"][data-uid="${L.last}"]`)?.focus({ preventScroll: true });
}
const LONG = 420;
function listCard(r, words) {
  const cd = r.cd, name = r.track && r.kind === "track" ? esc(r.title || fileName(r.track)) : r.learn || r.uid ? titleOf(cd, r.title, words.length ? marked(cd ? shownTitle(cd) : r.title || "Removed CD", words) : "") : "Session notes";
  const scales = SCALES.filter(([k]) => (r.scales || {})[k]).map(([k, label, ico]) => `<span title="${label} ${r.scales[k]} of 5">${ico} ${r.scales[k]}</span>`).join("");
  const long = !words.length && (r.note.length > LONG || r.note.split("\n").length > 7), can = !r.gone;
  const open = `data-act="list-open" data-uid="${r.learn ? "n" + r.cd_id : r.session}" data-item="${r.uid || ""}" data-cd="${r.cd_id || ""}"`;
  return `<article class="dy-le${isAdult(cd) ? " adult" : ""}${r.note ? "" : " bare"}">
    ${can ? `<button class="dy-le-cv" ${open} tabindex="-1" aria-hidden="true">${cover(cd, "dy-cv dy-le-img")}</button>` : `<span class="dy-le-cv">${cover(null, "dy-cv dy-le-img")}</span>`}
    <div class="dy-le-b">
      ${can ? `<button class="dy-le-t" ${open}>${name}</button>` : `<span class="dy-le-t">${name}</span>`}
      <div class="dy-le-m"><span>${r.learn ? `📖 Learning notes · ${esc(shortDay(r.day))}` : esc(range(r))}</span>${r.stars ? starsRO(r.stars) : ""}${scales ? `<span class="dy-le-s">${scales}</span>` : ""}
        ${r.gone ? `<button class="link-btn inline" data-act="gone-del" data-cd="${r.cd_id}">Delete</button>` : ""}</div>
      ${r.note ? `<p class="dy-le-n${long ? " cut" : ""}" lang="">${marked(r.note, words)}</p>${long ? `<button class="link-btn inline" data-act="list-all">Read it all</button>` : ""}` : ""}
    </div></article>`;
}
async function listClick(el, a) {
  const L = D.list;
  if (a === "list-more") { L.shown += 40; return drawList(); }
  if (a === "list-all") { el.previousElementSibling.classList.remove("cut"); return el.remove(); }
  if (a === "list-clear") { Object.assign(L, { q: "", what: "", stars: "", shown: 40 }); return showEntries(); }
  if (a === "list-open") {
    L.last = el.dataset.uid;
    const cdId = +el.dataset.cd;
    if (!el.dataset.uid.startsWith("n")) return openByUid(el.dataset.uid, { item: el.dataset.item });
    // learning notes belong to the CD: they're on the page of any of its entries
    const e = L.data.entries.find(r => r.cd_id === cdId && r.kind === "cd");
    if (e) return openByUid(e.session, { item: e.uid });
    await dayData(today());
    return openDraft(cdId, today());
  }
  if (a === "gone-del") {
    const n = L.data.learning.find(r => r.cd_id === +el.dataset.cd);
    if (!n || !await ask(`Delete these learning notes?\n${n.title || "Removed CD"}`, "Delete", true)) return;
    try { await post("/api/diary/cd-notes", { cd_id: n.cd_id, notes: "" }); } catch (err) { return toast(err.message, true); }
    L.data.learning = L.data.learning.filter(r => r !== n);
    drawList();
    toastAction("Learning notes deleted", "Undo", async () => {
      try { await post("/api/diary/cd-notes", { cd_id: n.cd_id, notes: n.notes }); } catch (err) { return toast(err.message, true); }
      if (D.tab === "entries" && !D.entry && !root.hidden) showEntries();
    }, 10000, () => {}).focus();
  }
}

// ---------------------------------------------------------------- Summary review
const periodName = p => p.kind === "year" ? String(p.year) : `${MONTHS[p.month - 1]} ${p.year}`;
function stepped(p, k) {
  if (p.kind === "year") return { ...p, year: p.year + k };
  const d = new Date(p.year, p.month - 1 + k, 1);
  return { ...p, year: d.getFullYear(), month: d.getMonth() + 1 };
}
const isFuture = p => (p.kind === "year" ? `${p.year}` : `${p.year}-${String(p.month).padStart(2, "0")}`) > today().slice(0, p.kind === "year" ? 4 : 7);
async function renderSummary() {
  const body = $("#dyBody", root), mine = newest("summary");
  if (isFuture(D.per)) { const d = new Date(); Object.assign(D.per, { year: d.getFullYear(), month: d.getMonth() + 1 }); }
  const p = { ...D.per }, label = periodName(p), here = () => mine() && D.tab === "summary" && !D.entry;
  if (!D.years) await loadPeriods();
  if (!here()) return;
  const years = [...new Set([...(D.years || []), p.year, new Date().getFullYear()])].sort((a, b) => b - a), next = stepped(p, 1);
  OtomeFocus.keep(root, () => {
    const old = D.sum && $("#dySum", body);
    body.innerHTML = `<div class="dy-sum-head">
      <div><div class="dy-eyebrow">${p.kind === "year" ? "Year" : "Month"} in review</div><h2 class="dy-big" id="dyPer" tabindex="-1">${esc(label)}</h2></div>
      <div class="dy-sum-pick">
        <span class="seg"><button data-sum="kind" data-v="month" class="${p.kind === "month" ? "on" : ""}" aria-pressed="${p.kind === "month"}">Month</button><button data-sum="kind" data-v="year" class="${p.kind === "year" ? "on" : ""}" aria-pressed="${p.kind === "year"}">Year</button></span>
        <button class="icon-btn" data-sum="step" data-v="-1" aria-label="Previous ${p.kind}">‹</button>
        ${p.kind === "month" ? `<select data-sum="month" aria-label="Month">${MONTHS.map((m, i) => `<option value="${i + 1}" ${i + 1 === p.month ? "selected" : ""} ${isFuture({ ...p, month: i + 1 }) ? "disabled" : ""}>${m}</option>`).join("")}</select>` : ""}
        <select data-sum="year" aria-label="Year">${years.map(y => `<option ${y === p.year ? "selected" : ""}>${y}</option>`).join("")}</select>
        <button class="icon-btn" data-sum="step" data-v="1" aria-label="Next ${p.kind}" ${isFuture(next) ? "disabled" : ""}>›</button>
      </div></div>`;
    if (old) { old.classList.add("wait"); body.append(old); }           // the last one stays till the new one is there
    else body.insertAdjacentHTML("beforeend", `<div id="dySum"><p class="hint">Adding it up…</p></div>`);
  });
  $(".dy-sum-pick", body).addEventListener("click", sumClick);
  $(".dy-sum-pick", body).addEventListener("change", sumChange);
  const ask1 = x => api(`/api/diary/summary?kind=${x.kind}&year=${x.year}&month=${x.month}`), prev = stepped(p, -1);
  try {
    await flush();
    const [r, before] = await Promise.all([ask1(p), ask1(prev).catch(() => null)]);
    if (!here()) return;
    D.sum = { r, before, label, prev: p.kind === "year" ? periodName(prev) : MONTHS[prev.month - 1] };
  } catch (e) { D.sum = null; if (here()) $("#dySum", body).innerHTML = `<div class="err">${esc(e.message)}</div>`; return; }
  drawSummary();
}
function drawSummary() {
  const box = $("#dySum", root);
  if (box) OtomeFocus.keep(box, () => { box.classList.remove("wait"); box.innerHTML = summaryHTML(D.sum); });
}
function sumClick(e) {
  const b = e.target.closest("button[data-sum]");
  if (!b) return;
  if (b.dataset.sum === "kind") D.per.kind = b.dataset.v;
  if (b.dataset.sum === "step") Object.assign(D.per, stepped(D.per, +b.dataset.v));
  store.set("otome.diaryPeriod", D.per);
  renderSummary();
}
function sumChange(e) {
  const b = e.target.closest("select[data-sum]");
  if (!b) return;
  D.per[b.dataset.sum] = +e.target.value;
  store.set("otome.diaryPeriod", D.per);
  renderSummary();
}
// [key, how many of the CDs have it], most first
function tally(ids, keysOf) {
  const m = new Map();
  for (const id of ids) { const cd = cdById(id); if (cd) for (const k of new Set(keysOf(cd))) if (k) m.set(k, (m.get(k) || 0) + 1); }
  return [...m].sort((a, b) => b[1] - a[1] || String(a[0]).localeCompare(String(b[0]), "ja")).slice(0, 10);
}
// rows: {k: the name in plain text, n, html: the name as shown, text: the number as shown, tip}
function bars(rows, cls = "") {
  if (!rows.length) return `<p class="hint">Nothing yet.</p>`;
  const max = Math.max(...rows.map(r => r.n));
  return `<div class="dy-bars ${cls}">${rows.map(r => `<div class="dy-bar-row"><span class="dy-bar-k" title="${esc(r.tip ?? r.k)}">${r.html || esc(r.k)}</span>
    <span class="dy-bar"><span style="width:${Math.max(1, Math.round(100 * r.n / max))}%"></span></span><span class="dy-bar-n">${r.text || r.n}</span></div>`).join("")}</div>`;
}
const hrs = h => h <= 0 ? "0 h" : h < 1 ? `${Math.max(1, Math.round(h * 60))} min` : `${h < 10 ? h.toFixed(1).replace(".0", "") : Math.round(h)} h`;
const cdRow = (id, n, text) => { const cd = cdById(+id); return { k: cd ? shownTitle(cd) : "Removed CD", n, text, tip: tip(cd, cd ? shownTitle(cd) : ""),
  html: cd ? `<a role="link" tabindex="0" data-kb data-open="${id}">${titleOf(cd)}</a>` : titleOf(null) }; };
// two plots over the same days or months, each with its own scale: hours heard above, CDs finished below
function chartHTML(r) {
  const yr = r.kind === "year", { hours, finished } = r.by_bucket, now = today(), n = hours.length;
  const at = i => (yr ? r.start.slice(0, 5) : r.start.slice(0, 8)) + String(i + 1).padStart(2, "0");
  const name = i => yr ? `${MONTHS[i]} ${r.start.slice(0, 4)}` : fullDay(at(i));
  const H = Math.max(...hours), F = Math.max(...finished), top = hours.indexOf(H);
  const plot = (v, max, label, cls) => `<span class="dy-plot ${cls}">${label ? `<b>${label}</b>` : ""}${v > 0 ? `<i style="height:${Math.max(2, Math.round(100 * v / max))}%"></i>` : ""}</span>`;
  const said = i => `${name(i)}: ${hours[i] > 0 ? hrs(hours[i]) : "nothing"} heard, ${plural(finished[i], "CD")} finished`;
  return `<p class="dy-read" id="dyRead">${yr ? "Point at a month for its numbers, click it to open it." : "Point at a day for its numbers, click it to see it in the calendar."}</p>
    <div class="dy-chart" style="--n:${n}">
      <span class="dy-plot-h h">Hours heard</span>${F ? `<span class="dy-plot-h f">CDs finished</span>` : ""}
      ${hours.map((h, i) => `<button class="dy-col" data-go="${at(i)}" data-say="${esc(said(i))}" aria-label="${esc(said(i))}" ${at(i) > now.slice(0, yr ? 7 : 10) ? "disabled" : ""}>
        ${plot(h, H, i === top && H > 0 ? hrs(H) : "", "h")}${F ? plot(finished[i], F, finished[i] || "", "f") : ""}
        <span class="dy-col-l">${yr ? MONTHS[i].slice(0, 3) : i === 0 || (i + 1) % 5 === 0 ? i + 1 : ""}</span></button>`).join("")}</div>
    <details class="dy-more-t"><summary>The numbers as a table</summary><table class="dy-tab"><thead><tr><th>${yr ? "Month" : "Day"}</th><th>Hours heard</th><th>CDs finished</th></tr></thead><tbody>
      ${hours.map((h, i) => h > 0 || finished[i] ? `<tr><td>${esc(name(i))}</td><td>${hrs(h)}</td><td>${finished[i]}</td></tr>` : "").join("")}</tbody></table></details>`;
}
function summaryHTML({ r, before, label, prev }) {
  const listened = r.listened, fin = r.finished.length, b = before && (before.listened.length || before.reviews || before.words) ? before : null;
  const rated = Object.values(r.stars), finCds = r.finished.map(cdById).filter(c => c && c.rating);
  const avg = rated.length ? rated.reduce((a, x) => a + x, 0) / rated.length
    : finCds.length ? finCds.reduce((a, c) => a + c.rating, 0) / finCds.length : null;
  const tile = (n, k, ...notes) => `<div class="dy-tile"><b>${n}</b><span>${k}</span>${notes.filter(Boolean).map(t => `<small>${esc(t)}</small>`).join("")}</div>`;
  const was = n => b ? `${n} in ${prev}` : "";
  if (!listened.length && !r.reviews && !r.words) return `<div class="lrn-card"><p class="hint">Nothing heard or written in ${esc(label)}.</p></div>`;
  const hoursOf = id => r.hours_by_cd[id] || 0, score = id => r.stars[id] || (cdById(id) || {}).rating || 0;
  const best = listened.filter(id => cdById(id) && score(id)).sort((x, y) => score(y) - score(x) || hoursOf(y) - hoursOf(x)).slice(0, 10);
  const most = Object.entries(r.hours_by_cd).sort((x, y) => y[1] - x[1]).slice(0, 10).filter(([, h]) => h > 0);
  const vas = new Map(listened.flatMap(id => ((cdById(id) || {}).voice_actors || []).map(v => [v.id, v])));
  const voices = tally(listened, cd => (cd.voice_actors || []).map(v => v.id)).map(([id, n]) => { const k = vaShown(vas.get(id)); return { k, n, html: `<a role="link" tabindex="0" data-kb data-voice="${id}">${esc(k)}</a>` }; });
  const plain = rows => rows.map(([k, n]) => ({ k, n }));
  const learnCds = Object.entries(r.words_by_cd).sort((x, y) => y[1] - x[1]).slice(0, 5).map(([id, n]) => cdRow(id, n));
  const flavours = SCALES.map(([k, name, ico]) => {
    const given = Object.entries(r.scales).filter(([, sc]) => sc[k]);
    if (!given.length) return "";
    const mean = given.reduce((a, [, sc]) => a + sc[k], 0) / given.length, topId = given.sort((x, y) => y[1][k] - x[1][k] || score(y[0]) - score(x[0]))[0][0], cd = cdById(+topId);
    return `<div class="dy-fl"><span class="dy-fl-i" aria-hidden="true">${ico}</span><span><b>${name} ${mean.toFixed(1)}</b><small>on average, from ${plural(given.length, "CD")}</small></span>
      <span class="dy-fl-t"><small>Most: ${r.scales[topId][k]} of 5</small>${cd ? `<a role="link" tabindex="0" data-kb data-open="${topId}">${titleOf(cd)}</a>` : titleOf(null)}</span></div>`;
  }).join("");
  return `<div class="dy-tiles">
      ${tile(fin, "finished", r.relistens.length ? plural(r.relistens.length, "relisten") : "", was(before && before.finished.length))}
      ${tile(hrs(r.hours), "heard", r.days_heard ? `on ${plural(r.days_heard, "day")}` : "", was(before && hrs(before.hours)))}
      ${tile(r.started.length, "started", was(before && before.started.length))}
      ${tile(avg == null ? "—" : avg.toFixed(1), "average rating /5", rated.length ? `from ${rated.length} ${rated.length === 1 ? "CD" : "CDs"}` : finCds.length ? "current ratings" : "")}
      ${tile(r.reviews, "reviews written", was(before && before.reviews))}
      ${tile(r.words, "words mined", r.decks ? plural(r.decks, "pre-study deck") : "", was(before && before.words))}
    </div>
    <div class="lrn-card dy-card"><h3>${r.kind === "year" ? "Month by month" : "Day by day"}</h3>${listened.length ? chartHTML(r) : `<p class="hint">Nothing heard in ${esc(label)}.</p>`}</div>
    ${best.length ? `<div class="lrn-card dy-card"><h3>Best of ${esc(label)}</h3><div class="dy-best">${best.map((id, i) => { const cd = cdById(id);
      return `<button class="dy-best-cd${isAdult(cd) ? " adult" : ""}" data-open="${id}"><span class="dy-rank">${i + 1}</span>${cover(cd, "dy-bcv")}
        <span class="dy-best-t">${titleOf(cd)}</span><span class="dy-stars ro" role="img" aria-label="${plural(score(id), "star")}">${"★".repeat(score(id))}<i>${"★".repeat(5 - score(id))}</i></span></button>`; }).join("")}</div></div>` : ""}
    <div class="dy-three">
      <div class="lrn-card dy-card"><h3>Most listened <small>by hours</small></h3>${bars(most.map(([id, h]) => cdRow(id, h, hrs(h))), "wide")}</div>
      <div class="lrn-card dy-card"><h3>Voices you heard most <small>by CDs</small></h3>${bars(voices)}</div>
      <div class="lrn-card dy-card"><h3>Franchises <small>by CDs</small></h3>${bars(plain(tally(listened, cd => [seriesShown(cd).split("›")[0].trim()])))}</div>
      <div class="lrn-card dy-card"><h3>Series <small>by CDs</small></h3>${bars(plain(tally(listened, cd => [seriesShown(cd)])))}</div>
    </div>
    ${flavours ? `<div class="lrn-card dy-card"><h3>The flavour of ${esc(label)}</h3><div class="dy-fls">${flavours}</div></div>` : ""}
    ${r.words || r.decks ? `<div class="lrn-card dy-card"><h3>Learning</h3><p class="hint">${plural(r.words, "word")} mined${r.decks ? ` · ${plural(r.decks, "pre-study deck")} made` : ""}.</p>
      ${learnCds.length ? `<div class="sec">Most words came from</div>${bars(learnCds)}` : ""}</div>` : ""}`;
}
function onPoint(e) { const c = e.target.closest?.(".dy-col"), box = c && $("#dyRead", root); if (box) box.textContent = c.dataset.say; }
root.addEventListener("click", e => {
  const o = e.target.closest("[data-open]"), v = e.target.closest("[data-voice]"), g = e.target.closest("[data-go]");
  if (o) return openDetail(+o.dataset.open);
  if (v) return showView("voices", { cd: +v.dataset.voice });
  if (!g) return;
  if (g.dataset.go.length === 7) {                   // a month of the year
    D.per = { kind: "month", year: +g.dataset.go.slice(0, 4), month: +g.dataset.go.slice(5) };
    store.set("otome.diaryPeriod", D.per);
    renderSummary().then(() => $("#dyPer", root)?.focus({ preventScroll: true }));
    return window.scrollTo(0, 0);
  }
  D.day = g.dataset.go;
  setTab("calendar");
  window.scrollTo(0, 0);
});

// ---------------------------------------------------------------- the CD panel's Diary section
async function fillCdPanel(cd) {
  const box = $("#dDiary");
  if (!box || +box.dataset.cd !== cd.id) return;
  let r;
  try { r = await api(`/api/diary/cd/${cd.id}`); } catch { return; }
  if (+box.dataset.cd !== cd.id) return;
  const entries = (r.entries || []).filter(e => e.kind === "cd");
  const rated = entries.filter(e => e.stars).slice().reverse();
  const history = rated.length ? `<p class="hint dy-rhist">${rated.map((e, i) => `${i ? "then" : "Rated"} ${e.stars} star${e.stars === 1 ? "" : "s"} on ${esc(fmtDate(e.day))}`).join(", ")}. ${cd.rating ? `The CD's rating now is ${cd.rating} star${cd.rating === 1 ? "" : "s"}.` : "The CD has no rating now."}</p>` : "";
  box.innerHTML = `<div class="sec">Diary <button class="link-btn" data-diary-log="${cd.id}">+ New entry</button></div>
    ${entries.length ? `<ul class="dy-entries">${entries.map(e => `<li><a role="link" tabindex="0" data-kb data-diary-entry="${e.session}" data-cd="${cd.id}">${esc(range({ day: e.day, end_day: e.end_day }))}</a>
      ${e.stars ? `<span class="dy-stars ro">${"★".repeat(e.stars)}</span>` : ""}
      <span class="dy-entry-n">${esc((e.notes || "").split("\n")[0].slice(0, 120))}</span></li>`).join("")}</ul>${history}`
    : `<p class="hint">No diary entries yet.</p>`}`;
}
document.addEventListener("otome:detail", e => fillCdPanel(e.detail));
document.addEventListener("click", e => {
  const en = e.target.closest("[data-diary-entry]"), log = e.target.closest("[data-diary-log]");
  if (en) showView("diary", { entry: en.dataset.diaryEntry, cd: +en.dataset.cd });
  if (log) showView("diary", { addCd: +log.dataset.diaryLog });
});
// a listen recorded by the Player shows on today's cell
document.addEventListener("otome:listen", () => { if (D.built && !root.hidden && onCalendar()) loadCalendar(); });

views.diary = {
  // entry, cd: that entry's page; addCd: a new entry for today; path: "entries", "entry/<uid>"…, an address or a link
  async show(opts = {}) {
    if (!D.built) build();
    if (opts.entry) return openByUid(opts.entry, { cd: opts.cd, routed: true });
    if (opts.addCd) { D.tab = "calendar"; await dayData(today()); return addEntry(opts.addCd, today(), true, true); }
    const [what, key, day] = (opts.path || "").split("/");
    if (what === "entry" && key) return openByUid(key, { routed: true });
    if (what === "new" && !state.cds.length) {      // opened by its address: the library is still on its way
      const at = location.hash;
      await new Promise(done => { document.addEventListener("otome:cds", done, { once: true }); setTimeout(done, 5000); });
      if (location.hash !== at) return;
    }
    if (what === "new" && cdById(+key) && isDay(day)) { await dayData(day); return openDraft(+key, day, true); }
    if (opts.day) { leaveEntry(); D.day = opts.day; D.tab = "calendar"; }
    else if (opts.route || opts.path) { leaveEntry(); D.tab = isTab(what) ? what : "calendar"; }
    renameView(address());
    const y = D.tab === "entries" && opts.route ? D.list.y : 0;
    draw();
    if (!D.entry) window.scrollTo(0, y);
  },
  hide() { if (D.built) { leaveTyping(); flush(); } },
};
recover();
})();
