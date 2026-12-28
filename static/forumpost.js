/* Zip and Export > 📝 Create post: a BBCode forum post for one CD (CD detail) or several (Zip selected),
   previewed here, copied or saved as a .txt. Filled by core/forum_post.py from the user's own templates.
   One CD from DLsite: the header image and the Characters spoiler are picked from the work page's images.
   Several CDs: one [TABS] slide per CD, numbered 1…N; covers become [IMAGE HERE] for the forum's own uploads.
   The download links and password are never saved. Loaded after app.js (window.OtomeApp). */
(() => {
"use strict";
const { $, esc, api, toast, store } = window.OtomeApp;

const KEY = "otome.forumPost";
const P = { d: null, many: false, timer: 0, saved: null, s: Object.assign({ hide_group: "55", cover_links: false }, store.get(KEY, {})) };
const save = () => store.set(KEY, { hide_group: P.s.hide_group, cover_links: P.s.cover_links, out_dir: P.s.out_dir });

const ov = document.createElement("div");
ov.className = "overlay"; ov.hidden = true; ov.id = "postOv";
ov.innerHTML = `<section class="modal" role="dialog" aria-modal="true" aria-labelledby="postTitle">
  <header class="mhead"><h2 id="postTitle">Create post</h2><button class="x" data-post="close" aria-label="Close">×</button></header>
  <div class="mbody" id="postBody"></div></section>`;
document.body.appendChild(ov);
const body = $("#postBody", ov);
const close = () => { ov.hidden = true; clearTimeout(P.timer); P.d = null; };
ov.addEventListener("mousedown", e => { if (e.target === ov) close(); });
document.addEventListener("keydown", e => { if (e.key === "Escape" && OtomeFocus.escTop === ov) { e.stopImmediatePropagation(); close(); } }, true);

// Fetch the metadata for CDs that lack it (the Fetch MetaData search), then fill in only the confident matches —
// the same rule the metadata dialog ticks by itself. Nothing is overwritten; the dialog closing stops the wait.
async function fetchMetadata(ids) {
  const say = t => { body.innerHTML = `<p class="hint">${esc(t)}</p>`; };
  const wait = ms => new Promise(r => setTimeout(r, ms));
  say(`Fetching the metadata for ${ids.length} CD${ids.length === 1 ? "" : "s"}…`);
  let job = await api("/api/metadata/search", { method: "POST", body: { ids, online: true }, timeout: 60000 });
  while (job.state === "running") {
    if (ov.hidden) return;
    await wait(1000);
    job = await api(`/api/jobs/${job.id}`);
    say(`Fetching the metadata… ${job.done} of ${job.total}${job.current ? ` (${job.current})` : ""}`);
  }
  const choices = (job.results || [])
    .filter(r => { const c = (r.candidates || [])[0]; return c && c.sure && c.changes && c.changes.length; })
    .map(r => ({ cd_id: r.cd_id, index: 0, fields: {} }));
  if (!choices.length || ov.hidden) return;
  say("Filling in the metadata…");
  let a = await api("/api/metadata/apply", { method: "POST", body: { job_id: job.id, choices, merge_same: store.get("otome.metaMerge", true) }, timeout: 60000 });
  while (a.state === "running") {
    if (ov.hidden) return;
    await wait(500);
    a = await api(`/api/jobs/${a.id}`);
  }
}

// open({cd_id} | {cd_ids}, password?) — the zip dialog passes the password typed there, if any
// zipJob: the Zip and Export job whose zip this post is for — adds ⬆ Upload, and fills in links already made
async function open(what, password = "", zipJob = "") {
  if (what.cd_ids && what.cd_ids.length === 1) what = { cd_id: what.cd_ids[0] };   // one CD: its own post, no [TABS]
  P.many = !!what.cd_ids; P.d = null; P.saved = null; P.password = password || ""; P.zipJob = zipJob || "";
  $("#postTitle", ov).textContent = P.many ? `Create post for ${what.cd_ids.length} CDs` : "Create post";
  body.innerHTML = `<p class="hint">${P.many ? "Reading the CDs…" : "Reading the CD and its DLsite page…"}</p>`;
  ov.hidden = false;
  try {
    P.d = await api("/api/post/data", { method: "POST", body: what, timeout: 60000 });
    if (P.d.gap_ids && P.d.gap_ids.length) {       // metadata first, so every section of the post can be filled
      try { await fetchMetadata(P.d.gap_ids); }
      catch (e) { toast(`Metadata: ${e.message}`, true); }
      if (ov.hidden) return;
      P.d = await api("/api/post/data", { method: "POST", body: what, timeout: 60000 });
    }
  }
  catch (e) { body.innerHTML = `<div class="err">${esc(e.message)}</div>`; return; }
  P.d.picked = { header: P.d.header || "", chars: new Set(P.d.characters || []) };
  P.d.name = P.many ? `${P.d.values.title || "CDs"} post` : `${P.d.values.code || P.d.values.title || "CD"} post`;
  form();
}

const field = (name, label, value, attrs = "") =>
  `<label class="post-f"><span class="conv-sub">${label}</span><input name="${name}" value="${esc(value || "")}" ${attrs}></label>`;

function form() {
  const d = P.d, v = d.values, s = P.s;
  const img = d.images || [];
  body.innerHTML = `<form id="postForm" autocomplete="off">
    ${d.warning ? `<div class="err">${esc(d.warning)}</div>` : ""}
    ${(d.gaps || []).length ? `<div class="hint"><b>Metadata still missing:</b> ${esc(d.gaps.join(" · "))}</div>` : ""}
    <div class="conv-row"><b>Download</b>
      <label class="post-f"><span class="conv-sub">Link — one per line when the upload is split (they become 001, 002…)</span>
        <textarea name="urls" rows="2" spellcheck="false" placeholder="https://…">${esc(P.zipJob ? window.OtomeUpload.links(P.zipJob).flatMap(j => j.urls && j.urls.length ? j.urls : [j.url]).filter(Boolean).join("\n") : "")}</textarea></label>
      <div class="post-grid">
        ${field("host", "Host name (guessed from the link)", "", 'placeholder="e.g. Gofile"')}
        ${field("password", "Password", P.password, 'spellcheck="false" placeholder="None"')}
        ${field("hide_group", "Hide group", s.hide_group, 'inputmode="numeric" style="max-width:110px"')}
      </div></div>
    ${P.zipJob ? `<div id="postUp"></div>` : ""}
    <div class="conv-row"><b>Details</b>
      ${field("title", P.many ? "Post title" : "Title", v.title)}
      ${P.many ? `<label class="post-f"><span class="conv-sub">Note under the title (optional, a blue box)</span><textarea name="intro" rows="2"></textarea></label>
        <label class="m-check"><input type="checkbox" name="cover_links"${s.cover_links ? " checked" : ""}> Use each CD's cover link instead of [IMAGE HERE]</label>`
      : `<div class="post-grid">
        ${field("code", v.code_label, v.code)}
        ${field("release_date", "Release date", v.release_date)}
        ${field("format", "Format", v.format, 'placeholder="e.g. MP3 + WAV"')}</div>
        ${field("voice_actors", "Voice actors", v.voice_actors)}`}
    </div>
    ${P.many ? `<div class="conv-row"><b>Tabs</b> <span class="conv-sub">Numbered in this order; ↑ ↓ to move one.</span>
      <ol class="post-tabs">${d.items.map((it, i) => `<li><input data-tab="${i}" value="${esc(it.tab_title)}" title="Tab name">
        <button type="button" class="btn ghost" data-post="up" data-i="${i}" ${i ? "" : "disabled"} aria-label="Move up">↑</button>
        <button type="button" class="btn ghost" data-post="down" data-i="${i}" ${i < d.items.length - 1 ? "" : "disabled"} aria-label="Move down">↓</button></li>`).join("")}</ol></div>`
    : img.length ? `<div class="conv-row"><b>Images</b> <span class="conv-sub">◉ the picture under the title · ☑ the ones in the Characters spoiler</span>
      <div class="post-imgs">${img.map((im, i) => `<figure class="${d.picked.header === im.url ? "on" : ""}">
        <a href="${esc(im.url)}" target="_blank" rel="noopener"><img src="${esc(im.url)}" alt="" loading="lazy" referrerpolicy="no-referrer"></a>
        <figcaption><label title="Picture under the title"><input type="radio" name="header" value="${i}"${d.picked.header === im.url ? " checked" : ""}> Top</label>
          <label title="In the Characters spoiler"><input type="checkbox" data-char="${i}"${d.picked.chars.has(im.url) ? " checked" : ""}> Chars</label>
          <span class="conv-sub" title="${esc(im.section)}">${esc(im.kind === "sample" ? (im.section === "main" ? "main" : "sample") : im.kind === "cover" ? "cover" : im.section || "page")}</span></figcaption></figure>`).join("")}
        <label class="m-check" style="grid-column:1/-1"><input type="radio" name="header" value="-1"${d.picked.header ? "" : " checked"}> No picture under the title</label></div></div>` : ""}
    <div class="conv-row"><b>Post</b> <span class="conv-sub">Changing anything above redraws it; edit here last.</span>
      <textarea id="postText" rows="14" spellcheck="false" class="post-text"></textarea>
      <details class="post-tpl"><summary class="conv-sub">Edit the template${P.many ? "s" : ""}</summary>
        <p class="conv-sub">{title}, {release_date}, {format}, {voice_actors}, {story}, {password}, {download_links}, {hide_group}${P.many ? ", {intro}, {image}, {slides} · slide: {n}, {tab_title}, {image}, {tokuten}" : ", {code}, {code_label}, {header_image}, {character_images}"}.
          {?name}…{/name} is left out when that value is empty.</p>
        <textarea name="template" rows="10" spellcheck="false" class="post-text">${esc(d.template)}</textarea>
        ${P.many ? `<span class="conv-sub">Each slide</span><textarea name="slide" rows="8" spellcheck="false" class="post-text">${esc(d.slide)}</textarea>` : ""}
        <div class="m-btns"><button type="button" class="btn" data-post="tpl-save">Keep as my template</button>
          <button type="button" class="btn ghost" data-post="tpl-reset">Back to the built-in one</button></div></details></div>
    <div class="conv-row"><b>Save as .txt</b>
      <div class="m-form">${field("name", "File name", d.name)}</div>
      <div class="m-form" style="margin-top:6px"><input name="out_dir" value="${esc(s.out_dir || d.save_dir || "")}" placeholder="Folder to save in">
        <button type="button" class="btn" data-post="pick">Choose…</button></div>
      <p class="hint" id="postSaved">${P.saved ? `Saved <span class="zip-path">${esc(P.saved.path)}</span>` : ""}</p></div>
    <div class="m-btns" style="justify-content:flex-end;margin-top:12px">
      ${P.saved ? `<button type="button" class="btn" data-post="reveal">📁 Show in folder</button>` : ""}
      <button type="button" class="btn" data-post="copy">📋 Copy</button>
      <button class="btn primary" id="postGo">Save .txt</button></div></form>`;
  if (P.zipJob) window.OtomeUpload.panel($("#postUp", body), { zipJob: P.zipJob, folder: "",
    onLink: (j, chosen) => {       // a finished upload fills the link (another one replaces it only when chosen)
      const f = $("#postForm", body);
      if (!f || (!chosen && f.urls.value.trim())) return;
      f.urls.value = (j.urls && j.urls.length ? j.urls : [j.url]).filter(Boolean).join("\n");
      f.host.value = "";
      rerender(0);
    } });
  rerender(0);
}

function payload() {
  const f = $("#postForm", body), d = P.d;
  const vals = Object.assign({}, d.values);
  for (const k of ["title", "code", "release_date", "format", "voice_actors", "intro", "password", "hide_group"])
    if (f[k]) vals[k] = f[k].value;
  const out = { kind: P.many ? "many" : "one", values: vals, template: f.template.value,
    urls: f.urls.value.split(/\s*\n\s*/).filter(Boolean), host: f.host.value };
  if (P.many) Object.assign(out, { slide: f.slide.value, items: d.items, cover_links: f.cover_links.checked });
  else Object.assign(out, { header: d.picked.header, characters: d.images.map(i => i.url).filter(u => d.picked.chars.has(u)) });
  return out;
}

function rerender(delay = 250) {
  clearTimeout(P.timer);
  P.timer = setTimeout(async () => {
    if (!$("#postForm", body)) return;
    try { $("#postText", body).value = (await api("/api/post/render", { method: "POST", body: payload() })).text; }
    catch (e) { toast(e.message, true); }
  }, delay);
}

async function copy() {
  const t = $("#postText", body);
  try { await navigator.clipboard.writeText(t.value); }
  catch { t.select(); document.execCommand("copy"); }
  toast("Post copied.");
}

ov.addEventListener("click", async e => {
  const b = e.target.closest("[data-post]");
  if (!b || b.disabled) return;
  const k = b.dataset.post, d = P.d, f = $("#postForm", body);
  if (k === "close") return close();
  if (k === "copy") return copy();
  if (k === "up" || k === "down") {
    const i = +b.dataset.i, j = k === "up" ? i - 1 : i + 1;
    [d.items[i], d.items[j]] = [d.items[j], d.items[i]];
    const text = f.urls.value, host = f.host.value, pw = f.password.value;
    d.values.title = f.title.value; d.values.intro = f.intro.value; d.template = f.template.value; d.slide = f.slide.value;
    form();
    const g = $("#postForm", body); g.urls.value = text; g.host.value = host; g.password.value = pw; g.intro.value = d.values.intro;
    return rerender(0);
  }
  b.disabled = true;
  try {
    if (k === "tpl-save" || k === "tpl-reset") {
      const kinds = P.many ? [["many", "template"], ["slide", "slide"]] : [["one", "template"]];
      for (const [kind, name] of kinds) {
        const r = await api("/api/post/template", { method: "POST", body: { kind, text: k === "tpl-reset" ? "" : f[name].value } });
        f[name].value = r.text;
      }
      toast(k === "tpl-reset" ? "Back to the built-in template." : "Template kept for next time.");
      rerender(0);
    } else if (k === "pick") {
      const r = await api("/api/pick-folder", { method: "POST", timeout: 600000, body: { initial: f.out_dir.value, title: "Where to save the post" } });
      if (r.path) { f.out_dir.value = P.s.out_dir = r.path; save(); }
    } else if (k === "reveal") await api("/api/post/reveal", { method: "POST", body: { path: P.saved.path } });
  } catch (err) { toast(err.message, true); }
  finally { if (b.isConnected) b.disabled = false; }
});

ov.addEventListener("input", e => {
  const f = e.target.closest("#postForm");
  if (!f || e.target.id === "postText") return;
  const d = P.d;
  if (e.target.dataset.tab !== undefined) d.items[+e.target.dataset.tab].tab_title = e.target.value;
  if (e.target.dataset.char !== undefined) {
    const u = d.images[+e.target.dataset.char].url;
    e.target.checked ? d.picked.chars.add(u) : d.picked.chars.delete(u);
  }
  if (e.target.name === "header") {
    d.picked.header = e.target.value === "-1" ? "" : d.images[+e.target.value].url;
    body.querySelectorAll(".post-imgs figure").forEach((fig, i) => fig.classList.toggle("on", String(i) === e.target.value));
  }
  if (e.target.name === "hide_group") { P.s.hide_group = e.target.value.trim(); save(); }
  if (e.target.name === "cover_links") { P.s.cover_links = e.target.checked; save(); }
  if (e.target.name === "out_dir") { P.s.out_dir = e.target.value.trim(); save(); }
  if (["name", "out_dir"].includes(e.target.name)) return;
  rerender();
});

ov.addEventListener("submit", async e => {
  e.preventDefault();
  const f = $("#postForm", body), go = $("#postGo", body);
  go.disabled = true;
  try {
    P.saved = await api("/api/post/save", { method: "POST", body: { text: $("#postText", body).value, out_dir: f.out_dir.value.trim(), name: f.name.value } });
    $("#postSaved", body).innerHTML = `Saved <span class="zip-path">${esc(P.saved.path)}</span>`;
    if (!body.querySelector('[data-post="reveal"]')) go.insertAdjacentHTML("beforebegin", `<button type="button" class="btn" data-post="reveal">📁 Show in folder</button>`);
    toast(`Post saved: ${P.saved.name}`);
  } catch (err) { toast(err.message, true); }
  finally { go.disabled = false; }
});

window.OtomePost = { open };
})();
