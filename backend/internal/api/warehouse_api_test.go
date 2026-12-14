package api_test

import (
	"encoding/json"
	"strings"
	"testing"

	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/connections"
	"aiworkforce/backend/internal/connections/warehouse"
)

func warehouseEnv(t *testing.T, withAuth bool) *connEnv {
	t.Helper()
	e := newConnEnv(t, withAuth, true)
	for _, k := range []string{warehouse.Snowflake, warehouse.BigQuery, warehouse.Databricks} {
		p, err := warehouse.New(k)
		if err != nil {
			t.Fatal(err)
		}
		e.conns.Providers[k] = p
	}
	return e
}

// The admin screens of a cloud warehouse use the same routes and the same rights as the database source: test, tables
// with columns and one test query by hand, for each of the three providers.
func TestWarehouseAdminTestSchemaAndQuery(t *testing.T) {
	for _, k := range []string{"snowflake", "bigquery", "databricks"} {
		t.Run(k, func(t *testing.T) {
			e := warehouseEnv(t, false)
			resp, raw := e.do("POST", "/api/v1/connections", "", map[string]any{"provider": k, "kind": "api_key", "label": "Almacen",
				"mode": "simulated", "capabilities": []string{"db.read"}}, nil)
			if resp.StatusCode != 201 {
				t.Fatalf("create = %d %s", resp.StatusCode, raw)
			}
			var c struct {
				ID string `json:"id"`
			}
			_ = json.Unmarshal(raw, &c)
			resp, raw = e.do("POST", "/api/v1/connections/"+c.ID+"/test", "", nil, nil)
			if resp.StatusCode != 200 || !strings.Contains(string(raw), `"ok":true`) {
				t.Fatalf("test = %d %s", resp.StatusCode, raw)
			}
			resp, raw = e.do("GET", "/api/v1/connections/"+c.ID+"/database/schema", "", nil, nil)
			var sc connections.DBSchema
			_ = json.Unmarshal(raw, &sc)
			if resp.StatusCode != 200 || len(sc.Tables) != 2 || sc.Tables[0].Name != "customers" || len(sc.Tables[0].Columns) != 3 {
				t.Fatalf("schema = %d %s", resp.StatusCode, raw)
			}
			resp, raw = e.do("POST", "/api/v1/connections/"+c.ID+"/database/query", "", map[string]any{"sql": "SELECT * FROM customers"}, nil)
			if resp.StatusCode != 200 || !strings.Contains(string(raw), `"row_count":3`) {
				t.Fatalf("query = %d %s", resp.StatusCode, raw)
			}
			// the read-only filter runs before anything leaves the server
			resp, raw = e.do("POST", "/api/v1/connections/"+c.ID+"/database/query", "", map[string]any{"sql": "DROP TABLE customers"}, nil)
			if resp.StatusCode != 422 || !strings.Contains(string(raw), "sql_not_read_only") {
				t.Fatalf("write = %d %s", resp.StatusCode, raw)
			}
		})
	}
}

// A live connection whose JSON is incomplete answers the stable wh_not_configured code (never the secret), and the
// routes need the connection-management permission: a member gets 403, like on the database source.
func TestWarehouseAdminCodesAndPermissions(t *testing.T) {
	e := warehouseEnv(t, true)
	owner := e.register("owner-wh@example.com", "O")
	member := e.member(owner, "member-wh@example.com", auth.RoleMember)
	const secret = `{"account":"acme-prod","token_type":"keypair","user":"SVC","private_key":"not-a-key"}`
	resp, raw := e.do("POST", "/api/v1/connections", owner.AccessToken, map[string]any{"provider": "snowflake", "kind": "api_key", "label": "Snow",
		"capabilities": []string{"db.read"}, "secret": secret}, nil)
	if resp.StatusCode != 201 {
		t.Fatalf("create = %d %s", resp.StatusCode, raw)
	}
	var c struct {
		ID string `json:"id"`
	}
	_ = json.Unmarshal(raw, &c)
	for _, req := range []struct{ method, path string }{
		{"GET", "/database/schema"}, {"POST", "/database/query"},
	} {
		resp, raw = e.do(req.method, "/api/v1/connections/"+c.ID+req.path, owner.AccessToken, map[string]any{"sql": "SELECT 1"}, nil)
		if resp.StatusCode != 422 || !strings.Contains(string(raw), "wh_not_configured") || strings.Contains(string(raw), "not-a-key") {
			t.Fatalf("%s = %d %s", req.path, resp.StatusCode, raw)
		}
		resp, _ = e.do(req.method, "/api/v1/connections/"+c.ID+req.path, member, map[string]any{"sql": "SELECT 1"}, nil)
		if resp.StatusCode != 403 {
			t.Fatalf("member on %s = %d", req.path, resp.StatusCode)
		}
	}
	resp, raw = e.do("POST", "/api/v1/connections/"+c.ID+"/test", owner.AccessToken, nil, nil)
	if resp.StatusCode != 200 || !strings.Contains(string(raw), "wh_not_configured") {
		t.Fatalf("test = %d %s", resp.StatusCode, raw)
	}
	if strings.Contains(e.logs.String(), "not-a-key") {
		t.Fatal("the key reached the logs")
	}
}
