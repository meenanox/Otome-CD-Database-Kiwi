/* Wishlist tab: CDs you want to buy, priced from the stores each one is linked to.
   Prices and sales only ever show here, never in the library. Loaded after app.js, which exposes window.OtomeApp. */
(() => {
"use strict";
const { ask, $, esc, api, toast, store, coverSrc, showView, views, openDetail, fmtDate, safeUrl, state } = window.OtomeApp;

const STORE_NAMES = { "dlsite-girls": "DLsite", "dlsite-garumani": "DLsite", stellaplayer: "STELLA PLAYER", skitdolce: "SKiT Dolce",
  booth: "BOOTH", animate: "animate", gamers: "Gamers", stellaworth: "Stellaworth",
  digiket: "DiGiket", gyutto: "Gyutto", fanza: "FANZA" };
const SORTS = {
  sale: ["On sale first", (a, b) => (b.sale - a.sale) || (b.pct - a.pct) || (!!b.best - !!a.best)],
  cheap: ["Cheapest first", (a, b) => (a.best ? a.best.price : 1e9) - (b.best ? b.best.price : 1e9)],
  ends: ["Sale ending soonest", (a, b) => (a.ends_in ?? 1e9) - (b.ends_in ?? 1e9)],
  added: ["Recently added", (a, b) => (b.added_at || "").localeCompare(a.added_at || "")],
  az: ["Title A–Z", (a, b) => a.title.localeCompare(b.title)],
};
const W = { data: null, open: null, sort: store.get("otome.wishSort", "sale"), busy: false, done: 0, total: 0, msg: "" };
if (!SORTS[W.sort]) W.sort = "sale";
const root = $("#viewWishlist");
const SUB = `<nav class="wl-sub" aria-label="Shopping">
      <button data-go="shopping" class="">🛒 Shopping list</button><button data-go="wishlist" class="on">🛍️ Library wishlist</button><button data-go="secondhand" class="">🔎 Second-hand</button></nav>`;
const yen = n => "¥" + Number(n || 0).toLocaleString("en-US");
const shop = k => STORE_NAMES[k] || k;
const byId = id => W.data && W.data.items.find(i => i.cd_id === id);

function ago(iso) {
  if (!iso) return "never";
  const m = Math.round((Date.now() - new Date(iso).getTime()) / 6e4);
  return m < 1 ? "just now" : m < 60 ? `${m} min ago` : m < 1440 ? `${Math.round(m / 60)} h ago` : `${Math.round(m / 1440)} days ago`;
}
function endsText(n) { return n <= 0 ? "ends today" : n === 1 ? "ends tomorrow" : `ends in ${n} days`; }
function tags(i) {
  return [
    i.sale && `<span class="wl-tag sale">−${i.pct}%</span>`,
    i.ends_in != null && i.ends_in <= 7 && `<span class="wl-tag soon">${endsText(i.ends_in)}</span>`,
    i.at_low && `<span class="wl-tag low">★ lowest I've seen</span>`,
    i.under_target && `<span class="wl-tag under">≤ your ${yen(i.max_price)}</span>`,
    i.owned && `<span class="wl-tag">✓ owned</span>`,
  ].filter(Boolean).join("");
}
const priceHtml = i => i.best
  ? `<span class="wl-price">${yen(i.best.price)}</span>${i.sale ? `<span class="wl-was">${yen(i.best.list_price)}</span>` : ""}`
  : `<span class="muted">${i.links.length ? "not checked yet" : "no store linked"}</span>`;
const coverHtml = i => { const src = coverSrc({ cover_path: i.cover_path }); return `<div class="wl-cv">${src ? `<img src="${esc(src)}" alt="" loading="lazy">` : ""}${i.sale ? `<span class="wl-neon${i.at_low ? " low" : ""}">−${i.pct}%</span>` : ""}</div>`; };

async function load() {
  W.data = await api("/api/wishlist");
  state.wish = new Set(W.data.items.map(i => i.cd_id));
  render();
}
function replaceItem(row) {
  const items = W.data.items, k = items.findIndex(i => i.cd_id === row.cd_id);
  if (k >= 0) items[k] = row; else items.unshift(row);
}

/* check every stale item (or all of them when forced), two at a time to stay polite to the shops */
async function refreshAll(force) {
  if (W.busy || !W.data) return;
  const q = W.data.items.filter(i => i.links.length && (force || isStale(i.checked_at))).map(i => i.cd_id);
  if (!q.length) { if (force) toast("Nothing to check — link a store to a CD first.", true); return; }
  W.busy = true; W.done = 0; W.total = q.length; render();
  await Promise.all([0, 1].map(async () => {
    while (q.length) {
      const id = q.shift();
      try { replaceItem(await api("/api/wishlist/refresh", { method: "POST", body: { cd_id: id } })); } catch (e) { /* the row keeps its last reading */ }
      W.done++; render();
    }
  }));
  W.busy = false; render();
}
const isStale = iso => !iso || Date.now() - new Date(iso).getTime() > (W.data.stale_hours || 12) * 36e5;

function tile(k, v, s, cls) { return `<div class="wl-tile ${cls || ""}"><div class="k">${k}</div><div class="v">${esc(v)}</div><div class="s">${esc(s || "")}</div></div>`; }

function offerRow(i, l) {
  const best = i.best && i.best.store === l.store && i.links.filter(x => x.price).length > 1;
  const facts = [l.ends && l.pct && `sale until ${fmtDate(l.ends)}`, l.price && l.in_stock === 0 && "out of stock", l.error && `last check failed: ${l.error}`,
    l.checked_at && `checked ${ago(l.checked_at)}`].filter(Boolean).join(" · ");
  return `<div class="wl-off${best ? " best" : ""}">
    <span class="wl-store">${esc(shop(l.store))}${best ? " ✓" : ""}</span>
    <span>${l.price ? `<span class="wl-price sm">${yen(l.price)}</span>${l.pct ? `<span class="wl-was">${yen(l.list_price)}</span> <span class="wl-tag sale">−${l.pct}%</span>` : ""}` : `<span class="muted">not checked yet</span>`}</span>
    <span class="muted">${esc(facts)}</span>
    <span>${safeUrl(l.url) ? `<a href="${esc(safeUrl(l.url))}" target="_blank" rel="noopener noreferrer">open ↗</a>` : ""}
      <button class="link-btn" data-act="unlink" data-store="${esc(l.store)}" title="Stop watching this store" aria-label="Unlink ${esc(shop(l.store))}">✕</button></span></div>`;
}

function detail(i) {
  const hist = i.history.slice().reverse();
  return `<div class="wl-detail" data-id="${i.cd_id}">
    <h4>Where to buy <span class="muted">${i.links.length}</span></h4>
    ${i.links.length ? i.links.map(l => offerRow(i, l)).join("") : `<p class="muted">No store linked yet. Paste a link from DLsite, STELLA PLAYER, SKiT Dolce, BOOTH, animate, Gamers, Stellaworth, DiGiket, Gyutto or FANZA.</p>`}
    <form class="wl-form" data-form="link"><input class="search" name="url" aria-label="Store link" type="url" placeholder="Paste a store link" autocomplete="off" required><button class="btn" type="submit">Add link</button>
      <button class="btn" type="button" data-act="check">↻ Check prices</button></form>
    <h4>Price history</h4>
    ${hist.length ? `<ul class="wl-log">${hist.map(r => `<li>${esc(fmtDate(r.seen_at.slice(0, 10)))} · ${esc(shop(r.store))} · ${yen(r.price)}${r.pct ? ` (−${r.pct}%)` : ""}</li>`).join("")}</ul>
      <p class="muted">Changes seen by this app's own checks, so it fills in as you refresh over time.</p>`
      : `<p class="muted">Nothing yet — check prices to start the history.</p>`}
    <form class="wl-form" data-form="max"><label>I'd buy it at or under (¥) <input name="max" type="number" min="0" step="10" value="${i.max_price || ""}" placeholder="—" style="width:110px"></label><button class="btn" type="submit">Save</button></form>
    <div class="wl-actions"><button class="btn" data-act="open-cd">Open CD details</button>
      <button class="btn" data-act="sh">🔎 Find second-hand</button>
      <button class="btn primary" data-act="bought">💿 Bought it — mark as owned</button>
      <button class="btn ghost danger" data-act="drop">Remove from wishlist</button></div></div>`;
}

function card(i) {
  const open = W.open === i.cd_id;
  return `<article class="wl-card${open ? " open" : ""}" data-id="${i.cd_id}">
    <button class="wl-row" data-act="toggle" aria-expanded="${open}">${coverHtml(i)}
      <span class="wl-mid"><b class="wl-title">${esc(i.title)}</b>
        <span class="muted">${esc([i.cast.slice(0, 3).join(", "), i.series].filter(Boolean).join(" · ") || "—")}</span>
        <span class="wl-tags">${tags(i) || `<span class="muted">${i.last_sale ? `last sale ${esc(fmtDate(i.last_sale.seen_at.slice(0, 10)))} (−${i.last_sale.pct}%)` : ""}</span>`}</span></span>
      <span class="wl-right">${priceHtml(i)}${i.best ? `<span class="wl-store">${esc(shop(i.best.store))}</span>` : ""}</span></button>
    ${open ? detail(i) : ""}</article>`;
}

function render() {
  if (!W.data) return;
  const items = W.data.items, priced = items.filter(i => i.best);   // totals follow the rows, which refresh one by one
  const t = { count: items.length, priced: priced.length, total: priced.reduce((s, i) => s + i.best.price, 0),
    full: priced.reduce((s, i) => s + i.best.list_price, 0), checked_at: items.reduce((m, i) => (i.checked_at || "") > m ? i.checked_at : m, "") };
  const sale = items.filter(i => i.sale), soon = sale.filter(i => i.ends_in != null && i.ends_in <= 3);
  const rows = items.slice().sort(SORTS[W.sort][1]);
  const keep = document.activeElement && root.contains(document.activeElement) && document.activeElement.name;
  root.innerHTML = `<div class="wl">
    ${SUB}
    <div class="wl-head"><h2>🛍️ Library wishlist</h2>
      <label class="field"><span>Sort</span><select data-f="sort">${Object.entries(SORTS).map(([k, [n]]) => `<option value="${k}" ${k === W.sort ? "selected" : ""}>${n}</option>`).join("")}</select></label>
      <button class="btn primary" data-act="refresh" ${W.busy || !items.length ? "disabled" : ""}>↻ Refresh prices</button></div>
    <p class="hint" role="status">${W.busy ? `Checking prices… ${W.done} of ${W.total}` : items.length ? `Prices last checked ${ago(t.checked_at)}. They refresh by themselves when older than ${W.data.stale_hours} hours.` : ""}${W.msg ? " " + esc(W.msg) : ""}</p>
    ${items.length ? `<div class="wl-tiles">
      ${tile("Wanted", t.count, `${t.priced} with a price`)}
      ${tile("On sale now", sale.length, sale.length ? `save ${yen(sale.reduce((s, i) => s + i.best.list_price - i.best.price, 0))} if you buy them` : "nothing right now", sale.length ? "hot" : "")}
      ${tile("Sales ending soon", soon.length, "within 3 days")}
      ${tile("Buy everything today", yen(t.total), t.full > t.total ? `${yen(t.full)} at full price` : "")}</div>
      <div class="wl-list">${rows.map(card).join("")}</div>`
      : `<div class="empty"><div class="big">🛍️</div><strong>Your wishlist is empty</strong><p>Open a CD and press “🛍️ Add to wishlist”. If it came from DLsite, STELLA PLAYER, SKiT Dolce or a shop, its price is picked up automatically.</p></div>`}
  </div>`;
  if (keep) { const el = root.querySelector(`[name="${keep}"]`); if (el) el.focus(); }
}

async function act(id, path, body) {
  try { const r = await api(`/api/wishlist/${path}`, { method: "POST", body: { cd_id: id, ...body } }); return r; }
  catch (e) { toast(e.message, true); return null; }
}
async function checkOne(id) {
  W.msg = "Checking prices…"; render();
  const r = await act(id, "refresh");
  W.msg = "";
  if (r) { replaceItem(r); const errs = r.links.filter(l => l.error); if (errs.length) toast(`Couldn't read: ${errs.map(l => shop(l.store)).join(", ")}`, true); }
  render();
}

root.addEventListener("click", async e => {
  const go = e.target.closest("[data-go]");
  if (go) return showView(go.dataset.go);
  const b = e.target.closest("[data-act]");
  if (!b) return;
  const card = b.closest("[data-id]"), id = card && +card.dataset.id;
  switch (b.dataset.act) {
    case "sh": return showView("secondhand", { go: { cd_id: id } });
    case "refresh": return refreshAll(true);
    case "toggle": W.open = W.open === id ? null : id; return render();
    case "check": return checkOne(id);
    case "open-cd": return openDetail(id);
    case "unlink": { const r = await act(id, "unlink", { store: b.dataset.store }); if (r) { replaceItem(r); render(); } return; }
    case "drop": {
      if (!await ask("Take this CD off your wishlist? Its price history is deleted too.", "Remove", true)) return;
      if (await act(id, "remove")) { W.data.items = W.data.items.filter(i => i.cd_id !== id); state.wish.delete(id); W.open = null; await load(); }
      return;
    }
    case "bought": {
      try {
        await api(`/api/cds/${id}`, { method: "PATCH", body: { owned: true } });
        await act(id, "remove"); state.wish.delete(id); W.open = null;
        const cd = state.cds.find(c => c.id === id); if (cd) cd.owned = true;
        toast("Marked as owned and taken off the wishlist"); await load();
      } catch (err) { toast(err.message, true); }
    }
  }
});
root.addEventListener("submit", async e => {
  e.preventDefault();
  const f = e.target, id = +f.closest("[data-id]").dataset.id;
  if (f.dataset.form === "link") {
    const r = await act(id, "link", { url: new FormData(f).get("url") });
    if (r) { replaceItem(r); render(); await checkOne(id); }
  } else if (f.dataset.form === "max") {
    const r = await act(id, "max", { max_price: new FormData(f).get("max") });
    if (r) { replaceItem(r); render(); toast("Saved"); }
  }
});
root.addEventListener("change", e => {
  if (e.target.dataset.f !== "sort") return;
  W.sort = e.target.value; store.set("otome.wishSort", W.sort); render();
});

views.wishlist = {
  show() {
    root.innerHTML = `<div class="wl"><p class="hint">Loading…</p></div>`;
    load().then(() => refreshAll(false)).catch(e => { root.innerHTML = `<div class="wl"><div class="err">${esc(e.message)}</div></div>`; });
  },
};
})();
