const MESHMAP_APP_BASE = __MESHMAP_APP_BASE__;
const meshmapHomePath = MESHMAP_APP_BASE ? `${MESHMAP_APP_BASE}/` : '/';
const meshmapManifestPath = MESHMAP_APP_BASE
  ? `${MESHMAP_APP_BASE}/manifest.webmanifest`
  : '/manifest.webmanifest';
const CACHE_NAME = 'meshmap-pwa-v28-reported-charge';
const CORE_ASSETS = [meshmapManifestPath];

self.addEventListener('install', (event) => {
  event.waitUntil(
    caches.open(CACHE_NAME).then((cache) => cache.addAll(CORE_ASSETS))
  );
  self.skipWaiting();
});

self.addEventListener('activate', (event) => {
  event.waitUntil(
    caches.keys().then((keys) =>
      Promise.all(keys.filter((key) => key !== CACHE_NAME).map((key) => caches.delete(key)))
    )
  );
  self.clients.claim();
});

async function cacheFirst(request) {
  const cached = await caches.match(request, { cacheName: CACHE_NAME });
  if (cached) return cached;
  const response = await fetch(request);
  // Do not persist a failed worker/static response and block later retries.
  if (response.ok && !response.redirected &&
      !/no-store|private/i.test(response.headers.get('cache-control') || '')) {
    const cache = await caches.open(CACHE_NAME);
    await cache.put(request, response.clone());
  }
  return response;
}


self.addEventListener('fetch', (event) => {
  if (event.request.method !== 'GET') return;
  const url = new URL(event.request.url);
  if (url.origin !== self.location.origin) return;
  if (['token', 'access_token', 'auth'].some(k => url.searchParams.has(k))) return;

  if (event.request.mode === 'navigate') {
    // Never persist HTML, verification pages or API navigations.
    return;
  }

  const staticPrefix = MESHMAP_APP_BASE ? `${MESHMAP_APP_BASE}/static/` : '/static/';
  if (
    url.pathname.startsWith(staticPrefix) ||
    url.pathname === meshmapManifestPath
  ) {
    event.respondWith(cacheFirst(event.request));
  }
});
