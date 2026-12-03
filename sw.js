// Lekh service worker: app shell network-first; edition images/lens cached for offline reading.
const SHELL = 'lekh-shell-v1', DATA = 'lekh-data-v1';
const SHELL_FILES = ['./', './index.html', './segment.js', './config.js', './manifest.json', './icon.svg', './icon-192.png'];
self.addEventListener('install', e => { e.waitUntil(caches.open(SHELL).then(c => c.addAll(SHELL_FILES)).then(() => self.skipWaiting())); });
self.addEventListener('activate', e => { e.waitUntil(self.clients.claim()); });
self.addEventListener('fetch', e => {
  const req = e.request; if (req.method !== 'GET') return;
  const url = new URL(req.url);
  if (url.hostname === 'api.github.com' || url.pathname.includes('/kosh/')) return;
  const isData = url.hostname === 'raw.githubusercontent.com';
  const immutable = isData && /\/(img|lens)\//.test(url.pathname);
  if (immutable) {   // images + lens text never change once written
    e.respondWith(caches.open(DATA).then(async c => (await c.match(req)) || fetch(req).then(r => { if (r.ok) c.put(req, r.clone()); return r; })));
    return;
  }
  if (isData || url.origin === location.origin) {   // network first, cache fallback (offline)
    const key = isData ? new Request(url.origin + url.pathname) : req;
    e.respondWith(fetch(req).then(r => { if (r.ok) caches.open(isData ? DATA : SHELL).then(c => c.put(key, r.clone())); return r; })
      .catch(() => caches.match(key)));
  }
});
