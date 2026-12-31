/* Otome Lite for iPhone: keeps the app's own files so it opens with no PC and no internet.
   At home it fetches them fresh (so updates arrive by themselves) and keeps the copy for later;
   away it answers from the copy. The PC's calls, audio and covers are never cached here
   (saved tracks live in IndexedDB, see web.js). */
const CACHE = "otome-lite-shell-v1";
const SHELL = ["./", "index.html", "app.css", "app.js", "web.js", "manifest.json", "icon-180.png", "icon-512.png"];

self.addEventListener("install", ev => {
  ev.waitUntil(caches.open(CACHE).then(c => c.addAll(SHELL)).then(() => self.skipWaiting()));
});
self.addEventListener("activate", ev => {
  ev.waitUntil(caches.keys().then(keys => Promise.all(keys.filter(k => k !== CACHE).map(k => caches.delete(k))))
    .then(() => self.clients.claim()));
});

function fromNetwork(req, ms) {
  return new Promise((res, rej) => {
    const t = setTimeout(() => rej(new Error("slow")), ms);
    fetch(req, {cache: "no-store"}).then(r => { clearTimeout(t); r.ok ? res(r) : rej(new Error(r.status)); },
                                         e => { clearTimeout(t); rej(e); });
  });
}

self.addEventListener("fetch", ev => {
  const url = new URL(ev.request.url);
  if (ev.request.method !== "GET" || url.origin !== location.origin) return;
  const scope = new URL(self.registration.scope).pathname;          // /mobile/web/
  if (!url.pathname.startsWith(scope) || url.pathname.slice(scope.length).includes("/")) return;
  const name = url.pathname.slice(scope.length) || "./";
  if (name !== "./" && !SHELL.includes(name)) return;
  ev.respondWith((async () => {
    const cache = await caches.open(CACHE);
    const key = name === "./" ? "./" : name;
    try {
      const fresh = await fromNetwork(ev.request, 3500);
      cache.put(key, fresh.clone());
      return fresh;
    } catch (e) {
      const kept = (await cache.match(key)) || (await cache.match(name === "./" ? "index.html" : key));
      if (kept) return kept;
      throw e;
    }
  })());
});
