package api_test

import (
	"context"
	"encoding/csv"
	"strings"
	"testing"
	"time"

	"aiworkforce/backend/internal/api"
	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/chargeback"
	"aiworkforce/backend/internal/contract"
)

type cbFakeSrc struct{ depts []chargeback.Dept }

func (f *cbFakeSrc) Departments(context.Context, string) ([]chargeback.Dept, error) {
	return f.depts, nil
}
func (f *cbFakeSrc) Usage(context.Context, string, time.Time, time.Time) ([]chargeback.Use, error) {
	var out []chargeback.Use
	for _, d := range f.depts {
		out = append(out, chargeback.Use{AgentID: "ag-" + d.ID, OfficeID: d.ID, CostUSD: 2})
	}
	return out, nil
}
func (f *cbFakeSrc) AgentOffice(context.Context, string, string) string { return "" }
func (f *cbFakeSrc) AgentName(_ context.Context, _, a string) string    { return "Agente " + a }

// «Imputación»: Finanzas does everything, the business direction reads all and sets the codes, a leader reads the line of
// their department only (read only), an employee and a TI administrator get nothing; closing freezes, re-opening needs a
// reason and is audited, and the export is the closed month.
func TestChargebackPermissionsCloseAndExport(t *testing.T) {
	src := &cbFakeSrc{}
	cs := contract.NewMem()
	p := newPrivateWork(t, func(o *opts) {
		prev := o.deps
		o.deps = func(d *api.Deps) {
			prev(d)
			d.Contracts = cs
			d.Chargeback = &chargeback.Service{Store: chargeback.NewMem(), Src: src, Contracts: cs}
		}
	})
	e, owner := p.e, p.owner.AccessToken
	if err := cs.PutContract(context.Background(), contract.Contract{OrgID: p.owner.OrgID, Currency: "MXN", RatePerCostUSD: 20, OverageRule: contract.RuleBillExcess}); err != nil {
		t.Fatal(err)
	}
	src.depts = []chargeback.Dept{{ID: "general", Name: "General", Headcount: 5}, {ID: p.dep, Name: "Legal", Headcount: 2}, {ID: "otro", Name: "Otro", Headcount: 3}}

	fin := e.member(p.owner, "fin-cb@example.com", auth.RoleAdmin)
	e.json("PUT", api1+"/members/"+e.userID(fin)+"/functions", owner, map[string]any{"functions": []string{"finance"}}, 200)
	ti := e.member(p.owner, "ti-cb@example.com", auth.RoleAdmin)
	e.json("PUT", api1+"/members/"+e.userID(ti)+"/functions", owner, map[string]any{"functions": []string{"platform"}}, 200)
	biz := e.member(p.owner, "biz-cb@example.com", auth.RoleAdmin) // business + platform by default
	lead := e.member(p.owner, "lead-cb@example.com", auth.RoleMember)
	e.json("PUT", api1+"/offices/"+p.dep+"/members/"+e.userID(lead), owner, map[string]any{"role": "lead"}, 200)
	employee := e.member(p.owner, "emp-cb@example.com", auth.RoleMember)

	const period = "2020-01"
	rep := func(tok string, want int) map[string]any {
		t.Helper()
		return e.json("GET", api1+"/chargeback/report?period="+period, tok, nil, want)
	}

	// who reads what
	rep(employee, 403)
	rep(ti, 403) // an administrator who only runs the platform has nothing to do with the money
	all := rep(fin, 200)
	if all["scope"] != "all" || len(all["report"].(map[string]any)["departments"].([]any)) != 3 {
		t.Fatalf("finance sees every department: %v", all)
	}
	if rep(biz, 200)["scope"] != "all" || rep(owner, 200)["scope"] != "all" {
		t.Fatal("the business direction and the owner see all")
	}
	mine := rep(lead, 200)
	depts := mine["report"].(map[string]any)["departments"].([]any)
	if mine["scope"] != "branch" || len(depts) != 1 || depts[0].(map[string]any)["id"] != p.dep || mine["can_close"] != false || mine["can_set_centres"] != false {
		t.Fatalf("a leader reads only their own line, read only: %v", mine)
	}
	if depts[0].(map[string]any)["total"].(float64) != 40 { // 2 USD x 20
		t.Fatalf("in the contract's currency, never the cost: %v", depts[0])
	}
	for _, l := range mine["report"].(map[string]any)["lines"].([]any) {
		if l.(map[string]any)["department_id"] != p.dep {
			t.Fatalf("another department's line leaked to the leader: %v", l)
		}
	}
	if len(mine["report"].(map[string]any)["centres"].([]any)) != 0 || mine["report"].(map[string]any)["shared_pool"].(float64) != 0 {
		t.Fatalf("the leader sees nothing of the rest of the company: %v", mine["report"])
	}

	// cost centres: Finanzas and the business direction set them; a leader and an employee do not
	body := map[string]any{"code": "CC-300", "gl_account": "6100"}
	e.json("PUT", api1+"/chargeback/centres/"+p.dep, lead, body, 403)
	e.json("PUT", api1+"/chargeback/centres/"+p.dep, employee, body, 404)
	e.json("PUT", api1+"/chargeback/centres/"+p.dep, ti, body, 404)
	e.json("PUT", api1+"/chargeback/centres/"+p.dep, fin, map[string]any{"code": "mal codigo!"}, 400)
	e.json("PUT", api1+"/chargeback/centres/"+p.dep, fin, body, 200)
	e.json("PUT", api1+"/chargeback/centres/otro", biz, map[string]any{"code": "CC-400"}, 200)
	e.json("PUT", api1+"/chargeback/centres/nope", fin, body, 404)

	// the rule of the shared cost: Finanzas only
	e.json("PUT", api1+"/chargeback/rule", biz, map[string]any{"rule": "by_usage"}, 403)
	e.json("PUT", api1+"/chargeback/rule", lead, map[string]any{"rule": "by_usage"}, 403)
	e.json("PUT", api1+"/chargeback/rule", fin, map[string]any{"rule": "nope"}, 400)
	e.json("PUT", api1+"/chargeback/rule", fin, map[string]any{"rule": "by_usage"}, 200)
	got := rep(fin, 200)["report"].(map[string]any)
	if got["rule"] != "by_usage" || got["total"].(float64) != 120 {
		t.Fatalf("%v", got)
	}

	// close: Finanzas only; an open month is not exported
	if c := e.status("GET", api1+"/chargeback/periods/"+period+"/export", fin, nil); c != 409 {
		t.Fatalf("an open period is not exported = %d", c)
	}
	e.json("POST", api1+"/chargeback/periods/"+period+"/close", biz, nil, 403)
	e.json("POST", api1+"/chargeback/periods/"+period+"/close", lead, nil, 403)
	e.json("POST", api1+"/chargeback/periods/2999-01/close", fin, nil, 409) // not ended
	closed := e.json("POST", api1+"/chargeback/periods/"+period+"/close", fin, nil, 200)["report"].(map[string]any)
	if closed["status"] != "closed" || closed["total"].(float64) != 120 {
		t.Fatalf("%v", closed)
	}
	e.json("POST", api1+"/chargeback/periods/"+period+"/close", fin, nil, 409)

	// export: the closed month, CSV and JSON, for Finanzas and the business direction
	for _, tok := range []string{employee, lead, ti} {
		if c := e.status("GET", api1+"/chargeback/periods/"+period+"/export", tok, nil); c != 403 {
			t.Fatalf("export for someone who does not manage the money = %d", c)
		}
	}
	resp, raw := e.do("GET", api1+"/chargeback/periods/"+period+"/export?format=csv", biz, nil, nil)
	if resp.StatusCode != 200 || !strings.HasPrefix(resp.Header.Get("Content-Type"), "text/csv") || !strings.Contains(resp.Header.Get("Content-Disposition"), "imputacion-2020-01.csv") {
		t.Fatalf("csv: %d %v", resp.StatusCode, resp.Header)
	}
	rows, err := csv.NewReader(strings.NewReader(string(raw))).ReadAll()
	if err != nil || strings.Join(rows[0], ",") != "period,cost_centre,gl_account,department,amount,currency" || len(rows) < 3 {
		t.Fatalf("%s", raw)
	}
	found := false
	for _, r := range rows[1:] {
		if r[1] == "CC-300" && r[2] == "6100" && r[3] == "Legal" && r[5] == "MXN" {
			found = true
		}
	}
	if !found {
		t.Fatalf("the department's row has its centre, GL account and currency: %s", raw)
	}
	if _, raw := e.do("GET", api1+"/chargeback/periods/"+period+"/export?format=json", fin, nil, nil); !strings.Contains(string(raw), `"cost_centre": "CC-300"`) {
		t.Fatalf("%s", raw)
	}
	if c := e.status("GET", api1+"/chargeback/periods/"+period+"/export?format=xml", fin, nil); c != 400 {
		t.Fatalf("%d", c)
	}

	// re-open: a reason is required, only Finanzas, and it stays in the history
	e.json("POST", api1+"/chargeback/periods/"+period+"/reopen", biz, map[string]any{"reason": "una factura faltaba"}, 403)
	e.json("POST", api1+"/chargeback/periods/"+period+"/reopen", fin, map[string]any{"reason": ""}, 400)
	e.json("POST", api1+"/chargeback/periods/"+period+"/reopen", fin, map[string]any{"reason": "una factura faltaba"}, 200)
	hist := e.json("GET", api1+"/chargeback/periods", fin, nil, 200)
	log := hist["log"].([]any)
	if len(log) != 2 || len(hist["closed"].([]any)) != 0 {
		t.Fatalf("history: %v", hist)
	}
	var reason string
	for _, x := range log {
		if m := x.(map[string]any); m["action"] == "reopen" {
			reason = m["reason"].(string)
		}
	}
	if reason != "una factura faltaba" {
		t.Fatalf("the reason is kept: %v", log)
	}
	e.json("GET", api1+"/chargeback/periods", lead, nil, 403)
	if c := e.status("GET", api1+"/chargeback/periods/"+period+"/export", fin, nil); c != 409 {
		t.Fatalf("opened again, it is not exported = %d", c)
	}
}
