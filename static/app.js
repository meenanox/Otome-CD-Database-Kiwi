/* Otome CD Collection — front end (no build step, no framework). */
(() => {
"use strict";

const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const NOTE_SVG = `<svg class="ph" viewBox="0 0 24 24"><path fill="currentColor" d="M9 3v10.6A3.5 3.5 0 1 0 11 17V7h8v6.6A3.5 3.5 0 1 0 21 17V3z"/></svg>`;
const MONTHS = ["Jan","Feb","Mar","Apr","May","Jun","Jul","Aug","Sep","Oct","Nov","Dec"];

const state = {
  cds: [], stats: { total: 0, owned: 0 }, view: "grid", sources: [],
  f: { q: "", sort: "title", group: "", label: "", series: "", va: "", type: "", owned: "" },
};

// ------------------------------------------------------------ utils
async function api(path, opts = {}) {
  const init = { method: opts.method || "GET", headers: {} };
  if (opts.body !== undefined) { init.body = JSON.stringify(opts.body); init.headers["Content-Type"] = "application/json"; }
  const ctl = new AbortController();
  const limit = opts.timeout || 180000;
  const timer = setTimeout(() => ctl.abort(), limit);
  init.signal = ctl.signal;
  let r;
  try { r = await fetch(path, init); }
  catch (e) {
    throw new Error(e.name === "AbortError" ? `No answer after ${Math.round(limit / 1000)} s — the site may be down or very slow. Try again, or pick a single source.` :
      "Can't reach the app — is run.bat still open?");
  } finally { clearTimeout(timer); }
  let data = null;
  try { data = await r.json(); } catch { /* empty */ }
  if (!r.ok) throw new Error((data && data.error) || `Request failed (${r.status})`);
  return data;
}
function toast(msg, bad = false) {
  const t = document.createElement("div");
  t.className = "toast" + (bad ? " bad" : "");
  t.textContent = msg;
  $("#toasts").append(t);
  setTimeout(() => t.remove(), 3800);
}
function fmtDate(d) {
  if (!d) return "—";
  const m = /^(\d{4})(?:-(\d{2}))?(?:-(\d{2}))?/.exec(d);
  if (!m) return d;
  if (!m[2]) return m[1];
  return `${m[3] ? +m[3] + " " : ""}${MONTHS[+m[2] - 1]} ${m[1]}`;
}
// Only covers saved on this PC are shown; anything that failed to download stays blank.
// Only real web addresses become clickable links (never javascript:, data:, file: …).
const safeUrl = u => /^https?:\/\//i.test(String(u || "").trim()) ? String(u).trim() : "";
const coverSrc = cd => cd.cover_path ? `/covers/${encodeURIComponent(cd.cover_path)}` : "";
const altTitle = cd => (cd.title_jp && cd.title_jp !== cd.title) ? cd.title_jp : "";
const vaNames = cd => (cd.voice_actors || []).map(v => v.name).join(", ");
const store = {
  get(k, d) { try { const v = localStorage.getItem(k); return v ? JSON.parse(v) : d; } catch { return d; } },
  set(k, v) { try { localStorage.setItem(k, JSON.stringify(v)); } catch { /* private mode */ } },
};
function sourceName(key) { return (state.sources.find(s => s.key === key) || {}).name || key; }

// ------------------------------------------------------------ data
async function load() {
  const data = await api("/api/cds");
  state.cds = data.cds;
  state.stats = data.stats;
  renderHead();
  renderFacets();
  renderList();
}
function patchLocal(cd) {
  const i = state.cds.findIndex(c => c.id === cd.id);
  if (i >= 0) state.cds[i] = cd; else state.cds.push(cd);
  state.stats = { total: state.cds.length, owned: state.cds.filter(c => c.owned).length };
  renderHead(); renderFacets(); renderList();
}

// ------------------------------------------------------------ header / facets
function renderHead() {
  $("#headStats").innerHTML = `<b>${state.stats.owned}</b> owned · <b>${state.stats.total}</b> in library`;
}
function facetCounts(getter) {
  const m = new Map();
  for (const cd of state.cds) for (const v of getter(cd)) if (v) m.set(v, (m.get(v) || 0) + 1);
  return [...m.entries()].sort((a, b) => a[0].localeCompare(b[0], "ja"));
}
function fillSelect(sel, allLabel, entries, value) {
  sel.innerHTML = `<option value="">${esc(allLabel)}</option>` +
    entries.map(([v, n]) => `<option value="${esc(v)}">${esc(v)} (${n})</option>`).join("");
  sel.value = entries.some(([v]) => v === value) ? value : "";
  sel.classList.toggle("active", !!sel.value);
}
function renderFacets() {
  const f = state.f;
  fillSelect($("#fLabel"), "All labels", facetCounts(c => [c.label]), f.label);
  fillSelect($("#fSeries"), "All series", facetCounts(c => [c.series]), f.series);
  fillSelect($("#fVa"), "All voice actors", facetCounts(c => (c.voice_actors || []).map(v => v.name)), f.va);
  fillSelect($("#fType"), "All types", facetCounts(c => c.tags || []), f.type);
  $("#fOwned").classList.toggle("active", !!f.owned);
}

// ------------------------------------------------------------ filtering
function matches(cd) {
  const f = state.f;
  if (f.label && cd.label !== f.label) return false;
  if (f.series && cd.series !== f.series) return false;
  if (f.va && !(cd.voice_actors || []).some(v => v.name === f.va)) return false;
  if (f.type && !(cd.tags || []).includes(f.type)) return false;
  if (f.owned && String(+cd.owned) !== f.owned) return false;
  if (f.q) {
    const hay = [cd.title, cd.title_jp, cd.title_en, cd.label, cd.series, cd.series_jp, cd.catalog_no, cd.cd_type,
      cd.scenario, cd.illustrator, cd.notes, ...(cd.tags || []),
      ...(cd.voice_actors || []).flatMap(v => [v.name, v.name_jp, v.character])].join(" ").toLowerCase();
    if (!f.q.toLowerCase().split(/\s+/).filter(Boolean).every(w => hay.includes(w))) return false;
  }
  return true;
}
const cmpStr = (a, b) => (a || "").localeCompare(b || "", "en", { numeric: true, sensitivity: "base" });
function sorted(list) {
  const s = state.f.sort, l = [...list];
  const by = {
    "title": (a, b) => cmpStr(a.title, b.title),
    "title-desc": (a, b) => cmpStr(b.title, a.title),
    "release": (a, b) => cmpStr(a.release_date || "9999", b.release_date || "9999") || cmpStr(a.title, b.title),
    "release-desc": (a, b) => cmpStr(b.release_date || "", a.release_date || "") || cmpStr(a.title, b.title),
    "series": (a, b) => cmpStr(a.series || "~", b.series || "~") || ((a.series_order ?? 1e9) - (b.series_order ?? 1e9)) || cmpStr(a.release_date, b.release_date),
    "added": (a, b) => cmpStr(b.added_at, a.added_at),
    "rating": (a, b) => (b.rating || 0) - (a.rating || 0) || cmpStr(a.title, b.title),
  }[s] || ((a, b) => cmpStr(a.title, b.title));
  return l.sort(by);
}
function groupKeys(cd) {
  switch (state.f.group) {
    case "series": return [cd.series || "No series"];
    case "label": return [cd.label || "No label"];
    case "va": return (cd.voice_actors || []).length ? cd.voice_actors.map(v => v.name) : ["Unknown"];
    case "year": return [(cd.release_date || "").slice(0, 4) || "Unknown"];
    case "type": return (cd.tags || []).length ? cd.tags : ["Untagged"];
    default: return [""];
  }
}

// ------------------------------------------------------------ list rendering
function cardHTML(cd) {
  const src = coverSrc(cd);
  return `<article class="card" tabindex="0" data-id="${cd.id}">
    <div class="cover">${src ? `<img loading="lazy" src="${esc(src)}" alt="">` : NOTE_SVG}
      ${cd.owned ? `<span class="owned-dot">✓ Owned</span>` : ""}</div>
    <div class="card-body">
      <h3 class="card-title" title="${esc(cd.title)}">${esc(cd.title)}</h3>
      ${altTitle(cd) ? `<div class="card-jp">${esc(altTitle(cd))}</div>` : ""}
      ${vaNames(cd) ? `<div class="card-va">${esc(vaNames(cd))}</div>` : ""}
      <div class="chips">
        ${cd.label ? `<span class="chip label">${esc(cd.label)}</span>` : ""}
        ${cd.series ? `<span class="chip series">${esc(cd.series)}</span>` : ""}
      </div>
    </div></article>`;
}
function tableHTML(list) {
  return `<table class="table"><thead><tr><th></th><th>Title</th><th>Voice actors</th><th>Label</th><th>Series</th><th>Release</th><th>Owned</th></tr></thead><tbody>
  ${list.map(cd => `<tr data-id="${cd.id}">
    <td>${coverSrc(cd) ? `<img class="thumb" loading="lazy" src="${esc(coverSrc(cd))}" alt="">` : `<div class="thumb"></div>`}</td>
    <td><div class="t">${esc(cd.title)}</div><div class="tj">${esc(altTitle(cd))}</div></td>
    <td class="va">${esc(vaNames(cd))}</td>
    <td>${esc(cd.label || "")}</td><td>${esc(cd.series || "")}</td>
    <td>${esc(fmtDate(cd.release_date))}</td>
    <td>${cd.owned ? "✓" : ""}</td></tr>`).join("")}</tbody></table>`;
}
function renderList() {
  const list = sorted(state.cds.filter(matches));
  const owned = list.filter(c => c.owned).length;
  $("#count").textContent = `${list.length} CD${list.length === 1 ? "" : "s"}`;
  $("#countSub").textContent = `${owned} owned · ${list.length - owned} to find`;
  const out = $("#list");
  if (!state.cds.length) {
    out.innerHTML = `<div class="empty"><h3>Your library is empty</h3>
      <p>Import a whole series from rukoji.com, paste a link, or add a CD by hand.</p>
      <button class="btn primary big" data-act="add">+ Add CD</button></div>`;
    return;
  }
  if (!list.length) {
    out.innerHTML = `<div class="empty"><h3>No CDs match</h3><p>Try clearing a filter.</p>
      <button class="btn" data-act="reset">Reset filters</button></div>`;
    return;
  }
  const render = items => state.view === "grid" ? `<div class="grid">${items.map(cardHTML).join("")}</div>` : tableHTML(items);
  if (!state.f.group) { out.innerHTML = render(list); return; }
  const groups = new Map();
  for (const cd of list) for (const k of groupKeys(cd)) { if (!groups.has(k)) groups.set(k, []); groups.get(k).push(cd); }
  const keys = [...groups.keys()].sort((a, b) => state.f.group === "year" ? cmpStr(b, a) : cmpStr(a, b));
  out.innerHTML = keys.map(k => {
    const items = groups.get(k);
    const jp = state.f.group === "series" ? (items[0].series_jp || "") :
      state.f.group === "va" ? ((items[0].voice_actors || []).find(v => v.name === k)?.name_jp || "") : "";
    return `<div class="group-h"><h3>${esc(k)}</h3>${jp ? `<span class="jp">${esc(jp)}</span>` : ""}<span class="muted">${items.length}</span></div>${render(items)}`;
  }).join("");
}

// ------------------------------------------------------------ detail drawer
let current = null, mode = "original";
async function openDetail(id) {
  current = state.cds.find(c => c.id === id) || await api(`/api/cds/${id}`);
  mode = "original";
  renderDetail();
  $("#detailOv").hidden = false;
  document.body.style.overflow = "hidden";
}
function closeDetail() { $("#detailOv").hidden = true; document.body.style.overflow = ""; current = null; audioEl.pause(); }

function renderDetail() {
  const cd = current, tr = cd.translations || {}, translated = mode === "translate";
  const src = coverSrc(cd);
  const formats = cd.formats || [];
  const fact = (k, v) => v ? `<dt>${k}</dt><dd>${v}</dd>` : "";
  const filterLink = (field, val) => val ? `<a data-filter="${field}" data-val="${esc(val)}">${esc(val)}</a>` : "";
  const subtitle = translated ? (tr.title || cd.title_en || altTitle(cd)) : altTitle(cd);
  const links = [];
  if (safeUrl(cd.source_url)) links.push(`<a href="${esc(safeUrl(cd.source_url))}" target="_blank" rel="noopener noreferrer">${esc(sourceName(cd.source))} entry ↗</a>`);
  for (const l of cd.links || []) if (safeUrl(l.url)) links.push(`<a href="${esc(safeUrl(l.url))}" target="_blank" rel="noopener noreferrer" title="${esc(l.note || "")}">${esc(l.label)} ↗${l.note ? ` <small>(${esc(l.note)})</small>` : ""}</a>`);

  $("#detail").innerHTML = `
  <aside class="d-left">
    <div class="d-cover">${src ? `<img src="${esc(src)}" alt="">` : NOTE_SVG}
      <label class="btn cover-edit">Change cover<input type="file" accept="image/*" hidden data-act="cover"></label></div>
    <div class="badges">
      ${cd.owned ? `<span class="badge owned">✓ Owned</span>` : ""}
      ${cd.cd_type ? `<span class="badge">${esc(cd.cd_type)}</span>` : ""}
      ${cd.source ? `<a class="badge src" href="${esc(safeUrl(cd.source_url) || "#")}" target="_blank" rel="noopener noreferrer">${esc(sourceName(cd.source))}</a>` : `<span class="badge">Manual</span>`}
    </div>
    <div class="collect">
      <span class="lbl">In my collection</span>
      <label class="switch"><input type="checkbox" data-act="owned" ${cd.owned ? "checked" : ""} aria-label="In my collection"><span></span></label>
      <button class="fmt ${formats.includes("CD") ? "on" : ""}" data-fmt="CD">CD</button>
      <button class="fmt ${formats.includes("WEB RIP") ? "on" : ""}" data-fmt="WEB RIP">WEB<br>RIP</button>
    </div>
    <div class="rating">Rating <span class="stars">${[1,2,3,4,5].map(n => `<button data-star="${n}" class="${n <= (cd.rating || 0) ? "on" : ""}" aria-label="${n} star">★</button>`).join("")}</span></div>
    ${links.length ? `<div class="d-links">${links.join("")}</div>` : ""}
    <div class="d-actions">
      ${cd.source_url ? `<button class="btn ghost" data-act="check">Compare with source</button>` : ""}
      <button class="btn ghost" data-act="edit">Edit details</button>
      <button class="btn ghost danger" data-act="delete">Delete</button>
    </div>
  </aside>
  <section class="d-right">
    <button class="d-close" data-act="close" aria-label="Close">×</button>
    <div class="mode">
      <button class="${translated ? "" : "on"}" data-mode="original">Original</button>
      <button class="${translated ? "on" : ""}" data-mode="translate"><span class="globe">🌐</span>Translate</button>
    </div>
    <h2 class="d-title">${esc(cd.title)}</h2>
    ${subtitle ? `<p class="d-sub">${esc(subtitle)}</p>` : ""}
    <dl class="facts">
      ${fact("Release", esc(fmtDate(cd.release_date)))}
      ${fact("Catalogue no.", esc(cd.catalog_no || ""))}
      ${fact("Label", filterLink("label", cd.label))}
      ${fact("Series", filterLink("series", cd.series))}
      ${fact("Tags", (cd.tags || []).map(t => filterLink("type", t)).join(", "))}
      ${fact("Scenario", esc(cd.scenario || ""))}
      ${fact("Illustrator", esc(cd.illustrator || ""))}
      ${fact("Added", esc(fmtDate((cd.added_at || "").slice(0, 10))))}
      ${fact("Updated", esc(fmtDate((cd.updated_at || "").slice(0, 10))))}
      <dt>Notes</dt><dd><textarea class="notes" data-act="notes" rows="1" placeholder="Add a note…">${esc(cd.notes || "")}</textarea></dd>
    </dl>
    ${(cd.voice_actors || []).length ? `<div class="sec">Voice actors</div><div class="vas">${cd.voice_actors.map(v =>
      `<span>${v.character ? `<span class="char">${esc(v.character)} — </span>` : ""}<a data-filter="va" data-val="${esc(v.name)}">${esc(v.name)}</a>${v.name_jp ? ` <span class="jp">/ ${esc(v.name_jp)}</span>` : ""}</span>`).join("")}</div>` : ""}
    ${(cd.tracks || []).length ? `<div class="sec">Tracklist</div><ol class="tracks">${cd.tracks.map((t, i) =>
      `<li>${esc(t.title)}${t.duration ? ` (${esc(t.duration)})` : ""}${translated && tr.tracks && tr.tracks[i] ? `<span class="tr">${esc(tr.tracks[i])}</span>` : ""}</li>`).join("")}</ol>` : ""}
    ${(cd.bonuses || []).length ? `<div class="sec">Bonuses</div><div class="bonus">${cd.bonuses.map(b =>
      `${b.store ? `<h4>${esc(b.store)}</h4>` : ""}<ul>${(b.items || []).map(i => `<li>${esc(i)}</li>`).join("")}</ul>`).join("")}</div>` : ""}
    ${cd.synopsis ? `<div class="sec">Story</div><p class="prose">${esc(translated && tr.synopsis ? tr.synopsis : cd.synopsis)}</p>` : ""}
    ${cd.characters && !translated ? `<div class="sec">Characters</div><p class="prose">${esc(cd.characters)}</p>` : ""}
    <div class="sec">Audio &amp; transcripts</div><div id="audioBox"></div>
  </section>`;
  renderAudio();
  if (aud.cdId !== cd.id) loadAudio(cd.id);
}

// ------------------------------------------------------------ audio + transcription
// The <audio> element lives outside the drawer's HTML and is moved back in after
// every re-render, so rating a CD or toggling a switch doesn't stop playback.
const audioEl = document.createElement("audio");
audioEl.controls = true; audioEl.preload = "metadata"; audioEl.className = "player";
const aud = { cdId: null, data: null, whisper: null, playing: null, lines: [], lineIdx: -1, opts: false, timer: null, follow: true,
  tr: null, trOpen: false, trLines: null, showTr: true };
const fmtClock = s => { if (s == null || !isFinite(s)) return ""; s = Math.floor(s); return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`; };
const jobRunning = j => j && (j.state === "running" || j.state === "queued");

async function loadAudio(cdId, quiet = false) {
  if (aud.cdId !== cdId) {
    Object.assign(aud, { cdId, data: null, playing: null, lines: [], lineIdx: -1 });
    audioEl.pause(); audioEl.removeAttribute("src");
  }
  clearTimeout(aud.timer);
  try {
    const wasRunning = jobRunning(aud.data && aud.data.job);
    const trWasRunning = jobRunning(aud.data && aud.data.tjob);
    const data = await api(`/api/cds/${cdId}/audio`);
    if (aud.cdId !== cdId) return;
    aud.data = data;
    const trFinished = trWasRunning && !jobRunning(data.tjob);
    if (!aud.tr || trFinished) aud.tr = await api("/api/translation");
    if (trFinished) {
      const rs = data.tjob.results, ok = rs.filter(r => r.ok).length, bad = rs.length - ok;
      toast(`Translated ${ok} track${ok === 1 ? "" : "s"}${bad ? ` · ${bad} had problems` : ""}`, !!bad);
      if (aud.playing) showTranscript(aud.playing);
    }
    const finished = wasRunning && !jobRunning(data.job);
    if (!aud.whisper || finished) aud.whisper = await api("/api/whisper", { timeout: 60000 });
    if (finished) {
      const ok = data.job.results.filter(r => r.ok).length, bad = data.job.results.length - ok;
      toast(`Transcribed ${ok} track${ok === 1 ? "" : "s"}${bad ? ` · ${bad} failed` : ""}`, !!bad);
    }
    if (jobRunning(data.job) || jobRunning(data.tjob)) aud.timer = setTimeout(() => current && current.id === cdId && loadAudio(cdId, true), 1500);
    renderAudio();
    if (finished && aud.playing) showTranscript(aud.playing);
  } catch (e) { if (!quiet) toast(e.message, true); renderAudio(); }
  pollWhisperPill();
}

function renderAudio() {
  const box = $("#audioBox");
  if (!box || !current || aud.cdId !== current.id) return;
  const d = aud.data, w = aud.whisper;
  if (!d) { box.innerHTML = `<p class="hint">Loading…</p>`; return; }
  const folder = d.audio_dir;
  const folderRow = `<div class="a-folder">
      ${folder ? `<span class="a-path" title="${esc(folder)}">📁 ${esc(folder)}</span>` : `<span class="hint" style="margin:0">Link the folder with this CD's audio files to play and transcribe them.</span>`}
      <span class="a-btns"><button class="btn" data-aact="pick">${folder ? "Change folder…" : "Choose folder…"}</button>
      ${folder ? `<button class="btn ghost" data-aact="unlink">Unlink</button>` : ""}</span></div>
    <form class="a-paste" data-aact-form="paste"><input name="dir" placeholder="…or paste a folder path, e.g. D:\\Drama CDs\\Honey jam 04">
      <button class="btn ghost">Link</button></form>`;
  if (!folder) { box.innerHTML = folderRow; return; }
  if (d.error) { box.innerHTML = folderRow + `<div class="err">${esc(d.error)}</div>`; return; }

  const tracks = d.tracks || [], job = d.job, running = jobRunning(job), trRunning = jobRunning(d.tjob);
  const missing = tracks.filter(t => !t.transcript && !t.alt_mix);
  const st = w ? w.settings : null, ws = w ? w.status : null;
  const models = ws ? ws.models : [];
  const modelName = key => (models.find(m => m.key === key) || {}).name || key;
  const curModel = models.find(m => m.key === (st && st.model));
  const pct = job && job.total ? Math.round(100 * (job.done + (job.track_progress || 0)) / job.total) : 0;
  const ready = ws && ws.installed;
  const haveModel = models.some(m => m.downloaded), modelOk = curModel && curModel.downloaded;

  const controls = !ws ? "" : !ready ? `<div class="err">faster-whisper isn't installed${ws.error ? ` (${esc(ws.error)})` : ""}. Run <b>install-whisper.bat</b> once, then restart the app.</div>` : `
    <div class="a-bar">
      <label class="field"><span>Model</span><select data-wopt="model" ${running ? "disabled" : ""}>${models.map(m =>
        `<option value="${esc(m.key)}" ${m.key === st.model ? "selected" : ""} ${m.downloaded || m.key === st.model ? "" : "disabled"}>${esc(m.name)}${m.downloaded ? "" : " (not installed)"}</option>`).join("")}</select></label>
      ${running ? `<button class="btn ghost" data-aact="cancel">Stop</button>` :
        `<button class="btn primary" data-aact="missing" ${missing.length && modelOk ? "" : "disabled"}>${missing.length ? `Transcribe ${missing.length} without transcript` : "All tracks have transcripts"}</button>`}
      <button class="btn opts-btn ${aud.opts ? "on" : ""}" data-aact="opts" aria-expanded="${!!aud.opts}">⚙ Options</button>
    </div>
    ${!haveModel ? `<div class="err">No Whisper model is installed yet. Run <b>install-whisper.bat</b> again and pick one, then restart the app.</div>` :
      !modelOk ? `<div class="err">${esc(modelName(st.model))} isn't installed. Pick another model, or add it with <b>install-whisper.bat</b>.</div>` : ""}
    <p class="hint">${esc(curModel ? curModel.note : "")} Runs on ${ws.device === "cuda" ? "your GPU" : "the CPU (slow)"} · Japanese → Japanese.</p>
    ${aud.opts ? optionsHTML(st) : ""}
    ${job ? `<div class="crawl a-job">
      <div class="crawl-h"><b>${running ? (job.state === "queued" ? "Waiting for another transcription to finish…" : `Transcribing with ${esc(modelName(job.model))}`) :
        job.state === "done" ? "Transcription finished" : job.state === "cancelled" ? "Transcription stopped" : "Transcription failed"}</b>
        <span class="muted">${job.done}/${job.total}</span></div>
      ${running ? `<div class="progress"><div style="width:${pct}%"></div></div>` : ""}
      ${job.phase ? `<p class="hint">${esc(job.phase)}</p>` : job.track ? `<p class="hint">Now: ${esc(job.track)} · ${Math.round(100 * (job.track_progress || 0))}%</p>` : ""}
      ${!running && job.results.length ? `<p class="hint">${job.results.filter(r => r.ok).map(r => `${esc(r.path)}: ${r.segments} lines in ${r.seconds} s`).join("<br>")}</p>` : ""}
      ${job.error ? `<p class="err">${esc(job.error)}</p>` : ""}
      ${job.results.filter(r => !r.ok).map(r => `<p class="err">${esc(r.path)}: ${esc(r.error)}</p>`).join("")}
    </div>` : ""}`;

  const rows = tracks.map(t => {
    const isPlaying = aud.playing === t.path, busyHere = running && job.track === t.path;
    const chip = t.transcript ? `<span class="pill ready" title="${esc(t.transcript)}">Transcript</span>` :
      t.alt_mix ? `<span class="pill planned" title="The other mix of this track is the one transcribed (Options → Prefer the no-SFX mix)">${t.nosfx ? "No-SFX copy" : "SFX copy"}</span>` :
      `<span class="pill missing">No transcript</span>`;
    return `<li class="${isPlaying ? "on" : ""}">
      <button class="a-play" data-aact="play" data-path="${esc(t.path)}" aria-label="Play ${esc(t.name)}">${isPlaying && !audioEl.paused ? "❚❚" : "▶"}</button>
      <span class="a-name" title="${esc(t.path)}">${t.folder ? `<small>${esc(t.folder)}\\</small>` : ""}${esc(t.name)}</span>
      ${busyHere ? `<span class="pill planned">${Math.round(100 * (job.track_progress || 0))}%</span>` : chip}
      ${ready && modelOk && !running ? `<button class="link-btn" data-aact="one" data-path="${esc(t.path)}">${t.transcript ? "Redo" : "Transcribe"}</button>` : ""}
      ${t.translation ? `<span class="pill ready" title="${esc(t.translation)}">EN</span>` : ""}
      ${t.transcript && !t.alt_mix && !trRunning ? `<button class="link-btn" data-aact="tone" data-path="${esc(t.path)}">${t.translation ? "Re-translate" : "Translate"}</button>` : ""}
    </li>`;
  }).join("");

  box.innerHTML = folderRow + controls + translationHTML(tracks) +
    (tracks.length ? `<ol class="a-tracks">${rows}</ol>` : `<p class="hint">No audio files found in this folder.</p>`) +
    `<div id="playerSlot"></div><div class="a-lines" id="aLines"></div>`;
  if (aud.playing) {
    $("#playerSlot").append(audioEl);
    renderLines();
  }
}

function translationHTML(tracks) {
  const s = aud.tr && aud.tr.settings;
  if (!s) return "";
  const job = aud.data.tjob, running = jobRunning(job);
  const todo = tracks.filter(t => t.transcript && !t.alt_mix && !t.translation);
  const configured = !!s.model;
  const pct = job && job.total ? Math.round(100 * (job.done + (job.track_progress || 0)) / job.total) : 0;
  const fld = (k, label, type = "text", ph = "") => `<label class="field"><span>${label}</span>
    <input type="${type}" data-lopt="${k}" value="${type === "password" ? "" : esc(s[k] ?? "")}" placeholder="${esc(ph)}"></label>`;
  const urls = aud.tr.default_urls || {};
  const panel = aud.trOpen ? `<div class="a-tr-set">
      <label class="field"><span>Provider</span><select data-lopt="provider">${Object.entries(aud.tr.providers).map(([k, n]) =>
        `<option value="${esc(k)}" ${k === s.provider ? "selected" : ""}>${esc(n)}</option>`).join("")}</select></label>
      ${fld("base_url", "Base URL", "text", urls[s.provider] || "")}
      ${fld("model", "Model", "text", "e.g. anthropic/claude-sonnet-4.5, qwen3:14b, gemini-2.5-flash")}
      ${fld("api_key", "API key", "password", s.has_api_key ? "saved - leave blank to keep" : "none (fine for a local server)")}
      ${fld("target_language", "Translate into")}
      <label class="field"><span>Glossary (one rule per line, 日本語=English)</span>
        <textarea data-lopt="glossary" rows="4">${esc(s.glossary || "")}</textarea></label>
      <p class="hint">Settings (including the key) are saved in <b>data\\llm.json</b> on this PC. Transcript text, the story and character names are sent to the provider you choose.</p>
    </div>` : "";
  return `<div class="a-tr">
    <div class="a-bar">
      ${running ? `<button class="btn ghost" data-aact="tcancel">Stop translating</button>` :
        `<button class="btn primary" data-aact="tmissing" ${todo.length && configured ? "" : "disabled"}>${todo.length ? `Translate ${todo.length} track${todo.length === 1 ? "" : "s"} to ${esc(s.target_language)}` : "Nothing to translate"}</button>`}
      <button class="btn opts-btn ${aud.trOpen ? "on" : ""}" data-aact="tset" aria-expanded="${!!aud.trOpen}">⚙ Translation settings</button>
    </div>
    ${!configured ? `<p class="hint">Pick a provider and model in Translation settings to translate transcripts with an LLM.</p>` : ""}
    ${panel}
    ${job ? `<div class="crawl a-job">
      <div class="crawl-h"><b>${running ? (job.state === "queued" ? "Waiting for another translation…" : `Translating with ${esc(job.model)}`) :
        job.state === "done" ? "Translation finished" : job.state === "cancelled" ? "Translation stopped" : "Translation failed"}</b>
        <span class="muted">${job.done}/${job.total}</span></div>
      ${running ? `<div class="progress"><div style="width:${pct}%"></div></div>` : ""}
      ${job.track ? `<p class="hint">Now: ${esc(job.track)} · ${Math.round(100 * (job.track_progress || 0))}%</p>` : ""}
      ${job.error ? `<p class="err">${esc(job.error)}</p>` : ""}
      ${job.results.filter(r => r.error).map(r => `<p class="err">${esc(r.path)}: ${esc(r.error)}</p>`).join("")}
    </div>` : ""}
  </div>`;
}

function optionsHTML(st) {
  const chk = (k, label, note) => `<label class="a-opt"><input type="checkbox" data-wopt="${k}" ${st[k] ? "checked" : ""}>
    <span><b>${label}</b><small>${note}</small></span></label>`;
  const anim = aud.optsAnim; aud.optsAnim = false;   // slide in only when just opened, not on every setting change
  return `<div class="a-scrim" data-aact="opts"></div>
  <aside class="a-opts ${anim ? "slide" : ""}" role="dialog" aria-label="Transcription options">
    <div class="a-opts-h"><b>Transcription options</b><button class="icon-btn" data-aact="opts" aria-label="Close options">✕</button></div>
    ${chk("vad_filter", "Skip silence (VAD filter)", "Cuts pauses, breathing and music before decoding. Fewer made-up lines and less timestamp drift.")}
    ${chk("word_timestamps", "Word-level timestamps", "Aligns every word, so lines start and end on the speech itself. A little slower.")}
    ${chk("condition_on_previous_text", "Condition on previous text", "Uses earlier lines as context. Smoother, but mistakes snowball and timings drift on long tracks. kotoba recommends off.")}
    <label class="a-opt"><span class="a-num"><b>Beam size: ${st.beam_size}</b><input type="range" min="1" max="10" data-wopt="beam_size" value="${st.beam_size}"></span>
      <span><small>Higher can be more accurate but slower. Use 1–3 if output repeats itself. Default 5.</small></span></label>
    <label class="a-opt"><span class="a-num"><b>Batch size</b><input type="number" min="0" max="32" data-wopt="batch_size" value="${st.batch_size}"></span>
      <span><small>8–16 decodes several pieces at once (much faster on a GPU). Needs “Skip silence”. 0 = off.</small></span></label>
    ${chk("hotwords", "Hint names from this CD", "Feeds the Japanese title, series and character names to Whisper so it spells them right.")}
    ${chk("prefer_nosfx", "Prefer the no-SFX mix", "When a track exists with and without sound effects, transcribe the voice-only copy.")}
    ${chk("next_to_audio", "Save .srt next to the audio", "Otherwise transcripts are kept in the app's data\\transcripts folder.")}
  </aside>`;
}

async function showTranscript(path) {
  const t = (aud.data.tracks || []).find(x => x.path === path);
  aud.lines = []; aud.trLines = null; aud.lineIdx = -1;
  if (t && t.transcript) {
    try {
      const r = await api(`/api/cds/${aud.cdId}/transcript?path=${encodeURIComponent(t.transcript)}` +
        (t.translation ? `&translation=${encodeURIComponent(t.translation)}` : ""));
      aud.lines = r.segments; aud.trLines = r.translated || null;
    } catch (e) { toast(e.message, true); }
  }
  if (aud.playing === path) renderLines();
}
function renderLines() {
  const box = $("#aLines");
  if (!box) return;
  const t = (aud.data.tracks || []).find(x => x.path === aud.playing);
  if (!t) { box.innerHTML = ""; return; }
  const tl = aud.showTr && aud.trLines;
  const toggle = aud.trLines ? `<label class="a-trtoggle"><input type="checkbox" data-atoggle="tr" ${aud.showTr ? "checked" : ""}> Show translation</label>` : "";
  box.innerHTML = toggle + (aud.lines.length ? aud.lines.map((l, i) =>
    `<div class="a-line" data-i="${i}" ${l.start != null ? `data-t="${l.start}"` : ""}><span class="a-ts">${fmtClock(l.start)}</span><span>${esc(l.text)}${tl && tl[i] ? `<span class="a-tl">${esc(tl[i])}</span>` : ""}</span></div>`).join("")
    : `<p class="hint">${t.transcript ? "Loading transcript…" : "No transcript for this track yet."}</p>`);
  aud.lineIdx = -1; syncLine();
}
function syncLine() {
  const t = audioEl.currentTime;
  let i = -1;
  for (let k = 0; k < aud.lines.length; k++) {
    if (aud.lines[k].start == null) continue;
    if (aud.lines[k].start <= t + 0.05) i = k; else break;
  }
  if (i >= 0 && aud.lines[i].end != null && t > aud.lines[i].end + 1.5) i = -1;   // in a gap between lines
  if (i === aud.lineIdx) return;
  aud.lineIdx = i;
  $$("#aLines .a-line.on").forEach(el => el.classList.remove("on"));
  const el = i >= 0 && $(`#aLines .a-line[data-i="${i}"]`);
  if (el) { el.classList.add("on"); if (aud.follow) el.scrollIntoView({ block: "nearest", behavior: "smooth" }); }
}
function renderAudioButtons() {
  $$("#audioBox .a-play").forEach(b => { b.textContent = b.dataset.path === aud.playing && !audioEl.paused ? "❚❚" : "▶"; });
}
audioEl.addEventListener("timeupdate", syncLine);
audioEl.addEventListener("play", renderAudioButtons);
audioEl.addEventListener("pause", renderAudioButtons);
audioEl.addEventListener("ended", () => {   // carry on with the next track
  const list = (aud.data && aud.data.tracks) || [];
  const i = list.findIndex(t => t.path === aud.playing);
  if (i >= 0 && list[i + 1]) playTrack(list[i + 1].path);
});
function playTrack(path) {
  if (aud.playing === path) { audioEl.paused ? audioEl.play() : audioEl.pause(); return; }
  aud.playing = path; aud.lines = [];
  audioEl.src = `/media/${aud.cdId}?path=${encodeURIComponent(path)}`;
  renderAudio();
  audioEl.play().catch(() => toast("Your browser can't play this file type.", true));
  showTranscript(path);
}

async function startTranscribe(paths) {
  try {
    await api(`/api/cds/${aud.cdId}/transcribe`, { method: "POST", body: paths ? { paths } : {} });
    aud.data.job = { state: "queued", results: [] };   // so the finish is noticed
    loadAudio(aud.cdId);
  } catch (e) { toast(e.message, true); }
}
async function startTranslate(paths) {
  try {
    await api(`/api/cds/${aud.cdId}/translate-audio`, { method: "POST", body: paths ? { paths, force: true } : {} });
    aud.data.tjob = { state: "queued", results: [] };   // so the finish is noticed
    loadAudio(aud.cdId);
  } catch (e) { toast(e.message, true); }
}
async function setAudioDir(dir) {
  try {
    const cd = await api(`/api/cds/${current.id}/audio`, { method: "POST", body: { audio_dir: dir } });
    current = cd; patchLocal(cd);
    aud.cdId = null;
    loadAudio(cd.id);
  } catch (e) { toast(e.message, true); }
}

$("#detail").addEventListener("click", async e => {
  const b = e.target.closest("[data-aact]");
  if (b && current) {
    e.preventDefault();
    switch (b.dataset.aact) {
      case "pick": {
        b.disabled = true; b.textContent = "Choose in the window that opened…";
        try {
          const r = await api("/api/pick-folder", { method: "POST", body: { initial: current.audio_dir }, timeout: 600000 });
          if (r.path) return setAudioDir(r.path);
        } catch (err) { toast(err.message, true); }
        return renderAudio();
      }
      case "unlink": if (confirm("Unlink this folder? No audio files or transcripts are deleted.")) setAudioDir(null); return;
      case "missing": return startTranscribe(null);
      case "one": {
        const t = aud.data.tracks.find(x => x.path === b.dataset.path);
        if (t.transcript && !confirm(`Transcribe “${t.name}” again? A new .srt is written next to it (or in the app's transcripts folder).`)) return;
        return startTranscribe([b.dataset.path]);
      }
      case "cancel":
        if (aud.data.job) await api(`/api/transcribe/${aud.data.job.id}/cancel`, { method: "POST", body: {} });
        return loadAudio(aud.cdId);
      case "tmissing": return startTranslate(null);
      case "tone": {
        const t = aud.data.tracks.find(x => x.path === b.dataset.path);
        if (t.translation && !confirm(`Translate “${t.name}” again? The existing translation is replaced.`)) return;
        return startTranslate([b.dataset.path]);
      }
      case "tcancel":
        if (aud.data.tjob) await api(`/api/translate-audio/${aud.data.tjob.id}/cancel`, { method: "POST", body: {} });
        return loadAudio(aud.cdId);
      case "tset": aud.trOpen = !aud.trOpen; return renderAudio();
      case "opts": aud.opts = !aud.opts; aud.optsAnim = aud.opts; return renderAudio();
      case "play": return playTrack(b.dataset.path);
    }
  }
  const line = e.target.closest(".a-line[data-t]");
  if (line) { audioEl.currentTime = +line.dataset.t; audioEl.play(); }
});
$("#detail").addEventListener("submit", e => {
  const f = e.target.closest("[data-aact-form=paste]");
  if (!f) return;
  e.preventDefault();
  const dir = f.dir.value.trim();
  if (dir) setAudioDir(dir);
});
$("#detail").addEventListener("change", async e => {
  if (e.target.dataset.atoggle === "tr") { aud.showTr = e.target.checked; return renderLines(); }
  const lk = e.target.dataset.lopt;
  if (lk) {
    try {
      const body = { [lk]: e.target.value };
      if (lk === "provider") body.base_url = "";   // a URL typed for one provider is wrong for the next
      const r = await api("/api/translation/settings", { method: "POST", body });
      aud.tr.settings = r.settings;
      if (lk === "model" || lk === "provider" || lk === "target_language") return loadAudio(aud.cdId, true);
    } catch (err) { toast(err.message, true); }
    return renderAudio();
  }
  const k = e.target.dataset.wopt;
  if (!k) return;
  const v = e.target.type === "checkbox" ? e.target.checked : e.target.tagName === "SELECT" ? e.target.value : +e.target.value;
  try {
    const r = await api("/api/whisper/settings", { method: "POST", body: { [k]: v } });
    aud.whisper.settings = r.settings;
    if (k === "prefer_nosfx") return loadAudio(aud.cdId);
  } catch (err) { toast(err.message, true); }
  renderAudio();
});

// header badge while any CD is being transcribed
let whisperPillTimer = null;
async function pollWhisperPill() {
  clearTimeout(whisperPillTimer);
  try {
    const { job } = await api("/api/whisper", { timeout: 60000 });
    const pill = $("#whisperPill");
    pill.hidden = !jobRunning(job);
    if (jobRunning(job)) {
      pill.textContent = `Transcribing ${job.done}/${job.total}`;
      pill.title = job.title; pill.dataset.cd = job.cd_id;
      whisperPillTimer = setTimeout(pollWhisperPill, 4000);
    }
  } catch { /* app not reachable; the next action retries */ }
}
$("#whisperPill").addEventListener("click", e => openDetail(+e.currentTarget.dataset.cd));

async function savePatch(patch) {
  try {
    const cd = await api(`/api/cds/${current.id}`, { method: "PATCH", body: patch });
    current = cd; patchLocal(cd); renderDetail();
  } catch (e) { toast(e.message, true); }
}

function readFile(file) {
  return new Promise((res, rej) => { const r = new FileReader(); r.onload = () => res(r.result); r.onerror = rej; r.readAsDataURL(file); });
}

$("#detail").addEventListener("click", async e => {
  const t = e.target.closest("[data-act],[data-mode],[data-fmt],[data-star],[data-filter]");
  if (!t || !current) return;
  if (t.dataset.filter) {
    const key = t.dataset.filter;
    state.f[key] = t.dataset.val;
    saveFilters(); closeDetail(); renderFacets(); renderList();
    return;
  }
  if (t.dataset.fmt) {
    const f = new Set(current.formats || []);
    f.has(t.dataset.fmt) ? f.delete(t.dataset.fmt) : f.add(t.dataset.fmt);
    const patch = { formats: [...f] };
    if (f.size && !current.owned) patch.owned = true;
    return savePatch(patch);
  }
  if (t.dataset.star) {
    const n = +t.dataset.star;
    return savePatch({ rating: n === current.rating ? 0 : n });
  }
  if (t.dataset.mode) {
    mode = t.dataset.mode;
    if (mode === "translate" && !(current.translations || {}).tracks) {
      t.textContent = "Translating…";
      try { current = await api(`/api/cds/${current.id}/translate`, { method: "POST", body: {} }); patchLocal(current); }
      catch (err) { toast(err.message, true); mode = "original"; }
    }
    return renderDetail();
  }
  switch (t.dataset.act) {
    case "close": return closeDetail();
    case "delete":
      if (!confirm(`Delete “${current.title}” from your library?`)) return;
      await api(`/api/cds/${current.id}`, { method: "DELETE" });
      state.cds = state.cds.filter(c => c.id !== current.id);
      state.stats = { total: state.cds.length, owned: state.cds.filter(c => c.owned).length };
      closeDetail(); renderHead(); renderFacets(); renderList(); toast("Deleted");
      return;
    case "edit": { const cd = current; closeDetail(); openAdd("manual", cd); return; }
    case "check": {
      const cd = current; closeDetail(); openAdd("link");
      $("#linkQ").value = cd.source_url;
      return runLink(cd.source_url);
    }
  }
});
$("#detail").addEventListener("change", async e => {
  const t = e.target;
  if (t.dataset.act === "owned") return savePatch({ owned: t.checked });
  if (t.dataset.act === "notes") return savePatch({ notes: t.value });
  if (t.dataset.act === "cover" && t.files[0]) {
    try {
      const cd = await api(`/api/cds/${current.id}/cover`, { method: "POST", body: { cover_data: await readFile(t.files[0]) } });
      current = cd; patchLocal(cd); renderDetail();
    } catch (err) { toast(err.message, true); }
  }
});
$("#detailOv").addEventListener("mousedown", e => { if (e.target.id === "detailOv") closeDetail(); });

// ------------------------------------------------------------ add modal
function openAdd(tab = "series", editCd = null) {
  $("#addOv").hidden = false;
  document.body.style.overflow = "hidden";
  buildManual(editCd);
  switchTab(tab);
  if (tab === "series") setTimeout(() => $("#seriesQ").focus(), 30);
}
function closeAdd() { $("#addOv").hidden = true; document.body.style.overflow = ""; }
function switchTab(tab) {
  $$(".tabs button").forEach(b => b.classList.toggle("on", b.dataset.tab === tab));
  $$("[data-pane]").forEach(p => p.hidden = p.dataset.pane !== tab);
  $("#addTitle").textContent = tab === "manual" && $("#manualForm").dataset.edit ? "Edit CD" : "Add CDs";
}
$(".tabs").addEventListener("click", e => { const b = e.target.closest("button"); if (b) switchTab(b.dataset.tab); });
$("#addOv").addEventListener("mousedown", e => { if (e.target.id === "addOv") closeAdd(); });
$("#addOv").addEventListener("click", e => { if (e.target.closest("[data-close]")) closeAdd(); });

function renderSourcesSelect() {
  $("#srcSel").innerHTML = `<option value="all">All sources</option>` + state.sources.map(s =>
    `<option value="${esc(s.key)}" ${s.status !== "ready" ? "disabled" : ""}>${esc(s.name)}${s.status !== "ready" ? " (soon)" : ""}</option>`).join("");
  $("#sourcesOut").innerHTML = `<table class="src-table"><thead><tr><th>Source</th><th>Status</th><th>Imports</th><th>Notes</th></tr></thead><tbody>
    ${state.sources.map(s => `<tr><td><a href="${esc(s.homepage)}" target="_blank" rel="noopener">${esc(s.name)}</a></td>
      <td><span class="pill ${s.status}">${s.status === "ready" ? "Connected" : "Planned"}</span></td>
      <td>${s.supports.map(x => ({ series: "Series", url: "Links", search: "Search", catalog: "Local catalog" }[x])).filter(Boolean).join(", ") || "—"}</td>
      <td class="muted">${esc(s.description)}${s.supports.includes("crawl") ? `<br><button class="btn" style="margin-top:8px" data-crawl="${esc(s.key)}">Import whole archive…</button>` : ""}</td></tr>`).join("")}</tbody></table>
    <p><button class="btn" data-check>Test connections</button></p><p class="hint" id="checkMsg"></p>
    <div id="catalogBox"></div>
    <div id="crawlBox"></div>
    <p class="hint">Every import is compared with your library first: matching CDs (same source entry, catalogue number or title) are shown as “In library” or “Updates available”, and your ownership, ratings and notes are never overwritten.</p>`;
}

// --- "working…" message with a running seconds counter
function busy(out, text) {
  const started = Date.now();
  out.innerHTML = `<div class="loading">${text} <span class="secs"></span></div>`;
  const tick = setInterval(() => {
    const el = $(".secs", out);
    if (!el) return clearInterval(tick);
    const s = Math.round((Date.now() - started) / 1000);
    if (s >= 3) el.textContent = `(${s} s)`;
  }, 1000);
}

// --- whole-archive crawl
let crawlTimer = null, crawlLastAdded = -1;
function fmtDur(sec) {
  if (!isFinite(sec) || sec <= 0) return "";
  const h = Math.floor(sec / 3600), m = Math.round((sec % 3600) / 60);
  return h ? `${h} h ${m} min` : `${m} min`;
}
function renderCrawl(job) {
  const box = $("#crawlBox"), pill = $("#crawlPill");
  if (!job) { if (box) box.innerHTML = ""; pill.hidden = true; return; }
  const running = job.state === "running";
  const pct = job.total ? Math.round(100 * job.done / job.total) : 0;
  const c = job.counts || {};
  const eta = running && job.done > 3 ? fmtDur((Date.now() / 1000 - job.started) / job.done * (job.total - job.done)) : "";
  pill.hidden = !running;
  pill.textContent = running ? `Archive import ${job.total ? `${job.done}/${job.total}` : "starting…"}` : "";
  if (!box) return;
  box.innerHTML = `<div class="crawl">
    <div class="crawl-h"><b>${running ? "Importing the otomex.net archive" : job.state === "done" ? "Archive import finished" :
      job.state === "cancelled" ? "Archive import stopped" : "Archive import failed"}</b>
      ${running ? `<button class="btn ghost" data-crawl-cancel>Stop</button>` : ""}</div>
    <p class="hint">${esc(job.phase || "")}${job.error ? ` — ${esc(job.error)}` : ""}</p>
    <div class="progress"><div style="width:${pct}%"></div></div>
    <p class="hint">${job.done} of ${job.total || "?"} checked · ${c.added || 0} added · ${c.updated || 0} merged into existing CDs${c.error ? ` · ${c.error} unavailable` : ""}${eta ? ` · about ${eta} left` : ""}</p>
    ${job.current ? `<p class="hint">Now: ${esc(job.current)}</p>` : ""}
    ${(job.errors || []).length && !running ? `<details class="hint"><summary>Pages that couldn't be read</summary>${job.errors.map(e => `<div>${esc(e)}</div>`).join("")}</details>` : ""}
  </div>`;
}
async function pollCrawl() {
  clearTimeout(crawlTimer);
  try {
    const { job } = await api("/api/crawl");
    renderCrawl(job);
    if (job && (job.counts?.added || 0) !== crawlLastAdded) {
      if (crawlLastAdded >= 0 && ((job.counts.added - crawlLastAdded) >= 10 || job.state !== "running")) { crawlLastAdded = job.counts.added; load(); }
      else if (crawlLastAdded < 0) crawlLastAdded = job.counts?.added || 0;
    }
    if (job && job.state === "running") crawlTimer = setTimeout(pollCrawl, 4000);
    else if (job && crawlLastAdded >= 0) load();
  } catch { crawlTimer = setTimeout(pollCrawl, 10000); }
}
$("#sourcesOut").addEventListener("click", async e => {
  const b = e.target.closest("[data-crawl]");
  if (b) {
    if (!confirm("Import every otomex.net CD into your library?\n\n" +
      "With the local catalog built this only downloads covers (minutes). Without it, every page is read from the Wayback Machine (hours). " +
      "It runs in the background, and if it's stopped it picks up where it left off.\n\n" +
      "CDs already in your library are matched and only get missing details filled in. New ones are added as not owned.")) return;
    try { await api("/api/crawl", { method: "POST", body: { source: b.dataset.crawl } }); crawlLastAdded = 0; pollCrawl(); }
    catch (err) { toast(err.message, true); }
  }
  if (e.target.closest("[data-check]")) {
    const msg = $("#checkMsg");
    msg.textContent = "Checking each site…";
    try {
      const { checks } = await api("/api/sources/check", { timeout: 60000 });
      msg.innerHTML = checks.map(c => `<span style="color:${c.ok ? "var(--green)" : "#a33"}">${c.ok ? "✓" : "✕"} ${esc(sourceName(c.key))}</span>
        <span class="muted">${c.ok ? `${(c.ms / 1000).toFixed(1)} s` : esc(c.message)}</span>`).join("<br>");
    } catch (err) { msg.textContent = err.message; }
    return;
  }
  if (e.target.closest("[data-crawl-cancel]")) { await api("/api/crawl/cancel", { method: "POST", body: {} }); setTimeout(pollCrawl, 500); }
});
$("#crawlPill").addEventListener("click", () => openAdd("sources"));

// --- local catalogs (scraped once, searched offline)
let catTimer = null;
function renderCatalogs(data) {
  const box = $("#catalogBox");
  const job = data.job;
  const running = job && job.state === "running";
  const pill = $("#catalogPill");
  pill.hidden = !running;
  if (running) pill.textContent = `Building catalog ${job.total ? `${job.done}/${job.total}` : "…"}`;
  if (!box) return;
  box.innerHTML = `<div class="crawl-h" style="margin-top:18px"><b>Local catalogs</b>${running ? "" :
      `<button class="btn primary" data-cat-build="all">Build all catalogs</button>`}</div>
    <p class="hint">Each site is read once and saved on your PC, so searches and imports from it are instant afterwards. Covers are only downloaded when you import.</p>` +
    data.catalogs.map(c => {
    const s = c.summary;
    const mine = job && job.source === c.source ? job : null;
    const queued = running && (job.queue || []).includes(c.source) && job.source !== c.source;
    const status = s ? `${s.records.toLocaleString()} CDs · ${s.series} series · ${s.with_cover.toLocaleString()} with covers` +
      `${s.with_details ? ` · ${s.with_details.toLocaleString()} with cast details` : ""} · ${s.complete ? "complete" : "partial"}, saved ${fmtDate((s.built || "").slice(0, 10))}`
      : "Not built yet. Building reads the whole site once (it can take a while); after that, searching and importing are instant.";
    const tags = s && s.tags ? Object.entries(s.tags).map(([t, n]) => `${esc(t)} ${n.toLocaleString()}`).join(" · ") : "";
    return `<div class="crawl">
      <div class="crawl-h"><b>${esc(c.name)} — local catalog</b>
        ${mine && running ? `<button class="btn ghost" data-cat-cancel>Stop</button>` : running ? "" :
          `<span><button class="btn" data-cat-build="${esc(c.source)}">${s ? (s.complete ? "Update catalog" : "Resume building") : "Build catalog"}</button>
           ${s && (state.sources.find(x => x.key === c.source) || { supports: [] }).supports.includes("details") ? `<button class="btn ghost" data-cat-details="${esc(c.source)}" title="Reads every CD page for character names, illustrator and official links">Add cast details (slow)</button>` : ""}</span>`}</div>
      <p class="hint">${esc(status)}${queued ? " · queued" : ""}${job && job.results && job.results[c.source] ? ` · last run: ${esc(job.results[c.source])}` : ""}</p>${tags ? `<p class="hint">${tags}</p>` : ""}
      ${mine && running ? `<div class="progress"><div style="width:${mine.total ? Math.round(100 * mine.done / mine.total) : 0}%"></div></div>
        <p class="hint">${esc(mine.phase)} · ${esc(mine.current || "")}</p>` : ""}
      ${mine && mine.state === "error" ? `<p class="err">${esc(mine.error)}</p>` : ""}
      ${mine && mine.state === "cancelled" ? `<p class="hint">Stopped — progress is saved; press Resume to continue.</p>` : ""}
    </div>`;
  }).join("");
}
async function pollCatalogs() {
  clearTimeout(catTimer);
  try {
    const data = await api("/api/catalog", { timeout: 20000 });
    renderCatalogs(data);
    if (data.job && data.job.state === "running") catTimer = setTimeout(pollCatalogs, 3000);
  } catch { catTimer = setTimeout(pollCatalogs, 10000); }
}
$("#sourcesOut").addEventListener("click", async e => {
  const b = e.target.closest("[data-cat-build],[data-cat-details]");
  if (b) {
    const details = !!b.dataset.catDetails;
    if (details && !confirm("Read every archived CD page for character names, illustrators and links?\n\nThis is ~3,000 pages and takes a few hours. It runs in the background and can be stopped and resumed.")) return;
    try {
      await api("/api/catalog/build", { method: "POST", body: { source: b.dataset.catBuild || b.dataset.catDetails, details } });
      pollCatalogs();
    } catch (err) { toast(err.message, true); }
  }
  if (e.target.closest("[data-cat-cancel]")) { await api("/api/catalog/cancel", { method: "POST", body: {} }); setTimeout(pollCatalogs, 800); }
});
$("#catalogPill").addEventListener("click", () => openAdd("sources"));

// --- series search
$("#seriesForm").addEventListener("submit", async e => {
  e.preventDefault();
  const q = $("#seriesQ").value.trim();
  if (!q) return;
  const out = $("#seriesOut");
  const srcKey = $("#srcSel").value;
  busy(out, `Searching ${srcKey === "all" ? "all sources" : esc(sourceName(srcKey))}…`);
  try {
    const res = await api(`/api/search?source=${encodeURIComponent(srcKey)}&q=${encodeURIComponent(q)}`, { timeout: 120000 });
    if (res.preview_id) return renderPreview(out, res);
    const series = res.series || [];
    const rel = res.releases;
    const warn = (res.errors || []).length ? `<p class="hint">⚠ ${esc(res.errors.join(" "))}</p>` : "";
    if (!series.length && !(rel && rel.items.length)) { out.innerHTML = `<div class="err">Nothing found for “${esc(q)}”.</div>${warn}`; return; }
    out.innerHTML = `<div class="s-list">
      ${series.length ? `<h4>Series</h4>` + series.map(s => `<button class="s-item" data-series="${esc(s.id)}" data-src="${esc(s.source)}">
        <span>📚</span><span><div class="nm">${esc(s.name)}</div>${s.name_jp ? `<div class="jp">${esc(s.name_jp)}</div>` : ""}</span>
        <span class="ct">${esc(s.source_name || "")}${s.count ? ` · ${s.count} release${s.count === 1 ? "" : "s"}` : ""} ›</span></button>`).join("") : ""}
      </div>${warn}<div id="looseOut"></div>`;
    if (rel && rel.items.length) {
      const box = $("#looseOut");
      box.innerHTML = `<div class="s-list"><h4>Matching releases</h4></div><div></div>`;
      renderPreview(box.lastElementChild, rel, { banner: `Releases matching “${q}”` });
    }
  } catch (err) { out.innerHTML = `<div class="err">${esc(err.message)}</div>`; }
});
$("#seriesOut").addEventListener("click", async e => {
  const b = e.target.closest("[data-series]");
  if (!b) return;
  const out = $("#seriesOut");
  busy(out, `Fetching every release in the series and comparing with your library…<br><small>Official sites and the archive are read page by page, so this can take a while.</small>`);
  try {
    const res = await api("/api/preview", { method: "POST", body: { source: b.dataset.src, series_id: b.dataset.series }, timeout: 600000 });
    renderPreview(out, res);
  } catch (err) { out.innerHTML = `<div class="err">${esc(err.message)}</div>`; }
});

// --- link lookup
async function runLink(url) {
  const out = $("#linkOut");
  busy(out, "Looking up…");
  try { renderPreview(out, await api("/api/preview", { method: "POST", body: { url }, timeout: 600000 })); }
  catch (err) { out.innerHTML = `<div class="err">${esc(err.message)}</div>`; }
}
$("#linkForm").addEventListener("submit", e => { e.preventDefault(); runLink($("#linkQ").value.trim()); });

// --- preview + import
const STATUS = { new: "New", in_library: "In library", changed: "Updates available" };
function renderPreview(out, p, opts = {}) {
  const items = p.items;
  const isMusic = i => i.record.cd_type === "Music";
  const selectable = i => i.status !== "in_library" && !isMusic(i);
  const title = opts.banner || (p.series ? `Series “${p.series.name}”` : (items.length === 1 ? items[0].record.title : "Results"));
  const music = items.filter(isMusic).length;
  const cnt = st => items.filter(i => i.status === st && !isMusic(i)).length;
  const summary = [cnt("new") && `${cnt("new")} new`, cnt("changed") && `${cnt("changed")} with updates`, cnt("in_library") && `${cnt("in_library")} already in library`,
    music && `${music} music release${music === 1 ? "" : "s"} left unticked`].filter(Boolean).join(" · ");
  out.innerHTML = `
    <div class="banner"><span class="ico">📚</span>
      <span class="what">${esc(title)}<span class="found">${items.length - music} release${items.length - music === 1 ? "" : "s"} found</span></span>
      <button class="btn primary go" data-act="import"></button></div>
    ${summary ? `<p class="hint" style="margin:-4px 4px 10px">${esc(summary)}</p>` : ""}
    <div class="opts">
      <label><input type="checkbox" data-opt="owned"> Mark new imports as owned</label>
      <label><input type="checkbox" data-opt="update" checked> Apply updates to CDs already in library</label>
    </div>
    <div class="progress" hidden><div></div></div>
    <div class="rel-list">${items.map((it, n) => {
      const r = it.record;
      return `<div class="rel ${it.status === "in_library" || isMusic(it) ? "dim" : ""}" data-n="${n}">
        <input type="checkbox" data-key="${esc(it.key)}" ${selectable(it) ? "checked" : ""} aria-label="Select ${esc(r.title)}">
        ${safeUrl(r.cover_url) ? `<img loading="lazy" src="${esc(safeUrl(r.cover_url))}" alt="" onerror="this.style.visibility='hidden'">` : `<div class="noimg"></div>`}
        <div><div class="t">${esc(r.title)}</div>
          <div class="m">${esc([fmtDate(r.release_date), r.label, r.catalog_no, r.cd_type].filter(Boolean).join(" · "))}
          ${(r.voice_actors || []).length ? ` · <span class="va">${esc(r.voice_actors.map(v => v.name).join(", "))}</span>` : ""}
          ${(r.tags || []).length ? ` · ${esc(r.tags.join(", "))}` : ""}</div></div>
        ${it.status === "changed" ? `<button class="st changed" data-diff="${n}" title="${it.cross_source ? `Already in your library from ${esc(sourceName(it.existing_source))}; this adds the missing details` : ""}">${it.cross_source ? "Adds details" : STATUS.changed} ▾</button>` : `<span class="st ${it.status}">${STATUS[it.status]}</span>`}
        ${it.status === "changed" ? `<div class="diff" hidden><table>${it.diff.map(d =>
          `<tr><td>${esc(d.label)}</td><td><span class="ours">${esc(d.ours)}</span> → <span class="theirs">${esc(d.theirs)}</span></td></tr>`).join("")}</table></div>` : ""}
      </div>`;
    }).join("")}</div>`;

  const btn = $("[data-act=import]", out);
  const updateBtn = () => {
    const n = $$("input[data-key]:checked", out).length;
    btn.disabled = !n;
    btn.textContent = n ? `Import ${n}` : "Nothing to import";
  };
  updateBtn();
  out.onchange = e => { if (e.target.dataset.key) updateBtn(); };
  out.onclick = async e => {
    const d = e.target.closest("[data-diff]");
    if (d) { const box = $(`.rel[data-n="${d.dataset.diff}"] .diff`, out); box.hidden = !box.hidden; return; }
    if (!e.target.closest("[data-act=import]") || btn.disabled) return;
    const keys = $$("input[data-key]:checked", out).map(i => i.dataset.key);
    btn.disabled = true;
    btn.innerHTML = `<span class="spin"></span>`;
    const bar = $(".progress", out); bar.hidden = false;
    try {
      let job = await api("/api/import", { method: "POST", body: {
        preview_id: p.preview_id, keys,
        owned: $("[data-opt=owned]", out).checked,
        update_existing: $("[data-opt=update]", out).checked } });
      while (job.state === "running") {
        bar.firstElementChild.style.width = `${Math.round(100 * job.done / Math.max(job.total, 1))}%`;
        await new Promise(r => setTimeout(r, 450));
        job = await api(`/api/jobs/${job.id}`);
      }
      bar.firstElementChild.style.width = "100%";
      const count = a => job.results.filter(r => r.action === a).length;
      const errs = job.results.filter(r => r.action === "error");
      toast([count("added") && `Added ${count("added")}`, count("updated") && `updated ${count("updated")}`,
        count("skipped") && `skipped ${count("skipped")}`, errs.length && `${errs.length} failed`].filter(Boolean).join(" · ") || "Done", !!errs.length);
      if (errs.length) console.warn("Import errors", errs);
      await load();
      btn.textContent = "Imported ✓";
      setTimeout(() => { closeAdd(); }, 700);
    } catch (err) {
      toast(err.message, true);
      btn.disabled = false; updateBtn();
    }
  };
}

// --- manual entry / edit
function buildManual(cd = null) {
  const f = $("#manualForm");
  f.dataset.edit = cd ? cd.id : "";
  const v = k => esc(cd ? (cd[k] ?? "") : "");
  const vas = cd ? (cd.voice_actors || []).map(x => x.name_jp ? `${x.name} / ${x.name_jp}` : x.name).join("\n") : "";
  const tracks = cd ? (cd.tracks || []).map(t => t.duration ? `${t.title} (${t.duration})` : t.title).join("\n") : "";
  f.innerHTML = `
    <label class="full">Title (romaji) *<input name="title" required value="${v("title")}"></label>
    <label>Japanese title<input name="title_jp" value="${v("title_jp")}"></label>
    <label>English title<input name="title_en" value="${v("title_en")}"></label>
    <label>Series<input name="series" list="dlSeries" value="${v("series")}"></label>
    <label>Label<input name="label" list="dlLabel" value="${v("label")}"></label>
    <label>Release date<input name="release_date" type="date" value="${v("release_date").slice(0, 10)}"></label>
    <label>Catalogue no.<input name="catalog_no" value="${v("catalog_no")}" placeholder="e.g. MMCC-4363"></label>
    <label>Type<input name="cd_type" value="${v("cd_type")}" list="dlType" placeholder="Situation CD, Drama CD…"></label>
    <label>Tags<input name="tags" value="${esc(cd ? (cd.tags || []).join(", ") : "")}" placeholder="All-Ages, Adult, BL"></label>
    <label>Scenario<input name="scenario" value="${v("scenario")}"></label>
    <label>Illustrator<input name="illustrator" value="${v("illustrator")}"></label>
    <label>Voice actors <span class="hint">one per line — “Name / 日本語名”</span><textarea name="vas">${esc(vas)}</textarea></label>
    <label>Tracklist <span class="hint">one per line — “Title (12:34)”</span><textarea name="tracks">${esc(tracks)}</textarea></label>
    <label>Cover image URL<input name="cover_url" type="url" value="${v("cover_url")}"></label>
    <label>…or upload a cover<input name="cover_file" type="file" accept="image/*" style="padding-top:8px"></label>
    <label class="full">Notes<textarea name="notes">${v("notes")}</textarea></label>
    <div class="actions"><button type="button" class="btn" data-close>Cancel</button>
      <button class="btn primary" type="submit">${cd ? "Save changes" : "Add CD"}</button></div>
    <datalist id="dlSeries">${[...new Set(state.cds.map(c => c.series).filter(Boolean))].map(s => `<option value="${esc(s)}">`).join("")}</datalist>
    <datalist id="dlLabel">${[...new Set(state.cds.map(c => c.label).filter(Boolean))].map(s => `<option value="${esc(s)}">`).join("")}</datalist>
    <datalist id="dlType">${["Situation CD", "Drama CD", "BLCD", "Character CD"].map(s => `<option value="${s}">`).join("")}</datalist>`;
}
$("#manualForm").addEventListener("submit", async e => {
  e.preventDefault();
  const f = e.target, fd = new FormData(f);
  const body = {};
  for (const k of ["title", "title_jp", "title_en", "series", "label", "release_date", "catalog_no", "cd_type", "scenario", "illustrator", "cover_url", "notes"])
    body[k] = (fd.get(k) || "").trim() || null;
  body.notes = body.notes || "";
  body.tags = (fd.get("tags") || "").split(",").map(s => s.trim()).filter(Boolean);
  body.voice_actors = (fd.get("vas") || "").split("\n").map(s => s.trim()).filter(Boolean).map(l => {
    const [name, jp] = l.split(/\s+\/\s+/); return { name: name.trim(), name_jp: jp ? jp.trim() : null };
  });
  body.tracks = (fd.get("tracks") || "").split("\n").map(s => s.trim()).filter(Boolean).map((l, i) => {
    const m = /^(.*?)\s*[(（](\d{1,3}:\d{2}(?::\d{2})?)[)）]\s*$/.exec(l);
    return { no: i + 1, title: m ? m[1] : l, duration: m ? m[2] : null };
  });
  const file = f.cover_file.files[0];
  try {
    let cd;
    if (f.dataset.edit) {
      cd = await api(`/api/cds/${f.dataset.edit}`, { method: "PATCH", body });
      if (file) cd = await api(`/api/cds/${cd.id}/cover`, { method: "POST", body: { cover_data: await readFile(file) } });
      toast("Saved");
    } else {
      if (file) body.cover_data = await readFile(file);
      cd = await api("/api/cds", { method: "POST", body });
      toast(`Added “${cd.title}”`);
    }
    patchLocal(cd);
    closeAdd();
    openDetail(cd.id);
  } catch (err) { toast(err.message, true); }
});

// ------------------------------------------------------------ filters wiring
function saveFilters() { store.set("otome.filters", state.f); store.set("otome.view", state.view); }
function syncControls() {
  $("#q").value = state.f.q; $("#sort").value = state.f.sort; $("#group").value = state.f.group; $("#fOwned").value = state.f.owned;
  $$(".seg button").forEach(b => b.classList.toggle("on", b.dataset.view === state.view));
}
const bind = (sel, key) => $(sel).addEventListener("change", e => { state.f[key] = e.target.value; saveFilters(); renderFacets(); renderList(); });
bind("#sort", "sort"); bind("#group", "group"); bind("#fLabel", "label"); bind("#fSeries", "series");
bind("#fVa", "va"); bind("#fType", "type"); bind("#fOwned", "owned");
let qTimer;
$("#q").addEventListener("input", e => { clearTimeout(qTimer); qTimer = setTimeout(() => { state.f.q = e.target.value; saveFilters(); renderList(); }, 120); });
$(".seg").addEventListener("click", e => {
  const b = e.target.closest("button"); if (!b) return;
  state.view = b.dataset.view; saveFilters(); syncControls(); renderList();
});
function resetFilters() {
  state.f = { q: "", sort: state.f.sort, group: "", label: "", series: "", va: "", type: "", owned: "" };
  saveFilters(); syncControls(); renderFacets(); renderList();
}
$("#resetBtn").addEventListener("click", resetFilters);
// ------------------------------------------------------------ maintenance
const M = { tab: "health", data: null, pending: null, cv: null };
const mOut = html => { const b = $("#mOut"); if (b) b.innerHTML = html; };
const plural = (n, w) => `${n} ${w}${n === 1 ? "" : "s"}`;
const pre = lines => `<div class="m-pre">${lines.map(esc).join("\n")}</div>`;
const MACTIONS = {
  covers: {
    run: d => api("/api/maintenance/cleanup-covers", { method: "POST", body: { dry_run: d } }),
    has: r => r.stale_files + r.cleared_refs > 0,
    fmt: r => [`${r.dry_run ? "Would delete" : "Deleted"} ${plural(r.stale_files, "unused cover file")}; ${r.dry_run ? "would forget" : "forgot"} ${plural(r.cleared_refs, "cover reference")} whose file is gone.`,
      ...r.sample, ...r.sample_missing.map(t => "missing: " + t)],
  },
  titles: {
    run: d => api("/api/maintenance/fix-titles", { method: "POST", body: { dry_run: d } }),
    has: r => r.count > 0,
    fmt: r => [`${r.dry_run ? "Would tidy" : "Tidied"} ${plural(r.count, "CD")} (stray spaces, zero-width characters).`,
      ...r.sample.flatMap(c => Object.entries(c.fields).map(([f, [a, b]]) => `${f}: "${a}" → "${b}"`))],
  },
  mojibake: {
    run: d => d ? api("/api/maintenance/mojibake") : api("/api/maintenance/fix-mojibake", { method: "POST", body: {} }),
    has: r => r.count > 0 && !r.applied,
    fmt: r => [r.count ? `${r.applied ? "Repaired" : "Found"} ${plural(r.count, "garbled field")}.` : "No garbled text found.",
      ...r.items.slice(0, 40).map(i => `${i.title} · ${i.field}: ${i.before.slice(0, 60)} → ${i.after.slice(0, 60)}`)],
  },
  orphans: {
    run: d => d ? api("/api/maintenance/orphan-transcripts") : api("/api/maintenance/orphan-transcripts", { method: "POST", body: { dry_run: false } }),
    has: r => r.dry_run && r.count > 0,
    fmt: r => [r.count ? `${r.dry_run ? "Found" : "Deleted"} ${plural(r.count, "transcript folder")} no CD points at (their audio folder was changed or removed).` : "No orphan transcript folders.",
      ...r.folders.map(f => `${f.key} — ${plural(f.files, "file")}`)],
  },
};

function openMaint() {
  $("#maintOv").hidden = false;
  document.body.style.overflow = "hidden";
  setMTab(M.tab);
}
function closeMaint() { $("#maintOv").hidden = true; document.body.style.overflow = ""; }
async function setMTab(t) {
  M.tab = t; M.pending = null;
  $$(".mtabs button").forEach(b => b.classList.toggle("on", b.dataset.mtab === t));
  $("#maintOut").innerHTML = `<p class="hint">Loading…</p>`;
  try {
    if (t === "health") await renderHealth();
    else if (t === "cv") await renderCv();
    else renderBackup();
  } catch (e) { $("#maintOut").innerHTML = `<div class="err">${esc(e.message)}</div>`; }
}

async function renderHealth() {
  const d = M.data = await api("/api/maintenance/integrity");
  const n = (v, bad = true) => `<b class="${v && bad ? "bad" : ""}">${v}</b>`;
  const btn = (act, label, cls = "") => `<button class="btn ${cls}" data-m="${act}">${label}</button>`;
  $("#maintOut").innerHTML = `
    <div class="m-stats">
      <div>CDs in library: ${n(d.total, false)}</div>
      <div>Duplicate catalogue numbers: ${n(d.duplicate_catalog.count)}</div>
      <div>Missing cover files: ${n(d.missing_covers.count)}</div>
      <div>Unused cover files: ${n(d.stale_covers.count)}</div>
      <div>Audio folders not found: ${n(d.missing_audio_dirs.count)}</div>
      <div>Unused voice actors / tags: ${n(d.orphan_voice_actors + d.orphan_tags)}</div>
      <div>Orphan transcript folders: ${n(d.orphan_transcripts)}</div>
      <div>Possible duplicate CV names: ${n(d.cv_groups)}</div>
      <div>Garbled (mojibake) fields: ${n(d.mojibake)}</div>
    </div>
    <div class="m-btns">${btn("refresh", "Refresh")}${btn("covers", "Preview cover cleanup")}${btn("rebuild", "Rebuild indexes")}
      ${btn("titles", "Fix titles")}${btn("mojibake", "Scan mojibake")}${btn("orphans", "Find orphan transcripts")}</div>
    <p class="hint">Rebuild indexes also drops voice actors and tags no CD uses. Everything else shows a preview first; nothing changes until you press Apply.</p>
    ${d.duplicate_catalog.count ? `<div class="m-box"><h3>Duplicate catalogue numbers</h3>${pre(d.duplicate_catalog.sample.map(x => `${x.catalog_no}: ${x.titles.join("  |  ")}`))}</div>` : ""}
    ${d.missing_audio_dirs.count ? `<div class="m-box"><h3>Audio folders that no longer exist</h3>${pre(d.missing_audio_dirs.sample.map(x => `${x.title} → ${x.audio_dir}`))}</div>` : ""}
    <div id="mOut"></div>`;
}

async function mAction(act) {
  if (act === "refresh") return renderHealth();
  if (act === "rebuild") {
    const r = await api("/api/maintenance/rebuild-indexes", { method: "POST", body: {} });
    toast(`Indexes rebuilt · removed ${plural(r.removed_voice_actors, "voice actor")}, ${plural(r.removed_tags, "tag")}`);
    return renderHealth();
  }
  const a = MACTIONS[act];
  const r = await a.run(true);
  M.pending = a.has(r) ? act : null;
  mOut(`<div class="m-box">${pre(a.fmt(r))}${M.pending ? `<p style="margin:10px 0 0"><button class="btn primary" data-m="apply">Apply</button></p>` : ""}</div>`);
}
async function mApply() {
  const act = M.pending; if (!act) return;
  if (act === "orphans" && !confirm("Delete these transcript folders? Transcripts you made with Whisper in them can't be recovered.")) return;
  const r = await MACTIONS[act].run(false);
  M.pending = null;
  toast(MACTIONS[act].fmt(r)[0]);
  await renderHealth();
  load().catch(() => {});
}

// --- CV names
const jpOf = g => g.jp_names.length ? `<div class="jp">JP: ${esc(g.jp_names.join(", "))}</div>` : "";
async function renderCv() {
  const d = M.cv = await api("/api/seiyuu/suggestions");
  $("#maintOut").innerHTML = `
    <p class="hint" style="margin-top:0">Same person, different romanizations. Use the suggested groups below, then the choice sticks: future imports use the spelling you pick.</p>
    <div class="m-box"><h3>Fill missing romanizations</h3>
      <p class="hint">Some imports keep only the Japanese name. Reuse romanizations already known elsewhere in the library (exact Japanese match).</p>
      <div class="m-btns"><button class="btn" data-m="cv-fill-prev">Preview</button><button class="btn primary" data-m="cv-fill">Apply</button></div>
      <div id="cvFillOut"></div></div>
    <div class="m-box"><h3>Pin canon spelling</h3>
      <p class="hint">Lock a Japanese name to one romanization. Existing and future imports use it.</p>
      <form class="m-form" id="pinForm"><input name="jp" placeholder="JP name (e.g. 茶介)" required><input name="en" placeholder="EN spelling (e.g. Chasuke)" required><button class="btn primary">Pin</button></form></div>
    <h4 class="hint" style="text-transform:uppercase;letter-spacing:.08em">Suggested groups · ${d.groups.length} found</h4>
    ${d.groups.map((g, i) => `<div class="m-group" data-g="${i}"><div>
        ${g.members.map((m, j) => `<label><input type="radio" name="g${i}" value="${j}" ${j === 0 ? "checked" : ""}> ${esc(m.name)} <span class="x1">×${m.uses}</span></label>`).join("")}
        ${jpOf(g)}${g.jp_consistent ? "" : `<div class="x1">Different Japanese names. Check this is really one person.</div>`}</div>
        <button class="btn" data-m="cv-use" data-i="${i}">Use</button></div>`).join("") || `<p class="hint">Nothing looks duplicated.</p>`}
    ${d.aliases.length ? `<h4 class="hint" style="text-transform:uppercase;letter-spacing:.08em;margin-top:20px">Saved spellings</h4>
      ${d.aliases.map(a => `<div class="m-group"><div>${esc(a.alias)} → <b>${esc(a.canonical_en)}</b> ${a.canonical_jp ? `<span class="jp">${esc(a.canonical_jp)}</span>` : ""}</div>
        <button class="btn" data-m="cv-del" data-a="${esc(a.alias)}">Remove</button></div>`).join("")}` : ""}`;
}
async function cvUse(i) {
  const g = M.cv.groups[i];
  const pick = +($(`input[name="g${i}"]:checked`)?.value ?? 0);
  const canonical = g.members[pick].name;
  const aliases = g.members.filter((_, j) => j !== pick).map(m => m.name);
  const body = { canonical, aliases, canonical_jp: g.jp_names.length === 1 ? g.jp_names[0] : null, dry_run: true };
  const pv = await api("/api/seiyuu/merge", { method: "POST", body });
  if (!confirm(`Merge ${aliases.join(", ")} into "${canonical}"?\n${plural(pv.cds_changed, "CD")} will be updated.`)) return;
  await api("/api/seiyuu/merge", { method: "POST", body: { ...body, dry_run: false } });
  toast(`Merged into ${canonical}`);
  await renderCv(); load().catch(() => {});
}
async function cvFill(dry) {
  const r = await api("/api/seiyuu/backfill-romanizations", { method: "POST", body: { dry_run: dry } });
  $("#cvFillOut").innerHTML = pre([`${dry ? "Would fill" : "Filled"} ${plural(r.names, "name")} across ${plural(r.cds_changed, "CD")}.`,
    ...r.preview.map(p => `${p.title}: ${p.before} → ${p.after}`)]);
  if (!dry) { toast(`Filled ${plural(r.names, "romanization")}`); load().catch(() => {}); }
}

// --- backup
function renderBackup() {
  $("#maintOut").innerHTML = `
    <div class="m-box"><h3>Back up your library</h3>
      <p class="hint">Saves every CD with its cast, tags, ratings, notes, translations and saved CV spellings as one JSON file. Cover images stay in the data/covers folder; copy that folder too for a full backup.</p>
      <button class="btn primary" data-m="export">Export JSON</button></div>
    <div class="m-box"><h3>Restore from a backup</h3>
      <p class="hint">CDs already in the library are skipped unless you tick the box below.</p>
      <input type="file" id="importFile" accept=".json,application/json">
      <label class="m-check"><input type="checkbox" id="importReplace"> Overwrite CDs that already exist</label>
      <p style="margin:10px 0 0"><button class="btn" data-m="import">Import JSON</button></p><div id="importOut"></div></div>`;
}
async function mExport() {
  const data = await api("/api/maintenance/export");
  const a = document.createElement("a");
  a.href = URL.createObjectURL(new Blob([JSON.stringify(data)], { type: "application/json" }));
  a.download = `otome-cd-backup-${new Date().toISOString().slice(0, 10)}.json`;
  a.click(); setTimeout(() => URL.revokeObjectURL(a.href), 2000);
  toast(`Exported ${plural(data.cds.length, "CD")}`);
}
async function mImport() {
  const f = $("#importFile").files[0];
  if (!f) return toast("Choose a backup file first.", true);
  let backup;
  try { backup = JSON.parse(await f.text()); } catch { return toast("That file isn't valid JSON.", true); }
  const r = await api("/api/maintenance/import", { method: "POST", body: { backup, replace: $("#importReplace").checked } });
  $("#importOut").innerHTML = pre([`Added ${r.added}, updated ${r.updated}, skipped ${r.skipped}.`]);
  toast("Backup imported"); load().catch(() => {});
}

$("#maintBtn").addEventListener("click", openMaint);
$("#maintOv").addEventListener("mousedown", e => { if (e.target.id === "maintOv") closeMaint(); });
$("#maintOv").addEventListener("click", async e => {
  if (e.target.closest("[data-close]")) return closeMaint();
  const t = e.target.closest(".mtabs button");
  if (t) return setMTab(t.dataset.mtab);
  const b = e.target.closest("[data-m]");
  if (!b) return;
  b.disabled = true;
  try {
    const m = b.dataset.m;
    if (m === "apply") await mApply();
    else if (m === "cv-use") await cvUse(+b.dataset.i);
    else if (m === "cv-fill-prev") await cvFill(true);
    else if (m === "cv-fill") await cvFill(false);
    else if (m === "cv-del") { await api("/api/seiyuu/aliases/" + encodeURIComponent(b.dataset.a), { method: "DELETE" }); await renderCv(); }
    else if (m === "export") await mExport();
    else if (m === "import") await mImport();
    else await mAction(m);
  } catch (err) { toast(err.message, true); }
  finally { b.disabled = false; }
});
$("#maintOv").addEventListener("submit", async e => {
  if (e.target.id !== "pinForm") return;
  e.preventDefault();
  const fd = new FormData(e.target);
  try {
    const r = await api("/api/seiyuu/pin", { method: "POST", body: { canonical_jp: fd.get("jp"), canonical_en: fd.get("en") } });
    toast(`Pinned ${r.canonical_jp} → ${r.canonical_en} (${plural(r.cds_changed, "CD")} updated)`);
    await renderCv(); load().catch(() => {});
  } catch (err) { toast(err.message, true); }
});

$("#addBtn").addEventListener("click", () => openAdd("series"));
$("#reloadBtn").addEventListener("click", () => load().then(() => toast("Library reloaded")).catch(e => toast(e.message, true)));
$("#list").addEventListener("click", e => {
  const a = e.target.closest("[data-act]");
  if (a?.dataset.act === "add") return openAdd("series");
  if (a?.dataset.act === "reset") return resetFilters();
  const c = e.target.closest("[data-id]");
  if (c) openDetail(+c.dataset.id);
});
$("#list").addEventListener("keydown", e => {
  if (e.key === "Enter" && e.target.matches(".card")) openDetail(+e.target.dataset.id);
});
document.addEventListener("keydown", e => {
  if (e.key !== "Escape") return;
  if (!$("#detailOv").hidden) closeDetail(); else if (!$("#addOv").hidden) closeAdd();
});

// ------------------------------------------------------------ boot
state.f = Object.assign(state.f, store.get("otome.filters", {}));
state.view = store.get("otome.view", "grid");
syncControls();
api("/api/sources").then(r => { state.sources = r.sources; renderSourcesSelect(); pollCrawl(); pollCatalogs(); pollWhisperPill(); });
load().catch(e => { $("#list").innerHTML = `<div class="err">Couldn't load the library: ${esc(e.message)}</div>`; });
})();
