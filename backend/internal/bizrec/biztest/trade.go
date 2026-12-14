package biztest

import (
	"context"
	"testing"
	"time"

	"aiworkforce/backend/internal/bizrec"
	"aiworkforce/backend/internal/offices"
)

// Trade is a set of departments for the tests of the trades (treasury, compliance, quality): its offices and who is where.
type Trade struct {
	Depts  []offices.Dept
	Place  map[string]string // user -> department
	People []offices.Person
}

// CoreFor returns a Core over a memory store for an arbitrary set of departments. Every department is private.
func CoreFor(t *testing.T, now *time.Time, tr Trade) bizrec.Core {
	t.Helper()
	ctx := context.Background()
	off := offices.New(offices.Config{Store: offices.NewMemStore(), TTL: 1,
		Departments: func(context.Context, string) ([]offices.Dept, error) { return tr.Depts, nil },
		Placements:  func(context.Context, string) (map[string]string, error) { return tr.Place, nil },
		AgentDepts:  func(context.Context, string) (map[string]string, error) { return map[string]string{}, nil },
		People:      func(context.Context, string) ([]offices.Person, error) { return tr.People, nil },
		Agents:      func(context.Context, string) ([]offices.AgentRef, error) { return nil, nil }})
	for _, d := range tr.Depts {
		if _, err := off.Enable(ctx, Org, offices.Viewer{UserID: "u-owner", Admin: true}, d.ID, offices.Private); err != nil {
			t.Fatal(err)
		}
	}
	clock := func() time.Time { return *now }
	return bizrec.Core{Store: bizrec.NewMemStore(), Guard: bizrec.Guard{Offices: off.Model, Now: clock}, Now: clock}
}
