// The risk label of the catalog must not promise less or more than the tools in it do (run: npm run test:unit).
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

test("the group of final actions is not described as only «moving money»: it holds sending for signature too", () => {
  for (const [l, send] of [["es", /enviar/i], ["en", /send/i], ["pt", /enviar/i]]) {
    const cat = JSON.parse(readFileSync(new URL(`./i18n/${l}.json`, import.meta.url), "utf8"));
    const text = cat["capcat.riskGroup.DESTRUCTIVE"];
    assert.match(text, send, `${l}: ${text}`);
    assert.ok(!/dinero|money|dinheiro/i.test(text), `${l}: ${text}`);
  }
});
