// R16735 (R16058-1): the shell that Android and iOS share: the console added to the home screen (app.webmanifest) and
// opened full screen. Loaded before app.js (a launch may go to another family first); it names app.js's functions only
// in handlers that run later. At the computer it changes nothing. An APK / IPA made later wraps the same page.
const SHELL = (() => {
  const ios = /iPhone|iPad|iPod/.test(navigator.userAgent) || (navigator.platform === 'MacIntel' && navigator.maxTouchPoints > 1);
  const installed = matchMedia('(display-mode: standalone)').matches || navigator.standalone === true;
  const phone = ios || /Android/.test(navigator.userAgent);
  return { ios, installed, phone, touch: phone || matchMedia('(pointer: coarse)').matches };
})();

// ---- launch: the manifest's start_url is /?app=1, which opens the family looked at last. The note is taken off first
// and written again once a board was shown, so a family that is gone is tried once only.
(() => {
  const u = new URL(location.href);
  if (!u.searchParams.has('app')) return;
  let last = '';
  try { last = localStorage.getItem('ab.lastFamily') || ''; localStorage.removeItem('ab.lastFamily'); } catch (e) { /* storage off */ }
  u.searchParams.delete('app');
  if (last && !u.searchParams.has('family')) { u.searchParams.set('family', last); location.replace(u.toString()); return; }
  history.replaceState(null, '', u.toString());
})();
document.addEventListener('visibilitychange', () => {   // the last event a phone surely sends before it ends an app
  if (!document.hidden || !SHELL.touch || !S.state) return;
  try { localStorage.setItem('ab.lastFamily', FAMILY); } catch (e) { /* storage off */ }
});

// ---- the phone's Back (button or edge swipe) closes the open drawer: an open drawer holds one history entry. Without
// it Back leaves the app. In a card opened from another card it goes back to that card, as the drawer's ← does.
if (SHELL.touch) {
  const drawers = [...document.querySelectorAll('.drawer')];
  const open = () => drawers.some(d => !d.hidden);
  const at = { held: false, leaving: false, hash: '' };
  const hold = () => { at.held = true; at.hash = location.hash; history.pushState({ drawer: 1 }, ''); };
  const sync = () => {
    if (at.leaving) return;                                 // its popstate comes back here
    if (open() && !at.held) hold();
    else if (!open() && at.held) { at.leaving = true; history.back(); }
  };
  if (history.state && history.state.drawer) history.replaceState(null, '');   // reloaded with a drawer open
  const watch = new MutationObserver(sync);
  drawers.forEach(d => watch.observe(d, { attributes: true, attributeFilter: ['hidden'] }));
  window.addEventListener('popstate', e => {
    const onDrawer = !!(e.state && e.state.drawer);
    if (at.leaving) {                                       // closed on the page: off its entry (and a #link's after it)
      if (onDrawer) { history.back(); return; }
      at.leaving = at.held = false; sync(); return;
    }
    if (!at.held || onDrawer || location.hash !== at.hash) return;   // a #link inside the drawer is no Back
    at.held = false;
    if (!$('#card').hidden && S.cardStack.length > 1) { cardBack(); hold(); return; }
    closeCard(); closeAttach(); closeSkill(); closeSettings();
  });
}

// ---- how to add it to the home screen: on the registration page and in ⚙, on a phone's browser only. iOS: the app on
// the home screen and Safari keep their data apart, so the registration must be made in the app.
let installAsk = null;   // Android's install question, kept for our button
function installHint() {
  const how = SHELL.ios
    ? '<b>Add it to the home screen first.</b> Tap Share, then "Add to Home Screen", and open Brickyard from there. Register in that app: what you register here in the browser does not carry over to it.'
    : '<b>Use it as an app.</b> ' + (installAsk ? '<button type="button" class="primary install-now">Add to home screen</button>' : 'In the browser\'s menu (⋮) choose "Add to Home screen" or "Install app".') + ' A registration made here stays valid in the app.';
  document.querySelectorAll('.install').forEach(d => { d.hidden = !SHELL.phone || SHELL.installed; d.innerHTML = how; });
}
installHint();
window.addEventListener('beforeinstallprompt', e => { if (!SHELL.phone) return; e.preventDefault(); installAsk = e; installHint(); });
window.addEventListener('appinstalled', () => { installAsk = null; document.querySelectorAll('.install').forEach(d => { d.hidden = true; }); });
document.addEventListener('click', e => {
  if (!installAsk || !e.target.closest || !e.target.closest('.install-now')) return;
  const q = installAsk; installAsk = null; q.prompt(); installHint();
});

// ---- the phone's status bar follows the theme picked in the page (index.html's two follow the system's)
function shellTheme() {
  const t = document.documentElement.dataset.theme;
  document.querySelectorAll('meta[name="theme-color"]').forEach(m => {
    m.dataset.own = m.dataset.own || m.content;
    m.content = t === 'dark' ? '#1a1e26' : t === 'light' ? '#ffffff' : m.dataset.own;
  });
}
new MutationObserver(shellTheme).observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme'] });

window.addEventListener('load', () => {
  // stay registered: ask the phone not to clear this app's storage (the device's token) when it runs short of space
  if (SHELL.installed && navigator.storage && navigator.storage.persist) navigator.storage.persist().catch(() => {});
  if (!AT_COMPUTER && SHELL.touch && 'serviceWorker' in navigator) navigator.serviceWorker.register('/sw.js').catch(() => {});
});
