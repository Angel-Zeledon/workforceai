package warehouse

import (
	"context"
	"crypto/rand"
	"crypto/rsa"
	"crypto/sha256"
	"crypto/x509"
	"encoding/base64"
	"encoding/json"
	"encoding/pem"
	"net/http"
	"net/http/httptest"
	"regexp"
	"strings"
	"testing"

	"aiworkforce/backend/internal/connections"
)

// The manifests' secret patterns must compile with Go's regexp (RE2 caps a repeat at 1000: a pattern over that
// panicked when a live connection was created) and accept what the admin form builds.
func TestManifestSecretPatternsCompileAndAcceptTheFormJSON(t *testing.T) {
	ms, err := connections.LoadManifests()
	if err != nil {
		t.Fatal(err)
	}
	forms := map[string]string{
		Snowflake:  `{"account":"acme-prod","token_type":"keypair","user":"SVC","private_key":"-----BEGIN PRIVATE KEY-----\nAAAA\n-----END PRIVATE KEY-----\n"}`,
		BigQuery:   `{"project_id":"my-project","service_account":{"client_email":"a@b.iam.gserviceaccount.com","private_key":"` + strings.Repeat("A", 3000) + `"}}`,
		Databricks: dbxSecret,
	}
	for kind, secret := range forms {
		am, ok := ms[kind].AuthMethodFor("api_key")
		if !ok || am.SecretRegex == "" {
			t.Fatalf("%s: no api_key pattern", kind)
		}
		re, err := regexp.Compile(am.SecretRegex)
		if err != nil {
			t.Fatalf("%s: pattern does not compile: %v", kind, err)
		}
		if !re.MatchString(secret) || re.MatchString("not json") {
			t.Fatalf("%s: pattern accepts/rejects the wrong things", kind)
		}
	}
}

func TestStructTablesGroupsColumnsAndListsDatasets(t *testing.T) {
	res := result{Rows: [][]*string{
		{str("sales"), str("orders"), str("id"), str("INT")},
		{str("sales"), str("orders"), str("total"), str("DECIMAL")},
		{str("sales"), str("customers"), str("name"), str("TEXT")},
		{str("raw"), str(""), str(""), str("")},
	}}
	sc := structTables(res)
	if len(sc.Tables) != 3 || sc.Tables[0].Name != "orders" || len(sc.Tables[0].Columns) != 2 || sc.Tables[0].Columns[1].Type != "DECIMAL" {
		t.Fatalf("%+v", sc)
	}
	if sc.Tables[2].Kind != "schema" || sc.Tables[2].Schema != "raw" || len(sc.Tables[2].Columns) != 0 {
		t.Fatalf("dataset row: %+v", sc.Tables[2])
	}
	if sc.Tables[0].RowsEstimate != -1 {
		t.Fatalf("rows estimate must be unknown: %d", sc.Tables[0].RowsEstimate)
	}
}

func TestExploreSchemaAndQueryOnDatabricks(t *testing.T) {
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		b := readBody(t, r)
		st, _ := b["statement"].(string)
		switch {
		case strings.Contains(st, "information_schema.columns"):
			jsonReply(w, 200, dbxOK([]string{"table_schema", "table_name", "column_name", "data_type"},
				[][]any{{"sales", "orders", "id", "INT"}, {"sales", "orders", "total", "DECIMAL"}}, false))
		case strings.Contains(st, "nope"):
			jsonReply(w, 200, map[string]any{"status": map[string]any{"state": "FAILED", "error": map[string]any{"message": "[TABLE_OR_VIEW_NOT_FOUND] nope"}}})
		default:
			jsonReply(w, 200, dbxOK([]string{"id", "total"}, [][]any{{"1", "9.5"}, {"2", nil}}, false))
		}
	}))
	defer srv.Close()
	p := providerFor(t, Databricks, srv)
	sc, err := p.ExploreSchema(context.Background(), handleOf(dbxSecret), connections.SchemaFilter{})
	if err != nil || len(sc.Tables) != 1 || sc.Tables[0].Schema != "sales" || len(sc.Tables[0].Columns) != 2 {
		t.Fatalf("err=%v schema=%+v", err, sc)
	}
	res, err := p.ExploreQuery(context.Background(), handleOf(dbxSecret), "SELECT id, total FROM orders")
	if err != nil || res.Error != nil || res.RowCount != 2 || res.Columns[1].Name != "total" || res.Rows[1][1] != nil {
		t.Fatalf("err=%v res=%+v", err, res)
	}
	// a statement the warehouse refuses is a result with a reason, not a failed call
	res, err = p.ExploreQuery(context.Background(), handleOf(dbxSecret), "SELECT * FROM nope")
	if err != nil || res.Error == nil || res.Error.SQLState != CodeQueryFailed || !strings.Contains(res.Error.Message, "nope") {
		t.Fatalf("err=%v res=%+v", err, res)
	}
	// the same read-only rules as the agents
	if _, err := p.ExploreQuery(context.Background(), handleOf(dbxSecret), "DROP TABLE orders"); code(err) != CodeSQLNotReadOnly {
		t.Fatalf("a write must be refused, got %q", code(err))
	}
	if _, err := p.ExploreSchema(context.Background(), handleOf(dbxSecret), connections.SchemaFilter{Schema: "x'; drop table t; --"}); code(err) != connections.CodeInvalidArgs {
		t.Fatalf("an injected name must be refused, got %q", code(err))
	}
}

func TestBigQueryDefaultDatasetFeedsTheExplorerAndTheQuery(t *testing.T) {
	var seen []map[string]any
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if strings.HasSuffix(r.URL.Path, "/queries") {
			seen = append(seen, readBody(t, r))
			jsonReply(w, 200, map[string]any{"jobComplete": true, "schema": map[string]any{"fields": []map[string]any{
				{"name": "table_schema", "type": "STRING"}, {"name": "table_name", "type": "STRING"}, {"name": "column_name", "type": "STRING"}, {"name": "data_type", "type": "STRING"}}},
				"rows": []map[string]any{{"f": []map[string]any{{"v": "ds"}, {"v": "t"}, {"v": "n"}, {"v": "INT64"}}}}, "totalRows": "1"})
			return
		}
		jsonReply(w, 200, map[string]any{"access_token": "tok"})
	}))
	defer srv.Close()
	p := providerFor(t, BigQuery, srv)
	p.tokenURL = srv.URL + "/token"
	secret := strings.Replace(bqSecret(t), `"location":"EU"`, `"location":"EU","dataset":"ds"`, 1)
	sc, err := p.ExploreSchema(context.Background(), handleOf(secret), connections.SchemaFilter{})
	if err != nil || len(sc.Tables) != 1 || sc.Tables[0].Name != "t" {
		t.Fatalf("err=%v schema=%+v", err, sc)
	}
	if st, _ := seen[0]["query"].(string); !strings.Contains(st, "`my-project.ds`.INFORMATION_SCHEMA.COLUMNS") {
		t.Fatalf("the explorer must start in the default dataset: %v", seen[0]["query"])
	}
	dd, _ := seen[0]["defaultDataset"].(map[string]any)
	if dd["datasetId"] != "ds" || dd["projectId"] != "my-project" {
		t.Fatalf("defaultDataset: %v", seen[0])
	}
	if _, err := p.ExploreSchema(context.Background(), handleOf(strings.Replace(secret, `"dataset":"ds"`, `"dataset":"a b;"`, 1)), connections.SchemaFilter{}); code(err) != CodeNotConfigured {
		t.Fatalf("a bad dataset name must be refused, got %q", code(err))
	}
}

func TestSnowflakeKeyPairSignsAJWTWithTheRightClaims(t *testing.T) {
	key, err := rsa.GenerateKey(rand.Reader, 2048)
	if err != nil {
		t.Fatal(err)
	}
	der, _ := x509.MarshalPKCS8PrivateKey(key)
	pk := string(pem.EncodeToMemory(&pem.Block{Type: "PRIVATE KEY", Bytes: der}))
	secret, _ := json.Marshal(map[string]any{"account": "xy12345.eu-west-1", "token_type": "keypair", "user": "svc_reader", "private_key": pk, "role": "READER"})
	var auth, ttype string
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		auth, ttype = r.Header.Get("Authorization"), r.Header.Get("X-Snowflake-Authorization-Token-Type")
		jsonReply(w, 200, map[string]any{"code": "090001", "statementHandle": "h", "resultSetMetaData": map[string]any{"numRows": 1,
			"rowType": []map[string]any{{"name": "1", "type": "fixed"}}}, "data": [][]any{{"1"}}})
	}))
	defer srv.Close()
	p := providerFor(t, Snowflake, srv)
	if _, _, err := p.Query(context.Background(), handleOf(string(secret)), "SELECT 1"); err != nil {
		t.Fatal(err)
	}
	if ttype != "KEYPAIR_JWT" || !strings.HasPrefix(auth, "Bearer ") {
		t.Fatalf("headers: %q %q", auth, ttype)
	}
	parts := strings.Split(strings.TrimPrefix(auth, "Bearer "), ".")
	if len(parts) != 3 {
		t.Fatalf("not a JWT: %q", auth)
	}
	raw, _ := base64.RawURLEncoding.DecodeString(parts[1])
	var claims map[string]any
	_ = json.Unmarshal(raw, &claims)
	pub, _ := x509.MarshalPKIXPublicKey(&key.PublicKey)
	fp := sha256.Sum256(pub)
	want := "XY12345.SVC_READER"
	if claims["sub"] != want || claims["iss"] != want+".SHA256:"+base64.StdEncoding.EncodeToString(fp[:]) {
		t.Fatalf("claims: %v", claims)
	}
	if strings.Contains(string(raw), "PRIVATE") {
		t.Fatal("the private key must never travel")
	}
	// without a usable key the connection says it is not configured instead of sending anything
	for _, bad := range []string{`{"account":"acme","token_type":"keypair","user":"U","private_key":"nope"}`, `{"account":"acme","token_type":"keypair","private_key":"` + strings.ReplaceAll(pk, "\n", `\n`) + `"}`} {
		if _, _, err := p.Query(context.Background(), handleOf(bad), "SELECT 1"); code(err) != CodeNotConfigured {
			t.Fatalf("got %q for %s", code(err), bad[:40])
		}
	}
}
