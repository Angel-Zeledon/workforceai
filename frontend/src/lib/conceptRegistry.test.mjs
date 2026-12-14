// The «(?)» help concepts: every registered concept has title and body in es, en and pt, and every id used in a component
// (<ConceptHelp id="..." />, help="..." props, the Settings map) exists in the registry (run: npm run test:unit).
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { CONCEPT_GUIDE, CONCEPT_IDS, GUIDE_EN } from "./conceptRegistry.ts";

const here = path.dirname(fileURLToPath(import.meta.url));
const cat = (l) => JSON.parse(fs.readFileSync(path.join(here, "i18n", `${l}.json`), "utf8"));
const CATS = { es: cat("es"), en: cat("en"), pt: cat("pt") };

function walk(d, out = []) {
  for (const f of fs.readdirSync(d, { withFileTypes: true })) {
    const p = path.join(d, f.name);
    if (f.isDirectory()) walk(p, out);
    else if (/\.tsx?$/.test(f.name)) out.push(p);
  }
  return out;
}
const SRC = path.resolve(here, "..");
const files = walk(SRC).filter((f) => !/conceptRegistry/.test(f));

/** ids used in sources: <ConceptHelp id="x" />, help="x" (shared headers), help: "x" / `: "x"` in the Settings map. */
function usedIds() {
  const used = new Map();
  const add = (id, f) => { if (!used.has(id)) used.set(id, []); used.get(id).push(path.relative(SRC, f)); };
  for (const f of files) {
    const src = fs.readFileSync(f, "utf8");
    for (const m of src.matchAll(/<ConceptHelp\s+id=["']([A-Za-z0-9]+)["']/g)) add(m[1], f);
    for (const m of src.matchAll(/\bhelp=["']([A-Za-z0-9]+)["']/g)) add(m[1], f);
    // maps «section -> concept» (SUB_HELP, FUNC_HELP, TRADE_HELP, HL_HELP)
    for (const map of src.matchAll(/const [A-Z]+_HELP\b[^=]*=\s*\{([^}]*)\}/g)) for (const m of map[1].matchAll(/:\s*"([A-Za-z0-9]+)"/g)) add(m[1], f);
  }
  return used;
}

test("the registry lists at least the concepts of the product", () => {
  assert.ok(CONCEPT_IDS.length >= 90, `only ${CONCEPT_IDS.length} concepts`);
  assert.equal(new Set(CONCEPT_IDS).size, CONCEPT_IDS.length);
});

test("every registered concept has a title and a short body in es, en and pt", () => {
  for (const l of ["es", "en", "pt"]) {
    for (const id of CONCEPT_IDS) {
      const t = CATS[l][`concept.${id}.title`], b = CATS[l][`concept.${id}.body`];
      assert.ok(typeof t === "string" && t.trim(), `${l}: concept.${id}.title`);
      assert.ok(typeof b === "string" && b.trim(), `${l}: concept.${id}.body`);
      assert.ok(b.length <= 340, `${l}: concept.${id}.body is too long (${b.length})`);
    }
  }
  for (const l of ["es", "en", "pt"]) assert.ok(CATS[l]["concept.help.more"] && CATS[l]["concept.help.aria"], `${l}: help chrome`);
});

test("the catalogs have no orphan concept texts", () => {
  const ids = new Set(CONCEPT_IDS);
  for (const l of ["es", "en", "pt"]) {
    for (const k of Object.keys(CATS[l])) {
      const m = k.match(/^concept\.([A-Za-z0-9]+)\.(title|body)$/);
      if (m) assert.ok(ids.has(m[1]), `${l}: ${k} is not in the registry`);
    }
  }
});

test("legal concepts tell people to check with their advisor in es, en and pt", () => {
  const re = { es: /asesor/i, en: /advisor/i, pt: /assessor/i };
  for (const id of ["cfdi", "eAccounting", "profeco", "nom035", "eSignature", "gdprPerson", "legalHold", "docRetention", "residency", "cartaPorte", "transparencyPack", "confidentialCases"]) {
    for (const l of ["es", "en", "pt"]) assert.match(CATS[l][`concept.${id}.body`], re[l], `${l}: ${id} must say «revisa con tu asesor»`);
  }
});

test("every concept used in a component exists in the registry", () => {
  const used = usedIds();
  assert.ok(used.size >= 60, `only ${used.size} distinct concepts are placed`);
  for (const [id, where] of used) assert.ok(id in CONCEPT_GUIDE, `unknown concept «${id}» used in ${where.join(", ")}`);
});

test("the guide pages the registry points to exist, in Spanish and in English", () => {
  const landing = path.resolve(here, "../../../landing");
  if (!fs.existsSync(landing)) return; // the app can be tested without the landing checkout
  for (const [id, slug] of Object.entries(CONCEPT_GUIDE)) {
    if (!slug) continue;
    assert.ok(fs.existsSync(path.join(landing, "guia", slug, "index.html")), `${id}: landing/guia/${slug}/ is missing`);
    assert.ok(GUIDE_EN[slug], `${id}: no English slug for ${slug}`);
    assert.ok(fs.existsSync(path.join(landing, "en", "guide", GUIDE_EN[slug], "index.html")), `${id}: landing/en/guide/${GUIDE_EN[slug]}/ is missing`);
  }
});

test("no concept is placed twice on the same file (one «(?)» per concept per screen)", () => {
  for (const [id, where] of usedIds()) {
    const counts = new Map();
    for (const w of where) counts.set(w, (counts.get(w) ?? 0) + 1);
    for (const [w, n] of counts) {
      // shared headers receive help="..." once per call site; only direct <ConceptHelp id> twice in one file is a smell
      const src = fs.readFileSync(path.join(SRC, w), "utf8");
      const direct = (src.match(new RegExp(`<ConceptHelp\\s+id=["']${id}["']`, "g")) ?? []).length;
      assert.ok(direct <= 1, `${id} appears ${direct} times in ${w}`);
    }
  }
});
