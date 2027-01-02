// The code view: a project's files and what changed, on a machine open to Loyd. It only looks
// (codeview.py). A project points at a folder on one of those machines; a machine opens at home.
// Uses app.js's el, api, q, places and me. File text goes on the page as text, never as HTML.
'use strict';

const MARKS = { new: 'new', changed: 'changed', gone: 'deleted', moved: 'moved', clash: 'conflict' };
let code = null;                        // {s, box, on, path, tab, list, tie}; null: closed
// Where it draws: a project's Code tab in its room (box), or the wide dialog (/code, a machine).
const codeBox = (c = code) => (c && c.box) || $('codeview');
// Your own folders on this computer, through the window's helper (loyd-work): "desk".
const DESK = { id: 'desk', name: 'Your computer', acts: 'your code folders', shell: true };
const openBoxes = () => [...(me && me.desk ? [DESK] : []), ...[...places.values()].filter(p => p.shell)];
const boxOf = id => id === 'desk' ? (me && me.desk ? DESK : null) : places.get(id);
const canCode = () => !!(me && me.operator && !me.hosted && openBoxes().length);
const upTo = path => path.replace(/\/[^/]+\/?$/, '') || '/';
const inside = (path, name) => path.replace(/\/$/, '') + '/' + name;

async function openCode(s, box = null) {
  const p = places.get(s.place) || {};
  if (!box && $('codeview').open) $('codeview').close();
  const c = code = { s, box, on: me && me.desk ? 'desk' : p.shell ? p.id : openBoxes()[0].id, path: s.cwd || '', tab: 'files', list: null, tie: null, n: 0 };
  if (!box) $('codeview').showModal();
  drawCode('Opening…');
  if (s.project) {
    try {
      const r = await api('code/folder' + q({ place: s.place, id: s.project }));
      if (code !== c) return;
      c.tie = r.folder;
      if (r.folder) { c.on = r.folder.on; c.path = r.folder.path; }
      if (r.gone) c.note = `This project's folder was on ${r.gone}, which isn't connected any more.`;
    } catch (x) { if (code === c) c.note = x.message; }
  }
  if (s.codeAt && boxOf(s.codeAt.on)) { c.on = s.codeAt.on; c.path = s.codeAt.path; }     // where you were last
  if (code === c) goTo(c.path);
}

const at = path => q({ on: code.on, path });
async function ask(answer, draw) {
  const c = code, n = ++c.n;
  drawCode('Loading…');
  try {
    const r = await answer;
    if (code === c && n === c.n) draw(r);
  } catch (x) { if (code === c && n === c.n) drawCode('', el('p', { class: 'err' }, x.message)); }
}
function goTo(path) {
  const c = code;
  c.tab = 'files'; c.file = '';
  return ask(api('code' + at(path)), r => { c.list = r; c.path = r.path; c.s.codeAt = { on: c.on, path: r.path }; drawCode('', hello()); });
}
function openFile(path) {
  code.tab = 'files'; code.file = path;
  return ask(api('code/file' + at(path)), r => drawCode('', fileBody(r)));
}
function openChanges() {
  code.tab = 'changes'; code.file = '';
  return ask(api('code/changes' + at(code.path)), r => drawCode('', ...changeBody(r)));
}

function hello() {
  const c = code, l = c.list;
  return el('p', { class: 'meta' }, l.unread ? "Pick a file. This repository belongs to another user, so git won't show its changes here."
    : l.root ? `Pick a file, or open Changes. ${l.changed ? `${l.changed} changed since the last commit.` : 'Nothing has changed since the last commit.'}`
      : 'Pick a file. This folder isn\'t in a git repository.');
}
function fileBody(r) {
  const edit = code.on === 'desk' && r.editable ? el('button', { type: 'button', title: 'Change this file on your computer', onclick: () => drawCode('', editBody(r)) }, 'Edit') : null;
  const name = el('h3', {}, r.path.split('/').pop(), ' ', el('span', { class: 'meta' }, size(r.size)), ' ', edit,
    code.on === 'desk' && r.editable === false && r.why ? el('span', { class: 'meta' }, ' ' + r.why) : null);
  if (r.text === null) return el('div', {}, name, el('p', { class: 'meta' }, 'Not a text file, so there is nothing to read here.'));
  const lines = r.text.replace(/\n$/, '').split('\n').length;
  return el('div', {}, name, r.cut && el('p', { class: 'meta' }, 'A long file: this is the first part.'),
    el('div', { class: 'src', tabIndex: 0 }, el('pre', { class: 'no', 'aria-hidden': 'true' }, Array.from({ length: lines }, (_, i) => i + 1).join('\n')), el('pre', {}, r.text)));
}
// Editing a file on your computer (Your computer only, through the helper). Save writes it only if
// nobody changed it since it was opened; Cancel leaves it as it was.
function editBody(r) {
  const c = code;
  const area = el('textarea', { class: 'src-edit', spellcheck: 'false', autocapitalize: 'off', autocomplete: 'off', 'aria-label': `Editing ${r.path}` });
  area.value = r.text;
  const err = el('p', { class: 'err', role: 'alert' });
  const saved = el('span', { class: 'meta', 'aria-live': 'polite' });
  area.addEventListener('keydown', e => {
    if (e.key === 'Tab' && !e.shiftKey && !e.ctrlKey && !e.metaKey) { e.preventDefault(); area.setRangeText('    ', area.selectionStart, area.selectionEnd, 'end'); }
    if ((e.ctrlKey || e.metaKey) && e.key === 's') { e.preventDefault(); save(); }
  });
  const save = async () => {
    err.textContent = ''; saved.textContent = 'Saving\u2026';
    try {
      const got = await api('code/save', { on: 'desk', path: r.path, text: area.value, was: r.sha });
      r.sha = got.sha; r.text = area.value; r.size = got.size;
      saved.textContent = 'Saved.';
    } catch (x) { saved.textContent = ''; err.textContent = x.message; }
  };
  requestAnimationFrame(() => area.focus());
  return el('div', { class: 'editing' },
    el('h3', {}, r.path.split('/').pop(), ' ', el('span', { class: 'open-tag' }, 'Editing'), ' ',
      el('button', { type: 'button', class: 'go', onclick: save }, 'Save'), ' ',
      el('button', { type: 'button', onclick: () => { if (area.value === r.text || confirm('Leave without saving?')) { if (code === c) drawCode('', fileBody(r)); } } }, 'Done'), ' ', saved),
    el('p', { class: 'meta' }, 'On your computer, as you. It saves only if the file hasn\u2019t changed since you opened it. Changes shows what you did.'),
    err, area);
}
const diffLine = t => el('span', { class: t[0] === '+' ? 'add' : t[0] === '-' ? 'del' : t.startsWith('@@') ? 'at' : '' }, t + '\n');
function changeBody(r) {
  if (!r.files.length && !r.new.length) return [el('p', { class: 'meta' }, 'Nothing has changed since the last commit.')];
  return [r.cut && el('p', { class: 'meta' }, 'A lot has changed: this is the first part.'),
    ...r.files.map(f => el('details', { class: 'card', open: r.files.length < 8 },
      el('summary', {}, f.name, ' ', f.text !== null && el('span', { class: 'add' }, `+${f.plus}`), ' ', f.text !== null && el('span', { class: 'del' }, `-${f.minus}`)),
      f.text === null ? el('p', { class: 'meta' }, 'Changed, but kept closed: this kind of file usually holds keys or passwords.')
        : el('pre', { class: 'src diff', tabIndex: 0 }, ...f.text.replace(/\n$/, '').split('\n').map(diffLine)))),
    r.new.length > 0 && el('h3', {}, 'New files'),
    ...r.new.map(n => el('button', { type: 'button', class: 'file', onclick: () => n.endsWith('/') ? goTo(inside(r.path, n.slice(0, -1))) : openFile(inside(r.path, n)) }, n))];
}

function drawCode(wait, ...body) {
  const c = code, l = c.list, box = boxOf(c.on) || {}, s = c.s;
  const here = l && l.path === c.path;
  const tied = c.tie && here && c.tie.on === c.on && c.tie.path === c.path;
  const tab = (id, text, go) => el('button', { type: 'button', 'aria-pressed': String(c.tab === id), disabled: !here || (id === 'changes' && !l.root), onclick: go }, text);
  const row = (r, go) => el('button', { type: 'button', class: 'file' + (r.dir ? ' dir' : ''), disabled: !r.dir && r.closed, title: r.closed ? 'Kept closed: usually holds keys or passwords' : r.name,
    'aria-current': String(c.file === inside(c.path, r.name)), onclick: go }, el('span', { class: 'nm' }, r.name + (r.dir ? '/' : '')), r.mark && el('span', { class: 'mark ' + r.mark }, MARKS[r.mark]));
  const view = codeBox(c);
  if (c.box && !c.box.isConnected) { code = null; return; }       // the room went to another tab
  const old = view.querySelector('.files'), top = old && old.dataset.path === c.path ? old.scrollTop : 0;
  const pick = el('select', { 'aria-label': 'Machine', onchange: e => { c.on = e.target.value; c.list = null; c.path = ''; goTo(''); } },
    ...openBoxes().map(p => el('option', { value: p.id, selected: p.id === c.on }, p.acts && p.acts.toLowerCase() !== p.name.toLowerCase() ? `${p.name} (${p.acts})` : p.name)));
  const files = el('div', { class: 'files' }, here && l.path !== '/' && row({ name: '..', dir: true }, () => goTo(upTo(l.path))),
    ...(here ? l.rows : []).map(r => row(r, () => r.dir ? goTo(inside(l.path, r.name)) : openFile(inside(l.path, r.name)))),
    here && l.more && el('p', { class: 'meta' }, 'More files than fit here.'));
  files.dataset.path = c.path;
  view.dataset.reading = String(!!c.file || c.tab === 'changes');
  view.classList.add('code-view');
  view.replaceChildren(...[
    c.box ? null
      : el('div', { class: 'board-head' }, el('h2', {}, `${s.title}: code`), el('button', { type: 'button', onclick: () => $('codeview').close() }, 'Close')),
    el('div', { class: 'code-bar' }, pick, el('span', { class: 'path' }, c.path || 'Home folder'), here && l.branch && el('span', { class: 'meta' }, `on ${l.branch}`)),
    el('div', { class: 'code-bar quick' }, tab('files', 'Files', () => goTo(c.path)), tab('changes', here && l.changed ? `Changes (${l.changed})` : 'Changes', openChanges),
      here && s.project && !tied && el('button', { type: 'button', onclick: keepFolder }, c.tie ? `Move ${s.title} to this folder` : `Use this folder for ${s.title}`),
      tied && el('span', { class: 'meta' }, `${s.title}'s folder`),
      here && el('button', { type: 'button', onclick: shellHere }, 'Shell here'),
      c.on === 'desk' && deskSwitch(),
      c.box && el('button', { type: 'button', onclick: () => openCode(s), title: 'The same, in a bigger window' }, 'Wider')),
    ...(c.note ? [el('p', { class: 'err' }, c.note)] : []),
    // Your own folders and the room's terminal come through the helper on your computer: say so when it's away.
    ...(me && me.operator && !me.hosted && !me.desk ? [el('p', { class: 'meta desk-away' }, 'Your computer isn\u2019t connected, so this shows only machines Loyd can reach. For your own code folders and the room\u2019s terminal, open Loyd Window on your computer once; it stays connected after that.')] : []),
    el('div', { class: 'code-main' }, files, el('div', { class: 'reader', 'aria-live': 'polite' }, ...(wait ? [el('p', { class: 'meta' }, wait)] : body.filter(Boolean))))].filter(Boolean));
  files.scrollTop = top;
}

async function keepFolder() {
  const c = code;
  try {
    const r = await api('code/folder', { place: c.s.place, id: c.s.project, on: c.on, path: c.path });
    c.tie = r.folder; c.note = '';
  } catch (x) { c.note = x.message; }
  if (code === c) drawCode('', hello());
}
// The terminal on your computer stays off until you switch it on here; the helper keeps the switch.
function deskSwitch() {
  const on = deskTerm();
  return el('button', { type: 'button', 'aria-pressed': String(on),
    title: on ? 'A real shell as you, in your code folders. Only your own sign-in gets it.' : 'Open the room\u2019s terminal on this computer, as you, in your code folders',
    onclick: async () => {
      const c = code;
      if (!on && !confirm('Switch on a terminal on this computer? It runs as you, in your code folders, and only your own sign-in to this window can use it. Friends never get it.')) return;
      try { me.desk = { ...me.desk, ...await api('desk', { terminal: !on }) }; c.note = ''; } catch (x) { c.note = x.message; }
      if (code === c) drawCode('', hello());
      drawMode();
    } }, on ? 'Terminal here: on' : 'Terminal here: off');
}
function shellHere() {
  const { s, on, path, box } = code;
  if (on === 'desk' && !deskTerm()) { code.note = 'Switch on the terminal here first (Terminal here: off).'; return drawCode('', hello()); }
  if (!box) $('codeview').close();
  if (on === 'desk' || s.place === on) open(s.place, s.project ? { id: s.project, name: s.title } : null); else open(on);
  cur.cwd = path; cur.mode = 'sh';
  drawMode(); drawStatus(); keep(); show('term');
  const L = isLive(cur) && LIVE.get(cur.key);
  if (L && L.id && (L.on === 'desk') === (on === 'desk')) type(L, `cd '${path.replace(/'/g, "'\\''")}'\r`);      // the live shell goes there too
  else if (!isLive(cur) && !phone.matches) $('input').focus();
}
$('codeview').addEventListener('close', () => {
  const was = code;
  if (!was || !was.box) code = null;
  $('codeview').replaceChildren();
  if (typeof roomRedraw === 'function') roomRedraw();                // the room's own Code tab picks up again
});
