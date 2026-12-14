package salesops

import (
	"context"
	"testing"
	"time"

	"aiworkforce/backend/internal/sdoc"
)

func svc(now string) *Service {
	t, _ := time.Parse(sdoc.DateLayout, now)
	return &Service{Store: sdoc.NewMemStore(), Now: func() time.Time { return t }}
}

func TestRenewalsCalendarAndPlanGuardrails(t *testing.T) {
	ctx := context.Background()
	s := svc("2026-12-14")
	cs, issues, err := s.ImportContracts(ctx, "o", "ventas", "c.csv", []byte("Cliente,Producto,Fecha de vencimiento,Valor,Propietario\nAcme,Licencia,2027-04-14,\"120000\",ana\nBeta,Soporte,2026-12-20,5000,beto\nMala,x,no sé,1,ana\n"))
	if err != nil || len(cs) != 2 || len(issues) != 1 {
		t.Fatalf("%v %v %v", err, cs, issues)
	}
	cal, _ := s.Calendar(ctx, "o", "ventas")
	// Acme ends 2027-04-14: T-120 = 2026-12-15 (due this week), T-90 = 2027-01-14 ...
	var acme []Milestone
	for _, m := range cal {
		if m.Customer == "Acme" {
			acme = append(acme, m)
		}
	}
	if len(acme) != 4 || acme[0].T != 120 || acme[0].Date != "2026-12-15" || acme[0].State != "due" || acme[3].Date != "2027-03-15" {
		t.Fatalf("%+v", acme)
	}
	var beta int
	for _, m := range cal {
		if m.Customer == "Beta" && m.State == "past" {
			beta++
		}
	}
	if beta != 4 {
		t.Fatalf("beta ends in six days: all four milestones are already past, got %d", beta)
	}
	if o, _ := s.Calendar(ctx, "o", "servicio"); len(o) != 0 {
		t.Fatal("another department must not see the contracts")
	}
	p, err := s.SavePlan(ctx, "o", "ventas", Plan{ContractID: cs[0].ID, SalesOwner: "ana", IncreasePct: 25}, Guardrails{})
	if err != nil || !p.NeedsApproval || p.Status != "pending_approval" {
		t.Fatalf("a 25 %% increase must wait for approval: %+v %v", p, err)
	}
	if _, err := s.ApprovePlan(ctx, "o", "ventas", p.ID, "ana"); err == nil {
		t.Fatal("the author does not approve")
	}
	if p, _ = s.ApprovePlan(ctx, "o", "ventas", p.ID, "jefe"); p.Status != "approved" {
		t.Fatal(p.Status)
	}
	p, _ = s.SavePlan(ctx, "o", "ventas", Plan{ContractID: cs[0].ID, SalesOwner: "ana", IncreasePct: 5, DiscountPct: 35}, Guardrails{})
	if !p.NeedsApproval || p.Approver != "direction" {
		t.Fatalf("a 35 %% discount follows the authority matrix to the direction: %+v", p)
	}
	if _, err := s.SavePlan(ctx, "o", "servicio", Plan{ContractID: cs[0].ID, SalesOwner: "ana"}, Guardrails{}); err == nil {
		t.Fatal("a plan on another department's contract")
	}
}

func TestForecastInCompanyCategoriesWeekOverWeek(t *testing.T) {
	ctx := context.Background()
	s := svc("2026-12-07")
	if _, err := s.Load(ctx, "o", "ventas", "f.csv", []byte("x")); err == nil {
		t.Fatal("categories must be defined first")
	}
	_, err := s.SetForecastConfig(ctx, "o", ForecastConfig{OfficeID: "ventas", Categories: []string{"Compromiso", "Mejor caso", "Pipeline"}, Quota: 1000000, Period: "2026-Q4"})
	if err != nil {
		t.Fatal(err)
	}
	w1 := "ID,Oportunidad,Propietario,Monto,Categoría de pronóstico,Fecha de cierre,Siguiente paso\n1,Acme,ana,400000,compromiso,2026-12-20,Firmar\n2,Beta,beto,300000,Mejor caso,2026-12-28,Llamar\n3,Gamma,ana,500000,Pipeline,2027-02-01,\n"
	r1, err := s.Load(ctx, "o", "ventas", "w1.csv", []byte(w1))
	if err != nil || r1.Snapshot.Totals["Compromiso"] != 400000 || r1.Previous != nil {
		t.Fatalf("%v %+v", err, r1.Snapshot.Totals)
	}
	s.Now = func() time.Time { return time.Date(2026, 12, 14, 0, 0, 0, 0, time.UTC) }
	w2 := "ID,Oportunidad,Propietario,Monto,Categoría de pronóstico,Fecha de cierre,Siguiente paso\n1,Acme,ana,400000,Compromiso,2026-12-10,\n2,Beta,beto,300000,Compromiso,2026-12-28,Llamar\n4,Delta,beto,50000,Pipeline,2027-03-01,x\n5,Raro,beto,1,Otra,2027-03-01,x\n"
	r2, err := s.Load(ctx, "o", "ventas", "w2.csv", []byte(w2))
	if err != nil {
		t.Fatal(err)
	}
	if r2.Delta["Compromiso"] != 300000 || r2.Delta["Pipeline"] != 50000-500000 {
		t.Fatalf("%+v", r2.Delta)
	}
	kinds := map[string]int{}
	for _, m := range r2.Moves {
		kinds[m.Kind]++
	}
	if kinds["category"] != 1 || kinds["new"] != 2 || kinds["gone"] != 1 {
		t.Fatalf("%v", kinds)
	}
	if len(r2.Snapshot.Unknown) != 1 || r2.Snapshot.Unknown[0] != "Otra" {
		t.Fatal("a category the company did not define is reported, not hidden")
	}
	if len(r2.AtRisk) != 1 || r2.AtRisk[0].Name != "Acme" {
		t.Fatalf("a commit with no next step and a past close date is at risk: %+v", r2.AtRisk)
	}
	if r2.Coverage == nil || *r2.Coverage != 0.17 {
		t.Fatalf("coverage %v", r2.Coverage)
	}
	if x, err := r2.XLSX(); err != nil || len(x) < 1000 {
		t.Fatal("xlsx")
	}
}
