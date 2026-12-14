package skills

import "testing"

// Portuguese ships only some starter skills: the rest come from Spanish, so the library is never empty.
func TestStartersPortugueseFallsBackToSpanish(t *testing.T) {
	es, err := Starters("es")
	if err != nil {
		t.Fatal(err)
	}
	pt, err := Starters("pt-BR")
	if err != nil || len(pt) != len(es) {
		t.Fatalf("pt starters %d, es %d, err %v", len(pt), len(es), err)
	}
}
