(() => {
"use strict";
const { $, $$, esc, api, store, toast, openDetail, NOTE_SVG } = window.otome;
const openCd = () => window.otome.current;     // the CD page that is open, if any
// Built-in player for CDs with a linked folder (Scan folder to add).
// One <video> element plays everything (audio files too), so the mini bar keeps playing while you
// browse. Subtitles (SRT/WebVTT, decoded by the server) follow the audio; speaker labels are hidden
// unless switched on. Each track remembers where you paused (saved on the server).
// Pop-out mini window, always on top:
//   Chromium  Document Picture-in-Picture (the themed mini player itself)
//   Safari    picture-in-picture of a small drawn video (cover, line, progress)
//   Firefox   the same drawn video; Firefox's own PiP button pops it out (no API for pages)

const PL_SAVE_EVERY = 5;        // seconds between saved positions while playing
const PL_DONE_MARGIN = 8;       // this close to the end counts as finished
const pl = {
  cd: null, tracks: [], positions: {}, i: -1, cues: [], cues2: [], cue: -1, cue2: -1,
  lastSave: 0, raf: 0, panel: false, pip: null, canvasPip: null, userScrolled: 0,
  opts: Object.assign({ speakers: false, lang: "auto", second: true }, store.get("otome.subs", {})),
};
const plMedia = $("#plMedia");
const plSaveOpts = () => store.set("otome.subs", pl.opts);
const plOffset = () => +store.get(`otome.subOffset.${pl.cd && pl.cd.id}`, 0) || 0;
const plTrack = () => pl.tracks[pl.i];
const plFmt = s => {
  if (!isFinite(s) || s < 0) s = 0;
  const h = Math.floor(s / 3600), m = Math.floor(s % 3600 / 60), sec = Math.floor(s % 60);
  return (h ? `${h}:${String(m).padStart(2, "0")}` : `${m}`) + `:${String(sec).padStart(2, "0")}`;
};
// what this browser can play (FLAC answers to either name; Ogg/Opus isn't playable in older Safari)
const plCan = t => !!t && (!!plMedia.canPlayType(t.mime) || !!plMedia.canPlayType(t.mime.split(";")[0])
  || (t.ext === ".flac" && !!plMedia.canPlayType("audio/x-flac")));
const plOk = t => plCan(t) || !!(t && t.convertible);      // FFmpeg can make a copy the browser plays
const plFiles = {};         // cd id -> last listing, so redrawing the CD page doesn't flicker
const plCover = cd => cd && cd.cover_path ? `/covers/${encodeURIComponent(cd.cover_path)}` : "";

// ------------------------------------------------------------ track titles
// The catalog's tracklist names the files when the main folder has exactly that many tracks.
function plTitles(cd, tracks) {
  const main = tracks.filter(t => !t.folder && !t.video);
  const named = (cd.tracks || []).length === main.length && main.length > 1;
  return tracks.map(t => {
    const n = main.indexOf(t);
    const base = t.name.replace(/\.[^.]+$/, "");
    return named && n >= 0 && cd.tracks[n].title ? cd.tracks[n].title : base;
  });
}

// ------------------------------------------------------------ CD page: "Play from your folder"
async function plFillFiles(cd) {
  const box0 = $(`#detail .pl-files[data-cd="${cd.id}"]`);
  if (!box0) return;
  if (plFiles[cd.id]) plRenderFiles(box0, cd, plFiles[cd.id]);
  let res;
  try { res = await api(`/api/cds/${cd.id}/files`, { timeout: 60000 }); }
  catch (err) { box0.innerHTML = `<p class="hint">${esc(err.message)}</p>`; return; }
  if (pl.cd && pl.cd.id === cd.id) Object.assign(res.positions, pl.positions);     // this session's are newer
  plFiles[cd.id] = res;
  const box = $(`#detail .pl-files[data-cd="${cd.id}"]`);
  if (box && openCd() && openCd().id === cd.id) plRenderFiles(box, cd, res);
}
function plRenderFiles(box, cd, res) {
  if (!res.tracks.length) { box.innerHTML = `<p class="hint">No audio or video files in ${esc(res.folder)}.</p>`; return; }
  box._data = res;
  const titles = plTitles(cd, res.tracks);
  const last = plResumePoint(res.tracks, res.positions);
  const playing = pl.cd && pl.cd.id === cd.id;
  let folder = null;
  box.innerHTML = `
    <div class="pl-resume">
      <button class="btn primary" data-play="${last ? last.i : res.tracks.findIndex(plOk)}" data-resume="1">
        ▶ ${last ? `Resume ${esc(titles[last.i])} at ${plFmt(last.position)}` : "Play from the start"}</button>
      <span class="muted">${res.tracks.length} file${res.tracks.length === 1 ? "" : "s"}</span>
    </div>
    <ol class="pl-list">${res.tracks.map((t, n) => {
      const pos = res.positions[t.rel], ok = plOk(t);
      const dur = t.duration || (pos && pos.duration);
      const pct = pos && dur ? Math.min(100, 100 * pos.position / dur) : 0;
      const head = t.folder !== folder ? (folder = t.folder, t.folder ? `<li class="pl-folder">📁 ${esc(t.folder)}</li>` : "") : "";
      return `${head}<li class="pl-row ${ok ? "" : "off"} ${playing && pl.i === n ? "on" : ""}" data-n="${n}">
        <button class="pl-go" data-play="${n}" ${ok ? "" : "disabled"} aria-label="Play ${esc(titles[n])}">${playing && pl.i === n && !plMedia.paused ? "❚❚" : "▶"}</button>
        <span class="pl-name"><span class="nm">${esc(titles[n])}</span>
          ${titles[n] !== t.name.replace(/\.[^.]+$/, "") ? `<small>${esc(t.name)}</small>` : ""}
          ${plCan(t) ? "" : ok ? `<small>${esc(t.ext.slice(1).toUpperCase())}: converted with FFmpeg when played</small>`
            : `<small class="bad">${esc(t.ext.slice(1).toUpperCase())} can't play in this browser${t.video ? "" : " — install FFmpeg under Maintenance → Tools & catalogs to play it"}</small>`}</span>
        ${t.subs.length ? `<span class="pl-cc" title="${esc(t.subs.map(s => s.name).join("\n"))}">CC${t.subs.some(s => s.lang) ? " " + esc([...new Set(t.subs.map(s => s.lang).filter(Boolean))].join("/")) : ""}</span>` : "<span></span>"}
        ${t.video ? `<span class="pl-cc">VIDEO</span>` : "<span></span>"}
        <span class="pl-dur">${pos && pos.position > 1 && pct < 99 ? `${plFmt(pos.position)} / ` : ""}${dur ? plFmt(dur) : ""}</span>
        <span class="pl-prog"><span style="width:${pct}%"></span></span>
      </li>`;
    }).join("")}</ol>`;
}
function plResumePoint(tracks, positions) {
  let best = null;
  tracks.forEach((t, i) => {
    const p = positions[t.rel];
    if (!p || !plOk(t)) return;
    if (!best || (p.updated_at || "") > (best.updated_at || "")) best = { i, ...p };
  });
  if (!best) return null;
  const t = tracks[best.i], dur = t.duration || best.duration;
  if (dur && best.position >= dur - PL_DONE_MARGIN) {       // finished that one: offer the next
    const next = tracks.findIndex((x, n) => n > best.i && plOk(x));
    return next >= 0 ? { i: next, position: (positions[tracks[next].rel] || {}).position || 0 } : null;
  }
  return best.position > 1 ? best : null;
}
$("#detail").addEventListener("click", e => {
  const b = e.target.closest("[data-play]");
  if (!b || !openCd()) return;
  const box = b.closest(".pl-files");
  const data = box && box._data;
  if (!data) return;
  const n = +b.dataset.play;
  if (n < 0) return toast("None of these files can play in this browser.", true);
  if (pl.cd && pl.cd.id === openCd().id && pl.i === n) return plToggle();
  plOpen(openCd(), data, n);
});

// ------------------------------------------------------------ playing
function plOpen(cd, data, n) {
  plSave(true);
  pl.cd = cd; pl.tracks = data.tracks; pl.positions = data.positions; pl.titles = plTitles(cd, data.tracks);
  plLoad(n, true);
}
async function plLoad(n, resume) {
  const t = pl.tracks[n];
  if (!t) return;
  if (!plOk(t)) { toast(`${t.name} can't play in this browser.`, true); return; }
  plSave(true);
  pl.i = n; pl.cues = []; pl.cues2 = []; pl.cue = pl.cue2 = -1;
  plMedia.src = `/api/cds/${pl.cd.id}/files/${n}${plCan(t) ? "" : "?convert=1"}`;
  if (!plCan(t)) toast(`Converting ${t.name} with FFmpeg — the first play of a file takes a moment.`);
  const p = pl.positions[t.rel];
  const dur = t.duration || (p && p.duration);
  const start = resume !== false && p && p.position > 1 && !(dur && p.position >= dur - PL_DONE_MARGIN) ? p.position : 0;
  plMedia.addEventListener("loadedmetadata", () => { if (start) plMedia.currentTime = start; }, { once: true });
  $("#player").hidden = false;
  document.body.classList.add("has-player");
  if (t.video) pl.panel = true;
  plRender();
  plMedia.play().catch(() => {});
  plSession();
  await plLoadSubs();
}
async function plLoadSubs() {
  const t = plTrack(), cdId = pl.cd.id, n = pl.i;
  if (!t.subs.length) { plRenderTranscript(); plTextTrack(); return; }
  const pick = plPickSubs(t.subs);
  try {
    const got = await Promise.all(pick.map(s => api(`/api/cds/${cdId}/files/${n}/subs/${s.j}`)));
    if (pl.i !== n || pl.cd.id !== cdId) return;
    pl.cues = got[0] ? got[0].cues : [];
    pl.cues2 = got[1] ? got[1].cues : [];
  } catch (err) { toast(`Subtitles: ${err.message}`, true); }
  pl.cue = pl.cue2 = -1;
  plRenderTranscript();
  plTextTrack();
  plSync(true);
}
// first subtitle: the chosen language (or Japanese / unlabelled); second: another language, if any
function plPickSubs(subs) {
  const want = pl.opts.lang;
  const first = (want !== "auto" && subs.find(s => s.lang === want)) || subs[0];
  const second = pl.opts.second ? subs.find(s => s !== first && s.lang && s.lang !== first.lang) : null;
  return [first, second].filter(Boolean);
}
function plToggle() { if (!pl.cd) return; plMedia.paused ? plMedia.play().catch(() => {}) : plMedia.pause(); }
function plStep(d) {
  for (let n = pl.i + d; n >= 0 && n < pl.tracks.length; n += d) if (plOk(pl.tracks[n])) return plLoad(n, false);
}
function plClose() {
  plSave(true);
  plMedia.pause(); plMedia.removeAttribute("src"); plMedia.load();
  plPipClose();
  pl.cd = null; pl.i = -1;
  $("#player").hidden = true;
  document.body.classList.remove("has-player");
  if ("mediaSession" in navigator) navigator.mediaSession.metadata = null;
  plRefreshDetail();
}

// ------------------------------------------------------------ where you paused
function plSave(force, beacon) {
  const t = plTrack();
  if (!pl.cd || !t || !isFinite(plMedia.currentTime) || plMedia.readyState < 1) return;
  const now = plMedia.currentTime;
  if (!force && Math.abs(now - pl.lastSave) < PL_SAVE_EVERY) return;
  pl.lastSave = now;
  const body = { cd_id: pl.cd.id, track: t.rel, position: plMedia.ended ? plMedia.duration : now,
    duration: isFinite(plMedia.duration) ? plMedia.duration : t.duration };
  pl.positions[t.rel] = { ...body, updated_at: new Date().toISOString() };
  if (beacon && navigator.sendBeacon) navigator.sendBeacon("/api/playback", new Blob([JSON.stringify(body)], { type: "application/json" }));
  else api("/api/playback", { method: "POST", body }).catch(() => {});
}
plMedia.addEventListener("timeupdate", () => { if (!plMedia.paused) plSave(false); plProgress(); });
plMedia.addEventListener("pause", () => { plSave(true); plRender(); plStop(); });
plMedia.addEventListener("play", () => { plRender(); plLoop(); });
plMedia.addEventListener("seeked", () => { plSave(true); plSync(true); });
plMedia.addEventListener("ended", () => { plSave(true); plStep(1); });
plMedia.addEventListener("loadedmetadata", () => { plRender(); $("#player").classList.toggle("has-video", plMedia.videoWidth > 0); });
plMedia.addEventListener("error", () => { if (plMedia.getAttribute("src")) toast("This file couldn't be played.", true); });
window.addEventListener("pagehide", () => plSave(true, true));
document.addEventListener("visibilitychange", () => { if (document.hidden) plSave(true, true); });

// ------------------------------------------------------------ subtitles in time
function plFind(cues, t) {      // last cue starting at or before t, if it hasn't ended
  let lo = 0, hi = cues.length - 1, at = -1;
  while (lo <= hi) { const mid = (lo + hi) >> 1; if (cues[mid].start <= t) { at = mid; lo = mid + 1; } else hi = mid - 1; }
  return at >= 0 && cues[at].end >= t ? at : -1;
}
function plLoop() {
  cancelAnimationFrame(pl.raf);
  const tick = () => { plSync(false); if (!plMedia.paused) pl.raf = requestAnimationFrame(tick); };
  pl.raf = requestAnimationFrame(tick);
}
function plStop() { cancelAnimationFrame(pl.raf); plSync(true); }
// rAF is paused in background tabs; this keeps the pop-out window's line moving anyway
setInterval(() => { if (document.hidden && pl.cd && !plMedia.paused) plSync(false); }, 250);
function plSync(force) {
  if (!pl.cd) return;
  const t = plMedia.currentTime - plOffset();
  const a = plFind(pl.cues, t), b = plFind(pl.cues2, t);
  if (!force && a === pl.cue && b === pl.cue2) return;
  pl.cue = a; pl.cue2 = b;
  plRenderLine();
  const li = $("#plTranscript .on");
  if (li) li.classList.remove("on");
  const cur = a >= 0 && $(`#plTranscript li[data-c="${a}"]`);
  if (cur) {
    cur.classList.add("on");
    if (Date.now() - pl.userScrolled > 4000) cur.scrollIntoView({ block: "center", behavior: force ? "auto" : "smooth" });
  }
  plCanvasDraw();
}
const plText = c => !c ? "" : (pl.opts.speakers && c.speaker ? `${c.speaker}: ` : "") + c.text;
function plLineHTML() {
  const a = pl.cues[pl.cue], b = pl.cues2[pl.cue2];
  if (!pl.cues.length && !pl.cues2.length) return "";
  return `<span class="l1">${esc(plText(a))}</span>${b ? `<span class="l2">${esc(plText(b))}</span>` : ""}`;
}
function plRenderLine() {
  const html = plLineHTML();
  $("#plLine").innerHTML = html;
  if (pl.pip) { const el = pl.pip.document.querySelector(".pl-line"); if (el) el.innerHTML = html; }
}
function plRenderTranscript() {
  const t = plTrack();
  const ol = $("#plTranscript");
  if (!t || !t.subs.length) { ol.innerHTML = `<li class="muted">No subtitles for this track.</li>`; return plRenderLine(); }
  const second = pl.cues2;
  ol.innerHTML = pl.cues.map((c, n) => {
    const twin = second.length ? second[plFind(second, c.start + 0.05)] : null;
    return `<li data-c="${n}"><time>${plFmt(c.start)}</time><span>${pl.opts.speakers && c.speaker ? `<b>${esc(c.speaker)}</b> ` : ""}${esc(c.text)}${twin ? `<em>${esc(plText(twin))}</em>` : ""}</span></li>`;
  }).join("");
  plRenderLine();
}
// captions for video picture-in-picture (Chromium/Safari show the media element's own text track)
function plTextTrack() {
  let tt = [...plMedia.textTracks].find(x => x.label === "otome");
  if (!tt) tt = plMedia.addTextTrack("subtitles", "otome", "ja");
  while (tt.cues && tt.cues.length) tt.removeCue(tt.cues[0]);
  if (typeof VTTCue === "function") for (const c of pl.cues) tt.addCue(new VTTCue(c.start + plOffset(), c.end + plOffset(), plText(c)));
  tt.mode = document.pictureInPictureElement === plMedia ? "showing" : "hidden";
}
plMedia.addEventListener("enterpictureinpicture", () => { const tt = [...plMedia.textTracks].find(x => x.label === "otome"); if (tt) tt.mode = "showing"; });
plMedia.addEventListener("leavepictureinpicture", () => { const tt = [...plMedia.textTracks].find(x => x.label === "otome"); if (tt) tt.mode = "hidden"; });

// ------------------------------------------------------------ the mini bar
function plRender() {
  const t = plTrack(), cd = pl.cd;
  if (!t || !cd) return;
  const bar = $("#player");
  const cover = plCover(cd);
  $(".pl-cover", bar).innerHTML = cover ? `<img src="${esc(cover)}" alt="">` : NOTE_SVG;
  $(".pl-title", bar).textContent = cd.title;
  $(".pl-track", bar).textContent = `${pl.i + 1}/${pl.tracks.length} · ${pl.titles[pl.i]}`;
  $("[data-pl=toggle]", bar).textContent = plMedia.paused ? "▶" : "❚❚";
  $("[data-pl=toggle]", bar).setAttribute("aria-label", plMedia.paused ? "Play" : "Pause");
  $("#plPanel").hidden = !pl.panel;
  $("[data-pl=panel]", bar).classList.toggle("on", pl.panel);
  $("[data-pl=speakers]").checked = pl.opts.speakers;
  $("[data-pl=second]").checked = pl.opts.second;
  $("#plOffset").textContent = `${plOffset() >= 0 ? "+" : ""}${plOffset().toFixed(1)} s`;
  const langs = [...new Set(t.subs.map(s => s.lang).filter(Boolean))];
  $("[data-pl=lang]").innerHTML = `<option value="auto">Subtitles: ${langs.length > 1 ? "Japanese first" : "on"}</option>` +
    langs.map(l => `<option value="${esc(l)}" ${pl.opts.lang === l ? "selected" : ""}>${esc(l)} first</option>`).join("");
  $("[data-pl=lang]").hidden = langs.length < 2;
  $("[data-pl=second]").closest("label").hidden = langs.length < 2;
  plProgress();
  plPipRender();
  plRefreshDetail();
}
function plProgress() {
  const d = plMedia.duration, now = plMedia.currentTime;
  const r = $("#plSeek");
  if (isFinite(d) && d > 0 && !r.matches(":active")) { r.max = d; r.value = now; }
  $("#plTime").textContent = `${plFmt(now)} / ${isFinite(d) ? plFmt(d) : "–:––"}`;
  r.style.setProperty("--p", isFinite(d) && d ? `${100 * now / d}%` : "0%");
  if (pl.pip) {
    const p = pl.pip.document.querySelector(".pip-prog span");
    if (p) p.style.width = isFinite(d) && d ? `${100 * now / d}%` : "0";
    const tm = pl.pip.document.querySelector(".pip-time");
    if (tm) tm.textContent = `${plFmt(now)} / ${isFinite(d) ? plFmt(d) : "–:––"}`;
  }
  if ("mediaSession" in navigator && navigator.mediaSession.setPositionState && isFinite(d) && d > 0)
    try { navigator.mediaSession.setPositionState({ duration: d, position: Math.min(now, d), playbackRate: plMedia.playbackRate }); } catch { /* ignore */ }
}
function plRefreshDetail() {      // keep the CD page's track list in step (play/pause icons, the playing row)
  if (!openCd()) return;
  $$(`#detail .pl-row`).forEach(row => {
    const on = pl.cd && pl.cd.id === openCd().id && +row.dataset.n === pl.i;
    row.classList.toggle("on", on);
    const b = $(".pl-go", row);
    if (b && !b.disabled) b.textContent = on && !plMedia.paused ? "❚❚" : "▶";
  });
}
$("#player").addEventListener("click", e => {
  const b = e.target.closest("[data-pl]");
  if (!b) return;
  switch (b.dataset.pl) {
    case "toggle": return plToggle();
    case "prev": return plMedia.currentTime > 4 ? (plMedia.currentTime = 0) : plStep(-1);
    case "next": return plStep(1);
    case "back": plMedia.currentTime = Math.max(0, plMedia.currentTime - 10); return;
    case "fwd": plMedia.currentTime = Math.min(plMedia.duration || 0, plMedia.currentTime + 10); return;
    case "panel": pl.panel = !pl.panel; plRender(); if (pl.panel) plSync(true); return;
    case "pip": return plPipOpen();
    case "close": return plClose();
    case "cd": if (pl.cd) openDetail(pl.cd.id); return;
    case "off-": case "off+": {
      const v = Math.round((plOffset() + (b.dataset.pl === "off+" ? 0.5 : -0.5)) * 10) / 10;
      store.set(`otome.subOffset.${pl.cd.id}`, v);
      plTextTrack(); plRender(); plSync(true); return;
    }
  }
});
$("#player").addEventListener("change", e => {
  const k = e.target.dataset.pl;
  if (k === "speakers") { pl.opts.speakers = e.target.checked; plSaveOpts(); plRenderTranscript(); plTextTrack(); plSync(true); plPipRender(); }
  if (k === "second") { pl.opts.second = e.target.checked; plSaveOpts(); plLoadSubs(); }
  if (k === "lang") { pl.opts.lang = e.target.value; plSaveOpts(); plLoadSubs(); }
});
$("#plSeek").addEventListener("input", e => { plMedia.currentTime = +e.target.value; plProgress(); });
$("#plTranscript").addEventListener("click", e => {
  const li = e.target.closest("li[data-c]");
  if (li) { plMedia.currentTime = pl.cues[+li.dataset.c].start + plOffset() + 0.01; plMedia.play().catch(() => {}); }
});
$("#plTranscript").addEventListener("wheel", () => { pl.userScrolled = Date.now(); }, { passive: true });
$("#plTranscript").addEventListener("touchmove", () => { pl.userScrolled = Date.now(); }, { passive: true });

// media keys, the Windows/macOS media overlay and lock screens
function plSession() {
  if (!("mediaSession" in navigator) || !pl.cd) return;
  const cd = pl.cd, cover = plCover(cd);
  navigator.mediaSession.metadata = new MediaMetadata({
    title: pl.titles[pl.i], album: cd.title, artist: (cd.voice_actors || []).map(v => v.name).join(", ") || cd.label || "",
    artwork: cover ? [{ src: new URL(cover, location.href).href, sizes: "512x512" }] : [] });
  const set = (a, f) => { try { navigator.mediaSession.setActionHandler(a, f); } catch { /* unsupported */ } };
  set("play", () => plMedia.play());
  set("pause", () => plMedia.pause());
  set("previoustrack", () => plStep(-1));
  set("nexttrack", () => plStep(1));
  set("seekbackward", d => { plMedia.currentTime = Math.max(0, plMedia.currentTime - (d.seekOffset || 10)); });
  set("seekforward", d => { plMedia.currentTime = plMedia.currentTime + (d.seekOffset || 10); });
  set("seekto", d => { plMedia.currentTime = d.seekTime; });
}

// ------------------------------------------------------------ pop-out mini window (always on top)
function plPipMode() {
  if ("documentPictureInPicture" in window) return "document";               // Chromium
  if (plTrack() && plTrack().video && document.pictureInPictureEnabled) return "video";
  if (document.pictureInPictureEnabled) return "canvas";                     // Safari
  return "firefox";                                                          // Firefox: its own PiP button
}
async function plPipOpen() {
  if (!pl.cd) return;
  if (pl.pip || pl.canvasPip) return plPipClose();
  let mode = plPipMode();
  try {
    if (mode === "document") {
      try { return await plDocPip(); }
      catch (err) {     // some Chromium shells (embedded browsers) have the API but can't open the window
        if (!document.pictureInPictureEnabled) throw err;
        mode = plTrack().video ? "video" : "canvas";
      }
    }
    if (mode === "video") return await plMedia.requestPictureInPicture();
    return await plCanvasPip(mode);
  } catch (err) {
    plPipClose();
    if (mode === "canvas") return plCanvasPip("firefox").catch(() => toast(`Couldn't open the mini window: ${err.message}`, true));
    toast(`Couldn't open the mini window: ${err.message}`, true);
  }
}
function plPipClose() {
  if (pl.pip) { const w = pl.pip; pl.pip = null; w.close(); }
  if (pl.canvasPip) {
    const c = pl.canvasPip; pl.canvasPip = null;
    if (document.pictureInPictureElement === c.video) document.exitPictureInPicture().catch(() => {});
    c.video.srcObject = null; c.video.remove();
    $("#plMini").hidden = true;
  }
  if (document.pictureInPictureElement === plMedia) document.exitPictureInPicture().catch(() => {});
  $("[data-pl=pip]").classList.remove("on");
}
// Chromium: the mini player itself, in a small always-on-top window with the app's theme
async function plDocPip() {
  const w = await documentPictureInPicture.requestWindow({ width: 380, height: 168 });
  pl.pip = w;
  for (const l of document.querySelectorAll("link[rel=stylesheet], style")) {
    const c = l.cloneNode(true);
    if (c.href) c.href = l.href;          // absolute: the new window has no base address of its own
    w.document.head.append(c);
  }
  w.document.documentElement.dataset.theme = document.documentElement.dataset.theme || "";
  if (!document.documentElement.dataset.theme) delete w.document.documentElement.dataset.theme;
  w.document.title = "Otome CD player";
  w.document.body.className = "pip-body";
  w.document.body.innerHTML = `<div class="pip">
    <div class="pip-top"><span class="pip-cover"></span><span class="pip-meta"><b></b><small></small></span></div>
    <div class="pl-line"></div>
    <div class="pip-ctl"><button data-pl="prev" aria-label="Previous">⏮</button><button data-pl="back" aria-label="Back 10 s">↺</button>
      <button data-pl="toggle" class="big" aria-label="Play or pause"></button><button data-pl="fwd" aria-label="Forward 10 s">↻</button>
      <button data-pl="next" aria-label="Next">⏭</button><span class="pip-time"></span></div>
    <div class="pip-prog"><span></span></div></div>`;
  w.document.body.addEventListener("click", e => {
    const b = e.target.closest("[data-pl]");
    if (!b) return;
    const ev = new MouseEvent("click", { bubbles: true });
    const twin = $(`#player [data-pl="${b.dataset.pl}"]`);
    if (twin) twin.dispatchEvent(ev);
  });
  w.document.querySelector(".pip-prog").addEventListener("click", e => {
    const r = e.currentTarget.getBoundingClientRect();
    if (isFinite(plMedia.duration)) plMedia.currentTime = plMedia.duration * (e.clientX - r.left) / r.width;
  });
  w.addEventListener("pagehide", () => { pl.pip = null; $("[data-pl=pip]").classList.remove("on"); });
  $("[data-pl=pip]").classList.add("on");
  plPipRender();
  plRenderLine();
  plProgress();
}
function plPipRender() {
  if (!pl.pip || !pl.cd) return;
  const d = pl.pip.document, cover = plCover(pl.cd);
  d.querySelector(".pip-cover").innerHTML = cover ? `<img src="${esc(new URL(cover, location.href).href)}" alt="">` : "♪";
  d.querySelector(".pip-meta b").textContent = pl.titles[pl.i] || "";
  d.querySelector(".pip-meta small").textContent = pl.cd.title;
  d.querySelector("[data-pl=toggle]").textContent = plMedia.paused ? "▶" : "❚❚";
}
// Safari and Firefox: a small video drawn from the player (cover, line, progress), shown picture-in-picture
async function plCanvasPip(mode) {
  const canvas = document.createElement("canvas");
  canvas.width = 640; canvas.height = 300;
  const video = document.createElement("video");
  video.muted = true; video.playsInline = true; video.autoplay = true;
  video.srcObject = canvas.captureStream(15);
  const img = new Image();
  const cover = plCover(pl.cd);
  if (cover) img.src = cover;           // same origin, so the canvas stays usable
  pl.canvasPip = { canvas, video, img, ctx: canvas.getContext("2d") };
  plCanvasDraw();
  video.addEventListener("play", () => { if (plMedia.paused) plMedia.play().catch(() => {}); });
  video.addEventListener("pause", () => { if (!plMedia.paused && pl.canvasPip) plMedia.pause(); });
  video.addEventListener("leavepictureinpicture", () => { if (mode !== "firefox") plPipClose(); });
  $("[data-pl=pip]").classList.add("on");
  if (mode === "firefox") {
    // Firefox lets only you start picture-in-picture: show the mini video with its PiP button
    const box = $("#plMini");
    box.querySelector(".pl-mini-v").replaceChildren(video);
    box.querySelector(".hint").innerHTML = /firefox/i.test(navigator.userAgent)
      ? "Click Firefox's picture-in-picture button on this video (or right-click it → <b>Watch in Picture-in-Picture</b>) to keep it on top."
      : "This browser couldn't open a separate window. If it offers picture-in-picture on this video (button or right-click), use that to keep it on top.";
    box.hidden = false;
    pl.panel = true;
    plRender();
    plSync(true);
    await video.play().catch(() => {});
    return;
  }
  video.style.cssText = "position:fixed;width:2px;height:2px;opacity:0;pointer-events:none;bottom:0;left:0";
  document.body.append(video);
  await video.play();
  await video.requestPictureInPicture();
}
function plCanvasDraw() {
  const c = pl.canvasPip;
  if (!c || !pl.cd) return;
  const { ctx, canvas, img } = c, W = canvas.width, H = canvas.height;
  const css = getComputedStyle(document.documentElement);
  const v = (n, d) => css.getPropertyValue(n).trim() || d;
  ctx.fillStyle = v("--card", "#fff"); ctx.fillRect(0, 0, W, H);
  if (img.complete && img.naturalWidth) ctx.drawImage(img, 20, 20, 110, 110);
  ctx.fillStyle = v("--ink", "#2f2228"); ctx.font = "600 24px system-ui, sans-serif";
  ctx.fillText(plClip(ctx, pl.titles[pl.i] || "", W - 170), 150, 58);
  ctx.fillStyle = v("--muted", "#8c7d83"); ctx.font = "18px system-ui, sans-serif";
  ctx.fillText(plClip(ctx, pl.cd.title, W - 170), 150, 92);
  ctx.fillText(`${plFmt(plMedia.currentTime)} / ${plFmt(plMedia.duration)}${plMedia.paused ? "   ❚❚ paused" : ""}`, 150, 124);
  ctx.fillStyle = v("--ink", "#2f2228"); ctx.font = "600 26px system-ui, sans-serif";
  const lines = plWrap(ctx, plText(pl.cues[pl.cue]), W - 40).slice(0, 3);
  lines.forEach((l, n) => ctx.fillText(l, 20, 182 + n * 34));
  const b = pl.cues2[pl.cue2];
  if (b && lines.length < 3) { ctx.fillStyle = v("--muted", "#8c7d83"); ctx.font = "20px system-ui, sans-serif"; ctx.fillText(plClip(ctx, plText(b), W - 40), 20, 182 + lines.length * 34); }
  const d = plMedia.duration;
  ctx.fillStyle = v("--tag-bg", "#f1edf0"); ctx.fillRect(0, H - 8, W, 8);
  ctx.fillStyle = v("--rose", "#c95a77"); ctx.fillRect(0, H - 8, isFinite(d) && d ? W * plMedia.currentTime / d : 0, 8);
}
setInterval(() => { if (pl.canvasPip) plCanvasDraw(); }, 500);
function plClip(ctx, s, w) {
  if (ctx.measureText(s).width <= w) return s;
  while (s && ctx.measureText(s + "…").width > w) s = s.slice(0, -1);
  return s + "…";
}
function plWrap(ctx, s, w) {        // by character, so Japanese wraps too
  const out = [];
  let line = "";
  for (const ch of s || "") {
    if (ch === "\n") { out.push(line); line = ""; continue; }
    if (ctx.measureText(line + ch).width > w && line) { out.push(line); line = ""; }
    line += ch;
  }
  if (line) out.push(line);
  return out;
}

window.otomePlayer = { fill: plFillFiles };
})();
