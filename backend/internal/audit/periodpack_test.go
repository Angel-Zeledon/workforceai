package audit

import (
	"archive/zip"
	"bytes"
	"encoding/json"
	"io"
	"strings"
	"testing"
	"time"
)

func packRec(seq int64, actor, action, entity, id, details string) Record {
	return Record{Seq: seq, ID: "id", TS: "2026-11-10T10:00:00.000000Z", OrgID: "o1", Actor: actor, Action: action, Entity: entity, EntityID: id, Details: json.RawMessage(details), Hash: "h"}
}

func TestPeriodPackSectionsManifestAndTamper(t *testing.T) {
	recs := []Record{
		packRec(1, "ana", "p2p.invoice_registered", "purchase_order", "5", `{"invoice":"F1"}`),
		packRec(2, "luis", "approval.approved", "approval", "a1", `{"approvers":["luis"],"requested_by":"ana"}`),
		packRec(3, "system", "approval.incompatible_duty", "approval", "a2", `{"person":"ana"}`),
		packRec(4, "ana", "p2p.match_blocked", "purchase_order", "5", `{"reasons":["price_over"]}`),
		packRec(5, "luis", "p2p.exception_approved", "purchase_order", "5", `{"note":"precio de lista nuevo"}`),
		packRec(6, "fin", "period.reopened", "period", "2026-11", `{"note":"provision"}`),
		packRec(7, "agent", "evidence.sources_recorded", "task", "t1", `{"title":"x","sources":[{"file":"a.pdf","sha256":"abc"}]}`),
		packRec(8, "ana", "other.thing", "x", "y", `{}`),
	}
	from, to, ok := PeriodRange("2026-11")
	if !ok || !to.After(from) {
		t.Fatal("range")
	}
	var buf bytes.Buffer
	m, err := WritePeriodPack(&buf, PackInput{Org: "o1", Period: "2026-11", By: "fin", From: from, To: to, Records: recs, Chain: Report{OK: true, HeadSeq: 8, HeadHash: "h"}, Now: time.Now()})
	if err != nil {
		t.Fatal(err)
	}
	if m.Counts["approvals"] != 1 || m.Counts["sod_exceptions"] != 1 || m.Counts["match_exceptions"] != 2 || m.Counts["reopenings"] != 1 {
		t.Fatalf("%v", m.Counts)
	}
	zr, _ := zip.NewReader(bytes.NewReader(buf.Bytes()), int64(buf.Len()))
	read := func(name string) string {
		for _, f := range zr.File {
			if f.Name == name {
				rc, _ := f.Open()
				b, _ := io.ReadAll(rc)
				return string(b)
			}
		}
		return ""
	}
	if !strings.Contains(read("evidencia.json"), "abc") || !strings.Contains(read("preparacion.json"), `"ana"`) || strings.Contains(read("preparacion.json"), "other.thing") {
		t.Fatal("sections")
	}
	_, bad, err := VerifyPack(buf.Bytes())
	if err != nil || len(bad) != 0 {
		t.Fatalf("%v %v", err, bad)
	}
	// change a file inside the zip: the auditor sees which
	var out bytes.Buffer
	zw := zip.NewWriter(&out)
	for _, f := range zr.File {
		rc, _ := f.Open()
		b, _ := io.ReadAll(rc)
		if f.Name == "excepciones_sod.json" {
			b = []byte(`{"items":[]}`)
		}
		w, _ := zw.Create(f.Name)
		_, _ = w.Write(b)
	}
	w, _ := zw.Create("extra.txt")
	_, _ = w.Write([]byte("x"))
	_ = zw.Close()
	_, bad, _ = VerifyPack(out.Bytes())
	if len(bad) != 2 {
		t.Fatalf("%v", bad)
	}
	if PackSum(m) == "" || PackSum(m) != PackSum(m) {
		t.Fatal("sum")
	}
	if _, _, ok := PeriodRange("2026-Q4"); !ok {
		t.Fatal("quarter")
	}
	if _, _, ok := PeriodRange("nada"); ok {
		t.Fatal("bad")
	}
}
