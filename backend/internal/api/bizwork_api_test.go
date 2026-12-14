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
