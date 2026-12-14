package api

import (
	"bytes"
	"encoding/json"
	"mime/multipart"
	"net/http"
	"net/http/httptest"
	"testing"
)

func finForm(t *testing.T, fields map[string]string, files map[string]string) *http.Request {
	t.Helper()
	var b bytes.Buffer
	w := multipart.NewWriter(&b)
	for k, v := range fields {
		w.WriteField(k, v)
	}
	for k, v := range files {
		fw, _ := w.CreateFormFile(k, k+".csv")
		fw.Write([]byte(v))
	}
	w.Close()
	r := httptest.NewRequest("POST", "/finance/report", &b)
	r.Header.Set("Content-Type", w.FormDataContentType())
	return r
}

func TestPostFinanceReport(t *testing.T) {
	s := &server{}
	// unknown report: a plain 400 with a reason
	rec := httptest.NewRecorder()
	s.postFinanceReport(rec, finForm(t, map[string]string{"kind": "nope"}, nil))
	if rec.Code != 400 {
		t.Fatalf("%d %s", rec.Code, rec.Body)
	}
	// a bank file with unknown columns asks for a mapping instead of guessing
	rec = httptest.NewRecorder()
	s.postFinanceReport(rec, finForm(t, map[string]string{"kind": "reconcile"}, map[string]string{
		"bank": "Dia,Valor,Nota\n02/11/2026,-250.50,x\n", "ledger": "Fecha;Concepto;Cargo;Abono\n02/11/2026;Pago;;250,50\n"}))
	var out map[string]any
	json.Unmarshal(rec.Body.Bytes(), &out)
	if rec.Code != 200 || out["code"] != "needs_mapping" || out["role"] != "bank" {
		t.Fatalf("%d %s", rec.Code, rec.Body)
	}
}
