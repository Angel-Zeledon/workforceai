package api_test

import (
	"context"
	"encoding/base64"
	"testing"

	"aiworkforce/backend/internal/api"
	"aiworkforce/backend/internal/cases"
	"aiworkforce/backend/internal/consumer"
	"aiworkforce/backend/internal/crmsync"
	"aiworkforce/backend/internal/kb"
	"aiworkforce/backend/internal/pricelist"
	"aiworkforce/backend/internal/salesops"
	"aiworkforce/backend/internal/sdoc"
)

func newSalesWorld(t *testing.T) *xrWorld {
	t.Helper()
	return newXrWorld(t, func(d *api.Deps) {
		st := sdoc.NewMemStore()
		cs := &cases.Service{Store: st}
		d.Sales = &api.SalesHub{
			Prices: &pricelist.Service{Store: st}, CRM: &crmsync.Service{Store: st}, Cases: cs, KB: &kb.Service{Store: st},
			Complaints: &consumer.Service{Store: st, Cal: func(_ context.Context, org, office string) cases.Calendar { return cases.DefaultCalendar(2026, 2027) }},
			Ops:        &salesops.Service{Store: st},
		}
	})
}

func b64(s string) string { return base64.StdEncoding.EncodeToString([]byte(s)) }

func TestSalesRoutesKeepOfficesApartAndLeadersInCharge(t *testing.T) {
	w := newSalesWorld(t)
	e, ana, emp, marta, luis := w.e, w.ana, w.emp, w.marta, w.luis

	// price lists: only the leader imports; a member quotes; somebody outside the department sees nothing
	csvList := "sku,precio,piso,vigencia hasta\nA-1,100,80,2026-12-31\nB-2,50,40,2020-11-30\n"
	body := map[string]any{"office_id": w.ventasOff, "name": "Lista 2026", "file_name": "l.csv", "data_base64": b64(csvList)}
	e.json("POST", api1+"/sales/pricelists", emp, body, 403)
	e.json("POST", api1+"/sales/pricelists", luis, body, 404)
	e.json("POST", api1+"/sales/pricelists", ana, body, 201)
	e.json("GET", api1+"/sales/pricelists?office_id="+w.ventasOff, luis, nil, 404)
	if got := e.list(api1+"/sales/pricelists?office_id="+w.ventasOff, emp); len(got) != 1 {
		t.Fatalf("lists %v", got)
	}
	q := e.json("POST", api1+"/sales/pricelists/quote", emp, map[string]any{"office_id": w.ventasOff, "customer": "Acme",
		"lines": []map[string]any{{"sku": "B-2", "qty": 1}, {"sku": "A-1", "qty": 1, "offered_price": 70}}}, 200)
	lines := q["lines"].([]any)
	if lines[0].(map[string]any)["status"] != "expired" || lines[1].(map[string]any)["status"] != "below_floor" {
		t.Fatalf("expired and below-floor lines must be refused: %v", lines)
	}
	// the quote as a file: never with a price that cannot be used; with only good lines, the default workbook (no template mapped)
	bad := map[string]any{"office_id": w.ventasOff, "customer": "Acme", "format": "file", "lines": []map[string]any{{"sku": "B-2", "qty": 1}}}
	if got := e.status("POST", api1+"/sales/pricelists/quote", emp, bad); got != 409 {
		t.Fatalf("an expired price must not reach the file: %d", got)
	}
	good := map[string]any{"office_id": w.ventasOff, "customer": "Acme", "format": "file", "lines": []map[string]any{{"sku": "A-1", "qty": 2}}}
	resp, file := e.do("POST", api1+"/sales/pricelists/quote", emp, good, nil)
	if resp.StatusCode != 200 || len(file) < 100 || string(file[:2]) != "PK" {
		t.Fatalf("quote file: %d (%d bytes)", resp.StatusCode, len(file))
	}
	// somebody who is not in a department does not see it, and the two departments never see each other
	e.json("GET", api1+"/sales/pricelists?office_id="+w.ventasOff, marta, nil, 404)
	e.json("GET", api1+"/sales/cases?office_id="+w.legalOff, ana, nil, 404)
	e.json("GET", api1+"/sales/cases?office_id="+w.legalOff, emp, nil, 404)

	// a case of Ventas is invisible to somebody outside it, and cannot be reached through another office
	c := e.json("POST", api1+"/sales/cases", emp, map[string]any{"office_id": w.ventasOff, "customer": "Acme", "subject": "Factura mal", "message": "Mi factura está mal", "priority": "high"}, 201)
	id := c["id"].(string)
	e.json("GET", api1+"/sales/cases/"+id+"?office_id="+w.ventasOff, luis, nil, 404)
	e.json("GET", api1+"/sales/cases/"+id+"?office_id="+w.legalOff, marta, nil, 404)
	e.json("POST", api1+"/sales/cases/"+id+"/messages", marta, map[string]any{"office_id": w.legalOff, "text": "hola"}, 404)

	// «Hablar con una persona» in any words hands the case over; from then on the agent cannot answer it
	h := e.json("POST", api1+"/sales/cases/"+id+"/messages", emp, map[string]any{"office_id": w.ventasOff, "from": "customer", "text": "Quiero hablar con una persona"}, 200)
	if h["needs_person"] != true || h["handoff"] == nil {
		t.Fatalf("handoff: %v", h)
	}
	e.json("POST", api1+"/sales/cases/"+id+"/messages", emp, map[string]any{"office_id": w.ventasOff, "from": "agent", "text": "Claro"}, 403)

	// CRM: a change is approved only by the owner of the record, never in a batch by somebody else
	e.json("PUT", api1+"/sales/crm/settings", emp, map[string]any{"office_id": w.ventasOff, "profile": "hubspot"}, 403)
	e.json("PUT", api1+"/sales/crm/settings", ana, map[string]any{"office_id": w.ventasOff, "profile": "hubspot"}, 200)
	ch := e.json("POST", api1+"/sales/crm/changes", emp, map[string]any{"office_id": w.ventasOff, "record_id": "D1", "record_name": "Acme", "owner_id": w.anaID,
		"field": "stage", "old_value": "Propuesta", "new_value": "Negociación"}, 201)
	e.json("POST", api1+"/sales/crm/changes", emp, map[string]any{"office_id": w.ventasOff, "record_id": "D1", "field": "amount", "old_value": "1", "new_value": "2"}, 403)
	cid := ch["id"].(string)
	e.json("POST", api1+"/sales/crm/changes/"+cid+"/decision", emp, map[string]any{"office_id": w.ventasOff, "approve": true}, 403)
	e.json("POST", api1+"/sales/crm/changes/"+cid+"/decision", marta, map[string]any{"office_id": w.ventasOff, "approve": true}, 404)
	res := e.json("POST", api1+"/sales/crm/changes/batch", emp, map[string]any{"office_id": w.ventasOff, "ids": []string{cid}, "approve": true}, 200)
	if r0 := res["results"].([]any)[0].(map[string]any); r0["status"] != "skipped" {
		t.Fatalf("a batch must not approve what the caller does not own: %v", r0)
	}
	if got := e.json("POST", api1+"/sales/crm/changes/"+cid+"/decision", ana, map[string]any{"office_id": w.ventasOff, "approve": true}, 200); got["status"] != "approved" {
		t.Fatalf("owner approval: %v", got)
	}

	// PROFECO: nothing is approved by someone who is not Legal; the knowledge base is published by the leader only
	cp := e.json("POST", api1+"/sales/complaints", emp, map[string]any{"office_id": w.ventasOff, "file": "PFC-9", "customer": "Luis", "notified_on": "2026-12-14", "report_days": 5}, 201)
	pid := cp["id"].(string)
	e.json("POST", api1+"/sales/complaints/"+pid+"/proposal", emp, map[string]any{"office_id": w.ventasOff, "amount": 500, "terms": "reposición"}, 200)
	e.json("POST", api1+"/sales/complaints/"+pid+"/approve-legal", emp, map[string]any{"office_id": w.ventasOff}, 403)
	e.json("POST", api1+"/sales/complaints/"+pid+"/sent", emp, map[string]any{"office_id": w.ventasOff}, 403)
	e.json("POST", api1+"/sales/kb/articles/"+id+"/decision", emp, map[string]any{"office_id": w.ventasOff, "approve": true}, 403)
	e.json("GET", api1+"/sales/complaints?office_id="+w.ventasOff, luis, nil, 404)
}
