// The window's side of locked boards (gui/locked.js), run by Node against a real board server with the
// phone's side (deploy/android/check Check desktop) playing My Hi Hi. Also checks the test vectors.
//   node tests/locked_window.js <vectors.json>        the vectors and the room layout only (pytest runs this)
//   node tests/locked_window.js <vectors.json> <server> <browser pairing code> <java command...>
const fs = require('fs');
const { spawn } = require('child_process');
const L = require('../gui/locked.js');
const T = L._test;
let passed = 0;
const ok = (yes, what) => { if (!yes) { console.log('FAILED: ' + what); process.exit(1); } passed++; console.log('ok  ' + what); };
const refused = async (fn) => { try { await fn(); } catch (e) { return e.message; } throw new Error('should have been refused'); };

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
  if (!server) { console.log(passed + ' passed'); return; }

  const phone = spawn(java[0], java.slice(1), { stdio: ['pipe', 'pipe', 'inherit'] });
  let out = '';
  const got = await new Promise((done, fail) => {
    phone.stdout.on('data', d => {
      out += d;
      const r = /RECOVERY (\S+)/.exec(out), b = /BOARD (\S+)/.exec(out);
      if (r && b) done({ recovery: r[1], board: b[1] });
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
  phone.stdin.write('go\n');
  const done = await new Promise(r2 => phone.on('exit', r2));
  process.stdout.write(out.split('\n').filter(l => l.startsWith('ok') || l.startsWith('FAILED')).map(l => l + '\n').join(''));
  ok(done === 0, 'the phone read it all back');
  console.log(passed + ' passed');
})().catch(e => { console.log('FAILED: ' + e.stack); process.exit(1); });
