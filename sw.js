// Network first (always asking the server for a fresh copy of the app's own files), cached copy when offline.
const C = "jersey-homes-v6";
self.addEventListener("install", () => { self.skipWaiting(); });
self.addEventListener("activate", e => { e.waitUntil(caches.keys().then(ks => Promise.all(ks.filter(k => k.startsWith("jersey-homes-") && k !== C).map(k => caches.delete(k)))).then(() => self.clients.claim())); });
self.addEventListener("fetch", e => {
  const u = new URL(e.request.url);
  if (e.request.method !== "GET" || u.origin !== self.location.origin) return; // libraries, fonts, map tiles, GitHub: straight to the network
  const fresh = new Request(u.href, {cache: "no-cache", credentials: "same-origin"});
  e.respondWith(fetch(fresh).then(r => { if (r.ok) { const copy = r.clone(); caches.open(C).then(c => c.put(e.request, copy)); } return r; })
    .catch(() => caches.match(e.request, {ignoreSearch: true}).then(r => r || caches.match("./", {ignoreSearch: true}))));
});
