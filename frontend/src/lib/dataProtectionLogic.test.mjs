import test from "node:test";
import assert from "node:assert/strict";
import { zdrMode, readGuard, zdrBlocked, regionBlocked, toggleIn, setProviderRegion, meetsFloor, floorGaps, readTemplateFile, parseOrigins, parseSenders, channelSnippet, emptyGuard } from "./dataProtectionLogic.ts";

test("only OpenAI has a per-request control; every other provider needs a contract", () => {
  assert.equal(zdrMode("openai"), "request");
  for (const p of ["anthropic", "deepseek", "gemini", "kimi", "custom"]) assert.equal(zdrMode(p), "contract");
});

test("readGuard survives odd input", () => {
  assert.deepEqual(readGuard(null), emptyGuard());
  const g = readGuard({ zero_retention_required: "yes", zdr_attested: ["a", 3], provider_regions: { openai: "us", x: 4 } });
  assert.equal(g.zero_retention_required, false);
  assert.deepEqual(g.zdr_attested, ["a"]);
  assert.deepEqual(g.provider_regions, { openai: "us" });
});

test("zero retention blocks the providers with no control and no attestation", () => {
  const g = { ...emptyGuard(), zero_retention_required: true, zdr_attested: ["anthropic"] };
  assert.deepEqual(zdrBlocked(g), ["deepseek", "gemini", "kimi", "custom"]);
  assert.deepEqual(zdrBlocked({ ...g, zero_retention_required: false }), []);
});

test("a provider with an unknown or foreign region is blocked once regions are chosen", () => {
  const g = { ...emptyGuard(), home_region: "mx", allowed_regions: ["us"], provider_regions: { openai: "us", anthropic: "eu", deepseek: "mx" } };
  assert.deepEqual(regionBlocked(g), ["anthropic", "gemini", "kimi", "custom"]);
  assert.deepEqual(regionBlocked(emptyGuard()), []);
});

test("toggleIn and setProviderRegion", () => {
  assert.deepEqual(toggleIn(["us"], "mx"), ["mx", "us"]);
  assert.deepEqual(toggleIn(["mx", "us"], "mx"), ["us"]);
  assert.deepEqual(setProviderRegion({ a: "us" }, "b", "eu"), { a: "us", b: "eu" });
  assert.deepEqual(setProviderRegion({ a: "us" }, "a", ""), {});
});

test("the floor of a holding: what a company is missing", () => {
  const c = { org_id: "o", name: "N", agents: 1, month_spend_usd: 0, tasks: 0, legal_holds: 0, zero_retention: false, home_region: "", own_key: false, external_agents: 0 };
  const p = { zero_retention_required: true, data_regions: ["mx"] };
  assert.deepEqual(floorGaps(c, p), ["zdr", "region"]);
  assert.equal(meetsFloor(c, p), false);
  assert.equal(meetsFloor({ ...c, zero_retention: true, home_region: "mx" }, p), true);
  assert.equal(meetsFloor({ ...c, unavailable: true }, { zero_retention_required: false, data_regions: [] }), false);
  assert.deepEqual(floorGaps(c, { zero_retention_required: false, data_regions: [] }), []);
});

test("a template file must be a JSON object", () => {
  assert.equal(readTemplateFile("[1]"), null);
  assert.equal(readTemplateFile("{nope"), null);
  assert.equal(readTemplateFile('{ "a": 1 }'), '{"a":1}');
});

test("origins are exact: no path, no wildcard, no other scheme", () => {
  assert.deepEqual(parseOrigins("https://a.com, HTTPS://B.com:8443\nhttps://a.com").ok, ["https://a.com", "https://b.com:8443"]);
  for (const bad of ["*", "https://*.a.com", "https://a.com/x", "javascript:1", "a.com"]) assert.equal(parseOrigins(bad).bad, bad);
});

test("senders are addresses or @domains", () => {
  assert.deepEqual(parseSenders("Ana@X.com, @corp.com").ok, ["ana@x.com", "@corp.com"]);
  assert.equal(parseSenders("not an address").bad, "not an address");
});

test("snippets carry the secret and the base", () => {
  assert.match(channelSnippet("api", "https://x.io/api/v1/", "epk_1"), /https:\/\/x\.io\/api\/v1\/channel\/ask[\s\S]*Bearer epk_1/);
  assert.equal(channelSnippet("widget", "https://x.io/api/v1", "wgt_1"), '<script src="https://x.io/api/v1/channel/widget.js" data-key="wgt_1" async></script>');
  assert.equal(channelSnippet("email", "https://x.io/api/v1", "eml_1"), "https://x.io/api/v1/channel/email/eml_1");
});
