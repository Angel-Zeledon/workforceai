// Unit tests of the MCP server form helpers (run: npm run test:unit).
import assert from "node:assert/strict";
import { test } from "node:test";
import {
  actionCount, discoverErrorKey, draftToMcpSource, emptyMcpDraft, hasMcpErrors, mcpCapabilities, mcpUrlError, mergeDiscovered, readOnlyCount, setReadOnly, validateMcp,
} from "./mcpSource.ts";

const draft = (over = {}) => ({ ...emptyMcpDraft(), base_url: "https://mcp.example.com/mcp", ...over });

test("only https is accepted, plain http just for localhost", () => {
  assert.equal(mcpUrlError(""), "base_url_required");
  assert.equal(mcpUrlError("mcp.example.com"), "base_url_scheme");
  assert.equal(mcpUrlError("http://mcp.example.com/mcp"), "base_url_scheme");
  assert.equal(mcpUrlError("ftp://mcp.example.com"), "base_url_scheme");
  assert.equal(mcpUrlError("https://user:pw@mcp.example.com"), "base_url_invalid");
  assert.equal(mcpUrlError("https://mcp.example.com/mcp?token=x"), "base_url_invalid");
  assert.equal(mcpUrlError("https://mcp example.com"), "base_url_invalid");
  assert.equal(mcpUrlError("http://localhost:8080/mcp"), undefined);
  assert.equal(mcpUrlError("https://mcp.example.com/mcp/"), undefined);
});

test("a header key needs a valid header name; bearer ignores it", () => {
  assert.equal(validateMcp(draft({ auth_style: "header" })).auth_name, "auth_name_required");
  assert.equal(validateMcp(draft({ auth_style: "header", auth_name: "X API" })).auth_name, "auth_name_invalid");
  assert.equal(hasMcpErrors(validateMcp(draft({ auth_style: "header", auth_name: "X-Api-Key" }))), false);
  assert.deepEqual(draftToMcpSource(draft({ auth_style: "bearer", auth_name: "leftover" })).auth, { style: "bearer" });
});

test("saving needs at least one discovered tool", () => {
  assert.equal(validateMcp(draft(), { needTools: true }).tools, "no_tools");
  assert.equal(hasMcpErrors(validateMcp(draft({ tools: [{ name: "a" }] }), { needTools: true })), false);
});

test("the source carries the admin's read-only marks, and no tool is read-only by default", () => {
  const found = [{ name: "search", description: "Find", params: ["q"] }, { name: "refund" }];
  const tools = setReadOnly(mergeDiscovered(found, []), "search", true);
  assert.equal(readOnlyCount(tools), 1);
  assert.equal(actionCount(tools), 1);
  const src = draftToMcpSource(draft({ tools, description: "  Tienda  " }));
  assert.deepEqual(src.tools.map((t) => [t.name, t.read_only]), [["search", true], ["refund", false]]);
  assert.equal(src.description, "Tienda");
  // discovering again keeps what the admin already decided and never turns a new tool read-only
  const again = mergeDiscovered([{ name: "search" }, { name: "refund" }, { name: "delete_all" }], tools);
  assert.deepEqual(again.map((t) => t.read_only), [true, false, false]);
});

test("the wizard creates a read connection and/or an action connection", () => {
  assert.deepEqual(mcpCapabilities(true, false), [["mcp.read"]]);
  assert.deepEqual(mcpCapabilities(true, true), [["mcp.read"], ["mcp.act"]]);
  assert.deepEqual(mcpCapabilities(false, false), []);
});

test("discovery errors map to a plain message key", () => {
  assert.equal(discoverErrorKey("reauth_required"), "keyRejected");
  assert.equal(discoverErrorKey("insufficient_scope"), "keyRejected");
  assert.equal(discoverErrorKey("address_not_allowed"), "addressBlocked");
  assert.equal(discoverErrorKey("whatever"), "failed");
});
