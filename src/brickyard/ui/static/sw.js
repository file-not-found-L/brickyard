// R16735 (R16058-1): the service worker of the console on a phone (registered by shell.js, never at the computer).
// It does one thing: when the console's page cannot be loaded (Tailscale off on the phone, the computer asleep), it
// shows a page that says so and tries again, where an app opened from the home screen would stay blank. It keeps
// nothing: no board data, no page file, and it lets every other request pass untouched.
const AWAY = `<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<title>Brickyard: not connected</title>
<style>
  :root { color-scheme: light dark; }
  body { margin: 0; min-height: 100vh; display: flex; align-items: center; justify-content: center; font: 16px/1.5 system-ui, sans-serif; }
  main { max-width: 360px; padding: 24px; }
  h1 { font-size: 20px; margin: 0 0 8px; }
  ol { padding-left: 22px; } li { margin: 6px 0; }
  button { font: inherit; font-weight: 600; width: 100%; padding: 12px; border: 0; border-radius: 10px; background: #2f6fdb; color: #fff; }
</style></head><body><main>
<h1>Cannot reach your computer</h1>
<p>The console runs on your computer, and this phone cannot connect to it now.</p>
<ol><li>Open the Tailscale app on this phone and check that it is connected.</li>
<li>Check that the computer is on and not asleep.</li></ol>
<button id="again">Try again</button>
</main><script>
  const again = () => location.reload();
  document.getElementById('again').addEventListener('click', again);
  window.addEventListener('online', again);
  document.addEventListener('visibilitychange', () => { if (!document.hidden) again(); });
</script></body></html>`;
function away() { return new Response(AWAY, { status: 503, headers: { 'Content-Type': 'text/html; charset=utf-8', 'Cache-Control': 'no-store' } }); }
self.addEventListener('install', () => self.skipWaiting());
self.addEventListener('activate', e => e.waitUntil(self.clients.claim()));
self.addEventListener('fetch', e => {
  if (e.request.mode !== 'navigate') return;
  // 502-504: Tailscale answered for a console that is not running
  e.respondWith(fetch(e.request).then(r => (r.status >= 502 && r.status <= 504 ? away() : r), away));
});
