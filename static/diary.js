/* Diary: a calendar of what you listened to and learned, one entry per CD (From–To) with its own diary page,
   and Summary review. Loaded after app.js (window.OtomeApp). Back end: core/diary.py.
   Design: docs/specs/2026-11-09-diary-design.md */
(() => {
"use strict";
const { $, $$, esc, api, toast, state, store, views, coverSrc, NOTE_SVG, openDetail, showView, plural, fmtDate, ask } = window.OtomeApp;

const root = $("#viewDiary");
const D = {
  built: false, tab: store.get("otome.diaryTab", "calendar"), mode: store.get("otome.diaryMode", "month"),
  r18: !!store.get("otome.diaryBlur", false), day: today(), days: {}, range: null, saving: {},
  per: Object.assign({ kind: "month", year: new Date().getFullYear(), month: new Date().getMonth() + 1 },
                     store.get("otome.diaryPeriod", {})),
  years: null, q: "", series: null, entry: null,     // entry: {uid, i} of the diary page that's open
};
const WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
const MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];
const SCALES = [["spice", "Spice", "🌶️"], ["fluff", "Fluff", "🩷"], ["angst", "Angst", "💧"], ["comedy", "Comedy", "😆"]];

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
function titleOf(cd, fallback) {
  if (!cd) return `<span class="muted">${esc(fallback || "Removed CD")} · no longer in library</span>`;
  return `<span class="${isAdult(cd) ? "adult-t" : ""}" data-r18="${esc("R18 CD" + (cd.label ? " · " + cd.label : ""))}">${esc(cd.title)}</span>`;
}
function stars(n, act, label = "stars") {
  return `<span class="dy-stars" role="group" aria-label="${label}">${[1, 2, 3, 4, 5].map(i =>
    `<button data-act="${act}" data-v="${i}" class="${i <= (n || 0) ? "on" : ""}" aria-pressed="${i === (n || 0)}" aria-label="${i} star${i > 1 ? "s" : ""}">★</button>`).join("")}</span>`;
}
// a calendar entry's CD item (entries hold one CD; older sessions may hold several)
const cdItems = s => s.items.map((it, i) => [it, i]).filter(([it]) => it.kind === "cd" || it.kind === "track");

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
  root.addEventListener("dragend", () => $$(".dy-cell.over", root).forEach(c => c.classList.remove("over")));
  root.addEventListener("dragover", e => { const z = e.target.closest(".dy-cell"); if (z) { e.preventDefault(); e.dataTransfer.dropEffect = "copy"; z.classList.add("over"); } });
  root.addEventListener("dragleave", e => { const z = e.target.closest(".dy-cell"); if (z && !z.contains(e.relatedTarget)) z.classList.remove("over"); });
  root.addEventListener("drop", onDrop);
}
function setTab(t) {
  D.tab = t === "summary" ? "summary" : "calendar";
  store.set("otome.diaryTab", D.tab);
  $$("[data-dtab]", root).forEach(b => b.classList.toggle("on", b.dataset.dtab === D.tab));
  if (D.tab === "summary") { D.entry = null; return renderSummary(); }
  return D.entry ? renderEntry() : loadCalendar();
}

// ---------------------------------------------------------------- calendar
function rangeFor() {
  if (D.mode === "week") { const s = monday(D.day); return [s, addDays(s, 6)]; }
  const d = parse(D.day), first = iso(new Date(d.getFullYear(), d.getMonth(), 1));
  const last = iso(new Date(d.getFullYear(), d.getMonth() + 1, 0));
  return [monday(first), addDays(monday(last), 6)];
}
async function loadCalendar(draw = true) {
  const [from, to] = rangeFor();
  D.range = [from, to];
  if (draw && !D.entry) renderCalendar();
  try {
    const r = await api(`/api/diary/calendar?from=${from}&to=${to}`);
    if (D.range[0] !== from || D.range[1] !== to) return;
    D.days = r.days || {};
  } catch (e) { toast(e.message, true); }
  if (draw && D.tab === "calendar" && !D.entry) renderCalendar();
}
function title() {
  const d = parse(D.day);
  if (D.mode === "month") return `${MONTHS[d.getMonth()]} ${d.getFullYear()}`;
  const s = parse(monday(D.day)), e = parse(addDays(monday(D.day), 6));
  return `${s.getDate()} ${MONTHS[s.getMonth()].slice(0, 3)} – ${e.getDate()} ${MONTHS[e.getMonth()].slice(0, 3)} ${e.getFullYear()}`;
}
function renderCalendar() {
  const inside = root.contains(document.activeElement);
  OtomeFocus.keep(root, drawCalendar);
  if (inside && document.activeElement === document.body) $(".dy-cell.sel", root)?.focus({ preventScroll: true });   // back from an entry
}
function drawCalendar() {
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
        <p class="hint dy-legend">To write about a CD, choose a day, find the CD beside the calendar and click it. Dragging it onto a day works too. Click a cover to open its diary page.
          <span class="dy-done">✓</span> finished · <span class="dy-has">✎</span> has an entry · 📖 words learned</p>
      </div>
      <div class="dy-side">
        <div class="dy-add">
          <h3>Add to your diary</h3>
          <input type="search" id="dyFind" placeholder="Search a series or title" value="${esc(D.q)}" aria-label="Search a series or title" autocomplete="off">
          <div id="dyFound">${foundHTML()}</div>
        </div>
        <div class="dy-day" id="dyDay">${dayPanel()}</div>
      </div>
    </div>`;
}
// what a day shows: entries first (covers you wrote about), then what was only played
function dayCds(d) {
  const x = D.days[d] || {}, out = new Map();
  for (const s of x.sessions || []) for (const [it] of cdItems(s)) if (it.cd_id && !out.has(it.cd_id)) out.set(it.cd_id, { cd_id: it.cd_id, entry: s.uid });
  for (const c of x.cds || []) if (!out.has(c.cd_id)) out.set(c.cd_id, { cd_id: c.cd_id, entry: null });
  return [...out.values()];
}
function dayCell(d, outside) {
  const x = D.days[d] || {}, cds = dayCds(d), fin = new Set(x.finished || []);
  const max = D.mode === "week" ? 12 : 4;
  return `<div class="dy-cell${outside ? " out" : ""}${d === D.day ? " sel" : ""}${d === today() ? " now" : ""}" data-act="day" data-d="${d}" role="button" tabindex="0" data-kb
      aria-label="${esc(longDay(d))}${cds.length ? `, ${plural(cds.length, "CD")}` : ""}">
    <span class="dy-num">${parse(d).getDate()}<span class="dy-marks">${(x.learning || []).length ? "📖" : ""}</span></span>
    <span class="dy-covers">${cds.slice(0, max).map(c => { const cd = cdById(c.cd_id);
      return `<button class="dy-cvw${c.entry ? " has" : ""}" data-act="cover" data-cd="${c.cd_id}" data-entry="${c.entry || ""}" data-d="${d}" title="${esc(cd ? cd.title : "")}">${cover(cd)}${fin.has(c.cd_id) ? `<span class="dy-done">✓</span>` : ""}${c.entry ? `<span class="dy-has">✎</span>` : ""}</button>`; }).join("")}
      ${cds.length > max ? `<span class="dy-more">+${cds.length - max}</span>` : ""}</span></div>`;
}

// ---------------------------------------------------------------- finding CDs to drag in
function seriesOf(cd) { return (cd.series || "").trim(); }
function foundHTML() {
  const q = D.q.trim().toLowerCase();
  if (D.series != null) {
    const cds = state.cds.filter(c => seriesOf(c) === D.series)
      .sort((a, b) => (a.series_order ?? 1e9) - (b.series_order ?? 1e9) || (a.release_date || "").localeCompare(b.release_date || ""));
    return `<div class="dy-found-head"><button class="link-btn" data-act="series-back">‹ All results</button><b>${esc(D.series)}</b><span class="muted sm">${plural(cds.length, "CD")}</span></div>
      <div class="dy-minis">${cds.map(mini).join("")}</div>`;
  }
  if (q.length < 2) return `<p class="hint">Type part of a series or CD title, then click a CD to add it to ${esc(shortDay(D.day))}, or drag it onto any day.</p>`;
  const hit = c => [c.title, c.title_jp, c.title_romaji, c.series, c.series_jp, c.catalog_no].some(v => v && v.toLowerCase().includes(q));
  const series = new Map();
  for (const c of state.cds) {
    const s = seriesOf(c);
    if (s && [s, c.series_jp].some(v => v && v.toLowerCase().includes(q))) series.set(s, (series.get(s) || []).concat(c));
  }
  const cds = state.cds.filter(hit).slice(0, 24);
  if (!series.size && !cds.length) return `<p class="hint">Nothing in your library matches “${esc(D.q)}”.</p>`;
  return `${series.size ? `<div class="sec sm">Series</div><div class="dy-series">${[...series].slice(0, 12).map(([s, list]) =>
      `<button class="dy-ser" data-act="series" data-s="${esc(s)}">${cover(list.find(c => coverSrc(c)) || list[0])}<span><b>${esc(s)}</b><small>${plural(list.length, "CD")}</small></span></button>`).join("")}</div>` : ""}
    ${cds.length ? `<div class="sec sm">CDs</div><div class="dy-minis">${cds.map(mini).join("")}</div>` : ""}`;
}
function mini(cd) {
  const drag = { cd_id: cd.id };
  return `<div class="dy-mini${isAdult(cd) ? " adult" : ""}" role="button" tabindex="0" data-kb draggable="true" data-drag='${esc(JSON.stringify(drag))}' title="Click to add it to ${esc(shortDay(D.day))}, or drag it onto a day" data-act="mini" data-cd="${cd.id}">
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
  // one card per CD: its diary entry (if any) and what was played of it this day
  const cards = new Map();
  for (const s of x.sessions || []) for (const [it, i] of cdItems(s)) {
    const k = it.cd_id || `gone-${s.uid}-${i}`;
    if (!cards.has(k)) cards.set(k, { cd_id: it.cd_id, entry: { s, it, i } });
  }
  for (const c of x.cds || []) if (!cards.has(c.cd_id)) cards.set(c.cd_id, { cd_id: c.cd_id, entry: null });
  for (const id of fin) if (!cards.has(id)) cards.set(id, { cd_id: id, entry: null });
  const total = (x.cds || []).reduce((a, c) => a + (c.heard_s || 0), 0);
  const words = (x.learning || []).filter(l => l.kind === "words").reduce((a, l) => a + l.words.length, 0);
  const facts = [total ? `<b>${heardFor(total)}</b> listened` : "", cards.size ? plural(cards.size, "CD") : "",
                 fin.size ? `<span class="dy-ok">${fin.size} finished</span>` : "", words ? plural(words, "word") + " mined" : ""].filter(Boolean);

  const cardHTML = [...cards.values()].map(k => {
    const cd = k.cd_id ? cdById(k.cd_id) : null, p = plays.get(k.cd_id) || {}, e = k.entry;
    const done = fin.has(k.cd_id), L = (cd && cd.listen) || {};
    const line = heardLine(p, done);
    const when = p.from ? (p.to && p.to !== p.from ? `${p.from}–${p.to}` : p.from) : "";
    const status = done ? `<span class="dy-pill ok">✓ Finished today</span>`
      : L.status === "finished" ? `<span class="dy-pill">Finished before</span>`
      : L.total ? `<span class="dy-pill prog">${L.heard}/${L.total} tracks overall</span>` : "";
    const name = e && e.it.kind === "track" ? esc(e.it.title || fileName(e.it.track)) : titleOf(cd, e && e.it.title);
    const meta = [when, p.heard_s ? heardFor(p.heard_s) : ""].filter(Boolean).join(" · ");
    const foot = e
      ? `<button class="dy-lc-entry" data-act="open-entry" data-uid="${e.s.uid}" data-i="${e.i}">✎ Diary entry${e.s.end_day && e.s.end_day !== e.s.day ? ` · ${esc(range(e.s))}` : ""}${e.it.stars ? ` <span class="dy-st">${"★".repeat(e.it.stars)}</span>` : ""}${(e.it.notes || "").trim() ? `<span class="dy-lc-note">“${esc(e.it.notes.trim().split("\n")[0].slice(0, 80))}”</span>` : ""}<span class="dy-chev">›</span></button>`
      : k.cd_id ? `<button class="btn ghost sm" data-act="start-entry" data-cd="${k.cd_id}" data-heard="1">+ Write an entry</button>` : "";
    return `<article class="dy-lc${isAdult(cd) ? " adult" : ""}" ${k.cd_id && !e ? `draggable="true" data-drag='${esc(JSON.stringify({ cd_id: k.cd_id, heard: true }))}'` : ""}>
      <div class="dy-lc-head">${cover(cd, "dy-cv dy-lc-cv")}
        <div class="dy-lc-t"><b>${name}</b>
          ${meta || status ? `<div class="dy-lc-meta">${meta ? `<span>${esc(meta)}</span>` : ""}${status}</div>` : ""}
          ${line ? `<div class="dy-lc-line">${esc(line)}</div>` : ""}</div></div>
      ${trackRows(p)}
      <div class="dy-lc-foot">${foot}</div></article>`;
  }).join("");
  const learn = (x.learning || []).map(l => { const cd = cdById(l.cd_id);
    return `<div class="dy-chip dy-learn${isAdult(cd) ? " adult" : ""}" title="${esc((l.words || []).join("、"))}"><span class="dy-lic">📖</span>
      <span class="dy-chip-t">${l.kind === "words" ? plural(l.words.length, "word") + " mined" : "Pre-study deck · " + plural(l.cards, "card")}${cd ? ` · ${titleOf(cd)}` : ""}</span></div>`; }).join("");
  return `<div class="dy-day-head"><div><h3>${esc(longDay(D.day))}</h3></div></div>
    ${facts.length ? `<div class="dy-day-facts">${facts.join("<span>·</span>")}</div>` : ""}
    ${cardHTML ? `<div class="dy-lcs">${cardHTML}</div>` : ""}
    ${learn ? `<div class="sec sm">Learning</div><div class="dy-tray">${learn}</div>` : ""}
    ${!cardHTML && !learn ? `<p class="hint">Nothing on this day yet. Find a CD in the search above and click it to add it here.</p>` : ""}`;
}
function rerenderDay() { const box = $("#dyDay", root); if (box) box.innerHTML = dayPanel(); }

// ---------------------------------------------------------------- entries
function findSession(u) {
  for (const x of Object.values(D.days)) { const s = (x.sessions || []).find(s => s.uid === u); if (s) return s; }
  return D.entry && D.entry.s && D.entry.s.uid === u ? D.entry.s : null;
}
// items dragged in from the day's own plays are real listens; the flag rides in data so it survives a reload
function hydrate() {
  for (const x of Object.values(D.days)) for (const s of x.sessions || [])
    for (const it of s.items) it.heard = !!(it.data && it.data.heard_day && it.data.heard_day === s.day);
}
async function save(s, { reload = true } = {}) {
  clearTimeout(D.saving[s.uid]);
  delete D.saving[s.uid];
  try {
    const r = await api("/api/diary/session", { method: "POST", body: { session: s } });
    Object.assign(s, { updated_at: r.session.updated_at, end_day: r.session.end_day });
    r.session.items.forEach((it, i) => { if (s.items[i]) s.items[i].listened = it.listened; });
    if (reload) {
      await loadCalendar(!D.entry);
      document.dispatchEvent(new CustomEvent("otome:diary", { detail: { cds: s.items.map(i => i.cd_id).filter(Boolean) } }));
    }
    return s;
  } catch (e) { toast(e.message, true); }
}
function saveSoon(s) { clearTimeout(D.saving[s.uid]); D.saving[s.uid] = setTimeout(() => save(s, { reload: false }), 700); }
async function startEntry(cdId, day, heard = false) {
  const cd = cdById(cdId);
  const it = { uid: uid(), kind: "cd", cd_id: cdId, title: cd ? cd.title : "", stars: cd && cd.rating ? cd.rating : null,
               notes: "", listened: false, data: heard ? { heard_day: day } : {} };
  const s = { uid: uid(), day, end_day: null, time: "", notes: "", items: [it] };
  const saved = await save(s, { reload: false });
  if (!saved) return;
  D.day = day;
  await loadCalendar(false);
  openEntry(s.uid, 0, s);
}
function openEntry(u, i = 0, s = null) {
  s = s || findSession(u);
  if (!s) return toast("That entry isn't here any more.", true);
  D.entry = { uid: u, i: +i, s };
  renderEntry();
}
function closeEntry() { D.entry = null; loadCalendar(); }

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
  if (!raw) return;
  const drag = JSON.parse(raw), day = z.dataset.d;
  const have = (D.days[day] && D.days[day].sessions || []).find(s => cdItems(s).some(([it]) => it.cd_id === drag.cd_id));
  if (have) return openEntry(have.uid, cdItems(have).find(([it]) => it.cd_id === drag.cd_id)[1], have);
  startEntry(drag.cd_id, day, !!drag.heard && day === D.day);
}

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
  if (a === "cover") {
    e.stopPropagation();
    D.day = el.dataset.d;
    if (el.dataset.entry) { const s = findSession(el.dataset.entry); return openEntry(el.dataset.entry, cdItems(s).find(([it]) => it.cd_id === +el.dataset.cd)[1], s); }
    return startEntry(+el.dataset.cd, el.dataset.d, true);
  }
  if (a === "day") {
    const d = el.dataset.d, same = D.range && d >= D.range[0] && d <= D.range[1] && (D.mode === "week" || parse(d).getMonth() === parse(D.day).getMonth());
    D.day = d;
    if (!same) return loadCalendar();
    $$(".dy-cell", root).forEach(c => c.classList.toggle("sel", c.dataset.d === d));
    return rerenderDay();
  }
  if (a === "series") { D.series = el.dataset.s; $("#dyFound", root).innerHTML = foundHTML(); return; }
  if (a === "series-back") { D.series = null; $("#dyFound", root).innerHTML = foundHTML(); return; }
  if (a === "mini") return startEntry(+el.dataset.cd, D.day);
  if (a === "start-entry") return startEntry(+el.dataset.cd, D.day, el.dataset.heard === "1");
  if (a === "open-entry") return openEntry(el.dataset.uid, +el.dataset.i);
  return entryClick(el, a);
}
function onInput(e) {
  if (e.target.id === "dyFind") { D.q = e.target.value; D.series = null; $("#dyFound", root).innerHTML = foundHTML(); return; }
  const f = e.target.dataset.f;
  if (!f || !D.entry) return;
  const s = D.entry.s, it = s.items[D.entry.i];
  if (f === "notes") { it.notes = e.target.value; saveSoon(s); }
  if (f === "lnotes") {
    clearTimeout(D.lnTimer);
    D.lnTimer = setTimeout(() => api("/api/diary/cd-notes", { method: "POST", body: { cd_id: it.cd_id, notes: e.target.value } })
      .then(() => { const n = $("#dyLnSaved", root); if (n) n.textContent = "Saved"; }).catch(err => toast(err.message, true)), 700);
  }
}
async function onChange(e) {
  if (e.target.id === "dyBlur") {
    D.r18 = e.target.checked;
    store.set("otome.diaryBlur", D.r18);
    root.classList.toggle("r18", D.r18);
    $$(".shown", root).forEach(x => x.classList.remove("shown"));
    return;
  }
  return entryChange(e);
}

// ---------------------------------------------------------------- a CD's diary page
const STATUS = { finished: ["Finished", "ok"], progress: ["In progress", "prog"], unheard: ["Not heard yet", ""] };
async function renderEntry() {
  const body = $("#dyBody", root), E = D.entry;
  if (!body || !E) return;
  const s = E.s, it = s.items[E.i] || s.items[0], cd = it.cd_id ? cdById(it.cd_id) : null;
  const listen = (cd && cd.listen) || { status: "unheard" };
  const [stLabel, stCls] = STATUS[listen.status] || STATUS.unheard;
  const scales = (it.data && it.data.scales) || {};
  const series = cd && cd.series ? cd.series.split("›").map(x => x.trim()) : [];
  const cast = cd ? (cd.voice_actors || []).slice(0, 4).map(v => `${v.character ? esc(v.character) + " — " : ""}${esc(v.name_en || v.name)}`).join(" · ") : "";
  body.innerHTML = `<div class="dy-page${isAdult(cd) ? " adult" : ""}">
    <button class="link-btn dy-back" data-act="back">← Diary</button>
    <div class="dy-hero">${cover(cd, "dy-hcv")}
      <div class="dy-hero-t">
        ${series.length ? `<div class="dy-crumbs">${series.map(esc).join(" <span>›</span> ")}</div>` : ""}
        <h2>${it.kind === "track" ? esc(it.title || fileName(it.track)) : titleOf(cd, it.title)}</h2>
        <div class="dy-pills">${cd && cd.owned ? `<span class="pill ok">✓ Owned</span>` : ""}${isAdult(cd) ? `<span class="pill">R18</span>` : ""}
          ${cd && cd.release_date ? `<span class="muted sm">${esc(fmtDate(cd.release_date))}</span>` : ""}${cd && cd.runtime ? `<span class="muted sm"> · ${esc(cd.runtime)}</span>` : ""}</div>
        ${cast ? `<div class="dy-cast">${cast}</div>` : ""}
        ${cd ? `<button class="btn ghost sm" data-act="open-cd">Open in library</button>` : ""}
      </div></div>
    <div class="dy-cols">
      <section class="dy-panel dy-mine">
        <h3>My diary</h3>
        <div class="dy-status"><b class="${stCls}">${stLabel}</b>
          ${cd ? `<select data-f="status" aria-label="Listening status"><option value="auto" ${!listen.override ? "selected" : ""}>Auto (from what I've played)</option>
            <option value="finished" ${listen.override === "finished" ? "selected" : ""}>Mark finished</option><option value="unheard" ${listen.override === "unheard" ? "selected" : ""}>Mark unheard</option></select>` : ""}</div>
        <div class="dy-dates"><label>From<input type="date" data-f="day" value="${s.day}"></label>
          <label>To<input type="date" data-f="end" value="${s.end_day || s.day}" min="${s.day}"></label></div>
        <div class="dy-rate">${cd ? `<button class="dy-heart${cd.favorite ? " on" : ""}" data-act="fav" aria-pressed="${!!cd.favorite}" aria-label="Favourite">${cd.favorite ? "♥" : "♡"}</button>` : ""}
          ${stars(it.stars, "star", "Rating")}</div>
        <div class="dy-scales">${SCALES.map(([k, label, ico]) => `<div class="dy-scale"><span>${label}</span><span class="dy-ico" role="group" aria-label="${label}">${[1, 2, 3, 4, 5].map(n =>
          `<button data-act="scale" data-k="${k}" data-v="${n}" class="${n <= (scales[k] || 0) ? "on" : ""}" aria-label="${label} ${n} of 5">${ico}</button>`).join("")}</span></div>`).join("")}</div>
        ${cd ? (it.heard ? `<p class="muted sm">✓ played in the app on ${esc(shortDay(s.day))}</p>`
          : `<label class="m-check sm"><input type="checkbox" data-f="listened" ${it.listened ? "checked" : ""}> Count as listened (dated ${esc(shortDay(s.end_day || s.day))})</label>`) : ""}
        <label class="dy-lbl">Notes</label>
        <textarea data-f="notes" rows="5" placeholder="My thoughts…">${esc(it.notes || "")}</textarea>
        <div id="dyOther"></div>
        <div class="dy-page-foot"><button class="link-btn" data-act="relisten">+ New entry (relisten)</button>
          <button class="link-btn danger" data-act="del-entry">Delete entry</button></div>
      </section>
      <div class="dy-right">
        <section class="dy-panel"><h3>📖 Learning</h3><div id="dyLearn"><p class="hint">Loading…</p></div></section>
        <section class="dy-panel"><h3>Parts</h3><div id="dyParts"><p class="hint">Loading…</p></div></section>
      </div>
    </div></div>`;
  if (document.activeElement === document.body) $(".dy-back", body)?.focus({ preventScroll: true });
  if (cd) { fillLearning(cd); fillParts(cd); }
  else { $("#dyLearn", body).innerHTML = $("#dyParts", body).innerHTML = `<p class="hint">This CD isn't in your library any more.</p>`; }
}
async function fillLearning(cd) {
  let r;
  try { r = await api(`/api/diary/cd/${cd.id}`); } catch (e) { $("#dyLearn", root).innerHTML = `<p class="err">${esc(e.message)}</p>`; return; }
  const box = $("#dyLearn", root), other = $("#dyOther", root);
  if (!box || !D.entry) return;
  box.innerHTML = `${r.words.length ? `<p class="muted sm">${plural(r.words.length, "new word")} mined from this CD</p>
      <div class="dy-words">${r.words.slice(0, 120).map(w => `<span title="${esc(w.day || "")}${w.track ? " · " + esc(fileName(w.track)) : ""}">${esc(w.word)}</span>`).join("")}</div>`
      : `<p class="hint">No words mined from this CD yet. Mine them in 📖 Learning or the Player's word picker.</p>`}
    ${r.decks.length ? `<p class="muted sm">${r.decks.map(d => `Pre-study deck · ${plural(d.data.cards || 0, "card")}`).join(" · ")}</p>` : ""}
    <label class="dy-lbl">Learning notes <span class="muted sm" id="dyLnSaved"></span></label>
    <textarea data-f="lnotes" rows="4" placeholder="Grammar, phrases, things to look up…">${esc(r.learning_notes || "")}</textarea>`;
  const others = r.entries.filter(x => x.session !== D.entry.uid && x.kind === "cd");
  if (other && others.length) other.innerHTML = `<label class="dy-lbl">Other entries for this CD</label><div class="dy-others">${others.map(x =>
    `<button class="link-btn" data-act="open-other" data-uid="${x.session}">${esc(range({ day: x.day, end_day: x.end_day }))}${x.stars ? ` <span class="dy-st">${"★".repeat(x.stars)}</span>` : ""}</button>`).join("")}</div>`;
}
async function fillParts(cd) {
  const box = () => $("#dyParts", root);
  let tracks = [];
  if (cd.audio_dir) { try { tracks = (await api(`/api/cds/${cd.id}/audio`)).tracks || []; } catch { tracks = []; } }
  if (!box() || !D.entry) return;
  if (tracks.length) {
    box().innerHTML = `<ol class="dy-parts">${tracks.map(t => { const l = t.listen || {};
      return `<li class="${l.extra ? "extra" : ""}"><span>${esc(t.title || fileName(t.path))}</span><span class="muted sm">${l.played ? `<span class="dy-ok">✓</span>` : l.part ? Math.round(l.part * 100) + "%" : ""}${t.length ? " " + Math.floor(t.length / 60) + ":" + String(Math.round(t.length % 60)).padStart(2, "0") : ""}</span></li>`; }).join("")}</ol>`;
  } else if ((cd.tracks || []).length) {
    box().innerHTML = `<ol class="dy-parts">${cd.tracks.map(t => `<li><span>${esc(t.title)}</span><span class="muted sm">${esc(t.duration || "")}</span></li>`).join("")}</ol>`;
  } else box().innerHTML = `<p class="hint">No tracklist yet.</p>`;
}
async function entryClick(el, a) {
  const E = D.entry;
  if (!E) return;
  const s = E.s, it = s.items[E.i], cd = it.cd_id ? cdById(it.cd_id) : null;
  if (a === "back") return closeEntry();
  if (a === "open-cd" && cd) return openDetail(cd.id);
  if (a === "open-other") return openByUid(el.dataset.uid, it.cd_id);
  if (a === "star") { const v = +el.dataset.v; it.stars = it.stars === v ? null : v; renderEntry(); return save(s); }
  if (a === "scale") {
    const k = el.dataset.k, v = +el.dataset.v, sc = Object.assign({}, (it.data && it.data.scales) || {});
    sc[k] = sc[k] === v ? 0 : v;
    it.data = Object.assign({}, it.data || {}, { scales: sc });
    renderEntry();
    return save(s, { reload: false });
  }
  if (a === "fav" && cd) {
    try { await api(`/api/cds/${cd.id}`, { method: "PATCH", body: { favorite: !cd.favorite } }); cd.favorite = !cd.favorite; }
    catch (err) { return toast(err.message, true); }
    document.dispatchEvent(new CustomEvent("otome:diary", { detail: { cds: [cd.id] } }));
    return renderEntry();
  }
  if (a === "relisten" && cd) return startEntry(cd.id, today());
  if (a === "del-entry") {
    if (!await ask("Delete this diary entry and what you wrote in it? A listen it counted is taken back.", "Delete", true)) return;
    // a session holding only this CD goes; from an older multi-CD session just this CD leaves
    if (s.items.length > 1) { s.items.splice(E.i, 1); await save(s); }
    else { try { await api("/api/diary/session/delete", { method: "POST", body: { uid: s.uid } }); } catch (err) { return toast(err.message, true); } }
    toast("Entry deleted");
    document.dispatchEvent(new CustomEvent("otome:diary", { detail: { cds: [it.cd_id] } }));
    return closeEntry();
  }
}
async function entryChange(e) {
  const E = D.entry, f = e.target.dataset.f;
  if (!E || !f) return;
  const s = E.s, it = s.items[E.i];
  if (f === "listened") { it.listened = e.target.checked; await save(s); return renderEntry(); }
  if (f === "day" && e.target.value) {
    const len = s.end_day ? (parse(s.end_day) - parse(s.day)) / 864e5 : 0;
    s.day = e.target.value;
    s.end_day = len ? addDays(s.day, len) : null;        // moving From keeps the entry's length
    for (const x of s.items) if (x.heard) x.listened = false;
    D.day = s.day;
    await save(s);
    return renderEntry();
  }
  if (f === "end" && e.target.value) {
    s.end_day = e.target.value > s.day ? e.target.value : null;
    await save(s);
    return renderEntry();
  }
  if (f === "status" && it.cd_id) {
    let r;
    try { r = await api("/api/listening/status", { method: "POST", body: { ids: [it.cd_id], status: e.target.value } }); }
    catch (err) { return toast(err.message, true); }
    const cd = cdById(it.cd_id);
    if (cd && r.listen[it.cd_id]) cd.listen = r.listen[it.cd_id];
    document.dispatchEvent(new CustomEvent("otome:diary", { detail: { cds: [it.cd_id] } }));
    return renderEntry();
  }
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
      <div class="lrn-card dy-card"><h3>Voices you heard most</h3>${bars(voiceRows.map(([k, n]) => [k, n, `<a role="link" tabindex="0" data-kb data-voice="${esc(k)}">${esc(k)}</a>`]))}</div>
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


// an entry that may be outside the loaded month (another entry for the same CD, or from the CD panel)
async function openByUid(u, cdId) {
  let s = findSession(u);
  if (!s) {
    try { s = (await api(`/api/diary/session?uid=${encodeURIComponent(u)}`)).session; } catch (err) { return toast(err.message, true); }
    if (!s || s.deleted) return toast("That entry isn't here any more.", true);
    for (const x of s.items) x.heard = !!(x.data && x.data.heard_day === s.day);
  }
  const hit = cdItems(s).find(([x]) => x.cd_id === cdId);
  D.day = s.day;
  openEntry(s.uid, hit ? hit[1] : 0, s);
}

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
// a listen recorded by the Player shows on today's cell next time the tab is opened
document.addEventListener("otome:listen", () => { if (!root.hidden && D.tab === "calendar" && !D.entry) loadCalendar(); });

views.diary = {
  async show(opts = {}) {
    if (!D.built) build();
    if (opts.entry || opts.addCd) { D.tab = "calendar"; $$("[data-dtab]", root).forEach(b => b.classList.toggle("on", b.dataset.dtab === "calendar")); }
    if (opts.entry) return openByUid(opts.entry, opts.cd);
    if (opts.addCd) { D.day = today(); await loadCalendar(false); return startEntry(opts.addCd, today()); }
    if (opts.day) { D.day = opts.day; D.tab = "calendar"; D.entry = null; }
    setTab(D.tab);
  },
};
})();
