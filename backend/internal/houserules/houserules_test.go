package houserules

import (
	"context"
	"errors"
	"strings"
	"testing"
	"time"

	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/offices"
)

const org = "org-1"

var (
	owner = offices.Viewer{UserID: "u-owner", Admin: true}
	ana   = offices.Viewer{UserID: "u-ana"}   // responsible of Legal
	luis  = offices.Viewer{UserID: "u-luis"}  // member of Legal
	marta = offices.Viewer{UserID: "u-marta"} // member of Ventas (private)
)

func newSvc(t *testing.T) (*Service, string, string) {
	t.Helper()
	ctx := context.Background()
	depts := []offices.Dept{{ID: "d-legal", Name: "Legal", HeadUser: "u-ana"}, {ID: "d-sales", Name: "Ventas"}}
	place := map[string]string{"u-ana": "d-legal", "u-luis": "d-legal", "u-marta": "d-sales"}
	people := []offices.Person{{UserID: "u-owner", Name: "Dueña", Admin: true}, {UserID: "u-ana", Name: "Ana"}, {UserID: "u-luis", Name: "Luis"}, {UserID: "u-marta", Name: "Marta"}}
	now := time.Date(2026, 12, 6, 10, 0, 0, 0, time.UTC)
	of := offices.New(offices.Config{Store: offices.NewMemStore(), TTL: 1,
		Departments: func(context.Context, string) ([]offices.Dept, error) { return depts, nil },
		Placements:  func(context.Context, string) (map[string]string, error) { return place, nil },
		AgentDepts:  func(context.Context, string) (map[string]string, error) { return map[string]string{}, nil },
		People:      func(context.Context, string) ([]offices.Person, error) { return people, nil },
		Agents:      func(context.Context, string) ([]offices.AgentRef, error) { return nil, nil },
	})
	legal, err := of.Enable(ctx, org, owner, "d-legal", offices.Open)
	if err != nil {
		t.Fatal(err)
	}
	sales, err := of.Enable(ctx, org, owner, "d-sales", offices.Private)
	if err != nil {
		t.Fatal(err)
	}
	return &Service{Store: NewMemStore(), Offices: of, Now: func() time.Time { now = now.Add(time.Minute); return now }}, legal.ID, sales.ID
}

func TestWhoWrites(t *testing.T) {
	s, legal, sales := newSvc(t)
	ctx := context.Background()
	if _, err := s.Set(ctx, org, owner, ScopeCompany, "", "Firma: Equipo Acme."); err != nil {
		t.Fatalf("direction writes the company's: %v", err)
	}
	for _, v := range []offices.Viewer{ana, luis, marta} {
		if _, err := s.Set(ctx, org, v, ScopeCompany, "", "x"); !errors.Is(err, domain.ErrForbidden) {
			t.Errorf("%s wrote the company's instructions: %v", v.UserID, err)
		}
	}
	if _, err := s.Set(ctx, org, ana, ScopeOffice, legal, "Cita siempre la cláusula."); err != nil {
		t.Fatalf("the responsible writes theirs: %v", err)
	}
	if _, err := s.Set(ctx, org, luis, ScopeOffice, legal, "x"); !errors.Is(err, domain.ErrForbidden) {
		t.Errorf("a member wrote the department's: %v", err)
	}
	if _, err := s.Set(ctx, org, owner, ScopeOffice, sales, "Precios solo de la lista vigente."); err != nil {
		t.Fatalf("direction writes any department's: %v", err)
	}
	// a responsible does not write another department's, and a private one is not even told apart from a missing one
	if _, err := s.Set(ctx, org, ana, ScopeOffice, sales, "x"); !errors.Is(err, domain.ErrNotFound) {
		t.Errorf("Ana in the private Ventas: %v", err)
	}
	if _, err := s.Get(ctx, org, ana, ScopeOffice, sales); !errors.Is(err, domain.ErrNotFound) {
		t.Errorf("Ana reads the private Ventas: %v", err)
	}
	if _, err := s.Get(ctx, org, ana, ScopeOffice, "no-existe"); !errors.Is(err, domain.ErrNotFound) {
		t.Errorf("unknown office: %v", err)
	}
	if _, err := s.Set(ctx, org, owner, ScopeOffice, offices.GeneralID, "x"); !errors.Is(err, domain.ErrNotFound) {
		t.Errorf("General has no layer of its own (it is the company's): %v", err)
	}
	if _, err := s.Set(ctx, org, owner, "team", "", "x"); !errors.Is(err, domain.ErrInvalid) {
		t.Errorf("unknown scope: %v", err)
	}
}

func TestEmployeeReadsOnly(t *testing.T) {
	s, legal, _ := newSvc(t)
	ctx := context.Background()
	_, _ = s.Set(ctx, org, owner, ScopeCompany, "", "Tutea siempre.")
	_, _ = s.Set(ctx, org, ana, ScopeOffice, legal, "Cita la cláusula.")
	c, err := s.Get(ctx, org, luis, ScopeCompany, "")
	if err != nil || c.Body != "Tutea siempre." || c.CanWrite || c.MaxChars != MaxChars {
		t.Fatalf("company view = %+v %v", c, err)
	}
	o, err := s.Get(ctx, org, luis, ScopeOffice, legal)
	if err != nil || o.Body != "Cita la cláusula." || o.CanWrite || o.Name != "Legal" || o.Author != "Ana" {
		t.Fatalf("office view = %+v %v", o, err)
	}
	if l, _ := s.Get(ctx, org, ana, ScopeOffice, legal); !l.CanWrite {
		t.Error("the responsible cannot write their own")
	}
	if _, err := s.History(ctx, org, luis, ScopeOffice, legal); !errors.Is(err, domain.ErrForbidden) {
		t.Errorf("a member reads the history: %v", err)
	}
}

func TestLimitAndNormalize(t *testing.T) {
	s, _, _ := newSvc(t)
	ctx := context.Background()
	if _, err := s.Set(ctx, org, owner, ScopeCompany, "", strings.Repeat("á", MaxChars+1)); !errors.Is(err, domain.ErrInvalid) {
		t.Errorf("over the limit: %v", err)
	}
	if v, err := s.Set(ctx, org, owner, ScopeCompany, "", strings.Repeat("á", MaxChars)); err != nil || v.Version != 1 {
		t.Errorf("exactly the limit (characters, not bytes): %+v %v", v, err)
	}
	v, err := s.Set(ctx, org, owner, ScopeCompany, "", "  hola\r\nmundo\x00\x07  ")
	if err != nil || v.Body != "hola\nmundo" || v.Version != 2 {
		t.Errorf("normalized = %q %v", v.Body, err)
	}
	if v2, _ := s.Set(ctx, org, owner, ScopeCompany, "", "hola\nmundo"); v2.Version != 2 {
		t.Errorf("the same text again made version %d", v2.Version)
	}
}

func TestHistoryAndRestore(t *testing.T) {
	s, legal, _ := newSvc(t)
	ctx := context.Background()
	_, _ = s.Set(ctx, org, ana, ScopeOffice, legal, "uno")
	_, _ = s.Set(ctx, org, owner, ScopeOffice, legal, "dos")
	h, err := s.History(ctx, org, ana, ScopeOffice, legal)
	if err != nil || len(h) != 2 || h[0].Body != "dos" || h[0].AuthorName != "Dueña" || h[1].AuthorName != "Ana" || !h[0].CreatedAt.After(h[1].CreatedAt) {
		t.Fatalf("history = %+v %v", h, err)
	}
	r, err := s.Restore(ctx, org, ana, ScopeOffice, legal, 1)
	if err != nil || r.Version != 3 || r.Body != "uno" || r.RestoredFrom != 1 || r.AuthorName != "Ana" {
		t.Fatalf("restore = %+v %v", r, err)
	}
	if cur, _ := s.Get(ctx, org, luis, ScopeOffice, legal); cur.Body != "uno" || cur.Version != 3 {
		t.Fatalf("current after restore = %+v", cur)
	}
	if _, err := s.Restore(ctx, org, ana, ScopeOffice, legal, 9); !errors.Is(err, domain.ErrNotFound) {
		t.Errorf("restore a missing version: %v", err)
	}
	if _, err := s.Restore(ctx, org, luis, ScopeOffice, legal, 1); !errors.Is(err, domain.ErrForbidden) {
		t.Errorf("a member restores: %v", err)
	}
}

// An agent gets the company's text and its own office's, never another's.
func TestEffectiveIsCompanyPlusOwnOffice(t *testing.T) {
	s, legal, sales := newSvc(t)
	ctx := context.Background()
	_, _ = s.Set(ctx, org, owner, ScopeCompany, "", "EMPRESA")
	_, _ = s.Set(ctx, org, owner, ScopeOffice, legal, "LEGAL")
	_, _ = s.Set(ctx, org, owner, ScopeOffice, sales, "VENTAS")
	if got := s.Effective(ctx, org, sales); got.Company != "EMPRESA" || got.Office != "VENTAS" || got.OfficeName != "Ventas" {
		t.Errorf("Ventas agent = %+v", got)
	}
	if got := s.Effective(ctx, org, legal); got.Office != "LEGAL" {
		t.Errorf("Legal agent = %+v", got)
	}
	for _, office := range []string{"", offices.GeneralID, "no-existe"} {
		if got := s.Effective(ctx, "org-1", office); got.Company != "EMPRESA" || got.Office != "" {
			t.Errorf("office %q = %+v, want only the company's", office, got)
		}
	}
	if got := s.Effective(ctx, "org-2", sales); got.Company != "" || got.Office != "" {
		t.Errorf("another organization = %+v", got)
	}
}

// The rules of the departments above flow down to the child, top first, and the total is capped.
func TestEffectiveFlowsDownTheTree(t *testing.T) {
	ctx := context.Background()
	depts := []offices.Dept{{ID: "d-fin", Name: "Finanzas"}, {ID: "d-cxp", Name: "Cuentas por pagar", ParentID: "d-fin"}, {ID: "d-other", Name: "Ventas"}}
	of := offices.New(offices.Config{Store: offices.NewMemStore(), TTL: 1,
		Departments: func(context.Context, string) ([]offices.Dept, error) { return depts, nil },
		Placements:  func(context.Context, string) (map[string]string, error) { return map[string]string{}, nil },
		AgentDepts:  func(context.Context, string) (map[string]string, error) { return map[string]string{}, nil },
		People:      func(context.Context, string) ([]offices.Person, error) { return []offices.Person{{UserID: "u-owner", Name: "Dueña", Admin: true}}, nil },
		Agents:      func(context.Context, string) ([]offices.AgentRef, error) { return nil, nil },
	})
	for _, d := range depts {
		if _, err := of.Enable(ctx, org, owner, d.ID, offices.Open); err != nil {
			t.Fatal(err)
		}
	}
	s := &Service{Store: NewMemStore(), Offices: of}
	for id, text := range map[string]string{"d-fin": "PADRE", "d-cxp": "HIJO", "d-other": "AJENO"} {
		if _, err := s.Set(ctx, org, owner, ScopeOffice, id, text); err != nil {
			t.Fatal(err)
		}
	}
	got := s.Effective(ctx, org, "d-cxp")
	if !strings.Contains(got.Office, "PADRE") || !strings.Contains(got.Office, "HIJO") || strings.Index(got.Office, "PADRE") > strings.Index(got.Office, "HIJO") || strings.Contains(got.Office, "AJENO") {
		t.Fatalf("child text = %q", got.Office)
	}
	if got := s.Effective(ctx, org, "d-fin"); got.Office != "PADRE" {
		t.Fatalf("the parent keeps only its own: %q", got.Office)
	}
	if _, err := s.Set(ctx, org, owner, ScopeOffice, "d-fin", strings.Repeat("x", 3900)); err != nil {
		t.Fatal(err)
	}
	if len([]rune(s.Effective(ctx, org, "d-cxp").Office)) > MaxChainLen {
		t.Fatal("the chain must be capped")
	}
}
