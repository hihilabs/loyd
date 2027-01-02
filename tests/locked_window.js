// The window's side of locked boards (gui/locked.js), run by Node against a real board server with the
// phone's side (deploy/android/check Check desktop) playing the Loyd app. Also checks the test vectors.
//   node tests/locked_window.js <vectors.json>        the vectors and the room layout only (pytest runs this)
//   node tests/locked_window.js <vectors.json> <server> <browser pairing code> <java command...>
const fs = require('fs');
const { spawn } = require('child_process');
const L = require('../gui/locked.js');
const T = L._test;
let passed = 0;
const ok = (yes, what) => { if (!yes) { console.log('FAILED: ' + what); process.exit(1); } passed++; console.log('ok  ' + what); };
const refused = async (fn) => { try { await fn(); } catch (e) { return e.message; } throw new Error('should have been refused'); };

/** The parts that keep a room live, with a stand-in for this Loyd's answers. */
async function livePieces(ok) {
  const dev = { ...L, dev: { person: 'me', user: 1, invites: {} }, cache: new Map(), people: new Map(), came: [], checking: null };
  const asked = [], pages = [{ items: [{ id: 'a', seq: 4 }, { id: 'b', seq: 5 }], more: false }, { items: [{ id: 'a', seq: 6, deleted: true }], more: false }];
  dev.api = async (method, path) => { asked.push(path); return pages.shift() || { items: [], more: false }; };
  ok(await dev.pull('r') && await dev.pull('r') && !await dev.pull('r'), 'a room says when something is new, and when nothing is');
  ok(asked[2].endsWith('since=6') && [...dev.room('r').items.keys()].join() === 'b', 'it asks only for what came since, and a deleted note goes');
  asked.length = 0;
  await dev.letIn();
  ok(!asked.length, 'with no invite out, nobody is looked for');
  dev.dev.invites = { i1: { board: 'r', secret: '' } };
  dev.api = async (method, path) => { asked.push(path); await new Promise(go => setTimeout(go, 5)); return path === 'people' ? { people: [] } : { invites: [{ id: 'i1', user: null }] }; };
  await Promise.all([dev.checkInvites(), dev.checkInvites()]);
  ok(asked.filter(p => p.endsWith('/invites')).length === 1, 'two looks at once do not let the same friend in twice');
  ok(dev.dev.invites.i1 && !dev.came.length, 'an unused invite waits');
}

(async () => {
  const [vectors, server, code, ...java] = process.argv.slice(2);
  const v = JSON.parse(fs.readFileSync(vectors, 'utf8'));
  const priv = await T.privateKey('X25519', T.unb64(v.enc_private), ['deriveBits']);
  const info = T.utf8(v.envelope_info), sealed = T.unb64(v.sealed);
  const key = await T.hpkeOpen(priv, T.unb64(v.enc_public), sealed, info);
  ok(T.b64(key) === v.board_key, 'vectors: the envelope opens');
  ok(await T.verify(T.unb64(v.sign_public), T.unb64(v.signature), T.join(info, sealed)), 'vectors: its signature');
  ok(new TextDecoder().decode(await T.open(key, T.unb64(v.item_data), v.item_aad)) === v.item_json, 'vectors: the item opens');
  ok(await T.encMatches(priv, T.unb64(v.enc_public)) && !await T.encMatches(priv, T.unb64(v.sign_public)), 'vectors: a key pair is told apart');
  ok(T.b64(T.unbase32('abcd-efgh-ijkl-mnop-qrst-uvwx-yz23-4567')) === 'AEQyFMdCVLY1z4RlOlbXxnW+d98='
     && T.unbase32('ABCD-EFGH') === null && T.unbase32('ABCDEFGHIJKLMNOPQRSTUVWXYZ23456!') === null,
     'a recovery code reads as its 20 bytes (RFC 4648 base32, as the phone writes it)');
  const rows = [['a', null, 'talk'], ['b', null, 'talk'], ['p', null, 'pin'], ['c', 'a', 'talk'], ['d', 'c', 'talk'],
    ['e', 'gone', 'talk'], ['x', 'y', 'talk'], ['y', 'x', 'talk'], ['k', null, 'button']];
  const r0 = T.arrange(rows.map(([id, replyTo, kind]) => ({ id, replyTo, kind, unreadable: false })));
  ok(r0.pins.map(p => p.id).join('') === 'pk', 'hot links and buttons kept apart from the talk');
  ok(r0.talk.map(i => i.id + r0.depth.get(i.id)).join('').startsWith('a0c1d1b0e0') && r0.talk.length === 7,
     'replies under their note, the same as the phone');
  const it = {};
  T.fill(it, { v: 1, kind: 'button', do: 'run', value: 'x', text: 't' });
  ok(it.kind === 'talk', 'a button that does something a phone does not is read as talk');
  T.fill(it, { v: 1, kind: 'file', text: 'f', file: { id: 'nope' } });
  ok(it.kind === 'talk', 'so is a broken file note');
  T.fill(it, { v: 1, text: 'x', url: 'javascript:alert(1)' });
  ok(it.url === '', 'only web links become links');
  const cl = T.cleanLink('https://youtube.com/shorts/9cl9?si=abc&t=10&utm_source=x#top');
  ok(cl.clean === 'https://youtube.com/shorts/9cl9?t=10#top' && cl.tags.join() === 'si,utm_source', "inspect finds a link's tracking tags, as the phone does");
  ok(T.cleanLink('https://example.com/a?id=2').tags.length === 0 && T.cleanLink('https://example.com/a?si=1').clean === 'https://example.com/a', 'and leaves a plain link alone');
  ok(T.sniff(new TextEncoder().encode('# Plan\n\nBuy wood, café.\n')).kind === 'text' && T.sniff(Uint8Array.from([0x89, 0x50, 0x4e, 0x47, 13, 10, 26, 10])).what === 'PNG picture'
     && T.sniff(Uint8Array.from([0, 1, 2, 3])).kind === 'other' && T.sniff(new Uint8Array(0)).kind === 'other', 'inspect tells a picture, words and other files apart by their first bytes');
  T.fill(it, { v: 1, text: 'x', edited: '2027-01-02T00:00:00Z' });
  ok(it.edited === '2027-01-02T00:00:00Z', 'an edited note says so');
  const two = T.inviteText('Band', 'https://box.ts.net/#j=1', 'https://login.tailscale.com/admin/invite/abc');
  ok(two.indexOf('admin/invite/abc') < two.indexOf('#j=1') && two.includes('You stay signed in to your own account'),
     'a friend with their own Tailscale reads the Tailscale step first, and that they keep their account');
  ok(!T.inviteText('Band', 'https://box.ts.net/#j=1', '').includes('Tailscale'), 'someone who can already open this Loyd gets the room link alone');
  ok(two.indexOf('tailscale.com/download') < two.indexOf('admin/invite/abc'), 'a friend with no Tailscale is told to install it before anything else');
  await livePieces(ok);
  if (!server) { console.log(passed + ' passed'); return; }

  const phone = spawn(java[0], java.slice(1), { stdio: ['pipe', 'pipe', 'inherit'] });
  let out = '';
  const got = await new Promise((done, fail) => {
    phone.stdout.on('data', d => {
      out += d;
      const r = /RECOVERY (\S+)/.exec(out), b = /BOARD (\S+)/.exec(out), i = /INVITE (\S+)/.exec(out);
      if (r && b && i) done({ recovery: r[1], board: b[1], invite: i[1] });
    });
    phone.on('exit', c => fail(new Error('phone side stopped: ' + c + '\n' + out)));
  });
  L.base = server;
  L.store = null;
  await L.pair(code, 'test window');
  ok(/doesn.t open/.test(await refused(() => L.restore('AAAA-AAAA-AAAA-AAAA-AAAA-AAAA-AAAA-AAAA'))), 'a wrong recovery code is refused');
  ok(/32 letters/.test(await refused(() => L.restore('nope'))), 'so is something that is not one');
  await L.restore(got.recovery);
  ok(await L.ready(), 'the window is a device of mine');
  const list = await L.boards();
  ok(list.length === 1 && list[0].name === 'Band room' && list[0].readable && list[0].mine, 'it opens the board name');
  const items = await L.items(got.board);
  const r = T.arrange(items);
  ok(r.pins.length === 2 && r.pins[0].kind === 'pin' && r.pins[0].url === 'https://example.com/list'
     && r.pins[1].kind === 'button' && r.pins[1].act === 'call', 'hot links and buttons sit apart');
  ok(r.talk.some(i => i.text === 'hi from geoff' && L.name(i.author) === 'Geoff'), "it reads the friend's note, by name");
  ok(r.talk.find(i => i.text.startsWith('first')).url === 'https://example.com/set', 'links in talk are found');
  const f = items.find(i => i.kind === 'file');
  ok(f && new TextDecoder().decode(await L.getFile(f)) === 'sealed on the phone', "it opens the phone's file");
  await L.write(got.board, 'from the window');
  await L.putFile(got.board, 'window.bin', 'application/octet-stream', Uint8Array.from({ length: 300000 }, (_, i) => (i * 7919) & 255), '');
  ok((await L.items(got.board)).some(i => i.text === 'from the window' && L.name(i.author) === 'You'), 'it writes, as me');

  // The window makes a room and invites by link; someone with no app joins from their own browser.
  const fresh = () => { delete require.cache[require.resolve('../gui/locked.js')]; const x = require('../gui/locked.js'); x.base = server; x.store = null; return x; };
  const room = await L.createRoom('Window room');
  ok((await L.boards()).some(b => b.id === room && b.name === 'Window room'), 'the window makes a room');
  const link = await L.invite(room);
  const q = new URLSearchParams(link.slice(link.indexOf('#') + 1));
  ok(link.startsWith(server + '#j=') && q.get('f') === await L.fingerprint(), 'an invite is one link, with my fingerprint');
  const sam = fresh();
  ok(/wrong|expired/.test(await refused(() => sam.join(q.get('j'), T.b64(new Uint8Array(32)).replace(/=/g, '').replace(/\+/g, '-').replace(/\//g, '_'), q.get('f'), 'Eve'))),
     'a made-up secret is refused');
  const samCode = await sam.join(q.get('j'), q.get('k'), q.get('f'), 'Sam');
  ok(/^([A-Z2-7]{4}-){7}[A-Z2-7]{4}$/.test(samCode), 'joining in a browser makes keys and shows a recovery code once');
  ok(await sam.ready() && (await sam.boards()).length === 0, 'they wait to be let in');
  ok(/used/.test(await refused(() => fresh().join(q.get('j'), q.get('k'), q.get('f'), 'Eve'))), 'the link works once');
  await L.boards();                                                     // the maker's next visit: proof checked, keys handed on
  ok((await L.invites(room)).length === 0, "the maker's window checks the proof and lets them in");
  const theirs = await sam.boards();
  ok(theirs.length === 1 && theirs[0].name === 'Window room' && theirs[0].readable, 'the friend opens the room');
  await sam.write(room, 'hello from Sam');
  ok((await L.items(room)).some(i => i.text === 'hello from Sam' && L.name(i.author) === 'Sam'), 'and writes in it');
  // Editing: my own note changes for everyone and keeps its place; nobody else can change it.
  await L.write(room, 'see https://exmaple.com/v');
  const typo = (await L.items(room)).find(i => i.text.startsWith('see '));
  await L.edit(room, typo, 'see https://example.com/v');
  const fixed = (await sam.items(room)).find(i => i.id === typo.id);
  ok(fixed.text === 'see https://example.com/v' && fixed.url === 'https://example.com/v' && fixed.edited && fixed.at === typo.at,
     'an edit in the window reaches the friend, marked edited, in the same place');
  ok(/who wrote/.test(await refused(() => sam.edit(room, fixed, 'mine now'))), 'only its writer can change a note');
  const forged = { ...fixed, author: sam.dev.user };
  ok(/not yours/.test(await refused(() => sam.edit(room, forged, 'mine now'))), 'and the Loyd refuses anyone else too');
  ok(/delete it/.test(await refused(async () => L.edit(room, (await L.items(room)).find(i => i.id === typo.id), '  '))), "a note can't be edited down to nothing");
  ok(T.b64(T.unbase32(samCode)).length === 28, "their recovery code reads back");
  const again = fresh();
  again.dev = { token: sam.dev.token, user: sam.dev.user };
  await again.restore(samCode);
  ok((await again.boards())[0].readable, 'their recovery code opens their keys in another browser');

  // The phone's texted invite, joined from a browser.
  const pq = new URLSearchParams(got.invite.slice(got.invite.indexOf('#') + 1));
  const sam2 = fresh();
  await sam2.join(pq.get('j'), pq.get('k'), pq.get('f'), 'Sam');
  phone.stdin.write('go\n');
  const done = await new Promise(r2 => phone.on('exit', r2));
  process.stdout.write(out.split('\n').filter(l => l.startsWith('ok') || l.startsWith('FAILED')).map(l => l + '\n').join(''));
  ok(done === 0, 'the phone read it all back');
  ok((await sam2.boards()).some(b => b.name === 'Band room' && b.readable), "someone who joined from a browser by the phone's invite opens the room");
  console.log(passed + ' passed');
})().catch(e => { console.log('FAILED: ' + e.stack); process.exit(1); });
