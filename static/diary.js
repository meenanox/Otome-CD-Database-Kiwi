/* Diary: a calendar of what you listened to and learned, log sessions you write yourself, and Summary review.
   Loaded after app.js (window.OtomeApp). Back end: core/diary.py. Design: docs/specs/2026-11-09-diary-design.md */
(() => {
"use strict";
const { $, $$, esc, api, toast, state, store, views, coverSrc, NOTE_SVG, openDetail, showView, plural } = window.OtomeApp;

const root = $("#viewDiary");
const D = {
  built: false, tab: store.get("otome.diaryTab", "calendar"), mode: store.get("otome.diaryMode", "month"),
  r18: !!store.get("otome.diaryBlur", false), day: today(), days: {}, range: null, saving: {},
  per: Object.assign({ kind: "month", year: new Date().getFullYear(), month: new Date().getMonth() + 1 },
                     store.get("otome.diaryPeriod", {})),
  years: null, search: {},
};
const WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
const MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];

// ---------------------------------------------------------------- helpers
function today() { return iso(new Date()); }
function iso(d) { return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`; }
function parse(s) { const [y, m, d] = s.split("-").map(Number); return new Date(y, m - 1, d); }
function addDays(s, n) { const d = parse(s); d.setDate(d.getDate() + n); return iso(d); }
function monday(s) { const d = parse(s); return addDays(s, -((d.getDay() + 6) % 7)); }
const cdById = id => state.cds.find(c => c.id === id) || (state.hiddenCds || []).find(c => c.id === id);
const isAdult = cd => !!cd && (cd.tags || []).includes("Adult");
const fileName = p => (p || "").split(/[\\/]/).pop().replace(/\.[^.]+$/, "");
const uid = () => [...crypto.getRandomValues(new Uint8Array(8))].map(b => b.toString(16).padStart(2, "0")).join("");
const longDay = s => parse(s).toLocaleDateString(undefined, { weekday: "short", day: "numeric", month: "long", year: "numeric" });
function cover(cd, cls = "dy-cv") {
  const src = cd && coverSrc(cd);
  return `<span class="${cls}${isAdult(cd) ? " adult" : ""}">${src ? `<img src="${esc(src)}" alt="" loading="lazy">` : NOTE_SVG}</span>`;
}
function titleOf(cd, fallback) {
  if (!cd) return `<span class="muted">${esc(fallback || "Removed CD")} · no longer in library</span>`;
  return `<span class="${isAdult(cd) ? "adult-t" : ""}" data-r18="${esc("R18 CD" + (cd.label ? " · " + cd.label : ""))}">${esc(cd.title)}</span>`;
}
function stars(n, act, label = "stars") {
  return `<span class="dy-stars" role="group" aria-label="${label}">${[1, 2, 3, 4, 5].map(i =>
    `<button data-act="${act}" data-v="${i}" class="${i <= (n || 0) ? "on" : ""}" aria-label="${i} star${i > 1 ? "s" : ""}">★</button>`).join("")}</span>`;
}

// ---------------------------------------------------------------- shell
function build() {
  D.built = true;
  root.innerHTML = `<div class="dy">
    <div class="dy-head">
      <nav class="mtabs dy-tabs" aria-label="Diary"><button data-dtab="calendar">Calendar</button><button data-dtab="summary">Summary review</button></nav>
      <label class="dy-blur" title="Blur covers, titles and notes of CDs tagged Adult"><span>Blur R18</span>
        <span class="switch sm"><input type="checkbox" id="dyBlur" ${D.r18 ? "checked" : ""} aria-label="Blur R18"><span></span></span></label>
    </div>
    <div id="dyBody"></div></div>`;
  root.classList.toggle("r18", D.r18);
  root.addEventListener("click", onClick);
  root.addEventListener("input", onInput);
  root.addEventListener("change", onChange);
  root.addEventListener("dragstart", onDragStart);
  root.addEventListener("dragover", e => { const z = e.target.closest("[data-drop]"); if (z) { e.preventDefault(); z.classList.add("over"); } });
  root.addEventListener("dragleave", e => { const z = e.target.closest("[data-drop]"); if (z) z.classList.remove("over"); });
  root.addEventListener("drop", onDrop);
}
function setTab(t) {
  D.tab = t === "summary" ? "summary" : "calendar";
  store.set("otome.diaryTab", D.tab);
  $$("[data-dtab]", root).forEach(b => b.classList.toggle("on", b.dataset.dtab === D.tab));
  D.tab === "summary" ? renderSummary() : loadCalendar();
}

// ---------------------------------------------------------------- calendar
function rangeFor() {
  if (D.mode === "week") { const s = monday(D.day); return [s, addDays(s, 6)]; }
  const d = parse(D.day), first = iso(new Date(d.getFullYear(), d.getMonth(), 1));
  const last = iso(new Date(d.getFullYear(), d.getMonth() + 1, 0));
  return [monday(first), addDays(monday(last), 6)];
}
async function loadCalendar() {
  const [from, to] = rangeFor();
  D.range = [from, to];
  renderCalendar();
  try {
    const r = await api(`/api/diary/calendar?from=${from}&to=${to}`);
    if (D.range[0] !== from || D.range[1] !== to) return;
    D.days = r.days || {};
  } catch (e) { toast(e.message, true); }
  if (D.tab === "calendar") renderCalendar();
}
function title() {
  const d = parse(D.day);
  if (D.mode === "month") return `${MONTHS[d.getMonth()]} ${d.getFullYear()}`;
  const s = parse(monday(D.day)), e = parse(addDays(monday(D.day), 6));
  return `${s.getDate()} ${MONTHS[s.getMonth()].slice(0, 3)} – ${e.getDate()} ${MONTHS[e.getMonth()].slice(0, 3)} ${e.getFullYear()}`;
}
function renderCalendar() {
  hydrate();
  const body = $("#dyBody", root);
  if (!body) return;
  const [from, to] = D.range || rangeFor();
  const month = parse(D.day).getMonth();
  const cells = [];
  for (let d = from; d <= to; d = addDays(d, 1)) cells.push(dayCell(d, D.mode === "month" && parse(d).getMonth() !== month));
  body.innerHTML = `<div class="dy-cal-head">
      <button class="icon-btn" data-act="prev" aria-label="Previous">‹</button>
      <h2>${esc(title())}</h2>
      <button class="icon-btn" data-act="next" aria-label="Next">›</button>
      <button class="btn ghost sm" data-act="today">Today</button>
      <span class="seg dy-mode"><button data-act="mode" data-v="month" class="${D.mode === "month" ? "on" : ""}">Month</button><button data-act="mode" data-v="week" class="${D.mode === "week" ? "on" : ""}">Week</button></span>
    </div>
    <div class="dy-main">
      <div class="dy-cal ${D.mode}">
        <div class="dy-grid">${WEEKDAYS.map(w => `<div class="dy-wd">${w}</div>`).join("")}${cells.join("")}</div>
        <p class="hint dy-legend"><span class="dy-done">✓</span> finished that day · <span>✎</span> has a log · <span>📖</span> words learned</p>
      </div>
      <div class="dy-day" id="dyDay">${dayPanel()}</div>
    </div>`;
}
function dayCell(d, outside) {
  const x = D.days[d] || {}, cds = x.cds || [], fin = new Set(x.finished || []);
  const max = D.mode === "week" ? 12 : 3;
  const shown = cds.slice(0, max);
  return `<button class="dy-cell${outside ? " out" : ""}${d === D.day ? " sel" : ""}${d === today() ? " now" : ""}" data-act="day" data-d="${d}"
      aria-label="${esc(longDay(d))}${cds.length ? `, ${plural(cds.length, "CD")}` : ""}">
    <span class="dy-num">${parse(d).getDate()}<span class="dy-marks">${(x.sessions || []).length ? "✎" : ""}${(x.learning || []).length ? "📖" : ""}</span></span>
    <span class="dy-covers">${shown.map(c => { const cd = cdById(c.cd_id);
      return `<span class="dy-cvw">${cover(cd)}${fin.has(c.cd_id) ? `<span class="dy-done">✓</span>` : ""}</span>`; }).join("")}
      ${cds.length > max ? `<span class="dy-more">+${cds.length - max}</span>` : ""}</span></button>`;
}

// ---------------------------------------------------------------- the selected day
function dayPanel() {
  const x = D.days[D.day] || {}, fin = new Set(x.finished || []);
  const cds = x.cds || [], learning = x.learning || [], sessions = x.sessions || [];
  const listened = cds.map(c => {
    const cd = cdById(c.cd_id), drag = { kind: "cd", cd_id: c.cd_id, title: cd ? cd.title : "", heard: true };
    const tracks = c.tracks.filter(t => t.played || t.heard_s > 5);
    return `<div class="dy-chip" draggable="true" data-drag='${esc(JSON.stringify(drag))}'>${cover(cd)}
        <span class="dy-chip-t">${titleOf(cd)}</span>
        <span class="muted sm">${fin.has(c.cd_id) ? `<span class="dy-ok">✓ finished</span>` : c.logged ? "logged" : ""}</span>
        <button class="icon-btn sm" data-act="quick-add" title="Add to a session" aria-label="Add to a session">+</button></div>
      ${tracks.map(t => { const td = { kind: "track", cd_id: c.cd_id, track: t.track, title: fileName(t.track), heard: true };
        return `<div class="dy-chip dy-track" draggable="true" data-drag='${esc(JSON.stringify(td))}'>
          <span class="dy-chip-t">${esc(fileName(t.track))}</span><span class="muted sm">${t.played ? "✓" : Math.round(t.heard_s / 60) + " min"}</span>
          <button class="icon-btn sm" data-act="quick-add" title="Add to a session" aria-label="Add to a session">+</button></div>`; }).join("")}`;
  }).join("");
  const learn = learning.map(l => {
    const cd = cdById(l.cd_id);
    const label = l.kind === "words" ? `${plural(l.words.length, "word")} mined` : `Pre-study deck · ${plural(l.cards, "card")}`;
    const drag = l.kind === "words" ? { kind: "words", cd_id: l.cd_id, title: cd ? cd.title : "", data: { words: l.words } }
      : { kind: "prestudy", cd_id: l.cd_id, title: cd ? cd.title : "", data: { deck: l.deck, cards: l.cards } };
    return `<div class="dy-chip dy-learn${isAdult(cd) ? " adult" : ""}" draggable="true" data-drag='${esc(JSON.stringify(drag))}' title="${esc((l.words || []).join("、"))}">
      <span class="dy-lic">📖</span><span class="dy-chip-t">${esc(label)}${cd ? ` · ${titleOf(cd)}` : ""}</span>
      <button class="icon-btn sm" data-act="quick-add" title="Add to a session" aria-label="Add to a session">+</button></div>`;
  }).join("");
  return `<div class="dy-day-head"><h3>${esc(longDay(D.day))}</h3>
      <button class="btn primary sm" data-act="new-session">+ Log session</button></div>
    ${listened || learn ? `<div class="sec">Listened this day <span class="muted sm">· drag into a session</span></div>
      <div class="dy-tray">${listened}${learn}</div>` : `<p class="hint">Nothing played in the app this day. You can still log a session and add any CD from your library.</p>`}
    ${sessions.length ? `<div class="sec">Sessions</div>` : ""}
    <div class="dy-sessions">${sessions.map(sessionCard).join("")}</div>`;
}
function sessionCard(s) {
  return `<div class="dy-sess" data-sess="${s.uid}">
    <div class="dy-sess-head">
      <input type="date" value="${s.day}" data-f="day" aria-label="Session date" title="Move this session to another day">
      <input type="time" value="${esc(s.time || "")}" data-f="time" aria-label="Session time">
      <button class="link-btn danger" data-act="del-session">Delete session</button></div>
    ${s.items.map((it, i) => itemRow(it, i)).join("")}
    <div class="dy-drop" data-drop>Drop a CD, track or words here, or
      <span class="dy-search"><input type="search" placeholder="search your library" data-f="search" aria-label="Add a CD from your library">
        <span class="dy-results" hidden></span></span></div>
    <textarea data-f="notes" rows="2" placeholder="Notes for this session">${esc(s.notes || "")}</textarea>
  </div>`;
}
function itemRow(it, i) {
  const cd = it.cd_id ? cdById(it.cd_id) : null;
  const head = it.kind === "track" ? `${esc(it.title || fileName(it.track))} <span class="muted sm">· ${cd ? esc(cd.title) : ""}</span>`
    : it.kind === "words" ? `📖 ${plural((it.data.words || []).length, "word")} mined${cd ? ` · ${esc(cd.title)}` : ""}`
    : it.kind === "prestudy" ? `📖 Pre-study deck${it.data.cards ? ` · ${plural(it.data.cards, "card")}` : ""}${cd ? ` · ${esc(cd.title)}` : ""}`
    : titleOf(cd, it.title);
  const audio = it.kind === "cd" || it.kind === "track";
  const tick = !audio || !cd ? "" : it.heard
    ? `<span class="muted sm">✓ played in the app this day</span>`
    : `<label class="m-check sm"><input type="checkbox" data-act="listened" ${it.listened ? "checked" : ""}> Count as listened</label>`;
  return `<div class="dy-item${isAdult(cd) ? " adult" : ""}" data-i="${i}">
    ${audio ? cover(cd) : `<span class="dy-cv dy-lic">📖</span>`}
    <div class="dy-item-body">
      <div class="dy-item-top"><a class="dy-open" data-act="open-cd">${head}</a>
        <button class="icon-btn sm" data-act="rm-item" aria-label="Remove from session">×</button></div>
      ${it.kind === "words" ? `<div class="dy-words">${(it.data.words || []).map(w => `<span>${esc(w)}</span>`).join("")}</div>` : ""}
      <div class="dy-item-meta">${audio ? stars(it.stars, "star", it.kind === "cd" ? "Rating" : "Track stars") : ""}${tick}</div>
      <textarea data-f="item-notes" rows="1" placeholder="${it.kind === "cd" ? "Your review…" : "Notes…"}">${esc(it.notes || "")}</textarea>
    </div></div>`;
}

// ---------------------------------------------------------------- editing sessions
function findSession(u) {
  for (const x of Object.values(D.days)) { const s = (x.sessions || []).find(s => s.uid === u); if (s) return s; }
  return null;
}
function dayData(d) { return D.days[d] || (D.days[d] = { cds: [], finished: [], learning: [], sessions: [] }); }
async function save(s, { reload = false } = {}) {
  clearTimeout(D.saving[s.uid]);
  delete D.saving[s.uid];
  try {
    const r = await api("/api/diary/session", { method: "POST", body: { session: s } });
    Object.assign(s, { updated_at: r.session.updated_at });
    // the server's copy says which ticks really made a listen
    r.session.items.forEach((it, i) => { if (s.items[i]) s.items[i].listened = it.listened; });
    if (reload) {
      await loadCalendar();
      document.dispatchEvent(new CustomEvent("otome:diary", { detail: { cds: s.items.map(i => i.cd_id).filter(Boolean) } }));
    }
  } catch (e) { toast(e.message, true); }
}
function saveSoon(s) { clearTimeout(D.saving[s.uid]); D.saving[s.uid] = setTimeout(() => save(s), 700); }
function rerenderDay() { const box = $("#dyDay", root); if (box) box.innerHTML = dayPanel(); }
async function newSession(items = []) {
  const now = new Date();
  const s = { uid: uid(), day: D.day, time: D.day === today() ? `${String(now.getHours()).padStart(2, "0")}:${String(now.getMinutes()).padStart(2, "0")}` : "",
              notes: "", items };
  dayData(D.day).sessions.push(s);
  rerenderDay();
  await save(s, { reload: items.length > 0 });
  const box = $(`[data-sess="${s.uid}"] textarea[data-f="notes"]`, root);
  if (box && !items.length) box.focus();
  return s;
}
function addItem(s, drag) {
  const it = { uid: uid(), kind: drag.kind, cd_id: drag.cd_id || null, track: drag.track || null, title: drag.title || "",
               stars: null, notes: "", data: drag.data || {}, listened: false, heard: !!drag.heard };
  if (it.heard) it.data = Object.assign({}, it.data, { heard_day: s.day });
  if (s.items.some(x => x.kind === it.kind && x.cd_id === it.cd_id && (x.track || "") === (it.track || "") && it.kind !== "words"))
    return toast("That's already in this session.");
  // a CD's current rating is the starting point for a new review
  if (it.kind === "cd") { const cd = cdById(it.cd_id); if (cd && cd.rating) it.stars = cd.rating; }
  s.items.push(it);
  rerenderDay();
  save(s, { reload: true });
}
// items dragged in from the day's own plays are real listens; the flag rides in data so it survives a reload
function hydrate() {
  for (const x of Object.values(D.days)) for (const s of x.sessions || [])
    for (const it of s.items) it.heard = !!(it.data && it.data.heard_day && it.data.heard_day === s.day);
}

function onDragStart(e) {
  const el = e.target.closest("[data-drag]");
  if (el) { e.dataTransfer.setData("application/x-otome-diary", el.dataset.drag); e.dataTransfer.effectAllowed = "copy"; }
}
function onDrop(e) {
  const z = e.target.closest("[data-drop]");
  if (!z) return;
  e.preventDefault();
  z.classList.remove("over");
  const raw = e.dataTransfer.getData("application/x-otome-diary");
  const s = findSession(z.closest("[data-sess]").dataset.sess);
  if (raw && s) addItem(s, JSON.parse(raw));
}

async function onClick(e) {
  const tab = e.target.closest("[data-dtab]");
  if (tab) return setTab(tab.dataset.dtab);
  const el = e.target.closest("[data-act]");
  if (!el) {
    // a blurred R18 item: the first click shows just that one
    const bl = e.target.closest(".adult, .adult-t");
    if (bl && D.r18) bl.classList.add("shown");
    return;
  }
  const a = el.dataset.act, sessEl = el.closest("[data-sess]"), s = sessEl && findSession(sessEl.dataset.sess);
  const itEl = el.closest("[data-i]"), it = s && itEl && s.items[+itEl.dataset.i];
  if (a === "prev" || a === "next") {
    const k = a === "prev" ? -1 : 1, d = parse(D.day);
    D.day = D.mode === "week" ? addDays(D.day, 7 * k) : iso(new Date(d.getFullYear(), d.getMonth() + k, 1));
    return loadCalendar();
  }
  if (a === "today") { D.day = today(); return loadCalendar(); }
  if (a === "mode") { D.mode = el.dataset.v; store.set("otome.diaryMode", D.mode); return loadCalendar(); }
  if (a === "day") {
    const d = el.dataset.d, same = D.range && d >= D.range[0] && d <= D.range[1] && (D.mode === "week" || parse(d).getMonth() === parse(D.day).getMonth());
    D.day = d;
    if (!same) return loadCalendar();
    $$(".dy-cell", root).forEach(c => c.classList.toggle("sel", c.dataset.d === d));
    return rerenderDay();
  }
  if (a === "new-session") return newSession();
  if (a === "quick-add") {
    const drag = JSON.parse(el.closest("[data-drag]").dataset.drag);
    const ss = dayData(D.day).sessions;
    return ss.length ? addItem(ss[ss.length - 1], drag) : newSession([]).then(n => addItem(n, drag));
  }
  if (a === "del-session" && s) {
    if (!confirm("Delete this session and what you wrote in it? Listens it counted are taken back.")) return;
    try { await api("/api/diary/session/delete", { method: "POST", body: { uid: s.uid } }); } catch (err) { return toast(err.message, true); }
    toast("Session deleted");
    await loadCalendar();
    return document.dispatchEvent(new CustomEvent("otome:diary", { detail: { cds: s.items.map(i => i.cd_id).filter(Boolean) } }));
  }
  if (a === "rm-item" && it) { s.items.splice(+itEl.dataset.i, 1); rerenderDay(); return save(s, { reload: true }); }
  if (a === "star" && it) {
    const v = +el.dataset.v;
    it.stars = it.stars === v ? null : v;
    rerenderDay();
    return save(s, { reload: true });
  }
  if (a === "open-cd" && it && it.cd_id) return openDetail(it.cd_id);
  if (a === "pick-cd" && s) {
    const cd = cdById(+el.dataset.id);
    sessEl.querySelector("[data-f=search]").value = "";
    return addItem(s, { kind: "cd", cd_id: cd.id, title: cd.title });
  }
}
function onInput(e) {
  const f = e.target.dataset.f, sessEl = e.target.closest("[data-sess]");
  if (!f || !sessEl) return;
  const s = findSession(sessEl.dataset.sess);
  if (!s) return;
  if (f === "notes") { s.notes = e.target.value; saveSoon(s); }
  else if (f === "item-notes") { s.items[+e.target.closest("[data-i]").dataset.i].notes = e.target.value; saveSoon(s); }
  else if (f === "search") searchLibrary(e.target);
}
async function onChange(e) {
  if (e.target.id === "dyBlur") {
    D.r18 = e.target.checked;
    store.set("otome.diaryBlur", D.r18);
    root.classList.toggle("r18", D.r18);
    $$(".shown", root).forEach(x => x.classList.remove("shown"));
    return;
  }
  const f = e.target.dataset.f, sessEl = e.target.closest("[data-sess]");
  const s = sessEl && findSession(sessEl.dataset.sess);
  if (!s) return;
  if (e.target.dataset.act === "listened") {
    s.items[+e.target.closest("[data-i]").dataset.i].listened = e.target.checked;
    return save(s, { reload: true });
  }
  if (f === "time") { s.time = e.target.value; return save(s); }
  if (f === "day" && e.target.value) {
    const from = s.day;
    s.day = e.target.value;
    for (const it of s.items) it.listened = it.listened && !it.heard;      // a real play stays on its own day
    dayData(from).sessions = dayData(from).sessions.filter(x => x !== s);
    D.day = s.day;
    await save(s, { reload: true });
    toast(`Moved to ${longDay(s.day)}`);
  }
}
function searchLibrary(input) {
  const box = input.nextElementSibling, q = input.value.trim().toLowerCase();
  if (q.length < 2) { box.hidden = true; return; }
  const hits = state.cds.filter(c => [c.title, c.title_jp, c.title_romaji, c.catalog_no, c.series]
    .some(v => v && v.toLowerCase().includes(q))).slice(0, 8);
  box.innerHTML = hits.length ? hits.map(c => `<button data-act="pick-cd" data-id="${c.id}">${cover(c)}<span>${titleOf(c)}</span></button>`).join("")
    : `<span class="muted sm">No CD matches “${esc(input.value)}”.</span>`;
  box.hidden = false;
}

// ---------------------------------------------------------------- Summary review
async function renderSummary() {
  const body = $("#dyBody", root);
  if (!D.years) { try { D.years = (await api("/api/diary/periods")).years; } catch { D.years = [new Date().getFullYear()]; } }
  const p = D.per;
  const label = p.kind === "year" ? String(p.year) : `${MONTHS[p.month - 1]} ${p.year}`;
  body.innerHTML = `<div class="dy-sum-head">
      <div><div class="dy-eyebrow">${p.kind === "year" ? "Year" : "Month"} in review</div><h2 class="dy-big">${esc(label)}</h2></div>
      <div class="dy-sum-pick">
        <span class="seg"><button data-sum="kind" data-v="month" class="${p.kind === "month" ? "on" : ""}">Month</button><button data-sum="kind" data-v="year" class="${p.kind === "year" ? "on" : ""}">Year</button></span>
        <button class="icon-btn" data-sum="step" data-v="-1" aria-label="Previous">‹</button>
        ${p.kind === "month" ? `<select data-sum="month" aria-label="Month">${MONTHS.map((m, i) => `<option value="${i + 1}" ${i + 1 === p.month ? "selected" : ""}>${m}</option>`).join("")}</select>` : ""}
        <select data-sum="year" aria-label="Year">${[...new Set([...D.years, p.year])].sort((a, b) => b - a).map(y => `<option ${y === p.year ? "selected" : ""}>${y}</option>`).join("")}</select>
        <button class="icon-btn" data-sum="step" data-v="1" aria-label="Next">›</button>
      </div></div>
    <div id="dySum"><p class="hint">Adding it up…</p></div>`;
  $(".dy-sum-pick", body).addEventListener("click", sumClick);
  $(".dy-sum-pick", body).addEventListener("change", sumChange);
  let r;
  try { r = await api(`/api/diary/summary?kind=${p.kind}&year=${p.year}&month=${p.month}`); }
  catch (e) { $("#dySum", body).innerHTML = `<div class="err">${esc(e.message)}</div>`; return; }
  if (D.tab !== "summary") return;
  $("#dySum", body).innerHTML = summaryHTML(r, label);
}
function sumClick(e) {
  const b = e.target.closest("[data-sum]");
  if (!b) return;
  const p = D.per;
  if (b.dataset.sum === "kind") p.kind = b.dataset.v;
  if (b.dataset.sum === "step") {
    const k = +b.dataset.v;
    if (p.kind === "year") p.year += k;
    else { p.month += k; if (p.month < 1) { p.month = 12; p.year--; } if (p.month > 12) { p.month = 1; p.year++; } }
  }
  store.set("otome.diaryPeriod", p);
  renderSummary();
}
function sumChange(e) {
  const b = e.target.closest("[data-sum]");
  if (!b) return;
  D.per[b.dataset.sum] = +e.target.value;
  store.set("otome.diaryPeriod", D.per);
  renderSummary();
}
function tally(ids, keyFn) {
  const m = new Map();
  for (const id of ids) { const cd = cdById(id); if (!cd) continue; for (const k of keyFn(cd)) if (k) m.set(k, (m.get(k) || 0) + 1); }
  return [...m].sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0], "ja")).slice(0, 10);
}
function bars(rows, cls = "") {
  if (!rows.length) return `<p class="hint">Nothing yet.</p>`;
  const max = rows[0][1];
  return `<div class="dy-bars ${cls}">${rows.map(([k, n, act]) => `<div class="dy-bar-row"><span class="dy-bar-k" title="${esc(k)}">${act || esc(k)}</span>
    <span class="dy-bar"><span style="width:${Math.round(100 * n / max)}%"></span></span><span class="dy-bar-n">${n}</span></div>`).join("")}</div>`;
}
function summaryHTML(r, label) {
  const listened = r.listened, fin = r.finished.length;
  const rated = Object.values(r.stars);
  const finCds = r.finished.map(cdById).filter(c => c && c.rating);
  const avg = rated.length ? rated.reduce((a, b) => a + b, 0) / rated.length
    : finCds.length ? finCds.reduce((a, c) => a + c.rating, 0) / finCds.length : null;
  const avgNote = rated.length ? `from ${`${rated.length} ${rated.length === 1 ? "entry" : "entries"}`}` : finCds.length ? "current ratings" : "";
  const tile = (n, k, note = "") => `<div class="dy-tile"><b>${n}</b><span>${k}</span>${note ? `<small>${note}</small>` : ""}</div>`;
  if (!listened.length && !r.reviews && !r.words) return `<div class="lrn-card"><p class="hint">Nothing heard in ${esc(label)}.</p></div>`;
  const nb = r.by_bucket.finished.length;
  const maxF = Math.max(1, ...r.by_bucket.finished), maxH = Math.max(0.01, ...r.by_bucket.hours);
  const lab = i => r.kind === "year" ? MONTHS[i].slice(0, 3) : String(i + 1);
  const chart = `<div class="dy-chart" style="--n:${nb}">${r.by_bucket.finished.map((f, i) => `<div class="dy-col" title="${lab(i)}: ${plural(f, "CD")} finished, ${r.by_bucket.hours[i].toFixed(1)} h heard">
      <div class="dy-col-bars"><span class="f" style="height:${Math.round(100 * f / maxF)}%"></span><span class="h" style="height:${Math.round(100 * r.by_bucket.hours[i] / maxH)}%"></span></div>
      <span class="dy-col-n">${f || ""}</span><span class="dy-col-l">${r.kind === "year" || i % 5 === 0 || i === nb - 1 ? lab(i) : ""}</span></div>`).join("")}</div>
    <p class="hint dy-legend"><span class="dy-key f"></span> CDs finished <span class="dy-key h"></span> hours heard</p>`;
  const score = id => r.stars[id] || (cdById(id) || {}).rating || 0;
  const best = listened.filter(id => cdById(id) && score(id)).sort((a, b) => score(b) - score(a)
    || r.finished.includes(b) - r.finished.includes(a)).slice(0, 10);
  const franchise = cd => { const s = cd.series || ""; return [s.includes("›") ? s.split("›")[0].trim() : s]; };
  const voiceRows = tally(listened, cd => [...new Set((cd.voice_actors || []).map(v => v.name_en || v.name))]);
  const learnCds = Object.entries(r.words_by_cd).sort((a, b) => b[1] - a[1]).slice(0, 5)
    .map(([id, n]) => { const cd = cdById(+id); return [cd ? cd.title : "Removed CD", n, cd ? titleOf(cd) : null]; });
  return `<div class="dy-tiles">
      ${tile(fin, "finished", r.relistens.length ? `${plural(r.relistens.length, "relisten")}` : "")}
      ${tile(r.hours < 10 ? r.hours.toFixed(1) + "h" : Math.round(r.hours) + "h", "heard")}
      ${tile(r.started.length, "started")}
      ${tile(avg == null ? "—" : avg.toFixed(1), "average rating /5", avgNote)}
      ${tile(r.reviews, "reviews written")}
      ${tile(r.words, "words mined", r.decks ? plural(r.decks, "pre-study deck") : "")}
    </div>
    <div class="lrn-card dy-card"><h3>${r.kind === "year" ? "Month by month" : "Day by day"}</h3>${chart}</div>
    ${best.length ? `<div class="lrn-card dy-card"><h3>Best of ${esc(label)}</h3><div class="dy-best">${best.map((id, i) => { const cd = cdById(id);
      return `<button class="dy-best-cd${isAdult(cd) ? " adult" : ""}" data-open="${id}"><span class="dy-rank">${i + 1}</span>${cover(cd, "dy-bcv")}
        <span class="dy-best-t">${titleOf(cd)}</span><span class="dy-stars ro">${"★".repeat(score(id))}<i>${"★".repeat(5 - score(id))}</i></span></button>`; }).join("")}</div></div>` : ""}
    <div class="dy-three">
      <div class="lrn-card dy-card"><h3>Franchises</h3>${bars(tally(listened, franchise))}</div>
      <div class="lrn-card dy-card"><h3>Series</h3>${bars(tally(listened, cd => [cd.series]))}</div>
      <div class="lrn-card dy-card"><h3>Voices you heard most</h3>${bars(voiceRows.map(([k, n]) => [k, n, `<a data-voice="${esc(k)}">${esc(k)}</a>`]))}</div>
    </div>
    ${r.words || r.decks ? `<div class="lrn-card dy-card"><h3>Learning</h3><p class="hint">${plural(r.words, "word")} mined${r.decks ? ` · ${plural(r.decks, "pre-study deck")} made` : ""}.</p>
      ${learnCds.length ? `<div class="sec">Most words came from</div>${bars(learnCds)}` : ""}</div>` : ""}`;
}
root.addEventListener("click", e => {
  const o = e.target.closest("[data-open]");
  if (o) return openDetail(+o.dataset.open);
  const v = e.target.closest("[data-voice]");
  if (v) {
    const name = v.dataset.voice;
    const va = state.cds.flatMap(c => c.voice_actors || []).find(x => (x.name_en || x.name) === name);
    if (va) showView("voices", { cd: va.id });
  }
});

// ---------------------------------------------------------------- the CD panel's Diary section
async function fillCdPanel(cd) {
  const box = $("#dDiary");
  if (!box || +box.dataset.cd !== cd.id) return;
  let r;
  try { r = await api(`/api/diary/cd/${cd.id}`); } catch { return; }
  if (+box.dataset.cd !== cd.id) return;
  const entries = r.entries || [];
  const rated = entries.filter(e => e.kind === "cd" && e.stars).slice().reverse();
  const history = rated.length ? `<p class="hint dy-rhist">${rated.map(e => `★${e.stars} ${esc(e.day)}`).join(" → ")} · now ${cd.rating ? "★" + cd.rating : "unrated"}</p>` : "";
  box.innerHTML = `<div class="sec">Diary <button class="link-btn" data-diary-log="${cd.id}">+ Log</button></div>
    ${entries.length ? `<ul class="dy-entries">${entries.map(e => `<li><a data-diary-day="${e.day}">${esc(e.day)}</a>
      ${e.stars ? `<span class="dy-stars ro">${"★".repeat(e.stars)}</span>` : ""}
      ${e.kind === "track" ? `<span class="muted">${esc(fileName(e.track))}</span>` : ""}
      <span class="dy-entry-n">${esc((e.notes || "").split("\n")[0].slice(0, 120))}</span></li>`).join("")}</ul>${history}`
    : `<p class="hint">No diary entries yet.</p>`}`;
}
document.addEventListener("otome:detail", e => fillCdPanel(e.detail));
document.addEventListener("click", e => {
  const day = e.target.closest("[data-diary-day]"), log = e.target.closest("[data-diary-log]");
  if (day) showView("diary", { day: day.dataset.diaryDay });
  if (log) showView("diary", { day: today(), addCd: +log.dataset.diaryLog });
});
// a listen recorded by the Player shows on today's cell next time the tab is opened
document.addEventListener("otome:listen", () => { if (!root.hidden && D.tab === "calendar") loadCalendar(); });

views.diary = {
  async show(opts = {}) {
    if (!D.built) build();
    if (opts.day) { D.day = opts.day; D.tab = "calendar"; }
    setTab(D.tab);
    if (opts.addCd) {
      await loadCalendar();
      const cd = cdById(opts.addCd);
      if (cd) { const s = await newSession([]); addItem(s, { kind: "cd", cd_id: cd.id, title: cd.title }); }
    }
  },
};
})();
