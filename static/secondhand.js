/* Second-hand tab: search resale marketplaces for one item, only when you press Search.
   Results are a one-off snapshot, kept apart from the price watcher so they never touch first-party prices. */
(() => {
"use strict";
const { $, esc, api, toast, store, views, safeUrl, showView } = window.OtomeApp;

const S = { query: store.get("otome.shQuery", ""), data: null, busy: false, weak: false, only: "all", err: "", mercari: false };
const root = $("#viewSecondhand");
const SUB = `<nav class="wl-sub" aria-label="Shopping">
      <button data-go="shopping" class="">🛒 Shopping list</button><button data-go="wishlist" class="">🛍️ Library wishlist</button><button data-go="secondhand" class="on">🔎 Second-hand</button></nav>`;
const yen = n => "¥" + Number(n || 0).toLocaleString("en-US");
const WEAK = 0.5;                    // below this a listing is probably another volume, a lot or goods

function ago(iso) {
  const m = Math.round((Date.now() - new Date(iso).getTime()) / 6e4);
  return m < 1 ? "just now" : m < 60 ? `${m} min ago` : `${Math.round(m / 60)} h ago`;
}
function endsText(iso) {
  const ms = new Date(iso).getTime() - Date.now();
  if (!iso || isNaN(ms)) return "";
  return ms <= 0 ? "ended" : ms < 36e5 ? "ends within the hour" : ms < 864e5 ? `ends in ${Math.round(ms / 36e5)} h` : `ends in ${Math.round(ms / 864e5)} days`;
}
const storeName = k => (S.data.stores.find(s => s.store === k) || {}).name || k;

function card(r) {
  const img = safeUrl(r.image), url = safeUrl(r.url);
  const price = r.price == null ? `<span class="muted">no price</span>` : `<span class="wl-price">${yen(r.price)}</span>`;
  const ship = r.price == null ? "" : r.shipping ? `<span class="muted">+ ${yen(r.shipping)} postage = ${yen(r.total)}</span>`
    : r.store === "yahoo" ? `<span class="muted">postage not shown</span>` : "";
  const tags = [
    r.condition && `<span class="wl-tag">${esc(r.condition)}</span>`,
    r.kind === "auction" && `<span class="wl-tag soon">auction · ${r.bids} bid${r.bids === 1 ? "" : "s"}${r.ends ? " · " + esc(endsText(r.ends)) : ""}</span>`,
    !r.in_stock && `<span class="wl-tag">sold out</span>`,
    ...r.flags.map(f => `<span class="wl-tag under">${esc(f)}</span>`),
  ].filter(Boolean).join("");
  return `<a class="wl-card sh-card${r.score < WEAK ? " weak" : ""}" href="${esc(url)}" target="_blank" rel="noopener noreferrer">
    <span class="wl-cv">${img ? `<img src="${esc(img)}" alt="" loading="lazy" referrerpolicy="no-referrer">` : ""}</span>
    <span class="wl-mid"><b class="wl-title">${esc(r.title)}</b>
      <span class="wl-tags"><span class="wl-store">${esc(storeName(r.store))}</span>${tags}</span>
      ${r.seller ? `<span class="muted">seller ${esc(r.seller)}</span>` : ""}</span>
    <span class="wl-right">${price}${ship}<span class="muted">${Math.round(r.score * 100)}% match ↗</span></span></a>`;
}

function render() {
  const d = S.data;
  const shown = d ? d.results.filter(r => S.only === "all" || r.store === S.only) : [];
  const strong = shown.filter(r => r.score >= WEAK), weak = shown.filter(r => r.score < WEAK);
  const best = d && d.best;
  const keep = document.activeElement && root.contains(document.activeElement) && document.activeElement.name === "q";
  root.innerHTML = `<div class="wl">
    ${SUB}
    <div class="wl-head"><h2>🔎 Second-hand search</h2></div>
    <p class="hint">Looks through Surugaya, Book-Off, Yahoo Auctions and Rakuten for one item, only when you press Search. Nothing here is added to your price history or to the prices on your lists.</p>
    <form class="sh-form" data-form="search">
      <input class="search" name="q" aria-label="Search second-hand shops" type="search" value="${esc(S.query)}" placeholder="e.g. DIABOLIK LOVERS ドS吸血CD Vol.4 逆巻ライト cv.平川大輔" ${S.busy ? "disabled" : ""}>
      <button class="btn primary" type="submit" ${S.busy ? "disabled" : ""}>${S.busy ? "Searching…" : "🔎 Search"}</button></form>
    ${S.err ? `<div class="err">${esc(S.err)}</div>` : ""}
    ${d ? `
    <div class="sh-stores">${d.stores.map(s => s.error
        ? `<a class="wl-tag sh-chip" href="${esc(safeUrl(s.url))}" target="_blank" rel="noopener noreferrer" title="${esc(s.error)}">${esc(s.name)} ⚠ couldn't read · open search ↗</a>`
        : `<button class="wl-tag sh-chip${S.only === s.store ? " on" : ""}" data-only="${s.store}">
        ${esc(s.name)} · ${s.count}${s.cached ? ` <small>(read ${ago(s.fetched_at)})</small>` : ""}</button>`).join("")}
      ${S.only !== "all" ? `<button class="wl-tag sh-chip" data-only="all">show all</button>` : ""}
      <button class="btn ghost" data-act="again" ${S.busy ? "disabled" : ""}>↻ Search again</button></div>
    ${d.stores.some(s => s.error) ? `<p class="hint">Shops marked ⚠ didn't let the app read them. Some refuse automatic visits, and Yahoo Auctions is closed to visitors from Europe. “Open search” tries the same search in your browser.</p>` : ""}
    <div class="sh-links"><b>Mercari &amp; resellers</b><span class="muted">${S.mercari ? "Mercari was read in a background browser; the links below open the real search" : "these only load in a browser: open them yourself, or let a background browser read Mercari for you (one slow, rate-limited load)"}</span>
      ${S.mercari ? "" : `<div class="sh-linkrow"><button class="btn ghost" data-act="mercari" ${S.busy ? "disabled" : ""}>🌐 Read Mercari here</button></div>`}
      ${d.links.map(l => `<div class="sh-linkrow"><span class="sh-lname">${esc(l.name)}</span>${(l.variants || [{ label: "Open search", url: l.url }]).map(v => `<a class="wl-tag sh-chip" href="${esc(safeUrl(v.url))}" target="_blank" rel="noopener noreferrer">${esc(v.label)} ↗</a>`).join("")}</div>`).join("")}</div>
    ${best ? `<div class="wl-tile hot sh-best"><span class="k">Cheapest clean match${best.shipping ? " (with postage)" : ""}</span>
      <span class="v">${yen(best.total)}</span><span class="s">${esc(storeName(best.store))} · ${esc(best.title)}</span></div>`
      : `<p class="hint">No in-stock listing matched closely enough to call it a match.</p>`}
    <div class="wl-list">${strong.map(card).join("") || `<p class="hint">No close matches${weak.length ? " — the weaker ones are below." : "."}</p>`}</div>
    ${weak.length ? `<p><button class="btn ghost" data-act="weak">${S.weak ? "Hide" : "Show"} ${weak.length} weaker match${weak.length === 1 ? "" : "es"} (other volumes, lots, goods)</button></p>
      ${S.weak ? `<div class="wl-list">${weak.map(card).join("")}</div>` : ""}` : ""}` : ""}
  </div>`;
  if (keep) { const el = root.querySelector('[name="q"]'); el.focus(); el.setSelectionRange(el.value.length, el.value.length); }
}

async function run(body, force) {
  if (S.busy) return;
  S.busy = true; S.err = ""; render();
  try {
    S.mercari = !!body.mercari;
    S.data = await api("/api/secondhand/search", { method: "POST", body: { ...body, force } });
    S.query = S.data.query + (S.data.voice_actors.length ? " cv." + S.data.voice_actors.join(", ") : "");
    store.set("otome.shQuery", S.query);
    S.only = "all";
  } catch (e) { S.err = e.message; toast(e.message, true); }
  S.busy = false; render();
}

root.addEventListener("submit", e => {
  e.preventDefault();
  S.query = String(new FormData(e.target).get("q") || "").trim();
  run({ query: S.query }, false);
});
root.addEventListener("click", e => {
  const go = e.target.closest("[data-go]");
  if (go) return showView(go.dataset.go);
  const only = e.target.closest("[data-only]");
  if (only) { S.only = only.dataset.only; return render(); }
  const b = e.target.closest("[data-act]");
  if (!b) return;
  if (b.dataset.act === "weak") { S.weak = !S.weak; render(); }
  if (b.dataset.act === "again") run({ query: S.query, mercari: S.mercari }, true);
  if (b.dataset.act === "mercari") run({ query: S.query, mercari: true }, false);
});

views.secondhand = {
  /* opening the tab never searches; only a "Find second-hand" button on a card (opts.go) or the Search button does */
  show(opts = {}) {
    if (opts.go) { S.data = null; S.query = ""; render(); return run(opts.go, false); }
    render();
  },
};
})();
