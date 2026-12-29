// Girls' Castle service worker — keeps the site light on slow or unstable connections.
// Static files: served from the phone's cache. Pages: always fetched fresh when online;
// the Book Club (short reads included), the guide and a few public pages are also saved so they open without internet.
const V = "gc-{{ v }}";
const STATIC = V + "-static", PAGES = V + "-pages";
const PRECACHE = ["/static/offline.html", "/static/css/fonts.css", "/static/css/fonts.css?v={{ v }}",
  "/static/css/castle.css?v={{ v }}", "/static/css/theme.css?v={{ v }}", "/static/js/app.js?v={{ v }}", "/static/icons/icon-192.png",
  "/static/fonts/tajawal-arabic-400-normal.woff2", "/static/fonts/tajawal-arabic-700-normal.woff2",
  "/static/fonts/tajawal-latin-400-normal.woff2"];
const SAVE_PAGES = [/^\/$/, /^\/how-it-works$/, /^\/book-club\/$/, /^\/book-club\/\d+$/, /^\/start$/, /^\/guide$/, /^\/membership$/];

self.addEventListener("install", (e) => {
  e.waitUntil(caches.open(STATIC).then((c) => c.addAll(PRECACHE)).then(() => self.skipWaiting()));
});
self.addEventListener("activate", (e) => {
  e.waitUntil(caches.keys().then((keys) => Promise.all(keys.filter((k) => !k.startsWith(V)).map((k) => caches.delete(k))))
    .then(() => self.clients.claim()));
});
self.addEventListener("message", (e) => {
  if (e.data === "logout") caches.delete(PAGES);  // pages may show the member's name
});

self.addEventListener("fetch", (e) => {
  const req = e.request, url = new URL(req.url);
  if (req.method !== "GET" || url.origin !== location.origin) return;
  if (url.pathname.startsWith("/static/")) {
    e.respondWith(caches.match(req).then((hit) => hit || fetch(req).then((res) => {
      if (res.ok) { const copy = res.clone(); caches.open(STATIC).then((c) => c.put(req, copy)); }
      return res;
    })));
    return;
  }
  if (req.mode === "navigate") {
    const save = SAVE_PAGES.some((r) => r.test(url.pathname));
    e.respondWith(fetch(req).then((res) => {
      if (save && res.ok && !res.redirected) { const copy = res.clone(); caches.open(PAGES).then((c) => c.put(url.pathname, copy)); }
      return res;
    }).catch(() => caches.match(url.pathname, { cacheName: PAGES })
      .then((hit) => hit || caches.match("/static/offline.html"))));
  }
});
