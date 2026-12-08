package application_test

import (
	"context"
	"io"
	"log/slog"
	"testing"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/infrastructure/memory"
	"aiworkforce/backend/internal/roles"
)

// Every way of hiring from a template tells the on-hire hook (the ficha is opened there): the template path and the
// team path. Without the hook nothing changes.
func TestEveryHirePathOpensTheFicha(t *testing.T) {
	cfg := application.DefaultConfig()
	store := memory.New()
	ctx := application.WithOrg(context.Background(), cfg.OrgID)
	if err := store.Seed(ctx, domain.SeedOrg(cfg.BudgetUSD), roles.SeedAgentsFor([]string{"assistant"}, "es")); err != nil {
		t.Fatal(err)
	}
	log := slog.New(slog.NewTextHandler(io.Discard, nil))
	rec := &application.Recorder{OrgID: cfg.OrgID, Store: store, Pub: &capture{}, Log: log}
	appr := application.NewApprovals(cfg, store, rec)
	orch := application.NewOrchestrator(ctx, cfg, store, &fakeRuntime{}, memory.NewLocker(), rec, appr, &application.Queries{Store: store, Cfg: cfg}, log)
	if _, err := orch.HireForRole(ctx, "legal", "es"); err != nil { // no hook: fine
		t.Fatal(err)
	}
	var opened []string
	orch.SetOnHire(func(_ context.Context, a domain.Agent) { opened = append(opened, a.ID) })
	a, err := orch.HireFromTemplate(ctx, application.HireInput{TemplateID: "accounting", Locale: "es"})
	if err != nil {
		t.Fatal(err)
	}
	b, err := orch.HireForRole(ctx, "legal", "es")
	if err != nil {
		t.Fatal(err)
	}
	if len(opened) != 2 || opened[0] != a.ID || opened[1] != b.ID {
		t.Fatalf("opened = %v", opened)
	}
}
