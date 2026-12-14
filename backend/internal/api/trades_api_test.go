package api_test

import (
	"strings"
	"testing"

	"aiworkforce/backend/internal/api"
	"aiworkforce/backend/internal/bizrec"
	"aiworkforce/backend/internal/grcops"
	"aiworkforce/backend/internal/qehsops"
	"aiworkforce/backend/internal/treasuryops"
)

func withTrades(o *opts) {
	prev := o.deps
	o.deps = func(d *api.Deps) {
		prev(d)
		core := bizrec.Core{Store: bizrec.NewMemStore()}
		if d.Offices != nil {
			core.Guard.Offices = d.Offices.Model
		}
		d.Treasury, d.Compliance, d.QualityOps = treasuryops.New(core), grcops.New(core), qehsops.New(core)
	}
}

// Over HTTP: the register of a private department is not reachable by an administrator outside it; refusals are CODES, never
// sentences; an incident report goes only to a Quality/EHS department.
func TestTradesAPIRefuseWithCodesAndKeepDepartmentsApart(t *testing.T) {
	p := newPrivateWork(t, withTrades)
	e := p.e
	betoID := e.userID(p.beto)

	risk := e.json("POST", api1+"/compliance/risks", p.ana, map[string]any{"office_id": p.dep, "title": "Fuga de datos", "category": "security", "owner_id": betoID,
		"inherent": map[string]any{"likelihood": 4, "impact": 4}, "residual": map[string]any{"likelihood": 2, "impact": 2}, "treatment": "mitigate", "review_by": "2099-01-01"}, 201)
	if risk["residual_level"] != "low" {
		t.Fatalf("risk = %v", risk)
	}
	for name, tok := range map[string]string{"admin outside": p.beto, "owner": p.owner.AccessToken} {
		if got := p.body("GET", "/compliance/risks", tok, 200); strings.Contains(got, "Fuga") {
			t.Fatalf("%s reads the register of another office: %s", name, got)
		}
	}
	res := e.json("POST", api1+"/compliance/risks", p.beto, map[string]any{"office_id": p.dep, "title": "x", "category": "security", "owner_id": betoID,
		"inherent": map[string]any{"likelihood": 1, "impact": 1}, "residual": map[string]any{"likelihood": 1, "impact": 1}, "treatment": "mitigate", "review_by": "2099-01-01"}, 403)
	if res["code"] != "ofi_other_office" {
		t.Fatalf("the refusal must be a code: %v", res)
	}
	res = e.json("POST", api1+"/quality/incidents", p.ana, map[string]any{"office_id": p.dep, "site_office_id": p.dep, "type": "near_miss", "occurred_on": "2026-12-01",
		"location": "Oficina", "description": "Un cable suelto."}, 400)
	if res["code"] != "qe_not_ehs_office" {
		t.Fatalf("an incident to a department that is not EHS: %v", res)
	}
	if c := e.status("POST", api1+"/treasury/batches/nope/approve", p.beto, nil); c != 404 {
		t.Fatalf("approving a batch that does not exist = %d", c)
	}
}

// The photo of an incident is kept only in the folder of a department that is the person's; a person of another department gets
// a code, and a body that is not an image is refused before anything is written.
func TestQualityPhotoIsKeptOnlyInTheOwnDepartment(t *testing.T) {
	p := newPrivateWork(t, withTrades, func(o *opts) { o.drive = true })
	e := p.e
	png := "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR4nGP4z8DwHwAFAAH/q842iQAAAABJRU5ErkJggg=="
	res := e.json("POST", api1+"/quality/photos", p.beto, map[string]any{"office_id": p.dep, "name": "f.png", "data_base64": png}, 403)
	if res["code"] != "ofi_other_office" {
		t.Fatalf("a photo into the folder of another department: %v", res)
	}
	res = e.json("POST", api1+"/quality/photos", p.ana, map[string]any{"office_id": p.dep, "name": "f.txt", "data_base64": "aG9sYQ=="}, 400)
	if res["code"] != "qe_photo_not_image" {
		t.Fatalf("something that is not an image: %v", res)
	}
}
