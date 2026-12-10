package api_test

import (
	"strings"
	"testing"

	"aiworkforce/backend/internal/api"
	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/piimode"
)

// Personal data of a department end to end: the owner (who holds every function) changes it, the leader of the
// department sees it and can only ask for a change, an employee sees it and can neither, a private department is
// closed, and every change and request is audited with old -> new.
func TestPIIModeEndToEnd(t *testing.T) {
	p := newOfficeApprovals(t, func(o *opts) {
		o.v2 = true // d.Rec: the audit trail
		prev := o.deps
		o.deps = func(d *api.Deps) {
			if prev != nil {
				prev(d)
			}
			d.PIIMode = &piimode.Service{Store: piimode.NewMemStore(), Offices: d.Offices}
		}
	})
	e := p.e
	emp := e.member(p.owner, "emp-pii@example.com", auth.RoleMember)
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
	path := func(office string) string { return api1 + "/offices/" + office + "/pii-mode" }

	// the default is protected
	v := e.json("GET", path(legal), emp, nil, 200)
	if v["mode"] != "mask" || v["can_change"] != false || v["can_request"] != false {
		t.Fatalf("employee view = %v", v)
	}
	if v := e.json("GET", path(legal), p.ana, nil, 200); v["can_request"] != true || v["can_change"] != false {
		t.Fatalf("leader view = %v", v)
	}
	e.json("GET", path(privada), emp, nil, 404)

	// who may change
	e.json("PUT", path(legal), emp, map[string]any{"mode": "allow"}, 403)
	e.json("PUT", path(legal), p.ana, map[string]any{"mode": "allow"}, 403)
	e.json("PUT", path(legal), p.owner.AccessToken, map[string]any{"mode": "nope"}, 400)
	got := e.json("PUT", path(legal), p.owner.AccessToken, map[string]any{"mode": "allow"}, 200)
	if got["mode"] != "allow" || got["can_change"] != true {
		t.Fatalf("after the change = %v", got)
	}
	if v := e.json("GET", path(legal), emp, nil, 200); v["mode"] != "allow" {
		t.Fatalf("employee does not see the change = %v", v)
	}

	// who may ask
	e.json("POST", path(legal)+"/request", emp, map[string]any{"mode": "mask"}, 403)
	e.json("POST", path(legal)+"/request", p.ana, map[string]any{"mode": "nope"}, 400)
	e.json("POST", path(legal)+"/request", p.ana, map[string]any{"mode": "mask", "note": "ya no hay nómina"}, 202)
	if v := e.json("GET", path(legal), p.ana, nil, 200); v["mode"] != "allow" {
		t.Fatalf("a request must not change anything = %v", v)
	}

	// audited: who, when (the audit entry), old -> new
	_, raw := e.do("GET", api1+"/audit?type=pii_mode.changed", p.owner.AccessToken, nil, nil)
	s := string(raw)
	if !strings.Contains(s, "pii_mode.changed") || !strings.Contains(s, `"old":"mask"`) || !strings.Contains(s, `"new":"allow"`) {
		t.Errorf("change not audited with old -> new: %s", s)
	}
	_, raw = e.do("GET", api1+"/audit?type=pii_mode.requested", p.owner.AccessToken, nil, nil)
	if !strings.Contains(string(raw), "pii_mode.requested") {
		t.Errorf("request not audited: %s", raw)
	}
}
