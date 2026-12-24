/* Shopping tab: paste DLsite (or other store) links or RJ/BJ codes, get a price-watched list with price history.
   Items stand alone; the library isn't involved. Styles are shared with the Wishlist tab (.wl-*). */
(() => {
"use strict";
const { ask, $, esc, api, toast, store, views, fmtDate, safeUrl, showView } = window.OtomeApp;

const STORE_NAMES = { "dlsite-girls": "DLsite", "dlsite-garumani": "DLsite", stellaplayer: "STELLA PLAYER", skitdolce: "SKiT Dolce",
  booth: "BOOTH", animate: "animate", gamers: "Gamers", stellaworth: "Stellaworth",
  digiket: "DiGiket", gyutto: "Gyutto", fanza: "FANZA" };
const SORTS = {
  sale: ["On sale first", (a, b) => (b.sale - a.sale) || (b.pct - a.pct) || (!!b.price - !!a.price)],
  cheap: ["Cheapest first", (a, b) => (a.price || 1e9) - (b.price || 1e9)],
  ends: ["Sale ending soonest", (a, b) => (a.ends_in ?? 1e9) - (b.ends_in ?? 1e9)],
  added: ["Recently added", (a, b) => b.id - a.id],
  az: ["Title A–Z", (a, b) => (a.title || "").localeCompare(b.title || "")],
};
const S = { data: null, open: null, q: "", sort: store.get("otome.shopSort", "added"), busy: false, done: 0, total: 0, msg: "" };
if (!SORTS[S.sort]) S.sort = "added";
const root = $("#viewShopping");
const SUB = `<nav class="wl-sub" aria-label="Shopping">
      <button data-go="shopping" class="on">🛒 Shopping list</button><button data-go="wishlist" class="">🛍️ Library wishlist</button><button data-go="secondhand" class="">🔎 Second-hand</button></nav>`;
const yen = n => "¥" + Number(n || 0).toLocaleString("en-US");
const shop = k => STORE_NAMES[k] || k;
const isStale = iso => !iso || Date.now() - new Date(iso).getTime() > (S.data.stale_hours || 12) * 36e5;

function ago(iso) {
  if (!iso) return "never";
  const m = Math.round((Date.now() - new Date(iso).getTime()) / 6e4);
  return m < 1 ? "just now" : m < 60 ? `${m} min ago` : m < 1440 ? `${Math.round(m / 60)} h ago` : `${Math.round(m / 1440)} days ago`;
}
const endsText = n => n <= 0 ? "ends today" : n === 1 ? "ends tomorrow" : `ends in ${n} days`;
function tags(i) {
  return [
    i.sale && `<span class="wl-tag sale">−${i.pct}%</span>`,
    i.ends_in != null && i.ends_in <= 7 && `<span class="wl-tag soon">${endsText(i.ends_in)}</span>`,
    i.at_low && `<span class="wl-tag low">★ lowest I've seen</span>`,
    i.under_target && `<span class="wl-tag under">≤ your ${yen(i.max_price)}</span>`,
    i.in_stock === 0 && `<span class="wl-tag">out of stock</span>`,
    i.error && `<span class="wl-tag" title="${esc(i.error)}">⚠ last check failed</span>`,
  ].filter(Boolean).join("");
}
const priceHtml = i => i.price
  ? `<span class="wl-price">${yen(i.price)}</span>${i.sale ? `<span class="wl-was">${yen(i.list_price)}</span>` : ""}`
  : `<span class="muted">${i.checked_at ? "no price" : "checking…"}</span>`;
const cover = i => `<div class="wl-cv">${safeUrl(i.cover_url) ? `<img src="${esc(safeUrl(i.cover_url))}" alt="" loading="lazy" referrerpolicy="no-referrer">` : ""}${i.sale ? `<span class="wl-neon${i.at_low ? " low" : ""}">−${i.pct}%</span>` : ""}</div>`;

/* the price over time as a step line: one point per change this app has seen */
function spark(h) {
  if (h.length < 2) return "";
  const W = 320, H = 70, P = 8, ys = h.map(r => r.price), lo = Math.min(...ys), hi = Math.max(...ys), span = hi - lo || 1;
  const x = k => P + (W - 2 * P) * k / (h.length - 1), y = v => H - P - (H - 2 * P) * (v - lo) / span;
  let d = `M${x(0)},${y(ys[0])}`;
  for (let k = 1; k < h.length; k++) d += ` H${x(k)} V${y(ys[k])}`;
  return `<svg class="sp-spark" viewBox="0 0 ${W} ${H}" role="img" aria-label="Price history from ${yen(ys[0])} to ${yen(ys[ys.length - 1])}">
    <path d="${d}" fill="none" stroke="var(--rose)" stroke-width="2"/>${h.map((r, k) => `<circle cx="${x(k)}" cy="${y(r.price)}" r="3" fill="var(--rose)"><title>${esc(fmtDate(r.seen_at.slice(0, 10)))} · ${yen(r.price)}</title></circle>`).join("")}
    <text x="${P}" y="${H - 1}" font-size="10" fill="var(--muted)">low ${yen(lo)}</text><text x="${W - P}" y="10" font-size="10" text-anchor="end" fill="var(--muted)">high ${yen(hi)}</text></svg>`;
}

function detail(i) {
  const hist = i.history.slice().reverse();
  const facts = [i.ends && i.pct ? `sale until ${fmtDate(i.ends)}` : "", i.maker, `checked ${ago(i.checked_at)}`, ].filter(Boolean).join(" · ");
  const failed = i.error ? `<p class="hint">The last check failed (${esc(i.error)}). The shop may refuse automatic visits, or the link may no longer exist. Open it in your browser to see.</p>` : "";
  return `<div class="wl-detail" data-id="${i.id}">
    <p class="muted">${esc(facts)} · <a href="${esc(safeUrl(i.url))}" target="_blank" rel="noopener noreferrer">open on ${esc(shop(i.store))} ↗</a></p>${failed}
    <h4>Price history</h4>
    ${spark(i.history)}
    ${hist.length ? `<ul class="wl-log">${hist.map(r => `<li>${esc(fmtDate(r.seen_at.slice(0, 10)))} · ${yen(r.price)}${r.pct ? ` (−${r.pct}% off ${yen(r.list_price)})` : ""}</li>`).join("")}</ul>
      <p class="muted">${i.lowest ? `Lowest seen ${yen(i.lowest.price)}. ` : ""}${i.last_sale ? `Last sale seen ${esc(fmtDate(i.last_sale.seen_at.slice(0, 10)))} (−${i.last_sale.pct}%). ` : ""}History is what this app has seen on its own checks, so it fills in as you refresh over time.</p>`
      : `<p class="muted">Nothing yet — check the price to start the history.</p>`}
    <form class="wl-form" data-form="edit"><label>I'd buy it at or under (¥) <input name="max" type="number" min="0" step="10" value="${i.max_price || ""}" placeholder="—" style="width:110px"></label>
      <input class="search" name="note" aria-label="Note" type="text" maxlength="2000" placeholder="Note (optional)" value="${esc(i.note)}"><button class="btn" type="submit">Save</button></form>
    <div class="wl-actions"><button class="btn" data-act="check">↻ Check price</button><button class="btn" data-act="sh">🔎 Find second-hand</button><button class="btn ghost danger" data-act="drop">Remove from list</button></div></div>`;
}

function card(i) {
  const open = S.open === i.id;
  return `<article class="wl-card${open ? " open" : ""}" data-id="${i.id}">
    <button class="wl-row" data-act="toggle" aria-expanded="${open}">${cover(i)}
      <span class="wl-mid"><b class="wl-title">${esc(i.title || i.url)}</b>
        <span class="muted">${esc([i.maker, i.note].filter(Boolean).join(" · ") || shop(i.store))}</span>
        <span class="wl-tags">${tags(i) || `<span class="muted">${i.last_sale ? `last sale ${esc(fmtDate(i.last_sale.seen_at.slice(0, 10)))} (−${i.last_sale.pct}%)` : ""}</span>`}</span></span>
      <span class="wl-right">${priceHtml(i)}<span class="wl-store">${esc(shop(i.store))}</span>${i.change ? `<span class="${i.change < 0 ? "wl-drop" : "wl-rise"}">${i.change < 0 ? "▼" : "▲"} ${yen(Math.abs(i.change))} since first seen</span>` : ""}</span></button>
    ${open ? detail(i) : ""}</article>`;
}

function tile(k, v, s, cls) { return `<div class="wl-tile ${cls || ""}"><div class="k">${k}</div><div class="v">${esc(v)}</div><div class="s">${esc(s || "")}</div></div>`; }

function render() {
  if (!S.data) return;
  const items = S.data.items, priced = items.filter(i => i.price), sale = items.filter(i => i.sale);
  const soon = sale.filter(i => i.ends_in != null && i.ends_in <= 3);
  const total = priced.reduce((s, i) => s + i.price, 0), full = priced.reduce((s, i) => s + i.list_price, 0);
  const at = items.reduce((m, i) => (i.checked_at || "") > m ? i.checked_at : m, "");
  const q = S.q.trim().toLowerCase();
  const rows = items.filter(i => !q || [i.title, i.maker, i.note, shop(i.store)].some(s => (s || "").toLowerCase().includes(q))).sort(SORTS[S.sort][1]);
  const focus = document.activeElement && root.contains(document.activeElement) ? document.activeElement : null;
  const keep = focus && focus.dataset.keep ? { k: focus.dataset.keep, at: focus.selectionStart, v: focus.value } : null;
  root.innerHTML = `<div class="wl">
    ${SUB}
    <div class="wl-head"><h2>🛒 Shopping list</h2>
      <label class="field"><span>Sort</span><select data-f="sort">${Object.entries(SORTS).map(([k, [n]]) => `<option value="${k}" ${k === S.sort ? "selected" : ""}>${n}</option>`).join("")}</select></label>
      <button class="btn primary" data-act="refresh" ${S.busy || !items.length ? "disabled" : ""}>↻ Refresh prices</button></div>
    <form class="sp-add" data-form="add">
      <textarea aria-label="Links or text to add" name="text" rows="3" data-keep="add" placeholder="Paste DLsite links or RJ / BJ codes here — one per line or several at once. STELLA PLAYER, SKiT Dolce, BOOTH, animate, Gamers, Stellaworth, DiGiket, Gyutto and FANZA links work too."></textarea>
      <button class="btn primary" type="submit" ${S.busy ? "disabled" : ""}>＋ Add to list</button></form>
    <p class="hint" role="status">${S.busy ? `Checking prices… ${S.done} of ${S.total}` : items.length ? `Prices last checked ${ago(at)}. They refresh by themselves when older than ${S.data.stale_hours} hours.` : ""}${S.msg ? " " + esc(S.msg) : ""}</p>
    ${items.length ? `<div class="wl-tiles">
      ${tile("On the list", items.length, `${priced.length} with a price`)}
      ${tile("On sale now", sale.length, sale.length ? `save ${yen(sale.reduce((s, i) => s + i.list_price - i.price, 0))} if you buy them` : "nothing right now", sale.length ? "hot" : "")}
      ${tile("Sales ending soon", soon.length, "within 3 days")}
      ${tile("Buy everything today", yen(total), full > total ? `${yen(full)} at full price` : "")}</div>
      <div class="wl-head" style="margin-bottom:10px"><input class="search" data-f="q" data-keep="q" aria-label="Search the list" type="search" placeholder="Search the list…" value="${esc(S.q)}" style="flex:1"></div>
      <div class="wl-list">${rows.map(card).join("") || `<p class="hint">Nothing matches that search.</p>`}</div>`
      : `<div class="empty"><div class="big">🛒</div><strong>Your shopping list is empty</strong><p>Paste a DLsite link or an RJ code above to start watching its price.</p></div>`}
  </div>`;
  if (keep) { const el = root.querySelector(`[data-keep="${keep.k}"]`); if (el) { el.focus(); try { el.setSelectionRange(keep.at, keep.at); } catch (e) { /* not a text field */ } } }
}

async function load() { S.data = await api("/api/shopping"); render(); }
function replace(row) { const k = S.data.items.findIndex(i => i.id === row.id); if (k >= 0) S.data.items[k] = row; else S.data.items.unshift(row); }
async function post(path, body) {
  try { return await api(`/api/shopping/${path}`, { method: "POST", body }); } catch (e) { toast(e.message, true); return null; }
}

/* read the given ids two at a time to stay polite to the shops; failures stay on the row */
async function checkMany(ids) {
  const q = [...ids];
  if (!q.length) return;
  S.busy = true; S.done = 0; S.total = q.length; render();
  await Promise.all([0, 1].map(async () => {
    while (q.length) { const r = await post("refresh", { id: q.shift() }); if (r) replace(r); S.done++; render(); }
  }));
  S.busy = false; render();
}
const refreshAll = force => !S.busy && S.data && checkMany(S.data.items.filter(i => force || isStale(i.checked_at)).map(i => i.id));

root.addEventListener("click", async e => {
  const go = e.target.closest("[data-go]");
  if (go) return showView(go.dataset.go);
  const b = e.target.closest("[data-act]");
  if (!b) return;
  const card = b.closest("[data-id]"), id = card && +card.dataset.id;
  switch (b.dataset.act) {
    case "refresh": return refreshAll(true);
    case "toggle": S.open = S.open === id ? null : id; return render();
    case "check": return checkMany([id]);
    case "sh": return showView("secondhand", { go: { title: S.data.items.find(i => i.id === id).title } });
    case "drop":
      if (!await ask("Take this off your shopping list? Its price history is deleted too.", "Remove", true)) return;
      if (await post("remove", { id })) { S.data.items = S.data.items.filter(i => i.id !== id); S.open = null; render(); }
  }
});
root.addEventListener("submit", async e => {
  e.preventDefault();
  const f = e.target, fd = new FormData(f);
  if (f.dataset.form === "add") {
    const text = String(fd.get("text") || "").trim();
    if (!text) return;
    const r = await post("add", { text });
    if (!r) return;
    r.added.forEach(replace);
    const parts = [r.added.length && `Added ${r.added.length}`, r.duplicates.length && `${r.duplicates.length} already on the list`,
      r.rejected.length && `couldn't read: ${r.rejected.join(", ")}`].filter(Boolean);
    S.msg = parts.join(" · "); r.rejected.length && toast(`Not a store link the list can read: ${r.rejected.join(", ")}`, true);
    render();
    return checkMany(r.added.map(i => i.id));
  }
  const id = +f.closest("[data-id]").dataset.id;
  const r = await post("update", { id, max_price: fd.get("max"), note: fd.get("note") });
  if (r) { replace(r); render(); toast("Saved"); }
});
root.addEventListener("change", e => {
  if (e.target.dataset.f !== "sort") return;
  S.sort = e.target.value; store.set("otome.shopSort", S.sort); render();
});
root.addEventListener("input", e => { if (e.target.dataset.f === "q") { S.q = e.target.value; render(); } });

views.shopping = {
  show() {
    root.innerHTML = `<div class="wl"><p class="hint">Loading…</p></div>`;
    load().then(() => refreshAll(false)).catch(err => { root.innerHTML = `<div class="wl"><div class="err">${esc(err.message)}</div></div>`; });
  },
};
})();
