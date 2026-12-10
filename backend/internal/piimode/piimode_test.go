package piimode

import (
	"context"
	"errors"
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
	now := time.Date(2026, 12, 9, 10, 0, 0, 0, time.UTC)
	return &Service{Store: NewMemStore(), Offices: of, Now: func() time.Time { now = now.Add(time.Minute); return now }}, legal.ID, sales.ID
}

func TestDefaultIsMaskedAndSentAsEmpty(t *testing.T) {
	s, legal, _ := newSvc(t)
	ctx := context.Background()
	v, err := s.Get(ctx, org, luis, legal)
	if err != nil || v.Mode != Mask || v.UpdatedAt != nil {
		t.Fatalf("default = %+v %v", v, err)
	}
	if got := s.ModeFor(ctx, org, legal); got != "" {
		t.Fatalf("the default travels as empty, got %q", got)
	}
}

func TestSetReportsOldAndNewAndTravels(t *testing.T) {
	s, legal, _ := newSvc(t)
	ctx := context.Background()
	old, now, err := s.Set(ctx, org, "u-it", legal, "allow")
	if err != nil || old != Mask || now.Mode != Allow || now.UpdatedBy != "u-it" {
		t.Fatalf("first change = %q %+v %v", old, now, err)
	}
	if got := s.ModeFor(ctx, org, legal); got != Allow {
		t.Fatalf("ModeFor = %q", got)
	}
	old, _, err = s.Set(ctx, org, "u-it", legal, "STRICT")
	if err != nil || old != Allow {
		t.Fatalf("second change old = %q %v", old, err)
	}
	if _, _, err := s.Set(ctx, org, "u-it", legal, "mask"); err != nil {
		t.Fatal(err)
	}
	if got := s.ModeFor(ctx, org, legal); got != "" {
		t.Fatalf("back to the default travels as empty, got %q", got)
	}
}

func TestSetRejectsUnknownModeAndOffice(t *testing.T) {
	s, legal, _ := newSvc(t)
	ctx := context.Background()
	if _, _, err := s.Set(ctx, org, "u", legal, "off"); !errors.Is(err, domain.ErrInvalid) {
		t.Fatalf("unknown mode = %v", err)
	}
	if _, _, err := s.Set(ctx, org, "u", "nope", "allow"); !errors.Is(err, domain.ErrNotFound) {
		t.Fatalf("unknown office = %v", err)
	}
}

func TestWhoSeesAndWhoCanRequest(t *testing.T) {
	s, legal, sales := newSvc(t)
	ctx := context.Background()
	if v, err := s.Get(ctx, org, ana, legal); err != nil || !v.CanRequest {
		t.Fatalf("the leader requests = %+v %v", v, err)
	}
	if v, err := s.Get(ctx, org, luis, legal); err != nil || v.CanRequest {
		t.Fatalf("a member only sees = %+v %v", v, err)
	}
	// a private department is not told apart from a missing one
	if _, err := s.Get(ctx, org, luis, sales); !errors.Is(err, domain.ErrNotFound) {
		t.Fatalf("private department = %v", err)
	}
	if _, err := s.Get(ctx, org, marta, legal); err != nil {
		t.Fatalf("open department is visible = %v", err)
	}
}

func TestSettingsDoNotCrossOrganizations(t *testing.T) {
	s, legal, _ := newSvc(t)
	ctx := context.Background()
	if _, _, err := s.Set(ctx, org, "u", legal, "allow"); err != nil {
		t.Fatal(err)
	}
	if got := s.ModeFor(ctx, "org-2", legal); got != "" {
		t.Fatalf("another organization got %q", got)
	}
}
