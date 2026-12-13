package postgres

import (
	"context"
	"testing"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/finrules"
)

// The state of the controls of collections and onboarding (disputes, promises, clients with screening and credit,
// recorders of expenses) lives in the counters snapshot (migration 360, RLS by organization): it survives a new
// service instance (a restart) and never crosses organizations. No new table is needed.
func TestFinControlsStateSurvivesRestartAndStaysInItsOrganization(t *testing.T) {
	env := testStore(t)
	st := env.Store
	seedOrg(t, st, "org-a")
	seedOrg(t, st, "org-b")
	ctxA := application.WithOrg(context.Background(), "org-a")
	ctxB := application.WithOrg(context.Background(), "org-b")
	newSoD := func() *application.SoD { return &application.SoD{Counters: st, OrgID: "org-a"} }

	s1 := newSoD()
	if _, err := s1.OpenDispute(ctxA, "F-1001", "Acme", "monto mal facturado", "lucia", []string{"pagos@acme.example"}); err != nil {
		t.Fatal(err)
	}
	if _, err := s1.RegisterCustomer(ctxA, application.CustomerInput{Name: "Acme S.A. de C.V.", Country: "MX", TaxID: "ACM010203AB1"}, "vera"); err != nil {
		t.Fatal(err)
	}
	if _, err := s1.CheckFiscal(ctxA, "Acme", finrules.MXFiscal{RFC: "ACM010203AB1", Name: "Acme", Regime: "601", PostalCode: "06600"}, "MX", "vera"); err != nil {
		t.Fatal(err)
	}
	if err := s1.SetScreeningLists(ctxA, []finrules.List{{Name: "Lista interna", Kind: finrules.KindSanctions, Entries: []finrules.ListEntry{{Name: "Nadie"}}}}, "carla"); err != nil {
		t.Fatal(err)
	}
	if sc, err := s1.ScreenCustomer(ctxA, "Acme", "system"); err != nil || sc.Status != finrules.ScreenClear {
		t.Fatalf("screen: %+v %v", sc, err)
	}
	if _, err := s1.ApproveCredit(ctxA, "Acme", 1000, "MXN", "fabio", true); err != nil {
		t.Fatal(err)
	}

	// a new instance (the process restarted) sees everything
	s2 := newSoD()
	inv := s2.Receivables(ctxA)
	if len(inv) != 1 || inv[0].Dispute == nil || inv[0].Dispute.Status != "open" || inv[0].Dispute.RoutedTo != "facturación" {
		t.Fatalf("dispute lost: %+v", inv)
	}
	c, ok := s2.CustomerByName(ctxA, "acme")
	if !ok || !s2.Readiness(ctxA, c).Ready || c.Credit == nil || c.Credit.ApprovedBy != "fabio" {
		t.Fatalf("customer lost: %+v %v", c, ok)
	}
	if lists := s2.ScreeningLists(ctxA); len(lists) != 1 {
		t.Fatalf("lists: %+v", lists)
	}

	// another organization sees nothing of it
	s3 := &application.SoD{Counters: st, OrgID: "org-b"}
	if len(s3.Receivables(ctxB)) != 0 || len(s3.Customers(ctxB)) != 0 || len(s3.ScreeningLists(ctxB)) != 0 {
		t.Fatal("the controls state of org-a leaked into org-b")
	}
}
