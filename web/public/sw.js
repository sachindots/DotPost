// DotPost service worker: keeps the app shell available offline.
// Supabase traffic (/rest/, /auth/, and anything on another origin) always goes
// to the network and is never cached.
const CACHE = 'dotpost-shell-v1';
const SHELL = ['./', './index.html', './manifest.webmanifest', './icons/icon.svg', './icons/icon-192.png'];

self.addEventListener('install', (event) => {
  event.waitUntil(caches.open(CACHE).then((c) => c.addAll(SHELL)).then(() => self.skipWaiting()));
});

self.addEventListener('activate', (event) => {
  event.waitUntil(
    caches
      .keys()
      .then((keys) => Promise.all(keys.filter((k) => k !== CACHE).map((k) => caches.delete(k))))
      .then(() => self.clients.claim()),
  );
});

function neverCache(url) {
  return (
    url.origin !== self.location.origin ||
    /\/(rest|auth|realtime|storage|functions)\/v1\//.test(url.pathname) ||
    url.pathname.includes('/rest/') ||
    url.pathname.includes('/auth/')
  );
}

async function networkFirst(request, fallbackToShell) {
  const cache = await caches.open(CACHE);
  try {
    const res = await fetch(request);
    if (res.ok && res.type === 'basic') cache.put(request, res.clone());
    return res;
  } catch (err) {
    const hit = await cache.match(request, { ignoreSearch: true });
    if (hit) return hit;
    if (fallbackToShell) {
      const shell = await cache.match('./index.html');
      if (shell) return shell;
    }
    throw err;
  }
}

async function cacheFirst(request) {
  const cache = await caches.open(CACHE);
  const hit = await cache.match(request);
  if (hit) return hit;
  const res = await fetch(request);
  if (res.ok && res.type === 'basic') cache.put(request, res.clone());
  return res;
}

self.addEventListener('fetch', (event) => {
  const req = event.request;
  if (req.method !== 'GET') return;
  const url = new URL(req.url);
  if (neverCache(url)) return; // straight to the network, untouched

  if (req.mode === 'navigate') {
    // The short-link page must never fall back to the dashboard.
    const isShortLink = url.pathname.includes('/l/');
    event.respondWith(networkFirst(req, !isShortLink));
    return;
  }
  // Built files have hashed names, so they never change; config.js can.
  if (url.pathname.includes('/assets/')) {
    event.respondWith(cacheFirst(req));
  } else {
    event.respondWith(networkFirst(req, false));
  }
});
