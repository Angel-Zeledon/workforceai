// Dev-only: node render_icons.mjs <logo-tile.svg> <outDir>
// (needs `sharp` + `png-to-ico` installed ad hoc, not app deps).
// One icon everywhere: every size (favicons 16/32/48, .ico, favicon.svg, 96+, apple-touch) is the stacked tile.
import sharp from 'sharp';
import pngToIco from 'png-to-ico';
import { readFileSync, writeFileSync, mkdirSync } from 'node:fs';
const [tilePath, out] = process.argv.slice(2);
mkdirSync(out, { recursive: true });
const tile = readFileSync(tilePath);
const png = (n) => sharp(tile, { density: Math.max(72, (72 * n * 4) / 512) }).resize(n, n).png().toBuffer();
for (const n of [16, 32, 48, 96, 192, 512]) writeFileSync(`${out}/favicon-${n}.png`, await png(n));
writeFileSync(`${out}/apple-touch-icon.png`, await png(180));
writeFileSync(`${out}/favicon.ico`, await pngToIco([await png(16), await png(32), await png(48)]));
writeFileSync(`${out}/favicon.svg`, tile);
writeFileSync(`${out}/logo-tile.svg`, tile);
