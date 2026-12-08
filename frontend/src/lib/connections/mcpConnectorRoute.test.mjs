// "A través de un conector" in the MCP server form: the address rules and what is sent (run: npm run test:unit).
import assert from "node:assert/strict";
import { test } from "node:test";
import { draftToMcpSource, emptyMcpDraft, mcpUrlError, validateMcp } from "./mcpSource.ts";

test("by default a server is reached over the internet: https only (plain http just for localhost)", () => {
  assert.equal(emptyMcpDraft().connector_id, "");
  assert.equal(mcpUrlError("https://mcp.example.com/mcp"), undefined);
  assert.equal(mcpUrlError("http://erp.interno:8080/mcp"), "base_url_scheme");
  assert.equal(validateMcp({ ...emptyMcpDraft(), base_url: "http://erp.interno:8080/mcp" }).base_url, "base_url_scheme");
});

test("through a connector the address is internal: http and any host are fine, secrets in it are not", () => {
  assert.equal(mcpUrlError("http://erp.interno:8080/mcp", true), undefined);
  assert.equal(mcpUrlError("https://10.0.0.5/mcp", true), undefined);
  assert.equal(mcpUrlError("", true), "base_url_required");
  assert.equal(mcpUrlError("erp.interno/mcp", true), "base_url_scheme");
  assert.equal(mcpUrlError("ftp://erp.interno/mcp", true), "base_url_scheme");
  assert.equal(mcpUrlError("http://user:pw@erp.interno/mcp", true), "base_url_invalid");
  assert.equal(mcpUrlError("http://erp.interno/mcp?token=1", true), "base_url_invalid");
  assert.equal(mcpUrlError("http://erp interno/mcp", true), "base_url_invalid");
  const d = { ...emptyMcpDraft(), base_url: "http://erp.interno:8080/mcp", connector_id: "cn_abc" };
  assert.deepEqual(validateMcp(d), {});
});

test("the source sent to the server names the connector only when one is chosen", () => {
  const direct = draftToMcpSource({ ...emptyMcpDraft(), base_url: "https://mcp.example.com/mcp" });
  assert.equal("connector_id" in direct, false);
  const via = draftToMcpSource({ ...emptyMcpDraft(), base_url: "http://erp.interno:8080/mcp", connector_id: "cn_abc" });
  assert.equal(via.connector_id, "cn_abc");
  assert.equal(via.base_url, "http://erp.interno:8080/mcp");
});
