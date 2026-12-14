import { describe, expect, it } from 'vitest';
import {
  MAX_VERSION,
  QrTooLongError,
  byteCapacity,
  chooseVersion,
  codewordsFor,
  dataCodewordsFor,
  encodeQr,
  formatBits,
  functionModules,
  gfMul,
  maskHit,
  penalty,
  rsGenerator,
  rsRemainder,
  totalCodewords,
  versionBits,
} from './qr';

/** Raw data modules of a version, from the symbol geometry (ISO 18004 section 6.4.10). */
function rawCodewords(v: number): number {
  let r = (16 * v + 128) * v + 64;
  if (v >= 2) {
    const n = Math.floor(v / 7) + 2;
    r -= (25 * n - 10) * n - 55;
    if (v >= 7) r -= 36;
  }
  return Math.floor(r / 8);
}

describe('Reed-Solomon over GF(256)', () => {
  it('multiplies with the 0x11D field', () => {
    expect(gfMul(0, 7)).toBe(0);
    expect(gfMul(1, 99)).toBe(99);
    expect(gfMul(2, 0x80)).toBe(0x1d); // x * x^7 = x^8 = x^4 + x^3 + x^2 + 1
    expect(gfMul(3, 7)).toBe(9);
  });

  it('builds the degree-7 generator from the spec annex', () => {
    // alpha exponents 87, 229, 146, 149, 238, 102, 21.
    expect(rsGenerator(7)).toEqual([127, 122, 154, 164, 11, 68, 117]);
  });

  it('gives the well-known error correction of "HELLO WORLD" 1-M', () => {
    const data = [32, 91, 11, 120, 209, 114, 220, 77, 67, 64, 236, 17, 236, 17, 236, 17];
    expect(rsRemainder(data, 10)).toEqual([196, 35, 39, 119, 235, 215, 231, 226, 93, 23]);
  });
});

describe('capacity and version choice', () => {
  it('codeword totals agree with the symbol geometry for every version', () => {
    for (let v = 1; v <= MAX_VERSION; v++) expect(totalCodewords(v), `v${v}`).toBe(rawCodewords(v));
  });

  it('byte-mode capacities at level M match the spec table', () => {
    expect([1, 2, 3, 4, 5, 6, 7, 8, 9, 10].map(byteCapacity)).toEqual([14, 26, 42, 62, 84, 106, 122, 152, 180, 213]);
  });

  it('picks the smallest version that fits', () => {
    expect(chooseVersion(0)).toBe(1);
    expect(chooseVersion(14)).toBe(1);
    expect(chooseVersion(15)).toBe(2);
    expect(chooseVersion(26)).toBe(2);
    expect(chooseVersion(27)).toBe(3);
    expect(chooseVersion(180)).toBe(9);
    expect(chooseVersion(181)).toBe(10);
    expect(chooseVersion(213)).toBe(10);
    expect(chooseVersion(214)).toBe(11);
    expect(chooseVersion(10, 4)).toBe(4);
  });

  it('refuses a payload beyond the largest version', () => {
    expect(() => encodeQr('x'.repeat(byteCapacity(MAX_VERSION) + 1))).toThrow(QrTooLongError);
  });
});

describe('bit stream', () => {
  it('encodes one byte with mode, count, terminator and pad bytes', () => {
    // 0100 | 00000001 | 01000001 | 0000 -> 0x40 0x14 0x10, then 0xEC 0x11 ...
    expect(dataCodewordsFor(new TextEncoder().encode('A'), 1)).toEqual([
      0x40, 0x14, 0x10, 0xec, 0x11, 0xec, 0x11, 0xec, 0x11, 0xec, 0x11, 0xec, 0x11, 0xec, 0x11, 0xec,
    ]);
  });

  it('uses a 16-bit count from version 10', () => {
    const cw = dataCodewordsFor(new TextEncoder().encode('ab'), 10);
    // 0100 | 0000000000000010 | 'a' ...
    expect(cw.slice(0, 3)).toEqual([0x40, 0x00, 0x26]);
  });

  it('encodes UTF-8', () => {
    const cw = dataCodewordsFor(new TextEncoder().encode('é'), 1);
    // count 2, bytes C3 A9.
    expect(cw.slice(0, 4)).toEqual([0x40, 0x2c, 0x3a, 0x90]);
  });

  it('a single-block version is data then its EC codewords', () => {
    const data = dataCodewordsFor(new TextEncoder().encode('hi'), 1);
    expect(codewordsFor('hi', 1)).toEqual([...data, ...rsRemainder(data, 10)]);
  });

  it('interleaves the blocks of a multi-block version (5-M: 2 blocks of 43)', () => {
    const text = 'z'.repeat(60);
    const data = dataCodewordsFor(new TextEncoder().encode(text), 5);
    const out = codewordsFor(text, 5);
    expect(out).toHaveLength(134);
    expect(out[0]).toBe(data[0]);
    expect(out[1]).toBe(data[43]);
    expect(out[2]).toBe(data[1]);
    expect(out.slice(86, 88)).toEqual([rsRemainder(data.slice(0, 43), 24)[0], rsRemainder(data.slice(43), 24)[0]]);
  });
});

describe('format and version information', () => {
  it('format bits for level M match the spec table', () => {
    expect(formatBits(0).toString(2).padStart(15, '0')).toBe('101010000010010');
    expect(formatBits(3).toString(2).padStart(15, '0')).toBe('101101101001011');
    expect(formatBits(5).toString(2).padStart(15, '0')).toBe('100000011001110');
    expect(formatBits(7).toString(2).padStart(15, '0')).toBe('100101010100000');
  });

  it('version bits match the spec table', () => {
    expect(versionBits(7)).toBe(0x07c94);
    expect(versionBits(8)).toBe(0x085bc);
    expect(versionBits(10)).toBe(0x0a4d3);
  });
});

/** Read the 15 format bits back from copy 1 (around the top-left finder). */
function readFormat(m: boolean[][]): number {
  const at = (x: number, y: number) => (m[y]![x] ? 1 : 0);
  const pos: Array<[number, number]> = [];
  for (let i = 0; i <= 5; i++) pos.push([8, i]);
  pos.push([8, 7], [8, 8], [7, 8]);
  for (let i = 9; i < 15; i++) pos.push([14 - i, 8]);
  return pos.reduce((acc, [x, y], i) => acc | (at(x, y) << i), 0);
}

/** Copy 2 (top-right row 8 and bottom-left column 8). */
function readFormat2(m: boolean[][]): number {
  const s = m.length;
  const at = (x: number, y: number) => (m[y]![x] ? 1 : 0);
  let v = 0;
  for (let i = 0; i < 8; i++) v |= at(s - 1 - i, 8) << i;
  for (let i = 8; i < 15; i++) v |= at(8, s - 15 + i) << i;
  return v;
}

/** Independent reader: unmask and walk the zigzag, returning the codeword bytes. */
function readCodewords(qr: ReturnType<typeof encodeQr>): number[] {
  const fn = functionModules(qr.version);
  const s = qr.size;
  const bits: number[] = [];
  let col = s - 1;
  let up = true;
  while (col > 0) {
    if (col === 6) col--;
    const rows = Array.from({ length: s }, (_, i) => (up ? s - 1 - i : i));
    for (const y of rows) {
      for (const x of [col, col - 1]) {
        if (fn[y]![x]) continue;
        bits.push((qr.modules[y]![x] !== maskHit(qr.mask, x, y)) ? 1 : 0);
      }
    }
    col -= 2;
    up = !up;
  }
  const out: number[] = [];
  for (let i = 0; i + 8 <= bits.length; i += 8) out.push(bits.slice(i, i + 8).reduce((a, b) => (a << 1) | b, 0));
  return out;
}

function hasFinder(m: boolean[][], x0: number, y0: number): boolean {
  for (let dy = 0; dy < 7; dy++) {
    for (let dx = 0; dx < 7; dx++) {
      const ring = Math.max(Math.abs(dx - 3), Math.abs(dy - 3));
      if (m[y0 + dy]![x0 + dx] !== (ring !== 2)) return false;
    }
  }
  return true;
}

describe('symbol', () => {
  const uri = 'otpauth://totp/mymlflow:ada%40example.com?secret=JBSWY3DPEHPK3PXPJBSWY3DPEHPK3PXP&issuer=mymlflow';

  it('is 17 + 4v modules square', () => {
    const qr = encodeQr(uri);
    expect(qr.size).toBe(17 + 4 * qr.version);
    expect(qr.modules).toHaveLength(qr.size);
    for (const row of qr.modules) expect(row).toHaveLength(qr.size);
  });

  it('has the three finder patterns, the timing patterns and the dark module', () => {
    for (const text of ['A', uri, 'x'.repeat(200)]) {
      const qr = encodeQr(text);
      const m = qr.modules;
      const s = qr.size;
      expect(hasFinder(m, 0, 0)).toBe(true);
      expect(hasFinder(m, s - 7, 0)).toBe(true);
      expect(hasFinder(m, 0, s - 7)).toBe(true);
      expect(hasFinder(m, s - 7, s - 7)).toBe(false);
      for (let i = 8; i < s - 8; i++) {
        expect(m[6]![i]).toBe(i % 2 === 0);
        expect(m[i]![6]).toBe(i % 2 === 0);
      }
      expect(m[s - 8]![8]).toBe(true);
    }
  });

  it('places an alignment pattern from version 2', () => {
    const qr = encodeQr('x'.repeat(20)); // version 2: centre (18, 18)
    expect(qr.version).toBe(2);
    expect(qr.modules[18]![18]).toBe(true);
    expect(qr.modules[17]![18]).toBe(false);
    expect(qr.modules[16]![18]).toBe(true);
  });

  it('writes both format copies for the chosen mask', () => {
    for (let mask = 0; mask < 8; mask++) {
      const qr = encodeQr(uri, { mask });
      expect(qr.mask).toBe(mask);
      expect(readFormat(qr.modules)).toBe(formatBits(mask));
      expect(readFormat2(qr.modules)).toBe(formatBits(mask));
    }
  });

  it('writes the version blocks from version 7', () => {
    const qr = encodeQr('x'.repeat(110));
    expect(qr.version).toBe(7);
    const s = qr.size;
    const bits = versionBits(7);
    for (let i = 0; i < 18; i++) {
      const dark = ((bits >>> i) & 1) === 1;
      expect(qr.modules[Math.floor(i / 3)]![s - 11 + (i % 3)]).toBe(dark);
      expect(qr.modules[s - 11 + (i % 3)]![Math.floor(i / 3)]).toBe(dark);
    }
  });

  it('the data area reads back as the codewords under every mask', () => {
    for (const text of ['HELLO', uri]) {
      const qr0 = encodeQr(text);
      const expected = codewordsFor(text, qr0.version);
      for (let mask = 0; mask < 8; mask++) {
        const qr = encodeQr(text, { mask });
        expect(readCodewords(qr).slice(0, expected.length)).toEqual(expected);
      }
    }
  });

  it('chooses the mask with the lowest penalty', () => {
    const chosen = encodeQr(uri);
    const scores = Array.from({ length: 8 }, (_, mask) => penalty(encodeQr(uri, { mask }).modules));
    expect(penalty(chosen.modules)).toBe(Math.min(...scores));
    expect(scores.indexOf(Math.min(...scores))).toBe(chosen.mask);
  });

  it('penalty rules score simple patterns as the spec says', () => {
    // 5x5 all light: N1 rows 5x(3) + cols 5x(3) = 30, N2 16 blocks x 3 = 48, N4 50% off -> 100.
    const light = Array.from({ length: 5 }, () => new Array<boolean>(5).fill(false));
    expect(penalty(light)).toBe(30 + 48 + 100);
  });
});
