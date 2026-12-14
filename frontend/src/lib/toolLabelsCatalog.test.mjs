// Every tool of the catalog of connections has a whole, human label in es, en and pt, with no mixed languages
// (it used to read «Read de proveedor» or «Descargar agreement de signed»). The ids come from catalogToolIds.json, which a
// Go test (internal/capkits) keeps equal to the real catalog.
import assert from "node:assert/strict";
import fs from "node:fs";
import { test } from "node:test";
import { TOOL_LABELS, toolLabel } from "./toolLabel.ts";

const ids = JSON.parse(fs.readFileSync(new URL("./catalogToolIds.json", import.meta.url), "utf8"));
const KEEP = /\b(CRM|CFDI|ticket|tickets)\b/gi;
const EN_WORDS = /\b(read|get|list|update|create|delete|search|post|send|vendor|supplier|agreement|signed|invoice|payment|account|entry|journal|record|request|order|purchase|query|file|worker|employee)\b/i;
const ES_PT_WORDS = /\b(consultar|crear|criar|actualizar|atualizar|eliminar|excluir|buscar|proveedor|fornecedor|factura|fatura|cuenta|conta|asiento|lançamento|solicitud|solicitação|orden|pedido|archivo|arquivo|pago|pagamento|empleado|funcionário)\b/i;

test("every tool of the catalog has a label in the three languages", () => {
  assert.ok(ids.length > 100);
  for (const id of ids) {
    const l = TOOL_LABELS[id];
    assert.ok(l, `tool ${id} has no label in toolLabel.ts`);
    for (const [i, loc] of ["es", "en", "pt"].entries()) {
      assert.ok(l[i] && l[i].length > 2, `${id} (${loc}) is empty`);
      assert.equal(toolLabel(id, loc), l[i]);
      assert.ok(!/[_.]/.test(l[i]), `${id} (${loc}) shows the raw id: ${l[i]}`);
    }
  }
});

test("no label mixes languages", () => {
  for (const id of ids) {
    const [es, en, pt] = TOOL_LABELS[id];
    assert.ok(!EN_WORDS.test(es.replace(KEEP, "")), `es label has English words: ${es}`);
    assert.ok(!EN_WORDS.test(pt.replace(KEEP, "")), `pt label has English words: ${pt}`);
    assert.ok(!ES_PT_WORDS.test(en), `en label has Spanish or Portuguese words: ${en}`);
  }
});
