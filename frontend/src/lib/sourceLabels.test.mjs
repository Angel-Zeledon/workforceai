// Nothing technical in the sources and the trace: SKILL.md never shows as a source, and an internal tool reads as words
// («Guardó un archivo»), never `fs · write`, in es, en and pt.
import assert from "node:assert/strict";
import fs from "node:fs";
import { test } from "node:test";
import { groupSources, isSkillFilePath } from "./sourcesLogic.ts";
import { toolStepLabel } from "./observabilityLogic.ts";

const cat = (loc) => JSON.parse(fs.readFileSync(new URL(`./i18n/${loc}.json`, import.meta.url), "utf8"));

test("the instructions of a skill are not a source", () => {
  assert.ok(isSkillFilePath("/Shared/Skills/x/v1/SKILL.md"));
  assert.ok(isSkillFilePath("SKILL.md"));
  assert.ok(!isSkillFilePath("/finanzas/skill.md.txt"));
  const g = groupSources([
    { kind: "file", title: "SKILL.md", path: "/s/a/SKILL.md" },
    { kind: "file", title: "SKILL.md", path: "/s/b/SKILL.md" },
    { kind: "file", title: "ventas.csv", path: "/finanzas/ventas.csv" },
  ]);
  assert.equal(g.length, 1);
  assert.deepEqual(g[0].items.map((s) => s.title), ["ventas.csv"]);
});

test("internal tools of the trace have a human name in the three languages", () => {
  const tools = [["fs", "write"], ["fs", "read"], ["fs", "write_document"], ["email", "send"], ["email", "send_proposal"], ["skill", "load"], ["memory", "search"], ["code", "run"], ["db", "query"], ["mcp", "act"], ["mcp", "read"], ["linkedin", "post"], ["calendar", "create"], ["web", "search"], ["api", "get"]];
  const seen = new Set();
  for (const loc of ["es", "en", "pt"]) {
    const c = cat(loc);
    const lookup = (k) => c[k];
    for (const [tool, action] of tools) {
      const label = toolStepLabel(tool, action, lookup);
      assert.ok(label && !/[_.·]/.test(label) && !label.includes(`${tool} `) , `${loc} ${tool}.${action}: ${label}`);
      assert.notEqual(label, c["toolstep.unknown"], `${loc} ${tool}.${action} has no name`);
    }
    assert.equal(toolStepLabel("fs", "write", lookup), { es: "Guardó un archivo", en: "Saved a file", pt: "Salvou um arquivo" }[loc]);
    seen.add(toolStepLabel("zzz", "qqq", lookup));
  }
  assert.equal(seen.size, 3); // an unknown tool gets the neutral sentence of each language, never its code
});
