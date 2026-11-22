// Dev-only: node render_icons.mjs <logo-tile.svg> <logo-mark.svg> <logo-lockup.svg> <outDir>
// (needs `sharp` + `png-to-ico` installed ad hoc, not app deps).
// Small sizes (16/32/48 + .ico + favicon.svg) use the bold "m" mark; 96+/apple-touch use the full word tile.
import sharp from 'sharp';
import pngToIco from 'png-to-ico';
import { readFileSync, writeFileSync, mkdirSync } from 'node:fs';
const [tilePath, markPath, lockupPath, out] = process.argv.slice(2);
mkdirSync(out, { recursive: true });
const tile = readFileSync(tilePath), mark = readFileSync(markPath);
const png = (svg, n) => sharp(svg, { density: Math.max(72, (72 * n * 4) / 512) }).resize(n, n).png().toBuffer();
for (const n of [16, 32, 48]) writeFileSync(`${out}/favicon-${n}.png`, await png(mark, n));
for (const n of [96, 192, 512]) writeFileSync(`${out}/favicon-${n}.png`, await png(tile, n));
writeFileSync(`${out}/apple-touch-icon.png`, await png(tile, 180));
writeFileSync(`${out}/favicon.ico`, await pngToIco([await png(mark, 16), await png(mark, 32), await png(mark, 48)]));
writeFileSync(`${out}/favicon.svg`, mark);
writeFileSync(`${out}/logo-tile.svg`, tile);
writeFileSync(`${out}/logo-mark.svg`, mark);
writeFileSync(`${out}/logo-lockup.svg`, readFileSync(lockupPath));
