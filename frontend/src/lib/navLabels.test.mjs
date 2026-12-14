// The sidebar labels fit the menu in every language (run: npm run test:unit).
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { SECTIONS } from "./navBridge.ts";

test("the sidebar labels are short enough: «Requests between depart…» was cut off", () => {
  for (const l of ["es", "en", "pt"]) {
    const cat = JSON.parse(readFileSync(new URL(`./i18n/${l}.json`, import.meta.url), "utf8"));
    for (const s of SECTIONS) {
      const text = cat[s.label];
      if (text) assert.ok(text.length <= 22, `${l}/${s.label} is too long for the sidebar: «${text}»`);
    }
  }
});
