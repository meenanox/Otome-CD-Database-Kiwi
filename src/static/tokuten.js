/* Tokuten tab: game tokuten (特典ドラマ that come with a game's pre-order / limited edition), grouped by game,
   marked have / want and linked to the library CD that holds the audio. Games are found and described through VNDB.
   Loaded after app.js, which exposes window.OtomeApp. */
(() => {
"use strict";
const { ask, $, esc, api, toast, store, state, showView, views, openDetail, fmtDate } = window.OtomeApp;

const T = { data: null, open: new Map(), seq: 0, f: Object.assign({ q: "", status: "" }, store.get("otome.tokutenFilters", {})) };
const root = $("#viewTokuten");
const gameKey = e => e.vndb_id || `t:${e.game_title.toLowerCase()}`;
const GAME_FIELDS = ["vndb_id", "game_title", "game_title_jp", "game_released", "game_image", "game_nsfw", "brand", "official_url"];
const pickGame = e => Object.fromEntries(GAME_FIELDS.map(k => [k, e[k]]));

async function load() {
  T.data = await api("/api/tokuten");
  render();
}

function shown() {
  const q = T.f.q.trim().toLowerCase();
  return T.data.entries.filter(e =>
    (!T.f.status || (T.f.status === "none" ? !e.status : e.status === T.f.status)) &&
    (!q || [e.game_title, e.game_title_jp, e.brand, e.title, e.edition, e.store, e.note, e.cd_title].some(s => (s || "").toLowerCase().includes(q))));
}

function rowHtml(e) {
  return `<div class="tk-row" data-id="${e.id}">
    <div class="tk-item"><b>${esc(e.title)}</b>
      ${e.edition ? `<span class="tk-store">${esc(e.edition)}</span>` : ""}${e.store ? `<span class="tk-store alt">${esc(e.store)}</span>` : ""}
      ${e.note ? `<div class="muted tk-note">${esc(e.note)}</div>` : ""}</div>
    <div class="seg tk-mark" role="group" aria-label="Status">
      <button data-st="have" class="${e.status === "have" ? "on" : ""}">Have</button>
      <button data-st="want" class="${e.status === "want" ? "on" : ""}">Want</button></div>
    <div class="tk-link">
      ${e.folder ? `<button class="btn" data-play-tk ${e.folder_ok ? "" : "disabled title='Folder not found'"}>▶ Play</button>`
        : e.cd_id ? `<button class="btn" data-play="${e.cd_id}" ${e.cd_audio ? "" : "disabled title='Link an audio folder to that CD first'"}>▶ Play</button>` : ""}
      ${e.folder ? `<button class="btn ghost" data-transcribe title="Open in Transcription">🎙</button>` : ""}
      ${e.folder ? `<button class="btn ghost" data-open-folder title="${e.folder_ok ? "Open its folder" : "Folder not found"}" ${e.folder_ok ? "" : "disabled"}>📁</button>` : ""}
      <button class="btn ghost" data-edit title="Edit">✎</button>
      <button class="btn ghost danger" data-del title="Delete">×</button>
    </div>
  </div>`;
}

function groupHead(e, n, have, open) {
  const img = e.game_image ? `<img src="${esc(e.game_image)}" alt="" loading="lazy" referrerpolicy="no-referrer" class="${e.game_nsfw ? "nsfw" : ""}">` : `<div class="tk-noimg"></div>`;
  const meta = [e.brand, fmtDate(e.game_released)].filter(Boolean).join(" · ");
  const links = [e.official_url && `<a href="${esc(e.official_url)}" target="_blank" rel="noopener">Official page ↗</a>`,
    e.vndb_id && `<a href="https://vndb.org/${esc(e.vndb_id)}" target="_blank" rel="noopener">VNDB ↗</a>`].filter(Boolean).join(" · ");
  return `<div class="tk-cd" data-toggle role="button" tabindex="0" aria-expanded="${open}">
    <div class="cover">${img}<span class="owned-dot">${n} tokuten${have ? ` · ${have} have` : ""}</span><span class="tk-chev" aria-hidden="true">▾</span></div>
    <div class="card-body">
      <h3 class="card-title" title="${esc(e.game_title)}">${esc(e.game_title)}</h3>
      ${e.game_title_jp && e.game_title_jp !== e.game_title ? `<div class="card-jp">${esc(e.game_title_jp)}</div>` : ""}
      <div class="card-va">${esc(meta)}</div>
      ${links ? `<div class="tk-links muted">${links}</div>` : ""}
    </div></div>`;
}

function render() {
  const d = T.data, list = shown();
  const groups = new Map();
  for (const e of list) {
    const k = gameKey(e);
    if (!groups.has(k)) groups.set(k, []);
    groups.get(k).push(e);
  }
  root.innerHTML = `<div class="tk">
    <div class="tk-top">
      <div class="frow wrap tk-tools">
        <input class="search" data-f="q" type="search" aria-label="Search your tokuten" placeholder="Search game, tokuten, edition, store…" value="${esc(T.f.q)}">
        <select data-f="status" aria-label="Status" title="Show tokuten by status">
          ${[["", "All"], ["have", "Have"], ["want", "Want"], ["none", "Not marked"]].map(([v, l]) => `<option value="${v}" ${v === T.f.status ? "selected" : ""}>${l}</option>`).join("")}</select>
        <button class="btn primary" data-add>+ Add game tokuten</button>
        <details class="tx-menu"><summary class="icon-btn" title="More" aria-label="More">⋯</summary><div class="tx-menu-pop">
          <button data-add-folder title="Pick a folder of tokuten audio; each sub-folder becomes one tokuten">📁 Add by folder</button>
          <button data-check-folders title="Look inside each CD's audio folder for 特典 sub-folders and tick the matching bonuses Obtained">Check folders for tokuten</button></div></details>
      </div>
      <p class="hint tk-sum"><b>${d.counts.total}</b> tokuten · <b>${d.counts.games}</b> games · <b>${d.counts.have}</b> have · <b>${d.counts.want}</b> want</p>
    </div>
    ${list.length ? `<div class="tk-cards">${[...groups.values()].map(es => {
        const open = !!T.f.q.trim() || T.open.has(gameKey(es[0]));
        return `<section class="tk-group card${open ? " open" : ""}" style="${open ? `order:${-(T.open.get(gameKey(es[0])) || 0) - 1}` : ""}" data-game="${esc(gameKey(es[0]))}">${groupHead(es[0], es.length, es.filter(e => e.status === "have").length, open)}
          <div class="tk-body"><div class="tk-rows">
            <div class="tk-bar"><b>${esc(es[0].game_title)}</b><span class="tk-bar-btns"><button class="btn" data-find="${esc(gameKey(es[0]))}" title="Read this game's official page and product pages for tokuten dramas (特装版, 店舗別特典)">🔎 Find tokuten</button><button class="btn" data-add-to="${esc(gameKey(es[0]))}">+ Tokuten</button></span></div>
            ${es.map(rowHtml).join("")}</div></div></section>`;
      }).join("")}</div>`
      : d.counts.total ? `<div class="empty"><h3>No tokuten match</h3><p>Try another word, or set the status to All.</p></div>`
      : `<div class="empty"><h3>No game tokuten yet</h3><p>These are the drama CDs that come with game pre-orders and limited editions. Search for the game, and its details are filled in from VNDB.</p>
        <button class="btn primary big" data-add>+ Add game tokuten</button></div>`}
  </div>`;
}

async function checkFolders() {
  try {
    const r = await api("/api/tokuten/check-folders");
    if (!r.ticked && !r.added) return toast(`No new matches. ${r.already} already ticked; ${r.unlisted} other tokuten-folder files left alone.`);
    const lines = r.details.map(d => `• ${d.title}\n` + [...d.ticked.map(i => `    ✓ ${i}`), ...d.added.map(i => `    + ${i} (new)`)].join("\n")).join("\n");
    if (!await ask(`Tick ${r.ticked} listed and add ${r.added} new shop bonus${r.added === 1 ? "" : "es"} as Obtained, found in 特典 folders?\n\n${lines}`, "Tick and add")) return;
    await api("/api/tokuten/check-folders", { method: "POST", body: {} });
    toast(`Ticked ${r.ticked}, added ${r.added} as Obtained.`);
  } catch (err) { toast(err.message, true); }
}

const entryOf = el => { const id = +el.closest("[data-id]")?.dataset.id; return T.data.entries.find(e => e.id === id); };
async function patch(e, body) {
  try { await api("/api/tokuten/update", { method: "POST", body: { id: e.id, ...body } }); await load(); }
  catch (err) { toast(err.message, true); }
}

const findCard = key => [...root.querySelectorAll(".tk-group")].find(g => g.dataset.game === key);
const rowShown = id => !!root.querySelector(`.tk-row[data-id="${id}"]`);
function revealCard(key) {
  const card = findCard(key);
  if (!card) return;
  const reduce = matchMedia("(prefers-reduced-motion: reduce)").matches;
  card.style.scrollMarginTop = `${(document.querySelector("header.top")?.offsetHeight || 0) + 12}px`;
  requestAnimationFrame(() => card.scrollIntoView({ block: "start", behavior: reduce ? "auto" : "smooth" }));
}
/* What was just added has to be visible, or the add looks like it did nothing: the status filter and the search box
   are remembered between visits, so a "Want" tokuten added while the filter says "Have" — or one the search doesn't
   mention — stays out of the list. Its game's card opens; if its row is still not on screen, the filters are cleared
   and the note the caller shows says so. */
async function reveal(key, ids = []) {
  if (key) T.open.set(key, ++T.seq);      // its card opens, and render() puts the newest open card first
  await load();
  if (!ids.length || ids.some(rowShown)) { revealCard(key); return ""; }
  T.f.q = ""; T.f.status = "";
  store.set("otome.tokutenFilters", T.f);
  await load(); revealCard(key);
  return " · filters cleared so it shows";
}

function toggleGroup(g) {
  const open = !g.classList.contains("open");
  if (open) root.querySelectorAll(".tk-group.open").forEach(o => {   // only one game open at a time
    if (o === g) return;
    o.classList.remove("open");
    o.querySelector("[data-toggle]").setAttribute("aria-expanded", "false");
    o.style.order = "";
    T.open.delete(o.dataset.game);
  });
  g.classList.toggle("open", open);
  g.querySelector("[data-toggle]").setAttribute("aria-expanded", String(open));
  open ? T.open.set(g.dataset.game, ++T.seq) : T.open.delete(g.dataset.game);
  g.style.order = open ? -T.seq - 1 : "";   // the newest opened card goes first
  // an open card jumps to the top of the grid (CSS order); bring it into view, and on close show where it went back to
  const reduce = matchMedia("(prefers-reduced-motion: reduce)").matches;
  g.style.scrollMarginTop = `${(document.querySelector("header.top")?.offsetHeight || 0) + 12}px`;   // clear the sticky header
  requestAnimationFrame(() => g.scrollIntoView({ block: open ? "start" : "nearest", behavior: reduce ? "auto" : "smooth" }));
}
root.addEventListener("keydown", ev => {
  const tg = ev.target.closest?.("[data-toggle]");
  if (tg && ev.target === tg && (ev.key === "Enter" || ev.key === " ")) { ev.preventDefault(); toggleGroup(tg.closest(".tk-group")); }
});
root.addEventListener("click", ev => {
  const t = ev.target;
  const menu = t.closest("details.tx-menu"); if (menu && t.closest(".tx-menu-pop button")) menu.open = false;
  for (const d of root.querySelectorAll("details.tx-menu[open]")) if (!d.contains(t)) d.open = false;
  const tg = t.closest("[data-toggle]");
  if (tg && !t.closest("a, button, select")) return toggleGroup(tg.closest(".tk-group"));
  const o = t.closest("[data-open]");
  if (o) return openDetail(+o.dataset.open);
  if (t.closest("[data-check-folders]")) return checkFolders();
  if (t.closest("[data-add]")) return openForm({});
  if (t.closest("[data-add-folder]")) return openForm({ folder: true });
  // Play and Transcribe both go through the tokuten's own (hidden) CD, made on first use
  const viaCd = t.closest("[data-transcribe]") ? "transcribe" : t.closest("[data-play-tk]") ? "player" : null;
  if (viaCd) {
    const e = entryOf(t);
    if (e) api("/api/tokuten/transcribe-cd", { method: "POST", body: { id: e.id } }).then(r => {
      state.hiddenCds = [...(state.hiddenCds || []).filter(c => c.id !== r.cd.id), r.cd];
      showView(viaCd, { cd: r.cd.id, path: viaCd === "transcribe" ? r.path || undefined : undefined });
    }).catch(err => toast(err.message, true));
    return;
  }
  if (t.closest("[data-open-folder]")) { const e = entryOf(t); if (e) api("/api/tokuten/open-folder", { method: "POST", body: { id: e.id } }).catch(err => toast(err.message, true)); return; }
  const fd = t.closest("[data-find]");
  if (fd) { const e = T.data.entries.find(x => gameKey(x) === fd.dataset.find); return findTokuten(pickGame(e), e.official_url); }
  const to = t.closest("[data-add-to]");
  if (to) { const e = T.data.entries.find(x => gameKey(x) === to.dataset.addTo); return openForm({ game: pickGame(e) }); }
  const p = t.closest("[data-play]");
  if (p) return showView("player", { cd: +p.dataset.play });
  const b = t.closest("[data-st]");
  if (b) { const e = entryOf(b); if (e) patch(e, { status: e.status === b.dataset.st ? "" : b.dataset.st }); return; }
  if (t.closest("[data-edit]")) { const e = entryOf(t); if (e) openForm({ entry: e, game: pickGame(e) }); return; }
  if (t.closest("[data-del]")) {
    const e = entryOf(t), btn = t.closest("[data-del]");
    if (!e) return;
    if (!btn.dataset.sure) {
      btn.dataset.sure = "1"; btn.textContent = "Remove?"; btn.title = "Click again to remove (files on disk stay)";
      return void setTimeout(() => { if (btn.isConnected) { delete btn.dataset.sure; btn.textContent = "×"; btn.title = "Delete"; } }, 4000);
    }
    api("/api/tokuten/delete", { method: "POST", body: { id: e.id } }).then(load).catch(err => toast(err.message, true));
  }
});
root.addEventListener("change", ev => {
  const f = ev.target.dataset.f;
  if (!f) return;
  T.f[f] = ev.target.value;
  store.set("otome.tokutenFilters", T.f);
  render();
});
root.addEventListener("input", ev => {
  if (ev.target.dataset.f !== "q") return;
  T.f.q = ev.target.value;
  store.set("otome.tokutenFilters", T.f);
  const pos = ev.target.selectionStart;
  render();
  const box = $("[data-f=q]", root); box.focus(); box.setSelectionRange(pos, pos);
});

// ------------------------------------------------------------ add / edit dialog
/* New entries without a game start with "search for game" (VNDB), or typing the game in by hand.
   Then the game's releases and their bonus notes help fill in the tokuten's title, edition and store. */
let M = null;
const ov = document.createElement("div");
ov.className = "overlay"; ov.hidden = true;
ov.innerHTML = `<section class="modal" role="dialog" aria-modal="true" aria-labelledby="tkTitle">
  <header class="mhead"><h2 id="tkTitle">Add game tokuten</h2><button class="x" data-close aria-label="Close">×</button></header>
  <div class="mbody" id="tkBody"></div></section>`;
document.body.appendChild(ov);
const body = $("#tkBody", ov);
const closeForm = () => { ov.hidden = true; M = null; };
ov.addEventListener("mousedown", e => { if (e.target === ov) closeForm(); });
document.addEventListener("keydown", e => { if (e.key === "Escape" && OtomeFocus.escTop === ov) closeForm(); });

function openForm({ entry = null, game = null, folder = false }) {
  M = { entry, game, manual: false, releases: [], results: null, busy: false, err: "", q: "", mode: folder ? "folder" : "", scan: null, choosing: false };
  $("#tkTitle", ov).textContent = entry ? "Edit game tokuten" : folder ? "Add game tokuten by folder" : "Add game tokuten";
  ov.hidden = false;
  if (folder) return folderView();
  if (game && game.vndb_id && !entry) fetchGame(game.vndb_id, true); else formView();
}

const gameCard = (g, extra = "") => `<div class="tk-pick">
  ${g.image || g.game_image ? `<img src="${esc(g.image || g.game_image)}" alt="" referrerpolicy="no-referrer" class="${(g.nsfw || g.game_nsfw) ? "nsfw" : ""}">` : `<div class="tk-noimg"></div>`}
  <div><b>${esc(g.title || g.game_title)}</b> ${(g.title_jp || g.game_title_jp) ? `<span class="muted">${esc(g.title_jp || g.game_title_jp)}</span>` : ""}
    <div class="muted">${esc([g.developer || g.brand, g.released || g.game_released, g.vndb_id].filter(Boolean).join(" · "))}</div></div>${extra}</div>`;

function searchView() {
  body.innerHTML = `<form data-search class="searchbar">
      <input name="q" type="search" placeholder="Search for game — Japanese or romaji title, or a VNDB link / id (v1234)" autocomplete="off" required>
      <button class="btn primary" type="submit" ${M.busy ? "disabled" : ""}>${M.busy ? "Searching…" : "Search VNDB"}</button></form>
    <p class="hint">The game, its cover, developer and official page come from VNDB. <a role="button" tabindex="0" data-kb data-manual>Game not on VNDB? Enter it by hand.</a>
      ${M.mode === "folder" || M.prevGame ? `<a role="button" tabindex="0" data-kb data-back>← Back</a>` : ""}</p>
    ${M.err ? `<div class="err">${esc(M.err)}</div>` : ""}
    ${M.results ? (M.results.length ? M.results.map((g, i) => `<button class="tk-result" data-pick="${i}">${gameCard(g)}</button>`).join("") : `<p class="hint">VNDB has no game matching that.</p>`) : ""}`;
  const q = $("[name=q]", body); q.value = M.q; q.focus();
}

/* "Add by folder": pick a folder, each sub-folder with audio (or the folder itself) is one tokuten of the chosen game. */
function keepFolderEdits() {          // what was typed survives a VNDB search / game change, which redraw the dialog
  const f = $("form[data-save-folders]", body);
  if (!f || !M.scan) return;
  const v = new FormData(f);
  M.scan.items.forEach((it, i) => {
    it.title = (v.get("title" + i) || "").trim() || it.title;
    it.store = (v.get("store" + i) || "").trim();
    it.edition = (v.get("edition" + i) || "").trim();
    it.on = v.has("on" + i);
  });
  M.status = v.get("status") || M.status;
  if (M.manual) for (const k of ["game_title", "game_title_jp", "brand", "game_released"]) if (v.has(k)) M.game = { ...M.game, [k]: v.get(k) };
}

function folderView() {
  keepFolderEdits();
  if (M.choosing && !M.game && !M.manual) return searchView();
  const sc = M.scan, g = M.game || {};
  const field = (name, label, val, attrs = "") => `<label class="field"><span>${label}</span><input name="${name}" value="${esc(val || "")}" ${attrs}></label>`;
  body.innerHTML = `${M.err ? `<div class="err">${esc(M.err)}</div>` : ""}
    <div class="searchbar"><button type="button" class="btn" data-pick-folder ${M.busy ? "disabled" : ""}>${sc ? "Choose another folder…" : "Choose folder…"}</button>
      ${sc ? `<span class="muted">${esc(sc.path)}</span>` : `<span class="muted">Each sub-folder with audio becomes one tokuten.</span>`}</div>
    ${sc ? `<form data-save-folders class="tk-form">
      ${M.game && !M.manual ? gameCard(g, `<button type="button" class="link-btn" data-change>Change game</button>`)
        : M.manual ? `<div class="tk-grid">${field("game_title", "Game title", g.game_title, "required")}${field("game_title_jp", "Japanese title", g.game_title_jp)}
          ${field("brand", "Brand / developer", g.brand)}${field("game_released", "Release date", g.game_released, 'placeholder="YYYY-MM-DD"')}</div>`
        : `<p class="hint">Which game are these for? <button type="button" class="btn" data-choose-game>Search VNDB…</button>
          <a role="button" tabindex="0" data-kb data-manual>Not on VNDB? Enter it by hand.</a> <span class="muted">Looks like: ${esc(sc.game_guess)}</span></p>`}
      <p class="hint" style="margin:0">${sc.items.length} found, by sub-folder or file name. Tick the ones to add; the store and edition are filled in from the name when it has one.</p>
      <div class="tk-rel-list">${sc.items.map((it, i) => `<div class="tk-rel" style="display:grid;grid-template-columns:auto 1fr 150px 130px;gap:8px;align-items:center">
        <input type="checkbox" name="on${i}" ${(it.on ?? !(it.imported || it.dup)) ? "checked" : ""}>
        <input name="title${i}" value="${esc(it.title)}" title="${esc(it.path)}">
        <input name="store${i}" value="${esc(it.store)}" placeholder="Store">
        <input name="edition${i}" value="${esc(it.edition || "")}" placeholder="Edition" list="tkEdSug">
        <span></span><span class="muted" style="grid-column:2/5">${it.tracks} track${it.tracks === 1 ? "" : "s"}${it.imported ? " · already added" : ""}${it.dup ? " · another copy of the same tokuten" : ""}${it.subs ? " · has subtitles" : ""} · ${esc(it.path.slice(sc.path.length + 1))}</span></div>`).join("")}</div>
      <datalist id="tkEdSug"><option value="予約特典"><option value="初回限定版"><option value="通常版"></datalist>
      <label class="field"><span>Status</span><select name="status"><option value="have" ${M.status === "want" ? "" : "selected"}>Have</option><option value="want" ${M.status === "want" ? "selected" : ""}>Want</option></select></label>
      <div class="actions"><button type="button" class="btn" data-close>Cancel</button>
        <button class="btn primary" type="submit" ${M.busy || (!M.game && !M.manual) ? "disabled" : ""}>Add tokuten</button></div></form>` : ""}`;
}

async function pickFolder() {
  try {
    const r = await api("/api/pick-folder", { method: "POST", body: { title: "Choose the tokuten folder" }, timeout: 610000 });
    if (!r.path) return;
    M.busy = true; M.err = ""; folderView();
    M.scan = await api("/api/tokuten/scan-folder", { method: "POST", body: { path: r.path } });
  } catch (e) { M.err = e.message; }
  M.busy = false; folderView();
}

function formView() {
  if (M.mode === "folder") { M.choosing = false; return folderView(); }
  const open = $("form[data-save]", body);
  if (open) {                         // keep what was typed through a VNDB search / game change
    M.draft = Object.fromEntries(new FormData(open));
    if (M.manual) M.game = { ...M.game, ...Object.fromEntries(["game_title", "game_title_jp", "brand", "game_released"].filter(k => k in M.draft).map(k => [k, M.draft[k]])) };
  }
  if (!M.game && !M.manual) return searchView();
  const e = { ...(M.entry || {}), ...(M.draft || {}) }, g = M.game || {};
  const relName = r => r.title_jp || r.title;
  const releases = M.releases.map((r, i) => `<div class="tk-rel"><div><b>${esc(relName(r))}</b>
      <span class="muted">${esc([fmtDate(r.released), r.platforms.join("/").toUpperCase(), r.publisher, r.catalog].filter(Boolean).join(" · "))}</span>
      <button type="button" class="link-btn" data-edition="${i}">Use as edition</button></div>
      ${r.hints.length ? `<div class="chips">${r.hints.map((h, j) => `<button type="button" class="chip tag" data-hint="${i}:${j}" title="Use as the tokuten title">${esc(h)}</button>`).join("")}</div>` : ""}</div>`).join("");
  const field = (name, label, val, attrs = "") => `<label class="field"><span>${label}</span><input name="${name}" value="${esc(val || "")}" ${attrs}></label>`;
  body.innerHTML = `${M.game && !M.manual ? gameCard(g, `<button type="button" class="link-btn" data-change>${M.entry && !g.vndb_id ? "Link to VNDB" : "Change game"}</button>`) : ""}
    ${M.err ? `<div class="err">${esc(M.err)}</div>` : ""}
    <form data-save class="tk-form">
      ${M.manual ? `<div class="tk-grid">${field("game_title", "Game title", g.game_title, "required")}${field("game_title_jp", "Japanese title", g.game_title_jp)}
        ${field("brand", "Brand / developer", g.brand)}${field("game_released", "Release date", g.game_released, 'placeholder="YYYY-MM-DD"')}</div>` : ""}
      ${field("title", "Tokuten drama", e.title, 'required placeholder="e.g. 「夜のお茶会」 or Drama CD"')}
      <div class="tk-grid">
        ${field("edition", "Edition / release", e.edition, 'list="tkEditions" placeholder="初回限定版, 通常版, a platform release…"')}
        ${field("store", "Store (if exclusive)", e.store, 'placeholder="アニメイト, Stellaworth…"')}
      </div>
      <datalist id="tkEditions">${M.releases.map(r => `<option value="${esc(relName(r))}">`).join("")}</datalist>
      ${field("official_url", "Official game / product page", e.official_url || g.official_url, 'type="url" placeholder="https://…"')}
      ${M.game || M.entry ? `<div class="row" style="margin:-4px 0 0;display:flex;align-items:center;gap:12px;flex-wrap:wrap"><button type="button" class="btn" data-find-form>🔎 Search for tokuten</button><span class="muted">Reads the official page, its /info/ and product pages for drama bonuses.</span></div>` : ""}
      <div class="tk-grid">
        <label class="field"><span>Status</span><select name="status">
          ${[["want", "Want"], ["have", "Have"], ["", "Not marked"]].map(([v, l]) => `<option value="${v}" ${(e.status ?? "want") === v ?"selected" : ""}>${l}</option>`).join("")}</select></label>
        ${field("folder", "File path", e.folder, 'placeholder="Folder with the audio, if you have it"')}
      </div>
      ${field("note", "Note", e.note)}
      <div class="actions">${M.entry ? `<button type="button" class="btn danger" data-remove style="margin-right:auto">Remove tokuten</button>` : ""}
        <button type="button" class="btn" data-close>Cancel</button>
        <button class="btn primary" type="submit" ${M.busy ? "disabled" : ""}>${M.entry ? "Save" : "Add tokuten"}</button></div>
    </form>
    ${releases ? `<h3 class="tk-gh" style="margin-top:22px">Releases on VNDB</h3>
      <p class="hint" style="margin-top:0">Bonus lines from each release's notes are suggestions: click one to use it as the title.</p>${releases}` : ""}`;
}

/* "Find tokuten": read the game's official page and product pages, list the drama bonuses found per shop. */
async function findTokuten(game, url, back) {
  M = { entry: null, game, manual: false, releases: [], results: null, busy: true, err: "", q: "", mode: "find", scan: null, choosing: false, find: null, back };
  $("#tkTitle", ov).textContent = "Find tokuten on the official page";
  ov.hidden = false;
  body.innerHTML = `<p class="hint">Reading the official page and its product pages…</p>`;
  try {
    const qs = new URLSearchParams({ url: url || game.official_url || "", vndb_id: game.vndb_id || "", game_title: game.game_title || "" });
    M.find = await api("/api/tokuten/find?" + qs);
  } catch (e) { M.err = e.message; }
  M.busy = false;
  findView();
}

function findView() {
  const f = M.find, g = M.game;
  const back = M.back ? `<button type="button" class="btn" data-find-back>← Back</button>` : "";
  if (!f) { body.innerHTML = `<div class="err">${esc(M.err || "Nothing found.")}</div><div class="actions">${back}<button type="button" class="btn" data-close>Close</button></div>`; return; }
  const n = f.items.length;
  body.innerHTML = `<p class="hint" style="margin-top:0"><b>${esc(g.game_title)}</b>: read ${f.pages.length} page${f.pages.length === 1 ? "" : "s"} (${f.pages.map(p => `<a href="${esc(p)}" target="_blank" rel="noopener">${esc(new URL(p).pathname)}</a>`).join(", ")}).
      ${n ? `${n} tokuten drama${n === 1 ? "" : "s"} found; tick the ones to add as Want.` : "No tokuten dramas found on those pages."}</p>
    ${M.err ? `<div class="err">${esc(M.err)}</div>` : ""}
    <form data-find-add class="tk-form">
      <div class="tk-rel-list">${f.items.map((it, i) => `<label class="tk-rel" style="display:grid;grid-template-columns:auto 1fr;gap:10px;align-items:start">
        <input type="checkbox" name="on${i}" ${it.exists ? "" : "checked"}>
        <span><b>${esc(it.title)}</b> ${it.exists ? `<span class="muted">· already added</span>` : ""}
          <span class="muted" style="display:block">${esc([it.store, it.edition].filter(Boolean).join(" · ") || "Edition not named")}${it.note ? " · " + esc(it.note) : ""}</span></span></label>`).join("")}</div>
      <div class="actions">${back}<button type="button" class="btn" data-close>Cancel</button>
        ${n ? `<button class="btn primary" type="submit" ${M.busy ? "disabled" : ""}>Add ticked as Want</button>` : ""}</div></form>`;
}

async function fetchGame(id, fromGroup) {
  M.busy = true; M.err = ""; body.innerHTML = `<p class="hint">Reading the game from VNDB…</p>`;
  try {
    const g = await api("/api/tokuten/vndb/game?id=" + encodeURIComponent(id));
    M.game = { vndb_id: g.vndb_id, game_title: g.title, game_title_jp: g.title_jp, game_released: g.released,
      game_image: g.image_full || g.image, game_nsfw: g.nsfw, brand: g.developer, official_url: g.official_url };
    M.releases = g.releases;
    // the page typed or saved for the previous game isn't this game's: let the new game's own page show
    if (M.draft) delete M.draft.official_url;
    if (M.entry) M.entry = { ...M.entry, official_url: "" };
  } catch (e) {
    M.err = e.message;
    if (!fromGroup) M.game = null;          // from a game's own "+ Tokuten" the stored game still works without VNDB
  }
  M.busy = false;
  formView();
}

ov.addEventListener("click", ev => {
  const t = ev.target;
  if (t.closest("[data-close]")) return closeForm();
  if (t.closest("[data-find-back]")) { const b = M.back; M = b.M; $("#tkTitle", ov).textContent = b.title; return formView(); }
  if (t.closest("[data-find-form]")) {
    const f = $("form[data-save]", body), draft = f ? Object.fromEntries(new FormData(f)) : {};
    const saved = { ...M, draft: { ...(M.draft || {}), ...draft } };
    const game = { ...(M.entry ? pickGame(M.entry) : {}), ...(M.game || {}), ...(M.manual ? Object.fromEntries(["game_title", "game_title_jp", "brand", "game_released"].filter(k => draft[k]).map(k => [k, draft[k]])) : {}) };
    if (!game.game_title) { M.err = "Choose or enter the game first."; return formView(); }
    return findTokuten(game, draft.official_url, { M: saved, title: $("#tkTitle", ov).textContent });
  }
  if (t.closest("[data-pick-folder]")) return pickFolder();
  if (t.closest("[data-choose-game]")) { M.choosing = true; M.q = M.q || M.scan.game_guess; return folderView(); }
  if (t.closest("[data-back]")) {
    if (M.mode !== "folder") { M.game = M.prevGame; M.prevGame = null; return formView(); }
    M.choosing = false; return folderView();
  }
  if (t.closest("[data-remove]")) {
    const e = M.entry, btn = t.closest("[data-remove]");
    if (!btn.dataset.sure) {           // two clicks instead of a browser pop-up, which some browsers block
      btn.dataset.sure = "1"; btn.textContent = "Click again to remove (files on disk stay)";
      return void setTimeout(() => { if (btn.isConnected) { delete btn.dataset.sure; btn.textContent = "Remove tokuten"; } }, 5000);
    }
    return api("/api/tokuten/delete", { method: "POST", body: { id: e.id } })
      .then(() => { closeForm(); toast("Tokuten removed"); return load(); }).catch(err => toast(err.message, true));
  }
  if (t.closest("[data-manual]")) { M.manual = true; M.game = M.game || {}; M.err = ""; return formView(); }
  if (t.closest("[data-change]")) {
    if (M.mode !== "folder") {
      const open = $("form[data-save]", body);          // keep the typed values while the game is searched for
      if (open) M.draft = Object.fromEntries(new FormData(open));
      M.prevGame = M.game; M.manual = false;
    }
    M.game = null; M.releases = []; M.err = ""; if (M.mode === "folder") { M.choosing = true; return folderView(); } return formView();
  }
  const pk = t.closest("[data-pick]");
  if (pk) return fetchGame(M.results[+pk.dataset.pick].vndb_id);
  const h = t.closest("[data-hint]");
  if (h) {
    const [i, j] = h.dataset.hint.split(":").map(Number), r = M.releases[i];
    const f = $("form[data-save]", body).elements;
    f.title.value = r.hints[j];
    if (!f.edition.value) f.edition.value = r.title_jp || r.title;
    return;
  }
  const ed = t.closest("[data-edition]");
  if (ed) { const r = M.releases[+ed.dataset.edition]; $("form[data-save]", body).elements.edition.value = r.title_jp || r.title; }
});

ov.addEventListener("submit", async ev => {
  ev.preventDefault();
  const f = ev.target;
  if (f.matches("[data-search]")) {
    M.q = f.elements.q.value.trim(); M.busy = true; M.err = ""; M.results = null; searchView();
    try { M.results = (await api("/api/tokuten/vndb/search?q=" + encodeURIComponent(M.q))).games; }
    catch (e) { M.err = e.message; }
    M.busy = false; return searchView();
  }
  if (f.matches("[data-find-add]")) {
    const v = new FormData(f), picks = M.find.items.filter((_, i) => v.has("on" + i));
    if (!picks.length) { M.err = "Tick at least one tokuten."; return findView(); }
    M.busy = true; M.err = ""; findView();
    try {
      const rows = [];
      for (const it of picks)
        rows.push(await api("/api/tokuten/add", { method: "POST", body: { ...M.game, official_url: M.game.official_url || M.find.url, title: it.title, store: it.store, edition: it.edition, note: it.note, status: "want" } }));
      const added = rows.filter(r => !r.duplicate).length, twins = rows.length - added;
      const key = gameKey(rows[0] || M.game);
      closeForm();
      const cleared = await reveal(key, rows.map(r => r.id));
      toast([`${added} game tokuten added as Want`, twins ? `${twins} already on the list` : ""].filter(Boolean).join(", ") + cleared);
    } catch (e) { if (!M) return toast(e.message, true); M.busy = false; M.err = e.message; findView(); }
    return;
  }
  if (f.matches("[data-save-folders]")) {
    const v = new FormData(f);
    const items = M.scan.items.map((it, i) => ({ path: it.path, title: (v.get("title" + i) || "").trim() || it.title, store: (v.get("store" + i) || "").trim(), edition: (v.get("edition" + i) || "").trim(), on: v.get("on" + i) })).filter(it => it.on);
    const game = M.manual ? { ...M.game, game_title: v.get("game_title"), game_title_jp: v.get("game_title_jp"), brand: v.get("brand"), game_released: v.get("game_released") } : M.game;
    M.busy = true; M.err = ""; folderView();
    try {
      const r = await api("/api/tokuten/add-folders", { method: "POST", body: { ...game, status: v.get("status"), items } });
      const key = game && (game.vndb_id || (game.game_title && "t:" + game.game_title.toLowerCase()));
      closeForm();
      const cleared = await reveal(key, r.ids || []);
      toast(`${r.added} game tokuten added` + cleared);
    } catch (e) { if (!M) return toast(e.message, true); M.busy = false; M.err = e.message; folderView(); }
    return;
  }
  if (!f.matches("[data-save]")) return;
  const v = Object.fromEntries(new FormData(f));
  const editing = M.entry;
  const payload = { ...(M.game || {}), ...v };
  M.busy = true;
  try {
    if (editing) {
      await api("/api/tokuten/update", { method: "POST", body: { ...payload, id: editing.id } });
      if (M.game && M.game.vndb_id !== editing.vndb_id) {     // linking / changing the game carries to this game's other tokuten
        const old = gameKey(editing);
        for (const x of T.data.entries.filter(x => x.id !== editing.id && gameKey(x) === old))
          await api("/api/tokuten/update", { method: "POST", body: { id: x.id, ...pickGame(M.game) } });
      }
      closeForm(); toast("Saved");
      await load();
      return;
    }
    const row = await api("/api/tokuten/add", { method: "POST", body: payload });
    const key = gameKey(row);
    closeForm();
    const cleared = await reveal(key, [row.id]);
    toast((row.duplicate ? "That tokuten is already on the list" : "Game tokuten added") + cleared);
  } catch (e) { if (!M) return toast(e.message, true); M.busy = false; M.err = e.message; formView(); }
});

views.tokuten = { show() { root.innerHTML = `<div class="tk"><p class="hint">Loading…</p></div>`; load().catch(e => { root.innerHTML = `<div class="tk"><div class="err">${esc(e.message)}</div></div>`; }); } };
})();
