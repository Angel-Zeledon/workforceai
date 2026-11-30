// Guard: a key/token field outside the login screens must never let the browser autofill the person's saved password.
// Chrome ignores autocomplete="off" on password inputs and filled the MCP form with the owner's e-mail and password
// (QA 2026-11-30); autocomplete="new-password" stops it.
import assert from "node:assert/strict";
import { test } from "node:test";
import { readdirSync, readFileSync, statSync } from "node:fs";
import { join } from "node:path";

const roots = ["src/components/connections", "src/components/approvals", "src/components/settings"];
const skip = new Set(["AccountSecurity.tsx", "DataPrivacy.tsx"]); // these ask for the person's own password on purpose

function files(dir) {
  return readdirSync(dir).flatMap((n) => {
    const p = join(dir, n);
    return statSync(p).isDirectory() ? files(p) : p.endsWith(".tsx") && !skip.has(n) ? [p] : [];
  });
}

test("secret fields never invite the browser to autofill a saved password", () => {
  const bad = [];
  for (const f of roots.flatMap(files)) {
    for (const [i, line] of readFileSync(f, "utf8").split("\n").entries()) {
      if (line.includes('type="password"') && !line.includes('autoComplete="new-password"')) bad.push(`${f}:${i + 1}`);
    }
  }
  assert.deepEqual(bad, []);
});
