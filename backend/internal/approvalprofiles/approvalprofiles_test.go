package approvalprofiles

import (
	"slices"
	"strings"
	"testing"

	"aiworkforce/backend/internal/deptpacks"
	"aiworkforce/backend/internal/policy"
)

func TestEveryDepartmentPackHasItsApprovalChain(t *testing.T) {
	if got, want := Keys(), deptpacks.Keys(); !slices.Equal(got, want) {
		t.Fatalf("profiles = %v, want the ones of the packs %v", got, want)
	}
}

// The chains mirror how each kind of department approves today.
func TestChainsMirrorHowEachDepartmentApproves(t *testing.T) {
	want := map[string][]string{
		"accounting":       {"prepare", "review", "approve"},                // preparer, reviewer, controller
		"procurement":      {"request", "budget", "procurement", "finance"}, // requester, budget owner, procurement, finance by amount
		"hr":               {"propose", "hr_lead", "legal", "manager"},      // people decisions: HR lead and legal
		"legal":            {"owner", "legal", "signatory"},                 // contract owner, legal, signatory with powers
		"sales":            {"rep", "band1", "band2", "send"},               // discount bands: sales lead, then finance
		"marketing":        {"draft", "brand", "claims"},                    // brand, then legal for claims
		"it_support":       {"request", "owner", "cab", "privileged"},       // change: CAB
		"operations":       {"shift", "plant", "finance"},                   // shift lead, plant manager
		"direction":        {"prepare", "lead", "board", "secretary"},       // board items: secretary
		"treasury":         {"prepare", "approve", "release"},               // preparer, approver by amount, releaser: three people
		"compliance_audit": {"prepare", "review", "close"},                  // independent auditor; closure by another person
		"quality_ehs":      {"draft", "review", "approve"},                  // author, reviewer, approver
	}
	for k, ids := range want {
		p, ok := For(k)
		if !ok {
			t.Fatalf("%s: no profile", k)
		}
		var got []string
		for _, s := range p.Steps {
			got = append(got, s.ID)
		}
		if !slices.Equal(got, ids) {
			t.Errorf("%s: steps %v, want %v", k, got, ids)
		}
	}
	if p, _ := For("legal"); p.Steps[len(p.Steps)-1].Kind != KindSign {
		t.Error("legal ends with the signatory")
	}
	if p, _ := For("marketing"); !slices.Contains(p.Steps[2].Consult, "legal") {
		t.Error("marketing sends claims to legal")
	}
}

func TestTheNoteIsInThePersonsLanguageAndGrantsNothing(t *testing.T) {
	p, _ := For("procurement")
	name, body := p.Note("es")
	if name != "Cadena de aprobación.md" || !strings.Contains(body, "no concede ningún permiso") || !strings.Contains(body, "Dueño del presupuesto") {
		t.Fatalf("%q %q", name, body)
	}
	name, body = p.Note("en-US")
	if name != "Approval chain.md" || !strings.Contains(body, "grants no permission") {
		t.Fatalf("%q %q", name, body)
	}
	if n, _ := p.Note("pt-BR"); n != "Cadeia de aprovação.md" {
		t.Fatal(n)
	}
}

// The rows a profile gives a department are valid authority rows, in the order of the chain, and the first covers every
// amount: a department never has a gap that would send small amounts to the direction.
func TestRowsAreValidAuthorityRows(t *testing.T) {
	withRows := 0
	for _, k := range Keys() {
		p, _ := For(k)
		rows := p.Rows("MXN")
		if len(rows) == 0 {
			continue
		}
		withRows++
		clean, err := policy.CleanDeptRows("dept", "Departamento", rows, "MXN")
		if err != nil {
			t.Fatalf("%s: %v", k, err)
		}
		if clean[0].Min != 0 || clean[0].Level != 1 {
			t.Errorf("%s: the first row starts at %v level %d", k, clean[0].Min, clean[0].Level)
		}
		for i, r := range clean {
			if r.Level != i+1 || r.Currency != "MXN" || !r.Unlimited {
				t.Errorf("%s: row %d: %+v", k, i, r)
			}
		}
	}
	if withRows < 8 {
		t.Errorf("only %d department kinds ask for approvals by amount", withRows)
	}
	p, _ := For("procurement")
	rows := p.Rows("MXN")
	if len(rows) != 2 || rows[0].Approver.Kind != policy.ApproverBudgetOwner || rows[1].Approver.Kind != policy.ApproverDeptLead || rows[1].Min != StartMiddle {
		t.Errorf("procurement rows: %+v", rows)
	}
}
