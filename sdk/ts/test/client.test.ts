import { test } from "node:test";
import assert from "node:assert/strict";
import { createServer } from "node:http";
import { createHmac } from "node:crypto";
import type { AddressInfo } from "node:net";
import { ApiError, Client, authorizeUrl, exchangeCode, newPkce, refreshToken, verifyWebhook } from "../src/index.ts";

type Seen = { method: string; url: string; headers: Record<string, string | string[] | undefined>; body: string };

// A fake server of the public API: it records what it receives and answers like the real one.
async function fake(handler: (s: Seen) => { status?: number; body?: unknown; headers?: Record<string, string> }) {
  const seen: Seen[] = [];
  const srv = createServer((req, res) => {
    let body = "";
    req.on("data", (c) => (body += c));
    req.on("end", () => {
      const s = { method: req.method!, url: req.url!, headers: req.headers, body };
      seen.push(s);
      const r = handler(s);
      res.writeHead(r.status ?? 200, { "Content-Type": "application/json", ...r.headers });
      res.end(JSON.stringify(r.body ?? {}));
    });
  });
  await new Promise<void>((ok) => srv.listen(0, "127.0.0.1", ok));
  const baseUrl = `http://127.0.0.1:${(srv.address() as AddressInfo).port}`;
  return { seen, baseUrl, close: () => srv.close() };
}

test("chat sends the bearer, the acting person and returns which agent answered", async () => {
  const f = await fake(() => ({ body: { status: "answered", agent: "Contabilidad", answer: "Listo", sources: ["a.pdf"], request_id: "r1" } }));
  const c = new Client({ baseUrl: f.baseUrl, token: "aiwk_live_x", onBehalfOf: "ana@acme.com" });
  const a = await c.chat("¿saldo?", { waitSeconds: 5, idempotencyKey: "k1" });
  assert.equal(a.agent, "Contabilidad");
  assert.deepEqual(a.sources, ["a.pdf"]);
  const s = f.seen[0]!;
  assert.equal(s.url, "/api/public/v1/chat");
  assert.equal(s.headers.authorization, "Bearer aiwk_live_x");
  assert.equal(s.headers["x-on-behalf-of"], "ana@acme.com");
  assert.equal(s.headers["idempotency-key"], "k1");
  assert.deepEqual(JSON.parse(s.body), { text: "¿saldo?", wait_seconds: 5 });
  f.close();
});

test("errors carry a stable code and never the raw body", async () => {
  const f = await fake(() => ({ status: 403, body: { code: "on_behalf_refused", message: "No puede actuar por esa persona." } }));
  const c = new Client({ baseUrl: f.baseUrl, token: "t" });
  await assert.rejects(c.chat("x"), (e: unknown) => e instanceof ApiError && e.status === 403 && e.code === "on_behalf_refused" && /persona/.test(e.message));
  f.close();
});

test("GET retries on 429 honoring Retry-After; POST does not retry", async () => {
  let n = 0;
  const f = await fake(() => (++n < 2 ? { status: 429, headers: { "Retry-After": "0" }, body: { code: "rate_limited" } } : { body: { items: [] } }));
  const c = new Client({ baseUrl: f.baseUrl, token: "t" });
  assert.deepEqual(await c.agents(), { items: [] });
  assert.equal(f.seen.length, 2);
  const g = await fake(() => ({ status: 500, body: {} }));
  await assert.rejects(new Client({ baseUrl: g.baseUrl, token: "t" }).submit("hola"), ApiError);
  assert.equal(g.seen.length, 1);
  f.close();
  g.close();
});

test("OAuth: PKCE challenge is S256 of the verifier, code exchange and refresh use form posts", async () => {
  const { verifier, challenge } = newPkce();
  assert.match(verifier, /^[A-Za-z0-9_-]{43,128}$/);
  const url = new URL(authorizeUrl({ baseUrl: "https://w.acme.com/", clientId: "app1", redirectUri: "https://app/cb", scopes: ["chat:write"], state: "s", challenge }));
  assert.equal(url.searchParams.get("code_challenge_method"), "S256");
  assert.equal(url.searchParams.get("scope"), "chat:write");
  const f = await fake((s) => ({ body: { access_token: "aiwu_1", refresh_token: "aiwr_1", token_type: "Bearer", expires_in: 3600, scope: "chat:write", got: s.body } }));
  const t = await exchangeCode({ baseUrl: f.baseUrl, clientId: "app1", code: "c", verifier, redirectUri: "https://app/cb" });
  assert.equal(t.access_token, "aiwu_1");
  assert.match(f.seen[0]!.body, /grant_type=authorization_code/);
  assert.match(f.seen[0]!.body, new RegExp(`code_verifier=${verifier}`));
  await refreshToken({ baseUrl: f.baseUrl, clientId: "app1", refreshToken: "aiwr_1" });
  assert.match(f.seen[1]!.body, /grant_type=refresh_token/);
  f.close();
});

test("webhook verification: good, tampered body, wrong secret, replay and malformed", () => {
  const secret = "whsec_test";
  const body = JSON.stringify({ id: "e1", type: "request.done" });
  const now = 1_800_000_000;
  const sign = (t: number, b: string) => `t=${t},v1=${createHmac("sha256", secret).update(`${t}.${b}`).digest("hex")}`;
  assert.equal(verifyWebhook(secret, sign(now, body), body, { now }), true);
  assert.equal(verifyWebhook(secret, sign(now, body), body + " ", { now }), false);
  assert.equal(verifyWebhook("whsec_other", sign(now, body), body, { now }), false);
  assert.equal(verifyWebhook(secret, sign(now - 3600, body), body, { now }), false, "an old delivery is a replay");
  assert.equal(verifyWebhook(secret, sign(now + 3600, body), body, { now }), false, "a delivery from the future is refused");
  assert.equal(verifyWebhook(secret, "garbage", body, { now }), false);
  assert.equal(verifyWebhook(secret, `t=${now},v1=zz`, body, { now }), false);
  // rotation: several v1 values, one valid
  assert.equal(verifyWebhook(secret, `${sign(now, body)},v1=${"0".repeat(64)}`, body, { now }), true);
});
