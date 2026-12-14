// The server refuses a sign-up, a trial or an invitation without the consent box with the code consent_required; the
// screen turns it into a text in es, en and pt (never the code). Also: every legal text exists in the three languages and
// the screens that ask for consent start with the box unticked.
// Run: node --test src/lib/consentCodes.test.mjs
import assert from "node:assert/strict";
import fs from "node:fs";
import { test } from "node:test";

const read = (p) => fs.readFileSync(new URL(p, import.meta.url), "utf8");
const cat = Object.fromEntries(["es", "en", "pt"].map((l) => [l, JSON.parse(read(`./i18n/${l}.json`))]));

test("consent_required is sent by the server and has its text in es, en and pt", () => {
  assert.match(read("../../../backend/internal/auth/handlers.go"), /"consent_required"/);
  const screen = read("../components/auth/AuthScreen.tsx");
  assert.match(screen, /case "consent_required": return "auth\.err\.consent"/);
  for (const l of ["es", "en", "pt"]) {
    const msg = cat[l]["auth.err.consent"];
    assert.ok(msg && msg.length > 20, `${l}: auth.err.consent`);
    assert.ok(!/consent_required|status|422|JSON/i.test(msg), `${l}: technical text on screen`);
  }
});

test("legal texts exist in the three languages", () => {
  const keys = Object.keys(cat.es).filter((k) => k.startsWith("legal.") || k === "ai.notice.chat" || k.startsWith("trial.consent"));
  assert.ok(keys.length >= 15);
  for (const l of ["en", "pt"]) for (const k of keys) assert.ok(cat[l][k] !== undefined && cat[l][k] !== "", `${l}: ${k}`);
});

test("the Costa Rica law is the main law named in the consent text", () => {
  for (const l of ["es", "en", "pt"]) assert.match(cat[l]["legal.consent.law"], /8968/);
});

test("the consent box starts unticked in the sign-up, the invitation and the trial", () => {
  assert.match(read("../components/auth/AuthScreen.tsx"), /const \[accepted, setAccepted\] = useState\(false\)/);
  assert.match(read("../components/auth/TrialScreen.tsx"), /const \[accepted, setAccepted\] = useState\(false\)/);
  // the trial account is not created on arrival any more: only the button after the box does it
  const trial = read("../components/auth/TrialScreen.tsx");
  assert.ok(!/createTrial\(locale\)[\s\S]{0,40}useEffect/.test(trial));
  assert.match(trial, /const create = \(\) => \{\s*if \(!accepted/);
});
