// Unit tests of the MCP server form helpers (run: npm run test:unit).
import assert from "node:assert/strict";
import { test } from "node:test";
import {
  actionCount, changedTools, needsConfirm, readOnlyDiff, readOnlyNames, discoverErrorKey, draftToMcpSource, emptyMcpDraft, hasMcpErrors, mcpCapabilities, mcpUrlError, mergeDiscovered, readOnlyCount, setReadOnly, validateMcp,
} from "./mcpSource.ts";
import { pickedFromGrant, scopeTools, toolsForCaps, togglePicked } from "./mcpSource.ts";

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
  assert.equal(discoverErrorKey("insufficient_scope"), "keyNoAccess");
  assert.equal(discoverErrorKey("connection_unavailable"), "unreachable");
  assert.equal(discoverErrorKey("mcp_protocol_error"), "notMcp");
  assert.equal(discoverErrorKey("not_found"), "notFound");
  assert.equal(discoverErrorKey("address_not_allowed"), "addressBlocked");
  assert.equal(discoverErrorKey("whatever"), "failed");
});

test("the rate limit gets its own message", () => {
  assert.equal(discoverErrorKey("discover_rate_limited"), "rateLimited");
});

test("the hash of a tool travels back untouched, never invented", () => {
  const src = draftToMcpSource(draft({ tools: [{ name: "a", hash: "abc" }, { name: "b" }] }));
  assert.equal(src.tools[0].hash, "abc");
  assert.equal("hash" in src.tools[1], false);
});

test("the drawer asks to confirm when a mark moved, a tool changed, appeared or vanished", () => {
  const saved = [{ name: "a", read_only: true }, { name: "b" }];
  assert.equal(needsConfirm(saved, saved, []), false);
  assert.deepEqual(readOnlyDiff(saved, [{ name: "a", read_only: true }, { name: "b", read_only: true }]), ["b"]);
  assert.equal(needsConfirm(saved, [{ name: "a", read_only: false }, { name: "b" }], []), true);
  assert.equal(needsConfirm(saved, [{ name: "a", read_only: true, changed: true }, { name: "b" }], []), true);
  assert.equal(needsConfirm(saved, [...saved, { name: "c", new: true }], []), true);
  assert.equal(needsConfirm(saved, saved, ["gone"]), true);
  assert.deepEqual(changedTools([{ name: "a", changed: true }, { name: "b" }]).map((t) => t.name), ["a"]);
  assert.deepEqual(readOnlyNames([{ name: "z", read_only: true }, { name: "a", read_only: true }, { name: "m" }]), ["a", "z"]);
});

test("a grant can keep a subset of the tools; all of them (or none picked) means no subset", () => {
  const tools = [{ name: "a", read_only: true }, { name: "b", read_only: true }, { name: "c" }];
  assert.deepEqual(toolsForCaps(tools, ["mcp.read"]).map((x) => x.name), ["a", "b"]);
  assert.deepEqual(toolsForCaps(tools, ["mcp.act"]).map((x) => x.name), ["c"]);
  const reads = toolsForCaps(tools, ["mcp.read"]);
  assert.deepEqual(scopeTools(null, reads), []);
  assert.deepEqual(scopeTools(["b", "a"], reads), []); // every tool picked: no restriction
  assert.deepEqual(scopeTools(["b"], reads), ["b"]);
  assert.deepEqual(scopeTools(["b", "gone"], reads), ["b"]); // a name the server no longer lists is dropped
  assert.equal(pickedFromGrant(undefined), null);
  assert.equal(pickedFromGrant([]), null);
  assert.deepEqual(pickedFromGrant(["a"]), ["a"]);
  assert.deepEqual(togglePicked(null, reads, "a"), ["b"]); // from "all", unticking one leaves the rest
  assert.deepEqual(togglePicked(["b"], reads, "a"), ["b", "a"]);
});

test("an ERP profile travels in the source only when chosen", () => {
  assert.equal("profile" in draftToMcpSource(draft()), false);
  assert.equal(draftToMcpSource(draft({ profile: "odoo" })).profile, "odoo");
  assert.equal(draftToMcpSource(draft({ profile: "sap_s4hana", login: "oauth", oauth_scopes: ["a"] })).profile, "sap_s4hana");
});
