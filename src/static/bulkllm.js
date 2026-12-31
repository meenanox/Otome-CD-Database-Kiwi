/* Library > select CDs > ✦ Mine + Translate: for every selected CD that has Japanese subtitles, the LLM first mines
   glossary + voice notes from the details and script, then translates the subtitles to English (the same job as the
   Transcription tab's Translate, queued one CD after another). The ⚙ beside it picks which LLM does each task.
   Loaded after app.js, which exposes window.OtomeApp. */
(() => {
"use strict";
const { $, esc, api, toast, store, trCfg } = window.OtomeApp;

const KEY = "otome.bulkLlm";
// per task: own = its own server + model; otherwise it follows the Translate options (a CD's 🌐 Translate… panel)
const S = Object.assign({ mine: { own: false, base_url: "", model: "" }, translate: { own: false, base_url: "", model: "" } }, store.get(KEY, {}));
// which steps a press of the button runs: either one, or both (mining first)
S.run = Object.assign({ mine: true, translate: true }, S.run);
if (!S.run.mine && !S.run.translate) S.run = { mine: true, translate: true };
const save = () => store.set(KEY, S);
const M = { models: {}, err: {} };           // model lists per address

const ov = document.createElement("div");
ov.className = "overlay"; ov.hidden = true; ov.id = "bulkLlmOv";
ov.innerHTML = `<section class="modal" role="dialog" aria-modal="true" aria-labelledby="bllTitle">
  <header class="mhead"><h2 id="bllTitle">Language models</h2><button class="x" data-bll="close" aria-label="Close">×</button></header>
  <div class="mbody" id="bllBody"></div></section>`;
document.body.appendChild(ov);
const body = $("#bllBody", ov);

// the server + model a task will use
function resolve(task) {
  const t = S[task];
  if (t.own) return { base_url: t.base_url, model: t.model };
  if (task === "mine" && S.translate.own) return resolve("translate");          // mining follows the translator
  return trCfg.kind === "llm" ? { base_url: trCfg.base_url, model: trCfg.model } : { base_url: "", model: "" };
}
const label = task => resolve(task).model || "no model chosen";

async function loadModels(url, force = false) {
  if (!url || (!force && M.models[url])) return;
  M.models[url] = null; M.err[url] = "";
  draw();
  try { M.models[url] = (await api(`/api/translate/models?url=${encodeURIComponent(url)}`, { timeout: 15000 })).models; }
  catch (e) { M.models[url] = []; M.err[url] = e.message; }
  // the <select> shows the first model, but state would still hold "": seed it, or Run refuses with "Pick a model"
  // even though the dialog visibly shows one (picking the displayed option fires no change event).
  const list = M.models[url] || [];
  for (const task of ["mine", "translate"]) {
    const t = S[task];
    if (t.own && t.base_url === url && !list.includes(t.model)) t.model = list[0] || "";
  }
  save();
  draw();
}

function taskRow(task, title, hint) {
  const t = S[task], list = M.models[t.base_url];
  const follow = task === "mine" && S.translate.own ? "the translating model" : "the Translate options' model";
  const options = list === undefined ? `<option>Press Refresh</option>`
    : list === null ? `<option>Looking for models…</option>`
    : !list.length ? `<option value="">No models found</option>`
    : list.map(m => `<option value="${esc(m)}" ${m === t.model ? "selected" : ""}>${esc(m)}</option>`).join("");
  return `<div class="bll-task">
    <h3>${title}</h3><p class="hint">${hint}</p>
    <label class="m-check bll-step"><input type="checkbox" data-bll="step" data-task="${task}" ${S.run[task] ? "checked" : ""}> <b>Run this step</b></label>
    <label class="m-check"><input type="checkbox" data-bll="own" data-task="${task}" ${t.own ? "" : "checked"}> Same as ${follow}${t.own ? "" : ` <span class="muted">(${esc(label(task))})</span>`}</label>
    ${t.own ? `<div class="tr-row">
      <label class="field grow"><span>Address</span><input data-bll="url" data-task="${task}" value="${esc(t.base_url)}" spellcheck="false" placeholder="http://127.0.0.1:1234/v1"></label>
      <label class="field grow"><span>Model</span><select data-bll="model" data-task="${task}" ${list && list.length ? "" : "disabled"}>${options}</select></label>
      <button class="btn ghost" data-bll="refresh" data-task="${task}">↻ Refresh</button></div>
      ${M.err[t.base_url] ? `<p class="tr-err">${esc(M.err[t.base_url])}</p>` : ""}` : ""}
  </div>`;
}
function draw() {
  if (ov.hidden) return;
  body.innerHTML = `<p class="hint">Tick the steps the button runs: one, or both (mining first). Each can use its own model, for example a larger one to read the script for names and a faster one to translate.
    A model box ticked "Same as" follows the model set in a CD's <b>🌐 Translate…</b> panel${trCfg.kind === "llm" ? "" : " (that one is on Web translation, so pick a model below)"}.</p>
    ${taskRow("mine", "✦ Mining", "Reads each CD's details and script for names, terms and each speaker's voice.")}
    ${taskRow("translate", "🌐 Translating", "Writes the English subtitles, cue by cue.")}
    <div class="actions"><button class="btn primary" data-bll="close">Done</button></div>`;
}
function openCog() {
  ov.hidden = false; draw();
  for (const task of ["mine", "translate"]) if (S[task].own) loadModels(S[task].base_url);
}
function close() { ov.hidden = true; save(); refreshLabel(); }
ov.addEventListener("mousedown", e => { if (e.target === ov) close(); });
document.addEventListener("keydown", e => { if (e.key === "Escape" && OtomeFocus.escTop === ov) close(); });
ov.addEventListener("click", e => {
  const b = e.target.closest("[data-bll]"); if (!b) return;
  if (b.dataset.bll === "close") close();
  if (b.dataset.bll === "refresh") loadModels(S[b.dataset.task].base_url, true);
});
ov.addEventListener("change", e => {
  const el = e.target.closest("[data-bll]"); if (!el) return;
  const t = S[el.dataset.task];
  if (el.dataset.bll === "step") {
    S.run[el.dataset.task] = el.checked;
    if (!S.run.mine && !S.run.translate) { S.run[el.dataset.task === "mine" ? "translate" : "mine"] = true; toast("At least one step has to run."); }
    save(); draw(); refreshLabel();
  } else if (el.dataset.bll === "own") {
    t.own = !el.checked;
    if (t.own && !t.base_url) t.base_url = trCfg.base_url || "http://127.0.0.1:1234/v1";
    save(); draw(); if (t.own) loadModels(t.base_url);
  } else if (el.dataset.bll === "url") { t.base_url = el.value.trim(); t.model = ""; save(); loadModels(t.base_url, true); }
  else if (el.dataset.bll === "model") { t.model = el.value; save(); }
});

const stepName = () => S.run.mine && S.run.translate ? "✦ Mine + Translate" : S.run.mine ? "✦ Mine" : "🌐 Translate";
function refreshLabel() {
  const b = document.querySelector('#selBar [data-sel="llm"]');
  if (!b) return;
  b.textContent = stepName();
  b.title = `${S.run.mine ? "Mine glossary + voice notes" : ""}${S.run.mine && S.run.translate ? ", then " : ""}${S.run.translate ? "translate to English" : ""}, for the selected CDs that have Japanese subtitles. `
    + `${S.run.mine ? `Mining: ${label("mine")}. ` : ""}${S.run.translate ? `Translating: ${label("translate")}. ` : ""}The ⚙ chooses the steps and the models.`;
}

// the whole run: one subtranslate job per selected CD (mine first, then translate), queued on the server
async function run(cds, btn) {
  const doMine = S.run.mine, doTr = S.run.translate;
  const tr = resolve("translate"), mn = resolve("mine");
  if ((doTr && !tr.model) || (doMine && !mn.model && !tr.model)) {
    toast("Pick a model first: use the ⚙ next to the button (or set one in a CD's Translate… panel).", true); openCog(); return;
  }
  const mineWith = mn.model ? mn : tr;
  const linked = cds.filter(c => c.audio_dir), nofolder = cds.length - linked.length;
  if (!linked.length) return toast("None of the selected CDs has an audio folder linked.", true);
  if (btn) btn.disabled = true;
  const n = { started: 0, done: 0, notx: 0, busy: 0 }, errs = [];
  const separate = doMine && mineWith.model && (mineWith.model !== tr.model || mineWith.base_url !== tr.base_url);
  for (const cd of linked) {
    try {
      if (doTr) {
        await api(`/api/cds/${cd.id}/subtranslate`, { method: "POST", body: {
          engine: "llm", base_url: tr.base_url, model: tr.model, mine: doMine, learn: true, transcribe: false,
          ...(separate ? { mine_base_url: mineWith.base_url, mine_model: mineWith.model } : {}) } });
      } else {
        await api(`/api/cds/${cd.id}/vocab/mine`, { method: "POST", body: { base_url: mineWith.base_url, model: mineWith.model } });
      }
      n.started++;
    } catch (err) {
      if (/no transcript|nothing to translate|transcribe the track first/i.test(err.message)) n.notx++;
      else if (/Every track with a transcript/i.test(err.message)) n.done++;
      else if (/already being/i.test(err.message)) n.busy++;
      else errs.push(`${cd.title}: ${err.message}`);
    }
  }
  if (btn) btn.disabled = false;
  if (errs.length) console.warn(stepName(), errs);
  const what = doMine && doTr ? `mining with ${mineWith.model}, then translating with ${tr.model}` : doMine ? `mining with ${mineWith.model}` : `translating with ${tr.model}`;
  toast([n.started && `Queued ${n.started} CD${n.started === 1 ? "" : "s"}: ${what}`,
    n.done && `${n.done} already translated`, n.notx && `${n.notx} with no transcript yet (use Transcribe selected first)`,
    n.busy && `${n.busy} already running`, nofolder && `${nofolder} with no audio folder`, errs.length && `${errs.length} failed (${errs[0]})`]
    .filter(Boolean).join(" · ") || "Nothing to do", !!errs.length);
  if (n.started) { window.OtomeApp.pollActivity?.(); window.OtomeApp.loadOverview?.(); }
}

window.OtomeBulkLlm = { run, openCog };
refreshLabel();
})();
