// Locked boards (rooms) in the Hi Hi window: this browser joins as one more device of yours.
//
// The boards are sealed end to end (hihi.labs apps/ideas/LOCKED_BOARDS.md): only devices holding the
// person's keys can read them. My Hi Hi on the phone makes those keys; this page takes the same keys
// from the recovery copy on this Hi Hi, opened with the recovery code that was shown once on the
// phone. The code is never kept. The keys stay in this browser's own storage as keys it can use
// but not hand out (WebCrypto, not extractable), and "Forget this browser" wipes them.
//
// What this page does: read boards and their talk, hot links, buttons and files; write notes; add
// and delete files; delete your own notes. What it leaves to the phone: making boards, adding people,
// checking codes, new board keys after someone leaves. It trusts exactly the people the phone had
// checked when it last saved its recovery copy.
//
// For the Ideas page: window.locked.mount(el) draws the rooms list (or the button to set this
// browser up) into el. The pieces underneath: ready(), connect(), boards(), open(id), forget().
(function () {
  'use strict';
  const subtle = globalThis.crypto.subtle;
  const V = 'hihi-locked-v1';
  const PIECE = 192 * 1024, MAX_FILE = 25 * 1024 * 1024;

  // ── bytes ───────────────────────────────────────────────────────────────
  const enc = new TextEncoder(), dec = new TextDecoder();
  const utf8 = s => enc.encode(s);
  const join = (...parts) => {
    const out = new Uint8Array(parts.reduce((n, p) => n + p.length, 0));
    let at = 0;
    for (const p of parts) { out.set(p, at); at += p.length; }
    return out;
  };
  const b64 = bytes => {
    let s = '';
    for (let i = 0; i < bytes.length; i += 0x8000) s += String.fromCharCode.apply(null, bytes.subarray(i, i + 0x8000));
    return btoa(s);
  };
  const unb64 = s => Uint8Array.from(atob(s), c => c.charCodeAt(0));
  const hex = bytes => Array.from(bytes, b => b.toString(16).padStart(2, '0')).join('');
  const same = (a, b) => a.length === b.length && a.every((x, i) => x === b[i]);
  const B32 = 'ABCDEFGHIJKLMNOPQRSTUVWXYZ234567';
  function unbase32(typed) {
    const s = String(typed).toUpperCase().replace(/[\s-]/g, '');
    if (s.length !== 32) return null;
    const out = new Uint8Array(20);
    let bits = 0, have = 0, at = 0;
    for (const ch of s) {
      const v = B32.indexOf(ch);
      if (v < 0) return null;
      bits = ((bits << 5) | v) & 0xffff;
      have += 5;
      if (have >= 8) { have -= 8; out[at++] = (bits >> have) & 0xff; }
    }
    return out;
  }
  const uuid = () => globalThis.crypto.randomUUID();

  // ── crypto: HKDF, AES-GCM, X25519, Ed25519, HPKE base mode (RFC 9180) ────────
  async function hmac(key, data) {
    const k = await subtle.importKey('raw', key.length ? key : new Uint8Array(32), { name: 'HMAC', hash: 'SHA-256' }, false, ['sign']);
    return new Uint8Array(await subtle.sign('HMAC', k, data));
  }
  const extract = (salt, ikm) => hmac(salt, ikm);
  async function expand(prk, info, n) {
    let t = new Uint8Array(0), out = new Uint8Array(0);
    for (let i = 1; out.length < n; i++) {
      t = await hmac(prk, join(t, info, Uint8Array.of(i)));
      out = join(out, t);
    }
    return out.slice(0, n);
  }
  async function hkdf(ikm, salt, info, n) {
    const k = await subtle.importKey('raw', ikm, 'HKDF', false, ['deriveBits']);
    return new Uint8Array(await subtle.deriveBits({ name: 'HKDF', hash: 'SHA-256', salt: utf8(salt), info: utf8(info) }, k, n * 8));
  }
  async function seal(key, plain, aad) {
    const nonce = globalThis.crypto.getRandomValues(new Uint8Array(12));
    const k = await subtle.importKey('raw', key, 'AES-GCM', false, ['encrypt']);
    return join(nonce, new Uint8Array(await subtle.encrypt({ name: 'AES-GCM', iv: nonce, additionalData: utf8(aad) }, k, plain)));
  }
  async function open(key, data, aad) {
    if (data.length < 28) throw new Error('too short');
    const k = await subtle.importKey('raw', key, 'AES-GCM', false, ['decrypt']);
    return new Uint8Array(await subtle.decrypt({ name: 'AES-GCM', iv: data.subarray(0, 12), additionalData: utf8(aad) },
      k, data.subarray(12)));
  }
  const sha256 = async data => new Uint8Array(await subtle.digest('SHA-256', data));
  // Raw 32-byte private keys as PKCS#8 (RFC 8410), which every browser imports.
  const P8 = { X25519: '302e020100300506032b656e04220420', Ed25519: '302e020100300506032b657004220420' };
  const der = h => Uint8Array.from(h.match(/../g), x => parseInt(x, 16));
  const privateKey = (alg, raw, uses, keep = false) =>
    subtle.importKey('pkcs8', join(der(P8[alg]), raw), { name: alg }, keep, uses);
  const publicKey = (alg, raw, uses) => subtle.importKey('raw', raw, { name: alg }, true, uses);
  async function dh(priv, pubRaw) {
    return new Uint8Array(await subtle.deriveBits({ name: 'X25519', public: await publicKey('X25519', pubRaw, []) }, priv, 256));
  }
  async function verify(signPublic, signature, data) {
    return subtle.verify({ name: 'Ed25519' }, await publicKey('Ed25519', signPublic, ['verify']), signature, data);
  }
  const fingerprint = async (encPublic, signPublic) => hex(await sha256(join(encPublic, signPublic)));

  const I2 = n => Uint8Array.of(n >> 8, n & 255);
  const KEM = join(utf8('KEM'), I2(0x20)), SUITE = join(utf8('HPKE'), I2(0x20), I2(1), I2(2));
  const labeledExtract = (suite, salt, label, ikm) => extract(salt, join(utf8('HPKE-v1'), suite, utf8(label), ikm));
  const labeledExpand = (suite, prk, label, info, n) => expand(prk, join(I2(n), utf8('HPKE-v1'), suite, utf8(label), info), n);

  /** Opens an envelope (enc(32) || ct(48)) sealed to my X25519 key: HPKE base mode, empty aad. */
  async function hpkeOpen(encPriv, encPublic, sealed, info) {
    const pkE = sealed.subarray(0, 32), ct = sealed.subarray(32);
    const prk = await labeledExtract(KEM, new Uint8Array(0), 'eae_prk', await dh(encPriv, pkE));
    const shared = await labeledExpand(KEM, prk, 'shared_secret', join(pkE, encPublic), 32);
    const none = new Uint8Array(0);
    const context = join(Uint8Array.of(0), await labeledExtract(SUITE, none, 'psk_id_hash', none),
      await labeledExtract(SUITE, none, 'info_hash', info));
    const secret = await labeledExtract(SUITE, shared, 'secret', none);
    const key = await labeledExpand(SUITE, secret, 'key', context, 32);
    const nonce = await labeledExpand(SUITE, secret, 'base_nonce', context, 12);
    const k = await subtle.importKey('raw', key, 'AES-GCM', false, ['decrypt']);
    return new Uint8Array(await subtle.decrypt({ name: 'AES-GCM', iv: nonce, additionalData: none }, k, ct));
  }

  /** True when the private X25519 key belongs to that public key (a throwaway key pair checks it). */
  async function encMatches(encPriv, encPublic) {
    const e = await subtle.generateKey({ name: 'X25519' }, true, ['deriveBits']);
    const ePub = new Uint8Array(await subtle.exportKey('raw', e.publicKey));
    return same(await dh(encPriv, ePub), await dh(e.privateKey, encPublic));
  }

  // ── where this browser keeps its device: IndexedDB, one record ────────────────────
  const idb = {
    db() {
      return new Promise((done, fail) => {
        const r = indexedDB.open('hihi-locked', 1);
        r.onupgradeneeded = () => r.result.createObjectStore('device');
        r.onsuccess = () => done(r.result);
        r.onerror = () => fail(r.error);
      });
    },
    async get() {
      const db = await this.db();
      return new Promise((done, fail) => {
        const r = db.transaction('device').objectStore('device').get('me');
        r.onsuccess = () => done(r.result || null);
        r.onerror = () => fail(r.error);
      });
    },
    async set(value) {
      const db = await this.db();
      return new Promise((done, fail) => {
        const t = db.transaction('device', 'readwrite');
        if (value) t.objectStore('device').put(value, 'me'); else t.objectStore('device').delete('me');
        t.oncomplete = () => done();
        t.onerror = () => fail(t.error);
      });
    },
  };

  class Refused extends Error {
    constructor(message, status) { super(message); this.status = status; }
  }

  // ── the device ─────────────────────────────────────────────────────────
  const L = {
    base: '',                 // '' = this Hi Hi; the checks point it at a test server
    store: typeof indexedDB === 'undefined' ? null : idb,
    dev: null,                // {token, user, person, enc: CryptoKey, encPublic, signPublic, verified}
    cache: new Map(),         // board id -> {keys: {epoch: bytes}, items: Map, cursor}
    people: new Map(),        // user id -> {name, key}
    Refused,

    async api(method, path, body) {
      const headers = { Accept: 'application/json' };
      if (this.dev && this.dev.token) headers.Authorization = 'Bearer ' + this.dev.token;
      if (body !== undefined) headers['Content-Type'] = 'application/json';
      let r;
      try {
        r = await fetch(this.base + 'ideas/api/' + path, { method, headers, body: body === undefined ? undefined : JSON.stringify(body) });
      } catch { throw new Refused("Can't reach this Hi Hi.", 0); }
      let got = {};
      try { got = await r.json(); } catch { /* not JSON */ }
      if (!r.ok) throw new Refused(got.error || 'That went wrong (' + r.status + ').', r.status);
      return got;
    },

    async load() {
      if (!this.dev && this.store) this.dev = await this.store.get();
      return this.dev;
    },

    /** True when this browser holds your keys and this Hi Hi still agrees they are yours. */
    async ready() {
      try {
        if (!await this.load()) return false;
        const me = await this.api('GET', 'me');
        if (!me.key || me.person !== this.dev.person || me.key.enc_public !== b64(this.dev.encPublic)
            || me.key.sign_public !== b64(this.dev.signPublic)) return false;
        return true;
      } catch (e) {
        if (e.status === 401) await this.forget();
        return false;
      }
    },

    /** Step one: a board token for this browser, from a one-time code (the window makes one for you). */
    async pair(code, label) {
      const saved = this.dev;
      this.dev = null;
      try {
        const r = await this.api('POST', 'pair', { code, label: label || 'Hi Hi window' });
        this.dev = { token: r.token, user: r.user };
      } catch (e) { this.dev = saved; throw e; }
    },

    /** Step two: your keys, from the recovery copy on this Hi Hi and the code the phone showed once. */
    async restore(typed) {
      const code = unbase32(typed);
      if (!code) throw new Refused('A recovery code is 32 letters and numbers.', 400);
      const me = await this.api('GET', 'me');
      if (!me.key || !me.recovery_blob)
        throw new Refused('Set up rooms in My Hi Hi on your phone first: this Hi Hi has no keys for you yet.', 409);
      const rk = await hkdf(code, V, 'recovery', 32);
      let secret;
      try {
        secret = JSON.parse(dec.decode(await open(rk, unb64(me.recovery_blob), V + '|recovery|' + me.person)));
      } catch { throw new Refused("That recovery code doesn't open your keys. Check it against the one your phone showed.", 403); }
      const encPublic = unb64(me.key.enc_public), signPublic = unb64(me.key.sign_public);
      const encPriv = await privateKey('X25519', unb64(secret.enc), ['deriveBits']);
      const signPriv = await privateKey('Ed25519', unb64(secret.sign), ['sign']);
      const probe = utf8(V + '|browser-check|' + me.person);
      const signed = new Uint8Array(await subtle.sign({ name: 'Ed25519' }, signPriv, probe));
      if (!await encMatches(encPriv, encPublic) || !await verify(signPublic, signed, probe))
        throw new Refused("This Hi Hi's copy of your keys doesn't match your recovery copy. Don't use it for rooms.", 409);
      this.dev = { ...this.dev, person: me.person, enc: encPriv, encPublic, signPublic, verified: secret.verified || {} };
      if (this.store) await this.store.set(this.dev);
      this.cache.clear();
    },

    /** The whole set-up from the window: it asks this Hi Hi for a pairing code (you are signed in). */
    async connect(recoveryCode) {
      const r = await fetch(this.base + 'api/boards/code', { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Hihi': '1' }, body: '{}' });
      const got = await r.json().catch(() => ({}));
      if (!r.ok) throw new Refused(got.error || "This Hi Hi didn't give a pairing code.", r.status);
      await this.pair(got.code, 'Hi Hi window');
      try {
        await this.restore(recoveryCode);
      } catch (e) {
        this.dev = null;
        throw e;
      }
    },

    async forget() {
      this.dev = null;
      this.cache.clear();
      if (this.store) await this.store.set(null);
    },

    // ── people and keys ──
    async loadPeople() {
      const r = await this.api('GET', 'people');
      this.people.clear();
      for (const p of r.people) this.people.set(p.id, p);
    },

    /** A person is trusted when the phone had checked them: their person id pinned to this fingerprint. */
    async trusted(user, person) {
      const p = this.people.get(user);
      if (!p || !p.key || p.key.person !== person) return null;
      const fp = await fingerprint(unb64(p.key.enc_public), unb64(p.key.sign_public));
      return this.dev.verified[person] === fp ? unb64(p.key.sign_public) : null;
    },

    name(user) {
      if (user === this.dev.user) return 'You';
      const p = this.people.get(user);
      return p ? p.name : 'Someone who left';
    },

    async keysFor(board) {
      const c = this.room(board);
      const r = await this.api('GET', 'boards/' + board + '/keys');
      for (const e of r.envelopes) {
        if (c.keys[e.epoch]) continue;
        const signer = e.sender === this.dev.user ? this.dev.signPublic : await this.trusted(e.sender, e.sender_person);
        if (!signer) { c.unchecked = e.sender; continue; }
        const info = utf8(V + '|board-key|' + board + '|' + e.epoch + '|' + this.dev.person);
        const sealedBytes = unb64(e.sealed);
        if (!await verify(signer, unb64(e.signature), join(info, sealedBytes))) continue;
        try { c.keys[e.epoch] = await hpkeOpen(this.dev.enc, this.dev.encPublic, sealedBytes, info); } catch { c.unchecked = e.sender; }
      }
    },

    room(board) {
      if (!this.cache.has(board)) this.cache.set(board, { keys: {}, items: new Map(), cursor: 0 });
      return this.cache.get(board);
    },

    /** Your boards on this Hi Hi, with their names opened where this browser has the key. */
    async boards() {
      await this.load();
      await this.loadPeople();
      const r = await this.api('GET', 'boards');
      const out = [];
      for (const b of r.boards) {
        const c = this.room(b.id);
        c.card = b;
        await this.keysFor(b.id);
        let name = null;
        const k = c.keys[b.name_epoch];
        if (k) try { name = dec.decode(await open(k, unb64(b.name_data), V + '|name|' + b.id + '|' + b.name_epoch)); } catch { /* unreadable */ }
        out.push({ id: b.id, name: name || 'A room you can’t open here yet', readable: !!name, mine: b.owner === this.dev.user,
          waiting: !name && c.unchecked ? this.name(c.unchecked) : null });
      }
      return out;
    },

    /** The board's notes, oldest first, opened. Unknown kinds read as talk, as on the phone. */
    async items(board) {
      const c = this.room(board);
      for (let more = true; more;) {
        const page = await this.api('GET', 'boards/' + board + '/items?since=' + c.cursor);
        for (const row of page.items) {
          if (row.deleted) c.items.delete(row.id); else c.items.set(row.id, row);
          c.cursor = Math.max(c.cursor, row.seq);
        }
        more = page.more && page.items.length > 0;
      }
      const out = [];
      for (const row of [...c.items.values()].sort((a, b) => a.created_at < b.created_at ? -1 : a.created_at > b.created_at ? 1 : 0)) {
        const it = { id: row.id, board, author: row.author, at: row.created_at, kind: 'talk', text: '', url: '', title: '',
          replyTo: null, act: '', value: '', file: null, unreadable: false };
        const k = c.keys[row.epoch];
        try {
          if (!k) throw new Error('no key');
          fill(it, JSON.parse(dec.decode(await open(k, unb64(row.data),
            V + '|item|' + board + '|' + row.id + '|' + row.epoch + '|' + row.author_person))));
        } catch { it.unreadable = true; it.text = "A note this browser can't open yet."; }
        out.push(it);
      }
      return out;
    },

    writable(board) {
      const c = this.room(board);
      if (!c.card) throw new Refused('Open the list of rooms first.', 400);
      if (c.card.needs_rotation) throw new Refused('Someone left this room. Open it on your phone once, so it makes a new key.', 409);
      if (!c.keys[c.card.epoch]) throw new Refused("This browser doesn't have the room's current key yet.", 409);
      return c.keys[c.card.epoch];
    },

    async post(board, plain) {
      const key = this.writable(board), epoch = this.room(board).card.epoch, id = uuid();
      if (utf8(JSON.stringify(plain)).length > 150000) throw new Refused('That is too long for one note.', 413);
      const data = await seal(key, utf8(JSON.stringify(plain)), V + '|item|' + board + '|' + id + '|' + epoch + '|' + this.dev.person);
      await this.api('POST', 'boards/' + board + '/items', { id, epoch, data: b64(data) });
      return id;
    },

    write(board, text, replyTo) {
      return this.post(board, { v: 1, text, url: firstLink(text), title: '', reply_to: replyTo || null, at: new Date().toISOString() });
    },

    async remove(board, it) {
      if (it.kind === 'file') {
        try { await this.api('DELETE', 'boards/' + board + '/files/' + it.file.id); } catch (e) { if (e.status !== 404) throw e; }
      }
      await this.api('DELETE', 'boards/' + board + '/items/' + it.id);
      this.room(board).items.delete(it.id);
    },

    /** Seals a file here in 192 KB pieces with a key of its own, sends them, then the note with the key. */
    async putFile(board, name, type, bytes, text) {
      this.writable(board);
      if (bytes.length > MAX_FILE) throw new Refused('Files go up to 25 MB.', 413);
      name = String(name).replace(/[\\/\u0000-\u001f]/g, '_').trim().slice(0, 120) || 'file';
      const key = globalThis.crypto.getRandomValues(new Uint8Array(32)), id = uuid();
      const pieces = Math.max(1, Math.ceil(bytes.length / PIECE)), sealed = [];
      for (let n = 0; n < pieces; n++)
        sealed.push(await seal(key, bytes.subarray(n * PIECE, (n + 1) * PIECE), pieceAad(board, id, n, pieces)));
      await this.api('POST', 'boards/' + board + '/files', { id, size: sealed.reduce((s, p) => s + p.length, 0), chunks: pieces });
      for (let n = 0; n < pieces; n++) await this.api('PUT', 'boards/' + board + '/files/' + id + '/' + n, { data: b64(sealed[n]) });
      const file = { id, key: b64(key), size: bytes.length, pieces, type: type || '', sha256: hex(await sha256(bytes)) };
      return this.post(board, { v: 1, kind: 'file', text: (text ? text + '\n' : '') + 'File: ' + name + ' (' + sizeOf(bytes.length) + ')',
        url: '', title: name, reply_to: null, at: new Date().toISOString(), file });
    },

    /** A file from the room: every piece checked, then the whole against its hash. */
    async getFile(it) {
      const f = it.file, key = unb64(f.key), parts = [];
      for (let n = 0; n < f.pieces; n++) {
        const got = await this.api('GET', 'boards/' + it.board + '/files/' + f.id + '/' + n);
        try { parts.push(await open(key, unb64(got.data), pieceAad(it.board, f.id, n, f.pieces))); } catch {
          throw new Refused("That file was changed on the way. It wasn't opened.", 422);
        }
      }
      const all = join(...parts);
      if (all.length !== f.size || hex(await sha256(all)) !== f.sha256)
        throw new Refused("That file was changed on the way. It wasn't opened.", 422);
      return all;
    },
  };

  const pieceAad = (board, file, n, pieces) => V + '|file|' + board + '|' + file + '|' + n + '|' + pieces;
  const sizeOf = n => n < 1024 ? n + ' bytes' : n < 1048576 ? Math.round(n / 1024) + ' KB' : (n / 1048576).toFixed(1) + ' MB';
  const firstLink = text => { const m = /https?:\/\/[^\s<>"']+/.exec(text || ''); return m ? m[0].replace(/[.,;:!?)\]]+$/, '') : ''; };

  function fill(it, p) {
    it.kind = typeof p.kind === 'string' ? p.kind : 'talk';
    it.text = String(p.text || ''); it.url = String(p.url || ''); it.title = String(p.title || '');
    it.replyTo = typeof p.reply_to === 'string' ? p.reply_to : null;
    if (p.at) it.at = String(p.at);
    it.act = String(p.do || ''); it.value = String(p.value || '');
    const f = p.file;
    const fileOk = f && /^[0-9a-f-]{36}$/.test(f.id) && typeof f.key === 'string' && Number.isInteger(f.size) && f.size >= 0
      && f.size <= MAX_FILE && Number.isInteger(f.pieces) && f.pieces >= 1 && f.pieces <= MAX_FILE / PIECE + 1
      && /^[0-9a-f]{64}$/.test(f.sha256);
    if (it.kind === 'button' && !(['call', 'map', 'text'].includes(it.act) && it.value)) it.kind = 'talk';
    if (it.kind === 'file' && !fileOk) it.kind = 'talk';
    if (it.kind === 'file') it.file = f;
    if (!['pin', 'button', 'file'].includes(it.kind)) it.kind = 'talk';
    if (!/^https?:\/\//.test(it.url)) it.url = '';
  }

  /** As on the phone: hot links and buttons apart, replies one level under the note that started it. */
  function arrange(items) {
    const byId = new Map(items.map(i => [i.id, i])), pins = [], top = [], replies = new Map(), depth = new Map();
    const up = i => (i.kind === 'pin' || i.kind === 'button') && !i.unreadable;
    for (const it of items) if (up(it)) pins.push(it);
    for (const it of items) {
      if (up(it)) continue;
      let root = it.replyTo;
      for (let hops = 0; root && hops < 20; hops++) {
        const above = byId.get(root);
        if (!above || up(above)) { root = null; break; }
        if (!above.replyTo || !byId.has(above.replyTo)) break;
        root = above.replyTo;
      }
      if (!root || root === it.id) top.push(it);
      else { if (!replies.has(root)) replies.set(root, []); replies.get(root).push(it); }
    }
    const talk = [], placed = new Set();
    for (const t of top) {
      talk.push(t); depth.set(t.id, 0); placed.add(t.id);
      for (const r of replies.get(t.id) || []) { talk.push(r); depth.set(r.id, 1); placed.add(r.id); }
    }
    for (const it of items) if (!up(it) && !placed.has(it.id)) { talk.push(it); depth.set(it.id, 0); }
    return { pins, talk, depth, byId };
  }

  // ── the page ───────────────────────────────────────────────────────────
  function el(tag, attrs, ...kids) {
    const e = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs || {})) {
      if (v == null || v === false) continue;
      if (k.startsWith('on')) e.addEventListener(k.slice(2), v); else if (k === 'class') e.className = v; else e.setAttribute(k, v === true ? '' : v);
    }
    for (const k of kids.flat()) if (k != null && k !== false) e.append(k);
    return e;
  }

  /** Draws the rooms list into el, or the set-up button when this browser isn't a device yet. */
  async function mount(where) {
    where.replaceChildren(el('p', { class: 'locked-hint' }, 'Opening your rooms…'));
    if (!await L.ready()) {
      where.replaceChildren(
        el('p', { class: 'locked-hint' }, 'Rooms are sealed end to end: only the devices of the people in a room can read it. Set this ' +
          'browser up as one more device of yours to read and write your rooms here.'),
        el('button', { type: 'button', class: 'go', onclick: () => setup(where) }, 'Open my rooms here'));
      return;
    }
    let list;
    try { list = await L.boards(); } catch (e) { where.replaceChildren(el('p', { class: 'err' }, e.message)); return; }
    where.replaceChildren(
      list.length ? el('ul', { class: 'locked-list' }, list.map(b => el('li', {},
        el('button', { type: 'button', disabled: !b.readable, onclick: () => openRoom(b.id, b.name) }, b.name),
        b.waiting ? el('span', { class: 'locked-hint' }, ' · check ' + b.waiting + ' on your phone first') : null)))
        : el('p', { class: 'locked-hint' }, 'No rooms on this Hi Hi yet. Make one in My Hi Hi on your phone.'),
      el('p', {}, el('button', { type: 'button', onclick: () => mount(where) }, 'Refresh'), ' ',
        el('button', { type: 'button', onclick: async () => { if (confirm('Forget your keys in this browser? Your phone keeps them.')) { await L.forget(); mount(where); } } },
          'Forget this browser')));
  }

  function setup(where) {
    const code = el('input', { autocomplete: 'off', autocapitalize: 'characters', spellcheck: 'false', placeholder: 'XXXX-XXXX-XXXX-XXXX-XXXX-XXXX-XXXX-XXXX', required: true });
    const err = el('p', { class: 'err', role: 'alert' });
    const d = el('dialog', { class: 'locked-dialog' }, el('form', { method: 'dialog', onsubmit: async e => {
      e.preventDefault();
      err.textContent = '';
      try {
        await L.connect(code.value);
        d.close(); d.remove(); mount(where);
      } catch (x) { err.textContent = x.message; }
    } },
    el('h2', {}, 'Open my rooms here'),
    el('p', { class: 'locked-hint' }, 'Type the recovery code My Hi Hi showed you when you first set up rooms. It opens the copy ' +
      'of your keys kept on this Hi Hi. The code isn’t kept; the keys stay in this browser until you forget it.'),
    el('label', {}, 'Recovery code', code), err,
    el('p', {}, el('button', { class: 'go' }, 'Open'), ' ', el('button', { type: 'button', onclick: () => { d.close(); d.remove(); } }, 'Cancel'))));
    document.body.append(d);
    d.showModal();
    code.focus();
  }

  let shown = null;
  async function openRoom(board, name) {
    if (!shown) {
      shown = el('dialog', { class: 'locked-room', onclose: () => { shown.remove(); shown = null; } });
      document.body.append(shown);
      shown.showModal();
    }
    const d = shown;
    d.replaceChildren(el('p', { class: 'locked-hint' }, 'Opening ' + name + '…'));
    let items;
    try { await L.keysFor(board); items = await L.items(board); } catch (e) {
      d.replaceChildren(el('p', { class: 'err' }, e.message), el('button', { type: 'button', onclick: () => d.close() }, 'Close'));
      return;
    }
    const r = arrange(items);
    let replyTo = null;
    const when = it => (it.at || '').slice(0, 10);
    const err = el('p', { class: 'err', role: 'alert' });
    const act = fn => async (...args) => { err.textContent = ''; try { await fn(...args); } catch (e) { err.textContent = e.message; } };
    const reload = () => openRoom(board, name);
    const mine = it => it.author === L.dev.user || L.room(board).card.owner === L.dev.user;
    const head = el('header', { class: 'locked-head' }, el('h2', {}, name),
      el('button', { type: 'button', onclick: act(reload) }, 'Refresh'), el('button', { type: 'button', onclick: () => d.close() }, 'Close'));
    const links = r.pins.length ? el('section', { class: 'locked-pins' }, r.pins.map(p => pinButton(p))) : null;
    const talk = el('section', { class: 'locked-talk' }, r.talk.map(it => el('article', { class: r.depth.get(it.id) ? 'reply' : null },
      el('div', { class: 'who' }, el('strong', {}, L.name(it.author)), ' · ' + when(it)),
      el('div', { class: it.unreadable ? 'said faint' : 'said' }, words(it)),
      el('div', { class: 'acts' },
        it.kind === 'file' ? el('button', { type: 'button', onclick: act(() => download(it)) }, 'Download (' + sizeOf(it.file.size) + ')') : null,
        it.unreadable ? null : el('button', { type: 'button', onclick: () => { replyTo = it; replying.textContent = 'Replying to ' + L.name(it.author) + ': ' + it.text.slice(0, 60); box.focus(); } }, 'Reply'),
        mine(it) ? el('button', { type: 'button', onclick: act(async () => { if (confirm('Delete this note for everyone?')) { await L.remove(board, it); reload(); } }) }, 'Delete') : null))));
    const replying = el('p', { class: 'locked-hint' });
    const box = el('textarea', { rows: 3, placeholder: 'Write a message or paste a link' });
    const file = el('input', { type: 'file', hidden: true, onchange: act(async () => {
      const f = file.files[0];
      if (!f) return;
      if (f.size > MAX_FILE) throw new Refused('Files go up to 25 MB.', 413);
      err.textContent = 'Sealing and sending ' + f.name + '…';
      await L.putFile(board, f.name, f.type, new Uint8Array(await f.arrayBuffer()), '');
      reload();
    }) });
    let canWrite = true;
    try { L.writable(board); } catch (e) { canWrite = false; err.textContent = e.message; }
    const send = act(async () => {
      const text = box.value.trim();
      if (!text) return;
      await L.write(board, text, replyTo && replyTo.id);
      reload();
    });
    d.replaceChildren(head, links, talk, canWrite ? el('form', { class: 'locked-write', onsubmit: e => { e.preventDefault(); send(); } }, replying, box, el('p', {}, el('button', { class: 'go' }, 'Send'), ' ',
      el('button', { type: 'button', onclick: () => file.click() }, 'Add a file'), file)) : null, err);
    talk.scrollTop = talk.scrollHeight;
  }

  function words(it) {
    if (!it.url) return it.text;
    const at = it.text.indexOf(it.url);
    const a = el('a', { href: it.url, target: '_blank', rel: 'noopener noreferrer' }, it.url);
    return at < 0 ? [it.text, ' ', a] : [it.text.slice(0, at), a, it.text.slice(at + it.url.length)];
  }

  /** A hot link opens in a tab. A button shows what it does here, since a computer has no dialer. */
  function pinButton(p) {
    if (p.kind === 'pin') return el('a', { class: 'locked-pin', href: p.url, target: '_blank', rel: 'noopener noreferrer' }, p.title || p.url);
    const what = p.act === 'call' ? 'Call ' : p.act === 'text' ? 'Text ' : 'Directions: ';
    const go = p.act === 'map' ? 'https://www.openstreetmap.org/search?query=' + encodeURIComponent(p.value)
      : (p.act === 'call' ? 'tel:' : 'sms:') + p.value.replace(/[^+0-9*#]/g, '');
    return el('a', { class: 'locked-pin', href: go, target: p.act === 'map' ? '_blank' : null, rel: 'noopener noreferrer',
      title: p.value }, what + p.title, el('small', {}, ' ' + p.value));
  }

  async function download(it) {
    const bytes = await L.getFile(it);
    const url = URL.createObjectURL(new Blob([bytes], { type: 'application/octet-stream' }));
    const a = el('a', { href: url, download: it.title || 'file' });
    document.body.append(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 60000);
  }

  L.mount = mount;
  globalThis.lockedRooms = mount;          // the Ideas page's Rooms section calls this
  L.open = id => L.boards().then(list => { const b = list.find(x => x.id === id); if (b && b.readable) openRoom(b.id, b.name); });
  L._test = { hpkeOpen, open, seal, verify, hkdf, unbase32, fingerprint, encMatches, privateKey, arrange, fill, b64, unb64, utf8, join };
  globalThis.locked = L;
  if (typeof module !== 'undefined') module.exports = L;
})();
