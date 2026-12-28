/* Browse tab (it was called Voices, and its screen, address and file still are): the library by voice actor, series,
   label and staff. Every name is a card (cover mosaic, works, how much you've heard) and has a page with its works and
   links to the names around it. Built from the CD list app.js already holds: no API of its own.
   Addresses: #voices (the voice actors), #voices/3 (one of them, by id), #voices/series, #voices/series/<name>, and
   the same for label and staff. Loaded after app.js, which exposes window.OtomeApp. */
(() => {
"use strict";
const { $, esc, store, state, views, openDetail, showView, coverThumb, NOTE_SVG, listenStatus, listenBadge, ago, toast,
        filterLibrary, plural, vaShown, vaOther, vaNames, shownTitle, seriesFamily, seriesShown, seriesOther, seriesParts,
        labelShown, labelOther, staffNames, searchText, searchWords, goHash, renameView } = window.OtomeApp;

const root = $("#viewVoices");
// kind + open: the part and the name whose page is open. scope: which CDs that page counts (null: not chosen yet)
const V = { kind: "voice", open: null, chip: "", st: "", scope: null, more: new Set(),
  f: Object.assign({ q: "", sort: "works", scope: "owned" }, store.get("otome.voiceFilters", {})) };
const saveF = () => store.set("otome.voiceFilters", V.f);
const order = new Intl.Collator("ja", { numeric: true });           // one for all: localeCompare builds its own every time
const cmpStr = (a, b) => order.compare(a || "", b || "");

// The four parts. of(cd): the names a CD has there, as [key, what its name is read from, tag]; the tags become the
// chips on a name's page (a voice actor's characters, a label's series, a person's roles).
const KINDS = {
  voice: { tab: "Voices", one: "voice actor", many: "voice actors", fact: "Cast", by: "by",
    search: "Search a voice actor or character…", chips: "Characters", none: "have a cast", shown: vaShown, other: vaOther,
    of: cd => (cd.voice_actors || []).map(v => [v.id, v, (v.character || "").trim()]),
    find: v => [v.name, v.name_jp, v.name_en] },
  series: { tab: "Series", one: "series", many: "series", fact: "Series", by: "from",
    search: "Search a series…", chips: "", none: "belong to a series", shown: seriesShown, other: seriesOther,
    of: cd => cd.series ? [[seriesFamily(cd), cd, ""]] : [],
    find: cd => [cd.series, cd.series_jp, cd.series_reading] },
  label: { tab: "Labels", one: "label", many: "labels", fact: "Label", by: "from",
    search: "Search a label or series…", chips: "Series", none: "have a label", shown: labelShown, other: labelOther,
    of: cd => cd.label ? [[cd.label, cd, seriesFamily(cd)]] : [],
    find: cd => [cd.label, cd.label_reading] },
  staff: { tab: "Staff", one: "person", many: "people", fact: "Staff", by: "by",
    search: "Search a writer or illustrator…", chips: "Roles", none: "name a writer or illustrator", shown: n => n, other: () => "",
    of: cd => [...staffNames(cd.scenario).map(n => [n, n, "Writer"]), ...staffNames(cd.illustrator).map(n => [n, n, "Illustrator"])],
    find: n => [n] },
};
const count = (K, n) => `${n} ${n === 1 ? K.one : K.many}`;

// the CD a series' name is read from: one filed under the family's own name, best with its Japanese name filled in
let heads = new Map();
function readHeads() {
  heads = new Map();
  for (const cd of state.cds) {
    if (!cd.series) continue;
    const key = seriesFamily(cd), was = heads.get(key), rank = c => (c.series === key ? 2 : 0) + (c.series_jp ? 1 : 0);
    if (!was || rank(cd) > rank(was)) heads.set(key, cd);
  }
}
const shownKey = (kind, key, src) => (kind === "series" ? seriesShown(heads.get(key) || src) : KINDS[kind].shown(src)) || key;
const tagShown = (kind, tag) => kind === "label" && heads.has(tag) ? seriesShown(heads.get(tag)) : tag;

// one entry per name: its works, each with the tags it has there
function gather(kind, scope) {
  const K = KINDS[kind], map = new Map();
  for (const cd of state.cds) {
    if (scope !== "all" && !cd.owned) continue;
    for (const [key, src, tag] of K.of(cd)) {
      const k = String(key);
      let a = map.get(k);
      if (!a) {
        const from = kind === "series" ? heads.get(k) || src : src;
        map.set(k, a = { key: k, src: from, name: K.shown(from) || k, other: K.other(from), works: new Map() });
      }
      let w = a.works.get(cd.id);
      if (!w) a.works.set(cd.id, w = { cd, tags: [] });
      if (tag && !w.tags.includes(tag)) w.tags.push(tag);
    }
  }
  for (const a of map.values()) tally(a, [...a.works.values()]);
  return map;
}
function tally(a, works) {
  a.works = works.sort((x, y) => cmpStr(y.cd.release_date, x.cd.release_date) || cmpStr(x.cd.title, y.cd.title));
  a.n = works.length;
  a.own = works.filter(w => w.cd.owned).length;
  a.done = works.filter(w => listenStatus(w.cd) === "finished").length;
  a.prog = works.filter(w => listenStatus(w.cd) === "progress").length;
  a.last = works.reduce((m, w) => (w.cd.listen && w.cd.listen.last_at > m ? w.cd.listen.last_at : m), "");
  a.tags = new Map();
  for (const w of works) for (const t of w.tags) a.tags.set(t, (a.tags.get(t) || 0) + 1);
  return a;
}

const byName = (a, b) => cmpStr(a.name, b.name);
const SORTS = {
  works: ["Most works", (a, b) => b.n - a.n || byName(a, b)],
  heard: ["Most heard", (a, b) => b.done - a.done || b.n - a.n || byName(a, b)],
  togo: ["Most left to hear", (a, b) => (b.n - b.done) - (a.n - a.done) || byName(a, b)],
  recent: ["Recently heard", (a, b) => cmpStr(b.last, a.last) || b.n - a.n || byName(a, b)],
  chars: ["Most characters", (a, b) => b.tags.size - a.tags.size || b.n - a.n || byName(a, b), "voice"],    // voices only
  name: ["Name A–Z", byName],
};
const sorts = () => Object.entries(SORTS).filter(([, s]) => !s[2] || s[2] === V.kind);
const sortKey = () => sorts().some(([k]) => k === V.f.sort) ? V.f.sort : "works";

// a 2×2 of their covers; empty squares when they have fewer than four
function mosaic(works, cls = "") {
  const covers = works.map(w => coverThumb(w.cd, cls ? 320 : 160)).filter(Boolean).slice(0, 4);
  const cells = covers.map(s => `<img loading="lazy" src="${esc(s)}" alt="">`);
  while (cells.length < 4) cells.push(`<span class="vo-ph">${cells.length === 0 && !covers.length ? NOTE_SVG : ""}</span>`);
  return `<span class="vo-mosaic ${cls}" aria-hidden="true">${cells.join("")}</span>`;
}

// the bar: finished in full colour, in progress lighter after it
function bar(a) {
  const pd = a.n ? a.done / a.n * 100 : 0, pp = a.n ? a.prog / a.n * 100 : 0;
  return `<span class="vo-bar" role="img" aria-label="${a.done} of ${a.n} heard${a.prog ? `, ${a.prog} in progress` : ""}">
    <i class="d" style="width:${pd}%"></i><i class="p" style="width:${pp}%"></i></span>`;
}
const heardLine = a => `<b>${a.done}</b> of ${a.n} heard${a.prog ? ` · ${a.prog} in progress` : ""}`;
const tagLine = a => V.kind === "voice" ? plural(a.tags.size, "character") : V.kind === "label" ? (a.tags.size ? `${a.tags.size} series` : "")
  : V.kind === "staff" ? [...a.tags.keys()].join(", ") : "";
const metaLine = (a, ...more) => esc([plural(a.n, "work"), a.own < a.n ? `${a.own} owned` : "", tagLine(a), ...more].filter(Boolean).join(" · "));
const seg = (label, attr, now, opts, cls = "") => `<div class="seg ${cls}" role="group" aria-label="${label}">${opts.map(([k, l]) =>
  `<button data-${attr}="${k}" class="${now === k ? "on" : ""}" aria-pressed="${now === k}">${l}</button>`).join("")}</div>`;
const SCOPES = [["owned", "Owned"], ["all", "Whole library"]];
const parts = () => seg("Browse by", "kind", V.kind, Object.entries(KINDS).map(([k, K]) => [k, K.tab]), "br-tabs");

function render() {
  readHeads();
  if (V.open != null && !loaded) { root.innerHTML = `<div class="vo">${parts()}<p class="vo-empty">Loading…</p></div>`; return; }
  OtomeFocus.keep(root, V.open != null ? renderPage : renderList);
}

function renderList() {
  const K = KINDS[V.kind];
  root.innerHTML = `<div class="vo">
    ${parts()}
    <div class="vo-bar-top">
      <input type="search" class="vo-q" id="voQ" placeholder="${K.search}" value="${esc(V.f.q)}" aria-label="${K.search.replace("…", "")}">
      ${seg("Which CDs count", "scope", V.f.scope === "all" ? "all" : "owned", SCOPES)}
      <label class="vo-sort"><span>Sort</span><select id="voSort" aria-label="Sort ${K.many}">${sorts().map(([k, [l]]) =>
        `<option value="${k}"${sortKey() === k ? " selected" : ""}>${l}</option>`).join("")}</select></label>
    </div>
    <div id="voList"></div></div>`;
  renderCards();
}
// apart from the search box, so typing (Japanese input too) isn't interrupted by a redraw
function renderCards() {
  const K = KINDS[V.kind], all = [...gather(V.kind, V.f.scope).values()], words = searchWords(V.f.q);
  const list = all.filter(a => {
    if (!words.length) return true;
    const hay = searchText([...K.find(a.src), ...[...a.tags.keys()].flatMap(t => [t, tagShown(V.kind, t)]),
      ...(V.kind === "series" ? a.works.flatMap(w => K.find(w.cd)) : [])].filter(Boolean).join(" "));
    return words.every(w => hay.includes(w));
  }).sort(SORTS[sortKey()][1]);
  const heardAll = all.filter(a => a.done).length;
  $("#voList").innerHTML = `
    <p class="vo-count"><b>${count(K, all.length)}</b> <span class="muted">in ${V.f.scope === "all" ? "your whole library" : "what you own"}
      · you've finished something ${K.by} ${heardAll}</span>${words.length ? ` <span class="muted">· ${list.length} match</span>` : ""}</p>
    ${list.length ? `<div class="vo-grid">${list.map(a => `
      <button class="vo-card" data-open="${esc(a.key)}" title="Open ${esc(a.name)}">
        ${mosaic(a.works)}
        <span class="vo-info">
          <span class="vo-name">${esc(a.name)}</span>
          ${a.other ? `<span class="vo-jp">${esc(a.other)}</span>` : ""}
          <span class="vo-meta">${metaLine(a)}</span>
          ${bar(a)}
          <span class="vo-heard">${heardLine(a)}</span>
        </span>
      </button>`).join("")}</div>`
    : `<p class="vo-empty">${all.length ? `No ${K.one}${V.kind === "voice" ? " or character" : ""} matches that search.` :
        V.f.scope === "all" ? `No CDs ${K.none} yet.` : `None of your owned CDs ${K.none} yet. Try <b>Whole library</b>.`}</p>`}`;
}

// the names around this one, those it shares most works with first; each opens its own page
const FACT_MAX = 8;
function facts(a) {
  const row = (id, title, kind, role) => {
    if (kind === V.kind) return "";
    const near = new Map();
    for (const w of a.works) for (const [key, src, tag] of KINDS[kind].of(w.cd)) {
      if (role && tag !== role) continue;
      const k = String(key), x = near.get(k) || near.set(k, { k, n: 0, name: shownKey(kind, k, src) }).get(k);
      x.n++;
    }
    if (!near.size) return "";
    const all = [...near.values()].sort((x, y) => y.n - x.n || byName(x, y)), list = V.more.has(id) ? all : all.slice(0, FACT_MAX);
    return `<dt>${title}</dt><dd>${list.map(x => `<a role="link" tabindex="0" data-kb data-go="${kind}" data-key="${esc(x.k)}">${esc(x.name)}</a>`).join(", ")}${
      all.length > list.length ? ` <button class="link-btn inline" data-more="${id}">and ${all.length - list.length} more</button>` : ""}</dd>`;
  };
  const html = row("series", "Series", "series") + row("label", "Label", "label") + row("writer", "Writer", "staff", "Writer")
    + row("illustrator", "Illustrator", "staff", "Illustrator") + row("voice", "Cast", "voice");
  return html ? `<dl class="br-facts">${html}</dl>` : "";
}

const ST = [["", "All"], ["unheard", "Unheard"], ["progress", "In progress"], ["finished", "Finished"]];
function workHTML({ cd, tags }) {
  const src = coverThumb(cd, 320), st = listenStatus(cd), title = shownTitle(cd);
  const sub = V.kind === "voice" ? (tags.length ? `as ${tags.join(", ")}` : "") : V.kind === "staff" ? tags.join(", ") : vaNames(cd);
  return `<div class="vo-work lh-${st}${cd.owned ? "" : " br-miss"}">
    <button class="vo-wcover" data-cd="${cd.id}" title="Open ${esc(title)}" aria-label="Open ${esc(title)}">${src ? `<img loading="lazy" src="${esc(src)}" alt="">` : NOTE_SVG}${listenBadge(cd)}</button>
    ${cd.audio_dir ? `<button class="mini-play vo-play" data-play="${cd.id}" title="Play in the Player" aria-label="Play ${esc(title)}">▶</button>` : ""}
    <button class="vo-wt" data-cd="${cd.id}" title="${esc(title)}">${esc(title)}</button>
    <span class="vo-wr" title="${esc(sub)}">${esc(sub) || "&nbsp;"}</span>
    <span class="vo-ws">${st === "finished" ? "Finished" : st === "progress" ? "In progress" : "Unheard"}${cd.owned ? "" : " · not owned"}</span>
  </div>`;
}

function renderPage() {
  const K = KINDS[V.kind], a = gather(V.kind, "all").get(V.open);
  if (!a) {          // renamed or deleted since: back to the list
    V.open = null; renameView(address());
    toast(`That ${K.one} isn't in your library any more.`);
    return renderList();
  }
  // a series shows its gaps; elsewhere the Owned / Whole library choice holds, unless you own nothing of theirs
  if (V.scope == null) V.scope = V.kind === "series" || !a.own ? "all" : V.f.scope === "all" ? "all" : "owned";
  const gaps = a.own < a.n;
  if (V.scope === "owned") tally(a, a.works.filter(w => w.cd.owned));
  const fits = w => (!V.chip || w.tags.includes(V.chip)) && (!V.st || listenStatus(w.cd) === V.st);
  const works = a.works.filter(fits);
  const chips = K.chips && (V.kind === "voice" ? a.tags.size : a.tags.size > 1) ? [...a.tags.entries()].sort((x, y) => y[1] - x[1] || cmpStr(x[0], y[0])) : [];
  const grid = list => `<div class="vo-works">${list.map(workHTML).join("")}</div>`;
  let body = grid(works);
  if (V.kind === "series" && works.length) {     // in order, season by season when there are several
    const byId = new Map(works.map(w => [w.cd.id, w]));
    const rows = seriesParts(a.works.map(w => w.cd)).map(([name, cds]) => [name, cds.map(c => byId.get(c.id)).filter(Boolean)]);
    body = rows.filter(([, list]) => list.length).map(([name, list]) => (rows.length > 1 ? `<h3 class="br-arc">${esc(name)}</h3>` : "") + grid(list)).join("");
  }
  root.innerHTML = `<div class="vo vo-folder">
    ${parts()}
    <button class="link-btn vo-back" data-back>← All ${K.many}</button>
    <div class="vo-head">
      ${mosaic(a.works, "big")}
      <div class="vo-head-txt">
        <h2 id="voName" tabindex="-1">${esc(a.name)}${a.other ? ` <span class="vo-jp">${esc(a.other)}</span>` : ""}</h2>
        <p class="vo-meta">${metaLine(a, a.last ? `last heard ${ago(a.last)}` : "")}</p>
        ${bar(a)}
        <p class="vo-heard">${heardLine(a)} · ${a.n ? Math.round(a.done / a.n * 100) : 0}%</p>
        <button class="btn ghost" data-in-lib>Show in Collection</button>
      </div>
      ${facts(a)}
    </div>
    ${chips.length ? `<div class="vo-sec">${K.chips}</div><div class="vo-chips">${chips.map(([c, k]) =>
      `<button class="chip${V.chip === c ? " on" : ""}" aria-pressed="${V.chip === c}" data-chip="${esc(c)}">${esc(tagShown(V.kind, c))}${k > 1 ? ` <small>${k}</small>` : ""}</button>`).join("")}</div>` : ""}
    <div class="vo-sec vo-sec-row">${V.kind === "series" ? "In order" : "Works"}<span class="br-segs">
      ${gaps ? seg("Which CDs count", "scope", V.scope, SCOPES) : ""}${seg("Listening status", "st", V.st, ST)}</span></div>
    ${works.length ? body : `<p class="vo-empty">Nothing here with those filters.</p>`}
  </div>`;
}

// where this is: #voices/3 for a voice actor, as it always was; the other parts go by name
const address = () => "#voices" + (V.kind === "voice" ? "" : "/" + V.kind) + (V.open != null ? "/" + encodeURIComponent(V.open) : "");
function go(kind, key) {
  if (kind !== V.kind && V.f.q) { V.f.q = ""; saveF(); }
  Object.assign(V, { kind, open: key == null ? null : String(key), chip: "", st: "", scope: null });
  V.more.clear();
}
function openName(kind, key) {
  const from = V.open;
  go(kind, key);
  goHash(address());
  render();
  window.scrollTo(0, 0);
  const at = V.open != null ? $("#voName") : from != null ? root.querySelector(`[data-open="${CSS.escape(from)}"]`) : null;
  if (at) at.focus({ preventScroll: V.open != null });         // back in the list: on the card it was opened from
}

root.addEventListener("click", e => {
  const t = e.target.closest("[data-kind],[data-open],[data-go],[data-back],[data-more],[data-scope],[data-chip],[data-st],[data-cd],[data-play],[data-in-lib]");
  if (!t) return;
  const d = t.dataset;
  if (d.kind) { openName(d.kind, null); return root.querySelector(`[data-kind="${d.kind}"]`).focus({ preventScroll: true }); }
  if (d.open != null) return openName(V.kind, d.open);
  if (d.go) return openName(d.go, d.key);
  if (d.back != null) return openName(V.kind, null);
  if (d.more) {
    V.more.add(d.more); const at = t.previousElementSibling, i = [...root.querySelectorAll("[data-go]")].indexOf(at);
    render(); const next = root.querySelectorAll("[data-go]")[i + 1]; if (next) next.focus({ preventScroll: true });
    return;
  }
  if (d.scope) {
    if (V.open != null) V.scope = d.scope; else { V.f.scope = d.scope; saveF(); }
    V.chip = "";
    return render();
  }
  if (d.chip != null) { V.chip = V.chip === d.chip ? "" : d.chip; return render(); }
  if (d.st != null) { V.st = d.st; return render(); }
  if (d.play) return showView("player", { cd: +d.play });
  if (d.cd) return openDetail(+d.cd);
  if (d.inLib != null) {
    const a = gather(V.kind, "all").get(V.open);
    if (!a) return;
    Object.assign(state.f, { va: "", series: "", label: "", q: "" });      // this name only, not on top of the last one
    // the Collection has no staff filter: its search looks through writers and illustrators
    filterLibrary({ voice: "va", series: "series", label: "label", staff: "q" }[V.kind], V.kind === "voice" ? a.src.name : a.key);
  }
});
root.addEventListener("input", e => {
  if (!e.target.matches(".vo-q")) return;
  V.f.q = e.target.value; saveF(); renderCards();
});
root.addEventListener("change", e => {
  if (e.target.matches(".vo-sort select")) { V.f.sort = e.target.value; saveF(); renderCards(); }
});

// keep it current when the library reloads or something is played
let loaded = state.cds.length > 0;            // the list can arrive before this file does
const live = () => { if (!root.hidden) render(); };
document.addEventListener("otome:cds", () => { loaded = true; live(); });
document.addEventListener("otome:listen", live);
document.addEventListener("otome:lang", live);

views.voices = {
  // cd: a voice actor's id; path: "series/<name>", "label"…; route: the address changed (Back, Forward, a link)
  show(opts = {}) {
    if (opts.cd) go("voice", opts.cd);
    else if (opts.path) {
      const [, kind, name] = /^([^/]*)\/?(.*)$/.exec(opts.path);
      let key = name;
      try { key = decodeURIComponent(name); } catch { /* typed by hand: as it stands */ }
      go(KINDS[kind] ? kind : "voice", KINDS[kind] && key ? key : null);
    }
    else if (opts.route) go("voice", null);
    renameView(address());                         // coming back keeps the part and the page that were open
    render();
    if (opts.cd || opts.path) window.scrollTo(0, 0);
    if (V.open != null && loaded && !opts.route && (opts.cd || opts.path)) $("#voName").focus({ preventScroll: true });   // from a CD's page
  },
};
})();
