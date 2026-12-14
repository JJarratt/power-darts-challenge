/* Power Darts Challenge — install + offline shell.
 *
 * The app is online-only: scores are always saved on the server. The worker
 * exists so the app can be installed and so navigation fails gracefully with
 * a styled offline page instead of a browser error.
 */
const VERSION = "pdc-v10";
const PRECACHE = `${VERSION}-precache`;
const RUNTIME = `${VERSION}-runtime`;

const PRECACHE_URLS = [
  "/static/css/app.css",
  "/static/js/app.js",
  "/static/js/outchart.js",
  "/static/js/timezone-clock.js",
  "/static/offline.html",
  "/static/icons/icon.svg",
  "/static/icons/icon-192.png",
  "/static/icons/icon-512.png",
  "/static/icons/icon-maskable.svg",
  "/static/icons/icon-maskable-512.png",
  "/static/icons/apple-touch-icon.png",
  "/static/icons/apple-touch-icon-167.png",
  "/static/icons/apple-touch-icon-152.png",
  "/static/icons/apple-touch-icon-120.png",
  "/static/fonts/Monoton-400-normal.woff2",
  "/static/fonts/Orbitron-400_900-normal.woff2",
  "/static/fonts/Inter-400_700-normal.woff2",
  "/static/fonts/JetBrainsMono-400_700-normal.woff2",
  "/manifest.webmanifest",
];

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches
      .open(PRECACHE)
      .then((cache) => cache.addAll(PRECACHE_URLS))
      .then(() => self.skipWaiting())
      .catch(() => self.skipWaiting())
  );
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches
      .keys()
      .then((keys) =>
        Promise.all(
          keys
            .filter(
              (key) =>
                key.startsWith("pdc-") && key !== PRECACHE && key !== RUNTIME
            )
            .map((key) => caches.delete(key))
        )
      )
      .then(() => self.clients.claim())
  );
});

self.addEventListener("fetch", (event) => {
  const request = event.request;
  if (request.method !== "GET") return;

  const url = new URL(request.url);
  if (url.origin !== self.location.origin) return;
  if (url.pathname.startsWith("/api/")) return;

  /* Navigations: network first, offline page as the fallback. */
  if (request.mode === "navigate") {
    event.respondWith(
      fetch(request).catch(() =>
        caches
          .match("/static/offline.html")
          .then((cached) => cached || new Response("Offline", { status: 503 }))
      )
    );
    return;
  }

  /* Static assets: network first so app updates are picked up immediately,
   * with the precache as the offline fallback. */
  if (url.pathname.startsWith("/static/") || url.pathname === "/manifest.webmanifest") {
    event.respondWith(
      fetch(request)
        .then((response) => {
          if (response && response.ok) {
            const copy = response.clone();
            caches.open(RUNTIME).then((cache) => cache.put(request, copy));
          }
          return response;
        })
        .catch(() =>
          caches.match(request).then((cached) => cached || Response.error())
        )
    );
  }
});
