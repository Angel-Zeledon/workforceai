package gateway

import (
	"testing"

	"aiworkforce/backend/internal/connections"
)

// The company database and the cloud warehouses share db.schema/db.query: a grant on any of them serves the call,
// whichever provider the lookup found first (bigquery sorts before database). Nothing else joins the family.
func TestReadOnlySQLSourcesShareTheirTools(t *testing.T) {
	sql := []string{connections.DatabaseProvider, connections.SnowflakeProvider, connections.BigQueryProvider, connections.DatabricksProvider}
	for _, a := range sql {
		for _, b := range sql {
			if !sameToolFamily(a, b) {
				t.Errorf("%s should serve a call looked up on %s", a, b)
			}
		}
	}
	for _, other := range []string{connections.MCPProvider, connections.SourceProvider, "slack", "google_drive"} {
		if sameToolFamily(other, connections.DatabaseProvider) || sameToolFamily(connections.BigQueryProvider, other) {
			t.Errorf("%s must not join the read-only SQL family", other)
		}
	}
}
