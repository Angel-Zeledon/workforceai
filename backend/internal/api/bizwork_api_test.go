package api_test

import (
	"strings"
	"testing"

	"aiworkforce/backend/internal/api"
	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/bizrec"
	"aiworkforce/backend/internal/contentops"
	"aiworkforce/backend/internal/directionops"
)

// withBizWork serves the marketing and direction records with the departments of the env.
func withBizWork(o *opts) {
	prev := o.deps
	o.deps = func(d *api.Deps) {
		prev(d)
		core := bizrec.Core{Store: bizrec.NewMemStore()}
		if d.Offices != nil {
			core.Guard.Offices = d.Offices.Model
		}
		d.Content = contentops.New(core, nil)
		d.Direction = directionops.New(core, nil)
	}
}

// Try to break it, over HTTP: a board pack, a claim library and an embargoed piece of a private department are not
// reachable by an administrator or a member outside it; the board pack opens only to the people named, and only after
// the secretary releases it.
func TestBizWorkAPISealsAndEmbargo(t *testing.T) {
	p := newPrivateWork(t, withBizWork)
	e := p.e
	carla := e.member(p.owner, "carla-biz@example.com", auth.RoleMember)
	carlaID := e.userID(carla)

	// board pack: ana is the secretary and names carla
	pack := e.json("POST", api1+"/board-packs", p.ana, map[string]any{"title": "Consejo T4", "members": []string{carlaID},
		"sections": []map[string]any{{"title": "Resultados", "body": "Ventas +12 %"}}}, 201)
	id := pack["id"].(string)
	for name, tok := range map[string]string{"admin outside": p.beto, "owner": p.owner.AccessToken, "named member before release": carla} {
		p.body("GET", "/board-packs/"+id, tok, 404)
		if got := p.body("GET", "/board-packs", tok, 200); strings.Contains(got, "Consejo") {
			t.Fatalf("%s lists the pack: %s", name, got)
		}
	}
	if c := e.status("POST", api1+"/board-packs/"+id+"/release", p.beto, nil); c != 404 {
		t.Fatalf("an administrator outside released it = %d", c)
	}
	e.json("POST", api1+"/board-packs/"+id+"/release", p.ana, nil, 200)
	if got := p.body("GET", "/board-packs/"+id, carla, 200); !strings.Contains(got, "Ventas") {
		t.Fatalf("the named member cannot read it after release: %s", got)
	}
	p.body("GET", "/board-packs/"+id, p.beto, 404)
	p.body("GET", "/board-packs/"+id, p.owner.AccessToken, 404)

	// claim library of Legal's department
	claim := e.json("POST", api1+"/claims", p.ana, map[string]any{"office_id": p.dep, "text": "Cumplimos el 100 % de los plazos legales",
		"support": map[string]any{"title": "Informe de auditoría"}}, 201)
	if got := p.body("GET", "/claims", p.beto, 200); strings.Contains(got, "plazos legales") {
		t.Fatalf("an administrator outside lists the claims: %s", got)
	}
	if c := e.status("POST", api1+"/claims/"+claim["id"].(string)+"/approve", p.beto, nil); c != 404 {
		t.Fatalf("an administrator outside approves it = %d", c)
	}
	if c := e.status("POST", api1+"/content/review", carla, map[string]any{"text": "Cumplimos el 100 % de los plazos legales.", "office_id": p.dep}); c != 403 {
		t.Fatalf("a member outside reviews as that office = %d", c)
	}

	// embargoed piece
	e.json("POST", api1+"/editorial", p.ana, map[string]any{"office_id": p.dep, "title": "Comunicado de resultados", "channel": "prensa", "publish_at": "2026-12-20",
		"body": "Las ventas crecieron un doce por ciento", "embargo": true, "embargo_until": "2099-01-01"}, 201)
	for _, tok := range []string{p.beto, p.owner.AccessToken, carla} {
		if got := p.body("GET", "/editorial/search?q=ventas", tok, 200); strings.Contains(got, "Comunicado") {
			t.Fatalf("embargoed piece in search: %s", got)
		}
		if got := p.body("GET", "/editorial?from=2026-12-01&to=2026-12-31", tok, 200); strings.Contains(got, "Comunicado") {
			t.Fatalf("embargoed piece in the calendar: %s", got)
		}
	}
	if got := p.body("GET", "/editorial/search?q=ventas", p.ana, 200); !strings.Contains(got, "Comunicado") {
		t.Fatalf("the office does not find its own piece: %s", got)
	}
}

// OKR over HTTP: the leader of a private department writes and checks in; an administrator outside it neither sees nor
// touches its objectives; a key result cannot be attached to a data source nobody may read.
func TestBizWorkAPIOKR(t *testing.T) {
	p := newPrivateWork(t, withBizWork)
	e := p.e
	carla := e.member(p.owner, "carla-okr@example.com", auth.RoleMember)

	obj := e.json("POST", api1+"/okr/objectives", p.ana, map[string]any{"office_id": p.dep, "title": "Reducir el tiempo de revisión", "period": "2027-T1"}, 201)
	oid := obj["id"].(string)
	if c := e.status("POST", api1+"/okr/objectives", carla, map[string]any{"office_id": p.dep, "title": "x", "period": "2027-T1"}); c != 403 {
		t.Fatalf("a member outside creates an objective = %d", c)
	}
	kr := e.json("POST", api1+"/okr/key-results", p.ana, map[string]any{"objective_id": oid, "title": "Días de revisión", "metric": "días", "start": 10, "target": 4,
		"source": map[string]any{"kind": "manual"}}, 201)
	krID := kr["id"].(string)
	// a source that nobody can read (no reader is wired in this env): refused, not stored
	if c := e.status("POST", api1+"/okr/key-results", p.ana, map[string]any{"objective_id": oid, "title": "Ventas", "metric": "ventas", "start": 0, "target": 10,
		"source": map[string]any{"kind": "drive_cell", "ref": "/Finanzas/ventas.xlsx", "cell": "B2"}}); c != 400 && c != 403 {
		t.Fatalf("a key result over an unreadable source = %d", c)
	}
	ck := e.json("POST", api1+"/okr/key-results/"+krID+"/checkin", p.ana, map[string]any{"value": 7, "confidence": "yellow", "comment": "va lento"}, 200)
	if ck["key_result"].(map[string]any)["current"].(float64) != 7 {
		t.Fatalf("checkin = %v", ck)
	}
	if got := p.body("GET", "/okr/key-results/"+krID+"/history", p.ana, 200); !strings.Contains(got, "va lento") {
		t.Fatalf("history = %s", got)
	}
	if got := p.body("GET", "/okr", p.ana, 200); !strings.Contains(got, "Reducir el tiempo") || !strings.Contains(got, "Días de revisión") {
		t.Fatalf("the leader's board = %s", got)
	}
	for _, tok := range []string{p.beto, carla} {
		if got := p.body("GET", "/okr", tok, 200); strings.Contains(got, "Reducir el tiempo") {
			t.Fatalf("an objective of a private department is visible outside it: %s", got)
		}
		p.body("GET", "/okr/key-results/"+krID+"/history", tok, 404)
		if c := e.status("POST", api1+"/okr/key-results/"+krID+"/checkin", tok, map[string]any{"value": 1, "confidence": "green"}); c != 404 && c != 403 {
			t.Fatalf("an outsider checks in = %d", c)
		}
	}
	if got := e.json("POST", api1+"/okr/objectives/"+oid+"/close", p.ana, nil, 200); got["status"] != "closed" {
		t.Fatalf("close = %v", got)
	}
}

// Agreements over HTTP: relative dates resolve, what a meeting left open shows in the next one, and a department's
// agreements are its own.
func TestBizWorkAPIAgreements(t *testing.T) {
	p := newPrivateWork(t, withBizWork)
	e := p.e
	first := e.json("POST", api1+"/agreements/capture", p.ana, map[string]any{"office_id": p.dep, "meeting_title": "Comité semanal de contratos", "meeting_date": "2026-12-14",
		"items": []map[string]any{{"text": "Revisar el contrato de Acme para el viernes", "owner": "Ana"}, {"text": "Enviar el resumen"}}}, 200)
	created := first["created"].([]any)
	if len(created) != 2 {
		t.Fatalf("capture = %v", first)
	}
	if due := created[0].(map[string]any)["due"]; due != "2026-12-18" {
		t.Fatalf("«para el viernes» resolved to %v", due)
	}
	if no := first["no_owner"].([]any); len(no) != 1 {
		t.Fatalf("no_owner = %v", first["no_owner"])
	}
	second := e.json("POST", api1+"/agreements/capture", p.ana, map[string]any{"office_id": p.dep, "meeting_title": "Comité semanal de contratos", "meeting_date": "2026-12-21",
		"items": []map[string]any{{"text": "Cerrar la renovación", "owner": "Luis"}}}, 200)
	if pend := second["pending"].([]any); len(pend) != 2 {
		t.Fatalf("pending of the previous meeting = %v", second["pending"])
	}
	if got := p.body("GET", "/agreements/pending", p.beto, 200); strings.Contains(got, "Acme") {
		t.Fatalf("another office's agreements: %s", got)
	}
	id := created[0].(map[string]any)["id"].(string)
	if c := e.status("PATCH", api1+"/agreements/"+id, p.beto, map[string]any{"status": "done"}); c != 404 && c != 403 {
		t.Fatalf("an outsider closes an agreement = %d", c)
	}
	e.json("PATCH", api1+"/agreements/"+id, p.ana, map[string]any{"status": "done"}, 200)
	if got := p.body("GET", "/agreements/pending", p.ana, 200); strings.Contains(got, "Acme") || !strings.Contains(got, "Cerrar la renovación") {
		t.Fatalf("pending after closing one = %s", got)
	}
	p.body("GET", "/agreements/reminders?days=7", p.ana, 200)
}

// Portfolio over HTTP: the view answers (empty without projects), declaring a status for a project that does not exist
// is refused, and the plan importer reads a CSV.
func TestBizWorkAPIPortfolioAndPlan(t *testing.T) {
	p := newPrivateWork(t, withBizWork)
	e := p.e
	if got := p.body("GET", "/portfolio", p.ana, 200); !strings.Contains(got, `"lines"`) {
		t.Fatalf("portfolio = %s", got)
	}
	if c := e.status("POST", api1+"/portfolio/declare", p.ana, map[string]any{"project_id": "nope", "light": "green"}); c != 404 {
		t.Fatalf("declare for a missing project = %d", c)
	}
	p.body("GET", "/portfolio/report", p.ana, 200)
	resp, raw := e.do("POST", api1+"/plans/import?format=csv&name=Plan", p.ana, []byte("Tarea,Inicio,Fin,Avance\nDiseño,2027-01-04,2027-01-15,100\nConstrucción,2027-01-18,2027-02-12,40\n"), nil)
	if resp.StatusCode != 200 || !strings.Contains(string(raw), "Construcción") {
		t.Fatalf("plan import = %d %s", resp.StatusCode, raw)
	}
}

// Budget over HTTP: a department captures its own sheet, the sums are checked, a wrong sheet cannot be submitted, and
// the consolidation adds what was submitted and lists who did not.
func TestBizWorkAPIBudget(t *testing.T) {
	p := newPrivateWork(t, withBizWork)
	e := p.e
	carla := e.member(p.owner, "carla-bud@example.com", auth.RoleMember)
	months := func(v float64) []any {
		m := make([]any, 12)
		for i := range m {
			m[i] = v
		}
		return m
	}
	url := api1 + "/budget/" + p.dep + "/2027"
	if c := e.status("PUT", url, carla, map[string]any{"lines": []map[string]any{{"concept": "Licencias", "months": months(1)}}}); c != 403 {
		t.Fatalf("a member outside captures the sheet = %d", c)
	}
	bad := e.json("PUT", url, p.ana, map[string]any{"lines": []map[string]any{{"category": "Software", "concept": "Licencias", "months": months(100), "total": 999}}}, 200)
	if len(bad["issues"].([]any)) == 0 {
		t.Fatalf("a total that does not add up passed: %v", bad)
	}
	if c := e.status("POST", url+"/submit", p.ana, nil); c != 400 {
		t.Fatalf("submitting a sheet with findings = %d", c)
	}
	good := e.json("PUT", url, p.ana, map[string]any{"lines": []map[string]any{{"category": "Software", "concept": "Licencias", "months": months(100), "total": 1200}}}, 200)
	if len(good["issues"].([]any)) != 0 || good["total"].(float64) != 1200 {
		t.Fatalf("a right sheet = %v", good)
	}
	e.json("POST", url+"/submit", p.ana, nil, 200)
	if c := e.status("PUT", url, p.ana, map[string]any{"lines": []map[string]any{{"concept": "x", "months": months(1)}}}); c != 400 {
		t.Fatalf("editing a submitted sheet = %d", c)
	}
	// the sheet of the department is not read by an administrator outside it
	if got := p.body("GET", "/budget/"+p.dep+"/2027", p.beto, 200); strings.Contains(got, "Licencias") {
		t.Fatalf("an outsider reads the sheet: %s", got)
	}
	if got := p.body("GET", "/budget/"+p.dep+"/2027", p.ana, 200); !strings.Contains(got, "Licencias") {
		t.Fatalf("the department does not read its sheet: %s", got)
	}
	c := e.json("GET", api1+"/budget/consolidated?year=2027&expected="+p.dep+",otro", p.ana, nil, 200)
	if c["total"].(float64) != 1200 || c["sum_check_ok"] != true || len(c["missing"].([]any)) != 1 {
		t.Fatalf("consolidated = %v", c)
	}
}
