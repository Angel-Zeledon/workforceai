package application_test

import (
	"context"
	"io"
	"log/slog"
	"testing"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/infrastructure/memory"
	"aiworkforce/backend/internal/intake"
	"aiworkforce/backend/internal/roles"
)

// A hire from a template opens its ficha pre-filled: with no outside actions it is low risk and works at once (and the
// leader has a registration to look at); when its connections can send it waits for approval and works only in test.
func TestHireFromTemplateRegistersOrWaits(t *testing.T) {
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

	sends := map[string]bool{} // agents whose connections can send mail outside
	svc := intake.New(intake.Config{Store: intake.NewMemStore(), OrgID: cfg.OrgID, Derive: func(_ context.Context, _, id string) (intake.Derived, error) {
		if sends[id] {
			return intake.Derived{Actions: []string{intake.ActionSend}}, nil
		}
		return intake.Derived{}, nil
	}})
	orch.SetOnHire(func(c context.Context, a domain.Agent) {
		if err := svc.OpenFor(c, cfg.OrgID, a, "ana", false); err != nil {
			t.Error(err)
		}
	})

	low, err := orch.HireFromTemplate(ctx, application.HireInput{TemplateID: "accounting", Locale: "es"})
	if err != nil {
		t.Fatal(err)
	}
	v, _ := svc.Get(ctx, cfg.OrgID, low.ID)
	if !v.Exists || v.Held || v.Level != intake.RiskLow || !v.Registered || v.Purpose == "" {
		t.Fatalf("low-risk hire must work at once and be registered: %+v", v)
	}

	sendsMail := domain.Agent{ID: "mailer", Role: "legal", Description: "Envía los contratos revisados a las contrapartes"}
	sends[sendsMail.ID] = true
	if err := svc.OpenFor(ctx, cfg.OrgID, sendsMail, "ana", false); err != nil {
		t.Fatal(err)
	}
	if h, _ := svc.Held(ctx, cfg.OrgID, sendsMail.ID); !h {
		t.Fatal("a medium-risk hire must wait for approval")
	}
	if _, err := svc.Decide(ctx, cfg.OrgID, sendsMail.ID, "ana", true, ""); err == nil {
		t.Fatal("the hirer approved their own agent")
	}
	if _, err := svc.Decide(ctx, cfg.OrgID, sendsMail.ID, "luis", true, ""); err != nil {
		t.Fatal(err)
	}
	if h, _ := svc.Held(ctx, cfg.OrgID, sendsMail.ID); h {
		t.Fatal("approved by another person: it works")
	}
}
