// The live terminal in a room (liveterm.py on the server, xterm.js to draw it). binsky 2027-01-01:
// each room holds its tasks, talk, code and a terminal, combined. On this computer the Shell
// mode is a real terminal: vim, htop, Ctrl-C and Tab all work, and it keeps running when the
// window closes. Another machine keeps the one-command shell. Uses app.js's el, api, q, $, me,
// places, sessions, cur and phone; colours come from the theme (app.css variables).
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

const LIVE = new Map();                 // session key -> { s, box, term, fit, id, at, out, busy, ended }
// On your computer through the window's helper once you switch it on (deploy/desktop/loyd-work),
// else on Loyd's own machine when changing things is on there.
const deskTerm = () => !!(me && me.desk && me.desk.terminal);
const liveOk = s => !!(s && me && !me.hosted && window.Terminal && (deskTerm() || (me.live && (places.get(s.place) || {}).kind === 'local')));
const isLive = s => liveOk(s) && s.mode === 'sh';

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
// A theme picked later repaints every open terminal.
new MutationObserver(() => { for (const L of LIVE.values()) L.term.options.theme = liveTheme(); })
  .observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme'] });

function liveBox(s) {
  let L = LIVE.get(s.key);
  if (L) return L;
  const box = el('div', { class: 'liveterm', hidden: true });
  const screen = el('div', { class: 'live-screen', role: 'region', 'aria-label': `Terminal for ${s.title}` });
  const bar = el('div', { class: 'live-bar' });
  box.append(bar, screen, liveKeys(s));
  $('screens').append(box);
  const term = new Terminal({
    cursorBlink: true, scrollback: 5000, fontSize: phone.matches ? 13 : 13.5, lineHeight: 1.15,
    fontFamily: getComputedStyle(document.documentElement).getPropertyValue('--mono').trim() || 'monospace',
    theme: liveTheme(), macOptionIsMeta: true, rightClickSelectsWord: true,
  });
  const fit = new FitAddon.FitAddon();
  term.loadAddon(fit);
  term.open(screen);
  L = { s, box, bar, term, fit, id: null, at: 0, out: '', busy: false, ended: false, ctrl: false };
  LIVE.set(s.key, L);
  term.onData(d => {
    if (L.replay) return;
    if (L.ctrl && d.length === 1) { d = String.fromCharCode(d.toUpperCase().charCodeAt(0) & 31); L.ctrl = false; drawKeys(L); }
    type(L, d);
  });
  term.onResize(({ cols, rows }) => { if (L.id) api('term/size', { id: L.id, cols, rows }).catch(() => {}); });
  new ResizeObserver(() => { if (!box.hidden) try { fit.fit(); } catch { /* not drawn yet */ } }).observe(screen);
  return L;
}

// Keys a phone's keyboard lacks. Ctrl waits for the next key.
const KEYS = [['Esc', '\x1b'], ['Tab', '\t'], ['Ctrl', null], ['↑', '\x1b[A'], ['↓', '\x1b[B'], ['←', '\x1b[D'], ['→', '\x1b[C'], ['|', '|'], ['~', '~'], ['/', '/']];
function liveKeys(s) {
  return el('div', { class: 'live-keys', 'aria-label': 'Extra keys' }, ...KEYS.map(([name, send]) => el('button', { type: 'button', 'data-k': name,
    'aria-pressed': send === null ? 'false' : null, onpointerdown: e => e.preventDefault(),   // the keyboard stays up
    onclick: () => { const L = LIVE.get(s.key); if (!L) return; if (send === null) { L.ctrl = !L.ctrl; drawKeys(L); } else type(L, send); L.term.focus(); } }, name)));
}
function drawKeys(L) { const c = L.box.querySelector('[data-k="Ctrl"]'); if (c) c.setAttribute('aria-pressed', String(L.ctrl)); }

function drawLiveBar(L) {
  const s = L.s, p = places.get(s.place) || {};
  L.bar.replaceChildren(
    el('span', { class: 'open-tag', title: 'A real shell on this computer: what you type runs at once' }, 'Live'),
    el('span', { class: 'meta' }, ` ${L.on === 'desk' ? 'your computer' : p.acts || p.name}${L.cwd ? ' · ' + L.cwd : ''}`),
    el('span', { class: 'grow' }),
    roomOf(s) && L.id && !L.ended ? el('button', { type: 'button', 'aria-pressed': String(!!L.shown),
      title: L.shown ? 'Everyone in the room watches it. Nobody else types.' : 'Let everyone in this project\u2019s room watch it. Nobody else types.',
      onclick: () => showInRoom(L) }, L.shown ? 'Shown in the room' : 'Show in the room') : null,
    L.ended ? el('button', { type: 'button', class: 'go', onclick: () => { L.term.reset(); startLive(L); } }, 'Start again')
      : el('button', { type: 'button', title: 'End this shell and whatever runs in it', onclick: () => endLive(s) }, 'End'));
}

// Where a project's terminal opens: its folder (from the code view), else where its shell was.
// On your computer it is one of your code folders; the helper starts in the first one.
async function liveFolder(s) {
  const desk = deskTerm();
  if (s.project) {
    try {
      const r = await api('code/folder' + q({ place: s.place, id: s.project }));
      if (r.folder && r.folder.on === (desk ? 'desk' : s.place)) return { on: desk ? 'desk' : '', cwd: r.folder.path };
    } catch { /* no folder kept */ }
  }
  return desk ? { on: 'desk', cwd: '' } : { on: '', cwd: s.cwd || '' };
}
async function startLive(L) {
  const s = L.s;
  if (L.busy) return;
  L.busy = true; L.ended = false; L.at = 0;
  try { L.fit.fit(); } catch { /* hidden */ }
  try {
    const where = await liveFolder(s);
    const r = await api('term/open', { place: s.place, on: where.on, tab: s.key, title: s.title, cwd: where.cwd, cols: L.term.cols, rows: L.term.rows });
    L.id = r.id; L.cwd = r.cwd; L.on = r.on; L.shown = !!r.room; L.replay = !r.new;       // a shell that ran before: its old output is only shown
    if (r.cols !== L.term.cols || r.rows !== L.term.rows) api('term/size', { id: r.id, cols: L.term.cols, rows: L.term.rows }).catch(() => {});
  } catch (x) {
    L.busy = false; L.ended = true;
    L.term.write(`\r\n\x1b[31m${x.message}\x1b[0m\r\n`);
    return drawLiveBar(L);
  }
  L.busy = false;
  drawLiveBar(L);
  pull(L, L.id);
}
async function pull(L, id) {
  let fails = 0;
  while (L.id === id && !s_gone(L)) {
    let r;
    try { r = await api('term' + q({ id, at: L.at })); fails = 0; } catch (x) {
      if (L.id !== id) return;
      if (/isn't open any more/.test(x.message)) { r = { data: '', done: true, code: null }; }
      else { if (++fails > 3) L.term.write('\r\n\x1b[33mCan\u2019t reach this computer. Still trying\u2026\x1b[0m\r\n'); await new Promise(w => setTimeout(w, Math.min(15000, 1000 * fails))); continue; }
    }
    if (L.id !== id) return;
    if (r.missed) L.term.write(`\r\n\x1b[2m[${r.missed} characters from before are no longer kept]\x1b[0m\r\n`);
    // Old output can hold a program's questions to the terminal (vim asks for its colours); the
    // answers would land in the shell as typing, so while it is replayed nothing is sent.
    if (r.data) { if (L.replay) { const last = r.data.length < 64000; L.term.write(r.data, () => { if (last) L.replay = false; }); } else L.term.write(r.data); }
    else L.replay = false;
    L.at = r.at ?? L.at;
    if (r.done) {
      L.id = null; L.ended = true;
      L.term.write(`\r\n\x1b[2m[the shell ended${r.code !== null && r.code !== undefined ? `, code ${r.code}` : ''}]\x1b[0m\r\n`);
      return drawLiveBar(L);
    }
  }
}
const s_gone = L => !!L.s.gone;

// What you type goes out in order, one request at a time, with keys pressed meanwhile joined.
async function type(L, d) {
  if (!L.id) { if (L.ended && (d === '\r' || d === ' ')) { L.term.reset(); startLive(L); } return; }
  L.out += d;
  if (L.sending) return;
  L.sending = true;
  while (L.out && L.id) {
    const data = L.out.slice(0, 8000); L.out = L.out.slice(data.length);
    try { await api('term/write', { id: L.id, data }); } catch (x) { L.term.write(`\r\n\x1b[31m${x.message}\x1b[0m\r\n`); L.out = ''; }
  }
  L.sending = false;
}

function endLive(s) {
  const L = LIVE.get(s.key);
  if (!L || !L.id) return;
  api('term/end', { id: L.id }).catch(() => {});
}
function dropLive(s) {                   // its tab closed: end the shell with it
  const L = LIVE.get(s.key);
  if (!L) return;
  endLive(s); L.id = null;
  L.term.dispose(); L.box.remove(); LIVE.delete(s.key);
}

// app.js's drawMode calls this: the live terminal shows in place of the lines, or goes away.
function drawLive() {
  const on = isLive(cur);
  document.body.classList.toggle('live-on', on);
  for (const [k, L] of LIVE) L.box.hidden = !(on && cur.key === k);
  if (!on) { if (cur) cur.screen.hidden = false; return; }
  cur.screen.hidden = true;
  const L = liveBox(cur);
  L.box.hidden = false;
  requestAnimationFrame(() => { try { L.fit.fit(); } catch { /* */ } if (!phone.matches || document.body.dataset.view === 'term') L.term.focus(); });
  drawLiveBar(L);
  if (!L.id && !L.ended && !L.busy) startLive(L);
}

// ── Terminals in a room: watching, and a sandbox for one friend ─────────────
// binsky 2027-01-01: friends watch; a friend types only in a sandbox the owner opens, with that
// project's folder and nothing else. People in the room reach these with their room sign-in
// (locked.js's api), so this works on a friend's browser with no window sign-in. locked.js's
// openRoom calls roomTerminals(section, board, owner) for every room it draws.
const roomOf = s => s && s.room && s.room.room && s.room.room.board;

async function showInRoom(L) {
  const board = roomOf(L.s);
  try {
    const r = await api('term/show', { id: L.id, board: L.shown ? null : board });
    L.shown = !!r.room;
  } catch (x) { L.term.write(`\r\n\x1b[31m${x.message}\x1b[0m\r\n`); }
  drawLiveBar(L);
}

function watchBox(board, t, done) {
  const box = el('div', { class: 'liveterm watching' });
  const screen = el('div', { class: 'live-screen', role: 'region', 'aria-label': t.yours ? 'Your sandbox' : 'A terminal you watch' });
  const bar = el('div', { class: 'live-bar' },
    el('span', { class: t.yours ? 'open-tag' : 'lock-tag' }, t.yours ? 'Your sandbox' : 'Watching'),
    el('span', { class: 'meta' }, t.yours ? ' only this project\u2019s folder, no network' : ' you see it as it types; you can\u2019t type here'),
    el('span', { class: 'grow' }), el('button', { type: 'button', onclick: () => { W.gone = true; term.dispose(); box.remove(); done(); } }, 'Close'));
  box.append(bar, screen);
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

// The owner's way in, said in one place: is the terminal there, is it on, and the one button that
// comes next. binsky 2027-01-02: "Not an option to enable terminal in rooms that I can see".
function roomTermState(mine, err, draw) {
  const of = mine.project, desk = mine.desk, on = !!(desk && desk.terminal);
  const say = (tag, cls, words, ...buttons) => el('div', { class: 'room-term-state' },
    el('p', {}, el('span', { class: cls }, tag), ' ', words), buttons.length ? el('p', { class: 'quick' }, ...buttons) : null);
  const flip = to => async () => {
    err.textContent = '';
    if (to && !confirm('Switch on a terminal on your computer? It runs as you, in your code folders, and only your own sign-in to this window can use it. Friends watch what you show, and type only in a sandbox you open for them.')) return;
    try { me.desk = { ...me.desk, ...await api('desk', { terminal: to }) }; } catch (x) { err.textContent = x.message; }
    if (typeof drawMode === 'function') drawMode();
    draw();
  };
  if (!desk) return say('Not connected', 'lock-tag', 'The terminal runs on your computer, through Loyd\u2019s helper there, and the helper isn\u2019t running. On that computer, open Loyd Window once. It stays connected after that.',
    el('button', { type: 'button', onclick: async () => { try { me = await api('me' + q({ ahead: -new Date().getTimezoneOffset() })); } catch { /* as it was */ } draw(); } }, 'Check again'));
  if (!of) return say('No terminal', 'lock-tag', 'This room isn\u2019t a project\u2019s room. A terminal opens in a project\u2019s folder, so make this the room of a project first (the project\u2019s page, then Sharing and resources).');
  if (!on) return say('Off', 'lock-tag', 'The terminal on your computer is off.', el('button', { type: 'button', class: 'go', onclick: flip(true) }, 'Turn it on'));
  return say('On', 'open-tag', `The terminal on your computer is on. Open it${mine.folder ? ` in ${mine.folder}` : ''}, then press Show in the room there and everyone here watches.`,
    el('button', { type: 'button', class: 'go', onclick: () => {
      document.querySelectorAll('dialog[open]').forEach(d => d.close());
      open(of.place, { id: Number(of.project) || of.project, name: of.name });
      cur.mode = 'sh'; drawMode(); drawStatus(); keep(); show('term');
    } }, 'Open the terminal'),
    el('button', { type: 'button', onclick: flip(false) }, 'Turn it off'));
}

async function roomTerminals(box, board, owner) {
  if (!window.Terminal || !window.locked) return;
  const open = new Map();                           // terminal id -> its watch box
  const viewer = el('div', { class: 'room-term-open' });
  const list = el('div', { class: 'room-term-list' });
  const err = el('p', { class: 'err', role: 'alert' });
  box.classList.add('room-terms');
  box.replaceChildren(list, viewer, err);
  const windowOwner = owner && typeof me !== 'undefined' && me && me.operator && !me.hosted;
  const draw = async () => {
    let shown = [], mine = null;
    try { shown = (await locked.api('GET', `boards/${board}/terminals`)).terminals || []; } catch { shown = []; }
    if (windowOwner) { try { mine = await api('term/room' + q({ board })); } catch { mine = null; } }
    // The helper came or went since the page loaded: the rest of the window (Code, the terminal) hears it too.
    if (mine && !!mine.desk !== !!me.desk) { try { me = await api('me' + q({ ahead: -new Date().getTimezoneOffset() })); } catch { /* as it was */ } }
    else if (mine && mine.desk && me.desk && mine.desk.terminal !== me.desk.terminal) me.desk = { ...me.desk, ...mine.desk };
    if (!box.isConnected) return false;
    const sandboxOf = t => {                        // the owner knows whose it is
      const m = mine && (mine.terminals || []).find(x => x.id === t.id);
      const p = m && (mine.people || []).find(x => x.id === m.sandbox);
      return p ? `${p.name}\u2019s sandbox` : 'A sandbox';
    };
    const rows = shown.map(t => el('li', {},
      el('button', { type: 'button', 'aria-pressed': String(open.has(t.id)), disabled: t.done && !open.has(t.id), onclick: () => {
        if (open.has(t.id)) { open.get(t.id).remove(); open.delete(t.id); return draw(); }
        const w = watchBox(board, t, () => { open.delete(t.id); draw(); });
        open.set(t.id, w); viewer.append(w); draw();
      } }, t.yours ? 'Your sandbox' : t.sandbox ? sandboxOf(t) : 'A live terminal'),
      el('span', { class: 'meta' }, t.done ? ' ended' : t.yours ? ' you can type in it' : ' watch it'),
      mine && (mine.terminals || []).some(m => m.id === t.id) ? el('button', { type: 'button', title: t.sandbox ? 'End the sandbox: they can\u2019t type any more' : 'Stop showing it here',
        onclick: async () => { err.textContent = ''; try { await api(t.sandbox ? 'term/end' : 'term/show', t.sandbox ? { id: t.id } : { id: t.id, board: null }); } catch (x) { err.textContent = x.message; } draw(); } },
        t.sandbox ? 'Take it back' : 'Stop showing') : null));
    const people = mine ? mine.people || [] : [];
    const pick = people.length ? el('select', { 'aria-label': 'Who the sandbox is for' }, ...people.map(p => el('option', { value: p.id }, p.name))) : null;
    const of = mine && mine.project, desk = mine && mine.desk, on = !!(desk && desk.terminal);
    const sandbox = windowOwner && on && of && pick ? el('p', {}, el('button', { type: 'button', onclick: async () => {
      err.textContent = '';
      if (!mine.folder) { err.textContent = `Pick ${of.name || 'this project'}\u2019s folder on your computer first: its Code tab, then Your computer, then Use this folder.`; return; }
      const who = people.find(p => String(p.id) === pick.value);
      if (!confirm(`Open a sandbox for ${who ? who.name : 'them'}? They can type in it. It holds only ${mine.folder}, with no network, no GPU and no other files. End it with Take it back.`)) return;
      try { await api('term/sandbox', { board, person: Number(pick.value), cols: 100, rows: 30, title: of.name || '' }); } catch (x) { err.textContent = x.message; }
      draw();
    } }, 'Open a sandbox for'), ' ', pick) : null;
    const state = windowOwner && mine ? roomTermState(mine, err, draw) : null;
    box.hidden = !rows.length && !windowOwner && !open.size;      // nothing to watch: say nothing
    list.replaceChildren(...[
      el('h3', {}, 'Terminals'),
      rows.length ? el('ul', {}, ...rows) : el('p', { class: 'locked-hint' }, windowOwner ? 'None shown here yet.' : 'None shown right now.'),
      state, sandbox,
      el('p', { class: 'locked-hint' }, 'A terminal shown here comes from its owner\u2019s Loyd as plain text over your connection to it. It isn\u2019t sealed like the talk.')].filter(Boolean));
    return true;
  };
  if (!await draw()) return;
  const tick = setInterval(async () => { if (!box.isConnected || !await draw()) clearInterval(tick); }, 10000);
}
globalThis.roomTerminals = roomTerminals;
