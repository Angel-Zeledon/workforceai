// Package biztest builds a small corporate (departments, people, leaders) for the tests of the services over bizrec.
package biztest

import (
	"context"
	"testing"
	"time"

	"aiworkforce/backend/internal/bizrec"
	"aiworkforce/backend/internal/offices"
)

// Org is the organization of the tests.
const Org = "org-biz"

// The people.
var (
	Owner  = bizrec.Actor{ID: "u-owner", Admin: true} // administrator, member of nothing
	MkLead = bizrec.Actor{ID: "u-mklead"}             // leads Marketing (private)
	MkMem  = bizrec.Actor{ID: "u-mkmem"}              // member of Marketing
	LgLead = bizrec.Actor{ID: "u-lglead"}             // leads Legal (private)
	FinMem = bizrec.Actor{ID: "u-fin"}                // member of Finanzas (open)
	Dir    = bizrec.Actor{ID: "u-dir"}                // a director: in no department
)

// The departments.
const (
	Marketing = "d-mk"
	Legal     = "d-lg"
	Finance   = "d-fin"
)

// Core returns a Core over a memory store with the departments above and a clock the test moves.
func Core(t *testing.T, now *time.Time) bizrec.Core {
	t.Helper()
	ctx := context.Background()
	depts := []offices.Dept{{ID: Marketing, Name: "Marketing", HeadUser: "u-mklead"}, {ID: Legal, Name: "Legal", HeadUser: "u-lglead"}, {ID: Finance, Name: "Finanzas"}}
	place := map[string]string{"u-mklead": Marketing, "u-mkmem": Marketing, "u-lglead": Legal, "u-fin": Finance}
	people := []offices.Person{{UserID: "u-owner", Name: "Dueña", Admin: true}, {UserID: "u-mklead", Name: "Marta"}, {UserID: "u-mkmem", Name: "Mario"},
		{UserID: "u-lglead", Name: "Lucía"}, {UserID: "u-fin", Name: "Fer"}, {UserID: "u-dir", Name: "Director"}}
	off := offices.New(offices.Config{Store: offices.NewMemStore(), TTL: 1,
		Departments: func(context.Context, string) ([]offices.Dept, error) { return depts, nil },
		Placements:  func(context.Context, string) (map[string]string, error) { return place, nil },
		AgentDepts:  func(context.Context, string) (map[string]string, error) { return map[string]string{}, nil },
		People:      func(context.Context, string) ([]offices.Person, error) { return people, nil },
		Agents:      func(context.Context, string) ([]offices.AgentRef, error) { return nil, nil }})
	for d, vis := range map[string]string{Marketing: offices.Private, Legal: offices.Private, Finance: offices.Open} {
		if _, err := off.Enable(ctx, Org, offices.Viewer{UserID: "u-owner", Admin: true}, d, vis); err != nil {
			t.Fatal(err)
		}
	}
	clock := func() time.Time { return *now }
	return bizrec.Core{Store: bizrec.NewMemStore(), Guard: bizrec.Guard{Offices: off.Model, Now: clock}, Now: clock}
}
