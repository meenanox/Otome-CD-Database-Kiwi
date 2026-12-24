/* Voices tab: every voice actor in the library as a card (cover mosaic, works, characters, how much you've heard),
   and each card opens a folder of that actor's works. Built from the CD list app.js already holds: no API of its own.
   Loaded after app.js, which exposes window.OtomeApp. */
(() => {
"use strict";
const { $, esc, store, state, views, openDetail, showView, coverSrc, NOTE_SVG, listenStatus, listenBadge, ago,
        filterLibrary, plural, vaShown, vaOther, goHash, renameView } = window.OtomeApp;

const root = $("#viewVoices");
const V = { open: null, char: "", st: "",
  f: Object.assign({ q: "", sort: "works", scope: "owned" }, store.get("otome.voiceFilters", {})) };
const saveF = () => store.set("otome.voiceFilters", V.f);
const cmpStr = (a, b) => (a || "").localeCompare(b || "", "ja");

// one entry per voice actor: their works (with the roles they play in each), characters and listening counts
function gather() {
  const pool = V.f.scope === "all" ? state.cds : state.cds.filter(c => c.owned);
  const map = new Map();
  for (const cd of pool) {
    for (const v of cd.voice_actors || []) {
      let a = map.get(v.id);
      if (!a) map.set(v.id, a = { id: v.id, name: v.name, name_jp: v.name_jp, name_en: v.name_en, works: new Map(), chars: new Map() });
      let w = a.works.get(cd.id);
      if (!w) a.works.set(cd.id, w = { cd, roles: [] });
      const ch = (v.character || "").trim();
      if (ch && !w.roles.includes(ch)) {
        w.roles.push(ch);
        a.chars.set(ch, (a.chars.get(ch) || 0) + 1);
      }
    }
  }
  return [...map.values()].map(a => {
    const works = [...a.works.values()].sort((x, y) => cmpStr(y.cd.release_date, x.cd.release_date) || cmpStr(x.cd.title, y.cd.title));
    const done = works.filter(w => listenStatus(w.cd) === "finished").length;
    const prog = works.filter(w => listenStatus(w.cd) === "progress").length;
    const last = works.reduce((m, w) => (w.cd.listen && w.cd.listen.last_at > m ? w.cd.listen.last_at : m), "");
    return { ...a, works, done, prog, last, n: works.length };
  });
}

const SORTS = {
  works: ["Most works", (a, b) => b.n - a.n || cmpStr(vaShown(a), vaShown(b))],
  heard: ["Most heard", (a, b) => b.done - a.done || b.n - a.n || cmpStr(vaShown(a), vaShown(b))],
  togo: ["Most left to hear", (a, b) => (b.n - b.done) - (a.n - a.done) || cmpStr(vaShown(a), vaShown(b))],
  recent: ["Recently heard", (a, b) => cmpStr(b.last, a.last) || b.n - a.n],
  chars: ["Most characters", (a, b) => b.chars.size - a.chars.size || b.n - a.n],
  name: ["Name A–Z", (a, b) => cmpStr(vaShown(a), vaShown(b))],
};

// a 2×2 of their covers; empty squares when they have fewer than four
function mosaic(works, cls = "") {
  const covers = works.map(w => coverSrc(w.cd)).filter(Boolean).slice(0, 4);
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

function render() {
  if (V.open != null) return renderFolder();
  const all = gather();
  const q = V.f.q.trim().toLowerCase();
  const list = all.filter(a => !q || [a.name, a.name_jp, a.name_en, ...a.chars.keys()].some(s => (s || "").toLowerCase().includes(q)))
    .sort((SORTS[V.f.sort] || SORTS.works)[1]);
  const heardAll = all.reduce((s, a) => s + (a.done ? 1 : 0), 0);
  root.innerHTML = `<div class="vo">
    <div class="vo-bar-top">
      <input type="search" class="vo-q" placeholder="Search a voice actor or character…" value="${esc(V.f.q)}" aria-label="Search voice actors">
      <div class="seg" role="group" aria-label="Which CDs count">
        <button data-scope="owned" class="${V.f.scope !== "all" ? "on" : ""}">Owned</button>
        <button data-scope="all" class="${V.f.scope === "all" ? "on" : ""}">Whole library</button></div>
      <label class="vo-sort"><span>Sort</span><select aria-label="Sort voice actors">${Object.entries(SORTS).map(([k, [l]]) =>
        `<option value="${k}"${V.f.sort === k ? " selected" : ""}>${l}</option>`).join("")}</select></label>
    </div>
    <p class="vo-count"><b>${plural(all.length, "voice actor")}</b> <span class="muted">in ${V.f.scope === "all" ? "your whole library" : "what you own"}
      · you've finished something by ${heardAll}</span>${q ? ` <span class="muted">· ${list.length} match</span>` : ""}</p>
    ${list.length ? `<div class="vo-grid">${list.map(a => `
      <button class="vo-card" data-va="${a.id}" title="Open ${esc(vaShown(a))}'s works">
        ${mosaic(a.works)}
        <span class="vo-info">
          <span class="vo-name">${esc(vaShown(a))}</span>
          ${vaOther(a) ? `<span class="vo-jp">${esc(vaOther(a))}</span>` : ""}
          <span class="vo-meta">${plural(a.n, "work")} · ${plural(a.chars.size, "character")}</span>
          ${bar(a)}
          <span class="vo-heard">${heardLine(a)}</span>
        </span>
      </button>`).join("")}</div>`
    : `<p class="vo-empty">${all.length ? "No voice actor or character matches that search." :
        V.f.scope === "all" ? "No CDs have a cast yet." : "None of your owned CDs has a cast yet — try <b>Whole library</b>."}</p>`}
  </div>`;
}

function renderFolder() {
  const a = gather().find(x => x.id === V.open);
  if (!a) { V.open = null; return render(); }
  const ST = { "": "All", unheard: "Unheard", progress: "In progress", finished: "Finished" };
  const works = a.works.filter(w => (!V.char || w.roles.includes(V.char)) && (!V.st || listenStatus(w.cd) === V.st));
  const chars = [...a.chars.entries()].sort((x, y) => y[1] - x[1] || cmpStr(x[0], y[0]));
  root.innerHTML = `<div class="vo vo-folder">
    <button class="link-btn vo-back" data-back>← All voice actors</button>
    <div class="vo-head">
      ${mosaic(a.works, "big")}
      <div class="vo-head-txt">
        <h2>${esc(vaShown(a))}${vaOther(a) ? ` <span class="vo-jp">${esc(vaOther(a))}</span>` : ""}</h2>
        <p class="vo-meta">${plural(a.n, "work")} · ${plural(a.chars.size, "character")}${a.last ? ` · last heard ${esc(ago(a.last))}` : ""}</p>
        ${bar(a)}
        <p class="vo-heard">${heardLine(a)} · ${a.n ? Math.round(a.done / a.n * 100) : 0}%</p>
        <button class="btn ghost" data-in-lib>Show in Collection</button>
      </div>
    </div>
    ${chars.length ? `<div class="vo-sec">Characters</div><div class="vo-chips">${chars.map(([c, k]) =>
      `<button class="chip${V.char === c ? " on" : ""}" data-char="${esc(c)}">${esc(c)}${k > 1 ? ` <small>${k}</small>` : ""}</button>`).join("")}</div>` : ""}
    <div class="vo-sec vo-sec-row">Works
      <span class="seg" role="group" aria-label="Listening status">${Object.entries(ST).map(([k, l]) =>
        `<button data-st="${k}" class="${V.st === k ? "on" : ""}">${l}</button>`).join("")}</span></div>
    ${works.length ? `<div class="vo-works">${works.map(({ cd, roles }) => {
      const src = coverSrc(cd), st = listenStatus(cd);
      return `<div class="vo-work lh-${st}">
        <button class="vo-wcover" data-cd="${cd.id}" title="Open ${esc(cd.title)}">${src ? `<img loading="lazy" src="${esc(src)}" alt="">` : NOTE_SVG}${listenBadge(cd)}</button>
        ${cd.audio_dir ? `<button class="mini-play vo-play" data-play="${cd.id}" title="Play in the Player" aria-label="Play">▶</button>` : ""}
        <button class="vo-wt" data-cd="${cd.id}">${esc(cd.title)}</button>
        <span class="vo-wr">${roles.length ? `as ${esc(roles.join(", "))}` : "&nbsp;"}</span>
        <span class="vo-ws">${st === "finished" ? "Finished" : st === "progress" ? "In progress" : "Unheard"}${cd.owned ? "" : " · not owned"}</span>
      </div>`;
    }).join("")}</div>` : `<p class="vo-empty">Nothing here with those filters.</p>`}
  </div>`;
}

function openVa(id) {
  V.open = id; V.char = ""; V.st = "";
  goHash(id != null ? `#voices/${id}` : "#voices");
  render();
  root.scrollTop = 0; window.scrollTo(0, 0);
}

root.addEventListener("click", e => {
  const t = e.target.closest("[data-va],[data-back],[data-scope],[data-char],[data-st],[data-cd],[data-play],[data-in-lib]");
  if (!t) return;
  if (t.dataset.va) return openVa(+t.dataset.va);
  if (t.hasAttribute("data-back")) return openVa(null);
  if (t.dataset.scope) { V.f.scope = t.dataset.scope; saveF(); return render(); }
  if (t.dataset.char != null) { V.char = V.char === t.dataset.char ? "" : t.dataset.char; return render(); }
  if (t.dataset.st != null) { V.st = t.dataset.st; return render(); }
  if (t.dataset.play) return showView("player", { cd: +t.dataset.play });
  if (t.dataset.cd) return openDetail(+t.dataset.cd);
  if (t.hasAttribute("data-in-lib")) {
    const a = gather().find(x => x.id === V.open);
    if (a) filterLibrary("va", a.name);
  }
});
root.addEventListener("input", e => {
  if (!e.target.matches(".vo-q")) return;
  V.f.q = e.target.value; saveF();
  const pos = e.target.selectionStart;
  render();
  const q = $(".vo-q", root); q.focus(); q.setSelectionRange(pos, pos);
});
root.addEventListener("change", e => {
  if (e.target.matches(".vo-sort select")) { V.f.sort = e.target.value; saveF(); render(); }
});

// keep it current when the library reloads or something is played
const live = () => { if (!root.hidden) render(); };
document.addEventListener("otome:cds", live);
document.addEventListener("otome:listen", live);
document.addEventListener("otome:lang", live);

views.voices = {
  show(opts = {}) {
    if (opts.cd) { V.open = opts.cd; V.char = ""; V.st = ""; }
    else if (opts.route) V.open = null;          // Back to the list of voices
    if (V.open != null) renameView(`#voices/${V.open}`);   // coming back keeps the open folder
    render();
  },
};
})();
