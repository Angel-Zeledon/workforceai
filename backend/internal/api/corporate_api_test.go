package api_test

import (
	"context"
	"strings"
	"testing"

	"aiworkforce/backend/internal/api"
	"aiworkforce/backend/internal/approvalsla"
	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/contract"
	"aiworkforce/backend/internal/deptstart"
	"aiworkforce/backend/internal/procurement"
	"aiworkforce/backend/internal/requestlib"
	"aiworkforce/backend/internal/rollout"
)

// rolloutEnv is a company with the deployment by waves, the invoices / annual budget and the approval plazos mounted.
func rolloutEnv(t *testing.T) (*privateWork, *contract.Mem) {
	t.Helper()
	cs := contract.NewMem()
	return newPrivateWork(t, func(o *opts) {
		prev := o.deps
		o.deps = func(d *api.Deps) {
			prev(d)
			d.Contracts = cs
			d.DeptStart = deptstart.NewMemStore()
			d.RequestLibrary = requestlib.NewMemStore()
			tree := &rollout.OfficesTree{Svc: d.Offices}
			rs := &rollout.Service{Store: rollout.NewMem(), Tree: tree}
			d.Corporate = &api.CorporateDeps{Rollout: rs,
				Procurement: &procurement.Service{Store: procurement.NewMem(), Contracts: cs, Tree: tree},
				ApprovalSLA: &approvalsla.Service{Store: approvalsla.NewMem(), Tree: tree}}
			d.Orch.SetUseGate(rs) // what cmd/server does: the gate is where the work starts
		}
	}), cs
}

// A department that is not in a started wave cannot be used by its people, whatever door they use; the gate opens when
// the department is ready (checklist) and its wave starts; the plan is Dirección's.
func TestRolloutWavesGateAndPermissions(t *testing.T) {
	p, _ := rolloutEnv(t)
	e, owner := p.e, p.owner.AccessToken

	// a second department, open, with an employee in it
	d2 := e.json("POST", api1+"/org/departments", owner, map[string]any{"name": "Compras"}, 201)["id"].(string)
	e.json("POST", api1+"/offices", owner, map[string]any{"department_id": d2, "visibility": "open"}, 201)
	emp2 := e.member(p.owner, "emp2-rw@example.com", auth.RoleMember)
	e.json("PUT", api1+"/offices/"+d2+"/members/"+e.userID(emp2), owner, map[string]any{"role": "member"}, 200)
	emp1 := e.member(p.owner, "emp1-rw@example.com", auth.RoleMember)
	e.json("PUT", api1+"/offices/"+p.dep+"/members/"+e.userID(emp1), owner, map[string]any{"role": "member"}, 200)
	lead := e.member(p.owner, "lead-rw@example.com", auth.RoleMember)
	e.json("PUT", api1+"/offices/"+p.dep+"/members/"+e.userID(lead), owner, map[string]any{"role": "lead"}, 200)
	ti := e.member(p.owner, "ti-rw@example.com", auth.RoleAdmin)
	e.json("PUT", api1+"/members/"+e.userID(ti)+"/functions", owner, map[string]any{"functions": []string{"platform"}}, 200)
	fin := e.member(p.owner, "fin-rw@example.com", auth.RoleAdmin)
	e.json("PUT", api1+"/members/"+e.userID(fin)+"/functions", owner, map[string]any{"functions": []string{"finance"}}, 200)

	// nothing is gated while no wave runs
	e.json("POST", api1+"/requests", emp2, map[string]any{"text": "pedido libre", "office_id": d2}, 202)

	// who plans
	e.json("GET", api1+"/rollout", emp1, nil, 403)
	e.json("POST", api1+"/rollout/waves", emp1, map[string]any{"name": "Piloto"}, 403)
	e.json("POST", api1+"/rollout/waves", fin, map[string]any{"name": "Piloto"}, 403) // finance does not plan the deployment
	w1 := e.json("POST", api1+"/rollout/waves", owner, map[string]any{"name": "Piloto", "criteria": map[string]any{"observe_days": 7}}, 201)["id"].(string)
	w2 := e.json("POST", api1+"/rollout/waves", owner, map[string]any{"name": "Segunda"}, 201)["id"].(string)
	e.json("PUT", api1+"/rollout/waves/"+w1+"/departments/"+p.dep, owner, nil, 200)
	e.json("PUT", api1+"/rollout/waves/"+w2+"/departments/"+d2, owner, nil, 200)

	// a wave does not start until its departments are ready
	e.json("POST", api1+"/rollout/waves/"+w1+"/start", owner, nil, 409)
	e.json("PUT", api1+"/rollout/departments/"+p.dep+"/readiness/rules_set", emp1, map[string]any{"done": true}, 403)
	e.json("PUT", api1+"/rollout/departments/"+p.dep+"/readiness/rules_set", lead, map[string]any{"done": true}, 200)
	e.json("PUT", api1+"/rollout/departments/"+p.dep+"/readiness/training_done", lead, map[string]any{"done": true}, 200)
	e.json("PUT", api1+"/rollout/departments/"+d2+"/readiness/training_done", lead, map[string]any{"done": true}, 403) // not their department
	e.json("PUT", api1+"/rollout/departments/"+p.dep+"/readiness/connectors_approved", lead, map[string]any{"done": true}, 403)
	e.json("POST", api1+"/rollout/waves/"+w1+"/start", owner, nil, 409) // still without the connectors
	e.json("PUT", api1+"/rollout/departments/"+p.dep+"/readiness/connectors_approved", ti, map[string]any{"done": true}, 200)
	e.json("POST", api1+"/rollout/waves/"+w2+"/start", owner, nil, 409) // wave 2 cannot go first
	e.json("POST", api1+"/rollout/waves/"+w1+"/start", emp1, nil, 403)
	e.json("POST", api1+"/rollout/waves/"+w1+"/start", owner, nil, 200)

	// the leader reads their own department only
	mine := e.json("GET", api1+"/rollout", lead, nil, 200)
	if mine["can_plan"] != false {
		t.Fatalf("a leader does not plan: %v", mine)
	}
	for _, wv := range mine["rollout"].(map[string]any)["waves"].([]any) {
		for _, d := range wv.(map[string]any)["departments"].([]any) {
			if d.(map[string]any)["dept_id"] != p.dep {
				t.Fatalf("a leader reads another department: %v", d)
			}
		}
	}

	// the gate: Legal works, Compras (wave 2, not started) is closed through every door
	e.json("POST", api1+"/requests", emp1, map[string]any{"text": "pedido de legal", "office_id": p.dep}, 202)
	closed := e.json("POST", api1+"/requests", emp2, map[string]any{"text": "pedido de compras", "office_id": d2}, 403)
	if closed["code"] != "dept_not_in_wave" || !strings.Contains(closed["error"].(string), "Compras") || strings.Contains(closed["error"].(string), "403") {
		t.Fatalf("a clear message with its code: %v", closed)
	}
	e.json("POST", api1+"/requests", emp2, map[string]any{"text": "sin decir la oficina"}, 403)               // omitting the office does not help
	e.json("POST", api1+"/requests", emp2, map[string]any{"text": "en general", "office_id": "general"}, 403) // nor naming General
	e.json("POST", api1+"/messages", emp2, map[string]any{"text": "hola", "office_id": d2}, 403)
	e.json("POST", api1+"/messages", emp2, map[string]any{"text": "hola"}, 403)
	e.json("POST", api1+"/messages", emp2, map[string]any{"text": "hola", "conversation": "agent:sales"}, 403)
	e.json("POST", api1+"/conversations/conv-sales/messages", emp2, map[string]any{"text": "hola"}, 403)
	e.json("POST", api1+"/requests", emp1, map[string]any{"text": "a otra oficina", "office_id": d2}, 403) // an open office they may enter, but its wave has not started
	// Dirección is never gated: it runs the deployment
	e.json("POST", api1+"/requests", owner, map[string]any{"text": "la dirección prueba compras", "office_id": d2}, 202)

	// go / no-go: the decision is another person's than the one who started the wave, with a reason
	e.json("POST", api1+"/rollout/waves/"+w1+"/decision", owner, map[string]any{"decision": "go", "reason": "todo bien por aquí"}, 403)
	biz := e.member(p.owner, "biz-rw@example.com", auth.RoleAdmin)
	crit := e.json("POST", api1+"/rollout/waves/"+w1+"/decision", biz, map[string]any{"decision": "go", "reason": "todo bien por aquí"}, 409)
	if crit["code"] != "criteria_not_met" {
		t.Fatalf("the figures come with the refusal: %v", crit)
	}
	e.json("POST", api1+"/rollout/waves/"+w1+"/decision", biz, map[string]any{"decision": "go", "reason": "corto", "override": true}, 400)
	done := e.json("POST", api1+"/rollout/waves/"+w1+"/decision", biz, map[string]any{"decision": "go", "reason": "decisión del comité de despliegue", "override": true}, 200)
	if done["decision"].(map[string]any)["override"] != true {
		t.Fatalf("the override is recorded: %v", done)
	}
	lead2 := e.member(p.owner, "lead2-rw@example.com", auth.RoleMember)
	e.json("PUT", api1+"/offices/"+d2+"/members/"+e.userID(lead2), owner, map[string]any{"role": "lead"}, 200)
	e.json("PUT", api1+"/rollout/departments/"+d2+"/readiness/rules_set", owner, map[string]any{"done": true}, 200)
	e.json("PUT", api1+"/rollout/departments/"+d2+"/readiness/training_done", owner, map[string]any{"done": true}, 200)
	e.json("PUT", api1+"/rollout/departments/"+d2+"/readiness/connectors_approved", ti, map[string]any{"done": true}, 200)
	e.json("POST", api1+"/rollout/waves/"+w2+"/start", owner, nil, 200)
	e.json("POST", api1+"/requests", emp2, map[string]any{"text": "ya puede", "office_id": d2}, 202)
}

// Invoices and the annual budget: Finanzas writes and approves (never the author), the business direction reads, a
// leader reads the lines of their branch, an employee gets nothing; the months of a department never exceed its year.
func TestAnnualBudgetAndInvoicePermissions(t *testing.T) {
	p, cs := rolloutEnv(t)
	e, owner := p.e, p.owner.AccessToken
	if err := cs.PutContract(context.Background(), contract.Contract{OrgID: p.owner.OrgID, Currency: "MXN", RatePerCostUSD: 20, OverageRule: contract.RuleBillExcess,
		PONumber: "PO-1", TaxID: "XAXX010101000", PaymentTermsDays: 30}); err != nil {
		t.Fatal(err)
	}
	fin1 := e.member(p.owner, "fin1-ab@example.com", auth.RoleAdmin)
	e.json("PUT", api1+"/members/"+e.userID(fin1)+"/functions", owner, map[string]any{"functions": []string{"finance"}}, 200)
	fin2 := e.member(p.owner, "fin2-ab@example.com", auth.RoleAdmin)
	e.json("PUT", api1+"/members/"+e.userID(fin2)+"/functions", owner, map[string]any{"functions": []string{"finance"}}, 200)
	emp := e.member(p.owner, "emp-ab@example.com", auth.RoleMember)
	lead := e.member(p.owner, "lead-ab@example.com", auth.RoleMember)
	e.json("PUT", api1+"/offices/"+p.dep+"/members/"+e.userID(lead), owner, map[string]any{"role": "lead"}, 200)

	e.json("GET", api1+"/invoices", emp, nil, 403)
	e.json("GET", api1+"/invoices", lead, nil, 403)
	e.json("GET", api1+"/invoices", fin1, nil, 200)
	e.json("GET", api1+"/budget/annual?year=2027", emp, nil, 403)

	months := func(v ...int64) []int64 { return append(v, make([]int64, 12-len(v))...) }
	bad := map[string]any{"start_month": 1, "total_cents": 1000000, "lines": []any{map[string]any{"dept_id": p.dep, "annual_cents": 100, "months_cents": months(70, 70)}}}
	e.json("PUT", api1+"/budget/annual/2027", fin1, bad, 400) // the months add up to more than the year
	e.json("PUT", api1+"/budget/annual/2027", emp, bad, 403)
	good := map[string]any{"start_month": 1, "total_cents": 1000000, "lines": []any{map[string]any{"dept_id": p.dep, "annual_cents": 120000}}}
	saved := e.json("PUT", api1+"/budget/annual/2027", fin1, good, 200)
	if saved["status"] != "draft" || saved["currency"] != "MXN" {
		t.Fatalf("%v", saved)
	}
	e.json("POST", api1+"/budget/annual/2027/approve", fin1, nil, 403) // the author does not approve
	e.json("POST", api1+"/budget/annual/2027/approve", emp, nil, 403)
	e.json("POST", api1+"/budget/annual/2027/approve", fin2, nil, 200)
	e.json("PUT", api1+"/budget/annual/2027", fin2, good, 409) // approved: re-open it first
	e.json("POST", api1+"/budget/annual/2027/reopen", fin2, map[string]any{"reason": "corto"}, 400)
	e.json("POST", api1+"/budget/annual/2027/reopen", fin2, map[string]any{"reason": "cambio de prioridades del año"}, 200)

	// the plazos of the approvals are Direccion's; an employee does not read them
	e.json("PUT", api1+"/approvals/sla", emp, map[string]any{"level_hours": 8}, 403)
	e.json("PUT", api1+"/approvals/sla", fin1, map[string]any{"level_hours": 8}, 403)
	e.json("PUT", api1+"/approvals/sla", owner, map[string]any{"level_hours": 8, "remind_hours": 8}, 400)
	e.json("PUT", api1+"/approvals/sla", owner, map[string]any{"level_hours": 8, "remind_hours": 4}, 200)
	e.json("GET", api1+"/approvals/sla", emp, nil, 403)
}
