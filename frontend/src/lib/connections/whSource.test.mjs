// Unit tests of the cloud warehouse form helpers: fields -> the JSON the server expects, and the validation (run: npm run test:unit).
import assert from "node:assert/strict";
import { test } from "node:test";
import { buildWarehouseSecret, emptyWhDraft, hasWhErrors, isWarehouse, isWhOwnError, normalizeHost, parseServiceAccount, validateWh, validateWhCreds, warehouseIdOf } from "./whSource.ts";

const PEM = "-----BEGIN PRIVATE KEY-----\nMIIEvQIBADANBgkq\n-----END PRIVATE KEY-----";
const SA = JSON.stringify({ type: "service_account", project_id: "my-project", client_email: "reader@my-project.iam.gserviceaccount.com", private_key: PEM + "\n", token_uri: "https://evil.example/token" });
const snow = (over = {}) => ({ ...emptyWhDraft("snowflake"), account: "acme-prod", user: "svc_reader", ...over });
const bq = (over = {}) => ({ ...emptyWhDraft("bigquery"), project: "my-project", ...over });
const dbx = (over = {}) => ({ ...emptyWhDraft("databricks"), host: "adb-123.4.azuredatabricks.net", httpPath: "/sql/1.0/warehouses/abcdef0123456789", ...over });

test("the three providers are recognised and start with their first sign-in method", () => {
  assert.ok(isWarehouse("snowflake") && isWarehouse("bigquery") && isWarehouse("databricks"));
  assert.ok(!isWarehouse("database") && !isWarehouse(undefined));
  assert.equal(emptyWhDraft("snowflake").auth, "keypair");
  assert.equal(emptyWhDraft("bigquery").auth, "service_account");
  assert.equal(emptyWhDraft("databricks").auth, "token");
});

test("Snowflake with a key pair builds the JSON of the server and leaves out empty fields", () => {
  const j = JSON.parse(buildWarehouseSecret(snow({ role: "READER", warehouse: "WH", database: "SALES" }), { privateKey: PEM }));
  assert.deepEqual(j, { account: "acme-prod", token_type: "keypair", user: "svc_reader", private_key: PEM + "\n", role: "READER", warehouse: "WH", database: "SALES" });
});

test("Snowflake with the OAuth token of a person sends the token and no user or key", () => {
  const j = JSON.parse(buildWarehouseSecret(snow({ auth: "oauth", schema: "PUBLIC", user: "ignored" }), { token: " tok-1 ", privateKey: PEM }));
  assert.deepEqual(j, { account: "acme-prod", token_type: "oauth", token: "tok-1", schema: "PUBLIC" });
});

test("BigQuery with a service account file keeps only the e-mail and the key, never the rest of the file", () => {
  const j = JSON.parse(buildWarehouseSecret(bq({ dataset: "sales", location: "EU" }), { serviceAccountText: SA }));
  assert.deepEqual(j, { project_id: "my-project", location: "EU", dataset: "sales", service_account: { client_email: "reader@my-project.iam.gserviceaccount.com", private_key: PEM + "\n" } });
  assert.ok(!JSON.stringify(j).includes("token_uri"));
});

test("BigQuery on behalf of a person sends the access token", () => {
  assert.deepEqual(JSON.parse(buildWarehouseSecret(bq({ auth: "token" }), { token: "ya29.x" })), { project_id: "my-project", access_token: "ya29.x" });
});

test("Databricks turns the host and the HTTP path into host and warehouse_id", () => {
  const j = JSON.parse(buildWarehouseSecret(dbx({ host: " https://ADB-123.4.azuredatabricks.net/ ", catalog: "main", schema: "sales" }), { token: "dapi-1" }));
  assert.deepEqual(j, { host: "adb-123.4.azuredatabricks.net", warehouse_id: "abcdef0123456789", token: "dapi-1", catalog: "main", schema: "sales" });
  assert.equal(normalizeHost("http://X.databricks.com//"), "x.databricks.com");
  assert.equal(warehouseIdOf("/sql/1.0/endpoints/abcd1234"), "abcd1234");
  assert.equal(warehouseIdOf("/sql/1.0/warehouses/abc"), "");
  assert.equal(warehouseIdOf("/sql/protocolv1/o/123/0123-abc"), "");
});

test("valid minimal drafts have no errors", () => {
  assert.equal(hasWhErrors(validateWh(snow())), false);
  assert.equal(hasWhErrors(validateWh(bq())), false);
  assert.equal(hasWhErrors(validateWh(dbx())), false);
});

test("Snowflake: the account is an identifier (no URL) and the user is needed only for a key pair", () => {
  assert.equal(validateWh(snow({ account: "" })).account, "account_required");
  assert.equal(validateWh(snow({ account: "https://acme.snowflakecomputing.com" })).account, "account_url");
  assert.equal(validateWh(snow({ account: "acme.snowflakecomputing.com" })).account, "account_url");
  assert.equal(validateWh(snow({ account: "ac me" })).account, "account_invalid");
  assert.equal(validateWh(snow({ account: "xy12345.eu-west-1" })).account, undefined);
  assert.equal(validateWh(snow({ user: " " })).user, "user_required");
  assert.equal(validateWh(snow({ auth: "oauth", user: "" })).user, undefined);
  assert.equal(validateWh(snow({ role: "a\nb" })).role, "name_invalid");
});

test("BigQuery: project, dataset and location follow the server patterns", () => {
  assert.equal(validateWh(bq({ project: "" })).project, "project_required");
  assert.equal(validateWh(bq({ project: "My Project" })).project, "project_invalid");
  assert.equal(validateWh(bq({ dataset: "a b;" })).dataset, "dataset_invalid");
  assert.equal(validateWh(bq({ location: "e u" })).location, "location_invalid");
  assert.equal(hasWhErrors(validateWh(bq({ dataset: "sales_2024", location: "europe-west1" }))), false);
});

test("Databricks: only Databricks hosts and a real HTTP path of a SQL warehouse", () => {
  assert.equal(validateWh(dbx({ host: "" })).host, "host_required");
  assert.equal(validateWh(dbx({ host: "evil.example.com" })).host, "host_not_databricks");
  assert.equal(validateWh(dbx({ host: "a.databricks.com.evil.com" })).host, "host_not_databricks");
  assert.equal(validateWh(dbx({ host: "bad host.databricks.com" })).host, "host_invalid");
  assert.equal(validateWh(dbx({ host: "dbc-1.cloud.databricks.com" })).host, undefined);
  assert.equal(validateWh(dbx({ httpPath: "" })).httpPath, "http_path_required");
  assert.equal(validateWh(dbx({ httpPath: "/sql/1.0/warehouses/" })).httpPath, "http_path_invalid");
  assert.equal(validateWh(dbx({ httpPath: "https://x/sql" })).httpPath, "http_path_invalid");
});

test("service account file: must be JSON with a client e-mail and a private key", () => {
  assert.equal(parseServiceAccount(SA).ok, true);
  assert.equal(parseServiceAccount(SA).projectId, "my-project");
  assert.equal(parseServiceAccount("not json").code, "file_not_json");
  assert.equal(parseServiceAccount("{}").code, "file_not_service_account");
  assert.equal(parseServiceAccount(JSON.stringify({ client_email: "a@b", private_key: "nope" })).code, "file_not_service_account");
});

test("credential checks per sign-in method", () => {
  assert.equal(validateWhCreds(snow(), {}), "key_required");
  assert.equal(validateWhCreds(snow(), { privateKey: "hello" }), "key_invalid");
  assert.equal(validateWhCreds(snow(), { privateKey: "-----BEGIN ENCRYPTED PRIVATE KEY-----\nAA\n-----END ENCRYPTED PRIVATE KEY-----" }), "key_encrypted");
  assert.equal(validateWhCreds(snow(), { privateKey: PEM }), null);
  assert.equal(validateWhCreds(snow({ auth: "oauth" }), { token: " " }), "token_required");
  assert.equal(validateWhCreds(snow({ auth: "oauth" }), { token: "t" }), null);
  assert.equal(validateWhCreds(bq(), {}), "file_required");
  assert.equal(validateWhCreds(bq(), { serviceAccountText: "{}" }), "file_not_service_account");
  assert.equal(validateWhCreds(bq(), { serviceAccountText: SA }), null);
  assert.equal(validateWhCreds(bq({ auth: "token" }), {}), "token_required");
  assert.equal(validateWhCreds(dbx(), {}), "token_required");
  assert.equal(validateWhCreds(dbx(), { token: "dapi" }), null);
});

test("the server codes with a warehouse-specific text are listed", () => {
  for (const c of ["wh_not_configured", "wh_unreachable", "wh_query_failed", "reauth_required", "sql_timeout"]) assert.ok(isWhOwnError(c), c);
  assert.ok(!isWhOwnError("sql_not_read_only") && !isWhOwnError(undefined));
});
