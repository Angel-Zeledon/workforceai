package legalhold

import (
	"context"
	"errors"
	"strings"
	"testing"
	"time"

	"aiworkforce/backend/internal/domain"
)

var ctx = context.Background()

func newSvc() *Service {
	return &Service{Store: NewMemoryStore(), Expand: StaticExpander{"ventas": {"agent-v", "ana"}}}
}

func TestNilServiceHoldsNothing(t *testing.T) {
	var s *Service
	if s.Covers(ctx, "o", "x") || s.AnyActive(ctx, "o") {
		t.Fatal("a nil service must hold nothing")
	}
	h, err := s.Scope(ctx, "o")
	if err != nil || h.Any {
		t.Fatalf("scope = %+v %v", h, err)
	}
}

func TestOpenValidates(t *testing.T) {
	s := newSvc()
	for name, in := range map[string]OpenInput{
		"no scope":         {Reason: "caso 1"},
		"person no target": {Scope: ScopePerson, Reason: "caso 1"},
		"dept no target":   {Scope: ScopeDepartment, Reason: "caso 1"},
		"no reason":        {Scope: ScopeOrg},
		"short reason":     {Scope: ScopeOrg, Reason: " a "},
		"long reason":      {Scope: ScopeOrg, Reason: strings.Repeat("x", MaxReason+1)},
		"future date":      {Scope: ScopeOrg, Reason: "caso 1", Date: time.Now().AddDate(0, 0, 10)},
	} {
		if _, err := s.Open(ctx, "o", "owner", in); !errors.Is(err, domain.ErrInvalid) {
			t.Errorf("%s: err = %v", name, err)
		}
	}
	h, err := s.Open(ctx, "o", "owner", OpenInput{Scope: ScopeOrg, Target: "ignored", Reason: " Litigio con proveedor "})
	if err != nil || h.Target != "" || h.Reason != "Litigio con proveedor" || h.ID == "" || h.OpenedBy != "owner" || !h.Active() {
		t.Fatalf("open = %+v %v", h, err)
	}
}

func TestScopeAndCovers(t *testing.T) {
	s := newSvc()
	if s.AnyActive(ctx, "o") {
		t.Fatal("nothing is held yet")
	}
	p, _ := s.Open(ctx, "o", "owner", OpenInput{Scope: ScopePerson, Target: "bea", Reason: "investigación interna"})
	d, _ := s.Open(ctx, "o", "owner", OpenInput{Scope: ScopeDepartment, Target: "ventas", Reason: "auditoría"})
	if !s.Covers(ctx, "o", "bea") || !s.Covers(ctx, "o", "agent-v") || !s.Covers(ctx, "o", "ana") || !s.Covers(ctx, "o", "ventas") {
		t.Fatal("person and department holds must cover their people, agents and the department")
	}
	if s.Covers(ctx, "o", "carlos", "") || s.Covers(ctx, "other-org", "bea") {
		t.Fatal("somebody else, and another organization, must stay free")
	}
	h, _ := s.Scope(ctx, "o")
	if !h.Any || h.All {
		t.Fatalf("scope = %+v", h)
	}
	// closing a hold frees only what it alone covered
	if err := s.CloseHold(ctx, "o", d.ID, "owner", "resuelto"); err != nil {
		t.Fatal(err)
	}
	if s.Covers(ctx, "o", "agent-v") || !s.Covers(ctx, "o", "bea") {
		t.Fatal("closing the department hold must free the department and keep the person")
	}
	if err := s.CloseHold(ctx, "o", d.ID, "owner", ""); !errors.Is(err, domain.ErrNotFound) {
		t.Fatalf("closing twice = %v", err)
	}
	if err := s.CloseHold(ctx, "o", p.ID, "owner", ""); err != nil {
		t.Fatal(err)
	}
	if s.AnyActive(ctx, "o") {
		t.Fatal("every hold is closed")
	}
	all, _ := s.List(ctx, "o", false)
	if len(all) != 2 || all[0].Active() || all[0].ClosedBy != "owner" {
		t.Fatalf("closed holds stay as the record: %+v", all)
	}
	if act, _ := s.List(ctx, "o", true); len(act) != 0 {
		t.Fatalf("active = %+v", act)
	}
}

func TestOrgHoldCoversEverything(t *testing.T) {
	s := newSvc()
	if _, err := s.Open(ctx, "o", "owner", OpenInput{Scope: ScopeOrg, Reason: "orden judicial"}); err != nil {
		t.Fatal(err)
	}
	if !s.Covers(ctx, "o") || !s.Covers(ctx, "o", "anybody") {
		t.Fatal("a hold on the company covers everything, even a deletion that names no one")
	}
}

type brokenStore struct{ *MemoryStore }

func (brokenStore) List(context.Context, string, bool) ([]Hold, error) { return nil, errors.New("db down") }

func TestFailsClosed(t *testing.T) {
	s := &Service{Store: &brokenStore{MemoryStore: NewMemoryStore()}}
	if !s.Covers(ctx, "o", "x") || !s.AnyActive(ctx, "o") {
		t.Fatal("when the holds cannot be read, everything counts as held")
	}
}
