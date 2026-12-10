package api_test

import (
	"testing"

	"aiworkforce/backend/internal/api"
	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/events"
)

// The people who feed the controls of collections and onboarding: anybody can flag a dispute or register a client
// (flagging is the safe direction), but credit is approved by finance, a sanctions coincidence is decided by
// compliance and the lists are loaded by compliance; the registrant never approves the credit of their own client.
func TestFinControlsEndpointsPermissionsAndSeparation(t *testing.T) {
	var sod *application.SoD
	e := newEnv(t, opts{auth: true, deps: func(d *api.Deps) {
		rec := &application.Recorder{OrgID: d.Cfg.OrgID, Store: d.Store, Pub: events.LocalBus{Hub: d.Hub}, Log: d.Log}
		sod = &application.SoD{Rec: rec, OrgID: d.Cfg.OrgID}
		d.SoD = sod
	}})
	owner := e.register("owner-fin@example.com", "OwnerFin")
	fin := e.member(owner, "fin-fin@example.com", auth.RoleAdmin)
	e.json("PUT", api1+"/members/"+e.userID(fin)+"/functions", owner.AccessToken, map[string]any{"functions": []string{"finance"}}, 200)
	comp := e.member(owner, "comp-fin@example.com", auth.RoleAdmin)
	e.json("PUT", api1+"/members/"+e.userID(comp)+"/functions", owner.AccessToken, map[string]any{"functions": []string{"compliance"}}, 200)
	seller := e.member(owner, "seller-fin@example.com", auth.RoleMember)

	// a seller registers a client and validates its fiscal data (format only, and it says so)
	e.json("POST", api1+"/customers", seller, map[string]any{"name": "Acme S.A. de C.V.", "country": "MX", "tax_id": "ACM010203AB1"}, 200)
	bad := e.json("POST", api1+"/customers/fiscal", seller, map[string]any{"name": "Acme", "rfc": "ACM010203AB1", "regime": "605", "postal_code": "06600"}, 200)
	if bad["valid"] != false || bad["level"] != "format_only" {
		t.Fatalf("fiscal: %+v", bad)
	}
	e.json("POST", api1+"/customers/fiscal", seller, map[string]any{"name": "Acme", "rfc": "ACM010203AB1", "regime": "601", "postal_code": "06600"}, 200)

	// credit: not the seller, not compliance, yes finance
	body := map[string]any{"name": "Acme", "amount": 50000, "currency": "MXN"}
	e.json("POST", api1+"/customers/credit", seller, body, 403)
	e.json("POST", api1+"/customers/credit", comp, body, 403)
	e.json("POST", api1+"/customers/credit", fin, body, 200)

	// the lists and the decision about a coincidence: compliance only
	lists := map[string]any{"lists": []map[string]any{{"name": "Lista interna", "kind": "sanctions", "version": "2026-12", "entries": []map[string]any{{"name": "Acme SA de CV"}}}}}
	e.json("PUT", api1+"/screening/lists", seller, lists, 403)
	e.json("PUT", api1+"/screening/lists", fin, lists, 403)
	e.json("PUT", api1+"/screening/lists", comp, lists, 200)
	sc := e.json("POST", api1+"/customers/screen", fin, map[string]any{"name": "Acme"}, 200)
	if sc["status"] != "potential_match" {
		t.Fatalf("screen: %+v", sc)
	}
	res := map[string]any{"name": "Acme", "decision": "cleared", "note": "otro RFC y otro domicilio: no es la misma empresa"}
	e.json("POST", api1+"/customers/screening/resolve", fin, res, 403)
	e.json("POST", api1+"/customers/screening/resolve", comp, res, 200)
	got := e.json("GET", api1+"/customers", owner.AccessToken, nil, 200)
	cs, _ := got["customers"].([]any)
	if len(cs) != 1 || cs[0].(map[string]any)["readiness"].(map[string]any)["ready"] != true {
		t.Fatalf("the client is ready: %+v", got)
	}

	// disputes: anybody flags, finance resolves
	e.json("POST", api1+"/receivables/disputes", seller, map[string]any{"invoice": "F-1001", "customer": "Acme", "reason": "monto mal facturado"}, 200)
	e.json("POST", api1+"/receivables/disputes/F-1001/resolve", seller, map[string]any{"note": "nota de crédito emitida"}, 403)
	e.json("POST", api1+"/receivables/disputes/F-1001/resolve", fin, map[string]any{"note": "nota de crédito emitida"}, 200)
	e.json("POST", api1+"/receivables/promises", seller, map[string]any{"invoice": "F-1002", "date": "2027-01-15", "amount": 100}, 403)
	e.json("POST", api1+"/receivables/promises", fin, map[string]any{"invoice": "F-1002", "customer": "Acme", "date": "2027-01-15", "amount": 100}, 200)
	e.json("POST", api1+"/receivables/promises", fin, map[string]any{"invoice": "F-1003", "date": "15/01/2027", "amount": 100}, 400)

	// the hiring rules: business, compliance or finance, not a member
	e.json("PUT", api1+"/fin/config", seller, map[string]any{"hiring": map[string]any{"posting_range_countries": []string{"ES"}}}, 403)
	e.json("PUT", api1+"/fin/config", comp, map[string]any{"hiring": map[string]any{"posting_range_countries": []string{"ES"}}}, 200)
	e.json("PUT", api1+"/fin/config", comp, map[string]any{"hiring": map[string]any{"posting_range_countries": []string{"ESP"}}}, 400)
}
