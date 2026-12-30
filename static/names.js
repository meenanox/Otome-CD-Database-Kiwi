/* One name in several spellings (meta/names.py): the window that joins them. A name's page in Browse opens it for that
   name, and "Check them" for all names that look alike. Loaded after app.js and before voices.js, as window.OtomeNames. */
(() => {
"use strict";
const { $, esc, api, toast, toastAction, ask, plural, state, reload, saveFilters, searchText, searchWords } = window.OtomeApp;
const ov = $("#joinOv"), out = $("#joinOut");
const WORD = { voice: ["voice actor", "voice actors"], character: ["character", "characters"], series: ["series", "series"],
  label: ["label", "labels"], staff: ["person", "people"] };
const LIST_MAX = 40;
const post = (what, body) => api("/api/names/" + what, { method: "POST", body, timeout: 120000 });
const quoted = list => list.map(n => `“${n}”`).join(", ");

// what the server knows of a kind of names: groups that look alike, and what you joined. Asked for again once something
// changed; until the answer is there, the last one stays
const known = new Map();
const outdated = () => { for (const k of known.values()) k.old = true; };
document.addEventListener("otome:cds", outdated);
function about(kind, then) {
  if (!known.has(kind)) known.set(kind, { groups: [], joined: [], old: true, asked: 0 });
  const have = known.get(kind);
  if (have.old) {
    const n = ++have.asked;
    have.old = false;
    api("/api/names?kind=" + kind).then(d => { if (n === have.asked) { Object.assign(have, d); then?.(); } }, () => { have.old = true; });
  }
  return have;
}
// a join or its undoing, until the server has said the same
function noteJoin(j) {
  const have = known.get(j.kind);
  if (!have) return;
  have.joined = [j, ...have.joined];
  have.groups = have.groups.map(g => g.scope === j.scope ? { ...g, members: g.members.filter(m => !j.aliases.includes(m.name)) } : g).filter(g => g.members.length > 1);
}
function noteApart(id) { for (const have of known.values()) have.joined = have.joined.filter(j => j.id !== id); }
// Browse and Maintenance > CV names draw themselves again
const changed = () => document.dispatchEvent(new CustomEvent("otome:names"));
// names were told apart (or not): no CD changed, but what looks alike did
function toldApart() { outdated(); changed(); }

// W: the open window. all: every name of the kind, [{name, uses, other, spellings}]
let W = null, wait = 0;
// the Collection may be filtered by a name that is written otherwise now
function refilter(kind, from, to) {
  const key = { voice: "va", series: "series", label: "label" }[kind];
  if (key && from.includes(state.f[key])) { state.f[key] = to; saveFilters(); }
}
// read the library again. around(from, to): what Browse does before that, and returns to do after, so an open page follows its name
async function follow(around, from, to) {
  const after = around?.(from, to);
  try { await reload(); } finally { after?.(); }
}
async function join(kind, scope, canonical, aliases, around) {
  const r = await post("join", { kind, scope, canonical, aliases });
  noteJoin({ id: r.id, kind, scope, canonical, aliases, cds: r.cds });
  refilter(kind, aliases, canonical);
  await follow(around, aliases, canonical);
  toastAction(`${quoted(aliases)} ${aliases.length === 1 ? "is" : "are"} now “${canonical}” on ${plural(r.cds, "CD")}`, "Undo", async () => {
    try {
      const back = await post("apart", { id: r.id });
      noteApart(r.id);
      await follow(around, [canonical], aliases[0]);
      toast(apartText(back));
      changed();
      if (W && W.groups) await review(W.kind);
    } catch (e) { toast(e.message, true); }
  }, 10000, () => {});
  return r;
}
const apartText = r => `Taken apart: ${plural(r.cds, "CD")} ${r.cds === 1 ? "has" : "have"} the old spelling back${
  r.kept ? `. ${plural(r.kept, "CD")} you changed since ${r.kept === 1 ? "stays as it is" : "stay as they are"}` : ""}`;
async function apart(j, around) {
  if (!await ask(`Take ${quoted(j.aliases)} and “${j.canonical}” apart?\n${plural(j.cds, "CD")} ${j.cds === 1 ? "gets" : "get"} the old spelling back, except where you changed the name since. CDs added after you joined them keep “${j.canonical}”.`, "Take apart")) return;
  try {
    const r = await post("apart", { id: j.id });
    noteApart(j.id);
    await follow(around, [j.canonical], j.aliases[0]);
    toast(apartText(r));
  } catch (e) { toast(e.message, true); }
}

function show(title) {
  $("#joinTitle").textContent = title;
  ov.hidden = false;
}
function close() {
  clearTimeout(wait);
  const done = W?.done;
  ov.hidden = true; out.innerHTML = ""; W = null;
  done?.();
}
ov.addEventListener("click", e => { if (e.target === ov || e.target.closest("[data-close]")) close(); });
document.addEventListener("keydown", e => { if (e.key === "Escape" && OtomeFocus.escTop === ov) close(); });

// ---- one name: tick its other spellings and choose which one stays
const plain = s => (s || "").normalize("NFKC").toLowerCase().replace(/[^\p{L}\p{N}]/gu, "");
const pairs = s => { const l = [...plain(s)]; return new Set(l.length < 2 ? l : l.slice(1).map((c, i) => l[i] + c)); };
function closeness(a, b) {
  let n = 0;
  for (const p of a) if (b.has(p)) n++;
  return a.size + b.size ? 2 * n / (a.size + b.size) : 0;
}
function open(kind, scope, name, all, around) {
  const me = all.find(m => m.spellings.includes(name)) || { name, uses: 0, other: "", spellings: [name] };
  const near = new Set(about(kind).groups.filter(g => g.members.some(m => me.spellings.includes(m.name))).flatMap(g => g.members.map(m => m.name)));
  const mine = [pairs(me.name), pairs(me.other)].filter(p => p.size);
  const rest = all.filter(m => m !== me).map(m => ({ ...m, like: m.spellings.some(s => near.has(s)),
    close: Math.max(0, ...mine.flatMap(p => [m.name, m.other].map(t => closeness(p, pairs(t))))) }));
  rest.sort((a, b) => b.like - a.like || b.close - a.close || b.uses - a.uses);
  W = { kind, scope, me, rest, around, picked: new Set(), keep: null, q: "" };
  out.innerHTML = `<form id="joinForm">
      <p class="hint">Tick the other ways this ${WORD[kind][0]} is written in your library. They all get the spelling you keep, on every CD and in later imports. You can take them apart again.</p>
      <input type="search" id="joinQ" autocomplete="off" aria-label="Search the other ${WORD[kind][1]}" placeholder="Search the other ${WORD[kind][1]}…">
      <div class="join-list" id="joinList" tabindex="-1"></div>
      <fieldset class="join-keep"><legend>Keep this spelling</legend><div id="joinKeep"></div>
        <label class="join-row"><input type="radio" name="joinKeep" value=""><span>Another one:</span>
          <input id="joinTyped" autocomplete="off" aria-label="Another spelling"></label></fieldset>
      <p class="join-sum" id="joinSum" role="status"></p>
      <div class="actions"><button type="button" class="btn" data-close>Cancel</button><button type="submit" class="btn primary" id="joinGo">Join</button></div>
    </form>`;
  show(`Join spellings of “${name}”`);
  drawList(); drawKeep();
  $("#joinQ").focus();
}
function drawList() {
  const words = searchWords(W.q), all = W.rest.filter(m => W.picked.has(m) || words.every(w => searchText([...m.spellings, m.other].join(" ")).includes(w)));
  all.sort((a, b) => W.picked.has(b) - W.picked.has(a));
  const list = all.slice(0, Math.max(LIST_MAX, W.picked.size));
  OtomeFocus.keep($("#joinList"), () => {
    $("#joinList").innerHTML = list.map(m => `<label class="join-row"><input type="checkbox" data-pick="${W.rest.indexOf(m)}"${W.picked.has(m) ? " checked" : ""}>
      <span>${esc(m.name)}${m.other ? ` <span class="vo-jp">${esc(m.other)}</span>` : ""}</span><small>${m.like ? "looks alike · " : ""}${plural(m.uses, "CD")}</small></label>`).join("")
      + (all.length > list.length ? `<p class="hint">${all.length - list.length} more. Search to find them.</p>` : "")
      || `<p class="hint">${W.rest.length ? "Nothing matches that search." : `There is no other ${WORD[W.kind][0]} to join it to.`}</p>`;
  });
}
const members = () => [W.me, ...W.rest.filter(m => W.picked.has(m))];
function choice() {
  const names = members().flatMap(m => m.spellings), typed = $("#joinTyped").value.trim();
  const best = [...members()].sort((a, b) => b.uses - a.uses)[0].name;
  const keep = W.keep === "" ? typed : names.includes(W.keep) ? W.keep : best;
  return { names, keep, others: names.filter(n => n !== keep) };
}
function drawKeep() {
  const { names, keep } = choice();
  OtomeFocus.keep($("#joinKeep"), () => {
    $("#joinKeep").innerHTML = names.map(n => `<label class="join-row"><input type="radio" name="joinKeep" value="${esc(n)}"${W.keep !== "" && n === keep ? " checked" : ""}><span>${esc(n)}</span></label>`).join("");
  });
  ov.querySelector('[name="joinKeep"][value=""]').checked = W.keep === "";
  sum();
}
// how many CDs would change, asked a moment after the last click
function sum() {
  const { keep, others } = choice(), mine = W, box = $("#joinSum");
  clearTimeout(wait);
  $("#joinGo").disabled = true;
  $("#joinGo").textContent = W.picked.size ? "Join" : W.keep === "" ? "Rename" : "Join";
  box.classList.remove("bad");
  if (!keep || !others.length) { box.textContent = keep ? "Tick another spelling, or type a new one." : "Type the spelling to keep."; return; }
  wait = setTimeout(async () => {
    let r, error = "";
    try { r = await post("join", { kind: W.kind, scope: W.scope, canonical: keep, aliases: others, dry_run: true }); } catch (e) { error = e.message; }
    if (W !== mine || choice().keep !== keep || choice().others.join() !== others.join()) return;
    box.classList.toggle("bad", !!error);
    box.textContent = error || `${quoted(others)} ${others.length === 1 ? "becomes" : "become"} “${keep}” on ${plural(r.cds, "CD")}.`;
    $("#joinGo").disabled = !!error;
  }, 250);
}
out.addEventListener("input", e => {
  if (!W) return;
  if (e.target.id === "joinQ") { W.q = e.target.value; drawList(); }
  if (e.target.id === "joinTyped") { W.keep = ""; drawKeep(); }
});
out.addEventListener("change", e => {
  if (!W) return;
  const t = e.target;
  if (t.dataset.pick) { const m = W.rest[+t.dataset.pick]; if (t.checked) W.picked.add(m); else W.picked.delete(m); drawKeep(); }
  if (t.name === "joinKeep") { W.keep = t.value; if (!t.value) $("#joinTyped").focus(); drawKeep(); }
});
out.addEventListener("submit", async e => {
  e.preventDefault();
  if (!W || $("#joinGo").disabled) return;
  const { keep, others } = choice(), { kind, scope, around } = W;
  $("#joinGo").disabled = true;
  try { await join(kind, scope, keep, others, around); close(); }
  catch (err) { if (W) { $("#joinSum").classList.add("bad"); $("#joinSum").textContent = err.message; $("#joinGo").disabled = false; } else toast(err.message, true); }
});

// ---- every name of a kind that looks like another
async function review(kind, done = W?.done) {
  const first = !W;
  W = { kind, groups: null, done };
  const mine = W;
  if (first) { out.innerHTML = `<p class="hint">Looking…</p>`; show("Names that look alike"); }
  let d;
  try { d = await api("/api/names?kind=" + kind); } catch (e) { if (W === mine) out.innerHTML = `<p class="err">${esc(e.message)}</p>`; return; }
  if (W !== mine) return;
  W.groups = d.groups;
  OtomeFocus.keep(out, () => {
    out.innerHTML = d.groups.length ? `<p class="hint">Probably one name in several spellings. Choose the one to keep: every CD gets it, and later imports too. You can take them apart again.</p>
      ${d.groups.map((g, i) => `<div class="join-group" data-g="${i}" role="group" aria-label="${esc(g.members.map(m => m.name).join(", "))}">
        <div class="join-names">${g.scope ? `<div class="vo-jp">${esc(g.scope)}</div>` : ""}${g.members.map((m, j) => `<div class="join-row">
          ${g.members.length > 2 ? `<input type="checkbox" data-with="${j}" checked aria-label="${esc(m.name)} is one of them">` : ""}
          <label><input type="radio" name="keep${i}" value="${j}"${j ? "" : " checked"}><span>${esc(m.name)}${m.other ? ` <span class="vo-jp">${esc(m.other)}</span>` : ""}</span></label>
          <small>${plural(m.uses, "CD")}</small></div>`).join("")}${g.note ? `<p class="hint">${esc(g.note)}</p>` : ""}</div>
        <div class="join-btns"><button type="button" class="btn primary" data-join="${i}">Join</button><button type="button" class="btn" data-two="${i}">Not the same</button></div></div>`).join("")}`
      : `<p class="hint">No ${WORD[kind][1]} look alike.</p><div class="actions"><button type="button" class="btn primary" data-close>Close</button></div>`;
  });
}
out.addEventListener("click", async e => {
  const b = e.target.closest("[data-join],[data-two]");
  if (!b || !W?.groups) return;
  const i = +(b.dataset.join ?? b.dataset.two), g = W.groups[i], box = b.closest(".join-group"), { kind } = W, scope = g.scope || "";
  const kept = +box.querySelector("input[type=radio]:checked").value;
  const names = g.members.filter((m, j) => j === kept || (box.querySelector(`[data-with="${j}"]`)?.checked ?? true)).map(m => m.name);
  if (names.length < 2) return toast("Tick at least two of them.", true);
  for (const x of box.querySelectorAll("button")) x.disabled = true;
  try {
    if (b.dataset.join != null) await join(kind, scope, g.members[kept].name, names.filter(n => n !== g.members[kept].name));
    else {
      await post("keep-apart", { kind, scope, names });
      toldApart();
      toastAction(`${quoted(names)}: not suggested again`, "Undo", async () => {
        try { await post("keep-apart", { kind, scope, names, undo: true }); toldApart(); if (W?.groups) await review(kind); } catch (err) { toast(err.message, true); }
      }, 8000, () => {});
    }
    if (W?.kind === kind) await review(kind);
  } catch (err) { toast(err.message, true); for (const x of box.querySelectorAll("button")) x.disabled = false; }
});

window.OtomeNames = { about, open, review, apart };
})();
