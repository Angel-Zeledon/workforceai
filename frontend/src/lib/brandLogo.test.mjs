// The logo is mymlflow's (the tile / lockup of mymlflow.com). The old blue robot of «AI Workforce OS» must not come back:
// not as a file (checked by hash), not as the AgentMark component, not as a drawing inside an icon.
import assert from "node:assert/strict";
import crypto from "node:crypto";
import fs from "node:fs";
import { test } from "node:test";

const pub = new URL("../../public/", import.meta.url);
const src = new URL("../", import.meta.url);
const bytes = (p) => fs.readFileSync(new URL(p, pub));
const sha = (b) => crypto.createHash("sha256").update(b).digest("hex");

/** SHA-256 of every icon of the old logo (blue robot): none may be served again. */
const OLD = new Set([
  "2bf880a392e54dad1ee2dd70d1134162ac77768ced2bca68b961b82c09780ebb", "2b405d045cd6bb4d5958098a35462367b231116979a675f7ea865ff4e768d6f0",
  "e615cd2ce0fcea4575dddbc5905c259995c778342c4529890f2c943cbe2a469f", "f75dd17e9ba5154d3f4b2ce54aa6e9f80d7ae9d54447271990aad132de06ba77",
  "f63920401a224b2e759bc6a38255f763948ab7234e90c9c1fa00326c8b20fb52", "6b8074104edb7cd57888ed00e0f15e87f3ecbbe04ccac38c7e4a2558569de213",
  "f8d774d448a1c42d8b8b7c102fd1fddab923c7cc24a86c00a96b7e55f40cda84", "7825efca0a40580f550d74d2cf97c5842f446e769e825e7521a1f1b0dcc7b3b0",
  "adf2a6bc3a8517ad47f907d8a996cb23a5d6f3865466b200cd3c8c5e6b103ba6", "5ba20d792acdd3b2c00d5675d32bd937f8595af8a3a47439663f169f0e1dbf9b",
  "cb9dcefe64d749f750d6968d0ef19fdbf4f2e5ade97465c5bc42396452cdc105", "bc52556f92a20bbd7462b165f1e6071a51f675b4caf5435cdc046917e7a9ee2b",
  "f50a3d06f9b36b4b74017b7986d16b29726d40834d96e330063aa45c9a83dc0d",
]);

const PNGS = { "icon-192.png": 192, "icon-512.png": 512, "icon-maskable-512.png": 512, "apple-touch-icon.png": 180, "favicon-32.png": 32,
  "office-addin/icon-16.png": 16, "office-addin/icon-32.png": 32, "office-addin/icon-64.png": 64, "office-addin/icon-80.png": 80, "office-addin/icon-128.png": 128 };

test("every icon is a PNG of the size its manifest asks for, and none is the old logo", () => {
  for (const [f, n] of Object.entries(PNGS)) {
    const b = bytes(f);
    assert.equal(b.subarray(1, 4).toString(), "PNG", f);
    assert.equal(b.readUInt32BE(16), n, `${f} width`);
    assert.equal(b.readUInt32BE(20), n, `${f} height`);
    assert.ok(!OLD.has(sha(b)), `${f} is the old logo`);
  }
  for (const f of ["icon.svg", "icon-maskable.svg", "favicon.ico"]) assert.ok(!OLD.has(sha(bytes(f))), `${f} is the old logo`);
});

test("the SVG icons are the mymlflow tile, not the robot", () => {
  for (const f of ["icon.svg", "icon-maskable.svg"]) {
    const s = bytes(f).toString("utf8");
    assert.match(s, /aria-label="mymlflow"/, f);
    assert.match(s, /#0f1e45/i, `${f}: the mymlflow navy`);
    assert.match(s, /#22d3ee/i, `${f}: the cyan of «flow»`);
    assert.ok(!/<circle|<line|#0A66C2/i.test(s), `${f}: robot drawing`);
  }
});

test("the PWA manifest points to the icons that exist", () => {
  const m = JSON.parse(bytes("manifest.webmanifest").toString("utf8"));
  assert.match(m.name, /mymlflow/);
  assert.ok(m.icons.some((i) => i.purpose === "maskable" && i.sizes === "512x512"));
  for (const i of m.icons) assert.ok(fs.existsSync(new URL(i.src.split("?")[0].slice(1), pub)), `${i.src} is missing`);
});

test("the app draws the logo with Wordmark; the AgentMark robot component is gone", () => {
  assert.ok(!fs.existsSync(new URL("components/brand/AgentMark.tsx", src)));
  assert.ok(fs.existsSync(new URL("components/brand/Wordmark.tsx", src)));
  const walk = (d) => fs.readdirSync(d, { withFileTypes: true }).flatMap((e) => e.isDirectory() ? walk(new URL(`${e.name}/`, d)) : [new URL(e.name, d)]);
  for (const f of walk(src).filter((u) => /\.(tsx?|css)$/.test(u.pathname))) {
    assert.ok(!/AgentMark|ac-mark/.test(fs.readFileSync(f, "utf8")), `${f.pathname} still mentions the old logo`);
  }
});
