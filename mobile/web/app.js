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
  const done = new Promise((res, rej) => {
    const id = ++seq;
    waiting[id] = {res, rej};
    Py.call(method, JSON.stringify(args), id);
  });
  if (typeof CHANGES !== "undefined" && CHANGES.has(method)) done.then(() => syncSoon(), () => {});
  return done;
}

/* ---------------- state (tab, filters and source survive a restart; the open item survives folding) */
let saved = {};
try { saved = JSON.parse(localStorage.getItem("lite") || "{}"); } catch (e) { saved = {}; }
const state = {
  tab: saved.tab || "library", libShow: saved.libShow || "all", shopView: saved.shopView || "wish",
  src: saved.src || "rukoji", learn: saved.learn === true,
  lang: ["ja", "both", "en"].includes(saved.lang) ? saved.lang : "both",      // subtitle language in the Player
  query: "", q: "", sel: null, sources: [], results: null,
  pc: {paired: false, online: false},       // the PC at home (Maintenance > Pair mobile)
  now: null,                                // what the Player is playing: {id, title, tracks, idx, segments}
};
function persist() {
  try { localStorage.setItem("lite", JSON.stringify({tab: state.tab, libShow: state.libShow, shopView: state.shopView, src: state.src, learn: state.learn, lang: state.lang})); } catch (e) { /* storage off */ }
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

// A web cover first, else (or if that link is dead) the PC's cover file when at home, else the title's letter
function cover(x, cls = "cover") {
  const letter = esc((x.title || "?").trim()[0] || "?");
  const pc = x.pc_id != null && state.pc && state.pc.online && state.pc.media ? `${state.pc.media}/cover/${x.pc_id}` : "";
  const srcs = [x.cover_url, pc].filter(Boolean);
  if (!srcs.length) return `<div class="${cls}">${letter}</div>`;
  return `<img class="${cls}" src="${esc(srcs[0])}" data-next="${esc(srcs[1] || "")}" data-letter="${letter}" alt="" loading="lazy">`;
}
document.addEventListener("error", e => {          // capture: <img> errors don't bubble
  const img = e.target;
  if (!(img instanceof HTMLImageElement) || !("letter" in img.dataset)) return;
  if (img.dataset.next) { img.src = img.dataset.next; img.dataset.next = ""; return; }
  const box = document.createElement("div");
  box.className = img.className;
  box.textContent = img.dataset.letter;
  img.replaceWith(box);
}, true);

/* ---------------- navigation */
const HEADINGS = {shop: "Shopping", add: "Add a CD", player: "Player", diary: "Diary"};

function setTab(tab) {
  state.tab = tab;
  state.sel = null;
  state.shopData = null;      // opening Shop again re-checks stale prices, like the PC's tab
  persist();
  render();
  list.scrollTop = 0;
}
/* The + in the menu isn't a section: it adds whatever belongs to the section you're in.
   Library and Player: find a CD to add. Diary: a new entry on the chosen day. Shop: a price to watch. */
const PLUS = {library: "Add CD", add: "Add CD", player: "Add CD", diary: "New entry", shop: "Add item"};
async function plus() {
  if (state.tab === "diary") return dyNew();
  if (state.tab === "shop") {
    state.shopView = "shop";
    state.sel = null;
    persist();
    render();
    await renderList(true);
    const f = $("#shopText");
    if (f) f.focus();
    return;
  }
  if (state.tab !== "add") { setTab("add"); await renderList(); }
  const q = $("#q");
  if (q) q.focus();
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
  if (pk.open) { closePicker(); return true; }
  if (state.sel && !wide()) { closeItem(); return true; }
  if (state.sel) { closeItem(); return true; }
  if (state.tab !== "library") { setTab("library"); return true; }
  return false;
};

function markSelected() {
  list.querySelectorAll(".row[data-id]").forEach(r =>
    r.classList.toggle("sel", !!state.sel && r.dataset.kind === state.sel.kind && r.dataset.id == state.sel.id));
}

/* ---------------- the PC at home */
function showConn() {
  const c = $("#conn"), p = state.pc;
  c.textContent = p.online ? "Home" : p.paired ? "Away" : "Connect";
  c.classList.toggle("home", !!p.online);
  c.title = p.online ? `Connected to ${p.pc_name}` : p.paired ? `${p.pc_name} isn't reachable` : "Connect to your PC";
}

/* Android 17+ asks the user before an app may reach other devices on the Wi-Fi */
let lanWaiting = null;
window.__localNetwork = ok => { if (lanWaiting) { lanWaiting(ok); lanWaiting = null; } };
function localNetwork() {
  if (!window.Py || !Py.hasLocalNetwork || Py.hasLocalNetwork()) return Promise.resolve(true);
  return new Promise(res => { lanWaiting = res; Py.askLocalNetwork(); });
}
const NO_LAN = "The phone needs permission to reach devices on your Wi-Fi. Allow \"Nearby devices\" for Otome Lite in Settings.";

/* Is the PC there? When it is, sync straight away so the library list is current. */
async function checkPc(sync) {
  if (window.Py && Py.hasLocalNetwork && !Py.hasLocalNetwork()) {     // never prompt by itself; Connect asks
    try { state.pc = {...(await call("pc_status")), online: false}; } catch (e) { /* keep */ }
    return showConn();
  }
  try { state.pc = await call("pc_status"); } catch (e) { state.pc = {paired: false, online: false}; }
  showConn();
  if (sync && state.pc.online) await syncNow();
  if (state.pc.online && !dl.running) {                // home again: unfinished copies carry on
    try {
      const s = await call("dl_status");
      if (s.failed) await call("dl_retry");
      if (s.queued || s.failed) runDownloads();
    } catch (e) { /* next time */ }
  }
}

/* One sync: send what changed, take the library list back, then see what waits for review.
   The first time this session that something waits, the review opens by itself. */
let syncing = null, reviewShown = false;
function syncNow() {
  if (syncing) return syncing;
  syncing = (async () => {
    try {
      const r = await call("pc_sync");
      if (r.dropped.length) toast(`${r.dropped.length} CD${r.dropped.length > 1 ? "s" : ""} you added weren't kept on the PC`);
      state.reviews = await call("pc_reviews");
      if (state.reviews.length && !reviewShown && !state.sel) {
        reviewShown = true;
        state.tab = "library";
        render();
        openItem("review", 0);
      } else {
        renderList(true);
        if (state.sel && ["pc", "review"].includes(state.sel.kind)) renderDetail();
      }
    } catch (e) {
      if (e.message.includes("reach")) { state.pc.online = false; showConn(); }
    } finally { syncing = null; }
  })();
  return syncing;
}

/* Changes made at home reach the PC a few seconds later, without a button */
let syncTimer;
function syncSoon() {
  if (!state.pc.online) return;
  clearTimeout(syncTimer);
  syncTimer = setTimeout(syncNow, 3000);
}
const CHANGES = new Set(["edit", "wish", "bought", "add_result", "add_all_new", "shop_add", "shop_remove", "diary_save", "diary_delete"]);

function render() {
  app.dataset.tab = state.tab;
  showConn();
  app.classList.toggle("open", !!state.sel);
  document.querySelectorAll(".tab").forEach(b => b.classList.toggle("on", b.dataset.tab === state.tab));
  $("#heading").textContent = HEADINGS[state.tab] || "";
  $("#plusLbl").textContent = PLUS[state.tab] || "Add";
  renderList();
  renderDetail();
}

/* ---------------- list pane */
let listToken = 0;
async function renderList(keepScroll = false) {
  const token = ++listToken, top = list.scrollTop;
  try {
    const html = await ({library: libraryList, shop: shopList, add: addList, player: playerList, diary: diaryList}[state.tab])();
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
  const waitingN = state.pc.online ? (state.reviews || []).length : 0;
  const bar = (waitingN ? `<div class="row" data-act="openReview"><div class="cover">✓</div><div class="grow">
      <div class="t">${waitingN} CD${waitingN > 1 ? "s" : ""} you added ${waitingN > 1 ? "are" : "is"} waiting for review</div>
      <div class="s">Decide here or on the PC's Phone page</div></div></div>` : "")
    + chips("libShow", state.libShow, [["all", "All"], ["owned", "Owned"], ["wanted", "Not owned"], ["added", "Added here"]]);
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
        <div>${c.owned ? `<span class="pill owned">Owned</span>` : ""}${c.added_here ? `<span class="pill rose">Added here</span>` : ""}${c.wished ? `<span class="pill">On wishlist</span>` : ""}${listenPill(c)}${diffPill(c.jiten)}${c.rating ? `<span class="pill">${"★".repeat(c.rating)}</span>` : ""}</div>
        ${diffLine(c.jiten)}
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
  if (!ids.length) { if (force) toast("Nothing to check"); return alertsSeen(); }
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
  alertsSeen();
}

/* ---- price alerts: a daily check while the app is closed (PriceAlerts.java + phone/alerts.py).
   What the Shop tab has shown you isn't notified again. */
let notifyWaiting = null;
window.__notify = ok => { if (notifyWaiting) { notifyWaiting(ok); notifyWaiting = null; } };
const alertsSeen = () => { if (state.alerts) call("alerts_seen").catch(() => {}); };
// Acts at once: the button and Android's question don't wait for Python, which may be busy
// re-checking prices one by one (that redraws the list, so a tap mid-redraw can be lost).
function showBell() {
  document.querySelectorAll('[data-act="alerts"]').forEach(b => {
    b.classList.toggle("main", state.alerts);
    b.textContent = state.alerts ? "🔔 Alerts on" : "🔕 Price alerts";
  });
}
async function setAlerts(on) {
  state.alerts = on;
  showBell();
  const asked = on && window.Py && Py.priceAlerts ? new Promise(res => { notifyWaiting = res; }) : null;
  if (window.Py && Py.priceAlerts) Py.priceAlerts(on, true);
  const saved = call("alerts_set", {on}).catch(e => { toast("Couldn't save price alerts: " + e.message, true); });
  if (asked && !(await asked)) toast("Android didn't allow notifications: allow them for Otome Lite in Settings › Apps", true);
  else toast(on ? "Price alerts on: prices are checked once a day, even with the app closed" : "Price alerts off");
  await saved;
  if (state.tab === "shop") renderList(true);
}
// a tapped alert: Shop tab, that list, that item
window.__open = () => {
  const o = window.Py && Py.takeOpen ? Py.takeOpen() : "";
  const [kind, id] = o.split(":");
  if (!["wish", "shop"].includes(kind)) return;
  state.shopView = kind;
  setTab("shop");
  openItem(kind, id);
};

function priceBar(data) {
  const hint = prices.busy ? `Checking prices… ${prices.done} of ${prices.total}`
    : data.items.length ? `Prices older than ${data.stale_hours || 12} hours are checked when you open this.` : "";
  const off = state.alerts && window.Py && Py.canNotify && !Py.canNotify();
  const bell = `<button class="btn ${state.alerts ? "main" : ""}" data-act="alerts" title="${state.alerts ? "Turn price alerts off" : "Get a notification for sales, prices at or under yours, and sales about to end"}">${state.alerts ? "🔔 Alerts on" : "🔕 Price alerts"}</button>`;
  return `<div class="bar"><button class="btn" data-act="checkPrices">↻ Refresh prices</button>${bell}<span class="s">${off ? "Notifications are off for Otome Lite in Android's settings." : hint}</span></div>`;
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

const mb = n => `${Math.max(0.1, (n || 0) / 1e6).toFixed(n > 1e8 ? 0 : 1)} MB`;

async function playerList() {
  const st = await call("dl_status");
  try { state.laterCount = (await call("anki_status")).later; } catch (e) { /* not answered */ }
  dl.status = st;
  const onPhone = st.cds || {};
  const offlineOnly = !state.pc.online || state.playShow === "downloaded";
  let rows;
  if (offlineOnly) {
    rows = await call("offline_list");
    if (!rows.length) {
      return state.pc.online
        ? playerBar(st) + `<div class="empty"><b>Nothing on the phone yet</b>Open a CD and tap ⤓ Download to phone to listen without the PC.</div>`
        : `<div class="empty"><b>Nothing to play away from home</b>At home, open a CD and tap ⤓ Download to phone; it then plays here without the PC.
           <p><button class="btn main" data-act="openPc">${state.pc.paired ? "Check the connection" : "Connect to PC"}</button></p></div>`;
    }
  } else {
    rows = await call("player_list");
    if (!rows.length) return playerBar(st) + `<div class="empty"><b>No CDs with audio yet</b>CDs show up here once their audio folder is linked on the PC (Scan folder or the Player tab there).</div>`;
  }
  return playerBar(st) + rows.map(c => {
    const d = onPhone[c.id];
    return `<div class="row" data-kind="play" data-id="${c.id}">${cover(c)}
      <div class="grow"><div class="t">${esc(c.title)}</div>
        <div class="s">${esc([c.series, c.catalog_no].filter(Boolean).join(" · "))}</div>
        <div>${d ? `<span class="pill owned">⤓ ${d.tracks} on phone · ${mb(d.bytes)}</span>` : ""}${state.now && state.now.id == c.id ? `<span class="pill rose">Playing</span>` : ""}${listenPill(c)}</div>
      </div></div>`;
  }).join("");
}

function playerBar(st) {
  const chipsHtml = state.pc.online
    ? chips("playShow", state.playShow || "all", [["all", `On ${state.pc.pc_name}`], ["downloaded", "Downloaded"]]) : "";
  const used = st.bytes ? `Downloads use ${mb(st.bytes)} in Downloads › OtomePlayer.` : "";
  const later = state.laterCount && state.pc.online
    ? `<div class="bar"><button class="btn main" data-act="mineLater">⛏ ${state.laterCount} saved line${state.laterCount > 1 ? "s" : ""} to mine</button></div>`
    : state.laterCount ? `<div class="bar s">⛏ ${state.laterCount} saved line${state.laterCount > 1 ? "s" : ""}: they open here at home.</div>` : "";
  return chipsHtml + later + `<div class="bar s" id="dlLine">${dlLine() || used}</div>`;
}

/* ---------------- offline albums: copying chosen tracks into Download/OtomePlayer */
const dl = {running: false, current: null, status: null};
let savedWaiting = null;
window.__saved = (id, ok, uri, size, error) => { if (savedWaiting) { const r = savedWaiting; savedWaiting = null; r({ok, uri, size, error}); } };
const saveOne = f => new Promise(res => { savedWaiting = res; Py.saveFile(f.id, f.url, f.folder, f.filename, f.mime); });

function dlLine() {
  const s = dl.status;
  if (dl.current) return `⤓ Copying ${esc(dl.current.name || dl.current.filename)}${s && s.queued > 1 ? ` · ${s.queued - 1} more after this` : ""}`;
  if (s && s.failed) return `${s.failed} file${s.failed > 1 ? "s" : ""} didn't copy. <button class="chip" data-act="dlRetry">Try again</button>`;
  return "";
}
function showDl() {
  const line = $("#dlLine");
  if (line && dlLine()) line.innerHTML = dlLine();
  if (state.sel && state.sel.kind === "dl") renderDetail();
}

/* one file at a time while the PC is reachable; whatever's left continues next time you're home */
async function runDownloads() {
  if (dl.running || !state.pc.online || !window.Py || !Py.saveFile) return;
  dl.running = true;
  try {
    for (;;) {
      const f = await call("dl_next");
      if (!f) break;
      dl.current = f;
      showDl();
      const r = await saveOne(f);
      dl.status = await call(r.ok ? "dl_done" : "dl_failed", r.ok ? {id: f.id, uri: r.uri, size: r.size} : {id: f.id, error: r.error});
      if (!r.ok && /reach|connect|timed? ?out|refused|unreachable|EHOSTUNREACH|ENETUNREACH/i.test(r.error)) {
        state.pc.online = false;
        showConn();
        break;
      }
    }
  } finally {
    dl.running = false;
    dl.current = null;
    try { dl.status = await call("dl_status"); } catch (e) { /* keep the last one */ }
    if (dl.status && !dl.status.queued && !dl.status.failed && dl.status.done) toast("Copied to the phone");
    showDl();
    if (state.tab === "player") renderList(true);
  }
}

/* files deleted in Files (or unreadable after a reinstall) stop counting as downloaded */
async function checkSavedFiles() {
  if (!window.Py || !Py.missingFiles) return;
  try {
    const uris = await call("dl_saved");
    const gone = JSON.parse(Py.missingFiles(JSON.stringify(uris)));
    if (gone.length) await call("dl_missing", {uris: gone});
  } catch (e) { /* checked again next time */ }
}

/* the Download to phone sheet: choose Phone copy or Original, tick tracks, see sizes */
async function dlDetail(id) {
  const p = await call("dl_plan", {id});
  if (p.error) throw new Error(p.error);
  const mode = state.dlMode || p.mode, todo = p.tracks.filter(t => t.on_phone !== "done");
  const sum = key => p.tracks.filter(t => t.on_phone !== "done").reduce((a, t) => a + (key === "size_phone" || !t.playable ? t.size_phone : t.size_original), 0);
  const choice = (m, label, size, note) => `<label class="pick ${mode === m ? "on" : ""}"><input type="radio" name="dlmode" value="${m}" ${mode === m ? "checked" : ""} ${m === "phone" && !p.ffmpeg ? "disabled" : ""}>
      <span><b>${label}</b> · ${mb(size)}<br><span class="s">${note}</span></span></label>`;
  const onPhone = p.tracks.filter(t => t.on_phone === "done");
  return `<div class="dtitle">Download to phone</div>
    <div class="s">${esc(p.title)} → Downloads › OtomePlayer. Subtitles come along with their tracks.</div>
    ${todo.length ? `<div class="sect">How</div>
      ${choice("phone", "Phone copy", sum("size_phone"), p.ffmpeg ? "Opus 96 kbps: small, sounds the same for drama. Made on the PC as it copies." : "Needs FFmpeg on the PC (Maintenance › Tools & catalogs there).")}
      ${choice("original", "Original", sum("size_original"), "The files exactly as they are on the PC. Formats the phone can't play still come as phone copies.")}
      <div class="sect">Tracks</div>
      ${p.tracks.map(t => `<label class="ptrack" style="cursor:pointer"><span><input type="checkbox" class="dlpick" value="${esc(t.path)}" ${t.on_phone === "done" ? "disabled" : "checked"}>
          ${esc(t.name)}${t.subtitles.length ? " ·字" : ""}${t.playable ? "" : " (phone copy)"}</span>
          <span class="s">${t.on_phone === "done" ? "✓ on phone" : t.on_phone === "queued" ? "waiting" : mb(mode === "phone" || !t.playable ? t.size_phone : t.size_original)}</span></label>`).join("")}
      <div class="actions"><button class="btn main" data-act="dlStart" data-id="${id}">⤓ Download</button></div>` : `<div class="s" style="margin-top:12px">Every track is on the phone.</div>`}
    <div class="s" id="dlLine">${dlLine()}</div>
    ${onPhone.length ? `<div class="sect">On the phone</div><div>${onPhone.length} track${onPhone.length > 1 ? "s" : ""}</div>
      <div class="actions"><button class="btn" data-act="dlRemove" data-id="${id}">Remove from phone</button></div>` : ""}`;
}

/* ---------------- player: one <audio> for the whole app */
const audio = $("#audio");
const clock = s => !isFinite(s) ? "0:00" : `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}`;

/* Which lines the Player shows: Japanese, English, or Japanese with English under it (twinLines).
   Learning always shows the Japanese, since that's what you mine. */
function shownLines(n) {
  if (!n.segments.length) return n.segEn;
  return state.lang === "en" && !state.learn && n.segEn.length ? n.segEn : n.segments;
}
function twinLines(n) {
  const en = n.segEn, ja = n.segments;
  if (!en.length || state.lang === "ja") return [];
  // the PC makes English cues from the Japanese ones, so they pair up by position; hand-made files pair by time
  if (en.length === ja.length) return en.map(s => s.text);
  return ja.map(l => {
    let lo = 0, hi = en.length - 1, at = -1;
    while (lo <= hi) { const mid = (lo + hi) >> 1; if ((en[mid].start ?? Infinity) <= (l.start ?? Infinity) + 0.05) { at = mid; lo = mid + 1; } else hi = mid - 1; }
    return at >= 0 ? en[at].text : "";
  });
}
// the track summary (written on the PC: Transcription › Subtitle Translation › Summarize)
function summaryHtml(t) {
  const s = t && t.summary;
  if (!s || !s.summary) return "";
  const terms = Object.entries(s.terms || {});
  return `<details class="psum"><summary>Track summary${s.mood ? ` · <i>${esc(s.mood)}</i>` : ""}</summary>
    <p>${esc(s.summary)}</p>
    ${s.listener ? `<p class="s">Listener: ${esc(s.listener)}</p>` : ""}
    ${(s.characters || []).length ? `<p class="s">With ${esc(s.characters.join(", "))}</p>` : ""}
    ${terms.length ? `<p class="s">${terms.map(([k, v]) => `<b>${esc(k)}</b> ${esc(v)}`).join(" · ")}</p>` : ""}</details>`;
}

async function playTrack(i) {
  const n = state.now;
  if (!n || !n.tracks[i] || !n.tracks[i].src) return;
  n.idx = i;
  n.segments = n.tracks[i].segments || [];       // downloaded tracks bring their read-along lines
  n.segEn = n.tracks[i].segments_en || [];       // and their English ones
  audio.src = n.tracks[i].src;
  audio.playbackRate = n.rate || 1;
  audio.play().catch(e => toast(`Can't play this track (${e.message})`));
  renderDetail();
  const t = n.tracks[i], ja = !n.segments.length && t.transcript, en = !n.segEn.length && t.translation;
  if ((ja || en) && state.pc.online) {
    // English is optional: a missing or unreadable one never hides the Japanese
    const get = path => call("pc_transcript", {id: n.id, path}).then(r => r.segments, () => []);
    const [a, b] = await Promise.all([ja ? get(t.transcript) : n.segments, en ? get(t.translation) : n.segEn]);
    if (state.now === n && n.idx === i) {
      n.segments = a; n.segEn = b;
      if (state.sel && state.sel.kind === "play") renderDetail();
    }
  }
  if (state.now === n && n.idx === i) learnStart();
}

// Learning starts with the picker open on the line at the playhead (the first one for a new track), so it is
// ready to tap along without holding a line first; the audio keeps playing and the picker follows it
function learnStart() {
  const n = state.now;
  if (!state.learn || !state.pc.online || pk.open || !n || !n.segments.length || !(state.sel && state.sel.kind === "play")) return;
  const at = audio.currentTime, cur = n.segments.findIndex(s => at < s.end);
  openPicker(Math.max(0, cur), null, -1, true);
}

function showTime() {
  const seek = $("#seek");
  if (seek && !seek.matches(":active")) {
    seek.max = audio.duration || 0;
    seek.value = audio.currentTime;
  }
  const t = $("#ptime");
  if (t) t.textContent = `${clock(audio.currentTime)} / ${clock(audio.duration)}`;
  const n = state.now;
  if (!n || !n.segments.length && !n.segEn.length) return;
  const at = audio.currentTime;
  const cur = n.segments.findIndex(s => at >= s.start && at < s.end);
  // Learning: an open picker moves on with the audio, so you can tap along line by line
  if (state.learn && pk.open && !pk.later && !pk.busy && cur >= 0 && cur !== pk.k && !audio.paused) openPicker(cur, null, -1, true);
  const shown = shownLines(n), hl = shown === n.segments ? cur : shown.findIndex(s => at >= s.start && at < s.end);
  document.querySelectorAll(".line").forEach((el, k) => {
    const on = k === hl;
    if (on && !el.classList.contains("on")) el.scrollIntoView({block: "center", behavior: "smooth"});
    el.classList.toggle("on", on);
  });
}
audio.addEventListener("timeupdate", showTime);
audio.addEventListener("loadedmetadata", showTime);
audio.addEventListener("play", () => { for (const b of document.querySelectorAll("#pp, .pk-play")) b.textContent = "❚❚"; });
audio.addEventListener("pause", () => { for (const b of document.querySelectorAll("#pp, .pk-play")) b.textContent = "▶"; });
// Autoplay next is remembered per CD (as on the PC): on, the next track starts when one ends; off, it stops
function autoNextAll() { try { return JSON.parse(localStorage.getItem("lite.autoNext") || "{}"); } catch (e) { return {}; } }
const autoNext = id => id != null && !!autoNextAll()[id];
function setAutoNext(id, on) {
  const all = autoNextAll();
  if (on) all[id] = true; else delete all[id];
  try { localStorage.setItem("lite.autoNext", JSON.stringify(all)); } catch (e) { /* storage off */ }
  for (const b of document.querySelectorAll(".pauto")) { b.classList.toggle("on", on); b.setAttribute("aria-pressed", String(on)); }
}
audio.addEventListener("ended", () => {
  const n = state.now;
  if (!n || !autoNext(n.id)) return;
  const next = n.tracks.findIndex((t, k) => k > n.idx && t.src);
  if (next >= 0) playTrack(next);
});

// Listening history: each stretch of playing a track is saved on the phone (every 30 s, and when it stops)
// and reaches the PC with the next sync, where it counts toward the CD's Unheard / In progress / Finished.
// Only seconds actually played count as heard, so seeking forward over a part doesn't.
const LH = { s: null, timer: 0 };
const lhId = () => `ph-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 8)}`;
function lhStart() {
  const n = state.now, t = n && n.tracks[n.idx];
  if (!t) return;
  const s = LH.s;
  if (s && s.id === n.id && s.track === t.path && !(s.pausedAt && Date.now() - s.pausedAt > 5 * 60000)) {
    s.pausedAt = 0; s.last = audio.currentTime; return;
  }
  if (s) lhSave(true);
  LH.s = { id: n.id, track: t.path, ext: lhId(), started: new Date().toISOString(), cover: new Set(),
           last: audio.currentTime, end: false, pausedAt: 0, len: null };
}
function lhTick() {
  const s = LH.s, n = state.now, t = n && n.tracks[n.idx];
  if (!s || !t || audio.paused || audio.seeking || s.id !== n.id || s.track !== t.path) return;
  const at = audio.currentTime, d = at - s.last;
  if (d > 0 && d < 3) for (let k = Math.floor(s.last); k < Math.floor(at); k++) s.cover.add(k);
  s.last = at;
  if (isFinite(audio.duration) && audio.duration > 0) {
    s.len = audio.duration;
    if (at >= audio.duration - 30 && s.cover.size) s.end = true;
  }
}
function lhSave(final = false) {
  const s = LH.s;
  if (!s) return;
  if (final) LH.s = null;
  if (s.cover.size < 5 && !s.end) return;            // a tap through a track isn't a listen
  const n = state.now, here = n && n.id === s.id && (n.tracks[n.idx] || {}).path === s.track;
  call("listen", { id: s.id, track: s.track, ext_id: s.ext, heard_s: s.cover.size, length_s: s.len, reached_end: s.end,
                   started_at: s.started, resume_t: here ? audio.currentTime : null })
    .then(() => { if (final || audio.paused) syncSoon(); }, () => {});
}
audio.addEventListener("play", () => { lhStart(); clearInterval(LH.timer); LH.timer = setInterval(() => { lhTick(); lhSave(); }, 30000); });
audio.addEventListener("timeupdate", lhTick);
audio.addEventListener("seeked", () => { if (LH.s) LH.s.last = audio.currentTime; });
audio.addEventListener("pause", () => { clearInterval(LH.timer); lhTick(); if (LH.s) { LH.s.pausedAt = Date.now(); lhSave(); } });
audio.addEventListener("ended", () => { if (LH.s) { LH.s.end = true; lhSave(true); } });
document.addEventListener("visibilitychange", () => { if (document.hidden) { lhTick(); if (LH.s) lhSave(); } });
// difficulty for the user (the PC's 📖 Learning, from Jiten): a label pill and, in lists, a coverage bar
const DIFF = {easy: "Easy", comfortable: "Comfortable", stretch: "Stretch", hard: "Hard"};
const diffPill = j => j && DIFF[j.label] ? `<span class="pill diff-${j.label}">${DIFF[j.label]}</span>` : "";
const diffLine = j => j && DIFF[j.label] ? `<div class="diff-line diff-${j.label}"><div class="diff-bar"><i style="width:${j.word_cov}%"></i></div>
  <span class="s">${j.word_cov}% words · ${j.line_comp}% lines · ${j.new} new</span></div>` : "";
// the status from the PC's last sync: ✓ finished, "3/7" in progress, nothing for unheard
function listenPill(c) {
  const l = c && c.listen;
  if (!l || l.status === "unheard") return "";
  if (l.status === "finished") return `<span class="pill owned">✓ Finished</span>`;
  return `<span class="pill rose">${l.total ? `${l.heard}/${l.total} heard` : "In progress"}</span>`;
}

// ⏮ restarts a track that's past 3 seconds, else goes back one; ⏭ goes on (playable tracks only)
function skip(dir) {
  const n = state.now;
  if (!n) return;
  if (dir === "prev" && audio.currentTime > 3) { audio.currentTime = 0; return; }
  const order = n.tracks.map((t, k) => k).filter(k => n.tracks[k].src);
  const at = order.indexOf(n.idx), to = order[dir === "next" ? at + 1 : Math.max(0, at - 1)];
  return to == null ? undefined : playTrack(to);
}

// The now-playing card in Android's drop-down panel / lock screen (MainActivity → NowPlaying.java):
// the page tells it what's playing, and its buttons come back through window.__media
function mediaSync() {
  if (!window.Py || !Py.nowPlaying) return;
  const n = state.now, t = n && n.tracks[n.idx];
  if (!t) return Py.nowPlaying("");
  const order = n.tracks.map((x, k) => k).filter(k => n.tracks[k].src);
  Py.nowPlaying(JSON.stringify({
    title: t.name, album: n.title, covers: n.covers || [],
    playing: !audio.paused, pos: audio.currentTime || 0, dur: isFinite(audio.duration) ? audio.duration : 0,
    rate: audio.playbackRate || 1, next: order.indexOf(n.idx) < order.length - 1,
  }));
}
for (const e of ["play", "pause", "loadedmetadata", "seeked", "ratechange", "ended"]) audio.addEventListener(e, mediaSync);
window.__media = (action, arg) => {
  const n = state.now;
  if (!n) return;
  if (action === "play") return n.idx < 0 ? playTrack(n.tracks.findIndex(t => t.src)) : audio.play().catch(fail);
  if (action === "pause") return audio.pause();
  if (action === "prev" || action === "next") return skip(action);
  if (action === "seek") audio.currentTime = arg;
};

async function playDetail(id) {
  if (!state.now || state.now.id != id) {
    // tracks on the phone play from the phone (at home too); the rest stream from the PC when it's there
    const [c, local] = await Promise.all([call("cd", {id}), call("dl_tracks", {id})]);
    let list = local.map(t => ({...t, src: t.local, folder: ""}));
    if (state.pc.online && !c.added_here) {
      try {
        const t = await call("pc_tracks", {id});
        const mine = Object.fromEntries(local.map(x => [x.path, x]));
        list = t.tracks.map(x => {
          const m = mine[x.path];
          return m ? {...x, src: m.local, local: m.local, segments: m.segments, segments_en: m.segments_en,
                      summary: x.summary || m.summary} : x;
        });
      } catch (e) { if (!local.length) throw e; }
    }
    if (!list.length) throw new Error(state.pc.online ? "No tracks for this CD on the PC" : "This CD isn't on the phone. At home, use ⤓ Download to phone.");
    const keep = state.now;
    // covers for the now-playing card: the web cover, else the PC's cover file when at home
    const pcCover = c.pc_id != null && state.pc.online && state.pc.media ? `${state.pc.media}/cover/${c.pc_id}` : "";
    state.now = {id, title: c.title, cover_url: c.cover_url, covers: [c.cover_url, pcCover].filter(Boolean),
                 tracks: list, idx: -1, segments: [], segEn: [], rate: keep ? keep.rate : 1};
    if (keep) { audio.pause(); audio.removeAttribute("src"); }
  }
  const n = state.now, cur = n.tracks[n.idx];
  const list = n.tracks.map((t, k) => `<div class="ptrack ${k === n.idx ? "on" : ""} ${t.src ? "" : "off"}" data-act="${t.src ? "track" : ""}" data-i="${k}">
      <span>${t.local ? "⤓ " : ""}${esc(t.folder ? t.folder + " / " : "")}${esc(t.name)}${t.transcript || (t.segments && t.segments.length) ? " ·字" : ""}${t.src ? "" : " (format not playable on the phone)"}</span>
      <span class="s">${t.jiten ? diffPill(t.jiten) + " " : ""}${t.listen && t.listen.played ? `<b class="heard" title="Heard">✓</b> ` : ""}${t.listen && t.listen.extra ? "extra · " : ""}${t.length ? clock(t.length) : ""}</span></div>`).join("");
  const shown = shownLines(n), twins = shown === n.segments ? twinLines(n) : [];
  const lines = shown === n.segments
    ? n.segments.map((s, k) => `<div class="line" data-act="line" data-t="${s.start}" data-k="${k}">${learnHtml(s.text) || esc(s.text)}${twins[k] ? `<em class="en">${esc(twins[k])}</em>` : ""}</div>`).join("")
    : shown.map(s => `<div class="line" data-act="line" data-t="${s.start}">${esc(s.text)}</div>`).join("");     // English only: nothing to mine
  const langs = n.segEn.length && n.segments.length
    ? chips("lang", state.lang, [["ja", "日本語"], ["both", "JP + EN"], ["en", "English"]]) : "";
  const modes = chips("learn", state.learn ? "1" : "0", [["0", "Read along"], ["1", "Learning"]]) + langs;
  const hint = !state.learn ? "Hold a line to mine a word into AnkiDroid."
    : state.pc.online ? "Tap a word to look it up and mine it into AnkiDroid."
    : "Words are looked up on your PC: Learning works at home. Hold a line to save it for later.";
  return `<div class="pbar"><div class="pnow">${cur ? esc(cur.name) : esc(n.title)}</div>
      <div class="pctl"><button data-act="prev" aria-label="Previous track">⏮</button>
        <button class="big" id="pp" data-act="pp" aria-label="Play or pause">${audio.paused ? "▶" : "❚❚"}</button>
        <button data-act="next" aria-label="Next track">⏭</button>
        <button class="pauto${autoNext(n.id) ? " on" : ""}" data-act="autoNext" aria-pressed="${autoNext(n.id)}" title="When a track ends, start the next one (this CD only)">Autoplay</button>
        <select class="field" id="rate" aria-label="Speed" style="width:auto">${[0.75, 1, 1.25, 1.5, 2].map(r => `<option ${r === (n.rate || 1) ? "selected" : ""}>${r}</option>`).join("")}</select></div>
      <div class="pseek"><input type="range" id="seek" min="0" step="1" value="0" aria-label="Position"><span id="ptime">0:00 / 0:00</span></div></div>
    ${summaryHtml(cur)}
    ${lines ? `${modes}<div class="s mhint">${state.lang === "en" && !state.learn && n.segEn.length && n.segments.length ? "Switch to 日本語 or JP + EN to mine a line." : hint}</div><div class="lines${state.learn ? " learn" : ""}">${lines}</div>` : ""}
    <div class="sect">${esc(n.title)} · ${n.tracks.length} tracks</div>${list}`;
}

/* ---------------- Anki mining: hold a line → pick a word → ⛏ Mine (phone/anki.py)
   The PC splits the line and looks the words up (its dictionaries), builds the card with its own Anki
   settings, and this phone adds it to AnkiDroid. Away from home the line is saved and picked at home. */
const HOLD_MS = 450;
const hold = {timer: 0, x: 0, y: 0, el: null, fired: 0};
const pk = {open: false, seg: null, k: -1, data: null, sel: null, busy: false, resume: false, ctx: null, later: null};

function holdCancel() { clearTimeout(hold.timer); hold.timer = 0; if (hold.el) hold.el.classList.remove("holding"); hold.el = null; }
document.addEventListener("pointerdown", ev => {
  const chip = ev.target.closest(".pk-w");
  if (chip && pk.data) {          // holding another word joins it to the pick (words the splitter cut apart)
    hold.x = ev.clientX; hold.y = ev.clientY;
    hold.timer = setTimeout(() => { hold.fired = Date.now(); hold.timer = 0; widenPick(+chip.dataset.n); }, HOLD_MS);
    return;
  }
  const ln = ev.target.closest(".line[data-k]");
  if (!ln || !state.now) return;
  hold.x = ev.clientX; hold.y = ev.clientY; hold.el = ln;
  ln.classList.add("holding");
  const w = ev.target.closest(".lw");
  hold.timer = setTimeout(() => { hold.fired = Date.now(); holdCancel(); openPicker(+ln.dataset.k, null, w ? +w.dataset.n : -1); }, HOLD_MS);
});
document.addEventListener("pointermove", ev => { if (hold.timer && Math.hypot(ev.clientX - hold.x, ev.clientY - hold.y) > 10) holdCancel(); });
for (const e of ["pointerup", "pointercancel"]) document.addEventListener(e, holdCancel);
// a hold that opened the picker mustn't also jump to the line when the finger lifts
document.addEventListener("click", ev => {
  if (Date.now() - hold.fired < 700) { ev.stopPropagation(); ev.preventDefault(); hold.fired = 0; }
}, true);
document.addEventListener("contextmenu", ev => { if (ev.target.closest(".line, .pk-w")) ev.preventDefault(); });

function sheet() {
  let el = $("#pkSheet");
  if (!el) {
    el = document.createElement("div");
    el.id = "pkSheet"; el.className = "pk-wrap"; el.hidden = true;
    el.innerHTML = `<div class="pk-back" data-act="pkClose"></div><div class="pk" role="dialog" aria-label="Pick a word"></div>`;
    document.body.appendChild(el);
  }
  return el;
}

// what a card needs from the track playing now (or, for a saved line, from the PC's track list)
function trackCtx() {
  const n = state.now, t = n && n.tracks[n.idx];
  if (!t) return null;
  return {id: n.id, title: n.title, path: t.path, name: t.name, transcript: t.transcript || null,
          translation: t.translation || null, index: n.tracks.indexOf(t) + 1};
}

// tok: the word tapped in Learning mode (its line is already split); else the first word with a dictionary entry.
// follow: the audio moved on to this line (Learning), so it keeps playing
async function openPicker(k, later = null, tok = -1, follow = false) {
  const seg = later ? {text: later.text, start: later.start, end: later.end} : (state.now && state.now.segments[k]);
  if (!seg || !(seg.text || "").trim()) return;
  Object.assign(pk, {open: true, seg, k: later ? later.line : k, data: null, sel: null, busy: false, later,
                     ctx: later ? null : trackCtx()});
  if (!later && !follow && !audio.paused) { pk.resume = true; audio.pause(); }
  sheet().hidden = false;
  if (!state.pc.online) return renderPicker();
  let d = lw.cache.get(seg.text);
  if (!d) {
    renderPicker("Splitting the line…");
    try { d = await call("dict_line", {text: seg.text}); }
    catch (e) { if (pk.open && pk.seg === seg) renderPicker(e.message); return; }
    lw.cache.set(seg.text, d);
    if (!pk.open || pk.seg !== seg) return;
  }
  pk.data = d;
  const first = tok >= 0 && d.tokens[tok] ? tok : d.tokens.findIndex(t => t.kind === "word" && t.match);
  if (first >= 0) pickToken(first, false);
  renderPicker();
}

/* ---------------- Learning mode: every line split into words you tap, no hold. The PC splits them (its
   splitter and dictionaries), a batch at a time as lines come near the screen; kept for the session. */
const lw = {cache: new Map(), obs: null, want: new Set(), timer: 0, busy: false};
function learnHtml(text) {
  const d = state.learn && lw.cache.get(text);
  return d ? d.tokens.map((t, n) => t.kind === "punct" ? esc(t.text)
    : `<span class="lw ${t.kind}${t.match ? "" : " none"}" data-act="lw" data-n="${n}">${esc(t.text)}</span>`).join("") : "";
}
function learnObserve() {
  if (lw.obs) { lw.obs.disconnect(); lw.obs = null; }
  lw.want.clear();
  const n = state.now;
  if (!state.learn || !state.pc.online || !n || !n.segments.length) return;
  lw.obs = new IntersectionObserver(ents => {
    for (const e of ents) if (e.isIntersecting) { lw.want.add(+e.target.dataset.k); lw.obs.unobserve(e.target); }
    clearTimeout(lw.timer); lw.timer = setTimeout(learnFlush, 60);
  }, {rootMargin: "600px 0px"});
  for (const el of document.querySelectorAll(".lines.learn .line[data-k]"))
    if (!el.querySelector(".lw")) lw.obs.observe(el);
}
async function learnFlush() {
  const n = state.now;
  if (lw.busy || !lw.want.size || !n) return;
  const segs = n.segments, draw = k => {
    const el = document.querySelector(`.lines.learn .line[data-k="${k}"]`), html = segs[k] && learnHtml(segs[k].text);
    if (el && html) { const en = el.querySelector("em.en"); el.innerHTML = html + (en ? en.outerHTML : ""); }
    lw.want.delete(k);
  };
  for (const k of [...lw.want]) if (!segs[k]) lw.want.delete(k); else if (lw.cache.has(segs[k].text)) draw(k);
  const todo = [...lw.want].slice(0, 25);
  if (!todo.length) return;
  lw.busy = true;
  try {
    const texts = [...new Set(todo.map(k => segs[k].text))];
    const r = await call("dict_lines", {texts});
    texts.forEach((t, i) => r.lines[i] && lw.cache.set(t, r.lines[i]));
    if (state.now === n && n.segments === segs && state.learn) todo.forEach(draw);
  } catch (e) { lw.want.clear(); toast(e.message); }
  finally { lw.busy = false; }
  if (lw.want.size) lw.timer = setTimeout(learnFlush, 0);
}

function closePicker() {
  pk.open = false; pk.data = null; pk.sel = null; pk.later = null;
  sheet().hidden = true;
  if (pk.resume) audio.play().catch(() => {});
  pk.resume = false;
}

// a word's match can cover several pieces (押し通ら+せ+て): the pick is that span of the line
function pickToken(n, draw = true) {
  const t = pk.data.tokens[n];
  if (!t || t.kind === "punct") return;
  pk.sel = t.match ? {start: t.match.start, end: t.match.end, m: t.match} : {start: t.start, end: t.end, m: null};
  if (draw) renderPicker();
}
function widenPick(n) {
  const t = pk.data && pk.data.tokens[n];
  if (!t || t.kind === "punct") return;
  if (!pk.sel) return pickToken(n);
  pk.sel = {start: Math.min(pk.sel.start, t.start), end: Math.max(pk.sel.end, t.end), m: null};
  renderPicker();
}

function renderPicker(msg) {
  const box = sheet().querySelector(".pk"), seg = pk.seg, d = pk.data, sel = pk.sel;
  if (!seg) return;
  const left = pk.later && state.laterCount > 1 ? ` · ${state.laterCount} saved` : "";
  // Learning: the sheet covers the player, so it gets its own play button (the picker then follows the audio)
  const play = state.learn && !pk.later ? `<button class="pk-x pk-play" data-act="pkPlay" aria-label="Play or pause">${audio.paused ? "▶" : "❚❚"}</button>` : "";
  const head = `<div class="pk-h"><b>⛏ Pick a word</b><span class="s">${seg.start != null ? clock(seg.start) : ""}${esc(left)}</span>
      ${play}<button class="pk-x" data-act="pkClose" aria-label="Close">✕</button></div>`;
  if (!state.pc.online) {
    box.innerHTML = head + `<div class="pk-line" lang="ja">${esc(seg.text)}</div>
      <div class="s">Words are looked up on your PC, and it isn't reachable now. Save the line and pick the word at home: it waits on the Player tab.</div>
      <div class="actions">${pk.later ? "" : `<button class="btn main" data-act="pkLater">Save for home</button>`}<button class="btn" data-act="pkClose">Cancel</button></div>`;
    return;
  }
  if (!d) { box.innerHTML = head + `<div class="pk-line" lang="ja">${esc(seg.text)}</div><div class="s">${esc(msg || "")}</div>`; return; }
  const chipsHtml = d.tokens.map((t, n) => {
    if (t.kind === "punct") return `<span class="pk-p">${esc(t.text)}</span>`;
    const on = sel && t.start >= sel.start && t.end <= sel.end;
    return `<button class="pk-w ${t.kind}${on ? " on" : ""}${t.match ? "" : " none"}" data-act="pkTok" data-n="${n}">${esc(t.text)}</button>`;
  }).join("");
  const m = sel && sel.m;
  const word = sel ? (m ? m.expr : seg.text.slice(sel.start, sel.end)) : "";
  const preview = !sel ? `<div class="s">Tap a word.</div>`
    : m ? `<div class="pk-def"><div class="pk-word"><b lang="ja">${esc(m.expr)}</b>${m.reading && m.reading !== m.expr ? ` <span lang="ja">【${esc(m.reading)}】</span>` : ""}
          ${m.freq ? `<span class="pill">#${Number(m.freq).toLocaleString()}</span>` : ""}${(m.tags || "").includes("★") ? `<span class="pill owned">★</span>` : ""}</div>
          <ol>${(m.gloss || []).map(g => `<li>${esc(g)}</li>`).join("")}</ol></div>`
    : `<div class="s">${d.dictionary ? "Not in the PC's dictionary; Yomitan on the PC may still know it." : "The PC has no dictionary yet: install Jitendex there (Maintenance › Tools & catalogs › Dictionaries & mining)."}</div>`;
  box.innerHTML = head + `<div class="pk-line" lang="ja">${chipsHtml}</div>
    ${!d.splitter ? `<div class="s">Install the word splitter on the PC (Maintenance) to pick whole words instead of single characters.</div>` : ""}
    ${preview}
    <div class="s">Hold another word to join it to the pick.</div>
    <div class="actions"><button class="btn main" data-act="pkMine" ${sel && !pk.busy ? "" : "disabled"}>${pk.busy ? "Adding…" : `⛏ Mine${word ? " 「" + esc(word) + "」" : ""}`}</button>
      ${pk.later ? `<button class="btn" data-act="pkDrop">Remove line</button>` : ""}
      <button class="btn" data-act="pkClose">${pk.later ? "Later" : "Cancel"}</button></div>`;
}

// AnkiDroid asks once whether this app may add cards
let ankiAsk = null;
window.__anki = ok => { if (ankiAsk) { ankiAsk(ok); ankiAsk = null; } };
async function ankiReady() {
  const st = await call("anki_status");
  if (!st.installed) throw new Error("AnkiDroid isn't installed on this phone.");
  if (st.permission) return true;
  const ok = await new Promise(res => { ankiAsk = res; Py.askAnki(); });
  if (!ok) throw new Error("Otome Lite needs your OK to add cards to AnkiDroid (Android settings › Apps › Otome Lite › Permissions).");
  return true;
}

async function laterCtx(item) {
  const r = await call("pc_tracks", {id: item.cd_id});
  const i = r.tracks.findIndex(t => t.path === item.path);
  const t = r.tracks[i];
  if (!t || !t.transcript) throw new Error("That track or its subtitles aren't on the PC any more.");
  return {id: item.cd_id, title: item.title, path: t.path, name: t.name, transcript: t.transcript,
          translation: t.translation || null, index: i + 1};
}

async function pkAct(a, el) {
  if (a === "pkClose") return closePicker();
  if (a === "pkTok") return pickToken(+el.dataset.n);
  if (a === "pkPlay") { pk.resume = false; return audio.paused ? audio.play() : audio.pause(); }
  if (a === "pkLater") {
    const c = pk.ctx;
    if (!c) return toast("Play the track first");
    const r = await call("later_add", {item: {cd_id: c.id, title: c.title, path: c.path, track: c.name, line: pk.k,
                                              text: pk.seg.text, start: pk.seg.start, end: pk.seg.end}});
    state.laterCount = r.count;
    toast(r.saved ? `Saved for home (${r.count} waiting)` : "That line is already saved");
    return closePicker();
  }
  if (a === "pkDrop") {
    const r = await call("later_remove", {key: pk.later.key});
    state.laterCount = r.count;
    closePicker();
    renderList(true);
    return nextLater();
  }
  if (a === "pkMine" && pk.sel && !pk.busy) {
    pk.busy = true; renderPicker();
    try {
      await ankiReady();
      const c = pk.ctx || (pk.ctx = await laterCtx(pk.later));
      if (!c.transcript) throw new Error("This track's subtitles aren't on the PC, so the card can't be made.");
      const r = await call("anki_mine", {id: c.id, path: c.path, transcript: c.transcript, translation: c.translation,
                                         index: c.index, line: pk.k, text: pk.seg.text, start: pk.sel.start, end: pk.sel.end});
      toast(`⛏ ${r.expression} → AnkiDroid (${(r.deck || "").split("::").pop()})${r.updated ? ": already there, so it got this line" : ""}`);
      const ln = !pk.later && document.querySelector(`.line[data-k="${pk.k}"]`);
      if (ln) { ln.classList.add("mined"); setTimeout(() => ln.classList.remove("mined"), 2500); }
      const was = pk.later;
      pk.busy = false;
      closePicker();
      if (was) {
        state.laterCount = (await call("later_remove", {key: was.key})).count;
        renderList(true);
        nextLater();
      }
    } catch (e) { pk.busy = false; renderPicker(); toast(e.message); }
  }
}

// lines saved away from home, picked one after another at home
async function nextLater() {
  if (!state.pc.online) return toast("Saved lines open once you're home with the PC");
  const items = await call("later_list");
  state.laterCount = items.length;
  if (items.length) openPicker(-1, items[0]);
}

/* ---------------- detail pane */
let detailToken = 0;
async function renderDetail() {
  const token = ++detailToken, sel = state.sel;
  if (!sel) { detail.innerHTML = wide() ? `<div class="empty">${placeholder()}</div>` : ""; return; }
  try {
    const html = await ({cd: cdDetail, wish: wishDetail, shop: shopDetail, result: resultDetail, pc: pcDetail,
                         play: playDetail, review: reviewDetail, dl: dlDetail, sess: sessDetail}[sel.kind])(sel.id);
    if (token === detailToken) {
      detail.innerHTML = `<div class="d"><button class="back" data-act="back">‹ Back</button>${html}</div>`;
      if (sel.kind === "play") { showTime(); learnObserve(); }
    }
  } catch (e) {
    if (token === detailToken) detail.innerHTML = `<div class="d"><button class="back" data-act="back">‹ Back</button><div class="empty"><b>Couldn't open this</b>${esc(e.message)}</div></div>`;
  }
}
function placeholder() {
  return {library: "Pick a CD to see it here", shop: "Pick an item to see its prices", add: "Search a source, then add what you find",
          player: state.pc.online ? "Pick a CD to play" : "", diary: "Pick a day, then log a session"}[state.tab] || "";
}

/* CDs added on the phone, waiting for a yes (the PC imports them) or a no (they leave the phone) */
async function reviewDetail() {
  if (!state.pc.online) throw new Error("Reviews happen with your PC: connect on home Wi-Fi first");
  const list = state.reviews = await call("pc_reviews");
  if (!list.length) return `<div class="empty"><b>Nothing waiting</b>Everything you added on the phone has been decided.</div>`;
  return `<div class="dtitle">Added on the phone</div>
    <div class="s">Yes adds it to the library on ${esc(state.pc.pc_name)}, the same way + Add CD would. No takes it off the phone.</div>
    ${list.length > 1 ? `<div class="actions"><button class="btn" data-act="decideAll">Add all ${list.length}</button></div>` : ""}`
    + list.map(r => `<div class="row" style="cursor:default">${cover(r)}<div class="grow">
        <div class="t">${esc(r.title)}</div>
        <div class="s">${esc([r.series, r.catalog_no, r.source].filter(Boolean).join(" · "))}</div>
        <span class="pill ${r.status === "new" ? "owned" : "rose"}">${esc(r.label)}</span>
        ${r.existing_title && r.existing_title !== r.title ? `<div class="s">Matches “${esc(r.existing_title)}”</div>` : ""}
        ${r.diff.length ? `<div class="s">Would update: ${esc(r.diff.join(", "))}</div>` : ""}
        <div class="actions" style="margin:8px 0 0"><button class="btn main" data-act="decide" data-id="${r.id}" data-yes="1">Yes, add it</button>
          <button class="btn" data-act="decide" data-id="${r.id}" data-yes="">No</button></div></div></div>`).join("");
}

/* Connect to PC: find it, type the code from its Phone page; once paired, sync or unpair */
const appVersion = (() => { try { return JSON.parse(Py.appVersion()); } catch (e) { return {name: "?", code: 0}; } })();

async function pcDetail() {
  const p = state.pc;
  let update = "";
  if (p.online) {
    try {
      const u = await call("pc_app", {code: appVersion.code});
      update = u.newer
        ? `<div class="sect">App update</div><div>Version ${esc(u.version)} is on ${esc(p.pc_name)} (${(u.size / 1e6).toFixed(0)} MB).</div>
           <div class="actions"><a class="btn main" href="${esc(u.url)}">Update to ${esc(u.version)}</a></div>
           <div class="s" style="margin-bottom:20px">It downloads in your browser; open it to install over this version. Your library and lists stay.</div>`
        : "";
    } catch (e) { /* no update information; nothing to show */ }
  }
  if (p.paired) {
    return `${update}<div class="dtitle">${esc(p.pc_name)}</div>
      <div class="s">${p.online ? "Connected on this Wi-Fi." : p.unpaired ? "The PC doesn't know this phone any more. Unpair, then connect again with a new code." : "Not reachable right now. On the PC, press Pair mobile in the Maintenance tab; the phone needs to be on the same Wi-Fi."}</div>
      <div class="actions">${p.online ? `<button class="btn main" data-act="pcSync">Sync now</button>` : `<button class="btn main" data-act="pcCheck">Try again</button>`}
        <button class="btn" data-act="pcForget">Unpair</button></div>
      <div class="s">Address: ${esc(p.url)}</div>
      <div class="s">Otome Lite ${esc(appVersion.name)}</div>`;
  }
  const found = state.found || [];
  return `<div class="dtitle">Connect to your PC</div>
    <div class="s">On the PC, press <b>Pair mobile</b> in the Maintenance tab for a 6-digit code.</div>
    <div class="actions"><button class="btn" data-act="pcFind">${state.finding ? "Looking…" : "Find my PC"}</button></div>
    ${found.map(f => `<button class="chip" data-act="pcPick" data-a="${esc(f.address)}">${esc(f.name)} · ${esc(f.address)}</button>`).join(" ")}
    <form class="searchrow" style="padding:12px 0" data-act="pcConnect">
      <input class="field" id="pcAddr" placeholder="PC address, like 192.168.1.20:8779" value="${esc(state.pcAddr || "")}" autocomplete="off" aria-label="PC address">
      <input class="field" id="pcCode" inputmode="numeric" maxlength="6" placeholder="Code" autocomplete="off" aria-label="Pairing code" style="flex:0 0 7.5em">
      <button class="btn main">Connect</button></form>`;
}

async function cdDetail(id) {
  let c = await call("cd", {id});
  const onPhone = (await call("dl_status")).cds[c.id];
  c.on_phone = onPhone ? onPhone.tracks : 0;
  if (state.pc.online && !c.added_here) {      // at home: the PC's full record (tracks, cast, synopsis, its cover)
    try {
      const full = await call("pc_cd", {id});
      c = {...c, tracks: full.tracks, synopsis: full.synopsis, has_audio: full.has_audio, on_phone: c.on_phone,
           cover_url: c.cover_url || full.pc_cover,
           cast: (full.voice_actors || []).map(v => v.name).filter(Boolean).slice(0, 8)};
    } catch (e) { /* the phone's own copy will do */ }
  }
  const diaryHtml = await cdDiaryHtml(c.id);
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
      ${c.has_audio || c.on_phone ? `<button class="btn" data-act="playCd" data-id="${c.id}">▶ Play</button>` : ""}
      ${c.has_audio ? `<button class="btn" data-act="openDl" data-id="${c.id}">⤓ ${c.on_phone ? "On phone" : "Download to phone"}</button>` : ""}
    </div>
    ${c.jiten && DIFF[c.jiten.label] ? `<div class="sect">Difficulty for you ${diffPill(c.jiten)}</div><div class="diff-tiles">
      <div><span class="s">Words</span><b>${c.jiten.word_cov}%</b></div><div><span class="s">Lines</span><b>${c.jiten.line_comp}%</b></div>
      <div><span class="s">New</span><b>${c.jiten.new}</b></div></div><div class="s">${c.jiten.new_common} of the new words are common.</div>` : ""}
    ${c.synopsis ? `<div class="sect">Story</div><div style="white-space:pre-wrap">${esc(c.synopsis)}</div>` : ""}
    ${c.added_here ? `<div class="s">Added on the phone. It waits for review on your PC at the next sync.</div>` : ""}
    ${c.cast.length ? `<div class="sect">Cast</div><div>${esc(c.cast.join(", "))}</div>` : ""}
    <div class="sect">Notes <span class="saved" id="savedNote"></span></div>
    <textarea class="field" id="notes" placeholder="Your notes">${esc(c.notes || "")}</textarea>
    ${diaryHtml}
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
  if (el.dataset.act.startsWith("pk")) return pkAct(el.dataset.act, el);
  if (el.dataset.act === "mineLater") return nextLater();
  const a = el.dataset.act, id = state.sel && state.sel.id;
  if (a.startsWith("dy")) return (a === "dyLogCd" || a === "dyGo" ? dyFromCd : dyAct)(el, a);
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
    case "openPc": state.tab = state.tab || "library"; return openItem("pc", 0);
    case "openReview": return openItem("review", 0);
    case "openDl":
      if (!state.pc.online) return toast("Copying needs your PC: connect on home Wi-Fi first");
      return openItem("dl", el.dataset.id);
    case "playShow": state.playShow = el.dataset.v; return renderList();
    case "dlStart": {
      const paths = [...document.querySelectorAll(".dlpick:checked")].map(x => x.value);
      const mode = (document.querySelector("input[name=dlmode]:checked") || {}).value;
      if (!paths.length) return toast("Tick at least one track");
      if (!mode) return toast("Choose Phone copy or Original");
      state.dlMode = mode;
      dl.status = await call("dl_queue", {id: el.dataset.id, paths, mode});
      toast(`${paths.length} track${paths.length > 1 ? "s" : ""} queued`);
      renderDetail();
      return runDownloads();
    }
    case "dlRemove": {
      if (!confirm("Remove this CD's files from the phone? It stays in your library and on the PC.")) return;
      const r = await call("dl_remove", {id: el.dataset.id});
      Py.deleteFiles(JSON.stringify(r.uris));
      if (state.now && state.now.id == el.dataset.id) { audio.pause(); state.now = null; mediaSync(); }
      toast("Removed from the phone");
      renderList(true);
      return renderDetail();
    }
    case "dlRetry": dl.status = await call("dl_retry"); return runDownloads();
    case "decide": case "decideAll": {
      const ids = a === "decideAll" ? state.reviews.map(r => r.id) : [el.dataset.id];
      el.disabled = true;
      for (const id of ids) await call("pc_decide", {id, accept: a === "decideAll" || !!el.dataset.yes});
      toast(a === "decideAll" || el.dataset.yes ? "Added to the library on the PC" : "Taken off the phone");
      await syncNow();                     // accepted ones come back as library CDs; declined ones leave
      if (state.sel && state.sel.kind === "review") renderDetail();
      return;
    }
    case "pcFind": {
      if (!(await localNetwork())) return toast(NO_LAN);
      state.finding = true; renderDetail();
      try { state.found = await call("pc_find"); } finally { state.finding = false; }
      if (!state.found.length) toast("No PC answered. Type its address from the Phone page instead.");
      if (state.found.length === 1) state.pcAddr = state.found[0].address;
      return renderDetail();
    }
    case "pcPick": state.pcAddr = el.dataset.a; return renderDetail();
    case "pcCheck": if (!(await localNetwork())) return toast(NO_LAN); await checkPc(true); return renderDetail();
    case "pcSync": {
      await syncNow();
      toast("Synced with your PC");
      return renderDetail();
    }
    case "pcForget": await call("pc_forget"); await checkPc(false); return renderDetail();
    case "playCd": state.tab = "player"; persist(); render(); return openItem("play", el.dataset.id);
    case "track": return playTrack(+el.dataset.i);
    case "pp": if (!state.now) return; if (state.now.idx < 0) return playTrack(state.now.tracks.findIndex(t => t.src));
      return audio.paused ? audio.play() : audio.pause();
    case "prev": case "next": return skip(a);
    case "autoNext": if (state.now) setAutoNext(state.now.id, !autoNext(state.now.id)); return;
    case "learn": state.learn = el.dataset.v === "1"; persist(); await renderDetail(); return learnStart();
    case "lang": state.lang = el.dataset.v; persist(); await renderDetail(); return showTime();
    case "lw": { const ln = el.closest(".line[data-k]"); return ln && openPicker(+ln.dataset.k, null, +el.dataset.n); }
    case "line": audio.currentTime = +el.dataset.t; if (audio.paused) audio.play(); return;
    case "checkPrices": return checkPrices(true);
    case "alerts": return setAlerts(!state.alerts);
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


/* ---------------- Diary: the calendar of what you played and learned, and log sessions (phone/diary.py).
   The list pane holds the calendar and the chosen day; a session opens in the detail pane. */
let dySaved = {};
try { dySaved = JSON.parse(localStorage.getItem("lite.diary") || "{}"); } catch (e) { dySaved = {}; }
const dyIso = d => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
const dyParse = s => { const [y, m, d] = s.split("-").map(Number); return new Date(y, m - 1, d); };
const dyAdd = (s, n) => { const d = dyParse(s); d.setDate(d.getDate() + n); return dyIso(d); };
const dyMon = s => dyAdd(s, -((dyParse(s).getDay() + 6) % 7));
const dyToday = () => dyIso(new Date());
const dyFile = p => (p || "").split(/[\\/]/).pop().replace(/\.[^.]+$/, "");
const dyUid = () => [...crypto.getRandomValues(new Uint8Array(8))].map(b => b.toString(16).padStart(2, "0")).join("");
const DY_MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];
const dy = {day: dyToday(), mode: dySaved.mode === "week" ? "week" : "month", blur: !!dySaved.blur, data: {days: {}, cds: {}}, cur: null,
            shown: new Set()};
function dyPersist() { try { localStorage.setItem("lite.diary", JSON.stringify({mode: dy.mode, blur: dy.blur})); } catch (e) { /* off */ } }
function dyRange() {
  if (dy.mode === "week") { const s = dyMon(dy.day); return [s, dyAdd(s, 6)]; }
  const d = dyParse(dy.day);
  return [dyMon(dyIso(new Date(d.getFullYear(), d.getMonth(), 1))), dyAdd(dyMon(dyIso(new Date(d.getFullYear(), d.getMonth() + 1, 0))), 6)];
}
const dyCd = id => dy.data.cds[String(id)];
const dyHidden = (c, key) => dy.blur && c && c.adult && !dy.shown.has(key);
function dyCover(c, key, cls = "dy-cv") {
  const html = c ? cover(c, cls) : `<div class="${cls}">♪</div>`;
  return dyHidden(c, key) ? `<span class="dy-blur" data-act="dyShow" data-k="${esc(key)}">${html}</span>` : html;
}
const dyTitle = (c, key, fallback) => !c ? esc(fallback || "Removed CD")
  : dyHidden(c, key) ? `<i class="s" data-act="dyShow" data-k="${esc(key)}">R18 CD${c.label ? " · " + esc(c.label) : ""}</i>` : esc(c.title);
function dySessions() { return (dy.data.days[dy.day] || {}).sessions || []; }

async function diaryList() {
  const [from, to] = dyRange();
  const r = await call("diary_month", {start: from, end: to});
  dy.data = r;
  const d = dyParse(dy.day), month = d.getMonth();
  const title = dy.mode === "month" ? `${DY_MONTHS[month]} ${d.getFullYear()}`
    : `${dyParse(from).getDate()} ${DY_MONTHS[dyParse(from).getMonth()].slice(0, 3)} – ${dyParse(to).getDate()} ${DY_MONTHS[dyParse(to).getMonth()].slice(0, 3)}`;
  const cells = [];
  for (let x = from; x <= to; x = dyAdd(x, 1)) {
    const day = r.days[x] || {}, cds = day.cds || [], fin = new Set(day.finished || []), max = dy.mode === "week" ? 6 : 2;
    cells.push(`<button class="dy-cell${dy.mode === "month" && dyParse(x).getMonth() !== month ? " out" : ""}${x === dy.day ? " sel" : ""}${x === dyToday() ? " now" : ""}" data-act="dyDay" data-v="${x}">
      <span class="dy-n">${dyParse(x).getDate()}<i>${(day.sessions || []).length ? "✎" : ""}${(day.learning || []).length ? "📖" : ""}</i></span>
      <span class="dy-cvs">${cds.slice(0, max).map(c => `<span class="dy-cw">${dyCover(dyCd(c.cd_id), "c" + c.cd_id, "dy-cv")}${fin.has(c.cd_id) ? `<b>✓</b>` : ""}</span>`).join("")}${cds.length > max ? `<span class="s">+${cds.length - max}</span>` : ""}</span></button>`);
  }
  const day = r.days[dy.day] || {}, fin = new Set(day.finished || []);
  const chip = (drag, inner) => `<div class="dy-chip">${inner}<button class="btn sm" data-act="dyAdd" data-drag='${esc(JSON.stringify(drag))}' aria-label="Add to a session">+</button></div>`;
  const played = (day.cds || []).map(c => {
    const cd = dyCd(c.cd_id), key = "c" + c.cd_id;
    return chip({kind: "cd", cd_id: c.cd_id, title: cd ? cd.title : "", heard: true},
        `${dyCover(cd, key)}<div class="grow"><div class="t">${dyTitle(cd, key)}</div><div class="s">${fin.has(c.cd_id) ? "✓ finished" : c.logged ? "logged" : ""}</div></div>`)
      + c.tracks.filter(t => t.played || t.heard_s > 5).map(t => chip({kind: "track", cd_id: c.cd_id, track: t.track, title: dyFile(t.track), heard: true},
        `<div class="grow dy-tr"><div class="t">${esc(dyFile(t.track))}</div><div class="s">${t.played ? "✓" : Math.round(t.heard_s / 60) + " min"}</div></div>`)).join("");
  }).join("") + (day.learning || []).map(l => {
    const cd = dyCd(l.cd_id), key = "l" + l.cd_id;
    const drag = l.kind === "words" ? {kind: "words", cd_id: l.cd_id, title: cd ? cd.title : "", data: {words: l.words}}
      : {kind: "prestudy", cd_id: l.cd_id, title: cd ? cd.title : "", data: {deck: l.deck, cards: l.cards}};
    return chip(drag, `<div class="dy-cv">📖</div><div class="grow"><div class="t">${l.kind === "words" ? `${l.words.length} word${l.words.length === 1 ? "" : "s"} mined` : `Pre-study deck · ${l.cards} cards`}</div><div class="s">${cd ? dyTitle(cd, key) : ""}</div></div>`);
  }).join("");
  const sessions = (day.sessions || []).map(s => `<div class="row" data-kind="sess" data-id="${s.uid}"><div class="dy-cv">✎</div><div class="grow">
      <div class="t">${esc(s.time || "Session")} · ${s.items.length} item${s.items.length === 1 ? "" : "s"}</div>
      <div class="s">${esc(s.items.map(it => { const c = dyCd(it.cd_id); return dyHidden(c, "c" + it.cd_id) ? "R18 CD" : it.kind === "track" ? (it.title || dyFile(it.track)) : (c ? c.title : it.title || ""); }).filter(Boolean).join(" · "))}</div>
      ${s.notes ? `<div class="s">${esc(s.notes.split("\n")[0].slice(0, 90))}</div>` : ""}</div></div>`).join("");
  return `<div class="bar dy-head"><button class="btn sm" data-act="dyStep" data-v="-1" aria-label="Previous">‹</button><b class="grow dy-title">${esc(title)}</b>
      <button class="btn sm" data-act="dyStep" data-v="1" aria-label="Next">›</button></div>
    <div class="bar">${[["month", "Month"], ["week", "Week"]].map(([v, l]) => `<button class="chip ${dy.mode === v ? "on" : ""}" data-act="dyMode" data-v="${v}">${l}</button>`).join("")}<button class="chip" data-act="dyToday">Today</button>
      <button class="chip ${dy.blur ? "on" : ""}" data-act="dyBlurTgl">Blur R18</button></div>
    <div class="dy-grid ${dy.mode}">${["M", "T", "W", "T", "F", "S", "S"].map(w => `<span class="s">${w}</span>`).join("")}${cells.join("")}</div>
    <div class="bar"><b class="grow">${dyParse(dy.day).toLocaleDateString(undefined, {weekday: "short", day: "numeric", month: "long"})}</b>
      <button class="btn main sm" data-act="dyNew">+ Log session</button></div>
    ${played ? `<div class="sect dy-pad">Listened this day</div><div class="dy-pad">${played}</div>` : `<div class="s dy-pad">Nothing played this day. You can still log a session and add any CD.</div>`}
    ${sessions ? `<div class="sect dy-pad">Sessions</div>${sessions}` : ""}`;
}

function dyFind(uid) {
  if (dy.cur && dy.cur.uid === uid) return dy.cur;
  for (const d of Object.values(dy.data.days)) { const s = (d.sessions || []).find(x => x.uid === uid); if (s) return s; }
  return null;
}
async function sessDetail(uid) {
  const s = dyFind(uid);
  if (!s) throw new Error("That session isn't here any more");
  dy.cur = s;
  const items = s.items.map((it, i) => {
    const c = dyCd(it.cd_id), key = "c" + it.cd_id, audio = it.kind === "cd" || it.kind === "track";
    const head = it.kind === "track" ? `${esc(it.title || dyFile(it.track))} <span class="s">· ${dyTitle(c, key, "")}</span>`
      : it.kind === "words" ? `📖 ${(it.data.words || []).length} words mined`
      : it.kind === "prestudy" ? `📖 Pre-study deck` : dyTitle(c, key, it.title);
    const heard = it.data && it.data.heard_day === s.day;
    return `<div class="dy-item" data-i="${i}">${audio ? dyCover(c, key) : `<div class="dy-cv">📖</div>`}<div class="grow">
        <div class="t">${head}</div>
        ${it.kind === "words" ? `<div class="s">${esc((it.data.words || []).join("、"))}</div>` : ""}
        ${audio ? `<div class="stars">${[1, 2, 3, 4, 5].map(n => `<button class="${n <= (it.stars || 0) ? "on" : ""}" data-act="dyStar" data-i="${i}" data-v="${n}" aria-label="${n} stars">★</button>`).join("")}</div>` : ""}
        ${audio && c ? (heard ? `<div class="s">✓ played this day</div>` : `<label class="s dy-tick"><input type="checkbox" data-dy="tick" data-i="${i}" ${it.listened ? "checked" : ""}> Count as listened</label>`) : ""}
        <textarea class="field dy-notes${dyHidden(c, key) ? " dy-blurtext" : ""}" data-dy="inotes" data-i="${i}" placeholder="${it.kind === "cd" ? "Your review…" : "Notes…"}">${esc(it.notes || "")}</textarea>
      </div><button class="btn sm" data-act="dyRm" data-i="${i}" aria-label="Remove">×</button></div>`;
  }).join("");
  const today = ((dy.data.days[s.day] || {}).cds || []).filter(c => !s.items.some(it => it.kind === "cd" && it.cd_id === c.cd_id));
  return `<div class="dy-when"><input class="field" type="date" value="${s.day}" data-dy="day" aria-label="Date">
      <input class="field" type="time" value="${esc(s.time || "")}" data-dy="time" aria-label="Time"></div>
    ${items || `<div class="s">Add a CD you played this day, or search your library.</div>`}
    ${today.length ? `<div class="sect">Played this day</div><div class="dy-quick">${today.map(c => {
      const cd = dyCd(c.cd_id); return `<button class="chip" data-act="dyPick" data-id="${c.cd_id}" data-heard="1">+ ${dyHidden(cd, "c" + c.cd_id) ? "R18 CD" : esc(cd ? cd.title : "CD")}</button>`; }).join("")}</div>` : ""}
    <div class="sect">Add from your library</div>
    <input class="field" type="search" data-dy="search" placeholder="Search your CDs" autocomplete="off">
    <div id="dyHits"></div>
    <div class="sect">Notes for this session <span class="saved" id="dySavedNote"></span></div>
    <textarea class="field" data-dy="notes" placeholder="How was it?">${esc(s.notes || "")}</textarea>
    <div class="actions"><button class="btn" data-act="dyDel">Delete session</button></div>`;
}

async function dySave(s, redraw = true) {
  const r = await call("diary_save", {session: s});
  Object.assign(dy.data.cds, r.cds);
  dy.cur = r.session;
  const day = dy.data.days[r.session.day] || (dy.data.days[r.session.day] = {cds: [], finished: [], learning: [], sessions: []});
  for (const d of Object.values(dy.data.days)) d.sessions = (d.sessions || []).filter(x => x.uid !== r.session.uid);
  if (!r.session.deleted) day.sessions.push(r.session);
  renderList(true);
  if (redraw) renderDetail();
  return r.session;
}
async function dyNew(items = []) {
  const now = new Date();
  const s = {uid: dyUid(), day: dy.day, notes: "", items,
             time: dy.day === dyToday() ? `${String(now.getHours()).padStart(2, "0")}:${String(now.getMinutes()).padStart(2, "0")}` : ""};
  dy.cur = s;
  await dySave(s, false);
  openItem("sess", s.uid);
}
function dyItem(drag, day) {
  const c = dyCd(drag.cd_id);
  return {uid: dyUid(), kind: drag.kind, cd_id: drag.cd_id || null, track: drag.track || null, title: drag.title || "",
          stars: drag.kind === "cd" && c && c.rating ? c.rating : null, notes: "", listened: false,
          data: Object.assign({}, drag.data || {}, drag.heard ? {heard_day: day} : {})};
}
async function dyAct(el, a) {
  const s = dy.cur;
  switch (a) {
    case "dyStep": {
      const k = +el.dataset.v, d = dyParse(dy.day);
      dy.day = dy.mode === "week" ? dyAdd(dy.day, 7 * k) : dyIso(new Date(d.getFullYear(), d.getMonth() + k, 1));
      return renderList();
    }
    case "dyToday": dy.day = dyToday(); return renderList();
    case "dyMode": dy.mode = el.dataset.v; dyPersist(); return renderList();
    case "dyDay": dy.day = el.dataset.v; return renderList(true);
    case "dyBlurTgl": dy.blur = !dy.blur; dy.shown.clear(); dyPersist(); renderList(true); return renderDetail();
    case "dyShow": dy.shown.add(el.dataset.k); renderList(true); return renderDetail();
    case "dyNew": return dyNew();
    case "dyAdd": {
      const drag = JSON.parse(el.dataset.drag), open = dySessions();
      if (!open.length) return dyNew([dyItem(drag, dy.day)]);
      const t = open[open.length - 1];
      if (t.items.some(x => x.kind === drag.kind && x.cd_id === drag.cd_id && (x.track || "") === (drag.track || "") && drag.kind !== "words"))
        return toast("That's already in this session");
      t.items.push(dyItem(drag, t.day));
      dy.cur = t;
      await dySave(t, false);
      toast("Added to the session");
      return openItem("sess", t.uid);
    }
    case "dyPick": {
      if (!s) return;
      const id = +el.dataset.id;
      if (!dyCd(id)) { const c = await call("cd", {id}); dy.data.cds[String(id)] = {id, title: c.title, cover_url: c.cover_url, pc_id: c.pc_id, rating: c.rating, adult: false}; }
      s.items.push(dyItem({kind: "cd", cd_id: id, title: dyCd(id).title, heard: el.dataset.heard === "1"}, s.day));
      return dySave(s);
    }
    case "dyStar": {
      const it = s.items[+el.dataset.i], v = +el.dataset.v;
      it.stars = it.stars === v ? null : v;
      return dySave(s);
    }
    case "dyRm": s.items.splice(+el.dataset.i, 1); return dySave(s);
    case "dyDel":
      if (!confirm("Delete this session and what you wrote in it?")) return;
      await call("diary_delete", {uid: s.uid});
      toast("Session deleted");
      dy.cur = null;
      closeItem();
      return renderList(true);
  }
}
// typing: notes save when you leave the box; date, time, the tick and the search act straight away
document.addEventListener("change", ev => {
  const f = ev.target.dataset && ev.target.dataset.dy, s = dy.cur;
  if (!f || !s) return;
  if (f === "tick") { s.items[+ev.target.dataset.i].listened = ev.target.checked; dySave(s).catch(fail); }
  if (f === "time") { s.time = ev.target.value; dySave(s, false).catch(fail); }
  if (f === "day" && ev.target.value) { s.day = ev.target.value; dy.day = s.day; for (const it of s.items) if (it.data && it.data.heard_day) it.listened = false; dySave(s).catch(fail); }
});
document.addEventListener("focusout", ev => {
  const f = ev.target.dataset && ev.target.dataset.dy, s = dy.cur;
  if (!s || (f !== "notes" && f !== "inotes")) return;
  if (f === "notes") s.notes = ev.target.value; else s.items[+ev.target.dataset.i].notes = ev.target.value;
  dySave(s, false).then(() => { const n = $("#dySavedNote"); if (n) n.textContent = "Saved"; }).catch(fail);
});
let dySearchTimer;
document.addEventListener("input", ev => {
  if (!ev.target.dataset || ev.target.dataset.dy !== "search") return;
  clearTimeout(dySearchTimer);
  dySearchTimer = setTimeout(async () => {
    const q = ev.target.value.trim(), box = $("#dyHits");
    if (!box) return;
    if (q.length < 2) { box.innerHTML = ""; return; }
    const rows = (await call("library", {query: q})).slice(0, 8);
    box.innerHTML = rows.map(c => `<div class="row" data-act="dyPick" data-id="${c.id}">${cover(c)}<div class="grow"><div class="t">${esc(c.title)}</div></div></div>`).join("")
      || `<div class="s">No CD matches.</div>`;
  }, 250);
});

/* the CD page's Diary section */
async function cdDiaryHtml(id) {
  let r;
  try { r = await call("diary_cd", {id}); } catch (e) { return ""; }
  const rated = r.entries.filter(e => e.kind === "cd" && e.stars).slice().reverse();
  return `<div class="sect">Diary <button class="chip" data-act="dyLogCd" data-id="${id}">+ Log</button></div>
    ${r.entries.length ? r.entries.map(e => `<div class="dy-entry" data-act="dyGo" data-v="${e.day}"><b>${esc(e.day)}</b>
      ${e.stars ? `<span class="dy-st">${"★".repeat(e.stars)}</span>` : ""}<span class="s">${e.kind === "track" ? esc(dyFile(e.track)) + " · " : ""}${esc((e.notes || "").split("\n")[0].slice(0, 80))}</span></div>`).join("")
      + (rated.length ? `<div class="s">${rated.map(e => `★${e.stars} ${esc(e.day)}`).join(" → ")}</div>` : "")
    : `<div class="s">No diary entries yet.</div>`}`;
}
async function dyFromCd(el, a) {
  state.tab = "diary"; persist();
  if (a === "dyGo") { dy.day = el.dataset.v; state.sel = null; return render(); }
  dy.day = dyToday(); state.sel = null; render();
  const id = +el.dataset.id, c = await call("cd", {id});
  dy.data.cds[String(id)] = {id, title: c.title, cover_url: c.cover_url, pc_id: c.pc_id, rating: c.rating, adult: false};
  return dyNew([dyItem({kind: "cd", cd_id: id, title: c.title}, dy.day)]);
}

document.addEventListener("click", ev => {
  const tab = ev.target.closest(".tab");
  if (tab) return tab.dataset.tab === "add" ? plus().catch(fail) : setTab(tab.dataset.tab);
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
  if (ev.target.dataset.act === "pcConnect") {
    const address = $("#pcAddr").value.trim(), code = $("#pcCode").value.trim();
    state.pcAddr = address;
    if (!address || !/^\d{6}$/.test(code)) return toast("Type the PC's address and the 6-digit code");
    if (!(await localNetwork())) return toast(NO_LAN);
    try {
      const r = await call("pc_connect", {address, code});
      state.pc = r;
      showConn();
      toast(`Connected to ${r.pc_name}: ${r.sync.summary.library_index} CDs`);
      renderList();
      renderDetail();
    } catch (e) { fail(e); }
    return;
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

/* the player's seek bar and speed */
document.addEventListener("input", ev => {
  if (ev.target.id === "seek") audio.currentTime = +ev.target.value;
});
document.addEventListener("change", ev => {
  if (ev.target.id === "rate" && state.now) { state.now.rate = +ev.target.value; audio.playbackRate = state.now.rate; }
  if (ev.target.name === "dlmode") {
    state.dlMode = ev.target.value;
    document.querySelectorAll(".pick").forEach(p => p.classList.toggle("on", p.contains(ev.target)));
  }
});

/* look for the PC when the app opens, whenever it comes back to the front, and every minute while
   it's open: arriving home syncs straight away, and at home the PC's own changes come in every few minutes */
document.addEventListener("visibilitychange", () => { if (!document.hidden) checkPc(true); });
let ticks = 0;
setInterval(() => {
  if (document.hidden || !state.pc.paired) return;
  ticks++;
  const wasHome = state.pc.online;
  checkPc(!wasHome || ticks % 5 === 0);
}, 60000);

render();
checkSavedFiles().then(() => checkPc(true));
call("alerts_status").then(r => {
  state.alerts = r.on;
  if (r.on && window.Py && Py.priceAlerts) Py.priceAlerts(true, false);     // keep the daily job in place
  if (state.tab === "shop") renderList(true);
}, () => {});
window.__open();
