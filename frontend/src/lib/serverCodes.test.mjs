// Guard: every code the backend sends in place of a Spanish sentence has its text in es, en and pt. The codes are read from the Go sources,
// so a new code without its translations fails here. Run: node --test src/lib/serverCodes.test.mjs
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { test } from "node:test";

const back = path.resolve("../backend/internal");
const read = (f) => fs.readFileSync(path.join(back, f), "utf8");
const catalogs = Object.fromEntries(["es", "en", "pt"].map((l) => [l, JSON.parse(fs.readFileSync(path.resolve("src/lib/i18n", `${l}.json`), "utf8"))]));

const all = (src, re) => [...src.matchAll(re)].map((m) => m[1]);
const uniq = (xs) => [...new Set(xs)];
const lines = (src, pick) => src.split(/\r?\n/).filter(pick);
const strings = (line) => all(line, /"([a-z][a-z_0-9]*)"/g);

// [what, prefix, codes read from the Go source]
const SETS = [
  ["template fill report", "dtp.item.", uniq(["docx.go", "xlsx.go", "tryfill.go", "service.go"].flatMap((f) => all(read(`doctemplate/${f}`), /\.add\(Level\w+, "\w+", "(\w+)"/g)))],
  ["payroll findings", "hl.fm.", uniq([...all(read("hrlegal/payroll.go"), /\badd\("(\w+)", "(?:alert|warning|info)"/g), "below_minimum_daily"])],
  ["payroll notes", "hl.pn.", all(read("hrlegal/payroll.go"), /NoteCodes = append\(rev\.NoteCodes, "(\w+)"\)/g)],
  ["add-in refusals", "m365.pane.refused.", uniq([...all(read("api/m365.go"), /Code: "(\w+)"/g), ...all(read("api/m365.go"), /code = "(\w+)"/g), "other"])],
  ["pipeline review findings", "sv.review.f.", all(read("crmsync/hygiene.go").split("// Finding kinds.")[1].split(")")[0], /= "(\w+)"/g)],
  ["CRM change reasons", "sv.crm.reason.", uniq(lines(read("crmsync/hygiene.go"), (l) => /propose\(r,/.test(l)).flatMap((l) => all(l, /", "([a-z_]+)"(?:,|\))/g)))],
  ["quote statuses", "sv.quote.msg.", all(read("pricelist/pricelist.go").split("const (")[1] ? read("pricelist/pricelist.go").split("\n").filter((l) => /^\t(NotFound|Expired|NotYet|NotForYou|BelowFloor|CurrencyBad)\s+=/.test(l)).join("\n") : "", /= "(\w+)"/g)],
  ["reconciliation pair reasons", "finreview.r.", all(read("recon/recon.go").split("Reason codes of a pair")[1].split("const (")[1].split("\n)")[0], /= "(\w+)"/g)],
  ["reconciliation unmatched", "finreview.u.", uniq(all(read("recon/explain.go"), /u\.Code = "(\w+)"/g).concat(["rechazada"]))],
  ["claim review reasons", "bz.review.r.", uniq(lines(read("contentops/claims.go"), (l) => /f\.Reason(Code)?, /.test(l) || /f\.ReasonCode, /.test(l)).flatMap((l) => (l.match(/ReasonCode/) ? strings(l.replace(/f\.Reason[^=]*=/, "")).filter((s) => !/^(la|el)$/.test(s)) : [])))],
  ["voice test lines", "bz.voice.c.", uniq(all(read("contentops/voice.go"), /VoiceCheck\{Rule: "(\w+)"/g).concat(all(read("contentops/voice.go"), /Code: "(\w+)"/g)).filter((c) => c !== "formality"))],
  ["portfolio reasons", "bz.pf.w.", uniq(all(read("directionops/status.go"), /Why\{Code: "(\w+)"/g))],
  ["portfolio decisions", "bz.pf.d.", uniq(all(read("directionops/status.go"), /DecisionItem\{Project: f\.Name, Code: "(\w+)"/g))],
  ["agent builder codes", "builder.code.", uniq([...all(read("agentbuilder/service.go"), /Code\w+\s+= "(\w+)"/g), ...all(read("agentimport/agentimport.go"), /Code\w+\s+= "(\w+)"/g), "other"])],
  ["agent builder text findings", "builder.finding.", uniq([...all(read("agentbuilder/scan.go"), /Find\w+\s+= "(\w+)"/g), "other"])],
  ["agent import report", "builder.unmapped.", uniq([...all(read("agentimport/agentimport.go"), /\bun\("(\w+)"/g), ...all(read("agentimport/agentimport.go"), /Unmapped\{Code: "(\w+)"/g), "other"])],
];

for (const [what, prefix, codes] of SETS) {
  test(`${what}: every code has text in es, en and pt`, () => {
    assert.ok(codes.length > 0, `no codes found for ${what}: the reader of the Go source is out of date`);
    const missing = [];
    for (const c of codes) for (const l of ["es", "en", "pt"]) if (!String(catalogs[l][prefix + c] ?? "").trim()) missing.push(`${l}:${prefix}${c}`);
    assert.deepEqual(missing, []);
    // the sentence that is shown when a code nobody translated arrives
    for (const l of ["es", "en", "pt"]) assert.ok(String(catalogs[l][`${prefix}other`] ?? catalogs[l][`${prefix}unknown`] ?? "").trim(), `${l}: ${prefix}other (fallback) is missing`);
  });
}

test("the same placeholders in every language of a server sentence", () => {
  const ph = (s) => (String(s).match(/\{\w+\}/g) || []).sort().join(",");
  const bad = [];
  for (const [, prefix] of SETS) for (const k of Object.keys(catalogs.es).filter((x) => x.startsWith(prefix))) if (ph(catalogs.es[k]) !== ph(catalogs.en[k])) bad.push(k);
  assert.deepEqual(bad, []);
});
