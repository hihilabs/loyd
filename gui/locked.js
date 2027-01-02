// Locked boards (rooms) in the Loyd window: this browser joins as one more device of yours.
//
// The boards are sealed end to end (hihi.labs apps/ideas/LOCKED_BOARDS.md): only devices holding the
// person's keys can read them. Loyd on the phone makes those keys; this page takes the same keys
// from the recovery copy on this Loyd, opened with the recovery code that was shown once on the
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
  function base32(bytes) {
    let out = '', bits = 0, have = 0;
    for (const b of bytes) {
      bits = ((bits << 8) | b) & 0xffff; have += 8;
      while (have >= 5) { have -= 5; out += B32[(bits >> have) & 31]; }
    }
    if (have > 0) out += B32[(bits << (5 - have)) & 31];
    return out;
  }
  const uuid = () => globalThis.crypto.randomUUID();
  const random = n => globalThis.crypto.getRandomValues(new Uint8Array(n));
  const b64url = bytes => b64(bytes).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
  const unb64url = s => unb64(s.replace(/-/g, '+').replace(/_/g, '/') + '='.repeat((4 - s.length % 4) % 4));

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

  /** Seals a board key to someone's X25519 public key: HPKE base mode, a fresh ephemeral key each time. */
  async function hpkeSeal(recipientPublic, plain, info) {
    const e = await subtle.generateKey({ name: 'X25519' }, true, ['deriveBits']);
    const pkE = new Uint8Array(await subtle.exportKey('raw', e.publicKey));
    const prk = await labeledExtract(KEM, new Uint8Array(0), 'eae_prk', await dh(e.privateKey, recipientPublic));
    const shared = await labeledExpand(KEM, prk, 'shared_secret', join(pkE, recipientPublic), 32);
    const none = new Uint8Array(0);
    const context = join(Uint8Array.of(0), await labeledExtract(SUITE, none, 'psk_id_hash', none),
      await labeledExtract(SUITE, none, 'info_hash', info));
    const secret = await labeledExtract(SUITE, shared, 'secret', none);
    const key = await labeledExpand(SUITE, secret, 'key', context, 32);
    const nonce = await labeledExpand(SUITE, secret, 'base_nonce', context, 12);
    const k = await subtle.importKey('raw', key, 'AES-GCM', false, ['encrypt']);
    return join(pkE, new Uint8Array(await subtle.encrypt({ name: 'AES-GCM', iv: nonce, additionalData: none }, k, plain)));
  }

  /** A raw 32-byte private key out of a freshly made, still extractable key (PKCS#8 ends with it). */
  const rawPrivate = async key => new Uint8Array(await subtle.exportKey('pkcs8', key)).slice(-32);
  async function sealWith(key, plain, aad) {
    const nonce = random(12);
    return join(nonce, new Uint8Array(await subtle.encrypt({ name: 'AES-GCM', iv: nonce, additionalData: utf8(aad) }, key, plain)));
  }
  async function openWith(key, data, aad) {
    return new Uint8Array(await subtle.decrypt({ name: 'AES-GCM', iv: data.subarray(0, 12), additionalData: utf8(aad) }, key, data.subarray(12)));
  }
  async function hmacWith(key, data) {
    const k = await subtle.importKey('raw', key, { name: 'HMAC', hash: 'SHA-256' }, false, ['sign']);
    return new Uint8Array(await subtle.sign('HMAC', k, data));
  }
  /** Invites: one secret in the link, two keys from it (as on the phone, Crypto.inviteAuth/inviteProof). */
  const inviteAuth = async secret => hex(await hkdf(secret, V, 'invite-auth', 32));
  const inviteProof = async (secret, person, encPublic, signPublic) => b64(await hmacWith(await hkdf(secret, V, 'invite-proof', 32),
    utf8(V + '|invite|' + person + '|' + encPublic + '|' + signPublic)));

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
    base: '',                 // '' = this Loyd; the checks point it at a test server
    wrap: null,               // the key a signed-in window seals its kept record with (wrapKey)
    reach: '',                // the address friends open (the window's Phone address); '' = wherever this page is
    store: typeof indexedDB === 'undefined' ? null : idb,
    dev: null,                // {token, user, person, enc: CryptoKey, encPublic, signPublic, verified}
    cache: new Map(),         // board id -> {keys: {epoch: bytes}, items: Map, cursor}
    people: new Map(),        // user id -> {name, key}
    came: [],                 // who this browser let in since it opened: {board, name}
    Refused,

    async api(method, path, body) {
      const headers = { Accept: 'application/json' };
      if (this.dev && this.dev.token) headers.Authorization = 'Bearer ' + this.dev.token;
      if (body !== undefined) headers['Content-Type'] = 'application/json';
      let r;
      try {
        r = await fetch(this.base + 'ideas/api/' + path, { method, headers, body: body === undefined ? undefined : JSON.stringify(body) });
      } catch { throw new Refused("Can't reach this Loyd.", 0); }
      let got = {};
      try { got = await r.json(); } catch { /* not JSON */ }
      if (!r.ok) throw new Refused(got.error || 'That went wrong (' + r.status + ').', r.status);
      return got;
    },

    async load() {
      if (this.dev || !this.store) return this.dev;
      const rec = await this.store.get();
      if (rec && rec.v === 2) return this.unseal(rec);
      this.dev = rec;
      return this.dev;
    },

    /**
     * Keeping the keys in a signed-in window (the Loyd window's app keeps its pages' data on disk). What
     * goes to disk is sealed with a key this Loyd hands only to a signed-in window (api/boards/wrap), and
     * holds no private key: just the key to this Loyd's recovery copy, the room token, invites and who is
     * checked. Opening means a sign-in here plus that record, then the recovery copy as with the code.
     * A plain browser with no sign-in (a friend in by a link) keeps its keys as before.
     */
    async wrapKey() {
      if (this.wrap) return this.wrap;
      try {
        const r = await fetch(this.base + 'api/boards/wrap', { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Hihi': '1' }, body: '{}' });
        if (!r.ok) return null;
        this.wrap = await subtle.importKey('raw', unb64((await r.json()).key), 'AES-GCM', false, ['encrypt', 'decrypt']);
      } catch { return null; }
      return this.wrap;
    },

    async unseal(rec) {
      const k = await this.wrapKey();
      if (!k) return null;                     // signed out: the record waits for the next sign-in
      let s;
      try { s = JSON.parse(dec.decode(await openWith(k, unb64(rec.sealed), V + '|device|' + rec.user))); } catch {
        await this.store.set(null);            // this Loyd's sealing key changed: the recovery code opens them again
        return null;
      }
      this.dev = { token: s.token, user: s.user, name: s.name, guest: s.guest };
      try {
        await this.restoreWith(unb64(s.rk), { verified: s.verified, invites: s.invites }, false);
      } catch (e) {
        this.dev = null;
        if (e.status) await this.store.set(null);     // refused (token gone, keys changed), not just offline
        return null;
      }
      return this.dev;
    },

    /** True when this browser holds your keys and this Loyd still agrees they are yours. Asked from two
     *  places at once it looks once: a half-opened record would read as somebody else's keys. */
    ready() {
      if (!this.readying) this.readying = this.look().finally(() => { this.readying = null; });
      return this.readying;
    },

    async look() {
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
        const r = await this.api('POST', 'pair', { code, label: label || 'Loyd window' });
        this.dev = { token: r.token, user: r.user };
      } catch (e) { this.dev = saved; throw e; }
    },

    /** Step two: your keys, from the recovery copy on this Loyd and the code the phone showed once. */
    async restore(typed) {
      const code = unbase32(typed);
      if (!code) throw new Refused('A recovery code is 32 letters and numbers.', 400);
      await this.restoreWith(await hkdf(code, V, 'recovery', 32));
    },

    /** The keys from this Loyd's recovery copy, opened with rk (raw bytes: from the code, or a kept record). */
    async restoreWith(rk, keep = {}, save = true) {
      const me = await this.api('GET', 'me');
      if (!me.key || !me.recovery_blob)
        throw new Refused('This Loyd has no room keys for you yet. Choose Start my rooms here, or set up rooms in the Loyd app first.', 409);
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
        throw new Refused("This Loyd's copy of your keys doesn't match your recovery copy. Don't use it for rooms.", 409);
      this.dev = { ...this.dev, person: me.person, enc: encPriv, encPublic, signPublic,
        verified: { ...(secret.verified || {}), ...(keep.verified || {}) },
        sign: await privateKey('Ed25519', unb64(secret.sign), ['sign']),
        rk: await subtle.importKey('raw', rk, 'AES-GCM', false, ['encrypt', 'decrypt']), rkRaw: rk.slice(), invites: keep.invites || {} };
      if (save) await this.save();
      this.cache.clear();
    },

    async save() {
      if (!this.store) return;
      if (!this.dev) return this.store.set(null);
      const { rkRaw, ...rest } = this.dev;           // the raw recovery key never goes to disk unsealed
      const k = rkRaw && await this.wrapKey();
      if (!k) return this.store.set(rest);
      const { token, user, name, guest, person, verified, invites } = this.dev;
      const plain = utf8(JSON.stringify({ token, user, name, guest, person, verified, invites, rk: b64(rkRaw) }));
      await this.store.set({ v: 2, user, sealed: b64(await sealWith(k, plain, V + '|device|' + user)) });
    },

    /**
     * A new person, made in this browser (someone joining with no Loyd app): keys, a recovery copy on
     * this Loyd, and the recovery code, returned once to show and never kept.
     */
    async newIdentity() {
      await canSeal();
      const e = await subtle.generateKey({ name: 'X25519' }, true, ['deriveBits']);
      const g = await subtle.generateKey({ name: 'Ed25519' }, true, ['sign', 'verify']);
      const encRaw = await rawPrivate(e.privateKey), signRaw = await rawPrivate(g.privateKey);
      const encPublic = new Uint8Array(await subtle.exportKey('raw', e.publicKey));
      const signPublic = new Uint8Array(await subtle.exportKey('raw', g.publicKey));
      const code = random(20), person = uuid();
      const rkRaw = await hkdf(code, V, 'recovery', 32);
      const rk = await subtle.importKey('raw', rkRaw, 'AES-GCM', false, ['encrypt', 'decrypt']);
      const blob = await sealWith(rk, utf8(JSON.stringify({ enc: b64(encRaw), sign: b64(signRaw), verified: {} })), V + '|recovery|' + person);
      await this.api('PUT', 'key', { person, enc_public: b64(encPublic), sign_public: b64(signPublic), recovery_blob: b64(blob) });
      this.dev = { ...this.dev, person, encPublic, signPublic, verified: {}, invites: {}, rk, rkRaw,
        enc: await privateKey('X25519', encRaw, ['deriveBits']), sign: await privateKey('Ed25519', signRaw, ['sign']) };
      encRaw.fill(0); signRaw.fill(0);
      await this.save();
      return base32(code).replace(/(.{4})(?=.)/g, '$1-');
    },

    /** Saves who this person has checked into the recovery copy, so another device of theirs knows too. */
    async putKey() {
      const me = await this.api('GET', 'me');
      const aad = V + '|recovery|' + this.dev.person;
      const secret = JSON.parse(dec.decode(await openWith(this.dev.rk, unb64(me.recovery_blob), aad)));
      secret.verified = { ...(secret.verified || {}), ...this.dev.verified };
      const blob = await sealWith(this.dev.rk, utf8(JSON.stringify(secret)), aad);
      await this.api('PUT', 'key', { person: this.dev.person, enc_public: b64(this.dev.encPublic),
        sign_public: b64(this.dev.signPublic), recovery_blob: b64(blob) });
    },

    async fingerprint() { return fingerprint(this.dev.encPublic, this.dev.signPublic); },

    async envelope(board, epoch, user, person, encPublic, key) {
      const info = utf8(V + '|board-key|' + board + '|' + epoch + '|' + person);
      const sealedBytes = await hpkeSeal(encPublic, key, info);
      const signature = new Uint8Array(await subtle.sign({ name: 'Ed25519' }, this.dev.sign, join(info, sealedBytes)));
      return { user, sealed: b64(sealedBytes), signature: b64(signature) };
    },

    /** A new room, with its first key sealed to me. */
    async createRoom(name) {
      name = String(name || '').trim();
      if (!name) throw new Refused('Give the room a name.', 400);
      if (name.length > 80) throw new Refused('That name is too long.', 400);
      const id = uuid(), key = random(32);
      const nameData = await seal(key, utf8(name), V + '|name|' + id + '|1');
      const env = await this.envelope(id, 1, this.dev.user, this.dev.person, this.dev.encPublic, key);
      await this.api('POST', 'boards', { id, name_data: b64(nameData), envelope: { sealed: env.sealed, signature: env.signature } });
      this.room(id).keys[1] = key;
      return id;
    },

    /** People on a room who lack its keys get every one I hold, if I checked them. */
    async handOn(board) {
      const c = this.room(board);
      if (!c.card || c.card.needs_rotation || !c.keys[c.card.epoch]) return;
      const rows = (await this.api('GET', 'boards/' + board + '/members')).members;
      for (const m of rows) {
        if (m.id === this.dev.user || m.has_current_key || !m.key) continue;
        if (!await this.trusted(m.id, m.key.person)) continue;
        for (const epoch of Object.keys(c.keys)) {
          try {
            await this.api('POST', 'boards/' + board + '/keys', { epoch: +epoch,
              envelopes: [await this.envelope(board, +epoch, m.id, m.key.person, unb64(m.key.enc_public), c.keys[epoch])] });
          } catch (e) { if (e.status !== 409) throw e; }
        }
      }
    },

    // ── invites: a one-time link, by email from here (or by text from the phone) ──
    async invite(board) { return (await this.inviteWith(board)).link; },

    /** {id, link}: the id is what a Tailscale share link is tied to (shareLink). */
    async inviteWith(board) {
      const c = this.room(board);
      if (!c.card || c.card.owner !== this.dev.user) throw new Refused('Only the person who made the room invites people.', 403);
      const secret = random(32), id = uuid();
      await this.api('POST', 'boards/' + board + '/invites', { id, digest: hex(await sha256(utf8(await inviteAuth(secret)))) });
      this.dev.invites = { ...(this.dev.invites || {}), [id]: { board, secret: b64(secret) } };
      await this.save();
      return { id, link: this.origin() + '#j=' + id + '&k=' + b64url(secret) + '&f=' + await this.fingerprint() };
    },

    // ── the Tailscale handshake (tailshare.py): this Loyd makes the link that shares its machine ──
    /** {on, device, rule, reach}: whether this Loyd holds a Tailscale key, and the machine it shares. */
    async share() {
      try { return await this.api('GET', 'share'); } catch { return { on: false }; }
    },
    /** The one-time Tailscale link that goes out with one invite. */
    async shareLink(board, invite) { return (await this.api('POST', 'boards/' + board + '/invites/' + invite + '/share')).url; },
    /** {invite id: {state: 'waiting' | 'accepted', by}} for the invites that went out with a share link. */
    async shares(board) {
      try { return (await this.api('GET', 'boards/' + board + '/shares')).shares || {}; } catch { return {}; }
    },
    /** The signed-in window only: keep a Tailscale key on this Loyd ({which: [...]} asks which machine). */
    async shareConnect(key, device) { return this.window(this.base + 'api/share', { key, device: device || '' }); },
    async shareOff() { return this.window(this.base + 'api/share/off', {}); },
    async window(url, body) {
      let r;
      try {
        r = await fetch(url, { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Hihi': '1' }, body: JSON.stringify(body) });
      } catch { throw new Refused("Can't reach this Loyd.", 0); }
      let got = {};
      try { got = await r.json(); } catch { /* not JSON */ }
      if (!r.ok) throw new Refused(got.error || 'That went wrong (' + r.status + ').', r.status);
      return got;
    },

    origin() {
      if (this.base) return this.base;
      if (this.reach && /^https:\/\//.test(this.reach)) return this.reach.replace(/\/*$/, '/');
      return location.origin + '/';
    },

    /** True when an invite link would only open on this computer (a window on 127.0.0.1 with no Phone address yet). */
    localOnly() {
      const h = new URL(this.origin(), location.href).hostname;
      return h === 'localhost' || h === '::1' || h === '[::1]' || /^127\./.test(h);
    },

    async invites(board) {
      const rows = (await this.api('GET', 'boards/' + board + '/invites')).invites;
      return rows.map(r => ({ id: r.id, expires: r.expires, used: r.user != null, mine: !!(this.dev.invites || {})[r.id],
        bad: !!((this.dev.invites || {})[r.id] || {}).bad }));
    },

    async takeBack(board, id) {
      await this.api('DELETE', 'boards/' + board + '/invites/' + id);
      delete (this.dev.invites || {})[id];
      await this.save();
    },

    /** Lets in whoever used an invite made here. The page calls it every few seconds while one is out, so
     *  a friend waits seconds, not until the rooms list is next opened. */
    async letIn() {
      if (!this.dev || !this.dev.person || !Object.keys(this.dev.invites || {}).length) return;
      const before = this.came.length;
      try {
        await this.loadPeople();
        await this.checkInvites();
        if (this.came.length > before) await this.boards();          // hands them the room's keys
      } catch { /* this Loyd is away: the next look tries again */ }
    },

    /** Someone used one of this browser's invites: if their keys carry the link's proof, they are let in. */
    checkInvites() {
      if (!this.checking) this.checking = this.checkInvitesOnce().finally(() => { this.checking = null; });
      return this.checking;
    },

    async checkInvitesOnce() {
      const mine = this.dev.invites || {};
      const boardsDone = new Set();
      let changed = false;
      for (const [id, inv] of Object.entries(mine)) {
        if (boardsDone.has(inv.board)) continue;
        boardsDone.add(inv.board);
        let rows;
        try { rows = (await this.api('GET', 'boards/' + inv.board + '/invites')).invites; } catch (e) {
          if (e.status === 404) { delete mine[id]; changed = true; continue; }
          throw e;
        }
        const open = new Set(rows.map(r => r.id));
        for (const r of rows) {
          const kept = mine[r.id];
          if (!kept || r.user == null || !r.proof || kept.bad) continue;
          const p = this.people.get(r.user);
          if (!p || !p.key) continue;                                   // their keys aren't up yet
          const want = await inviteProof(unb64(kept.secret), p.key.person, p.key.enc_public, p.key.sign_public);
          if (want !== r.proof) { kept.bad = true; changed = true; continue; }
          this.dev.verified = { ...this.dev.verified, [p.key.person]: await fingerprint(unb64(p.key.enc_public), unb64(p.key.sign_public)) };
          await this.api('POST', 'boards/' + inv.board + '/members', { user: r.user });
          await this.api('DELETE', 'boards/' + inv.board + '/invites/' + r.id);
          delete mine[r.id];
          changed = true;
          this.came.push({ board: inv.board, name: p.name });
          await this.putKey();
        }
        for (const [other, o] of Object.entries(mine)) if (o.board === inv.board && !open.has(other)) { delete mine[other]; changed = true; }
      }
      if (changed) await this.save();
    },

    /**
     * Joins a room by an invite link, in this browser, as a new person: pairs, makes keys (the recovery
     * code comes back once), sends the proof, and takes the inviter as checked (their fingerprint was in
     * the link). Being let in waits for the inviter's next visit.
     */
    async join(id, secretB64url, hostFingerprint, name) {
      const secret = unb64url(secretB64url);
      if (secret.length !== 32 || !/^[0-9a-f]{64}$/.test(hostFingerprint)) throw new Refused('That invite link is broken. Ask for a new one.', 400);
      name = String(name || '').trim();
      if (!name) throw new Refused('Say what people should call you.', 400);
      await canSeal();                      // before the link is used: it works once
      this.dev = null;
      const r = await this.api('POST', 'pair', { invite: id, auth: await inviteAuth(secret), name, label: 'a browser' });
      this.dev = { token: r.token, user: r.user, name: r.name };
      const code = await this.newIdentity();
      await this.api('POST', 'invite/proof', { id, proof: await inviteProof(secret, this.dev.person, b64(this.dev.encPublic), b64(this.dev.signPublic)) });
      await this.loadPeople();
      for (const p of this.people.values()) {
        if (p.key && await fingerprint(unb64(p.key.enc_public), unb64(p.key.sign_public)) === hostFingerprint) {
          this.dev.verified = { ...this.dev.verified, [p.key.person]: hostFingerprint };
          await this.putKey();
        }
      }
      await this.save();
      return code;
    },

    /** The whole set-up from the window: it asks this Loyd for a pairing code (you are signed in). */
    async connect(recoveryCode) {
      await this.pairHere();
      try {
        await this.restore(recoveryCode);
      } catch (e) {
        this.dev = null;
        throw e;
      }
    },

    /** Who is asking to connect to this Loyd (boards.ask on the server), for whoever runs it and is signed in
     *  to this window. Anyone else, and a Loyd from before asks, gets an empty list. */
    async asks() {
      try {
        const r = await fetch(this.base + 'api/boards/asks', { headers: { 'X-Hihi': '1' } });
        return r.ok ? ((await r.json()).asks || []) : [];
      } catch (e) {
        return [];
      }
    },

    async answerAsk(id, letIn) {
      const r = await fetch(this.base + 'api/boards/asks', { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Hihi': '1' }, body: JSON.stringify({ id, let: letIn }) });
      const got = await r.json().catch(() => ({}));
      if (!r.ok) throw new Refused(got.error || "This Loyd didn't take that answer.", r.status);
    },

    /** Loyd looks at one link or file from a room: only what the person pressed Ask Loyd on is sent (lookat.py). */
    async askLoyd(body) {
      const r = await fetch(this.base + 'api/inspect', { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Hihi': '1' }, body: JSON.stringify(body) });
      const got = await r.json().catch(() => ({}));
      if (!r.ok) throw new Refused(r.status === 401 ? 'Sign in to this Loyd first, then ask again.' : got.error || "Loyd couldn't look at it.", r.status);
      return got;
    },

    async pairHere() {
      const r = await fetch(this.base + 'api/boards/code', { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Hihi': '1' }, body: '{}' });
      const got = await r.json().catch(() => ({}));
      if (!r.ok) throw new Refused(got.error || "This Loyd didn't give a pairing code.", r.status);
      await this.pair(got.code, 'Loyd window');
    },

    /**
     * Rooms started from the window, for someone who never set them up in the Loyd app: new keys made in
     * this browser, their recovery copy on this Loyd, and the recovery code returned once. The Loyd app
     * takes the same keys later with that code (it asks for it when this Loyd already has keys).
     */
    async start() {
      await this.pairHere();
      try {
        if ((await this.api('GET', 'me')).key)
          throw new Refused('You already have rooms on this Loyd. Type your recovery code above instead.', 409);
        const code = await this.newIdentity();
        await this.save();
        return code;
      } catch (e) {
        this.dev = null;
        throw e;
      }
    },

    async forget() {
      if (this.dev && this.dev.rkRaw) this.dev.rkRaw.fill(0);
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

    /** Your boards on this Loyd, with their names opened where this browser has the key. */
    async boards() {
      await this.load();
      await this.loadPeople();
      if (Object.keys(this.dev.invites || {}).length) await this.checkInvites();
      const r = await this.api('GET', 'boards');
      const out = [];
      for (const b of r.boards) {
        const c = this.room(b.id);
        c.card = b;
        await this.keysFor(b.id);
        let name = null;
        const k = c.keys[b.name_epoch];
        if (k) try { name = dec.decode(await open(k, unb64(b.name_data), V + '|name|' + b.id + '|' + b.name_epoch)); } catch { /* unreadable */ }
        try { await this.handOn(b.id); } catch { /* next time */ }
        out.push({ id: b.id, name: name || 'A room you can’t open here yet', readable: !!name, mine: b.owner === this.dev.user, people: b.people,
          waiting: !name && c.unchecked ? this.name(c.unchecked) : null });
      }
      return out;
    },

    /** Allow help (roomhelp.py): may Loyd help in this room, its maker switching that, and a question for him. */
    helpState(board) { return this.api('GET', 'boards/' + board + '/help'); },
    setHelp(board, on) { return this.api('PUT', 'boards/' + board + '/help', { on }); },
    askHelp(board, question, notes) { return this.api('POST', 'boards/' + board + '/help/ask', { question, notes }); },

    /** Fetches what is new on a board since the last look, still sealed. True when there was anything. */
    async pull(board) {
      const c = this.room(board);
      let any = false;
      for (let more = true; more;) {
        const page = await this.api('GET', 'boards/' + board + '/items?since=' + c.cursor);
        for (const row of page.items) {
          if (row.deleted) c.items.delete(row.id); else c.items.set(row.id, row);
          c.cursor = Math.max(c.cursor, row.seq);
          any = true;
        }
        more = page.more && page.items.length > 0;
      }
      return any;
    },

    /** The board's notes, oldest first, opened. Unknown kinds read as talk, as on the phone. */
    async items(board) {
      const c = this.room(board);
      await this.pull(board);
      const out = [];
      for (const row of [...c.items.values()].sort((a, b) => a.created_at < b.created_at ? -1 : a.created_at > b.created_at ? 1 : 0)) {
        const it = { id: row.id, board, author: row.author, at: row.created_at, kind: 'talk', text: '', url: '', title: '',
          replyTo: null, act: '', value: '', file: null, unreadable: false, edited: '', plain: null };
        const k = c.keys[row.epoch];
        try {
          if (!k) throw new Error('no key');
          it.plain = JSON.parse(dec.decode(await open(k, unb64(row.data),
            V + '|item|' + board + '|' + row.id + '|' + row.epoch + '|' + row.author_person)));
          fill(it, it.plain);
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

    /** Changes one of my own notes: sealed again under the same id, so it keeps its place and its replies. */
    async change(board, it, more) {
      if (it.author !== this.dev.user || !it.plain) throw new Refused('Only the person who wrote a note can change it.', 403);
      const key = this.writable(board), epoch = this.room(board).card.epoch;
      const plain = { ...it.plain, ...more, edited: new Date().toISOString() };
      if (utf8(JSON.stringify(plain)).length > 150000) throw new Refused('That is too long for one note.', 413);
      const data = await seal(key, utf8(JSON.stringify(plain)), V + '|item|' + board + '|' + it.id + '|' + epoch + '|' + this.dev.person);
      const row = await this.api('PUT', 'boards/' + board + '/items/' + it.id, { epoch, data: b64(data) });
      this.room(board).items.set(it.id, row);
    },

    edit(board, it, text) {
      text = String(text || '').trim();
      if (!text) throw new Refused('A note needs some words. To take it away, delete it.', 400);
      if (it.kind !== 'talk') throw new Refused('Only a written note can be changed here.', 400);
      return this.change(board, it, { text, url: firstLink(text) });
    },

    editPin(board, it, name, url) {
      const link = firstLink(String(url || '').trim()), title = String(name || '').trim();
      if (it.kind !== 'pin') throw new Refused("That isn't a hot link.", 400);
      if (!link) throw new Refused('That needs to be a web link, starting https://', 400);
      return this.change(board, it, { title, text: title, url: link });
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

  /** Rooms need keys this browser can make (X25519 and Ed25519), and a page opened over https. */
  async function canSeal() {
    try {
      await subtle.generateKey({ name: 'X25519' }, false, ['deriveBits']);
      await subtle.generateKey({ name: 'Ed25519' }, false, ['sign', 'verify']);
    } catch {
      throw new Refused('This browser can’t make the keys a room needs. Update it, or open the same link in an up-to-date ' +
        'Chrome, Safari or Firefox. Nothing was used up: your link still works.', 400);
    }
  }

  const pieceAad = (board, file, n, pieces) => V + '|file|' + board + '|' + file + '|' + n + '|' + pieces;
  const sizeOf = n => n < 1024 ? n + ' bytes' : n < 1048576 ? Math.round(n / 1024) + ' KB' : (n / 1048576).toFixed(1) + ' MB';
  const firstLink = text => { const m = /https?:\/\/[^\s<>"']+/.exec(text || ''); return m ? m[0].replace(/[.,;:!?)\]]+$/, '') : ''; };

  function fill(it, p) {
    it.kind = typeof p.kind === 'string' ? p.kind : 'talk';
    it.text = String(p.text || ''); it.url = String(p.url || ''); it.title = String(p.title || '');
    it.replyTo = typeof p.reply_to === 'string' ? p.reply_to : null;
    if (p.at) it.at = String(p.at);
    it.edited = typeof p.edited === 'string' ? p.edited : '';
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

  // Tags on a link that only tell the site who shared it (the same list as lookat.py and the phone).
  const TRACKING = new Set(['si', 'fbclid', 'gclid', 'dclid', 'gbraid', 'wbraid', 'msclkid', 'igshid', 'igsh', 'mc_cid', 'mc_eid',
    'ref_src', 'ref_url', 'feature', 'pp', 'share_id', 'mibextid', 'twclid', 'yclid', '_hsenc', '_hsmi', 'vero_id',
    'oly_enc_id', 'oly_anon_id', 's_cid', 'spm']);

  /** {clean, tags}: the link without its tracking tags, and the tags found. */
  function cleanLink(url) {
    const q = url.indexOf('?'), hash = url.indexOf('#');
    if (q < 0 || (hash >= 0 && hash < q)) return { clean: url, tags: [] };
    const kept = [], tags = [];
    for (const pair of url.slice(q + 1, hash < 0 ? url.length : hash).split('&')) {
      if (!pair) continue;
      const k = pair.replace(/=.*/, ''), low = k.toLowerCase();
      if (TRACKING.has(low) || low.startsWith('utm_')) tags.push(k); else kept.push(pair);
    }
    if (!tags.length) return { clean: url, tags };
    return { clean: url.slice(0, q) + (kept.length ? '?' + kept.join('&') : '') + (hash < 0 ? '' : url.slice(hash)), tags };
  }

  /** What a file is by its first bytes: {kind: picture|text|other, what, mime}. */
  function sniff(bytes) {
    const at = (i, ...b) => b.every((x, n) => bytes[i + n] === x);
    if (at(0, 0x89, 0x50, 0x4e, 0x47)) return { kind: 'picture', what: 'PNG picture', mime: 'image/png' };
    if (at(0, 0xff, 0xd8, 0xff)) return { kind: 'picture', what: 'JPEG photo', mime: 'image/jpeg' };
    if (at(0, 0x47, 0x49, 0x46, 0x38)) return { kind: 'picture', what: 'GIF picture', mime: 'image/gif' };
    if (at(0, 0x52, 0x49, 0x46, 0x46) && at(8, 0x57, 0x45, 0x42, 0x50)) return { kind: 'picture', what: 'WebP picture', mime: 'image/webp' };
    const head = bytes.subarray(0, 4096);
    if (head.length) {
      let text = null;
      try { text = new TextDecoder('utf-8', { fatal: true }).decode(head); } catch {
        if (head.length === 4096) try { text = new TextDecoder('utf-8', { fatal: true }).decode(head.subarray(0, 4092)); } catch { /* not words */ }
      }
      // eslint-disable-next-line no-control-regex
      if (text !== null && !/[\u0000-\u0008\u000e-\u001f]/.test(text)) return { kind: 'text', what: 'Text', mime: 'text/plain' };
    }
    return { kind: 'other', what: 'File', mime: '' };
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

  /** A button that copies text, and says whether it did. */
  function copyButton(label, text) {
    const b = el('button', { type: 'button', onclick: async () => {
      try { await navigator.clipboard.writeText(text); b.textContent = 'Copied'; } catch { b.textContent = 'Select it and copy it by hand'; }
      setTimeout(() => { b.textContent = label; }, 2500);
    } }, label);
    return b;
  }

  /** When a note was written, in this browser's own time: the time today, the day as well before that. */
  function whenSaid(at) {
    const t = new Date(at || '');
    if (isNaN(t)) return '';
    const now = new Date(), time = t.toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' });
    if (t.toDateString() === now.toDateString()) return time;
    return t.toLocaleDateString([], { month: 'short', day: 'numeric', ...(t.getFullYear() === now.getFullYear() ? {} : { year: 'numeric' }) }) + ', ' + time;
  }

  const pause = ms => new Promise(go => setTimeout(go, ms));

  /** A friend who joined and isn't let in yet: says so, and moves on by itself when they are. */
  async function waitToGetIn(where) {
    const others = [...L.people.values()].filter(p => p.id !== L.dev.user);
    const host = others.length === 1 ? others[0].name + '’s Loyd' : 'the Loyd of the person who invited you';
    const note = el('p', { class: 'locked-hint', role: 'status' }, 'Almost in. It happens by itself, usually within seconds, once ' + host +
      ' is open. This page then opens the room, so you can leave it here.');
    where.replaceChildren(note);
    while (note.isConnected) {
      await pause(3000);
      if (!note.isConnected || !L.dev) return;
      let list;
      try { list = await L.boards(); } catch { continue; }
      const open = list.filter(b => b.readable);
      if (!open.length || !note.isConnected) continue;
      await mount(where);
      if (open.length === 1) openRoom(open[0].id, open[0].name);
      return;
    }
  }

  /** People asking to connect to this Loyd, with a yes and a no, above the rooms. Null when nobody is. */
  async function asksBox(where) {
    const asks = await L.asks();
    if (!asks.length) return null;
    const err = el('p', { class: 'err', role: 'alert' });
    const answer = (a, yes) => async () => {
      try { await L.answerAsk(a.id, yes); mount(where); } catch (x) { err.textContent = x.message; }
    };
    return el('section', { class: 'locked-asks' },
      el('h3', {}, asks.length === 1 ? 'Someone asks to connect to this Loyd' : asks.length + ' people ask to connect to this Loyd'),
      el('p', { class: 'locked-hint' }, 'Say yes and they become a person on this Loyd, like a friend who came in by an invite link: ' +
        'they see nothing until they are added to a room. Saying no tells their phone so.'),
      asks.map(a => el('p', {}, el('strong', {}, a.name), a.login ? ' · ' + a.login + ' on Tailscale' : '', a.label ? ' · ' + a.label : '', ' ',
        el('button', { type: 'button', class: 'go', onclick: answer(a, true) }, 'Let in'), ' ',
        el('button', { type: 'button', onclick: answer(a, false) }, 'No'))), err);
  }

  /** Draws the rooms list into el, or the set-up button when this browser isn't a device yet.
   *  With done, a browser that already holds the keys (or gets them here) calls done() instead of listing. */
  async function mount(where, done = null) {
    where.replaceChildren(el('p', { class: 'locked-hint' }, 'Opening your rooms…'));
    if (!await L.ready()) {
      const waiting = done ? null : await asksBox(where);
      where.replaceChildren(...(waiting ? [waiting] : []),
        el('p', { class: 'locked-hint' }, 'Rooms are sealed end to end: only the devices of the people in a room can read it. Set this ' +
          'browser up as one more device of yours to read and write your rooms here.'),
        el('button', { type: 'button', class: 'go', onclick: () => setup(where, done) }, 'Open my rooms here'));
      return;
    }
    if (done) return done();
    let list;
    try { list = await L.boards(); } catch (e) { where.replaceChildren(el('p', { class: 'err' }, e.message)); return; }
    if (L.dev.guest && !list.some(b => b.readable || b.waiting)) return waitToGetIn(where);
    const make = el('button', { type: 'button', onclick: () => makeRoom(where) }, 'Make a room');
    const waiting = L.dev.guest ? null : await asksBox(where);
    where.replaceChildren(...(waiting ? [waiting] : []),
      list.length ? el('ul', { class: 'locked-list' }, list.map(b => el('li', {},
        el('button', { type: 'button', disabled: !b.readable, onclick: () => openRoom(b.id, b.name) },
          level(b) ? el('span', { class: 'mark ' + level(b).kind }) : null, b.name,
          level(b) ? el('small', { class: 'lv ' + level(b).kind }, level(b).short) : null),
        b.waiting ? el('span', { class: 'locked-hint' }, ' · check ' + b.waiting + ' on your phone first') : null)))
        : el('p', { class: 'locked-hint' }, 'No rooms on this Loyd yet.'),
      el('p', {}, L.dev.guest ? null : make, ' ', el('button', { type: 'button', onclick: () => mount(where) }, 'Refresh'), ' ',
        el('button', { type: 'button', onclick: async () => { if (confirm(L.dev.guest ? 'Forget your keys in this browser? Only your recovery code brings them back.' : 'Forget your keys in this browser? Your phone keeps them.')) { await L.forget(); mount(where); } } },
          'Forget this browser')));
  }

  function ask(title, hint, fields, go, yes = 'OK') {
    const err = el('p', { class: 'err', role: 'alert' });
    const inputs = fields.map(f => el('input', { autocomplete: 'off', spellcheck: 'false', ...f.attrs }));
    const d = el('dialog', { class: 'locked-dialog' }, el('form', { method: 'dialog', onsubmit: async e => {
      e.preventDefault();
      err.textContent = '';
      try { if (await go(...inputs.map(i => i.value), d) !== false) { d.close(); d.remove(); } } catch (x) { err.textContent = x.message; }
    } },
    el('h2', {}, title), hint ? el('p', { class: 'locked-hint' }, hint) : null,
    fields.map((f, i) => el('label', {}, f.label, inputs[i])), err,
    el('p', {}, el('button', { class: 'go' }, yes), ' ', el('button', { type: 'button', onclick: () => { d.close(); d.remove(); } }, 'Cancel'))));
    document.body.append(d);
    d.showModal();
    if (inputs[0]) inputs[0].focus();
    return d;
  }

  function makeRoom(where) {
    ask('Make a room', 'Sealed here before it leaves this browser. Only the people you invite can read it.',
      [{ label: 'Name', attrs: { placeholder: 'Band practice', required: true, maxlength: 80 } }],
      async name => { const id = await L.createRoom(name); await mount(where); openRoom(id, name.trim()); }, 'Make it');
  }

  /** What the friend reads. With a share link the Tailscale steps come first: the room link is this Loyd's
   *  Tailscale address, which doesn't exist for them until those are done. The phone sends the same words
   *  (Locked.java inviteText). */
  function inviteText(name, link, share) {
    const head = 'Join my room "' + name + '" on Loyd. Only the people in it can read it.\n\n';
    if (!share) return head + 'Open this link in your usual browser: ' + link + '\n\nThe link works once, for a week.';
    return head +
      '1. No Tailscale yet? Install it first and sign in, it is free: https://tailscale.com/download\n\n' +
      '2. Tap this to add my Loyd to your Tailscale. You stay signed in to your own account and nothing else of yours changes.\n' + share + '\n\n' +
      '3. With Tailscale on, open the room in your usual browser:\n' + link + '\n\n' +
      'If step 3 shows an error page, Tailscale is off or step 2 has not finished. Turn it on, then tap step 3 again. ' +
      'The room link works once, for a week.';
  }

  const SHARE_KEY = 'hihi-tailscale-share', REACH_KEY = 'hihi-invite-reach';

  /** Invite wizard: how the friend reaches this Loyd comes first, since a link they can't open is no invite. */
  // For a friend in the same room as you: their camera instead of a text. Drawn here (qr.js), since the link is a secret.
  function scanCodes(link, share) {
    const code = (url, title, about) => el('figure', {}, window.qr.picture(url, 'QR code: ' + title),
      el('figcaption', {}, el('strong', {}, title), el('br'), about));
    return el('details', { class: 'locked-scan' }, el('summary', {}, 'Are they next to you? Show ' + (share ? 'codes' : 'a code') + ' to scan'),
      el('p', { class: 'locked-hint' }, share ? 'They scan these with their phone’s camera, in this order. Each works once, for them only.'
        : 'They scan this with their phone’s camera. It works once, for them only.'),
      el('div', {}, ...[share && code(share, '1. Tailscale', 'Sign in (it is free), accept, then turn Tailscale on in its app.'),
        code(link, share ? '2. The room' : 'The room', share ? 'Once Tailscale is on. They type their name and they are in.' : 'They type their name and they are in.')].filter(Boolean)));
  }

  async function inviteWizard(board, name) {
    const state = await L.share();
    const d = el('dialog', { class: 'locked-dialog locked-invite' });
    const close = () => { d.close(); d.remove(); };
    const err = el('p', { class: 'err', role: 'alert' });
    const to = el('input', { type: 'email', placeholder: 'friend@example.com', autocomplete: 'off' });
    const pasted = el('input', { type: 'url', placeholder: 'https://login.tailscale.com/admin/invite/…', value: localStorage.getItem(SHARE_KEY) || '', autocomplete: 'off', spellcheck: 'false' });
    let how = localStorage.getItem(REACH_KEY) === 'already' ? 'already' : 'share';
    const pick = (value, title, about) => el('label', { class: 'locked-pick' },
      el('input', { type: 'radio', name: 'reach', value, checked: how === value, onchange: () => { how = value; draw(); } }),
      el('span', {}, el('strong', {}, title), el('br'), about));
    const needs = el('div', { class: 'locked-needs' });
    function draw() {
      needs.replaceChildren(...(how === 'already' ? [] : state.on ? [
        el('p', { class: 'locked-ok' }, 'Loyd makes their Tailscale link for this invite: a one-time link that shares ' + state.device + ' with them.'),
        el('p', { class: 'locked-hint' }, 'Unless your Tailscale access rules say otherwise, someone a machine is shared with can reach everything on it, not only Loyd. ',
          el('button', { type: 'button', class: 'link', onclick: () => narrowDialog(state) }, 'How to narrow it'))
      ] : [
        el('p', { class: 'locked-hint' }, 'They need a Tailscale share link for this machine. Loyd can make one for every invite: ',
          el('button', { type: 'button', class: 'link', onclick: () => { close(); tailscaleSetup(() => inviteWizard(board, name)); } }, 'set that up once'), '.'),
        el('label', {}, 'Or paste a share link you made (Tailscale admin page, Machines, this machine, Share)', pasted)
      ]));
    }
    draw();
    d.append(el('form', { method: 'dialog', onsubmit: async e => {
      e.preventDefault();
      err.textContent = '';
      try {
        let share = '';
        if (how === 'share' && !state.on) {
          share = pasted.value.trim();
          if (!share) throw new Refused('Without a Tailscale link they can’t open the room link. Paste one, let Loyd make it, or pick the other answer if they can already open this Loyd.', 400);
          if (!/^https:\/\//.test(share)) throw new Refused('The share link needs to start with https://', 400);
          localStorage.setItem(SHARE_KEY, share);
        }
        localStorage.setItem(REACH_KEY, how);
        const made = await L.inviteWith(board);
        if (how === 'share' && state.on) {
          try { share = await L.shareLink(board, made.id); } catch (x) {
            await L.takeBack(board, made.id).catch(() => {});
            throw new Refused(x.message + ' No invite was made.', x.status);
          }
        }
        ready(made.link, share);
      } catch (x) { err.textContent = x.message; }
    } },
    el('h2', {}, 'Invite to ' + name),
    el('p', { class: 'locked-hint' }, 'They get a link that works once, for a week. They open it and type their name, no account needed. ' +
      'Keep this window open and they are in within seconds; otherwise they get in the next time you open it.'),
    el('label', {}, 'Their email (you can leave it empty)', to),
    el('p', {}, el('strong', {}, 'How do they reach this Loyd?')),
    pick('share', 'They have their own Tailscale, or none yet', 'They get a link that adds this machine to their Tailscale. It is free, and they stay on their own account. Being on your Wi-Fi is not enough.'),
    pick('already', 'They can already open this Loyd', 'They are on your Tailscale, or this machine was shared with them before.'),
    needs, err,
    el('p', {}, el('button', { class: 'go' }, 'Make the invite'), ' ', el('button', { type: 'button', onclick: close }, 'Cancel'))));

    function ready(link, share) {
      const body = inviteText(name, link, share);
      const mail = 'mailto:' + encodeURIComponent(to.value.trim()) + '?subject=' + encodeURIComponent('Join my room: ' + name) +
        '&body=' + encodeURIComponent(body);
      const text = el('textarea', { readonly: true, rows: share ? 12 : 6, class: 'locked-text' });
      text.value = body;
      d.replaceChildren(...[el('h2', {}, 'Invite ready'),
        L.localOnly() && el('p', { class: 'err' }, 'This link only opens on this computer. For a friend, this Loyd first needs its Tailscale ' +
          'address: on this computer run hihi-window phone (the Phone button says the same), then take this invite back and make a new one.'),
        el('p', { class: 'locked-hint' }, share ? 'Send all of it: the Tailscale steps have to come first.' : 'Send this to them:'),
        text,
        el('p', {}, el('a', { class: 'go button', href: mail }, 'Open the email draft'), ' ',
          copyButton('Copy the text', body), ' ',
          el('button', { type: 'button', onclick: close }, 'Done')),
        !L.localOnly() && window.qr && scanCodes(link, share),
        share && state.on && el('p', { class: 'locked-hint' }, 'To see whether they took the Tailscale step, press Invite in the room again.')].filter(Boolean));
    }
    document.body.append(d);
    d.showModal();
  }

  /** The rule that keeps shared friends to Loyd's own port. Putting it in is the owner's: Loyd never changes Tailscale's rules. */
  function narrowDialog(state) {
    const d = el('dialog', { class: 'locked-dialog' });
    const rule = el('textarea', { readonly: true, rows: 3, class: 'locked-text' });
    rule.value = state.rule || '';
    d.append(el('h2', {}, 'Keep shared friends to Loyd'),
      el('p', {}, 'Tailscale’s own rules decide what a friend reaches on a machine you share. A new Tailscale lets everyone reach everything, ' +
        'and that includes friends a machine is shared with.'),
      el('p', {}, 'To narrow it, in Tailscale’s admin page open Access controls, and:'),
      el('ol', {},
        el('li', {}, 'Change the rule that lets everyone reach everything so it names your own devices (autogroup:member, and your tags) instead of *.'),
        el('li', {}, 'Add this, which lets shared friends reach Loyd and nothing else:')),
      rule,
      el('p', { class: 'locked-hint' }, 'Loyd doesn’t change these rules for you: a wrong one can lock your own devices out.'),
      el('p', {}, el('a', { class: 'go button', href: (state.admin || 'https://login.tailscale.com/admin') + '/acls/file', target: '_blank', rel: 'noopener' }, 'Open Access controls'), ' ',
        el('button', { type: 'button', onclick: () => { d.close(); d.remove(); } }, 'Close')));
    document.body.append(d);
    d.showModal();
  }

  /** Once per Loyd: the owner pastes a Tailscale key, and Loyd finds the machine it is on. */
  function tailscaleSetup(after) {
    const d = el('dialog', { class: 'locked-dialog locked-invite' });
    const close = () => { d.close(); d.remove(); };
    const err = el('p', { class: 'err', role: 'alert' });
    const key = el('input', { type: 'password', placeholder: 'tskey-client-… or tskey-api-…', autocomplete: 'off', spellcheck: 'false', required: true });
    const which = el('div', {});
    let device = '';
    d.append(el('form', { method: 'dialog', onsubmit: async e => {
      e.preventDefault();
      err.textContent = '';
      try {
        const got = await L.shareConnect(key.value, device);
        if (got.which) {
          which.replaceChildren(el('p', {}, el('strong', {}, 'Which machine is this Loyd on?')),
            ...got.which.map(n => el('label', { class: 'locked-pick' },
              el('input', { type: 'radio', name: 'machine', value: n, onchange: () => { device = n; } }), el('span', {}, n))));
          return;
        }
        d.replaceChildren(el('h2', {}, 'Tailscale is connected'),
          el('p', {}, 'From now on each invite goes out with its own one-time link that shares ' + got.device + ' with that friend.'),
          el('p', { class: 'locked-hint' }, 'The key stays on this Loyd and goes only to Tailscale.'),
          el('p', {}, el('button', { type: 'button', class: 'go', onclick: () => { close(); if (after) after(); } }, 'Back to the invite')));
      } catch (x) { err.textContent = x.message; }
    } },
    el('h2', {}, 'Let Loyd make the Tailscale links'),
    el('p', { class: 'locked-hint' }, 'Once, about three minutes. Loyd keeps a Tailscale key on this machine and uses it for one thing: a one-time link, per invite, ' +
      'that shares this machine with that friend. Tailscale’s API is free.'),
    el('ol', {},
      el('li', {}, 'Open ', el('a', { href: 'https://login.tailscale.com/admin/settings/trust-credentials', target: '_blank', rel: 'noopener' }, 'Tailscale, Settings, Trust credentials'), ' and add an OAuth credential.'),
      el('li', {}, 'Give it two scopes and no others: Devices, Core, Read; and Device Invites, Write.'),
      el('li', {}, 'Tailscale shows the secret once. It starts with tskey-client-. Paste it here.')),
    el('p', { class: 'locked-hint' }, 'If Tailscale won’t let that credential share a machine, an API access token works too (Settings, Keys). ' +
      'It starts with tskey-api-, can do everything in your Tailscale, and runs out after at most 90 days.'),
    el('label', {}, 'Tailscale key', key), which, err,
    el('p', {}, el('button', { class: 'go' }, 'Connect'), ' ', el('button', { type: 'button', onclick: close }, 'Cancel'))));
    document.body.append(d);
    d.showModal();
    key.focus();
  }

  async function invitesDialog(board, name) {
    const [list, shares, state] = await Promise.all([L.invites(board), L.shares(board), L.share()]);
    const d = el('dialog', { class: 'locked-dialog' });
    const redraw = () => { d.close(); d.remove(); invitesDialog(board, name); };
    const tail = v => { const s = shares[v.id]; return !s || v.used ? '' : s.state === 'accepted' ? ' · Tailscale: accepted by ' + s.by : ' · Tailscale: not accepted yet'; };
    d.append(...[el('h2', {}, 'Invites to ' + name),
      list.length ? el('ul', { class: 'locked-list' }, list.map(v => el('li', {},
        (v.bad ? 'Used with keys that didn’t come with the link: not let in' : v.used ? (v.mine ? 'Used: letting them in now' : 'Used: they get in when you next open your rooms on the device that made it') : 'Not used yet') +
        tail(v) + ' · until ' + String(v.expires).slice(0, 10) + ' ',
        el('button', { type: 'button', onclick: async () => { await L.takeBack(board, v.id); redraw(); } }, 'Take back')))) : el('p', { class: 'locked-hint' }, 'No open invites.'),
      el('p', {}, el('button', { type: 'button', class: 'go', onclick: () => { d.close(); d.remove(); inviteWizard(board, name); } }, 'Invite someone'), ' ',
        el('button', { type: 'button', onclick: () => { d.close(); d.remove(); } }, 'Close')),
      state.on ? el('p', { class: 'locked-hint' }, 'Tailscale links are made by this Loyd for ' + state.device + '. ',
        el('button', { type: 'button', class: 'link', onclick: async () => { await L.shareOff().catch(() => {}); redraw(); } }, 'Forget the Tailscale key')) : null].filter(Boolean));
    document.body.append(d);
    d.showModal();
  }

  /** The join page's "Join in this browser": a name, keys made here, the recovery code shown once. */
  function joinHere(hash, where) {
    ask('Join the room', 'This browser makes your keys, so only the people in the room can read it, not even the computer it is kept on.', [{ label: 'What should people call you?', attrs: { required: true, maxlength: 60, autocapitalize: 'words' } }],
    async (name, d) => {
      const code = await L.join(hash.get('j'), hash.get('k'), hash.get('f'), name);
      L.dev.guest = true;
      await L.save();
      d.querySelector('form').replaceChildren(el('h2', {}, 'Your recovery code'),
        el('p', { class: 'locked-code' }, code),
        el('p', { class: 'locked-hint' }, 'Keep it somewhere safe, like your password app. You don’t need it to come back in this browser. It is for ' +
          'later: a new device, or after clearing this browser. It is shown only now.'),
        el('p', {}, el('button', { type: 'button', class: 'go', onclick: () => { d.close(); d.remove(); guestPage(where); } }, 'I have saved it'), ' ', copyButton('Copy the code', code)));
      return false;
    }, 'Join');
  }

  /** Someone with no sign-in of their own, only rooms: their rooms, and nothing else of this Loyd. */
  function guestPage(where) {
    const box = el('section', { class: 'locked-guest' }, el('h2', {}, 'Your rooms'));
    const list = el('div');
    box.append(list, el('p', { class: 'locked-hint' }, 'To come back, open this page again in this browser: ' + location.host + '. A bookmark helps.'));
    where.replaceChildren(box);
    mount(list);
  }

  /** New keys made here: the recovery code, shown once. */
  function showStarted(d, code, where, done) {
    d.querySelector('form').replaceChildren(el('h2', {}, 'Your recovery code'),
      el('p', { class: 'locked-code' }, code),
      el('p', { class: 'locked-hint' }, 'Write it down somewhere safe. It is the only way to open your rooms on another device: ' +
        'the Loyd app on your phone asks for it, and so does another browser. It isn’t kept anywhere.'),
      el('p', {}, el('button', { type: 'button', class: 'go', onclick: () => { d.close(); d.remove(); if (done) done(); else mount(where); } }, 'I have written it down'), ' ', copyButton('Copy the code', code)));
  }

  function setup(where, done = null) {
    const code = el('input', { autocomplete: 'off', autocapitalize: 'characters', spellcheck: 'false', placeholder: 'XXXX-XXXX-XXXX-XXXX-XXXX-XXXX-XXXX-XXXX', required: true });
    const err = el('p', { class: 'err', role: 'alert' });
    const d = el('dialog', { class: 'locked-dialog' }, el('form', { method: 'dialog', onsubmit: async e => {
      e.preventDefault();
      err.textContent = '';
      try {
        await L.connect(code.value);
        d.close(); d.remove(); done ? done() : mount(where);
      } catch (x) { err.textContent = x.message; }
    } },
    el('h2', {}, 'Open my rooms here'),
    el('p', { class: 'locked-hint' }, 'Type the recovery code you got when you first set up rooms, in the Loyd app or a Loyd window. It opens the copy ' +
      'of your keys kept on this Loyd. The code isn’t kept; the keys stay in this browser until you forget it.'),
    el('label', {}, 'Recovery code', code), err,
    el('p', {}, el('button', { class: 'go' }, 'Open'), ' ', el('button', { type: 'button', onclick: () => { d.close(); d.remove(); } }, 'Cancel')),
    el('p', { class: 'locked-hint' }, 'Never set up rooms in the Loyd app? ',
      el('button', { type: 'button', onclick: async () => {
        err.textContent = '';
        try { showStarted(d, await L.start(), where, done); } catch (x) { err.textContent = x.message; }
      } }, 'Start my rooms here'))));
    document.body.append(d);
    d.showModal();
    code.focus();
  }

  /** Private (only you are in it) or shared (others read it): the same words, colour and texture as
   *  the strip on a project in the window (app.js levelFor). An older Loyd doesn't say how many people. */
  function level(b, names = null) {
    const n = b.people;
    if (!(n > 0) && b.mine !== false) return null;
    if (n === 1) return { kind: 'own', label: 'Private room', short: 'Private', words: 'Only you are in it' };
    const who = names && names.length && names.length <= 3 ? 'You' + (names.length === 1 ? ' and ' + names[0] : ', ' + names.slice(0, -1).join(', ') + ' and ' + names[names.length - 1])
      : n > 1 ? (n === 2 ? 'You and 1 other person' : 'You and ' + (n - 1) + ' other people') : 'Other people read what you write here';
    return { kind: 'shared', label: 'Shared room', short: n > 1 ? 'Shared · ' + n + ' people' : 'Shared', words: who };
  }

  let shown = null;
  /** One room: in a wide dialog, or drawn into `into` (a project's Talk tab), which then has no Close. */
  async function openRoom(board, name, into = null) {
    if (!into && !shown) {
      shown = el('dialog', { class: 'locked-room', onclose: () => { shown.remove(); shown = null; } });
      document.body.append(shown);
      shown.showModal();
    }
    const d = into || shown;
    if (into) into.classList.add('locked-room', 'inline');
    const closer = () => into ? null : el('button', { type: 'button', onclick: () => d.close() }, 'Close');
    d.replaceChildren(el('p', { class: 'locked-hint' }, 'Opening ' + name + '…'));
    let items;
    try { await L.keysFor(board); items = await L.items(board); } catch (e) {
      d.replaceChildren(...[el('p', { class: 'err' }, e.message), closer()].filter(Boolean));
      return;
    }
    if (into && !into.isConnected) return;                  // the tab was left while it opened
    const r = arrange(items);
    let replyTo = null, editing = null;
    const when = it => whenSaid(it.at) + (it.edited ? ' · edited' : '');
    const err = el('p', { class: 'err', role: 'alert' });
    const act = fn => async (...args) => { err.textContent = ''; try { await fn(...args); } catch (e) { err.textContent = e.message; } };
    const reload = () => openRoom(board, name, into);
    const mine = it => it.author === L.dev.user || L.room(board).card.owner === L.dev.user;
    const owner = L.room(board).card.owner === L.dev.user;
    const card = L.room(board).card;
    const strip = el('p', { role: 'status' });
    const drawStrip = lv => {
      strip.hidden = !lv || !!into;                          // a project's Talk tab has the page's own strip
      strip.className = 'level ' + (lv ? lv.kind : '');
      strip.replaceChildren(...(lv ? [el('b', {}, lv.label), el('span', {}, lv.words)] : []));
    };
    // Who is in it now, by name when there are only a few. Asked again while the room is open: "only you"
    // must not stay up once somebody has come in.
    const whoIsIn = async () => {
      const all = (await L.api('GET', 'boards/' + board + '/members')).members;
      drawStrip(level({ people: all.length, mine: owner }, all.filter(m => m.id !== L.dev.user).map(m => L.people.has(m.id) ? L.name(m.id) : m.name)));
      if (globalThis.roomPeople) globalThis.roomPeople(board, all.length);
    };
    drawStrip(level({ people: card.people, mine: owner }));
    try { await whoIsIn(); } catch { /* the count is enough */ }
    const head = el('header', { class: 'locked-head' }, el('h2', {}, name),
      owner ? el('button', { type: 'button', onclick: act(() => invitesDialog(board, name)) }, 'Invite') : null,
      el('button', { type: 'button', onclick: act(reload) }, 'Refresh'), closer());
    const links = el('section', { class: 'locked-pins' });
    const talk = el('section', { class: 'locked-talk' });
    const empty = () => el('p', { class: 'locked-hint' }, owner ? 'Nothing here yet. Write the first message, or press Invite to bring someone in.' : 'Nothing here yet. Say hello.');
    const fillIn = () => {
      links.hidden = !r.pins.length;
      links.replaceChildren(...r.pins.map(p => pinButton(p)));
      talk.replaceChildren(...(r.talk.length ? r.talk.map(it => el('article', { class: r.depth.get(it.id) ? 'reply' : null },
      el('div', { class: 'who' }, el('strong', {}, L.name(it.author)), ' · ' + when(it)),
      el('div', { class: it.unreadable ? 'said faint' : 'said' }, words(it)),
      el('div', { class: 'acts' },
        !it.unreadable && (it.kind === 'file' || it.url) ? el('button', { type: 'button', onclick: act(() => inspect(board, it, reload)) }, 'Inspect') : null,
        it.kind === 'file' ? el('button', { type: 'button', onclick: act(() => download(it)) }, 'Download (' + sizeOf(it.file.size) + ')') : null,
        it.unreadable ? null : el('button', { type: 'button', onclick: () => { editing = null; replyTo = it; sendButton.textContent = 'Send'; replying.replaceChildren('Replying to ' + L.name(it.author) + ': ' + it.text.slice(0, 60)); box.focus(); } }, 'Reply'),
        !it.unreadable && it.kind === 'talk' && it.author === L.dev.user ? el('button', { type: 'button', onclick: () => {
          editing = it; replyTo = null; box.value = it.text; sendButton.textContent = 'Save';
          replying.replaceChildren('Editing your note. ', el('button', { type: 'button', onclick: () => { editing = null; box.value = ''; sendButton.textContent = 'Send'; replying.replaceChildren(); } }, "Don't edit"));
          box.focus();
        } }, 'Edit') : null,
        mine(it) ? el('button', { type: 'button', onclick: act(async () => { if (confirm('Delete this note for everyone?')) { await L.remove(board, it); reload(); } }) }, 'Delete') : null))) : [empty()]));
    };
    fillIn();
    const replying = el('p', { class: 'locked-hint' });
    const sendButton = el('button', { class: 'go' }, 'Send');
    const typing = !matchMedia('(pointer: coarse)').matches;      // a real keyboard: Enter sends, as in the Terminal
    const box = el('textarea', { rows: 3, placeholder: 'Write a message or paste a link', 'aria-label': 'Write a message', onkeydown: e => {
      if (typing && e.key === 'Enter' && !e.shiftKey && !e.isComposing) { e.preventDefault(); send(); }
    } });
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
    let sending = false;
    const send = act(async () => {
      const text = box.value.trim();
      if (!text || sending) return;
      sending = true;                       // Enter twice is one message
      try {
        if (editing) { if (text !== editing.text.trim()) await L.edit(board, editing, text); } else await L.write(board, text, replyTo && replyTo.id);
      } finally { sending = false; }
      await reload();
      const next = d.querySelector('.locked-write textarea');
      if (next && typing) next.focus();
    });
    const terms = el('section', {});            // terminals shown in this room (gui/live.js)
    if (globalThis.roomTerminals) globalThis.roomTerminals(terms, board, owner);
    d.replaceChildren(...[head, strip, links, terms, talk, canWrite ? el('form', { class: 'locked-write', onsubmit: e => { e.preventDefault(); send(); } }, replying, box, el('p', {}, sendButton, ' ',
      el('button', { type: 'button', onclick: () => file.click() }, 'Add a file'), file)) : null, err].filter(Boolean));
    talk.scrollTop = talk.scrollHeight;

    // New notes show by themselves while the room is on the page; what is being typed stays as it is.
    const joined = el('p', { class: 'locked-good', role: 'status' });
    talk.after(joined);
    const watch = async () => {
      let met = L.came.length, away = 0, looks = 0;
      while (head.isConnected) {
        await pause(3000);
        if (!head.isConnected || !L.dev) return;
        const news = L.came.slice(met).filter(x => x.board === board).map(x => x.name);
        met = L.came.length;
        if (news.length) joined.textContent = news.join(' and ') + (news.length > 1 ? ' are in.' : ' is in.');
        if (news.length) whoIsIn().catch(() => {});
        if (document.hidden || sending) continue;
        try {
          const anyNew = await L.pull(board);
          if (anyNew || ++looks % 5 === 0) await whoIsIn();
          if (anyNew) {
            await L.keysFor(board);
            const fresh = await L.items(board);
            if (fresh.some(it => it.author !== L.dev.user && !L.people.has(it.author))) await L.loadPeople();
            Object.assign(r, arrange(fresh));
            const atEnd = talk.scrollHeight - talk.scrollTop - talk.clientHeight < 60, was = talk.scrollTop;
            fillIn();
            talk.scrollTop = atEnd ? talk.scrollHeight : was;
          }
          if (away > 2) err.textContent = '';
          away = 0;
        } catch (e) {
          if (e.status === 401 || e.status === 403 || e.status === 404) { err.textContent = e.message; return; }
          if (++away === 3) err.textContent = 'Can’t reach this Loyd right now. Still trying…';
        }
      }
    };
    watch();

    const help = el('section', { class: 'locked-help' });      // Allow help: under the talk, above the message box
    talk.after(help);
    roomHelp(help, board, r, reload, canWrite);
  }

  const HELP_NOTES = 12000;       // as roomhelp.MAX_NOTES

  /** What of a room goes to Loyd with a question: its links, then as many of its newest notes as fit, oldest first. */
  function notesFor(r, most = HELP_NOTES) {
    const links = r.pins.map(p => 'Link: ' + [p.title, p.url || p.value].filter(Boolean).join(' ')).join('\n').slice(0, most / 4);
    const who = it => it.author === L.dev.user ? (L.dev.name || 'Me') : L.name(it.author);    // "You" would be Loyd
    const talk = r.talk.filter(it => !it.unreadable).map(it => who(it) + ' (' + (it.at || '').slice(0, 10) + '): ' +
      (it.kind === 'file' ? '[a file: ' + (it.title || 'no name') + '] ' : '') + (it.text || '').slice(0, most / 2));
    let size = links.length, from = talk.length;
    while (from > 0 && size + talk[from - 1].length + 1 <= most) { from--; size += talk[from].length + 1; }
    return [links, ...talk.slice(from)].filter(Boolean).join('\n');
  }

  /** The room's Allow help switch (its maker only) and, with it on, a box to ask Loyd about the room. */
  async function roomHelp(where, board, r, reload, canWrite) {
    let st;
    try { st = await L.helpState(board); } catch { return; }             // a Loyd from before Allow help
    if (!where.isConnected) return;
    const err = el('p', { class: 'err', role: 'alert' });
    const draw = () => {
      const tick = st.mine && !st.off_here ? el('label', { class: 'locked-help-switch' },
        el('input', { type: 'checkbox', checked: st.on, onchange: async e => {
          err.textContent = '';
          try { st = await L.setHelp(board, e.target.checked); } catch (x) { err.textContent = x.message; }
          draw();
        } }), ' Allow help: people in this room can ask Loyd about it') : null;
      const said = el('div', { class: 'locked-help-said' });
      const q = el('input', { type: 'text', maxlength: 2000, placeholder: 'Ask Loyd about this room', 'aria-label': 'Ask Loyd about this room' });
      const go = el('button', { class: 'go' }, 'Ask Loyd');
      const ask = async e => {
        e.preventDefault();
        const question = q.value.trim();
        if (!question) return;
        err.textContent = ''; go.disabled = true;
        said.replaceChildren(el('p', { class: 'locked-hint' }, 'Loyd is reading the room…'));
        try {
          const a = await L.askHelp(board, question, notesFor(r));
          said.replaceChildren(el('div', { class: 'who' }, el('strong', {}, a.by), ' · only you see this'), el('div', { class: 'said' }, a.answer),
            canWrite ? el('p', {}, el('button', { type: 'button', onclick: async () => {
              try { await L.write(board, 'Loyd, asked “' + question + '”:\n' + a.answer); reload(); } catch (x) { err.textContent = x.message; }
            } }, 'Put it in the room')) : null);
          q.value = '';
        } catch (x) { said.replaceChildren(); err.textContent = x.message; }
        go.disabled = false;
      };
      where.replaceChildren(...[tick, st.on ? el('form', { class: 'locked-help-ask', onsubmit: ask }, q, go) : null,
        st.on ? el('p', { class: 'locked-hint locked-help-note' }, 'Asking sends this room’s notes, opened, to the Loyd that holds it. ' +
          'He answers from them alone, with no tools, and keeps nothing.') : null, st.on ? said : null, err].filter(Boolean));
    };
    draw();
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

  /** Inspect: a link or a file looked at here, before it is opened or saved. Nothing leaves until a button is pressed. */
  async function inspect(board, it, reload) {
    const err = el('p', { class: 'err', role: 'alert' });
    const d = el('dialog', { class: 'locked-dialog locked-inspect', onclose: () => d.remove() });
    const close = el('button', { type: 'button', onclick: () => d.close() }, 'Close');
    const from = L.name(it.author) + ' · ' + (it.at || '').slice(0, 10) + (it.edited ? ' · edited' : '');
    const body = [];
    let forLoyd = null;                                    // what Ask Loyd would send
    if (it.kind !== 'file') {
      const { clean, tags } = cleanLink(it.url);
      let site = it.url, secure = false;
      try { const u = new URL(it.url); site = u.hostname.replace(/^(www|m)\./, ''); secure = u.protocol === 'https:'; } catch { /* shown as written */ }
      const go = href => ({ class: 'go', href, target: '_blank', rel: 'noopener noreferrer' });
      body.push(el('h3', {}, site), el('p', { class: 'locked-address' }, it.url),
        el('p', { class: 'locked-hint' }, (secure ? 'Secure link' : 'Not a secure link') + ' · ' + from),
        tags.length ? el('p', { class: 'locked-warn' }, 'It carries ' + (tags.length > 1 ? 'tags' : 'a tag') + ' (' + tags.join(', ') +
          ') that only ' + (tags.length > 1 ? 'tell' : 'tells') + ' the site who shared it. You can open it without.') : null,
        el('p', {}, el('a', go(clean), tags.length ? 'Open without the tag' : 'Open'), ' ',
          tags.length ? el('a', { href: it.url, target: '_blank', rel: 'noopener noreferrer' }, 'Open as it was shared') : null, ' ',
          el('button', { type: 'button', onclick: () => navigator.clipboard.writeText(clean).catch(() => { err.textContent = 'Copying is not allowed here.'; }) }, 'Copy link')));
      forLoyd = async () => ({ link: it.url });
    } else {
      d.append(el('p', { class: 'locked-hint' }, 'Opening it here…'));
      document.body.append(d);
      d.showModal();
      let bytes;
      try { bytes = await L.getFile(it); } catch (e) { d.replaceChildren(el('p', { class: 'err' }, e.message), close); return; }
      const is = sniff(bytes);
      const facts = el('p', { class: 'locked-hint' }, is.what + ' · ' + sizeOf(bytes.length) + ' · ' + from);
      body.push(el('h3', {}, it.title || 'file'), facts, el('p', { class: 'locked-good' }, 'Checked: exactly what was sent.'));
      let img = null;
      if (is.kind === 'picture' && bytes.length <= 12 * 1024 * 1024) {
        img = el('img', { class: 'locked-see', alt: 'The picture ' + (it.title || ''), src: 'data:' + is.mime + ';base64,' + b64(bytes) });
        img.addEventListener('load', () => { facts.textContent = is.what + ' · ' + img.naturalWidth + ' by ' + img.naturalHeight + ' · ' + sizeOf(bytes.length) + ' · ' + from; });
        body.push(img);
      } else if (is.kind === 'picture') body.push(el('p', { class: 'locked-hint' }, 'This picture is too big to show here. Download it to open it.'));
      else if (is.kind === 'text') {
        const all = dec.decode(bytes.subarray(0, 60000));
        body.push(el('pre', { class: 'locked-read' }, all.slice(0, 20000)));
        if (all.length > 20000 || bytes.length > 60000) body.push(el('p', { class: 'locked-hint' }, 'That is the start of it. Download the file to read the rest.'));
      } else body.push(el('p', { class: 'locked-hint' }, "This kind of file can't be shown here. Download it to open it with another app."));
      body.push(el('p', {}, el('button', { type: 'button', class: 'go', onclick: () => download(it).catch(e => { err.textContent = e.message; }) }, 'Download')));
      forLoyd = async () => {
        const out = { name: it.title || 'file', size: bytes.length };
        if (img && img.naturalWidth) {
          let data = '';
          for (let side = 1024; side >= 256 && (!data || data.length > 200000); side /= 2) {
            const by = Math.min(1, side / Math.max(img.naturalWidth, img.naturalHeight));
            const c = el('canvas', { width: Math.max(1, Math.round(img.naturalWidth * by)), height: Math.max(1, Math.round(img.naturalHeight * by)) });
            c.getContext('2d').drawImage(img, 0, 0, c.width, c.height);
            for (const q of [0.8, 0.6, 0.4]) { data = c.toDataURL('image/jpeg', q).split(',')[1]; if (data.length <= 200000) break; }
          }
          return { ...out, small: true, of: { width: img.naturalWidth, height: img.naturalHeight, what: is.what }, data };
        }
        return { ...out, data: b64(bytes.subarray(0, is.kind === 'text' ? 150000 : 4096)) };
      };
    }
    // Loyd looks too, when asked. Only someone signed in to this Loyd can ask: a guest has no Loyd here.
    if (!L.dev.guest) {
      const what = it.kind === 'file' ? 'file' : 'link';
      const answer = el('div', {});
      const ask = el('button', { type: 'button', onclick: async () => {
        err.textContent = '';
        ask.disabled = true; ask.textContent = 'Loyd is looking…';
        try {
          const got = await L.askLoyd(await forLoyd());
          const says = String(got.says || '').trim();
          let canPost = true;
          try { L.writable(board); } catch { canPost = false; }
          answer.replaceChildren(el('section', { class: 'locked-says' },
            el('strong', {}, got.by ? 'Loyd says' : 'What it says about itself'), el('p', {}, says),
            got.note || got.by ? el('p', { class: 'locked-hint' }, got.note || got.by) : null,
            canPost && says ? el('button', { type: 'button', onclick: async e => {
              e.target.disabled = true;
              try {
                await L.post(board, { v: 1, text: (got.by ? 'Loyd looked at this: ' : 'Inspected: ') + says, url: '', title: '', reply_to: it.id, at: new Date().toISOString() });
                d.close(); reload();
              } catch (x) { err.textContent = x.message; e.target.disabled = false; }
            } }, 'Post it in the room') : null));
        } catch (e) { err.textContent = e.message; }
        ask.disabled = false; ask.textContent = 'Ask Loyd again';
      } }, 'Ask Loyd to look');
      body.push(el('h3', {}, 'Loyd'), el('p', { class: 'locked-hint' }, 'Ask Loyd sends this one ' + what +
        ' to this Loyd so it can look. Nothing else leaves the room, and Loyd keeps no copy.'), el('p', {}, ask), answer);
    }
    d.replaceChildren(el('h2', {}, 'Inspect'), ...body.filter(Boolean), err, el('p', {}, close));
    if (!d.isConnected) { document.body.append(d); d.showModal(); }
  }

  async function download(it) {
    const bytes = await L.getFile(it);
    const url = URL.createObjectURL(new Blob([bytes], { type: 'application/octet-stream' }));
    const a = el('a', { href: url, download: it.title || 'file' });
    document.body.append(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 60000);
  }

  if (typeof document !== 'undefined') setInterval(() => L.letIn(), 4000);

  L.mount = mount;
  L.joinHere = joinHere;
  /** For the page before sign-in: someone with only rooms on this Loyd sees them instead of a sign-in form. */
  globalThis.lockedGuest = async where => {
    if (!await L.ready() || !L.dev.guest) return false;
    guestPage(where);
    return true;
  };
  globalThis.lockedRooms = mount;          // the Ideas page's Rooms section calls this
  L.open = id => L.boards().then(list => { const b = list.find(x => x.id === id); if (b && b.readable) openRoom(b.id, b.name); });
  /** The room drawn into a page of its own (a project's Talk tab). False when this browser can't read it. */
  L.openIn = (id, into) => L.boards().then(list => {
    const b = list.find(x => x.id === id);
    if (!b || !b.readable) return false;
    openRoom(b.id, b.name, into);
    return true;
  });
  L._test = { cleanLink, sniff, inviteText, hpkeSeal, base32, inviteProof, inviteAuth, hpkeOpen, open, seal, verify, hkdf, unbase32, fingerprint, encMatches, privateKey, arrange, fill, b64, unb64, utf8, join };
  globalThis.locked = L;
  if (typeof module !== 'undefined') module.exports = L;
})();
