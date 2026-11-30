// Unit tests of singleFlight (run: npm run test:unit).
import assert from "node:assert/strict";
import { test } from "node:test";
import { singleFlight } from "./singleFlight.ts";

test("calls made while one runs share it", async () => {
  let n = 0; let release;
  const f = singleFlight(() => new Promise((r) => { n++; release = () => r(n); }));
  const a = f(); const b = f();
  assert.equal(n, 1);
  release();
  assert.deepEqual(await Promise.all([a, b]), [1, 1]);
});

test("a call after it settled starts a new one, also after a failure", async () => {
  let n = 0;
  const f = singleFlight(async () => { n++; if (n === 1) throw new Error("x"); return n; });
  await assert.rejects(f());
  assert.equal(await f(), 2);
  assert.equal(await f(), 3);
});
