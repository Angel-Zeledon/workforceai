package glossary

import (
	"testing"
	"time"
)

// Every starter term is a valid term (the leader loads them with one click: none may be refused), and the new kinds of
// department have starters for Mexico and Spain.
func TestEveryStarterTermIsValid(t *testing.T) {
	for _, p := range Packs() {
		if p.Count < 5 {
			t.Errorf("%s: only %d terms", p.ID, p.Count)
		}
		seen := map[string]bool{}
		for _, in := range p.Terms {
			in.Country = p.Country
			if _, err := build(in, ScopeOffice, "o", SourceStarter, p.ID, "u", time.Now()); err != nil {
				t.Errorf("%s: %q: %v", p.ID, in.Term, err)
			}
			if seen[in.Term] {
				t.Errorf("%s: %q is repeated", p.ID, in.Term)
			}
			seen[in.Term] = true
		}
	}
}

func TestStartersForEachDepartmentKind(t *testing.T) {
	for _, kind := range []string{"support", "marketing", "direction", "it_support", "operations", "procurement", "sales", "accounting", "hr", "legal"} {
		var mx, es bool
		for _, p := range StartersFor(kind) {
			mx, es = mx || p.Country == "MX", es || p.Country == "ES"
		}
		if !mx || !es {
			t.Errorf("%s: MX=%v ES=%v", kind, mx, es)
		}
	}
	if len(StartersFor("education")) != 0 {
		t.Error("a kind without a department has no starters")
	}
}
