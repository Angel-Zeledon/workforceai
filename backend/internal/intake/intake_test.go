package intake

import (
	"context"
	"slices"
	"testing"
)

func TestAssess(t *testing.T) {
	cases := []struct {
		name    string
		data    []string
		actions []string
		want    string
	}{
		{"public only", []string{DataPublic}, nil, RiskLow},
		{"personal read-only", []string{DataPersonalEmployees}, nil, RiskMedium},
		{"sends with public data", []string{DataPublic}, []string{ActionSend}, RiskMedium},
		{"changes records with public data", []string{DataPublic}, []string{ActionChangeRecords}, RiskMedium},
		{"personal and sends", []string{DataPersonalCustomers}, []string{ActionSend}, RiskHigh},
		{"financial and sends", []string{DataFinancial}, []string{ActionSend}, RiskHigh},
		{"financial read-only", []string{DataFinancial}, nil, RiskMedium},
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

func TestTestOnlyUntilApproved(t *testing.T) {
	ctx := context.Background()
	var acts []string
	s := newSvc(&acts)
	if h, _ := s.Held(ctx, "o", "a1"); h {
		t.Fatal("an agent from before the ficha keeps working")
	}
	if err := s.Open(ctx, "o", "a1", "ana"); err != nil {
		t.Fatal(err)
	}
	if h, _ := s.Held(ctx, "o", "a1"); !h {
		t.Fatal("a new agent is held")
	}
	if _, err := s.Save(ctx, "o", "a1", "ana", "Concilia facturas de proveedores", []string{DataFinancial}); err != nil {
		t.Fatal(err)
	}
	if h, _ := s.Held(ctx, "o", "a1"); !h {
		t.Fatal("still held while in review")
	}
	v, err := s.Decide(ctx, "o", "a1", "luis", true, "")
	if err != nil || v.Held || v.Status != StatusApproved {
		t.Fatalf("approve: %v %+v", err, v)
	}
	if h, _ := s.Held(ctx, "o", "a1"); h {
		t.Fatal("approved agent works")
	}
}

func TestReviewAgainOnChange(t *testing.T) {
	ctx := context.Background()
	var acts []string
	s := newSvc(&acts)
	_ = s.Open(ctx, "o", "a1", "ana")
	_, _ = s.Save(ctx, "o", "a1", "ana", "Responde preguntas internas", []string{DataPublic})
	_, _ = s.Decide(ctx, "o", "a1", "luis", true, "")
	// a new outside action through a connection
	acts = []string{ActionSend}
	v, _ := s.Get(ctx, "o", "a1")
	if v.Status != StatusReview || !v.Held || v.Level != RiskMedium {
		t.Fatalf("expected review: %+v", v)
	}
	_, _ = s.Decide(ctx, "o", "a1", "luis", true, "")
	// wording only: stays approved
	v, _ = s.Save(ctx, "o", "a1", "ana", "Responde preguntas internas y externas", []string{DataPublic})
	if v.Status != StatusApproved {
		t.Fatalf("purpose-only edit must not reopen: %+v", v)
	}
	// data category change: review again
	v, _ = s.Save(ctx, "o", "a1", "ana", "Responde preguntas internas y externas", []string{DataPersonalCustomers})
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
