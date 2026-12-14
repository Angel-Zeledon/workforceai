import assert from "node:assert/strict";
import { test } from "node:test";
import fs from "node:fs";
import { countLabel, countsLine } from "./counts.ts";

const cat = (l) => JSON.parse(fs.readFileSync(new URL(`./i18n/${l}.json`, import.meta.url), "utf8"));
const mk = (c) => (k, v) => { const p = `${k}_${v?.count === 1 ? "one" : "other"}`; return (c[p] ?? c[k]).replace(/\{(\w+)\}/g, (_, n) => String(v[n])); };

test("singular and plural in es, en and pt", () => {
  const es = mk(cat("es")), en = mk(cat("en")), pt = mk(cat("pt"));
  assert.equal(countLabel(es, "agents", 1), "1 agente");
  assert.equal(countLabel(es, "agents", 0), "0 agentes");
  assert.equal(countLabel(es, "people", 1), "1 persona");
  assert.equal(countsLine(es, [["departments", 1], ["people", 0], ["agents", 1]]), "1 departamento · 0 personas · 1 agente");
  assert.equal(countsLine(en, [["departments", 2], ["people", 1]]), "2 departments · 1 person");
  assert.equal(countLabel(pt, "people", 1), "1 pessoa");
});
