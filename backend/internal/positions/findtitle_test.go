package positions

import (
	"context"
	"strings"
	"testing"
)

func TestFindByTitle(t *testing.T) {
	st := NewMemStore()
	ctx := context.Background()
	_ = st.SavePositions(ctx, "o", []Position{{ID: "p1", OfficeID: "a", Name: "Gerente de Compras"}, {ID: "p2", OfficeID: "a", Name: "Analista"}, {ID: "p3", OfficeID: "b", Name: "Analista"}})
	s := New(Config{Store: st})
	fold := func(x string) string { return strings.ToLower(strings.TrimSpace(x)) }
	if ps := s.FindByTitle(ctx, "o", "gerente de compras", fold); len(ps) != 1 || ps[0].ID != "p1" {
		t.Fatalf("%+v", ps)
	}
	if ps := s.FindByTitle(ctx, "o", "Analista", fold); len(ps) != 2 {
		t.Fatalf("an ambiguous title returns every hit so the caller can refuse to guess: %+v", ps)
	}
	if ps := s.FindByTitle(ctx, "o", "", fold); len(ps) != 0 {
		t.Fatal("empty")
	}
}
