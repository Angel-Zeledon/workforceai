/**
 * A small QR Code encoder (ISO/IEC 18004), written for the authenticator-app
 * setup screen so the app needs no QR dependency.
 *
 * Scope on purpose: byte mode (UTF-8), error correction level M, versions
 * 1..15 (up to 412 bytes, far more than an `otpauth://` URI needs). It does
 * the whole pipeline: bit stream, padding, Reed-Solomon over GF(256), block
 * interleaving, function patterns, zigzag placement, the 8 masks with the
 * spec's penalty rules, format information (BCH 15,5) and version
 * information (BCH 18,6).
 *
 * Coordinates: `modules[y][x]`, `true` = dark. No quiet zone is included;
 * the renderer adds it.
 */

/** Level M: format-information indicator bits are `00`. */
const ECL_M_BITS = 0b00;

/**
 * Error-correction block structure for level M, by version (index 0 = v1):
 * `[ec codewords per block, blocks in group 1, data codewords per group-1 block,
 * blocks in group 2, data codewords per group-2 block]`.
 */
const M_BLOCKS: ReadonlyArray<readonly [number, number, number, number, number]> = [
  [10, 1, 16, 0, 0],
  [16, 1, 28, 0, 0],
  [26, 1, 44, 0, 0],
  [18, 2, 32, 0, 0],
  [24, 2, 43, 0, 0],
  [16, 4, 27, 0, 0],
  [18, 4, 31, 0, 0],
  [22, 2, 38, 2, 39],
  [22, 3, 36, 2, 37],
  [26, 4, 43, 1, 44],
  [30, 1, 50, 4, 51],
  [22, 6, 36, 2, 37],
  [22, 8, 37, 1, 38],
  [24, 4, 40, 5, 41],
  [24, 5, 41, 5, 42],
];

/** Centre coordinates of the alignment patterns, by version (index 0 = v1). */
const ALIGNMENT: ReadonlyArray<readonly number[]> = [
  [],
  [6, 18],
  [6, 22],
  [6, 26],
  [6, 30],
  [6, 34],
  [6, 22, 38],
  [6, 24, 42],
  [6, 26, 46],
  [6, 28, 50],
  [6, 30, 54],
  [6, 32, 58],
  [6, 34, 62],
  [6, 26, 46, 66],
  [6, 26, 48, 70],
];

export const MIN_VERSION = 1;
export const MAX_VERSION = M_BLOCKS.length;

export interface QrCode {
  version: number;
  /** Modules per side: 17 + 4 * version. */
  size: number;
  /** Mask pattern 0..7 that was applied. */
  mask: number;
  /** `modules[y][x]`, true = dark. */
  modules: boolean[][];
}

export class QrTooLongError extends Error {
  constructor(bytes: number) {
    super(`QR: ${bytes} bytes do not fit in version ${MAX_VERSION}-M`);
    this.name = 'QrTooLongError';
  }
}

// ───────────────────────────────────────────── GF(256) and Reed-Solomon

const EXP = new Uint8Array(512);
const LOG = new Uint8Array(256);
(() => {
  // Primitive polynomial x^8 + x^4 + x^3 + x^2 + 1 (0x11D), generator alpha = 2.
  let v = 1;
  for (let i = 0; i < 255; i++) {
    EXP[i] = v;
    LOG[v] = i;
    v <<= 1;
    if (v & 0x100) v ^= 0x11d;
  }
  for (let i = 255; i < 512; i++) EXP[i] = EXP[i - 255]!;
})();

export function gfMul(a: number, b: number): number {
  if (a === 0 || b === 0) return 0;
  return EXP[LOG[a]! + LOG[b]!]!;
}

/** Coefficients (highest degree first, leading 1 omitted) of prod_{i<n} (x - alpha^i). */
export function rsGenerator(degree: number): number[] {
  let poly = [1];
  for (let i = 0; i < degree; i++) {
    const next = new Array<number>(poly.length + 1).fill(0);
    for (let j = 0; j < poly.length; j++) {
      next[j] ^= poly[j]!; // * x
      next[j + 1] ^= gfMul(poly[j]!, EXP[i]!); // * alpha^i (minus = plus in GF(2^8))
    }
    poly = next;
  }
  return poly.slice(1);
}

/** The `degree` error-correction codewords of `data` (remainder of data(x) * x^degree / g(x)). */
export function rsRemainder(data: readonly number[], degree: number): number[] {
  const gen = rsGenerator(degree);
  const rem = new Array<number>(degree).fill(0);
  for (const byte of data) {
    const factor = byte ^ rem.shift()!;
    rem.push(0);
    for (let i = 0; i < degree; i++) rem[i] ^= gfMul(gen[i]!, factor);
  }
  return rem;
}

// ───────────────────────────────────────────── capacity and bit stream

function blocksOf(version: number) {
  const row = M_BLOCKS[version - 1];
  if (!row) throw new RangeError(`QR: unsupported version ${version}`);
  const [ec, g1, d1, g2, d2] = row;
  return { ec, g1, d1, g2, d2, dataCodewords: g1 * d1 + g2 * d2, totalCodewords: g1 * (d1 + ec) + g2 * (d2 + ec) };
}

/** Number of data codewords of a version at level M. */
export function dataCodewords(version: number): number {
  return blocksOf(version).dataCodewords;
}

/** Number of all codewords (data + error correction) of a version. */
export function totalCodewords(version: number): number {
  return blocksOf(version).totalCodewords;
}

/** Width of the byte-mode character count indicator. */
function countBits(version: number): number {
  return version <= 9 ? 8 : 16;
}

/** Largest byte payload a version holds at level M. */
export function byteCapacity(version: number): number {
  return Math.floor((dataCodewords(version) * 8 - 4 - countBits(version)) / 8);
}

/** Smallest version (from `min`) whose level-M byte capacity holds `bytes`. */
export function chooseVersion(bytes: number, min = MIN_VERSION): number {
  for (let v = Math.max(MIN_VERSION, min); v <= MAX_VERSION; v++) {
    if (bytes <= byteCapacity(v)) return v;
  }
  throw new QrTooLongError(bytes);
}

/** Data codewords: mode, count, payload, terminator, bit padding, pad bytes 0xEC / 0x11. */
export function dataCodewordsFor(bytes: Uint8Array, version: number): number[] {
  const capacityBits = dataCodewords(version) * 8;
  const bits: number[] = [];
  const put = (value: number, length: number) => {
    for (let i = length - 1; i >= 0; i--) bits.push((value >>> i) & 1);
  };
  put(0b0100, 4); // byte mode
  put(bytes.length, countBits(version));
  for (const b of bytes) put(b, 8);
  if (bits.length > capacityBits) throw new QrTooLongError(bytes.length);
  put(0, Math.min(4, capacityBits - bits.length)); // terminator
  while (bits.length % 8) bits.push(0);
  const out: number[] = [];
  for (let i = 0; i < bits.length; i += 8) {
    let byte = 0;
    for (let j = 0; j < 8; j++) byte = (byte << 1) | bits[i + j]!;
    out.push(byte);
  }
  for (let pad = 0xec; out.length < dataCodewords(version); pad ^= 0xec ^ 0x11) out.push(pad);
  return out;
}

/** Split into blocks, add each block's EC codewords, interleave (data first, then EC). */
export function interleave(data: readonly number[], version: number): number[] {
  const { ec, g1, d1, g2, d2 } = blocksOf(version);
  const blocks: number[][] = [];
  let at = 0;
  for (let b = 0; b < g1 + g2; b++) {
    const len = b < g1 ? d1 : d2;
    blocks.push(data.slice(at, at + len));
    at += len;
  }
  const ecBlocks = blocks.map((blk) => rsRemainder(blk, ec));
  const out: number[] = [];
  const longest = Math.max(d1, d2);
  for (let i = 0; i < longest; i++) {
    for (const blk of blocks) if (i < blk.length) out.push(blk[i]!);
  }
  for (let i = 0; i < ec; i++) {
    for (const blk of ecBlocks) out.push(blk[i]!);
  }
  return out;
}

// ───────────────────────────────────────────── format and version information

/** BCH remainder of `value << (degree of poly)` by `poly`. */
function bchRemainder(value: number, poly: number): number {
  const polyDegree = 31 - Math.clz32(poly);
  let v = value << polyDegree;
  while (v !== 0 && 31 - Math.clz32(v) >= polyDegree) {
    v ^= poly << (31 - Math.clz32(v) - polyDegree);
  }
  return v;
}

/** The 15 format bits for level M and `mask` (BCH 15,5 with generator 0x537, XOR 0x5412). */
export function formatBits(mask: number): number {
  const data = (ECL_M_BITS << 3) | mask;
  return ((data << 10) | bchRemainder(data, 0x537)) ^ 0x5412;
}

/** The 18 version bits (BCH 18,6 with generator 0x1F25), for versions 7 and up. */
export function versionBits(version: number): number {
  return (version << 12) | bchRemainder(version, 0x1f25);
}

// ───────────────────────────────────────────── matrix

class Matrix {
  readonly version: number;
  readonly size: number;
  readonly dark: boolean[][];
  readonly reserved: boolean[][];

  constructor(version: number) {
    this.version = version;
    this.size = 17 + 4 * version;
    this.dark = Array.from({ length: this.size }, () => new Array<boolean>(this.size).fill(false));
    this.reserved = Array.from({ length: this.size }, () => new Array<boolean>(this.size).fill(false));
  }

  fn(x: number, y: number, dark: boolean) {
    this.dark[y]![x] = dark;
    this.reserved[y]![x] = true;
  }

  finder(cx: number, cy: number) {
    // 7x7 pattern plus its one-module light separator (clipped at the edges).
    for (let dy = -4; dy <= 4; dy++) {
      for (let dx = -4; dx <= 4; dx++) {
        const x = cx + dx;
        const y = cy + dy;
        if (x < 0 || y < 0 || x >= this.size || y >= this.size) continue;
        const ring = Math.max(Math.abs(dx), Math.abs(dy));
        this.fn(x, y, ring !== 2 && ring !== 4);
      }
    }
  }

  alignment(cx: number, cy: number) {
    for (let dy = -2; dy <= 2; dy++) {
      for (let dx = -2; dx <= 2; dx++) {
        this.fn(cx + dx, cy + dy, Math.max(Math.abs(dx), Math.abs(dy)) !== 1);
      }
    }
  }

  drawFunctionPatterns() {
    const s = this.size;
    // Timing patterns first: finders and alignments overwrite their ends.
    for (let i = 0; i < s; i++) {
      this.fn(6, i, i % 2 === 0);
      this.fn(i, 6, i % 2 === 0);
    }
    this.finder(3, 3);
    this.finder(s - 4, 3);
    this.finder(3, s - 4);
    const centres = ALIGNMENT[this.version - 1]!;
    const last = centres.length - 1;
    for (let i = 0; i < centres.length; i++) {
      for (let j = 0; j < centres.length; j++) {
        // Skip the three corners occupied by finder patterns.
        if ((i === 0 && j === 0) || (i === 0 && j === last) || (i === last && j === 0)) continue;
        this.alignment(centres[i]!, centres[j]!);
      }
    }
    this.drawFormat(0); // reserves the area; redrawn with the chosen mask
    this.drawVersion();
  }

  drawFormat(mask: number) {
    const bits = formatBits(mask);
    const bit = (i: number) => ((bits >>> i) & 1) === 1;
    const s = this.size;
    // Copy 1, around the top-left finder.
    for (let i = 0; i <= 5; i++) this.fn(8, i, bit(i));
    this.fn(8, 7, bit(6));
    this.fn(8, 8, bit(7));
    this.fn(7, 8, bit(8));
    for (let i = 9; i < 15; i++) this.fn(14 - i, 8, bit(i));
    // Copy 2, split between the top-right and bottom-left finders.
    for (let i = 0; i < 8; i++) this.fn(s - 1 - i, 8, bit(i));
    for (let i = 8; i < 15; i++) this.fn(8, s - 15 + i, bit(i));
    this.fn(8, s - 8, true); // the dark module
  }

  drawVersion() {
    if (this.version < 7) return;
    const bits = versionBits(this.version);
    for (let i = 0; i < 18; i++) {
      const dark = ((bits >>> i) & 1) === 1;
      const a = this.size - 11 + (i % 3);
      const b = Math.floor(i / 3);
      this.fn(a, b, dark); // top-right block: 3 wide, 6 tall
      this.fn(b, a, dark); // bottom-left block: 6 wide, 3 tall
    }
  }

  /** Zigzag placement of the codewords into every non-function module. */
  placeCodewords(codewords: readonly number[]) {
    const s = this.size;
    const total = codewords.length * 8;
    let i = 0;
    for (let right = s - 1; right >= 1; right -= 2) {
      if (right === 6) right = 5; // the vertical timing pattern is skipped
      const upward = ((right + 1) & 2) === 0;
      for (let vert = 0; vert < s; vert++) {
        const y = upward ? s - 1 - vert : vert;
        for (let j = 0; j < 2; j++) {
          const x = right - j;
          if (this.reserved[y]![x]) continue;
          if (i < total) {
            this.dark[y]![x] = ((codewords[i >>> 3]! >>> (7 - (i & 7))) & 1) === 1;
            i++;
          }
          // Remainder bits stay light.
        }
      }
    }
  }

  applyMask(mask: number) {
    for (let y = 0; y < this.size; y++) {
      for (let x = 0; x < this.size; x++) {
        if (!this.reserved[y]![x] && maskHit(mask, x, y)) this.dark[y]![x] = !this.dark[y]![x];
      }
    }
  }
}

/** True where mask pattern `mask` inverts the module at column x, row y. */
export function maskHit(mask: number, x: number, y: number): boolean {
  switch (mask) {
    case 0:
      return (y + x) % 2 === 0;
    case 1:
      return y % 2 === 0;
    case 2:
      return x % 3 === 0;
    case 3:
      return (y + x) % 3 === 0;
    case 4:
      return (Math.floor(y / 2) + Math.floor(x / 3)) % 2 === 0;
    case 5:
      return ((y * x) % 2) + ((y * x) % 3) === 0;
    case 6:
      return (((y * x) % 2) + ((y * x) % 3)) % 2 === 0;
    case 7:
      return (((y + x) % 2) + ((y * x) % 3)) % 2 === 0;
    default:
      throw new RangeError(`QR: mask ${mask}`);
  }
}

// ───────────────────────────────────────────── penalty

const FINDER_LIKE = [true, false, true, true, true, false, true];

/** The spec's four penalty rules (N1 runs, N2 blocks, N3 finder-like, N4 balance). */
export function penalty(modules: readonly (readonly boolean[])[]): number {
  const size = modules.length;
  const at = (x: number, y: number, vertical: boolean) => (vertical ? modules[x]![y]! : modules[y]![x]!);
  let score = 0;

  for (const vertical of [false, true]) {
    for (let line = 0; line < size; line++) {
      // N1: five or more equal modules in a row / column.
      let run = 1;
      for (let i = 1; i <= size; i++) {
        if (i < size && at(i, line, vertical) === at(i - 1, line, vertical)) {
          run++;
        } else {
          if (run >= 5) score += 3 + (run - 5);
          run = 1;
        }
      }
      // N3: 1:1:3:1:1 dark-light-dark pattern with four light modules on one side
      // (outside the symbol counts as light).
      const light = (i: number) => i < 0 || i >= size || !at(i, line, vertical);
      for (let i = 0; i + 7 <= size; i++) {
        let match = true;
        for (let k = 0; k < 7; k++) {
          if (at(i + k, line, vertical) !== FINDER_LIKE[k]) {
            match = false;
            break;
          }
        }
        if (!match) continue;
        const before = [1, 2, 3, 4].every((d) => light(i - d));
        const after = [7, 8, 9, 10].every((d) => light(i + d));
        if (before) score += 40;
        if (after) score += 40;
      }
    }
  }

  // N2: every 2x2 block of one colour.
  for (let y = 0; y + 1 < size; y++) {
    for (let x = 0; x + 1 < size; x++) {
      const c = modules[y]![x];
      if (c === modules[y]![x + 1] && c === modules[y + 1]![x] && c === modules[y + 1]![x + 1]) score += 3;
    }
  }

  // N4: 10 points for every full 5 % the dark share is away from 50 %.
  let dark = 0;
  for (const row of modules) for (const m of row) if (m) dark++;
  const percent = (dark * 100) / (size * size);
  score += 10 * Math.floor(Math.abs(percent - 50) / 5);
  return score;
}

// ───────────────────────────────────────────── entry point

export interface EncodeOptions {
  /** Smallest version to use (default 1). */
  minVersion?: number;
  /** Force a mask (0..7) instead of choosing the lowest penalty. */
  mask?: number;
}

/** Encode `text` (as UTF-8 bytes) into a level-M QR Code. */
export function encodeQr(text: string, options: EncodeOptions = {}): QrCode {
  const bytes = new TextEncoder().encode(text);
  const version = chooseVersion(bytes.length, options.minVersion);
  const codewords = interleave(dataCodewordsFor(bytes, version), version);

  const build = (mask: number) => {
    const m = new Matrix(version);
    m.drawFunctionPatterns();
    m.placeCodewords(codewords);
    m.applyMask(mask);
    m.drawFormat(mask);
    return m;
  };

  let best: Matrix | null = null;
  let bestMask = 0;
  if (options.mask !== undefined) {
    best = build(options.mask);
    bestMask = options.mask;
  } else {
    let bestScore = Infinity;
    for (let mask = 0; mask < 8; mask++) {
      const m = build(mask);
      const score = penalty(m.dark);
      if (score < bestScore) {
        bestScore = score;
        best = m;
        bestMask = mask;
      }
    }
  }
  return { version, size: best!.size, mask: bestMask, modules: best!.dark };
}

/** Which modules of a version are function patterns (finders, timing, alignment, format, version). */
export function functionModules(version: number): boolean[][] {
  const m = new Matrix(version);
  m.drawFunctionPatterns();
  return m.reserved;
}

/** The interleaved codeword sequence placed into the symbol (exposed for tests). */
export function codewordsFor(text: string, version: number): number[] {
  return interleave(dataCodewordsFor(new TextEncoder().encode(text), version), version);
}
