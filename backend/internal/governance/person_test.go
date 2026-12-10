package governance

import (
	"context"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
	"time"
)

// E0: by=person exists, and a person who may not see everybody's costs keeps only their own row.
func TestUsageByPersonOnlyMine(t *testing.T) {
	if !ValidDimension(ByPerson) {
		t.Fatal("person must be a dimension")
	}
	rep := UsageReport{By: ByPerson, Rows: []UsageRow{
		{Key: "ana", Label: "Ana", Calls: 3, CostUSD: 0.30},
		{Key: "luis", Label: "Luis", Calls: 1, CostUSD: 0.10},
		{Key: "", Label: "", Calls: 5, CostUSD: 1},
	}}
	rep.Finish()
	rep.OnlyPerson("luis")
	if len(rep.Rows) != 1 || rep.Rows[0].Key != "luis" || rep.Total.CostUSD != 0.10 || rep.Total.Calls != 1 {
		t.Fatalf("only luis = %+v total %+v", rep.Rows, rep.Total)
	}
	rep.OnlyPerson("") // no identity: nothing, never the unattributed row
	if len(rep.Rows) != 0 || rep.Total.CostUSD != 0 {
		t.Fatalf("nobody = %+v", rep.Rows)
	}
}

type personRows struct{}

func (personRows) Usage(_ context.Context, _, _ string, _, _ time.Time) ([]UsageRow, error) {
	return []UsageRow{{Key: "ana", Label: "Ana", Calls: 3, CostUSD: 0.30}, {Key: "luis", Label: "Luis", Calls: 1, CostUSD: 0.10}}, nil
}

// Usage by name is a named listing: even somebody who sees every cost gets only their own row until the company
// records the legal basis for it (the switch of /settings/usage-detail), and the csv takes the same road.
func TestUsageByPersonNeedsTheLegalBasis(t *testing.T) {
	detail := false
	h := &Handler{Reports: personRows{}, Env: Env{
		Org:           func(*http.Request) string { return "o" },
		SeesAllPeople: func(*http.Request) bool { return true },
		PersonDetail:  func(*http.Request) bool { return detail },
		Person:        func(*http.Request) string { return "luis" },
		Actor:         func(*http.Request) string { return "x" },
		Audit:         func(context.Context, string, string, string, string, string, map[string]any) {},
	}}
	get := func(path string) *httptest.ResponseRecorder {
		t.Helper()
		w := httptest.NewRecorder()
		h.usageReport(w, httptest.NewRequest("GET", path, nil))
		if w.Code != 200 {
			t.Fatalf("%s = %d %s", path, w.Code, w.Body.String())
		}
		return w
	}
	rows := func(path string) []UsageRow {
		var rep UsageReport
		if err := json.Unmarshal(get(path).Body.Bytes(), &rep); err != nil {
			t.Fatal(err)
		}
		return rep.Rows
	}
	if got := rows("/reports/usage?by=person"); len(got) != 1 || got[0].Key != "luis" {
		t.Fatalf("without the legal basis only the own row: %+v", got)
	}
	if csv := get("/reports/usage?by=person&format=csv").Body.String(); strings.Contains(csv, "Ana") {
		t.Fatalf("the csv names people without the legal basis: %s", csv)
	}
	if got := rows("/reports/usage?by=agent"); len(got) != 2 {
		t.Fatalf("the other dimensions are not named listings: %+v", got)
	}
	detail = true
	if got := rows("/reports/usage?by=person"); len(got) != 2 {
		t.Fatalf("with the legal basis the people are listed: %+v", got)
	}
	if csv := get("/reports/usage?by=person&format=csv").Body.String(); !strings.Contains(csv, "Ana") {
		t.Fatalf("the csv must list the people with the legal basis: %s", csv)
	}
}
