// The Hi Hi window. Plain JavaScript, no build step. Everything from a project, a machine or
// Loyd goes on the page as text, never as HTML: a note on a far project must not run here.
'use strict';

const LOGO = `   _   _ _   _   _ _
  | | | (_) | | | (_)
  | |_| |_  | |_| |_
  |  _  | | |  _  | |
  |_| |_|_| |_| |_|_|`;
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
  } catch { throw new Error("Can't reach Hi Hi on your computer."); }
  const data = await r.json().catch(() => ({}));
  if (r.status === 401 && path !== 'login') { showSignIn(); throw new Error('Signed out.'); }
  if (!r.ok) throw new Error(data.error || `Hi Hi answered ${r.status}.`);
  return data;
}
const q = o => '?' + new URLSearchParams(o);

// ── state ────────────────────────────────────────────────────────────────────
let me = null;
const places = new Map();       // id -> {id, name, kind, acts, state, projects, shell, glance, can, error}
const sessions = new Map();     // key -> a terminal: one per project, or per machine
let cur = null, showAll = false;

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
$('signout').addEventListener('click', async () => { await api('logout', {}).catch(() => {}); location.replace('/'); });

// ── places and projects (left) ───────────────────────────────────────────────
async function loadPlace(p) {
  p.state = 'busy'; drawPlaces();
  try {
    Object.assign(p, await api('place' + q({ place: p.id })), { state: 'up', error: '' });
  } catch (x) { p.state = 'down'; p.error = x.message; }
  drawPlaces(); drawStatus();
  if (cur && cur.place === p.id) { drawMode(); if (!cur.project) drawDetail(); }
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
      el('button', { type: 'button', class: 'place-head' + (here && !cur.project ? ' on' : ''), title: `Open a terminal on ${p.name}`,
        onclick: () => { open(p.id); show('term'); } },
        el('span', { class: 'dot ' + p.state }), p.name,
        el('span', { class: 'n' }, p.state === 'busy' ? '…' : p.state === 'up' && all.length ? String(shown.length) : '')),
      p.state === 'down' && el('div', { class: 'place-msg' }, p.error + ' ',
        el('button', { type: 'button', onclick: () => loadPlace(p) }, 'Try again')),
      p.state === 'up' && !shown.length && el('div', { class: 'place-msg' },
        want ? 'No match here.' : all.length ? 'No active projects. All shows the rest.' :
          p.can && p.can.length ? 'No projects yet.' : 'Shares its tools, not its projects.'),
      ...shown.map(x => el('button', { type: 'button', title: x.client ? `${x.name} (${x.client})` : x.name,
        class: 'proj' + (here && cur.project === x.id ? ' on' : '') + (x.status !== 'active' ? ' quiet' : ''),
        onclick: () => { open(p.id, x); show('term'); } },
        el('span', { class: 'nm' }, x.name),
        x.blocked > 0 && el('span', { class: 'ct blocked', title: `${x.blocked} blocked` }, '!' + x.blocked),
        x.open > 0 && el('span', { class: 'ct', title: `${x.open} open` }, String(x.open)))));
  }));
  box.scrollTop = top;
}
$('filter').addEventListener('input', drawPlaces);
$('show-all').addEventListener('click', () => {
  showAll = !showAll; $('show-all').setAttribute('aria-pressed', showAll); drawPlaces();
});

// ── terminals (middle) ───────────────────────────────────────────────────────
function open(placeId, project = null) {
  const key = placeId + '/' + (project ? project.id : '');
  let s = sessions.get(key);
  const p = places.get(placeId);
  if (!s) {
    s = { key, place: placeId, project: project && project.id, title: project ? project.name : p.name, mode: 'loyd',
      cwd: '', past: [], at: 0, draft: '', chat: null, turns: [], info: null,
      screen: el('div', { class: 'screen', tabIndex: 0, role: 'log' }) };
    sessions.set(key, s);
    $('screens').append(s.screen);
    welcome(s, p);
  }
  if (cur && cur !== s) cur.draft = $('input').value;
  cur = s;
  $('input').value = s.draft;
  for (const o of sessions.values()) o.screen.hidden = o !== s;
  drawPlaces(); drawTabs(); drawMode(); drawStatus(); grow();
  if (s.project) refreshProject(s); else drawDetail();
  if (!phone.matches) $('input').focus();
  s.screen.scrollTop = s.screen.scrollHeight;
}

function welcome(s, p) {
  const about = s.project ? `Loyd has read what is written down about ${s.title}.` :
    p.shared ? 'A project shared with you in Hi Hi. What you add here, the people on it can see.' :
    p.kind === 'node' ? `Loyd can look around ${p.name}. Commands that change it are yours to run.` :
      p.kind === 'hive' ? 'Your Hi Hi projects. Pick one, or ask across all of them.' :
        me.hosted ? 'Loyd keeps your projects, tasks and notes here.' : `Loyd works here with ${me.model}, on this machine only.`;
  row(s, 'note', about + '\nType to ask him. Type / for commands.');
}

function closeTab(s) {
  if (s.chat) api('stop', { chat: s.chat }).catch(() => {});
  s.screen.remove(); sessions.delete(s.key);
  if (cur === s) {
    cur = null; $('input').value = '';
    const next = [...sessions.values()].pop();
    if (next) { const p = places.get(next.place); open(next.place, next.project ? { id: next.project, name: next.title } : null, p); }
    else open('local');
  } else drawTabs();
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
}

function drawMode() {
  if (!cur) return;
  const p = places.get(cur.place) || {};
  if (cur.mode === 'sh' && p.state === 'up' && !p.shell) cur.mode = 'loyd';
  $('mode').textContent = cur.mode === 'sh' ? 'Shell $' : 'Loyd >';
  $('mode').className = cur.mode;
  $('mode').disabled = p.state === 'up' && !p.shell;
  $('input').placeholder = cur.mode === 'sh' ? `A command for ${p.acts || p.name}` : cur.project ? `Ask about ${cur.title}` : 'Ask Loyd';
  $('send').textContent = cur.busy ? 'Stop' : 'Send';
}
$('mode').addEventListener('click', () => { cur.mode = cur.mode === 'sh' ? 'loyd' : 'sh'; drawMode(); drawStatus(); $('input').focus(); });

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
function out(s, text) { return row(s, refused(text) ? 'bad' : 'out', clean(text)); }

// Loyd's answers: code blocks, bullets, bold and `code`. Nothing else is needed.
function inline(text) {
  return text.split(/(`[^`\n]+`|\*\*[^*\n]+\*\*)/).map(t =>
    /^`.+`$/.test(t) ? el('code', {}, t.slice(1, -1)) : /^\*\*.+\*\*$/.test(t) ? el('b', {}, t.slice(2, -2)) : t);
}
function prose(text) {
  const kids = [];
  text.split(/```[^\n]*\n?/).forEach((part, i) => {
    if (i % 2) { kids.push(el('pre', {}, part.replace(/\n$/, ''))); return; }
    for (const block of part.split(/\n{2,}/)) {
      const lines = block.split('\n').filter(l => l.trim());
      if (!lines.length) continue;
      if (lines.every(l => /^\s*[-*] /.test(l))) kids.push(el('ul', {}, ...lines.map(l => el('li', {}, ...inline(l.replace(/^\s*[-*] /, ''))))));
      else kids.push(el('p', {}, ...inline(lines.join('\n').replace(/^#+ /gm, ''))));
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
  try {
    let r = await api('shell', { place: s.place, command, cwd: s.cwd });
    if (r.confirm) {
      busy(s, false);
      if (!await askFirst(s, r.confirm)) return;
      busy(s, true, 'Running');
      r = await api('shell', { place: s.place, command, cwd: s.cwd, confirmed: true });
    }
    if (r.cwd) { s.cwd = r.cwd; drawStatus(); }
    busy(s, false);
    if (r.text) out(s, r.text); else if (r.cwd) row(s, 'note', r.cwd);
  } catch (x) { busy(s, false); row(s, 'bad', x.message); }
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

async function askLoyd(s, text) {
  busy(s, true, 'Loyd is thinking');
  let answer = null;
  s.abort = new AbortController();
  try {
    const r = await fetch('/api/chat', { method: 'POST', signal: s.abort.signal, headers: { 'Content-Type': 'application/json', 'X-Hihi': '1' },
      body: JSON.stringify({ place: s.place, project: s.project, text, history: s.turns.slice(-3) }) });
    if (r.status === 401) { showSignIn(); return; }
    if (!r.ok) throw new Error((await r.json().catch(() => ({}))).error || `Hi Hi answered ${r.status}.`);
    const rd = r.body.pipeThrough(new TextDecoderStream()).getReader();
    let buf = '', tool = null;
    for (;;) {
      const { value, done } = await rd.read();
      if (done) break;
      buf += value;
      const lines = buf.split('\n'); buf = lines.pop();
      for (const l of lines) {
        const ev = JSON.parse(l);
        if (ev.kind === 'start') s.chat = ev.chat;
        else if (ev.kind === 'tool') {
          const args = Object.entries(ev.args || {}).map(([k, v]) => k === 'command' ? v : `${k}=${typeof v === 'string' ? v : JSON.stringify(v)}`).join(' ');
          tool = el('details', {}, el('summary', {}, `${ev.name} ${args}`.trim()));
          row(s, 'step', tool);
        } else if (ev.kind === 'result') { if (tool) tool.append(el('pre', {}, clean(ev.text))); }
        else if (ev.kind === 'confirm') {
          askFirst(s, ev, `Loyd wants to do this in ${ev.where}. Allow it?`).then(ok => api('answer', { chat: ev.chat, id: ev.id, ok }))
            .catch(x => row(s, 'bad', x.message));
        } else if (ev.kind === 'answer') { answer = ev.text; row(s, 'ans', ...prose(ev.text)); }
        else if (ev.kind === 'note') row(s, 'note', ev.text);
        else if (ev.kind === 'error') row(s, 'bad', ev.text);
      }
    }
    if (answer) s.turns.push({ q: text, a: answer });
    if (answer && inApp) location.href = 'myhihi://sync';
  } catch (x) { row(s, x.name === 'AbortError' ? 'note' : 'bad', x.name === 'AbortError' ? 'Stopped.' : x.message || 'The connection dropped.'); }
  if (s.dropAsk) s.dropAsk();
  s.chat = null; busy(s, false);
  if (s.project) refreshProject(s);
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
  check: ['', 'Disk, memory, graphics card and containers here', () => check()],
  tools: ['', 'List the tools Loyd has here', async () => {
    const s = cur;
    try {
      const t = (await api('tools' + q({ place: s.place }))).tools;
      out(s, t.map(x => `${x.name}${x.args.length ? '  ' + x.args.join(', ') : ''}\n    ${x.about}`).join('\n'));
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
  clear: ['', 'Clear this terminal', () => { cur.screen.replaceChildren(); cur.turns = []; }],
  help: ['', 'What you can type', () => row(cur, 'out',
    Object.entries(COMMANDS).map(([k, [a, d]]) => `/${k} ${a}`.padEnd(26) + d).join('\n') +
    '\n\n' + 'Ctrl+K'.padEnd(26) + 'Find a project' + (me.hosted ? '' :
    '\n' + '!<command>'.padEnd(26) + 'Run one shell command from here\n' + 'Ctrl+J'.padEnd(26) + 'Switch between Loyd and the shell' +
    '\n\nEach shell command runs on its own, so programs that take over the screen (vim, top) don\'t work here.'))],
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

async function find(words) {
  const s = cur;
  if (!words) return row(s, 'bad', 'Find what? /find <words>');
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
    for (const p of parts) row(s, 'out', el('b', {}, p.name.replace(/^ops_/, '').replace(/_/g, ' ')), '\n', clean(p.text));
  } catch (x) { busy(s, false); row(s, 'bad', x.message); }
}

// ── the line you type on ─────────────────────────────────────────────────────
const input = $('input');
function grow() { input.style.height = 'auto'; input.style.height = input.scrollHeight + 2 + 'px'; suggest(); }

async function submit() {
  const s = cur;
  if (s.busy) {
    if (s.chat) api('stop', { chat: s.chat }).catch(() => {});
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
  if (/^\/[a-z]*$/.test(v)) picks = Object.entries(COMMANDS).filter(([k]) => ('/' + k).startsWith(v)).map(([k, [a, d]]) => ({ v: `/${k}` + (a ? ' ' : ''), b: `/${k}`, d, go: !a }));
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
input.addEventListener('focus', () => document.body.classList.add('typing'));
input.addEventListener('blur', () => document.body.classList.remove('typing'));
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
async function refreshProject(s) {
  if (s === cur && !s.info) drawDetail('Loading…');
  try { s.info = await api('project' + q({ place: s.place, id: s.project })); s.infoErr = ''; }
  catch (x) { s.infoErr = x.message; }
  if (s === cur) drawDetail();
}

const MARK = { todo: '[ ]', doing: '[>]', blocked: '[!]', done: '[x]' };
function drawDetail(wait) {
  const s = cur, box = $('detail'), p = places.get(s.place), i = s.info;
  if (!s.project) {
    return box.replaceChildren(...[el('h2', {}, p.name),
      el('p', { class: 'desc' }, { local: me.hosted ? 'Your own projects.' : `Commands run in ${p.acts}.`, hive: 'Projects kept in Hi Hi.', node: p.shared ? 'Shared with you in Hi Hi. What you add here, the people on it can see.' : 'Another Loyd you connected.' }[p.kind]),
      el('div', { class: 'quick' },
        p.glance && p.glance.length > 0 && el('button', { type: 'button', onclick: () => { show('term'); check(); } }, 'Check this machine'),
        p.kind === 'local' && me.operator && el('button', { type: 'button', onclick: () => form('New project', [['name', 'Name']], 'Create', v => addProject(v.name)) }, 'New project'),
        p.kind === 'node' && me.operator && el('button', { type: 'button', onclick: () => forget(p) }, 'Disconnect')),
    ].filter(Boolean));
  }
  if (!i) return box.replaceChildren(el('h2', {}, s.title), el('p', { class: s.infoErr ? 'err' : 'desc' }, s.infoErr || wait || ''));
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
  box.replaceChildren(...[
    el('h2', {}, i.name), el('p', { class: 'meta' }, `${p.name} · ${i.status}`),
    i.description && el('p', { class: 'desc' }, i.description),
    i.url && /^https:\/\//.test(i.url) && el('p', {}, el('a', { href: i.url, target: '_blank', rel: 'noopener noreferrer' }, 'Open in Hi Hi')),
    s.infoErr && el('p', { class: 'err' }, s.infoErr),
    ...i.stops.map(x => el('div', { class: 'stop' }, el('b', {}, x.title), el('p', {}, x.text))),
    head('Tasks', 'create_task', [['title', 'What needs doing']], v => write('create_task', v, v.title)),
    ...left.map(t => el('div', { class: 'task' },
      can.has('update_task') ? el('button', { type: 'button', class: 'st ' + t.status, title: `${t.status}. Tap to change.`, 'aria-label': `${t.title}: ${t.status}. Change`, onclick: () => moveTask(s, t) }, MARK[t.status] || '[ ]')
        : el('span', { class: 'st ' + t.status, title: t.status }, MARK[t.status] || '[ ]'),
      el('span', { class: 'tt' }, t.title, t.due && el('span', { class: 'meta' }, `  due ${t.due}`)))),
    !left.length && el('p', { class: 'meta' }, 'Nothing open.'), done > 0 && el('p', { class: 'meta' }, `${done} done`),
    head('Memory', 'create_project_memory', [['title', 'Short title'], ['content', 'The fact', true]], v => write('create_project_memory', v, v.content)),
    ...i.memory.map(m => card(m.title, m.updated, m.text, String(m.id))),
    !i.memory.length && el('p', { class: 'meta' }, 'Nothing saved yet.'),
    head('Notes', 'create_project_note', [['text', 'Note', true]], v => write('create_project_note', v, v.text)),
    ...i.notes.map(n => card(n.text.split('\n')[0].slice(0, 90), `${n.author} ${n.date}`.trim(), n.text, 'note:' + n.id)),
    !i.notes.length && el('p', { class: 'meta' }, 'No notes.'),
    i.handoffs.length > 0 && el('h3', {}, 'Where it stands'), ...i.handoffs.map(h => card(h.title, `${h.agent} ${h.date}`, h.next ? 'Next: ' + h.next : 'No next step written.')),
    i.gaps.length > 0 && el('h3', {}, 'Waiting on a person'), ...i.gaps.map(g => el('p', { class: 'card' }, g)),
  ].filter(Boolean));
  box.dataset.key = s.key; box.scrollTop = top;
}

function moveTask(s, t) {
  dialog(`Task: ${t.title}`, el('div', { class: 'quick' }, ...['todo', 'doing', 'blocked', 'done'].map(st =>
    el('button', { type: 'button', class: st === t.status ? 'go' : '', onclick: async () => {
      $('dialog').close();
      const r = await runTool(s, 'update_task', { task_id: t.id, status: st });
      if (r !== null && refused(r)) row(s, 'bad', r);
      refreshProject(s); loadPlace(places.get(s.place));
    } }, { todo: 'To do', doing: 'Doing', blocked: 'Blocked', done: 'Done' }[st]))));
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
$('add-place').addEventListener('click', () => form('Connect a machine', [
  ['name', 'Name'], ['url', 'Address', false, 'url'], ['token', 'Token', false, 'password']], 'Connect', async v => {
  const p = await api('places', v);
  places.set(p.id, p); open(p.id); show('term'); loadPlace(p);
}, 'Any machine running Loyd: your server, Tokyo7, a friend\'s box. The address looks like https://loyd.example.com/mcp/. The token stays on this computer.'));

$('add-hihi').addEventListener('click', () => form('Connect to Hi Hi', [
  ['token', 'Project key', false, 'password']], 'Connect', async v => {
  const p = await api('places', v);
  places.set(p.id, p); open(p.id); show('term'); loadPlace(p);
}, 'For a project someone shared with you. Sign in at hihilabs.xyz/workers/link/, choose "Get a partner key" for the project, and paste it here. It stays on this computer; your own projects are not sent.'));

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
    if (!r.url) return dialog('Hi Hi on your phone', el('p', {}, 'First give this computer a private address your phone can open. On this computer, run:'),
      el('pre', {}, el('code', {}, 'hihi-window phone')), el('p', { class: 'hint' }, 'It uses Tailscale, so only your own devices can reach it.'));
    dialog('Hi Hi on your phone', el('p', {}, 'With Tailscale on, point the phone\'s camera at this:'),
      r.qr && el('img', { src: r.qr, alt: 'QR code that opens Hi Hi on your phone' }),
      el('p', { class: 'hint' }, `Or open ${r.url} and type this code. It works once, for 10 minutes.`), el('p', { class: 'bigcode' }, r.code),
      el('p', { class: 'hint' }, 'Then, in Chrome\'s menu, pick Add to Home screen to keep it as an app.'),
      el('p', { class: 'hint' }, 'Use the hihi app? ', el('a', { target: '_blank', rel: 'noopener noreferrer',
        href: 'https://hihilabs.xyz/device/remote/?url=' + encodeURIComponent(r.url) }, 'Add it to the hihi app'), ' and it is there under Remote work.'));
  } catch (x) { dialog('Hi Hi on your phone', el('p', { class: 'err' }, x.message)); }
});

// ── the idea board ───────────────────────────────────────────────────────────
const VERDICT = { worth: 'Worth doing', maybe: 'Maybe', weak: 'Weak' };
const STATE = { new: 'New', shelved: 'Shelved', used: 'Used', passed: 'Passed' };
let openIdea = null, ideaTimer = 0;            // the idea on screen (null: the list)

function board(...kids) {
  $('board').replaceChildren(...kids.filter(Boolean));
  if (!$('board').open) $('board').showModal();
}
const boardHead = (title, back) => el('div', { class: 'board-head' },
  back && el('button', { type: 'button', onclick: showIdeas }, 'Back'), el('h2', {}, title),
  el('button', { type: 'button', onclick: () => $('board').close() }, 'Close'));
$('board').addEventListener('close', () => { clearTimeout(ideaTimer); openIdea = null; });

// Share: in the My Hi Hi app it goes to a person or a locked board; elsewhere to the phone's share sheet.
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
    list.length > 0 && el('div', { class: 'quick' }, el('button', { type: 'button', onclick: async e => {
      const button = e.currentTarget;
      try {
        const rows = [];
        for (const i of list) rows.push(await api('idea' + q({ id: i.id })));
        await shareIdeas(rows, true, button);
      } catch (x) { err.textContent = x.message; }
    } }, 'Share the board')));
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
    el('div', { class: 'quick' }, el('button', { type: 'button', onclick: e => shareIdeas([i], false, e.currentTarget) }, 'Share')),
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
const EVERY = { daily: 'every day', weekdays: 'weekdays', weekly: 'every week' };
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
    el('p', { class: 'meta' }, [r.kind, EVERY[r.repeat], r.done_today ? 'done today' : r.next && `next ${r.next}`].filter(Boolean).join(' · ')),
    me.operator && el('div', { class: 'quick' },
      !r.done_today && el('button', { type: 'button', onclick: () => act(r.id, 'done') }, 'Done'),
      el('button', { type: 'button', onclick: () => act(r.id, 'cancel') }, 'Remove')));
  dialog('Reminders and habits', ...t.reminders.map(row),
    !t.reminders.length && el('p', { class: 'meta' }, 'Nothing set. Try "remind me to stretch at 3pm".'),
    el('p', { class: 'hint' }, t.phone),
    inApp && el('div', { class: 'quick' }, el('button', { type: 'button', onclick: () => { location.href = 'myhihi://phone'; } }, 'Phone calendar and alarms')));
}
$('show-reminders').addEventListener('click', showReminders);

// ── phone screens ────────────────────────────────────────────────────────────
function show(view) { document.body.dataset.view = view; }
for (const b of $('views').children) b.addEventListener('click', () => show(b.dataset.view));

// ── go ───────────────────────────────────────────────────────────────────────
async function start() {
  me = await api('me' + q({ ahead: -new Date().getTimezoneOffset() }));
  $('signin').hidden = true; $('app').hidden = false;
  $('add-hihi').hidden = $('add-place').hidden = $('add-phone').hidden = !me.operator;
  if (me.hosted) {                       // no machine here: no shell, no other boxes
    $('add-place').hidden = $('mode').hidden = true;
    delete COMMANDS.check;
  }
  $('show-ideas').hidden = $('show-today').hidden = $('show-reminders').hidden = !me.ideas;
  places.clear();
  for (const s of sessions.values()) s.screen.remove();
  sessions.clear(); cur = null;
  for (const p of me.places) places.set(p.id, p);
  open('local');
  if (phone.matches) show('side');
  for (const p of places.values()) loadPlace(p);
}
(async () => {
  document.querySelectorAll('.logo').forEach(l => { l.textContent = LOGO; });
  if ('serviceWorker' in navigator && !/HiHiWindow/.test(navigator.userAgent)) navigator.serviceWorker.register('sw.js').catch(() => {});
  const m = /^#c=([A-Za-z0-9-]+)$/.exec(decodeURIComponent(location.hash));
  if (m) {
    history.replaceState(null, '', '/');               // a used code has no business in the history
    try { await signIn(m[1]); } catch (x) {
      try { await start(); } catch { showSignIn(x.message); }
      return;
    }
  }
  try { await start(); } catch (x) { showSignIn(x.message === 'Signed out.' ? '' : x.message); }
})();
