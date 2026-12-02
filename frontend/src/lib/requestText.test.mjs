import assert from "node:assert/strict";
import { test } from "node:test";
import { visibleRequestText } from "./requestText.ts";

test("the agents' delimited blocks never show in a request's text", () => {
  const raw = "Resume esto… (texto completo en el archivo adjunto)\n\n[attachments]\nArchivos adjuntos por el usuario (léelos con fs.read si los necesitas):\n- /Shared/Chat/2026-12-02/mensaje.txt\n[/attachments]";
  assert.equal(visibleRequestText(raw), "Resume esto… (texto completo en el archivo adjunto)");
  const wf = "Haz el informe\n\nGuarda tu trabajo aquí:\n[work folder]\n/Shared/Ventas\n[/work folder]";
  assert.equal(visibleRequestText(wf), "Haz el informe");
  assert.equal(visibleRequestText("Texto normal [con corchetes]"), "Texto normal [con corchetes]");
});

test("routing markers never show in a request's title", () => {
  assert.equal(visibleRequestText("[[lang:es]] [[meeting:sales,accounting]] Reunión entre Valeria y Tomás"), "Reunión entre Valeria y Tomás");
  assert.equal(visibleRequestText("[[debate:legal]] ¿Firmamos?"), "¿Firmamos?");
});
