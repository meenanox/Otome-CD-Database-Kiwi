/* Maintenance > Convert audio: WAV -> FLAC (lossless), or WAV/FLAC/AIFF -> Opus or MP3 (lossy),
   run by audio/convert.py. Preview first, then a background job this page polls.
   Loaded after app.js, which exposes window.OtomeApp. */
(() => {
"use strict";
const { ask, $, esc, api, toast, store, pre, plural, fmtSize, coverSrc, NOTE_SVG } = window.OtomeApp;

const KEY = "otome.convert";
const MOD = /Mac|iPhone|iPad/.test(navigator.platform) ? "Cmd" : "Ctrl";
const C = { opts: null, plan: null, timer: 0, lib: null, libOpen: null, rescan: false,
  sel: new Set(), anchor: null,      // cards picked with Ctrl+click, and where a Shift+click range starts
  s: Object.assign({ src: "library", root: "", mode: "flac", preset: "opus96", target: "export", out_dir: "", originals: "move" }, store.get(KEY, {})) };
const size = b => b < 1e6 ? Math.max(0, Math.round(b / 1e3)) + " KB" : fmtSize(b);
const pct = (a, b) => b ? Math.round(100 - a / b * 100) : 0;
const radio = (name, value, label, on, hint = "") =>
  `<label class="m-check"><input type="radio" name="${name}" value="${value}"${on ? " checked" : ""}> <span>${label}${hint ? `<br><span class="conv-sub">${hint}</span>` : ""}</span></label>`;

// what happens to the originals; deleting is only offered where the new file is proven identical (FLAC)
const originals = lossy => lossy && C.s.originals === "delete" ? "move" : C.s.originals;
const FATE = { move: "moved to “(converted originals)” beside the CD folder", keep: "left beside it",
  zip: "moved aside. When the conversion is done, the WAVs are zipped beside each CD folder",
  delete: "deleted. Deleted WAVs can't be brought back" };

function body() {
  const s = C.s, lossy = s.mode === "lossy", replace = !lossy || s.target === "replace";
  return {
    root: s.root, mode: s.mode, preset: lossy ? s.preset : "flac", target: lossy ? s.target : "replace",
    out_dir: lossy && s.target === "export" ? s.out_dir : null, originals: replace ? originals(lossy) : "keep",
  };
}

async function render() {
  clearTimeout(C.timer);
  C.opts = await api("/api/convert");
  const s = C.s, o = C.opts, lossy = s.mode === "lossy", replace = !lossy || s.target === "replace";
  const lib = s.src === "library";
  $("#maintOut").innerHTML = `
    <div class="m-box" id="convForm"><h3>Convert audio</h3>
      <p class="hint">Makes audio files smaller. Each new file is checked against the original before it's kept, and originals are only deleted if you choose that.</p>
      ${o.ready ? "" : `<div class="err">${esc(o.why)}</div>`}
      <div class="conv-row"><b>What to convert</b>
        ${radio("src", "library", "Imported CDs that still have WAVs", lib, "Scans the folders of the CDs in your library; pick a CD's card to convert its WAVs to FLAC, check them and replace them.")}
        ${radio("src", "folder", "A folder", !lib, "Any folder, with the lossy formats too.")}</div>
      ${lib ? libForm(o) : folderForm(o, s, lossy, replace)}
    </div>
    ${lib ? "" : `<div id="convOut"></div>`}`;       // library mode keeps it under the buttons, so it's seen without scrolling
  if (lib) syncSel();
  if (o.job && o.job.state === "running") showJob(o.job);     // a run in progress comes first
  else if (!lib && C.plan) showPlan(C.plan);
  else if (o.job) showJob(o.job);
}

function libForm(o) {
  const s = C.s, L = C.lib, busy = o.job && o.job.state === "running" && o.job.library ? new Set(o.job.cds) : new Set();
  const todo = L ? L.filter(c => c.files) : [];
  const total = todo.reduce((n, c) => n + c.bytes, 0), est = todo.reduce((n, c) => n + c.est, 0);
  const left = new Set(todo.map(c => c.cd_id));       // converted CDs drop out of the selection
  C.sel = new Set([...C.sel].filter(id => left.has(id)));
  if (!left.has(C.anchor)) C.anchor = null;
  return `
      <div class="conv-row"><b>Originals</b>
        ${radio("originals", "move", "Move the WAVs to a folder beside each CD", s.originals === "move", "Into “&lt;CD folder&gt; (converted originals)”, same layout, so they're easy to put back.")}
        ${radio("originals", "zip", "Zip the WAVs beside each CD", s.originals === "zip", "Into “&lt;CD folder&gt; (converted originals).zip”, checked before the loose WAVs go. Tidier, but WAVs barely shrink in a zip, so it saves little space until you delete the zips.")}
        ${radio("originals", "delete", "Delete each WAV once its FLAC is checked", s.originals === "delete", "A WAV is only deleted after its FLAC matched it bit for bit. Saves the most space, and there's no way back.")}
        ${radio("originals", "keep", "Leave them where they are", s.originals === "keep", "Saves no space until you delete them yourself.")}</div>
      <div class="m-btns" style="margin-top:12px"><button class="btn${L ? "" : " primary"}" data-conv="scan"${o.ready ? "" : " disabled"}>${L ? "Scan again" : "Scan imported CDs"}</button>
        ${todo.length > 1 ? `<button class="btn primary" data-conv="liball">Convert all ${todo.length} CDs</button>` : ""}
        <button class="btn primary" data-conv="libsel" id="convSelGo" hidden></button>
        <button class="btn" data-conv="libclear" id="convSelClear" hidden>Clear selection</button></div>
      <div id="convOut"></div>
      ${!L ? "" : !L.length ? `<p class="hint" style="margin-top:12px">No imported CD has WAVs left.</p>` : `
      <p class="hint" style="margin-top:12px">${plural(todo.length, "CD")} with WAVs: ${size(total)} → about ${size(est)} as FLAC (${pct(est, total)}% smaller).
        <span id="convSelHint"></span></p>
      <div class="pre-grid conv-grid">${L.map(c => {
        const src = coverSrc(c), run = busy.has(c.cd_id);
        return `<button class="pre-tile conv-tile${C.libOpen === c.cd_id ? " on" : ""}${C.sel.has(c.cd_id) ? " sel" : ""}" data-conv="card" data-cd="${c.cd_id}" aria-pressed="${C.sel.has(c.cd_id)}" title="${esc(c.folder)}">
          <span class="pre-tile-cover">${src ? `<img loading="lazy" src="${esc(src)}" alt="">` : NOTE_SVG}
            <span class="conv-badge${run ? " run" : ""}">${run ? "Converting…" : c.files ? plural(c.files, "WAV") : "Has FLACs"}</span></span>
          <span class="pre-tile-t">${esc(c.title)}</span>
          <small class="muted">${c.files ? `${size(c.bytes)} → ~${size(c.est)}` : ""}${c.blocked ? `${c.files ? " · " : ""}${c.blocked} with a FLAC already` : ""}</small></button>`;
      }).join("")}</div>`}
      <div class="trk-menu" id="convMenu" hidden></div>`;
}

function folderForm(o, s, lossy, replace) {
  return `
      <div class="conv-row"><b>Folder</b>
        <div class="m-form"><input id="convRoot" data-k="root" value="${esc(s.root)}" placeholder="D:\\Drama CDs\\…">
          <button class="btn" data-conv="pick" data-for="root">Choose…</button></div></div>
      <div class="conv-row"><b>Conversion</b>
        ${radio("mode", "flac", "WAV → FLAC", !lossy, "Lossless, usually 40–60% smaller. The audio is checked bit for bit, so nothing is lost. The WAVs are replaced.")}
        ${radio("mode", "lossy", "WAV / FLAC / AIFF → Opus or MP3", lossy, "Lossy, 80–90% smaller. Opus at 96 kbps is effectively transparent for speech. Copies are checked for errors, length, silence and that they match the original.")}</div>
      ${lossy ? `<div class="conv-row"><b>Format</b>
        <select data-k="preset">${Object.entries(o.presets).map(([k, v]) => `<option value="${k}"${k === s.preset ? " selected" : ""}>${esc(v)}</option>`).join("")}</select>
        <span class="conv-sub">Opus is smaller for the same quality; MP3 plays on old car stereos and players.</span></div>
      <div class="conv-row"><b>Where</b>
        ${radio("target", "export", "Export copies to another folder", s.target === "export", "The library isn't touched. Good for a phone or USB stick.")}
        ${s.target === "export" ? `<div class="m-form conv-indent"><input data-k="out_dir" value="${esc(s.out_dir)}" placeholder="E:\\Phone audio">
          <button class="btn" data-conv="pick" data-for="out_dir">Choose…</button></div>` : ""}
        ${radio("target", "replace", "Replace the originals", s.target === "replace", "The lossless files can't be made again from the copies.")}</div>` : ""}
      ${replace ? `<div class="conv-row"><b>Originals</b>
        ${radio("originals", "move", "Move them to a folder beside it", originals(lossy) === "move", "Into “&lt;folder&gt; (converted originals)”, same layout, so they're easy to put back.")}
        ${radio("originals", "zip", "Zip them beside it", s.originals === "zip", "Into “&lt;folder&gt; (converted originals).zip”, checked before the loose files go." + (lossy ? "" : " WAVs barely shrink in a zip, so it saves little space until you delete the zip."))}
        ${lossy ? "" : radio("originals", "delete", "Delete each WAV once its FLAC is checked", s.originals === "delete", "A WAV is only deleted after its FLAC matched it bit for bit. Saves the most space, and there's no way back.")}
        ${radio("originals", "keep", "Leave them where they are", s.originals === "keep", "Saves no space until you delete them yourself.")}</div>` : ""}
      <div class="m-btns" style="margin-top:12px"><button class="btn" data-conv="plan"${o.ready ? "" : " disabled"}>Preview</button>
        <button class="btn primary" data-conv="start"${o.ready && C.plan && C.plan.files ? "" : " disabled"}>Start converting</button></div>`;
}

// the card menu: what can be done with one CD's WAVs
function openMenu(tile) {
  const c = (C.lib || []).find(x => x.cd_id === +tile.dataset.cd), m = $("#convMenu");
  if (!c || !m) return;
  closeMenu();
  C.libOpen = c.cd_id;
  tile.classList.add("on");
  const run = C.opts.job && C.opts.job.state === "running";
  m.innerHTML = `
    <button data-conv="libone" data-cd="${c.cd_id}"${c.files && !run && C.opts.ready ? "" : " disabled"}>Convert, check, then replace
      <small>${c.files ? `${plural(c.files, "WAV")} → FLAC, each checked bit for bit before its WAV is ${{ move: "moved aside", zip: "zipped", delete: "deleted" }[C.s.originals] || "replaced"}` : "Nothing left to convert"}${run ? " · wait for the running conversion" : ""}</small></button>
    <button data-conv="libfiles" data-cd="${c.cd_id}">Show the files<small>${esc(c.folder)}</small></button>
    <button data-conv="libopen" data-cd="${c.cd_id}">Open the folder</button>`;
  m.hidden = false;
  // the page is zoomed (Settings > Size): rects are in screen pixels, the menu's left/top in zoomed ones
  const z = window.uiZoom ? uiZoom() : 1, r = tile.getBoundingClientRect(), w = m.offsetWidth, h = m.offsetHeight;
  const vw = innerWidth / z, vh = innerHeight / z, top = r.top / z, bottom = r.bottom / z;
  m.style.left = Math.max(8, Math.min(r.left / z, vw - w - 8)) + "px";
  m.style.top = (bottom + h + 8 > vh ? Math.max(8, top - h - 6) : bottom + 6) + "px";
}
function closeMenu() {
  const m = $("#convMenu");
  if (m) m.hidden = true;
  C.libOpen = null;
  document.querySelectorAll(".conv-tile.on").forEach(t => t.classList.remove("on"));
}

// Ctrl+click a card: in or out of the selection. Shift+click: everything from the last picked card to this one.
function pick(tile, range) {
  const id = +tile.dataset.cd, todo = (C.lib || []).filter(c => c.files);
  if (!todo.some(c => c.cd_id === id)) return toast("Nothing left to convert in that CD");
  closeMenu();
  const a = todo.findIndex(c => c.cd_id === C.anchor), b = todo.findIndex(c => c.cd_id === id);
  if (range && a >= 0) todo.slice(Math.min(a, b), Math.max(a, b) + 1).forEach(c => C.sel.add(c.cd_id));
  else {
    if (C.sel.has(id)) C.sel.delete(id); else C.sel.add(id);
    C.anchor = id;
  }
  syncSel();
}

// the cards' ticks, the "Convert selected" button and the hint follow C.sel, without redrawing the grid
function syncSel() {
  const cds = (C.lib || []).filter(c => C.sel.has(c.cd_id)), n = cds.length;
  const bytes = cds.reduce((t, c) => t + c.bytes, 0), est = cds.reduce((t, c) => t + c.est, 0);
  document.querySelectorAll(".conv-tile").forEach(t => {
    const on = C.sel.has(+t.dataset.cd);
    t.classList.toggle("sel", on);
    t.setAttribute("aria-pressed", on);
  });
  const go = $("#convSelGo"), clear = $("#convSelClear"), all = $('[data-conv="liball"]'), hint = $("#convSelHint");
  if (go) { go.hidden = !n; go.textContent = `Convert selected (${n})`; }
  if (clear) clear.hidden = !n;
  if (all) all.classList.toggle("primary", !n);
  if (hint) hint.innerHTML = n
    ? `<b>${plural(n, "CD")} selected</b>: ${size(bytes)} → about ${size(est)} as FLAC. ${MOD}+click adds or removes a card, Shift+click picks a row of them.`
    : `Pick a card for its options, or ${MOD}+click cards (Shift+click for a row of them) to convert just those.`;
}

async function scanLibrary() {
  $("#convOut").innerHTML = `<p class="hint">Looking through the imported CDs' folders…</p>`;
  const r = await api("/api/convert/library/scan", { method: "POST", body: {}, timeout: 900000 });
  C.lib = r.cds;
  await render();
}

async function startLibrary(ids) {
  const cds = C.lib.filter(c => ids.includes(c.cd_id) && c.files), n = cds.reduce((a, c) => a + c.files, 0);
  if (!cds.length) return;
  const what = cds.length === 1 ? `“${cds[0].title}”` : plural(cds.length, "CD");
  if (!await ask(`Convert ${plural(n, "WAV")} in ${what} to FLAC?\n\nEach file is checked bit for bit against its WAV before the WAV is ${FATE[C.s.originals] || FATE.keep}.`, "Convert")) return;
  closeMenu();
  const j = await api("/api/convert/library/start", { method: "POST", body: { cd_ids: cds.map(c => c.cd_id), originals: C.s.originals }, timeout: 600000 });
  C.rescan = true;
  await render();
  showJob(j);
}

function showPlan(p) {
  const exts = Object.entries(p.by_ext).map(([e, v]) => `${plural(v.files, e.slice(1).toUpperCase() + " file")} (${size(v.bytes)})`).join(", ");
  const lines = p.sample.map(i => `${i.skip ? "skip  " : ""}${i.rel}  ${size(i.size)} → ~${size(i.est)}${i.skip ? `  (${i.skip})` : ""}`);
  const more = p.files + p.skipped - p.sample.length;
  $("#convOut").innerHTML = `<div class="m-box"><h3>Preview</h3>
    <p class="hint">${p.files ? `${exts}: ${size(p.bytes_in)} → about ${size(p.bytes_est)} (${pct(p.bytes_est, p.bytes_in)}% smaller).` : "Nothing to convert here."}
      ${p.skipped ? ` ${plural(p.skipped, "file")} skipped.` : ""}
      ${p.target === "export" ? ` Copies go to ${esc(p.out_dir)}.` : ""}
      ${p.originals_dir && C.s.originals === "move" ? ` Originals move to ${esc(p.originals_dir)}.` : ""}</p>
    ${pre(lines.concat(more > 0 ? [`… and ${more} more`] : []))}</div>`;
}

function showJob(j) {
  const run = j.state === "running", out = $("#convOut");
  if (!out) return;
  const saved = j.bytes_in - j.bytes_out;
  const probs = j.problems.map(p => `${p.status === "failed" ? "FAILED" : p.status === "skipped" ? "skipped" : "warning"}: ${p.src}${p.reason ? ` · ${p.reason}` : ""}${(p.warnings || []).length ? ` · ${p.warnings.join("; ")}` : ""}`);
  const head = run ? `Converting… ${j.done} / ${j.total}` : j.state === "error" ? "Stopped by an error" : j.state === "cancelled" ? "Stopped" : "Finished";
  out.innerHTML = `<div class="m-box"><h3>${head}</h3>
    ${run ? `<div class="progress"><div style="width:${j.total ? j.done / j.total * 100 : 0}%"></div></div>
      <p class="hint">${esc(j.current || "")}</p>` : ""}
    <p class="hint">${plural(j.converted, "file")} converted${j.converted ? `: ${size(j.bytes_in)} → ${size(j.bytes_out)}, ${size(saved)} saved (${pct(j.bytes_out, j.bytes_in)}%)` : ""}.
      ${j.failed ? ` <b class="bad">${j.failed} failed</b> (the originals are untouched).` : ""}${j.skipped ? ` ${j.skipped} skipped.` : ""}
      ${j.cues ? ` ${plural(j.cues, "CUE sheet")} updated.` : ""}${j.images ? ` ${plural(j.images, "cover image")} copied.` : ""}
      ${j.error ? `<br>${esc(j.error)}` : ""}</p>
    ${!run && j.originals_dir && j.converted ? `<p class="hint">Originals: ${esc(j.originals_dir)}. Delete them yourself once you've listened to a few of the new files.</p>` : ""}
    ${!run && j.originals_beside && j.converted ? `<p class="hint">Originals: in a “(converted originals)” folder beside each CD folder. Delete them yourself once you've listened to a few of the new files.</p>` : ""}
    ${!run && j.zips && j.zips.length ? `<p class="hint">Originals: zipped into ${j.zips.length === 1 ? esc(j.zips[0]) : `a “(converted originals).zip” beside each CD folder (${j.zips.length} zips)`}. Delete ${j.zips.length === 1 ? "it" : "them"} yourself once you've listened to a few of the new files.</p>` : ""}
    ${!run && j.originals === "delete" && j.target === "replace" && j.converted ? `<p class="hint">Originals: ${plural(j.converted, "WAV")} deleted, each after its FLAC matched it bit for bit.</p>` : ""}
    ${!run ? `<p class="hint">Log of every file: ${esc(j.log)}</p>` : ""}
    ${run ? `<div class="m-btns"><button class="btn" data-conv="stop">Stop after the files in progress</button></div>` : ""}
    ${run ? "" : fixBox(j)}
    ${probs.length ? pre(probs) : ""}</div>`;
  if (run) C.timer = setTimeout(async () => {
    try { showJob(await api(`/api/jobs/${j.id}`)); } catch (e) { toast(e.message, true); }
  }, 1000);
  else if (j.library && C.rescan && C.s.src === "library") {     // finished: the cards show what's left
    C.rescan = false;
    api("/api/convert/library/scan", { method: "POST", body: {}, timeout: 900000 })
      .then(async r => { C.lib = r.cds; await render(); }).catch(e => toast(e.message, true));
  }
}

// files FLAC can't hold as they are (audio/convert.py fix_for): offered once the run is over
function fixBox(j) {
  const fx = j.problems.filter(p => p.fix), fl = fx.filter(p => p.fix === "float24").length, other = fx.length - fl;
  if (!fx.length) return "";
  const del = j.originals === "delete" && j.target === "replace";
  return `<div class="conv-row" style="margin-top:10px"><b>${plural(fx.length, "file")} skipped that can still go into FLAC</b>
    ${fl ? `<span class="conv-sub">${plural(fl, "float WAV")}: saved as 24-bit FLAC, which keeps all the detail a float recording holds. Each FLAC is checked against its WAV rounded to 24-bit. A few stray peaks above full scale are clipped (you can't hear it); if there are more, the file is turned down just enough that nothing clips. Either way it's listed below.${del ? " Since this isn't bit for bit, those WAVs are moved aside rather than deleted." : ""}</span>` : ""}
    ${other ? `<span class="conv-sub">${plural(other, "other WAV")} (μ-law, A-law, ADPCM…): the decoded audio goes in sample for sample, but the FLAC can come out bigger than the WAV.</span>` : ""}
    <div class="m-btns" style="margin-top:6px"><button class="btn primary" data-conv="fix" data-job="${esc(j.id)}">Convert ${fx.length === 1 ? "it" : `these ${fx.length}`} anyway</button></div></div>`;
}

async function act(b, e) {
  const k = b.dataset.conv;
  if (k === "pick") {
    const f = b.dataset.for, label = b.textContent;
    b.textContent = "Choose in the window that opened…";
    try {
      const r = await api("/api/pick-folder", { method: "POST", body: { initial: C.s[f], title: f === "root" ? "Folder to convert" : "Folder for the copies" }, timeout: 600000 });
      if (r.path) { C.s[f] = r.path; save(); C.plan = null; await render(); }
    } finally { b.textContent = label; }
  } else if (k === "plan") {
    $("#convOut").innerHTML = `<p class="hint">Reading the folder…</p>`;
    try { C.plan = await api("/api/convert/plan", { method: "POST", body: body(), timeout: 600000 }); }
    catch (e) { C.plan = null; $("#convOut").innerHTML = `<div class="err">${esc(e.message)}</div>`; return; }
    await render();
  } else if (k === "start") {
    const s = body();
    const warn = s.mode === "lossy" && s.target === "replace"
      ? "Replace the lossless files with lossy copies? The originals are moved aside, not deleted, but the copies can't be turned back into lossless files."
      : `Convert ${plural(C.plan.files, "file")}?` + (s.originals === "delete" ? "\n\nEach WAV is deleted once its FLAC has matched it bit for bit. Deleted WAVs can't be brought back." : "");
    if (!await ask(warn, "Convert", s.originals === "delete" || (s.mode === "lossy" && s.target === "replace"))) return;
    const j = await api("/api/convert/start", { method: "POST", body: s, timeout: 600000 });
    C.plan = null;
    await render();
    showJob(j);
  } else if (k === "scan") {
    closeMenu(); await scanLibrary();
  } else if (k === "card") {
    if (e.ctrlKey || e.metaKey || e.shiftKey) pick(b, e.shiftKey && !e.ctrlKey && !e.metaKey);
    else if (C.libOpen === +b.dataset.cd) closeMenu(); else openMenu(b);
  } else if (k === "libsel") {
    await startLibrary([...C.sel]);
  } else if (k === "libclear") {
    C.sel.clear(); C.anchor = null; syncSel();
  } else if (k === "libone") {
    await startLibrary([+b.dataset.cd]);
  } else if (k === "liball") {
    await startLibrary(C.lib.map(c => c.cd_id));
  } else if (k === "libfiles") {
    const c = C.lib.find(x => x.cd_id === +b.dataset.cd), more = c.files + c.blocked - c.sample.length;
    closeMenu();
    $("#convOut").innerHTML = `<div class="m-box"><h3>${esc(c.title)}</h3><p class="hint">${esc(c.folder)}</p>
      ${pre(c.sample.concat(more > 0 ? [`… and ${more} more`] : []))}</div>`;
  } else if (k === "libopen") {
    closeMenu();
    await api(`/api/cds/${b.dataset.cd}/open-folder`, { method: "POST", body: {} });
  } else if (k === "fix") {
    const j = await api("/api/convert/fix", { method: "POST", body: { job: b.dataset.job }, timeout: 600000 });
    if (j.library) C.rescan = true;
    showJob(j);
  } else if (k === "stop") {
    await api("/api/convert/cancel", { method: "POST", body: {} });
    toast("Stopping after the files being converted now");
  }
}

function save() { store.set(KEY, C.s); }

const view = $("#viewMaintenance");
view.addEventListener("click", e => {
  if (C.libOpen != null && !e.target.closest("#convMenu, .conv-tile")) closeMenu();
}, true);
document.addEventListener("scroll", e => { if (C.libOpen != null && !e.target.closest?.("#convMenu")) closeMenu(); }, true);
view.addEventListener("click", async e => {
  const b = e.target.closest("[data-conv]");
  if (!b || b.disabled) return;
  b.disabled = true;
  try { await act(b, e); } catch (err) { toast(err.message, true); }
  finally { b.disabled = false; }
});
view.addEventListener("change", e => {
  if (!e.target.closest("#convForm")) return;
  const k = e.target.dataset.k || e.target.name;
  if (!k) return;
  C.s[k] = e.target.value.trim(); save();
  if (k !== "originals") C.plan = null;
  if (e.target.type === "radio") render().catch(err => toast(err.message, true));
  else { const st = $('[data-conv="start"]'); if (st) st.disabled = true; $("#convOut").innerHTML = ""; }
});

window.OtomeConvert = { render, stop: () => clearTimeout(C.timer) };
})();
