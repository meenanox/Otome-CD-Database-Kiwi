/* Maintenance > Convert audio: WAV -> FLAC (lossless), or WAV/FLAC/AIFF -> Opus or MP3 (lossy),
   run by audio/convert.py. Preview first, then a background job this page polls.
   Loaded after app.js, which exposes window.OtomeApp. */
(() => {
"use strict";
const { $, esc, api, toast, store, pre, plural, fmtSize } = window.OtomeApp;

const KEY = "otome.convert";
const C = { opts: null, plan: null, timer: 0,
  s: Object.assign({ root: "", mode: "flac", preset: "opus96", target: "export", out_dir: "", originals: "move" }, store.get(KEY, {})) };
const size = b => b < 1e6 ? Math.max(0, Math.round(b / 1e3)) + " KB" : fmtSize(b);
const pct = (a, b) => b ? Math.round(100 - a / b * 100) : 0;
const radio = (name, value, label, on, hint = "") =>
  `<label class="m-check"><input type="radio" name="${name}" value="${value}"${on ? " checked" : ""}> <span>${label}${hint ? `<br><span class="conv-sub">${hint}</span>` : ""}</span></label>`;

function body() {
  const s = C.s, lossy = s.mode === "lossy", replace = !lossy || s.target === "replace";
  return {
    root: s.root, mode: s.mode, preset: lossy ? s.preset : "flac", target: lossy ? s.target : "replace",
    out_dir: lossy && s.target === "export" ? s.out_dir : null, originals: replace ? s.originals : "keep",
  };
}

async function render() {
  clearTimeout(C.timer);
  C.opts = await api("/api/convert");
  const s = C.s, o = C.opts, lossy = s.mode === "lossy", replace = !lossy || s.target === "replace";
  $("#maintOut").innerHTML = `
    <div class="m-box" id="convForm"><h3>Convert audio</h3>
      <p class="hint">Makes audio files smaller. Each new file is checked against the original before it's kept, and originals are never deleted.</p>
      ${o.ready ? "" : `<div class="err">${esc(o.why)}</div>`}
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
        ${radio("originals", "move", "Move them to a folder beside it", s.originals === "move", "Into “&lt;folder&gt; (converted originals)”, same layout, so they're easy to put back.")}
        ${radio("originals", "keep", "Leave them where they are", s.originals === "keep", "Saves no space until you delete them yourself.")}</div>` : ""}
      <div class="m-btns" style="margin-top:12px"><button class="btn" data-conv="plan"${o.ready ? "" : " disabled"}>Preview</button>
        <button class="btn primary" data-conv="start"${o.ready && C.plan && C.plan.files ? "" : " disabled"}>Start converting</button></div>
    </div>
    <div id="convOut"></div>`;
  if (o.job && o.job.state === "running") showJob(o.job);     // a run in progress comes first
  else if (C.plan) showPlan(C.plan);
  else if (o.job) showJob(o.job);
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
    ${!run ? `<p class="hint">Log of every file: ${esc(j.log)}</p>` : ""}
    ${run ? `<div class="m-btns"><button class="btn" data-conv="stop">Stop after the files in progress</button></div>` : ""}
    ${probs.length ? pre(probs) : ""}</div>`;
  if (run) C.timer = setTimeout(async () => {
    try { showJob(await api(`/api/jobs/${j.id}`)); } catch (e) { toast(e.message, true); }
  }, 1000);
}

async function act(b) {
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
      : `Convert ${plural(C.plan.files, "file")}?`;
    if (!confirm(warn)) return;
    const j = await api("/api/convert/start", { method: "POST", body: s, timeout: 600000 });
    C.plan = null;
    await render();
    showJob(j);
  } else if (k === "stop") {
    await api("/api/convert/cancel", { method: "POST", body: {} });
    toast("Stopping after the files being converted now");
  }
}

function save() { store.set(KEY, C.s); }

const view = $("#viewMaintenance");
view.addEventListener("click", async e => {
  const b = e.target.closest("[data-conv]");
  if (!b || b.disabled) return;
  b.disabled = true;
  try { await act(b); } catch (err) { toast(err.message, true); }
  finally { b.disabled = false; }
});
view.addEventListener("change", e => {
  if (!e.target.closest("#convForm")) return;
  const k = e.target.dataset.k || e.target.name;
  if (!k) return;
  C.s[k] = e.target.value.trim(); save();
  C.plan = null;
  if (e.target.type === "radio") render().catch(err => toast(err.message, true));
  else { const st = $('[data-conv="start"]'); if (st) st.disabled = true; $("#convOut").innerHTML = ""; }
});

window.OtomeConvert = { render, stop: () => clearTimeout(C.timer) };
})();
