/* Otome CD Collection — front end (no build step, no framework). */
(() => {
"use strict";

const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const NOTE_SVG = `<svg class="ph" viewBox="0 0 24 24"><path fill="currentColor" d="M9 3v10.6A3.5 3.5 0 1 0 11 17V7h8v6.6A3.5 3.5 0 1 0 21 17V3z"/></svg>`;
const MONTHS = ["Jan","Feb","Mar","Apr","May","Jun","Jul","Aug","Sep","Oct","Nov","Dec"];

const state = {
  cds: [], stats: { total: 0, owned: 0 }, view: "grid", sources: [], sel: new Set(), picking: false, hideTokuten: false, wish: new Set(),
  jiten: { enabled: false, ratings: {} },
  f: { q: "", sort: "title", group: "", label: "", series: "", va: "", type: "", audience: "", len: "", tag: 0, owned: "", fav: "", data: "", listen: "" },
  tagList: [], tagLang: "en", tagPlace: "notes", tagAdding: false, tagsAll: false, detailTab: "details", detailLayout: "classic", metaLang: "en",
};

// ------------------------------------------------------------ utils
async function api(path, opts = {}) {
  const init = { method: opts.method || "GET", headers: {} };
  if (opts.body !== undefined) { init.body = JSON.stringify(opts.body); init.headers["Content-Type"] = "application/json"; }
  const ctl = new AbortController();
  const limit = opts.timeout || 180000;
  const timer = setTimeout(() => ctl.abort(), limit);
  init.signal = ctl.signal;
  let r;
  try { r = await fetch(path, init); }
  catch (e) {
    throw new Error(e.name === "AbortError" ? `No answer after ${Math.round(limit / 1000)} s — the site may be down or very slow. Try again, or pick a single source.` :
      "Can't reach the app — is tools/run.bat still open?");
  } finally { clearTimeout(timer); }
  let data = null;
  try { data = await r.json(); } catch { /* empty */ }
  // the server's bare "Not found" means it has no such call: the page is read fresh from disk, so after an update
  // it can be newer than an app that's still running from before it
  if (r.status === 404 && data && data.error === "Not found" && path.startsWith("/api/"))
    throw new Error("Restart the app to use this — it was started before the latest update.");
  if (!r.ok) throw Object.assign(new Error((data && data.error) || `Request failed (${r.status})`), { status: r.status });
  return data;
}
function toast(msg, bad = false) {
  const t = document.createElement("div");
  t.className = "toast" + (bad ? " bad" : "");
  t.textContent = msg;
  $("#toasts").append(t);
  setTimeout(() => t.remove(), 3800);
}
// the app's own yes/no and one-line question windows, in place of the browser's. ask() gives true or false;
// askText() gives what was typed, or null. The text's first line is the heading.
let asking = null;
function openAsk(text, yes, danger, input) {
  asking?.done(null);
  const at = text.search(/\n/), head = at < 0 ? text : text.slice(0, at), rest = at < 0 ? "" : text.slice(at).trim();
  const cut = /^.{12,}?\?(?=\s)/.exec(head);                 // "Remove this? You can…": the question is the heading
  $("#askTitle").textContent = cut ? cut[0] : head;
  $("#askInfo").textContent = [cut ? head.slice(cut[0].length).trim() : "", rest].filter(Boolean).join("\n\n");
  $("#askInfo").hidden = !$("#askInfo").textContent;
  const f = $("#askForm"), box = $("#askText"), b = $("#askYes");
  box.hidden = !input; box.type = input && input.password ? "password" : "text"; box.value = input && input.value || "";
  b.textContent = yes; b.classList.toggle("del", !!danger);
  $("#askOv").hidden = false;
  if (input) { box.focus(); box.select(); } else (danger ? $("#askNo") : b).focus();
  return new Promise(res => { asking = { done(v) { asking = null; $("#askOv").hidden = true; box.value = ""; f.reset(); res(v); } }; });
}
const ask = async (text, yes = "OK", danger = false) => !!(await openAsk(text, yes, danger));
const askText = (text, value = "", { yes = "Search", password = false } = {}) => openAsk(text, yes, false, { value, password });
$("#askForm").addEventListener("submit", e => { e.preventDefault(); asking?.done($("#askText").hidden ? true : $("#askText").value); });
$("#askOv").addEventListener("click", e => { if (e.target.id === "askOv" || e.target.closest("#askNo")) asking?.done(null); });
// a message with one button; stays for ms, and longer while the mouse is on it. Returns a function that removes it
function toastAction(msg, label, onAct, ms, onEnd) {
  const t = document.createElement("div"), b = document.createElement("button"), s = document.createElement("span");
  t.className = "toast act"; s.textContent = msg; b.type = "button"; b.textContent = label;
  t.append(s, b); $("#toasts").append(t);
  let timer;
  const close = () => {
    clearTimeout(timer);
    const had = t.contains(document.activeElement);
    t.remove();
    if (had && document.activeElement === document.body) [$("#list .card"), $("#list [data-row]"), $("#selectBtn"), $("#addBtn")].find(x => x && x.getClientRects().length)?.focus({ preventScroll: true });
  };
  const wait = (long = 0) => { clearTimeout(timer); timer = setTimeout(() => { close(); onEnd(); }, long || ms); };
  t.addEventListener("mouseenter", () => clearTimeout(timer));
  t.addEventListener("mouseleave", () => wait());
  // reached with the keyboard: a minute instead of seconds
  b.addEventListener("focus", () => { if (b.matches(":focus-visible")) wait(Math.max(ms, 60000)); });
  b.addEventListener("blur", () => { if (t.isConnected) wait(); });
  b.addEventListener("click", () => { close(); onAct(); });
  wait();
  return { close, focus: () => b.focus() };
}
// "Gamers: unreachable" → "Gamers (unreachable)"; the full text stays in the console. A status code or a URL
// in here is noise next to a dozen other sites, so anything like that is reported as "unreachable".
function sourceErrors(errs) {
  console.warn("Source errors", errs);
  return errs.map(e => {
    e = String(e);
    const slow = /^(.+?) didn't answer within/.exec(e);
    if (slow) return `${slow[1]} (too slow)`;
    const name = (/^([^:]{1,40}):/.exec(e) || [])[1]?.trim();
    let why = /unreachable|HTTP \d|connect|resolve|refused|SSL|timed? ?out|timeout/i.test(e) ? "unreachable"
      : e.replace(/^([^:]{1,40}:\s*)+/, "").replace(/https?:\/\/\S+/g, "").replace(/\s+/g, " ").trim();
    if (why.length > 40) why = why.slice(0, 40).replace(/\s+\S*$/, "") + "…";    // no chopped-off word
    return name ? `${name} (${why || "failed"})` : why || "failed";
  }).join(", ");
}
function fmtDate(d) {
  if (!d) return "—";
  const m = /^(\d{4})(?:-(\d{2}))?(?:-(\d{2}))?/.exec(d);
  if (!m || m[2] && !MONTHS[+m[2] - 1]) return d;        // an old library may hold a month 13: shown as it is
  if (!m[2]) return m[1];
  return `${m[3] ? +m[3] + " " : ""}${MONTHS[+m[2] - 1]} ${m[1]}`;
}
// a full date that exists: only those fit in a date field, which would show (and then save) any other as empty
const isDay = d => { const t = /^\d{4}-\d\d-\d\d$/.test(d) ? new Date(d) : NaN; return !isNaN(t) && t.toISOString().slice(0, 10) === d; };
const fmtWhen = t => { const d = new Date(t); return isNaN(d) ? String(t) : `${d.getDate()} ${MONTHS[d.getMonth()]} ${d.getFullYear()}, ${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`; };
// Only covers saved on this PC are shown; anything that failed to download stays blank.
// Only real web addresses become clickable links (never javascript:, data:, file: …).
const safeUrl = u => /^https?:\/\//i.test(String(u || "").trim()) ? String(u).trim() : "";
const coverSrc = cd => cd.cover_path ? `/covers/${encodeURIComponent(cd.cover_path)}` : "";
// a cover file that is missing or damaged: the empty look instead of the browser's broken picture
document.addEventListener("error", e => {
  const img = e.target;
  if (img.tagName !== "IMG" || !/^\/(covers|tokuten-cover)\//.test(new URL(img.src, location.href).pathname)) return;
  if (img.matches(".thumb")) { const d = document.createElement("div"); d.className = "thumb"; img.replaceWith(d); }
  else { const t = document.createElement("template"); t.innerHTML = NOTE_SVG; img.replaceWith(t.content); }
}, true);
const coverThumb = (cd, w = 480) => cd.cover_path ? `${coverSrc(cd)}?w=${w}` : "";   // small cached copy for grids and lists
const smooth = () => matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth";
const altTitle = cd => (cd.title_jp && cd.title_jp !== cd.title) ? cd.title_jp
  : (cd.title_romaji && cd.title_romaji !== cd.title) ? cd.title_romaji : "";
// the only values a CD's type and audience can have (core/facts.py has the same lists and reads other spellings)
const CD_TYPES = ["Situation CD", "Drama CD", "Character CD", "Reading CD", "Radio / Talk CD", "Music", "Tokuten (特典)", "Other"];
const AUDIENCES = ["All-Ages", "Adult"];
const NOT_SET = "__none__";  // filter value for CDs where it isn't filled in
const NO_SERIES = NOT_SET;
// the Length filter; cd.length_s is the runtime, or the tracklist added up
const LENGTHS = [["lt30", "Under 30 min"], ["30", "30 to 60 min"], ["60", "60 to 90 min"], ["90", "90 min and longer"]];
const lengthBand = cd => { const m = (cd.length_s || 0) / 60; return !m ? NOT_SET : m < 30 ? "lt30" : m < 60 ? "30" : m < 90 ? "60" : "90"; };
// store-bonus CDs: typed as Tokuten, tagged 特典, or with 特典 / Tokuten in the title
const TOKUTEN_RE = /特典|tokuten/i;
// a bonus bundled into a normal release ("…特典付き", "(+ステラワース特典)", 購入特典) is not a CD of its own
const BUNDLED_RE = /(購入|限定|DL|達成|共通|\+[^)）]*)特典|特典[^】」』)）]{0,12}(付|つき|追加)/i;
const isTokuten = cd => [cd.cd_type, ...(cd.tags || [])].some(s => TOKUTEN_RE.test(s || ""))
  || [cd.title, cd.title_jp, cd.title_en].some(s => TOKUTEN_RE.test(s || "") && !BUNDLED_RE.test(s));
// JP / EN switch (library toolbar): Japanese or romaji for titles, cast, series and labels (never a translation).
// Romaji comes from the CD (title_romaji, a Latin title) or else the server's reading of the Japanese
// (core/romaji.py: title_reading…; cast: va_names.english). With nothing in the chosen script the other is shown.
const HAS_JP = /[\u3040-\u30ff\u3400-\u9fff]/;
const enTitle = cd => cd.title_romaji || (HAS_JP.test(cd.title || "") ? "" : cd.title) || cd.title_reading || "";
const jpTitle = cd => cd.title_jp || (HAS_JP.test(cd.title || "") ? cd.title : "") || "";
const shownTitle = cd => (state.metaLang === "jp" ? jpTitle(cd) || enTitle(cd) : enTitle(cd) || jpTitle(cd)) || cd.title || "";
const otherTitle = cd => { const o = state.metaLang === "jp" ? enTitle(cd) : jpTitle(cd); return o && o !== shownTitle(cd) ? o : ""; };
const vaShown = v => (state.metaLang === "jp" ? v.name_jp || v.name : v.name_en || v.name) || "";
const vaOther = v => { const o = state.metaLang === "jp" ? v.name_en || (HAS_JP.test(v.name) ? "" : v.name) : v.name_jp; return o && o !== vaShown(v) ? o : ""; };
const seriesShown = cd => state.metaLang === "jp" ? cd.series_jp || cd.series || ""
  : (HAS_JP.test(cd.series || "") ? cd.series_reading : cd.series) || cd.series || "";
const labelShown = cd => (state.metaLang === "en" && HAS_JP.test(cd.label || "") && cd.label_reading) || cd.label || "";
// the same name in the other script, or "" (as vaOther does for the cast)
const seriesOther = cd => { const jp = HAS_JP.test(cd.series || ""), o = state.metaLang === "jp" ? (jp ? cd.series_reading : cd.series) : cd.series_jp || (jp ? cd.series : "");
  return o && o !== seriesShown(cd) ? o : ""; };
const labelOther = cd => { const o = !HAS_JP.test(cd.label || "") ? "" : state.metaLang === "jp" ? cd.label_reading : cd.label; return o && o !== labelShown(cd) ? o : ""; };
// The people in a scenario or illustrator field. Importers join several with 、 (DLsite, STELLA PLAYER), and shop pages
// do too. Only that splits, and never inside brackets: "/", "・", "," or a space can be part of one name.
const staffNames = text => [...new Set((text || "").split(/、(?![^（(]*[)）])/).map(n => n.trim()).filter(Boolean))];
// what a credit's role is called in Browse; "" for a credit that names no person (a theme song, the work it's based on)
const STAFF_ROLES = [[/scenario|writer|シナリオ|脚本/i, "Writer"], [/character design|キャラクターデザイン|キャラデザ/i, "Character design"],
  [/illustrat|イラスト|原画/i, "Illustrator"], [/original author|原作/i, "Author"], [/director|演出|監督|ディレクター/i, "Director"],
  [/producer|プロデューサー/i, "Producer"], [/^(music|bgm|composer|音楽|作曲|劇伴)/i, "Music"]];
const staffRole = role => (STAFF_ROLES.find(([re]) => re.test(role || "")) || [])[1] || "";
const staffOf = cd => [[cd.scenario, "Writer"], [cd.illustrator, "Illustrator"], [cd.original_author, "Author"],
  ...(cd.credits || []).map(c => [c.name, staffRole(c.role)])].flatMap(([text, role]) => role ? staffNames(text).map(n => [n, role]) : []);
// the characters a voice plays on a CD, and the key of one's page in Browse: the same name in two series is two characters,
// 逆巻 アヤト and 逆巻アヤト of one series are the same (db.norm in core/db.py)
const charNames = v => staffNames(v.character).filter(n => !/^(他|ほか|その他|others?|etc\.?)$/i.test(n));
const charPlain = n => n.normalize("NFKC").toLowerCase().replace(/[\s\-‐‑–—―_・·.,:;!?~〜～∼⁓〰"'()\[\]【】「」『』/]+/g, "") || n;
const charKey = (cd, name) => `${cd.series ? seriesFamily(cd) : cd.title}/${charPlain(name)}`;
// a pen name's owner, in the chosen language first: "pen name of 熊谷健太郎 (Kumagai Kentarou)"
const penOwner = v => { const [a, b] = state.metaLang === "jp" ? [v.pen.jp, v.pen.en] : [v.pen.en, v.pen.jp];
  return `pen name of ${a || b}${a && b ? ` (${b})` : ""}`; };
const penTip = v => `${penOwner(v)} · ${v.pen.sure ? "" : "not confirmed: "}${v.pen.trust} (${v.pen.source})`;
const vaNames = cd => (cd.voice_actors || []).map(vaShown).join(", ");
const store = {
  get(k, d) { try { const v = localStorage.getItem(k); return v ? JSON.parse(v) : d; } catch { return d; } },
  set(k, v) { try { localStorage.setItem(k, JSON.stringify(v)); } catch { /* private mode */ } },
};
// ------------------------------------------------------------ tags
// A tag is shown in the chosen language (EN/JP), falling back to whichever name it has.
const tagLabel = t => (state.tagLang === "jp" ? t.name_jp || t.name || t.name_en : t.name_en || t.name || t.name_jp) || "";
const TAG_PLACES = ["rating", "notes"];     // one click flips between them
const TAG_PLACE_LABEL = { rating: "under Rating", notes: "under Notes" };
function tagIndex() {
  const m = new Map();
  for (const cd of state.cds) for (const t of cd.tag_items || []) {
    const e = m.get(t.id) || { ...t, count: 0 };
    e.count++; m.set(t.id, e);
  }
  return [...m.values()];
}
function tagsHTML(cd, where) {
  if (state.tagPlace !== where) return "";
  const jp = state.tagLang === "jp";
  const all = cd.tag_items || [], cap = state.detailLayout === "tabs" || state.tagsAll ? Infinity : 8;
  const chips = all.slice(0, cap).map(t => {
    const mine = t.kind === "custom" || (t.origin === "user" && t.kind !== "system");
    const sugg = t.origin === "suggested";
    return `<span class="tag${mine ? " user" : t.kind === "system" ? " sys" : ""}${sugg ? " sugg" : ""}"><a role="link" tabindex="0" data-kb data-tagid="${t.id}" title="Show every CD with this tag${sugg ? " · added from a tag suggestion" : ""}">${sugg ? "✦ " : ""}${esc(tagLabel(t))}</a>${
      t.kind === "custom" ? `<button class="tag-x" data-act="tag-del" data-name="${esc(t.name)}" aria-label="Remove tag ${esc(tagLabel(t))}">×</button>`
      : sugg ? `<button class="tag-x" data-act="tag-unsuggest" data-id="${t.id}" aria-label="Remove tag ${esc(tagLabel(t))}">×</button>` : ""}</span>`;
  }).join("") + (all.length > 8 && state.detailLayout !== "tabs"
    ? `<button class="tag add" data-act="tags-more">${state.tagsAll ? "Show fewer" : `+${all.length - 8} more`}</button>` : "");
  const sugHere = where === (state.tagPlace === "rating" ? "rating" : "notes");
  const mineNames = [...new Set(state.tagList.filter(t => t.kind === "custom").map(t => t.name))];
  const adder = state.tagAdding
    ? `<input class="tag-in" data-act="tag-add" list="tagNames-${where}" placeholder="New tag…" maxlength="60" autocomplete="off">
       <datalist id="tagNames-${where}">${mineNames.map(n => `<option value="${esc(n)}">`).join("")}</datalist>`
    : `<button class="tag add" data-act="tag-adding">+ Add tag</button>`;
  return `<div class="tags tags-${where}">
    <div class="tags-h"><span class="tags-t">${jp ? "タグ" : "Tags"}</span>
      <span class="segm" role="group" aria-label="Tag language">
        <button data-act="tag-lang" data-lang="en" class="${jp ? "" : "on"}">EN</button><button data-act="tag-lang" data-lang="jp" class="${jp ? "on" : ""}">JP</button></span>
      <button class="link-btn" data-act="tag-place" title="Move the tags between the Rating and Notes spots">⇄ ${TAG_PLACE_LABEL[state.tagPlace]}</button>
      ${sugHere ? `<button class="link-btn" data-act="tag-suggest" ${tagSug.busy ? "disabled" : ""} title="Read the story, cast, character profiles, track titles, summaries and transcripts and suggest tags: DLsite genres first, new tags only when nothing fits. Uses the local LLM picked under 🌐 ⚙ when there is one.">${tagSug.busy ? "✨ Suggesting…" : "✨ Suggest tags"}</button>` : ""}</div>
    <div class="tag-row">${chips}${adder}</div>${sugHere && tagSug.cdId === cd.id ? tagSugHTML() : ""}</div>`;
}

// ------------------------------------------------------------ tag suggestions
// Found by tag_suggest.py; nothing is saved until a suggestion is accepted. Turned-down ones aren't offered again.
const tagSug = { cdId: null, busy: false, items: [], note: "", sources: [], edit: {} };
const SUG_KIND = { genre: "DLsite genre", tag: "Your tag", new: "New tag" };
const SUG_SOURCE = { title: "title", story: "story", cast: "cast", tracks: "track titles", characters: "character profiles", notes: "voice notes",
  summaries: "track summaries", transcript: "transcripts" };
const sugLabel = it => tagLabel({ name: it.name || it.name_en || it.name_jp, name_en: it.name_en, name_jp: it.name_jp });
function tagSugHTML() {
  const s = tagSug;
  if (s.busy) return `<div class="tag-sug"><p class="hint">Reading this CD's ${esc(s.sources.map(k => SUG_SOURCE[k] || k).join(", ") || "details")}…</p></div>`;
  const cards = s.items.map(it => `<div class="sug k-${it.type} c-${it.confidence}">
      <div class="sug-top">
        ${it.type === "new" ? `<input class="sug-name" data-sug-name="${esc(it.id)}" value="${esc(s.edit[it.id] ?? sugLabel(it))}" maxlength="60" aria-label="Name for the new tag">`
          : `<b>${esc(sugLabel(it))}</b>`}
        <span class="sug-kind">${SUG_KIND[it.type]}${it.confidence !== "high" ? ` · ${it.confidence}` : ""}</span>
        <button class="sug-ok" data-act="sug-accept" data-id="${esc(it.id)}" title="Add this tag" aria-label="Add ${esc(sugLabel(it))}">✓</button>
        <button class="sug-no" data-act="sug-reject" data-id="${esc(it.id)}" title="Not this one; don't suggest it again for this CD" aria-label="Reject ${esc(sugLabel(it))}">×</button>
      </div>
      ${it.evidence ? `<div class="sug-ev" title="${esc(it.evidence)}">${esc(it.evidence)}</div>` : ""}
    </div>`).join("");
  const genres = s.items.filter(it => it.type === "genre").length;
  return `<div class="tag-sug">
    <div class="tag-sug-h"><b>Suggested tags</b>
      ${genres ? `<button class="link-btn" data-act="sug-accept-genres">Accept all DLsite (${genres})</button>` : ""}
      ${s.items.length ? `<button class="link-btn" data-act="sug-reject-all">Dismiss all</button>` : ""}
      <button class="link-btn" data-act="sug-close">Close</button></div>
    ${s.note ? `<p class="hint">${esc(s.note)}</p>` : ""}
    ${cards ? `<div class="sug-grid">${cards}</div>` : `<p class="hint">Nothing new to suggest for this CD.</p>`}
  </div>`;
}
function keepSugEdits() {
  for (const i of document.querySelectorAll("#detail [data-sug-name]")) tagSug.edit[i.dataset.sugName] = i.value;
}
async function runTagSuggest() {
  const cdId = current.id;
  Object.assign(tagSug, { cdId, busy: true, items: [], note: "", sources: [], edit: {} });
  renderDetail();
  const llm = trCfg.kind === "llm" && trCfg.model ? { base_url: trCfg.base_url, model: trCfg.model } : {};
  try {
    let job = await api(`/api/cds/${cdId}/tags/suggest`, { method: "POST", body: llm });
    tagSug.sources = job.sources || [];
    if (current && current.id === cdId) renderDetail();
    while (job.state === "running") {
      await new Promise(r => setTimeout(r, 1200));
      job = await api(`/api/jobs/${job.id}`);
    }
    if (job.state === "error") throw new Error(job.error || "Suggesting tags failed");
    Object.assign(tagSug, { items: job.suggestions || [], note: job.note || "" });
  } catch (e) {
    toast(e.message, true);
    if (tagSug.cdId === cdId) tagSug.cdId = null;
  } finally {
    tagSug.busy = false;
    if (current && current.id === cdId) renderDetail();
  }
}
async function sugApply(accept, reject) {
  keepSugEdits();
  const toItem = it => it.type === "genre" ? { key: it.key, name_jp: it.name_jp, name_en: it.name_en }
    : it.type === "new" ? { name: (tagSug.edit[it.id] ?? sugLabel(it)).trim(), name_en: it.name_en, name_jp: it.name_jp }
    : { name: it.name };
  if (accept.some(it => { const x = toItem(it); return !x.key && !x.name; })) return toast("Give the new tag a name first", true);
  try {
    const cd = await api(`/api/cds/${current.id}/tags/suggested`, { method: "POST",
      body: { accept: accept.map(toItem), reject: reject.map(it => it.id) } });
    const done = new Set([...accept, ...reject].map(it => it.id));
    tagSug.items = tagSug.items.filter(it => !done.has(it.id));
    current = cd; patchLocal(cd); renderDetail();
  } catch (e) { toast(e.message, true); }
}

function sourceName(key) { return (state.sources.find(s => s.key === key) || {}).name || key; }

// ------------------------------------------------------------ data
async function load() {
  const data = await api("/api/cds");
  state.cds = data.cds;
  state.hiddenCds = data.hidden_cds || [];      // game-tokuten folders: usable in Player / Transcription, not in the library
  state.stats = data.stats;
  state.cont = data.continue || [];
  renderHead();
  renderFacets();
  renderList();
  renderCont();
  document.dispatchEvent(new CustomEvent("otome:cds"));
}
function patchLocal(cd) {
  const i = state.cds.findIndex(c => c.id === cd.id);
  // a saved CD comes back without its listening summary (that lives in core/listening.py)
  if (cd.listen === undefined && i >= 0) cd.listen = state.cds[i].listen;
  if (i >= 0) state.cds[i] = cd; else state.cds.push(cd);
  state.stats = { total: state.cds.length, owned: state.cds.filter(c => c.owned).length };
  renderHead(); renderFacets(); renderList();
  document.dispatchEvent(new CustomEvent("otome:cds"));
}

// ------------------------------------------------------------ header / facets
function renderHead() {
  $("#headStats").innerHTML = `<b>${state.stats.owned}</b> owned · <b>${state.stats.total}</b> in library`;
}
function facetCounts(getter) {
  const m = new Map();
  for (const cd of state.cds) for (const v of getter(cd)) if (v) m.set(v, (m.get(v) || 0) + 1);
  return [...m.entries()].sort((a, b) => a[0].localeCompare(b[0], "ja"));
}
// extra: [value, text, count] options listed straight after "All …", e.g. "No series"
function fillSelect(sel, allLabel, entries, value, extra = []) {
  sel.innerHTML = `<option value="">${esc(allLabel)}</option>` +
    extra.map(([v, t, n]) => `<option value="${esc(v)}">${esc(t)} (${n})</option>`).join("") +
    entries.map(([v, n]) => `<option value="${esc(v)}">${esc(v)} (${n})</option>`).join("");
  sel.value = [...extra, ...entries].some(([v]) => v === value) ? value : "";
  sel.classList.toggle("active", !!sel.value);
}
function renderFacets() {
  const f = state.f;
  fillSelect($("#fLabel"), "All labels", facetCounts(c => [c.label]), f.label);
  fillSelect($("#fSeries"), "All series", facetCounts(c => [seriesFamily(c)]), f.series,
    [[NO_SERIES, "No series", state.cds.filter(c => !c.series).length]]);
  fillSelect($("#fVa"), "All voice actors", facetCounts(c => (c.voice_actors || []).map(v => v.name)), f.va);
  // [value, text, how many CDs], without the values no CD has
  const counted = (values, get, picked, blank = "Not set") => [...values, [NOT_SET, blank]].map(([v, t]) => [v, t, state.cds.filter(c => get(c) === v).length])
    .filter(([v, , n]) => n || v === picked);
  if (f.type && f.type !== NOT_SET && !CD_TYPES.includes(f.type)) f.type = "";  // e.g. a saved "Otome" filter from before
  fillSelect($("#fType"), "All types", [], f.type, counted(CD_TYPES.map(t => [t, t]), c => c.cd_type || NOT_SET, f.type));
  fillSelect($("#fAudience"), "All audiences", [], f.audience, counted(AUDIENCES.map(t => [t, t]), c => c.audience || NOT_SET, f.audience));
  fillSelect($("#fLen"), "Any length", [], f.len, counted(LENGTHS, lengthBand, f.len, "Not known"));
  $("#fOwned").classList.toggle("active", !!f.owned);
  $("#fListen").classList.toggle("active", !!f.listen);
  $("#fDiff").classList.toggle("active", !!f.diff);
  $("#fFav").classList.toggle("active", !!f.fav);
  $("#fData").classList.toggle("active", !!f.data);
  $("#fTr").classList.toggle("active", !!f.tr);
  state.tagList = tagIndex();
  if (f.tag && !state.tagList.some(t => t.id === f.tag)) f.tag = 0;   // a tag nothing uses any more
  const picked = state.tagList.find(t => t.id === f.tag);
  $("#fTag").textContent = picked ? tagLabel(picked) : "All tags";
  $("#fTag").classList.toggle("active", !!picked);
  if (!$("#tagPop").hidden) renderTagPop();
  // "Filters" button: how many of the tucked-away filters are on
  const n = [f.series, f.va, f.type, f.audience, f.len, f.label, f.tag, f.owned, f.listen, state.jiten && state.jiten.enabled ? f.diff : "", f.fav, f.data, f.tr].filter(Boolean).length;
  $("#moreN").textContent = n; $("#moreN").hidden = !n;
  $("#moreBtn").classList.toggle("active", n > 0);
  const nx = [f.type, f.audience, f.len, f.label, f.tag, state.jiten && state.jiten.enabled ? f.diff : "", f.fav, f.data, f.tr].filter(Boolean).length;
  $("#extraN").textContent = nx; $("#extraN").hidden = !nx;
  renderActiveChips();
}
// what is filtering the list right now, each with a ✕ that undoes just that one
function renderActiveChips() {
  const f = state.f, sel = id => { const o = $(id).selectedOptions[0]; return o ? o.textContent.replace(/\s*\(\d+\)\s*$/, "") : ""; };
  const chips = [];
  const add = (key, text, blank) => chips.push({ key, text, blank });
  if (f.series) add("series", "Series: " + sel("#fSeries"), "");
  if (f.va) add("va", "Voice: " + sel("#fVa"), "");
  if (f.type) add("type", "Type: " + sel("#fType"), "");
  if (f.audience) add("audience", "Audience: " + sel("#fAudience"), "");
  if (f.len) add("len", "Length: " + sel("#fLen"), "");
  if (f.label) add("label", "Label: " + sel("#fLabel"), "");
  if (f.tag) { const t = state.tagList.find(x => x.id === f.tag); add("tag", "Tag: " + (t ? tagLabel(t) : f.tag), 0); }
  if (f.owned) add("owned", f.owned === "1" ? "Owned" : "Not owned", "");
  if (f.listen) add("listen", "Listened: " + sel("#fListen"), "");
  if (f.diff && state.jiten && state.jiten.enabled) add("diff", "Difficulty: " + sel("#fDiff"), "");
  if (f.fav) add("fav", f.fav === "1" ? "♥ Favorites" : "Not favorites", "");
  if (f.data) add("data", f.data === "1" ? "Data matched" : "Data unmatched", "");
  if (f.tr) add("tr", f.tr === "1" ? "Has transcription" : "No transcription", "");
  if (f.group) add("group", "Grouped by " + sel("#group").toLowerCase(), "");
  const box = $("#activeChips");
  box.hidden = !chips.length;
  box.innerHTML = chips.map(c => `<button class="achip" data-clear="${c.key}" title="Remove this filter" aria-label="Remove filter: ${esc(c.text)}">${esc(c.text)} <span aria-hidden="true">✕</span></button>`).join("");
  $("#resetBtn").hidden = !chips.length && !f.q;
}
$("#activeChips").addEventListener("click", e => {
  const b = e.target.closest("[data-clear]"); if (!b) return;
  state.f[b.dataset.clear] = b.dataset.clear === "tag" ? 0 : "";
  saveFilters(); syncControls(); renderFacets(); renderList();
});
function setMoreFilters(open) {
  $("#moreFilters").hidden = !open;
  $("#moreBtn").setAttribute("aria-expanded", String(open));
  $("#moreBtn").classList.toggle("open", open);
  store.set("otome.moreFilters", open);
}
$("#moreBtn").addEventListener("click", () => setMoreFilters($("#moreFilters").hidden));
setMoreFilters(!!store.get("otome.moreFilters", false));
$("#extraBtn").addEventListener("click", () => {
  const open = $("#extraFilters").hidden;
  $("#extraFilters").hidden = !open; $("#extraBtn").setAttribute("aria-expanded", String(open));
});
function renderTagPop() {
  const q = $("#tagPopQ").value.trim().toLowerCase();
  const list = state.tagList
    .filter(t => !q || [t.name, t.name_jp, t.name_en].some(n => (n || "").toLowerCase().includes(q)))
    .sort((a, b) => b.count - a.count || cmpStr(tagLabel(a), tagLabel(b)));
  $("#tagPopList").innerHTML = `<button role="option" class="tag-opt${state.f.tag ? "" : " on"}" data-tagid="0"><span>All tags</span></button>` +
    list.map(t => `<button role="option" class="tag-opt${state.f.tag === t.id ? " on" : ""}" data-tagid="${t.id}"><span>${esc(tagLabel(t))}</span><small>${t.count}</small></button>`).join("") +
    (list.length ? "" : `<p class="hint">No tag matches.</p>`);
}
function pickTag(id) {
  state.f.tag = +id || 0;
  saveFilters(); closeTagPop(); renderFacets(); renderList();
}
function closeTagPop() { $("#tagPop").hidden = true; $("#fTag").setAttribute("aria-expanded", "false"); }
$("#fTag").addEventListener("click", () => {
  if (!$("#tagPop").hidden) return closeTagPop();
  $("#tagPop").hidden = false; $("#fTag").setAttribute("aria-expanded", "true");
  $("#tagPopQ").value = ""; renderTagPop(); $("#tagPopQ").focus();
});
$("#tagPopQ").addEventListener("input", renderTagPop);
$("#tagPopList").addEventListener("click", e => { const b = e.target.closest("[data-tagid]"); if (b) pickTag(b.dataset.tagid); });
document.addEventListener("mousedown", e => { if (!$("#tagPop").hidden && !e.target.closest(".tagfield")) closeTagPop(); });
$("#tagPop").addEventListener("keydown", e => { if (e.key === "Escape") { e.stopPropagation(); closeTagPop(); $("#fTag").focus(); } });

// ------------------------------------------------------------ filtering
// ＤＩＡＢＯＬＩＫ = diabolik, and 〜 ～ ∼ ⁓ are all ~ (sites spell the wave dash differently); ‐ – — ― are -
const searchText = s => s.normalize("NFKC").toLowerCase().replace(/[〜～∼⁓〰]/g, "~").replace(/[‐‑–—―]/g, "-");
// "-Charming Book-" or "～Charming～": the marks around a word aren't part of it
const searchWords = q => searchText(q).split(/\s+/).map(w => w.replace(/^[~-]+|[~-]+$/g, "")).filter(Boolean);
function matches(cd) {
  const f = state.f;
  if (state.hideTokuten && isTokuten(cd)) return false;
  if (f.label && cd.label !== f.label) return false;
  if (f.series && (f.series === NO_SERIES ? !!cd.series : seriesFamily(cd) !== f.series)) return false;
  if (f.va && !(cd.voice_actors || []).some(v => v.name === f.va)) return false;
  if (f.type && (cd.cd_type || NOT_SET) !== f.type) return false;
  if (f.audience && (cd.audience || NOT_SET) !== f.audience) return false;
  if (f.len && lengthBand(cd) !== f.len) return false;
  if (f.tag && !(cd.tag_items || []).some(t => t.id === f.tag)) return false;
  if (f.owned && String(+cd.owned) !== f.owned) return false;
  if (f.fav && String(+!!cd.favorite) !== f.fav) return false;
  if (f.data && String(+!isUnmatched(cd)) !== f.data) return false;
  if (f.listen && listenStatus(cd) !== f.listen) return false;
  if (f.tr) { const ov = state.overview[cd.id]; if (String(+!!(ov && ov.done > 0)) !== f.tr) return false; }
  if (f.diff && state.jiten.enabled && (diffOf(cd) ? diffOf(cd).label : "none") !== f.diff) return false;
  if (f.q && !cdMatches(cd, f.q)) return false;
  return true;
}
// the Collection's search: every word of q somewhere in a CD's titles, label, series, tags, cast, credits...
function cdMatches(cd, q) {
  const hay = [cd.title, cd.title_jp, cd.title_romaji, cd.title_en, cd.title_reading, cd.series_reading, cd.label, cd.series, cd.series_jp, cd.catalog_no, cd.cd_type, cd.audience === "Adult" ? "Adult R18" : cd.audience,
    cd.scenario, cd.illustrator, cd.original_author, cd.notes, ...(cd.tags || []), ...(cd.genres || []),
    ...(cd.tag_items || []).flatMap(t => [t.name, t.name_jp, t.name_en]),
    ...(cd.credits || []).map(c => c.name),
    ...(cd.voice_actors || []).flatMap(v => [v.name, v.name_jp, v.name_en, v.character, v.credited_as, v.pen && v.pen.jp, v.pen && v.pen.en]),
    (cd.catalog_no || "").replace(/[\s-]/g, "")].join(" ");    // KDSD00881 finds KDSD-00881
  const text = searchText(hay);
  return searchWords(q).every(w => text.includes(w));
}
const cmpStr = (a, b) => (a || "").localeCompare(b || "", "en", { numeric: true, sensitivity: "base" });
function sorted(list) {
  const s = state.f.sort, l = [...list];
  const by = {
    "title": (a, b) => cmpStr(a.title, b.title),
    "title-desc": (a, b) => cmpStr(b.title, a.title),
    "release": (a, b) => cmpStr(a.release_date || "9999", b.release_date || "9999") || cmpStr(a.title, b.title),
    "release-desc": (a, b) => cmpStr(b.release_date || "", a.release_date || "") || cmpStr(a.title, b.title),
    "series": (a, b) => cmpStr(a.series || "~", b.series || "~") || ((a.series_order ?? 1e9) - (b.series_order ?? 1e9)) || cmpStr(a.release_date, b.release_date),
    "added": (a, b) => cmpStr(b.added_at, a.added_at),
    "rating": (a, b) => (b.rating || 0) - (a.rating || 0) || cmpStr(a.title, b.title),
    "rating-low": (a, b) => (a.rating || 9) - (b.rating || 9) || cmpStr(a.title, b.title),     // unrated last
    // never-heard CDs go last in both
    "listened": (a, b) => cmpStr(lastHeard(b) || "", lastHeard(a) || "") || cmpStr(a.title, b.title),
    "listened-old": (a, b) => cmpStr(lastHeard(a) || "~", lastHeard(b) || "~") || cmpStr(a.title, b.title),
    // CDs without a length go last in both
    "shortest": (a, b) => (a.length_s || 1e9) - (b.length_s || 1e9) || cmpStr(a.title, b.title),
    "longest": (a, b) => (b.length_s || 0) - (a.length_s || 0) || cmpStr(a.title, b.title),
    // unrated CDs go last in both
    "easiest": (a, b) => diffKey(b) - diffKey(a) || cmpStr(a.title, b.title),
    "hardest": (a, b) => (diffKey(a) < 0) - (diffKey(b) < 0) || diffKey(a) - diffKey(b) || cmpStr(a.title, b.title),
  }[s] || ((a, b) => cmpStr(a.title, b.title));
  return l.sort(by);
}
// The series a CD belongs to, at its widest: "DIABOLIK LOVERS MORE,BLOOD" and "…VERSUS II" are DIABOLIK LOVERS.
// A name that starts with another series' name (at a word boundary) joins it, and so does a series that is
// the Japanese/romaji spelling of one. Used by the series filter, the chips and Group → Series.
let famCache = { cds: null, n: -1, map: null };
const famKey = x => (x || "").normalize("NFKC").toLowerCase().replace(/\s+/g, " ").trim();
function seriesFamilies() {
  if (famCache.cds === state.cds && famCache.n === state.cds.length) return famCache.map;
  const names = new Map();                           // key -> {name, n}
  const jp = new Map();                              // series_jp key -> series names that carry it
  for (const c of state.cds) {
    if (!c.series) continue;
    const k = famKey(c.series);
    (names.get(k) || names.set(k, { name: c.series, n: 0 }).get(k)).n++;
    if (c.series_jp) { const j = famKey(c.series_jp); if (!jp.has(j)) jp.set(j, new Set()); jp.get(j).add(k); }
  }
  const keys = [...names.keys()].sort((a, b) => a.length - b.length);
  const map = new Map();                             // series key -> family name
  const parentOf = k => {
    for (const p of keys) {
      if (p === k) break;
      const min = /[぀-ヿ一-鿿]/.test(p) ? 3 : 5;
      const nx = k[p.length], word = /[a-z0-9]/;
      if (p.length >= min && k.startsWith(p) && (nx === undefined || !word.test(nx) || !word.test(p[p.length - 1]))) return p;
    }
    return null;
  };
  for (const k of keys) { const p = parentOf(k); map.set(k, p ? map.get(p) || names.get(p).name : names.get(k).name); }
  // a series written in Japanese on some CDs and romaji on others: the one with more CDs names the family
  for (const set of jp.values()) {
    if (set.size < 2) continue;
    const best = [...set].sort((a, b) => names.get(b).n - names.get(a).n)[0];
    for (const k of set) map.set(k, map.get(best));
  }
  famCache = { cds: state.cds, n: state.cds.length, map };
  return map;
}
const seriesFamily = cd => cd.series ? seriesFamilies().get(famKey(cd.series)) || cd.series : "";
function groupKeys(cd) {
  switch (state.f.group) {
    case "series": return [seriesFamily(cd) || "No series"];
    case "label": return [cd.label || "No label"];
    case "va": return (cd.voice_actors || []).length ? cd.voice_actors.map(v => v.name) : ["Unknown"];
    case "year": return [(cd.release_date || "").slice(0, 4) || "Unknown"];
    case "type": return [cd.cd_type || "No type"];
    case "audience": return [cd.audience || "Audience not set"];
    default: return [""];
  }
}

// ------------------------------------------------------------ difficulty for you (audio/jiten.py)
// state.jiten.ratings: {cd id: {label, word_cov, line_comp, new, new_common, ...}} once a Jiten key is set
const DIFF = { easy: "Easy", comfortable: "Comfortable", stretch: "Stretch", hard: "Hard" };
const diffOf = cd => (state.jiten.ratings || {})[cd.id] || null;
// line comprehension first, word coverage to break ties; unrated is -1
const diffKey = cd => { const r = diffOf(cd); return r && r.label ? r.line_comp * 1000 + (r.word_cov || 0) : -1; };
const diffPill = r => r && r.label ? `<span class="diff-pill diff-${r.label}">${DIFF[r.label]}</span>` : "";
const diffStats = r => `${r.word_cov}% words · ${r.line_comp}% lines · ${r.new} new`;
function diffCard(cd) {
  if (!state.jiten.enabled) return "";
  const r = diffOf(cd);
  if (!r || !r.label) return cd.audio_dir ? `<div class="diff-line muted" title="Transcribe this CD to see how hard it is for you">Transcribe to rate</div>` : "";
  return `<div class="diff-line" title="${esc(diffStats(r))} (${r.new_common} common) — from your Jiten known words">
    <div class="diff-bar diff-${r.label}"><i style="width:${r.word_cov}%"></i></div><small>${esc(diffStats(r))}</small></div>`;
}
async function loadJiten() {
  try {
    const r = await api("/api/jiten/ratings", { timeout: 20000 });
    state.jiten = { enabled: !!r.enabled, ratings: r.ratings || {}, job: r.job };
  } catch { return; }
  $("#fDiffWrap").hidden = !state.jiten.enabled;
  for (const o of $$("#sort option[data-diff]")) o.hidden = !state.jiten.enabled;
  if (document.body.dataset.view === "library") renderList();
  document.dispatchEvent(new CustomEvent("otome:jiten"));
}
document.addEventListener("otome:jiten-changed", loadJiten);

// ------------------------------------------------------------ listening history (core/listening.py)
const listenStatus = cd => (cd.listen && cd.listen.status) || "unheard";
const lastHeard = cd => cd.listen && cd.listen.last_at;
// a card's mark: nothing for Unheard, a ring with "3/7" for In progress, ✓ for Finished
function listenBadge(cd) {
  const l = cd.listen, st = listenStatus(cd);
  if (st === "finished") return `<span class="lh-badge done" title="Finished${l.passes > 1 ? ` · listened ${l.passes} times` : ""}">✓${l.passes > 1 ? `<small>${l.passes}</small>` : ""}</span>`;
  if (st !== "progress") return "";
  const pct = l.total ? Math.round(l.heard / l.total * 100) : 0;
  return `<span class="lh-badge ring" style="--p:${pct}" title="In progress: ${l.heard} of ${l.total || "?"} story tracks heard">${l.total ? `${l.heard}/${l.total}` : "…"}</span>`;
}
const ago = iso => {
  if (!iso) return "";
  const d = Math.floor((Date.now() - Date.parse(iso)) / 86400000);
  return d <= 0 ? "today" : d === 1 ? "yesterday" : d < 60 ? `${d} days ago` : fmtDate(iso.slice(0, 10));
};
function listenLine(cd) {
  const l = cd.listen, st = listenStatus(cd);
  const bits = [];
  if (st === "finished") bits.push(l.first_done ? `Finished ${fmtDate(l.first_done.slice(0, 10))}` : "Finished");
  else if (st === "progress") bits.push(l.total ? `${l.heard} of ${l.total} story tracks heard` : "In progress");
  else bits.push("Not heard yet");
  if (l && l.passes > 1) bits.push(`listened ${l.passes} times`);
  if (l && l.last_at) bits.push(`last ${ago(l.last_at)}`);
  if (l && l.override) bits.push(l.override === "finished" ? "marked by hand" : "reset by hand");
  return bits.join(" · ");
}
async function setListen(ids, status) {
  try {
    const { listen } = await api("/api/listening/status", { method: "POST", body: { ids, status } });
    for (const [id, l] of Object.entries(listen)) {
      const cd = state.cds.find(c => c.id === +id);
      if (cd) cd.listen = l;
      if (current && current.id === +id) current.listen = l;
    }
    renderList(); renderCont();
    if (current && ids.includes(current.id) && !$("#detailOv").hidden) renderDetail();
    return listen;
  } catch (e) { toast(e.message, true); }
}
// the CD detail's listening box: where it stands, and Auto / Mark finished / Mark unheard
function listenHTML(cd) {
  const lc = state.cds.find(c => c.id === cd.id) || cd;     // a freshly saved CD has no summary of its own
  const l = lc.listen, st = listenStatus(lc), ov = (l && l.override) || "auto";
  return `<div class="listen-box lh-${st}">
    <span class="lh-ico" aria-hidden="true">${st === "finished" ? "✓" : st === "progress" ? "◔" : "○"}</span>
    <span class="lh-txt">${esc(listenLine(lc))}</span>
    <select data-act="listen" aria-label="Listening status" title="Auto works it out from what you've played. Cast talks don't count.">
      <option value="auto"${ov === "auto" ? " selected" : ""}>Auto</option>
      <option value="finished"${ov === "finished" ? " selected" : ""}>Mark finished</option>
      <option value="unheard"${ov === "unheard" ? " selected" : ""}>Mark unheard</option>
    </select></div>`;
}
// Continue listening: CDs in progress, the most recent first; a click opens the Player at the saved spot.
// A CD stays until it's finished or taken off with its ✕ (playing it again brings it back).
function renderCont() {
  const box = $("#contRow");
  const list = (state.cont || []).map(id => state.cds.find(c => c.id === id))
    .filter(cd => cd && listenStatus(cd) === "progress" && cd.audio_dir && !(cd.listen && cd.listen.cont_hidden));
  box.hidden = !list.length;
  if (!list.length) { box.innerHTML = ""; return; }
  box.innerHTML = `<h3>Continue listening</h3><div class="cont-row">${list.map(cd => {
    const src = coverThumb(cd, 320), l = cd.listen, pct = l.total ? Math.round(l.heard / l.total * 100) : 0;
    return `<div class="cont-wrap"><button class="cont-item" data-cont="${cd.id}" title="Carry on with ${esc(cd.title)}">
      <span class="cont-cover">${src ? `<img loading="lazy" src="${esc(src)}" alt="">` : NOTE_SVG}<span class="cont-play">▶</span></span>
      <span class="cont-t">${esc(cd.title)}</span>
      <span class="cont-s">${l.total ? `${l.heard}/${l.total} heard` : "In progress"}${l.last_at ? ` · ${esc(ago(l.last_at))}` : ""}</span>
      <span class="cont-bar"><i style="width:${pct}%"></i></span></button>
      <button class="cont-x" data-cont-x="${cd.id}" title="Remove from Continue listening (it comes back if you play it again)" aria-label="Remove ${esc(cd.title)} from Continue listening">✕</button></div>`;
  }).join("")}</div>`;
}
$("#contRow").addEventListener("click", async e => {
  const x = e.target.closest("[data-cont-x]");
  if (x) {
    const id = +x.dataset.contX;
    try {
      const { listen } = await api("/api/listening/hide-continue", { method: "POST", body: { id } });
      const cd = state.cds.find(c => c.id === id);
      if (cd) cd.listen = listen;        // renderCont leaves it out once the PC says it's off (a newer listen keeps it)
      renderCont();
    } catch (err) { toast(err.message, true); }
    return;
  }
  const b = e.target.closest("[data-cont]");
  if (b) showView("player", { cd: +b.dataset.cont, resume: true });
});
// a Diary session changed ratings or counted listens: reload the library once the edits settle
let diaryReload = 0;
document.addEventListener("otome:diary", () => { clearTimeout(diaryReload); diaryReload = setTimeout(() => load().catch(() => {}), 1200); });
// the Player reports each listen: keep the cards and the Continue row in step
document.addEventListener("otome:listen", e => {
  const { cd: id, listen } = e.detail;
  const cd = state.cds.find(c => c.id === id);
  if (cd) cd.listen = listen;
  if (current && current.id === id) current.listen = listen;
  state.cont = [id, ...(state.cont || []).filter(x => x !== id)];
  if (document.body.dataset.view === "library") { renderList(); renderCont(); }
});

// ------------------------------------------------------------ list rendering
const heartBtn = (cd, cls = "") => `<button class="heart${cd.favorite ? " on" : ""} ${cls}" data-fav="${cd.id}" aria-pressed="${!!cd.favorite}" title="${cd.favorite ? "Remove from favorites" : "Add to favorites"}" aria-label="${cd.favorite ? "Remove from favorites" : "Add to favorites"}">${cd.favorite ? "♥" : "♡"}</button>`;
// a long title is cut after three lines, so its volume ("vol.3", "第3巻", "#3") moves to a line of its own and stays readable
function cardTitle(t) {
  const m = t.length > 40 && /^(.{12,}?)[\s　]*((?:vol(?:ume)?\.?|disc|disk|part|#|第)\s*[\d０-９]+\s*[巻弾話章]?)$/i.exec(t);
  return `<h3 class="card-title" title="${esc(t)}"><span class="ct">${esc(m ? m[1] : t)}</span>${m ? ` <span class="ct-vol">${esc(m[2])}</span>` : ""}</h3>`;
}
const RENAME = `<button type="button" class="ren-btn" data-rename title="Rename this season" aria-label="Rename this season"><svg viewBox="0 0 20 20" aria-hidden="true"><path d="M3 17l1-4L13.5 3.5l3 3L7 16z" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linejoin="round"/></svg></button>`;
function cardHTML(cd) {
  const src = coverThumb(cd, 640);
  return `<article class="card${state.sel.has(cd.id) ? " sel" : ""}" tabindex="0" data-id="${cd.id}" aria-label="${esc(cd.title)}">
    <div class="cover">${src ? `<img loading="lazy" src="${esc(src)}" alt="">` : NOTE_SVG}
      ${cd.owned ? `<span class="owned-dot">✓ Owned</span>` : ""}
      ${heartBtn(cd, "cover-heart")}
      ${listenBadge(cd)}
      ${state.jiten.enabled ? diffPill(diffOf(cd)).replace("diff-pill", `diff-pill on-cover${listenBadge(cd) ? " beside-listen" : ""}`) : ""}
      ${cd.audio_dir ? `<button class="cover-play" data-play="${cd.id}" title="Play in the Player" aria-label="Play ${esc(cd.title)}">▶</button>` : ""}</div>
    <div class="card-body">
      ${cardTitle(shownTitle(cd))}
      ${otherTitle(cd) ? `<div class="card-jp" title="${esc(otherTitle(cd))}">${esc(otherTitle(cd))}</div>` : ""}
      ${vaNames(cd) ? `<div class="card-va" title="${esc(vaNames(cd))}">${esc(vaNames(cd))}</div>` : ""}
      <div class="chips">
        ${cd.label ? `<button type="button" class="chip label" data-chip="label" data-val="${esc(cd.label)}" title="Show only ${esc(cd.label)}">${esc(labelShown(cd))}</button>` : ""}
        ${cd.series ? `<button type="button" class="chip series" data-chip="series" data-val="${esc(seriesFamily(cd))}" title="Show all of ${esc(seriesFamily(cd))}">${esc(seriesShown(cd))}</button>` : ""}
      </div>
      ${diffCard(cd)}
    </div></article>`;
}
// list view: a click on a heading sorts by it; a second click turns the order round where that makes sense
const HEADS = [["c-cover", "Cover"], ["c-title", "Title", "title", "title-desc"], ["c-va", "Voice actors"], ["c-label", "Label"], ["c-series", "Series", "series"],
  ["c-rel", "Release", "release-desc", "release"], ["c-rate", "Rating", "rating", "rating-low"], ["c-heard", "Last heard", "listened", "listened-old"], ["c-own", "Owned"], ["c-act", "Favorite and play"]];
const DOWN = ["title-desc", "release-desc", "rating", "listened"];
function headHTML([cls, name, a, b]) {
  if (cls === "c-cover" || cls === "c-act") return `<th class="${cls}"><span class="sr-only">${name}</span></th>`;
  if (!a) return `<th class="${cls}">${name}</th>`;
  const s = state.f.sort, on = s === a || s === b, down = on && DOWN.includes(s);
  return `<th class="${cls}" aria-sort="${on ? (down ? "descending" : "ascending") : "none"}"><button type="button" class="th-sort${on ? " on" : ""}" data-sort="${s === a && b ? b : a}">${name}<span aria-hidden="true">${on ? (down ? "↓" : "↑") : "↕"}</span></button></th>`;
}
function tableHTML(list) {
  return `<table class="table"><thead><tr>${HEADS.map(headHTML).join("")}</tr></thead><tbody>
  ${list.map(cd => { const st = listenStatus(cd), at = lastHeard(cd); return `<tr data-id="${cd.id}"${state.sel.has(cd.id) ? ` class="sel"` : ""}>
    <td class="c-cover">${coverSrc(cd) ? `<img class="thumb" loading="lazy" src="${esc(coverThumb(cd, 160))}" alt="">` : `<div class="thumb"></div>`}</td>
    <td class="c-title"><button type="button" class="t" data-row="${cd.id}">${esc(shownTitle(cd))}</button><div class="tj">${esc(otherTitle(cd))}</div></td>
    <td class="c-va va">${esc(vaNames(cd))}</td>
    <td class="c-label">${esc(labelShown(cd))}</td><td class="c-series">${esc(seriesShown(cd))}</td>
    <td class="c-rel">${cd.release_date ? esc(fmtDate(cd.release_date)) : ""}</td>
    <td class="c-rate">${cd.rating ? `<span class="row-stars" role="img" aria-label="${cd.rating} star${cd.rating === 1 ? "" : "s"}">${"★".repeat(cd.rating)}</span>` : ""}</td>
    <td class="c-heard">${at ? esc(fmtDate(at)) : ""}${st === "finished" ? `<small>Finished</small>` : st === "progress" ? `<small>In progress</small>` : ""}</td>
    <td class="c-own">${cd.owned ? `✓<span class="sr-only"> Owned</span>` : ""}</td>
    <td class="c-act">${heartBtn(cd, "row-heart")}${cd.audio_dir ? `<button class="mini-play" data-play="${cd.id}" title="Play in the Player" aria-label="Play ${esc(cd.title)}">▶</button>` : ""}</td></tr>`; }).join("")}</tbody></table>`;
}
const LIST_CHUNK = 120;
let listLimit = LIST_CHUNK, listSig = "", listObserver = null;
function renderList() { OtomeFocus.keep($("#list"), drawList); markPicked(); }
function drawList() {
  renderActiveChips();
  const list = sorted(state.cds.filter(matches));
  const owned = list.filter(c => c.owned).length;
  $("#count").textContent = `${list.length} CD${list.length === 1 ? "" : "s"}`;
  const hidden = state.hideTokuten ? state.cds.filter(isTokuten).length : 0;
  $("#countSub").textContent = `${owned} owned · ${list.length - owned} to find${hidden ? ` · ${hidden} tokuten hidden` : ""}`;
  const out = $("#list");
  if (!state.cds.length) {
    out.innerHTML = `<div class="empty"><h3>Your library is empty</h3>
      <p>Import a whole series from rukoji.com, paste a link, or add a CD by hand.</p>
      <button class="btn primary big" data-act="add">+ Add CD</button></div>`;
    return;
  }
  if (!list.length) {
    const q = state.f.q.trim(), filtered = !$("#moreN").hidden || state.f.group;
    out.innerHTML = `<div class="empty"><h3>${q ? `No CDs match “${esc(q)}”` : "No CDs match these filters"}</h3>
      <p>${q && !filtered ? "Check the spelling, or try the Japanese or romaji title." : q ? "The filters above also narrow the search." : "Remove one of the filters above, or reset them all."}${hidden ? ` ${plural(hidden, "tokuten CD")} ${hidden === 1 ? "is" : "are"} hidden.` : ""}</p>
      ${q ? `<button class="btn" data-act="clear-q">Clear the search</button> ` : ""}${!q || filtered ? `<button class="btn" data-act="reset">Reset filters</button> ` : ""}
      ${q ? `<button class="btn" data-act="add">+ Add a CD</button>` : ""}</div>`;
    return;
  }
  // Only the first screens of CDs are built; more are added as you scroll (1,500+ cards at once is ~25,000 page elements).
  const sig = JSON.stringify([state.f, state.view, state.hideTokuten, list.length]);
  if (sig !== listSig) { listSig = sig; listLimit = LIST_CHUNK; }
  let budget = listLimit;
  const render = items => {
    const part = items.slice(0, Math.max(budget, 0));
    budget -= part.length;
    return part.length ? (state.view === "grid" ? `<div class="grid">${part.map(cardHTML).join("")}</div>` : tableHTML(part)) : "";
  };
  const more = () => list.length > listLimit
    ? `<div class="more-sentinel" id="moreSentinel"><button class="btn" data-act="more-cds">Show more · ${list.length - listLimit} left</button></div>` : "";
  const watch = () => {
    listObserver?.disconnect();
    const el = $("#moreSentinel");
    if (!el || !("IntersectionObserver" in window)) return;
    listObserver = new IntersectionObserver(es => { if (es.some(e => e.isIntersecting)) { listObserver.disconnect(); listLimit += LIST_CHUNK; renderList(); } }, { rootMargin: "900px" });
    listObserver.observe(el);
  };
  if (!state.f.group) { out.innerHTML = render(list) + more(); watch(); return; }
  const groups = new Map();
  for (const cd of list) for (const k of groupKeys(cd)) { if (!groups.has(k)) groups.set(k, []); groups.get(k).push(cd); }
  const keys = [...groups.keys()].sort((a, b) => state.f.group === "year" ? cmpStr(b, a) : cmpStr(a, b));
  out.innerHTML = keys.map(k => {
    const items = groups.get(k);
    const jp = state.f.group === "series" ? (items[0].series_jp || "") :
      state.f.group === "va" ? ((items[0].voice_actors || []).find(v => v.name === k)?.name_jp || "") : "";
    if (budget <= 0) return "";
    let body = render(items);
    // a series with several seasons gets a block per season; one with only volumes stays a single block
    if (state.f.group === "series" && k !== "No series" && items.length >= 2) {
      const { arcs } = sgSplit(items, seriesBase(items[0]));
      if (arcs.size > 1) {
        body = [...arcs.entries()].sort((x, y) => cmpStr(sgDate(x[1][0]), sgDate(y[1][0]))).map(([name, xs]) => {
          if (budget <= 0) return "";
          const ys = [...new Set(xs.map(sgYear).filter(Boolean))];
          const yr = ys.length ? (ys.length > 1 ? `${ys[0]}–${ys[ys.length - 1]}` : ys[0]) : "";
          return `<div class="group-sub" data-ids="${xs.map(c => c.id).join(",")}"><h4 title="Double-click to rename this season">${esc(name)}</h4>${RENAME}<span class="muted">${yr ? yr + " · " : ""}${xs.length}</span></div>${render(xs)}`;
        }).join("");
      }
    }
    return `<div class="group-h"><h3>${esc(k)}</h3>${jp ? `<span class="jp">${esc(jp)}</span>` : ""}<span class="muted">${items.length}</span></div>${body}`;
  }).join("") + more();
  watch();
}

// ------------------------------------------------------------ detail drawer
let current = null, mode = "original";
// Translate options: a web service or a local LLM server; remembered on this PC.
const trCfg = Object.assign({ kind: "web", web: "auto", deepl_key: "", preset: "lmstudio", base_url: "http://127.0.0.1:1234/v1", model: "" },
  store.get("translate", {}));
const trUi = { open: false, busy: false, engines: null, models: null, modelsFor: "", modelsErr: "" };
let obtained = new Set();      // this CD's bonuses ticked "Obtained": "store\u0001item"
let detailSeq = 0;         // a CD that finishes loading after you closed it or opened another one is dropped
async function openDetail(id) {
  const seq = ++detailSeq;
  const cd = state.cds.find(c => c.id === id) || await api(`/api/cds/${id}`);
  let ticks = new Set();
  if ((cd.bonuses || []).length) {
    try { ticks = new Set((await api(`/api/tokuten/obtained?cd_id=${id}`)).obtained.map(([s, i]) => s + "\u0001" + i)); } catch { /* ticks are optional */ }
  }
  if (seq !== detailSeq) return;
  current = cd; obtained = ticks;
  mode = "original"; trUi.open = false; state.tagsAll = false; state.detailTab = "details";
  renderDetail();
  $("#detailOv").hidden = false;
  document.body.style.overflow = "hidden";
  $("#detail").focus({ preventScroll: true });          // keyboard users start inside the panel, not behind it
  setHash(`${viewHash}?cd=${id}`);
}
// only takes the panel away; use leaveDetail() when nothing else opens in its place, so the address follows
function closeDetail() {
  detailSeq++;
  state.tagAdding = false; $("#detailOv").hidden = true; document.body.style.overflow = ""; current = null;
}


// ------------------------------------------------------------ series grid (detail drawer)
// For big series (Diabolik Lovers, Yuugen Romantica...): every CD of the series laid out by arc ("season"),
// in release order, click to jump; plus previous / next for the same lead voice actor (the same character).
// The arc is read from the title (the words left once the series name, "CD", Vol./第N and the cast are removed).
const SG_MIN = 4;
const SG_NOISE = /超密着！取り憑かれCD|ドS吸血CD|Do-S Kyuuketsu(?: CD)?|[「」“”"『』]|\bCD\b/gi;
// the series' short name: its own name, or the first word inside 「」 when the series field holds a whole title
function seriesBase(cd) {
  const raw = (cd.series || cd.series_jp || "").trim();
  const i = raw.search(/[「『“"]/);
  // a name before the brackets (明治吸血奇譚「月夜叉」) is the series; otherwise the first word inside them
  const pre = i > 0 ? raw.slice(0, i).replace(SG_NOISE, " ").trim() : "";
  if (pre) return pre;
  const m = raw.match(/[「『“"]\s*([^\s」』”"]+)/);
  return (m ? m[1] : raw).trim();
}
const inSeries = (c, base) => !!base && ((c.series || "").includes(base) || (c.series_jp || "").includes(base) || (c.title || "").includes(base)
  || (c.series || "").toLowerCase() === base.toLowerCase());
// where a CD's own volume marker starts: Vol.3, 第三の謎, 第弐巻, 壱番星, エントリーNo.2, #4 ...
const SG_CUT = /\s*(Vol\.?\s*\d+|第[^\s」]{1,3}(?:の[謎噂]|巻|夜|幕|計|話|章|日目?|封印)|[^\s」]{1,4}の巻|[零壱弐参四伍六七八九十]番星|エントリーNo\.?\s*\d+|チャンネル\d+|secret\.?\s*\d+|\d(?:st|nd|rd|th)\s+Night|#\d+)/i;
const sgTrim = s => s.replace(/\s+/g, " ").replace(/^[\s\-–—・]+|[\s\-–—・]+$/g, "");
const sgBracket = t => t.match(/[「『“"]([^」』”"]*)[」』”"]/);
const sgHead = cd => (cd.title || "").replace(/\s*(cv|CV)[.:：].*$/, "").replace(/\s*声[:：].*$/, "");
const sgIsBonus = cd => /tokuten|特典/i.test((cd.cd_type || "") + " " + (cd.title || ""));
// the series' own name as written inside the brackets: the prefix every CD's 「…」 shares (「Criminale!F」 + 「Criminale! X」 -> Criminale!)
function sgBracketName(sibs) {
  const xs = sibs.filter(c => !sgIsBonus(c)).map(c => { const t = sgHead(c); const i = t.search(SG_CUT); const m = sgBracket(i >= 0 ? t.slice(0, i) : t); return m ? m[1].trim() : null; }).filter(Boolean);
  if (xs.length < 2) return "";
  let p = xs[0];
  for (const x of xs) { while (p && !x.toLowerCase().startsWith(p.toLowerCase())) p = p.slice(0, -1); }
  return p.trim().length >= 2 ? p.trim() : "";
}
const SG_ROMAN = ["", "I", "II", "III", "IV", "V"];
function arcOf(cd, bases) {
  if ((cd.subseries || "").trim()) return cd.subseries.trim();      // a season name typed by the user wins
  if (sgIsBonus(cd)) return "Bonus drama";
  let t = sgHead(cd);
  const cut = t.search(SG_CUT);
  if (cut >= 0) t = t.slice(0, cut);
  const names = [...bases, cd.series_jp, cd.series].filter(Boolean);
  // the season sits on the series name inside the brackets: 「Criminale!F」 -> F, 「幽幻ロマンチカ 有頂天」 -> 有頂天
  const bm = sgBracket(t);
  if (bm) {
    for (const b of bases.filter(Boolean)) {
      const at = bm[1].toLowerCase().indexOf(b.toLowerCase());
      if (at < 0) continue;
      const rest = sgTrim(bm[1].slice(0, at) + " " + bm[1].slice(at + b.length));
      if (rest) return rest;
      if (!t.slice(bm.index + bm[0].length).trim()) return "Original";
      break;
    }
    // a bracket with none of the known names and nothing after it is the series' title in another script (romaji): the first arc
    if (!t.slice(bm.index + bm[0].length).trim()) return "Original";
  }
  for (const n of names) t = t.split(n).join(" ");
  t = sgTrim(t.replace(SG_NOISE, " "));
  const vs = t.match(/VERSUS\s*(Ⅰ|Ⅱ|Ⅲ|Ⅳ|IV|I{1,3}|V|\d)?/i);
  if (vs) { const v = vs[1] || ""; const n = "ⅠⅡⅢⅣ".indexOf(v); return "VERSUS" + (v ? " " + (n >= 0 ? SG_ROMAN[n + 1] : /\d/.test(v) ? "I" : v.toUpperCase()) : ""); }
  if (!t) return "Original";
  return t.length > 26 ? "Other" : t;
}
function sgVolText(t) {
  const m = t.match(/Vol\.?\s*0*(\d+)/i) || t.match(/VERSUS\s*(\d+)/i) || t.match(/第([^\s」]{1,3})(?:の[謎噂]|巻|夜|幕|計|話|章|日目?|封印)/) || t.match(/([^\s」]{1,4})の巻/)
    || t.match(/([零壱弐参四伍六七八九十])番星/) || t.match(/エントリーNo\.?\s*(\d+)/) || t.match(/チャンネル(\d+)/) || t.match(/secret\.?\s*0*(\d+)/i) || t.match(/(\d)(?:st|nd|rd|th)\s+Night/i) || t.match(/#0*(\d+)/);
  return m ? m[1] : null;
}
function volOf(cd, i) {
  const n = sgVolNum(cd);                       // 第壱の謎 -> 1, 第零の謎 -> 0
  if (n != null) return String(n);
  const v = sgVolText(cd.title || "");
  if (v) return v;
  // no volume number in the title: just count along the row (series_order is often a sort key like 101, 102)
  return String(i + 1);
}
const SG_KANJI = { "零": 0, "〇": 0, "一": 1, "壱": 1, "二": 2, "弐": 2, "三": 3, "参": 3, "四": 4, "五": 5, "伍": 5, "六": 6, "七": 7, "八": 8, "九": 9, "十": 10 };
// the volume as a number, or null when the title doesn't give one (月の名 like 神無月, a name, nothing)
function sgVolNum(cd) {
  const v = sgVolText(cd.title || "");
  if (v == null) return null;
  if (/^\d+$/.test(v)) return +v;
  return v in SG_KANJI ? SG_KANJI[v] : null;
}
const sgDate = cd => cd.release_date || "9999";
// the year for a caption — only when the release date really is one (an import can leave a season there instead)
const sgYear = cd => (/^\d{4}/.test(cd.release_date || "") ? cd.release_date.slice(0, 4) : "");
// split a series' CDs into seasons ("arcs"): [[name, [cds]]] in release order, plus the bases used to name them
const sgBy = (a, b) => cmpStr(sgDate(a), sgDate(b)) || ((a.series_order ?? 1e9) - (b.series_order ?? 1e9)) || cmpStr(a.title, b.title);
function sgSplit(sibs, base) {
  const bases = [base, sgBracketName(sibs)];
  const arcs = new Map();
  for (const c of [...sibs].sort(sgBy)) { const k = arcOf(c, bases); if (!arcs.has(k)) arcs.set(k, []); arcs.get(k).push(c); }
  // episodic series (every CD has its own subtitle) have no real arcs: don't draw one row per CD
  const typed = k => arcs.get(k).some(c => (c.subseries || "").trim());       // renamed by hand: leave alone
  const real = [...arcs.keys()].filter(k => k !== "Bonus drama" && !typed(k));
  if (real.length >= 3 && real.filter(k => arcs.get(k).length === 1).length * 2 > real.length) {
    const all = [];
    for (const k of real) { all.push(...arcs.get(k)); arcs.delete(k); }
    arcs.set("Volumes", all.sort(sgBy));
  }
  // volumes in order: when every CD in a season has a volume number, that number decides (a re-release or a late date doesn't)
  for (const [k, xs] of arcs) {
    if (k === "Bonus drama" || xs.length < 2) continue;
    const ns = xs.map(sgVolNum);
    if (ns.every(n => n != null)) arcs.set(k, xs.map((c, i) => [c, ns[i]]).sort((x, y) => x[1] - y[1] || sgBy(x[0], y[0])).map(x => x[0]));
  }
  // one-off CDs with their own long subtitle are specials, not seasons
  const keep = [...arcs.keys()].filter(k => k !== "Bonus drama" && !typed(k));
  if (keep.filter(k => arcs.get(k).length > 1).length >= 2) {
    const odd = keep.filter(k => arcs.get(k).length === 1 && (k === "Other" || k.length > 12));
    if (odd.length) { const sp = []; for (const k of odd) { sp.push(...arcs.get(k)); arcs.delete(k); } arcs.set("Specials", sp.sort(sgBy)); }
  }
  return { arcs, bases };
}
// a whole series in order, for its Browse page: [[season, [cds]]], seasons as in the grid below. Within one, the order
// numbers decide when every CD has its own; otherwise the volume or the release date, as in the grid
function seriesParts(cds) {
  const head = cds.find(c => c.series === seriesFamily(c)) || cds[0];
  return [...sgSplit(cds, seriesBase(head)).arcs.entries()].sort((a, b) => cmpStr(sgDate(a[1][0]), sgDate(b[1][0]))).map(([name, xs]) => {
    const nos = new Set(xs.map(c => c.series_order).filter(n => n != null));
    return [name, nos.size === xs.length ? [...xs].sort((a, b) => a.series_order - b.series_order) : xs];
  });
}
function seriesGrid(cd) {
  if (!cd.series) return "";
  const base = seriesBase(cd);
  const sibs = state.cds.filter(c => c.series === cd.series || inSeries(c, base));
  if (sibs.length < SG_MIN) return "";
  const by = sgBy;
  const { arcs, bases } = sgSplit(sibs, base);
  const rows = [...arcs.entries()].sort((a, b) => cmpStr(sgDate(a[1][0]), sgDate(b[1][0])));
  const lead = c => (c.voice_actors || [])[0] || null;
  const me = lead(cd);
  // the same character: same lead voice actor, or the character's name in the title (アラハギ ...)
  const myVas = new Set((cd.voice_actors || []).map(v => v.name));
  const same = c => !!me && (((c.voice_actors || []).some(v => myVas.has(v.name))) || (me.character && (c.title || "").includes(me.character)));
  const line = me ? sibs.filter(same).sort(by) : [];
  const at = line.findIndex(c => c.id === cd.id);
  const prev = at > 0 ? line[at - 1] : null, next = at >= 0 && at < line.length - 1 ? line[at + 1] : null;
  const yr = sgYear;
  const owned = sibs.filter(c => c.owned).length;
  const chip = (c, i) => `<button type="button" class="sg-cd${c.id === cd.id ? " here" : ""}${c.owned ? " own" : ""}${same(c) ? " line" : ""}"
      data-sg="${c.id}" ${c.id === cd.id ? 'aria-current="true"' : ""} title="${esc(c.title)}${c.release_date ? " · " + esc(fmtDate(c.release_date)) : ""}${c.owned ? " · owned" : ""}">${esc(volOf(c, i))}</button>`;
  const hop = (c, dir) => c ? `<button type="button" class="btn sg-hop" data-sg="${c.id}" title="${esc(c.title)}">${dir < 0 ? "← Previous" : "Next →"}
      <span class="muted">${esc(arcOf(c, bases))} · ${esc(yr(c))}</span></button>` : "";
  const who = me ? (me.character || vaShown(me)) : "";
  return `<div class="sec">Series</div><div class="sgrid">
    <p class="hint sg-sum">${esc(base || seriesShown(cd))} · ${sibs.length} CDs in ${arcs.size} arc${arcs.size === 1 ? "" : "s"} · ${owned} owned</p>
    ${rows.map(([k, list]) => { const ys = [...new Set(list.map(yr).filter(Boolean))]; return `<div class="sg-row${list.some(c => c.id === cd.id) ? " cur" : ""}">
      <div class="sg-arc" data-ids="${list.map(c => c.id).join(",")}"><span class="sg-name"><b title="Double-click to rename this season">${esc(k)}</b>${RENAME}</span><span class="muted">${esc(ys.length > 1 ? ys[0] + "–" + ys[ys.length - 1] : ys[0] || "")}</span></div>
      <div class="sg-cds">${list.map(chip).join("")}</div></div>`; }).join("")}
    ${prev || next ? `<div class="sg-line"><span class="muted">${esc(who)} in this series</span>${hop(prev, -1)}${hop(next, 1)}</div>` : ""}
    <p class="hint sg-key"><span class="sg-cd own">1</span> owned · <span class="sg-cd line">1</span> same character · numbers are volumes</p></div>`;
}
// double-click a season name (series grid or library block) to rename it for every CD in it; blank goes back to the title's own
document.addEventListener("dblclick", e => renameSeason(e.target.closest(".sg-arc b, .group-sub h4")));
document.addEventListener("click", e => { const b = e.target.closest("[data-rename]"); if (b) renameSeason(b.parentNode.querySelector("b, h4")); });
function renameSeason(h) {
  if (!h || h.querySelector("input")) return;
  const box = h.closest("[data-ids]"), ids = box.dataset.ids.split(",").map(Number), old = h.textContent;
  const input = document.createElement("input");
  input.type = "text"; input.value = old; input.className = "sg-edit"; input.setAttribute("aria-label", "Season name");
  h.textContent = ""; h.appendChild(input); input.focus(); input.select();
  let done = false;
  const finish = async save => {
    if (done) return; done = true;
    const name = input.value.trim();
    if (!save || name === old) { h.textContent = old; return; }
    try {
      for (const id of ids) patchLocal(await api(`/api/cds/${id}`, { method: "PATCH", body: { subseries: name } }));
      if (current) current = state.cds.find(c => c.id === current.id) || current;
      if (current) renderDetail();
      toast(name ? `Season renamed to ${name}` : "Season name reset to the one read from the titles");
    } catch (err) { h.textContent = old; toast(err.message, true); }
  };
  input.addEventListener("keydown", ev => { if (ev.key === "Enter") finish(true); else if (ev.key === "Escape") finish(false); ev.stopPropagation(); });
  input.addEventListener("blur", () => finish(true));
  input.addEventListener("click", ev => ev.stopPropagation());
}
document.addEventListener("click", e => {
  const b = e.target.closest("[data-sg]");
  if (b && current) openDetail(+b.dataset.sg);
});

// the Diary fills its section of the panel (diary.js) after every render
function renderDetail() {
  OtomeFocus.keep($("#detail"), renderDetailBody);
  if (current) document.dispatchEvent(new CustomEvent("otome:detail", { detail: current }));
}
function renderDetailBody() {
  const cd = current, tr = cd.translations || {}, translated = mode === "translate";
  const src = coverSrc(cd);
  const formats = cd.formats || [];
  const fact = (k, v) => v ? `<dt>${k}</dt><dd>${v}</dd>` : "";
  // a name that opens its page in Browse (voices.js); "Show in Collection" there filters the Collection by it
  const browse = (kind, key, text) => key ? `<a role="link" tabindex="0" data-kb data-browse="${kind}" data-val="${esc(key)}" title="Open ${esc(text)} in Browse">${esc(text)}</a>` : "";
  const people = text => staffNames(text).map(n => browse("staff", n, n)).join("、");
  const subtitle = translated ? (tr.title || cd.title_en || otherTitle(cd)) : otherTitle(cd);
  const links = [];
  if (safeUrl(cd.source_url)) links.push(`<a href="${esc(safeUrl(cd.source_url))}" target="_blank" rel="noopener noreferrer">${esc(sourceName(cd.source))} entry ↗</a>`);
  for (const l of cd.links || []) if (safeUrl(l.url)) links.push(`<a href="${esc(safeUrl(l.url))}" target="_blank" rel="noopener noreferrer" title="${esc(l.note || "")}">${esc(l.label)} ↗${l.note ? ` <small>(${esc(l.note)})</small>` : ""}</a>`);

  const tabs = state.detailLayout === "tabs";
  $("#detail").classList.toggle("d-tabs", tabs);
  const wished = state.wish.has(cd.id);
  const menu = `<details class="tx-menu d-menu"><summary class="btn ghost icon-btn" title="More actions" aria-label="More actions">⋯</summary><div class="tx-menu-pop">
      <button data-act="suggest" title="Answer a few questions about what you liked and get 2–3 similar CDs from your library">💞 Suggest similar</button>
      ${cd.owned && !wished ? `<button data-act="wish" title="Watch this CD's price in the Wishlist tab">🛍️ Add to wishlist</button>` : ""}
      ${cd.source_url ? `<button data-act="check">Compare with source</button>` : ""}
      ${cd.audio_dir ? `<button data-act="rescan" title="Look in the audio folder for files added since this CD was imported, add them to the tracklist, and compare with the source page">🔄 Rescan folder for files</button>` : ""}
      ${cd.local_path ? `<button data-act="open-folder" title="${esc(cd.local_path)}">📁 Open folder</button>` : ""}
      ${cd.local_path || cd.audio_dir ? `<button data-act="zip-export" title="Make a .zip of this CD's folder, optionally with a password">🗜 Zip and Export…</button>` : ""}
      <button data-mode="${translated ? "original" : "translate"}" title="${translated ? "Back to the original text" : "Translate this CD, or show its saved translation. Engine and options are in the panel that opens"}">🌐 ${translated ? "Show original" : "Translate…"}</button>
      <button class="danger" data-act="delete">Delete</button></div></details>`;
  const left = `<aside class="d-left">
    <div class="d-cover">${src ? `<img src="${esc(src)}" alt="">` : NOTE_SVG}
      <div class="cover-edit ${src ? "" : "show"}">
        <button class="btn" data-act="cover-find">🔍 Find online</button>
        <label class="btn">${src ? "Change" : "Upload"}<input type="file" accept="image/*" hidden data-act="cover"></label></div></div>
    ${cd.owned && !wished ? "" : `<button type="button" class="btn wish-btn${wished ? " on" : ""}" data-act="wish" aria-pressed="${wished}"
      title="${wished ? "On your wishlist: its price is watched in the Wishlist tab. Click to remove it." : "Watch this CD's price in the Wishlist tab"}">${wished ? "🛍️ On my wishlist ✓" : "🛍️ Add to wishlist"}</button>`}
    <div class="badges">
      ${["cd_type", "audience"].filter(k => cd[k]).map(k => `<button class="badge" data-only="${k === "cd_type" ? "type" : k}" data-val="${esc(cd[k])}" title="Show every CD like this: ${esc(cd[k])}">${esc(cd[k])}</button>`).join("")}
      ${cd.source ? `<a class="badge src" href="${esc(safeUrl(cd.source_url) || "#")}" target="_blank" rel="noopener noreferrer">${esc(sourceName(cd.source))}</a>` : `<span class="badge">Added by hand</span>`}
    </div>
    <div class="collect">
      <span class="lbl">In my collection</span>
      <label class="switch"><input type="checkbox" data-act="owned" ${cd.owned ? "checked" : ""} aria-label="In my collection"><span></span></label>
      <button class="fmt ${formats.includes("CD") ? "on" : ""}" aria-pressed="${formats.includes("CD")}" data-fmt="CD">CD</button>
      <button class="fmt ${formats.includes("WEB RIP") ? "on" : ""}" aria-pressed="${formats.includes("WEB RIP")}" data-fmt="WEB RIP">WEB RIP</button>
    </div>
    ${listenHTML(cd)}
    <div class="rating">${heartBtn(cd, "detail-heart")} Rating <span class="stars" role="group" aria-label="Rating">${[1,2,3,4,5].map(n => `<button data-star="${n}" class="${n <= (cd.rating || 0) ? "on" : ""}" aria-pressed="${n === (cd.rating || 0)}" aria-label="${n} star${n > 1 ? "s" : ""}">★</button>`).join("")}</span></div>
    ${tabs ? "" : tagsHTML(cd, "rating")}
    ${!tabs && links.length ? `<div class="d-links">${links.join("")}</div>` : ""}
  </aside>`;
  const head = `<div class="d-tools">
      ${cd.audio_dir ? `<button class="btn primary" data-play="${cd.id}" title="Open this CD in the Player">▶ Play</button>` : ""}
      <button class="btn" data-act="edit">✏️ Edit details</button>
      ${menu}
      <button class="d-close" data-act="close" aria-label="Close">×</button>
    </div>
    ${trUi.open ? `<div class="tr-panel">${trPanelHtml()}</div>` : ""}
    ${translated ? `<p class="tr-via">Showing the translation${tr.engine ? ` (${esc(tr.engine)})` : ""} · <a role="button" tabindex="0" data-kb data-mode="original">Show original</a> · <a role="button" tabindex="0" data-kb data-act="tr-open">Re-translate</a></p>` : ""}
    <h2 class="d-title" id="detailTitle">${esc(shownTitle(cd))}</h2>
    ${subtitle ? `<p class="d-sub">${esc(subtitle)}</p>` : ""}`;
  const facts = `<dl class="facts">
      ${fact("Release", cd.release_date && esc(fmtDate(cd.release_date)))}
      ${fact("Catalogue no.", esc(cd.catalog_no || ""))}
      ${fact("Label", browse("label", cd.label, labelShown(cd)))}
      ${fact("Series", browse("series", seriesFamily(cd), seriesShown(cd)))}
      ${fact("Sub-series", esc((cd.subseries || "").trim()))}
      ${fact("Runtime", runtimeHTML(cd))}
      ${(cd.tag_items || []).length ? "" : fact("Genre", esc((cd.genres || []).join(", ")))}
      ${fact("Based on", [esc(cd.original_work || ""), people(cd.original_author)].filter(Boolean).join(" — "))}
      ${fact("Scenario", people(cd.scenario))}
      ${fact("Illustrator", people(cd.illustrator))}
      ${fact("Dummy-head mic", cd.dummy_head ? "Yes" : "")}
      ${(cd.credits || []).map(c => fact(esc(c.role), staffRole(c.role) ? people(c.name) : esc(c.name))).join("")}
      ${tabs ? "" : `<dt>Notes</dt><dd><textarea class="notes" data-act="notes" aria-label="Notes" rows="1" placeholder="Add a note…">${esc(cd.notes || "")}</textarea></dd>`}
    </dl>
    <p class="d-foot">Added ${esc(fmtDate((cd.added_at || "").slice(0, 10)))} · Updated ${esc(fmtDate((cd.updated_at || "").slice(0, 10)))}</p>`;
  const vas = (cd.voice_actors || []).length ? `<div class="sec">Voice actors</div><div class="vas">${cd.voice_actors.map(v =>
      `<span>${v.character ? `<span class="char">${staffNames(v.character).map(n => charNames({ character: n }).length ? browse("character", charKey(cd, n), n) : esc(n)).join("、")} — </span>` : ""}${browse("voice", v.id, vaShown(v))}${vaOther(v) ? ` <span class="jp">/ ${esc(vaOther(v))}</span>` : ""}${v.credited_as ? ` <span class="jp">(as ${esc(v.credited_as)})</span>` : ""}${v.pen ? ` <span class="jp pen${v.pen.sure ? "" : " unsure"}" title="${esc(penTip(v))}">· ${esc(penOwner(v))}${v.pen.sure ? "" : "?"}</span>` : ""}</span>`).join("")}</div>` : "";
  const trackList = (cd.tracks || []).length ? `<div class="sec">Tracklist</div><ol class="tracks">${cd.tracks.map((t, i) =>
      `<li>${esc(t.title)}${t.from_folder ? ` <span class="pill planned" title="Added from the audio folder — the source page doesn't list it">file</span>` : ""}${t.duration ? ` (${esc(t.duration)})` : ""}${translated && tr.tracks && tr.tracks[i] ? `<span class="tr">${esc(tr.tracks[i])}</span>` : ""}</li>`).join("")}</ol>` : "";
  const bonuses = (cd.bonuses || []).length ? `<div class="sec">Bonuses</div><div class="bonus">${cd.bonuses.map(b =>
      `${b.store ? `<h4>${esc(b.store)}</h4>` : ""}<ul>${(b.items || []).map(i => `<li><label class="m-check"><input type="checkbox" data-obtained data-store="${esc(b.store || "")}" data-item="${esc(i)}" ${obtained.has((b.store || "") + "\u0001" + i) ? "checked" : ""}> <span>${esc(i)}</span> <span class="muted">Obtained</span></label></li>`).join("")}</ul>`).join("")}</div>` : "";
  const story = cd.synopsis ? `<div class="sec">Story</div><p class="prose">${esc(translated && tr.synopsis ? tr.synopsis : cd.synopsis)}</p>` : "";
  const chars = cd.characters && !translated ? `<div class="sec">Characters</div><p class="prose">${esc(cd.characters)}</p>` : "";
  const diff = state.jiten.enabled ? `<div class="sec">Difficulty for you</div><div id="diffBox"></div>` : "";
  const audioSec = `<div class="sec">Audio &amp; transcripts</div><div id="audioBox"></div>`;
  let right;
  if (!tabs) {
    right = `<section class="d-right">${head}${facts}${tagsHTML(cd, "notes")}
      <div class="d-diary" id="dDiary" data-cd="${cd.id}"></div>${seriesGrid(cd)}${vas}${trackList}${bonuses}<div id="miscBox"></div>${story}${chars}${diff}${audioSec}</section>`;
  } else {
    const tab = ["details", "story", "tags", "notes", "more", "misc"].includes(state.detailTab) ? state.detailTab : "details";
    const nTags = (cd.tag_items || []).length;
    const defs = [["details", "Details"], ["story", "Story and cast"], ["tags", `Tags${nTags ? ` (${nTags})` : ""}`], ["notes", "Notes and diary"], ["more", "Tracks and audio"], ["misc", "Extras"]];
    const pane = (k, html) => `<div class="d-pane" data-pane="${k}" role="tabpanel" id="dpane-${k}" aria-labelledby="dtab-${k}" ${k === tab ? "" : "hidden"}>${html}</div>`;
    right = `<section class="d-right">${head}
      <div class="d-tabbar" role="tablist" aria-label="CD details">${defs.map(([k, l]) => `<button role="tab" id="dtab-${k}" aria-controls="dpane-${k}" tabindex="${k === tab ? 0 : -1}" data-act="dtab" data-tab="${k}" data-dtab-btn aria-selected="${k === tab}" class="${k === tab ? "on" : ""}">${l}</button>`).join("")}</div>
      ${pane("details", facts + seriesGrid(cd) + (links.length ? `<div class="d-links">${links.join("")}</div>` : ""))}
      ${pane("story", (story + chars + vas) || `<p class="hint">No story or cast listed yet.</p>`)}
      ${pane("tags", tagsHTML(cd, state.tagPlace))}
      ${pane("notes", `<div class="sec">Notes</div><textarea class="notes" data-act="notes" aria-label="Notes" rows="3" placeholder="Add a note…">${esc(cd.notes || "")}</textarea><div class="d-diary" id="dDiary" data-cd="${cd.id}"></div>`)}
      ${pane("more", trackList + bonuses + diff + audioSec)}
      ${pane("misc", `<div id="miscBox"></div>`)}
    </section>`;
  }
  $("#detail").innerHTML = left + right;
  renderAudioBox();
  renderDiffBox();
  const adding = $("#detail .tag-in");
  if (adding) adding.focus();
}

// the detail's Difficulty section: the CD's numbers and each transcribed track's
const baseName = p => p.split(/[\\/]/).pop();
async function renderDiffBox() {
  const box = $("#diffBox"), cd = current;
  if (!box || !cd) return;
  if (!cd.audio_dir) { box.innerHTML = `<p class="hint">Link the CD's audio folder and transcribe it to see how hard it is for you.</p>`; return; }
  box.innerHTML = `<p class="hint">Loading…</p>`;
  let r = null;
  try { r = (await api(`/api/jiten/cd?id=${cd.id}`)).rating; } catch (e) { box.innerHTML = `<p class="bad">${esc(e.message)}</p>`; return; }
  if (current !== cd) return;
  const btns = `<div class="diff-btns"><button class="btn" data-diff-act="rate">${r ? "Rate again" : "Rate this CD"}</button>
    ${r && r.label ? `<button class="btn" data-diff-act="prestudy">📖 Pre-study…</button>` : ""}</div>`;
  if (!r || !r.label) { box.innerHTML = `<p class="hint">${r ? "No transcribed story tracks yet." : "Not rated yet."} Transcribe the CD, then rate it against your Jiten known words.</p>${btns}`; return; }
  const tracks = Object.entries(r.tracks || {}).sort((a, b) => cmpStr(a[0], b[0]));
  const bar = (n, l) => `<span class="diff-cell"><span class="diff-bar diff-${l}"><i style="width:${n}%"></i></span>${n}%</span>`;
  box.innerHTML = `<p>${diffPill(r)} ${esc(diffStats(r))} <span class="muted">(${r.new_common} common) · ${r.rated} of ${r.total} tracks transcribed</span></p>
    <table class="diff-table"><thead><tr><th>Track</th><th>Words</th><th>Lines</th><th>New</th><th></th></tr></thead><tbody>
    ${tracks.map(([p, t]) => `<tr${t.story ? "" : ` class="muted" title="An extra (cast talk and the like): not counted in the CD's numbers"`}>
      <td>${esc(baseName(p))}</td><td>${t.label ? bar(t.word_cov, t.label) : "–"}</td><td>${t.label ? bar(t.line_comp, t.label) : "–"}</td>
      <td>${t.new}</td><td>${diffPill(t)}</td></tr>`).join("")}</tbody></table>${btns}`;
}
document.addEventListener("click", async e => {
  const b = e.target.closest("[data-diff-act]");
  if (!b || !current) return;
  const cd = current;
  if (b.dataset.diffAct === "prestudy") { closeDetail(); return showView("learning", { tab: "prestudy", cd: cd.id }); }
  try {
    await api("/api/jiten/rate", { method: "POST", body: { ids: [cd.id] } });
    toast("Rating this CD against your Jiten words…");
    const wait = async () => {
      const j = (await api("/api/jiten/settings")).job;
      if (j.state === "running") return setTimeout(wait, 1500);
      if (j.state === "error") toast(j.error, true);
      await loadJiten(); renderDiffBox();
    };
    setTimeout(wait, 1500);
  } catch (err) { toast(err.message, true); }
});

// ------------------------------------------------------------ translate options
function trPanelHtml() {
  const c = trCfg, e = trUi.engines || { web: [], presets: [] };
  const kind = (k, title, hint) => `<label class="tr-kind ${c.kind === k ? "on" : ""}">
      <input type="radio" name="trkind" value="${k}" data-tr="kind" ${c.kind === k ? "checked" : ""}><b>${title}</b><small>${hint}</small></label>`;
  const opts = (list, val) => list.map(o => `<option value="${esc(o.key)}" ${o.key === val ? "selected" : ""}>${esc(o.name)}</option>`).join("");
  return `
  <div class="tr-kinds">
    ${kind("web", "Web translation", "Google, MyMemory or DeepL — needs internet")}
    ${kind("llm", "Local LLM", "LM Studio, Ollama… — runs on your PC")}
  </div>
  ${c.kind === "web" ? `
  <div class="tr-row">
    <label class="field"><span>Service</span><select data-tr="web">${opts(e.web, c.web)}</select></label>
    ${c.web === "deepl" ? `<label class="field grow"><span>DeepL API key <a href="https://www.deepl.com/pro-api" target="_blank" rel="noopener noreferrer">get a free key ↗</a></span>
      <input type="password" data-tr="deepl_key" value="${esc(c.deepl_key)}" placeholder="xxxxxxxx-xxxx-…:fx" autocomplete="off"></label>` : ""}
  </div>` : `
  <div class="tr-row">
    <label class="field"><span>Server</span><select data-tr="preset">${opts(e.presets, c.preset)}<option value="custom" ${e.presets.some(p => p.key === c.preset) ? "" : "selected"}>Other…</option></select></label>
    <label class="field grow"><span>Address</span><input data-tr="base_url" value="${esc(c.base_url)}" spellcheck="false"></label>
  </div>
  <div class="tr-models">${trModelsHtml()}</div>`}
  <div class="tr-actions">
    <button class="btn primary" data-act="tr-run" ${trUi.busy ? "disabled" : ""}>${trUi.busy ? "Translating…" : "Translate"}</button>
    <button class="btn ghost" data-act="tr-close">Cancel</button>
    ${trUi.busy && c.kind === "llm" ? `<span class="hint">A local model can take a minute or two.</span>` : ""}
  </div>`;
}
function trModelsHtml() {
  const list = trUi.models;
  const options = list === null ? `<option>Looking for models…</option>`
    : !list.length ? `<option value="">No models found</option>`
    : list.map(m => `<option value="${esc(m)}" ${m === trCfg.model ? "selected" : ""}>${esc(m)}</option>`).join("");
  return `<div class="tr-row">
    <label class="field grow"><span>Model</span><select data-tr="model" ${list && list.length ? "" : "disabled"}>${options}</select></label>
    <button class="btn ghost" data-act="tr-models">↻ Refresh</button>
  </div>
  ${trUi.modelsErr ? `<p class="tr-err">${esc(trUi.modelsErr)} Start the server (in LM Studio: Developer → Start Server) and press Refresh.</p>` : ""}`;
}
const saveTr = () => store.set("translate", trCfg);
function redrawTr() { const p = $("#detail .tr-panel"); if (p) p.innerHTML = trPanelHtml(); }
async function loadModels(force = false) {
  if (trCfg.kind !== "llm" || (!force && trUi.models && trUi.modelsFor === trCfg.base_url)) return;
  const url = trUi.modelsFor = trCfg.base_url;
  trUi.models = null; trUi.modelsErr = "";
  const box = () => $("#detail .tr-models");
  if (box()) box().innerHTML = trModelsHtml();
  let models = [], err = "", suggested = "";
  try {
    const r = await api(`/api/translate/models?url=${encodeURIComponent(url)}`, { timeout: 15000 });
    models = r.models || []; suggested = r.suggested || "";
  }
  catch (e) { err = e.message; }
  if (trUi.modelsFor !== url) return;   // the address changed while we were asking
  trUi.models = models; trUi.modelsErr = err;
  // no model remembered yet, or the remembered one is gone: start on the one best at subtitles
  if (models.length && !models.includes(trCfg.model)) { trCfg.model = suggested || models[0]; saveTr(); }
  if (box()) box().innerHTML = trModelsHtml();
}
async function openTr() {
  trUi.open = true; renderDetail();
  if (!trUi.engines) {
    try { trUi.engines = await api("/api/translate/engines"); }
    catch { trUi.engines = { web: [{ key: "auto", name: "Auto" }], presets: [] }; }
    redrawTr();
  }
  loadModels();
}
async function runTr() {
  const c = trCfg;
  if (c.kind === "llm" && (!c.model || (trUi.models && !trUi.models.includes(c.model)))) return toast("Pick a model first — start your LLM server and press Refresh.", true);
  const body = c.kind === "web" ? { engine: c.web, api_key: c.web === "deepl" ? c.deepl_key : undefined }
    : { engine: "llm", base_url: c.base_url, model: c.model };
  body.force = true;
  const id = current.id;
  trUi.busy = true; redrawTr();
  try {
    const cd = await api(`/api/cds/${id}/translate`, { method: "POST", body, timeout: 900000 });
    patchLocal(cd);
    if (current && current.id === id) { current = cd; mode = "translate"; trUi.open = false; }
  } catch (e) { toast(e.message, true); }
  finally { trUi.busy = false; if (current && current.id === id) renderDetail(); }
}

// ------------------------------------------------------------ audio folder (drawer)
// Playing and transcribing live in the Player / Transcription tabs (audio.js).
// The drawer only links a CD to its audio folder and jumps to those tabs.
state.overview = {};     // cd id -> { tracks, done, missing, error }
async function refreshOverview() {
  state.overview = (await api("/api/transcription/overview", { timeout: 120000 })).cds;
  document.dispatchEvent(new CustomEvent("otome:overview"));
  if (state.f && state.f.tr && typeof renderList === "function") renderList();
  if (current) renderAudioBox();
  return state.overview;
}
async function loadOverview() {
  try { return await refreshOverview(); }
  catch { /* folders on a drive that's offline; the tabs report it themselves */ }
}
const ARCHIVE_RE = /\.(zip|7z|rar|cbz|cb7|cbr|tar|gz|tgz)$/i;
async function linkFolder(cdId, dir, password) {
  if (dir && ARCHIVE_RE.test(dir) && !password) toast("Unpacking the archive… this can take a minute for big files.");
  let cd;
  try {
    cd = await api(`/api/cds/${cdId}/audio`, { method: "POST", body: { audio_dir: dir, password }, timeout: 1800000 });
  } catch (err) {
    if (/password/i.test(err.message) && !password) {
      const pw = await askText("This archive is password-protected\nType its password to unpack it.", "", { yes: "Unpack", password: true });
      if (pw) return linkFolder(cdId, dir, pw);
    }
    throw err;
  }
  patchLocal(cd);
  if (current && current.id === cd.id) { current = cd; renderDetail(); }
  loadOverview();
  return cd;
}
async function pickAndLink(cd, btn, archive = false) {
  const label = btn && btn.textContent;
  if (btn) { btn.disabled = true; btn.textContent = "Choose in the window that opened…"; }
  try {
    const r = await api("/api/pick-folder", { method: "POST", body: { initial: cd.audio_dir, archive }, timeout: 600000 });
    if (r.path) return await linkFolder(cd.id, r.path);
  } catch (err) { toast(err.message, true); }
  finally { if (btn) { btn.disabled = false; btn.textContent = label; } }
  return null;
}
function renderAudioBox() {
  const box = $("#audioBox");
  if (!box || !current) return;
  const folder = current.audio_dir, ov = state.overview[current.id];
  const pasteForm = `<form class="a-paste" data-aact-form="paste"><input name="dir" aria-label="Folder or archive path" placeholder="…or paste a folder or archive path, e.g. D:\\Drama CDs\\Honey jam 04">
      <button class="btn ghost">Link</button></form>`;
  if (!folder) {
    box.innerHTML = `<p class="hint" style="margin:0 0 10px">Link the folder (or a .zip / .7z / .rar archive) with this CD's audio files to play and transcribe them.</p>
      <button class="btn" data-aact="pick">Choose folder…</button> <button class="btn" data-aact="pickzip">Choose archive…</button>${pasteForm}`;
    return;
  }
  const sum = !ov ? "Scanning folder…" : ov.error ? `<span class="err-text">${esc(ov.error)}</span>` :
    `${ov.tracks} track${ov.tracks === 1 ? "" : "s"} · ${ov.done} with transcripts${ov.missing ? ` · ${ov.missing} without` : ""}`;
  box.innerHTML = `<div class="a-folder own-line"><span class="a-path" title="${esc(folder)}">${ARCHIVE_RE.test(folder) ? "🗜" : "📁"} ${esc(folder)}</span>
      <span class="a-btns"><button class="btn" data-aact="open">Open containing folder</button><button class="btn" data-aact="pick">Change folder…</button><button class="btn" data-aact="pickzip">Choose archive…</button><button class="btn ghost" data-aact="unlink">Unlink</button></span></div>
    <p class="hint">${sum}</p>
    <div class="a-go"><button class="btn primary" data-aact="play" ${ov && ov.error ? "disabled" : ""}>▶ Play in Player</button>
      <button class="btn" data-aact="transcribe" ${ov && ov.error ? "disabled" : ""}>Transcribe…</button></div>${pasteForm}`;
}
// "Rescan folder for files": pick up audio files added to the folder since the import, and the tracks a
// source page lists that the stored tracklist lacks. Never removes or reorders anything.
async function rescanFolder(btn) {
  if (!current) return;
  const label = btn && btn.textContent;
  if (btn) { btn.disabled = true; btn.textContent = "Scanning…"; }
  toast(ARCHIVE_RE.test(current.audio_dir || "") ? "Unpacking the archive and scanning the folder…" : "Scanning the folder…");
  try {
    const r = await api(`/api/cds/${current.id}/rescan`, { method: "POST", body: {}, timeout: 300000 });
    patchLocal(r.cd);
    if (current && current.id === r.cd.id) current = r.cd;
    renderDetail();
    const bits = [];
    if (r.added_files) bits.push(`${r.added_files} file${r.added_files === 1 ? "" : "s"}`);
    if (r.added_page) bits.push(`${r.added_page} from ${sourceName(r.cd.source) || "the source page"}`);
    let msg = bits.length ? `Added to the tracklist: ${bits.join(" · ")}`
      : r.files ? `Nothing new — all ${r.files} file${r.files === 1 ? " was" : "s were"} already listed`
      : "No audio files found in that folder";
    if (r.page_error) msg += " (the source page couldn't be read, so only the folder was checked)";
    toast(msg);
  } catch (e) { toast(e.message, true); }
  finally { if (btn) { btn.disabled = false; btn.textContent = label; } }
}
document.addEventListener("click", e => {
  for (const d of $$("details.d-menu[open], details.sel-more[open]")) if (!d.contains(e.target) || e.target.closest(".tx-menu-pop button")) d.open = false;
});
$("#detail").addEventListener("click", async e => {
  const b = e.target.closest("[data-aact]");
  if (!b || !current) return;
  e.preventDefault();
  switch (b.dataset.aact) {
    case "open": return void api(`/api/cds/${current.id}/open-audio-folder`, { method: "POST", body: {} }).catch(err => toast(err.message, true));
    case "pick": return void pickAndLink(current, b);
    case "pickzip": return void pickAndLink(current, b, true);
    case "unlink": if (await ask("Unlink this folder? No audio files or transcripts are deleted.", "Unlink")) linkFolder(current.id, null).catch(err => toast(err.message, true)); return;
    case "play": { const id = current.id; closeDetail(); return showView("player", { cd: id }); }
    case "transcribe": { const id = current.id; closeDetail(); return showView("transcribe", { cd: id }); }
  }
});
$("#detail").addEventListener("submit", e => {
  const f = e.target.closest("[data-aact-form=paste]");
  if (!f) return;
  e.preventDefault();
  const dir = f.dir.value.trim();
  if (dir) linkFolder(current.id, dir).catch(err => toast(err.message, true));
});

// header badge while any CD is being transcribed
let whisperPillTimer = null;
async function pollWhisperPill() {
  clearTimeout(whisperPillTimer);
  try {
    const { job } = await api("/api/whisper", { timeout: 60000 });
    const pill = $("#whisperPill");
    const live = job && (job.state === "running" || job.state === "queued");
    pill.hidden = !live;
    if (live) {
      pill.textContent = `Transcribing ${job.done}/${job.total}`;
      pill.title = job.title; pill.dataset.cd = job.cd_id;
      whisperPillTimer = setTimeout(pollWhisperPill, 4000);
    }
  } catch { /* app not reachable; the next action retries */ }
}
$("#whisperPill").addEventListener("click", e => showView("transcribe", { cd: +e.currentTarget.dataset.cd }));

async function savePatch(patch) {
  try {
    const cd = await api(`/api/cds/${current.id}`, { method: "PATCH", body: patch });
    current = cd; patchLocal(cd); renderDetail();
  } catch (e) { toast(e.message, true); }
}

function readFile(file) {
  return new Promise((res, rej) => { const r = new FileReader(); r.onload = () => res(r.result); r.onerror = rej; r.readAsDataURL(file); });
}

$("#detail").addEventListener("click", async e => {
  const t = e.target.closest("[data-act],[data-mode],[data-fmt],[data-star],[data-browse],[data-tagid],[data-only]");
  if (!t || !current) return;
  if (t.dataset.tagid || t.dataset.only) {
    if (t.dataset.only) state.f[t.dataset.only] = t.dataset.val; else state.f.tag = +t.dataset.tagid;
    saveFilters(); closeDetail(); setHash(viewHash); renderFacets(); renderList(); return;
  }
  if (t.dataset.browse) {
    const { browse: kind, val } = t.dataset;
    return showView("voices", kind === "voice" ? { cd: +val } : { path: `${kind}/${encodeURIComponent(val)}` });
  }
  if (t.dataset.fmt) {
    const f = new Set(current.formats || []);
    f.has(t.dataset.fmt) ? f.delete(t.dataset.fmt) : f.add(t.dataset.fmt);
    const patch = { formats: [...f] };
    if (f.size && !current.owned) patch.owned = true;
    return savePatch(patch);
  }
  if (t.dataset.star) {
    const n = +t.dataset.star;
    return savePatch({ rating: n === current.rating ? 0 : n });
  }
  if (t.dataset.mode) {
    // no saved translation yet: ask how to translate first
    if (t.dataset.mode === "translate" && !Object.keys(current.translations || {}).length) return openTr();
    mode = t.dataset.mode;
    return renderDetail();
  }
  switch (t.dataset.act) {
    case "tag-lang": state.tagLang = t.dataset.lang; store.set("otome.tagLang", state.tagLang); renderDetail(); return renderFacets();
    case "tag-place":
      state.tagPlace = TAG_PLACES[(TAG_PLACES.indexOf(state.tagPlace) + 1) % TAG_PLACES.length];
      store.set("otome.tagPlace", state.tagPlace); return renderDetail();
    case "tag-adding": state.tagAdding = true; return renderDetail();
    case "tag-del": return savePatch({ tags: (current.tags || []).filter(n => n !== t.dataset.name) });
    case "tag-unsuggest":
      try {
        const cd = await api(`/api/cds/${current.id}/tags/unsuggest`, { method: "POST", body: { tag_id: +t.dataset.id } });
        current = cd; patchLocal(cd); renderDetail();
      } catch (err) { toast(err.message, true); }
      return;
    case "tag-suggest": return tagSug.busy ? undefined : runTagSuggest();
    case "sug-accept": case "sug-reject": {
      const it = tagSug.items.find(x => x.id === t.dataset.id);
      if (!it) return;
      return t.dataset.act === "sug-accept" ? sugApply([it], []) : sugApply([], [it]);
    }
    case "sug-accept-genres": return sugApply(tagSug.items.filter(it => it.type === "genre"), []);
    case "sug-reject-all": return sugApply([], tagSug.items);
    case "sug-close": tagSug.cdId = null; return renderDetail();
    case "tr-open": return trUi.open && !trUi.busy ? (trUi.open = false, renderDetail()) : openTr();
    case "tr-close": trUi.open = false; return renderDetail();
    case "tr-models": return loadModels(true);
    case "tr-run": return trUi.busy ? undefined : runTr();
    case "close": return leaveDetail();
    case "tags-more": state.tagsAll = !state.tagsAll; return renderDetail();
    case "dtab":
      state.detailTab = t.dataset.tab;
      $$("#detail [data-dtab-btn]").forEach(x => { const on = x.dataset.tab === state.detailTab; x.classList.toggle("on", on); x.setAttribute("aria-selected", on); x.tabIndex = on ? 0 : -1; });
      $$("#detail [data-pane]").forEach(x => { x.hidden = x.dataset.pane !== state.detailTab; });
      return;
    case "wish": return toggleWish(current.id);
    case "delete":
      return openDel([current.id], `“${current.title}” will be deleted from your library, with its rating and notes.`);
    case "edit": { const cd = current; leaveDetail(); openAdd("manual", cd); return; }
    case "suggest": return openSuggest(current);
    case "cover-find": return openCoverFind(current);
    case "zip-export": return window.OtomeZip.open(current);
    case "open-folder":
      try { await api(`/api/cds/${current.id}/open-folder`, { method: "POST", body: {} }); }
      catch (err) { toast(err.message, true); }
      return;
    case "check": {
      const cd = current; leaveDetail(); openAdd("link");
      $("#linkQ").value = cd.source_url;
      return runLink(cd.source_url);
    }
    case "rescan": return rescanFolder(t);
  }
});
// text boxes save as you type, without redrawing (a redraw would swallow a click on Translate)
$("#detail").addEventListener("input", e => {
  const k = e.target.dataset.tr;
  if (k === "deepl_key" || k === "base_url") { trCfg[k] = e.target.value.trim(); saveTr(); }
});
$("#detail").addEventListener("keydown", e => {
  const tab = e.target.closest("[data-dtab-btn]");
  if (tab && ["ArrowLeft", "ArrowRight", "Home", "End"].includes(e.key)) {
    const all = $$("#detail [data-dtab-btn]"), i = all.indexOf(tab);
    const to = all[e.key === "Home" ? 0 : e.key === "End" ? all.length - 1 : (i + (e.key === "ArrowRight" ? 1 : all.length - 1)) % all.length];
    e.preventDefault(); to.click(); to.focus();
  }
  if (e.key === "Escape" && e.target.classList.contains("tag-in")) { e.stopPropagation(); state.tagAdding = false; renderDetail(); }
});
$("#detail").addEventListener("change", async e => {
  const t = e.target;
  if (t.matches("[data-obtained]")) {
    const key = t.dataset.store + "\u0001" + t.dataset.item;
    try {
      await api("/api/tokuten/obtained", { method: "POST", body: { cd_id: current.id, store: t.dataset.store, item: t.dataset.item, obtained: t.checked } });
      t.checked ? obtained.add(key) : obtained.delete(key);
    } catch (err) { t.checked = !t.checked; toast(err.message, true); }
    return;
  }
  if (t.dataset.tr) {
    const k = t.dataset.tr, presets = (trUi.engines || {}).presets || [];
    trCfg[k] = t.value.trim();
    if (k === "preset") { const p = presets.find(p => p.key === t.value); if (p) trCfg.base_url = p.url; }
    if (k === "base_url") {
      trCfg.preset = (presets.find(p => p.url === trCfg.base_url) || { key: "custom" }).key;
      const sel = $("#detail [data-tr=preset]"); if (sel) sel.value = trCfg.preset;
    }
    saveTr();
    if (k === "kind" || k === "web" || k === "preset") redrawTr();
    if (k === "kind" || k === "preset" || k === "base_url") loadModels();
    return;
  }
  if (t.dataset.act === "owned") return savePatch({ owned: t.checked });
  if (t.dataset.act === "listen") return setListen([current.id], t.value);
  if (t.dataset.act === "notes") return savePatch({ notes: t.value });
  if (t.dataset.act === "tag-add") {
    const name = t.value.trim();
    if (!name) return;
    const have = (current.tag_items || []).some(x => [x.name, x.name_jp, x.name_en].some(n => (n || "").toLowerCase() === name.toLowerCase()));
    if (have) { t.value = ""; return toast("This CD already has that tag"); }
    return savePatch({ tags: [...(current.tags || []), name] });   // stays open for the next one
  }
  if (t.dataset.act === "cover" && t.files[0]) {
    try {
      const cd = await api(`/api/cds/${current.id}/cover`, { method: "POST", body: { cover_data: await readFile(t.files[0]) } });
      current = cd; patchLocal(cd); renderDetail();
    } catch (err) { toast(err.message, true); }
  }
});
$("#detailOv").addEventListener("mousedown", e => { if (e.target.id === "detailOv") leaveDetail(); });

// ------------------------------------------------------------ find cover online
// Search shops (Amazon JP, BOOKOFF, Suruga-ya, SKITDOLCE) and Yahoo! JAPAN images,
// let the user pick one, then the server downloads it.
const coverFind = { cd: null, q: "", page: 0, results: [], pick: -1, busy: false, done: false };
function openCoverFind(cd) {
  Object.assign(coverFind, { cd, results: [], pick: -1 });
  $("#coverQ").value = cd.title_jp || cd.title || "";   // Japanese titles find the shop listings
  $("#coverSrc").value = store.get("coverSrc", "all");
  $("#coverPick").innerHTML = ""; $("#coverOut").innerHTML = "";
  $("#coverOv").hidden = false;
  runCoverFind();
}
function closeCoverFind() { $("#coverOv").hidden = true; }
async function runCoverFind(more = false) {
  if (coverFind.busy) return;
  const q = $("#coverQ").value.trim();
  if (!q) return;
  if (!more) {
    Object.assign(coverFind, { q, src: $("#coverSrc").value, page: 0, results: [], pick: -1, done: false });
    renderCoverPick();
    $("#coverOut").innerHTML = `<p class="hint">Searching…</p>`;
  }
  coverFind.busy = true;
  try {
    const res = await api(`/api/cover-search?q=${encodeURIComponent(coverFind.q)}&source=${coverFind.src}&page=${coverFind.page + 1}`, { timeout: 60000 });
    if (res.errors.length) toast(`No answer from ${sourceErrors(res.errors)}`, true);   // one shop failing doesn't stop the rest
    const seen = new Set(coverFind.results.map(r => r.image));
    const fresh = res.results.filter(r => !seen.has(r.image));
    coverFind.results.push(...fresh);
    coverFind.page++;
    coverFind.done = !fresh.length;
  } catch (err) { toast(err.message, true); }
  coverFind.busy = false;
  renderCoverOut();
}
const cvImg = (src, fallback) => `<img src="${esc(safeUrl(src))}" alt="" referrerpolicy="no-referrer" data-fallback="${esc(safeUrl(fallback || ""))}">`;
function renderCoverOut() {
  const rs = coverFind.results;
  $("#coverOut").innerHTML = !rs.length ? `<p class="hint">No images found. Try a shorter title, the series name plus volume, or the catalogue number.</p>` :
    `<div class="cv-grid">${rs.map((r, i) => `<button class="cv-tile ${i === coverFind.pick ? "on" : ""}" data-pick="${i}" title="${esc(r.title)}">
      ${cvImg(r.thumb, r.image)}<span class="cv-site">${esc(r.site)}</span>${r.width ? `<span class="cv-dim">${r.width}×${r.height}</span>` : ""}</button>`).join("")}</div>
    ${coverFind.done ? "" : `<div class="cv-more"><button class="btn ghost" data-act="cv-more">More results</button></div>`}`;
}
function renderCoverPick() {
  const r = coverFind.results[coverFind.pick];
  $("#coverPick").innerHTML = !r ? "" : `<div class="cv-pick">
    ${cvImg(r.image, r.thumb)}
    <div class="cv-info">
      <b>${esc(r.title)}</b>
      <span class="muted">${esc(r.site)}${r.width ? ` · ${r.width}×${r.height}` : ""}</span>
      ${safeUrl(r.page) ? `<a href="${esc(safeUrl(r.page))}" target="_blank" rel="noopener noreferrer">Open the page to check ↗</a>` : ""}
      <button class="btn primary" data-act="cv-use">Use this cover</button>
    </div></div>`;
}
// an image that won't load tries its other size once, then its tile is hidden
$("#coverOv").addEventListener("error", e => {
  const img = e.target;
  if (img.tagName !== "IMG") return;
  if (img.dataset.fallback) { img.src = img.dataset.fallback; img.dataset.fallback = ""; }
  else { const tile = img.closest(".cv-tile"); if (tile) tile.hidden = true; }
}, true);
$("#coverForm").addEventListener("submit", e => { e.preventDefault(); runCoverFind(); });
$("#coverSrc").addEventListener("change", e => { store.set("coverSrc", e.target.value); runCoverFind(); });
$("#coverOv").addEventListener("mousedown", e => { if (e.target.id === "coverOv") closeCoverFind(); });
$("#coverOv").addEventListener("click", async e => {
  if (e.target.closest("[data-close]")) return closeCoverFind();
  const tile = e.target.closest("[data-pick]");
  if (tile) {
    coverFind.pick = +tile.dataset.pick;
    $$(".cv-tile", $("#coverOut")).forEach(t => t.classList.toggle("on", t === tile));
    renderCoverPick();
    $("#coverOv .mbody").scrollTo({ top: 0, behavior: smooth() });
    return;
  }
  const btn = e.target.closest("[data-act]");
  if (!btn) return;
  if (btn.dataset.act === "cv-more") { btn.disabled = true; btn.textContent = "Loading…"; return runCoverFind(true); }
  if (btn.dataset.act === "cv-use") {
    const r = coverFind.results[coverFind.pick];
    btn.disabled = true; btn.textContent = "Saving…";
    try {
      const cd = await api(`/api/cds/${coverFind.cd.id}/cover`, { method: "POST", body: { cover_url: r.image, cover_alt: r.thumb } });
      patchLocal(cd);
      if (current && current.id === cd.id) { current = cd; renderDetail(); }
      renderList();
      closeCoverFind(); toast("Cover saved");
    } catch (err) { toast(err.message, true); btn.disabled = false; btn.textContent = "Use this cover"; }
  }
});

// ------------------------------------------------------------ add modal
function openAdd(tab = "series", editCd = null) {
  $("#addOv").hidden = false;
  document.body.style.overflow = "hidden";
  buildManual(editCd);
  switchTab(tab);
  if (tab === "series") setTimeout(() => $("#seriesQ").focus(), 30);
}
function closeAdd() { $("#addOv").hidden = true; document.body.style.overflow = ""; }
// Esc, ✕, Cancel and a click outside go through here: with something typed in the form, ask before losing it
let manualStart = "", discard = null;
const manualState = () => JSON.stringify([...new FormData($("#manualForm"))].map(([k, v]) => [k, v instanceof File ? v.name : v]));
const manualDirty = () => !$("#addOv").hidden && manualState() !== manualStart;
function leaveAdd(then = null) {
  const id = +$("#manualForm").dataset.edit;
  if ($("#manualForm button[type=submit]")?.disabled) return toast("One moment, it's being saved.");      // too late to discard
  if (!then && id) then = () => openDetail(id);          // editing was opened from the CD's page, so go back to it
  if (!manualDirty()) { closeAdd(); then?.(); return; }
  askDiscard($("#manualForm").dataset.edit ? "Your changes to this CD haven't been saved." : "This CD hasn't been added to your library yet.",
    () => { closeAdd(); then?.(); },
    () => { switchTab("manual"); $("#manualForm").elements.title.focus(); });
}
// the question itself, shared by the Add/Edit form and the bulk edit
function askDiscard(info, yes, no) {
  discard = { yes, no };
  $("#discardInfo").textContent = info;
  $("#discardOv").hidden = false;
  $('#discardOv [data-discard="no"]').focus();
}
function closeDiscard() { const d = discard; $("#discardOv").hidden = true; discard = null; return d; }
function keepEditing() { closeDiscard()?.no(); }
$("#discardOv").addEventListener("click", e => {
  const ans = e.target.closest("[data-discard]")?.dataset.discard;
  if (ans === "no" || e.target.id === "discardOv") return keepEditing();
  if (ans !== "yes") return;
  closeDiscard()?.yes();
});
window.addEventListener("beforeunload", e => { if (manualDirty() || bulkDirty()) e.preventDefault(); });
function switchTab(tab) {
  $$(".tabs button").forEach(b => b.classList.toggle("on", b.dataset.tab === tab));
  $$("[data-pane]").forEach(p => p.hidden = p.dataset.pane !== tab);
  const editing = tab === "manual" && !!$("#manualForm").dataset.edit;
  $("#addOv .tabs").hidden = editing;          // one CD is being changed; the ways of adding don't belong here
  $("#addTitle").textContent = editing ? "Edit CD" : "Add CDs";
  // Main Collection and the duplicate scan belong to adding; Search for metadata only makes sense for one CD being edited
  $("#addTools").hidden = editing; $("#editTools").hidden = !editing;
}
$("#metaSearchBtn").addEventListener("click", () => {
  const id = +$("#manualForm").dataset.edit;
  if (id) leaveAdd(() => openMeta([id]));
});
$(".tabs").addEventListener("click", e => { const b = e.target.closest("button"); if (b) switchTab(b.dataset.tab); });
$("#addOv").addEventListener("mousedown", e => { if (e.target.id === "addOv") leaveAdd(); });
$("#addOv").addEventListener("click", e => { if (e.target.closest("[data-close]")) leaveAdd(); });

function renderSourcesSelect() {
  $("#srcSel").innerHTML = `<option value="all">All sources</option>` + state.sources.map(s =>
    `<option value="${esc(s.key)}" ${s.status !== "ready" ? "disabled" : ""}>${esc(s.name)}${s.status !== "ready" ? " (soon)" : ""}</option>`).join("");
  $("#sourcesOut").innerHTML = `<table class="src-table"><thead><tr><th>Source</th><th>Status</th><th>Imports</th><th>Notes</th></tr></thead><tbody>
    ${state.sources.map(s => `<tr><td><a href="${esc(s.homepage)}" target="_blank" rel="noopener">${esc(s.name)}</a></td>
      <td><span class="pill ${s.status}">${s.status === "ready" ? "Connected" : "Planned"}</span></td>
      <td>${s.supports.map(x => ({ series: "Series", url: "Links", search: "Search", catalog: "Local catalog" }[x])).filter(Boolean).join(", ") || "—"}</td>
      <td class="muted">${esc(s.description)}</td></tr>`).join("")}</tbody></table>
    <p><button class="btn" data-check>Test connections</button></p><p class="hint" id="checkMsg"></p>
    <p class="hint">Local catalogs and optional tools (FFmpeg …) are under <button class="link-btn inline" data-goto-tools>Maintenance → Tools &amp; catalogs</button>.</p>
    <p class="hint">Every import is compared with your library first: matching CDs (same source entry, catalogue number or title) are shown as “In library” or “Updates available”, and your ownership, ratings and notes are never overwritten.</p>`;
}

// --- optional tools (FFmpeg, …): status and an installer you run yourself
async function renderTools() {
  const box = $("#toolsBox");
  if (!box) return;
  let r;
  try { r = await api("/api/tools"); } catch { return; }
  box.innerHTML = `<h3 class="tools-h">Optional tools</h3>
    <p class="hint">Not needed for anything else — each one adds a feature when it's installed.</p>
    <table class="src-table"><tbody>${r.tools.map(t => `<tr><td><b>${esc(t.name)}</b></td>
      <td><span class="pill ${t.installed ? "ready" : "planned"}">${t.installed ? "Installed" : "Not installed"}</span></td>
      <td class="muted">${esc(t.used_for)}${t.installed ? `<br><small>${esc(t.path)}</small>` : ""}</td>
      <td>${t.installed ? "" : t.can_install ? `<button class="btn" data-tool="${esc(t.key)}">Install…</button>` : ""}</td></tr>`).join("")}</tbody></table>
    <p class="hint">Install… opens <b>install_tools.bat</b> in its own window: it asks before installing (with winget) and shows everything it does. Restart the app afterwards. You can also run install_tools.bat from the app folder at any time.</p>`;
}
$("#maintOut").addEventListener("click", async e => {
  const b = e.target.closest("[data-tool]");
  if (!b) return;
  try { await api("/api/tools/install", { method: "POST", body: { key: b.dataset.tool } }); toast("The installer opened in its own window."); }
  catch (err) { toast(err.message, true); }
});

// --- Dictionaries & mining (audio/dictionary.py): optional installs for the Player's word picker → Anki
let dictTimer = 0;
async function renderDicts() {
  const box = $("#dictBox");
  if (!box) return;
  let r;
  clearTimeout(dictTimer);
  try { r = await api("/api/dict/status"); } catch { dictTimer = setTimeout(renderDicts, 3000); return; }
  const busy = r.packs.some(p => p.job && p.job.state === "running");
  box.innerHTML = `<h3 class="tools-h">Dictionaries &amp; mining</h3>
    <p class="hint">For the word picker: hold a subtitle line, pick a word, and it becomes an Anki card (with the line's
      audio and the CD cover). Each is optional; Jitendex is the one that makes cards possible.</p>
    <table class="src-table"><tbody>${r.packs.map(p => {
      const j = p.job, running = j && j.state === "running";
      const state = running ? `<span class="pill planned">${esc(j.step)}</span>`
        : p.installed ? `<span class="pill ready">Installed</span>` : `<span class="pill planned">Not installed</span>`;
      const detail = p.installed && p.count ? `<br><small>${esc(p.title || "")}${p.revision ? ` · ${esc(p.revision)}` : ""} · ${p.count.toLocaleString("en-US")} entries</small>` : "";
      const err = j && j.state === "error" ? `<br><span class="bad">${esc(j.error)}</span>` : "";
      const btn = running ? "" : !p.installed ? `<button class="btn" data-dict-install="${esc(p.key)}">Install (${esc(p.size)})</button>`
        : p.key !== "splitter" ? `<button class="btn" data-dict-install="${esc(p.key)}" title="Download the latest version">Update</button>
            <button class="link-btn" data-dict-remove="${esc(p.key)}">Remove</button>` : "";
      return `<tr><td><b>${esc(p.name)}</b><br><a class="muted" href="${esc(p.home)}" target="_blank" rel="noopener"><small>source</small></a></td>
        <td>${state}${running && j.pct ? `<div class="tx-prog"><div style="width:${j.pct}%"></div></div>` : ""}</td>
        <td class="muted">${esc(p.about)}${detail}${err}</td><td>${btn}</td></tr>`;
    }).join("")}</tbody></table>
    <p class="hint">The dictionaries are kept in <b>data\\dictionaries</b> (about 270 MB once installed). Anki needs the
      AnkiConnect add-on; the deck, note type and fields are set in <b>Anki mining</b> above.</p>`;
  clearTimeout(dictTimer);
  if (busy) dictTimer = setTimeout(renderDicts, 1000);
}
document.addEventListener("click", e => {
  if (!e.target.closest("[data-learning-setup]")) return;
  e.preventDefault(); showView("learning", { tab: "setup" });
});
document.addEventListener("click", async e => {
  const inst = e.target.closest("[data-dict-install]"), rem = e.target.closest("[data-dict-remove]");
  if (!inst && !rem) return;
  try {
    if (inst) await api("/api/dict/install", { method: "POST", body: { pack: inst.dataset.dictInstall } });
    else {
      if (!await ask("Remove this dictionary? You can install it again at any time.", "Remove", true)) return;
      await api("/api/dict/remove", { method: "POST", body: { pack: rem.dataset.dictRemove } });
    }
  } catch (err) { toast(err.message, true); }
  renderDicts();
});

// --- "working…" message with a running seconds counter
function busy(out, text) {
  const started = Date.now();
  out.innerHTML = `<div class="loading">${text} <span class="secs"></span></div>`;
  const tick = setInterval(() => {
    const el = $(".secs", out);
    if (!el) return clearInterval(tick);
    const s = Math.round((Date.now() - started) / 1000);
    if (s >= 3) el.textContent = `(${s} s)`;
  }, 1000);
}

$("#sourcesOut").addEventListener("click", async e => {
  if (e.target.closest("[data-goto-tools]")) return leaveAdd(openTools);
  if (e.target.closest("[data-check]")) {
    const msg = $("#checkMsg");
    msg.textContent = "Checking each site…";
    try {
      const { checks } = await api("/api/sources/check", { timeout: 60000 });
      msg.innerHTML = checks.map(c => `<span style="color:${c.ok ? "var(--green)" : "var(--bad)"}">${c.ok ? "✓" : "✕"} ${esc(sourceName(c.key))}</span>
        <span class="muted">${c.ok ? `${(c.ms / 1000).toFixed(1)} s` : esc(c.message)}</span>`).join("<br>");
    } catch (err) { msg.textContent = err.message; }
    return;
  }
});

// --- local catalogs (scraped once, searched offline)
let catTimer = null;
function renderCatalogs(data) {
  const box = $("#catalogBox");
  const job = data.job;
  const running = job && job.state === "running";
  const pill = $("#catalogPill");
  pill.hidden = !running;
  if (running) pill.textContent = `Building catalog ${job.total ? `${job.done}/${job.total}` : "…"}`;
  if (!box) return;
  box.innerHTML = `<div class="crawl-h" style="margin-top:18px"><b>Local catalogs</b>${running ? "" :
      `<button class="btn primary" data-cat-build="all">Build all catalogs</button>`}</div>
    <p class="hint">Each site is read once and saved on your PC, so searches and imports from it are instant afterwards. Covers are only downloaded when you import.</p>` +
    data.catalogs.map(c => {
    const s = c.summary;
    const mine = job && job.source === c.source ? job : null;
    const queued = running && (job.queue || []).includes(c.source) && job.source !== c.source;
    const status = s ? `${s.records.toLocaleString("en-US")} CDs · ${s.series} series · ${s.with_cover.toLocaleString("en-US")} with covers` +
      `${s.with_details ? ` · ${s.with_details.toLocaleString("en-US")} with cast details` : ""} · ${s.complete ? "complete" : "partial"}, saved ${fmtDate((s.built || "").slice(0, 10))}`
      : "Not built yet. Building reads the whole site once (it can take a while); after that, searching and importing are instant.";
    const tags = s && s.tags ? Object.entries(s.tags).map(([t, n]) => `${esc(t)} ${n.toLocaleString("en-US")}`).join(" · ") : "";
    const stored = s && s.records && s.fields ? "Stored offline: " + Object.entries(s.fields)
      .map(([f, n]) => `${esc(f)} ${Math.round(100 * n / s.records)}%`).join(" · ") : "";
    return `<div class="crawl">
      <div class="crawl-h"><b>${esc(c.name)} — local catalog</b>
        ${mine && running ? (job.cancel ? `<span class="hint">Stopping…</span>` : `<button class="btn ghost" data-cat-cancel>Stop</button>`) : running ? "" :
          `<span><button class="btn" data-cat-build="${esc(c.source)}">${s ? (s.complete ? "Update catalog" : "Resume building") : "Build catalog"}</button>
           ${s && (state.sources.find(x => x.key === c.source) || { supports: [] }).supports.includes("details") ? `<button class="btn ghost" data-cat-details="${esc(c.source)}" title="Reads every CD page for character names, illustrator and official links">Add cast details (slow)</button>` : ""}</span>`}</div>
      <p class="hint">${esc(status)}${queued ? " · queued" : ""}${job && job.results && job.results[c.source] ? ` · last run: ${esc(job.results[c.source])}` : ""}</p>${tags ? `<p class="hint">${tags}</p>` : ""}${stored ? `<p class="hint">${stored}</p>` : ""}
      ${mine && running ? `<div class="progress"><div style="width:${mine.total ? Math.round(100 * mine.done / mine.total) : 0}%"></div></div>
        <p class="hint">${esc(mine.phase)} · ${esc(mine.current || "")}</p>` : ""}
      ${mine && mine.state === "error" ? `<p class="err">${esc(mine.error)}</p>` : ""}
      ${mine && mine.state === "cancelled" ? `<p class="hint">Stopped — progress is saved; press Resume to continue.</p>` : ""}
    </div>`;
  }).join("");
}
async function pollCatalogs() {
  clearTimeout(catTimer);
  try {
    const data = await api("/api/catalog", { timeout: 20000 });
    renderCatalogs(data);
    if (data.job && data.job.state === "running") catTimer = setTimeout(pollCatalogs, 3000);
  } catch { catTimer = setTimeout(pollCatalogs, 10000); }
}
$("#maintOut").addEventListener("click", async e => {
  const b = e.target.closest("[data-cat-build],[data-cat-details]");
  if (b) {
    const details = !!b.dataset.catDetails;
    if (details && !await ask("Read every archived CD page for character names, illustrators and links?\n\nThis is ~3,000 pages and takes a few hours. It runs in the background and can be stopped and resumed.", "Start reading")) return;
    try {
      await api("/api/catalog/build", { method: "POST", body: { source: b.dataset.catBuild || b.dataset.catDetails, details } });
      pollCatalogs();
    } catch (err) { toast(err.message, true); }
  }
  if (e.target.closest("[data-cat-cancel]")) { await api("/api/catalog/cancel", { method: "POST", body: {} }); setTimeout(pollCatalogs, 800); }
});
$("#catalogPill").addEventListener("click", () => openTools());

// ------------------------------------------------------------ main collection (folder scan)
let collTimer = null, collData = null, metaAsk = false;
const HOW = { dlsite: "Matched by DLsite code", title: "Matched by title", review: "Needs a look", none: "Not found" };
function openColl() { $("#collOv").hidden = false; document.body.style.overflow = "hidden"; pollColl(); }
function closeColl() { $("#collOv").hidden = true; document.body.style.overflow = ""; }
function renderColl() {
  const body = $("#collBody");
  if (!body || !collData) return;
  const { settings: s, job, metadata: md, bulk, meta_job: mj } = collData;
  const running = job && job.state === "running";
  const metaRun = mj && mj.state === "running";
  // this round's folders left for review or not found (still in the library and not matched by hand since), for Search for metadata
  const missed = [...new Set(((mj && mj.items) || []).filter(it => (it.how === "review" || it.how === "none")
    && state.cds.some(c => c.id === it.id && isUnmatched(c))).map(it => it.id))];
  const pill = $("#collectionPill");
  pill.hidden = !running;
  if (running) pill.textContent = job.phase === "unpacking"
    ? `Unpacking archives… ${job.unpacked} done${job.added ? ` · ${job.added} added` : ""}`
    : job.phase === "scanning archives"
      ? `Reading archives… ${job.kept || 0} kept zipped${job.added ? ` · ${job.added} added` : ""}`
      : `Scanning… ${job.added} added`;
  if (!body.dataset.ready) {
    body.dataset.ready = "1";
    body.innerHTML = `<p class="hint">Pick the folders your downloads live in (DLsite or anything else), one per line. Each work folder — however deep — becomes one CD, marked owned, with its audio and cover linked. Nothing is matched online.</p>
      <form id="collForm" class="searchbar"><textarea id="collDir" rows="3" placeholder="E:\\AUDIO-CD" autocomplete="off" spellcheck="false"></textarea>
        <button class="btn" type="button" id="collPick">Browse…</button><button class="btn" type="submit">Save</button></form>
      <fieldset class="hint coll-opts coll-archives">
        <legend><b>Archives (.zip / .7z / .rar)</b></legend>
        <label><input type="radio" name="collArchiveMode" value="keep">
          <span><b>Keep files zipped (readable by the app)</b><br>
          Archives stay where they are. Covers and subtitles are read from the archive; only the track you play or transcribe is unpacked, briefly, to a temporary file. Audio quality is unchanged, and only one track at a time needs free space.</span></label>
        <label><input type="radio" name="collArchiveMode" value="unzip">
          <span><b>Unzip files and delete zip</b><br>
          Each archive is unpacked into a folder beside it and imported from there. Once unpacking succeeds, the original archive goes to the Recycle Bin. Password-protected archives are skipped.</span></label>
        <p class="hint">In both choices the archive is never changed while it is being read.</p>
      </fieldset>
      <div id="collStatus"></div>`;
    $("#collDir").value = (s.directories || []).join("\n");
    body.querySelectorAll('input[name="collArchiveMode"]').forEach(r => r.addEventListener("change", async () => {
      const previous = (collData && collData.settings && collData.settings.archive_mode) || "keep";
      if (!r.checked) return;
      try {
        const res = await api("/api/collection/options", { method: "POST", body: { archive_mode: r.value } });
        collData.settings = { ...collData.settings, ...(res.settings || {}) };
        toast(r.value === "keep" ? "Archives will stay zipped" : "Archives will be unzipped, then the original zip deleted");
      } catch (err) {
        const back = body.querySelector(`input[name="collArchiveMode"][value="${previous}"]`);
        if (back) back.checked = true;
        toast(err.message, true);
      }
    }));
    $("#collForm").addEventListener("submit", async e => {
      e.preventDefault();
      try { await api("/api/collection/directory", { method: "POST", body: { directories: $("#collDir").value.split("\n") } }); toast("Folder saved"); pollColl(); }
      catch (err) { toast(err.message, true); }
    });
    $("#collPick").addEventListener("click", async () => {
      try {
        const r = await api("/api/pick-folder", { method: "POST", body: { initial: "", title: "Add a Main Collection folder" }, timeout: 600000 });
        if (r.path) {
          const cur = $("#collDir").value.split("\n").map(x => x.trim()).filter(Boolean);
          if (!cur.includes(r.path)) cur.push(r.path);
          $("#collDir").value = cur.join("\n");
          $("#collForm").requestSubmit();
        }
      } catch (err) { toast(err.message, true); }
    });
  }
  const archiveMode = (collData.settings && collData.settings.archive_mode) || "keep";
  body.querySelectorAll('input[name="collArchiveMode"]').forEach(r => { r.checked = r.value === archiveMode; });
  $("#collStatus").innerHTML = `
    <div class="crawl"><div class="crawl-h"><b>Scan</b>
      ${running ? `<button class="btn ghost" data-coll="cancel">Stop</button>` :
        `<button class="btn primary" data-coll="scan" ${(s.directories || []).length ? "" : "disabled"}>${s.last_scan ? "Scan for new folders" : "Scan now"}</button>`}</div>
      <p class="hint">${s.last_scan ? `Last scan ${esc(s.last_scan.replace("T", " ").slice(0, 16))} UTC` + (s.last_result ? ` — ${s.last_result.added} added` : "") + "." : "Not scanned yet."} Re-scans only add folders that aren't in the library yet; already-imported folders aren't opened again.</p>
      ${job ? `<div class="progress"><div style="width:${running ? 60 : 100}%"></div></div>
        <p class="hint">${running ? "Scanning" : job.state === "done" ? "Finished" : job.state === "cancelled" ? "Stopped" : "Failed"}:
          ${job.added} new CD${job.added === 1 ? "" : "s"} added${job.moved ? ` · ${job.moved} renamed or moved folder${job.moved === 1 ? "" : "s"} relinked to ${job.moved === 1 ? "its CD" : "their CDs"}` : ""}${job.skipped_known ? ` · ${job.skipped_known} already in the library` : ""}${job.no_audio ? ` · ${job.no_audio} without audio files` : ""}${job.unpack ? ` · ${job.unpacked} archive${job.unpacked === 1 ? "" : "s"} unpacked${job.deleted ? ` (${job.deleted} moved to the Recycle Bin)` : ""}${job.password ? ` · ${job.password} password-protected, skipped` : ""}` : ` · ${job.kept || 0} archive${job.kept === 1 ? "" : "s"} kept zipped${job.password ? ` · ${job.password} password-protected, skipped` : ""}`}</p>
        ${(job.password_files || []).length ? `<details class="hint"><summary>Password-protected archives (left as they are)</summary>${job.password_files.map(x => `<div>${esc(x)}</div>`).join("")}</details>` : ""}
        ${running && job.current ? `<p class="hint">Now: ${esc(job.current)}</p>` : ""}
        ${job.error ? `<p class="err">${esc(job.error)}</p>` : ""}
        ${(job.errors || []).length ? `<details class="hint"><summary>${job.errors.length} folder(s) had problems</summary>${job.errors.map(x => `<div>${esc(x)}</div>`).join("")}</details>` : ""}` : ""}
    </div>
    <div class="crawl"><div class="crawl-h"><b>Metadata</b>
      ${metaRun ? `<button class="btn ghost" data-coll="meta-cancel">Stop</button>` :
        metaAsk ? "" : `<button class="btn" data-coll="meta-ask" ${md.folder_imports ? "" : "disabled"}>${bulk.pending ? "Fetch MetaData" : "Retry unmatched"}</button>`}</div>
      ${metaAsk && !metaRun ? `<div class="crawl"><p><b>${bulk.pending ? "Match" : "Retry"} how many folders now?</b></p>
        <p class="hint">It stops after each round so you can check the results, and carries on from the next folders whenever you start it again.</p>
        <div class="crawl-h"><button class="btn primary" data-coll="meta" data-n="5">5 folders</button>
          <button class="btn primary" data-coll="meta" data-n="10">10 folders</button>
          <button class="btn ghost" data-coll="meta-no">Not now</button></div></div>` : ""}
      <p class="hint">${md.folder_imports ? `${md.with_code} of ${md.folder_imports} imported folders have a DLsite code (RJ / BJ / VJ) that is matched to their store page first.${md.without_code ? ` The other ${md.without_code} (and any code DLsite doesn't list) are searched by title, 10 folders at a time, and only filled in automatically when the match is above 85%.` : ""} A match replaces the folder-name title with the official one; track lists and anything else already filled in are kept.` : "Imported folders with a DLsite code in their name can be matched to their store page."}</p>
      <p class="hint">Matched so far: ${bulk.dlsite} by DLsite code · ${bulk.title} by title${bulk.manual ? ` · ${bulk.manual} by hand` : ""} · ${bulk.review} need a look (use <i>Search for metadata</i> on them) · ${bulk.none} not found · ${bulk.pending} not tried yet</p>
      ${bulk.unmatched != null ? `<p class="hint"><b>${bulk.unmatched} of ${bulk.folders}</b> imported folders are still unmatched (the same folders the library's <i>Data unmatched</i> filter shows, alongside hand-typed CDs and import-file rows).</p>` : ""}
      ${mj ? `${metaRun ? `<div class="progress"><div style="width:${mj.total ? Math.round(100 * mj.done / mj.total) : 100}%"></div></div>` : ""}
        <p class="hint">${metaRun ? `${esc(mj.phase)}` : mj.state === "done" ? "Round finished" : mj.state === "cancelled" ? "Stopped" : "Failed"}:
          ${mj.done} of ${mj.total} folders · ${mj.dlsite} by code · ${mj.title} by title · ${mj.review} to review · ${mj.none} not found</p>
        ${metaRun && mj.current ? `<p class="hint">Now: ${esc(mj.current)}</p>` : ""}
        ${(mj.items || []).length ? `<div class="meta-items">${mj.items.map(it => `<div class="hint"><b>${esc(HOW[it.how] || it.how)}${it.pct ? ` (${it.pct}%)` : ""}</b> · ${esc(it.title || "(deleted)")}${it.was && it.was !== it.title ? `<br><span style="opacity:.7">was: ${esc(it.was)}</span>` : ""}</div>`).join("")}</div>` : ""}
        ${!metaRun && missed.length ? `<div class="crawl-h"><button class="btn" data-coll="meta-find">Find entries for the ${missed.length} not matched</button></div>` : ""}
        ${!metaRun && mj.state === "done" && !metaAsk && (bulk.pending || mj.remaining) ? `<p class="hint">Check the list above (open each CD in the library to fix any you disagree with), then:</p>
          <div class="crawl-h"><button class="btn primary" data-coll="meta" data-n="${mj.limit}">Next ${Math.min(mj.limit, bulk.pending || mj.remaining)} folders</button>
          <button class="btn ghost" data-coll="meta-ask">Choose how many</button></div>` : ""}
        ${mj.error ? `<p class="err">${esc(mj.error)}</p>` : ""}
        ${(mj.errors || []).length ? `<details class="hint"><summary>${mj.errors.length} problem(s)</summary>${mj.errors.map(x => `<div>${esc(x)}</div>`).join("")}</details>` : ""}` : ""}
    </div>`;
}
async function pollColl() {
  clearTimeout(collTimer);
  try {
    const was = collData && collData.job && collData.job.state === "running";
    const wasMeta = collData && collData.meta_job && collData.meta_job.state === "running";
    collData = await api("/api/collection", { timeout: 20000 });
    renderColl();
    const running = collData.job && collData.job.state === "running";
    const metaRunning = collData.meta_job && collData.meta_job.state === "running";
    if (running || metaRunning) collTimer = setTimeout(pollColl, 1500);
    if (!running && was) { load(); toast(`Scan finished: ${collData.job.added} added`); }
    if (!metaRunning && wasMeta) { load(); toast(`Metadata fetch finished: ${collData.meta_job.dlsite + collData.meta_job.title} filled in`); }
  } catch { collTimer = setTimeout(pollColl, 10000); }
}
$("#collectionBtn").addEventListener("click", openColl);
$("#collectionPill").addEventListener("click", openColl);
$("#collOv").addEventListener("mousedown", e => { if (e.target.id === "collOv") closeColl(); });
$("#collOv").addEventListener("click", async e => {
  if (e.target.closest("[data-close]")) return closeColl();
  const b = e.target.closest("[data-coll]");
  if (!b) return;
  try {
    if (b.dataset.coll === "scan") { await api("/api/collection/scan", { method: "POST", body: {} }); pollColl(); }
    if (b.dataset.coll === "cancel") { await api("/api/collection/cancel", { method: "POST", body: {} }); setTimeout(pollColl, 500); }
    if (b.dataset.coll === "meta-ask") { metaAsk = true; renderColl(); }
    if (b.dataset.coll === "meta-no") { metaAsk = false; renderColl(); }
    if (b.dataset.coll === "meta") { metaAsk = false; await api("/api/collection/metadata", { method: "POST", body: { retry: !collData.bulk.pending, limit: +b.dataset.n || 10 } }); pollColl(); }
    if (b.dataset.coll === "meta-find") {    // straight to the results: the panel stays open underneath
      const ids = ((collData.meta_job || {}).items || []).filter(it => it.how === "review" || it.how === "none").map(it => it.id);
      openMeta([...new Set(ids)].filter(id => state.cds.some(c => c.id === id)));
      startMeta();
    }
    if (b.dataset.coll === "meta-cancel") { await api("/api/collection/metadata/cancel", { method: "POST", body: {} }); setTimeout(pollColl, 500); }
  } catch (err) { toast(err.message, true); }
});

// --- series search
$("#seriesForm").addEventListener("submit", async e => {
  e.preventDefault();
  const q = $("#seriesQ").value.trim();
  if (!q) return;
  const out = $("#seriesOut");
  const srcKey = $("#srcSel").value;
  busy(out, `Searching ${srcKey === "all" ? "all sources" : esc(sourceName(srcKey))}…`);
  try {
    const res = await api(`/api/search?source=${encodeURIComponent(srcKey)}&q=${encodeURIComponent(q)}`, { timeout: 120000 });
    if (res.preview_id) return renderPreview(out, res);
    const series = res.series || [];
    const rel = res.releases;
    const warn = (res.errors || []).length ? `<p class="hint">⚠ No answer from ${esc(sourceErrors(res.errors))}</p>` : "";
    if (!series.length && !(rel && rel.items.length)) { out.innerHTML = `<div class="err">Nothing found for “${esc(q)}”.</div>${warn}`; return; }
    out.innerHTML = `<div class="s-list">
      ${series.length ? `<h4>Series</h4>` + series.map(s => `<button class="s-item" data-series="${esc(s.id)}" data-src="${esc(s.source)}">
        <span>📚</span><span><div class="nm">${esc(s.name)}</div>${s.name_jp ? `<div class="jp">${esc(s.name_jp)}</div>` : ""}</span>
        <span class="ct">${esc(s.source_name || "")}${s.count ? ` · ${s.count} release${s.count === 1 ? "" : "s"}` : ""} ›</span></button>`).join("") : ""}
      </div>${warn}<div id="looseOut"></div>`;
    if (rel && rel.items.length) {
      const box = $("#looseOut");
      box.innerHTML = `<div class="s-list"><h4>Matching releases</h4></div><div></div>`;
      renderPreview(box.lastElementChild, rel, { banner: `Releases matching “${q}”` });
    }
  } catch (err) { out.innerHTML = `<div class="err">${esc(err.message)}</div>`; }
});
$("#seriesOut").addEventListener("click", async e => {
  const b = e.target.closest("[data-series]");
  if (!b) return;
  const out = $("#seriesOut");
  busy(out, `Fetching every release in the series and comparing with your library…<br><small>Official sites and the archive are read page by page, so this can take a while.</small>`);
  try {
    const res = await api("/api/preview", { method: "POST", body: { source: b.dataset.src, series_id: b.dataset.series }, timeout: 600000 });
    renderPreview(out, res);
  } catch (err) { out.innerHTML = `<div class="err">${esc(err.message)}</div>`; }
});

// --- link lookup
async function runLink(url) {
  const out = $("#linkOut");
  busy(out, "Looking up…");
  try { renderPreview(out, await api("/api/preview", { method: "POST", body: { url }, timeout: 600000 })); }
  catch (err) { out.innerHTML = `<div class="err">${esc(err.message)}</div>`; }
}
$("#linkForm").addEventListener("submit", e => { e.preventDefault(); runLink($("#linkQ").value.trim()); });

// --- scan folder to add
const SCAN_STATUS = { add: "Add as owned", mark_owned: "Mark owned", owned: "Already owned", linked: "Linked",
  possible: "Check match", none: "No match", create: "New entry", skip: "Skipped" };
const SCAN_FILTERS = [["all", "All"], ["todo", "Will be added"], ["possible", "Check match"], ["none", "No match"], ["done", "Owned / linked"]];
const scan = { data: null, picks: {}, checked: new Set(), filter: "all", open: new Set(), job: null };
const scanItem = id => scan.data.items[id];
const scanCand = it => it.candidates.find(c => c.key === scan.picks[it.id]);
function scanState(it) {
  const k = scan.picks[it.id];
  if (it.status === "linked" && (!k || k === it.pick)) return "linked";
  if (!k) return it.status === "none" ? "none" : "skip";
  if (k === "create") return "create";
  const c = scanCand(it);
  if (!c) return "none";
  if (it.linked && c.existing_id === it.linked) return "linked";
  // a suggestion stays "Check match" until it's ticked
  if (it.status === "possible" && !scan.checked.has(it.id)) return "possible";
  return c.existing_id ? (c.owned ? "owned" : "mark_owned") : "add";
}
function fmtSecs(s) {
  if (!s) return "";
  const all = Math.max(1, Math.round(s / 60)), h = Math.floor(all / 60), m = all % 60;
  return h ? `${h} h${m ? ` ${m} min` : ""}` : `${m} min`;
}
// "1 h 4 min (64:12)": the times as the source gave them stand behind it when they say more than the minutes do
function runtimeHTML(cd) {
  if (!cd.length_s) return esc(cd.runtime || "");
  const more = cd.runtime ? (!cd.runtime_s || cd.runtime.includes(":") ? cd.runtime : "") : "tracklist added up";
  return esc(fmtSecs(cd.length_s)) + (more ? ` <span class="muted">(${esc(more)})</span>` : "");
}
function scanFiles(it) {
  const i = it.info;
  return [it.kind === "archive" ? "packed archive" : `${i.tracks} track${i.tracks === 1 ? "" : "s"}`,
    i.discs > 1 && `${i.discs} discs`, (i.formats || []).join("/"), fmtSecs(i.tags.duration),
    i.subtitles && `${i.subtitles} subtitle file${i.subtitles === 1 ? "" : "s"}`, i.extra && "bonus / extra"].filter(Boolean).join(" · ");
}
function scanCompare(it, c) {
  const i = it.info, t = i.tags || {};
  const rows = [["Title", t.album || i.title, c ? (c.title_jp && c.title_jp !== c.title ? `${c.title} / ${c.title_jp}` : c.title) : "—"]];
  rows.push(["Volume", i.volume ?? "—", (c && c.volume) ?? "—"]);
  rows.push(["Catalogue no.", (i.catalog_nos || []).join(", ") || "—", (c && c.catalog_no) || "—"]);
  const ct = c && (c.track_titles || []).length;
  rows.push(["Tracks", it.kind === "archive" ? "packed" : i.tracks, ct ? ct : (c ? "no tracklist" : "—"), ct && it.kind !== "archive" && ct !== i.tracks]);
  rows.push(["Length", fmtSecs(t.duration) || "—", (c && c.runtime) || "—"]);
  rows.push(["Release", t.date || "—", c ? fmtDate(c.release_date) : "—"]);
  rows.push(["Format", `${(i.formats || []).join("/") || "—"}${i.format ? ` → marked ${i.format}` : ""}`, c && (c.formats || []).length ? c.formats.join(", ") : "—"]);
  if (c && (c.voice_actors || []).length) rows.push(["Cast", "", c.voice_actors.map(v => `${v.character ? v.character + " — " : ""}${v.name}`).join(", ")]);
  if ((t.titles || []).length && ct) {
    const diff = t.titles.map((x, n) => [x, c.track_titles[n]]).filter(([a, b]) => a && b && db_norm(a) !== db_norm(b)).length;
    rows.push(["Track titles", `${t.titles.filter(Boolean).length} tagged`, diff ? `${diff} differ` : "match", !!diff]);
  }
  rows.push(["Cover", i.cover_file ? "image in folder" : "—", c && c.cover ? "yes" : "—"]);
  return `<table class="scan-cmp"><tr><th></th><th>Your files</th><th>${c ? esc(c.kind === "library" ? "Your library" : sourceName(c.source)) : "Match"}</th></tr>${rows.map(([k, a, b, bad]) =>
    `<tr class="${bad ? "bad" : ""}"><td>${esc(k)}</td><td>${esc(a)}</td><td>${esc(b)}</td></tr>`).join("")}</table>
    <p class="hint">Folder: ${esc(it.path)}${c && c.why && c.why.length ? `<br>Matched on: ${esc(c.why.join(", "))}` : ""}${c && c.match != null ? `<br>Data agreeing: ${c.match}% (title, catalogue no., volume, voice actor, track count, release date — whichever both sides have)` : ""}</p>`;
}
const db_norm = s => String(s || "").normalize("NFKC").toLowerCase().replace(/[\s\-_・·.,:;!?~〜～"'()\[\]【】「」『』/]+/g, "");

// Scan matches in Japanese (rukoji's "Alt name", otomex's kanji title …) or romaji, whichever the site has.
const scanTitle = x => (store.get("otome.scanLang", "ja") === "ja" ? x.title_jp || x.title : x.title_romaji || x.title || x.title_jp) || "";
function scanRowHTML(it) {
  const st = scanState(it), c = scanCand(it);
  // your own folder's cover first, then the match's
  const img = it.info.cover_file ? `/api/scan/${scan.data.scan_id}/cover/${it.id}`
    : c && c.cover ? (c.cover.startsWith("/covers/") ? c.cover : safeUrl(c.cover)) : "";
  const opts = it.candidates.map(x => `<option value="${esc(x.key)}" ${scan.picks[it.id] === x.key ? "selected" : ""}>${x.match != null ? `${x.match}% · ` : ""}${esc(scanTitle(x))}${x.why && x.why.length ? ` — ${esc(x.why.join(", "))}` : ""}${x.kind === "library" ? " (in library)" : ""}</option>`).join("");
  return `<div class="rel scan-row ${["owned", "linked"].includes(st) ? "dim" : ""}" data-id="${it.id}">
    <input type="checkbox" data-scan="${it.id}" ${scan.checked.has(it.id) ? "checked" : ""} ${["owned", "linked"].includes(st) || (!scan.picks[it.id]) ? "disabled" : ""} aria-label="Add ${esc(it.name)}">
    ${img ? `<img loading="lazy" src="${esc(img)}" alt="" referrerpolicy="no-referrer" onerror="this.style.visibility='hidden'">` : `<div class="noimg"></div>`}
    <div class="scan-main">
      <div class="t">${esc(c ? scanTitle(c) : it.name)}</div>
      <div class="m"><span class="path" title="${esc(it.path)}">📁 ${esc(it.rel)}</span> · ${esc(scanFiles(it))}</div>
      <div class="scan-pick">
        <select data-pick="${it.id}" aria-label="Match for ${esc(it.name)}">
          <option value="">${it.candidates.length ? "— Skip —" : "— No match found —"}</option>${opts}
          <option value="create" ${scan.picks[it.id] === "create" ? "selected" : ""}>➕ New entry from the files</option>
        </select>
        <button class="link-btn" data-cmp="${it.id}">Compare ${scan.open.has(it.id) ? "▴" : "▾"}</button>
        ${st === "none" || st === "possible" ? `<button class="link-btn" data-find="${it.id}">Search…</button>` : ""}
      </div>
      ${scan.open.has(it.id) ? `<div class="diff scan-diff">${scanCompare(it, c)}</div>` : ""}
    </div>
    <span class="st scan-${st}">${SCAN_STATUS[st]}</span>
  </div>`;
}
function scanVisible(it) {
  const st = scanState(it);
  switch (scan.filter) {
    case "todo": return scan.checked.has(it.id);
    case "possible": return st === "possible";
    case "none": return st === "none" || st === "create" || st === "skip";
    case "done": return st === "owned" || st === "linked";
    default: return true;
  }
}
function renderScan() {
  const out = $("#scanOut"), d = scan.data;
  const n = scan.checked.size;
  const groups = d.groups.map(g => {
    const items = g.items.map(scanItem).filter(scanVisible);
    if (!items.length) return "";
    const cur = g.matched && g.matched[0] ? `${g.matched[0].source}:${g.matched[0].id}` : "";
    const sopts = (g.options || []).map(h => `<option value="${esc(h.source + ":" + h.id)}" ${h.source + ":" + h.id === cur ? "selected" : ""}>${esc(h.name)} — ${esc(h.source_name)} (${h.count})</option>`).join("");
    const unsure = items.filter(it => scanState(it) === "possible").length;
    return `<section class="scan-group" data-group="${esc(g.key)}">
      <h4><span class="gf">📁 ${esc(g.folder)}</span>
        ${(g.options || []).length ? `<select data-series aria-label="Series for ${esc(g.folder)}"><option value="">No series</option>${sopts}</select>`
          : `<span class="muted">no series found</span>`}
        ${unsure ? `<button class="link-btn" data-accept>Accept ${unsure} suggestion${unsure === 1 ? "" : "s"}</button>` : ""}</h4>
      <div class="rel-list">${items.map(scanRowHTML).join("")}</div></section>`;
  }).join("");
  out.innerHTML = `
    <div class="banner"><span class="ico">📂</span>
      <span class="what">${esc(d.root)}<span class="found">${d.items.length} release${d.items.length === 1 ? "" : "s"} found</span></span>
      <button class="btn primary go" data-act="scan-add" ${n ? "" : "disabled"}>${n ? `Add ${n} as owned` : "Nothing to add"}</button></div>
    <p class="hint scan-sum" style="margin:-4px 4px 10px">${esc(scanSummary())}</p>
    ${!d.mutagen ? `<p class="hint">Tip: install <b>mutagen</b> (<code>pip install mutagen</code>) to compare embedded tags and track lengths too.</p>` : ""}
    <div class="opts">
      <label><input type="checkbox" data-opt="scanfmt" ${store.get("otome.scanFormat", true) ? "checked" : ""}> Set CD / WEB RIP from the audio format (lossless = CD)</label>
      <span class="seg scan-filter">${SCAN_FILTERS.map(([k, l]) => `<button data-filter-scan="${k}" class="${scan.filter === k ? "on" : ""}">${l}</button>`).join("")}</span>
      <span class="seg" title="Show matched titles in Japanese or romaji (when the site has both)">${[["ja", "日本語"], ["romaji", "Romaji"]].map(([k, l]) =>
        `<button data-scan-lang="${k}" class="${store.get("otome.scanLang", "ja") === k ? "on" : ""}">${l}</button>`).join("")}</span>
    </div>
    <div class="progress" hidden><div></div></div>
    ${groups || `<p class="hint">Nothing to show here.</p>`}`;
}
function scanDefaults() {
  scan.picks = {}; scan.checked = new Set(); scan.open = new Set();
  for (const it of scan.data.items) {
    scan.picks[it.id] = it.pick || (it.status === "possible" && it.candidates[0] ? it.candidates[0].key : "");
    if (it.status === "add" || it.status === "mark_owned") scan.checked.add(it.id);
  }
}
async function runScan(path) {
  const out = $("#scanOut");
  out.innerHTML = `<div class="loading"><span class="scan-msg">Starting…</span> <button class="link-btn" data-act="scan-cancel">Stop</button></div>`;
  try {
    let job = await api("/api/scan", { method: "POST", body: { path, sources: scanSources(), web: scanWeb() } });
    scan.job = job.id;
    while (job.state === "running") {
      const msg = $(".scan-msg", out);
      if (msg) msg.textContent = job.total ? `${job.phase} ${job.done} / ${job.total}${job.current ? " — " + job.current : ""}` : `${job.phase} ${job.current || ""}`;
      await new Promise(r => setTimeout(r, 400));
      job = await api(`/api/jobs/${job.id}`);
    }
    scan.job = null;
    if (job.state === "error") throw new Error(job.error || "The scan failed.");
    if (!job.result) { out.innerHTML = `<p class="hint">Scan stopped.</p>`; return; }
    scan.data = job.result; scan.filter = "all";
    store.set("otome.scanPath", path);
    scanDefaults();
    renderScan();
  } catch (err) { scan.job = null; out.innerHTML = `<div class="err">${esc(err.message)}</div>`; }
}
// Which local catalogs a folder scan matches against (your library is always checked), and which
// websites it asks about releases the catalogs couldn't settle. Fewer = faster; websites are off by default.
const scanBoxes = attr => [...document.querySelectorAll(`#scanSrcs input[${attr}]`)];
function scanSources() {
  const boxes = scanBoxes("data-scan-src");
  return boxes.length ? boxes.filter(b => b.checked).map(b => b.dataset.scanSrc) : null;
}
function scanWeb() { return scanBoxes("data-scan-web").filter(b => b.checked).map(b => b.dataset.scanWeb); }
function renderScanSources() {
  const off = new Set(store.get("otome.scanSrcsOff", [])), web = new Set(store.get("otome.scanWeb", []));
  const ready = state.sources.filter(s => s.status === "ready");
  const cats = ready.filter(s => s.supports.includes("catalog"));
  const sites = ready.filter(s => s.supports.includes("search") && !s.supports.includes("catalog"));
  const box = (attr, s, on) => `<label><input type="checkbox" ${attr}="${esc(s.key)}" ${on ? "checked" : ""}> ${esc(s.name)}</label>`;
  $("#scanSrcs").innerHTML =
    (cats.length ? `<div class="scan-src-row"><span class="scan-src-head">Catalogs</span><span class="muted">Your library (always)</span>
      ${cats.map(s => box("data-scan-src", s, !off.has(s.key))).join("")}</div>` : "") +
    (sites.length ? `<div class="scan-src-row"><span class="scan-src-head" title="Only asked about releases the catalogs couldn't match for sure. Each one takes a few seconds.">Search the web</span>
      ${sites.map(s => box("data-scan-web", s, web.has(s.key))).join("")}</div>` : "");
}
$("#scanSrcs").addEventListener("change", () => {
  store.set("otome.scanSrcsOff", scanBoxes("data-scan-src").filter(b => !b.checked).map(b => b.dataset.scanSrc));
  store.set("otome.scanWeb", scanWeb());
});
$("#scanForm").addEventListener("submit", e => { e.preventDefault(); runScan($("#scanPath").value.trim()); });
$("#scanPick").addEventListener("click", async e => {
  const b = e.currentTarget; b.disabled = true;
  try { const r = await api("/api/scan/pick", { method: "POST", body: {}, timeout: 610000 }); if (r.path) $("#scanPath").value = r.path; }
  catch (err) { toast(err.message, true); }
  finally { b.disabled = false; }
});
$("#scanPath").value = store.get("otome.scanPath", "");
function scanSummary() {
  const counts = {};
  for (const it of scan.data.items) { const s = scanState(it); counts[s] = (counts[s] || 0) + 1; }
  return ["add", "mark_owned", "create", "possible", "none", "skip", "owned", "linked"].filter(s => counts[s])
    .map(s => `${counts[s]} ${SCAN_STATUS[s].toLowerCase()}`).join(" · ");
}
function redrawScanRow(id) {
  const row = $(`#scanOut .scan-row[data-id="${id}"]`);
  if (row) row.outerHTML = scanRowHTML(scanItem(id));
  const btn = $("#scanOut [data-act=scan-add]"), n = scan.checked.size;
  if (btn) { btn.disabled = !n; btn.textContent = n ? `Add ${n} as owned` : "Nothing to add"; }
  const sum = $("#scanOut .scan-sum");
  if (sum) sum.textContent = scanSummary();
}
$("#scanOut").addEventListener("change", async e => {
  const t = e.target;
  if (t.dataset.scan !== undefined) { const id = +t.dataset.scan; t.checked ? scan.checked.add(id) : scan.checked.delete(id); return redrawScanRow(id); }
  if (t.dataset.pick !== undefined) {
    const id = +t.dataset.pick;
    scan.picks[id] = t.value;
    const st = scanState(scanItem(id));
    if (t.value && !["owned", "linked"].includes(st)) scan.checked.add(id); else scan.checked.delete(id);
    return redrawScanRow(id);
  }
  if (t.dataset.opt === "scanfmt") return store.set("otome.scanFormat", t.checked);
  if (t.dataset.series !== undefined) {
    const g = t.closest("[data-group]").dataset.group;
    t.disabled = true;
    try {
      const keep = { picks: scan.picks, checked: scan.checked };
      scan.data = await api("/api/scan/series", { method: "POST", body: { scan_id: scan.data.scan_id, group: g, series: t.value || null } });
      scanDefaults();
      // only the re-matched folder gets new defaults; choices elsewhere stay
      const ids = new Set(scan.data.groups.find(x => x.key === g).items);
      for (const id of Object.keys(keep.picks).map(Number)) if (!ids.has(id)) {
        scan.picks[id] = keep.picks[id];
        keep.checked.has(id) ? scan.checked.add(id) : scan.checked.delete(id);
      }
      renderScan();
    } catch (err) { toast(err.message, true); t.disabled = false; }
  }
});
$("#scanOut").addEventListener("click", async e => {
  const t = e.target.closest("[data-cmp],[data-find],[data-accept],[data-filter-scan],[data-scan-lang],[data-act]");
  if (!t) return;
  if (t.dataset.act === "scan-cancel") { if (scan.job) await api("/api/scan/cancel", { method: "POST", body: { job_id: scan.job } }); return; }
  if (t.dataset.cmp) { const id = +t.dataset.cmp; scan.open.has(id) ? scan.open.delete(id) : scan.open.add(id); return redrawScanRow(id); }
  if (t.dataset.filterScan) { scan.filter = t.dataset.filterScan; return renderScan(); }
  if (t.dataset.scanLang) { store.set("otome.scanLang", t.dataset.scanLang); return renderScan(); }
  if (t.dataset.accept !== undefined) {
    const g = scan.data.groups.find(x => x.key === t.closest("[data-group]").dataset.group);
    for (const id of g.items) {
      const it = scanItem(id);
      if (scanState(it) === "possible" && scan.picks[id]) scan.checked.add(id);
    }
    return renderScan();
  }
  if (t.dataset.find) {
    if (t.disabled) return;
    const id = +t.dataset.find, it = scanItem(id);
    const q = await askText("Search for this CD\nIn the catalogs and online sources, by title, series, catalogue no. or a page link.", it.info.tags.album || it.info.title);
    if (!q) return;
    const label = t.textContent;
    t.disabled = true; t.innerHTML = `<span class="spin"></span>`;
    try {
      const r = await api("/api/scan/search", { method: "POST", body: { scan_id: scan.data.scan_id, item: id, q }, timeout: 60000 });
      if (r.errors?.length) toast(`No answer from ${sourceErrors(r.errors)}`, true);
      if (!r.candidates.length) return toast("Nothing found — try fewer words or the Japanese title.", true);
      const have = new Set(it.candidates.map(c => c.key));
      it.candidates = [...r.candidates.filter(c => !have.has(c.key)), ...it.candidates];
      scan.picks[id] = r.candidates[0].key;
      scan.checked.add(id);
      redrawScanRow(id);
      toast(`${r.candidates.length} found — the best one is picked; check it with Compare.`);
    } catch (err) { toast(err.message, true); }
    finally { t.disabled = false; t.textContent = label; }      // the row may have been redrawn already
    return;
  }
  if (t.dataset.act === "scan-add" && !t.disabled) {
    const picks = [...scan.checked].filter(id => scan.picks[id]).map(id => ({ id, key: scan.picks[id] }));
    t.disabled = true; t.innerHTML = `<span class="spin"></span>`;
    const bar = $("#scanOut .progress"); bar.hidden = false;
    try {
      let job = await api("/api/scan/add", { method: "POST", body: { scan_id: scan.data.scan_id, picks, set_format: $("[data-opt=scanfmt]").checked } });
      while (job.state === "running") {
        bar.firstElementChild.style.width = `${Math.round(100 * job.done / Math.max(job.total, 1))}%`;
        await new Promise(r => setTimeout(r, 400));
        job = await api(`/api/jobs/${job.id}`);
      }
      bar.firstElementChild.style.width = "100%";
      const cnt = a => job.results.filter(r => r.action === a).length;
      const errs = job.results.filter(r => r.action === "error");
      toast([cnt("added") && `Added ${cnt("added")}`, cnt("marked") && `marked ${cnt("marked")} owned`, errs.length && `${errs.length} failed`]
        .filter(Boolean).join(" · ") || "Done", !!errs.length);
      if (errs.length) console.warn("Scan add errors", errs);
      for (const p of picks) {     // these are now in the library and linked to their folder
        const r = job.results[picks.indexOf(p)];
        if (r && r.action !== "error") { const it = scanItem(p.id); it.linked = r.id; it.status = "linked"; scan.picks[p.id] = ""; scan.checked.delete(p.id); }
      }
      await load();
      renderScan();
    } catch (err) { toast(err.message, true); renderScan(); }
  }
});

// --- preview + import
const STATUS = { new: "New", in_library: "In library", changed: "Updates available", ignored: "Deleted or merged before" };
function renderPreview(out, p, opts = {}) {
  const items = p.items;
  const isMusic = i => i.record.cd_type === "Music";
  const selectable = i => i.status !== "in_library" && i.status !== "ignored" && !isMusic(i) && !i.untick;
  const groupHead = (it, n) => p.groups && (n === 0 || items[n - 1].group !== it.group)
    ? `<h4 class="rel-group">${esc(p.group_labels[it.group])} · ${p.groups[it.group]}</h4>` : "";
  const title = opts.banner || (p.series ? `Series “${p.series.name}”` : (items.length === 1 ? items[0].record.title : "Results"));
  const music = items.filter(isMusic).length;
  const cnt = st => items.filter(i => i.status === st && !isMusic(i)).length;
  const summary = [cnt("new") && `${cnt("new")} new`, cnt("changed") && `${cnt("changed")} with updates`, cnt("in_library") && `${cnt("in_library")} already in library`, cnt("ignored") && `${cnt("ignored")} you deleted or merged before (unticked)`,
    music && `${music} music release${music === 1 ? "" : "s"} left unticked`].filter(Boolean).join(" · ");
  out.innerHTML = `
    <div class="banner"><span class="ico">📚</span>
      <span class="what">${esc(title)}<span class="found">${items.length - music} release${items.length - music === 1 ? "" : "s"} found</span></span>
      <button class="btn primary go" data-act="import"></button></div>
    ${summary ? `<p class="hint" style="margin:-4px 4px 10px">${esc(summary)}</p>` : ""}
    <div class="opts">
      <label><input type="checkbox" data-opt="owned"> Mark new imports as owned</label>
      <label><input type="checkbox" data-opt="update" checked> Apply updates to CDs already in library</label>
      <button class="link-btn" data-act="toggle-all" style="margin-left:auto;padding:0 4px"></button>
    </div>
    <div class="progress" hidden><div></div></div>
    <div class="rel-list">${items.map((it, n) => {
      const r = it.record;
      return `${groupHead(it, n)}<div class="rel ${it.status === "in_library" || it.status === "ignored" || isMusic(it) ? "dim" : ""}" data-n="${n}">
        <input type="checkbox" data-key="${esc(it.key)}" ${selectable(it) ? "checked" : ""} aria-label="Select ${esc(r.title)}">
        ${safeUrl(r.cover_url) ? `<img loading="lazy" src="${esc(safeUrl(r.cover_url))}" alt="" onerror="this.style.visibility='hidden'">` : `<div class="noimg"></div>`}
        <div><div class="t">${esc(r.title)}</div>
          <div class="m">${esc([fmtDate(r.release_date), r.label, r.catalog_no, r.cd_type, r.audience].filter(Boolean).join(" · "))}
          ${(r.voice_actors || []).length ? ` · <span class="va">${esc(r.voice_actors.map(v => v.name).join(", "))}</span>` : ""}
          ${(r.tags || []).length ? ` · ${esc(r.tags.join(", "))}` : ""}</div></div>
        ${it.status === "changed" ? `<button class="st changed" data-diff="${n}" title="${it.cross_source ? `Already in your library from ${esc(sourceName(it.existing_source))}; this adds the missing details` : ""}">${it.cross_source ? "Adds details" : STATUS.changed} ▾</button>` : `<span class="st ${it.status}">${STATUS[it.status]}</span>`}
        ${it.status === "changed" ? `<div class="diff" hidden><table>${it.diff.map(d =>
          `<tr><td>${esc(d.label)}</td><td><span class="ours">${esc(d.ours)}</span> → <span class="theirs">${esc(d.theirs)}</span></td></tr>`).join("")}</table></div>` : ""}
      </div>`;
    }).join("")}</div>`;

  const btn = $("[data-act=import]", out);
  const toggleBtn = $("[data-act=toggle-all]", out);
  const updateBtn = () => {
    const n = $$("input[data-key]:checked", out).length;
    btn.disabled = !n;
    btn.textContent = n ? `Import ${n}` : "Nothing to import";
    toggleBtn.textContent = n ? "Uncheck all" : "Check all";
  };
  updateBtn();
  out.onchange = e => { if (e.target.dataset.key) updateBtn(); };
  out.onclick = async e => {
    const d = e.target.closest("[data-diff]");
    if (d) { const box = $(`.rel[data-n="${d.dataset.diff}"] .diff`, out); box.hidden = !box.hidden; return; }
    if (e.target.closest("[data-act=toggle-all]")) {
      // "Check all" restores the default selection (new + updates, no music)
      const any = $$("input[data-key]:checked", out).length;
      $$("input[data-key]", out).forEach((c, n) => { c.checked = !any && selectable(items[n]); });
      updateBtn();
      return;
    }
    if (!e.target.closest("[data-act=import]") || btn.disabled) return;
    const keys = $$("input[data-key]:checked", out).map(i => i.dataset.key);
    btn.disabled = true;
    btn.innerHTML = `<span class="spin"></span>`;
    const bar = $(".progress", out); bar.hidden = false;
    try {
      let job = await api("/api/import", { method: "POST", body: {
        preview_id: p.preview_id, keys,
        owned: $("[data-opt=owned]", out).checked,
        update_existing: $("[data-opt=update]", out).checked } });
      while (job.state === "running") {
        bar.firstElementChild.style.width = `${Math.round(100 * job.done / Math.max(job.total, 1))}%`;
        await new Promise(r => setTimeout(r, 450));
        job = await api(`/api/jobs/${job.id}`);
      }
      bar.firstElementChild.style.width = "100%";
      const count = a => job.results.filter(r => r.action === a).length;
      const errs = job.results.filter(r => r.action === "error");
      toast([count("added") && `Added ${count("added")}`, count("updated") && `updated ${count("updated")}`,
        count("skipped") && `skipped ${count("skipped")}`, errs.length && `${errs.length} failed`].filter(Boolean).join(" · ") || "Done", !!errs.length);
      if (errs.length) console.warn("Import errors", errs);
      await load();
      btn.textContent = "Imported ✓";
      if (opts.onDone) opts.onDone(job);
      else setTimeout(() => { if (!$("#addOv").hidden) leaveAdd(); }, 700);
    } catch (err) {
      toast(err.message, true);
      btn.disabled = false; updateBtn();
    }
  };
}

// --- manual entry / edit
function buildManual(cd = null) {
  const f = $("#manualForm");
  f.dataset.edit = cd ? cd.id : "";
  const v = k => esc(cd ? (cd[k] ?? "") : "");
  manualCast = cd && cd.voice_actors || [];
  const vas = manualCast.map(x => castHead(x) + (x.character ? ` as ${x.character}` : "")).join("\n");
  const tracks = cd ? (cd.tracks || []).map(t => t.duration ? `${t.title} (${t.duration})` : t.title).join("\n") : "";
  // bonuses: one per line, "Store: item" (or just "item" with no store)
  const bonuses = cd ? (cd.bonuses || []).flatMap(b => (b.items || []).map(i => b.store ? `${b.store}: ${i}` : i)).join("\n") : "";
  f.innerHTML = `
    <fieldset><legend>Titles</legend>
    <label class="full">Title * <span class="hint">as you want to see it, romaji or Japanese</span><input name="title" required value="${v("title")}"></label>
    <label>Title in Japanese<input name="title_jp" value="${v("title_jp")}"></label>
    <label>Title in romaji <span class="hint">if the title above is Japanese</span><input name="title_romaji" value="${v("title_romaji")}"></label>
    <label>Title in English<input name="title_en" value="${v("title_en")}"></label>
    <label>Series<input name="series" list="dlSeries" value="${v("series")}"></label>
    <label>Sub-series<input name="subseries" list="dlSeason" value="${v("subseries")}" placeholder="e.g. Season 2 — blank = read from the title"></label>
    </fieldset>
    <fieldset><legend>Release</legend>
    <label>Label<input name="label" list="dlLabel" value="${v("label")}"></label>
    ${!v("release_date") || isDay(v("release_date")) ? `<label>Release date<input name="release_date" type="date" value="${v("release_date")}"></label>`
      : `<label>Release date <span class="hint">only the month or year is fine</span><input name="release_date" value="${v("release_date")}" placeholder="2019-05-22"></label>`}
    <label>Catalogue no.<input name="catalog_no" value="${v("catalog_no")}" placeholder="e.g. MMCC-4363"></label>
    ${[["cd_type", "Type", CD_TYPES], ["audience", "Audience", AUDIENCES]].map(([k, label, values]) => `<label>${label}<select name="${k}"><option value="">Not set</option>
      ${values.map(x => `<option ${cd && cd[k] === x ? "selected" : ""}>${esc(x)}</option>`).join("")}</select></label>`).join("")}
    <label>Runtime<input name="runtime" value="${v("runtime")}" placeholder="e.g. 64:12 or 64 min"></label>
    <label class="check"><input name="owned" type="checkbox" ${cd && cd.owned ? "checked" : ""}> In my collection (I own it)</label>
    <label class="check"><input name="dummy_head" type="checkbox" ${cd && cd.dummy_head ? "checked" : ""}> Dummy-head mic</label>
    </fieldset>
    <fieldset><legend>Cast and staff</legend>
    <label class="full">Voice actors <span class="hint">one per line — “Name / 日本語名 as Character”</span><textarea name="vas">${esc(vas)}</textarea></label>
    <label>Scenario<input name="scenario" value="${v("scenario")}"></label>
    <label>Illustrator<input name="illustrator" value="${v("illustrator")}"></label>
    <label>Based on<input name="original_work" value="${v("original_work")}" placeholder="Manga, Novel, Game…"></label>
    <label>Original author<input name="original_author" value="${v("original_author")}"></label>
    </fieldset>
    <fieldset><legend>Contents</legend>
    <label class="full">Tracklist <span class="hint">one per line — “Title (12:34)”</span><textarea name="tracks">${esc(tracks)}</textarea></label>
    <label>Tags<input name="tags" value="${esc(cd ? (cd.tags || []).join(", ") : "")}" placeholder="BL, or your own"></label>
    <label>Genre<input name="genres" value="${esc(cd ? (cd.genres || []).join(", ") : "")}" placeholder="Comedy, Romance"></label>
    <label class="full">Bonus content (特典) <span class="hint">one per line — “Store: item”, e.g. “ポケドラ: 嘘つき悪魔に愛をこめて”</span><textarea name="bonuses">${esc(bonuses)}</textarea></label>
    </fieldset>
    <fieldset><legend>Cover and notes</legend>
    <label>Cover image URL<input name="cover_url" type="url" value="${v("cover_url")}"></label>
    <label>…or upload a cover<input name="cover_file" type="file" accept="image/*" style="padding-top:8px"></label>
    <label class="full">Notes<textarea name="notes">${v("notes")}</textarea></label>
    </fieldset>
    <div class="dup-note" id="dupNote" role="status"></div>
    <div class="actions"><button type="button" class="btn" data-close>Cancel</button>
      <button class="btn primary" type="submit">${cd ? "Save changes" : "Add CD"}</button></div>
    <datalist id="dlSeries">${[...new Set(state.cds.map(c => c.series).filter(Boolean))].map(s => `<option value="${esc(s)}">`).join("")}</datalist>
    <datalist id="dlSeason">${[...new Set(state.cds.map(c => (c.subseries || "").trim()).filter(Boolean))].map(s => `<option value="${esc(s)}">`).join("")}</datalist>
    <datalist id="dlLabel">${[...new Set(state.cds.map(c => c.label).filter(Boolean))].map(s => `<option value="${esc(s)}">`).join("")}</datalist>`;
  manualStart = manualState(); manualFirst = new FormData(f);
  addDup.seq++; addDup.ok = null;
}
// the form as it was opened: only what you change is saved, because it can't show everything a CD has (a track's own
// number, who is behind a pen name)
let manualFirst = null, manualCast = [];
// a cast in the form, one voice per line. A credit under another name is shown as that name
const castHead = x => x.credited_as || (x.name_jp ? `${x.name} / ${x.name_jp}` : x.name);
function readCast(text) {
  const AS = /^(.*?)(?:\s+as(?:\s+(.*))?)?$/;
  return text.split("\n").map(s => s.trim()).filter(Boolean).map(l => {
    for (const x of manualCast) {           // a voice that was there stays who it is
      const rest = l.startsWith(castHead(x)) && /^(?:\s+as(?:\s+(.*))?)?$/.exec(l.slice(castHead(x).length));
      if (rest) return { name: x.name, name_jp: x.name_jp, credited_as: x.credited_as, character: (rest[1] || "").trim() || null };
    }
    const [, head, character] = AS.exec(l), [name, jp] = head.split(/\s+\/\s+/);
    return { name: name.trim(), name_jp: jp ? jp.trim() : null, credited_as: null, character: (character || "").trim() || null };
  });
}
// adding by hand: is this CD in the library already? Asked when the title or catalogue number changes, and again
// on Add. It only warns, because a second edition can share a title.
const addDup = { seq: 0, ok: null };        // ok: the CD you chose to add anyway next to
async function checkDup() {
  const f = $("#manualForm"), seq = ++addDup.seq, note = $("#dupNote");
  if (f.dataset.edit) return null;
  const q = new URLSearchParams(["title", "title_jp", "catalog_no"].map(k => [k, f.elements[k].value.trim()]));
  let m = null;
  try { m = (await api(`/api/cds/match?${q}`)).match; } catch { /* the check is a help; it never blocks adding */ }
  if (seq !== addDup.seq || !note.isConnected) return null;
  if (m && m.id === addDup.ok) m = null;
  const html = m ? `<p>${m.by === "catalog" ? "This catalogue number is already in your library:" : "You may already have this CD:"}
      <b>${esc(m.title)}</b>${m.catalog_no ? ` · ${esc(m.catalog_no)}` : ""}${m.owned ? " · owned" : ""}</p>
    <span><button type="button" class="btn" data-dup="open">Open that CD</button>
      <button type="button" class="btn" data-dup="add">Add anyway</button></span>` : "";
  if (note.dataset.id !== String(m ? m.id : "") || !m) { note.innerHTML = html; note.dataset.id = m ? m.id : ""; }
  return m;
}
$("#manualForm").addEventListener("change", e => { if (["title", "title_jp", "catalog_no"].includes(e.target.name)) checkDup(); });
// a runtime is a time: 64:12, 1:04:12, 64 min, 約64分, or one per disc: 63:52 / 62:00 (core/facts.py reads it).
// One that came from a source is left as it is until you change it
const ONE_TIME = String.raw`(?:約|approx\.?|~)?\s*(?:\d{1,3}(?::[0-5]\d){1,2}|\d{1,2}\s*(?:h|時間)(?:\s*\d{1,2}\s*(?:min|m|分)?)?|\d{1,4}(?:\s*(?:min(?:ute)?s?\.?|m|分)(?:\s*\d{1,2}\s*(?:sec|s|秒))?)?)`;
const RUNTIME = new RegExp(String.raw`^${ONE_TIME}(?:\s*[/+]\s*${ONE_TIME})*\s*$`, "i");
$("#manualForm").addEventListener("input", e => {
  if (e.target.name !== "runtime") return;
  const v = e.target.value.trim();
  e.target.setCustomValidity(!v || v === e.target.defaultValue || RUNTIME.test(v) ? "" : "Write the runtime like 64:12, 1:04:12 or 64 min; two discs like 63:52 / 62:00.");
});
$("#manualForm").addEventListener("click", e => {
  const b = e.target.closest("[data-dup]"); if (!b) return;
  const id = +$("#dupNote").dataset.id;
  if (b.dataset.dup === "open") return leaveAdd(() => openDetail(id));
  addDup.ok = id; $("#manualForm").requestSubmit();
});
$("#manualForm").addEventListener("submit", async e => {
  e.preventDefault();
  const f = e.target, btn = $("button[type=submit]", f);
  if (btn.disabled) return;
  btn.disabled = true;
  try {
    if (await checkDup()) { $('#dupNote [data-dup="open"]').focus(); return; }
    await saveManual(f);
  } finally { btn.disabled = false; }
});
async function saveManual(f) {
  const fd = new FormData(f);
  const body = {};
  for (const k of ["title", "title_jp", "title_romaji", "title_en", "series", "subseries", "label", "release_date", "catalog_no", "cd_type", "audience", "scenario", "illustrator",
                   "original_work", "original_author", "runtime", "cover_url", "notes"])
    body[k] = (fd.get(k) || "").trim() || null;
  body.notes = body.notes || "";
  body.genres = (fd.get("genres") || "").split(",").map(s => s.trim()).filter(Boolean);
  body.dummy_head = fd.get("dummy_head") === "on";
  body.owned = fd.get("owned") === "on";
  body.tags = (fd.get("tags") || "").split(",").map(s => s.trim()).filter(Boolean);
  body.voice_actors = readCast(fd.get("vas") || "");
  body.tracks = (fd.get("tracks") || "").split("\n").map(s => s.trim()).filter(Boolean).map((l, i) => {
    const m = /^(.*?)\s*[(（](\d{1,3}:\d{2}(?::\d{2})?)[)）]\s*$/.exec(l);
    return { no: i + 1, title: m ? m[1] : l, duration: m ? m[2] : null };
  });
  const groups = [];      // consecutive lines for the same store share one entry
  for (const l of (fd.get("bonuses") || "").split("\n").map(s => s.trim()).filter(Boolean)) {
    const m = /^([^:：]{1,60}?)\s*[:：]\s*(.+)$/.exec(l);
    const store = m ? m[1] : "", item = m ? m[2] : l;
    let g = groups.find(x => x.store === store);
    if (!g) groups.push(g = { store, items: [] });
    g.items.push(item);
  }
  body.bonuses = groups;
  if (f.dataset.edit) for (const k of Object.keys(body)) {
    const field = k === "voice_actors" ? "vas" : k;
    if (fd.get(field) === manualFirst.get(field)) delete body[k];
  }
  const file = f.cover_file.files[0];
  try {
    let cd;
    if (f.dataset.edit) {
      cd = await api(`/api/cds/${f.dataset.edit}`, { method: "PATCH", body });
      if (file) cd = await api(`/api/cds/${cd.id}/cover`, { method: "POST", body: { cover_data: await readFile(file) } });
      toast("Saved");
    } else {
      if (file) body.cover_data = await readFile(file);
      cd = await api("/api/cds", { method: "POST", body });
      toast(`Added “${cd.title}”`);
    }
    patchLocal(cd);
    closeAdd();
    openDetail(cd.id);
  } catch (err) { toast(err.message, true); }
}

// ------------------------------------------------------------ filters wiring
function saveFilters() { store.set("otome.filters", state.f); store.set("otome.view", state.view); }
function syncControls() {
  $("#q").value = state.f.q; $("#sort").value = state.f.sort; $("#group").value = state.f.group; $("#fOwned").value = state.f.owned; $("#fListen").value = state.f.listen || ""; $("#fDiff").value = state.f.diff || ""; $("#fFav").value = state.f.fav || ""; $("#fData").value = state.f.data || ""; $("#fTr").value = state.f.tr || "";
  $$("#viewSeg button").forEach(b => b.classList.toggle("on", b.dataset.view === state.view));
  $$("#langSeg button").forEach(b => { b.classList.toggle("on", b.dataset.lang === state.metaLang); b.setAttribute("aria-pressed", String(b.dataset.lang === state.metaLang)); });
}
const bind = (sel, key) => $(sel).addEventListener("change", e => { state.f[key] = e.target.value; saveFilters(); renderFacets(); renderList(); });
bind("#sort", "sort"); bind("#group", "group"); bind("#fLabel", "label"); bind("#fSeries", "series");
bind("#fVa", "va"); bind("#fType", "type"); bind("#fAudience", "audience"); bind("#fLen", "len"); bind("#fOwned", "owned"); bind("#fListen", "listen"); bind("#fDiff", "diff"); bind("#fFav", "fav"); bind("#fData", "data"); bind("#fTr", "tr");
let qTimer;
$("#q").addEventListener("input", e => { clearTimeout(qTimer); qTimer = setTimeout(() => { state.f.q = e.target.value; saveFilters(); renderList(); }, 120); });
$("#viewSeg").addEventListener("click", e => {
  const b = e.target.closest("button"); if (!b) return;
  state.view = b.dataset.view; saveFilters(); syncControls(); renderList();
});
$("#langSeg").addEventListener("click", e => {
  const b = e.target.closest("button"); if (!b) return;
  state.metaLang = b.dataset.lang; store.set("otome.metaLang", state.metaLang); syncControls(); renderList();
  if (current && !$("#detailOv").hidden) renderDetail();
  document.dispatchEvent(new CustomEvent("otome:lang"));
});
function applyLabels(hide) {
  $("#list").classList.toggle("labels-off", hide);
  $("#labelsBtn").setAttribute("aria-pressed", String(hide));
}
$("#labelsBtn").addEventListener("click", () => {
  const hide = $("#labelsBtn").getAttribute("aria-pressed") !== "true";
  store.set("otome.hideLabels", hide); applyLabels(hide);
});
function applyTokuten(hide) {
  state.hideTokuten = hide;
  $("#tokutenBtn").setAttribute("aria-pressed", String(hide));
}
$("#tokutenBtn").addEventListener("click", () => {
  const hide = !state.hideTokuten;
  store.set("otome.hideTokuten", hide); applyTokuten(hide); renderList();
});
function resetFilters() {
  state.f = { q: "", sort: state.f.sort, group: "", label: "", series: "", va: "", type: "", audience: "", len: "", tag: 0, owned: "", fav: "", data: "", listen: "", diff: "", tr: "" };
  saveFilters(); syncControls(); renderFacets(); renderList();
}
$("#resetBtn").addEventListener("click", resetFilters);
$("#addBtn").addEventListener("click", () => openAdd("series"));
$("#reloadBtn").addEventListener("click", () => load().then(() => toast("Library reloaded")).catch(e => toast(e.message, true)));
// wishlist membership is kept in state.wish so the drawer button knows; the Wishlist tab owns the rest
async function toggleWish(id) {
  const on = state.wish.has(id);
  try {
    await api(`/api/wishlist/${on ? "remove" : "add"}`, { method: "POST", body: { cd_id: id } });
    on ? state.wish.delete(id) : state.wish.add(id);
    if (current && current.id === id && !$("#detailOv").hidden) renderDetail();
    toast(on ? "Removed from the wishlist" : "Added to the wishlist — see the Wishlist tab");
  } catch (err) { toast(err.message, true); }
}
async function toggleFavorite(id) {
  const cd = state.cds.find(c => c.id === id);
  if (!cd) return;
  try {
    const saved = await api(`/api/cds/${id}`, { method: "PATCH", body: { favorite: !cd.favorite } });
    if (current && current.id === id) current = saved;
    patchLocal(saved);
    if (current && current.id === id && !$("#detailOv").hidden) renderDetail();
  } catch (err) { toast(err.message, true); }
}
$("#detail").addEventListener("click", e => {
  const h = e.target.closest("[data-fav]"); if (h) return toggleFavorite(+h.dataset.fav);
  const pl = e.target.closest(".d-tools [data-play]"); if (pl) showView("player", { cd: +pl.dataset.play });
});
$("#list").addEventListener("click", e => {
  const hb = !state.picking && e.target.closest("[data-fav]");
  if (hb) return toggleFavorite(+hb.dataset.fav);
  const pl = !state.picking && e.target.closest("[data-play]");
  if (pl) return showView("player", { cd: +pl.dataset.play });
  const a = e.target.closest("[data-act]");
  if (a?.dataset.act === "add") return openAdd("series");
  if (a?.dataset.act === "reset") return resetFilters();
  if (a?.dataset.act === "clear-q") { state.f.q = ""; saveFilters(); syncControls(); renderFacets(); renderList(); return $("#q").focus(); }
  const th = e.target.closest("[data-sort]");
  if (th) {
    const cls = th.closest("th").className;
    state.f.sort = th.dataset.sort; saveFilters(); syncControls(); renderList();
    return $(`#list th.${cls} button`)?.focus({ preventScroll: true });
  }
  if (a?.dataset.act === "more-cds") { listLimit += LIST_CHUNK; return renderList(); }
  // a label/series chip on a card filters the library to it
  const ch = e.target.closest("[data-chip]");
  if (ch && !selecting() && !e.shiftKey && !e.ctrlKey && !e.metaKey) {
    state.f[ch.dataset.chip] = ch.dataset.val;
    saveFilters(); renderFacets(); renderList();
    return;
  }
  const c = e.target.closest("[data-id]");
  if (!c) return;
  // the Select button or shift/ctrl+click starts a selection; while one is open, plain clicks add to it
  if (e.shiftKey || e.ctrlKey || e.metaKey || selecting()) pick(+c.dataset.id, e.shiftKey); else openDetail(+c.dataset.id);
});
$("#list").addEventListener("mousedown", e => { if (e.shiftKey && e.target.closest("[data-id]")) e.preventDefault(); });
$("#list").addEventListener("keydown", e => {
  if ((e.key !== "Enter" && e.key !== " ") || !e.target.matches(".card")) return;
  e.preventDefault();
  if (e.shiftKey || selecting()) pick(+e.target.dataset.id, e.shiftKey); else openDetail(+e.target.dataset.id);
});
document.addEventListener("keydown", e => {
  if (e.key !== "Escape") return;
  const over = OtomeFocus.escTop;          // the other files' windows close themselves
  if (over) return void ({ askOv: () => asking?.done(null), discardOv: keepEditing, activityPanel: closeActivity, sugOv: closeSuggest, delOv: closeDel, metaOv: closeMeta,
    coverOv: closeCoverFind, detailOv: leaveDetail, addOv: () => leaveAdd(), bulkOv: leaveBulk, retxOv: closeRetx, collOv: closeColl, dupOv: closeDupes })[over.id]?.();
  if (selecting()) clearSel();
});

// ------------------------------------------------------------ multi-select + bulk edit
function renderSelBar() {
  const n = state.sel.size;
  $("#selBar").hidden = !selecting();
  $("#selCount").textContent = `${n} selected`;
  for (const b of $$("#selBar [data-sel]")) if (!["all", "unmatched", "clear", "llm-cog"].includes(b.dataset.sel)) b.disabled = !n;     // nothing chosen yet, nothing to act on
  if (!selecting()) { pickFrom = 0; $(".sel-more").open = false; }
  markPicked();
  document.body.classList.toggle("picking", state.picking);
  $("#selectBtn").setAttribute("aria-pressed", String(selecting()));
}
// a screen reader hears which CDs are chosen while you are choosing
function markPicked() {
  const on = selecting();
  for (const el of $$("#list .card, #list .t")) {
    const id = +(el.dataset.id || el.dataset.row), sel = state.sel.has(id);
    if (el.matches(".t")) { if (on) el.setAttribute("aria-pressed", String(sel)); else el.removeAttribute("aria-pressed"); }
    else { el.dataset.name ??= el.getAttribute("aria-label"); el.setAttribute("aria-label", el.dataset.name + (on ? (sel ? ", selected" : ", not selected") : "")); }
  }
}
// Shift picks everything between the last CD you picked and this one, in the order shown
let pickFrom = 0;
function pick(id, range) {
  const ids = range && pickFrom ? [...new Set($$("#list [data-id]").map(el => +el.dataset.id))] : [];
  const a = ids.indexOf(pickFrom), b = ids.indexOf(id);
  pickFrom = id;
  if (a < 0 || b < 0 || a === b) return toggleSel(id);
  for (const x of ids.slice(Math.min(a, b), Math.max(a, b) + 1)) state.sel.add(x);
  $$("#list [data-id]").forEach(el => el.classList.toggle("sel", state.sel.has(+el.dataset.id)));
  renderSelBar();
}
// picking: started with the Select button, so it stays open even with nothing chosen
function selecting() { return state.picking || state.sel.size > 0; }
function endPicking() { state.picking = false; renderSelBar(); }
$("#selectBtn").addEventListener("click", () => { if (selecting()) return clearSel(); state.picking = true; renderSelBar(); });
function toggleSel(id) {
  if (state.sel.has(id)) state.sel.delete(id); else state.sel.add(id);
  $$(`#list [data-id="${id}"]`).forEach(el => el.classList.toggle("sel", state.sel.has(id)));
  renderSelBar();
}
// Transcribe selected: queue every track without subtitles in each selected CD (same as the Transcription tab's
// "Transcribe missing in N CDs"); CDs with no audio folder linked are skipped and named.
// When some selected CDs already have subtitles, ask first: fill the gaps only, or re-transcribe all of them
// (a re-run replaces their .srt files, keeping the old ones under Variants when the model has changed).
const retx = { btn: null, linked: [], nofolder: 0 };    // what the dialog will run on if confirmed
async function transcribeSelected(btn) {
  const cds = state.cds.filter(c => state.sel.has(c.id));
  const linked = cds.filter(c => c.audio_dir), nofolder = cds.length - linked.length;
  if (!linked.length) return toast("None of the selected CDs has an audio folder linked — link one in the Transcription tab first.", true);
  // the library-wide scan can still be running after startup: ask about just these CDs, so the question below is right
  const unknown = linked.filter(c => !state.overview[c.id]).map(c => c.id);
  if (unknown.length) {
    btn.disabled = true;
    try {
      const ov = (await api(`/api/transcription/overview?ids=${unknown.join(",")}`, { timeout: 120000 })).cds;
      Object.assign(state.overview, ov);
    } catch { /* decide with what is already known */ }
    finally { btn.disabled = false; }
  }
  const done = linked.filter(c => (state.overview[c.id] || {}).done > 0);
  if (!done.length) return runTranscribeSelected(btn, linked, nofolder);
  openRetx(btn, linked, done, nofolder);
}
function openRetx(btn, linked, done, nofolder) {
  const tracks = done.reduce((n, c) => n + (state.overview[c.id].done || 0), 0);
  const n = linked.length, d = done.length, none = n - d;
  // a CD whose job is already running would only come back "already being transcribed": say so and leave it out
  const busy = new Set(window.OtomeAudio?.liveCdIds?.() || []);
  const idle = linked.filter(c => !busy.has(c.id)), skipped = n - idle.length;
  $("#retxInfo").textContent = [
    n === 1 ? `This CD already has ${tracks} track${tracks === 1 ? "" : "s"} of subtitles.`
      : `${d} of the ${n} selected CDs already have subtitles (${tracks} track${tracks === 1 ? "" : "s"} among them).${none ? ` ${none} ${none === 1 ? "has" : "have"} none yet.` : ""}`,
    nofolder ? ` ${nofolder} more selected CD${nofolder === 1 ? " has" : "s have"} no audio folder linked and will be skipped.` : "",
    skipped ? ` ${skipped} CD${skipped === 1 ? " is" : "s are"} already transcribing and will be skipped.` : "",
  ].join("");
  retx.btn = btn; retx.linked = idle; retx.nofolder = nofolder;
  $("#retxOv").hidden = false;
  document.body.style.overflow = "hidden";
  $('#retxOv [data-retx="no"]').focus();      // Enter must not overwrite anything by accident
}
function closeRetx() { $("#retxOv").hidden = true; document.body.style.overflow = ""; }
async function runTranscribeSelected(btn, linked, nofolder = 0, force = false) {
  if (!linked.length) return toast("Nothing to transcribe.", true);
  btn.disabled = true;
  let started = 0, complete = 0, busy = 0; const errs = [];
  for (const cd of linked) {
    try { await api(`/api/cds/${cd.id}/transcribe`, { method: "POST", body: force ? { force: true } : {} }); started++; }
    catch (err) {
      if (/already being transcribed/i.test(err.message)) busy++;
      else if (/already has a transcript|Every track/i.test(err.message)) complete++;
      else errs.push(`${cd.title}: ${err.message}`);
    }
  }
  btn.disabled = false;
  if (errs.length) console.warn("Transcribe selected", errs);
  toast([started && `Queued ${started} CD${started === 1 ? "" : "s"} for ${force ? "re-" : ""}transcription`,
    complete && `${complete} already subtitled`, busy && `${busy} already transcribing`,
    nofolder && `${nofolder} with no audio folder`, errs.length && `${errs.length} failed (${errs[0]})`]
    .filter(Boolean).join(" · ") || "Nothing to do", !!errs.length);
  if (started && window.OtomeAudio?.pollJobs) { window.OtomeAudio.pollJobs(); loadOverview(); }   // Transcription tab's queue and progress
}
$("#retxOv").addEventListener("mousedown", e => { if (e.target.id === "retxOv") closeRetx(); });   // a click beside the dialog cancels
$("#retxOv").addEventListener("click", e => {
  const ans = e.target.closest("[data-retx]")?.dataset.retx;
  if (!ans) return;
  const { btn, linked, nofolder } = retx;
  closeRetx();
  if (ans !== "no") runTranscribeSelected(btn, linked, nofolder, ans === "all");
});
async function markFinishedSelected() {
  const ids = [...state.sel];
  if (!ids.length) return;
  const done = await setListen(ids, "finished");
  if (done) toast(`Marked ${ids.length} CD${ids.length === 1 ? "" : "s"} as finished`);
}
function clearSel() {
  if ($("#selBar").contains(document.activeElement)) $("#selectBtn").focus();     // the bar is about to go
  state.picking = false; state.sel.clear(); $$("#list .sel").forEach(el => el.classList.remove("sel")); renderSelBar(); }
$("#selBar").addEventListener("click", e => {
  const act = e.target.closest("[data-sel]")?.dataset.sel;
  if (act === "clear") clearSel();
  if (act === "all") { state.cds.filter(matches).forEach(cd => state.sel.add(cd.id)); renderList(); renderSelBar(); }
  if (act === "unmatched") {
    const um = state.cds.filter(c => matches(c) && isUnmatched(c));
    um.forEach(cd => state.sel.add(cd.id)); renderList(); renderSelBar();
    if (!um.length) toast("Every CD shown is already linked to a source.");
  }
  if (act === "meta") openMeta([...state.sel]);
  if (act === "transcribe") transcribeSelected(e.target.closest("[data-sel]"));
  if (act === "llm") window.OtomeBulkLlm?.run(state.cds.filter(c => state.sel.has(c.id)), e.target.closest("[data-sel]"));
  if (act === "llm-cog") window.OtomeBulkLlm?.openCog();
  if (act === "heard") markFinishedSelected();
  if (act === "zip") window.OtomeZip.openMany(state.cds.filter(c => state.sel.has(c.id)));
  if (act === "edit") openBulk();
  if (act === "delete") openDel();
});

// Deleting: a safety backup first (no backup = ask again), then the server deletes them at once. It keeps what it needs
// to put them back (db.delete_cds), which is what Undo asks for.
let delIds = [], delNoBackup = false;
const UNDO_MS = 10000;
const recount = () => { state.stats = { total: state.cds.length, owned: state.cds.filter(c => c.owned).length }; };
const redrawLibrary = () => { renderSelBar(); renderHead(); renderFacets(); renderList(); };
const nCds = n => `${n} CD${n === 1 ? "" : "s"}`;
function openDel(ids = null, info = null) {
  delIds = ids || [...state.sel];
  const n = delIds.length;
  if (!n) return;
  delNoBackup = false;
  $("#delTitle").textContent = n === 1 ? "Delete this CD?" : `Delete ${nCds(n)}?`;
  $("#delInfo").textContent = info || `${n === 1 ? "It" : "They"} will be deleted from your library, with ${n === 1 ? "its rating" : "their ratings"} and notes.`;
  $("#delWarn").hidden = true;
  $("#delUndo").textContent = `You can undo it for ${UNDO_MS / 1000} seconds.`;
  api("/api/backup").then(st => {
    if (!st.enabled) $("#delUndo").textContent = `You can undo it for ${UNDO_MS / 1000} seconds. After that it can't be brought back: automatic backups are off.`;
    else $("#delUndo").textContent = `You can undo it for ${UNDO_MS / 1000} seconds. After that, Maintenance → Backup can restore the library from a backup.`;
  }).catch(() => {});
  $("#delIgnore").checked = false;
  const yes = $('#delOv [data-del="yes"]');
  yes.disabled = false; yes.textContent = `Delete ${nCds(n)}`;
  $("#delOv").hidden = false;
  document.body.style.overflow = "hidden";
  $('#delOv [data-del="no"]').focus();
}
function closeDel() { $("#delOv").hidden = true; document.body.style.overflow = $("#detailOv").hidden ? "" : "hidden"; }
$("#delOv").addEventListener("mousedown", e => { if (e.target.id === "delOv") closeDel(); });
$("#delOv").addEventListener("click", async e => {
  const ans = e.target.closest("[data-del]")?.dataset.del;
  if (ans === "no") return closeDel();
  if (ans !== "yes") return;
  const btn = e.target.closest("button"), ids = delIds;
  if (!delNoBackup) {
    btn.disabled = true; btn.textContent = "Backing up…";
    let r;
    try { r = await api("/api/backup/before", { method: "POST", body: { action: ids.length > 1 ? "bulk-delete" : "delete", ids }, timeout: 600000 }); }
    catch (err) { r = { state: "failed", message: err.message }; }
    if ($("#delOv").hidden || delIds !== ids) return;        // cancelled while the backup ran
    btn.disabled = false;
    if (r.state === "failed") {
      delNoBackup = true;
      $("#delWarn").textContent = `No backup could be made first: ${String(r.message).replace(/[.\s]*$/, ".")} If you delete anyway, you can only undo it for the next ${UNDO_MS / 1000} seconds.`;
      $("#delWarn").hidden = false;
      btn.textContent = "Delete without a backup";
      return $('#delOv [data-del="no"]').focus();
    }
  }
  btn.disabled = true; btn.textContent = "Deleting…";
  let gone;
  try { gone = (await api("/api/cds/delete", { method: "POST", body: { ids, ignore: $("#delIgnore").checked } })).deleted; }
  catch (err) { btn.disabled = false; btn.textContent = "Try again"; return toast(`${err.message} — nothing was deleted`, true); }
  if (delIds === ids) closeDel();
  offerUndo(ids, gone);
});
function offerUndo(ids, gone) {
  dropLocal(new Set(ids));
  ids.forEach(id => state.sel.delete(id));
  endPicking();
  if (current && ids.includes(current.id)) leaveDetail();
  recount(); redrawLibrary();
  document.dispatchEvent(new CustomEvent("otome:cds"));       // an open Browse page lists it no more
  if (!gone.length) return toast(`${ids.length === 1 ? "That CD wasn't" : "Those CDs weren't"} in your library any more.`, true);
  toastAction(gone.length === 1 ? `Deleted “${gone[0].title}”` : `Deleted ${nCds(gone.length)}`, "Undo", () => undoDelete(gone), UNDO_MS, () => {}).focus();
}
async function undoDelete(gone) {
  let back;
  try {
    back = (await api("/api/cds/restore", { method: "POST", body: { ids: gone.map(c => c.id) } })).restored;
    await load();
  } catch (err) { return toastAction(`${err.message} — not restored yet`, "Try again", () => undoDelete(gone), UNDO_MS * 3, () => {}); }
  const twice = back.filter(c => c.again).length;
  if (!back.length) toast("It's too late to undo that. Maintenance → Backup can restore the library from a backup.", true);
  else toast((back.length === 1 ? "CD restored" : `${nCds(back.length)} restored`)
    + (twice ? `. ${back.length === 1 ? "You had imported it again, so it's" : `You had imported ${twice} again, so ${twice === 1 ? "that one is" : "those are"}`} in your library twice now` : ""));
  $(`#list .card[data-id="${gone[0].id}"], #list [data-row="${gone[0].id}"]`)?.focus();       // Undo hands the keyboard back to the CD
}
// a game-tokuten CD is in the hidden list, every other one in the library's
function dropLocal(ids) {
  state.cds = state.cds.filter(c => !ids.has(c.id));
  state.hiddenCds = (state.hiddenCds || []).filter(c => !ids.has(c.id));
}

// ------------------------------------------------------------ search for metadata (selected CDs)
// "Unmatched": typed in by hand, an import-file row, or made from a scanned folder — no online entry linked.
// Import-file rows and Main Collection imports keep their source once matched; the match shows as a
// "… entry" link (the "DLsite page" link comes from the RJ code in the folder name, not from a match).
const isUnmatched = cd => !cd.source
  || ((cd.source === "myimport" || cd.source === "folder") && !(cd.links || []).some(l => / entry$/.test(l.label || "")));
// fields: per "cdId:candidate" the fields where the found version replaces the CD's own (default: keep the CD's)
const meta = { ids: [], job: null, timer: null, choice: {}, ticked: new Set(), applying: false, online: true, fields: {}, open: new Set() };
function openMeta(ids) {
  Object.assign(meta, { ids, job: null, choice: {}, ticked: new Set(), applying: false, fields: {}, open: new Set() });
  meta.online = store.get("otome.metaOnline", true);
  const unmatched = state.cds.filter(c => ids.includes(c.id) && isUnmatched(c)).length;
  $("#metaOut").innerHTML = `
    <p>Look up <b>${ids.length} CD${ids.length === 1 ? "" : "s"}</b>${unmatched < ids.length ? ` (${unmatched} unmatched)` : ""} in the local catalogs${meta.online ? " and online sources" : ""},
      the same way <i>Scan folder to add</i> matches folders: by catalogue no., title, series volume, character and voice actor.</p>
    <p class="hint">Nothing changes until you review the matches and press Apply. Applying only fills fields that are empty — titles, notes,
      ownership and anything you typed stay as they are.</p>
    <div class="opts" style="margin-top:14px"><label><input type="checkbox" data-mopt="online" ${meta.online ? "checked" : ""}> Also search online sources (slower — about 3 s per CD)</label></div>
    <div class="actions"><button class="btn" data-close>Cancel</button><button class="btn primary" data-mact="start">Search</button></div>`;
  $("#metaOv").hidden = false; document.body.style.overflow = "hidden";
}
function closeMeta() {
  clearTimeout(meta.timer);
  if (meta.job && meta.job.state === "running") api("/api/metadata/cancel", { method: "POST", body: { job_id: meta.job.id } }).catch(() => {});
  $("#metaOv").hidden = true;
  if ($("#collOv").hidden) document.body.style.overflow = "";
  else pollColl();      // opened from the Main Collection panel: refresh its counts after any matches applied
}
async function startMeta() {
  busy($("#metaOut"), `Starting the search…`);
  try {
    meta.job = await api("/api/metadata/search", { method: "POST", body: { ids: meta.ids, online: meta.online } });
    pollMeta();
  } catch (err) { $("#metaOut").innerHTML = `<div class="err">${esc(err.message)}</div>`; }
}
async function pollMeta() {
  clearTimeout(meta.timer);
  if (!meta.job || $("#metaOv").hidden) return;
  try {
    const job = await api(`/api/jobs/${meta.job.id}`);
    for (const r of job.results) {     // tick the scanner's confident matches that add something, once
      if (r.cd_id in meta.choice) continue;
      meta.choice[r.cd_id] = 0;
      const c = r.candidates[0];
      if (c && c.sure && c.changes.length) meta.ticked.add(r.cd_id);
    }
    meta.job = job;
    if (!meta.applying) renderMeta();
    if (job.state === "running") meta.timer = setTimeout(pollMeta, 1000);
  } catch (err) { toast(err.message, true); meta.timer = setTimeout(pollMeta, 4000); }
}
const metaPick = r => (r.candidates || [])[meta.choice[r.cd_id] || 0];
const metaFields = r => meta.fields[`${r.cd_id}:${meta.choice[r.cd_id] || 0}`] || {};
const replacing = r => Object.keys(metaFields(r)).filter(f => metaFields(r)[f] === "theirs");
const fillable = r => !!(metaPick(r) && (metaPick(r).changes.length || replacing(r).length));
function metaValueHTML(field, v) {
  if (field === "cover") return `<img class="dup-cover" src="${esc(/^https?:/i.test(v) ? safeUrl(v) : `/covers/${encodeURIComponent(v)}`)}" alt="" onerror="this.style.visibility='hidden'">`;
  return dupValueHTML(field, v);
}
function metaDiffHTML(r, c) {
  const diffs = c.conflicts || [];
  if (!diffs.length) return "";
  const picks = metaFields(r), n = replacing(r).length;
  return `<details class="m-diff" data-mopen="${r.cd_id}" ${meta.open.has(r.cd_id) ? "open" : ""}>
    <summary>${diffs.length} field${diffs.length === 1 ? "" : "s"} differ${diffs.length === 1 ? "s" : ""} from yours${n ? ` · <b>${n} replaced</b>` : " · keeping yours"}</summary>
    <div class="dup-conf">${diffs.map(d => {
      const theirs = picks[d.field] === "theirs", name = `m${r.cd_id}-${d.field}`;
      return `<fieldset><legend>${esc(d.label)}</legend>
        <label class="dup-opt"><input type="radio" name="${name}" data-mfield="${esc(d.field)}" data-cd="${r.cd_id}" value="ours" ${theirs ? "" : "checked"} ${meta.applying ? "disabled" : ""}>
          <span><small class="muted">Yours (keep)</small><br>${metaValueHTML(d.field, d.ours)}</span></label>
        <label class="dup-opt"><input type="radio" name="${name}" data-mfield="${esc(d.field)}" data-cd="${r.cd_id}" value="theirs" ${theirs ? "checked" : ""} ${meta.applying ? "disabled" : ""}>
          <span><small class="muted">Found on ${esc(c.source_name)}</small><br>${metaValueHTML(d.field, d.theirs)}</span></label></fieldset>`;
    }).join("")}
    ${diffs.length > 1 ? `<div class="m-diff-all"><button class="link-btn" data-mall="ours" data-cd="${r.cd_id}">Keep all mine</button>
      <button class="link-btn" data-mall="theirs" data-cd="${r.cd_id}">Use all found</button></div>` : ""}</div></details>`;
}
function metaRowHTML(r) {
  const cands = r.candidates || [], i = meta.choice[r.cd_id] || 0, c = cands[i];
  const ours = `<div class="m-ours">${r.cover_path ? `<img src="/covers/${encodeURIComponent(r.cover_path)}" alt="">` : `<div class="noimg"></div>`}
    <div><div class="t">${esc(r.title)}</div>${r.title_jp && r.title_jp !== r.title ? `<div class="m">${esc(r.title_jp)}</div>` : ""}</div></div>`;
  const find = `<button class="link-btn m-find" data-mfind="${r.cd_id}" ${meta.applying ? "disabled" : ""}>🔎 Search myself</button>`;
  const dupOf = (r.in_library || [])[0];
  if (!c && dupOf && !r.error) return `<div class="mrow dim"><span></span>${ours}<div class="m-none">
    Already in your library as “${esc(dupOf.title)}”${r.in_library.length > 1 ? ` (+${r.in_library.length - 1} more)` : ""}
    <button class="link-btn" data-mremove="${r.cd_id}" data-into="${dupOf.id}" ${meta.applying ? "disabled" : ""}>Remove this entry</button> ${find}</div></div>`;
  if (!c) return `<div class="mrow dim"><span></span>${ours}<div class="m-none">${r.error ? `<span class="err-inline">${esc(r.error)}</span>` : r.manual ? `Nothing found for “${esc(r.manual)}”` : "No match found"} ${find}</div></div>`;
  const nothing = !c.changes.length && !(c.conflicts || []).length, rep = replacing(r);
  const badge = c.sure ? `<span class="score sure">Match</span>` : `<span class="score maybe">Possible match</span>`;
  return `<div class="mrow${nothing ? " dim" : ""}">
    <input type="checkbox" data-mpick="${r.cd_id}" ${meta.ticked.has(r.cd_id) ? "checked" : ""} ${nothing || meta.applying ? "disabled" : ""} aria-label="Use this match for ${esc(r.title)}">
    ${ours}
    <div class="m-cand">
      ${safeUrl(c.cover_url) ? `<img loading="lazy" src="${esc(safeUrl(c.cover_url))}" alt="" onerror="this.style.visibility='hidden'">` : `<div class="noimg"></div>`}
      <div>
        <div class="t">${esc(c.title)}${safeUrl(c.source_url) ? ` <a class="m-link" href="${esc(safeUrl(c.source_url))}" target="_blank" rel="noopener noreferrer" title="Open the source page">↗</a>` : ""}</div>
        ${c.title_jp && c.title_jp !== c.title ? `<div class="m">${esc(c.title_jp)}</div>` : ""}
        <div class="m">${esc([c.source_name, fmtDate(c.release_date), c.label, c.catalog_no].filter(Boolean).join(" · "))}${c.voice_actors.length ? ` · <span class="va">${esc(c.voice_actors.join(", "))}</span>` : ""}</div>
        <div class="m">${badge} <span class="muted">${esc((c.why || []).join(", "))}</span></div>
        <div class="m-fill">${nothing ? "Nothing new — this CD already has these details." : c.changes.length ? `Fills in: ${c.changes.map(esc).join(" · ")}` : "Nothing empty to fill."}</div>
        ${rep.length ? `<div class="m-fill m-rep">Replaces: ${rep.map(f => esc((c.conflicts.find(d => d.field === f) || {}).label || f)).join(" · ")}</div>` : ""}
        <div class="m">${find}${r.manual ? ` <span class="muted">searched for “${esc(r.manual)}”</span>` : ""}</div>
        ${cands.length > 1 ? `<select data-malt="${r.cd_id}" ${meta.applying ? "disabled" : ""} aria-label="Other matches">${cands.map((x, n) =>
          `<option value="${n}" ${n === i ? "selected" : ""}>${esc(x.title)} — ${esc(x.source_name)}${x.why && x.why.length ? ` (${esc(x.why.join(", "))})` : ""}</option>`).join("")}</select>` : ""}
      </div>
    </div>${metaDiffHTML(r, c)}</div>`;
}
function renderMeta() {
  const job = meta.job, out = $("#metaOut");
  if (!job) return;
  const running = job.state === "running", res = job.results;
  const pct = Math.round(100 * job.done / Math.max(job.total, 1));
  const found = res.filter(r => r.candidates.length).length;
  const n = meta.ticked.size, canFill = res.filter(fillable).length;
  const notes = Object.values(job.notes || {});
  // keep the reader's place while results stream in
  const body = out.closest(".mbody"), top = body.scrollTop;
  out.innerHTML = `
    <div class="banner"><span class="ico">🔎</span>
      <span class="what">${running ? (job.phase ? esc(job.phase) : `Searching ${Math.min(job.done + 1, job.total)} of ${job.total}…`) :
        job.state === "cancelled" ? "Search stopped" : job.state === "error" ? "Search failed" : "Search finished"}<span class="found">${found} of ${res.length} with a match</span></span>
      ${running ? `<button class="btn ghost" data-mact="stop">Stop</button>` : ""}
      <button class="btn primary go" data-mact="apply" ${n && !meta.applying ? "" : "disabled"}>${meta.applying ? `<span class="spin"></span>` : n ? `Apply ${n}` : "Nothing ticked"}</button></div>
    ${running ? `<div class="progress"><div style="width:${pct}%"></div></div>${job.current ? `<p class="hint" style="margin-top:-4px">Now: ${esc(job.current)}</p>` : ""}` : ""}
    ${job.error ? `<div class="err">${esc(job.error)}</div>` : ""}
    ${(job.sources || []).length ? `<p class="hint">Searched: ${esc(job.sources.join(", "))}.</p>` : ""}
    ${notes.length ? `<p class="hint">⚠ ${esc(notes.join(" "))}</p>` : ""}
    ${canFill ? `<div class="opts" style="margin-top:12px">
      <label><input type="checkbox" data-mact="all" ${n === canFill ? "checked" : ""} ${meta.applying ? "disabled" : ""}> Tick every match that adds something (${canFill})</label>
      <label title="When several sites list the same CD (same catalogue no., or same title and volume), the others fill whatever the picked one doesn't have"><input type="checkbox" data-mopt="merge" ${store.get("otome.metaMerge", true) ? "checked" : ""}> Also fill gaps from other sites' entries for the same CD</label></div>` : ""}
    <div class="m-list">${res.map(metaRowHTML).join("")}</div>`;
  body.scrollTop = top;
}
$("#metaOv").addEventListener("mousedown", e => { if (e.target.id === "metaOv") closeMeta(); });
// remember which "fields differ" sections are open, since results re-render while the search runs
$("#metaOv").addEventListener("toggle", e => {
  const d = e.target.closest?.("[data-mopen]");
  if (d) d.open ? meta.open.add(+d.dataset.mopen) : meta.open.delete(+d.dataset.mopen);
}, true);
$("#metaOv").addEventListener("click", async e => {
  if (e.target.closest("[data-close]")) return closeMeta();
  const all = e.target.closest("button[data-mall]");
  if (all && !meta.applying) {
    const id = +all.dataset.cd, r = meta.job.results.find(x => x.cd_id === id);
    meta.fields[`${id}:${meta.choice[id] || 0}`] = Object.fromEntries(metaPick(r).conflicts.map(d => [d.field, all.dataset.mall]));
    if (all.dataset.mall === "theirs") meta.ticked.add(id); else if (!fillable(r)) meta.ticked.delete(id);
    return renderMeta();
  }
  const find = e.target.closest("button[data-mfind]");
  if (find && !find.disabled) return findMeta(+find.dataset.mfind, find);
  const rm = e.target.closest("button[data-mremove]");
  if (rm && !rm.disabled) return removeDuplicateEntry(+rm.dataset.mremove, +rm.dataset.into, rm);
  const b = e.target.closest("button[data-mact]");
  if (!b || b.disabled) return;
  if (b.dataset.mact === "start") return startMeta();
  if (b.dataset.mact === "stop") { await api("/api/metadata/cancel", { method: "POST", body: { job_id: meta.job.id } }); return; }
  if (b.dataset.mact === "apply") return applyMeta();
});
$("#metaOv").addEventListener("change", e => {
  const t = e.target;
  if (t.dataset.mopt === "online") { meta.online = t.checked; store.set("otome.metaOnline", t.checked); return; }
  if (t.dataset.mopt === "merge") { store.set("otome.metaMerge", t.checked); return; }
  if (t.dataset.mfield) {
    const id = +t.dataset.cd, r = meta.job.results.find(x => x.cd_id === id), key = `${id}:${meta.choice[id] || 0}`;
    (meta.fields[key] ||= {})[t.dataset.mfield] = t.value;
    if (t.value === "theirs") meta.ticked.add(id);
    else if (!fillable(r)) meta.ticked.delete(id);
  } else if (t.dataset.mpick) { const id = +t.dataset.mpick; t.checked ? meta.ticked.add(id) : meta.ticked.delete(id); }
  else if (t.dataset.malt) {
    const id = +t.dataset.malt;
    meta.choice[id] = +t.value;
    fillable(meta.job.results.find(r => r.cd_id === id)) ? meta.ticked.add(id) : meta.ticked.delete(id);
  } else if (t.dataset.mact === "all") {
    meta.ticked.clear();
    if (t.checked) for (const r of meta.job.results) if (fillable(r)) meta.ticked.add(r.cd_id);
  } else return;
  renderMeta();
});
// typed search for one CD when the automatic match found nothing or the wrong thing
async function findMeta(id, btn) {
  const r = meta.job.results.find(x => x.cd_id === id);
  const q = await askText("Search for this CD\nIn the catalogs and online sources, by title, series, catalogue no. or a page link.", r.manual || r.title_jp || r.title);
  if (!q || !q.trim()) return;
  const label = btn.textContent;
  btn.disabled = true; btn.innerHTML = `<span class="spin"></span>`;
  try {
    const res = await api("/api/metadata/find", { method: "POST", timeout: 60000,
      body: { job_id: meta.job.id, cd_id: id, q: q.trim(), online: meta.online } });
    if (res.errors?.length) toast(`No answer from ${sourceErrors(res.errors)}`, true);
    meta.job.results = meta.job.results.map(x => x.cd_id === id ? res.row : x);
    meta.choice[id] = 0;
    for (const k of Object.keys(meta.fields)) if (k.startsWith(`${id}:`)) delete meta.fields[k];
    meta.ticked.delete(id);       // chosen by hand: the user ticks it after checking
    if (!res.row.candidates.length) toast("Nothing found — try fewer words or the Japanese title.", true);
    else toast(`${res.row.candidates.length} found — check the match, then tick it.`);
  } catch (err) { toast(err.message, true); }
  finally { btn.disabled = false; btn.textContent = label; renderMeta(); }
}
// "Already in library": merge this CD into the one that already is the found entry. Its folder, links,
// notes and rating move over; no files are deleted.
async function removeDuplicateEntry(id, into, btn) {
  const r = meta.job.results.find(x => x.cd_id === id), other = (r.in_library || []).find(x => x.id === into);
  if (!await ask(`Remove “${r.title}” and keep “${other ? other.title : "the library CD"}”?

` +
               "Its audio folder, links, notes and rating move over to the kept CD. No files are deleted.", "Remove", true)) return;
  btn.disabled = true;
  try {
    const cd = await api("/api/duplicates/merge", { method: "POST", body: { ids: [into, id], keep: into } });
    delete cd.folder_report;
    state.cds = state.cds.filter(c => c.id !== id);
    patchLocal(cd);
    meta.job.results = meta.job.results.filter(x => x.cd_id !== id);
    meta.ticked.delete(id);
    toast(`Removed — merged into “${cd.title}”.`);
  } catch (err) { toast(err.message, true); btn.disabled = false; }
  finally { renderMeta(); }
}
async function applyMeta() {
  const choices = [...meta.ticked].map(id => ({ cd_id: id, index: meta.choice[id] || 0,
    fields: meta.fields[`${id}:${meta.choice[id] || 0}`] || {} }));
  if (!choices.length) return;
  clearTimeout(meta.timer);
  if (meta.job.state === "running") await api("/api/metadata/cancel", { method: "POST", body: { job_id: meta.job.id } }).catch(() => {});
  meta.applying = true; renderMeta();
  try {
    let job = await api("/api/metadata/apply", { method: "POST", body: { job_id: meta.job.id, choices, merge_same: store.get("otome.metaMerge", true) } });
    while (job.state === "running") { await new Promise(r => setTimeout(r, 500)); job = await api(`/api/jobs/${job.id}`); }
    const count = a => job.results.filter(r => r.action === a).length;
    const errs = job.results.filter(r => r.action === "error");
    toast([count("updated") && `Filled in ${count("updated")} CD${count("updated") === 1 ? "" : "s"}`,
      count("skipped") && `${count("skipped")} had nothing new`, errs.length && `${errs.length} failed`].filter(Boolean).join(" · ") || "Done", !!errs.length);
    if (errs.length) console.warn("Metadata errors", errs);
    meta.job = null;
    closeMeta(); clearSel();
    await load();
  } catch (err) { toast(err.message, true); meta.applying = false; renderMeta(); }
}

const BULK_TEXT = [["series", "Series", "bdlSeries"], ["subseries", "Sub-series", "bdlSubseries"],
  ["label", "Label", "bdlLabel"], ["release_date", "Release date", "", "YYYY-MM-DD"],
  ["scenario", "Scenario"], ["illustrator", "Illustrator"],
  ["original_work", "Based on"], ["original_author", "Original author"]];
const BULK_PICKS = [["cd_type", "Type", CD_TYPES], ["audience", "Audience", AUDIENCES]];
const BULK_LISTS = [["tags", "Tags", "BL, or your own"], ["genres", "Genre", "Comedy, Romance"],
  ["voice_actors", "Voice actors", "Name / 日本語名, …"]];
const selectedCds = () => state.cds.filter(c => state.sel.has(c.id));
// the one value every selected CD shares, or undefined when they differ
function common(cds, get) {
  const vals = [...new Set(cds.map(c => JSON.stringify(get(c) ?? null)))];
  return vals.length === 1 ? JSON.parse(vals[0]) : undefined;
}
function openBulk() {
  const cds = selectedCds();
  if (!cds.length) return;
  $("#bulkTitle").textContent = `Edit ${cds.length} CD${cds.length === 1 ? "" : "s"}`;
  const text = ([k, label, list, ph]) => {
    const v = common(cds, c => c[k]);
    return `<label>${label}<input name="${k}" ${list ? `list="${list}"` : ""} value="${esc(v ?? "")}"
      ${v === undefined ? `class="mixed" placeholder="Mixed — leave to keep"` : ph ? `placeholder="${ph}"` : ""}></label>`;
  };
  const picks = ([k, label, values]) => {
    const v = common(cds, c => c[k]);
    return `<label>${label}<select name="${k}"><option value="">${v === undefined ? "Mixed — keep" : `Keep (${esc(v || "not set")})`}</option>
      ${values.map(x => `<option>${esc(x)}</option>`).join("")}<option value="${NOT_SET}">Not set</option></select></label>`;
  };
  const lists = ([k, label, ph]) => `<label>${label} <span class="hint">comma-separated</span><div class="bulk-list">
      <select name="${k}_mode"><option value="add">Add</option><option value="remove">Remove</option><option value="replace">Replace with</option></select>
      <input name="${k}" placeholder="${esc(ph)}"></div></label>`;
  const tri = (k, label, yes, no) => {
    const v = common(cds, c => !!c[k]);
    return `<label>${label}<select name="${k}"><option value="">${v === undefined ? "Mixed — keep" : `Keep (${v ? yes : no})`}</option>
      <option value="1">${yes}</option><option value="0">${no}</option></select></label>`;
  };
  $("#bulkForm").innerHTML = `${BULK_TEXT.map(text).join("")}
    ${BULK_PICKS.map(picks).join("")}
    ${BULK_LISTS.map(lists).join("")}
    ${tri("owned", "In my collection", "Owned", "Not owned")}
    ${tri("dummy_head", "Dummy-head mic", "Yes", "No")}
    <label>Rating<select name="rating"><option value="">Keep</option><option value="0">No rating</option>
      ${[1, 2, 3, 4, 5].map(n => `<option value="${n}">${"★".repeat(n)}</option>`).join("")}</select></label>
    <label class="full">Notes<div class="bulk-list"><select name="notes_mode"><option value="append">Add to end</option><option value="replace">Replace with</option></select>
      <input name="notes" placeholder="Leave empty to keep"></div></label>
    <div class="actions"><button type="button" class="btn" data-close>Cancel</button>
      <button class="btn primary" type="submit">Save ${cds.length} CD${cds.length === 1 ? "" : "s"}</button></div>
    <datalist id="bdlSeries">${[...new Set(state.cds.map(c => c.series).filter(Boolean))].map(s => `<option value="${esc(s)}">`).join("")}</datalist>
    <datalist id="bdlSubseries">${[...new Set(state.cds.map(c => (c.subseries || "").trim()).filter(Boolean))].map(s => `<option value="${esc(s)}">`).join("")}</datalist>
    <datalist id="bdlLabel">${[...new Set(state.cds.map(c => c.label).filter(Boolean))].map(s => `<option value="${esc(s)}">`).join("")}</datalist>`;
  bulkStart = bulkState();
  $("#bulkOv").hidden = false;
  document.body.style.overflow = "hidden";
}
function closeBulk() { $("#bulkOv").hidden = true; document.body.style.overflow = ""; }
// the save under way, if any. It waits while "Discard?" is on screen, and stops when the answer is yes
let bulkSave = null;
function newBulkSave() {
  return { started: false, stopped: false, asked: null,
    hold() { let go; const wait = new Promise(r => { go = r; }); this.asked = wait; return stop => { this.stopped = stop; this.asked = null; go(); }; },
    async goOn() { while (this.asked) await this.asked; return !this.stopped; } };
}
// like leaveAdd(): Esc, ✕, Cancel and a click outside ask before typed changes are lost
let bulkStart = "";
const bulkState = () => JSON.stringify([...new FormData($("#bulkForm"))]);
const bulkDirty = () => !$("#bulkOv").hidden && bulkState() !== bulkStart;
function leaveBulk() {
  const save = bulkSave;
  if (!save && !bulkDirty()) return closeBulk();
  const answer = save?.hold(), n = selectedCds().length, back = $("#bulkOv").contains(document.activeElement) ? document.activeElement : null;
  askDiscard(save?.started ? "The save has started. Discarding stops it, but CDs that are already saved stay changed."
      : `Your changes to ${n === 1 ? "this CD" : `these ${n} CDs`} haven't been saved.`,
    () => { closeBulk(); answer?.(true); },
    // a moment later: the window is only usable again once focus.js has seen the question close
    () => { answer?.(false); queueMicrotask(() => (back && back.isConnected ? back : $("#bulkForm input")).focus()); });
}
$("#bulkOv").addEventListener("mousedown", e => { if (e.target.id === "bulkOv") leaveBulk(); });
$("#bulkOv").addEventListener("click", e => { if (e.target.closest("[data-close]")) leaveBulk(); });
$("#bulkForm").addEventListener("input", e => { if (e.target.name) e.target.dataset.dirty = "1"; });

function bulkPatch(cd, f) {
  const p = {}, split = s => s.split(",").map(x => x.trim()).filter(Boolean);
  for (const [k] of BULK_TEXT) if (f[k].dataset.dirty) p[k] = f[k].value.trim() || null;
  for (const [k] of BULK_PICKS) if (f[k].value) p[k] = f[k].value === NOT_SET ? null : f[k].value;
  for (const [k] of BULK_LISTS) {
    const mode = f[`${k}_mode`].value, vals = split(f[k].value);
    if (!vals.length && mode !== "replace") continue;
    if (mode === "replace" && !f[k].dataset.dirty) continue;
    if (k === "voice_actors") {
      const items = vals.map(l => { const [name, jp] = l.split(/\s*\/\s*/); return { name, name_jp: jp || null }; });
      const cur = cd.voice_actors || [], has = new Set(items.map(v => v.name.toLowerCase()));
      p[k] = mode === "replace" ? items : mode === "remove" ? cur.filter(v => !has.has(v.name.toLowerCase()))
        : [...cur, ...items.filter(v => !cur.some(c => c.name.toLowerCase() === v.name.toLowerCase()))];
    } else {
      const cur = cd[k] || [];
      p[k] = mode === "replace" ? vals : mode === "remove" ? cur.filter(t => !vals.includes(t)) : [...new Set([...cur, ...vals])];
    }
  }
  if (f.owned.value) p.owned = f.owned.value === "1";
  if (f.dummy_head.value) p.dummy_head = f.dummy_head.value === "1";
  if (f.rating.value) p.rating = +f.rating.value || null;
  const note = f.notes.value.trim();
  if (f.notes_mode.value === "replace" ? f.notes.dataset.dirty : note)
    p.notes = f.notes_mode.value === "replace" ? note : [cd.notes, note].filter(Boolean).join("\n");
  return p;
}
$("#bulkForm").addEventListener("submit", async e => {
  e.preventDefault();
  const f = e.target, btn = $("button[type=submit]", f), cds = selectedCds();
  const jobs = cds.map(cd => [cd, bulkPatch(cd, f)]).filter(([, p]) => Object.keys(p).length);
  if (!jobs.length) { toast("Nothing was changed"); return; }
  btn.disabled = true;
  let done = 0;
  const save = bulkSave = newBulkSave(), end = () => { if (bulkSave === save) bulkSave = null; };
  // a safety backup before many CDs change (core/backup.py); without one, ask first
  if (jobs.length > 1) {
    btn.textContent = "Backing up…";
    const label = `Save ${nCds(cds.length)}`;
    const b = await api("/api/backup/before", { method: "POST", body: { action: "bulk-edit", ids: jobs.map(([cd]) => cd.id) }, timeout: 600000 }).catch(err => ({ state: "failed", message: err.message }));
    if (!await save.goOn()) return end();
    if (b.state === "failed" && !await ask(`Save without a backup?\nNo backup could be made first: ${String(b.message).replace(/[.\s]*$/, ".")} The changes to ${nCds(jobs.length)} can't be undone in one step.`, "Save anyway", true)) {
      btn.disabled = false; btn.textContent = label; return end();
    }
  }
  try {
    save.started = true;
    for (const [cd, p] of jobs) {
      if (!await save.goOn()) break;
      btn.textContent = `Saving ${done + 1}/${jobs.length}…`;
      const upd = await api(`/api/cds/${cd.id}`, { method: "PATCH", body: p });
      const at = state.cds.findIndex(c => c.id === upd.id);
      if (at >= 0 && upd.listen === undefined) upd.listen = state.cds[at].listen;
      state.cds[at] = upd;
      done++;
    }
    if (await save.goOn()) {
      toast(`Updated ${done} CD${done === 1 ? "" : "s"}`);
      closeBulk(); state.sel.clear(); endPicking();
    } else toast(done === jobs.length ? `${nCds(done)} had already been saved` : `Stopped: ${done} of ${nCds(jobs.length)} changed`);
  } catch (err) {
    toast(`${err.message} — ${done} of ${jobs.length} saved`, true);
    btn.disabled = false; btn.textContent = "Try again";
  }
  end();
  state.stats = { total: state.cds.length, owned: state.cds.filter(c => c.owned).length };
  renderHead(); renderFacets(); renderList();
});

// ------------------------------------------------------------ duplicates
// groups the user said aren't duplicates stay hidden on later scans
const dup = { groups: [], picks: {}, decided: 0, del: {} };      // del: group key -> cd ids whose folder goes to the Recycle Bin
const fmtSize = b => b >= 1e9 ? (b / 1e9).toFixed(1) + " GB" : Math.max(1, Math.round(b / 1e6)) + " MB";
const dupKey = g => [...g.ids].sort((a, b) => a - b).join(",");
const cdById = id => state.cds.find(c => c.id === id) || (state.hiddenCds || []).find(c => c.id === id);
function dupSource(cd) {
  return [cd.source ? sourceName(cd.source) : "added by hand", cd.catalog_no].filter(Boolean).join(" · ");
}
function dupValueHTML(field, v) {
  if (field === "cover") return `<img class="dup-cover" src="/covers/${encodeURIComponent(v)}" alt="">`;
  if (field === "tracks") return `<details><summary>${v.length} track${v.length === 1 ? "" : "s"}</summary>
    <ol>${v.map(t => `<li>${esc(t.title)}${t.duration ? ` <span class="muted">${esc(t.duration)}</span>` : ""}</li>`).join("")}</ol></details>`;
  if (field === "voice_actors") return esc(v.map(a => a.name + (a.name_jp && a.name_jp !== a.name ? ` (${a.name_jp})` : "")
    + (a.character ? ` — ${a.character}` : "")).join(", "));
  if (field === "dummy_head") return v ? "Yes" : "No";
  const s = String(v);
  return s.length > 160 ? `<details><summary>${esc(s.slice(0, 120))}…</summary><div class="dup-long">${esc(s)}</div></details>` : esc(s);
}
function dupFolderHTML(g, gi) {
  const f = g.folders || {}, ids = g.ids.filter(id => id !== g.keep && f[id]);
  if (!ids.length) return "";
  const kept = f[g.keep], line = i => `${esc(i.path)} <small class="muted">(${i.files} file${i.files === 1 ? "" : "s"}, ${fmtSize(i.bytes)})</small>`;
  return `<div class="dup-folders"><p class="hint">Audio folders on disk:</p>
    ${kept ? `<p class="hint">Kept: ${line(kept)}</p>` : ""}
    ${ids.map(id => { const i = f[id], same = kept && kept.files === i.files && kept.bytes === i.bytes;
      return `<label class="dup-opt"><input type="checkbox" data-delfolder="${id}" ${(dup.del[dupKey(g)] || []).includes(id) ? "checked" : ""}>
        <span>Also move this copy's folder to the Recycle Bin: ${line(i)}
        <br><small class="${same ? "muted" : "err-inline"}">${same ? "Same number of files and size as the kept folder." : "Differs from the kept folder — check before deleting."}</small></span></label>`; }).join("")}</div>`;
}
function dupGroupHTML(g, gi) {
  const picks = dup.picks[dupKey(g)];
  const cds = g.ids.map(cdById).filter(Boolean);
  return `<div class="dup-group" data-g="${gi}">
    <ul class="dup-cds">${cds.map(cd => `<li>
      ${cd.cover_path ? `<img class="thumb" src="${coverSrc(cd)}" alt="">` : `<span class="thumb">${NOTE_SVG}</span>`}
      <span><b>${esc(cd.title)}</b><br><small class="muted">${esc(dupSource(cd))}</small></span>
      <span class="badge">${cd.id === g.keep ? "kept" : "merged in, then removed"}</span></li>`).join("")}</ul>
    ${dupFolderHTML(g, gi)}
    ${g.why && g.why.length ? `<p class="hint dup-why">Matched on: ${esc(g.why.join(" · "))}</p>` : ""}
    ${g.filled.length ? `<p class="hint">Fills in: ${esc(g.filled.join(", "))}</p>` : ""}
    ${g.conflicts.length ? `<div class="dup-conf"><p class="dup-conf-head">${g.conflicts.length} field${g.conflicts.length === 1 ? "" : "s"} differ — pick the version to keep:</p>
      ${g.conflicts.map(c => `<fieldset><legend>${esc(c.label)}</legend>
        ${c.options.map(o => `<label class="dup-opt"><input type="radio" name="g${gi}-${c.field}" value="${o.cd_id}"
            data-field="${c.field}" ${String(picks[c.field]) === String(o.cd_id) ? "checked" : ""}>
          <span><small class="muted">${o.cd_id === "both" ? "Both combined" : esc(dupSource(cdById(o.cd_id) || {}))}</small><br>
          ${dupValueHTML(c.field, o.value)}</span></label>`).join("")}</fieldset>`).join("")}</div>`
      : `<p class="hint">No conflicts — the copies agree wherever both have a value.</p>`}
    <div class="actions"><button class="link-btn" data-dup="ignore">Not duplicates</button>
      <button class="btn primary" data-dup="merge">Merge ${cds.length} into one</button></div>
  </div>`;
}
function renderDupes() {
  const shown = dup.groups;
  $("#dupTitle").textContent = shown.length ? `${shown.length} possible duplicate${shown.length === 1 ? "" : "s"}` : "Duplicates";
  $("#dupOut").innerHTML = shown.length
    ? shown.map(g => dupGroupHTML(g, dup.groups.indexOf(g))).join("") +
      (shown.length > 1 ? `<div class="actions dup-all"><button class="btn primary" data-dup="all">Merge all ${shown.length} with these picks</button></div>` : "")
    : `<p class="hint">No duplicates found ♡${dup.decided ? ` <button class="link-btn" data-dup="unignore">Forget my “not duplicates” decisions (${dup.decided} pair${dup.decided === 1 ? "" : "s"})</button>` : ""}</p>`;
}
async function openDupes() {
  $("#dupOv").hidden = false;
  document.body.style.overflow = "hidden";
  $("#dupOut").innerHTML = `<p class="hint">Scanning ${state.cds.length} CDs…</p>`;
  try {
    const legacy = store.get("otome.notDupes", []);      // "not duplicates" used to be kept in this browser only
    for (const k of legacy) await api("/api/duplicates/not", { method: "POST", body: { ids: String(k).split(",").map(Number) } });
    if (legacy.length) store.set("otome.notDupes", []);
    const res = await api("/api/duplicates");
    dup.groups = res.groups; dup.decided = res.decided;
    dup.picks = Object.fromEntries(dup.groups.map(g => [dupKey(g), Object.fromEntries(g.conflicts.map(c => [c.field, c.default]))]));
    renderDupes();
  } catch (err) {
    const msg = err.message === "Not found" ? "The app running now is older than this page — close tools/run.bat and start it again, then scan." : err.message;
    $("#dupOut").innerHTML = `<div class="err">${esc(msg)}</div>`;
  }
}
function closeDupes() { $("#dupOv").hidden = true; document.body.style.overflow = ""; }
async function mergeGroup(g) {
  const cd = await api("/api/duplicates/merge", { method: "POST",
    body: { ids: g.ids, keep: g.keep, choices: dup.picks[dupKey(g)], delete_folders: dup.del[dupKey(g)] || [] } });
  const bad = (cd.folder_report || []).filter(r => !r.deleted);
  if (bad.length) toast(`Merged, but a folder was not deleted: ${bad[0].error}`, true);
  delete cd.folder_report;
  state.cds = state.cds.filter(c => c.id === cd.id || !g.ids.includes(c.id));
  dup.groups = dup.groups.filter(x => x !== g);
  patchLocal(cd);
}
$("#dupBtn").addEventListener("click", openDupes);
$("#dupOv").addEventListener("mousedown", e => { if (e.target.id === "dupOv") closeDupes(); });
$("#dupOv").addEventListener("change", e => {
  const box = e.target.closest("input[data-delfolder]");
  if (box) {
    const g = dup.groups[+box.closest("[data-g]").dataset.g], k = dupKey(g), id = +box.dataset.delfolder;
    dup.del[k] = (dup.del[k] || []).filter(x => x !== id).concat(box.checked ? [id] : []);
    return;
  }
  const r = e.target.closest("input[type=radio][data-field]"), g = dup.groups[+e.target.closest("[data-g]")?.dataset.g];
  if (r && g) dup.picks[dupKey(g)][r.dataset.field] = r.value;
});
$("#dupOv").addEventListener("click", async e => {
  if (e.target.closest("[data-close]")) return closeDupes();
  const btn = e.target.closest("[data-dup]");
  if (!btn) return;
  const act = btn.dataset.dup, g = dup.groups[+btn.closest("[data-g]")?.dataset.g];
  if (act === "unignore") { await api("/api/duplicates/forget", { method: "POST", body: {} }); return openDupes(); }
  if (act === "ignore") {
    dup.decided = (await api("/api/duplicates/not", { method: "POST", body: { ids: g.ids } })).decided;
    dup.groups = dup.groups.filter(x => x !== g);
    return renderDupes();
  }
  const todo = act === "all" ? [...dup.groups] : [g];
  const nDel = todo.reduce((n, x) => n + (dup.del[dupKey(x)] || []).length, 0);
  if (nDel && !await ask(`Move ${nDel} duplicate folder${nDel === 1 ? "" : "s"} to the Recycle Bin after merging? You can restore ${nDel === 1 ? "it" : "them"} from there.`, "Merge and move", true)) return;
  btn.disabled = true;
  let done = 0;
  try {
    for (const x of todo) { btn.textContent = `Merging ${done + 1}/${todo.length}…`; await mergeGroup(x); done++; }
    toast(done === 1 ? "Merged into one CD" : `Merged ${done} groups`);
  } catch (err) { toast(`${err.message}${todo.length > 1 ? ` — ${done} of ${todo.length} merged` : ""}`, true); }
  renderDupes();
});

// ------------------------------------------------------------ theme
function applyTheme(t) {
  if (t) document.documentElement.dataset.theme = t; else delete document.documentElement.dataset.theme;
  $$("[data-theme-opt]").forEach(b => {
    const on = b.dataset.themeOpt === t;
    b.classList.toggle("on", on); b.setAttribute("aria-checked", on);
    if (on) { $("#themeBtn i").style.background = b.querySelector("i").style.background; $("#themeBtn").title = `Colour theme: ${b.textContent.trim()}`; }
  });
}
// one swatch button beside the tabs opens the theme menu, so the theme can be changed from any tab
function themeMenu(open) {
  $("#themeMenu").hidden = !open;
  $("#themeBtn").setAttribute("aria-expanded", open);
  if (open) ($("#themeMenu .on") || $("#themeMenu button")).focus();
}
$("#themeBtn").addEventListener("click", () => themeMenu($("#themeMenu").hidden));
$$("[data-theme-opt]").forEach(b => b.addEventListener("click", () => {
  store.set("otome.theme", b.dataset.themeOpt); applyTheme(b.dataset.themeOpt);
  themeMenu(false); $("#themeBtn").focus();
}));
document.addEventListener("click", e => { if (!$("#themeMenu").hidden && !e.target.closest("#themePick")) themeMenu(false); });
$("#themePick").addEventListener("keydown", e => {
  if ($("#themeMenu").hidden) return;
  if (e.key === "Escape") { e.stopPropagation(); themeMenu(false); $("#themeBtn").focus(); return; }
  if (e.key !== "ArrowDown" && e.key !== "ArrowUp") return;
  e.preventDefault();
  const items = $$("#themeMenu button"), i = items.indexOf(document.activeElement);
  items[(i + (e.key === "ArrowDown" ? 1 : items.length - 1)) % items.length].focus();
});
{ // retired themes: Rose goes back to Classic; Halloween and Dark become Plum; Christmas gives way to New Year
  let t = store.get("otome.theme", "");
  if (t === "rose") t = "";
  if (t === "halloween" || t === "midnight") { t = "plum"; store.set("otome.theme", t); }
  if (t === "christmas") { t = "newyear"; store.set("otome.theme", t); }
  applyTheme(t);
}
// detail page layout (Classic sidebar | Tabs), set from the same menu
state.detailLayout = store.get("otome.detailLayout", "tabs") === "classic" ? "classic" : "tabs";   // tabs by default; Classic stays a choice
function markDetailLayout() { $$("[data-detail-layout]").forEach(b => { const on = b.dataset.detailLayout === state.detailLayout; b.classList.toggle("on", on); b.setAttribute("aria-pressed", on); }); }
markDetailLayout();
$$("[data-detail-layout]").forEach(b => b.addEventListener("click", () => {
  state.detailLayout = b.dataset.detailLayout; store.set("otome.detailLayout", state.detailLayout);
  markDetailLayout(); if (current) renderDetail();
}));
// interface size (the zoom itself is set in index.html before the page draws)
function applyUiScale(z) {
  setUiZoom(z);
  $$("[data-ui-scale]").forEach(b => b.classList.toggle("on", +b.dataset.uiScale === z));
  fitTop();
}
$$("[data-ui-scale]").forEach(b => b.addEventListener("click", () => { store.set("otome.uiSize", +b.dataset.uiScale); applyUiScale(+b.dataset.uiScale); }));
applyUiScale(uiSize());
// ------------------------------------------------------------ views: Library / Player / Transcription
const VIEWS = ["library", "voices", "diary", "wishlist", "shopping", "secondhand", "player", "learning", "transcribe", "tokuten", "maintenance"];
// Menu layouts. Standard keeps the five section tabs; Classic groups the same screens under Collection,
// My Log, Shopping, Tokutens and Settings, with Collection/My Log showing their screens in the second row.
const MENU_LAYOUTS = {
  standard: {
    groups: [
      { key: "lib", label: "Library", icon: "💿" },
      { key: "listen", label: "Listen" },
      { key: "study", label: "Study" },
      { key: "shop", label: "Shop" },
      { key: "settings", gear: true, title: "Maintenance" },
    ],
    groupOf: { library: "lib", voices: "lib", diary: "lib", player: "listen", learning: "study", transcribe: "study",
      shopping: "shop", tokuten: "shop", maintenance: "settings" },
    first: { lib: "library", listen: "player", study: "learning", shop: "shopping", settings: "maintenance" },
    labels: { transcribe: "Transcription" },
    remembers: true,
  },
  classic: {
    groups: [
      { key: "collection", label: "Collection", icon: "💿" },
      { key: "log", label: "My Log" },
      { key: "shopping", label: "Shopping" },
      { key: "tokutens", label: "Tokutens" },
      { key: "settings", label: "Settings" },
    ],
    groupOf: { library: "collection", voices: "collection", player: "collection", diary: "log",
      learning: "log", transcribe: "log", shopping: "shopping", tokuten: "tokutens", maintenance: "settings" },
    first: { collection: "library", log: "diary", shopping: "shopping", tokutens: "tokuten", settings: "maintenance" },
    labels: { transcribe: "Transcribe" },
    remembers: false,
  },
};
state.menuLayout = store.get("otome.menuLayout", "standard") === "classic" ? "classic" : "standard";
const layoutConfig = () => MENU_LAYOUTS[state.menuLayout] || MENU_LAYOUTS.standard;
const lastInGroup = {};     // the screen to return to when a group is clicked again
const views = {};          // audio.js registers { show(opts), hide() } for player + transcribe
let view = null;
// ---- the address bar: #library, #player/5, #voices/3, #voices/series/<name>, #diary/entries, and ?cd=12 while that CD's page is open.
// Each screen and each CD is a step in the browser's history, so Back and Forward work. Every step knows its
// number (n); a CD's step also knows the screen it was opened on (up), which is where closing it returns to.
let viewHash = "#library";
const nav = { n: 0, routing: false, skip: false, queued: null, loaded: false };
function setHash(hash, how = "push") {
  if (nav.routing) return;                                  // following the address, not writing it
  if (nav.skip) { nav.queued = [hash, how]; return; }       // a step back is still on its way
  if (location.hash === hash) return;
  const st = history.state || {}, onCd = location.hash.includes("?cd=");
  if (how === "replace") history.replaceState({ n: nav.n }, "", hash);
  else history.pushState({ n: nav.n + 1, up: hash.includes("?cd=") ? (onCd ? st.up : nav.n) : undefined }, "", hash), nav.n++;
}
// the same screen under a fuller name (#player became #player/5): not a new step
function renameView(hash) {
  viewHash = hash;
  if (!nav.skip) history.replaceState(history.state, "", hash + (/\?cd=\d+/.exec(location.hash) || [""])[0]);
}
function goHash(hash) { viewHash = hash; setHash(hash); }           // a new step inside the same screen
function hop(d) { if (d) { nav.skip = true; history.go(d); } }      // move without acting on it
function leaveDetail() {
  closeDetail();
  if (!location.hash.includes("?cd=")) return;
  const up = (history.state || {}).up;
  if (up != null && up < nav.n) hop(up - nav.n); else setHash(viewHash, "replace");
}
// Mark the active top tab and secondary tab for the current screen, in whichever layout is on.
function syncNav() {
  if (!view) return;
  const L = layoutConfig();
  const navName = view === "wishlist" || view === "secondhand" ? "shopping" : view;
  const mark = (b, on) => { b.classList.toggle("on", on); if (on) b.setAttribute("aria-current", "page"); else b.removeAttribute("aria-current"); };
  $$("#mainNav button").forEach(b => mark(b, b.dataset.nav === navName));
  const grp = L.groupOf[navName] || L.groups[0].key;
  lastInGroup[grp] = navName;
  $$("#groupNav [data-group]").forEach(b => mark(b, b.dataset.group === grp));
  document.body.dataset.group = grp;
}
function showView(name, opts = {}) {
  if (!VIEWS.includes(name)) name = "library";
  if (!$("#detailOv").hidden) closeDetail();
  const was = view;
  view = name;
  $$("[data-view-pane]").forEach(p => p.hidden = p.dataset.viewPane !== name);
  syncNav();
  document.body.dataset.view = name;
  $("#addBtn").hidden = name !== "library";
  if (name !== "library" && state.picking) endPicking();
  // clicking the tab you're on keeps its fuller address
  if (was !== name || opts.cd || opts.path || opts.route) viewHash = "#" + name + (opts.cd || opts.path ? "/" + (opts.cd || opts.path) : "");
  setHash(viewHash);
  if (was && was !== name && views[was] && views[was].hide) views[was].hide();
  fitTop();
  if (views[name]) views[name].show(opts);
}
// the full-height tabs size themselves to what's left under the header and, while it shows, the backup alert
function fitTop() {
  const bar = $("#bkAlert"), css = getComputedStyle(bar);
  const alertH = bar.hidden ? 0 : bar.offsetHeight + parseFloat(css.marginTop) + parseFloat(css.marginBottom);
  document.documentElement.style.setProperty("--top-h", $(".top").offsetHeight + alertH + "px");
}
window.addEventListener("resize", fitTop);
const topSize = new ResizeObserver(fitTop);       // the alert comes, goes or wraps; the header folds
topSize.observe($(".top")); topSize.observe($("#bkAlert"));
$("#mainNav").addEventListener("click", e => { const b = e.target.closest("[data-nav]"); if (b) showView(b.dataset.nav); });
$("#groupNav").addEventListener("click", e => {
  const b = e.target.closest("[data-group]"); if (!b) return;
  const L = layoutConfig(), key = b.dataset.group;
  // Standard returns to the last screen in the section; Classic's top tab opens that section's main screen.
  showView(L.remembers ? (lastInGroup[key] || L.first[key]) : L.first[key]);
});
// a busy sub-tab (transcription running, audio playing) lights its group tab too
function markGroupBusy() {
  $$("#groupNav [data-group]").forEach(g => g.classList.toggle("busy",
    !!$(`#mainNav [data-group="${g.dataset.group}"].busy, #mainNav [data-group="${g.dataset.group}"] .nav-dot:not([hidden])`)));
}
new MutationObserver(markGroupBusy).observe($("#mainNav"), { attributes: true, subtree: true, attributeFilter: ["class", "hidden"] });
// Render the top tabs and remap the secondary buttons for the chosen layout. Both layouts use the same
// screens, so views, addresses and busy dots keep working when the layout is switched.
function applyMenuLayout(which = state.menuLayout) {
  state.menuLayout = which === "classic" ? "classic" : "standard";
  const L = layoutConfig();
  $("#groupNav").innerHTML = L.groups.map(g => g.gear
    ? `<button data-group="${g.key}" data-nav="maintenance" class="gear" title="${g.title}" aria-label="${g.title}">⚙</button>`
    : `<button data-group="${g.key}">${g.icon ? `<span class="nav-ic" aria-hidden="true">${g.icon}</span>` : ""}${esc(g.label)}</button>`).join("");
  $$("#mainNav [data-nav]").forEach(b => {
    const n = b.dataset.nav;
    if (L.groupOf[n]) b.dataset.group = L.groupOf[n];
    if (L.labels[n]) b.textContent = L.labels[n];
  });
  // Classic lists Player before Browse; Standard keeps its own order.
  const subNav = $("#mainNav"), playerBtn = subNav.querySelector('[data-nav="player"]'), browseBtn = subNav.querySelector('[data-nav="voices"]');
  if (playerBtn && browseBtn) {
    if (state.menuLayout === "classic") subNav.insertBefore(playerBtn, browseBtn);
    else subNav.insertBefore(playerBtn, subNav.querySelector('[data-nav="learning"]'));
  }
  $$("[data-menu-layout]").forEach(b => {
    const on = b.dataset.menuLayout === state.menuLayout;
    b.classList.toggle("on", on); b.setAttribute("aria-pressed", on);
  });
  document.body.dataset.layout = state.menuLayout;
  if (view) syncNav();
  else { const b = $("#groupNav button"); if (b) { b.classList.add("on"); b.setAttribute("aria-current", "page"); } }
  markGroupBusy();
}
$$("[data-menu-layout]").forEach(b => b.addEventListener("click", () => {
  store.set("otome.menuLayout", b.dataset.menuLayout);
  applyMenuLayout(b.dataset.menuLayout);
  fitTop();
  themeMenu(false);
}));
applyMenuLayout();
// the ⋯ menu (tour, reload)
function moreMenu(open) {
  $("#moreMenu").hidden = !open; $("#moreMenuBtn").setAttribute("aria-expanded", open);
  if (open) $("#moreMenu button").focus();
}
$("#moreMenuBtn").addEventListener("click", () => moreMenu($("#moreMenu").hidden));
$("#moreMenu").addEventListener("click", () => moreMenu(false));
document.addEventListener("click", e => { if (!$("#moreMenu").hidden && !e.target.closest("#moreMenuWrap")) moreMenu(false); });
$("#moreMenuWrap").addEventListener("keydown", e => { if (e.key === "Escape" && !$("#moreMenu").hidden) { e.stopPropagation(); moreMenu(false); $("#moreMenuBtn").focus(); } });
// ------------------------------------------------------------ restarting the app
// The page can't load new Python by itself: the app is one process, so "restart" stops the server and
// main() swaps in a fresh one. This asks, waits for the new process to answer, then reloads the page.
async function restartApp() {
  let before = null;
  try { before = await api("/api/app/status", { timeout: 4000 }); } catch (e) { /* an older copy has no such call */ }
  if (before === null) {
    return toast("This copy is too old to restart itself — close its window and start it once by hand.", true);
  }
  const busy = before.busy ? `\n\n${before.busy} job${before.busy === 1 ? " is" : "s are"} still running, and will stop.` : "";
  if (!await ask(`Restart the app now?${busy}\n\nThis page comes back by itself in a few seconds.`, "Restart")) return;
  moreMenu(false);
  document.body.classList.add("restarting");
  try { await api("/api/app/restart", { method: "POST", body: {}, timeout: 5000 }); } catch (e) { /* the connection drops */ }
  for (let i = 0; i < 120; i++) {
    await new Promise(r => setTimeout(r, 500));
    try {
      const s = await api("/api/app/status", { timeout: 2500 });
      if (s.started !== before.started) { location.reload(); return; }
    } catch (e) { /* still coming up */ }
  }
  document.body.classList.remove("restarting");
  toast("The app didn't answer again — check its window, then reload this page.", true);
}
$("#restartBtn").addEventListener("click", () => restartApp().catch(e => toast(e.message, true)));
// a dot on the menu entry when the running copy is older than the files on disk
async function checkRestart() {
  try {
    const s = await api("/api/app/status", { timeout: 4000 });
    const dot = $("#restartDot");
    if (dot) dot.hidden = !s.code_changed;
    return s;
  } catch (e) { return null; }
}
setTimeout(checkRestart, 2000);
setInterval(checkRestart, 60000);
// show what the address says
function applyRoute() {
  const m = /^#(\w+)(?:\/([^?]*))?(?:\?cd=(\d+))?/.exec(location.hash) || [];
  const name = VIEWS.includes(m[1]) ? m[1] : "library", cd = +m[3] || 0;
  // Browse goes by name when it isn't a number; the Diary has names only ("entries", "entry/5f0c…")
  const id = name === "diary" ? "" : (/^\d+/.exec(m[2] || "") || [""])[0], path = !id && ["voices", "diary"].includes(name) && m[2] || "";
  if (name !== view || "#" + name + (id || path ? "/" + (id || path) : "") !== viewHash) {
    nav.routing = true;
    try { showView(name, { route: true, ...(id ? { cd: +id } : path ? { path } : {}) }); } finally { nav.routing = false; }
  } else if (!cd && !$("#detailOv").hidden) closeDetail();
  if (cd && nav.loaded && !(current && current.id === cd))
    openDetail(cd).catch(() => { closeDetail(); setHash(viewHash, "replace"); toast("That CD isn't in your library any more.", true); });
}
window.addEventListener("popstate", () => {
  const typed = !history.state || history.state.n == null;        // an address typed by hand, or a plain # link
  if (nav.skip) {
    nav.skip = false;
    if (!typed) nav.n = history.state.n;
    const q = nav.queued; nav.queued = null;
    if (q) setHash(...q);
    return;
  }
  const n = typed ? nav.n + 1 : history.state.n, over = OtomeFocus.top();
  if (over && over.id !== "detailOv") {       // a window is open: Back closes it, as Esc does (and asks about typed text)
    hop(nav.n - n);
    (document.activeElement || document.body).dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true, cancelable: true }));
    return;
  }
  if (typed) history.replaceState({ n }, "");
  nav.n = n;
  applyRoute();
});
document.addEventListener("DOMContentLoaded", () => {           // audio.js has registered by then
  nav.n = (history.state || {}).n || 0;                         // a reload keeps its place
  history.replaceState({ ...history.state, n: nav.n }, "");
  applyRoute();
});
document.addEventListener("otome:cds", () => { nav.loaded = true; applyRoute(); }, { once: true });    // a CD's page needs the library

// ------------------------------------------------------------ activity panel
// Finished jobs come from data/activity.json; running ones are read live. The badge counts what finished
// since the panel was last opened (or what's running right now).
const ACT_ICON = { import: "⤓", "scan-add": "⤓", add: "+", delete: "🗑", merge: "⧉", catalog: "📚", collection: "📁", scan: "🔍",
  metadata: "🔎", "metadata-apply": "✎", "folder-metadata": "✎", transcribe: "🎙", subtrans: "文", vocab: "📖",
  "jiten-rate": "📊", "jiten-refresh": "↻", prestudy: "🗂", convert: "♫", summarize: "📝", tag_suggest: "🏷", zip_export: "🗜",
  upload: "⬆", dictionary: "📖", model: "⬇" };
const ACT_STATE = { cancelled: "Stopped", error: "Failed" };
const act = { data: { running: [], log: [] }, timer: null, seen: store.get("otome.activitySeen", 0) };
function actAgo(t) {
  const s = Date.now() / 1000 - t;
  if (s < 50) return "just now";
  if (s < 3600) return `${Math.round(s / 60)} min ago`;
  return new Date(t * 1000).toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" });
}
function actDay(t) {
  const d = new Date(t * 1000), today = new Date();
  const days = Math.round((new Date(today.toDateString()) - new Date(d.toDateString())) / 864e5);
  return days === 0 ? "Today" : days === 1 ? "Yesterday" : `${d.getDate()} ${MONTHS[d.getMonth()]} ${d.getFullYear()}`;
}
function actRow(e, live) {
  const part = e.pct != null;            // one long thing (a zip, an upload), not a number of items
  const pct = part ? e.pct : e.total ? Math.round(100 * e.done / e.total) : 0;
  const time = live ? (part ? `${pct}%` : e.total ? `${e.done}/${e.total}` : "") : actAgo(e.finished);
  return `<div class="act-row k-${esc(e.kind)}${live ? " running" : ""}${e.cd_id ? " link" : ""}"${e.cd_id ? ` data-act-cd="${e.cd_id}" role="button" tabindex="0"` : ""}>
    <span class="act-ico" aria-hidden="true">${ACT_ICON[e.kind] || "•"}</span>
    <span class="act-title">${esc(e.title)}</span><span class="act-time">${e.stopping ? "Stopping…" : esc(time)}${live && e.can_cancel && !e.stopping
      ? `<button class="act-x" data-act-cancel="${esc(e.id)}" title="Stop this job" aria-label="Stop ${esc(e.title)}">✕</button>` : ""}</span>
    ${e.detail ? `<span class="act-detail">${esc(e.detail)}</span>` : ""}
    ${live ? `<span class="act-bar${part || e.total ? "" : " indet"}"><i style="width:${pct}%"></i></span>` : ""}
    ${ACT_STATE[e.state] ? `<span class="act-state ${esc(e.state)}">${ACT_STATE[e.state]}</span>` : ""}
  </div>`;
}
function renderActivity() {
  const { running, log } = act.data;
  const open = !$("#activityPanel").hidden;
  if (open && log.length) { act.seen = Math.max(act.seen, log[0].finished); store.set("otome.activitySeen", act.seen); }
  const unseen = log.filter(e => e.finished > act.seen), fresh = unseen.length;
  const failed = unseen.filter(e => e.state === "error").length;
  const badge = failed ? "!" : running.length || fresh;
  $("#activityBadge").hidden = !badge;
  $("#activityBadge").textContent = badge;
  $("#activityBadge").classList.toggle("bad", failed > 0);
  const bk = act.data.backup, alertMsg = bk && bk.failing ? bk.message || "" : "";
  if ($("#bkAlertMsg").textContent !== alertMsg) $("#bkAlertMsg").textContent = alertMsg;
  $("#bkAlert").hidden = !(bk && bk.failing);
  $("#activityBtn").classList.toggle("busy", running.length > 0);
  $("#activityBtn").title = running.length ? `${running.length} running` : failed ? `${failed} failed` : fresh ? `${fresh} new` : "What the app has done";
  $("#activityLive").hidden = !running.length;
  $("#activityLive").textContent = `${running.length} running`;
  $("#activityClear").hidden = !log.length;
  if (!open) return;
  if (!running.length && !log.length) {
    $("#activityBody").innerHTML = `<div class="act-empty"><b>Nothing yet.</b>Imports, folder scans, metadata fetches, transcriptions, translations, zips and uploads show up here.</div>`;
    return;
  }
  let html = running.length ? `<div class="act-day">Running now</div>` + running.map(e => actRow(e, true)).join("") : "";
  let day = "";
  for (const e of log) {
    const d = actDay(e.finished);
    if (d !== day) { day = d; html += `<div class="act-day">${esc(d)}</div>`; }
    html += actRow(e, false);
  }
  $("#activityBody").innerHTML = html;
}
async function pollActivity() {
  clearTimeout(act.timer);
  try { act.data = await api("/api/activity"); renderActivity(); } catch { /* the app may be restarting */ }
  // quick while something runs or the panel is open, otherwise just enough to keep the badge honest
  act.timer = setTimeout(pollActivity, act.data.running.length || !$("#activityPanel").hidden ? 2000 : 10000);
}
function openActivity() {
  $("#activityPanel").hidden = $("#activityScrim").hidden = false;
  $("#activityBtn").classList.add("on");
  $("#activityBtn").setAttribute("aria-expanded", "true");
  renderActivity();
  pollActivity();
  $("#activityClose").focus();
}
function closeActivity() {
  $("#activityPanel").hidden = $("#activityScrim").hidden = true;
  $("#activityBtn").classList.remove("on");
  $("#activityBtn").setAttribute("aria-expanded", "false");
}
$("#activityBtn").addEventListener("click", () => $("#activityPanel").hidden ? openActivity() : closeActivity());
$("#activityScrim").addEventListener("click", closeActivity);
$("#bkAlertBtn").addEventListener("click", () => { M.tab = "backup"; showView("maintenance"); });
$("#activityClose").addEventListener("click", closeActivity);
$("#activityClear").addEventListener("click", async () => {
  try { await api("/api/activity/clear", { method: "POST", body: {} }); pollActivity(); } catch (e) { toast(e.message, true); }
});
$("#activityBody").addEventListener("click", async e => {
  const x = e.target.closest("[data-act-cancel]");
  if (x) {
    x.disabled = true;
    try { await api("/api/activity/cancel", { method: "POST", body: { id: x.dataset.actCancel } }); pollActivity(); }
    catch (err) { x.disabled = false; toast(err.message, true); }
    return;
  }
  const r = e.target.closest("[data-act-cd]");
  if (r) { closeActivity(); openDetail(+r.dataset.actCd); }
});
$("#activityBody").addEventListener("keydown", e => {
  const r = e.key === "Enter" && e.target.closest("[data-act-cd]");
  if (r) { closeActivity(); openDetail(+r.dataset.actCd); }
});

// ------------------------------------------------------------ maintenance
const M = { tab: "health", data: null, pending: null, cv: null };
const mOut = html => { const b = $("#mOut"); if (b) b.innerHTML = html; };
const plural = (n, w) => `${n} ${w}${n === 1 ? "" : "s"}`;
const pre = lines => `<div class="m-pre">${lines.map(esc).join("\n")}</div>`;
const MACTIONS = {
  covers: {
    run: d => api("/api/maintenance/cleanup-covers", { method: "POST", body: { dry_run: d } }),
    has: r => r.stale_files + r.cleared_refs > 0,
    fmt: r => [`${r.dry_run ? "Would delete" : "Deleted"} ${plural(r.stale_files, "unused cover file")}; ${r.dry_run ? "would forget" : "forgot"} ${plural(r.cleared_refs, "cover reference")} whose file is gone.`,
      ...r.sample, ...r.sample_missing.map(t => "missing: " + t)],
  },
  titles: {
    run: d => api("/api/maintenance/fix-titles", { method: "POST", body: { dry_run: d } }),
    has: r => r.count > 0,
    fmt: r => [`${r.dry_run ? "Would tidy" : "Tidied"} ${plural(r.count, "CD")} (stray spaces, zero-width characters).`,
      ...r.sample.flatMap(c => Object.entries(c.fields).map(([f, [a, b]]) => `${f}: "${a}" → "${b}"`))],
  },
  rktitles: {
    run: d => api("/api/maintenance/rukoji-titles", { method: "POST", body: { dry_run: d }, timeout: 120000 }),
    has: r => r.dry_run && r.count > 0,
    fmt: r => [r.count ? `${r.dry_run ? "Would retitle" : "Retitled"} ${plural(r.count, "rukoji CD")}: the Japanese "Alt name" becomes the title and the page name is kept as the romaji title.`
      : "Every rukoji CD already has its Japanese title.",
      ...r.errors, ...r.skipped.map(t => `skipped (you edited the title): ${t}`),
      ...r.items.map(i => `${i.romaji}  →  ${i.title}`)],
  },
  mojibake: {
    run: d => d ? api("/api/maintenance/mojibake") : api("/api/maintenance/fix-mojibake", { method: "POST", body: {} }),
    has: r => r.count > 0 && !r.applied,
    fmt: r => [r.count ? `${r.applied ? "Repaired" : "Found"} garbled text in ${plural(r.count, "place")}.` : "No garbled text found.",
      ...r.items.slice(0, 40).map(i => `${i.title} · ${i.field}: ${i.before.slice(0, 60)} → ${i.after.slice(0, 60)}`)],
  },
  tracknames: {
    run: d => api("/api/maintenance/fix-track-names", { method: "POST", body: { dry_run: d }, timeout: 600000 }),
    has: r => r.dry_run && r.found - r.blocked > 0,
    fmt: r => [r.found ? `${r.dry_run ? "Found" : "Renamed"} ${plural(r.dry_run ? r.found : r.count, "garbled file/folder name")} on ${plural(r.cds, "CD")}. Applying renames them on disk, along with a CD's own folder, its .srt files, saved transcripts and listening history.`
      : "No garbled file or folder names.",
      ...(r.unsure ? [`${r.unsure} file${r.unsure === 1 ? "" : "s"} marked “?” decode cleanly but match no catalogue track title.`] : []),
      ...(r.blocked ? [`${r.blocked} will be left alone (marked “skip”).`] : []), ...r.errors,
      ...r.items.slice(0, 80).map(i => `${i.skip ? "skip" : i.confirmed ? "✓" : i.confirmed === false ? "?" : " "} ${i.title} · ${i.kind === "folder" ? "the CD folder" : i.rel.split(/[\\/]/).slice(0, -1).join("\\")}${i.rel.includes("\\") || i.rel.includes("/") ? "\\" : ""}${i.before} → ${i.after}${i.skip ? ` (${i.skip})` : ""}`)],
  },
  split: {
    run: d => d ? api("/api/maintenance/split-works", { timeout: 300000 }) : api("/api/maintenance/split-works", { method: "POST", body: { dry_run: false }, timeout: 300000 }),
    has: r => r.dry_run && r.works > 0,
    fmt: r => [r.works ? `${r.dry_run ? "Found" : "Fixed"} ${plural(r.works, "work")} that Main Collection split into sub-folder entries (with SE / without SE, main story, bonus…). ${r.dry_run ? "Applying" : "This"} points each at its work folder and folds ${r.cds_removed} extra ${r.cds_removed === 1 ? "entry" : "entries"} into it, keeping ratings, notes and tags.` : "No works split into sub-folder entries.",
      ...r.plan.map(p => `${p.title}  ←  ${p.parts.join(" + ")}`)],
  },
  paths: {
    run: d => d ? api("/api/maintenance/invalid-paths") : api("/api/maintenance/invalid-paths", { method: "POST", body: { dry_run: false } }),
    has: r => r.dry_run && r.count > 0,
    fmt: r => [r.count ? `${r.dry_run ? "Found" : "Cleared"} ${plural(r.count, "path")} that no longer exist${r.count === 1 ? "s" : ""} on ${plural(r.cds, "CD")}. A cleared audio folder falls back to the CD's linked folder when that one still exists; transcripts stay in data/transcripts.` : "No paths that no longer exist.",
      ...r.offline.map(o => `skipped: ${o.root} isn't connected (${plural(o.cds, "CD")}), checked again once it's back`),
      ...r.items.map(i => `${i.title} · ${i.field === "audio_dir" ? "audio" : "linked"}: ${i.path}`)],
  },
  archives: {
    run: d => d ? api("/api/maintenance/orphan-archives") : api("/api/maintenance/orphan-archives", { method: "POST", body: { dry_run: false } }),
    has: r => r.dry_run && r.count > 0,
    fmt: r => [r.count ? `${r.dry_run ? "Found" : "Deleted"} ${plural(r.count, "unpacked archive")} no CD uses (${r.mb} MB). The archive files themselves are not touched.` : "No unused unpacked archives.",
      ...r.folders.map(f => `${f.key} — ${f.mb} MB`)],
  },
  orphans: {
    run: d => d ? api("/api/maintenance/orphan-transcripts") : api("/api/maintenance/orphan-transcripts", { method: "POST", body: { dry_run: false } }),
    has: r => r.dry_run && r.count > 0,
    fmt: r => [r.count ? `${r.dry_run ? "Found" : "Deleted"} ${plural(r.count, "transcript folder")} no CD points at (their audio folder was changed or removed).` : "No orphan transcript folders.",
      ...r.folders.map(f => `${f.key} — ${plural(f.files, "file")}`)],
  },
};

views.maintenance = { show() { setMTab(M.tab); } };
async function setMTab(t) {
  if (t === "ignored") t = "health";       // Deleted CDs is now a list on Health
  M.tab = t; M.pending = null;
  $$("#viewMaintenance .mtabs button").forEach(b => { b.classList.toggle("on", b.dataset.mtab === t); b.setAttribute("aria-pressed", String(b.dataset.mtab === t)); });
  $("#maintOut").innerHTML = `<p class="hint">Loading…</p>`;
  try {
    if (t === "health") await renderHealth();
    else if (t === "cv") await renderCv();
    else if (t === "tools") await renderToolsTab();
    else if (t === "convert") await window.OtomeConvert.render();
    else await renderBackup();
  } catch (e) { if (M.tab === t) $("#maintOut").innerHTML = `<div class="err">${esc(e.message)}</div>`; }
}

// optional tools and the local catalogs (both drawn by the Add CD code above)
async function renderToolsTab() {
  $("#maintOut").innerHTML = `<div id="toolsBox"></div><p class="hint">Dictionaries &amp; mining moved to
    <a href="#learning" data-learning-setup>📖 Learning → Setup</a>.</p><div id="uploadHostsBox"></div><div id="catalogBox"></div>`;
  await Promise.all([renderTools(), pollCatalogs(), window.OtomeUpload.renderSettings($("#uploadHostsBox"))]);
}
function openTools() { M.tab = "tools"; showView("maintenance"); }

async function renderHealth() {
  const d = M.data = await api("/api/maintenance/integrity");
  let app = null;
  try { app = await checkRestart(); } catch (e) { /* an older copy has no /api/app/status */ }
  if (M.tab !== "health") return;           // the checks take a while: another tab may be open by now
  const clock = ts => new Date(ts * 1000).toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" });
  const restartNote = app && app.code_changed
    ? `<div class="banner"><span class="ico">⏻</span><span class="what">The Python files changed since this copy started
        at ${clock(app.started)}<span class="found">restart to load them</span></span>
        <button class="btn primary go" data-m="restart">Restart app</button></div>` : "";
  const btn = (act, label, cls = "", tip = "") => `<button class="btn ${cls}" data-m="${act}"${tip ? ` title="${esc(tip)}"` : ""}>${label}</button>`;
  const item = (act, label, tip = "") => `<button data-m="${act}"${tip ? ` title="${esc(tip)}"` : ""}>${label}</button>`;
  // each check, with the fix that clears it; only checks with something to fix get a row
  const checks = [
    ["Duplicate catalogue numbers", d.duplicate_catalog.count, null],
    ["Missing cover files", d.missing_covers.count, null],
    ["Unused cover files", d.stale_covers.count, ["covers", "Clean up"]],
    ["Paths that no longer exist", d.missing_paths.count, ["paths", "Clear"]],
    ["Unused voice actors / tags", d.orphan_voice_actors + d.orphan_tags, ["rebuild", "Remove"]],
    ["Orphan transcript folders", d.orphan_transcripts, ["orphans", "Review"]],
    ["Unused unpacked archives", d.orphan_archives, ["archives", "Review"]],
    ["Works split into sub-folders", d.split_works, ["split", "Fix"]],
    ["Possible duplicate CV names", d.cv_groups, ["tab-cv", "Open CV names"]],
    ["Garbled (mojibake) text", d.mojibake, ["mojibake", "Repair"]],
  ];
  const bad = checks.filter(c => c[1]), ok = checks.filter(c => !c[1]);
  $("#maintOut").innerHTML = `
    ${restartNote}
    <div class="h-top">
      <p class="h-sum"><b>${d.total}</b> CDs · <button class="link-btn" data-m="ignored" title="CDs deleted with “Don't bring these back”, and copies merged away in Duplicates">${plural(d.ignored, "CD")} kept out</button>
        ${d.offline_drives.length ? ` · <span class="muted">drives not connected (skipped): ${esc(d.offline_drives.map(o => o.root).join(" "))}</span>` : ""}</p>
      <div class="m-btns">
        ${btn("titles", "Fix titles")}${btn("series", "Fix series")}${btn("rukoji", "Check rukoji for updates")}
        ${btn("subcheck", "Check all folders for subtitles", "", "Look in every CD's linked audio folder again for subtitle files added outside the app (.srt, .vtt, .lrc, .ass/.ssa or script .txt)")}
        <details class="tx-menu"><summary class="icon-btn" title="More fixes" aria-label="More fixes">⋯</summary><div class="tx-menu-pop">
          ${item("rktitles", "Japanese titles for rukoji CDs")}${item("rebuild", "Rebuild indexes", "Also drops voice actors and tags no CD uses")}
          ${item("tracknames", "Fix track names", "Garbled file, folder and CD-folder names (πÇÉπâñ… / é╠…) back to Japanese")}${item("mojibake", "Scan mojibake")}${item("orphans", "Find orphan transcripts")}${item("archives", "Find unused unpacked archives")}
          ${item("paths", "Clear invalid paths")}${item("split", "Fix works split into sub-folders")}${item("covers", "Preview cover cleanup")}</div></details>
        <button class="icon-btn" data-m="refresh" title="Check again" aria-label="Check again">↻</button>
      </div>
    </div>
    ${bad.length ? `<div class="h-list">${bad.map(([label, n, fix]) => `<div class="h-row"><span>${label}</span><b class="bad">${n}</b>
        ${fix ? btn(fix[0], fix[1]) : "<span></span>"}</div>`).join("")}</div>` : ""}
    <p class="h-ok">${bad.length ? `<b>${plural(bad.length, "thing")} to look at.</b> The other ${plural(ok.length, "check")} found nothing.` : `<b>✓ Everything checks out.</b>`}
      <span class="muted">Fixes show a preview first; nothing changes until you press Apply.</span></p>
    <details class="h-checks"><summary>What was checked</summary><ul>${ok.map(c => `<li>${c[0]}: none</li>`).join("")}</ul></details>
    ${d.duplicate_catalog.count ? `<div class="m-box"><h3>Duplicate catalogue numbers</h3>${pre(d.duplicate_catalog.sample.map(x => `${x.catalog_no}: ${x.titles.join("  |  ")}`))}</div>` : ""}
    ${d.missing_paths.count ? `<div class="m-box"><h3>Paths that no longer exist</h3>${pre(d.missing_paths.sample.map(x => `${x.title} → ${x.path}`))}</div>` : ""}
    <div id="mOut"></div>`;
}

async function mAction(act) {
  if (act === "refresh") return renderHealth();
  if (act === "restart") return restartApp();
  if (act === "tab-cv") return setMTab("cv");
  if (act === "ignored") return renderIgnored();
  if (act === "series") return fixSeries();
  if (act === "rukoji") return rukojiUpdates();
  if (act === "rk-check") return rukojiCheck();
  if (act === "subcheck") return checkSubtitles();
  if (act === "rebuild") {
    const r = await api("/api/maintenance/rebuild-indexes", { method: "POST", body: {} });
    toast(`Indexes rebuilt · removed ${plural(r.removed_voice_actors, "voice actor")}, ${plural(r.removed_tags, "tag")}`);
    return renderHealth();
  }
  const a = MACTIONS[act];
  const r = await a.run(true);
  M.pending = a.has(r) ? act : null;
  mOut(`<div class="m-box">${pre(a.fmt(r))}${M.pending ? `<p style="margin:10px 0 0"><button class="btn primary" data-m="apply">Apply</button></p>` : ""}</div>`);
}
// Maintenance → Health: look through every linked audio folder again for subtitles added outside the app.
async function checkSubtitles() {
  const before = state.overview;
  mOut(`<p class="hint">Checking every linked audio folder for subtitles…</p>`);
  let after;
  try { after = await refreshOverview(); }
  catch (err) {
    mOut(`<div class="err">${esc(err.message)}</div>`);
    throw err;
  }
  let folders = 0, gained = 0, lost = 0, unreadable = 0;
  const lines = [];
  for (const cd of state.cds) {
    if (!cd.audio_dir) continue;
    folders++;
    const b = before[cd.id], a = after[cd.id];
    if (a && a.error) {
      unreadable++;
      lines.push(`${cd.title}: ${a.error}`);
      continue;
    }
    if (!b || !a) continue;
    const d = (a.done || 0) - (b.done || 0);
    if (d > 0) gained += d;
    else if (d < 0) lost -= d;
    if (d) lines.push(`${cd.title} — ${a.done || 0}/${a.tracks || 0} SRT`);
  }
  const parts = [];
  if (gained) parts.push(`found subtitles for ${plural(gained, "more track")}`);
  if (lost) parts.push(`${plural(lost, "track")} no longer have subtitles`);
  if (unreadable) parts.push(`${plural(unreadable, "folder")} couldn't be read`);
  const msg = parts.length ? `Checked ${plural(folders, "folder")} — ${parts.join(" · ")}.`
    : `No new subtitles — checked ${plural(folders, "folder")}.`;
  toast(msg, !!unreadable);
  mOut(`<div class="m-box"><h3>Subtitles</h3><p class="hint">${esc(msg)}</p>${lines.length ? pre(lines) : ""}</div>`);
}
// --- rukoji: releases posted or edited since the last check, through the usual import preview
async function rukojiUpdates() {
  const s = await api("/api/maintenance/rukoji-updates");
  mOut(`<div class="m-box"><h3>Check rukoji for updates</h3>
    <p class="hint">Lists rukoji releases posted or edited since the date below: new CDs in series you already have (ticked), edits to CDs you imported (ticked), and new series (left for you to tick). ${s.first ? `First check, so it starts 30 days back.` : `Last checked ${esc(fmtDate(s.checked_at.slice(0, 10)))}; the date moves on once you import.`}</p>
    <div class="m-btns" style="align-items:center"><label>Since <input type="date" id="rkSince" value="${esc(s.since.slice(0, 10))}"></label>
      <button class="btn primary" data-m="rk-check">Check</button></div></div><div id="rkOut"></div>`);
  M.rkSince = s.since;
}
async function rukojiCheck() {
  const out = $("#rkOut"); if (!out) return;
  const day = $("#rkSince").value;
  busy(out, "Asking rukoji…");
  try {
    // the saved checkpoint has a time of day; picking another date starts at midnight
    const since = day && day === M.rkSince.slice(0, 10) ? M.rkSince : day;
    const p = await api("/api/maintenance/rukoji-updates", { method: "POST", body: { since }, timeout: 180000 });
    const extra = [p.truncated && "More than 1,000 posts changed; the rest come on the next check.",
      p.skipped_posts && `${plural(p.skipped_posts, "notice, guide or release-list post")} left out.`].filter(Boolean).join(" ");
    if (!p.items.length) {
      out.innerHTML = `<div class="m-box"><p class="hint">No releases changed on rukoji since ${esc(fmtDate(since.slice(0, 10)))}.${extra ? " " + esc(extra) : ""}</p></div>`;
      return;
    }
    renderPreview(out, p, { banner: `rukoji since ${fmtDate(since.slice(0, 10))}`,
      onDone: () => { load().catch(() => {}); setTimeout(rukojiUpdates, 900); } });
    if (extra) out.insertAdjacentHTML("afterbegin", `<p class="hint">${esc(extra)}</p>`);
  } catch (err) { out.innerHTML = `<div class="err">${esc(err.message)}</div>`; }
}

async function mApply() {
  const act = M.pending; if (!act) return;
  if (act === "orphans" && !await ask("Delete these transcript folders? Transcripts you made with Whisper in them can't be recovered.", "Delete", true)) return;
  if (act === "tracknames" && !await ask("Rename these files and folders on disk? A backup of the library data is taken first; the audio files themselves are only renamed, never changed.", "Rename")) return;
  const r = await MACTIONS[act].run(false);
  M.pending = null;
  toast(MACTIONS[act].fmt(r)[0]);
  await renderHealth();
  load().catch(() => {});
}

// --- Fix series: every suggestion gets a tick box; only ticked ones are written
async function fixSeries() {
  M.pending = null;
  mOut(`<div class="m-box"><p class="hint" style="margin:0">Looking for series… (DLsite is asked about RJ / BJ codes)</p></div>`);
  const r = M.fix = await api("/api/maintenance/fix-series", { timeout: 300000 });
  const box = (sec, i) => `<input type="checkbox" data-fs="${sec}" value="${i}" checked>`;
  const no = v => v == null ? "" : ` <span class="x1">#${v}</span>`;
  const head = (sec, title, n, hint) => `<h3 style="margin-top:14px"><label><input type="checkbox" data-fs-all="${sec}" checked> ${title} · ${n}</label></h3><p class="hint">${hint}</p>`;
  const fill = r.fill.map((it, i) => `<div class="m-group"><label>${box("fill", i)}</label><div>${esc(it.title)}${it.owned ? "" : ` <span class="x1">(not owned)</span>`}
      <div>→ <b>${esc(it.series)}</b>${no(it.series_order)} <span class="x1">${esc(it.how)}</span></div></div></div>`);
  const merge = r.merge.map((g, i) => `<div class="m-group"><label>${box("merge", i)}</label><div>
      ${g.names.map((n, j) => `<label><input type="radio" name="fsm${i}" value="${j}" ${n.name === g.into ? "checked" : ""}> ${esc(n.name)} <span class="x1">×${n.cds}</span></label>`).join("")}</div></div>`);
  const order = r.order.map((it, i) => `<div class="m-group"><label>${box("order", i)}</label><div>${esc(it.title)}
      <div>→ <b>${esc(it.series)}</b>${no(it.order)}</div></div></div>`);
  const any = fill.length + merge.length + order.length;
  mOut(`<div class="m-box" id="fixSeries"><h3>Fix series</h3>
    <p class="hint">Untick anything that's wrong, then Apply. A series or order a CD already has is never overwritten.</p>
    ${r.notes.map(n => `<p class="hint">${esc(n)}</p>`).join("")}
    ${fill.length ? head("fill", "Missing series", fill.length, `Found for ${fill.length} of the ${plural(r.checked, "CD")} without one.`) + fill.join("") : `<p class="hint">No series found for the ${plural(r.checked, "CD")} without one.</p>`}
    ${merge.length ? head("merge", "One series, several spellings", merge.length, "Pick the spelling to keep; the others are renamed to it.") + merge.join("") : ""}
    ${order.length ? head("order", "Volume order", order.length, "Read from the title (Vol.2, Act.01, 第5日目) for CDs in a series with no order yet.") + order.join("") : ""}
    ${any ? `<p style="margin:12px 0 0"><button class="btn primary" data-m="fs-apply">Apply ticked</button></p>` : ""}</div>`);
}
async function fixSeriesApply() {
  const r = M.fix; if (!r) return;
  const ticked = sec => [...document.querySelectorAll(`#fixSeries input[data-fs="${sec}"]:checked`)].map(b => +b.value);
  const merge = ticked("merge").map(i => {
    const g = r.merge[i], pick = +(document.querySelector(`#fixSeries input[name="fsm${i}"]:checked`)?.value ?? 0);
    return { into: g.names[pick].name, names: g.names.map(n => n.name) };
  });
  const body = { fill: ticked("fill").map(i => r.fill[i]), merge, order: ticked("order").map(i => r.order[i]) };
  if (!body.fill.length && !merge.length && !body.order.length) return toast("Nothing is ticked.", true);
  const d = await api("/api/maintenance/fix-series", { method: "POST", body, timeout: 120000 });
  M.fix = null;
  mOut("");
  toast(`Series filled for ${plural(d.filled, "CD")}, ${plural(d.merged, "CD")} renamed, ${plural(d.ordered, "order number")} set`);
  await renderHealth();
  load().catch(() => {});
}

// --- CV names
async function renderCv() {
  const d = M.cv = await api("/api/seiyuu/suggestions");
  if (M.tab !== "cv") return;
  $("#maintOut").innerHTML = `
    <p class="hint" style="margin-top:0">Same person, different romanizations. The spelling you choose sticks: future imports use it too.</p>
    <div class="m-box"><h3>Fill missing romanizations</h3>
      <p class="hint">Some imports keep only the Japanese name. Reuse romanizations already known elsewhere in the library (exact Japanese match).</p>
      <div class="m-btns"><button class="btn" data-m="cv-fill-prev">Preview</button><button class="btn primary" data-m="cv-fill">Apply</button></div>
      <div id="cvFillOut"></div></div>
    <div class="m-box"><h3>English names for the JP / EN switch</h3>
      <p class="hint">Cast credited only in Japanese get a romaji name from the DLsite voice actor directory and the rukoji index.
        ${!d.missing_en ? "Restart the app to see which names still have none (it is running older code than this page)."
          : d.missing_en.length ? `${plural(d.missing_en.length, "name")} still ${d.missing_en.length === 1 ? "has" : "have"} none: ${esc(d.missing_en.slice(0, 12).join(", "))}${d.missing_en.length > 12 ? "…" : ""}.
        ${d.unasked_en ? `VNDB can fill most of the ${plural(d.unasked_en, "name")} it hasn't been asked about yet (about 2 seconds per 20 names).`
          : "VNDB doesn't know these either; pin a spelling below if you know one."} Only labels change; the library is not edited.` : "Every voice actor has one."}</p>
      ${d.unasked_en ? `<div class="m-btns"><button class="btn primary" data-m="cv-vndb">Look up on VNDB</button></div>` : ""}
      <div id="cvVndbOut"></div></div>
    <div class="m-box"><h3>Pin canon spelling</h3>
      <p class="hint">Lock a Japanese name to one romanization. Existing and future imports use it.</p>
      <form class="m-form" id="pinForm"><input name="jp" aria-label="Japanese name" placeholder="JP name (e.g. 茶介)" required><input name="en" aria-label="English spelling" placeholder="EN spelling (e.g. Chasuke)" required><button class="btn primary">Pin</button></form></div>
    <div class="m-box"><h3>Voice actors that look alike</h3>
      <p class="hint">${d.groups.length ? `${d.groups.length === 1 ? "One voice actor seems" : `${d.groups.length} voice actors seem`} to be written in several ways. Choose the spelling to keep; imports use it from then on.` : "Nobody seems to be written in two ways."}</p>
      ${d.groups.length ? `<div class="m-btns"><button class="btn primary" data-m="cv-check">Check ${d.groups.length === 1 ? "it" : "them"}</button></div>` : ""}</div>
    ${(d.joined || []).length ? `<h4 class="hint" style="text-transform:uppercase;letter-spacing:.08em;margin-top:20px">Joined spellings</h4>
      ${d.joined.map(j => `<div class="m-group"><div>${esc(j.aliases.join(", "))} → <b>${esc(j.canonical)}</b> <span class="x1">${plural(j.cds, "CD")}</span></div>
        <button class="btn" data-m="cv-apart" data-i="${j.id}">Take apart</button></div>`).join("")}` : ""}
    ${d.aliases.length ? `<h4 class="hint" style="text-transform:uppercase;letter-spacing:.08em;margin-top:20px">Saved spellings</h4>
      ${d.aliases.map(a => `<div class="m-group"><div>${esc(a.alias)} → <b>${esc(a.canonical_en)}</b> ${a.canonical_jp ? `<span class="jp">${esc(a.canonical_jp)}</span>` : ""}</div>
        <button class="btn" data-m="cv-del" data-a="${esc(a.alias)}">Remove</button></div>`).join("")}` : ""}`;
}
document.addEventListener("otome:names", () => { if (M.tab === "cv" && !$("#viewMaintenance").hidden) renderCv().catch(() => {}); });
async function cvFill(dry) {
  const r = await api("/api/seiyuu/backfill-romanizations", { method: "POST", body: { dry_run: dry } });
  $("#cvFillOut").innerHTML = pre([`${dry ? "Would fill" : "Filled"} ${plural(r.names, "name")} across ${plural(r.cds_changed, "CD")}.`,
    ...r.preview.map(p => `${p.title}: ${p.before} → ${p.after}`)]);
  if (!dry) { toast(`Filled ${plural(r.names, "romanization")}`); load().catch(() => {}); }
}

// --- CDs deleted with "don't bring back"
async function renderIgnored() {
  const { ignored } = await api("/api/ignored");
  const what = c => c.startsWith("src:") ? "Source entry " + c.slice(4) : c.startsWith("cat:") ? "Catalogue no. " + c.slice(4) : "Folder " + c.slice(5);
  mOut(`<div class="m-box" id="ignoredBox"><h3>CDs kept out · ${ignored.length}</h3>
    <p class="hint" style="margin-top:0">CDs you deleted with “Don't bring these back”, and the copies merged away in Duplicates. Import previews leave them unticked and Main Collection rescans skip them. Remove an entry to allow it again.</p>
    ${ignored.length ? ignored.map(r => `<div class="m-group"><div><b>${esc(r.title || "—")}</b> <span class="x1">${esc(what(r.code))} · ${r.reason === "merged" ? "merged away · " : ""}${esc(fmtDate(r.created_at))}</span></div>
      <button class="btn" data-m="unignore" data-a="${esc(r.code)}">Allow again</button></div>`).join("") : `<p class="hint">Nothing here yet.</p>`}</div>`);
  $("#ignoredBox")?.scrollIntoView({ behavior: smooth(), block: "start" });
}

// --- backup: automatic snapshots to another drive (core/backup.py), then the JSON export / import
const BK_REASON = { daily: "Daily", manual: "Made by hand", "before-restore": "Before a restore", "before-fix-series": "Before Fix series",
  "before-metadata": "Before metadata Apply", "before-merge": "Before merging duplicates", "before-tidy-titles": "Before title tidy-up",
  "before-mojibake": "Before mojibake repair", "before-split-works": "Before Fix works split", "before-cv-merge": "Before a CV merge", "before-join-names": "Before joining spellings",
  "before-cv-romanizations": "Before filling romanizations", "before-rukoji-titles": "Before rukoji titles",
  "before-restore-json": "Before a JSON import", "before-bulk-edit": "Before Edit selected", "before-bulk-delete": "Before deleting CDs", "before-delete": "Before deleting a CD" };
const bkWhen = fmtWhen;
async function renderBackup() {
  let st = null;
  try { st = await api("/api/backup"); } catch (e) { st = { error: e.message }; }
  if (M.tab !== "backup") return;
  const warn = !st || st.error ? `<div class="err">${esc(st && st.error || "Couldn't read the backup status")}${/not found/i.test(st && st.error || "") ? " — restart the app to get automatic backups." : ""}</div>`
    : !st.enabled ? `<div class="bk-warn"><p><b>Automatic backups are off.</b> If the library is damaged or CDs are deleted by mistake, only backups made before now can bring them back.</p>
        <button class="btn primary" data-m="bk-on">Turn on</button></div>`
    : !st.drive_ok ? `<p class="bk-warn">The backup drive isn't connected, so today's backup was skipped. ${st.last_ok ? `Last good backup: ${esc(bkWhen(st.last_ok))}.` : "No backup has been made yet."}</p>`
    : st.last_error && (!st.last_ok || st.last_error.at > st.last_ok) ? `<p class="bk-warn">The last backup failed: ${esc(st.last_error.message)}</p>`
    : st.stale ? `<p class="bk-warn">The last backup is more than 3 days old (${esc(bkWhen(st.last_ok))}).</p>` : "";
  const list = (st && st.backups) || [];
  const same = st && !st.error && st.same_drive ? `<p class="bk-warn">The backups are on the same drive as the app. They cover mistakes, but not that drive failing.</p>` : "";
  $("#maintOut").innerHTML = `
    <div class="m-box"><h3>Automatic backups</h3>
      <p class="hint">Once a day, and right before bulk fixes, the library database, your settings files, covers and transcripts
        are copied to a folder on another drive. Covers and transcripts are only copied once each, so daily backups stay small.
        Kept: ${st && st.keep ? `the last ${st.keep.daily} days, one a week for ${st.keep.weeks} weeks, and the last ${st.keep.before} made before a bulk fix` : ""}.</p>
      ${warn}${same}
      ${st && !st.error ? `
      <div class="bk-row">
        <label class="field grow"><span>Backup folder</span><input id="bkFolder" value="${esc(st.folder)}" spellcheck="false"></label>
        <button class="btn" data-m="bk-folder">Save folder</button>
        <button class="btn ghost" data-m="bk-open">📁 Open</button>
      </div>
      <div class="bk-row">
        <label class="m-check"><input type="checkbox" id="bkOn" ${st.enabled ? "checked" : ""}> Back up automatically</label>
        <span class="muted">${st.last_ok ? `Last backup ${esc(bkWhen(st.last_ok))}` : "No backup yet"}</span>
        <span class="spacer"></span>
        <button class="btn primary" data-m="bk-now">Back up now</button>
      </div>
      ${list.length ? `<div class="bk-scroll"><table class="table bk-list"><thead><tr><th>When</th><th>Why</th><th>CDs</th><th>Size</th><th></th></tr></thead><tbody>
        ${list.map((b, i) => `<tr${i >= 5 ? ` class="bk-more" hidden` : ""}><td>${esc(bkWhen(b.made_at))}</td><td>${esc(BK_REASON[b.reason] || b.reason)}</td>
          <td>${b.cds ?? "?"}${b.owned != null ? ` <span class="muted">(${b.owned} owned)</span>` : ""}</td><td>${b.size ? fmtSize(b.size) : ""}</td>
          <td><button class="btn ghost" data-m="bk-restore" data-a="${esc(b.name)}">Restore</button></td></tr>`).join("")}</tbody></table></div>
        ${list.length > 5 ? `<button class="link-btn" data-m="bk-all">Show all ${list.length} backups</button>` : ""}`
        : `<p class="hint">No backups in this folder yet.</p>`}` : ""}
    </div>
    <div class="m-box"><h3>Move the library (JSON)</h3>
      <p class="hint">Export saves every CD with its cast, tags, ratings, notes, translations, listening history and saved CV spellings as one file, to keep or move to another PC (cover images stay in data/covers). Import also reads an Otome CD Shelf (single-file HTML app) backup. CDs already in the library are skipped unless you tick Overwrite. Export for Otome CD Shelf embeds the cover images (the file can be large) so that app can restore them too.</p>
      <div class="m-btns bk-json"><button class="btn" data-m="export">Export JSON</button>
        <button class="btn" data-m="export-shelf" title="Write the same library with cover images embedded, to restore in Otome CD Shelf">Export for Otome CD Shelf</button>
        <span class="bk-sep"></span>
        <input type="file" id="importFile" accept=".json,application/json">
        <label class="m-check"><input type="checkbox" id="importReplace"> Overwrite existing</label>
        <button class="btn" data-m="import">Import JSON</button></div><div id="importOut"></div></div>`;
}
async function bkAction(m, b) {
  if (m === "bk-now") {
    toast("Backing up…");
    const r = await api("/api/backup/now", { method: "POST", timeout: 600000 });
    toast(`Backed up ${plural(r.made.cds, "CD")}`);
  } else if (m === "bk-folder") {
    const folder = $("#bkFolder").value;
    try { await api("/api/backup/settings", { method: "POST", body: { folder } }); }
    catch (err) {
      if (!/same drive/i.test(err.message)) throw err;
      if (!await ask("Keep the backups on the same drive as the app?\nThey will still bring back CDs you delete or change by mistake, but if that drive fails, the backups are lost with it. Another drive is safer.", "Use this folder")) return;
      await api("/api/backup/settings", { method: "POST", body: { folder, same_drive_ok: true } });
    }
    toast("Backup folder saved");
  } else if (m === "bk-on") {
    await api("/api/backup/settings", { method: "POST", body: { enabled: true } });
    toast("Automatic backups on");
  } else if (m === "bk-open") {
    await api("/api/backup/open", { method: "POST" });
    return;
  } else if (m === "bk-restore") {
    const row = b.closest("tr").cells[0].textContent;
    if (!await ask(`Put the library back as it was on ${row}?\n\nA backup of how it is now is made first, so you can undo this from the same list.`, "Restore", true)) return;
    toast("Restoring…");
    const r = await api("/api/backup/restore", { method: "POST", body: { name: b.dataset.a }, timeout: 600000 });
    await load();
    toast(`Restored: ${plural(r.cds, "CD")}`);
  }
  await renderBackup();
}
async function mExport(withCovers = false) {
  const data = await api("/api/maintenance/export" + (withCovers ? "?covers=1" : ""), { timeout: 600000 });
  const a = document.createElement("a");
  a.href = URL.createObjectURL(new Blob([JSON.stringify(data)], { type: "application/json" }));
  a.download = `${withCovers ? "otome-cd-for-shelf" : "otome-cd-backup"}-${new Date().toISOString().slice(0, 10)}.json`;
  a.click(); setTimeout(() => URL.revokeObjectURL(a.href), 2000);
  toast(`Exported ${plural(data.cds.length, "CD")}${withCovers ? " with covers" : ""}`);
}
async function mImport() {
  const f = $("#importFile").files[0];
  if (!f) return toast("Choose a backup file first.", true);
  let backup;
  try { backup = JSON.parse(await f.text()); } catch { return toast("That file isn't valid JSON.", true); }
  const r = await api("/api/maintenance/import", { method: "POST", body: { backup, replace: $("#importReplace").checked }, timeout: 600000 });
  $("#importOut").innerHTML = pre([`Added ${r.added}, updated ${r.updated}, skipped ${r.skipped}.`]);
  toast("Backup imported"); load().catch(() => {});
}

$("#pairMobileBtn").addEventListener("click", async e => {
  // turns the phone app's network calls on (remembered); the Phone page shows the code and paired phones
  const desktop = window.otomeDesktop;
  const tab = desktop ? null : window.open("about:blank", "_blank");
  try {
    await api("/api/mobile/on", { method: "POST" });
    if (desktop) desktop.openPhonePage();
    else if (tab) tab.location = "/mobile";
    else location.href = "/mobile";
  } catch (err) {
    if (tab) tab.close();
    // an app started before Pair mobile existed doesn't know the call; the page itself is read fresh from disk
    toast(/not found/i.test(err.message) ? "Restart the app to use Pair mobile (it was started before this update)." : err.message, true);
  }
});
$("#viewMaintenance").addEventListener("click", async e => {
  const t = e.target.closest(".mtabs button");
  if (t) return setMTab(t.dataset.mtab);
  for (const d of document.querySelectorAll("#viewMaintenance details.tx-menu[open]")) if (!d.contains(e.target) || e.target.closest(".tx-menu-pop button")) d.open = false;
  const b = e.target.closest("[data-m]");
  if (!b) return;
  b.disabled = true;
  try {
    const m = b.dataset.m;
    if (m === "apply") await mApply();
    else if (m === "fs-apply") await fixSeriesApply();
    else if (m === "cv-check") await OtomeNames.review("voice", () => renderCv().catch(() => {}));
    else if (m === "cv-apart") { await OtomeNames.apart(M.cv.joined.find(j => j.id === +b.dataset.i)); await renderCv(); }
    else if (m === "cv-fill-prev") await cvFill(true);
    else if (m === "cv-fill") await cvFill(false);
    else if (m === "cv-vndb") {
      $("#cvVndbOut").innerHTML = `<p class="hint">Asking VNDB…</p>`;
      const r = await api("/api/seiyuu/lookup-romaji", { method: "POST", body: {} });
      toast(`VNDB knew ${r.found} of ${plural(r.asked, "name")}`);
      await renderCv(); load().catch(() => {});
    }
    else if (m === "cv-del") { await api("/api/seiyuu/aliases/" + encodeURIComponent(b.dataset.a), { method: "DELETE" }); await renderCv(); }
    else if (m === "unignore") { await api("/api/ignored/" + encodeURIComponent(b.dataset.a), { method: "DELETE" }); b.closest(".m-group").remove(); }
    else if (m === "export") await mExport();
    else if (m === "export-shelf") await mExport(true);
    else if (m === "import") await mImport();
    else if (m === "bk-all") { $$("#maintOut .bk-more").forEach(r => { r.hidden = false; }); b.remove(); }
    else if (m.startsWith("bk-")) await bkAction(m, b);
    else await mAction(m);
  } catch (err) { toast(err.message, true); }
  finally { b.disabled = false; }
});
$("#viewMaintenance").addEventListener("change", e => {
  if (e.target.id === "bkOn") return api("/api/backup/settings", { method: "POST", body: { enabled: e.target.checked } })
    .then(() => toast(e.target.checked ? "Automatic backups on" : "Automatic backups off")).then(renderBackup).catch(err => toast(err.message, true));
  const all = e.target.dataset?.fsAll;
  if (all) document.querySelectorAll(`#fixSeries input[data-fs="${all}"]`).forEach(b => { b.checked = e.target.checked; });
});
$("#viewMaintenance").addEventListener("submit", async e => {
  if (e.target.id !== "pinForm") return;
  e.preventDefault();
  const fd = new FormData(e.target);
  try {
    const r = await api("/api/seiyuu/pin", { method: "POST", body: { canonical_jp: fd.get("jp"), canonical_en: fd.get("en") } });
    toast(`Pinned ${r.canonical_jp} → ${r.canonical_en} (${plural(r.cds_changed, "CD")} updated)`);
    await renderCv(); load().catch(() => {});
  } catch (err) { toast(err.message, true); }
});

// show the Collection narrowed to one filter value (Browse's "Show in Collection")
function filterLibrary(key, val) { state.f[key] = val; saveFilters(); syncControls(); renderFacets(); renderList(); showView("library"); }

window.OtomeApp = { smooth, $, $$, esc, api, toast, toastAction, state, store, coverSrc, altTitle, fmtDate, NOTE_SVG, showView, views, safeUrl, fmtSecs,
  listenStatus, listenBadge, ago, filterLibrary, openDetail, linkFolder, pickAndLink, loadOverview, refreshOverview, fitTop, trCfg, saveTr, pre, plural, fmtSize, renderDicts,
  loadJiten, diffPill, diffStats, DIFF, cmpStr, cdMatches, pollActivity, openTools, vaShown, vaOther, goHash, renameView,
  vaNames, shownTitle, coverThumb, seriesFamily, seriesShown, seriesOther, seriesParts, labelShown, labelOther, staffOf, charNames, charKey, searchText, searchWords,
  ask, askText, fmtWhen, saveFilters, reload: load };

// ------------------------------------------------------------ boot
state.f = Object.assign(state.f, store.get("otome.filters", {}));
if (AUDIENCES.includes(state.f.type)) { state.f.audience = state.f.type; state.f.type = ""; }      // a filter saved when these were types
state.tagLang = store.get("otome.tagLang", "en") === "jp" ? "jp" : "en";
state.tagPlace = TAG_PLACES.includes(store.get("otome.tagPlace", "notes")) ? store.get("otome.tagPlace", "notes") : "notes";   // an old "both" setting becomes Notes
state.view = store.get("otome.view", "grid");
state.metaLang = store.get("otome.metaLang", "en") === "jp" ? "jp" : "en";
syncControls();
applyLabels(store.get("otome.hideLabels", false));
applyTokuten(store.get("otome.hideTokuten", false));
api("/api/sources").then(r => { state.sources = r.sources; renderSourcesSelect(); renderScanSources(); renderTools(); pollCatalogs(); pollWhisperPill(); });
pollActivity();
api("/api/wishlist").then(r => { state.wish = new Set(r.items.map(i => i.cd_id)); }).catch(() => {});
load().then(loadOverview).then(() => { loadJiten(); return pollColl(); }).catch(e => { $("#list").innerHTML = `<div class="err">Couldn't load the library: ${esc(e.message)}</div>`; });

// ------------------------------------------------------------ suggest similar CDs
const sug = { cd: null, opts: null, steps: [], i: 0, ans: {}, unowned: true, results: null, busy: false };
function sugSteps(o) {
  const steps = [];
  if (o.cast.length) steps.push({ k: "cast", q: "Was it the voice?", sub: "Pick any cast members you want more of.", opts: o.cast.map(c => [c.id, c.name]) });
  if (o.themes.length) steps.push({ k: "themes", q: "Which themes did you like?", sub: "Skip if nothing stood out.", opts: o.themes.map(t => [t, t]) });
  steps.push({ k: "length", q: "How about the length?", sub: o.minutes ? `It ran ${Math.round(o.minutes)} minutes.` : "No runtime is recorded for this CD, so this won't change the matches.",
    single: true, opts: [["shorter", "Shorter"], ["similar", "Similar"], ["longer", "Longer"]] });
  steps.push({ k: "setting", q: "Where should the next one come from?", sub: "Same world, or just the same kind of release.",
    opts: [["series", "Same series"], ["source", "Same source"], ["type", "Same CD type"]] });
  if (o.tags.length) steps.push({ k: "tags", q: "Any particular tags?", sub: "Features of the recording or content.", opts: o.tags.map(t => [t, t]) });
  return steps;
}
async function openSuggest(cd) {
  Object.assign(sug, { cd, i: 0, results: null, busy: true, ans: {} });
  $("#sugOv").hidden = false;
  $("#sugBody").innerHTML = `<p class="hint">Looking at ${esc(cd.title)}…</p>`;
  try {
    sug.opts = (await api(`/api/suggest/options?cd_id=${cd.id}`)).options;
    sug.steps = sugSteps(sug.opts);
    sug.busy = false;
    renderSuggest();
  } catch (err) { sug.busy = false; $("#sugBody").innerHTML = `<div class="err">${esc(err.message)}</div>`; }
}
function closeSuggest() { $("#sugOv").hidden = true; }
function sugDots() { return `<span class="sug-dots">${sug.steps.map((_, n) => `<i class="${n < sug.i || sug.results ? "done" : ""}"></i>`).join("")}</span>`; }
function renderSuggest() {
  const cd = sug.cd, cover = coverSrc(cd);
  const head = `<div class="sug-head">${cover ? `<img src="${esc(cover)}" alt="">` : `<span class="sug-ph">${NOTE_SVG}</span>`}
    <div><div class="hint">You just listened to</div><b>${esc(cd.title)}</b>
    <div class="hint">${esc([cd.cd_type, fmtSecs(cd.length_s), cd.series].filter(Boolean).join(" · "))}</div></div>${sugDots()}</div>`;
  if (sug.results) {
    const r = sug.results;
    $("#sugBody").innerHTML = head + `<div class="sug-stage"><div class="sug-top"><h3>Try these next</h3>
      <label class="hint"><input type="checkbox" data-sug="unowned" ${sug.unowned ? "checked" : ""}> Include CDs I don't own</label></div>
      ${r.length ? r.map(x => `<div class="sug-res" data-sug-open="${x.id}" role="button" tabindex="0" data-kb>
        ${x.cover ? `<img src="${esc("/covers/" + encodeURIComponent(x.cover))}" alt="">` : `<span class="sug-ph">${NOTE_SVG}</span>`}
        <div><b>${esc(x.title)}</b>
        <div class="hint">${esc([x.cast.join(", "), fmtSecs(x.length_s), x.owned ? "In your library" : "Not owned yet"].filter(Boolean).join(" · "))}</div>
        <div>${x.why.map(w => `<span class="sug-why">${esc(w)}</span>`).join("")}</div></div></div>`).join("")
        : `<p class="hint">Nothing matched those answers. Try skipping a question or including CDs you don't own.</p>`}
      <div class="actions"><button class="btn" data-sug="redo">Start over</button><button class="btn" data-sug="tune">Adjust answers</button></div></div>`;
    return;
  }
  const s = sug.steps[sug.i], picked = [].concat(sug.ans[s.k] || []);
  $("#sugBody").innerHTML = head + `<div class="sug-stage"><div class="hint">Question ${sug.i + 1} of ${sug.steps.length}</div>
    <h3>${s.q}</h3><p class="hint">${esc(s.sub)}</p>
    <div class="sug-chips">${s.opts.map(([v, label]) => `<button class="sug-chip ${picked.includes(v) ? "on" : ""}" data-sug-pick="${esc(String(v))}">${esc(label)}</button>`).join("")}</div>
    <div class="actions sug-nav"><button class="btn" data-sug="back" ${sug.i ? "" : 'style="visibility:hidden"'}>Back</button>
      <span><button class="btn" data-sug="skip">Skip</button>
      <button class="btn primary" data-sug="next">${sug.i === sug.steps.length - 1 ? "Show suggestions" : "Next"}</button></span></div></div>`;
}
async function sugFind() {
  sug.busy = true;
  $("#sugBody").innerHTML = `<p class="hint">Finding matches…</p>`;
  try {
    sug.results = (await api("/api/suggest", { method: "POST", body: { cd_id: sug.cd.id, answers: sug.ans, include_unowned: sug.unowned } })).suggestions;
    sug.busy = false;
    renderSuggest();
  } catch (err) { sug.busy = false; $("#sugBody").innerHTML = `<div class="err">${esc(err.message)}</div>`; }
}
function sugAdvance(skip) {
  if (skip) delete sug.ans[sug.steps[sug.i].k];
  if (sug.i >= sug.steps.length - 1) { sug.i = sug.steps.length; return sugFind(); }
  sug.i++; renderSuggest();
}
$("#sugOv").addEventListener("click", e => {
  if (sug.busy) return;
  if (e.target.closest("[data-close]") || e.target === $("#sugOv")) return closeSuggest();
  const pick = e.target.closest("[data-sug-pick]");
  if (pick) {
    const s = sug.steps[sug.i], opt = s.opts.find(([v]) => String(v) === pick.dataset.sugPick)[0], cur = [].concat(sug.ans[s.k] || []);
    const next = s.single ? (cur[0] === opt ? [] : [opt]) : cur.includes(opt) ? cur.filter(v => v !== opt) : [...cur, opt];
    if (next.length) sug.ans[s.k] = s.single ? next[0] : next; else delete sug.ans[s.k];
    return renderSuggest();
  }
  const open = e.target.closest("[data-sug-open]");
  if (open) { closeSuggest(); return openDetail(+open.dataset.sugOpen); }
  const act = e.target.closest("[data-sug]")?.dataset.sug;
  if (act === "back") { sug.i--; renderSuggest(); }
  else if (act === "skip") sugAdvance(true);
  else if (act === "next") sugAdvance(false);
  else if (act === "redo") { sug.ans = {}; sug.i = 0; sug.results = null; renderSuggest(); }
  else if (act === "tune") { sug.i = 0; sug.results = null; renderSuggest(); }
});
$("#sugOv").addEventListener("change", e => {
  if (e.target.dataset.sug === "unowned") { sug.unowned = e.target.checked; sugFind(); }
});

// shared with tour.js
window.otome = { $, $$, esc, api, store, toast, openDetail, NOTE_SVG, get current() { return current; } };
})();
