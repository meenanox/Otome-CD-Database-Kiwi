/* CD detail > 🗜 Zip and Export: zip a CD's folder (its contents, no extra top folder), optionally with a
   password, named by catalogue number, title + date, "[tag] title" or a custom name. Run by core/zip_export.py.
   The folder or archive is only read; nothing is deleted. The password is never saved.
   Loaded after app.js, which exposes window.OtomeApp. */
(() => {
"use strict";
const { $, esc, api, toast, store, fmtSize } = window.OtomeApp;

const KEY = "otome.zipExport";
const Z = { cd: null, sources: [], timer: 0, planTimer: 0, plan: null, job: null,
  s: Object.assign({ scheme: "catalog", tag: "", out_dir: "", encryption: "aes256", split: false }, store.get(KEY, {})) };
const ARCHIVE_RE = /\.(zip|7z|rar|cbz|cb7|cbr|tar|gz|tgz)$/i;
const size = b => b < 1e6 ? Math.max(0, Math.round(b / 1e3)) + " KB" : fmtSize(b);
const save = () => store.set(KEY, { scheme: Z.s.scheme, tag: Z.s.tag, out_dir: Z.s.out_dir, encryption: Z.s.encryption,
  subs: Z.s.subs, split: !!Z.s.split });

const ov = document.createElement("div");
ov.className = "overlay"; ov.hidden = true; ov.id = "zipOv";
ov.innerHTML = `<section class="modal" role="dialog" aria-modal="true" aria-labelledby="zipTitle">
  <header class="mhead"><h2 id="zipTitle">Zip and Export</h2><button class="x" data-zip="close" aria-label="Close">×</button></header>
  <div class="mbody" id="zipBody"></div></section>`;
document.body.appendChild(ov);
const body = $("#zipBody", ov);

function close() {
  if (Z.job && Z.job.state === "running") { ov.hidden = true; toast("The zip keeps being made in the background."); return; }
  ov.hidden = true; clearTimeout(Z.timer); clearTimeout(Z.planTimer); Z.cd = null; Z.lastPassword = "";
}
ov.addEventListener("mousedown", e => { if (e.target === ov) close(); });
document.addEventListener("keydown", e => { if (e.key === "Escape" && OtomeFocus.escTop === ov) close(); });

// Library > select CDs > 🗜 Zip selected: all their folders into one zip, one top folder per CD
function openMany(cds) {
  if (Z.job && Z.job.state === "running") { ov.hidden = false; return showJob(Z.job); }
  Z.many = cds.map(c => c.id); Z.cd = null; Z.plan = null; Z.job = null;
  const series = [...new Set(cds.map(c => (c.series || c.series_jp || "").trim()))];
  Z.series = series.length === 1 ? series[0] : "";       // the one series they all share, if any
  Z.catalogs = [...new Set(cds.map(c => (c.catalog_no || "").trim()).filter(Boolean))];
  Z.s.zipName = Z.series;
  Z.s.nameScheme = Z.series ? "series" : "custom";
  Z.s.inner = Z.s.inner || "folder";
  $("#zipTitle", ov).textContent = `Zip ${cds.length} CD${cds.length === 1 ? "" : "s"} together`;
  ov.hidden = false;
  form();
}

function formMany() {
  const s = Z.s;
  body.innerHTML = `<form id="zipForm" autocomplete="off">
    <p class="hint">Makes one .zip holding every selected CD, each in its own folder inside it. The CDs' folders are only read — nothing is moved or deleted.</p>
    <div class="conv-row"><b>Name of the zip</b>
      ${radio("nameScheme", "series", s.nameScheme === "series", "Series name", Z.series ? ` <span class="conv-sub">${esc(Z.series)}</span>` : ` <span class="conv-sub">(these CDs aren't all in one series)</span>`, !Z.series)}
      ${radio("nameScheme", "catalogs", s.nameScheme === "catalogs", "All catalogue numbers", Z.catalogs.length ? ` <span class="conv-sub">${esc(Z.catalogs.join(", "))}</span>` : ` <span class="conv-sub">(none of these CDs has one)</span>`, !Z.catalogs.length)}
      ${radio("nameScheme", "custom", s.nameScheme === "custom", "Custom name")}
      <div class="m-form conv-indent"><input name="zipName" value="${esc(s.zipName || "")}" placeholder="e.g. UNDER:DOLL" maxlength="150"></div>
      <div class="m-form" style="margin-top:6px"><input name="tag" value="${esc(s.tag)}" placeholder="Prefix / tag (optional), e.g. your name or group" maxlength="60"></div></div>
    <div class="conv-row"><b>What to include</b>
      ${radio("subs", "", !s.subs, "Everything in each folder")}
      ${radio("subs", "jp_en", s.subs === "jp_en", "Subtitles only: Japanese + English", ` <span class="conv-sub">each CD's subtitles in its own folder, keeping the track folders</span>`)}
      ${radio("subs", "jp", s.subs === "jp", "Subtitles only: Japanese")}
      ${radio("subs", "en", s.subs === "en", "Subtitles only: English")}</div>
    <div class="conv-row"><b>Folders inside the zip</b>
      ${radio("inner", "folder", s.inner === "folder", "Each CD's own folder name")}
      ${radio("inner", "title_date", s.inner === "title_date", "Title + date", ` <span class="conv-sub">Title (2024-01-31)</span>`)}
      ${radio("inner", "catalog", s.inner === "catalog", "Catalogue number + title", ` <span class="conv-sub">CD with no number: title + date</span>`)}</div>
    ${splitRow(s)}
    <div class="conv-row"><b>Password</b> <span class="conv-sub">Optional. Leave empty for a zip anyone can open.</span>
      <div class="m-form" style="margin-top:6px"><input name="password" type="password" placeholder="No password" autocomplete="new-password" spellcheck="false">
        <label class="m-check" style="margin:0"><input type="checkbox" data-zip="show"> Show</label></div>
      <div id="zipEnc" hidden>
        ${radio("encryption", "aes256", s.encryption === "aes256", "AES-256 (strong)", `<br><span class="conv-sub">Opens in 7-Zip, WinRAR, Bandizip, PeaZip and the macOS Archive Utility. Windows Explorer can't open it.</span>`)}
        ${radio("encryption", "zipcrypto", s.encryption === "zipcrypto", "ZipCrypto (opens anywhere, weak)", `<br><span class="conv-sub">Windows Explorer can open it, but it's easy to crack.</span>`)}
      </div></div>
    <div class="conv-row"><b>Save in</b>
      <div class="m-form"><input name="out_dir" value="${esc(s.out_dir)}" placeholder="The folder the CDs' folders are in">
        <button type="button" class="btn" data-zip="pick-out">Choose…</button></div></div>
    <div class="conv-row" id="zipPlan"><p class="hint">Counting the files in ${Z.many.length} CDs' folders…</p></div>
    <div class="m-btns" style="justify-content:flex-end;margin-top:12px">
      <button type="button" class="btn" data-zip="post" title="A ready-to-paste BBCode forum post for this, saved as a .txt">📝 Create post…</button>
      <button type="button" class="btn" data-zip="close">Cancel</button>
      <button class="btn primary" id="zipGo" disabled>Export</button></div></form>`;
  syncEnc();
  replan(0);
}

function open(cd) {
  Z.many = null; $("#zipTitle", ov).textContent = "Zip and Export";
  Z.cd = cd; Z.plan = null; Z.job = null; Z.s.custom = "";
  Z.sources = [...new Set([cd.audio_dir, cd.local_path].filter(Boolean))];
  Z.s.source = Z.sources[0] || "";
  if (Z.s.scheme === "catalog" && !cd.catalog_no) Z.s.scheme = "title_date";
  ov.hidden = false;
  form();
}

const radio = (name, value, on, label, extra = "", disabled = false) =>
  `<label class="m-check"><input type="radio" name="${name}" value="${esc(value)}"${on ? " checked" : ""}${disabled ? " disabled" : ""}>
    <span>${label}${extra}</span></label>`;

function form() {
  if (Z.many) return formMany();
  const s = Z.s, cd = Z.cd;
  const srcs = Z.sources.includes(s.source) || !s.source ? Z.sources : Z.sources.concat(s.source);
  const dateTitle = `${cd.title || cd.title_jp || ""}${cd.release_date ? ` (${cd.release_date})` : ""}`;
  body.innerHTML = `<form id="zipForm" autocomplete="off">
    <p class="hint">Makes a .zip of the folder's contents. The folder${srcs.some(p => ARCHIVE_RE.test(p)) ? " or archive" : ""} itself is only read — nothing is moved or deleted.</p>
    <div class="conv-row"><b>Folder to zip</b>
      ${srcs.map(p => radio("source", p, p === s.source, `${ARCHIVE_RE.test(p) ? "🗜" : "📁"} <span class="zip-path">${esc(p)}</span>`,
        ARCHIVE_RE.test(p) ? `<br><span class="conv-sub">An archive: its unpacked copy is zipped, the archive stays as it is.</span>` : "")).join("")}
      ${srcs.length ? "" : `<p class="hint">This CD has no folder linked yet — choose one.</p>`}
      <div class="m-btns" style="margin-top:6px"><button type="button" class="btn" data-zip="pick">Choose another folder…</button></div></div>
    <div class="conv-row"><b>What to include</b>
      ${radio("subs", "", !s.subs, "Everything in the folder")}
      ${radio("subs", "jp_en", s.subs === "jp_en", "Subtitles only: Japanese + English", ` <span class="conv-sub">transcripts and translations (.srt / .vtt / .lrc / .ass), keeping the track folders</span>`)}
      ${radio("subs", "jp", s.subs === "jp", "Subtitles only: Japanese")}
      ${radio("subs", "en", s.subs === "en", "Subtitles only: English")}</div>
    <div class="conv-row"><b>Name</b>
      ${radio("scheme", "catalog", s.scheme === "catalog", "Catalogue number", cd.catalog_no ? ` <span class="conv-sub">${esc(cd.catalog_no)}</span>` : ` <span class="conv-sub">(this CD has none)</span>`, !cd.catalog_no)}
      ${radio("scheme", "title_date", s.scheme === "title_date", "Title + date", ` <span class="conv-sub">${esc(dateTitle)}</span>`)}
      ${radio("scheme", "tag", s.scheme === "tag", "Your tag + title", ` <span class="conv-sub">[tag] ${esc(cd.title || "")}</span>`)}
      <div class="m-form conv-indent"><input name="tag" value="${esc(s.tag)}" placeholder="Tag, e.g. your name or group" maxlength="60"></div>
      ${radio("scheme", "custom", s.scheme === "custom", "Custom name")}
      <div class="m-form conv-indent"><input name="custom" value="${esc(s.custom || "")}" placeholder="Name of the zip" maxlength="150"></div></div>
    ${splitRow(s)}
    <div class="conv-row"><b>Password</b> <span class="conv-sub">Optional. Leave empty for a zip anyone can open.</span>
      <div class="m-form" style="margin-top:6px"><input name="password" type="password" placeholder="No password" autocomplete="new-password" spellcheck="false">
        <label class="m-check" style="margin:0"><input type="checkbox" data-zip="show"> Show</label></div>
      <div id="zipEnc" hidden>
        ${radio("encryption", "aes256", s.encryption === "aes256", "AES-256 (strong)", `<br><span class="conv-sub">Opens in 7-Zip, WinRAR, Bandizip, PeaZip and the macOS Archive Utility. Windows Explorer can't open it.</span>`)}
        ${radio("encryption", "zipcrypto", s.encryption === "zipcrypto", "ZipCrypto (opens anywhere, weak)", `<br><span class="conv-sub">Windows Explorer can open it, but it's easy to crack. Fine for keeping casual eyes out.</span>`)}
      </div></div>
    <div class="conv-row"><b>Save in</b>
      <div class="m-form"><input name="out_dir" value="${esc(s.out_dir)}" placeholder="Beside the folder being zipped">
        <button type="button" class="btn" data-zip="pick-out">Choose…</button></div></div>
    <div class="conv-row" id="zipPlan"><p class="hint">…</p></div>
    <div class="m-btns" style="justify-content:flex-end;margin-top:12px">
      <button type="button" class="btn" data-zip="post" title="A ready-to-paste BBCode forum post for this, saved as a .txt">📝 Create post…</button>
      <button type="button" class="btn" data-zip="close">Cancel</button>
      <button class="btn primary" id="zipGo" disabled>Export</button></div></form>`;
  syncEnc();
  replan(0);
}

function values() {
  const f = $("#zipForm", body);
  const split = !!(f.split && f.split.checked);
  if (Z.many) return { cd_ids: Z.many, name: f.zipName.value, name_scheme: Z.s.nameScheme, tag: f.tag.value, inner: Z.s.inner,
    out_dir: f.out_dir.value.trim(), password: f.password.value, encryption: Z.s.encryption, subs: Z.s.subs || null, split };
  return { cd_id: Z.cd.id, source: Z.s.source, scheme: Z.s.scheme, tag: f.tag.value, custom: f.custom.value,
    out_dir: f.out_dir.value.trim(), password: f.password.value, encryption: Z.s.encryption, subs: Z.s.subs || null, split };
}

const splitRow = s => `<div class="conv-row"><b>Split for upload</b>
  <label class="m-check"><input type="checkbox" name="split"${s.split ? " checked" : ""}>
    <span>Split into 1.5 GB parts when the zip is over 1.5 GB</span></label>
  <p class="hint">Parts are named <span class="zip-path">name.zip.001</span>, <span class="zip-path">.002</span> … — all are
  needed to extract the zip (7-Zip opens the .001, or join the parts first). A zip of 1.5 GB or less stays one file.</p></div>`;

function syncEnc() {
  const f = $("#zipForm", body);
  if (f) $("#zipEnc", body).hidden = !f.password.value;
}

function replan(delay = 300) {
  clearTimeout(Z.planTimer);
  Z.planTimer = setTimeout(async () => {
    const out = $("#zipPlan", body), go = $("#zipGo", body);
    if (!out) return;
    go.disabled = true;
    const v = values();
    try { Z.plan = await api(Z.many ? "/api/zip-export/plan-many" : "/api/zip-export/plan", { method: "POST", body: v, timeout: 120000 }); }
    catch (e) { Z.plan = null; out.innerHTML = `<div class="err">${esc(e.message)}</div>`; return; }
    if (!$("#zipForm", body)) return;
    const p = Z.plan;
    if (Z.many) {
      out.innerHTML = `<b>Will be saved as</b><span class="zip-path">${esc(p.path)}</span>
        <span class="conv-sub">${p.items.length} CD${p.items.length === 1 ? "" : "s"}${p.files ? `, ${p.files} file${p.files === 1 ? "" : "s"}, ${size(p.bytes)}` : ""}${p.pending ? ` · ${p.pending} archive${p.pending === 1 ? " is" : "s are"} unpacked first` : ""}${p.renamed ? " · A zip with that name is already there, so this one gets a number." : ""}</span>
        <details style="margin-top:6px"><summary class="conv-sub">Folders inside the zip</summary>
          <ul class="zip-list">${p.items.map(i => `<li>📁 <span class="zip-path">${esc(i.inner)}</span>${i.folder ? ` <span class="conv-sub">${i.files} files, ${size(i.bytes)}</span>` : ` <span class="conv-sub">archive, unpacked first</span>`}</li>`).join("")}</ul></details>
        ${p.skipped.length ? `<div class="err">Left out (${p.skipped.length}): ${p.skipped.map(k => `${esc(k.title)} — ${esc(k.why)}`).join("; ")}</div>` : ""}
        ${p.needs_7zip ? `<div class="err">A password needs 7-Zip on this PC — install it under Maintenance → Tools &amp; catalogs.</div>` : ""}
        ${p.split ? `<span class="conv-sub">If the zip comes out bigger than ${size(p.split_bytes)}, it's split into parts of that size.</span>` : ""}`;
      go.disabled = p.needs_7zip;
      return;
    }
    out.innerHTML = `<b>Will be saved as</b><span class="zip-path">${esc(p.path)}</span>
      <span class="conv-sub">${p.folder ? `${p.files} file${p.files === 1 ? "" : "s"}, ${size(p.bytes)}` : "The archive is unpacked first (that can take a minute)."}${p.renamed ? " · A zip with that name is already there, so this one gets a number." : ""}</span>
      ${p.needs_7zip ? `<div class="err">A password needs 7-Zip on this PC — install it under Maintenance → Tools &amp; catalogs.</div>` : ""}
      ${p.split ? `<span class="conv-sub">If the zip comes out bigger than ${size(p.split_bytes)}, it's split into parts of that size.</span>` : ""}`;
    go.disabled = p.needs_7zip;
  }, delay);
}

function showJob(j) {
  Z.job = j;
  const run = j.state === "running";
  const phase = { unpacking: j.cds ? `Unpacking ${j.current || "an archive"}…` : "Unpacking the archive…", zipping: `Zipping… ${j.pct || 0}%`, checking: "Checking the zip…", splitting: "Splitting into parts…" }[j.phase] || "Working…";
  const head = run ? phase : j.state === "done" ? "Done" : j.state === "cancelled" ? "Stopped" : "Couldn't make the zip";
  const parts = j.parts || (j.path ? [{ path: j.path, size: j.size || 0 }] : []);
  const split = parts.length > 1;
  body.innerHTML = `<h3 style="margin:0 0 8px">${head}</h3>
    <p class="hint"><span class="zip-path">${esc(j.name)}</span></p>
    ${run ? `<div class="progress"><div style="width:${j.phase === "checking" ? 100 : j.pct || 0}%"></div></div>
      <p class="hint">${esc(j.current || "")}</p>` : ""}
    ${j.state === "done" ? `<p class="hint">Saved ${j.cds ? `${j.cds} CDs, ` : ""}${j.files} file${j.files === 1 ? "" : "s"} (${size(j.size || 0)})${j.password ? `, protected with ${j.encryption === "zipcrypto" ? "ZipCrypto" : "AES-256"}` : ", no password"}. Every file was checked${j.password ? " with the password" : ""}. The original folder${j.cds ? "s are" : " is"} unchanged.</p>
      ${j.skipped && j.skipped.length ? `<p class="hint">Left out: ${j.skipped.map(k => esc(k.title)).join(", ")}</p>` : ""}
      ${split ? `<p class="hint">Split into ${parts.length} parts of at most 1.5 GB — keep them all together; 7-Zip opens the .001, or join them first.</p>
        <ul class="zip-list">${parts.map(p => `<li>📦 <span class="zip-path">${esc(p.path)}</span> <span class="conv-sub">${size(p.size)}</span></li>`).join("")}</ul>`
        : `<p class="hint zip-path">${esc(j.path)}</p>`}<div id="zipUp"></div>` : ""}
    ${j.state === "cancelled" ? `<p class="hint">Nothing was saved; the half-made zip was removed.</p>` : ""}
    ${j.error ? `<div class="err">${esc(j.error)}</div><p class="hint">Nothing was saved and the folder is unchanged.</p>` : ""}
    <div class="m-btns" style="justify-content:flex-end;margin-top:14px">
      ${run ? `<button class="btn" data-zip="stop">Stop</button>` : ""}
      ${j.state === "done" ? `<button class="btn" data-zip="post">📝 Create post…</button><button class="btn" data-zip="reveal">📁 Show in folder</button>` : ""}
      ${!run && j.state !== "done" ? `<button class="btn" data-zip="back">Back</button>` : ""}
      <button class="btn${run ? "" : " primary"}" data-zip="close">${run ? "Hide" : "Close"}</button></div>`;
  if (j.state === "done") window.OtomeUpload.panel($("#zipUp", body), { zipJob: j.id, folder: j.name.replace(/\.zip$/i, "") });
  clearTimeout(Z.timer);
  if (run) Z.timer = setTimeout(async () => {
    try { const n = await api(`/api/jobs/${j.id}`); if (!ov.hidden || n.state === "running") showJob(n); else if (n.state === "done") toast(`Zip saved: ${n.name}`); else toast(n.error || "The zip was stopped.", n.state === "error"); }
    catch (e) { toast(e.message, true); }
  }, 700);
}

async function pick(field) {
  const r = await api("/api/pick-folder", { method: "POST", timeout: 600000,
    body: { initial: field === "source" ? Z.s.source : values().out_dir || Z.s.source, title: field === "source" ? "Folder to zip" : "Where to save the zip" } });
  if (!r.path) return;
  if (field === "source") { Z.s.source = r.path; form(); }
  else { Z.s.out_dir = r.path; save(); $("#zipForm", body).out_dir.value = r.path; replan(0); }
}

ov.addEventListener("click", async e => {
  const b = e.target.closest("[data-zip]");
  if (!b || b.disabled) return;
  const k = b.dataset.zip;
  if (k === "close") return close();
  if (k === "show") { $("#zipForm", body).password.type = b.checked ? "text" : "password"; return; }
  if (k === "back") { Z.job = null; return form(); }
  if (k === "post") {     // the password typed for the zip goes into the post (kept in memory only)
    const f = $("#zipForm", body), pw = f ? f.password.value : Z.lastPassword || "";
    const zipJob = Z.job && Z.job.state === "done" ? Z.job.id : "";   // so the post can upload it / use its links
    return window.OtomePost.open(Z.many ? { cd_ids: Z.many } : { cd_id: Z.cd.id }, pw, zipJob);
  }
  b.disabled = true;
  const label = b.textContent;
  try {
    if (k === "pick" || k === "pick-out") { b.textContent = "Choose in the window that opened…"; await pick(k === "pick" ? "source" : "out"); }
    else if (k === "stop") await api("/api/zip-export/cancel", { method: "POST", body: {} });
    else if (k === "reveal") await api("/api/zip-export/reveal", { method: "POST", body: { job: Z.job.id } });
  } catch (err) { toast(err.message, true); }
  finally { if (b.isConnected) { b.disabled = false; b.textContent = label; } }
});
ov.addEventListener("input", e => {
  const f = e.target.closest("#zipForm");
  if (!f || !e.target.name) return;
  const n = e.target.name;
  if (n === "split") { Z.s.split = e.target.checked; save(); replan(0); return; }
  if (n === "password") { syncEnc(); return replan(); }
  if (Z.many && n === "zipName" && Z.s.nameScheme !== "custom") {
    Z.s.nameScheme = "custom"; f.querySelector("input[name=nameScheme][value=custom]").checked = true;
  }
  if (Z.many && n === "tag") { Z.s.tag = e.target.value; save(); }
  else if (n === "tag" || n === "custom") {
    Z.s[n] = e.target.value;
    if (Z.s.scheme !== n) { Z.s.scheme = n; f.querySelector(`input[name=scheme][value=${n}]`).checked = true; }
    if (n === "tag") save();
  }
  if (n === "out_dir") { Z.s.out_dir = e.target.value.trim(); save(); }
  if (n === "zipName") Z.s.zipName = e.target.value;
  if (e.target.type !== "radio") replan();
});
ov.addEventListener("change", e => {
  if (!e.target.closest("#zipForm") || e.target.type !== "radio") return;
  Z.s[e.target.name] = e.target.value;
  save();
  if (e.target.name !== "encryption") replan(0);
});
ov.addEventListener("submit", async e => {
  e.preventDefault();
  const go = $("#zipGo", body);
  if (!go || go.disabled) return;
  go.disabled = true;
  Z.lastPassword = values().password;
  try { showJob(await api(Z.many ? "/api/zip-export/start-many" : "/api/zip-export/start", { method: "POST", body: values(), timeout: 600000 })); }
  catch (err) { toast(err.message, true); go.disabled = false; }
});

window.OtomeZip = { open, openMany };
})();
