package api_test

import (
	"context"
	"encoding/json"
	"net/url"
	"strings"
	"testing"

	"aiworkforce/backend/internal/api"

	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/deptstart"
)

func (e *env) dsMine(token string) []map[string]any {
	e.t.Helper()
	resp, raw := e.do("GET", api1+"/first-week", token, nil, nil)
	if resp.StatusCode != 200 {
		e.t.Fatalf("GET /first-week = %d %s", resp.StatusCode, raw)
	}
	var out struct {
		Departments []map[string]any `json:"departments"`
	}
	if err := json.Unmarshal(raw, &out); err != nil {
		e.t.Fatal(err)
	}
	return out.Departments
}

// «Tu primera semana»: a department's people see it only once the department is in a started wave; the leader sees the
// team's progress; a champion sees the board of THEIR department and of no other; success criteria come preloaded.
func TestDeptStartGatingAndScopes(t *testing.T) {
	p, _ := rolloutEnv(t)
	e, owner := p.e, p.owner.AccessToken

	d2 := e.json("POST", api1+"/org/departments", owner, map[string]any{"name": "Compras"}, 201)["id"].(string)
	e.json("POST", api1+"/offices", owner, map[string]any{"department_id": d2, "visibility": "open"}, 201)
	emp1 := e.member(p.owner, "emp1-ds@example.com", auth.RoleMember)
	emp1b := e.member(p.owner, "emp1b-ds@example.com", auth.RoleMember)
	emp2 := e.member(p.owner, "emp2-ds@example.com", auth.RoleMember)
	e.json("PUT", api1+"/offices/"+p.dep+"/members/"+e.userID(emp1), owner, map[string]any{"role": "member"}, 200)
	e.json("PUT", api1+"/offices/"+p.dep+"/members/"+e.userID(emp1b), owner, map[string]any{"role": "member"}, 200)
	e.json("PUT", api1+"/offices/"+d2+"/members/"+e.userID(emp2), owner, map[string]any{"role": "member"}, 200)

	// the type of each department; an employee cannot choose it, a bad type is refused
	e.json("PUT", api1+"/offices/"+p.dep+"/profile", emp1, map[string]any{"profession": "legal"}, 403)
	e.json("PUT", api1+"/offices/"+p.dep+"/profile", owner, map[string]any{"profession": "nope"}, 400)
	e.json("PUT", api1+"/offices/"+p.dep+"/profile", owner, map[string]any{"profession": "legal"}, 200)
	e.json("PUT", api1+"/offices/"+d2+"/profile", owner, map[string]any{"profession": "procurement"}, 200)

	// no wave has started: both are open
	if l := e.dsMine(emp2); len(l) != 1 || l[0]["available"] != true || len(l[0]["wins"].([]any)) != 5 {
		t.Fatalf("emp2 = %v", l)
	}

	// Legal's wave starts, Compras' does not
	w1 := e.json("POST", api1+"/rollout/waves", owner, map[string]any{"name": "Piloto"}, 201)["id"].(string)
	w2 := e.json("POST", api1+"/rollout/waves", owner, map[string]any{"name": "Segunda"}, 201)["id"].(string)
	_ = w2
	e.json("PUT", api1+"/rollout/waves/"+w1+"/departments/"+p.dep, owner, nil, 200)
	e.json("PUT", api1+"/rollout/waves/"+w2+"/departments/"+d2, owner, nil, 200)
	for _, it := range []string{"rules_set", "training_done", "connectors_approved"} {
		e.json("PUT", api1+"/rollout/departments/"+p.dep+"/readiness/"+it, owner, map[string]any{"done": true}, 200)
	}
	e.json("POST", api1+"/rollout/waves/"+w1+"/start", owner, nil, 200)

	l2 := e.dsMine(emp2)
	if len(l2) != 1 || l2[0]["available"] != false || l2[0]["reason"] != "not_in_wave" || len(l2[0]["wins"].([]any)) != 0 {
		t.Fatalf("a department outside its wave gets no first week: %v", l2)
	}
	e.json("POST", api1+"/first-week/"+d2+"/procurement.1", emp2, map[string]any{"done": true}, 403)
	e.json("POST", api1+"/offices/"+d2+"/practice", emp2, nil, 403)
	l1 := e.dsMine(emp1)
	if len(l1) != 1 || l1[0]["available"] != true || l1[0]["office_id"] != p.dep {
		t.Fatalf("emp1 = %v", l1)
	}

	// done-checkmarks: only valid steps of one's own department
	e.json("POST", api1+"/first-week/"+p.dep+"/legal.1", emp1, map[string]any{"done": true}, 200)
	e.json("POST", api1+"/first-week/"+p.dep+"/procurement.1", emp1, map[string]any{"done": true}, 404) // a step of another type
	e.json("POST", api1+"/first-week/"+d2+"/procurement.1", emp1, map[string]any{"done": true}, 404)    // not their department
	if l := e.dsMine(emp1); l[0]["done_count"] != float64(1) {
		t.Fatalf("done = %v", l[0]["done_count"])
	}

	// the team's progress: leader and direction yes; an employee, and people of another department, no
	team := e.json("GET", api1+"/offices/"+p.dep+"/first-week", owner, nil, 200)
	if team["available"] != true || len(team["steps"].([]any)) != 5 {
		t.Fatalf("team = %v", team)
	}
	e.json("GET", api1+"/offices/"+p.dep+"/first-week", emp1b, nil, 403)
	e.json("GET", api1+"/offices/"+p.dep+"/first-week", emp2, nil, 404)

	// champion: named by the leader, never by themselves, only inside their own department
	e.json("PUT", api1+"/offices/"+p.dep+"/champions/"+e.userID(emp1), emp1, map[string]any{"champion": true}, 403)
	e.json("PUT", api1+"/offices/"+p.dep+"/champions/"+e.userID(emp2), owner, map[string]any{"champion": true}, 400) // not a member of Legal
	e.json("PUT", api1+"/offices/"+p.dep+"/champions/"+e.userID(emp1), owner, map[string]any{"champion": true}, 200)
	e.json("GET", api1+"/offices/"+p.dep+"/champion-board", emp1, nil, 200)
	e.json("GET", api1+"/offices/"+p.dep+"/champion-board", emp1b, nil, 403) // a plain colleague
	e.json("GET", api1+"/offices/"+d2+"/champion-board", emp1, nil, 404)     // another department: it does not even exist for them
	e.json("GET", api1+"/offices/"+d2+"/success", emp1, nil, 404)
	e.json("GET", api1+"/offices/"+d2+"/champions", emp1, nil, 404)
	e.json("DELETE", api1+"/offices/"+d2+"/practice", emp1, nil, 404)
	e.json("PUT", api1+"/offices/"+p.dep+"/success/nope", owner, map[string]any{"target": 1}, 404)

	// success criteria: preloaded from the type, editable by the leader only, never a figure with no data
	crit := e.json("GET", api1+"/offices/"+p.dep+"/success", emp1, nil, 200)
	items := crit["criteria"].([]any)
	want := deptstart.CriteriaFor("legal", "es")
	if len(items) != len(want) || len(items) < 3 {
		t.Fatalf("criteria = %v", items)
	}
	first := items[0].(map[string]any)
	id := first["id"].(string)
	e.json("PUT", api1+"/offices/"+p.dep+"/success/"+id, emp1, map[string]any{"target": 3}, 403)
	got := e.json("PUT", api1+"/offices/"+p.dep+"/success/"+id, owner, map[string]any{"target": 3}, 200)
	if got["criteria"].([]any)[0].(map[string]any)["target"] != float64(3) {
		t.Fatalf("the edited target must show: %v", got)
	}
	// defaults for a pilot form: only departments the person manages
	if r := e.json("GET", api1+"/success-defaults?offices="+p.dep+","+d2, emp1, nil, 200); len(r["departments"].([]any)) != 0 {
		t.Fatalf("an employee gets no defaults: %v", r)
	}
	if r := e.json("GET", api1+"/success-defaults?offices="+p.dep+","+d2, owner, nil, 200); len(r["departments"].([]any)) != 2 {
		t.Fatalf("direction gets both: %v", r)
	}

	// removing the champion takes the board away
	e.json("PUT", api1+"/offices/"+p.dep+"/champions/"+e.userID(emp1), owner, map[string]any{"champion": false}, 200)
	e.json("GET", api1+"/offices/"+p.dep+"/champion-board", emp1, nil, 403)
}

// Practice mode: the sample files land in their own labeled folder of the department, only its people can install them,
// and one click removes them for good.
func TestDeptStartPracticeInstallAndRemove(t *testing.T) {
	p := newPrivateWork(t, func(o *opts) {
		o.drive = true
		prev := o.deps
		o.deps = func(d *api.Deps) {
			prev(d)
			ds := deptstart.NewMemStore()
			d.DeptStart = ds
			d.Orch.SetPracticeClassifier(deptstart.Classifier(ds))
		}
	})
	e, owner := p.e, p.owner.AccessToken
	emp := e.member(p.owner, "emp-pr@example.com", auth.RoleMember)
	other := e.member(p.owner, "other-pr@example.com", auth.RoleMember)
	e.json("PUT", api1+"/offices/"+p.dep+"/members/"+e.userID(emp), owner, map[string]any{"role": "member"}, 200)
	e.json("POST", api1+"/offices/"+p.dep+"/practice", emp, nil, 409) // no department type yet
	e.json("PUT", api1+"/offices/"+p.dep+"/profile", owner, map[string]any{"profession": "legal"}, 200)
	e.json("POST", api1+"/offices/"+p.dep+"/practice", other, nil, 404) // not their department
	on := e.json("POST", api1+"/offices/"+p.dep+"/practice", emp, nil, 201)
	if on["on"] != true || on["files"].(float64) < 5 {
		t.Fatalf("practice = %v", on)
	}
	path := on["path"].(string)
	l := e.json("GET", api1+"/drive/list?path="+url.QueryEscape(path), owner, nil, 200)
	if items, _ := l["files"].([]any); len(items) == 0 {
		t.Fatalf("the sample files must be in the folder: %v", l)
	}

	// the SERVER marks practice requests (the flag is a field of the request): by the sample files they name, not by a tag
	sample := ""
	for _, f := range l["files"].([]any) {
		if n := f.(map[string]any)["name"].(string); strings.HasSuffix(n, ".csv") {
			sample = n
		}
	}
	e.json("POST", api1+"/requests", emp, map[string]any{"text": "Revisa " + sample, "office_id": p.dep}, 202)
	e.json("POST", api1+"/requests", emp, map[string]any{"text": "[Práctica] revisa el contrato real de verdad", "office_id": p.dep}, 202)
	reqs, err := e.store.ListRequests(context.Background(), p.owner.OrgID)
	if err != nil {
		t.Fatal(err)
	}
	practice, real := 0, 0
	for _, q := range reqs {
		if strings.Contains(q.Text, sample) && q.Practice {
			practice++
		}
		if strings.HasPrefix(q.Text, "[Práctica]") && !q.Practice {
			real++
		}
	}
	if practice != 1 || real != 1 {
		t.Fatalf("practice = %d (want 1), tagged-but-real = %d (want 1): %+v", practice, real, reqs)
	}
	e.json("DELETE", api1+"/offices/"+p.dep+"/practice", other, nil, 404)
	off := e.json("DELETE", api1+"/offices/"+p.dep+"/practice", owner, nil, 200)
	if off["on"] != false {
		t.Fatalf("removed = %v", off)
	}
	if st := e.json("GET", api1+"/offices/"+p.dep+"/practice", emp, nil, 200); st["on"] != false {
		t.Fatalf("state = %v", st)
	}
}

// A champion curates THEIR department's request library (publishes what is proposed) and no other's.
func TestDeptStartChampionLibraryScope(t *testing.T) {
	p, _ := rolloutEnv(t)
	e, owner := p.e, p.owner.AccessToken
	d2 := e.json("POST", api1+"/org/departments", owner, map[string]any{"name": "Compras"}, 201)["id"].(string)
	e.json("POST", api1+"/offices", owner, map[string]any{"department_id": d2, "visibility": "open"}, 201)
	champ := e.member(p.owner, "champ-dl@example.com", auth.RoleMember)
	e.json("PUT", api1+"/offices/"+d2+"/members/"+e.userID(champ), owner, map[string]any{"role": "member"}, 200)
	req := func(office string) map[string]any {
		return map[string]any{"title": "Resumen {{mes}}", "text": "Resume lo de {{mes}}", "office_id": office}
	}
	e.json("POST", api1+"/request-library", champ, req(d2), 403) // not a champion yet
	e.json("PUT", api1+"/offices/"+d2+"/champions/"+e.userID(champ), owner, map[string]any{"champion": true}, 200)
	item := e.json("POST", api1+"/request-library", champ, req(d2), 201)
	id := item["id"].(string)
	// the champion's own screen lists exactly their department
	co := e.json("GET", api1+"/champion-offices", champ, nil, 200)["offices"].([]any)
	if len(co) != 1 || co[0].(map[string]any)["office_id"] != d2 {
		t.Fatalf("champion offices = %v", co)
	}
	if other := e.json("GET", api1+"/champion-offices", owner, nil, 200)["offices"].([]any); len(other) != 0 {
		t.Fatalf("direction is not a champion: %v", other)
	}
	// «Retirar» is reversible; a colleague who is not champion can do neither
	colleague := e.member(p.owner, "colleague-dl@example.com", auth.RoleMember)
	e.json("PUT", api1+"/offices/"+d2+"/members/"+e.userID(colleague), owner, map[string]any{"role": "member"}, 200)
	e.json("DELETE", api1+"/request-library/"+id, colleague, nil, 403)
	if got := e.json("DELETE", api1+"/request-library/"+id, champ, nil, 200); got["status"] != "archived" {
		t.Fatalf("retired = %v", got)
	}
	e.json("POST", api1+"/request-library/"+id+"/restore", colleague, nil, 404) // a retired request does not exist for them
	e.json("POST", api1+"/request-library/"+id+"/restore", champ, nil, 200)
	e.json("POST", api1+"/request-library/"+id+"/restore", champ, nil, 409) // it is not retired any more
	e.json("POST", api1+"/request-library", champ, req(p.dep), 403)         // another department
	e.json("POST", api1+"/request-library", champ, req("general"), 403)     // nor the company's
}
