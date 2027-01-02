// Notes of your own (binsky 2027-01-02: "notes nooklike features"). notes.py on the server.
// A list and the open note side by side on a wide screen, one after the other on a phone.
// Notebooks are your projects, or none (only you). Tags, pins, search, the trash, checklists you
// tick, [[links]] between notes with "Linked from", and Share to a room, one copy at a time.
// Text goes on the page as text (el), never as HTML, as everywhere in this window.
'use strict';

const notesPage = location.hash === '#notes';          // the desktop window's Notes tab
const N = { where: 'all', tag: '', find: '', trash: false, data: null, open: null, editing: false, timer: 0, dirty: false, level: 0 };
const NOTE_ONLY_YOU = 'Only you. Loyd doesn\u2019t read it, and it stays on this Loyd until you share it to a room.';
const noteWhere = n => n.project_id ? `In ${n.project || 'a project'}: one of the project\u2019s notes, so Loyd reads it with the project. Still only on this Loyd.` : NOTE_ONLY_YOU;
const when = t => { const d = new Date((t || 0) * 1000), now = new Date();
  return d.toDateString() === now.toDateString() ? d.toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' }) : d.toLocaleDateString([], { day: 'numeric', month: 'short', ...(d.getFullYear() !== now.getFullYear() ? { year: 'numeric' } : {}) }); };

function notesBox() {
  let box = $('notes');
  if (!box) { box = el('dialog', { id: 'notes', 'aria-label': 'Notes' }); document.body.append(box); box.addEventListener('close', notesClosed); }
  return box;
}
function notesClosed() {
  flushNote();
  if (notesPage) return showNotes();
  if (phone.matches && N.level > 0) { const n = N.level; N.level = 0; history.go(-n); }
  N.open = null; N.editing = false;
}
function notesDeeper(level) {                          // phone: Back steps out of a note, then out of Notes
  if (!phone.matches || notesPage || N.level >= level) return;
  while (N.level < level) { N.level += 1; history.pushState({ ...(history.state || {}), notes: N.level }, ''); }
}
addEventListener('popstate', e => {
  const box = $('notes');
  if (!box || !box.open || notesPage) return;
  const level = (e.state && e.state.notes) || 0;
  N.level = level;
  if (level < 2 && N.open) { flushNote(); N.open = null; N.editing = false; drawNotes(); }
  if (level < 1) box.close();
});

async function showNotes() {
  const box = notesBox();
  if (!box.open) { if (notesPage) box.show(); else box.showModal(); }
  notesDeeper(1);
  await loadNotes();
}
async function loadNotes() {
  try {
    N.data = await api('notes' + q({ in: N.where, tag: N.tag, find: N.find, trash: N.trash ? '1' : '' }));
    N.err = '';
  } catch (x) { N.data = N.data || { notes: [], notebooks: [], tags: [], trash: 0 }; N.err = x.message; }
  drawNotes();
}

// The list shows a note's words without its marks: no #, - [ ], ** or [[ ]].
const bare = t => t.replace(/(^|\s)#{1,3} /g, '$1').replace(/(^|\s)[-*] \[[ xX]\] /g, '$1\u2610 ').replace(/(^|\s)[-*] /g, '$1')
  .replace(/\*\*([^*]+)\*\*/g, '$1').replace(/\[\[([^\]]+)\]\]/g, '$1').replace(/```/g, '').replace(/\s+/g, ' ').trim();
function notesHead(title, back, close = true) {
  return el('div', { class: 'board-head' },
    back && el('button', { type: 'button', onclick: () => { if (phone.matches && N.level >= 2) history.back(); else closeNote(); } }, 'Back'),
    el('h2', {}, title),
    close && !notesPage && el('button', { type: 'button', onclick: () => $('notes').close() }, 'Close'));
}

function drawNotes() {
  const box = notesBox(), d = N.data || { notes: [], notebooks: [], tags: [], trash: 0 };
  const wide = !phone.matches;
  box.dataset.open = N.open ? 'note' : 'list';
  const list = el('div', { class: 'notes-list' }, notesHead('Notes', false), ...drawFilters(d),
    N.err && el('p', { class: 'err' }, N.err),
    N.trash && d.notes.length > 0 && me.operator && el('div', { class: 'quick' }, el('button', { type: 'button', onclick: () => noteAsk(
      'Empty the trash?', `${d.notes.length} note${d.notes.length === 1 ? '' : 's'} go for good. This can\u2019t be undone.`, 'Empty the trash',
      async () => { await api('notes/do', { what: 'empty' }); await loadNotes(); }) }, 'Empty the trash')),
    ...d.notes.map(n => el('button', { type: 'button', class: 'note-row' + (N.open && N.open.id === n.id ? ' on' : ''), onclick: () => openNote(n.id) },
      el('span', { class: 'nm' }, n.pinned ? el('span', { class: 'pin', title: 'Pinned' }, '\u25cf ') : null, n.title),
      n.snippet && el('span', { class: 'snip' }, clip(bare(n.snippet), 140)),
      el('span', { class: 'meta' }, [n.project || 'Only you', ...n.tags.map(t => '#' + t), n.shared && 'Shared', N.trash ? 'In the trash' : when(n.updated)].filter(Boolean).join(' \u00b7 ')))),
    !d.notes.length && !N.err && el('p', { class: 'meta' }, N.trash ? 'The trash is empty.' : N.find || N.tag || N.where !== 'all'
      ? 'No notes here.' : 'No notes yet. New note starts one: a list, a plan, anything. It stays on this Loyd.'));
  const kids = [list];
  if (N.open) kids.push(drawOpen());
  else if (wide) kids.push(el('div', { class: 'notes-open empty' }, el('p', { class: 'meta' }, d.notes.length ? 'Pick a note.' : '')));
  box.replaceChildren(el('div', { class: 'notes-wrap' }, ...kids));
}

function drawFilters(d) {
  const find = el('input', { type: 'search', placeholder: 'Find in notes', 'aria-label': 'Find in notes', value: N.find, autocapitalize: 'off' });
  let t = 0;
  find.addEventListener('input', () => { clearTimeout(t); t = setTimeout(() => { N.find = find.value.trim(); loadNotes().then(() => {
    const f = $('notes').querySelector('input[type=search]'); if (f) { f.focus(); f.setSelectionRange(f.value.length, f.value.length); } }); }, 300); });
  const chip = (label, on, go) => el('button', { type: 'button', class: 'chip', 'aria-pressed': String(on), onclick: go }, label);
  const pick = (where, trash = false) => () => { N.where = where; N.trash = trash; N.tag = ''; loadNotes(); };
  const books = d.notebooks.filter(b => b.id);
  const loose = d.notebooks.find(b => !b.id);
  return [
    me.operator && el('div', { class: 'quick new' }, el('button', { type: 'button', class: 'go', onclick: () => newNote() }, 'New note')),
    find,
    el('div', { class: 'chips', role: 'group', 'aria-label': 'Notebooks' },
      chip('All', N.where === 'all' && !N.trash, pick('all')),
      chip('Pinned', N.where === 'pinned' && !N.trash, pick('pinned')),
      chip(`Only you${loose ? ' ' + loose.count : ''}`, N.where === 'none' && !N.trash, pick('none')),
      ...books.map(b => chip(`${b.name} ${b.count}`, N.where === String(b.id) && !N.trash, pick(String(b.id)))),
      chip(`Trash${d.trash ? ' ' + d.trash : ''}`, N.trash, pick('all', true))),
    d.tags.length > 0 && !N.trash && el('div', { class: 'chips tags', role: 'group', 'aria-label': 'Tags' },
      ...d.tags.slice(0, 30).map(x => chip('#' + x.tag, N.tag === x.tag, () => { N.tag = N.tag === x.tag ? '' : x.tag; loadNotes(); }))),
  ];
}

async function openNote(id, edit = false) {
  flushNote();
  try { N.open = await api('note' + q({ id })); } catch (x) { N.err = x.message; N.open = null; return drawNotes(); }
  N.editing = edit && me.operator && !N.open.trashed;
  notesDeeper(2);
  drawNotes();
}
function newNote(title = '') {
  flushNote();
  const book = /^\d+$/.test(N.where) ? Number(N.where) : 0;
  const p = book && (N.data.notebooks.find(b => b.id === book) || {});
  N.open = { id: null, title, text: '', tags: [], project_id: book, project: p ? p.name : '', pinned: false, links: {}, linked_from: [], shared_to: [], updated: null };
  N.editing = true; N.trash = false;
  notesDeeper(2);
  drawNotes();
  const f = $('notes').querySelector(title ? '.note-edit textarea' : '.note-edit input[name=title]'); if (f) f.focus();
}
function closeNote() { flushNote(); N.open = null; N.editing = false; loadNotes(); }

function drawOpen() {
  const n = N.open, can = me.operator && !n.trashed;
  const err = el('p', { class: 'err', role: 'alert' }, N.noteErr || '');
  const act = async send => { N.noteErr = ''; try { await send(); } catch (x) { N.noteErr = x.message; drawNotes(); } };
  if (N.editing) return drawEditor(n, err);
  const tools = el('div', { class: 'quick' },
    can && el('button', { type: 'button', class: 'go', onclick: () => { N.editing = true; drawNotes(); } }, 'Edit'),
    can && el('button', { type: 'button', onclick: () => act(async () => { await api('notes/do', { what: n.pinned ? 'unpin' : 'pin', id: n.id }); await openNote(n.id); loadNotes(); }) }, n.pinned ? 'Unpin' : 'Pin'),
    !n.trashed && window.locked && el('button', { type: 'button', onclick: () => shareNoteToRoom(n) }, 'Share to a room'),
    !n.trashed && el('button', { type: 'button', onclick: e => shareNoteOut(n, e.currentTarget) }, inApp ? 'Send' : 'Copy'),
    can && el('button', { type: 'button', onclick: () => act(async () => { await api('notes/do', { what: 'trash', id: n.id }); N.open = null; await loadNotes(); }) }, 'Move to trash'),
    n.trashed && me.operator && el('button', { type: 'button', class: 'go', onclick: () => act(async () => { await api('notes/do', { what: 'restore', id: n.id }); N.trash = false; await openNote(n.id); loadNotes(); }) }, 'Restore'),
    n.trashed && me.operator && el('button', { type: 'button', onclick: () => noteAsk('Delete this note for good?', 'It can\u2019t be brought back.', 'Delete for good',
      async () => { await api('notes/do', { what: 'forget', id: n.id }); N.open = null; await loadNotes(); }) }, 'Delete for good'));
  return el('article', { class: 'notes-open' }, notesHead(n.title, phone.matches, phone.matches),
    el('p', { class: 'meta where' }, noteWhere(n)),
    n.tags.length > 0 && el('p', { class: 'meta' }, n.tags.map(t => '#' + t).join(' ')),
    el('div', { class: 'note-body' }, ...renderNote(n, can)),
    !n.text.trim() && el('p', { class: 'meta' }, 'Nothing written yet.'),
    tools, err,
    n.linked_from.length > 0 && el('section', {}, el('h3', {}, 'Linked from'),
      ...n.linked_from.map(b => el('button', { type: 'button', class: 'linkish', onclick: () => openNote(b.id) }, b.title))),
    n.shared_to.length > 0 && el('section', {}, el('h3', {}, 'Copies in rooms'),
      el('p', { class: 'meta' }, n.shared_to.map(s => `${s.room}, ${when(s.at)}`).join(' \u00b7 ')),
      el('p', { class: 'hint' }, 'A copy is what the note said then. Changing the note here doesn\u2019t change it there.')),
    el('p', { class: 'meta' }, `${n.trashed ? 'In the trash since ' + when(n.trashed) : 'Changed ' + when(n.updated)}${n.author ? ' \u00b7 by ' + n.author : ''}`));
}

// Headings (#), - bullets, - [ ] boxes you tick, > quotes, ``` code, `code`, **bold**, links and [[notes]].
function renderNote(n, can) {
  const out = [], lines = n.text.split('\n');
  let list = null, code = null;
  const end = () => { list = null; };
  lines.forEach((line, i) => {
    if (/^```/.test(line)) { if (code) { out.push(el('pre', {}, code.join('\n'))); code = null; } else { end(); code = []; } return; }
    if (code) { code.push(line); return; }
    let m;
    if ((m = /^(\s*)[-*] \[( |x|X)\] (.*)$/.exec(line))) {
      const box = el('input', { type: 'checkbox', checked: m[2] !== ' ', disabled: !can, 'aria-label': m[3] });
      box.addEventListener('change', () => tickBox(i, box.checked));
      if (!list || list.tagName !== 'UL' || !list.classList.contains('boxes')) { list = el('ul', { class: 'boxes' }); out.push(list); }
      list.append(el('li', { class: m[2] !== ' ' ? 'ticked' : '' }, el('label', {}, box, el('span', {}, ...noteInline(m[3], n)))));
      return;
    }
    if ((m = /^\s*[-*] (.*)$/.exec(line))) {
      if (!list || list.classList.contains('boxes')) { list = el('ul', {}); out.push(list); }
      list.append(el('li', {}, ...noteInline(m[1], n)));
      return;
    }
    end();
    if ((m = /^(#{1,3}) (.*)$/.exec(line))) out.push(el(m[1].length === 1 ? 'h3' : 'h4', { class: 'nh' }, ...noteInline(m[2], n)));
    else if ((m = /^> ?(.*)$/.exec(line))) out.push(el('blockquote', {}, ...noteInline(m[1], n)));
    else if (line.trim()) out.push(el('p', {}, ...noteInline(line, n)));
    else if (out.length && out[out.length - 1].className !== 'gap') out.push(el('div', { class: 'gap' }));
  });
  if (code) out.push(el('pre', {}, code.join('\n')));
  return out;
}
function noteInline(text, n) {
  return text.split(/(\[\[[^\[\]\n]{1,200}\]\]|https?:\/\/[^\s<>"]+|`[^`\n]+`|\*\*[^*\n]+\*\*)/).filter(Boolean).map(t => {
    if (/^\[\[.+\]\]$/.test(t)) {
      const name = t.slice(2, -2).trim(), id = n.links[name.toLowerCase()];
      return el('button', { type: 'button', class: 'linkish' + (id ? '' : ' missing'), title: id ? 'Open ' + name : 'No note called ' + name + ' yet: make it',
        onclick: () => id ? openNote(id) : me.operator && newNote(name) }, name);
    }
    if (/^https?:\/\//.test(t)) { const url = t.replace(/[.,;:!?)]+$/, ''); return el('a', { href: url, target: '_blank', rel: 'noopener noreferrer' }, t); }
    if (/^`.+`$/.test(t)) return el('code', {}, t.slice(1, -1));
    if (/^\*\*.+\*\*$/.test(t)) return el('b', {}, t.slice(2, -2));
    return t;
  });
}
async function tickBox(i, on) {
  const n = N.open, lines = n.text.split('\n');
  lines[i] = lines[i].replace(/\[( |x|X)\]/, on ? '[x]' : '[ ]');
  n.text = lines.join('\n');
  await saveNote(false).catch(() => {});
  drawNotes();
}

function drawEditor(n, err) {
  const title = el('input', { name: 'title', value: n.title, placeholder: 'Title', 'aria-label': 'Title', autocomplete: 'off', maxLength: 200 });
  const text = el('textarea', { value: n.text, rows: 14, placeholder: 'Write anything. - [ ] makes a box to tick, # a heading, [[Another note]] a link.', 'aria-label': 'Note' });
  const tags = el('input', { name: 'tags', value: n.tags.join(' '), placeholder: 'Tags, with spaces between', 'aria-label': 'Tags', autocapitalize: 'off', autocomplete: 'off' });
  const projects = ((places.get('local') || {}).projects || []).filter(p => p.status === 'active' || p.id === n.project_id);
  const book = el('select', { 'aria-label': 'Notebook' }, el('option', { value: '0' }, 'No project: only you'),
    ...projects.map(p => el('option', { value: String(p.id) }, p.name)));
  if (n.project_id && !projects.some(p => p.id === n.project_id)) book.append(el('option', { value: String(n.project_id) }, n.project || 'This project'));
  book.value = String(n.project_id || 0);
  const where = el('p', { class: 'meta where' }, noteWhere(n));
  const state = el('span', { class: 'meta saved', 'aria-live': 'polite' }, n.id ? 'Saved' : '');
  const changed = () => {
    Object.assign(n, { title: title.value, text: text.value, tags: tags.value.split(/\s+/).filter(Boolean), project_id: Number(book.value),
      project: book.selectedOptions[0] && book.value !== '0' ? book.selectedOptions[0].textContent : '' });
    where.textContent = noteWhere(n);
    N.dirty = true; state.textContent = 'Not saved yet';
    clearTimeout(N.timer);
    N.timer = setTimeout(() => saveNote().then(() => { state.textContent = 'Saved'; }).catch(x => { state.textContent = ''; err.textContent = x.message; drawConflict(err, x); }), 900);
  };
  for (const f of [title, text, tags]) f.addEventListener('input', changed);
  book.addEventListener('change', changed);
  const put = (before, after = '') => {                   // the toolbar: at the start of the line, or around a link
    const s = text.selectionStart, e = text.selectionEnd, v = text.value;
    if (after) { text.setRangeText(before + v.slice(s, e) + after, s, e, 'end'); }
    else { const start = v.lastIndexOf('\n', s - 1) + 1; text.setRangeText(before, start, start, 'end'); }
    text.focus(); changed();
  };
  const done = async () => {
    clearTimeout(N.timer);
    try { if (N.dirty || !n.id) await saveNote(); N.editing = false; if (n.id) await openNote(n.id); else { N.open = null; await loadNotes(); } loadNotes(); }
    catch (x) { err.textContent = x.message; drawConflict(err, x); }
  };
  return el('article', { class: 'notes-open note-edit' }, notesHead(n.id ? 'Edit note' : 'New note', phone.matches, phone.matches),
    title,
    el('div', { class: 'quick tools', role: 'toolbar', 'aria-label': 'Add' },
      el('button', { type: 'button', onclick: () => put('- [ ] ') }, '\u2610 Box'),
      el('button', { type: 'button', onclick: () => put('- ') }, '\u2022 List'),
      el('button', { type: 'button', onclick: () => put('## ') }, 'Heading'),
      el('button', { type: 'button', onclick: () => put('[[', ']]') }, '[[ ]] Link')),
    text, el('label', { class: 'book' }, 'Tags ', tags), el('label', { class: 'book' }, 'Notebook ', book), where, err,
    el('div', { class: 'quick' }, el('button', { type: 'button', class: 'go', onclick: done }, 'Done'), state));
}
function drawConflict(err, x) {
  if (!/another device/.test(x.message)) return;
  err.append(' ', el('button', { type: 'button', onclick: () => saveNote(true).then(() => { err.textContent = 'Saved yours.'; }).catch(y => { err.textContent = y.message; }) }, 'Keep mine'),
    ' ', el('button', { type: 'button', onclick: () => { N.dirty = false; openNote(N.open.id, true); } }, 'Load theirs'));
}

async function saveNote(force = false) {
  const n = N.open;
  if (!n || !me.operator) return;
  if (!n.id && !n.text.trim() && !n.title.trim()) return;      // an empty new note isn't kept
  clearTimeout(N.timer);
  const r = await api('notes/save', { id: n.id, title: n.title, text: n.text, tags: n.tags.join(' '), project: n.project_id,
    ...(n.id && !force ? { loaded: n.updated } : {}) });
  n.id = r.id; n.updated = r.updated; N.dirty = false;
}
function flushNote() {
  if (N.open && N.dirty) saveNote().catch(() => {});
  clearTimeout(N.timer);
}
addEventListener('pagehide', flushNote);

function noteAsk(title, text, verb, go) {
  dialog(title, el('p', {}, text), el('button', { type: 'button', class: 'go', onclick: async () => {
    $('dialog').close();
    try { await go(); } catch (x) { N.err = x.message; drawNotes(); }
  } }, verb));
}

const notePlain = n => [n.title, n.text.trim()].filter(Boolean).join('\n\n');
async function shareNoteOut(n, button) {
  if (inApp) { location.href = 'myhihi://share?idea=' + encodeURIComponent(JSON.stringify({ title: n.title, thought: n.text, link: '' })); return; }
  try {
    if (navigator.share && phone.matches) await navigator.share({ title: n.title, text: notePlain(n) });
    else { await navigator.clipboard.writeText(notePlain(n)); button.textContent = 'Copied'; }
  } catch { /* they closed the share sheet */ }
}

// One copy into a room, sealed there (gui/locked.js). The room sees what the note said now.
async function shareNoteToRoom(n) {
  const L = window.locked;
  try {
    if (!await L.ready()) return dialog('Share to a room', el('p', {}, 'This window needs your room keys first.'),
      el('p', { class: 'hint' }, 'On the Ideas page, under Rooms, choose Open my rooms here and type the recovery code from the Loyd app.'));
    const rooms = (await L.boards()).filter(b => b.readable);
    const err = el('p', { class: 'err', role: 'alert' });
    const send = async (board, name) => {
      err.textContent = '';
      try {
        await L.post(board, { v: 1, kind: 'note', text: notePlain(n), url: '', title: n.title, reply_to: null, at: new Date().toISOString() });
        if (me.operator) await api('notes/do', { what: 'shared', id: n.id, room: name }).catch(() => {});
        dialog('Shared', el('p', {}, `A copy of "${n.title}" is in ${name}.`),
          el('p', { class: 'hint' }, 'Changing the note here doesn\u2019t change the copy.'),
          el('div', { class: 'quick' }, el('button', { type: 'button', onclick: () => { $('dialog').close(); if (!notesPage) $('notes').close(); L.open(board); } }, 'Open the room')));
        if (N.open && N.open.id === n.id) openNote(n.id);
      } catch (x) { err.textContent = x.message; }
    };
    const name = el('input', { name: 'room', placeholder: 'A new room\u2019s name', 'aria-label': 'New room name', autocomplete: 'off', value: n.title.slice(0, 80) });
    const go = async () => {
      err.textContent = '';
      try { const id = await L.createRoom(name.value); await L.boards(); await send(id, name.value.trim()); } catch (x) { err.textContent = x.message; }
    };
    name.addEventListener('keydown', e => { if (e.key === 'Enter') { e.preventDefault(); go(); } });
    dialog('Share to a room', el('p', { class: 'hint' }, 'Everyone in the room gets a copy. It is sealed: only their devices can read it, not Loyd or this box.'),
      rooms.length > 0 && el('h3', {}, 'Your rooms'),
      ...rooms.map(b => el('button', { type: 'button', class: 'idea-row', onclick: () => send(b.id, b.name) }, el('span', { class: 'nm' }, b.name))),
      !rooms.length && el('p', { class: 'meta' }, 'No rooms yet. Make one for it:'),
      el('div', { class: 'new-room' }, el('h3', {}, 'Or a new room'), name,
        el('div', { class: 'quick' }, el('button', { type: 'button', class: 'go', onclick: go }, 'Make it and share'))), err);
  } catch (x) { dialog('Share to a room', el('p', { class: 'err' }, x.message)); }
}

$('show-notes').addEventListener('click', showNotes);
