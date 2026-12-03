// Lekh service worker: app shell network-first; edition images/lens cached for offline reading;
// receives PDFs shared from other apps (Telegram → Share → Lekh).
const SHELL = 'lekh-shell-v2', DATA = 'lekh-data-v1';
const SHELL_FILES = ['./', './index.html', './segment.js', './config.js', './manifest.json', './icon.svg', './icon-192.png', './lib/pdf.min.mjs', './lib/pdf.worker.min.mjs'];
self.addEventListener('install', e => { e.waitUntil(caches.open(SHELL).then(c => c.addAll(SHELL_FILES)).catch(() => {}).then(() => self.skipWaiting())); });
self.addEventListener('activate', e => { e.waitUntil(caches.keys().then(ks => Promise.all(ks.filter(k => k.startsWith('lekh-shell-') && k !== SHELL).map(k => caches.delete(k)))).then(() => self.clients.claim())); });
self.addEventListener('fetch', e => {
  const req = e.request; const url = new URL(req.url);
  if (req.method === 'POST' && url.pathname.endsWith('/share-target')) {
    e.respondWith((async () => {
      try {
        const fd = await req.formData();
        const f = fd.getAll('pdf').find(x => x && typeof x !== 'string' && x.size);
        if (f) {
          const c = await caches.open('lekh-share');
          await c.put('shared.pdf', new Response(f, { headers: { 'content-type': 'application/pdf', 'x-name': encodeURIComponent(f.name || 'Editorial.pdf') } }));
        }
      } catch (err) {}
      return Response.redirect(new URL('./index.html?shared=1', self.registration.scope).href, 303);
    })());
    return;
  }
  if (req.method !== 'GET') return;
  if (url.hostname === 'api.github.com' || url.hostname.endsWith('googleapis.com') || url.pathname.includes('/kosh/')) return;
  const isData = url.hostname === 'raw.githubusercontent.com';
  const immutable = isData && /\/(img|lens)\//.test(url.pathname);
  if (immutable) {   // images + lens text never change once written
    e.respondWith(caches.open(DATA).then(async c => (await c.match(req)) || fetch(req).then(r => { if (r.ok) c.put(req, r.clone()); return r; })));
    return;
  }
  if (isData || url.origin === location.origin) {   // network first, cache fallback (offline)
    const key = isData ? new Request(url.origin + url.pathname) : new Request(url.origin + url.pathname);
    e.respondWith(fetch(req).then(r => { if (r.ok) { const cl = r.clone(); caches.open(isData ? DATA : SHELL).then(c => c.put(key, cl)); } return r; })
      .catch(() => caches.match(key).then(m => m || (url.origin === location.origin ? caches.match(new URL('./index.html', self.registration.scope).href) : undefined))));
  }
});
