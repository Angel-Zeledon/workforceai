// Unit tests of the limits of a position (run: npm run test:unit): capacity, autonomy ceiling, spend cap, start values.
import assert from "node:assert/strict";
import fs from "node:fs";
import { test } from "node:test";
import {
  autonomyLabelKey, autonomyRank, clampLimits, errorKey, impactLines, levelWithinCeiling, levelsUpTo, limitsDirty, limitsOver, parseCapacity, parseSpend,
} from "./positionsLogic.ts";
import { hireError } from "./hireLogic.ts";
import { classifyError } from "./errorsCore.ts";

const cat = (l) => JSON.parse(fs.readFileSync(new URL(`./i18n/${l}.json`, import.meta.url), "utf8"));

test("the autonomy levels rank from the strictest to the freest; an unknown one ranks 0", () => {
  assert.deepEqual(["suggest", "approve_each", "rules", "autonomous", "", "x"].map(autonomyRank), [1, 2, 3, 4, 0, 0]);
  assert.equal(autonomyLabelKey("rules"), "perm.level.important");
  assert.equal(autonomyLabelKey("autonomous"), "perm.level.alone");
});

test("a limit is 'more' than the superior's only when both are set and the subordinate's is higher", () => {
  const sup = { autonomy_ceiling: "rules", spend_cap_usd: 50 };
  assert.deepEqual(limitsOver(sup, { autonomy_ceiling: "autonomous", spend_cap_usd: 80 }), { ceiling: true, spend: true });
  assert.deepEqual(limitsOver(sup, { autonomy_ceiling: "approve_each", spend_cap_usd: 50 }), { ceiling: false, spend: false });
  assert.deepEqual(limitsOver(sup, {}), { ceiling: false, spend: false }, "empty inherits");
  assert.deepEqual(limitsOver({}, { autonomy_ceiling: "autonomous", spend_cap_usd: 999 }), { ceiling: false, spend: false });
  assert.deepEqual(limitsOver(null, { autonomy_ceiling: "autonomous" }), { ceiling: false, spend: false });
});

test("clamping lowers only what is above the superior", () => {
  const sup = { autonomy_ceiling: "rules", spend_cap_usd: 50 };
  assert.deepEqual(clampLimits(sup, { autonomy_ceiling: "autonomous", spend_cap_usd: 80 }), { autonomy_ceiling: "rules", spend_cap_usd: 50 });
  assert.deepEqual(clampLimits(sup, { autonomy_ceiling: "suggest", spend_cap_usd: 10 }), { autonomy_ceiling: "suggest", spend_cap_usd: 10 });
  assert.deepEqual(clampLimits(sup, {}), { autonomy_ceiling: "", spend_cap_usd: 0 });
});

test("the starting level stays within the ceiling", () => {
  assert.equal(levelWithinCeiling("rules", "approve_each"), false);
  assert.equal(levelWithinCeiling("approve_each", "rules"), true);
  assert.equal(levelWithinCeiling("", "suggest"), true);
  assert.equal(levelWithinCeiling("autonomous", ""), true);
  assert.deepEqual(levelsUpTo("approve_each"), ["suggest", "approve_each"]);
  assert.equal(levelsUpTo("").length, 4);
});

test("capacity and spend are read like a person writes them", () => {
  assert.deepEqual(["", " ", "3", " 12 ", "500"].map(parseCapacity), [0, 0, 3, 12, 500]);
  assert.deepEqual(["0", "-1", "2.5", "abc", "501"].map(parseCapacity), [null, null, null, null, null]);
  assert.deepEqual(["", "25", "25.5", "25,50", "0.01"].map(parseSpend), [0, 25, 25.5, 25.5, 0.01]);
  assert.deepEqual(["0", "-3", "1.234", "x", "2000000"].map(parseSpend), [null, null, null, null, null]);
});

test("the limits count as changed only when one of them differs from what is saved", () => {
  const p = { capacity: 2, suggested_specialty: "sales", autonomy_ceiling: "rules", spend_cap_usd: 10, default_level: "", default_tone: "mx" };
  const d = { capacity: 2, suggested_specialty: "sales", autonomy_ceiling: "rules", spend_cap_usd: 10, default_level: "", default_tone: "mx" };
  assert.equal(limitsDirty(p, d), false);
  assert.equal(limitsDirty({}, { capacity: 0, suggested_specialty: "", autonomy_ceiling: "", spend_cap_usd: 0, default_level: "", default_tone: "" }), false, "missing = none");
  assert.equal(limitsDirty(p, { ...d, spend_cap_usd: 5 }), true);
  assert.equal(limitsDirty(p, { ...d, capacity: 0 }), true);
});

test("a subordinate cut in its limits shows up in the confirmation", () => {
  const impact = { changed: [
    { position_id: "a", name: "A", skills_removed: [], folders: [], ceiling_from: "", ceiling_to: "rules" },
    { position_id: "b", name: "B", skills_removed: [], folders: [], spend_from: 30, spend_to: 20 },
    { position_id: "c", name: "C", skills_removed: [], folders: [] },
  ] };
  assert.deepEqual(impactLines(impact).map((c) => c.position_id), ["a", "b"]);
});

test("the refusals of the limits have their own sentence, never the raw code", () => {
  for (const [code, status] of [["position_full", 409], ["capacity_below_occupants", 409], ["limits_only_down", 403], ["default_level_above_ceiling", 400], ["tone_invalid", 400]]) {
    assert.equal(errorKey(code, status), `poslim.err.${code}`);
  }
  assert.equal(errorKey("position_full", 409).startsWith("poslim.err."), true);
  for (const l of ["es", "en", "pt"]) {
    const c = cat(l);
    for (const code of ["position_full", "capacity_below_occupants", "limits_only_down", "capacity_invalid", "specialty_invalid", "ceiling_invalid", "spend_cap_invalid", "default_level_invalid", "default_level_above_ceiling", "tone_invalid"]) {
      assert.ok(c[`poslim.err.${code}`], `${l}: poslim.err.${code}`);
    }
  }
});

test("a full position on a hire points at the position step; the central translator knows it too", () => {
  assert.deepEqual(hireError(409, "position_full", { office: "o", position: "p", template: "t" }), { step: 2, key: "poslim.hire.full" });
  for (const code of ["position_full", "capacity_below_occupants", "limits_only_down"]) {
    const p = classifyError({ status: code === "limits_only_down" ? 403 : 409, code, message: "x" });
    assert.equal(p.kind, "code", code);
    for (const l of ["es", "en", "pt"]) assert.ok(cat(l)[p.titleKey], `${l}: ${p.titleKey}`);
  }
});
