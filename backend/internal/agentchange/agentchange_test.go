package agentchange

import (
	"context"
	"errors"
	"strings"
	"testing"
)

func TestAskAndResolve(t *testing.T) {
	ctx := context.Background()
	s := &Service{Store: NewMemStore()}
	if _, err := s.Ask(ctx, "o", "", "legal", "", "x"); !errors.Is(err, ErrInvalid) {
		t.Fatalf("no person: %v", err)
	}
	if _, err := s.Ask(ctx, "o", "ana", "legal", "", "   "); !errors.Is(err, ErrInvalid) {
		t.Fatalf("empty text: %v", err)
	}
	if _, err := s.Ask(ctx, "o", "ana", "legal", "", strings.Repeat("é", MaxText+1)); !errors.Is(err, ErrInvalid) {
		t.Fatalf("long text: %v", err)
	}
	if _, err := s.Ask(ctx, "o", "ana", "legal", "", strings.Repeat("é", MaxText)); err != nil { // counted in characters, not bytes
		t.Fatalf("a text of exactly the limit: %v", err)
	}
	r, err := s.Ask(ctx, "o", "ana", "legal", "dep", " que responda más corto ")
	if err != nil || r.Text != "que responda más corto" || r.Status != Pending {
		t.Fatalf("ask: %+v %v", r, err)
	}
	for i := 2; i < MaxPending; i++ {
		if _, err := s.Ask(ctx, "o", "ana", "legal", "", "otro"); err != nil {
			t.Fatal(err)
		}
	}
	if _, err := s.Ask(ctx, "o", "ana", "legal", "", "uno más"); !errors.Is(err, ErrInvalid) {
		t.Fatalf("too many pending: %v", err)
	}
	if _, err := s.Ask(ctx, "o", "beto", "legal", "", "mío"); err != nil { // the limit is per person
		t.Fatalf("another person: %v", err)
	}

	if _, err := s.Resolve(ctx, "o", r.ID, false, "", "lead"); !errors.Is(err, ErrInvalid) {
		t.Fatalf("decline without a reason: %v", err)
	}
	if _, err := s.Resolve(ctx, "o", r.ID, true, strings.Repeat("a", MaxNote+1), "lead"); !errors.Is(err, ErrInvalid) {
		t.Fatalf("long note: %v", err)
	}
	if _, err := s.Resolve(ctx, "otra", r.ID, true, "", "lead"); !errors.Is(err, ErrNotFound) {
		t.Fatalf("another organization: %v", err)
	}
	d, err := s.Resolve(ctx, "o", r.ID, true, "", "lead")
	if err != nil || d.Status != Done || d.ResolvedBy != "lead" || d.ResolvedAt == nil {
		t.Fatalf("done without a note: %+v %v", d, err)
	}
	if _, err := s.Resolve(ctx, "o", r.ID, false, "no", "lead"); !errors.Is(err, ErrInvalid) {
		t.Fatalf("answered twice: %v", err)
	}
	// answered requests no longer count against the limit
	if _, err := s.Ask(ctx, "o", "ana", "legal", "", "ahora sí"); err != nil {
		t.Fatalf("after an answer: %v", err)
	}
}
