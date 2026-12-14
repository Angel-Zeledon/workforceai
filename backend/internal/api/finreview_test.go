package api

import (
	"bytes"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"

	"github.com/go-chi/chi/v5"

	"aiworkforce/backend/internal/finreport"
	"aiworkforce/backend/internal/reconreview"
)

func finRouter() (*server, http.Handler) {
	s := &server{Deps: Deps{MaxBodyBytes: 1 << 20, FinMappings: &finreport.MemMappings{}, ReconReviews: &reconreview.Service{Store: reconreview.NewMemStore()}}}
	r := chi.NewRouter()
	s.mountFinReport(r)
	return s, r
}

func doJSON(t *testing.T, h http.Handler, method, path string, body any) (*httptest.ResponseRecorder, map[string]any) {
	t.Helper()
	var rd *bytes.Reader
	if body != nil {
		b, _ := json.Marshal(body)
		rd = bytes.NewReader(b)
	} else {
		rd = bytes.NewReader(nil)
	}
	req := httptest.NewRequest(method, path, rd)
	req.Header.Set("Content-Type", "application/json")
	rec := httptest.NewRecorder()
	h.ServeHTTP(rec, req)
	var out map[string]any
	_ = json.Unmarshal(rec.Body.Bytes(), &out)
	return rec, out
}

func TestReconciliationReviewOverHTTP(t *testing.T) {
	_, h := finRouter()
	form := finForm(t, map[string]string{"kind": "reconcile", "office": "finanzas", "save": "1", "title": "Noviembre BBVA", "account": "BBVA-0123"}, map[string]string{
		"bank": "Fecha,Descripcion,Importe\n2026-11-03,Cobro,1500.00\n", "ledger": "Fecha,Descripcion,Importe\n2026-11-04,Cobro cliente,1500.00\n"})
	rec := httptest.NewRecorder()
	h.ServeHTTP(rec, form)
	var out map[string]any
	json.Unmarshal(rec.Body.Bytes(), &out)
	id, _ := out["review_id"].(string)
	if rec.Code != 200 || id == "" || out["pending"] != 1.0 {
		t.Fatalf("%d %s", rec.Code, rec.Body)
	}
	_, rv := doJSON(t, h, "GET", "/finance/reviews/"+id, nil)
	sug, _ := rv["suggested"].([]any)
	if len(sug) != 1 {
		t.Fatalf("%v", rv)
	}
	pair := sug[0].(map[string]any)
	if pair["reason"] == "" || pair["id"] == "" {
		t.Fatalf("a suggestion must say why: %v", pair)
	}
	// nothing to decide, or an unknown pair, never breaks the others
	if rec, _ := doJSON(t, h, "POST", "/finance/reviews/"+id+"/decisions", map[string]any{}); rec.Code != 400 {
		t.Fatalf("empty decision: %d", rec.Code)
	}
	rec2, res := doJSON(t, h, "POST", "/finance/reviews/"+id+"/decisions", map[string]any{"confirm": []string{pair["id"].(string)}, "reject": []string{"zzz"}})
	if rec2.Code != 200 {
		t.Fatalf("%d %s", rec2.Code, rec2.Body)
	}
	oc := res["outcome"].(map[string]any)
	if oc["confirmed"] != 1.0 || len(oc["skipped"].([]any)) != 1 {
		t.Fatalf("%v", oc)
	}
	after := res["review"].(map[string]any)
	if len(after["suggested"].([]any)) != 0 || len(after["matched"].([]any)) != 1 || after["totals"].(map[string]any)["parts_add_up"] != true {
		t.Fatalf("%v", after)
	}
	// export again: a workbook with the decision in it
	req := httptest.NewRequest("GET", "/finance/reviews/"+id+"/export", nil)
	ex := httptest.NewRecorder()
	h.ServeHTTP(ex, req)
	if ex.Code != 200 || !bytes.HasPrefix(ex.Body.Bytes(), []byte("PK")) || !strings.Contains(ex.Header().Get("Content-Disposition"), "attachment") {
		t.Fatalf("export: %d", ex.Code)
	}
	// the list of the department, and another department sees nothing
	if _, l := doJSON(t, h, "GET", "/finance/reviews?office=finanzas", nil); len(l["reviews"].([]any)) != 1 {
		t.Fatalf("%v", l)
	}
	if _, l := doJSON(t, h, "GET", "/finance/reviews?office=ventas", nil); len(l["reviews"].([]any)) != 0 {
		t.Fatalf("%v", l)
	}
	if rec, _ := doJSON(t, h, "GET", "/finance/reviews/nope", nil); rec.Code != 404 {
		t.Fatalf("unknown review: %d", rec.Code)
	}
}

func TestBankMappingsOverHTTP(t *testing.T) {
	_, h := finRouter()
	m := map[string]any{"mapping": map[string]any{"header_row": 0, "cols": map[string]any{"date": 0, "amount": 2}}}
	if rec, _ := doJSON(t, h, "PUT", "/finance/bank-mappings/BBVA-0123?office=finanzas&role=bank", m); rec.Code != 200 {
		t.Fatalf("%d %s", rec.Code, rec.Body)
	}
	if rec, _ := doJSON(t, h, "PUT", "/finance/bank-mappings/BBVA-0123?office=finanzas&role=nope", m); rec.Code != 400 {
		t.Fatalf("bad role: %d", rec.Code)
	}
	if rec, _ := doJSON(t, h, "PUT", "/finance/bank-mappings/X?office=finanzas&role=bank", map[string]any{"mapping": map[string]any{"cols": map[string]any{"date": 0}}}); rec.Code != 400 {
		t.Fatalf("a mapping without an amount: %d", rec.Code)
	}
	_, l := doJSON(t, h, "GET", "/finance/bank-mappings?office=finanzas", nil)
	if len(l["mappings"].([]any)) != 1 {
		t.Fatalf("%v", l)
	}
	if _, l := doJSON(t, h, "GET", "/finance/bank-mappings?office=ventas", nil); len(l["mappings"].([]any)) != 0 {
		t.Fatalf("another department sees it: %v", l)
	}
	// the next file of the account is read with the remembered columns, no question asked
	form := finForm(t, map[string]string{"kind": "reconcile", "office": "finanzas", "account": "BBVA-0123"}, map[string]string{
		"bank": "Dia,Nota,Valor\n03/11/2026,x,1500.00\n", "ledger": "Fecha,Descripcion,Importe\n2026-11-03,Cobro,1500.00\n"})
	rec := httptest.NewRecorder()
	h.ServeHTTP(rec, form)
	var out map[string]any
	json.Unmarshal(rec.Body.Bytes(), &out)
	if rec.Code != 200 || out["code"] == "needs_mapping" {
		t.Fatalf("the remembered mapping was not used: %d %s", rec.Code, rec.Body)
	}
	if rec, _ := doJSON(t, h, "DELETE", "/finance/bank-mappings/BBVA-0123?office=finanzas&role=bank", nil); rec.Code != 200 {
		t.Fatalf("%d", rec.Code)
	}
}
