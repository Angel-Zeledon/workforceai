import assert from "node:assert/strict";
import { test } from "node:test";
import { LONG_MESSAGE_LIMIT, attachmentName, needsAttachment, shortMessage } from "./longMessage.ts";

test("a text over the chat limit travels as an attachment with a short message", () => {
  assert.equal(needsAttachment("a".repeat(LONG_MESSAGE_LIMIT)), false);
  assert.equal(needsAttachment("a".repeat(LONG_MESSAGE_LIMIT + 1)), true);
  const long = "Resume en 5 viñetas este registro: " + "venta del día con detalle por cliente. ".repeat(300);
  const s = shortMessage(long, "(texto completo en el archivo adjunto)");
  assert.ok(s.length < 300 && s.startsWith("Resume en 5 viñetas") && s.endsWith("(texto completo en el archivo adjunto)"));
  assert.equal(attachmentName(new Date(2026, 11, 2, 3, 18)), "mensaje-2026-12-02-0318.txt");
});
