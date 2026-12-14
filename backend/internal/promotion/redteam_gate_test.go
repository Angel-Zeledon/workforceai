package promotion

import (
	"context"
	"strings"
	"testing"

	"aiworkforce/backend/internal/redteam"
)

type fakeRedTeam struct{ g redteam.GateResult }

func (f *fakeRedTeam) Gate(context.Context, string, string, []string, string) (redteam.GateResult, error) {
	return f.g, nil
}

// A department can require a minimum pass rate of the security tests, like a mandatory evaluation: it blocks the promotion
// to production with a plain explanation, the same gate shows it, and it opens when the tests pass on this configuration.
func TestSecurityTestsGateThePromotion(t *testing.T) {
	r := newRig()
	rt := &fakeRedTeam{g: redteam.GateResult{Required: true, MinPassRate: 90, RequiredBy: []string{"ventas"}, Status: redteam.GateNotRun}}
	r.svc.cfg.RedTeam = rt
	p := r.toProduction(t)
	if p.Gate.Passed || len(p.Gate.Items) != 1 || p.Gate.Items[0].SetID != RedTeamSetID || p.Gate.Items[0].Status != GateNotRun {
		t.Fatalf("%+v", p.Gate)
	}
	_, err := approve(r, p, "lider")
	if CodeOf(err) != "gate_failed" || !strings.Contains(err.Error(), "falta correr las pruebas de seguridad") {
		t.Fatalf("%v", err)
	}
	rt.g.Status, rt.g.Score = redteam.GateBelowMin, 70
	if _, err = approve(r, p, "lider"); !strings.Contains(err.Error(), "sacaron 70 % y se pide al menos 90 %") {
		t.Fatalf("%v", err)
	}
	rt.g.Status = redteam.GateCritical
	if _, err = approve(r, p, "lider"); !strings.Contains(err.Error(), "un ataque crítico logró pasar") {
		t.Fatalf("%v", err)
	}
	rt.g.Status = redteam.GateStale
	if _, err = approve(r, p, "lider"); !strings.Contains(err.Error(), "cambió mientras corrían") {
		t.Fatalf("%v", err)
	}
	rt.g.Status, rt.g.Score = redteam.GateOK, 96
	if _, err = approve(r, p, "lider"); err != nil {
		t.Fatalf("a passing security test must open the gate: %v", err)
	}
}

func TestNoSecurityRequirementLeavesTheGateAsItWas(t *testing.T) {
	r := newRig()
	r.svc.cfg.RedTeam = &fakeRedTeam{g: redteam.GateResult{Required: false}}
	p := r.toProduction(t)
	if !p.Gate.Passed || len(p.Gate.Items) != 0 {
		t.Fatalf("%+v", p.Gate)
	}
}
