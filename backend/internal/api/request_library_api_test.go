package api_test

import (
	"encoding/json"
	"net/url"
	"testing"

	"aiworkforce/backend/internal/api"
	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/requestlib"
)

func rlDeps(d *api.Deps) {
	withOffices(d)
	d.RequestLibrary = requestlib.NewMemStore()
}

// rlList reads the library as a person and returns the titles it shows (sorted by creation).
func (e *env) rlList(token, query string) []map[string]any {
	e.t.Helper()
	resp, raw := e.do("GET", api1+"/request-library"+query, token, nil, nil)
	if resp.StatusCode != 200 {
		e.t.Fatalf("GET /request-library%s = %d %s", query, resp.StatusCode, raw)
	}
	var out []map[string]any
	if err := json.Unmarshal(raw, &out); err != nil {
		e.t.Fatal(err)
	}
	return out
}

func rlHas(l []map[string]any, title string) bool {
	for _, it := range l {
		if it["title"] == title {
			return true
		}
	}
	return false
}

// Ventas (open, led by ana, with luis) and Legal (private, led by marta, with beto). The owner is direction.
func TestRequestLibraryRulesOverHTTP(t *testing.T) {
	e := newEnv(t, opts{auth: true, orgchart: true, deps: rlDeps})
	owner := e.register("owner-rl@example.com", "OwnerRL")
	ana := e.member(owner, "ana-rl@example.com", auth.RoleMember)
	luis := e.member(owner, "luis-rl@example.com", auth.RoleMember)
	marta := e.member(owner, "marta-rl@example.com", auth.RoleMember)
	beto := e.member(owner, "beto-rl@example.com", auth.RoleMember)
	anaID, luisID, martaID, betoID := e.userID(ana), e.userID(luis), e.userID(marta), e.userID(beto)
	office := func(name, vis, lead string, members ...string) string {
		dep := e.json("POST", api1+"/org/departments", owner.AccessToken, map[string]any{"name": name, "head": map[string]any{"kind": "person", "id": lead}}, 201)
		id := dep["id"].(string)
		for _, m := range members {
			e.json("PUT", api1+"/org/people/"+m, owner.AccessToken, map[string]any{"department_id": id}, 200)
		}
		e.json("POST", api1+"/offices", owner.AccessToken, map[string]any{"department_id": id, "visibility": vis}, 201)
		return id
	}
	ventas := office("Ventas", "open", anaID, luisID)
	legal := office("Legal", "private", martaID, betoID)
	req := func(title, office string) map[string]any {
		m := map[string]any{"title": title, "text": "Resume el contrato de {{cliente}} del mes de {{mes}}"}
		if office != "" {
			m["office_id"] = office
		}
		return m
	}

	// validation
	e.json("POST", api1+"/request-library", luis, map[string]any{"title": " ", "text": "x"}, 400)
	e.json("POST", api1+"/request-library", luis, map[string]any{"title": "x", "text": ""}, 400)

	// the lead publishes for their department; another department's lead and a plain employee cannot
	pub := e.json("POST", api1+"/request-library", ana, req("Contrato Ventas", ventas), 201)
	if pub["status"] != "published" || len(pub["fields"].([]any)) != 2 {
		t.Fatalf("published = %v", pub)
	}
	e.json("POST", api1+"/request-library", ana, req("No es mío", legal), 403)
	e.json("POST", api1+"/request-library", luis, req("Sin permiso", ventas), 403)
	e.json("POST", api1+"/request-library", ana, req("A toda la empresa", "general"), 403)
	e.json("POST", api1+"/request-library", ana, req("Oficina inventada", "nope"), 403)

	// direction publishes for the company and for any department (a private one it does not belong to stays out)
	gen := e.json("POST", api1+"/request-library", owner.AccessToken, req("Para todos", "general"), 201)
	e.json("POST", api1+"/request-library", owner.AccessToken, req("Direccion en Ventas", ventas), 201)
	e.json("POST", api1+"/request-library", owner.AccessToken, req("Direccion en Legal", legal), 403)
	e.json("POST", api1+"/request-library", marta, req("Contrato Legal", legal), 201)

	// private office: only its members see its requests, direction included; the company's is for everybody
	for who, tok := range map[string]string{"beto": beto, "marta": marta} {
		if !rlHas(e.rlList(tok, ""), "Contrato Legal") {
			t.Fatalf("%s must see Legal's request", who)
		}
	}
	for who, tok := range map[string]string{"luis": luis, "ana": ana, "owner": owner.AccessToken} {
		l := e.rlList(tok, "")
		if rlHas(l, "Contrato Legal") || !rlHas(l, "Para todos") {
			t.Fatalf("%s sees %v", who, l)
		}
		if rlHas(e.rlList(tok, "?manage=1"), "Contrato Legal") {
			t.Fatalf("%s manages Legal's library", who)
		}
	}
	if rlHas(e.rlList(beto, ""), "Contrato Ventas") || !rlHas(e.rlList(luis, ""), "Contrato Ventas") {
		t.Fatal("Ventas' request must reach Ventas and nobody else")
	}
	// ...and a hidden one answers 404 on every route
	legalID := ""
	for _, it := range e.rlList(marta, "") {
		if it["title"] == "Contrato Legal" {
			legalID = it["id"].(string)
		}
	}
	for _, tok := range []string{luis, owner.AccessToken} {
		e.json("POST", api1+"/request-library/"+legalID+"/use", tok, nil, 404)
		e.json("PUT", api1+"/request-library/"+legalID, tok, req("x", ""), 404)
		e.json("POST", api1+"/request-library/"+legalID+"/publish", tok, nil, 404)
		e.json("DELETE", api1+"/request-library/"+legalID, tok, nil, 404)
	}

	// search
	if l := e.rlList(luis, "?q="+url.QueryEscape("TODOS")); len(l) != 1 || l[0]["title"] != "Para todos" {
		t.Fatalf("search = %v", l)
	}

	// an employee keeps a private one: nobody else sees it; proposing keeps it unusable until the lead publishes
	mine := e.json("POST", api1+"/request-library", luis, req("Mi pedido", ""), 201)
	id := mine["id"].(string)
	if mine["status"] != "private" || rlHas(e.rlList(ana, ""), "Mi pedido") || rlHas(e.rlList(ana, "?manage=1"), "Mi pedido") {
		t.Fatalf("private = %v", mine)
	}
	e.json("POST", api1+"/request-library/"+id+"/propose", luis, map[string]any{"office_id": legal}, 403) // not a member of Legal
	e.json("POST", api1+"/request-library/"+id+"/propose", ana, map[string]any{"office_id": ventas}, 404)  // not theirs
	e.json("POST", api1+"/request-library/"+id+"/propose", luis, map[string]any{"office_id": ventas}, 200)
	if rlHas(e.rlList(beto, ""), "Mi pedido") || !rlHas(e.rlList(ana, "?manage=1"), "Mi pedido") {
		t.Fatal("a proposal is for its author and the lead only")
	}
	if l := e.rlList(owner.AccessToken, ""); rlHas(l, "Mi pedido") {
		t.Fatal("a proposal is not usable by others yet")
	}
	e.json("POST", api1+"/request-library/"+id+"/publish", luis, nil, 403)
	e.json("POST", api1+"/request-library/"+id+"/publish", marta, nil, 404)
	e.json("POST", api1+"/request-library/"+id+"/publish", ana, nil, 200)
	e.json("PUT", api1+"/request-library/"+id, luis, req("Mi pedido editado", ""), 403) // published: the lead edits
	e.json("PUT", api1+"/request-library/"+id, ana, req("Mi pedido editado", ""), 200)

	// uses are counted per request
	for i := 0; i < 3; i++ {
		e.json("POST", api1+"/request-library/"+id+"/use", luis, nil, 200)
	}
	e.json("POST", api1+"/request-library/"+id+"/use", beto, nil, 404)
	var uses float64
	for _, it := range e.rlList(ana, "?manage=1") {
		if it["id"] == id {
			uses = it["uses"].(float64)
		}
	}
	if uses != 3 {
		t.Fatalf("uses = %v", uses)
	}

	// archive: gone for the people, kept for the lead; the company's one is archived by direction only
	e.json("DELETE", api1+"/request-library/"+gen["id"].(string), ana, nil, 403)
	e.json("DELETE", api1+"/request-library/"+id, ana, nil, 200)
	if rlHas(e.rlList(luis, ""), "Mi pedido editado") || !rlHas(e.rlList(ana, "?manage=1"), "Mi pedido editado") {
		t.Fatal("archived: hidden from people, kept for the lead")
	}
	e.json("POST", api1+"/request-library/"+id+"/use", luis, nil, 404)
	e.json("DELETE", api1+"/request-library/"+gen["id"].(string), owner.AccessToken, nil, 200)
	if rlHas(e.rlList(luis, ""), "Para todos") {
		t.Fatal("the company's request was archived")
	}
}
