/* Misc Tokutens tab: the non-audio things a purchase came with — booklet and short-story PDFs,
   bromide and wallpaper images, video, the odd .docx — plus voice tokuten tracks (500DL,
   ボーナス, お負け, 特典 …). Reads the CD's own folder through
   /api/cds/<id>/misc-tokuten; the viewer uses the browser's PDF viewer and image/video tags,
   so nothing is installed and nothing is converted. Loaded after app.js (window.OtomeApp). */
(() => {
"use strict";
const { $, esc, api, toast } = window.OtomeApp;

const M = { cd: 0, seq: 0, cur: null, cache: new Map(), view: [], at: -1, ov: null, opener: null };
const enc = p => encodeURIComponent(p);
const fileUrl = (id, p) => `/misc/${id}?path=${enc(p)}`;
const thumbUrl = (id, p) => `/misc-thumb/${id}?path=${enc(p)}&w=480`;
const size = b => b < 1e6 ? Math.max(1, Math.round(b / 1e3)) + " KB" : (b / 1e6).toFixed(1) + " MB";
const plural = (n, one) => `${n} ${one}${n === 1 ? "" : "s"}`;

document.addEventListener("otome:detail", e => fill(e.detail));

// ---------------------------------------------------------------- the tab

async function fill(cd) {
  const el = $("#miscBox");
  if (!el || !cd || !cd.id) return;
  const id = +cd.id, seq = ++M.seq;
  const key = `${id}|${cd.audio_dir || ""}`;
  M.cd = M.curId = id;
  M.curKey = key;
  M.curAudio = cd.audio_dir || "";
  const cached = M.cache.get(key);
  if (cached) return render(el, id, cached);
  el.innerHTML = `<div class="sec">Misc Tokutens</div><p class="hint">Looking in this CD's folder…</p>`;
  let r;
  try { r = await api(`/api/cds/${id}/misc-tokuten`); }
  catch (err) {
    if (seq === M.seq && el.isConnected) el.innerHTML = `<div class="sec">Misc Tokutens</div><p class="bad">${esc(err.message)}</p>`;
    return;
  }
  if (seq !== M.seq || !el.isConnected || M.cd !== id) return;   // another CD opened meanwhile
  M.cache.set(key, r);
  render(el, id, r);
}

const STATE_TEXT = {
  "no-folder": "This CD has no folder on this PC yet.",
  "missing": "This CD's folder isn't there any more.",
  "single-file": "This CD is one audio file, so there's no folder to look in.",
  "archive-locked": "This CD is in an archive that hasn't been unpacked yet. Play or transcribe it once, then its files appear here."
};

function render(el, id, r) {
  M.cur = r;
  M.curId = id;
  const c = r.counts || {}, bits = [];
  if (c.files) bits.push(plural(c.files, "file"));
  if (c.booklets) bits.push(plural(c.booklets, "booklet"));
  if (c.documents) bits.push(plural(c.documents, "document"));
  if (c.images) bits.push(plural(c.images, "image"));
  if (c.videos) bits.push(plural(c.videos, "video"));
  if (c.other) bits.push(plural(c.other, "other file"));
  if (c.voice) bits.push(`${plural(c.voice, "voice tokuten")}`);
  const docs = r.items.filter(x => x.kind === "pdf" || x.kind === "doc");
  const imgs = r.items.filter(x => x.kind === "image");
  const vids = r.items.filter(x => x.kind === "video");
  const other = r.items.filter(x => x.kind === "archive" || x.kind === "other");
  const voice = r.items.filter(x => x.kind === "voice");
  const group = (label, items, cls = "") => items.length
    ? `<div class="mt-group"><h4 class="mt-h">${label} <span class="muted">${items.length}</span></h4>
        <div class="mt-grid${cls}">${items.map(tile).join("")}</div></div>` : "";
  const empty = r.state !== "ok" ? `<p class="hint">${esc(STATE_TEXT[r.state] || "Nothing to show.")}</p>`
    : `<p class="hint">Everything in this folder is audio or .txt. Booklets, PDFs, images and voice tokuten will show here.</p>`;
  const has = r.items.length > 0;
  el.innerHTML = `<div class="sec">Misc Tokutens</div>
    <div class="mt-tools"><span class="muted">${bits.join(" · ") || "Nothing to show"}</span>
      <span class="mt-btns">${r.state === "ok" ? `<button class="link-btn" data-mt-folder>📁 Open folder</button>` : ""}
      <button class="link-btn" data-mt-refresh>↻ Refresh</button></span></div>
    ${has ? "" : empty}
    ${r.truncated ? `<p class="hint">Showing the first ${r.items.length} files; the folder has more. Open it to see everything.</p>` : ""}
    ${group("Booklets &amp; documents", docs)}
    ${group("Images", imgs, " mt-img-grid")}
    ${group("Video", vids)}
    ${group("Other files", other)}
    ${voice.length ? `<div class="mt-group"><h4 class="mt-h">Voice tokuten <span class="muted">${voice.length}</span></h4>
      <ul class="mt-voices">${voice.map(v => `<li class="mt-voice">
        <div class="mt-vhead"><b class="mt-name">${esc(v.name)}</b>
          <span class="mt-sub">${v.dir ? esc(v.dir) + " · " : ""}${size(v.size)} <span class="mt-fmt">${esc(fmtOf(v.name))}</span></span></div>
        <audio controls preload="none" src="${fileUrl(id, v.path)}"></audio></li>`).join("")}</ul></div>` : ""}`;
}

function tile(it) {
  const isImg = it.kind === "image";
  const badge = it.kind === "pdf" ? "PDF" : it.kind === "doc" ? "DOC" : it.kind === "video" ? "▶" : it.kind === "archive" ? "ZIP" : "FILE";
  return `<button type="button" class="mt-tile${isImg ? " is-img" : ""}" data-mt="${esc(it.path)}" title="${esc(it.name)}">
    <span class="mt-thumb">${isImg ? `<img loading="lazy" src="${thumbUrl(M.curId, it.path)}" alt="">` : `<span class="mt-badge ${it.kind}">${badge}</span>`}</span>
    <span class="mt-meta"><b class="mt-name">${esc(it.name)}</b>
      <span class="mt-sub">${it.dir ? esc(it.dir) + " · " : ""}${size(it.size)}</span></span></button>`;
}

const fmtOf = name => (name.match(/\.([a-z0-9]+)$/i) || [, ""])[1].toUpperCase();

// ---------------------------------------------------------------- clicking a file

document.addEventListener("click", e => {
  const t = e.target;
  if (t.closest("[data-mt-close]")) return closeViewer();
  if (t.closest("[data-mt-prev]")) return step(-1);
  if (t.closest("[data-mt-next]")) return step(1);
  if (t.closest("[data-mt-refresh]")) {
    if (!M.curId) return;
    M.cache.delete(M.curKey);
    return fill({ id: M.curId, audio_dir: M.curAudio });
  }
  if (t.closest("[data-mt-folder]")) {
    if (!M.curId) return;
    return api(`/api/cds/${M.curId}/misc-folder`, { method: "POST", body: {} })
      .catch(err => toast(err.message, true));
  }
  if (t.classList.contains("mtv-img")) { t.classList.toggle("zoomed"); return; }
  const btn = t.closest("[data-mt]");
  if (!btn || !M.cur || !M.curId) return;
  const it = M.cur.items.find(x => x.path === btn.dataset.mt);
  if (!it) return;
  if (!it.view) return openExternal(it.path);
  const viewable = M.cur.items.filter(x => x.view);
  openViewer(viewable, viewable.indexOf(it), btn);
});

async function openExternal(path) {
  try { await api(`/api/cds/${M.curId}/misc-open`, { method: "POST", body: { path } }); }
  catch (err) { toast(err.message, true); }
}

// images whose thumbnail failed (a broken file, or Pillow couldn't read it): show a badge instead
document.addEventListener("error", e => {
  const img = e.target;
  if (!img || img.tagName !== "IMG" || !img.closest(".mt-thumb")) return;
  const box = img.closest(".mt-thumb");
  img.remove();
  const s = document.createElement("span");
  s.className = "mt-badge image"; s.textContent = "IMG";
  box.appendChild(s);
}, true);

// ---------------------------------------------------------------- the viewer

function openViewer(items, idx, opener) {
  if (!items.length) return;
  if (!M.ov) buildViewer();
  M.view = items;
  M.at = Math.max(0, idx);
  M.opener = opener || document.activeElement;
  M.ov.hidden = false;
  drawViewer();
  M.ov.querySelector(".mt-view").focus({ preventScroll: true });
}

function closeViewer() {
  if (!M.ov || M.ov.hidden) return;
  M.ov.hidden = true;
  M.ov.querySelector(".mtv-body").innerHTML = "";     // stops the video / PDF load
  if (M.opener?.isConnected) M.opener.focus({ preventScroll: true });
  M.view = []; M.at = -1;
}

function buildViewer() {
  const ov = document.createElement("div");
  ov.className = "overlay mt-viewer";
  ov.hidden = true;
  ov.innerHTML = `<section class="mt-view" role="dialog" aria-modal="true" aria-labelledby="mtvName" tabindex="-1">
    <header class="mtv-head"><b id="mtvName"></b><span class="mtv-count"></span>
      <a class="mtv-new" target="_blank" rel="noopener" title="Open in a new tab">↗</a>
      <button class="mtv-x" data-mt-close aria-label="Close">×</button></header>
    <div class="mtv-body"></div>
    <footer class="mtv-foot"><button class="btn" data-mt-prev aria-label="Previous file">←</button>
      <span class="mtv-pos muted"></span>
      <button class="btn" data-mt-next aria-label="Next file">→</button></footer></section>`;
  document.body.appendChild(ov);
  ov.addEventListener("click", e => { if (e.target === ov) closeViewer(); });
  M.ov = ov;
}

function drawViewer() {
  const it = M.view[M.at];
  if (!it) return closeViewer();
  const ov = M.ov, body = ov.querySelector(".mtv-body"), url = fileUrl(M.curId, it.path);
  ov.querySelector("#mtvName").textContent = it.name;
  ov.querySelector(".mtv-count").textContent = `${M.at + 1} of ${M.view.length}`;
  ov.querySelector(".mtv-pos").textContent = it.dir ? `${it.dir}/` : "";
  ov.querySelector(".mtv-new").href = url;
  body.dataset.kind = it.kind;
  body.innerHTML = it.kind === "image"
    ? `<img class="mtv-img" src="${url}" alt="${esc(it.name)}">`
    : it.kind === "pdf"
      ? `<iframe class="mtv-pdf" src="${url}#view=FitH" title="${esc(it.name)}"></iframe>`
      : `<video class="mtv-vid" src="${url}" controls autoplay playsinline></video>`;
  ov.querySelector("[data-mt-prev]").disabled = M.at <= 0;
  ov.querySelector("[data-mt-next]").disabled = M.at >= M.view.length - 1;
}

function step(n) {
  const at = M.at + n;
  if (at < 0 || at >= M.view.length) return;
  M.at = at;
  drawViewer();
}

// capture phase: Escape and the arrows belong to the viewer while it's open, not to the drawer
document.addEventListener("keydown", e => {
  if (!M.ov || M.ov.hidden) return;
  if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); closeViewer(); }
  else if (e.key === "ArrowLeft") { e.preventDefault(); e.stopPropagation(); step(-1); }
  else if (e.key === "ArrowRight") { e.preventDefault(); e.stopPropagation(); step(1); }
}, true);
})();
