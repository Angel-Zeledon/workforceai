package personquota

import (
	"context"
	"testing"
	"time"
)

func TestBaseQuotaOrder(t *testing.T) {
	cfg := Config{DefaultUSD: 50}
	dept := map[string]float64{"rh": 20, "rh-nomina": 30, "legal": 0, "ti": 80}
	five, zero := 5.0, 0.0
	for _, c := range []struct {
		name     string
		override *float64
		chain    []string
		usd      float64
		from     string
	}{
		{"the exception of the account wins", &five, []string{"rh"}, 5, "account"},
		{"an exception of 0 is no quota", &zero, []string{"rh"}, 0, "account"},
		{"the strictest of the branch wins", nil, []string{"rh-nomina", "rh"}, 20, "rh"},
		{"a department without its own follows the one above", nil, []string{"rh-seleccion", "rh"}, 20, "rh"},
		{"no department of the branch has one", nil, []string{"ventas"}, 50, "company"},
		{"0 in a department sets no limit of its own", nil, []string{"legal"}, 50, "company"},
		{"a department may give more than the company's default", nil, []string{"ti"}, 80, "ti"},
	} {
		if usd, from := BaseQuota(cfg, c.override, dept, c.chain); usd != c.usd || from != c.from {
			t.Errorf("%s: %v %q, want %v %q", c.name, usd, from, c.usd, c.from)
		}
	}
}

func TestDepartmentRequestForMore(t *testing.T) {
	ctx := context.Background()
	s := &Service{Store: NewMemStore(), Branches: func(context.Context, string) (func(string) []string, error) {
		return func(string) []string { return []string{"rh"} }, nil
	}}
	r, created, err := s.AskDepartment(ctx, "o", "lider", "rh", "  Campaña de contratación  ")
	if err != nil || !created || r.Scope != ScopeDepartment || r.Note != "Campaña de contratación" {
		t.Fatalf("%+v %v %v", r, created, err)
	}
	if again, created, _ := s.AskDepartment(ctx, "o", "otro-lider", "rh", ""); created || again.ID != r.ID {
		t.Fatalf("one pending request per department: %+v", again)
	}
	time.Sleep(time.Microsecond)
	mine, created, _ := s.Ask(ctx, "o", "lider", "rh", "")
	if !created || mine.ID == r.ID || mine.Scope != ScopeAccount {
		t.Fatalf("their own request is another one: %+v", mine)
	}
	if _, err := s.ResolveDepartment(ctx, "o", r.ID, true, 0, "admin"); err == nil {
		t.Fatal("approving needs an amount")
	}
	if _, err := s.Resolve(ctx, "o", r.ID, true, 5, "admin"); err == nil {
		t.Fatal("a department request is not an extra of one person")
	}
	if done, err := s.ResolveDepartment(ctx, "o", r.ID, true, 90, "admin"); err != nil || done.Status != Approved || done.MonthlyUSD != 90 {
		t.Fatalf("%+v %v", done, err)
	}
	if st, err := s.Status(ctx, "o", "cualquiera", 0); err != nil || st.LimitUSD != 90 || st.From != "rh" {
		t.Fatalf("%+v %v", st, err)
	}
}
