// Legal links: hosted pages of mymlflow.com, the on-premise rules (own page or none) and the version kept in step with the server.
// Run: node --test src/lib/legalUrl.test.mjs
import assert from "node:assert/strict";
import fs from "node:fs";
import { spawnSync } from "node:child_process";
import { test } from "node:test";

// config.ts reads its environment when it loads, so each case runs in its own process.
function run(env, expr) {
  const r = spawnSync(process.execPath, ["--input-type=module", "-e", `import * as c from "./src/lib/config.ts"; console.log(JSON.stringify(${expr}))`], {
    env: { PATH: process.env.PATH, ...env }, encoding: "utf8",
  });
  assert.equal(r.status, 0, r.stderr);
  return JSON.parse(r.stdout);
}

test("hosted: one legal set on mymlflow.com, Spanish under /es, slugs in English", () => {
  const u = run({}, `["es","en","pt"].map((l) => c.legalUrl(l, "privacy"))`);
  assert.deepEqual(u, ["https://mymlflow.com/es/legal/privacy", "https://mymlflow.com/legal/privacy", "https://mymlflow.com/legal/privacy"]);
  assert.equal(run({}, `c.legalUrl("en")`), "https://mymlflow.com/legal/terms");
  for (const p of ["terms", "privacy", "cookies", "imprint", "dpa", "ai"]) assert.ok(run({}, `c.legalUrl("es", "${p}")`).endsWith(`/legal/${p}`));
  assert.deepEqual(run({}, "c.LEGAL_PAGES"), ["terms", "privacy", "cookies", "imprint", "dpa", "ai"]);
});

test("on-premise: no link to our servers; the company's own page when configured", () => {
  assert.equal(run({ NEXT_PUBLIC_LANDING_URL: "" }, `c.legalUrl("es", "terms")`), "");
  assert.equal(run({ NEXT_PUBLIC_LANDING_URL: "", NEXT_PUBLIC_LEGAL_URL: "https://intranet.acme.com/legal/" }, `c.legalUrl("es", "privacy")`), "https://intranet.acme.com/legal/privacy");
  assert.equal(run({ NEXT_PUBLIC_LANDING_URL: "", NEXT_PUBLIC_LEGAL_URL: "https://intranet.acme.com/legal" }, `c.legalUrl("en", "terms")`), "https://intranet.acme.com/legal/terms");
});

test("the version shown at sign-up is the one the server records", () => {
  const go = fs.readFileSync(new URL("../../../backend/internal/auth/consent.go", import.meta.url), "utf8");
  const v = go.match(/const LegalVersion = "([^"]+)"/)[1];
  assert.equal(run({}, "c.LEGAL_VERSION"), v);
});
