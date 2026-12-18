const V='rf-v1',SHELL=['/','/index.html','/shim.js','/manifest.webmanifest','/vendor/jspdf.umd.min.js','/vendor/jszip.min.js','/icons/icon-192.png','/icons/icon-512.png'];
self.addEventListener('install',e=>{e.waitUntil(caches.open(V).then(c=>c.addAll(SHELL)).then(()=>self.skipWaiting()))});
self.addEventListener('activate',e=>{e.waitUntil(caches.keys().then(k=>Promise.all(k.filter(x=>x!==V).map(x=>caches.delete(x)))).then(()=>self.clients.claim()))});
self.addEventListener('fetch',e=>{
 const r=e.request,u=new URL(r.url);if(r.method!=='GET'||u.origin!==location.origin||u.pathname.startsWith('/api/'))return;
 if(u.pathname.startsWith('/_blob/')){e.respondWith(caches.open(V).then(async c=>{const h=await c.match(r);if(h)return h;const n=await fetch(r);if(n.ok)c.put(r,n.clone());return n}));return}
 e.respondWith(fetch(r).then(n=>{if(n.ok){const k=n.clone();caches.open(V).then(c=>c.put(r,k))}return n}).catch(()=>caches.match(r).then(h=>h||caches.match('/index.html'))))});
