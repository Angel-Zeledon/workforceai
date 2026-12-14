// The title a conversation got from the system follows the language of the person who reads it.
import assert from "node:assert/strict";
import fs from "node:fs";
import { test } from "node:test";
import { convDisplayTitle } from "./chatsLogic.ts";

const cat = (loc) => JSON.parse(fs.readFileSync(new URL(`./i18n/${loc}.json`, import.meta.url), "utf8"));
const tr = (loc) => (k, v = {}) => Object.entries(v).reduce((s, [a, b]) => s.replace(`{${a}}`, String(b)), cat(loc)[k]);

test("«Chat con X» is shown in the language of the reader", () => {
  assert.equal(convDisplayTitle({ title: "Chat con Sofía Lara" }, tr("en")), "Chat with Sofía Lara");
  assert.equal(convDisplayTitle({ title: "Chat with Sofía Lara" }, tr("pt")), "Chat com Sofía Lara");
  assert.equal(convDisplayTitle({ title: "Oficina" }, tr("en")), "Office chat");
});

test("a title the person wrote stays as written", () => {
  assert.equal(convDisplayTitle({ title: "Chat con proveedores", title_custom: true }, tr("en")), "Chat con proveedores");
  assert.equal(convDisplayTitle({ title: "Preparar la propuesta" }, tr("en")), "Preparar la propuesta");
});
