// Package holdingtest is the contract every holding.Store must honour (memory and Postgres).
package holdingtest

import (
	"context"
	"encoding/json"
	"errors"
	"testing"
	"time"

	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/holding"
)

// Run checks a store. users are the ids of three existing users, orgs of three existing organizations (the Postgres store needs
// them to exist).
func Run(t *testing.T, st holding.Store, users, orgs [3]string) {
	t.Helper()
	ctx := context.Background()
	now := time.Now().UTC().Truncate(time.Microsecond)
	h := holding.Holding{ID: "hld_1", Name: "Grupo Norte", CreatedBy: users[0], CreatedAt: now}
	if err := st.CreateHolding(ctx, h, users[0]); err != nil {
		t.Fatal(err)
	}
	got, err := st.GetHolding(ctx, "hld_1")
	if err != nil || got.Name != "Grupo Norte" || !got.CreatedAt.Equal(now) {
		t.Fatalf("holding = %+v %v", got, err)
	}
	if _, err := st.GetHolding(ctx, "nope"); !errors.Is(err, domain.ErrNotFound) {
		t.Fatalf("missing holding = %v", err)
	}
	if ok, _ := st.IsDirector(ctx, "hld_1", users[0]); !ok {
		t.Fatal("the creator is a director")
	}
	if ok, _ := st.IsDirector(ctx, "hld_1", users[1]); ok {
		t.Fatal("someone else is a director")
	}
	if err := st.AddDirector(ctx, "hld_1", users[1], users[0], now); err != nil {
		t.Fatal(err)
	}
	if err := st.AddDirector(ctx, "hld_1", users[1], users[0], now); err != nil { // idempotent
		t.Fatal(err)
	}
	if ds, _ := st.Directors(ctx, "hld_1"); len(ds) != 2 {
		t.Fatalf("directors = %v", ds)
	}
	if hs, _ := st.HoldingsOfDirector(ctx, users[1]); len(hs) != 1 || hs[0].ID != "hld_1" {
		t.Fatalf("holdings of the director = %+v", hs)
	}
	if err := st.RemoveDirector(ctx, "hld_1", users[1]); err != nil {
		t.Fatal(err)
	}
	if err := st.RemoveDirector(ctx, "hld_1", users[0]); !errors.Is(err, domain.ErrConflict) {
		t.Fatalf("the last director must stay: %v", err)
	}

	// companies: one holding each
	if err := st.AddCompany(ctx, "hld_1", orgs[0], users[0], now); err != nil {
		t.Fatal(err)
	}
	if id, ok, _ := st.HoldingOfOrg(ctx, orgs[0]); !ok || id != "hld_1" {
		t.Fatalf("holding of org = %q %v", id, ok)
	}
	if _, ok, _ := st.HoldingOfOrg(ctx, orgs[1]); ok {
		t.Fatal("an org outside any holding has one")
	}
	h2 := holding.Holding{ID: "hld_2", Name: "Otro", CreatedBy: users[2], CreatedAt: now}
	if err := st.CreateHolding(ctx, h2, users[2]); err != nil {
		t.Fatal(err)
	}
	if err := st.AddCompany(ctx, "hld_2", orgs[0], users[2], now); !errors.Is(err, holding.ErrAlreadyInHolding) {
		t.Fatalf("a company in two holdings: %v", err)
	}
	if cs, _ := st.Companies(ctx, "hld_2"); len(cs) != 0 {
		t.Fatalf("holding 2 sees the companies of holding 1: %+v", cs)
	}
	if err := st.RemoveCompany(ctx, "hld_2", orgs[0]); !errors.Is(err, domain.ErrNotFound) {
		t.Fatalf("removing a company from the wrong holding: %v", err)
	}

	// codes: single use, expiring
	if err := st.PutCode(ctx, "h-1", "hld_1", users[0], now.Add(time.Hour), now); err != nil {
		t.Fatal(err)
	}
	if id, err := st.RedeemCode(ctx, "h-1", orgs[1], now); err != nil || id != "hld_1" {
		t.Fatalf("redeem = %q %v", id, err)
	}
	if _, err := st.RedeemCode(ctx, "h-1", orgs[2], now); !errors.Is(err, holding.ErrBadCode) {
		t.Fatalf("a code works twice: %v", err)
	}
	st.PutCode(ctx, "h-2", "hld_1", users[0], now.Add(time.Hour), now)
	if _, err := st.RedeemCode(ctx, "h-2", orgs[2], now.Add(2*time.Hour)); !errors.Is(err, holding.ErrBadCode) {
		t.Fatalf("an expired code works: %v", err)
	}
	if _, err := st.RedeemCode(ctx, "nope", orgs[2], now); !errors.Is(err, holding.ErrBadCode) {
		t.Fatalf("an unknown code works: %v", err)
	}

	// templates and policy
	body := json.RawMessage(`{"name":"x"}`)
	if err := st.PutTemplate(ctx, holding.Template{ID: "hlt_1", HoldingID: "hld_1", Name: "Cuentas por pagar", Body: body, CreatedBy: users[0], CreatedAt: now}); err != nil {
		t.Fatal(err)
	}
	if ts, _ := st.ListTemplates(ctx, "hld_1", false); len(ts) != 1 || len(ts[0].Body) != 0 {
		t.Fatalf("templates without body = %+v", ts)
	}
	if ts, _ := st.ListTemplates(ctx, "hld_1", true); len(ts) != 1 || string(ts[0].Body) != `{"name": "x"}` && string(ts[0].Body) != `{"name":"x"}` {
		t.Fatalf("templates with body = %+v", ts)
	}
	if ts, _ := st.ListTemplates(ctx, "hld_2", true); len(ts) != 0 {
		t.Fatalf("holding 2 sees holding 1's templates: %+v", ts)
	}
	if err := st.RetireTemplate(ctx, "hld_2", "hlt_1", now); !errors.Is(err, domain.ErrNotFound) {
		t.Fatalf("retiring another holding's template: %v", err)
	}
	if err := st.RetireTemplate(ctx, "hld_1", "hlt_1", now); err != nil {
		t.Fatal(err)
	}
	if g, _ := st.GetTemplate(ctx, "hlt_1"); g.RetiredAt == nil || g.HoldingID != "hld_1" {
		t.Fatalf("retired = %+v", g)
	}
	if p, _ := st.GetPolicy(ctx, "hld_1"); p.ZeroRetention || len(p.DataRegions) != 0 {
		t.Fatalf("default policy = %+v", p)
	}
	if err := st.PutPolicy(ctx, "hld_1", holding.Policy{ZeroRetention: true, DataRegions: []string{"eu"}, UpdatedBy: users[0], UpdatedAt: &now}); err != nil {
		t.Fatal(err)
	}
	if p, _ := st.GetPolicy(ctx, "hld_1"); !p.ZeroRetention || len(p.DataRegions) != 1 || p.DataRegions[0] != "eu" || p.UpdatedBy != users[0] {
		t.Fatalf("policy = %+v", p)
	}
	if p, _ := st.GetPolicy(ctx, "hld_2"); p.ZeroRetention {
		t.Fatal("holding 2 inherited holding 1's policy")
	}

	// leaving frees the company
	if err := st.RemoveCompany(ctx, "hld_1", orgs[0]); err != nil {
		t.Fatal(err)
	}
	if _, ok, _ := st.HoldingOfOrg(ctx, orgs[0]); ok {
		t.Fatal("the company is still in the holding")
	}
	if err := st.AddCompany(ctx, "hld_2", orgs[0], users[2], now); err != nil {
		t.Fatalf("a company that left can join another holding: %v", err)
	}
}
