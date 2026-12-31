/* ⬆ Upload a made zip to Gofile, Send.now, Buzzheavier, 1fichier, Pixeldrain or Vikingfile, each into a new folder
   named after the item (core/uploads.py). Two parts:
     renderSettings(box)  Maintenance → Tools & catalogs → Upload hosts: the keys (only their last 4 characters
                          ever come back to the page)
     panel(el, opts)      the Upload row in Zip and Export (once the zip is made) and in Create post
   Uploads keep running in the background when a dialog is closed; their state lives here, keyed by zip job.
   Loaded after app.js (window.OtomeApp), before zipexport.js and forumpost.js. */
(() => {
"use strict";
const { $, esc, api, toast, fmtSize } = window.OtomeApp;

const U = { hosts: null, byZip: {}, panels: new Set(), timer: 0 };
const size = b => b < 1e6 ? Math.max(0, Math.round(b / 1e3)) + " KB" : fmtSize(b);

async function hosts(fresh = false) {
  if (!U.hosts || fresh) U.hosts = (await api("/api/uploads/settings")).hosts;
  return U.hosts;
}

// ---------------------------------------------------------------- Maintenance: the keys

async function renderSettings(box) {
  if (!box) return;
  let list;
  try { list = await hosts(true); } catch (e) { box.innerHTML = `<div class="err">${esc(e.message)}</div>`; return; }
  box.innerHTML = `<h3 class="tools-h">Upload hosts</h3>
    <p class="hint">For <b>⬆ Upload</b> in Zip and Export and Create post: the zip goes into a new folder named after the CD on the host (Pixeldrain: a list of that name), and its link fills the post. Kept on this PC only (data/uploads.json); never sent to the phone.</p>
    <table class="src-table"><tbody>${list.map(h => `<tr data-uphost="${h.id}"><td><b>${esc(h.name)}</b></td>
      <td><span class="pill ${h.has_key ? "ready" : "planned"}">${h.has_key ? `Set ${esc(h.key_hint)}` : "Not set"}</span></td>
      <td><input type="password" class="up-key" placeholder="${esc(h.label)}" autocomplete="off" spellcheck="false">
        <br><small class="muted">${esc(h.label)} — <a href="${esc(h.where)}" target="_blank" rel="noopener">where to find it</a></small></td>
      <td><button class="btn" data-upkey="save">Save</button>${h.has_key ? ` <button class="btn ghost" data-upkey="remove">Remove</button>` : ""}</td></tr>`).join("")}</tbody></table>`;
}

document.addEventListener("click", async e => {
  const b = e.target.closest("[data-upkey]");
  if (!b) return;
  const row = b.closest("[data-uphost]"), host = row.dataset.uphost, input = $(".up-key", row);
  const value = b.dataset.upkey === "remove" ? "" : input.value.trim();
  if (b.dataset.upkey === "save" && !value) { input.focus(); return toast("Paste the key first."); }
  b.disabled = true;
  try {
    U.hosts = (await api("/api/uploads/settings", { method: "POST", body: { keys: { [host]: value } } })).hosts;
    toast(value ? "Saved." : "Removed.");
    renderSettings(row.closest("table").parentElement);
    U.panels.forEach(p => p.isConnected && drawPanel(p));
  } catch (err) { toast(err.message, true); b.disabled = false; }
});

// ---------------------------------------------------------------- the Upload row

// panel(el, {zipJob, folder, onLink(job)}) — onLink runs once for each finished upload
function panel(el, opts) {
  el._up = opts;
  if (!U.byZip[opts.zipJob]) U.byZip[opts.zipJob] = { folder: opts.folder || "", jobs: {} };
  U.panels.add(el);
  drawPanel(el);
  hosts().then(() => drawPanel(el)).catch(() => {});
}

function drawPanel(el) {
  const o = el._up, st = U.byZip[o.zipJob], list = U.hosts;
  if (!list) { el.innerHTML = `<p class="hint">…</p>`; return; }
  const ready = list.filter(h => h.has_key);
  if (!ready.length) {
    const names = list.map(h => esc(h.name)).join(", ").replace(/, ([^,]*)$/, " or $1");   // "A, B, C or D"
    el.innerHTML = `<p class="hint up-hint">⬆ To upload from here, add a ${names} key under
      <button type="button" class="link-btn inline" data-goto-tools>Maintenance → Tools &amp; catalogs</button>.</p>`;
    return;
  }
  const busy = Object.values(st.jobs).some(j => j.state === "running");
  el.innerHTML = `<div class="conv-row up-panel"><b>⬆ Upload</b> <span class="conv-sub">Into a new folder on the host.</span>
    <div class="m-form" style="margin-top:6px"><input class="up-folder" value="${esc(st.folder)}" placeholder="Folder name" maxlength="200"${busy ? " disabled" : ""}></div>
    <div class="m-btns" style="margin-top:6px">${ready.map(h => {
      const j = st.jobs[h.id], run = j && j.state === "running";
      return `<button type="button" class="btn" data-up="${h.id}"${run ? " disabled" : ""}>${j && j.state === "done" ? "✓ " : ""}${esc(h.name)}</button>`;
    }).join("")}</div>
    ${Object.values(st.jobs).map(j => row(j)).join("")}</div>`;
}

function row(j) {
  const part = j.file_count > 1 ? ` · part ${j.file_no || 1} of ${j.file_count}${j.current ? ` (${esc(j.current)})` : ""}` : "";
  const phase = { starting: "Starting…", folder: "Making the folder…", uploading: `Uploading… ${j.pct || 0}% (${size(j.sent || 0)} of ${size(j.size)})`, finishing: "Finishing…" }[j.phase] || "Working…";
  if (j.state === "running") return `<div class="up-job"><span class="conv-sub"><b>${esc(j.host_name)}</b> ${phase}${part}</span>
    <div class="progress"><div style="width:${j.pct || 0}%"></div></div>
    <button type="button" class="btn ghost" data-up-stop="${j.id}">Stop</button></div>`;
  if (j.state === "done") {
    const urls = (j.urls && j.urls.length ? j.urls : [j.url]).filter(Boolean);
    return `<div class="up-job"><span class="conv-sub"><b>${esc(j.host_name)}</b></span>
    ${urls.map(u => `<div><a class="zip-path" href="${esc(u)}" target="_blank" rel="noopener">${esc(u)}</a>
      <button type="button" class="btn ghost" data-up-copy="${esc(u)}" title="Copy the link">📋</button></div>`).join("")}
    <button type="button" class="btn ghost" data-up-use="${j.id}" title="Put this link in the post">Use in post</button>
    ${j.folder_url && j.folder_url !== j.url ? `<br><span class="conv-sub">Folder: <a href="${esc(j.folder_url)}" target="_blank" rel="noopener">${esc(j.folder_url)}</a></span>` : ""}</div>`;
  }
  return `<div class="up-job"><span class="conv-sub"><b>${esc(j.host_name)}</b> ${j.state === "cancelled" ? "Stopped." : ""}</span>
    ${j.error ? `<div class="err">${esc(j.error)}</div>` : ""}
    <button type="button" class="btn ghost" data-up-retry="${j.id}">Retry</button></div>`;
}

function findJob(id) {
  for (const [zip, st] of Object.entries(U.byZip)) if (st.jobs) for (const j of Object.values(st.jobs)) if (j.id === id) return [zip, j];
  return [null, null];
}

function poll() {
  clearTimeout(U.timer);
  const running = Object.values(U.byZip).flatMap(st => Object.values(st.jobs)).filter(j => j.state === "running");
  if (!running.length) return;
  U.timer = setTimeout(async () => {
    for (const j of running) {
      try {
        const n = await api(`/api/jobs/${j.id}`);
        const [zip] = findJob(j.id);
        U.byZip[zip].jobs[n.host] = n;
        if (n.state === "done") {
          toast(`Uploaded to ${n.host_name}.`);
          U.panels.forEach(p => p.isConnected && p._up.zipJob === zip && p._up.onLink && p._up.onLink(n));
        } else if (n.state === "error") toast(`${n.host_name}: ${n.error}`, true);
      } catch (e) { /* try again next round */ }
    }
    for (const p of [...U.panels]) { if (!p.isConnected) U.panels.delete(p); else drawPanel(p); }
    poll();
  }, 800);
}

document.addEventListener("click", async e => {
  const b = e.target.closest("[data-up],[data-up-stop],[data-up-copy],[data-up-use],[data-up-retry]");
  const el = b && b.closest(".up-panel") && b.closest(".up-panel").parentElement;
  if (!b || !el || !el._up) return;
  const o = el._up, st = U.byZip[o.zipJob];
  if (b.dataset.upCopy) {
    try { await navigator.clipboard.writeText(b.dataset.upCopy); toast("Link copied."); } catch { toast("Couldn't copy.", true); }
    return;
  }
  if (b.dataset.upUse) { const [, j] = findJob(b.dataset.upUse); if (j && o.onLink) o.onLink(j, true); return; }
  b.disabled = true;
  try {
    if (b.dataset.upStop) await api("/api/uploads/cancel", { method: "POST", body: { job: b.dataset.upStop } });
    else if (b.dataset.upRetry) {
      const n = await api("/api/uploads/retry", { method: "POST", body: { job: b.dataset.upRetry } });
      st.jobs[n.host] = n;
      U.panels.forEach(p => p.isConnected && p._up.zipJob === o.zipJob && drawPanel(p));
    }
    else {
      st.folder = $(".up-folder", el).value.trim();
      st.jobs[b.dataset.up] = await api("/api/uploads/start", { method: "POST",
        body: { host: b.dataset.up, zip_job: o.zipJob, folder: st.folder } });
      U.panels.forEach(p => p.isConnected && p._up.zipJob === o.zipJob && drawPanel(p));
    }
    poll();
  } catch (err) { toast(err.message, true); b.disabled = false; }
});
document.addEventListener("click", e => {      // "add a key under Maintenance" from inside a dialog
  if (!e.target.closest(".up-hint [data-goto-tools]")) return;
  e.stopPropagation();
  ["#postOv", "#zipOv", "#detailOv"].forEach(s => { const o = document.querySelector(s); if (o) o.hidden = true; });
  window.OtomeApp.openTools();
}, true);
document.addEventListener("input", e => {
  if (!e.target.classList.contains("up-folder")) return;
  const el = e.target.closest(".up-panel").parentElement;
  if (el && el._up) U.byZip[el._up.zipJob].folder = e.target.value;
});

// links already made for a zip (Create post opened after uploading from the zip dialog)
const links = zipJob => Object.values((U.byZip[zipJob] || { jobs: {} }).jobs).filter(j => j.state === "done");

window.OtomeUpload = { renderSettings, panel, links };
})();
