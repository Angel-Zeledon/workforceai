package intake

import (
	"context"
	"errors"
	"slices"
	"testing"

	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/roles"
)

func TestAssess(t *testing.T) {
	cases := []struct {
		name    string
		data    []string
		actions []string
		want    string
	}{
		{"public only", []string{DataPublic}, nil, RiskLow},
		{"personal read-only", []string{DataPersonalEmployees}, nil, RiskLow},
		{"sends with public data", []string{DataPublic}, []string{ActionSend}, RiskMedium},
		{"changes records with public data", []string{DataPublic}, []string{ActionChangeRecords}, RiskMedium},
		{"personal and sends", []string{DataPersonalCustomers}, []string{ActionSend}, RiskHigh},
		{"financial and sends", []string{DataFinancial}, []string{ActionSend}, RiskHigh},
		{"financial read-only", []string{DataFinancial}, nil, RiskLow},
		{"pays", []string{DataPublic}, []string{ActionPay}, RiskHigh},
		{"signs", []string{DataPublic}, []string{ActionSign}, RiskHigh},
	}
	for _, c := range cases {
		got, reasons := Assess(c.data, c.actions)
		if got != c.want || len(reasons) == 0 {
			t.Errorf("%s: got %s %v, want %s", c.name, got, reasons, c.want)
		}
	}
	if RouteOf(RiskLow) != RouteLeader || RouteOf(RiskMedium) != RouteDirection || RouteOf(RiskHigh) != RouteDirection {
		t.Error("approval routing")
	}
}

func TestClassifyAction(t *testing.T) {
	for in, want := range map[string]string{"email.send": ActionSend, "payments.pay": ActionPay, "docs.sign": ActionSign, "db.write": ActionChangeRecords, "drive.read": "", "email.list": ""} {
		if got := ClassifyAction(in); got != want {
			t.Errorf("%s: got %q want %q", in, got, want)
		}
	}
}

func newSvc(actions *[]string) *Service {
	return New(Config{Store: NewMemStore(), OrgID: "o", Derive: func(context.Context, string, string) (Derived, error) {
		return Derived{Actions: slices.Clone(*actions)}, nil
	}})
}

const purpose = "Responde preguntas internas del equipo"

func TestLowRiskGoesLiveAsRegistration(t *testing.T) {
	ctx := context.Background()
	var acts []string
	s := newSvc(&acts)
	if h, _ := s.Held(ctx, "o", "a1"); h {
		t.Fatal("an agent from before the ficha keeps working")
	}
	// prefilled from the template: low risk, works at once, the leader has a registration to look at
	if err := s.Open(ctx, "o", "a1", "ana", purpose, []string{DataPublic}, false); err != nil {
		t.Fatal(err)
	}
	v, _ := s.Get(ctx, "o", "a1")
	if v.Held || v.Status != StatusApproved || !v.Registered || v.Level != RiskLow {
		t.Fatalf("low risk must be live and registered: %+v", v)
	}
	// the leader sends it back: it works only in test again
	v, err := s.Decide(ctx, "o", "a1", "lider", false, "No es para este equipo")
	if err != nil || !v.Held || v.Status != StatusReturned || v.Registered {
		t.Fatalf("send back: %v %+v", err, v)
	}
	// the leader may also just acknowledge
	_ = s.Open(ctx, "o", "a2", "ana", purpose, []string{DataPublic}, false)
	v, err = s.Decide(ctx, "o", "a2", "lider", true, "")
	if err != nil || v.Held || v.Registered {
		t.Fatalf("acknowledge: %v %+v", err, v)
	}
	// starter agents are registered quietly
	_ = s.Open(ctx, "o", "a3", "system", purpose, []string{DataPublic}, true)
	if v, _ = s.Get(ctx, "o", "a3"); v.Held || v.Registered {
		t.Fatalf("quiet registration: %+v", v)
	}
}

func TestUnknownAgentStaysInTestUntilFicha(t *testing.T) {
	ctx := context.Background()
	var acts []string
	s := newSvc(&acts)
	if err := s.Open(ctx, "o", "custom", "ana", "", nil, false); err != nil {
		t.Fatal(err)
	}
	if h, _ := s.Held(ctx, "o", "custom"); !h {
		t.Fatal("a custom agent without template is held")
	}
	v, err := s.Save(ctx, "o", "custom", "ana", purpose, []string{DataPublic})
	if err != nil || v.Held || !v.Registered {
		t.Fatalf("a written low ficha goes live: %v %+v", err, v)
	}
}

func TestMediumWaitsAndHirerCannotApprove(t *testing.T) {
	ctx := context.Background()
	acts := []string{ActionSend}
	s := newSvc(&acts)
	if err := s.Open(ctx, "o", "a1", "ana", purpose, []string{DataPublic}, false); err != nil {
		t.Fatal(err)
	}
	v, _ := s.Get(ctx, "o", "a1")
	if !v.Held || v.Status != StatusReview || v.Level != RiskMedium || v.Route != RouteDirection {
		t.Fatalf("medium must wait: %+v", v)
	}
	if _, err := s.Decide(ctx, "o", "a1", "ana", true, ""); !errors.Is(err, ErrSelfApproval) {
		t.Fatalf("the hirer approving: %v", err)
	}
	if h, _ := s.Held(ctx, "o", "a1"); !h {
		t.Fatal("still held")
	}
	v, err := s.Decide(ctx, "o", "a1", "luis", true, "")
	if err != nil || v.Held || v.Registered {
		t.Fatalf("another person approves: %v %+v", err, v)
	}
}

func TestReviewAgainOnChange(t *testing.T) {
	ctx := context.Background()
	var acts []string
	s := newSvc(&acts)
	_ = s.Open(ctx, "o", "a1", "ana", purpose, []string{DataPublic}, true)
	// a new outside action through a connection
	acts = []string{ActionSend}
	v, _ := s.Get(ctx, "o", "a1")
	if v.Status != StatusReview || !v.Held || v.Level != RiskMedium {
		t.Fatalf("expected review: %+v", v)
	}
	_, _ = s.Decide(ctx, "o", "a1", "luis", true, "")
	// wording only: stays approved
	v, _ = s.Save(ctx, "o", "a1", "ana", purpose+" y externas", []string{DataPublic})
	if v.Status != StatusApproved {
		t.Fatalf("purpose-only edit must not reopen: %+v", v)
	}
	// data category change: review again
	v, _ = s.Save(ctx, "o", "a1", "ana", purpose+" y externas", []string{DataPersonalCustomers})
	if v.Status != StatusReview || v.Level != RiskHigh || v.Route != RouteDirection {
		t.Fatalf("data change must reopen: %+v", v)
	}
}

func TestLegacyKeepsWorkingAndReturn(t *testing.T) {
	ctx := context.Background()
	acts := []string{ActionPay}
	s := newSvc(&acts)
	v, _ := s.Get(ctx, "o", "old")
	if v.Exists || v.Held {
		t.Fatalf("no ficha: %+v", v)
	}
	v, err := s.Save(ctx, "o", "old", "ana", "Paga a proveedores nacionales", []string{DataFinancial})
	if err != nil || v.Held || v.Status != StatusReview || v.Level != RiskHigh {
		t.Fatalf("legacy in review keeps working: %v %+v", err, v)
	}
	if _, err := s.Decide(ctx, "o", "old", "luis", false, ""); err == nil {
		t.Fatal("a return needs a note")
	}
	v, _ = s.Decide(ctx, "o", "old", "luis", false, "Falta el límite de pago")
	if v.Status != StatusReturned || v.Held {
		t.Fatalf("returned legacy still works: %+v", v)
	}
	if _, err := s.Save(ctx, "o", "old", "ana", "short", []string{DataPublic}); err == nil {
		t.Fatal("purpose too short")
	}
}

func TestTemplateDefaults(t *testing.T) {
	a := domain.Agent{ID: "x", Role: "assistant", Description: "Atiende los pedidos generales de la empresa"}
	p, d, ok := TemplateDefaults(a)
	if !ok || p == "" || len(d) == 0 {
		t.Fatalf("assistant template: %q %v %v", p, d, ok)
	}
	if _, _, ok := TemplateDefaults(domain.Agent{ID: "y", Role: "custom-nothing", Description: "algo largo y claro"}); ok {
		t.Fatal("an agent without template has no defaults")
	}
}

// The starter agents of a new company get the ficha of their template, registered without a notice: not held.
func TestPrefillStarterAgents(t *testing.T) {
	ctx := context.Background()
	var acts []string
	s := newSvc(&acts)
	for _, a := range roles.SeedAgentsFor([]string{"assistant", "legal", "accounting"}, "es") {
		if err := s.Prefill(ctx, "o", a); err != nil {
			t.Fatal(err)
		}
		v, _ := s.Get(ctx, "o", a.ID)
		if !v.Exists || v.Held || v.Status != StatusApproved || v.Registered || v.Purpose == "" || len(v.Data) == 0 {
			t.Fatalf("%s: %+v", a.ID, v)
		}
	}
	// a custom agent has no template to copy from: nothing is invented
	if err := s.Prefill(ctx, "o", domain.Agent{ID: "mine", Role: "mine", Description: "algo propio de la empresa"}); err != nil {
		t.Fatal(err)
	}
	if v, _ := s.Get(ctx, "o", "mine"); v.Exists {
		t.Fatalf("custom agent got a ficha: %+v", v)
	}
}
