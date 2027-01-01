// The phone wall's service worker: keeps the app shell (the page and its
// files) so the Home Screen app opens without the network. The fleet itself,
// /fleet.json, /events, its day, the reply clips under /audio/ and the
// messages under /message/, is never cached or answered from here: a stale wall must never pass for a live one.
// Nor are the games' boards and hints under /pour/ and /escape/, of which there is no end. A request
// for a range (a video asks its file in parts) goes to the network untouched:
// the cache keeps whole responses only.
const SHELL = "klepsydra-shell-v2";
const LIVE = new Set(["/fleet.json", "/events", "/day.json"]);
const OWN = /^\/(audio|message|pour|escape)\//;

self.addEventListener("install", (e) => {
  e.waitUntil(caches.open(SHELL).then((c) => c.add("/")).then(() => self.skipWaiting()));
});

self.addEventListener("activate", (e) => {
  e.waitUntil(
    caches
      .keys()
      .then((keys) => Promise.all(keys.filter((k) => k !== SHELL).map((k) => caches.delete(k))))
      .then(() => self.clients.claim()),
  );
});

// The shell from the network first, so an update shows at once; the cached
// copy only when the network fails.
self.addEventListener("fetch", (e) => {
  const url = new URL(e.request.url);
  if (e.request.method !== "GET" || url.origin !== self.location.origin || LIVE.has(url.pathname) || OWN.test(url.pathname) || e.request.headers.has("range")) return;
  e.respondWith(
    fetch(e.request)
      .then((res) => {
        if (res.ok && res.type === "basic") {
          const copy = res.clone();
          caches.open(SHELL).then((c) => c.put(e.request, copy));
        }
        return res;
      })
      // A theme asked again at ?retry=N (theme.js) is still the copy cached without it.
      .catch(() => caches.match(e.request, { ignoreSearch: url.searchParams.has("retry") }).then((hit) => hit ?? Response.error())),
  );
});
