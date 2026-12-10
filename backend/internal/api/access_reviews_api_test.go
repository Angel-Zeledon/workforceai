package api_test

import (
	"encoding/csv"
	"strings"
	"testing"
	"time"

	"aiworkforce/backend/internal/accessreview"
	"aiworkforce/backend/internal/api"
	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/directory"
)

// Access reviews over HTTP: compliance opens, follows and exports; a leader sees and answers only their own lines and
// never their own access; an employee and the business direction get what each is entitled to; the evidence export is
// compliance only and cannot be turned into a formula in a spreadsheet.
func TestAccessReviewsPermissionsDecisionsAndExport(t *testing.T) {
	p := newPrivateWork(t, func(o *opts) {
		prev := o.deps
		o.deps = func(d *api.Deps) {
			prev(d)
			d.AccessReviews = &accessreview.Service{Store: accessreview.NewMemStore(), Offices: d.Offices}
		}
	})
	e, owner := p.e, p.owner.AccessToken

	cumpl := e.member(p.owner, "cumpl-ar@example.com", auth.RoleAdmin)
	e.json("PUT", api1+"/members/"+e.userID(cumpl)+"/functions", owner, map[string]any{"functions": []string{"compliance"}}, 200)
	biz := e.member(p.owner, "biz-ar@example.com", auth.RoleAdmin) // business + platform by default
	lead := e.member(p.owner, "lead-ar@example.com", auth.RoleMember)
	emp := e.member(p.owner, "emp-ar@example.com", auth.RoleMember)
	other := e.member(p.owner, "other-ar@example.com", auth.RoleMember)
	e.json("PUT", api1+"/offices/"+p.dep+"/members/"+e.userID(lead), owner, map[string]any{"role": "lead"}, 200)
	e.json("PUT", api1+"/offices/"+p.dep+"/members/"+e.userID(emp), owner, map[string]any{"role": "member"}, 200)

	deadline := time.Now().UTC().AddDate(0, 0, 10).Format("2006-01-02")
	body := map[string]any{"name": "Revisión Q4", "scope_office": p.dep, "deadline": deadline, "on_expire": "escalate"}

	// who may open a campaign
	e.json("POST", api1+"/access-reviews", emp, body, 403)
	e.json("POST", api1+"/access-reviews", lead, body, 403)
	e.json("POST", api1+"/access-reviews", cumpl, map[string]any{"name": "x", "deadline": "ayer"}, 400)
	e.json("POST", api1+"/access-reviews", cumpl, map[string]any{"name": "x", "deadline": "2001-01-01"}, 400)
	c := e.json("POST", api1+"/access-reviews", cumpl, body, 201)
	id := c["id"].(string)
	if c["status"] != "open" || c["scope_label"] != "Legal" {
		t.Fatalf("campaign = %v", c)
	}

	// what each person sees
	all := e.json("GET", api1+"/access-reviews", cumpl, nil, 200)
	if all["can_manage"] != true || all["can_export"] != true || len(all["campaigns"].([]any)) != 1 {
		t.Fatalf("compliance list = %v", all)
	}
	if b := e.json("GET", api1+"/access-reviews", biz, nil, 200); b["can_manage"] != true || b["can_export"] != false {
		t.Fatalf("business list = %v", b)
	}
	if l := e.json("GET", api1+"/access-reviews", emp, nil, 200); l["can_manage"] != false || len(l["campaigns"].([]any)) != 0 {
		t.Fatalf("an employee sees campaigns: %v", l)
	}
	e.json("GET", api1+"/access-reviews/"+id, emp, nil, 404) // does not even learn it exists
	e.json("GET", api1+"/access-reviews/"+id, other, nil, 404)
	if d := e.json("GET", api1+"/access-reviews/"+id, cumpl, nil, 200); d["total"].(float64) < 3 {
		t.Fatalf("detail = %v", d)
	}

	// the lines of the leader: the employee (to review) — and never the leader's own
	// Legal has two leaders (its head and the one added here): the one the campaign picked first reviews the employee
	ldr, otherLeader := p.ana, lead
	if lineReviewer(t, e, cumpl, id, e.userID(emp)) == e.userID(lead) {
		ldr, otherLeader = lead, p.ana
	}
	mine := e.json("GET", api1+"/access-reviews/mine", ldr, nil, 200)["campaigns"].([]any)
	if len(mine) != 1 {
		t.Fatalf("mine = %v", mine)
	}
	var empLine, ownLine string
	for _, ln := range mine[0].(map[string]any)["items"].([]any) {
		it := ln.(map[string]any)
		switch it["subject_id"] {
		case e.userID(emp):
			empLine = it["id"].(string)
		case e.userID(ldr):
			ownLine = it["id"].(string)
		}
	}
	if empLine == "" || ownLine != "" {
		t.Logf("lead=%s emp=%s items=%v", e.userID(lead), e.userID(emp), e.json("GET", api1+"/access-reviews/"+id+"/items", cumpl, nil, 200))
		t.Fatalf("the leader must review the employee and never themself: emp=%q own=%q", empLine, ownLine)
	}

	// who may decide
	e.json("POST", api1+"/access-reviews/items/"+empLine+"/decision", emp, map[string]any{"decision": "certify"}, 403)
	e.json("POST", api1+"/access-reviews/items/"+empLine+"/decision", other, map[string]any{"decision": "certify"}, 403)
	e.json("POST", api1+"/access-reviews/items/"+empLine+"/decision", otherLeader, map[string]any{"decision": "certify"}, 403) // another leader of the same department
	e.json("POST", api1+"/access-reviews/items/"+empLine+"/decision", cumpl, map[string]any{"decision": "certify"}, 403)
	e.json("POST", api1+"/access-reviews/items/"+empLine+"/decision", ldr, map[string]any{"decision": "maybe"}, 400)
	done := e.json("POST", api1+"/access-reviews/items/"+empLine+"/decision", ldr, map[string]any{"decision": "revoke", "comment": "=HYPERLINK(\"http://x\")"}, 200)
	if done["status"] != "revoked" || done["decided_by"] != e.userID(ldr) {
		t.Fatalf("decision = %v", done)
	}
	e.json("POST", api1+"/access-reviews/items/"+empLine+"/decision", ldr, map[string]any{"decision": "certify"}, 409) // replay
	// the revocation really took the access away
	for _, o := range e.json("GET", api1+"/offices", owner, nil, 200)["offices"].([]any) {
		off := o.(map[string]any)
		if off["id"] != p.dep {
			continue
		}
		for _, m := range off["members"].([]any) {
			if m.(map[string]any)["user_id"] == e.userID(emp) {
				t.Fatalf("the employee is still in the department: %v", off["members"])
			}
		}
	}

	// reassigning is compliance's
	e.json("POST", api1+"/access-reviews/items/"+ownLineOf(t, e, cumpl, id, e.userID(ldr))+"/reassign", biz, map[string]any{"reviewer_id": e.userID(emp)}, 403)
	e.json("POST", api1+"/access-reviews/items/"+ownLineOf(t, e, cumpl, id, e.userID(ldr))+"/reassign", cumpl, map[string]any{"reviewer_id": e.userID(ldr)}, 400)

	// the evidence: compliance only, csv or json, formulas neutralized
	e.json("GET", api1+"/access-reviews/"+id+"/export", biz, nil, 403)
	e.json("GET", api1+"/access-reviews/"+id+"/export", lead, nil, 403)
	resp, raw := e.do("GET", api1+"/access-reviews/"+id+"/export", cumpl, nil, nil)
	if resp.StatusCode != 200 || !strings.HasPrefix(resp.Header.Get("Content-Type"), "text/csv") {
		t.Fatalf("export = %d %s", resp.StatusCode, resp.Header.Get("Content-Type"))
	}
	rows, err := csv.NewReader(strings.NewReader(strings.TrimPrefix(string(raw), "\xEF\xBB\xBF"))).ReadAll()
	if err != nil || len(rows) < 4 {
		t.Fatalf("csv = %v %v", rows, err)
	}
	if strings.Contains(string(raw), ",=HYPERLINK") || !strings.Contains(string(raw), "'=HYPERLINK") {
		t.Fatalf("a comment can become a formula in the spreadsheet:\n%s", raw)
	}
	if j := e.json("GET", api1+"/access-reviews/"+id+"/export?format=json", cumpl, nil, 200); len(j["items"].([]any)) != len(rows)-1 {
		t.Fatalf("json export = %v", j)
	}

	// closing: compliance only; afterwards nobody decides
	e.json("POST", api1+"/access-reviews/"+id+"/close", lead, nil, 403)
	if cl := e.json("POST", api1+"/access-reviews/"+id+"/close", cumpl, nil, 200); cl["status"] != "closed" {
		t.Fatalf("close = %v", cl)
	}
	e.json("POST", api1+"/access-reviews/items/"+empLine+"/decision", ldr, map[string]any{"decision": "certify"}, 409)
}

// ownLineOf finds the line about a person in a campaign (as compliance sees them all).
func ownLineOf(t *testing.T, e *env, token, campaign, subject string) string {
	t.Helper()
	items := e.json("GET", api1+"/access-reviews/"+campaign+"/items", token, nil, 200)["items"].([]any)
	for _, x := range items {
		it := x.(map[string]any)
		if it["subject_id"] == subject && it["kind"] == "member" {
			return it["id"].(string)
		}
	}
	t.Fatalf("no line for %s", subject)
	return ""
}

// The directory API is for the platform administration (TI) only and refuses what does not make sense.
func TestDirectoryAPIPermissions(t *testing.T) {
	p := newPrivateWork(t, func(o *opts) {
		prev := o.deps
		o.deps = func(d *api.Deps) {
			prev(d)
			d.Directory = &directory.Service{Store: directory.NewMemStore(), Offices: d.Offices}
		}
	})
	e, owner := p.e, p.owner.AccessToken
	ti := e.member(p.owner, "ti-dir@example.com", auth.RoleAdmin)
	e.json("PUT", api1+"/members/"+e.userID(ti)+"/functions", owner, map[string]any{"functions": []string{"platform"}}, 200)
	fin := e.member(p.owner, "fin-dir@example.com", auth.RoleAdmin)
	e.json("PUT", api1+"/members/"+e.userID(fin)+"/functions", owner, map[string]any{"functions": []string{"finance"}}, 200)
	emp := e.member(p.owner, "emp-dir@example.com", auth.RoleMember)

	for _, tok := range []string{emp, fin} {
		e.json("GET", api1+"/directory", tok, nil, 403)
		e.json("PUT", api1+"/directory/mappings", tok, map[string]any{"label": "Legal", "office_id": p.dep}, 403)
	}
	e.json("PUT", api1+"/directory/settings", ti, map[string]any{"department_claim": "department", "manager_claim": "manager_email"}, 200)
	e.json("PUT", api1+"/directory/settings", ti, map[string]any{"department_claim": "not valid!"}, 400)
	e.json("PUT", api1+"/directory/mappings", ti, map[string]any{"label": "Departamento Legal", "office_id": p.dep}, 200)
	e.json("PUT", api1+"/directory/mappings", ti, map[string]any{"label": "x", "office_id": "general"}, 400)
	e.json("PUT", api1+"/directory/mappings", ti, map[string]any{"label": "x", "office_id": "no-such-office"}, 400)
	got := e.json("GET", api1+"/directory", ti, nil, 200)
	if len(got["mappings"].([]any)) != 1 || got["settings"].(map[string]any)["department_claim"] != "department" {
		t.Fatalf("directory = %v", got)
	}
	e.json("DELETE", api1+"/directory/mappings/departamento%20legal", ti, nil, 204)
	e.json("DELETE", api1+"/directory/mappings/departamento%20legal", ti, nil, 404)
}

// lineReviewer is who the campaign assigned the person's line to.
func lineReviewer(t *testing.T, e *env, token, campaign, subject string) string {
	t.Helper()
	for _, x := range e.json("GET", api1+"/access-reviews/"+campaign+"/items", token, nil, 200)["items"].([]any) {
		if it := x.(map[string]any); it["subject_id"] == subject && it["kind"] == "member" {
			return it["reviewer_id"].(string)
		}
	}
	t.Fatalf("no line for %s", subject)
	return ""
}
