// One terminal shown in a room, for the Loyd app: the room's Terminal tab on the phone opens this
// page, from the Loyd that holds the room, and hands it the person's room sign-in through
// window.LoydRoom (the app's own bridge; it is never in the address). Watching for everyone, typing
// only in the sandbox that is yours: the server decides which, this page only draws (watch.js).
'use strict';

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

const room = window.LoydRoom || null;
const locked = {
  async api(method, path, body) {
    let r;
    try {
      r = await fetch('/ideas/api/' + path, { method, headers: { Authorization: 'Bearer ' + room.token(), 'Content-Type': 'application/json' },
        body: body === undefined ? undefined : JSON.stringify(body) });
    } catch { throw Object.assign(new Error('Can\u2019t reach the Loyd that holds this room.'), { status: 0 }); }
    const data = await r.json().catch(() => ({}));
    if (!r.ok) throw Object.assign(new Error(data.error || `It said no (${r.status}).`), { status: r.status });
    return data;
  },
};

(async () => {
  const main = document.getElementById('roomterm');
  const say = words => main.replaceChildren(el('p', { class: 'roomterm-say' }, words));
  if (!room) return say('This page opens from the Loyd app: open a room there, then its Terminal tab.');
  const theme = room.theme();
  if (/^[a-z]{1,20}$/.test(theme)) document.documentElement.dataset.theme = theme;
  const board = room.board(), id = room.id();
  say('Opening\u2026');
  let t;
  try { t = ((await locked.api('GET', `boards/${board}/terminals`)).terminals || []).find(x => x.id === id); }
  catch (x) { return say(x.message); }
  if (!t) return say('It isn\u2019t shown in this room any more.');
  main.replaceChildren(watchBox(board, t, () => room.close()));
})();
