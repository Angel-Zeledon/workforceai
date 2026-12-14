package warehouse

import (
	"context"
	"crypto/rand"
	"crypto/rsa"
	"crypto/x509"
	"encoding/base64"
	"encoding/json"
	"encoding/pem"
	"io"
	"net/http"
	"net/http/httptest"
	"net/url"
	"strings"
	"sync/atomic"
	"testing"
	"time"

	"aiworkforce/backend/internal/connections"
)

// These tests run against httptest servers that imitate the three HTTP APIs. They prove our side of the protocol
// (what we send, how we read the answers, the caps and the codes); they are NOT a proof against real accounts.

func handleOf(secret string) connections.Handle {
	return connections.Handle{Mode: connections.ModeLive, Secret: func(_ context.Context, fn func([]byte) error) error {
		return fn([]byte(secret))
	}}
}

func providerFor(t *testing.T, kind string, srv *httptest.Server) *Provider {
	t.Helper()
	p, err := New(kind)
	if err != nil {
		t.Fatal(err)
	}
	p.baseURL = srv.URL
	p.client = srv.Client()
	return p
}

func jsonReply(w http.ResponseWriter, status int, v any) {
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(status)
	_ = json.NewEncoder(w).Encode(v)
}

func readBody(t *testing.T, r *http.Request) map[string]any {
	t.Helper()
	raw, _ := io.ReadAll(r.Body)
	var m map[string]any
	if err := json.Unmarshal(raw, &m); err != nil {
		t.Fatalf("body is not JSON: %s", raw)
	}
	return m
}

func cellStr(c *string) string {
	if c == nil {
		return "<null>"
	}
	return *c
}

// ---- Snowflake ----

const sfSecret = `{"account":"acme-prod","token":"tok-sf","warehouse":"WH","role":"READER","database":"SALES"}`

func TestSnowflakeQuery(t *testing.T) {
	var calls atomic.Int32
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		calls.Add(1)
		if r.URL.Path != "/api/v2/statements" || r.Method != http.MethodPost {
			t.Errorf("unexpected %s %s", r.Method, r.URL.Path)
		}
		if r.Header.Get("Authorization") != "Bearer tok-sf" || r.Header.Get("X-Snowflake-Authorization-Token-Type") != "OAUTH" {
			t.Errorf("bad auth headers: %v", r.Header)
		}
		b := readBody(t, r)
		if b["statement"] != "SELECT id, name FROM customers" || b["warehouse"] != "WH" || b["role"] != "READER" || b["database"] != "SALES" {
			t.Errorf("bad body: %v", b)
		}
		jsonReply(w, 200, map[string]any{"code": "090001", "statementHandle": "h1",
			"resultSetMetaData": map[string]any{"numRows": 2, "rowType": []map[string]any{{"name": "ID", "type": "fixed"}, {"name": "NAME", "type": "text"}}},
			"data":              [][]any{{"1", "Ana"}, {"2", nil}}})
	}))
	defer srv.Close()
	p := providerFor(t, Snowflake, srv)
	res, msg, err := p.Query(context.Background(), handleOf(sfSecret), "SELECT id, name FROM customers;")
	if err != nil || msg != "" {
		t.Fatalf("err=%v msg=%q", err, msg)
	}
	if len(res.Columns) != 2 || res.Columns[1].Name != "NAME" || len(res.Rows) != 2 || cellStr(res.Rows[0][1]) != "Ana" || res.Rows[1][1] != nil || res.Truncated {
		t.Fatalf("bad result: %+v", res)
	}
}

func TestSnowflakeWriteIsRefusedWithoutCallingTheWarehouse(t *testing.T) {
	var calls atomic.Int32
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) { calls.Add(1) }))
	defer srv.Close()
	p := providerFor(t, Snowflake, srv)
	for _, q := range []string{"DROP TABLE customers", "SELECT 1; DELETE FROM customers", "WITH a AS (SELECT 1) INSERT INTO t SELECT * FROM a"} {
		_, _, err := p.Query(context.Background(), handleOf(sfSecret), q)
		if err == nil || !strings.HasPrefix(code(err), "sql_") {
			t.Errorf("%q: want a sql_ code, got %v", q, err)
		}
	}
	if calls.Load() != 0 {
		t.Fatalf("the warehouse was called %d times", calls.Load())
	}
}

func TestSnowflakeBadCredentialsAskForANewSecret(t *testing.T) {
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		jsonReply(w, 401, map[string]any{"code": "390303", "message": "Invalid OAuth access token. [tok-sf]"})
	}))
	defer srv.Close()
	p := providerFor(t, Snowflake, srv)
	_, _, err := p.Query(context.Background(), handleOf(sfSecret), "SELECT 1")
	if code(err) != connections.CodeReauthRequired {
		t.Fatalf("got %q", code(err))
	}
	tr := p.Test(context.Background(), handleOf(sfSecret))
	if tr.OK || tr.Code != connections.CodeReauthRequired {
		t.Fatalf("test result %+v", tr)
	}
}

func TestSnowflakeSQLErrorGoesBackToTheAgent(t *testing.T) {
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		jsonReply(w, 422, map[string]any{"code": "002003", "message": "SQL compilation error: Object 'NOPE' does not exist.", "sqlState": "42S02"})
	}))
	defer srv.Close()
	p := providerFor(t, Snowflake, srv)
	_, msg, err := p.Query(context.Background(), handleOf(sfSecret), "SELECT * FROM nope")
	if err != nil || !strings.Contains(msg, "does not exist") {
		t.Fatalf("err=%v msg=%q", err, msg)
	}
	out, err := p.Open(handleOf(sfSecret)).Execute(context.Background(), connections.ExecCall{Tool: "db", Action: "query", Args: map[string]any{"sql": "SELECT * FROM nope"}})
	if err != nil || len(out.Items) != 1 || out.Items[0].ID != "query-error" {
		t.Fatalf("err=%v out=%+v", err, out)
	}
}

func TestSnowflakeRunningStatementIsPolled(t *testing.T) {
	old := pollEvery
	pollEvery = time.Millisecond
	defer func() { pollEvery = old }()
	var gets atomic.Int32
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.Method == http.MethodPost {
			jsonReply(w, 202, map[string]any{"code": "333334", "statementHandle": "h9", "message": "Asynchronous execution in progress."})
			return
		}
		if r.URL.Path != "/api/v2/statements/h9" {
			t.Errorf("bad poll path %s", r.URL.Path)
		}
		if gets.Add(1) < 2 {
			jsonReply(w, 202, map[string]any{"statementHandle": "h9"})
			return
		}
		jsonReply(w, 200, map[string]any{"resultSetMetaData": map[string]any{"numRows": 1, "rowType": []map[string]any{{"name": "N", "type": "fixed"}}}, "data": [][]any{{"7"}}})
	}))
	defer srv.Close()
	p := providerFor(t, Snowflake, srv)
	res, _, err := p.Query(context.Background(), handleOf(sfSecret), "SELECT 7")
	if err != nil || len(res.Rows) != 1 || cellStr(res.Rows[0][0]) != "7" || gets.Load() != 2 {
		t.Fatalf("err=%v res=%+v gets=%d", err, res, gets.Load())
	}
}

func TestSnowflakeRowCap(t *testing.T) {
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		jsonReply(w, 200, map[string]any{"resultSetMetaData": map[string]any{"numRows": 3, "rowType": []map[string]any{{"name": "N", "type": "fixed"}}},
			"data": [][]any{{"1"}, {"2"}, {"3"}}})
	}))
	defer srv.Close()
	p := providerFor(t, Snowflake, srv)
	p.Limits.MaxRows = 2
	res, _, err := p.Query(context.Background(), handleOf(sfSecret), "SELECT n FROM t")
	if err != nil || len(res.Rows) != 2 || !res.Truncated || res.TruncatedBy != "rows" {
		t.Fatalf("err=%v res=%+v", err, res)
	}
}

func TestSnowflakeNotConfigured(t *testing.T) {
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) { t.Error("must not be called") }))
	defer srv.Close()
	p := providerFor(t, Snowflake, srv)
	for _, sec := range []string{`not json`, `{"account":"x/evil","token":"t"}`, `{"account":"acme","token":""}`, `{"account":"acme","token":"t","token_type":"weird"}`} {
		_, _, err := p.Query(context.Background(), handleOf(sec), "SELECT 1")
		if code(err) != CodeNotConfigured {
			t.Errorf("%q: got %q", sec, code(err))
		}
	}
	h := connections.Handle{Mode: connections.ModeLive} // no secret lent
	if _, _, err := p.Query(context.Background(), h, "SELECT 1"); code(err) != connections.CodeConnectionUnavailable {
		t.Errorf("no secret: got %q", code(err))
	}
}

func TestSimulatedNeedsNoSecretButStillChecksTheSQL(t *testing.T) {
	p, err := New(BigQuery)
	if err != nil {
		t.Fatal(err)
	}
	h := connections.Handle{Mode: connections.ModeSimulated}
	if res, _, err := p.Query(context.Background(), h, "SELECT 1"); err != nil || len(res.Rows) != 3 {
		t.Fatalf("err=%v res=%+v", err, res)
	}
	if _, _, err := p.Query(context.Background(), h, "DROP TABLE x"); code(err) != CodeSQLNotReadOnly {
		t.Fatalf("got %q", code(err))
	}
	if tr := p.Test(context.Background(), h); !tr.OK {
		t.Fatalf("%+v", tr)
	}
}

// ---- Databricks ----

const dbxSecret = `{"host":"https://adb-123.4.azuredatabricks.net/","warehouse_id":"abcdef0123456789","token":"dapi-secret","catalog":"main","schema":"sales"}`

func dbxOK(cols []string, rows [][]any, truncated bool) map[string]any {
	cs := make([]map[string]any, len(cols))
	for i, c := range cols {
		cs[i] = map[string]any{"name": c, "type_text": "STRING"}
	}
	return map[string]any{"statement_id": "s1", "status": map[string]any{"state": "SUCCEEDED"},
		"manifest": map[string]any{"truncated": truncated, "schema": map[string]any{"columns": cs}}, "result": map[string]any{"data_array": rows}}
}

func TestDatabricksQuery(t *testing.T) {
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.URL.Path != "/api/2.0/sql/statements/" || r.Header.Get("Authorization") != "Bearer dapi-secret" {
			t.Errorf("bad request %s %v", r.URL.Path, r.Header)
		}
		b := readBody(t, r)
		if b["warehouse_id"] != "abcdef0123456789" || b["catalog"] != "main" || b["schema"] != "sales" || b["on_wait_timeout"] != "CANCEL" ||
			b["disposition"] != "INLINE" || b["row_limit"] != float64(500) || b["statement"] != "SELECT * FROM orders" {
			t.Errorf("bad body: %v", b)
		}
		jsonReply(w, 200, dbxOK([]string{"id", "total"}, [][]any{{"1", "9.5"}, {"2", nil}}, false))
	}))
	defer srv.Close()
	p := providerFor(t, Databricks, srv)
	res, msg, err := p.Query(context.Background(), handleOf(dbxSecret), "SELECT * FROM orders")
	if err != nil || msg != "" || len(res.Rows) != 2 || res.Rows[1][1] != nil || res.Truncated || res.Columns[0].Name != "id" {
		t.Fatalf("err=%v msg=%q res=%+v", err, msg, res)
	}
}

func TestDatabricksFailuresAndTruncation(t *testing.T) {
	mode := "failed"
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		switch mode {
		case "failed":
			jsonReply(w, 200, map[string]any{"status": map[string]any{"state": "FAILED", "error": map[string]any{"error_code": "BAD_REQUEST", "message": "[TABLE_OR_VIEW_NOT_FOUND] nope"}}})
		case "canceled":
			jsonReply(w, 200, map[string]any{"status": map[string]any{"state": "CANCELED"}})
		case "401":
			jsonReply(w, 401, map[string]any{"error_code": "401", "message": "Invalid access token"})
		case "503":
			jsonReply(w, 503, map[string]any{"message": "unavailable"})
		case "trunc":
			jsonReply(w, 200, dbxOK([]string{"n"}, [][]any{{"1"}, {"2"}}, true))
		}
	}))
	defer srv.Close()
	p := providerFor(t, Databricks, srv)
	h := handleOf(dbxSecret)
	_, msg, err := p.Query(context.Background(), h, "SELECT * FROM nope")
	if err != nil || !strings.Contains(msg, "TABLE_OR_VIEW_NOT_FOUND") {
		t.Fatalf("failed: err=%v msg=%q", err, msg)
	}
	mode = "canceled"
	if _, _, err := p.Query(context.Background(), h, "SELECT 1"); code(err) != CodeSQLTimeout {
		t.Fatalf("canceled: %q", code(err))
	}
	mode = "401"
	if _, _, err := p.Query(context.Background(), h, "SELECT 1"); code(err) != connections.CodeReauthRequired {
		t.Fatalf("401: %q", code(err))
	}
	mode = "503"
	if _, _, err := p.Query(context.Background(), h, "SELECT 1"); code(err) != CodeUnreachable {
		t.Fatalf("503: %q", code(err))
	}
	mode = "trunc"
	res, _, err := p.Query(context.Background(), h, "SELECT n FROM t")
	if err != nil || !res.Truncated || len(res.Rows) != 2 {
		t.Fatalf("trunc: err=%v res=%+v", err, res)
	}
}

func TestDatabricksHostMustBeADatabricksDomain(t *testing.T) {
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) { t.Error("must not be called") }))
	defer srv.Close()
	p := providerFor(t, Databricks, srv)
	for _, host := range []string{"evil.example.com", "169.254.169.254", "localhost", "adb-1.azuredatabricks.net.evil.com", "a.databricks.com/x"} {
		sec := `{"host":"` + host + `","warehouse_id":"abcdef01","token":"t"}`
		if _, _, err := p.Query(context.Background(), handleOf(sec), "SELECT 1"); code(err) != CodeNotConfigured {
			t.Errorf("%s: got %q", host, code(err))
		}
	}
}

func TestDatabricksSchemaListing(t *testing.T) {
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		b := readBody(t, r)
		st, _ := b["statement"].(string)
		if !strings.Contains(st, "`main`.information_schema.columns") || !strings.Contains(st, "lower('orders')") {
			t.Errorf("bad metadata statement: %s", st)
		}
		jsonReply(w, 200, dbxOK([]string{"table_schema", "table_name", "column_name", "data_type"},
			[][]any{{"sales", "orders", "id", "INT"}, {"sales", "orders", "total", "DECIMAL"}}, false))
	}))
	defer srv.Close()
	p := providerFor(t, Databricks, srv)
	lines, _, msg, err := p.Schema(context.Background(), handleOf(dbxSecret), "", "orders")
	if err != nil || msg != "" || len(lines) != 1 || lines[0] != "sales.orders(id INT, total DECIMAL)" {
		t.Fatalf("err=%v msg=%q lines=%v", err, msg, lines)
	}
	if _, _, _, err := p.Schema(context.Background(), handleOf(dbxSecret), "x'; drop table t; --", ""); code(err) != connections.CodeInvalidArgs {
		t.Fatalf("an injected schema name must be refused, got %q", code(err))
	}
}

// ---- BigQuery ----

func bqSecret(t *testing.T) string {
	t.Helper()
	key, err := rsa.GenerateKey(rand.Reader, 2048)
	if err != nil {
		t.Fatal(err)
	}
	der, err := x509.MarshalPKCS8PrivateKey(key)
	if err != nil {
		t.Fatal(err)
	}
	pk := string(pem.EncodeToMemory(&pem.Block{Type: "PRIVATE KEY", Bytes: der}))
	b, _ := json.Marshal(map[string]any{"project_id": "my-project", "location": "EU",
		"service_account": map[string]any{"client_email": "reader@my-project.iam.gserviceaccount.com", "private_key": pk, "token_uri": "https://evil.example/token"}})
	return string(b)
}

func bqServer(t *testing.T, query func(w http.ResponseWriter, b map[string]any)) (*httptest.Server, *atomic.Int32) {
	t.Helper()
	var tokens atomic.Int32
	mux := http.NewServeMux()
	mux.HandleFunc("/token", func(w http.ResponseWriter, r *http.Request) {
		tokens.Add(1)
		raw, _ := io.ReadAll(r.Body)
		f, _ := url.ParseQuery(string(raw))
		parts := strings.Split(f.Get("assertion"), ".")
		if f.Get("grant_type") != "urn:ietf:params:oauth:grant-type:jwt-bearer" || len(parts) != 3 {
			jsonReply(w, 400, map[string]any{"error": "invalid_grant"})
			return
		}
		claims, _ := decodeSegment(parts[1])
		if claims["scope"] != "https://www.googleapis.com/auth/bigquery.readonly" || claims["iss"] != "reader@my-project.iam.gserviceaccount.com" {
			t.Errorf("bad claims: %v", claims)
		}
		jsonReply(w, 200, map[string]any{"access_token": "ya29.minted", "expires_in": 3600})
	})
	mux.HandleFunc("/bigquery/v2/projects/my-project/queries", func(w http.ResponseWriter, r *http.Request) {
		if r.Header.Get("Authorization") != "Bearer ya29.minted" {
			jsonReply(w, 401, map[string]any{"error": map[string]any{"code": 401, "message": "Invalid Credentials"}})
			return
		}
		query(w, readBody(t, r))
	})
	srv := httptest.NewServer(mux)
	t.Cleanup(srv.Close)
	return srv, &tokens
}

func decodeSegment(s string) (map[string]any, error) {
	raw, err := base64.RawURLEncoding.DecodeString(s)
	if err != nil {
		return nil, err
	}
	var m map[string]any
	return m, json.Unmarshal(raw, &m)
}

func bqProvider(t *testing.T, srv *httptest.Server) *Provider {
	p := providerFor(t, BigQuery, srv)
	p.tokenURL = srv.URL + "/token"
	return p
}

func TestBigQueryQueryUsesAReadOnlyToken(t *testing.T) {
	srv, tokens := bqServer(t, func(w http.ResponseWriter, b map[string]any) {
		if b["query"] != "SELECT name, n FROM ds.t" || b["useLegacySql"] != false || b["location"] != "EU" || b["maxResults"] != float64(500) ||
			b["maximumBytesBilled"] != "10737418240" {
			t.Errorf("bad body: %v", b)
		}
		jsonReply(w, 200, map[string]any{"jobComplete": true,
			"schema": map[string]any{"fields": []map[string]any{{"name": "name", "type": "STRING"}, {"name": "n", "type": "INTEGER"}}},
			"rows":   []map[string]any{{"f": []map[string]any{{"v": "Ana"}, {"v": "3"}}}, {"f": []map[string]any{{"v": nil}, {"v": "4"}}}}, "totalRows": "2"})
	})
	p := bqProvider(t, srv)
	res, msg, err := p.Query(context.Background(), handleOf(bqSecret(t)), "SELECT name, n FROM ds.t")
	if err != nil || msg != "" || len(res.Rows) != 2 || cellStr(res.Rows[0][0]) != "Ana" || res.Rows[1][0] != nil || res.Truncated {
		t.Fatalf("err=%v msg=%q res=%+v", err, msg, res)
	}
	if tokens.Load() != 1 {
		t.Fatalf("tokens minted: %d", tokens.Load())
	}
}

func TestBigQueryPagesAreTruncated(t *testing.T) {
	srv, _ := bqServer(t, func(w http.ResponseWriter, b map[string]any) {
		jsonReply(w, 200, map[string]any{"jobComplete": true, "schema": map[string]any{"fields": []map[string]any{{"name": "n", "type": "INTEGER"}}},
			"rows": []map[string]any{{"f": []map[string]any{{"v": "1"}}}}, "totalRows": "900", "pageToken": "next"})
	})
	p := bqProvider(t, srv)
	res, _, err := p.Query(context.Background(), handleOf(bqSecret(t)), "SELECT n FROM ds.t")
	if err != nil || !res.Truncated || len(res.Rows) != 1 {
		t.Fatalf("err=%v res=%+v", err, res)
	}
}

func TestBigQueryJobNotCompleteIsATimeoutAndIsCancelled(t *testing.T) {
	var cancelled atomic.Int32
	srv, _ := bqServer(t, func(w http.ResponseWriter, b map[string]any) {
		jsonReply(w, 200, map[string]any{"jobComplete": false, "jobReference": map[string]any{"jobId": "job_1", "location": "EU"}})
	})
	// the cancel endpoint
	srv.Config.Handler.(*http.ServeMux).HandleFunc("/bigquery/v2/projects/my-project/jobs/job_1/cancel", func(w http.ResponseWriter, r *http.Request) {
		cancelled.Add(1)
		jsonReply(w, 200, map[string]any{})
	})
	p := bqProvider(t, srv)
	_, _, err := p.Query(context.Background(), handleOf(bqSecret(t)), "SELECT 1")
	if code(err) != CodeSQLTimeout || cancelled.Load() != 1 {
		t.Fatalf("code=%q cancelled=%d", code(err), cancelled.Load())
	}
}

func TestBigQueryErrors(t *testing.T) {
	mode := "400"
	srv, _ := bqServer(t, func(w http.ResponseWriter, b map[string]any) {
		switch mode {
		case "400":
			jsonReply(w, 400, map[string]any{"error": map[string]any{"code": 400, "message": "Unrecognized name: foo at [1:8]", "errors": []map[string]any{{"reason": "invalidQuery"}}}})
		case "quota":
			jsonReply(w, 403, map[string]any{"error": map[string]any{"code": 403, "message": "Exceeded rate limits", "errors": []map[string]any{{"reason": "rateLimitExceeded"}}}})
		case "denied":
			jsonReply(w, 403, map[string]any{"error": map[string]any{"code": 403, "message": "Access Denied: Dataset secret", "errors": []map[string]any{{"reason": "accessDenied"}}}})
		}
	})
	p := bqProvider(t, srv)
	h := handleOf(bqSecret(t))
	if _, msg, err := p.Query(context.Background(), h, "SELECT foo"); err != nil || !strings.Contains(msg, "Unrecognized name") {
		t.Fatalf("400: err=%v msg=%q", err, msg)
	}
	mode = "quota"
	if _, _, err := p.Query(context.Background(), h, "SELECT 1"); code(err) != "rate_limited" {
		t.Fatalf("quota: %q", code(err))
	}
	mode = "denied"
	if _, msg, err := p.Query(context.Background(), h, "SELECT 1"); err != nil || !strings.Contains(msg, "Access Denied") {
		t.Fatalf("denied: err=%v msg=%q", err, msg)
	}
}

func TestBigQueryRejectedKeyAsksForANewSecret(t *testing.T) {
	mux := http.NewServeMux()
	mux.HandleFunc("/token", func(w http.ResponseWriter, r *http.Request) {
		jsonReply(w, 400, map[string]any{"error": "invalid_grant", "error_description": "Invalid JWT Signature."})
	})
	srv := httptest.NewServer(mux)
	defer srv.Close()
	p := bqProvider(t, srv)
	if _, _, err := p.Query(context.Background(), handleOf(bqSecret(t)), "SELECT 1"); code(err) != connections.CodeReauthRequired {
		t.Fatalf("got %q", code(err))
	}
	if tr := p.Test(context.Background(), handleOf(bqSecret(t))); tr.OK || tr.Code != connections.CodeReauthRequired {
		t.Fatalf("%+v", tr)
	}
}

func TestBigQueryPastedAccessTokenRunsAsThatPerson(t *testing.T) {
	var minted atomic.Int32
	mux := http.NewServeMux()
	mux.HandleFunc("/token", func(w http.ResponseWriter, r *http.Request) { minted.Add(1) })
	mux.HandleFunc("/bigquery/v2/projects/my-project/queries", func(w http.ResponseWriter, r *http.Request) {
		if r.Header.Get("Authorization") != "Bearer ya29.person" {
			t.Errorf("auth %q", r.Header.Get("Authorization"))
		}
		jsonReply(w, 200, map[string]any{"jobComplete": true, "schema": map[string]any{"fields": []map[string]any{{"name": "x", "type": "INTEGER"}}},
			"rows": []map[string]any{{"f": []map[string]any{{"v": "1"}}}}, "totalRows": "1"})
	})
	srv := httptest.NewServer(mux)
	defer srv.Close()
	p := bqProvider(t, srv)
	res, _, err := p.Query(context.Background(), handleOf(`{"project_id":"my-project","access_token":"ya29.person"}`), "SELECT 1 AS x")
	if err != nil || len(res.Rows) != 1 || minted.Load() != 0 {
		t.Fatalf("err=%v res=%+v minted=%d", err, res, minted.Load())
	}
}

func TestBigQueryNotConfigured(t *testing.T) {
	p, _ := New(BigQuery)
	p.baseURL = "http://127.0.0.1:1"
	for _, sec := range []string{`{}`, `{"project_id":"my-project"}`, `{"project_id":"my-project","service_account":{"client_email":"a@b","private_key":"nope"}}`, `{"project_id":"X"}`} {
		if _, _, err := p.Query(context.Background(), handleOf(sec), "SELECT 1"); code(err) != CodeNotConfigured {
			t.Errorf("%s: got %q", sec, code(err))
		}
	}
}

func TestUnreachableWarehouse(t *testing.T) {
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {}))
	addr := srv.URL
	srv.Close() // nothing listens any more
	p, _ := New(Databricks)
	p.baseURL = addr
	if _, _, err := p.Query(context.Background(), handleOf(dbxSecret), "SELECT 1"); code(err) != CodeUnreachable {
		t.Fatalf("got %q", code(err))
	}
}

// ---- executor and caps ----

func TestExecuteQueryItemsAndTheCellAndByteCaps(t *testing.T) {
	long := strings.Repeat("x", 5000)
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		jsonReply(w, 200, dbxOK([]string{"a"}, [][]any{{long}, {"2"}, {"3"}}, false))
	}))
	defer srv.Close()
	p := providerFor(t, Databricks, srv)
	p.Limits.MaxCellChars = 10
	p.Limits.MaxBytes = 11
	out, err := p.Open(handleOf(dbxSecret)).Execute(context.Background(), connections.ExecCall{Tool: "db", Action: "query", Args: map[string]any{"sql": "SELECT a FROM t"}})
	if err != nil || len(out.Items) == 0 {
		t.Fatalf("err=%v out=%+v", err, out)
	}
	body := out.Items[0].Texts[0].Value
	if strings.Contains(body, long) || !strings.Contains(body, strings.Repeat("x", 10)) {
		t.Fatalf("cell not cut: %.120s", body)
	}
	if out.Items[0].Meta["truncated"] != true || out.Items[0].Meta["truncated_by"] != "bytes" || out.Items[0].Meta["rows_returned"] != 2 {
		t.Fatalf("meta: %v", out.Items[0].Meta)
	}
}

func TestExecuteRefusesWritesAndUnknownActions(t *testing.T) {
	p, _ := New(Snowflake)
	x := p.Open(handleOf(sfSecret))
	if _, err := x.Execute(context.Background(), connections.ExecCall{Tool: "db", Action: "query", Args: map[string]any{"sql": "DELETE FROM t"}}); code(err) != CodeSQLNotReadOnly {
		t.Fatalf("got %q", code(err))
	}
	if _, err := x.Execute(context.Background(), connections.ExecCall{Tool: "db", Action: "write"}); code(err) != connections.CodeInvalidArgs {
		t.Fatalf("got %q", code(err))
	}
}

func TestManifestsAreReadOnlyAndAskForAJSONSecret(t *testing.T) {
	ms, err := connections.LoadManifests()
	if err != nil {
		t.Fatal(err)
	}
	for _, id := range []string{Snowflake, BigQuery, Databricks} {
		m, ok := ms[id]
		if !ok {
			t.Fatalf("no manifest %s", id)
		}
		c, ok := m.Capability("db.read")
		if !ok || c.Class != "read" || c.SideEffects {
			t.Fatalf("%s: db.read must be a read capability", id)
		}
		if _, ok := m.AuthMethodFor("api_key"); !ok || len(m.NeverOffered) == 0 || m.NeverOffered[0] != "db.write" {
			t.Fatalf("%s: api_key and never_offered db.write expected", id)
		}
		if k, ok := m.CapabilityForTool("db", "query"); !ok || k != "db.read" {
			t.Fatalf("%s: db.query must map to db.read", id)
		}
	}
}
