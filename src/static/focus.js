/* Keyboard focus, shared by every screen (loaded before app.js).
   - While a window, the Activity panel or the tour is open, the app behind it is inert: Tab can't wander there.
   - Opening one moves the focus into it; closing it hands the focus back to what opened it.
   - Escape closes one thing at a time: an open ⋯ menu first, then the top window.
   - [data-kb] marks a clickable element that isn't a real button or link: Enter (and Space for a button) clicks it. */
(() => {
"use strict";
const LAYER = ".overlay, .act-panel, .tour";
// what goes inert behind a window. Named one by one: anything else in the page isn't ours (Yomitan's popup, a
// password manager) or is drawn above the windows (messages, the mini player), and has to stay usable
const PAGE = ".top, #bkAlert, [data-view-pane], .selbar, " + LAYER;
const seen = [];                                          // the last focused elements, newest last
let stack = [], made = new Set(), escTop = null;

const shown = el => el.isConnected && !el.closest("[hidden], [inert]") && el.getClientRects().length > 0;
const layers = () => [...document.body.children].filter(el => el.matches(LAYER) && !el.hidden)
  .map((el, i) => ({ el, i, z: +getComputedStyle(el).zIndex || 0 })).sort((a, b) => a.z - b.z || a.i - b.i).map(x => x.el);
const top = () => layers().pop() || null;

// a selector that finds the same control again after its part of the page was drawn anew
function twinSel(el) {
  if (el.id) return "#" + CSS.escape(el.id);
  const data = [...el.attributes].filter(a => a.name.startsWith("data-")).map(a => `[${a.name}="${CSS.escape(a.value)}"]`).join("");
  return data ? el.localName + data : "";
}
const focus = el => el.focus({ preventScroll: true });
function giveBack(list) {
  for (const { el, sel } of [...list].reverse()) {
    const to = shown(el) ? el : !el.isConnected && sel ? [...document.querySelectorAll(sel)].find(shown) : null;
    if (to) { focus(to); if (document.activeElement === to) return true; }
  }
  return false;
}
function sync() {
  const live = layers(), over = live[live.length - 1] || null;
  const closed = stack.filter(s => !live.includes(s.el));
  const old = stack;
  stack = live.map(el => old.find(s => s.el === el) || { el, back: seen.filter(s => !el.contains(s.el)) });
  for (const el of document.body.children) {
    // a closed window stays usable: whoever opens it may focus a button in it straight away
    const off = !!over && el !== over && el.matches(PAGE) && !(el.matches(LAYER) && el.hidden);
    if (off && !el.inert) { el.inert = true; made.add(el); }
    else if (!off && made.has(el)) { el.inert = false; made.delete(el); }
  }
  const at = document.activeElement, lost = !at || at === document.body || !shown(at);
  if (!closed.length && live.length <= old.length) return;
  if (over ? over.contains(at) && !lost : !lost) return;
  if (at && at.closest("#toasts") && !lost) return;       // e.g. the Undo button after a delete
  if (closed.length && giveBack(closed[closed.length - 1].back)) return;
  if (!over) { const tab = [...document.querySelectorAll(".nav .on")].find(shown); if (tab) focus(tab); return; }
  const box = over.querySelector('[role="dialog"], [role="alertdialog"]') || over;
  if (!box.hasAttribute("tabindex")) box.tabIndex = -1;
  focus(box);
}
// redraw part of the page without losing the keyboard's place in it
function keep(root, draw) {
  const at = document.activeElement;
  const sel = root && at && at !== root && root.contains(at) ? twinSel(at) : "";
  const n = sel ? [...root.querySelectorAll(sel)].indexOf(at) : -1;
  const out = draw();
  if (sel && !at.isConnected && document.activeElement === document.body) {
    const same = [...root.querySelectorAll(sel)], to = same[n] || same[0] || (root.hasAttribute("tabindex") ? root : null);
    if (to) focus(to);
  }
  return out;
}

document.addEventListener("focusin", e => {
  const i = seen.findIndex(s => s.el === e.target);
  if (i >= 0) seen.splice(i, 1);
  seen.push({ el: e.target, sel: twinSel(e.target) });
  if (seen.length > 12) seen.shift();
});
document.addEventListener("keydown", e => {
  if (e.key === "Escape") {
    escTop = top();
    const menu = [...document.querySelectorAll("details.tx-menu[open]")].find(shown);
    if (menu) { menu.open = false; focus(menu.querySelector("summary")); e.preventDefault(); e.stopImmediatePropagation(); }
  } else if (e.target.matches?.("[data-kb]") && (e.key === "Enter" || (e.key === " " && e.target.getAttribute("role") === "button"))) {
    e.preventDefault(); e.stopImmediatePropagation(); e.target.click();
  }
}, true);

const seenLayers = new WeakSet(), onHide = new MutationObserver(sync);
function watch() {
  for (const el of document.body.children) if (el.matches(LAYER) && !seenLayers.has(el)) {
    seenLayers.add(el); onHide.observe(el, { attributes: true, attributeFilter: ["hidden"] });
  }
}
watch();
new MutationObserver(() => { watch(); sync(); }).observe(document.body, { childList: true });

// escTop: the window that was on top when Escape was pressed; only that one may close
window.OtomeFocus = { top, keep, get escTop() { return escTop; } };
})();
