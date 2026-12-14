import assert from "node:assert/strict";
import { test } from "node:test";
import { countOn, endpointLooksUsable, groupTools, levelOf, scopesForLevel, snippets } from "./mcpLogic.ts";

const tool = (name, risk, domain, on = true) => ({ name, title: name, description: "", risk, scope: "mcp:read", domain, read_only: risk === "READ", default_on: risk !== "DESTRUCTIVE", company_on: on, offices_off: [] });

test("tools are grouped by domain and sorted by risk, then by name", () => {
  const g = groupTools([tool("b", "WRITE", "approvals"), tool("a", "READ", "approvals"), tool("z", "READ", "files"), tool("c", "READ", "approvals")]);
  assert.deepEqual(g.map((x) => x.domain), ["approvals", "files"]);
  assert.deepEqual(g[0].tools.map((t) => t.name), ["a", "c", "b"]);
});

test("the count of tools that are on is per class of risk", () => {
  const c = countOn([tool("a", "READ", "x"), tool("b", "READ", "x", false), tool("k", "DESTRUCTIVE", "x", false), tool("w", "WRITE", "x")]);
  assert.deepEqual(c, { READ: 1, DRAFT: 0, WRITE: 1, DESTRUCTIVE: 0 });
});

test("an app level is the highest MCP scope it holds", () => {
  assert.equal(levelOf(["chat:write", "mcp:read", "mcp:draft"]), "draft");
  assert.equal(levelOf(["mcp:write"]), "write");
  assert.equal(levelOf(["files:read"]), null);
  assert.deepEqual(scopesForLevel("draft"), ["mcp:draft"]);
});

test("snippets carry the endpoint and are valid JSON where they claim to be", () => {
  const s = snippets("https://app.empresa.com/mcp");
  assert.equal(JSON.parse(s.claudeDesktop).mcpServers["mymlflow-office"].args[2], "https://app.empresa.com/mcp");
  assert.equal(JSON.parse(s.cursor).mcpServers["mymlflow-office"].url, "https://app.empresa.com/mcp");
  assert.match(s.own, /tools\/list/);
  for (const v of Object.values(s)) assert.ok(!/aiworkforce/i.test(v), "the server is named mymlflow-office");
});

test("the placeholders follow the language of the screen", () => {
  const en = snippets("https://a.com/mcp", "en");
  for (const v of [en.cursor, en.own]) { assert.match(v, /YOUR_KEY/); assert.match(v, /person@yourcompany\.com/); assert.ok(!/TU_CLAVE|tuempresa/.test(v)); }
  assert.match(snippets("https://a.com/mcp", "pt-BR").own, /SUA_CHAVE/);
  assert.match(snippets("https://a.com/mcp", "es").own, /TU_CLAVE/);
});

test("only https (or this machine) is a usable endpoint", () => {
  assert.equal(endpointLooksUsable("https://app.empresa.com/mcp"), true);
  assert.equal(endpointLooksUsable("http://localhost:8080/mcp"), true);
  assert.equal(endpointLooksUsable("http://app.empresa.com/mcp"), false);
  assert.equal(endpointLooksUsable("no es una dirección"), false);
});
