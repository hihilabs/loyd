// The Loyd window. Plain JavaScript, no build step. Everything from a project, a machine or
// Loyd goes on the page as text, never as HTML: a note on a far project must not run here.
'use strict';

// The logo, as on the app and the terminal menu: "loyd" drawn in strokes, l, y and d in the
// theme's pink (they glow while Loyd works), the o in its blue with an eye. The same shapes as
// the app icon (deploy/android/.../icon_fg.xml, gui/icon.svg).
const LOGO = {
  view: '14 33 80 44',
  letters: [['k1', 'M19,38 L19,62'], ['k3', 'M53,48 L60.1,61'], ['k3', 'M65,48 L56,72'],
    ['k4', 'M89,55 A7,7 0 1,1 75,55 A7,7 0 1,1 89,55'], ['k4', 'M89,38 L89,62']],
  ring: 'M29,55 A7,7 0 1,0 43,55 A7,7 0 1,0 29,55',
};
// Once, when the page first draws it: the letters write themselves in turn, then the eye opens.
function drawLogo(box) {
  const svg = (tag, a) => { const n = document.createElementNS('http://www.w3.org/2000/svg', tag);
    for (const k in a) n.setAttribute(k, a[k]); return n; };
  const mark = svg('svg', { viewBox: LOGO.view, role: 'img', 'aria-label': 'Loyd' });
  for (const [k, d] of LOGO.letters) mark.append(svg('path', { d, class: 'stroke ' + k, pathLength: 1 }));
  mark.append(svg('path', { d: LOGO.ring, class: 'stroke o k2', pathLength: 1 }),
    svg('circle', { cx: 36, cy: 55, r: 2.6, class: 'eye' }));
  box.replaceChildren(mark);
  box.classList.add('intro');
}
const $ = id => document.getElementById(id);
const phone = matchMedia('(max-width: 760px)');

function el(tag, props = {}, ...kids) {
  const n = document.createElement(tag);
  for (const [k, v] of Object.entries(props)) {
    if (k === 'class') n.className = v;
    else if (k.startsWith('on')) n.addEventListener(k.slice(2), v);
    else if (k in n && k !== 'list') n[k] = v;
    else n.setAttribute(k, v);
  }
  n.append(...kids.filter(k => k !== null && k !== undefined && k !== false));
  return n;
}

async function api(path, body) {
  let r;
  try {
    r = await fetch('/api/' + path, body === undefined ? {} : {
      method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Hihi': '1' }, body: JSON.stringify(body) });
  } catch { throw new Error("Can't reach Loyd on your computer."); }
  const data = await r.json().catch(() => ({}));
  if (r.status === 401 && path !== 'login') { showSignIn(); throw new Error('Signed out.'); }
  if (!r.ok) throw new Error(data.error || `Loyd answered ${r.status}.`);
  return data;
}
const q = o => '?' + new URLSearchParams(o);

// ── state ────────────────────────────────────────────────────────────────────
let me = null;
const places = new Map();       // id -> {id, name, kind, acts, state, projects, shell, glance, can, error}
const sessions = new Map();     // key -> a terminal: one per project, or per machine
let cur = null, showAll = false;
let unfolded = new Set(), seen = '';        // groups left open, and the last report read: kept on the computer
let work = null;                            // what Loyd is doing by himself in Hi Hi

// ── signing in ───────────────────────────────────────────────────────────────
function showSignIn(err = '') {
  $('app').hidden = true; $('signin').hidden = false;
  $('signin-err').textContent = err;
}
async function signIn(text) {
  const plain = text.trim();
  // A code is ten letters and numbers; anything else is taken as a token.
  const code = plain.replace(/[\s-]/g, '');
  await api('login', /^[A-Za-z0-9]{10}$/.test(code) ? { code } : { token: plain });
}
$('signin-form').addEventListener('submit', async e => {
  e.preventDefault();
  try { await signIn($('code').value); $('code').value = ''; await start(); }
  catch (x) { $('signin-err').textContent = x.message; }
});
$('signout').addEventListener('click', async () => { snapClear(); await api('logout', {}).catch(() => {}); location.replace('/'); });

// ── places and projects (left) ───────────────────────────────────────────────
async function loadPlace(p, quiet = false) {
  if (p.loading) return;
  p.loading = true;
  if (!quiet) { p.state = 'busy'; drawPlaces(); }
  const was = JSON.stringify([p.state, p.error, p.projects]), old = new Map((p.projects || []).map(x => [x.id, x]));
  try {
    Object.assign(p, await api('place' + q({ place: p.id })), { state: 'up', error: '' });
    // A project whose counts moved since the last look lights up for a moment.
    if (quiet) for (const x of p.projects) { const o = old.get(x.id); x.moved = !o || o.open !== x.open || o.blocked !== x.blocked || o.doing !== x.doing; }
  } catch (x) { p.state = 'down'; p.error = x.message; }
  p.loading = false; p.at = Date.now();
  if (places.get(p.id) !== p) return;
  const fresh = JSON.stringify([p.state, p.error, p.projects]) !== was;
  if (!quiet || fresh) drawPlaces();
  drawStatus();
  if (cur && cur.place === p.id && (!quiet || fresh)) { drawMode(); if (!cur.project) drawDetail(); }
}

// The window keeps itself up to date while you can see it: this computer often, places
// over the network less often. Nothing is asked for while it is hidden.
const EVERY = { local: 30e3, hive: 180e3, node: 120e3 };
function hum(back) {
  if (document.hidden || !me || $('app').hidden) return;
  for (const p of places.values()) if (p.at && Date.now() - p.at > EVERY[p.kind]) loadPlace(p, true);
  if (cur && cur.project && !cur.busy && cur.infoAt && Date.now() - cur.infoAt > EVERY[(places.get(cur.place) || {}).kind]) refreshProject(cur, true);
  if (work && work.here && Date.now() - work.at > EVERY.hive) loadWork();
  if (cur && cur.shared && Date.now() - cur.heardAt > (back === true ? 20e3 : EVERY.hive)) hear(cur);
  if (cur && cur.project && !cur.checking) drawSeen();             // "checked 2 min ago" keeps counting
}
setInterval(hum, 10e3);
document.addEventListener('visibilitychange', () => hum(true));

let keepTimer = 0;
function keep() {                       // tabs and open groups, saved a moment after the last change
  clearTimeout(keepTimer);
  keepTimer = setTimeout(() => api('prefs', { open: [...unfolded].slice(0, 200), seen,
    tabs: [...sessions.values()].slice(-20).map(s => ({ place: s.place, project: s.project, title: s.title, cwd: s.cwd, on: s === cur })) }).catch(() => {}), 600);
}

// Projects under their parent. Folded, a parent shows its children's numbers with its own.
function tree(all, shown) {
  const byId = new Map(all.map(x => [x.id, x])), want = new Set(shown.map(x => x.id)), kids = new Map(), roots = [];
  for (const x of shown) {
    let up = x.parent, hops = 0;
    while (up && !want.has(up) && byId.has(up) && hops++ < 9) up = byId.get(up).parent;     // a hidden parent is skipped over
    if (up && want.has(up) && up !== x.id) kids.set(up, [...(kids.get(up) || []), x]); else roots.push(x);
  }
  const sum = x => (kids.get(x.id) || []).reduce((n, k) => { const s = sum(k); return { open: n.open + s.open, blocked: n.blocked + s.blocked, n: n.n + s.n + 1 }; },
    { open: x.open, blocked: x.blocked, n: 0 });
  return { roots, kids, sum };
}

// ── where you are: a solo project, a private room or a shared room ────────────
// binsky 2027-01-02: "I have a hard time seeing what level I'm on. Suggested texture difference or
// slight color difference when in a private room vs shared room vs solo project". So each kind has
// a colour, a texture and plain words, in one strip that follows you from Tasks to Talk to Code and
// sits above the terminal, and a small mark in the list. A project has a room or it doesn't; a room
// that nobody else has joined is private. Only what is known is claimed: a project kept somewhere
// else (Hi Hi, a service, another Loyd) gets a plain strip that says where, not "only you".
const roomsKnown = new Map();           // "place/project" -> people in its room, from this Loyd
let roomsAsked = false;
const roomKey = (place, project) => `${place}/${project}`;
async function loadRooms() {
  try {
    const r = await api('rooms');
    roomsKnown.clear();
    for (const x of r.rooms) roomsKnown.set(roomKey(x.place, x.project), x.people);
    roomsAsked = true;
    drawPlaces(); drawLevel();
  } catch { /* someone with no rooms here: no marks */ }
}
// room: {people} when it has one, null when it has none, undefined when nobody has said yet.
function levelFor(p, project, room) {
  if (!p || !project) return null;
  if (p.shared) return { kind: 'shared', label: 'Shared project', words: 'The people on it in Hi Hi see what you add' };
  if (room && room.people > 1) return { kind: 'shared', label: 'Shared room', words: room.people === 2 ? 'You and 1 other person' : `You and ${room.people - 1} other people` };
  if (room) return { kind: 'own', label: 'Private room', words: 'Only you are in it' };
  if (p.kind !== 'local') return { kind: 'far', label: 'Project', words: `Kept in ${p.name}` };
  if (room === undefined) return null;
  return { kind: 'solo', label: 'Solo project', words: 'Only you and Loyd' };
}
function levelOf(s) {
  if (!s || !s.project) return null;
  const known = roomsKnown.get(roomKey(s.place, s.project));
  const room = s.room ? (s.room.room || (s.room.rooms ? null : undefined)) : known ? { people: known } : roomsAsked ? null : undefined;
  return levelFor(places.get(s.place), s.project, room);
}
// The list's mark follows what a project just said about its room.
function roomHeard(s) {
  const r = s.room;
  if (!r || !r.rooms) return;
  const k = roomKey(s.place, s.project), had = roomsKnown.get(k), now = r.room ? r.room.people : undefined;
  if (had === now) return;
  if (now) roomsKnown.set(k, now); else roomsKnown.delete(k);
  drawPlaces();
}
// An open room says how many are in it now (locked.js): the strips change, and nothing being typed is redrawn.
window.roomPeople = (board, people) => {
  for (const s of sessions.values()) {
    const room = s.room && s.room.room;
    if (!room || room.board !== board || room.people === people) continue;
    room.people = people; roomHeard(s);
    if (s !== cur) continue;
    drawLevel();
    const old = document.querySelector('#detail > .level'), now = levelStrip(levelOf(s));
    if (old && now) old.replaceWith(now);
  }
};
const levelStrip = lv => lv && el('p', { class: 'level ' + lv.kind }, el('b', {}, lv.label), el('span', {}, lv.words));
function drawLevel() {
  const lv = levelOf(cur), box = $('level');
  document.body.dataset.level = lv ? lv.kind : '';
  box.hidden = !lv;
  box.className = 'level slim' + (lv ? ' ' + lv.kind : '');
  box.replaceChildren(...(lv ? [el('b', {}, lv.label), el('span', {}, lv.words)] : []));
}

function drawPlaces() {
  const want = $('filter').value.trim().toLowerCase();
  const box = $('places'), top = box.scrollTop;
  box.replaceChildren(...[...places.values()].map(p => {
    const all = p.projects || [];
    const shown = all.filter(x => (showAll || want || x.status === 'active') &&
      (!want || (x.name + ' ' + x.client).toLowerCase().includes(want)));
    const here = cur && cur.place === p.id;
    return el('div', { class: 'place' },
      el('button', { type: 'button', class: 'place-head' + (here && !cur.project ? ' on' : ''), title: `${p.name}: what it has and Loyd there`,
        onclick: () => { open(p.id); show('detail'); } },
        el('span', { class: 'dot ' + p.state }), p.name,
        el('span', { class: 'n' }, p.state === 'busy' ? '…' : p.state === 'up' && all.length ? String(shown.length) : '')),
      p.state === 'down' && el('div', { class: 'place-msg' }, p.error + ' ',
        el('button', { type: 'button', onclick: () => loadPlace(p) }, 'Try again')),
      p.state === 'up' && !shown.length && el('div', { class: 'place-msg' },
        want ? 'No match here.' : all.length ? 'No active projects. All shows the rest.' :
          p.can && p.can.length ? 'No projects yet.' : 'Shares its tools, not its projects.'),
      p.kind === 'hive' && p.state !== 'down' && work && work.here && workRow(here),
      ...drawTree(p, all, shown, here, want));
  }));
  box.scrollTop = top;
}
function drawTree(p, all, shown, here, want) {
  const t = tree(all, shown), out = [];
  const add = (x, depth) => {
    const kids = t.kids.get(x.id) || [], key = `${p.id}/${x.id}`, isOpen = !!want || unfolded.has(key), n = isOpen ? x : t.sum(x);
    const known = roomsKnown.get(roomKey(p.id, x.id));
    const lv = levelFor(p, x.id, known ? { people: known } : roomsAsked ? null : undefined);
    const kind = lv && lv.kind !== 'far' ? lv.kind : '';       // a solo project stays plain: only rooms get a mark
    const mark = (kind === 'own' || kind === 'shared') && el('span', { class: 'mark ' + kind, role: 'img', 'aria-label': lv.label, title: `${lv.label}: ${lv.words}` });
    const b = el('button', { type: 'button', title: x.client ? `${x.name} (${x.client})` : x.name,
      class: 'proj' + (kind ? ' ' + kind : '') + (here && cur.project === x.id ? ' on' : '') + (x.status !== 'active' ? ' quiet' : '') + (x.moved ? ' moved' : ''),
      onclick: () => { open(p.id, x); show('detail'); } },
      el('span', { class: 'nm' }, x.name), mark,
      n.blocked > 0 && el('span', { class: 'ct blocked', title: `${n.blocked} blocked` }, '!' + n.blocked),
      n.open > 0 && el('span', { class: 'ct', title: `${n.open} open` }, String(n.open)));
    x.moved = false;                    // once is enough
    out.push(el('div', { class: `branch d${Math.min(depth, 4)}` },
      kids.length ? el('button', { type: 'button', class: 'fold', 'aria-expanded': String(isOpen), disabled: !!want,
        'aria-label': `${isOpen ? 'Fold' : 'Unfold'} ${x.name}, ${kids.length} inside`,
        onclick: () => { if (unfolded.has(key)) unfolded.delete(key); else unfolded.add(key); keep(); drawPlaces(); } }, isOpen ? '▾' : '▸')
        : el('span', { class: 'fold' }), b));
    if (isOpen) kids.forEach(k => add(k, depth + 1));
  };
  t.roots.forEach(x => add(x, 0));
  return out;
}

// ── Loyd at work, by himself, in Hi Hi ───────────────────────────────────────
const ago = iso => {
  const m = Math.round((Date.now() - new Date(iso)) / 60000);
  return !iso || isNaN(m) ? '' : m < 1 ? 'just now' : m < 60 ? `${m} min ago` : m < 2880 ? `${Math.round(m / 60)} h ago` : `${Math.round(m / 1440)} days ago`;
};
const reportNew = () => !!(work && work.report && work.report.ready && seen !== work.report.day);
async function loadWork() {
  try { work = { ...await api('loyd'), at: Date.now() }; } catch { if (work) work.at = Date.now(); return; }
  drawPlaces(); drawStatus();
  if (cur && cur.work) drawDetail();
  if (reportNew() && !loadWork.told) {
    loadWork.told = true;
    row(cur, 'news', el('b', {}, 'Loyd\'s picker report is ready.'), ' ', el('button', { type: 'button', onclick: openWork }, 'Read it'));
  }
}
function openWork() {
  const p = [...places.values()].find(x => x.kind === 'hive');
  if (!p) return;
  open(p.id); cur.work = true; drawPlaces(); drawDetail(); show('detail');
}
function workRow(here) {
  const n = work.waiting_on_a_person ? work.waiting_on_a_person.calls : 0;
  return el('div', { class: 'branch d0' }, el('span', { class: 'fold' }),
    el('button', { type: 'button', class: 'proj work' + (here && !cur.project && cur.work ? ' on' : ''), title: 'What Loyd is doing by himself', onclick: openWork },
      el('span', { class: 'nm' }, (work.now ? '● ' : '') + 'Loyd at work'),
      reportNew() && el('span', { class: 'ct news' }, 'report'), n > 0 && el('span', { class: 'ct blocked', title: `${n} wait for a person` }, '?' + n)));
}
function drawWork(box) {
  const w = work, link = (url, text) => url && /^https:\/\//.test(url) ? el('a', { href: url, target: '_blank', rel: 'noopener noreferrer' }, text) : text;
  if (w.error) return box.replaceChildren(el('h2', {}, 'Loyd at work'), el('p', { class: 'desc' }, 'Hi Hi can\'t say yet what Loyd is doing. It may need its next update.'), el('p', { class: 'meta' }, w.error));
  const acted = r => (r.lines || []).find(l => /^the run acted on/.test(l));
  const item = r => el('div', { class: 'card' }, el('p', {}, r.mode === 'shadow' && r.kind === 'item' ? (acted(r) || '').replace('the run acted on:', 'Loyd acted on') : r.label),
    r.mode === 'shadow' && r.kind === 'item' && el('p', { class: 'meta' }, `Code would have picked ${r.label}`),
    r.mode !== 'shadow' && r.reason && el('p', { class: 'meta' }, r.reason), el('p', { class: 'meta' }, `${r.mode === 'shadow' ? '' : r.result_label + ' · '}${ago(r.finished || r.since)}`));
  const report = w.report && el('details', { class: 'card report', open: reportNew() }, el('summary', {}, w.report.ready ? 'Picker report' : 'Picker report (still gathering)'),
    el('pre', {}, (w.report.lines || []).join('\n')), reportNew() && el('button', { type: 'button', class: 'go', onclick: () => { seen = w.report.day; keep(); drawPlaces(); drawDetail(); } }, 'Got it'));
  box.replaceChildren(...[el('h2', {}, 'Loyd at work'),
    el('p', { class: 'meta' }, { shadow: 'Shadow mode: Loyd still chooses for himself, and code notes what it would have picked.', on: 'Code picks his next task.', off: 'The picker is off.' }[w.mode] || ''),
    reportNew() && report,
    el('h3', {}, 'Now'), w.now ? item(w.now) : el('p', { class: 'meta' }, `Resting.${w.last ? ' Last run ' + ago(w.last.finished) + '.' : ''}`),
    el('h3', {}, 'Needs you'), ...(w.calls || []).map(c => el('div', { class: 'card' }, el('p', {}, c.question), el('p', { class: 'meta' }, `${c.project} · ${c.who} · ${ago(c.since)}`))),
    (w.calls || []).length ? el('p', {}, link(w.today_url, 'Answer them on Today')) : el('p', { class: 'meta' }, 'Nothing.'),
    el('h3', {}, 'Next'), ...(w.next || []).map(n => el('div', { class: 'card' }, el('p', {}, link(n.url, `#${n.task_id}`), ` ${n.title}`), el('p', { class: 'meta' }, `${n.project} · ${n.why}`))),
    !(w.next || []).length && el('p', { class: 'meta' }, 'Nothing he can pick.'),
    w.parked > 0 && el('p', { class: 'meta' }, `${w.parked} more wait on a person or are in the code lane.`),
    el('h3', {}, 'Last 24 hours'), ...(w.recent || []).map(item), !(w.recent || []).length && el('p', { class: 'meta' }, 'Nothing yet.'),
    (w.idle || []).length > 0 && el('h3', {}, 'Found while idle'), ...(w.idle || []).map(i => el('details', { class: 'card' }, el('summary', {}, `${i.job}: ${i.found}`),
      el('p', { class: 'meta' }, ago(i.at)), ...i.lines.map(l => el('p', {}, l)))),
    !reportNew() && el('h3', {}, 'Report'), !reportNew() && report].filter(Boolean));
}

$('filter').addEventListener('input', drawPlaces);
$('show-all').addEventListener('click', () => {
  showAll = !showAll; $('show-all').setAttribute('aria-pressed', showAll); drawPlaces();
});

// ── terminals (middle) ───────────────────────────────────────────────────────
function open(placeId, project = null, later = false) {
  const key = placeId + '/' + (project ? project.id : '');
  let s = sessions.get(key);
  const p = places.get(placeId);
  if (!s) {
    s = { key, place: placeId, project: project && project.id, title: project ? project.name : p.name, mode: 'loyd',
      cwd: (project && project.cwd) || '', past: [], at: 0, draft: '', chat: null, turns: [], keys: new Set(), info: null,
      screen: el('div', { class: 'screen', tabIndex: 0, role: 'log' }) };
    sessions.set(key, s);
    if (project) { const k = snapGet(s); if (k) { s.info = k.info; s.room = k.room; s.seenAt = k.at; } }
    $('screens').append(s.screen);
    welcome(s, p);
    recall(s);
  }
  s.work = false;
  if (cur && cur !== s) cur.draft = $('input').value;
  cur = s;
  $('input').value = s.draft;
  for (const o of sessions.values()) o.screen.hidden = o !== s;
  drawPlaces(); drawTabs(); drawMode(); drawStatus(); grow(); keep();
  if (later) return;                    // a tab put back at the start: it loads when you look at it
  if (s.shared && Date.now() - s.heardAt > 60e3) hear(s);
  if (s.project) refreshProject(s); else drawDetail();
  if (!phone.matches) $('input').focus();
  s.screen.scrollTop = s.screen.scrollHeight;
}

function welcome(s, p) {
  if (s.project) {                      // a project opens on its front page, filled in once it loads
    s.front = row(s, 'front', el('p', { class: 'meta' }, `Opening ${s.title}…`));
    return;
  }
  const about = s.project ? `Loyd has read what is written down about ${s.title}.` :
    p.shared ? 'A project shared with you in Hi Hi. What you add here, the people on it can see.' :
    p.service ? serviceAbout(p) :
    p.kind === 'node' ? `Loyd can look around ${p.name}. Commands that change it are yours to run.` :
      p.kind === 'hive' ? 'Your Hi Hi projects. Pick one, or ask across all of them.' :
        me.hosted ? 'Loyd keeps your projects, tasks and notes here.' : `Loyd works here with ${me.model}, on this machine only.`;
  row(s, 'note', about + '\nType to ask him. Type / for commands.');
}

// What was said here before. The last few open, the rest folded away. In a Hi Hi project it is
// the same thread the phone shows (shared); anywhere else it is this computer's own.
const elsewhere = (s, t) => s.shared && t.in !== 'window';
const drawTurn = (s, t, old = ' old') => [t.q && el('div', { class: 'row you' + old }, el('span', { class: 'p' }, '> '), t.q),
  el('div', { class: 'row ans' + old }, (t.by !== 'Loyd' || elsewhere(s, t)) && el('p', { class: 'meta' }, elsewhere(s, t) ? `${t.by} in Hi Hi` : t.by),
    ...(t.a ? prose(t.a) : [el('p', { class: 'meta' }, '(no answer)')]))].filter(Boolean);
async function recall(s) {
  if (!me.keeps) return;
  let r;
  s.heardAt = Date.now();
  try { r = await api('chats' + q({ place: s.place, project: s.project ?? '' })); } catch { return; }
  const turns = r.turns;
  heard(s, r);
  if (!turns.length || s.turns.length) return;
  const top = s.screen.firstElementChild, put = n => { if (top) top.after(n); else s.screen.prepend(n); };
  const early = turns.slice(0, -3), late = turns.slice(-3), last = `Last spoke ${ago(turns[turns.length - 1].at * 1000)}.`;
  put(el('div', { class: 'recall' }, early.length > 0 && el('details', { class: 'row note' }, el('summary', {}, `${early.length} earlier`), ...early.flatMap(t => drawTurn(s, t))),
    ...late.flatMap(t => drawTurn(s, t)), el('div', { class: 'row note' }, r.shared ? `${last} Shared with your phone. /clear starts fresh on both.` :
      r.shared === false ? `${last} Hi Hi isn't answering, so this is only what was said on this computer.` : `${last} /clear starts fresh.`)));
  s.turns = turns.slice(-4); s.lastQ = turns[turns.length - 1].q;
  s.past = [...turns.map(t => t.q).filter(Boolean), ...s.past]; s.at = s.past.length;
  s.screen.scrollTop = s.screen.scrollHeight;
}

function heard(s, r) {
  if (r.shared === undefined) return;
  s.shared = true;                      // even while Hi Hi is away: it is asked again later
  if (!r.shared) return;
  s.thread = r.thread; s.lastN = Math.max(s.lastN || 0, ...r.turns.map(t => t.n));
}

// Said on the phone since: put under what is here. Your own words from this window are known by key.
async function hear(s) {
  if (s.busy || s.hearing) return;
  s.hearing = true; s.heardAt = Date.now();
  let r;
  try { r = await api('chats' + q({ place: s.place, project: s.project ?? '' })); } catch { return; } finally { s.hearing = false; }
  if (!r.shared || s.gone) return;
  if (s.busy) { s.heardAt = 0; return; }                     // you asked meanwhile: look again after
  const moved = s.thread && r.thread && r.thread !== s.thread;
  const fresh = r.turns.filter(t => t.n > (s.lastN || 0) && !s.keys.has(t.key) && t.a);
  const waiting = r.turns.some(t => t.n > (s.lastN || 0) && !t.a);
  if (moved) { row(s, 'note', 'A new thread was started on your phone or in Hi Hi. Going on from there.'); s.turns = r.turns.filter(t => t.a).slice(-4); }
  heard(s, waiting ? { ...r, turns: r.turns.filter(t => t.a) } : r);     // Hi Hi is still answering that one
  if (!fresh.length) return;
  const low = s.screen.scrollHeight - s.screen.scrollTop - s.screen.clientHeight < 60;
  for (const t of fresh) s.screen.append(...drawTurn(s, t, ''));
  if (!moved) s.turns.push(...fresh);
  if (low) s.screen.scrollTop = s.screen.scrollHeight;
}

function closeTab(s) {
  if (s.chat) api('stop', { chat: s.chat }).catch(() => {});
  if (s.job) api('job/stop', { id: s.job }).catch(() => {});
  if (typeof dropLive === 'function') dropLive(s);
  s.gone = true;
  s.screen.remove(); sessions.delete(s.key);
  if (cur === s) {
    cur = null; $('input').value = '';
    const next = [...sessions.values()].pop();
    if (next) { open(next.place, next.project ? { id: next.project, name: next.title } : null); }
    else open('local');
  } else drawTabs();
  keep();
}

function drawTabs() {
  $('tabs').replaceChildren(...[...sessions.values()].map(s => {
    const t = el('div', { class: 'tab' + (s === cur ? ' sel' : '') + (s.busy ? ' working' : '') },
      el('button', { type: 'button', role: 'tab', 'aria-selected': String(s === cur), title: `${s.title} in ${(places.get(s.place) || {}).name || ''}`,
        onclick: () => open(s.place, s.project ? { id: s.project, name: s.title } : null) }, s.title),
      el('button', { type: 'button', class: 'x', 'aria-label': `Close ${s.title}`, onclick: () => closeTab(s) }, '×'));
    if (s === cur) requestAnimationFrame(() => t.scrollIntoView({ block: 'nearest', inline: 'nearest' }));
    return t;
  }));
  document.body.classList.toggle('busy', [...sessions.values()].some(s => s.busy));
  $('phonebar-where').textContent = cur ? cur.title : '';
  drawLevel();
}

function drawMode() {
  if (!cur) return;
  const p = places.get(cur.place) || {};
  if (cur.mode === 'sh' && p.state === 'up' && !p.shell) cur.mode = 'loyd';
  const live = typeof liveOk === 'function' && liveOk(cur);
  $('mode').textContent = cur.mode === 'sh' ? (live ? 'Terminal $' : 'Shell $') : 'Loyd >';
  $('mode').title = live ? 'Switch between Loyd and the live terminal' : 'Switch between Loyd and the shell';
  $('mode').className = cur.mode;
  $('mode').disabled = p.state === 'up' && !p.shell;
  $('input').placeholder = cur.mode === 'sh' ? `A command for ${p.acts || p.name}` : cur.focus ? `Ask about ${cur.focus.title}` :
    cur.project ? `Ask about ${cur.title}` : 'Ask Loyd';
  $('send').textContent = cur.busy ? 'Stop' : 'Send';
  drawFocus();
  if (typeof drawLive === 'function') drawLive();
}

// The task Loyd was brought in on: what is asked here is about it until it is let go.
function drawFocus() {
  const f = cur && cur.focus, bar = $('focus');
  bar.hidden = !f;
  if (!f) return bar.replaceChildren();
  const t = cur.info && cur.info.tasks.find(x => x.id === f.id);
  bar.replaceChildren(el('span', { class: 'meta' }, 'Loyd is on '), el('button', { type: 'button', class: 'linkish', title: 'Open the task',
    onclick: () => openTask(cur, t || { id: f.id, title: f.title, status: f.status || 'todo' }) }, f.title),
    el('button', { type: 'button', class: 'x', 'aria-label': 'Let go of this task', title: 'Back to the whole project',
      onclick: () => { cur.focus = null; drawMode(); row(cur, 'note', `Back to all of ${cur.title}.`); } }, '×'));
}
function setFocus(s, t) {
  const was = s.focus && s.focus.id;
  s.focus = { id: t.id, title: t.title, status: t.status, keeps: !!t.keeps };
  if (s === cur) drawMode();
  if (was !== t.id) row(s, 'note', `Loyd is on task #${t.id}, ${t.title}. He has read its notes, and what you ask now is about it. The × by its name lets go.`);
}
$('mode').addEventListener('click', () => { cur.mode = cur.mode === 'sh' ? 'loyd' : 'sh'; drawMode(); drawStatus(); if (!isLive(cur)) $('input').focus(); });

function drawStatus() {
  if (!cur) return;
  const p = places.get(cur.place) || {};
  $('st-where').textContent = p.name + (cur.project ? ' / ' + cur.title : '');
  $('st-cwd').textContent = cur.mode === 'sh' ? `${p.acts}:${cur.cwd || '~'}` : '';
  $('st-model').textContent = me.hosted ? `${me.model} · your own private copy` : `${me.model}${me.gpu ? ' on ' + me.gpu : ''} · ${me.operator ? (me.changes ? 'can change this machine, asks first' : 'looks only on this machine') : 'signed in read-only'}`;
}

function row(s, cls, ...kids) {
  const sc = s.screen, low = sc.scrollHeight - sc.scrollTop - sc.clientHeight < 60;
  const n = el('div', { class: 'row ' + cls }, ...kids);
  if (s.waitRow && s.waitRow.isConnected && cls !== 'wait') sc.insertBefore(n, s.waitRow); else sc.append(n);
  while (sc.childElementCount > 1500) sc.firstElementChild.remove();
  if (low || cls.startsWith('you')) sc.scrollTop = sc.scrollHeight;
  return n;
}
const clean = t => String(t).replace(/\x1b\[[0-9;?]*[ -/]*[@-~]/g, '').replace(/\r(?!\n)/g, '\n');
const refused = t => /^(ERROR|DENIED|REFUSED|THROTTLED)/.test(t);
function out(s, text) { const t = clean(text); return row(s, refused(t) ? 'bad' : 'out', ...(refused(t) ? [t] : paint(t))); }

// Output that reads at a glance: names, arguments, keys, numbers, tags and trouble each get
// their own colour (the theme decides which). Words only: nothing is changed, only coloured.
const tint = (c, t) => el('span', { class: c }, t);
const BIG = 120000;                                    // past this, plain text: colouring would stall the page
function paint(text) {
  if (text.length > BIG) return [text];
  const j = text.trim();
  if (/^[[{]/.test(j)) try { return paintJSON(JSON.stringify(JSON.parse(j), null, 2)); } catch { /* not data after all */ }
  const kids = [];
  text.split('\n').forEach((line, i) => { if (i) kids.push('\n'); kids.push(...paintLine(line)); });
  return kids;
}
function paintJSON(t) {
  const kids = []; let at = 0;
  for (const m of t.matchAll(/("(?:\\.|[^"\\])*")(\s*:)?|\b(true|false|null)\b|-?\b\d+(?:\.\d+)?(?:[eE][+-]?\d+)?\b/g)) {
    if (m.index > at) kids.push(t.slice(at, m.index));
    kids.push(m[2] !== undefined ? tint('c-key', m[1]) : m[1] ? tint('c-str', m[1]) : tint(m[3] ? 'c-lit' : 'c-num', m[0]));
    if (m[2]) kids.push(m[2]);
    at = m.index + m[0].length;
  }
  if (at < t.length) kids.push(t.slice(at));
  return kids;
}
function paintLine(line) {
  if (!line.trim()) return [line];
  if (/^\s*(error|fatal|failed|traceback|denied|refused|cannot|can't|no such)\b|\b(error|exception):/i.test(line)) return [tint('c-bad', line)];
  if (/^\s*(warn(ing)?|note|hint)\b/i.test(line)) return [tint('c-warn', line)];
  if (/^\s*([A-Z][A-Z0-9_%-]*(\s{1,}|$)){2,}$/.test(line)) return [tint('c-head', line)];     // a table's header, NAME  STATUS
  const kv = line.match(/^(\s*)([A-Za-z][\w .\/()-]{0,38}?)(:\s+|=)(\S.*)$/);
  if (kv && !/^\s*https?$/.test(kv[2])) return [kv[1], tint('c-key', kv[2]), kv[3], ...paintBits(kv[4])];
  return paintBits(line);
}
function paintBits(t) {
  const kids = []; let at = 0;
  const re = /(\[[^\]\n]{1,30}\])|(https?:\/\/\S+)|\b(ok|up|running|healthy|active|done|yes|true)\b|\b(down|exited|stopped|blocked|no|false|unhealthy)\b|((?<![\w.])-?\d+(?:[.,:]\d+)*(?:\s?(?:%|[KMGTP]i?B|[KMGT]|B|ms|s|h|d|°C|W|MHz|GHz))?)(?![\w-])/gi;
  for (const m of t.matchAll(re)) {
    if (m.index > at) kids.push(t.slice(at, m.index));
    kids.push(tint(m[1] ? 'c-tag' : m[2] ? 'c-link' : m[3] ? 'c-ok' : m[4] ? 'c-off' : 'c-num', m[0]));
    at = m.index + m[0].length;
  }
  if (at < t.length) kids.push(t.slice(at));
  return kids;
}

// Loyd's answers: code blocks, bullets, bold and `code`. Nothing else is needed.
function inline(text) {
  return text.split(/(`[^`\n]+`|\*\*[^*\n]+\*\*)/).map(t =>
    /^`.+`$/.test(t) ? el('code', {}, t.slice(1, -1)) : /^\*\*.+\*\*$/.test(t) ? el('b', {}, t.slice(2, -2)) : t);
}
// Every other paragraph or list is marked "alt": the theme gives it the second reading shade.
function prose(text) {
  const kids = [];
  const shade = () => (kids.filter(k => k.tagName !== 'PRE').length % 2 ? { class: 'alt' } : {});
  text.split(/```[^\n]*\n?/).forEach((part, i) => {
    if (i % 2) { kids.push(el('pre', {}, part.replace(/\n$/, ''))); return; }
    for (const block of part.split(/\n{2,}/)) {
      const lines = block.split('\n').filter(l => l.trim());
      if (!lines.length) continue;
      if (lines.every(l => /^\s*[-*] /.test(l))) kids.push(el('ul', shade(), ...lines.map(l => el('li', {}, ...inline(l.replace(/^\s*[-*] /, ''))))));
      else kids.push(el('p', shade(), ...inline(lines.join('\n').replace(/^#+ /gm, ''))));
    }
  });
  return kids;
}

function busy(s, on, label = '') {
  s.busy = on;
  clearInterval(s.timer);
  if (s.waitRow) { s.waitRow.remove(); s.waitRow = null; }
  if (on) {
    const t0 = Date.now(), txt = el('span', {}, label);
    s.waitRow = row(s, 'wait', txt);
    s.timer = setInterval(() => { txt.textContent = `${label} ${Math.round((Date.now() - t0) / 1000)} s`; }, 1000);
    s.screen.scrollTop = s.screen.scrollHeight;
  }
  drawTabs(); if (s === cur) drawMode();
}

// A change is always shown first, exactly as it will run.
function askFirst(s, c, title) {
  return new Promise(done => {
    const n = row(s, 'ask', el('b', {}, title || `This changes ${c.where}. Run it?`), el('pre', {}, c.what),
      el('div', { class: 'btns' },
        el('button', { type: 'button', class: 'go', onclick: () => end(true) }, 'Run it'),
        el('button', { type: 'button', onclick: () => end(false) }, "Don't run")));
    const end = ok => { n.querySelector('.btns').replaceWith(el('span', { class: 'meta' }, ok ? 'You said yes.' : 'Not run.')); done(ok); };
    s.screen.scrollTop = s.screen.scrollHeight;
    s.dropAsk = () => n.querySelector('.btns') && end(false);
  });
}

async function runShell(s, command) {
  busy(s, true, 'Running');
  const tab = s.key;
  try {
    let r = await api('shell', { place: s.place, command, cwd: s.cwd, tab });
    if (r.confirm) {
      busy(s, false);
      if (!await askFirst(s, r.confirm)) return;
      busy(s, true, 'Running');
      r = await api('shell', { place: s.place, command, cwd: s.cwd, tab, confirmed: true });
    }
    if (r.job) return await follow(s, r.job);
    if (r.cwd) { s.cwd = r.cwd; drawStatus(); keep(); }
    busy(s, false);
    if (r.text) out(s, r.text); else if (r.cwd) row(s, 'note', r.cwd);
  } catch (x) { busy(s, false); row(s, 'bad', x.message); }
}

// A command that takes a while: its output arrives as it is written, and Stop ends it. It
// keeps going if the window closes; opening the window again picks it back up.
async function follow(s, id) {
  s.job = id;
  if (!s.busy) busy(s, true, 'Running');
  const n = row(s, 'out live'), text = document.createTextNode(''); n.append(text);
  let at = 0, last = null, fails = 0;
  while (!s.gone) {
    try { last = await api('job' + q({ id, at })); fails = 0; } catch (x) {
      if (++fails > 5 || /isn't running any more/.test(x.message)) { row(s, 'bad', x.message); break; }
      await new Promise(r => setTimeout(r, 2000)); continue;
    }
    if (last.text) {
      const low = s.screen.scrollHeight - s.screen.scrollTop - s.screen.clientHeight < 60;
      // A lone \r redraws the line (progress bars): keep only what it was redrawn to.
      let all = text.data + last.text.replace(/\x1b\[[0-9;?]*[ -/]*[@-~]/g, '').replace(/\r\n/g, '\n');
      const cut = all.lastIndexOf('\n', text.data.length - 1) + 1;
      all = all.slice(0, cut) + all.slice(cut).replace(/[^\n]*\r(?=[^\n])/g, '');
      text.data = all.length > 400000 ? all.slice(-300000) : all;
      if (low) s.screen.scrollTop = s.screen.scrollHeight;
    }
    at = last.at;
    if (last.done) break;
  }
  s.job = null; busy(s, false);
  if (text.data && text.data.length <= BIG) n.replaceChildren(...paint(text.data));     // coloured once it is all there
  if (last && last.done) {
    if (!text.data) n.remove();
    if (last.stopped) row(s, 'note', 'Stopped.'); else if (last.code) row(s, 'bad', `Ended with code ${last.code} after ${last.for} s.`);
    else row(s, 'note', `Done in ${last.for} s.`);
  }
}

async function runTool(s, name, args) {
  busy(s, true, name);
  try {
    let r = await api('tool', { place: s.place, name, args });
    if (r.confirm) {
      busy(s, false);
      if (!await askFirst(s, r.confirm)) return null;
      busy(s, true, name);
      r = await api('tool', { place: s.place, name, args, confirmed: true });
    }
    busy(s, false);
    return r.text;
  } catch (x) { busy(s, false); row(s, 'bad', x.message); return null; }
}

// Loyd by default; `who` is a stand-in from me.helpers, asked for by hand when he fumbles.
async function askLoyd(s, text, who = null) {
  let by = who ? who.name : 'Loyd';
  busy(s, true, `${by} is thinking`);
  let answer = null, stopped = false;
  const steps = [];
  if (!who) s.lastQ = text;
  s.abort = new AbortController();
  try {
    const r = await fetch('/api/chat', { method: 'POST', signal: s.abort.signal, headers: { 'Content-Type': 'application/json', 'X-Hihi': '1' },
      body: JSON.stringify({ place: s.place, project: s.project, task: s.focus ? s.focus.id : undefined, text, who: who && who.id, history: s.turns.slice(-4), thread: s.thread }) });
    if (r.status === 401) { showSignIn(); return; }
    if (!r.ok) throw new Error((await r.json().catch(() => ({}))).error || `Loyd answered ${r.status}.`);
    const rd = r.body.pipeThrough(new TextDecoderStream()).getReader();
    let buf = '', tool = null, live = null, said = '', due = 0;
    // The answer as it is written. If it turns out to lead into a tool, it goes again.
    const paint = () => { due = 0; if (!live) return;
      const low = s.screen.scrollHeight - s.screen.scrollTop - s.screen.clientHeight < 60;
      live.replaceChildren(...prose(said)); if (low) s.screen.scrollTop = s.screen.scrollHeight; };
    const drop = () => { if (live) live.remove(); live = null; said = ''; };
    for (;;) {
      const { value, done } = await rd.read();
      if (done) break;
      buf += value;
      const lines = buf.split('\n'); buf = lines.pop();
      for (const l of lines) {
        const ev = JSON.parse(l);
        if (ev.kind === 'start') { s.chat = ev.chat; s.keys.add(ev.chat); }
        else if (ev.kind === 'delta') {
          said += ev.text; live ??= row(s, 'ans live');
          due ||= setTimeout(paint, 60);
        } else if (ev.kind === 'tool') {
          drop();
          const args = Object.entries(ev.args || {}).map(([k, v]) => k === 'command' ? v : `${k}=${typeof v === 'string' ? v : JSON.stringify(v)}`).join(' ');
          tool = el('details', {}, el('summary', {}, `${ev.name} ${args}`.trim()));
          row(s, 'step', tool);
        } else if (ev.kind === 'result') { steps.push(clean(ev.text).slice(0, 1500)); if (tool) tool.append(el('pre', {}, clean(ev.text))); }
        else if (ev.kind === 'confirm') {
          askFirst(s, ev, `Loyd wants to do this in ${ev.where}. Allow it?`).then(ok => api('answer', { chat: ev.chat, id: ev.id, ok }))
            .catch(x => row(s, 'bad', x.message));
        } else if (ev.kind === 'answer') { drop(); answer = ev.text; by = ev.by || by; row(s, 'ans', (who || ev.by) && el('p', { class: 'meta' }, by), ...prose(ev.text)); }
        else if (ev.kind === 'note') row(s, 'note', ev.text);
        else if (ev.kind === 'error') { drop(); row(s, 'bad', ev.text); }
      }
    }
    if (answer && inApp) location.href = 'myhihi://sync';
  } catch (x) { stopped = x.name === 'AbortError'; row(s, x.name === 'AbortError' ? 'note' : 'bad', x.name === 'AbortError' ? 'Stopped.' : x.message || 'The connection dropped.'); }
  if (s.dropAsk) s.dropAsk();
  for (const n of s.screen.querySelectorAll('.ans.live')) n.classList.remove('live');    // stopped half way: keep what was said
  s.chat = null; busy(s, false);
  // A failed try is kept too: it is what a stand-in most needs to see.
  s.turns.push({ q: text, a: answer || '', by, steps: steps.slice(-4) });
  if (!stopped) offerHelp(s, text, who, !answer);
  if (answer && s.focus && s.focus.keeps) keepOnTask(s, s.focus, answer, by);
  if (s.project) refreshProject(s);
}

// An answer worth keeping goes on the task as a note, one tap, so the next look at the task has it.
function keepOnTask(s, f, answer, by) {
  const b = el('button', { type: 'button', onclick: async () => {
    b.disabled = true;
    const r = await runTool(s, 'create_project_note', { project_id: s.project, task_id: f.id, text: answer.slice(0, 20000), author: by });
    if (r === null || refused(r) || /"error"/.test(r)) { b.disabled = false; if (r) row(s, 'bad', r); return; }
    b.replaceWith(el('span', { class: 'meta' }, `Kept on ${f.title}.`));
    refreshProject(s, true);
  } }, 'Keep this on the task');
  row(s, 'handover', b);
}

function offerHelp(s, text, asked, failed) {
  const others = (me.helpers || []).filter(h => !asked || h.id !== asked.id);
  if (!others.length || (asked && !failed)) return;
  for (const old of s.screen.querySelectorAll('.row.handover')) old.remove();
  row(s, 'handover' + (failed ? ' failed' : ''), el('span', { class: 'meta' }, failed ? `${asked ? asked.name : 'Loyd'} fumbled that. Hand it to` : 'Not good enough? Ask'),
    ...others.map(h => el('button', { type: 'button', title: h.about,
      onclick: e => { if (s.busy) return; e.target.closest('.row').remove(); askLoyd(s, text, h); } }, h.name)));
}

function standIn(id, question) {
  const s = cur, h = (me.helpers || []).find(x => x.id === id);
  if (!h) {
    const name = { claude: 'Claude', three: 'Try 3 ways' }[id] || 'OpenCode';
    // They run on the computer Loyd lives on, so the phone gets them only from a Loyd on your own computer.
    return row(s, 'bad', me.hosted
      ? `${name} isn't part of this hosted copy: it runs only on a Loyd on your own computer. Point this app at that Loyd to use it from here.`
      : !me.operator ? `${name} is for whoever owns this Loyd. You are signed in read-only.`
      : `${name} isn't set up on the computer this Loyd runs on. Open Loyd Window there once to start it, then try again.`);
  }
  if (!question && !s.lastQ) return row(s, 'bad', `Ask it something: /${id} <question>`);
  return askLoyd(s, question || s.lastQ, h);
}

// ── commands ─────────────────────────────────────────────────────────────────
const COMMANDS = {
  open: ['<project>', 'Open a project by name', a => {
    const w = a.toLowerCase(), hits = [];
    for (const p of places.values()) for (const x of p.projects || []) if (x.name.toLowerCase().includes(w)) hits.push([p, x]);
    hits.sort((m, n) => (m[1].status !== 'active') - (n[1].status !== 'active') || m[1].name.length - n[1].name.length);
    if (!a || !hits.length) return row(cur, 'bad', a ? `No project matches "${a}".` : 'Which one? /open <name>');
    open(hits[0][0].id, hits[0][1]);
  }],
  new: ['<name>', 'Start a project on this computer', a => addProject(a)],
  task: ['<title>', 'File a task on this project', a => write('create_task', { title: a }, a)],
  note: ['<text>', 'Leave a note on this project', a => write('create_project_note', { text: a }, a)],
  remember: ['<title>: <fact>', 'Save a lasting fact about this project', a => {
    const i = a.indexOf(':');
    if (i < 1) return row(cur, 'bad', 'Write it as /remember <title>: <fact>');
    return write('create_project_memory', { title: a.slice(0, i).trim(), content: a.slice(i + 1).trim() }, a);
  }],
  find: ['<words>', 'Search what is written down', a => find(a)],
  code: ['', 'Look through the files here, and what changed', () => canCode() ? codeFor(cur) : row(cur, 'bad', 'No machine here is open to Loyd, or you are signed in read-only.')],
  check: ['', 'Disk, memory, graphics card and containers here', () => check()],
  tools: ['', 'List the tools Loyd has here', async () => {
    const s = cur;
    try {
      const t = (await api('tools' + q({ place: s.place }))).tools;
      row(s, 'out tools', ...t.map(x => {
        const tag = String(x.about || '').match(/^\[([^\]]+)\]\s*/);
        return el('div', { class: 'tool' }, tint('c-name', x.name), x.args.length ? ' ' : '',
          ...x.args.map((a, i) => [i ? tint('c-sep', ', ') : '', tint('c-arg', a)]).flat(),
          el('span', { class: 'c-about' }, tag ? tint('c-tag', tag[0].trim()) : '', tag ? ' ' : '', tag ? x.about.slice(tag[0].length) : x.about));
      }));
    } catch (x) { row(s, 'bad', x.message); }
  }],
  run: ['<tool> name=value', 'Run one tool yourself, no model', async a => {
    const s = cur, m = a.match(/^(\S+)\s*([\s\S]*)$/);
    if (!m) return row(s, 'bad', 'Which tool? /tools lists them.');
    const args = {};
    for (const [, k, v1, v2] of m[2].matchAll(/([\w-]+)=(?:"([^"]*)"|(\S+))/g)) {
      const v = v1 ?? v2; args[k] = v1 === undefined && /^(-?\d+|true|false)$/.test(v) ? JSON.parse(v) : v;
    }
    const t = await runTool(s, m[1], args); if (t !== null) out(s, t);
  }],
  refresh: ['', 'Load the projects again', () => { for (const p of places.values()) loadPlace(p); if (cur.project) refreshProject(cur); }],
  claude: ['<question>', 'Ask Claude Code instead (empty: your last question)', a => standIn('claude', a)],
  opencode: ['<question>', 'Ask OpenCode instead (empty: your last question)', a => standIn('opencode', a)],
  three: ['<question>', 'Ask OpenCode 3 ways and keep the best (empty: your last question)', a => standIn('three', a)],
  loyd: ['', 'What Loyd is doing by himself in Hi Hi', () => work && work.here ? openWork() : row(cur, 'bad', 'This Loyd isn\'t joined to Hi Hi.')],
  theme: ['[name]', 'Change the colours (empty: show the choices)', a => {
    const T = window.hihiTheme, w = a.toLowerCase();
    if (!w) return showTheme();
    if (['dark', 'light', 'match'].includes(w)) { T.set({ mode: w }); return row(cur, 'note', `Theme: ${T.THEMES.find(t => t.id === T.shown()).name}.`); }
    const t = T.THEMES.find(x => x.id === w || x.name.toLowerCase().includes(w));
    if (!t) return row(cur, 'bad', `No theme "${a}". Try: ${T.THEMES.map(x => x.id).join(', ')}, or dark, light, match.`);
    T.set(t.dark ? { dark: t.id, mode: 'dark' } : { light: t.id, mode: 'light' });
    row(cur, 'note', `Theme: ${t.name}.`);
  }],
  clear: ['', 'Clear this terminal and start fresh', () => wipe(false)],
  forget: ['', 'Clear it and delete what was said here', () => wipe(true)],
  help: ['', 'What you can type', () => {
    const line = (k, a, d) => el('div', { class: 'cmd' }, el('span', {}, tint('c-name', k), a ? ' ' : '', a ? tint('c-arg', a) : ''), tint('c-about', d));
    row(cur, 'out help', ...Object.entries(COMMANDS).map(([k, [a, d]]) => line('/' + k, a, d)),
      el('div', { class: 'gap' }), line('Ctrl+K', '', 'Find a project'),
      ...(me.hosted ? [] : [line('!', '<command>', 'Run one shell command from here'), line('Ctrl+J', '', 'Switch between Loyd and the shell')]),
      el('p', { class: 'c-about' }, 'What you say to Loyd is kept on this computer.' + (me.hosted ? '' :
        ' A command that takes a while shows its output as it runs, and Stop ends it.\nEach shell command runs on its own, so programs that take over the screen (vim, top) don\'t work here.')));
  }],
};

async function write(tool, args, given) {
  const s = cur;
  if (!s.project) return row(s, 'bad', 'Open a project first: /open <name>');
  if (!given) return row(s, 'bad', 'Write something after the command.');
  const t = await runTool(s, tool, { project_id: s.project, ...args });
  if (t === null) return;
  const bad = refused(t) || /^\s*\{\s*"error"/.test(t);
  row(s, bad ? 'bad' : 'note', bad ? t : { create_task: 'Task filed.', create_project_note: 'Note saved.', create_project_memory: 'Saved.' }[tool]);
  if (!bad) { refreshProject(s); loadPlace(places.get(s.place)); }
}

async function addProject(name) {
  const s = cur;
  if (!name) return row(s, 'bad', 'Give it a name: /new <name>');
  try {
    const r = await api('tool', { place: 'local', name: 'create_project', args: { name } });
    if (refused(r.text)) return row(s, 'bad', r.text);
    await loadPlace(places.get('local'));
    open('local', { id: JSON.parse(r.text).created, name });
  } catch (x) { row(s, 'bad', x.message); }
}

async function wipe(forget) {
  const s = cur;
  if (s.shared) busy(s, true, 'Starting fresh');            // it asks Hi Hi first, so a failure loses nothing
  try {
    const r = await api('chats/clear', { place: s.place, project: s.project, forget });
    if ('thread' in r) { s.thread = r.thread; }
  } catch (x) { if (s.shared) busy(s, false); return row(s, 'bad', `Still kept: ${x.message}`); }
  if (s.shared) busy(s, false);
  s.screen.replaceChildren(...(s.front ? [s.front] : [])); s.turns = []; s.lastQ = null;    // the front page stays
  if (forget) { s.past = []; s.at = 0; }
  if (s.shared) row(s, 'note', forget ? 'Forgotten on this computer, and a fresh start on your phone too. Hi Hi still has the old thread: delete it there if you want it gone.' :
    'A fresh start, here and on your phone. The old thread is still in Hi Hi.');
  else if (forget) row(s, 'note', 'Forgotten.');
}

async function find(words) {
  const s = cur;
  if (!words) return row(s, 'bad', 'Find what? /find <words>');
  if (me.keeps) try {
    for (const h of (await api('chats/find' + q({ words }))).turns) row(s, 'out', el('span', { class: 'meta' }, `you asked ${h.by} ${ago(h.at * 1000)}\n`), h.q + '\n', h.a.slice(0, 400));
  } catch { /* the written-down part below still answers */ }
  const t = await runTool(s, 'search_history', { query: words, ...(s.project ? { project_id: s.project } : {}) });
  if (t === null) return;
  let hits;
  try { const d = JSON.parse(t); hits = d.results || d.hits; } catch { /* words, not data */ }
  if (!hits) return out(s, t);
  if (!hits.length) return row(s, 'note', 'Nothing written down matches.');
  for (const h of hits) row(s, 'out', el('span', { class: 'meta' }, `${String(h.kind).replace(/_/g, ' ')} ${h.date || h.at || ''}\n`),
    h.title ? h.title + '\n' : '', h.text || h.snippet || '');
}

async function check() {
  const s = cur;
  busy(s, true, 'Checking');
  try {
    const parts = (await api('glance' + q({ place: s.place }))).parts;
    busy(s, false);
    if (!parts.length) row(s, 'note', 'This place has no machine to check.');
    for (const p of parts) row(s, 'out', el('b', { class: 'c-name' }, p.name.replace(/^ops_/, '').replace(/_/g, ' ')), '\n', ...paint(clean(p.text)));
  } catch (x) { busy(s, false); row(s, 'bad', x.message); }
}

// ── the line you type on ─────────────────────────────────────────────────────
const input = $('input');
function grow() {
  input.style.height = 'auto';
  // Hidden (another phone screen is showing) it measures 0: leave it at its natural size.
  if (input.scrollHeight) input.style.height = input.scrollHeight + 2 + 'px';
  suggest();
}

async function submit() {
  const s = cur;
  if (s.busy) {
    if (s.chat) api('stop', { chat: s.chat }).catch(() => {});
    if (s.job) api('job/stop', { id: s.job }).catch(() => {});
    if (s.abort) s.abort.abort();
    return;
  }
  const text = input.value.trim();
  if (!text) return;
  input.value = ''; s.draft = '';
  if (s.past[s.past.length - 1] !== text) s.past.push(text);
  s.at = s.past.length; grow();
  const bang = text.startsWith('!'), slash = /^\/([a-z]+)(?:\s+([\s\S]*))?$/.exec(text);
  // In the shell, /etc/... is a path; only a known command name counts as one.
  if (slash && COMMANDS[slash[1]] || (text.startsWith('/') && s.mode === 'loyd')) {
    row(s, 'you', el('span', { class: 'p' }, '> '), text);
    const c = slash && COMMANDS[slash[1]];
    return c ? c[2]((slash[2] || '').trim()) : row(s, 'bad', 'No such command. /help lists them.');
  }
  if (bang || s.mode === 'sh') {
    row(s, 'you sh', el('span', { class: 'p' }, `${s.cwd ? s.cwd.split('/').pop() || '/' : '~'} $ `), bang ? text.slice(1).trim() : text);
    return runShell(s, bang ? text.slice(1).trim() : text);
  }
  row(s, 'you', el('span', { class: 'p' }, '> '), text);
  return askLoyd(s, text);
}
$('line').addEventListener('submit', e => { e.preventDefault(); submit(); });

function past(step) {
  const s = cur; if (!s.past.length) return;
  if (s.at === s.past.length) s.draft = input.value;
  s.at = Math.max(0, Math.min(s.past.length, s.at + step));
  input.value = s.at === s.past.length ? s.draft : s.past[s.at];
  input.setSelectionRange(input.value.length, input.value.length); grow();
}

let picks = [], pick = 0;
function suggest() {
  const v = input.value;
  picks = [];
  const away = new Set(['claude', 'opencode', 'three'].filter(id => !(me.helpers || []).some(h => h.id === id)));
  if (/^\/[a-z]*$/.test(v)) picks = Object.entries(COMMANDS).filter(([k]) => ('/' + k).startsWith(v) && !away.has(k)).map(([k, [a, d]]) => ({ v: `/${k}` + (a ? ' ' : ''), b: `/${k}`, d, go: !a }));
  else if (/^\/open \S/.test(v)) {
    const w = v.slice(6).toLowerCase();
    for (const p of places.values()) for (const x of p.projects || []) if (x.name.toLowerCase().includes(w)) picks.push({ b: x.name, d: p.name, open: [p.id, x] });
    picks = picks.slice(0, 12);
  }
  if (cur && cur.mode === 'sh' && v === '/') picks = [];
  pick = Math.min(pick, Math.max(0, picks.length - 1));
  $('suggest').hidden = !picks.length;
  $('suggest').replaceChildren(...picks.map((p, i) => el('button', { type: 'button', class: i === pick ? 'on' : '', onpointerdown: e => e.preventDefault(), onclick: () => take(p) }, el('b', {}, p.b), p.d)));
  const on = $('suggest').children[pick]; if (on) on.scrollIntoView({ block: 'nearest' });
}
function take(p) {
  if (p.open) { input.value = ''; cur.draft = ''; grow(); return open(...p.open); }
  input.value = p.v; grow(); input.focus();
  if (p.go) submit();
}
input.addEventListener('input', () => { pick = 0; grow(); });
input.addEventListener('keydown', e => {
  if (e.isComposing) return;
  const one = !input.value.includes('\n');
  if (picks.length && (e.key === 'ArrowDown' || e.key === 'ArrowUp')) { e.preventDefault(); pick = (pick + (e.key === 'ArrowDown' ? 1 : picks.length - 1)) % picks.length; suggest(); }
  else if (picks.length && e.key === 'Tab') { e.preventDefault(); take({ ...picks[pick], go: false }); }
  else if (picks.length && e.key === 'Enter' && !e.shiftKey && !picks.some(p => p.b === input.value.trim())) { e.preventDefault(); take(picks[pick]); }
  else if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); if (!cur.busy) submit(); }
  else if (e.key === 'ArrowUp' && one) { e.preventDefault(); past(-1); }
  else if (e.key === 'ArrowDown' && one) { e.preventDefault(); past(1); }
  else if (e.key === 'c' && e.ctrlKey && cur.busy && input.selectionStart === input.selectionEnd) { e.preventDefault(); submit(); }
});
// The bottom bar steps aside only while the keyboard is really up. Focus alone isn't enough:
// Android's Back closes the keyboard and leaves the box focused, and the bar never came back.
let tallest = 0;
function keyboard() {
  const h = window.visualViewport ? visualViewport.height : innerHeight;
  tallest = Math.max(tallest, h);
  document.body.classList.toggle('typing', document.activeElement === input && h < tallest * 0.8);
}
input.addEventListener('focus', () => { keyboard(); setTimeout(keyboard, 350); });
input.addEventListener('blur', keyboard);
(window.visualViewport || window).addEventListener('resize', keyboard);
matchMedia('(orientation: portrait)').addEventListener('change', () => { tallest = 0; setTimeout(keyboard, 350); });
document.addEventListener('keydown', e => {
  if (!cur || $('dialog').open || !(e.ctrlKey || e.metaKey)) return;
  if (e.key === 'k') { e.preventDefault(); show('side'); $('filter').focus(); $('filter').select(); }
  if (e.key === 'j') { e.preventDefault(); if (!$('mode').disabled) $('mode').click(); }
});
$('filter').addEventListener('keydown', e => {
  if (e.key === 'Enter') { const b = $('places').querySelector('.proj'); if (b) { b.click(); $('filter').value = ''; drawPlaces(); } }
  if (e.key === 'Escape') { $('filter').value = ''; drawPlaces(); input.focus(); }
});
for (const b of $('keys').children) {
  b.addEventListener('pointerdown', e => e.preventDefault());           // keep the keyboard up
  b.addEventListener('click', () => {
    if (b.dataset.hist) return past(Number(b.dataset.hist));
    input.setRangeText(b.dataset.key, input.selectionStart, input.selectionEnd, 'end'); grow();
  });
}
$('send').addEventListener('pointerdown', e => e.preventDefault());

// ── the open project (right) ─────────────────────────────────────────────────
async function refreshProject(s, quiet = false) {
  if (s === cur && !quiet) drawDetail(s.info ? '' : 'Loading…');      // never the last tab's panel while this one loads
  const was = JSON.stringify([s.info, s.infoErr]);
  s.infoAt = Date.now(); s.checking = true;
  const no = s.infoNo = (s.infoNo || 0) + 1;                 // a slow answer never covers a newer one
  let info, bad = '';
  const room = api('room' + q({ place: s.place, id: s.project })).catch(() => null);   // its room, if it has one
  try { info = await api('project' + q({ place: s.place, id: s.project })); }
  catch (x) { bad = x.message; }
  const r = await room;
  if (no !== s.infoNo) return;
  s.checking = false;
  if (info) { s.info = info; s.seenAt = Date.now(); }
  if (r) s.room = r;
  roomHeard(s);
  s.infoErr = bad;
  if (info) snapPut(s);
  if (!quiet || JSON.stringify([s.info, s.infoErr]) !== was || JSON.stringify(r) !== s.roomWas) { drawFront(s); if (s === cur) drawDetail(); }
  s.roomWas = JSON.stringify(r);
  if (s === cur) drawSeen();
}

// What a project looked like last time, kept on this device, so its page opens at once (even
// with its machine away) and says how old it is. Per person; signing out clears them.
const SNAP = 'hihi-snap:', SNAPS = 60;
const snapKey = s => `${SNAP}${me.user}:${s.key}`;
function snapGet(s) {
  try { const k = JSON.parse(localStorage.getItem(snapKey(s)) || 'null'); return k && k.info ? k : null; } catch { return null; }
}
function snapPut(s) {
  try {
    localStorage.setItem(snapKey(s), JSON.stringify({ at: s.seenAt, info: s.info, room: s.room || null }));
    const all = Object.keys(localStorage).filter(k => k.startsWith(SNAP));
    if (all.length > SNAPS) all.map(k => [k, (JSON.parse(localStorage.getItem(k) || '{}').at || 0)]).sort((a, b) => a[1] - b[1])
      .slice(0, all.length - SNAPS).forEach(([k]) => localStorage.removeItem(k));
  } catch { /* full, or storage is off: the page just loads as before */ }
}
function snapClear() { try { Object.keys(localStorage).filter(k => k.startsWith(SNAP)).forEach(k => localStorage.removeItem(k)); } catch { } }
const since = ms => ago(new Date(ms).toISOString());
// The line at the top of a project's page: how fresh it is, and a Refresh.
function seenLine(s) {
  const t = s.checking ? (s.seenAt ? `Last known state from ${since(s.seenAt)}. Checking…` : 'Checking…')
    : s.infoErr ? (s.seenAt ? `Couldn't check: ${s.infoErr} Showing it as it was ${since(s.seenAt)}.` : s.infoErr)
      : s.seenAt ? `Up to date, checked ${since(s.seenAt)}.` : '';
  return el('p', { class: 'seen' + (s.infoErr && !s.checking ? ' err' : '') },
    el('span', { id: 'seen-text' }, t), ' ',
    el('button', { type: 'button', class: 'linkish', disabled: !!s.checking, onclick: () => { refreshProject(s); const pl = places.get(s.place); if (pl) loadPlace(pl, true); } }, 'Refresh'));
}
function drawSeen() {
  const box = $('detail').querySelector('.seen');
  if (box && cur && cur.project && $('detail').dataset.key === cur.key) box.replaceWith(seenLine(cur));
}

// ── a project's front page, at the top of its terminal ───────────────────────
// What you see on opening it: where it stands, what is next, and a tap to ask Loyd about it.
const STATUS = { todo: 'To do', doing: 'Doing', blocked: 'Blocked', done: 'Done' };
const clip = (t, n) => { t = String(t || '').trim(); return t.length > n ? t.slice(0, n - 1).trimEnd() + '…' : t; };
const isWeek = s => !!(me.week && s.place === 'local' && s.project === me.week);
function say(s, text, task = null) {    // a tap that asks Loyd, as if it had been typed
  if (s.busy) return;
  if (s !== cur) open(s.place, { id: s.project, name: s.title });
  show('term');
  if (task) setFocus(s, task);
  if (!text) { if (!phone.matches) $('input').focus(); return; }
  if (s.past[s.past.length - 1] !== text) s.past.push(text);
  s.at = s.past.length;
  row(s, 'you', el('span', { class: 'p' }, '> '), text);
  askLoyd(s, text);
}
function drawFront(s) {
  const f = s.front, i = s.info;
  if (!f || !f.isConnected) return;
  if (!i) return f.replaceChildren(el('p', { class: s.infoErr ? 'err' : 'meta' }, s.infoErr || `Opening ${s.title}…`));
  const sc = s.screen, low = sc.scrollHeight - sc.scrollTop - sc.clientHeight < 60;
  const can = new Set(i.can), left = i.tasks.filter(t => t.status !== 'done'), done = i.tasks.length - left.length;
  const n = st => left.filter(t => t.status === st).length;
  const tally = [left.length && `${left.length} open`, n('doing') && `${n('doing')} doing`, n('blocked') && `${n('blocked')} blocked`,
    done && `${done} done`].filter(Boolean).join(' · ') || 'no tasks yet';
  const h = i.handoffs[0], note = i.notes[0], next = left[0], week = isWeek(s);
  const chip = (label, text) => el('button', { type: 'button', onclick: () => say(s, text) }, label);
  f.replaceChildren(...[
    el('p', { class: 'front-head' }, el('b', {}, i.name), el('span', { class: 'meta' }, `  ${tally}`)),
    i.description && el('p', { class: 'desc' }, clip(i.description, 320)),
    ...i.stops.map(x => el('p', { class: 'stop' }, el('b', {}, x.title), x.text && ' ' + clip(x.text, 200))),
    week && weekBlock(s, true),
    left.length > 0 && el('p', { class: 'meta front-label' }, 'Next up'),
    ...left.slice(0, 3).map(t => taskRow(s, t, can, true)),
    left.length > 3 && el('button', { type: 'button', class: 'linkish', onclick: () => { drawDetail(); show('detail'); } }, `and ${left.length - 3} more`),
    !left.length && el('p', { class: 'meta' }, done ? `All ${done} done. Nice.` : 'Nothing to do here yet.'),
    h ? el('p', { class: 'stands' }, el('span', { class: 'meta' }, `Where it stands, ${h.agent} ${h.date}: `), h.next ? clip(h.next, 220) : h.title)
      : note && el('p', { class: 'stands' }, el('span', { class: 'meta' }, `Latest note${note.date ? ', ' + note.date : ''}: `), clip(note.text.split('\n')[0], 180)),
    roomBlock(s),
    i.gaps.length > 0 && el('p', { class: 'meta' }, `${i.gaps.length} thing${i.gaps.length > 1 ? 's' : ''} waiting on a person.`),
    el('div', { class: 'quick' },
      week && chip('How was my week?', 'How was my week?'),
      left.length > 1 && chip('What first?', `Of the open tasks in ${i.name}, which should I do first, and why? Keep it short.`),
      next && chip('Plan the next one', `Break task #${next.id} "${next.title}" into three to five small steps I can do today.`),
      chip('Sum it up', `Sum up where ${i.name} stands in a few lines: what is done, what is open, what is in the way.`),
      !i.tasks.length && chip('Ideas for tasks', `Suggest three first tasks for ${i.name}, from what is written down about it. Don't add them yet, I'll pick.`),
      can.has('create_task') && el('button', { type: 'button', onclick: () => form('New task', [['title', 'What needs doing']], 'Save', v => write('create_task', v, v.title)) }, 'Add a task'),
      phone.matches && el('button', { type: 'button', onclick: () => { drawDetail(); show('detail'); } }, 'Room')),
    el('p', { class: 'meta' }, 'Or type to ask Loyd anything about it. Type / for commands.'),
  ].filter(Boolean));
  if (sc.lastElementChild === f) sc.scrollTop = 0;          // nothing said yet: read it from the top
  else if (low) sc.scrollTop = sc.scrollHeight;
}

// The project's room: a locked board for talk, hot links and (later) files and buttons, shared with
// friends. Sealed on each phone, so the window shows only what the server knows without a key.
const roomLink = (s, what) => 'myhihi://room?' + new URLSearchParams({ ...what, place: s.place, id: String(s.project), name: s.title });
function roomBlock(s) {
  const got = s.room;
  if (!got || !got.rooms || isWeek(s)) return null;
  const r = got.room;
  if (!r) {
    if (inApp && me.operator) return el('div', { class: 'quick' },
      el('button', { type: 'button', title: 'A sealed room for this project: talk, hot links, buttons and files', onclick: () => { location.href = roomLink(s, { new: '1' }); } }, 'Make a room'));
    if (!me.operator) return null;
    // On the desktop the window makes the room itself once it holds your keys (locked.js).
    const make = window.locked && el('button', { type: 'button', onclick: async e => {
      const b = e.currentTarget;
      try {
        if (!await window.locked.ready()) { b.textContent = 'Open your rooms here first: Ideas, Rooms'; return; }
        const board = await window.locked.createRoom(s.title || 'Project room');
        s.room = { ...got, room: (await api('room', { place: s.place, id: String(s.project), board, name: s.title })).room };
        roomHeard(s); drawFront(s); if (s === cur) drawDetail();
        window.locked.open(board);
      } catch (x) { b.textContent = x.message; }
    } }, 'Make a room');
    return el('div', { class: 'quick' }, el('p', { class: 'meta' }, 'No room yet: a sealed place to talk it over with friends, with its links, buttons and files. '), make);
  }
  const tally = [`${r.notes} note${r.notes === 1 ? '' : 's'}`, `${r.people} ${r.people === 1 ? 'person' : 'people'}`, r.last && `last ${r.last}`].filter(Boolean).join(' · ');
  const unlink = me.operator && el('button', { type: 'button', class: 'linkish', onclick: async e => {
    const b = e.currentTarget;
    if (b.dataset.sure !== '1') { b.dataset.sure = '1'; b.textContent = 'Tap again: the room stays, it just stops being this project\'s room'; return; }
    try { await api('room', { place: s.place, id: String(s.project) }); s.room = { ...got, room: null }; roomHeard(s); drawFront(s); if (s === cur) drawDetail(); }
    catch (x) { b.textContent = x.message; }
  } }, 'Unlink');
  return el('div', { class: 'room' },
    el('p', { class: 'stands' }, el('span', { class: 'meta' }, 'Room: '), tally),
    inApp ? el('div', { class: 'quick' }, el('button', { type: 'button', onclick: () => { location.href = roomLink(s, { b: r.board }); } }, 'Open the room'), unlink)
      : el('div', { class: 'quick' }, window.locked && el('button', { type: 'button', onclick: async e => {
        if (await window.locked.ready()) window.locked.open(r.board); else e.currentTarget.textContent = 'Open your rooms here first: Ideas, Rooms';
      } }, 'Open the room'), unlink));
}
// Loyd made a room for a project, or wants a project open: the app calls these when it comes back.
window.roomMade = async (place, id, board, name) => {
  const s = [...sessions.values()].find(x => x.place === place && String(x.project) === String(id));
  try {
    const r = await api('room', { place, id: String(id), board, name });
    if (s) { s.room = { rooms: true, room: r.room }; roomHeard(s); drawFront(s); if (s === cur) drawDetail(); }
  } catch (x) { if (s) row(s, 'bad', `The room was made, but tying it to ${name} failed: ${x.message}`); }
};
// The Loyd app's Locked boards wants to add this Loyd beside boards it has elsewhere: a one-time code,
// handed straight back to the app, so there is nothing to type. Only the app asks, only for the operator.
window.boardsCode = async () => {
  try { const c = await api('boards/code', {}); location.href = 'myhihi://boards?' + new URLSearchParams({ code: c.code }); }
  catch (x) { if (cur) row(cur, 'bad', `Couldn't pair your rooms with this Loyd: ${x.message}`); }
};
window.openProject = (place, id, name) => { if (places.get(place)) { open(place, { id: Number(id) || id, name }); show('detail'); } };

// One task: its box opens the task, so it shows what it is for and what can be done with it.
function taskRow(s, t, can, short = false) {
  const opener = () => openTask(s, t), moves = !!mover(s);
  return el('div', { class: 'task' + (short ? ' short' : '') + (t.status === 'done' ? ' done' : '') },
    el('button', { type: 'button', class: 'st ' + t.status, title: moves ? `${STATUS[t.status] || t.status}. Tap to mark it done or move it.` : `${STATUS[t.status] || t.status}. Tap to open.`,
      'aria-label': moves ? `${t.title}: ${t.status}. Mark done or move` : `${t.title}: ${t.status}. Open`, onclick: () => moves ? quickMove(s, t) : opener() }, MARK[t.status] || '[ ]'),
    el('button', { type: 'button', class: 'tt', onclick: opener }, t.title, t.due && el('span', { class: 'meta' }, `  due ${t.due}`), t.loyd && (short || phone.matches) && el('span', { class: 'meta' }, '  Loyd has it'),
      t.notes > 0 && el('span', { class: 'meta' }, `  ${t.notes} note${t.notes > 1 ? 's' : ''}`)),
    !short && !phone.matches && can.has('give_to_loyd') && me.operator && typeof t.loyd === 'boolean' && el('button', { type: 'button', class: 'give' + (t.loyd ? ' his' : ''), disabled: !!(s.giving && s.giving.has(t.id)),
      title: t.loyd ? 'Loyd has this task. Tap to take it back.' : 'Hand this task to Loyd', 'aria-label': `${t.title}: ${t.loyd ? 'Loyd has it. Take it back' : 'Give to Loyd'}`,
      onclick: () => giveTask(s, t) }, s.giving && s.giving.has(t.id) ? '…' : t.loyd ? 'Loyd has it' : 'Give to Loyd'));
}
// Moving a task: Done first, then the rest. Loyd's own memory moves it with update_task; Hi Hi
// with move_task, which changes the status only and may ask when it counts as done.
const mover = s => { const c = new Set((s.info && s.info.can) || []); return c.has('move_task') ? 'move_task' : c.has('update_task') ? 'update_task' : null; };
const MOVES = t => t.status === 'done' ? ['todo', 'doing', 'blocked'] : ['done', ...['doing', 'blocked', 'todo'].filter(x => x !== t.status)];
const MOVE_SAY = { done: 'Done', doing: 'Start it', blocked: 'Blocked', todo: 'Back to do' };
function moveButtons(s, t) {
  // a task service (Google Tasks, Todoist) only knows open and done
  const moves = (places.get(s.place) || {}).service ? [t.status === 'done' ? 'todo' : 'done'] : MOVES(t);
  return el('div', { class: 'quick moves' }, ...moves.map(st =>
    el('button', { type: 'button', class: st === 'done' ? 'go' : '', onclick: () => { $('dialog').close(); moveTask(s, t, st); } },
      t.status === 'done' && st === 'todo' ? 'Not done yet' : MOVE_SAY[st])));
}
function quickMove(s, t) {
  dialog(t.title, el('p', { class: 'meta' }, STATUS[t.status] || t.status), moveButtons(s, t),
    el('div', { class: 'quick' }, el('button', { type: 'button', class: 'linkish', onclick: () => openTask(s, t) }, 'Open the task')));
}
async function moveTask(s, t, st, more = {}) {
  const tool = mover(s);
  if (!tool || st === t.status) return;
  const x = await runTool(s, tool, { task_id: t.id, status: st, ...more });
  if (x === null) return;
  let r = null;
  try { r = JSON.parse(x); } catch { }
  const later = fn => v => { setTimeout(() => fn(v)); };        // after this dialog closes
  if (r && r.needs_acceptance)
    return form('How will you know it\'s done?', [['done', 'Done when…', true]], 'Start it', later(v => moveTask(s, t, st, { done_when: v.done })),
      'A task starts once it says when it is done, like "the shelves hold the paint cans".');
  if (r && r.needs_evidence)
    return form('How did you check it?', [['ev', 'What you saw or did', true]], 'Mark it done', later(v => moveTask(s, t, st, { ...more, evidence: v.ev })),
      `It is done when: ${r.done_when || 'its done-when is met'}`);
  if (refused(x) || (r && r.error)) {
    const msg = /unknown tool|not a hihilabs brain tool|not offered/i.test(x)
      ? `${(places.get(s.place) || {}).name} can't move tasks from the window until hihilabs.xyz has its next update.` : (r && r.error) || x;
    return dialog('Not moved', el('p', { class: 'err' }, msg));
  }
  const now = s.info && s.info.tasks.find(y => y.id === t.id);
  if (now) now.status = st;                                  // shown at once; the refresh confirms it
  s.infoNo = (s.infoNo || 0) + 1;
  drawFront(s); if (s === cur) drawDetail();
  row(s, 'note', `${t.title}: ${STATUS[st].toLowerCase()}.`);
  refreshProject(s, true); loadPlace(places.get(s.place), true);
}
async function openTask(s, t) {
  const can = new Set((s.info && s.info.can) || []), about = el('p', { class: 'about meta' }, 'Loading…'), notes = el('div', { class: 'task-notes' });
  const meta = [STATUS[t.status] || t.status, t.priority && t.priority !== 'medium' && `${t.priority} priority`, t.due && `due ${t.due}`, t.loyd && 'Loyd has it'];
  let kept = null;                       // notes on the task, once read: a Loyd keeps them, Hi Hi doesn't say
  const bring = text => { $('dialog').close(); say(s, text, { ...t, keeps: kept !== null }); };
  const open_ = t.status !== 'done';
  const tool = mover(s);
  dialog(t.title, el('p', { class: 'meta' }, meta.filter(Boolean).join(' · ')),
    tool ? moveButtons(s, t) : me.operator && el('p', { class: 'meta' }, `${(places.get(s.place) || {}).name || 'This place'} doesn't let the window move its tasks. Change it there, or ask Loyd.`),
    about, notes,
    el('h3', {}, 'Bring Loyd in'),
    el('p', { class: 'hint' }, 'He reads the task and its notes first, and what you ask after is about it.'),
    el('div', { class: 'quick' },
      el('button', { type: 'button', class: 'go', onclick: () => bring('') }, 'Work on it with Loyd'),
      open_ && el('button', { type: 'button', onclick: () => bring(`Plan this task with me: break it into small steps, say what to do first, and anything I should check before I start.`) }, 'Plan it'),
      open_ && el('button', { type: 'button', onclick: () => bring('What are the first three small steps for this task?') }, 'First steps'),
      t.status === 'blocked' && el('button', { type: 'button', onclick: () => bring('This task is blocked. What might be in the way, and what can I try?') }, 'Get it unstuck'),
      el('button', { type: 'button', onclick: () => bring("What is this task for, and how will I know it's done?") }, 'Explain it')),
    can.has('give_to_loyd') && me.operator && typeof t.loyd === 'boolean' && open_ && el('div', { class: 'quick' },
      el('button', { type: 'button', onclick: () => { $('dialog').close(); giveTask(s, t); } }, t.loyd ? 'Take it back from Loyd' : 'Let Loyd do it himself')),
    t.url && /^https:\/\//.test(t.url) && el('p', {}, el('a', { href: t.url, target: '_blank', rel: 'noopener noreferrer' }, 'Open in Hi Hi')));
  let r;
  try { r = await api('task' + q({ place: s.place, id: t.id })); }
  catch (x) { about.className = 'about err'; about.textContent = x.message; return; }
  about.className = r.about ? 'about' : 'about meta';
  about.textContent = r.about || 'Nothing more is written about it yet.';
  if (!Array.isArray(r.notes)) return;
  kept = r.notes;
  const box = el('textarea', { rows: 2, placeholder: 'A note on this task', 'aria-label': 'A note on this task' });
  const err = el('p', { class: 'err', role: 'alert' });
  const add = el('button', { type: 'button', onclick: async () => {
    const text = box.value.trim();
    if (!text) return box.focus();
    add.disabled = true; err.textContent = '';
    let x;
    try { x = (await api('tool', { place: s.place, name: 'create_project_note', args: { project_id: s.project, task_id: t.id, text, author: me.user } })).text; }
    catch (e) { x = 'ERROR: ' + e.message; }
    add.disabled = false;
    if (!x || refused(x) || /"error"/.test(x)) { err.textContent = x; return; }
    refreshProject(s, true);
    openTask(s, { ...t, notes: (t.notes || 0) + 1 });          // shown again, with it
  } }, 'Add note');
  notes.replaceChildren(...[el('h3', {}, kept.length ? `Notes (${kept.length})` : 'Notes'),
    ...kept.map(n => el('div', { class: 'card' }, el('p', { class: 'meta' }, [n.author, n.date].filter(Boolean).join(' · ')), el('p', { class: 'note-text' }, n.text))),
    !kept.length && el('p', { class: 'meta' }, 'None yet. Add what you know, or let Loyd keep what he works out.'),
    can.has('create_project_note') && el('div', { class: 'add-note' }, box, err, add)].filter(Boolean));
}

// ── My week, drawn from the numbers alone ────────────────────────────────────
let week = null;                        // {data, at, loading, err}: one My week per Loyd
const hm = m => { m = Math.round(m); return m >= 60 ? `${Math.floor(m / 60)} h ${String(m % 60).padStart(2, '0')}` : `${m} min`; };
const TILES = [         // what, name, how a value reads, how the week is summed up
  ['steps', 'Steps', v => Math.round(v).toLocaleString(), 'a day'],
  ['sleep_minutes', 'Sleep', hm, 'a night'],
  ['screen_minutes', 'Screen time', hm, 'a day'],
  ['exercise_minutes', 'Workouts', hm, 'in all'],
  ['resting_hr', 'Resting heart rate', v => `${Math.round(v)}`, 'average'],
  ['battery_low', 'Battery', v => `${Math.round(v)}%`, 'lowest'],
  ['mood', 'Mood', v => `${v.toFixed(1)} of 5`, 'average'],
  ['water', 'Water', v => `${+v.toFixed(1)} glass${+v.toFixed(1) === 1 ? '' : 'es'}`, 'a day'],
  ['weight', 'Weight', v => `${+v.toFixed(1)}`, 'last'],
];
const dayName = (iso, f = { weekday: 'short', day: 'numeric', month: 'short' }) => new Date(iso + 'T12:00').toLocaleDateString(undefined, f);
async function loadWeek(force = false) {
  if (!me.week || (week && week.loading) || (!force && week && Date.now() - week.at < 60e3)) return;
  week = { ...(week || {}), loading: true };
  try { week = { data: await api('week'), at: Date.now() }; } catch (x) { week = { ...(week || {}), loading: false, at: Date.now(), err: x.message }; }
  for (const s of sessions.values()) if (isWeek(s)) drawFront(s);
  if (cur && isWeek(cur)) drawDetail();
}
function tile(w, [what, name, fmt, how]) {
  const vals = w.days.filter(d => d[what] !== undefined).map(d => d[what]);
  if (!vals.length) return null;
  const sum = how === 'in all' ? vals.reduce((a, b) => a + b, 0) : how === 'lowest' ? Math.min(...vals) : how === 'last'
    ? vals[vals.length - 1] : vals.reduce((a, b) => a + b, 0) / vals.length;
  const top = Math.max(...vals, 1), unit = what === 'weight' && w.unit ? ' ' + w.unit : '';
  return el('div', { class: 'tile' },
    el('span', { class: 'meta' }, `${name}, ${how}`), el('b', {}, fmt(sum) + unit),
    el('div', { class: 'bars', role: 'img', 'aria-label': `${name}, day by day: ` + w.days.map(d => `${dayName(d.day, { weekday: 'long' })} ${d[what] === undefined ? 'none' : fmt(d[what])}`).join(', ') },
      ...w.days.map(d => el('span', { class: 'bar' + (d[what] === undefined ? ' none' : '') + (d.day === w.today ? ' today' : ''),
        title: `${dayName(d.day)}: ${d[what] === undefined ? 'nothing yet' : fmt(d[what]) + unit}`,
        style: d[what] === undefined ? '' : `height:${Math.max(8, Math.round(100 * d[what] / top))}%` }))),
    el('div', { class: 'days meta', 'aria-hidden': 'true' }, ...w.days.map(d => el('span', {}, dayName(d.day, { weekday: 'narrow' })))));
}
async function logDay(what, value, unit) {
  try { await api('week/log', { what, value, unit }); } catch (x) { return dialog('My week', el('p', { class: 'err' }, x.message)); }
  loadWeek(true);
}
function weekBlock(s, short) {
  loadWeek();
  if (!week || !week.data) return el('div', { class: 'week' }, el('p', { class: week && week.err ? 'err' : 'meta' }, week && week.err || 'Reading this week…'));
  const w = week.data, today = w.days.find(d => d.day === w.today) || {};
  const tiles = TILES.map(t => tile(w, t)).filter(Boolean);
  const todo = w.unlock.filter(u => !u.done && !u.never), shown = short ? todo.filter(u => u.key !== 'report') : w.unlock;
  const fresh = w.last && Date.now() / 1000 - w.last.created < 8 * 86400;
  const readLast = () => dialog(`Your week of ${dayName(w.last.week)}`, el('pre', { class: 'report' }, w.last.text));
  return el('div', { class: 'week' }, ...[
    el('p', { class: 'meta' }, `This week so far, ${w.from} to ${w.to}`),
    tiles.length ? el('div', { class: 'tiles' }, ...tiles) : el('p', { class: 'meta' }, 'No numbers yet this week.'),
    w.apps.length > 0 && el('p', { class: 'meta' }, 'Most used: ' + w.apps.join(', ')),
    shown.length > 0 && el('div', { class: 'unlock' }, short && el('p', { class: 'meta' }, `${shown.length} step${shown.length > 1 ? 's' : ''} to a full report`),
      ...shown.map(u => el('p', { class: u.done ? 'ok' : u.never ? 'never' : '' }, el('span', { class: 'mk' }, u.done ? '✓ ' : u.never ? '– ' : '○ '), u.text,
        u.done && u.seen && el('span', { class: 'meta' }, ` · synced ${ago(u.seen * 1000)}`),
        inApp && !u.done && !u.never && ['health', 'screen'].includes(u.key) &&
          el('button', { type: 'button', class: 'linkish', onclick: () => { location.href = 'myhihi://phone'; } }, ' Open it')))),
    me.operator && el('div', { class: 'quick log' }, el('span', { class: 'meta' }, today.mood ? `Mood today ${today.mood}. Change:` : 'How are you today?'),
      ...[1, 2, 3, 4, 5].map(m => el('button', { type: 'button', class: today.mood === m ? 'go' : '', title: ['', 'Low', 'Meh', 'Okay', 'Good', 'Great'][m], onclick: () => logDay('mood', m) }, String(m))),
      el('button', { type: 'button', onclick: () => logDay('water', (today.water || 0) + 1) }, today.water ? `Water ${today.water} +1` : '+1 water'),
      !short && el('button', { type: 'button', onclick: () => form('Weight today', [['value', `Weight${w.unit ? ' in ' + w.unit : ''}`, false, 'text'], ...(w.unit ? [] : [['unit', 'kg or lb']])], 'Save', v => logDay('weight', v.value, v.unit || w.unit)) }, 'Weight')),
    w.last ? (short ? fresh && el('div', { class: 'quick' }, el('button', { type: 'button', class: 'go', onclick: readLast }, `Read the report for ${dayName(w.last.week)}`))
      : el('details', { class: 'card report', open: !!fresh }, el('summary', {}, `Report for the week of ${dayName(w.last.week)}`), el('pre', {}, w.last.text)))
      : el('p', { class: 'meta' }, `First report ${w.next_report}.`),
    w.last && el('p', { class: 'meta' }, `Next report ${w.next_report}.`),
    !short && el('details', { class: 'card' }, el('summary', {}, 'This week so far, in words'), el('pre', { class: 'report' }, w.so_far)),
  ].filter(Boolean));
}

// ── Outside: the weather and snow brief, and the small wizard that sets it up ─
let sky = null;                         // {data, at, loading, err}
async function loadSky(force = false) {
  if (!me.week || (sky && sky.loading) || (!force && sky && Date.now() - sky.at < 10 * 60e3)) return;
  sky = { ...(sky || {}), loading: true };
  try { sky = { data: await api('weather'), at: Date.now() }; } catch (x) { sky = { ...(sky || {}), loading: false, at: Date.now(), err: x.message }; }
  if (cur && isWeek(cur)) drawDetail();
}
function skyBlock() {
  loadSky();
  if (!sky || !sky.data) return el('div', { class: 'week' }, el('p', { class: sky && sky.err ? 'err' : 'meta' }, sky && sky.err || 'Reading the sky…'));
  const w = sky.data, set = w.home || w.snow.length;
  if (!w.on) return el('p', { class: 'meta' }, w.brief);
  return el('div', { class: 'week' }, ...[
    set ? el('pre', { class: 'report' }, w.brief) : el('p', { class: 'meta' }, 'Weather at home and snow on the mountains you ski, every morning you ask and in the Monday report.'),
    me.operator && el('div', { class: 'quick' },
      el('button', { type: 'button', class: set ? '' : 'go', onclick: () => skyHome(w) }, set ? 'Change home' : 'Set up weather'),
      w.home && el('button', { type: 'button', onclick: () => skyNear(w) }, w.snow.length ? `Mountains (${w.snow.length})` : 'Add mountains')),
    set && w.credit && el('p', { class: 'meta' }, w.credit),
  ].filter(Boolean));
}
// Step 1: home. Type a town, pick the right one.
function skyHome(w) {
  const err = el('p', { class: 'err', role: 'alert' }), list = el('div', { class: 'picks' });
  const name = el('input', { name: 'name', required: true, autocomplete: 'off', placeholder: 'Town or city', value: w.home ? w.home.name : '' });
  const units = el('select', { name: 'units' }, ...[['', 'Units: as usual there'], ['us', '°F, mph, inches'], ['metric', '°C, km/h, cm']]
    .map(([v, t]) => el('option', { value: v, selected: v === '' }, t)));
  const go = el('button', { class: 'go' }, 'Find');
  const f = el('form', {}, el('h2', {}, 'Where is home?'),
    el('p', { class: 'hint' }, 'Only the spot, rounded to about a kilometre, is sent to Open-Meteo for the forecast. Step 2 finds mountains near it.'),
    el('label', {}, 'Home', name), el('label', {}, 'Units', units), list, err,
    el('div', { class: 'btns' }, el('button', { type: 'button', onclick: () => $('dialog').close() }, 'Cancel'), go));
  f.addEventListener('submit', async e => {
    e.preventDefault(); go.disabled = true; err.textContent = ''; list.replaceChildren();
    try {
      const r = await api('weather/set', { what: 'find', name: name.value.trim() });
      if (!r.found.length) err.textContent = 'Nothing by that name. Try the nearest town.';
      list.replaceChildren(...r.found.map(p => el('button', { type: 'button', onclick: async () => {
        try {
          await api('weather/set', { what: 'home', name: p.name, latitude: p.latitude, longitude: p.longitude, country: p.country, elevation: p.elevation, units: units.value });
          await loadSky(true); skyNear(sky.data);
        } catch (x) { err.textContent = x.message; }
      } }, p.label)));
    } catch (x) { err.textContent = x.message; } finally { go.disabled = false; }
  });
  $('dialog').replaceChildren(f); $('dialog').showModal(); name.focus();
}
// Step 2: mountains. Every ski area within a distance, or tick the ones you want.
function skyNear(w) {
  const us = w.units === 'us', err = el('p', { class: 'err', role: 'alert' }), list = el('div', { class: 'picks' });
  const within = el('input', { type: 'number', min: 1, max: us ? 250 : 400, value: us ? 60 : 100, name: 'within' });
  const look = el('button', { type: 'button' }, 'Look'), save = el('button', { class: 'go', disabled: true }, 'Watch these');
  let found = [];
  const draw = () => list.replaceChildren(...found.map(a => el('label', { class: 'wx-pick' },
    el('input', { type: 'checkbox', checked: a.watched, onchange: e => { a.watched = e.target.checked; } }),
    ` ${a.name}`, el('span', { class: 'meta' }, ` ${a.distance}${a.height ? ' · ' + a.height : ''}`))));
  look.addEventListener('click', async () => {
    look.disabled = true; err.textContent = ''; list.replaceChildren(el('p', { class: 'meta' }, 'Asking OpenStreetMap…'));
    try {
      found = (await api('weather/set', { what: 'near', within: +within.value })).areas;
      if (!w.snow.length) found.forEach(a => { a.watched = true; });      // first time: all of them, untick to taste
      draw(); save.disabled = false;
      if (!found.length) list.replaceChildren(el('p', { class: 'meta' }, 'No ski areas that close. Try further.'));
    } catch (x) { err.textContent = x.message; list.replaceChildren(); } finally { look.disabled = false; }
  });
  const f = el('form', {}, el('h2', {}, 'Mountains to watch'),
    el('p', { class: 'hint' }, `Ski areas near ${w.home.name}, from OpenStreetMap. Watch all of them, or untick the ones you don't ski.`),
    el('div', { class: 'quick' }, el('label', {}, `Within (${us ? 'miles' : 'km'}) `, within), look,
      el('button', { type: 'button', onclick: () => { found.forEach(a => { a.watched = true; }); draw(); } }, 'All'),
      el('button', { type: 'button', onclick: () => { found.forEach(a => { a.watched = false; }); draw(); } }, 'None')),
    list, err, el('div', { class: 'btns' }, el('button', { type: 'button', onclick: () => $('dialog').close() }, 'Close'), save));
  f.addEventListener('submit', async e => {
    e.preventDefault(); save.disabled = true; err.textContent = '';
    try { await api('weather/set', { what: 'watch', areas: found.filter(a => a.watched) }); $('dialog').close(); loadSky(true); }
    catch (x) { err.textContent = x.message; save.disabled = false; }
  });
  $('dialog').replaceChildren(f); $('dialog').showModal(); look.click();
}

const MARK = { todo: '[ ]', doing: '[>]', blocked: '[!]', done: '[x]' };
// The way on from a page: to Loyd, or the shell, in this project's terminal.
function goBar(s, p) {
  const to = mode => { if (s !== cur) open(s.place, s.project ? { id: s.project, name: s.title } : null); if (mode && cur.mode !== mode) { cur.mode = mode; drawMode(); drawStatus(); } show('term'); if (!phone.matches) $('input').focus(); };
  return el('div', { class: 'quick go-on' },
    el('button', { type: 'button', class: 'go', onclick: () => to('loyd') }, 'Talk to Loyd'),
    p.shell && !me.hosted && el('button', { type: 'button', onclick: () => to('sh') }, typeof liveOk === 'function' && liveOk(s) ? 'Terminal' : 'Shell'),
    canCode() && (p.shell || s.project) && el('button', { type: 'button', onclick: () => codeFor(s) }, 'Code'));
}
// Who else sees it, and what it runs on: the room, where its commands go, Loyd's model, your access.
function resources(s, p) {
  const line = (k, v) => v && el('p', { class: 'kv' }, el('span', { class: 'meta' }, k + ' '), v);
  const i = s.info || {}, room = s.project && roomBlock(s);
  const acts = p.acts && !/^this computer$/i.test(p.acts) ? ` (${p.acts})` : '';
  const machine = { local: me.hosted ? 'your own private copy in Hi Hi.' : `this computer${acts}.`,
    hive: 'Hi Hi. Loyd here reads it; the phone sees the same.',
    node: p.shared ? `${p.name}, shared with you in Hi Hi. What you add, the people on it can see.` :
      p.service ? `${p.label}, in your own account there. Its key stays on this computer.` : `${p.name}, another Loyd you connected${acts}.` }[p.kind];
  return [
    s.project && !isWeek(s) && el('p', { class: 'meta label' }, 'Room'),
    room || (s.project && !isWeek(s) && el('p', { class: 'meta' }, !s.room ? 'Not known yet.' : `${p.name} doesn't keep rooms.`)),
    line('Kept on', machine),
    s.project && s.cwd && line('Folder', s.cwd),
    line('Loyd thinks with', me.hosted ? me.model : `${me.model}${me.gpu ? ' on ' + me.gpu : ''}, on this computer${p.kind === 'node' ? `, using ${p.name}'s tools` : ''}`),
    line('You can', me.operator ? (me.changes ? 'change things here. Loyd asks before anything changes.' : 'look only. Changing things is off on this machine.') : 'look only. You are signed in read-only.'),
    i.url && /^https:\/\//.test(i.url) && el('p', {}, el('a', { href: i.url, target: '_blank', rel: 'noopener noreferrer' }, 'Open in Hi Hi')),
  ].filter(Boolean);
}
// ── the room: one project's tasks, talk and code in one place ─────────────────
// binsky 2027-01-01: "everything is a room", with tasks, a terminal and a code view inside it, and
// "combine as much as possible". The same tabs on a computer and a phone; the terminal sits beside
// them on a computer and one tap away on a phone. Tasks and code are open to Loyd (he can read them
// on the machine that keeps them); the talk is locked (sealed on people's devices, he can't).
const ROOM_TABS = [['tasks', 'Tasks'], ['talk', 'Talk'], ['code', 'Code']];
const isRoom = s => !!(s && s.project && !isWeek(s));
const roomTab = s => isRoom(s) && ROOM_TABS.some(([id]) => id === s.roomTab) && (s.roomTab !== 'code' || canCode()) ? s.roomTab : 'tasks';
function roomBar(s) {
  const tabs = ROOM_TABS.filter(([id]) => id !== 'code' || canCode());
  return el('div', { class: 'room-tabs', role: 'tablist', 'aria-label': `${s.title}'s room` },
    ...tabs.map(([id, name]) => el('button', { type: 'button', role: 'tab', 'aria-selected': String(roomTab(s) === id),
      onclick: () => { if (roomTab(s) !== id) { s.roomTab = id; keep(); drawDetail(); } } }, name)),
    phone.matches && el('button', { type: 'button', role: 'tab', 'aria-selected': 'false', onclick: () => show('term') }, 'Terminal'));
}
// Which side of the line each tab is on, said plainly every time.
function roomNote(s, p, tab) {
  if (tab === 'talk') return el('p', { class: 'room-note' }, el('span', { class: 'lock-tag' }, 'Locked'),
    ' Sealed on the devices of the people in the room. Loyd and this computer can’t read it, so he can’t help here.');
  if (tab === 'code' && me.desk) return el('p', { class: 'room-note' }, el('span', { class: 'open-tag' }, 'Yours'),
    ' Your code folders on this computer, as you see them. Loyd himself can’t reach them. Edit changes a file here, as you; Claude works on a copy when you ask.');
  const where = p.kind === 'local' ? (me.hosted ? 'your own copy in Hi Hi' : 'this computer') : p.name;
  return el('p', { class: 'room-note' }, el('span', { class: 'open-tag' }, 'Open to Loyd'),
    tab === 'code' ? ' Files on a machine Loyd can reach. He can read them and help; this view only looks.'
      : ` Kept on ${where}. Loyd can read it and help.`);
}
// The code button and /code: in a project, its room's Code tab; on a machine, the wide view.
function codeFor(s) {
  if (!isRoom(s)) return openCode(s);
  if (s !== cur) open(s.place, { id: s.project, name: s.title });
  cur.roomTab = 'code'; keep(); drawDetail(); show('detail');
}
function roomRedraw() { const b = $('detail'); b.dataset.drawn = ''; if (cur) drawDetail(); }
function drawRoomTab(s, p, box, tab) {
  // Talk and Code hold what you were reading: they redraw only when the tab, or the room, changes.
  const lv = levelOf(s);
  const mark = [s.key, tab, tab === 'talk' ? JSON.stringify(s.room || null) : '', lv ? lv.label + lv.words : ''].join('|');
  if (box.dataset.drawn === mark) return;
  box.dataset.drawn = mark; box.dataset.key = s.key;
  const view = el('div', { class: 'room-' + tab }), claude = tab === 'code' && el('div', {});
  box.replaceChildren(...[el('h2', {}, s.title), levelStrip(lv), roomBar(s), roomNote(s, p, tab), claude, view].filter(Boolean));
  box.scrollTop = 0;
  if (tab === 'code') { if (typeof drawClaude === 'function') drawClaude(s, claude); return openCode(s, view); }
  drawTalk(s, p, view);
}
async function drawTalk(s, p, view) {
  const got = s.room;
  if (!got) return view.replaceChildren(el('p', { class: 'meta' }, 'Looking for its room…'));
  if (!got.rooms) return view.replaceChildren(el('p', { class: 'meta' }, `${p.name} doesn't keep rooms, so this project has no talk.`));
  if (!got.room || inApp || !window.locked) return view.replaceChildren(roomBlock(s) || el('p', { class: 'meta' }, 'No room here.'));
  view.replaceChildren(el('p', { class: 'meta' }, 'Opening the room…'));
  let ready = false;
  try {
    ready = await window.locked.ready();
    if (ready && await window.locked.openIn(got.room.board, view)) return;
  } catch { /* falls through to the way in */ }
  if (!view.isConnected) return;
  if (ready) return view.replaceChildren(el('p', {}, `This window holds your room keys, but can't open ${s.title}'s room yet.`),
    el('p', { class: 'hint' }, 'If someone just let you in, check the room on your phone first, then come back to this tab.'));
  const keys = el('div', {});
  view.replaceChildren(el('p', {}, `${s.title} has a room, but this window doesn't hold your room keys yet.`),
    el('p', { class: 'hint' }, 'Open your rooms here once, with the recovery code from the Loyd app. Then the talk shows in this tab.'), keys);
  if (window.lockedRooms) window.lockedRooms(keys, () => { if (view.isConnected) drawTalk(s, p, view); });
}
function drawDetail(wait) {
  const s = cur, box = $('detail'), p = places.get(s.place), i = s.info;
  if (s.work && work && work.here) { box.dataset.drawn = ''; document.body.dataset.room = ''; return drawWork(box); }
  const tab = roomTab(s);
  drawLevel();
  document.body.dataset.room = isRoom(s) ? tab : '';
  $('views').querySelector('[data-view="detail"]').textContent = isRoom(s) ? 'Room' : 'Details';
  if (tab !== 'tasks') return drawRoomTab(s, p, box, tab);
  box.dataset.drawn = '';
  if (typeof code !== 'undefined' && code && code.box && !code.box.isConnected) code = null;
  if (!s.project) {
    return box.replaceChildren(...[el('h2', {}, p.name),
      el('p', { class: 'desc' }, { local: me.hosted ? 'Your own projects.' : `Commands run in ${p.acts}.`, hive: 'Projects kept in Hi Hi.', node: p.shared ? 'Shared with you in Hi Hi. What you add here, the people on it can see.' : p.service ? serviceAbout(p) : 'Another Loyd you connected.' }[p.kind]),
      goBar(s, p),
      el('div', { class: 'quick' },
        p.glance && p.glance.length > 0 && el('button', { type: 'button', onclick: () => { show('term'); check(); } }, 'Check this machine'),
        p.kind === 'local' && me.operator && el('button', { type: 'button', onclick: () => form('New project', [['name', 'Name']], 'Create', v => addProject(v.name)) }, 'New project'),
        p.service === 'google' && me.operator && el('button', { type: 'button', onclick: () => connectGoogle(p) }, 'Sign in again'),
        p.kind === 'node' && me.operator && el('button', { type: 'button', onclick: () => forget(p) }, 'Disconnect')),
      el('h3', {}, 'Sharing and resources'), ...resources(s, p),
    ].filter(Boolean));
  }
  if (!i) return box.replaceChildren(...[el('h2', {}, s.title), levelStrip(levelOf(s)), isRoom(s) && roomBar(s), goBar(s, p), el('p', { class: s.infoErr ? 'err' : 'desc' }, s.infoErr || wait || ''),
    s.infoErr && el('div', { class: 'quick' }, el('button', { type: 'button', onclick: () => refreshProject(s) }, 'Try again'))].filter(Boolean));
  const can = new Set(i.can), left = i.tasks.filter(t => t.status !== 'done'), done = i.tasks.length - left.length;
  const card = (title, meta, text, more) => {
    const d = el('details', { class: 'card' }, el('summary', {}, title), el('p', { class: 'meta' }, meta), el('p', {}, text));
    if (more) d.addEventListener('toggle', async () => {
      if (!d.open || d.full) return; d.full = true;
      try { d.lastElementChild.textContent = (await api('memory' + q({ place: s.place, id: s.project, what: more }))).text || text; } catch { d.full = false; }
    });
    return d;
  };
  const head = (t, tool, fields, make) => el('h3', {}, t, can.has(tool) && el('button', { type: 'button', onclick: () =>
    form(t.replace(/s$/, '').replace(/^/, 'Add to ').replace(/^Add to (\w+)$/, (_, w) => ({ Task: 'New task', Note: 'New note', Memory: 'Something to remember' }[w] || w)), fields, 'Save', make) }, 'Add'));
  const top = box.dataset.key === s.key ? box.scrollTop : 0;
  const n = st => left.filter(t => t.status === st).length, h = i.handoffs[0];
  const tally = [left.length && `${left.length} open`, n('doing') && `${n('doing')} doing`, n('blocked') && `${n('blocked')} blocked`,
    done && `${done} done`].filter(Boolean).join(' · ') || 'no tasks yet';
  box.replaceChildren(...[
    el('h2', {}, i.name), levelStrip(levelOf(s)), isRoom(s) && roomBar(s), el('p', { class: 'meta' }, `${p.name} · ${i.status} · ${tally}`),
    isRoom(s) && roomNote(s, p, 'tasks'),
    seenLine(s),
    goBar(s, p),
    i.description && el('p', { class: 'desc' }, i.description),
    h && el('p', { class: 'stands' }, el('span', { class: 'meta' }, `Where it stands, ${h.agent} ${h.date}: `), h.next || h.title),
    isWeek(s) && el('h3', {}, 'This week'), isWeek(s) && weekBlock(s, false),
    isWeek(s) && el('h3', {}, 'Outside'), isWeek(s) && skyBlock(),
    ...i.stops.map(x => el('div', { class: 'stop' }, el('b', {}, x.title), el('p', {}, x.text))),
    head('Tasks', 'create_task', [['title', 'What needs doing']], v => write('create_task', v, v.title)),
    ...left.map(t => taskRow(s, t, can)),
    !left.length && el('p', { class: 'meta' }, 'Nothing open.'),
    done > 0 && el('details', { class: 'card done-list', open: !!s.doneOpen, ontoggle: e => { s.doneOpen = e.currentTarget.open; } }, el('summary', { class: 'meta' }, `${done} done`),
      ...i.tasks.filter(t => t.status === 'done').map(t => taskRow(s, t, can))),
    head('Memory', 'create_project_memory', [['title', 'Short title'], ['content', 'The fact', true]], v => write('create_project_memory', v, v.content)),
    ...i.memory.map(m => card(m.title, m.updated, m.text, String(m.id))),
    !i.memory.length && el('p', { class: 'meta' }, 'Nothing saved yet.'),
    head('Notes', 'create_project_note', [['text', 'Note', true]], v => write('create_project_note', v, v.text)),
    ...i.notes.map(n => card(n.text.split('\n')[0].slice(0, 90), `${n.author} ${n.date}`.trim(), n.text, 'note:' + n.id)),
    !i.notes.length && el('p', { class: 'meta' }, 'No notes.'),
    i.handoffs.length > 0 && el('h3', {}, 'Where it stands'), ...i.handoffs.map(h => card(h.title, `${h.agent} ${h.date}`, h.next ? 'Next: ' + h.next : 'No next step written.')),
    i.gaps.length > 0 && el('h3', {}, 'Waiting on a person'), ...i.gaps.map(g => el('p', { class: 'card' }, g)),
    el('h3', {}, 'Sharing and resources'), ...resources(s, p),
  ].filter(Boolean));
  box.dataset.key = s.key; box.scrollTop = top;
}

// One tap hands a task to Loyd; another takes it back. Hi Hi decides whether it may.
async function giveTask(s, t, doneWhen) {
  const giving = s.giving || (s.giving = new Set());
  if (giving.has(t.id)) return;
  giving.add(t.id); if (s === cur) drawDetail();
  let r;
  try {
    const x = (await api('tool', { place: s.place, name: 'give_to_loyd', args: { task_id: t.id, ...(doneWhen ? { done_when: doneWhen } : t.loyd ? { back: true } : {}) } })).text;
    try { r = JSON.parse(x); } catch { r = { error: x }; }
  } catch (x) { r = { error: x.message }; }
  giving.delete(t.id);
  if (r.error) { if (s === cur) drawDetail(); if (doneWhen) throw new Error(r.error); row(s, 'bad', r.error); return; }
  const now = s.info && s.info.tasks.find(x => x.id === t.id);  // the list may have reloaded meanwhile
  if (now) now.loyd = r.with_loyd;
  s.infoNo = (s.infoNo || 0) + 1;                            // and one still on its way is out of date
  if (s === cur) drawDetail();
  row(s, 'note', doneWhen ? 'Saved. Loyd will check his work against that.' : `${t.title}: ${r.next}`);
  if (r.warning && !doneWhen) row(s, 'note', r.warning);
  refreshProject(s, true); loadWork();
  if (r.with_loyd && r.needs_done_when && !doneWhen && s === cur && !$('dialog').open)
    form('How will Loyd know it\'s done?', [['done', 'Done when…', true]], 'Save', v => giveTask(s, t, v.done),
      'Loyd has the task. One line helps him finish it, like "the page loads on a phone". Cancel to skip.');
}
// ── dialogs ──────────────────────────────────────────────────────────────────
function dialog(title, ...kids) {
  $('dialog').replaceChildren(el('form', { method: 'dialog' }, el('h2', {}, title), ...kids, el('div', { class: 'btns' }, el('button', {}, 'Close'))));
  $('dialog').showModal();
}
function form(title, fields, verb, make, hint) {
  const err = el('p', { class: 'err', role: 'alert' }), go = el('button', { class: 'go' }, verb);
  const f = el('form', {}, el('h2', {}, title), hint && el('p', { class: 'hint' }, hint),
    ...fields.map(([name, label, long, type]) => el('label', {}, label,
      el(long ? 'textarea' : 'input', { name, required: true, ...(long ? { rows: 4 } : { type: type || 'text' }), autocomplete: 'off', spellcheck: !type }))),
    err, el('div', { class: 'btns' }, el('button', { type: 'button', onclick: () => $('dialog').close() }, 'Cancel'), go));
  f.addEventListener('submit', async e => {
    e.preventDefault(); go.disabled = true; err.textContent = '';
    try { await make(Object.fromEntries([...new FormData(f)].map(([k, v]) => [k, v.trim()]))); $('dialog').close(); }
    catch (x) { err.textContent = x.message; } finally { go.disabled = false; }
  });
  $('dialog').replaceChildren(f); $('dialog').showModal();
}
// ── connect a service ────────────────────────────────────────────────────────
// binsky 2027-01-01: "connect to service... Hi can be suggested just like in the schedule...
// could even piggyback on Google's tasks". One button, one list; each service opens its own
// few steps, and once connected it is a place like any other (services.py on the server).
const SERVICES = [
  { id: 'hihi', name: 'Hi Hi', about: 'A project someone shared with you, with its tasks, notes and memory.', tag: 'Suggested', go: () => connectHihi() },
  { id: 'google', name: 'Google Tasks', about: 'Your Google task lists. Free; needs a one-time Google setup.', go: () => connectGoogle() },
  { id: 'todoist', name: 'Todoist', about: 'Your Todoist projects. Free plan works; paste one token.', go: () => connectTodoist() },
  { id: 'machine', name: 'A machine running Loyd', about: 'Your server, Tokyo7 or a friend\'s box, with its address and token.', go: () => connectMachine() },
];
const serviceAbout = p => `Your ${p.label} lists. Tasks you add or tick here change in ${p.label} too; a task there is open or done.`;

function connectPicker() {
  const can = SERVICES.filter(x => !me.hosted || x.id === 'hihi');
  dialog('Connect a service', el('p', { class: 'hint' }, 'Its lists show here as projects, next to your own. Keys stay on this computer.'),
    el('div', { class: 'picks' }, ...can.map(x => el('button', { type: 'button', class: 'service' + (x.tag ? ' suggested' : ''),
      onclick: e => { e.preventDefault(); $('dialog').close(); x.go(); } },
      el('b', {}, x.name), x.tag && el('span', { class: 'tag' }, x.tag), el('span', { class: 'meta' }, x.about)))));
}
function connected(p) { places.set(p.id, p); open(p.id); show('term'); loadPlace(p); }

function connectMachine() {
  form('Connect a machine', [['name', 'Name'], ['url', 'Address', false, 'url'], ['token', 'Token', false, 'password']], 'Connect',
    async v => connected(await api('places', v)),
    'Any machine running Loyd: your server, Tokyo7, a friend\'s box. The address looks like https://loyd.example.com/mcp/. The token stays on this computer.');
}
function connectHihi() {
  form('Connect to Hi Hi', [['token', 'Project key', false, 'password']], 'Connect', async v => connected(await api('places', v)),
    'For a project someone shared with you. Sign in at hihilabs.xyz/workers/link/, choose "Get a partner key" for the project, and paste it here. It stays on this computer; your own projects are not sent.');
}
function connectTodoist() {
  form('Connect Todoist', [['token', 'API token', false, 'password']], 'Connect',
    async v => connected(await api('places', { service: 'todoist', token: v.token })),
    'In Todoist open Settings, Integrations, Developer, and copy the API token. It stays on this computer and goes only to Todoist.');
}
// Google wants its own sign-in: the person's browser goes there and comes back to this box.
function connectGoogle(again) {
  const err = el('p', { class: 'err', role: 'alert' }), go = el('button', { class: 'go' }, again ? 'Sign in again' : 'Sign in with Google');
  const field = (name, label, type) => el('label', {}, label, el('input', { name, required: !again, type: type || 'text', autocomplete: 'off', spellcheck: false }));
  const steps = el('ol', { class: 'hint steps' },
    el('li', {}, 'At console.cloud.google.com make a project (free), and turn on the Google Tasks API for it.'),
    el('li', {}, 'Google Auth Platform: fill in the app name and your email, choose External, add yourself as a test user. Then Publish the app, or Google signs you out every 7 days.'),
    el('li', {}, 'Clients: Create client, type Desktop app. Copy its client ID and secret into here.'));
  const f = el('form', {}, el('h2', {}, again ? `Sign in to ${again.name} again` : 'Connect Google Tasks'),
    again ? el('p', { class: 'hint' }, 'Google asks you again in your browser. The lists and tasks here stay as they are.') : steps,
    !again && field('client_id', 'Client ID'), !again && field('client_secret', 'Client secret', 'password'),
    err, el('div', { class: 'btns' }, el('button', { type: 'button', onclick: () => $('dialog').close() }, 'Cancel'), go));
  f.addEventListener('submit', async e => {
    e.preventDefault(); go.disabled = true; err.textContent = '';
    try {
      const v = Object.fromEntries([...new FormData(f)].map(([k, x]) => [k, x.trim()]));
      const r = await api('services/start', { service: 'google', ...v, back: location.origin, place: again ? again.id : '' });
      googleWait(r, again);
    } catch (x) { err.textContent = x.message; go.disabled = false; }
  });
  $('dialog').replaceChildren(f); $('dialog').showModal();
}
function googleWait(r, again) {
  const err = el('p', { class: 'err', role: 'alert' }), pasted = el('input', { autocomplete: 'off', spellcheck: false, placeholder: 'http://127.0.0.1…' });
  let timer = 0;
  const done = p => {
    clearTimeout(timer); $('dialog').close();
    if (again) { places.set(p.id, { ...places.get(p.id), ...p }); loadPlace(places.get(p.id)); if (cur) refreshProject(cur); }
    else connected(p);
  };
  const check = async () => {
    if (!$('dialog').open) return;
    try {
      const w = await api('services/wait' + q({ state: r.state }));
      if (w.place) return done(w.place);
      if (w.error) { err.textContent = w.error; return; }
    } catch (x) { err.textContent = x.message; return; }
    timer = setTimeout(check, 2000);
  };
  const f = el('form', {}, el('h2', {}, 'Sign in with Google'),
    el('p', {}, 'Google opens in your browser. Say yes there, and this window carries on by itself.'),
    el('p', {}, el('a', { class: 'button go', href: r.url, target: '_blank', rel: 'noopener noreferrer' }, 'Open Google')),
    el('p', { class: 'hint' }, 'Google may say it hasn\'t verified the app: it is your own, so pick Continue.'),
    el('label', {}, 'On a phone, or the browser said it can\'t connect? Paste the address it shows here.', pasted),
    err, el('div', { class: 'btns' }, el('button', { type: 'button', onclick: () => $('dialog').close() }, 'Cancel'), el('button', { class: 'go' }, 'Use that address')));
  f.addEventListener('submit', async e => {
    e.preventDefault(); err.textContent = '';
    if (!pasted.value.trim()) { err.textContent = 'Paste the address first, or finish in the browser.'; return; }
    try { const w = await api('services/finish', { state: r.state, pasted: pasted.value.trim() }); if (w.place) done(w.place); else if (w.error) err.textContent = w.error; }
    catch (x) { err.textContent = x.message; }
  });
  $('dialog').replaceChildren(f); $('dialog').showModal();
  $('dialog').addEventListener('close', () => clearTimeout(timer), { once: true });
  timer = setTimeout(check, 2000);
}
$('add-service').addEventListener('click', connectPicker);

function forget(p) {
  dialog(`Disconnect ${p.name}?`, el('p', {}, 'Its projects leave this window. Nothing changes on that machine.'),
    el('button', { type: 'button', class: 'go', onclick: async () => {
      $('dialog').close();
      try {
        await api('places/remove', { place: p.id });
        const gone = [...sessions.values()].filter(s => s.place === p.id);
        places.delete(p.id);
        open('local');
        gone.forEach(closeTab); drawPlaces();
      } catch (x) { row(cur, 'bad', x.message); }
    } }, 'Disconnect'));
}

$('add-phone').addEventListener('click', async () => {
  try {
    const r = await api('phone', {});
    if (!r.url) return dialog('Loyd on your phone', el('p', {}, 'First give this computer a private address your phone can open. On this computer, run:'),
      el('pre', {}, el('code', {}, 'hihi-window phone')), el('p', { class: 'hint' }, 'It uses Tailscale, so only your own devices can reach it.'));
    dialog('Loyd on your phone', el('p', {}, 'With Tailscale on, point the phone\'s camera at this. ' +
        `With the Loyd app it links the app, signs you in${r.boards ? ' and pairs your rooms' : ''}; without it, Loyd opens in the browser.`),
      r.qr && el('img', { src: r.qr, alt: 'QR code that opens Loyd on your phone' }),
      el('p', { class: 'hint' }, `Or open ${r.url} and type this code. It works once, for 10 minutes.`), el('p', { class: 'bigcode' }, r.code),
      el('p', { class: 'hint' }, 'Then, in Chrome\'s menu, pick Add to Home screen to keep it as an app.'),
      el('p', { class: 'hint' }, 'Use the hihi app? ', el('a', { target: '_blank', rel: 'noopener noreferrer',
        href: 'https://hihilabs.xyz/device/remote/?url=' + encodeURIComponent(r.url) }, 'Add it to the hihi app'), ' and it is there under Remote work.'));
  } catch (x) { dialog('Loyd on your phone', el('p', { class: 'err' }, x.message)); }
});

// ── the idea board ───────────────────────────────────────────────────────────
const VERDICT = { worth: 'Worth doing', maybe: 'Maybe', weak: 'Weak' };
// The desktop window's Ideas tab opens this page as /#ideas: the board is the whole page, and the
// home for rooms, on this Loyd's own sign-in (no Hi Hi account).
const ideasPage = location.hash === '#ideas';
const STATE = { new: 'New', shelved: 'Shelved', used: 'Used', passed: 'Passed' };
let openIdea = null, ideaTimer = 0;            // the idea on screen (null: the list)

function board(...kids) {
  $('board').replaceChildren(...kids.filter(Boolean));
  if (!$('board').open) { if (ideasPage) $('board').show(); else $('board').showModal(); }
}
const boardHead = (title, back) => el('div', { class: 'board-head' },
  back && el('button', { type: 'button', onclick: showIdeas }, 'Back'), el('h2', {}, title),
  !ideasPage && el('button', { type: 'button', onclick: () => $('board').close() }, 'Close'));
$('board').addEventListener('close', () => { clearTimeout(ideaTimer); openIdea = null; if (ideasPage) showIdeas(); });

// Share: in the Loyd app it goes to a person or a locked board; elsewhere to the phone's share sheet.
const inApp = / MyHiHi/.test(navigator.userAgent);
const plain = i => [i.title, i.thought !== i.title && i.thought, i.link].filter(Boolean).join('\n');
async function shareIdeas(rows, all, button) {
  const pick = i => ({ title: i.title, thought: i.thought, link: i.link });
  if (inApp) {
    location.href = `myhihi://share?${all ? 'all' : 'idea'}=` + encodeURIComponent(JSON.stringify(all ? rows.map(pick) : pick(rows[0])));
    return;
  }
  const text = rows.map(plain).join('\n\n');
  try {
    if (navigator.share) await navigator.share({ text });
    else { await navigator.clipboard.writeText(text); button.textContent = 'Copied'; }
  } catch { /* they closed the share sheet */ }
}

async function showIdeas() {
  clearTimeout(ideaTimer); openIdea = null;
  let list;
  try { list = (await api('ideas')).ideas; } catch (x) { return board(boardHead('Ideas'), el('p', { class: 'err' }, x.message)); }
  const err = el('p', { class: 'err', role: 'alert' });
  const text = el('textarea', { rows: 3, placeholder: 'A thought, a link, or both', 'aria-label': 'New idea' });
  const drop = el('form', {}, text, err, el('button', { class: 'go' }, 'Drop it'));
  drop.addEventListener('submit', async e => {
    e.preventDefault(); err.textContent = '';
    const link = (/https?:\/\/\S+/.exec(text.value) || [''])[0];
    try {
      const { id } = await api('ideas/add', { link, thought: text.value.replace(link, '').trim() });
      await api('ideas/check', { id }).catch(() => {});
      await showIdea(id);
    } catch (x) { err.textContent = x.message; }
  });
  board(boardHead('Ideas'), me.operator && drop,
    ...list.map(i => el('button', { type: 'button', class: 'idea-row', onclick: () => showIdea(i.id) },
      el('span', { class: 'nm' }, i.title),
      el('span', { class: 'meta' }, [i.checking ? 'Checking' : VERDICT[i.verdict], STATE[i.status], i.due && 'Due'].filter(Boolean).join(' · ')))),
    !list.length && el('p', { class: 'meta' }, 'Nothing here yet. Drop the first one.'),
    me.operator && el('div', { class: 'quick' }, el('button', { type: 'button', onclick: pairPhone }, 'Pair a phone for rooms')),
    list.length > 0 && el('div', { class: 'quick' }, el('button', { type: 'button', onclick: async e => {
      const button = e.currentTarget;
      try {
        const rows = [];
        for (const i of list) rows.push(await api('idea' + q({ id: i.id })));
        await shareIdeas(rows, true, button);
      } catch (x) { err.textContent = x.message; }
    } }, 'Share all ideas')),
    roomsBlock());
}

// Rooms (the word for shared places, binsky 2027-01-01; "boards" is dropped): where this Loyd's projects talk. Sealed on each phone, so until the window
// can open them (gui/locked.js, window.lockedRooms) this lists what the server knows without a key.
function roomsBlock() {
  const box = el('section', { id: 'idea-rooms' }, el('h3', {}, 'Rooms'));
  if (window.lockedRooms) { const list = el('div', {}); box.append(list); window.lockedRooms(list); return box; }
  api('rooms').then(r => {
    if (!r.rooms.length) return box.append(el('p', { class: 'meta' },
      'No rooms yet. A room is a sealed place for one project, shared with the people you pick. Make one from the project in the Loyd app on your phone.'));
    box.append(...r.rooms.map(x => el('div', { class: 'card' }, el('b', {}, x.name || 'A project'),
      el('p', { class: 'meta' }, [`${x.notes} note${x.notes === 1 ? '' : 's'}`, `${x.people} ${x.people === 1 ? 'person' : 'people'}`, x.last && `last ${x.last}`].filter(Boolean).join(' · ')))),
      el('p', { class: 'meta' }, 'Sealed, so they open in the Loyd app on your phone for now.'));
  }).catch(x => box.append(el('p', { class: 'err' }, x.message)));
  return box;
}

// The Loyd app's locked boards can live on this Loyd: a code here, typed in the app.
async function pairPhone() {
  let c;
  try { c = await api('boards/code', {}); } catch (x) { return dialog('Pair a phone', el('p', { class: 'err' }, x.message)); }
  dialog('Pair a phone', el('p', {}, 'In the Loyd app, open Rooms, choose Use my own Loyd, and type:'),
    el('p', { class: 'code' }, c.code),
    el('p', { class: 'meta' }, `Works once, for ${c.minutes} minutes.` +
      (c.tailscale ? ' Through Tailscale the app needs no code at all.' : '')));
}

async function showIdea(id) {
  clearTimeout(ideaTimer);
  let i;
  try { i = await api('idea' + q({ id })); } catch (x) { return board(boardHead('Ideas', true), el('p', { class: 'err' }, x.message)); }
  const typed = openIdea === id && $('board').querySelector('textarea');
  const draft = typed ? typed.value : '', focused = typed && document.activeElement === typed;
  openIdea = id;
  const err = el('p', { class: 'err', role: 'alert' });
  const act = async send => {
    err.textContent = '';
    try { await send(); await showIdea(id); } catch (x) { err.textContent = x.message; }
  };
  const said = (label, text) => text && el('div', {}, el('h3', {}, label), el('p', {}, text));
  const noteBox = el('textarea', { rows: 2, placeholder: 'Add a note', 'aria-label': 'Add a note', value: draft });
  const noteForm = el('form', {}, noteBox, el('button', {}, 'Add note'));
  noteForm.addEventListener('submit', e => { e.preventDefault(); noteBox.value.trim() && act(() => api('ideas/note', { id, text: noteBox.value })).then(() => { const b = $('board').querySelector('textarea'); if (b && !err.textContent) b.value = ''; }); });
  const revisit = el('input', { type: 'date', value: i.revisit_on, onchange: e => act(() => api('ideas/set', { id, revisit_on: e.target.value })) });
  const link = /^https?:\/\//.test(i.link) && el('p', {}, el('a', { href: i.link, target: '_blank', rel: 'noopener noreferrer' }, i.link));
  board(boardHead(i.title, true), link, i.thought && i.thought !== i.title && el('p', {}, i.thought),
    i.checking ? el('p', { class: 'meta' }, 'Loyd is checking it. This can take a few minutes.') :
      i.verdict ? el('div', { class: 'card' }, el('b', {}, VERDICT[i.verdict]), el('p', {}, i.summary), said('Why', i.why),
        said('Not confirmed', i.unsure), said('Plan', i.plan),
        el('p', { class: 'meta' }, `An opinion from ${i.checked_by}, not a fact check.`)) : null,
    i.check_note && el('p', { class: 'err' }, i.check_note),
    el('p', { class: 'meta' }, `Status: ${STATE[i.status]}`),
    el('div', { class: 'quick' }, el('button', { type: 'button', onclick: e => shareIdeas([i], false, e.currentTarget) }, 'Share'),
      window.locked && el('button', { type: 'button', onclick: () => shareToRoom(i) }, 'Share to a room')),
    me.operator && el('div', { class: 'quick' },
      !i.checking && el('button', { type: 'button', onclick: () => act(() => api('ideas/check', { id })) }, i.verdict ? 'Check again' : 'Check it'),
      i.status !== 'shelved' && el('button', { type: 'button', onclick: () => act(() => api('ideas/set', { id, status: 'shelved' })) }, 'Shelve'),
      i.status !== 'passed' && el('button', { type: 'button', onclick: () => act(() => api('ideas/set', { id, status: 'passed' })) }, 'Pass'),
      el('button', { type: 'button', onclick: () => useIdea(i) }, 'Make a task'),
      el('button', { type: 'button', onclick: () => dialog('Delete this idea?', el('p', {}, 'Its notes go too.'),
        el('button', { type: 'button', class: 'go', onclick: async () => {
          $('dialog').close();
          try { await api('ideas/remove', { id }); showIdeas(); } catch (x) { err.textContent = x.message; }
        } }, 'Delete')) }, 'Delete')),
    me.operator && i.status === 'shelved' && el('label', {}, 'Look again on ', revisit),
    err, el('h3', {}, 'Notes'), ...i.notes.map(n => el('div', { class: 'card' },
      el('p', {}, n.text), el('p', { class: 'meta' }, `${n.author} ${new Date(n.created * 1000).toLocaleDateString()}`))),
    me.operator && noteForm);
  if (focused) noteBox.focus();
  if (i.checking) ideaTimer = setTimeout(() => openIdea === id && showIdea(id), 4000);
}

// Share to a room (binsky 2027-01-01: rooms are the one way to share). The idea goes in sealed, as
// a note of kind "idea" (the phone shows it as talk), and the idea keeps a note of where it went.
async function shareToRoom(i) {
  const L = window.locked;
  try {
    if (!await L.ready()) return dialog('Share to a room', el('p', {}, 'This window needs your room keys first.'),
      el('p', { class: 'hint' }, 'On the Ideas page, under Rooms, choose Open my rooms here and type the recovery code from the Loyd app.'));
    const rooms = (await L.boards()).filter(b => b.readable);
    const err = el('p', { class: 'err', role: 'alert' });
    const send = async (board, name) => {
      err.textContent = '';
      try {
        await L.post(board, { v: 1, kind: 'idea', text: plain(i), url: /^https?:\/\//.test(i.link) ? i.link : '', title: i.title,
          reply_to: null, at: new Date().toISOString() });
        if (me.operator) await api('ideas/note', { id: i.id, text: `Shared to the room ${name}.` }).catch(() => {});
        dialog('Shared', el('p', {}, `"${i.title}" is in ${name}.`),
          el('div', { class: 'quick' }, el('button', { type: 'button', onclick: () => { $('dialog').close(); L.open(board); } }, 'Open the room')));
        if (openIdea === i.id) showIdea(i.id);
      } catch (x) { err.textContent = x.message; }
    };
    const name = el('input', { name: 'room', placeholder: 'A new room\u2019s name', 'aria-label': 'New room name', autocomplete: 'off', value: i.title.slice(0, 80) });
    const go = async () => {
      err.textContent = '';
      try { const id = await L.createRoom(name.value); await L.boards(); await send(id, name.value.trim()); } catch (x) { err.textContent = x.message; }
    };
    name.addEventListener('keydown', e => { if (e.key === 'Enter') { e.preventDefault(); go(); } });
    const make = el('div', { class: 'new-room' }, el('h3', {}, 'Or a new room'), name,
      el('div', { class: 'quick' }, el('button', { type: 'button', class: 'go', onclick: go }, 'Make it and share')));
    dialog('Share to a room', el('p', { class: 'hint' }, 'Everyone in the room sees it. It stays sealed: only their devices can read it.'),
      rooms.length > 0 && el('h3', {}, 'Your rooms'),
      ...rooms.map(b => el('button', { type: 'button', class: 'idea-row', onclick: () => send(b.id, b.name) }, el('span', { class: 'nm' }, b.name))),
      !rooms.length && el('p', { class: 'meta' }, 'No rooms yet. Make one for it:'), make, err);
  } catch (x) { dialog('Share to a room', el('p', { class: 'err' }, x.message)); }
}

function useIdea(i) {
  const list = (places.get('local').projects || []).filter(p => p.status === 'active');
  dialog('Make it a task on', el('div', { class: 'quick' }, ...list.map(p => el('button', { type: 'button', onclick: async () => {
    $('dialog').close();
    try { await api('ideas/use', { id: i.id, project: p.id }); loadPlace(places.get('local')); showIdea(i.id); }
    catch (x) { board(boardHead('Ideas', true), el('p', { class: 'err' }, x.message)); }
  } }, p.name))), !list.length && el('p', {}, 'Make a project first.'));
}
$('show-ideas').addEventListener('click', showIdeas);

// One thing to do now, without waiting for the model.
$('show-today').addEventListener('click', async () => {
  let t;
  try { t = await api('today'); } catch (x) { return dialog('What next', el('p', { class: 'err' }, x.message)); }
  const e = t.next_event, k = t.one_task;
  dialog('What next',
    e ? el('p', {}, `${e.title}, ${e.starts}${e.location ? ', ' + e.location : ''}`) : el('p', { class: 'meta' }, 'Nothing on the calendar in the next day.'),
    t.next_reminder && el('p', {}, `${t.next_reminder.text}, ${t.next_reminder.next}`),
    t.next_alarm && el('p', { class: 'meta' }, `Phone alarm ${t.next_alarm}`),
    k ? el('p', {}, el('b', {}, k.title), el('span', { class: 'meta' }, ` ${k.project}`)) : el('p', { class: 'meta' }, 'No open tasks.'),
    ...t.events.filter(x => !e || x.id !== e.id).map(x => el('p', { class: 'meta' }, `${x.starts} ${x.title}`)),
    el('p', { class: 'hint' }, 'Head full? Tell Loyd "dump" and then everything on your mind.'));
});

// Reminders, alarms and habits. The phone rings them; here they are ticked off or removed.
const REPEATS = { daily: 'every day', weekdays: 'weekdays', weekly: 'every week' };
async function showReminders() {
  let t;
  try { t = await api('reminders'); } catch (x) { return dialog('Reminders and habits', el('p', { class: 'err' }, x.message)); }
  const act = async (id, what) => {
    try { await api('reminders/set', { id, what }); } catch (x) { return dialog('Reminders and habits', el('p', { class: 'err' }, x.message)); }
    if (inApp) location.href = 'myhihi://sync';
    showReminders();
  };
  const row = r => el('div', { class: 'card' },
    el('p', {}, el('b', {}, r.text), r.kind === 'habit' && r.streak > 0 && el('span', {}, ` 🔥 ${r.streak}`)),
    el('p', { class: 'meta' }, [r.kind, REPEATS[r.repeat], r.done_today ? 'done today' : r.next && `next ${r.next}`].filter(Boolean).join(' · ')),
    me.operator && el('div', { class: 'quick' },
      !r.done_today && el('button', { type: 'button', onclick: () => act(r.id, 'done') }, 'Done'),
      el('button', { type: 'button', onclick: () => act(r.id, 'cancel') }, 'Remove')));
  dialog('Reminders and habits', ...t.reminders.map(row),
    !t.reminders.length && el('p', { class: 'meta' }, 'Nothing set. Try "remind me to stretch at 3pm".'),
    el('p', { class: 'hint' }, t.phone),
    inApp && el('div', { class: 'quick' }, el('button', { type: 'button', onclick: () => { location.href = 'myhihi://phone'; } }, 'Phone calendar and alarms')));
}
$('show-reminders').addEventListener('click', showReminders);

// Loyd's memory file. Export saves a checked copy where you like; Restore puts one back after
// backing up what is there, so a restore can be undone too.
const size = n => n < 1048576 ? `${Math.max(1, Math.round(n / 1024))} KB` : `${(n / 1048576).toFixed(1)} MB`;
const WHY = { 'before-update': 'before an update', 'before-restore': 'before a restore', 'by-hand': 'made by hand' };
const why = w => WHY[w] || (/^before-v\d+$/.test(w) ? 'before his memory changed shape' : w);
const redo = (...a) => { if ($('dialog').open) $('dialog').close(); dialog(...a); };
async function sent(r) {
  if (!r.ok) throw new Error((await r.json().catch(() => ({}))).error || `Loyd answered ${r.status}.`);
  return r;
}
async function post(path, body, type) {
  try { return await sent(await fetch('/api/' + path, { method: 'POST', headers: { 'Content-Type': type, 'X-Hihi': '1' }, body })); }
  catch (x) { throw x instanceof TypeError ? new Error("Can't reach Loyd on your computer.") : x; }
}
async function exportMemory() {
  try {
    const r = await post('brain/export', '{}', 'application/json');
    const name = (/filename="([^"]+)"/.exec(r.headers.get('Content-Disposition') || '') || [])[1] || 'loyd-memory.db';
    saveBlob(name, await r.blob());
  } catch (x) { redo("Loyd's memory", el('p', { class: 'err' }, x.message)); }
}
function saveBlob(name, blob) {
  if (window.MyHiHiSave) {             // in the Loyd app: a WebView can't download a blob: link, so the app saves it
    const f = new FileReader();
    f.onload = () => MyHiHiSave.save(name, blob.type || 'application/octet-stream', String(f.result).split(',')[1] || '');
    f.onerror = () => MyHiHiSave.failed();
    return f.readAsDataURL(blob);
  }
  const a = el('a', { href: URL.createObjectURL(blob), download: name });
  document.body.append(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(a.href), 60000);
}
function askRestore(what, send) {
  const go = el('button', { type: 'button', class: 'go', onclick: async () => {
    go.disabled = true;
    try {
      const r = await send(), c = r.counts || {};
      $('dialog').close();
      await start();
      showMemory(`Restored: ${c.projects || 0} projects, ${c.memories || 0} memories, ${c.tasks || 0} tasks.`
        + (r.backup ? ' What was there before is kept as a backup below.' : ''));
    } catch (x) { redo('Restore not done', el('p', { class: 'err' }, x.message), el('p', { class: 'hint' }, 'His memory was left as it was.')); }
  } }, 'Restore');
  redo("Restore Loyd's memory?", el('p', {}, `His memory becomes ${what}.`),
    el('p', { class: 'hint' }, 'What is there now is backed up first, so you can go back to it.'), go);
}
async function showMemory(note = '') {
  let b;
  try { b = await api('brain'); } catch (x) { return redo("Loyd's memory", el('p', { class: 'err' }, x.message)); }
  const c = b.counts || {};
  const file = el('input', { type: 'file', accept: '.db,.sqlite,.sqlite3', hidden: true, onchange: () => {
    const f = file.files[0];
    if (f) askRestore(`the file ${f.name}`, async () => (await post('brain/restore', f, 'application/octet-stream')).json());
  } });
  redo("Loyd's memory", note && el('p', {}, note),
    b.ok ? el('p', {}, `${c.projects || 0} projects, ${c.memories || 0} memories, ${c.tasks || 0} tasks, ${c.ideas || 0} ideas · ${size(b.bytes)}`)
      : el('p', { class: 'err' }, b.problem),
    el('p', { class: 'hint' }, 'All of it is one file on this computer. Export saves a copy wherever you choose: keep one on another device too.'),
    el('div', { class: 'quick' }, el('button', { type: 'button', onclick: exportMemory }, 'Export'),
      el('button', { type: 'button', onclick: () => file.click() }, 'Restore from a file'), file),
    el('h3', {}, 'Backups on this computer'),
    ...b.backups.map(k => el('div', { class: 'card' },
      el('p', {}, el('b', {}, k.made), ` · ${why(k.why)}`), el('p', { class: 'meta' }, `${size(k.bytes)} · version ${k.version}`),
      el('div', { class: 'quick' }, el('button', { type: 'button', onclick: () =>
        askRestore(`the backup from ${k.made}`, () => api('brain/restore', { backup: k.name })) }, 'Restore')))),
    !b.backups.length && el('p', { class: 'meta' }, 'None yet. One is made before every update.'),
    el('p', { class: 'hint' }, `File version ${b.version ?? '?'}; this Loyd knows up to ${b.latest}.`));
}
$('show-memory').addEventListener('click', () => showMemory());

// ── the window's log ─────────────────────────────────────────────────────────
// What went wrong lately, newest at the bottom, so nobody needs a terminal to find it.
const stamp = t => new Date(t * 1000).toLocaleString([], { month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit', second: '2-digit' });
const logLine = x => `${stamp(x.at)}  ${x.text}${x.times > 1 ? `  (×${x.times}, last ${stamp(x.last)})` : ''}`;
async function showLog() {
  let b;
  try { b = await api('log'); } catch (x) { return redo('Log', el('p', { class: 'err' }, x.message)); }
  const text = b.lines.map(logLine).join('\n');
  redo('Log',
    el('p', { class: 'hint' }, `What this window noted since ${stamp(b.since)}, newest at the bottom. Errors name the page that broke.`),
    b.lines.length ? el('pre', { class: 'log' }, text) : el('p', { class: 'meta' }, 'Nothing noted since then.'),
    el('div', { class: 'quick' },
      el('button', { type: 'button', onclick: () => showLog() }, 'Refresh'),
      b.lines.length && el('button', { type: 'button', onclick: () =>
        saveBlob(`hihi-window-log-${new Date().toISOString().slice(0, 10)}.txt`, new Blob([text + '\n'], { type: 'text/plain' })) }, 'Save')),
    el('p', { class: 'hint' }, 'It starts again when the window restarts, as an update does. Save keeps a copy. Everything, in a terminal: ',
      el('code', {}, b.full)));
  const pre = $('dialog').querySelector('pre.log');
  if (pre) pre.scrollTop = pre.scrollHeight;
}
$('show-log').addEventListener('click', () => showLog());

// ── theme ────────────────────────────────────────────────────────────────────
// theme.js keeps the choice on this device and draws it before the page shows.
function showTheme() {
  const T = window.hihiTheme, v = T.get();
  const pick = (dark) => el('div', { class: 'themes' }, ...T.THEMES.filter(t => t.dark === dark).map(t =>
    el('button', { type: 'button', class: 'theme', 'aria-pressed': String(v[dark ? 'dark' : 'light'] === t.id),
      onclick: () => { T.set(dark ? { dark: t.id, mode: v.mode === 'match' ? 'match' : 'dark' }
                                  : { light: t.id, mode: v.mode === 'match' ? 'match' : 'light' }); showTheme(); } },
      el('span', { class: 'look', 'data-theme': t.id, 'aria-hidden': 'true' }, el('i'), el('span', {}, el('b'), el('b'), el('b'))),
      el('span', {}, t.name, el('small', {}, t.about)))));
  const mode = (m, label) => el('button', { type: 'button', 'aria-pressed': String(v.mode === m),
    onclick: () => { T.set({ mode: m }); showTheme(); } }, label);
  dialog('Theme',
    el('div', { class: 'modes' }, mode('dark', 'Dark'), mode('light', 'Light'), mode('match', 'Match this device')),
    el('h3', {}, 'Dark'), pick(true),
    el('h3', {}, 'Light'), pick(false),
    el('p', { class: 'hint' }, 'Kept on this device, so your phone and computer can differ. "Match this device" follows its own light or dark setting.'));
}
$('show-theme').addEventListener('click', () => showTheme());

// ── phone screens ────────────────────────────────────────────────────────────
// On a phone the screens go one way: Projects, then a project's Details, then its Terminal.
// The arrow at the top and Android's Back step back the same way (Terminal to Details to
// Projects), and never out of the app by surprise. Each step deeper is one history entry.
const DEPTH = { side: 0, detail: 1, term: 2 };
const backTo = view => view === 'term' ? 'detail' : 'side';
function show(view, back = false) {
  const was = document.body.dataset.view;
  document.body.dataset.view = view;
  $('back').hidden = view === 'side';
  const to = backTo(view), label = to === 'detail' && cur ? `Back to ${cur.title}` : 'Back to projects';
  $('back').setAttribute('aria-label', label); $('back').title = label;
  if (view === 'term') { grow(); if (typeof drawLive === 'function' && cur) drawLive(); }
  if (view === 'detail' && cur && cur.project) drawSeen();
  if (!back && phone.matches && was !== view) {
    const st = history.state && history.state.view ? history.state : { view: 'side', n: 0 }, n = st.n || 0;
    if (DEPTH[view] > DEPTH[st.view]) history.pushState({ view, n: n + 1 }, '');
    else if (view === 'side') { if (n > 0) history.go(-n); else history.replaceState({ view, n: 0 }, ''); }
    else if (DEPTH[view] < DEPTH[st.view] && n >= 2) history.back();     // Details is the entry under Terminal
    else history.replaceState({ view, n }, '');
  }
}
for (const b of $('views').children) b.addEventListener('click', () => show(b.dataset.view));
$('back').addEventListener('click', () => { input.blur(); show(backTo(document.body.dataset.view)); });
addEventListener('popstate', e => {
  if ($('dialog').open) $('dialog').close();
  if ($('codeview').open) $('codeview').close();
  show((e.state && e.state.view) || 'side', true);
});

// ── go ───────────────────────────────────────────────────────────────────────
async function start() {
  me = await api('me' + q({ ahead: -new Date().getTimezoneOffset() }));
  if (window.locked) window.locked.reach = me.reach || '';       // room invites use the address friends can open
  const kept = me.prefs || {};
  unfolded = new Set(kept.open || []); seen = kept.seen || ''; work = null; loadWork.told = false;
  $('signin').hidden = true; $('app').hidden = false;
  if (window.locked && !inApp) window.locked.ready().catch(() => {});      // keys kept here let friends in from any page
  $('add-service').hidden = $('add-phone').hidden = !me.operator;
  if (me.hosted) {                       // no machine here: no shell, no other boxes (the picker offers Hi Hi only)
    $('mode').hidden = true;
    delete COMMANDS.check;
  }
  $('show-ideas').hidden = $('show-today').hidden = $('show-reminders').hidden = $('show-notes').hidden = !me.ideas;
  $('show-memory').hidden = !(me.keeps && me.operator);
  $('show-log').hidden = !me.operator;
  if (notesPage) {                       // the window's Notes tab (gui/notes.js): notes alone
    $('app').hidden = true; document.body.classList.add('notes-page');
    places.clear();
    for (const p of me.places) places.set(p.id, p);
    if (places.get('local')) loadPlace(places.get('local'), true);   // the notebook picker needs the projects
    if (me.ideas) showNotes();
    else { notesBox().show(); notesBox().replaceChildren(el('p', { class: 'meta' }, 'This Loyd keeps no notes. Notes need Loyd\'s own brain file on this box.')); }
    return;
  }
  if (ideasPage) {                       // the window's Ideas tab: the board alone
    $('app').hidden = true; document.body.classList.add('ideas-page');
    places.clear();
    for (const p of me.places) places.set(p.id, p);
    if (places.get('local')) loadPlace(places.get('local'));         // Make a task needs its projects
    if (me.ideas) showIdeas();
    else board(boardHead('Ideas'), el('p', { class: 'meta' }, 'This Loyd keeps no ideas. Ideas need Loyd\'s own brain file on this box.'));
    return;
  }
  places.clear();
  for (const s of sessions.values()) s.screen.remove();
  sessions.clear(); cur = null;
  for (const p of me.places) places.set(p.id, p);
  // The tabs you had, then any command still running from before.
  const tabs = (kept.tabs || []).filter(t => t && places.has(t.place));
  for (const t of tabs) open(t.place, t.project ? { id: t.project, name: t.title, cwd: t.cwd } : null, true);
  const on = tabs.find(t => t.on) || tabs[tabs.length - 1];
  if (on) open(on.place, on.project ? { id: on.project, name: on.title } : null); else open('local');
  if (phone.matches) show('side');
  for (const p of places.values()) loadPlace(p);
  if ([...places.values()].some(p => p.kind === 'hive')) loadWork();
  roomsKnown.clear(); roomsAsked = false;
  if (me.ideas) loadRooms();
  api('jobs').then(r => { for (const j of r.jobs) { const s = sessions.get(j.tab); if (s && !s.job) { row(s, 'you sh', el('span', { class: 'p' }, '$ '), j.command); follow(s, j.id); } } }).catch(() => {});
}
function pickApp(hash) {
  const missed = new URLSearchParams(location.search).has('noapp');
  history.replaceState(null, '', '/');
  const query = new URLSearchParams({ u: location.origin + '/', c: hash.get('a'),
    ...(/^[A-Za-z0-9-]+$/.test(hash.get('b') || '') ? { b: hash.get('b') } : {}) });
  // On Android an intent: link names the app itself, so Chrome and the camera's own viewer both hand it over
  // (a bare myhihi:// link is dropped by some of them). Without the app, Chrome loads this page again with ?noapp.
  const link = /Android/.test(navigator.userAgent)
    ? `intent://link?${query}#Intent;scheme=myhihi;package=xyz.hihilabs.own;S.browser_fallback_url=` +
      encodeURIComponent(location.origin + '/?noapp#' + hash) + ';end'
    : 'myhihi://link?' + query;
  return new Promise(done => {
    $('app').hidden = true; $('signin').hidden = false;
    $('signin-form').hidden = true;
    const box = el('div', { class: 'pick' },
      el('p', {}, 'Open this in the Loyd app? It links the app to this Loyd, signs you in' +
        (hash.get('b') ? ' and pairs your rooms.' : '.')),
      el('a', { class: 'go button', href: link }, 'Open in the Loyd app'),
      missed
        ? el('p', { class: 'hint' }, 'The app did not open. Install the Loyd app 0.10 or newer, then scan a fresh code.')
        : el('p', { class: 'hint' }, 'No app yet? Install the Loyd app first, then scan the code again.'),
      el('button', { type: 'button', onclick: async () => {
        box.remove(); $('signin-form').hidden = false;
        try { await signIn(hash.get('c')); await start(); } catch (x) { showSignIn(x.message); }
        done(true);
      } }, 'Use Loyd in this browser instead'));
    $('signin').append(box);
  });
}

// A texted or emailed invite to a room: #j=<invite>&k=<secret>&f=<fingerprint>. Only the Loyd app can use it
// (the keys live there), so this page hands it over, or points at the app first. Nothing is sent from here.
function joinPage(hash) {
  history.replaceState(null, '', '/');                 // the secret has no business in the history
  const link = 'myhihi://join?' + new URLSearchParams({ u: location.origin + '/', j: hash.get('j'), k: hash.get('k'), f: hash.get('f') });
  $('app').hidden = true; $('signin').hidden = false;
  $('signin-form').hidden = true;
  const get = el('p', { class: 'hint' }, 'No app yet? Install the Loyd app, then open the link again.');
  // The Loyd app is for Android; anywhere else the browser is the way in, so it goes first.
  const android = /Android/i.test(navigator.userAgent);
  const inBrowser = window.locked && el('button', { type: 'button', class: android ? null : 'go',
    onclick: () => window.locked.joinHere(hash, $('signin')) }, android ? 'Join in this browser instead' : 'Join in this browser');
  // The app's own link does nothing on a computer or an iPhone, so those see the one button that works.
  const box = el('div', { class: 'pick' },
    el('p', {}, 'You\'re invited to a room. Only the people in it can read it. No account needed: you pick the name they see.'),
    ...(android ? [el('a', { class: 'go button', href: link }, 'Open in the Loyd app'), get, inBrowser] : [inBrowser]));
  $('signin').append(box);
  if (android) fetch('/api/app').then(r => r.ok ? r.json() : {}).then(r => {
    if (r.app && /^my-hihi-[0-9.]+\.apk$/.test(r.app.file)) get.replaceChildren('No app yet? ', el('a', { href: r.app.file, download: '' }, 'Get the Loyd app ' + r.app.version),
      ', install it, then open the invite link again.');
  }).catch(() => {});
}

(async () => {
  document.querySelectorAll('.logo').forEach(drawLogo);
  if ('serviceWorker' in navigator && !/HiHiWindow/.test(navigator.userAgent)) navigator.serviceWorker.register('sw.js').catch(() => {});
  const hash = new URLSearchParams(decodeURIComponent(location.hash).replace(/^#/, ''));
  if (/^[0-9a-f-]{36}$/.test(hash.get('j') || '') && /^[A-Za-z0-9_-]{43}$/.test(hash.get('k') || '')
      && /^[0-9a-f]{64}$/.test(hash.get('f') || '')) return joinPage(hash);
  const m = /^[A-Za-z0-9-]+$/.test(hash.get('c') || '') && [null, hash.get('c')];
  // The phone code scanned with the camera: offer the Loyd app first. Nothing is used until a tap.
  if (m && /^[A-Za-z0-9-]+$/.test(hash.get('a') || '') && !inApp && await pickApp(hash)) return;
  if (m) {
    history.replaceState(null, '', '/');               // a used code has no business in the history
    try { await signIn(m[1]); } catch (x) {
      try { await start(); } catch { showSignIn(x.message); }
      return;
    }
  }
  try { await start(); } catch (x) {
    // Someone who has only rooms here (joined from a browser) sees their rooms, not a sign-in form.
    if (window.lockedGuest && await window.lockedGuest($('signin'))) { $('app').hidden = true; $('signin').hidden = false; return; }
    showSignIn(x.message === 'Signed out.' ? '' : x.message);
  }
})();
