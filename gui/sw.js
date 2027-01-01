// Lets the phone install Hi Hi, and says so plainly when the computer can't be reached.
// The worker keeps nothing for later: the page always comes from your own computer. (The page
// itself keeps a last-known copy of each project you open, per person, in localStorage: app.js SNAP.)
self.addEventListener('install', () => self.skipWaiting());
self.addEventListener('activate', e => e.waitUntil(self.clients.claim()));
const AWAY = `<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width"><meta http-equiv="refresh" content="5"><title>Hi Hi</title>
<body style="background:#120c1f;color:#ece6f7;font:16px/1.6 monospace;padding:15vh 24px">
<h1 style="color:#ff5fa8;font-size:22px">Can't reach your computer</h1>
<p>Check that it is on, that Hi Hi is running there, and, on a phone, that Tailscale is connected. This page keeps trying.</p>
<p><a href="/" style="color:#5fd4ff">Try now</a></p>`;
self.addEventListener('fetch', e => {
  // Only the page itself: a download (the My Hi Hi app) passed through here stalls at 99% in Chrome.
  if (e.request.mode !== 'navigate' || new URL(e.request.url).pathname !== '/') return;
  e.respondWith(fetch(e.request).catch(() => new Response(AWAY, { headers: { 'Content-Type': 'text/html; charset=utf-8' } })));
});
