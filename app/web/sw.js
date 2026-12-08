/* Claim2Car Connect — offline application shell only.
 * Caches the operator UI so the shell can load when connectivity is lost.
 * Does NOT queue evidence uploads (that remains the IndexedDB evidence queue).
 * Does NOT claim field qualification.
 */
const SHELL_CACHE = "claim2car-shell-v3";
const SHELL_URLS = [
  "/",
  "/manifest.webmanifest",
  "/assets/app.css",
  "/assets/app.js",
  "/assets/offline_evidence_queue.mjs",
  "/assets/field_ops_status.mjs",
  "/assets/icon.svg",
  "/assets/physics/indicators.mjs",
  "/assets/physics/materials-v1.json",
  "/assets/physics/zones-v1.json",
  "/assets/physics/physics_indicators_ui.mjs",
];

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches.open(SHELL_CACHE).then((cache) => cache.addAll(SHELL_URLS)).then(() => self.skipWaiting())
  );
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches.keys().then((keys) =>
      Promise.all(keys.filter((k) => k !== SHELL_CACHE).map((k) => caches.delete(k)))
    ).then(() => self.clients.claim())
  );
});

self.addEventListener("fetch", (event) => {
  const request = event.request;
  if (request.method !== "GET") return;

  const url = new URL(request.url);
  if (url.origin !== self.location.origin) return;

  // Never cache or intercept API, health, or internal routes.
  if (
    url.pathname.startsWith("/api") ||
    url.pathname.startsWith("/health") ||
    url.pathname.startsWith("/internal") ||
    url.pathname.startsWith("/prototype") ||
    url.pathname.startsWith("/src")
  ) {
    return;
  }

  // Navigation: network first, fall back to cached shell.
  if (request.mode === "navigate" || url.pathname === "/") {
    event.respondWith(
      fetch(request)
        .then((response) => {
          const copy = response.clone();
          caches.open(SHELL_CACHE).then((cache) => cache.put("/", copy));
          return response;
        })
        .catch(() => caches.match("/").then((cached) => cached || Response.error()))
    );
    return;
  }

  // Static shell assets: cache first, then network.
  if (
    url.pathname.startsWith("/assets/") ||
    url.pathname === "/manifest.webmanifest" ||
    url.pathname === "/sw.js"
  ) {
    event.respondWith(
      caches.match(request).then((cached) => {
        if (cached) return cached;
        return fetch(request).then((response) => {
          if (response.ok) {
            const copy = response.clone();
            caches.open(SHELL_CACHE).then((cache) => cache.put(request, copy));
          }
          return response;
        });
      })
    );
  }
});
