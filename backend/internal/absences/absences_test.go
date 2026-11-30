package absences

import (
	"context"
	"errors"
	"testing"
	"time"

	"aiworkforce/backend/internal/domain"
)

func TestSetValidatesTheWindowAndTheSubstitute(t *testing.T) {
	ctx := context.Background()
	now := time.Date(2026, 11, 30, 9, 0, 0, 0, time.UTC)
	s := &Service{Store: NewMemStore(), Now: func() time.Time { return now }}
	ok := Absence{UserID: "ana", SubstituteID: "luis", From: now, Until: now.Add(time.Hour)}
	cases := map[string]func(a *Absence){
		"no substitute":      func(a *Absence) { a.SubstituteID = "" },
		"own substitute":     func(a *Absence) { a.SubstituteID = "ana" },
		"no window":          func(a *Absence) { a.From = time.Time{} },
		"until before from":  func(a *Absence) { a.Until = a.From.Add(-time.Hour) },
		"already over":       func(a *Absence) { a.From, a.Until = now.Add(-2*time.Hour), now.Add(-time.Hour) },
		"longer than a term": func(a *Absence) { a.Until = a.From.Add(MaxWindow + time.Hour) },
	}
	for name, mutate := range cases {
		a := ok
		mutate(&a)
		if _, err := s.Set(ctx, "o", "ana", a); !errors.Is(err, domain.ErrInvalid) {
			t.Errorf("%s = %v, want invalid", name, err)
		}
	}
	if list, _ := s.List(ctx, "o"); len(list) != 0 {
		t.Fatalf("invalid absences were stored: %v", list)
	}
	if _, err := s.Set(ctx, "o", "ana", ok); err != nil {
		t.Fatal(err)
	}
	// the eligibility rule of the offices is asked, and a refusal stores nothing
	s.Eligible = func(context.Context, string, string, string) error { return domain.ErrInvalid }
	if _, err := s.Set(ctx, "o", "ana", Absence{UserID: "bea", SubstituteID: "luis", From: now, Until: now.Add(time.Hour)}); !errors.Is(err, domain.ErrInvalid) {
		t.Fatalf("not eligible = %v", err)
	}
	if _, found, _ := s.Get(ctx, "o", "bea"); found {
		t.Fatal("a refused substitute was stored")
	}
}

func TestSubstitutesIsTheActiveWindowOfThisOrganization(t *testing.T) {
	ctx := context.Background()
	now := time.Date(2026, 11, 30, 9, 0, 0, 0, time.UTC)
	st := NewMemStore()
	s := &Service{Store: st, Now: func() time.Time { return now }}
	put := func(org, user string, from, until time.Duration) {
		_ = st.PutAbsence(ctx, org, Absence{UserID: user, SubstituteID: "sub-" + user, From: now.Add(from), Until: now.Add(until)})
	}
	put("o", "now", -time.Hour, time.Hour)
	put("o", "future", time.Hour, 2*time.Hour)
	put("o", "past", -2*time.Hour, -time.Hour)
	put("o", "edge-until", -time.Hour, 0) // until is exclusive
	put("o", "edge-from", 0, time.Hour)   // from is inclusive
	put("other", "now2", -time.Hour, time.Hour)
	got, err := s.Substitutes(ctx, "o")
	if err != nil || len(got) != 2 || got["now"] != "sub-now" || got["edge-from"] != "sub-edge-from" {
		t.Fatalf("substitutes = %v %v", got, err)
	}
}
