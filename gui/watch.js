// Watching a terminal shown in a room, or typing in the sandbox that is yours. Shared by the window
// (live.js's roomTerminals) and by the Loyd app's own page for a room's Terminal tab (roomterm.js).
// Needs xterm.js and its fit addon, an `el` like app.js's, and `locked.api(method, path, body)`
// that asks the room's Loyd with the person's room sign-in. Colours come from app.css's variables.
'use strict';

// xterm.js writes its colours and cell sizes into <style> elements, which this page's CSP
// (style-src 'self') refuses. The same rules go in through CSSOM instead, which CSP allows, so the
// policy stays as strict as it was. Nothing else on the page makes <style> elements.
(() => {
  const real = Document.prototype.createElement;
  Document.prototype.createElement = function (tag, ...rest) {
    if (String(tag).toLowerCase() !== 'style' || !('adoptedStyleSheets' in Document.prototype)) return real.call(this, tag, ...rest);
    const stand = real.call(this, 'template'), sheet = new CSSStyleSheet();
    document.adoptedStyleSheets = [...document.adoptedStyleSheets, sheet];
    const put = t => { try { sheet.replaceSync(String(t ?? '')); } catch { /* a rule this browser doesn't know */ } };
    for (const k of ['textContent', 'innerText', 'innerHTML']) Object.defineProperty(stand, k, { get: () => '', set: put });
    const gone = stand.remove.bind(stand);
    stand.remove = () => { document.adoptedStyleSheets = document.adoptedStyleSheets.filter(x => x !== sheet); gone(); };
    return stand;
  };
})();

function liveTheme() {
  const cs = getComputedStyle(document.documentElement), v = n => cs.getPropertyValue(n).trim();
  return {
    background: v('--bg'), foreground: v('--text'), cursor: v('--pink'), cursorAccent: v('--bg'),
    selectionBackground: v('--line'), selectionForeground: v('--text'),
    black: v('--raise'), red: v('--red'), green: v('--mint'), yellow: v('--amber'), blue: v('--blue'),
    magenta: v('--pink'), cyan: v('--blue'), white: v('--out'),
    brightBlack: v('--faint'), brightRed: v('--red'), brightGreen: v('--mint'), brightYellow: v('--amber'),
    brightBlue: v('--blue'), brightMagenta: v('--pink-hover'), brightCyan: v('--blue'), brightWhite: v('--text'),
  };
}

const WATCH_KEYS = [['Esc', '\x1b'], ['Tab', '\t'], ['Ctrl', null], ['\u2191', '\x1b[A'], ['\u2193', '\x1b[B'], ['\u2190', '\x1b[D'], ['\u2192', '\x1b[C'], ['|', '|'], ['~', '~'], ['/', '/']];
function watchBox(board, t, done) {
  const box = el('div', { class: 'liveterm watching' });
  const screen = el('div', { class: 'live-screen', role: 'region', 'aria-label': t.yours ? 'Your sandbox' : 'A terminal you watch' });
  const bar = el('div', { class: 'live-bar' },
    el('span', { class: t.yours ? 'open-tag' : 'lock-tag' }, t.yours ? 'Your sandbox' : 'Watching'),
    el('span', { class: 'meta' }, t.yours ? ' only this project\u2019s folder, no network' : ' you see it as it types; you can\u2019t type here'),
    el('span', { class: 'grow' }), el('button', { type: 'button', onclick: () => { W.gone = true; term.dispose(); box.remove(); done(); } }, 'Close'));
  // Keys a phone's keyboard lacks, for the sandbox that is yours (the row shows on a phone only). Ctrl waits for the next key.
  const keys = t.yours ? el('div', { class: 'live-keys', 'aria-label': 'Extra keys' }, ...WATCH_KEYS.map(([name, send]) => el('button', { type: 'button', 'data-k': name,
    'aria-pressed': send === null ? 'false' : null, onpointerdown: e => e.preventDefault(),   // the keyboard stays up
    onclick: e => { if (send === null) { W.ctrl = !W.ctrl; e.currentTarget.setAttribute('aria-pressed', String(W.ctrl)); } else term.input(send); term.focus(); } }, name))) : null;
  box.append(...[bar, screen, keys].filter(Boolean));
  const term = new Terminal({ cursorBlink: t.yours, disableStdin: !t.yours, scrollback: 3000, fontSize: 13, lineHeight: 1.15,
    fontFamily: getComputedStyle(document.documentElement).getPropertyValue('--mono').trim() || 'monospace', theme: liveTheme() });
  const fit = new FitAddon.FitAddon();
  term.loadAddon(fit);
  const W = { at: 0, gone: false, out: '', sending: false, replay: true };
  const path = `boards/${board}/terminals/${t.id}`;
  requestAnimationFrame(() => {
    term.open(screen);
    if (t.yours) { try { fit.fit(); } catch { /* */ } locked.api('POST', path + '/size', { cols: term.cols, rows: term.rows }).catch(() => {}); }
    else term.resize(t.cols || 100, t.rows || 30);             // the owner's size, so lines land where they did
  });
  if (t.yours) {
    term.onData(async d => {
      if (W.replay) return;
      if (W.ctrl && d.length === 1) { d = String.fromCharCode(d.toUpperCase().charCodeAt(0) & 31); W.ctrl = false; keys.querySelector('[data-k="Ctrl"]').setAttribute('aria-pressed', 'false'); }
      W.out += d;
      if (W.sending) return;
      W.sending = true;
      while (W.out && !W.gone) {
        const data = W.out.slice(0, 8000); W.out = W.out.slice(data.length);
        try { await locked.api('POST', path + '/write', { data }); } catch (x) { term.write(`\r\n\x1b[31m${x.message}\x1b[0m\r\n`); W.out = ''; }
      }
      W.sending = false;
    });
    new ResizeObserver(() => { try { fit.fit(); } catch { /* */ } }).observe(screen);
    term.onResize(({ cols, rows }) => locked.api('POST', path + '/size', { cols, rows }).catch(() => {}));
  }
  (async () => {
    let fails = 0;
    await new Promise(w => setTimeout(w, 0));          // the caller puts the box on the page first
    while (!W.gone && box.isConnected) {
      let r;
      try { r = await locked.api('GET', path + '?at=' + W.at); fails = 0; } catch (x) {
        if (W.gone) return;
        if (x.status === 404) { term.write('\r\n\x1b[2m[it isn\u2019t shown in this room any more]\x1b[0m\r\n'); return; }
        if (++fails > 3) term.write('\r\n\x1b[33mCan\u2019t reach it. Still trying\u2026\x1b[0m\r\n');
        await new Promise(w => setTimeout(w, Math.min(15000, 1000 * fails)));
        continue;
      }
      if (!t.yours && r.cols && (r.cols !== term.cols || r.rows !== term.rows)) term.resize(r.cols, r.rows);
      if (r.data) { const last = r.data.length < 64000; term.write(r.data, () => { if (last) W.replay = false; }); } else W.replay = false;
      W.at = r.at ?? W.at;
      if (r.done) { term.write('\r\n\x1b[2m[it ended]\x1b[0m\r\n'); return; }
    }
  })();
  return box;
}
