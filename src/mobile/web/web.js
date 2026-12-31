"use strict";
/* Otome Lite for iPhone (and any browser): the same screens as the Android app, run as a web app that the
   PC serves at https://<pc>.local:8780/mobile/web/ (core/mobile_tls.py).

   On Android, window.Py is the app's bridge to its own Python (phone/api.py). Here this file stands in for
   it: the same calls, answered from the browser's own storage (IndexedDB) and, at home, from the PC's
   /mobile/ calls. What it keeps on the iPhone: the library index, listening progress not yet sent, quick
   edits, Continue listening removals, and saved tracks with their read-along lines (offline albums).
   What needs the PC at home: syncing, streaming, downloading, and anything that reads shop sites (Safari
   won't let a page do that), which the PC does for it (/mobile/shop/...).

   Left out on iPhone: adding CDs from live sources, the Diary, Anki mining, price alerts.
   Design: docs/specs/2026-11-25-iphone-web-version-design.md */
(() => {
  if (window.Py) return;                      // inside the Android app: its own bridge answers
  const WEB_VERSION = "web-1";
  const BASE = location.origin;
  const AUDIO_MIME = {".mp3": "audio/mpeg", ".m4a": "audio/mp4", ".m4b": "audio/mp4", ".aac": "audio/aac",
                      ".ogg": "audio/ogg", ".oga": "audio/ogg", ".opus": "audio/ogg", ".wav": "audio/wav",
                      ".flac": "audio/flac", ".webm": "audio/webm", ".mp4": "audio/mp4", ".m4v": "video/mp4"};
  const probe = document.createElement("audio");
  const canOgg = !!probe.canPlayType('audio/ogg; codecs="opus"');       // iOS 18.4 and later
  const playsHere = name => {
    const ext = (name.match(/\.[^.]+$/) || [""])[0].toLowerCase();
    const mime = AUDIO_MIME[ext];
    if (!mime) return false;
    if (ext === ".opus" || ext === ".ogg" || ext === ".oga") return canOgg;
    return !!probe.canPlayType(mime) || ext === ".mp3" || ext === ".m4a" || ext === ".wav";
  };
  const now = () => new Date().toISOString().replace(/\.\d+Z$/, "+00:00");      // core/db.now()'s form
  const norm = s => String(s || "").normalize("NFKC").toLowerCase();

  /* ---------------- storage: one IndexedDB, a JSON state record plus the saved files */
  const DB_NAME = "otome-lite";
  let idb = null;
  function openDb() {
    return new Promise((res, rej) => {
      const r = indexedDB.open(DB_NAME, 1);
      r.onupgradeneeded = () => {
        const d = r.result;
        if (!d.objectStoreNames.contains("kv")) d.createObjectStore("kv");
        if (!d.objectStoreNames.contains("files")) d.createObjectStore("files");
      };
      r.onsuccess = () => res(r.result);
      r.onerror = () => rej(r.error);
    });
  }
  function tx(store, mode, fn) {
    return new Promise((res, rej) => {
      const t = idb.transaction(store, mode), s = t.objectStore(store);
      let out;
      const r = fn(s);
      if (r) r.onsuccess = () => { out = r.result; };
      t.oncomplete = () => res(out);
      t.onerror = t.onabort = () => rej(t.error || new Error("Storage error"));
    });
  }
  const getKv = k => tx("kv", "readonly", s => s.get(k));
  const putKv = (k, v) => tx("kv", "readwrite", s => s.put(v, k));
  const getFile = k => tx("files", "readonly", s => s.get(k));
  const putFile = (k, blob) => tx("files", "readwrite", s => s.put(blob, k));
  const delFile = k => tx("files", "readwrite", s => s.delete(k));
  const fileKeys = () => tx("files", "readonly", s => s.getAllKeys());

  const FRESH = () => ({pc: null, index: [], lists: null, synced_at: "", edits: {}, wishAdds: {}, wishRemoves: [],
                        listens: {}, contHides: {}, contOut: [], dl: {files: [], cds: {}, next: 1}, dlMode: null,
                        cache: {}});
  let S = FRESH();
  let saveTimer = 0;
  function save(now) {
    clearTimeout(saveTimer);
    const go = () => putKv("state", JSON.parse(JSON.stringify(S))).catch(() => {});
    if (now) return go();
    saveTimer = setTimeout(go, 400);
  }
  const urls = {};                              // saved file key -> object URL (made once, kept while open)
  async function fileUrl(key) {
    if (urls[key]) return urls[key];
    const blob = await getFile(key);
    if (!blob) return null;
    return (urls[key] = URL.createObjectURL(blob));
  }

  const ready = (async () => {
    idb = await openDb();
    const st = await getKv("state");
    if (st) S = Object.assign(FRESH(), st);
    try { if (navigator.storage && navigator.storage.persist) navigator.storage.persist(); } catch (e) { /* asked again later */ }
    // covers of CDs saved on the iPhone show offline too
    await Promise.all(Object.keys(S.dl.cds).map(id => fileUrl("c:" + id).catch(() => null)));
  })();

  /* ---------------- the PC */
  class Offline extends Error {}
  class NotPaired extends Error {}
  async function pc(path, body, timeout = 30000) {
    if (!S.pc || !S.pc.token) throw new NotPaired("This iPhone isn't connected to your PC yet");
    const ctl = new AbortController(), t = setTimeout(() => ctl.abort(), timeout);
    let r;
    try {
      r = await fetch(BASE + path, {method: body !== undefined ? "POST" : "GET", signal: ctl.signal, cache: "no-store",
                                    headers: {"X-Otome-Token": S.pc.token, ...(body !== undefined ? {"Content-Type": "application/json"} : {})},
                                    body: body !== undefined ? JSON.stringify(body) : undefined});
    } catch (e) {
      throw new Offline("Can't reach your PC. Is it on, with Pair mobile turned on, and is this iPhone on the same Wi-Fi?");
    } finally { clearTimeout(t); }
    let data = null;
    try { data = await r.json(); } catch (e) { /* not JSON */ }
    if (r.status === 401) throw new NotPaired((data && data.error) || "This iPhone isn't paired with that PC");
    if (r.status >= 400) throw new Error((data && data.error) || `The PC answered ${r.status}`);
    return data;
  }
  const media = {key: null, until: 0};
  async function mediaBase() {
    if (!media.key || Date.now() > media.until) {
      const out = await pc("/mobile/media-key", undefined, 5000);
      Object.assign(media, {key: out.key, until: Date.now() + (out.hours || 12) * 36e5 - 6e5});
    }
    return `${BASE}/mobile/m/${media.key}`;
  }
  let online = false;
  async function homeOnly(what) {
    if (!online) throw new Error(`${what} works at home, where your PC does it. Connect to your home Wi-Fi and try again.`);
  }

  /* ---------------- library rows (the PC's ids are this app's ids: nothing is added on the iPhone) */
  const EDITABLE = ["owned", "favorite", "rating", "notes", "formats"];
  function wished(id) {
    if (S.wishRemoves.includes(id)) return false;
    if (S.wishAdds[id]) return true;
    return !!(S.lists && (S.lists.wishlist || []).some(w => w.pc_id === id));
  }
  function withEdits(c) {
    const e = S.edits[c.pc_id];
    if (!e) return c;
    const out = {...c};
    for (const [f, [v]] of Object.entries(e)) out[f] = v;
    return out;
  }
  function row(raw) {
    const c = withEdits(raw), id = c.pc_id;
    return {listen: c.listen || null, jiten: c.jiten || null, id, title: c.title, title_jp: c.title_jp,
            title_romaji: c.title_romaji, title_en: c.title_en, series: c.series, series_jp: c.series_jp,
            series_order: c.series_order, label: c.label, catalog_no: c.catalog_no, added_at: c.added_at,
            cover_url: urls["c:" + id] || c.cover_url, owned: !!c.owned, favorite: !!c.favorite,
            rating: c.rating || 0, cast: [], pc_id: id, added_here: false, wished: wished(id)};
  }
  const byId = id => S.index.find(c => c.pc_id === Number(id));
  function library({query = "", show = "all"} = {}) {
    const q = norm(query);
    return S.index.filter(c => !q || ["title", "title_jp", "title_romaji", "title_en", "series", "series_jp",
      "label", "catalog_no"].some(f => norm(c[f]).includes(q)))
      .map(row).filter(r => !((show === "owned" && !r.owned) || (show === "wanted" && r.owned) || show === "added"));
  }
  function cd({id}) {
    const c = byId(id);
    if (!c) throw new Error("That CD isn't on this iPhone any more");
    return {...withEdits(c), ...row(c), voice_actors: [], tracks: []};
  }
  function edit({id, fields}) {
    const c = byId(id);
    if (!c) throw new Error("No such CD");
    const ts = now(), e = S.edits[c.pc_id] || (S.edits[c.pc_id] = {});
    for (const [f, v] of Object.entries(fields || {})) if (EDITABLE.includes(f)) e[f] = [v, ts];
    save();
    return cd({id});
  }
  function wish({id, on = true}) {
    id = Number(id);
    if (on) {
      S.wishRemoves = S.wishRemoves.filter(x => x !== id);
      S.wishAdds[id] = {max_price: 0, added_at: now()};
    } else {
      delete S.wishAdds[id];
      if (!S.wishRemoves.includes(id)) S.wishRemoves.push(id);
    }
    S.cache.wishlist = null;
    save();
    return cd({id});
  }

  /* ---------------- listening (phone/store.py listen, phone/api.py continue_list) */
  function listen({id, track, ext_id, heard_s, length_s = null, reached_end = false, started_at = null, resume_t = null}) {
    const k = String(ext_id), old = S.listens[k];
    S.listens[k] = {cd: Number(id), track, ext_id: k, heard_s: Math.max(Number(heard_s) || 0, old ? old.heard_s : 0),
                    length_s: length_s ?? (old && old.length_s), reached_end: !!(reached_end || (old && old.reached_end)),
                    started_at: (old && old.started_at) || started_at || now(), ended_at: now(),
                    resume_t: resume_t ?? (old && old.resume_t) ?? null,
                    sent_heard: old ? old.sent_heard : -1, sent_end: old ? old.sent_end : false};
    save();
    return {ok: true};
  }
  function localListens() {
    const out = {};
    for (const l of Object.values(S.listens).sort((a, b) => (a.ended_at > b.ended_at ? 1 : -1)))
      out[l.cd] = {at: l.ended_at, track: l.track, t: l.resume_t};
    return out;
  }
  function continueList() {
    const mine = localListens(), have = dlCds(), out = [];
    for (const r of library()) {
      const p = r.listen || {}, here = mine[r.id], status = p.status || "unheard";
      if (status === "finished" || (status === "unheard" && !here)) continue;
      const last = [p.last_at || "", here ? here.at : ""].sort().pop();
      let res = p.resume || null;
      if (here && here.t != null && (!res || (res.at || "") <= here.at)) res = {track: here.track, t: here.t, at: here.at};
      const hidden = [p.cont_hidden || "", S.contHides[r.id] || ""].sort().pop();
      if (hidden && hidden > last) continue;
      out.push({...r, last, resume: res, on_phone: !!have[r.id]});
    }
    return out.sort((a, b) => (a.last < b.last ? 1 : -1));
  }
  function contHide({id}) {
    const at = now();
    S.contHides[Number(id)] = at;
    S.contOut.push({pc_id: Number(id), at});
    save();
    return {ok: true};
  }

  /* ---------------- sync (phone/pc.py sync, phone/store.py pending/ack) */
  function pending() {
    const listens = Object.values(S.listens).filter(l => l.heard_s > l.sent_heard || (l.reached_end && !l.sent_end))
      .map(l => ({pc_id: l.cd, ext_id: l.ext_id, track: l.track, heard_s: l.heard_s, length_s: l.length_s,
                  reached_end: l.reached_end ? 1 : 0, started_at: l.started_at, ended_at: l.ended_at, resume_t: l.resume_t}));
    return {since: S.synced_at || "", outbox_ids: [], adds: [], shop_removes: [], price_log: [], diary: [], cd_notes: [],
            shop_items: [], shop_log: [],
            edits: Object.entries(S.edits).map(([pc_id, fields]) => ({pc_id: Number(pc_id), fields})),
            wish_removes: [...S.wishRemoves],
            wishlist: Object.entries(S.wishAdds).map(([pc_id, w]) => ({pc_id: Number(pc_id), max_price: w.max_price, added_at: w.added_at, links: []})),
            cont_hides: [...S.contOut], listens};
  }
  async function sync() {
    const payload = pending();
    const out = await pc("/mobile/sync", {payload}, 60000);
    // what was sent is done; anything changed while the sync ran stays for the next one
    for (const e of payload.edits) {
      const cur = S.edits[e.pc_id];
      if (!cur) continue;
      for (const [f, [, ts]] of Object.entries(e.fields)) if (cur[f] && cur[f][1] === ts) delete cur[f];
      if (!Object.keys(cur).length) delete S.edits[e.pc_id];
    }
    S.wishRemoves = S.wishRemoves.filter(x => !payload.wish_removes.includes(x));
    for (const w of payload.wishlist) if (S.wishAdds[w.pc_id] && S.wishAdds[w.pc_id].added_at === w.added_at) delete S.wishAdds[w.pc_id];
    S.contOut = S.contOut.slice(payload.cont_hides.length);
    if (out.listens_ok) {
      for (const l of payload.listens) {
        const cur = S.listens[l.ext_id];
        if (cur) { cur.sent_heard = Math.max(cur.sent_heard, l.heard_s); cur.sent_end = cur.sent_end || !!l.reached_end; }
      }
    }
    // sent stretches are kept a month (Continue listening reads them), then dropped
    const month = new Date(Date.now() - 30 * 864e5).toISOString();
    for (const [k, l] of Object.entries(S.listens))
      if (l.sent_heard >= l.heard_s && (!l.reached_end || l.sent_end) && l.started_at < month) delete S.listens[k];
    S.index = out.index || S.index;
    if (out.lists) S.lists = out.lists;
    S.synced_at = out.synced_at;
    S.cache.wishlist = null;
    save(true);
    return {counts: out.counts, index: {total: S.index.length}, lists: null, dropped: [], summary: {library_index: S.index.length}};
  }

  /* ---------------- offline albums (phone/downloads.py), files kept in IndexedDB */
  function dlStatus() {
    const f = S.dl.files;
    return {queued: f.filter(x => x.status === "queued").length, done: f.filter(x => x.status === "done").length,
            failed: f.filter(x => x.status === "failed").length,
            bytes: f.filter(x => x.status === "done").reduce((a, x) => a + (x.size || 0), 0)};
  }
  function dlCds() {
    const out = {};
    for (const f of S.dl.files) {
      if (f.status !== "done") continue;
      const o = out[f.cd] || (out[f.cd] = {folder: "", tracks: 0, bytes: 0});
      o.tracks++;
      o.bytes += f.size || 0;
    }
    return out;
  }
  async function dlPlan({id}) {
    const out = await pc(`/mobile/download-plan/${Number(id)}`, undefined, 60000);
    if (out.error) return out;
    const have = {};
    for (const f of S.dl.files) if (f.cd === Number(id)) have[f.track] = f.status;
    for (const t of out.tracks) {
      t.on_phone = have[t.path] || null;
      t.playable = t.playable && playsHere(t.name);         // what Safari can't play comes as a phone copy
    }
    out.ffmpeg = !!out.ffmpeg;
    out.mode = S.dlMode || (out.ffmpeg ? "phone" : "original");
    return out;
  }
  async function dlQueue({id, paths, mode}) {
    if (!["phone", "original"].includes(mode)) throw new Error("Pick Phone copy or Original");
    const p = await dlPlan({id});
    if (mode === "phone" && !p.ffmpeg) throw new Error("Phone copies need FFmpeg on the PC; choose Original, or add FFmpeg there");
    const chosen = p.tracks.filter(t => paths.includes(t.path));
    if (!chosen.length) throw new Error("Tick at least one track");
    S.dlMode = mode;
    const cdId = Number(id);
    S.dl.cds[cdId] = S.dl.cds[cdId] || {title: p.title, added_at: now()};
    for (const t of chosen) {
      const trackMode = mode === "phone" || !t.playable ? "phone" : "original";
      const ext = trackMode === "phone" ? (canOgg ? ".opus" : ".m4a") : (t.name.match(/\.[^.]+$/) || [""])[0].toLowerCase();
      const old = S.dl.files.find(f => f.cd === cdId && f.track === t.path);
      const fields = {mode: trackMode, mime: AUDIO_MIME[ext] || "application/octet-stream", name: t.name, length: t.length,
                      size: trackMode === "phone" ? t.size_phone : t.size_original, transcript: t.transcript || null,
                      translation: t.translation || null, summary: t.summary || null,
                      linesKey: JSON.stringify([t.transcript, (t.stamps || {})[t.transcript], t.translation, (t.stamps || {})[t.translation]])};
      if (old && old.status === "done" && old.mode === trackMode) { Object.assign(old, {transcript: fields.transcript, translation: fields.translation, summary: fields.summary}); continue; }
      if (old) Object.assign(old, fields, {status: "queued", error: null});
      else S.dl.files.push({id: S.dl.next++, cd: cdId, track: t.path, status: "queued", uri: null, segments: null, segments_en: null, ...fields});
    }
    save(true);
    // the cover comes too, so the CD looks like itself offline
    saveCover(cdId).catch(() => {});
    return dlStatus();
  }
  async function saveCover(cdId) {
    if (await getFile("c:" + cdId)) return;
    const c = byId(cdId);
    for (const src of [`${await mediaBase()}/cover/${cdId}`, c && c.cover_url].filter(Boolean)) {
      try {
        const r = await fetch(src, {cache: "no-store"});
        if (!r.ok) continue;
        await putFile("c:" + cdId, await r.blob());
        await fileUrl("c:" + cdId);
        return;
      } catch (e) { /* the next one */ }
    }
  }
  async function dlNext() {
    const f = S.dl.files.find(x => x.status === "queued");
    if (!f) return null;
    const as = f.mode === "phone" ? (canOgg ? "phone" : "aac") : "original";
    return {id: f.id, url: `${await mediaBase()}/file/${f.cd}?path=${encodeURIComponent(f.track)}&as=${as}`,
            folder: "", filename: f.name, mime: f.mime, name: f.name, kind: "audio"};
  }
  async function lines(f, path) {
    if (!path) return null;
    try { return (await pc(`/mobile/transcript/${f.cd}?path=${encodeURIComponent(path)}`, undefined, 60000)).segments; }
    catch (e) { return null; }         // the track still plays; read-along comes with the next Resync
  }
  async function dlDone({id, uri, size}) {
    const f = S.dl.files.find(x => x.id === Number(id));
    if (!f) return dlStatus();
    const [ja, en] = await Promise.all([lines(f, f.transcript), lines(f, f.translation)]);
    Object.assign(f, {status: "done", uri, size: Number(size) || 0, error: null,
                      segments: ja || f.segments, segments_en: en || f.segments_en});
    save(true);
    return dlStatus();
  }
  function dlFailed({id, error}) {
    const f = S.dl.files.find(x => x.id === Number(id));
    if (f) Object.assign(f, {status: "failed", error: String(error).slice(0, 300)});
    save();
    return dlStatus();
  }
  function dlRetry() {
    for (const f of S.dl.files) if (f.status === "failed") Object.assign(f, {status: "queued", error: null});
    save();
    return dlStatus();
  }
  async function dlTracks({id}) {
    const out = [];
    for (const f of S.dl.files.filter(x => x.cd === Number(id) && x.status === "done").sort((a, b) => (a.track > b.track ? 1 : -1))) {
      const local = await fileUrl(f.uri);
      if (!local) continue;
      out.push({path: f.track, name: f.name, length: f.length, local, mode: f.mode, size: f.size,
                segments: f.segments || [], segments_en: f.segments_en || [], summary: f.summary || null});
    }
    return out;
  }
  async function dlRemove({id, track = null}) {
    const gone = S.dl.files.filter(f => f.cd === Number(id) && (!track || f.track === track));
    S.dl.files = S.dl.files.filter(f => !gone.includes(f));
    if (!S.dl.files.some(f => f.cd === Number(id))) {
      delete S.dl.cds[Number(id)];
      gone.push({uri: "c:" + Number(id)});
    }
    save(true);
    return {uris: gone.map(f => f.uri).filter(Boolean), ...dlStatus()};
  }
  async function deleteFiles(uris) {
    for (const u of uris) {
      if (urls[u]) { URL.revokeObjectURL(urls[u]); delete urls[u]; }
      try { await delFile(u); } catch (e) { /* already gone */ }
    }
  }
  // copying one file: the Android app's saveFile, into IndexedDB instead of Downloads
  async function saveFile(id, url, folder, filename, mime) {
    try {
      const r = await fetch(url, {cache: "no-store"});
      if (!r.ok) {
        let msg = `The PC answered ${r.status}`;
        try { msg = (await r.json()).error || msg; } catch (e) { /* not JSON */ }
        throw new Error(msg);
      }
      const blob = await r.blob();
      const key = "f:" + id;
      await putFile(key, blob.type ? blob : new Blob([blob], {type: mime}));
      window.__saved(id, true, key, blob.size, null);
    } catch (e) {
      const offline = e instanceof TypeError || /network|load failed|fetch/i.test(e.message);
      window.__saved(id, false, null, 0, offline ? "Can't reach the PC (connection lost)" : (e.message || String(e)));
    }
  }

  /* ---------------- Resync: send and fetch everything, and check the saved tracks are whole */
  async function resync() {
    const r = await sync();
    const keys = new Set(await fileKeys());
    let requeued = 0, lineFixes = 0;
    for (const f of S.dl.files) {
      if (f.status === "done" && (!f.uri || !keys.has(f.uri))) { Object.assign(f, {status: "queued", uri: null}); requeued++; }
    }
    // read-along lines made or changed on the PC since a CD was saved here
    for (const cdId of Object.keys(dlCds())) {
      let plan;
      try { plan = await pc(`/mobile/download-plan/${cdId}`, undefined, 60000); } catch (e) { continue; }
      for (const t of plan.tracks || []) {
        const f = S.dl.files.find(x => x.cd === Number(cdId) && x.track === t.path && x.status === "done");
        if (!f) continue;
        const key = JSON.stringify([t.transcript, (t.stamps || {})[t.transcript], t.translation, (t.stamps || {})[t.translation]]);
        if (key === f.linesKey && (f.segments || !t.transcript)) continue;
        Object.assign(f, {transcript: t.transcript || null, translation: t.translation || null, summary: t.summary || f.summary});
        const [ja, en] = await Promise.all([lines(f, f.transcript), lines(f, f.translation)]);
        if (ja || en) { f.segments = ja || f.segments; f.segments_en = en || f.segments_en; lineFixes++; }
        f.linesKey = key;
      }
    }
    save(true);
    await saveCoversMissing();
    return {listens: (r.counts && r.counts.listens) || 0, requeued, lines: lineFixes, cds: S.index.length};
  }
  async function saveCoversMissing() {
    for (const id of Object.keys(S.dl.cds)) { try { await saveCover(Number(id)); } catch (e) { /* next time */ } }
  }
  async function storageInfo() {
    let usage = null, quota = null, persisted = null;
    try { ({usage, quota} = await navigator.storage.estimate()); } catch (e) { /* unknown */ }
    try { persisted = await navigator.storage.persisted(); } catch (e) { /* unknown */ }
    return {usage, quota, persisted, standalone: !!(navigator.standalone || matchMedia("(display-mode: standalone)").matches),
            canOgg, version: WEB_VERSION, saved: dlStatus()};
  }

  /* ---------------- the calls */
  async function status() {
    if (!S.pc || !S.pc.token) return {paired: false, online: false};
    const base = {paired: true, pc_name: S.pc.name, url: BASE};
    try {
      const hello = await pc("/mobile/hello", undefined, 4000);
      online = true;
      const out = {...base, online: true, ...hello};
      try { out.media = await mediaBase(); } catch (e) { /* covers load from the web */ }
      return out;
    } catch (e) {
      online = false;
      return e instanceof NotPaired ? {...base, online: false, unpaired: true} : {...base, online: false};
    }
  }
  const METHODS = {
    status: () => ({sources: [], store: {}, web: true}),
    pc_status: status,
    pc_find: () => [],
    async pc_connect({code}) {
      let r;
      try {
        r = await fetch(BASE + "/mobile/pair", {method: "POST", headers: {"Content-Type": "application/json"},
                                               body: JSON.stringify({code: String(code || "").trim(), device: deviceName()})});
      } catch (e) { throw new Error("Can't reach your PC. Is Pair mobile on, and is this iPhone on the same Wi-Fi?"); }
      const out = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(out.error || "That code didn't work. Check the PC's Phone page for the current one.");
      S.pc = {token: out.token, name: out.pc_name || location.hostname};
      Object.assign(media, {key: null, until: 0});
      save(true);
      const st = await status();
      st.sync = await sync();
      return st;
    },
    pc_forget() {
      S.pc = null;
      online = false;
      save(true);
      return {paired: false, online: false};
    },
    pc_sync: sync,
    web_resync: resync,
    web_storage: storageInfo,
    pc_reviews: () => [],
    pc_decide: () => { throw new Error("Reviews are on the PC's Phone page"); },
    pc_app: () => ({newer: false}),
    pc_tasks: () => pc("/mobile/tasks"),
    pc_task_cds: () => pc("/mobile/tasks/cds", undefined, 60000),
    pc_task_start: ({pc_id, task}) => pc("/mobile/tasks/start", {cd_id: Number(pc_id), task}, 60000),
    pc_task_cancel: ({id}) => pc("/mobile/tasks/cancel", {id}),
    library, cd, edit, wish,
    bought({id}) { edit({id, fields: {owned: true}}); return wish({id, on: false}); },
    listen,
    continue_list: continueList,
    cont_hide: contHide,
    async pc_cd({id}) {
      const out = await pc(`/mobile/cd/${Number(id)}`);
      if (out.has_cover) out.pc_cover = `${await mediaBase()}/cover/${Number(id)}`;
      return out;
    },
    async player_list() {
      const ids = new Set((await pc("/mobile/playable")).ids);
      return library().filter(r => ids.has(r.id));
    },
    async pc_tracks({id}) {
      const out = await pc(`/mobile/tracks/${Number(id)}`, undefined, 60000), base = await mediaBase();
      for (const t of out.tracks) {
        t.playable = t.playable && playsHere(t.name);
        t.src = t.playable ? `${base}/audio/${Number(id)}?path=${encodeURIComponent(t.path)}` : null;
      }
      return out;
    },
    pc_transcript: ({id, path}) => pc(`/mobile/transcript/${Number(id)}?path=${encodeURIComponent(path)}`, undefined, 60000),
    offline_list() {
      const have = dlCds();
      return library().filter(r => have[r.id]).map(r => ({...r, downloaded: have[r.id]}));
    },
    dl_plan: dlPlan, dl_queue: dlQueue, dl_next: dlNext, dl_done: dlDone, dl_failed: dlFailed, dl_retry: dlRetry,
    dl_status: () => ({...dlStatus(), cds: dlCds()}),
    dl_remove: dlRemove, dl_tracks: dlTracks,
    dl_saved: () => S.dl.files.map(f => f.uri).filter(Boolean),
    dl_missing: () => dlStatus(),
    dl_refresh: () => ({changed: 0, queued: 0}),           // Resync does this on iPhone
    // shopping: the PC reads the shop sites (Safari won't let a page do it); the last answer shows offline
    async wishlist() {
      const c = S.cache.wishlist;
      if (online) {
        if (c && Date.now() - c.at < 20000) return c.data;
        try {
          const data = await pc("/mobile/shop/wishlist");
          S.cache.wishlist = {at: Date.now(), data};
          save();
          return data;
        } catch (e) { if (!c) throw e; }
      }
      if (c) return c.data;
      return {items: [], stores: [], stale_hours: 12, totals: {count: 0, priced: 0, sale: 0, total: 0, full: 0, checked_at: ""}};
    },
    async refresh_wish({id}) { await homeOnly("Checking prices"); S.cache.wishlist = null; return pc("/mobile/shop/refresh-wish", {id}, 90000); },
    async shopping_list() {
      if (online) {
        try {
          const data = await pc("/mobile/shop/shopping");
          S.cache.shopping = {at: Date.now(), data};
          save();
          return data;
        } catch (e) { if (!S.cache.shopping) throw e; }
      }
      return S.cache.shopping ? S.cache.shopping.data : {items: [], stale_hours: 12};
    },
    async refresh_shop({id}) { await homeOnly("Checking prices"); return pc("/mobile/shop/refresh-shop", {id}, 90000); },
    async shop_add({text}) { await homeOnly("Adding to the shopping list"); return pc("/mobile/shop/shop-add", {text}, 90000); },
    async shop_remove({id}) { await homeOnly("Removing from the shopping list"); return pc("/mobile/shop/shop-remove", {id}); },
    async secondhand({query, cd_id, force}) {
      await homeOnly("The second-hand search");
      return pc("/mobile/shop/secondhand", {query, cd_id, force: !!force}, 180000);
    },
    alerts_status: () => ({on: false, web: true}),
    alerts_set: () => { throw new Error("Price alerts aren't available on iPhone"); },
    alerts_seen: () => ({ok: true}),
    anki_status: () => ({later: 0, ready: false, web: true}),
    later_list: () => [],
    diary_cd: () => ({entries: []}),
  };
  function deviceName() {
    const ua = navigator.userAgent;
    return /iPad/.test(ua) ? "iPad (web)" : /iPhone/.test(ua) ? "iPhone (web)" : "Browser (web)";
  }

  window.OtomeWeb = {canOgg, version: WEB_VERSION};
  window.Py = {
    call(method, json, id) {
      (async () => {
        await ready;
        const fn = METHODS[method];
        if (!fn) throw new Error(`Not available on iPhone (${method})`);
        return fn(JSON.parse(json || "{}"));
      })().then(data => window.__resolve(id, JSON.stringify({ok: true, data: data === undefined ? null : data})),
                e => window.__resolve(id, JSON.stringify({ok: false, error: e.message || String(e)})));
    },
    saveFile: (id, url, folder, filename, mime) => { ready.then(() => saveFile(id, url, folder, filename, mime)); },
    deleteFiles: json => { ready.then(() => deleteFiles(JSON.parse(json || "[]"))); },
    appVersion: () => JSON.stringify({name: WEB_VERSION, code: 0}),
  };

  // the app shell opens with no PC and no internet (sw.js keeps it)
  if ("serviceWorker" in navigator && window.isSecureContext) {         // https, or this PC itself
    navigator.serviceWorker.register("sw.js").catch(() => {});
  }
})();
