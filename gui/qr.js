// A QR code drawn in the window itself. An invite link carries its secret, so it must not go to this Loyd
// (or anywhere else) to be turned into a picture: see inviteWizard in locked.js.
// Bytes only, error level L, up to version 20 (858 bytes); an invite link is about 205.
'use strict';
(() => {
  const EC = [0, 7, 10, 15, 20, 26, 18, 20, 24, 30, 18, 20, 24, 26, 30, 22, 24, 28, 30, 28, 28];   // check bytes in a block, by version
  const BLOCKS = [0, 1, 1, 1, 1, 1, 2, 2, 2, 2, 4, 4, 4, 4, 4, 6, 6, 6, 6, 7, 8];

  // Multiplying in GF(256), and the remainder that makes a block's check bytes.
  function times(a, b) {
    let r = 0;
    for (let i = 7; i >= 0; i--) r = (r << 1) ^ ((r >> 7) * 0x11d) ^ (((b >> i) & 1) * a);
    return r;
  }
  function divisor(n) {
    const out = new Array(n).fill(0);
    out[n - 1] = 1;
    let root = 1;
    for (let i = 0; i < n; i++) {
      for (let j = 0; j < n; j++) out[j] = times(out[j], root) ^ (out[j + 1] || 0);
      root = times(root, 2);
    }
    return out;
  }
  function checks(data, div) {
    const out = div.map(() => 0);
    for (const b of data) {
      const f = b ^ out.shift();
      out.push(0);
      div.forEach((c, i) => { out[i] ^= times(c, f); });
    }
    return out;
  }

  // How many bytes of every kind fit in a version: all its squares less the fixed patterns.
  function room(v) {
    let bits = (16 * v + 128) * v + 64;
    if (v > 1) {
      const n = Math.floor(v / 7) + 2;
      bits -= (25 * n - 10) * n - 55;
      if (v > 6) bits -= 36;
    }
    return bits >> 3;
  }
  const holds = v => room(v) - EC[v] * BLOCKS[v];

  /** The code as rows of true (dark) and false, without the white border it needs. `want` fixes the mask (tests). */
  function matrix(text, want) {
    const bytes = [...new TextEncoder().encode(text)];
    let v = 1;
    while (v <= 20 && bytes.length + (v < 10 ? 2 : 3) > holds(v)) v++;
    if (v > 20) throw new Error('too long for a QR code');
    // The text as one run of bits: kind, length, bytes, end, padding.
    const bits = [];
    const put = (value, n) => { for (let i = n - 1; i >= 0; i--) bits.push((value >> i) & 1); };
    put(4, 4);
    put(bytes.length, v < 10 ? 8 : 16);
    for (const b of bytes) put(b, 8);
    put(0, 4);
    while (bits.length % 8) bits.push(0);
    const data = [];
    for (let i = 0; i < bits.length; i += 8) data.push(parseInt(bits.slice(i, i + 8).join(''), 2));
    for (let pad = 0xec; data.length < holds(v); pad ^= 0xec ^ 0x11) data.push(pad);
    // Split in blocks (the later ones one byte longer), each with its check bytes, then woven together.
    const short = Math.floor(room(v) / BLOCKS[v]) - EC[v], longer = room(v) % BLOCKS[v], div = divisor(EC[v]);
    const blocks = [];
    for (let i = 0, at = 0; i < BLOCKS[v]; i++) {
      const n = short + (i >= BLOCKS[v] - longer ? 1 : 0), part = data.slice(at, at += n);
      blocks.push([part, checks(part, div)]);
    }
    const all = [];
    for (let i = 0; i <= short; i++) for (const [d] of blocks) if (i < d.length) all.push(d[i]);
    for (let i = 0; i < EC[v]; i++) for (const [, c] of blocks) all.push(c[i]);

    const size = 17 + 4 * v;
    const dark = Array.from({ length: size }, () => new Array(size).fill(false));
    const fixed = Array.from({ length: size }, () => new Array(size).fill(false));
    const set = (x, y, on) => { dark[y][x] = !!on; fixed[y][x] = true; };
    for (let i = 0; i < size; i++) { set(6, i, i % 2 === 0); set(i, 6, i % 2 === 0); }
    for (const [cx, cy] of [[3, 3], [size - 4, 3], [3, size - 4]])
      for (let dy = -4; dy <= 4; dy++) for (let dx = -4; dx <= 4; dx++) {
        const far = Math.max(Math.abs(dx), Math.abs(dy)), x = cx + dx, y = cy + dy;
        if (x >= 0 && x < size && y >= 0 && y < size) set(x, y, far !== 2 && far !== 4);
      }
    if (v > 1) {
      const n = Math.floor(v / 7) + 2, step = Math.ceil((size - 13) / (n * 2 - 2)) * 2, at = [6];
      for (let p = size - 7; at.length < n; p -= step) at.splice(1, 0, p);
      at.forEach((cx, i) => at.forEach((cy, j) => {
        if ((i === 0 && j === 0) || (i === 0 && j === n - 1) || (i === n - 1 && j === 0)) return;
        for (let dy = -2; dy <= 2; dy++) for (let dx = -2; dx <= 2; dx++) set(cx + dx, cy + dy, Math.max(Math.abs(dx), Math.abs(dy)) !== 1);
      }));
    }
    if (v > 6) {
      let rest = v;
      for (let i = 0; i < 12; i++) rest = (rest << 1) ^ ((rest >> 11) * 0x1f25);
      const code = v << 12 | rest;
      for (let i = 0; i < 18; i++) {
        const a = size - 11 + i % 3, b = Math.floor(i / 3);
        set(a, b, (code >> i) & 1);
        set(b, a, (code >> i) & 1);
      }
    }
    function format(mask) {
      const kind = 1 << 3 | mask;                           // 1 is level L
      let rest = kind;
      for (let i = 0; i < 10; i++) rest = (rest << 1) ^ ((rest >> 9) * 0x537);
      const code = (kind << 10 | rest) ^ 0x5412, bit = i => (code >> i) & 1;
      for (let i = 0; i <= 5; i++) set(8, i, bit(i));
      set(8, 7, bit(6)); set(8, 8, bit(7)); set(7, 8, bit(8));
      for (let i = 9; i < 15; i++) set(14 - i, 8, bit(i));
      for (let i = 0; i < 8; i++) set(size - 1 - i, 8, bit(i));
      for (let i = 8; i < 15; i++) set(8, size - 15 + i, bit(i));
      set(8, size - 8, 1);
    }
    format(0);                                              // claims its squares before the bytes go in
    let n = 0;
    for (let right = size - 1; right >= 1; right -= 2) {
      if (right === 6) right = 5;
      for (let i = 0; i < size; i++) for (let j = 0; j < 2; j++) {
        const x = right - j, y = ((right + 1) & 2) === 0 ? size - 1 - i : i;
        if (!fixed[y][x] && n < all.length * 8) { dark[y][x] = !!((all[n >> 3] >> (7 - (n & 7))) & 1); n++; }
      }
    }
    const MASKS = [(x, y) => (x + y) % 2, (x, y) => y % 2, x => x % 3, (x, y) => (x + y) % 3,
      (x, y) => (Math.floor(x / 3) + Math.floor(y / 2)) % 2, (x, y) => x * y % 2 + x * y % 3,
      (x, y) => (x * y % 2 + x * y % 3) % 2, (x, y) => ((x + y) % 2 + x * y % 3) % 2];
    const flip = m => { for (let y = 0; y < size; y++) for (let x = 0; x < size; x++) if (!fixed[y][x] && !MASKS[m](x, y)) dark[y][x] = !dark[y][x]; };
    let best = want === undefined ? 0 : want, least = Infinity;
    if (want === undefined) for (let m = 0; m < 8; m++) {
      format(m); flip(m);
      const bad = ugly(dark);
      if (bad < least) { least = bad; best = m; }
      flip(m);
    }
    format(best); flip(best);
    return dark;
  }

  // What makes a code hard to read: long runs, solid blocks, things that look like a corner, too dark or too light.
  function ugly(d) {
    const size = d.length;
    let bad = 0, on = 0;
    for (const at of [(i, j) => d[i][j], (i, j) => d[j][i]]) for (let i = 0; i < size; i++) {
      let line = '';
      for (let j = 0; j < size; j++) line += at(i, j) ? '1' : '0';
      for (const run of line.match(/0{5,}|1{5,}/g) || []) bad += run.length - 2;
      bad += 40 * ((line.match(/(?=10111010000)/g) || []).length + (line.match(/(?=00001011101)/g) || []).length);
    }
    for (let y = 0; y < size; y++) for (let x = 0; x < size; x++) {
      if (d[y][x]) on++;
      if (x && y && d[y][x] === d[y - 1][x] && d[y][x] === d[y][x - 1] && d[y][x] === d[y - 1][x - 1]) bad += 3;
    }
    return bad + 10 * Math.floor(Math.abs(on * 20 - size * size * 10) / (size * size));
  }

  /** A picture of it: dark on white whatever the theme, because that is what cameras read. */
  function picture(text, label) {
    const d = matrix(text), all = d.length + 8, NS = 'http://www.w3.org/2000/svg';
    const svg = document.createElementNS(NS, 'svg'), path = document.createElementNS(NS, 'path'), back = document.createElementNS(NS, 'rect');
    svg.setAttribute('viewBox', `0 0 ${all} ${all}`);
    svg.setAttribute('class', 'qr');
    svg.setAttribute('role', 'img');
    svg.setAttribute('aria-label', label);
    svg.setAttribute('shape-rendering', 'crispEdges');
    back.setAttribute('width', all); back.setAttribute('height', all); back.setAttribute('fill', '#fff');
    let go = '';
    d.forEach((row, y) => row.forEach((on, x) => { if (on) go += `M${x + 4} ${y + 4}h1v1h-1z`; }));
    path.setAttribute('d', go); path.setAttribute('fill', '#000');
    svg.append(back, path);
    return svg;
  }

  const qr = { matrix, picture };
  if (typeof module !== 'undefined') module.exports = qr; else window.qr = qr;
})();
