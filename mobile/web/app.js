"use strict";
/* Otome Lite screens. Every data call goes through call(method, args) → phone/api.py.
   Layout: folded (< 600px) shows the list, and an opened item full-screen with a back arrow;
   unfolded shows both panes. Which item is open lives in `state`, not in the layout,
   so folding or unfolding keeps your place. */

const $ = s => document.querySelector(s);
const app = $("#app"), list = $("#list"), detail = $("#detail");
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));
const wide = () => matchMedia("(min-width: 600px)").matches;
const yen = n => n == null ? "" : "¥" + Number(n).toLocaleString("ja-JP");

/* ---------------- bridge */
const waiting = {};
let seq = 0;
window.__resolve = (id, json) => {
  const w = waiting[id];
  delete waiting[id];
  if (!w) return;
  const r = JSON.parse(json);
  r.ok ? w.res(r.data) : w.rej(new Error(r.error || "Something went wrong"));
};
function call(method, args = {}) {
  if (!window.Py) return Promise.reject(new Error("This page runs inside the Otome Lite app."));
  return new Promise((res, rej) => {
    const id = ++seq;
    waiting[id] = {res, rej};
    Py.call(method, JSON.stringify(args), id);
  });
}

/* ---------------- state (tab, filters and source survive a restart; the open item survives folding) */
let saved = {};
try { saved = JSON.parse(localStorage.getItem("lite") || "{}"); } catch (e) { saved = {}; }
const state = {
  tab: saved.tab || "library", libShow: saved.libShow || "all", shopView: saved.shopView || "wish",
  src: saved.src || "rukoji", query: "", q: "", sel: null, sources: [], results: null,
};
function persist() {
  try { localStorage.setItem("lite", JSON.stringify({tab: state.tab, libShow: state.libShow, shopView: state.shopView, src: state.src})); } catch (e) { /* storage off */ }
}

let toastTimer;
function toast(msg) {
  const t = $("#toast");
  t.textContent = msg;
  t.classList.add("show");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => t.classList.remove("show"), 2600);
}
const fail = e => toast(e.message || String(e));

function cover(x, cls = "cover") {
  return x.cover_url ? `<img class="${cls}" src="${esc(x.cover_url)}" alt="" loading="lazy">`
                     : `<div class="${cls}">${esc((x.title || "?").trim()[0])}</div>`;
}

/* ---------------- navigation */
const HEADINGS = {shop: "Shopping", add: "Add a CD", player: "Player"};

function setTab(tab) {
  state.tab = tab;
  state.sel = null;
  state.shopData = null;      // opening Shop again re-checks stale prices, like the PC's tab
  persist();
  render();
  list.scrollTop = 0;
}
function openItem(kind, id) {
  state.sel = {kind, id};
  app.classList.add("open");
  markSelected();
  renderDetail();
  detail.scrollTop = 0;
}
function closeItem() {
  state.sel = null;
  app.classList.remove("open");
  markSelected();
  renderDetail();
}
/* Called by the app for the system Back gesture: true = handled here. */
window.appBack = () => {
  if (state.sel && !wide()) { closeItem(); return true; }
  if (state.sel) { closeItem(); return true; }
  if (state.tab !== "library") { setTab("library"); return true; }
  return false;
};

function markSelected() {
  list.querySelectorAll(".row[data-id]").forEach(r =>
    r.classList.toggle("sel", !!state.sel && r.dataset.kind === state.sel.kind && r.dataset.id == state.sel.id));
}

function render() {
  app.dataset.tab = state.tab;
  app.classList.toggle("open", !!state.sel);
  document.querySelectorAll(".tab").forEach(b => b.classList.toggle("on", b.dataset.tab === state.tab));
  $("#heading").textContent = HEADINGS[state.tab] || "";
  renderList();
  renderDetail();
}

/* ---------------- list pane */
let listToken = 0;
async function renderList(keepScroll = false) {
  const token = ++listToken, top = list.scrollTop;
  try {
    const html = await ({library: libraryList, shop: shopList, add: addList, player: playerList}[state.tab])();
    if (token !== listToken) return;     // a newer render won
    list.innerHTML = html;
    markSelected();
    if (keepScroll) list.scrollTop = top;
  } catch (e) {
    if (token === listToken) list.innerHTML = `<div class="empty"><b>Couldn't load this</b>${esc(e.message)}</div>`;
  }
}

const chips = (name, current, opts) => `<div class="bar">${opts.map(([v, l]) =>
  `<button class="chip ${v === current ? "on" : ""}" data-act="${name}" data-v="${v}">${l}</button>`).join("")}</div>`;

async function libraryList() {
  const rows = await call("library", {query: state.query, show: state.libShow});
  const bar = chips("libShow", state.libShow, [["all", "All"], ["owned", "Owned"], ["wanted", "Not owned"], ["added", "Added here"]]);
  if (!rows.length) {
    return bar + (state.query || state.libShow !== "all"
      ? `<div class="empty"><b>Nothing matches</b>Try another search or filter.</div>`
      : `<div class="empty"><b>Your library shows up here</b>It comes from your PC when the phone syncs at home. CDs you add on the phone appear here straight away.</div>`);
  }
  return bar + rows.map(c => `
    <div class="row" data-kind="cd" data-id="${c.id}">${cover(c)}
      <div class="grow"><div class="t">${esc(c.title)}</div>
        <div class="s">${esc([c.series, c.catalog_no].filter(Boolean).join(" · "))}</div>
        <div class="s">${esc(c.cast.join(", "))}</div>
        <div>${c.owned ? `<span class="pill owned">Owned</span>` : ""}${c.added_here ? `<span class="pill rose">Added here</span>` : ""}${c.wished ? `<span class="pill">On wishlist</span>` : ""}${c.rating ? `<span class="pill">${"★".repeat(c.rating)}</span>` : ""}</div>
      </div></div>`).join("");
}

/* ---- price checks: anything older than stale_hours is re-read when the tab opens, one item at a time */
const prices = {busy: false, done: 0, total: 0};
const isStale = (iso, hours) => !iso || Date.now() - new Date(iso).getTime() > hours * 36e5;

async function checkPrices(force) {
  if (prices.busy || !["wish", "shop"].includes(state.shopView)) return;
  const view = state.shopView, data = state.shopData;
  if (!data || data.view !== view) return;
  const ids = data.items.filter(i => force || isStale(i.checked_at, data.stale_hours || 12)).map(i => view === "wish" ? i.cd_id : i.id);
  if (!ids.length) { if (force) toast("Nothing to check"); return; }
  Object.assign(prices, {busy: true, done: 0, total: ids.length});
  renderList(true);
  for (const id of ids) {
    try { await call(view === "wish" ? "refresh_wish" : "refresh_shop", {id}); } catch (e) { /* the row keeps its last reading */ }
    prices.done++;
    if (state.tab === "shop" && state.shopView === view) {
      renderList(true);
      if (state.sel && state.sel.id == id) renderDetail();
    }
  }
  prices.busy = false;
  if (state.tab === "shop") renderList(true);
}

function priceBar(data) {
  const hint = prices.busy ? `Checking prices… ${prices.done} of ${prices.total}`
    : data.items.length ? `Prices older than ${data.stale_hours || 12} hours are checked when you open this.` : "";
  return `<div class="bar"><button class="btn" data-act="checkPrices">↻ Refresh prices</button><span class="s">${hint}</span></div>`;
}

async function shopList() {
  const bar = chips("shopView", state.shopView, [["wish", "Wishlist"], ["shop", "Shopping list"], ["second", "Second-hand"]]);
  if (state.shopView === "second") return bar + secondList();
  if (state.shopView === "wish") {
    const w = await call("wishlist");
    const fresh = !state.shopData || state.shopData.view !== "wish";
    state.shopData = {view: "wish", items: w.items, stale_hours: w.stale_hours};
    if (fresh) setTimeout(() => checkPrices(false));
    if (!w.items.length) return bar + `<div class="empty"><b>Your wishlist is empty</b>Open a CD in your library and tap Add to wishlist.</div>`;
    return bar + priceBar(state.shopData) + w.items.map(i => `
      <div class="row" data-kind="wish" data-id="${i.cd_id}">${cover(i)}
        <div class="grow"><div class="t">${esc(i.title)}</div><div class="s">${esc(i.series || "")}</div>
          <div>${i.best ? `<span class="price">${yen(i.best.price)}</span> ${i.sale ? `<span class="pill rose">−${i.pct}%</span>` : ""}${i.ends_in != null ? `<span class="pill">ends in ${i.ends_in} d</span>` : ""}${i.under_target ? `<span class="pill owned">≤ your ${yen(i.max_price)}</span>` : ""}`
                         : `<span class="s">Not checked yet</span>`}</div>
        </div></div>`).join("");
  }
  const s = await call("shopping_list");
  const fresh = !state.shopData || state.shopData.view !== "shop";
  state.shopData = {view: "shop", items: s.items, stale_hours: s.stale_hours};
  if (fresh) setTimeout(() => checkPrices(false));
  const form = `<div class="searchrow"><input class="field" id="shopText" placeholder="DLsite link or RJ code" autocomplete="off"><button class="btn main" data-act="shopAdd">Add</button></div>`;
  if (!s.items.length) return bar + form + `<div class="empty"><b>Watch a price</b>Paste a store link or a DLsite RJ / BJ code. Several at once work too.</div>`;
  return bar + form + priceBar(state.shopData) + s.items.map(i => `
    <div class="row" data-kind="shop" data-id="${i.id}">${cover(i)}
      <div class="grow"><div class="t">${esc(i.title || i.url)}</div><div class="s">${esc(i.store)}${i.maker ? " · " + esc(i.maker) : ""}</div>
        <div>${i.price ? `<span class="price">${yen(i.price)}</span> ${i.sale ? `<span class="pill rose">−${i.pct}%</span>` : ""}` : `<span class="s">${i.error ? esc(i.error) : "Not checked yet"}</span>`}</div>
      </div></div>`).join("");
}

/* ---- second-hand: runs only when you press Search (or Find second-hand on an item) */
function secondList() {
  const s = state.second || {};
  const form = `<form class="searchrow" data-act="second"><input class="field" id="shq" type="search" value="${esc(s.query || "")}" placeholder="Title (add cv.name to help matching)" aria-label="Search second-hand for">
    <button class="btn main">Search</button>
    <label class="s check"><input type="checkbox" id="shm" ${s.mercari ? "checked" : ""}> Include Mercari (slower)</label></form>`;
  if (!s.query && !s.loading) return form + `<div class="empty"><b>Look for a used copy</b>Searches Surugaya, Book-Off, Yahoo Auctions and Rakuten when you press Search. Nothing runs by itself.</div>`;
  if (s.loading) return form + `<div class="empty">Searching${s.mercari ? " (Mercari takes a few seconds)" : ""}…</div>`;
  if (s.error) return form + `<div class="empty"><b>Search didn't work</b>${esc(s.error)}</div>`;
  const r = s.result, names = Object.fromEntries(r.stores.map(x => [x.store, x.name]));
  const stores = r.stores.map(x => `<span class="pill ${x.error ? "" : "owned"}" title="${esc(x.error || "")}">${esc(x.name)} ${x.error ? "✕" : x.count}</span>`).join("");
  const links = r.links.map(l => `<a class="pill" href="${esc(l.url)}">${esc(l.name)} ↗</a>`).join("");
  const strong = r.results.filter(x => x.score >= 0.6 && !x.flags.length), weak = r.results.filter(x => !(x.score >= 0.6 && !x.flags.length));
  const row = x => `<a class="row" href="${esc(x.url)}">${x.image ? `<img class="cover" src="${esc(x.image)}" alt="" loading="lazy">` : `<div class="cover">${esc(x.title[0] || "?")}</div>`}
      <div class="grow"><div class="t">${esc(x.title)}</div>
        <div class="s">${esc(names[x.store] || x.store)}${x.condition ? " · " + esc(x.condition) : ""}${x.kind === "auction" ? ` · auction${x.bids ? `, ${x.bids} bids` : ""}` : ""}</div>
        <div><span class="price">${x.total != null ? yen(x.total) : "?"}</span>${x.shipping ? ` <span class="s">incl. ${yen(x.shipping)} postage</span>` : ""}${x.in_stock ? "" : ` <span class="pill">sold</span>`}${x.flags.map(f => `<span class="pill">${esc(f)}</span>`).join("")}</div>
      </div></a>`;
  const best = r.best ? `<div class="sect" style="padding:0 16px">Cheapest clean match</div>${row(r.best)}` : "";
  return form + `<div class="bar">${stores}${links}${s.cached ? `<button class="chip" data-act="secondAgain">Search again</button>` : ""}</div>` + best
    + (strong.length ? `<div class="sect" style="padding:0 16px">Matches</div>` + strong.map(row).join("") : `<div class="empty">No clean matches.</div>`)
    + (weak.length ? (s.showWeak ? `<div class="sect" style="padding:0 16px">Weaker matches</div>` + weak.map(row).join("")
                                 : `<div class="bar"><button class="chip" data-act="showWeak">Show ${weak.length} weaker matches</button></div>`) : "");
}

async function runSecondhand(args) {
  state.second = {...args, loading: true};
  state.shopView = "second";
  state.tab = "shop";
  state.sel = null;
  persist();
  render();
  try {
    const result = await call("secondhand", {query: args.query, cd_id: args.cd_id, mercari: args.mercari, force: args.force});
    state.second = {...args, query: result.query, result, cached: result.stores.some(x => x.cached)};
  } catch (e) {
    state.second = {...args, error: e.message};
  }
  if (state.tab === "shop") renderList();
}

async function addList() {
  if (!state.sources.length) state.sources = (await call("status")).sources.filter(s => s.search);
  const opts = state.sources.map(s => `<option value="${esc(s.key)}" ${s.key === state.src ? "selected" : ""}>${esc(s.name)}</option>`).join("");
  const form = `<form class="searchrow" data-act="search"><select class="field" id="src" aria-label="Where to search">${opts}</select>
    <input class="field" id="q" type="search" value="${esc(state.q)}" placeholder="Series, title, link or RJ code" aria-label="Search for"><button class="btn main">Search</button></form>`;
  const r = state.results;
  if (!r) return form + `<div class="empty"><b>Find a CD to add</b>Search a live site, or paste a store link or DLsite RJ code. It works away from home; CDs you add wait for a quick review on your PC.</div>`;
  if (r.loading) return form + `<div class="empty">Searching…</div>`;
  if (r.error) return form + `<div class="empty"><b>Search didn't work</b>${esc(r.error)}</div>`;
  const series = r.series.map(s => `<div class="row" data-act="openSeries" data-id="${esc(s.id)}"><div class="cover">❖</div>
      <div class="grow"><div class="t">${esc(s.name)}</div><div class="s">Series${s.count ? ` · ${s.count} releases` : ""}${s.name_jp && s.name_jp !== s.name ? " · " + esc(s.name_jp) : ""}</div></div></div>`).join("");
  if (!r.releases.length && !series) return form + `<div class="empty"><b>No releases found</b>Try the Japanese title, or another source.</div>`;
  const label = {in_library: "In library", added_away: "Added here", added: "Added here"};
  const fresh = r.releases.filter(x => x.status === "new").length;
  return form + (r.title ? `<div class="bar"><b>${esc(r.title)}</b></div>` : "")
    + `<div class="bar s">${r.series.length ? `${r.series.length} series · ` : ""}${r.releases.length} release${r.releases.length === 1 ? "" : "s"}`
    + `${fresh > 1 ? ` <button class="btn" data-act="addAll">Add all ${fresh} new</button>` : ""}</div>` + series + r.releases.map(x => `
    <div class="row" data-kind="result" data-id="${x.i}">${cover(x)}
      <div class="grow"><div class="t">${esc(x.title)}</div>
        <div class="s">${esc([x.series, x.catalog_no, x.release_date].filter(Boolean).join(" · "))}</div>
        <div class="s">${esc(x.cast.join(", "))}</div>
        <div>${x.status === "new" ? `<button class="btn" data-act="addResult" data-i="${x.i}">Add to library</button>` : `<span class="pill rose">${label[x.status]}</span>`}</div>
      </div></div>`).join("");
}

async function playerList() {
  return `<div class="empty"><b>The Player streams from your PC</b>It works when the phone is on the same Wi-Fi as your PC.</div>`;
}

/* ---------------- detail pane */
let detailToken = 0;
async function renderDetail() {
  const token = ++detailToken, sel = state.sel;
  if (!sel) { detail.innerHTML = wide() ? `<div class="empty">${placeholder()}</div>` : ""; return; }
  try {
    const html = await ({cd: cdDetail, wish: wishDetail, shop: shopDetail, result: resultDetail}[sel.kind])(sel.id);
    if (token === detailToken) detail.innerHTML = `<div class="d"><button class="back" data-act="back">‹ Back</button>${html}</div>`;
  } catch (e) {
    if (token === detailToken) detail.innerHTML = `<div class="d"><button class="back" data-act="back">‹ Back</button><div class="empty"><b>Couldn't open this</b>${esc(e.message)}</div></div>`;
  }
}
function placeholder() {
  return {library: "Pick a CD to see it here", shop: "Pick an item to see its prices", add: "Search a source, then add what you find",
          player: ""}[state.tab] || "";
}

async function cdDetail(id) {
  const c = await call("cd", {id});
  const stars = [1, 2, 3, 4, 5].map(n => `<button class="${n <= c.rating ? "on" : ""}" data-act="rate" data-v="${n}" aria-label="${n} stars">★</button>`).join("");
  const tracks = (c.tracks || []).map(t => `<div class="track"><span>${esc(t.no ?? "")} ${esc(t.title)}</span><span class="s">${esc(t.duration || "")}</span></div>`).join("");
  return `<div class="dhead">${cover(c)}<div class="grow">
      <div class="dtitle">${esc(c.title)}</div>
      ${c.title_jp && c.title_jp !== c.title ? `<div class="s">${esc(c.title_jp)}</div>` : ""}
      <div class="s">${esc([c.series, c.catalog_no, c.release_date].filter(Boolean).join(" · "))}</div>
      <div class="stars">${stars}</div></div></div>
    <div class="actions">
      <button class="btn ${c.owned ? "main" : ""}" data-act="owned">${c.owned ? "Owned ✓" : "Mark owned"}</button>
      <button class="btn ${c.wished ? "main" : ""}" data-act="wish">${c.wished ? "On wishlist" : "Add to wishlist"}</button>
      <button class="btn ${c.favorite ? "main" : ""}" data-act="fav" aria-label="Favourite">${c.favorite ? "♥" : "♡"}</button>
    </div>
    ${c.added_here ? `<div class="s">Added on the phone. It waits for review on your PC at the next sync.</div>` : ""}
    ${c.cast.length ? `<div class="sect">Cast</div><div>${esc(c.cast.join(", "))}</div>` : ""}
    <div class="sect">Notes <span class="saved" id="savedNote"></span></div>
    <textarea class="field" id="notes" placeholder="Your notes">${esc(c.notes || "")}</textarea>
    ${tracks ? `<div class="sect">Tracks</div>${tracks}` : ""}
    ${c.source_url ? `<div class="sect">Source</div><a href="${esc(c.source_url)}">${esc(c.source_url)}</a>` : ""}`;
}

async function wishDetail(id) {
  const w = await call("wishlist");
  const i = w.items.find(x => x.cd_id == id);
  if (!i) throw new Error("That CD isn't on the wishlist any more");
  const links = i.links.map(l => `<div class="track"><a href="${esc(l.url)}">${esc(l.store_name || l.store)}</a>
      <span>${l.price ? `<span class="price">${yen(l.price)}</span>${l.pct ? ` <span class="pill rose">−${l.pct}%</span>` : ""}` : `<span class="s">${esc(l.error || "Not checked yet")}</span>`}</span></div>`).join("");
  const hist = i.history.slice().reverse().map(h => `<div class="track"><span class="s">${esc((h.seen_at || "").slice(0, 10))} · ${esc(h.store_name || h.store)}</span><span>${yen(h.price)}</span></div>`).join("");
  return `<div class="dhead">${cover(i)}<div class="grow"><div class="dtitle">${esc(i.title)}</div><div class="s">${esc(i.series || "")}</div>
      ${i.best ? `<div style="margin-top:6px"><span class="price">${yen(i.best.price)}</span> at ${esc(i.best.store_name || i.best.store)}</div>` : ""}</div></div>
    <div class="actions"><button class="btn main" data-act="bought" data-id="${i.cd_id}">Bought it</button>
      <button class="btn" data-act="checkOne" data-id="${i.cd_id}">↻ Check prices</button>
      <button class="btn" data-act="findUsed" data-cd="${i.cd_id}">Find second-hand</button>
      <button class="btn" data-act="toCd" data-id="${i.cd_id}">Open CD</button>
      <button class="btn" data-act="unwish" data-id="${i.cd_id}">Remove</button></div>
    <div class="sect">Stores</div>${links || `<div class="s">No store links yet.</div>`}
    ${hist ? `<div class="sect">Price history</div>${hist}` : ""}`;
}

async function shopDetail(id) {
  const s = await call("shopping_list");
  const i = s.items.find(x => x.id == id);
  if (!i) throw new Error("That item isn't on the list any more");
  const hist = i.history.slice().reverse().map(h => `<div class="track"><span class="s">${esc((h.seen_at || "").slice(0, 10))}</span><span>${yen(h.price)}</span></div>`).join("");
  return `<div class="dhead">${cover(i)}<div class="grow"><div class="dtitle">${esc(i.title || i.url)}</div>
      <div class="s">${esc(i.store)}${i.maker ? " · " + esc(i.maker) : ""}</div>
      ${i.price ? `<div style="margin-top:6px"><span class="price">${yen(i.price)}</span>${i.sale ? ` <span class="pill rose">−${i.pct}%</span>` : ""}</div>` : `<div class="s">Not checked yet</div>`}</div></div>
    <div class="actions"><a class="btn" href="${esc(i.url)}">Open store page</a>
      <button class="btn" data-act="checkOne" data-id="${i.id}">↻ Check price</button>
      <button class="btn" data-act="findUsed" data-q="${esc(i.title || "")}">Find second-hand</button>
      <button class="btn" data-act="shopRemove" data-id="${i.id}">Remove</button></div>
    ${hist ? `<div class="sect">Price history</div>${hist}` : ""}`;
}

async function resultDetail(i) {
  const x = state.results && state.results.releases.find(r => r.i == i);
  if (!x) throw new Error("Search again to see this release");
  return `<div class="dhead">${cover(x)}<div class="grow"><div class="dtitle">${esc(x.title)}</div>
      <div class="s">${esc([x.series, x.catalog_no, x.release_date].filter(Boolean).join(" · "))}</div>
      <div class="s">${esc(x.cast.join(", "))}</div></div></div>
    <div class="actions">${x.status === "new" ? `<button class="btn main" data-act="addResult" data-i="${x.i}">Add to library</button>` : `<span class="pill rose">${x.status === "in_library" ? "In library" : "Added here"}</span>`}</div>
    ${x.source_url ? `<a href="${esc(x.source_url)}">${esc(x.source_url)}</a>` : ""}`;
}

/* ---------------- actions */
async function act(el, ev) {
  const a = el.dataset.act, id = state.sel && state.sel.id;
  switch (a) {
    case "libShow": state.libShow = el.dataset.v; persist(); return renderList();
    case "shopView": state.shopView = el.dataset.v; state.sel = null; persist(); return render();
    case "back": return closeItem();
    case "rate": await call("edit", {id, fields: {rating: +el.dataset.v}}); break;
    case "owned": { const c = await call("cd", {id}); await call("edit", {id, fields: {owned: !c.owned}}); break; }
    case "fav": { const c = await call("cd", {id}); await call("edit", {id, fields: {favorite: !c.favorite}}); break; }
    case "wish": { const c = await call("cd", {id}); await call("wish", {id, on: !c.wished}); toast(c.wished ? "Removed from wishlist" : "Added to wishlist"); break; }
    case "bought": await call("bought", {id: el.dataset.id}); toast("Marked owned"); state.sel = null; return render();
    case "unwish": await call("wish", {id: el.dataset.id, on: false}); toast("Removed from wishlist"); state.sel = null; return render();
    case "toCd": state.tab = "library"; persist(); render(); return openItem("cd", el.dataset.id);
    case "shopRemove": await call("shop_remove", {id: el.dataset.id}); toast("Removed"); state.sel = null; return render();
    case "checkPrices": return checkPrices(true);
    case "checkOne": {
      el.textContent = "Checking…";
      await call(state.shopView === "wish" ? "refresh_wish" : "refresh_shop", {id: el.dataset.id});
      break;
    }
    case "findUsed": {
      const mercari = !!(state.second && state.second.mercari);
      return runSecondhand(el.dataset.cd ? {cd_id: el.dataset.cd, query: "", mercari} : {query: el.dataset.q, mercari});
    }
    case "secondAgain": return runSecondhand({...state.second, result: undefined, force: true});
    case "showWeak": state.second.showWeak = true; return renderList(true);
    case "openSeries": {
      state.results = {loading: true};
      renderList();
      try { state.results = await call("series", {source: state.src, id: el.dataset.id}); }
      catch (e) { state.results = {error: e.message}; }
      return renderList();
    }
    case "addAll": {
      const r = await call("add_all_new");
      state.results.releases.forEach(x => { if (x.status === "new") x.status = "added"; });
      toast(`Added ${r.added}. They wait for review on your PC.`);
      return renderList(true);
    }
    case "shopAdd": {
      const text = $("#shopText").value.trim();
      if (!text) return toast("Paste a link or code first");
      const r = await call("shop_add", {text});
      toast(r.added.length ? `Added ${r.added.length}` : r.duplicates.length ? "Already on the list" : "Couldn't read that link or code");
      return renderList();
    }
    case "addResult": {
      ev.stopPropagation();
      const r = await call("add_result", {i: el.dataset.i});
      const x = state.results.releases.find(z => z.i == el.dataset.i);
      if (x) x.status = r.status;
      toast(r.status === "added" ? "Added. It waits for review on your PC." : r.status === "in_library" ? "Already in your library" : "Already added here");
      await renderList(true);
      return renderDetail();
    }
    default: return;
  }
  renderDetail();
  renderList(true);
}

document.addEventListener("click", ev => {
  const tab = ev.target.closest(".tab");
  if (tab) return setTab(tab.dataset.tab);
  const el = ev.target.closest("[data-act]");
  if (el && el.tagName !== "FORM") { ev.preventDefault(); return act(el, ev).catch(fail); }
  const row = ev.target.closest(".row[data-kind]");
  if (row) openItem(row.dataset.kind, row.dataset.id);
});

document.addEventListener("submit", async ev => {
  ev.preventDefault();
  if (ev.target.dataset.act === "second") {
    const query = $("#shq").value.trim();
    if (query.length < 2) return toast("Type a title to search for");
    $("#shq").blur();
    return runSecondhand({query, mercari: $("#shm").checked});
  }
  if (ev.target.dataset.act !== "search") return;
  state.src = $("#src").value;
  state.q = $("#q").value.trim();
  persist();
  if (!state.q) return toast("Type something to search for");
  $("#q").blur();
  state.results = {loading: true};
  state.sel = null;
  render();
  try { state.results = await call("search", {source: state.src, query: state.q}); }
  catch (e) { state.results = {error: e.message}; }
  renderList();
});

/* notes save when you leave the box */
document.addEventListener("focusout", ev => {
  if (ev.target.id !== "notes" || !state.sel) return;
  call("edit", {id: state.sel.id, fields: {notes: ev.target.value}})
    .then(() => { const s = $("#savedNote"); if (s) s.textContent = "Saved"; renderList(true); }).catch(fail);
});

let searchTimer;
$("#libSearch").addEventListener("input", ev => {
  clearTimeout(searchTimer);
  searchTimer = setTimeout(() => { state.query = ev.target.value.trim(); renderList(); }, 200);
});

/* folding/unfolding: the layout changes, the open item doesn't; only the empty-pane hint needs redrawing */
matchMedia("(min-width: 600px)").addEventListener("change", () => { if (!state.sel) renderDetail(); });

render();
