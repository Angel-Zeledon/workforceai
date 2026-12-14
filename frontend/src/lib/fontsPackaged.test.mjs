// The app uses IBM Plex Sans (CLAUDE.md), packaged with it: no external font servers (it is sold on-premise, even offline),
// and no Inter-only font features that space the letters out.
import assert from "node:assert/strict";
import fs from "node:fs";
import { test } from "node:test";

const app = new URL("../app/", import.meta.url);
const read = (p) => fs.readFileSync(new URL(p, app), "utf8");

test("IBM Plex Sans is declared and its files are packaged", () => {
  const css = read("globals.css");
  assert.match(css, /--font-sans:\s*"IBM Plex Sans"/);
  const files = [...css.matchAll(/url\("\.\/fonts\/([^"]+\.woff2)"\)/g)].map((m) => m[1]);
  assert.ok(files.length >= 8, "four weights, latin and latin-ext");
  for (const f of files) assert.ok(fs.existsSync(new URL(`fonts/${f}`, app)), `${f} is missing`);
  for (const w of [400, 500, 600, 700]) assert.match(css, new RegExp(`font-weight: ${w};`));
  assert.ok(!/cv11|ss03/.test(css), "Inter-only font features are gone");
  assert.ok(!/url\(["']?https?:/.test(css), "no font is fetched from outside");
});

test("nothing loads Inter or a font from the network", () => {
  const layout = read("layout.tsx");
  assert.ok(!/Inter/.test(layout));
  assert.ok(!/next\/font\/google|fonts\.googleapis|fonts\.gstatic/.test(layout + read("globals.css")));
  const tw = fs.readFileSync(new URL("../../tailwind.config.ts", import.meta.url), "utf8");
  assert.match(tw, /sans: \["var\(--font-sans\)", "IBM Plex Sans"/);
});
