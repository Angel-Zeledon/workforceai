// Unit tests of the network connectors screen logic (run: npm run test:unit).
import assert from "node:assert/strict";
import { test } from "node:test";
import { canReissue, canRevoke, canRotate, connectorErrKey, installCommands, nameError, serverUrlOf, sortConnectors, usableConnectors } from "./connectorsLogic.ts";

const cn = (state, id, created = "2026-12-01T10:00:00Z") => ({ id, name: id, status: "active", state, online: state === "online", created_at: created });

test("the name is required and bounded", () => {
  assert.equal(nameError("  "), "name_required");
  assert.equal(nameError("Sede central"), undefined);
  assert.equal(nameError("x".repeat(81)), "name_too_long");
  assert.equal(nameError("x".repeat(80)), undefined);
});

test("the server address comes from the server, else the API base, else the page", () => {
  assert.equal(serverUrlOf("https://app.example.com/api/v1/", "/api/v1", "http://localhost:3000"), "https://app.example.com/api/v1");
  assert.equal(serverUrlOf("", "https://api.example.com/api/v1", "http://localhost:3000"), "https://api.example.com/api/v1");
  assert.equal(serverUrlOf(undefined, "/api/v1", "https://app.example.com/"), "https://app.example.com/api/v1");
});

test("install commands for Linux and Windows carry the server and the code, and a placeholder for the internal address", () => {
  const lin = installCommands("linux", "https://app.example.com/api/v1", "wfc_enrol_abc", true);
  assert.match(lin, /curl -fsSL "https:\/\/app\.example\.com\/api\/v1\/connector\/download\/connector-linux-\$ARCH"/);
  assert.match(lin, /\.\/connector enrol --server "https:\/\/app\.example\.com\/api\/v1" --token "wfc_enrol_abc"/);
  assert.match(lin, /allow add "http:\/\/TU-SERVIDOR-MCP:PUERTO\/RUTA"/);
  assert.match(lin, /\.\/connector run$/);
  const win = installCommands("windows", "https://app.example.com/api/v1", "wfc_enrol_abc", true);
  assert.match(win, /Invoke-WebRequest .*connector-windows-amd64\.exe" -OutFile connector\.exe/);
  assert.match(win, /\.\\connector\.exe enrol --server/);
  assert.match(win, /\.\\connector\.exe run$/);
});

test("without a copy of the program on the platform the download line is left out", () => {
  assert.doesNotMatch(installCommands("linux", "https://a/api/v1", "t", false), /curl/);
  assert.doesNotMatch(installCommands("windows", "https://a/api/v1", "t", false), /Invoke-WebRequest/);
});

test("revoked connectors cannot be chosen, rotated, re-issued or revoked again", () => {
  const all = [cn("online", "a"), cn("offline", "b"), cn("waiting", "c"), cn("revoked", "d")];
  assert.deepEqual(usableConnectors(all).map((c) => c.id), ["a", "b", "c"]);
  assert.equal(canRotate(all[0]), true);
  assert.equal(canRotate(all[1]), false); // the new credential travels through the open link
  assert.equal(canRotate(all[2]), false);
  assert.equal(canReissue(all[1]), true);
  assert.equal(canReissue(all[3]), false);
  assert.equal(canRevoke(all[3]), false);
  assert.equal(canRevoke(all[2]), true);
});

test("online first, revoked last, newest first inside a group", () => {
  const list = [cn("revoked", "r"), cn("offline", "o1", "2026-12-01T10:00:00Z"), cn("online", "on"), cn("offline", "o2", "2026-12-05T10:00:00Z"), cn("waiting", "w")];
  assert.deepEqual(sortConnectors(list).map((c) => c.id), ["on", "o2", "o1", "w", "r"]);
});

test("failed calls through a connector have their own plain-language key", () => {
  assert.equal(connectorErrKey("connector_offline"), "mcpnet.discoverErr.offline");
  assert.equal(connectorErrKey("connector_not_allowed"), "mcpnet.discoverErr.notAllowed");
  assert.equal(connectorErrKey("connector_unreachable"), "mcpnet.discoverErr.unreachable");
  assert.equal(connectorErrKey("connector_timeout"), "mcpnet.discoverErr.timeout");
  assert.equal(connectorErrKey("connector_unknown"), "mcpnet.discoverErr.unknown");
  assert.equal(connectorErrKey("reauth_required"), null);
});
