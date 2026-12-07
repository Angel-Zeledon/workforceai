package api_test

import (
	"strings"
	"testing"

	"aiworkforce/backend/internal/api"
	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/houserules"
)

func withHouseRules(d *api.Deps) {
	d.HouseRules = &houserules.Service{Store: houserules.NewMemStore(), Offices: d.Offices}
}

// "Cómo trabajamos" end to end: direction writes the company's and any department's, the responsible writes only
// theirs, an employee reads what applies to them, a private department stays closed, and every change is audited.
func TestHouseRulesEndToEnd(t *testing.T) {
	p := newOfficeApprovals(t, func(o *opts) {
		o.v2 = true // d.Rec: the audit trail
		prev := o.deps
		o.deps = func(d *api.Deps) {
			if prev != nil {
				prev(d)
			}
			withHouseRules(d)
		}
	})
	e := p.e
	emp := e.member(p.owner, "emp-hr@example.com", auth.RoleMember)
	var legal, privada string
	for _, o := range e.json("GET", api1+"/offices", p.owner.AccessToken, nil, 200)["offices"].([]any) {
		row := o.(map[string]any)
		switch row["name"] {
		case "Legal":
			legal = row["id"].(string)
		case "Privada":
			privada = row["id"].(string)
		}
	}
	if legal == "" || privada == "" {
		t.Fatalf("offices not found: legal=%q privada=%q", legal, privada)
	}
	put := func(token, scope, ref, body string, want int) {
		t.Helper()
		if c := e.status("PUT", api1+"/rules", token, map[string]any{"scope": scope, "ref": ref, "body": body}); c != want {
			t.Fatalf("PUT /rules %s %s = %d, want %d", scope, ref, c, want)
		}
	}

	put(p.owner.AccessToken, "company", "", "Firma siempre como Equipo Acme.", 200)
	put(p.ana, "company", "", "x", 403)
	put(emp, "company", "", "x", 403)
	put(p.ana, "office", legal, "Cita siempre la cláusula.", 200)
	put(emp, "office", legal, "x", 403)
	put(p.ana, "office", privada, "x", 404)
	put(p.owner.AccessToken, "office", privada, "Solo para RR. HH.", 200)
	put(p.owner.AccessToken, "company", "", strings.Repeat("a", houserules.MaxChars+1), 400)

	// the employee reads the company's and Legal's, read-only; Privada is closed to them
	c := e.json("GET", api1+"/rules?scope=company", emp, nil, 200)
	if c["body"] != "Firma siempre como Equipo Acme." || c["can_write"] != false || c["max_chars"] != float64(houserules.MaxChars) {
		t.Fatalf("company view = %v", c)
	}
	l := e.json("GET", api1+"/rules?scope=office&ref="+legal, emp, nil, 200)
	if l["body"] != "Cita siempre la cláusula." || l["can_write"] != false || l["author_name"] == "" {
		t.Fatalf("office view = %v", l)
	}
	if got := e.json("GET", api1+"/rules?scope=office&ref="+legal, p.ana, nil, 200); got["can_write"] != true {
		t.Fatalf("the responsible cannot write: %v", got)
	}
	e.json("GET", api1+"/rules?scope=office&ref="+privada, emp, nil, 404)
	e.json("GET", api1+"/rules?scope=office&ref="+privada, p.ana, nil, 404)

	// history: who may change it sees it; going back is a new version
	put(p.owner.AccessToken, "office", legal, "Cita la cláusula y el artículo.", 200)
	e.json("GET", api1+"/rules/history?scope=office&ref="+legal, emp, nil, 403)
	hist := e.list(api1+"/rules/history?scope=office&ref="+legal, p.ana)
	if len(hist) != 2 || hist[0]["version"] != float64(2) || hist[1]["author_name"] == "" {
		t.Fatalf("history = %v", hist)
	}
	e.json("POST", api1+"/rules/restore", emp, map[string]any{"scope": "office", "ref": legal, "version": 1}, 403)
	r := e.json("POST", api1+"/rules/restore", p.ana, map[string]any{"scope": "office", "ref": legal, "version": 1}, 200)
	if r["version"] != float64(3) || r["body"] != "Cita siempre la cláusula." || r["restored_from"] != float64(1) {
		t.Fatalf("restore = %v", r)
	}

	// the audit trail says who changed what
	for _, action := range []string{"house_rules.saved", "house_rules.restored"} {
		_, raw := e.do("GET", api1+"/audit?type="+action, p.owner.AccessToken, nil, nil)
		if !strings.Contains(string(raw), action) {
			t.Errorf("no %s in the audit: %s", action, raw)
		}
	}
}
