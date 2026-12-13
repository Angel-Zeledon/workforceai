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

func rec(seq int64, org, action, entity, details string) Record {
	return Record{Seq: seq, ID: "r", TS: "2026-12-09T10:00:00Z", OrgID: org, Actor: "system", Action: action, Entity: "task", EntityID: entity, Details: json.RawMessage(details), Hash: "h"}
}

func TestExtractSourcesKeepsOnlyThisOrganizationsDeliverables(t *testing.T) {
	recs := []Record{
		rec(1, "acme", SourcesAction, "t1", `{"agent_id":"accounting","title":"Conciliar","no_sources":false,"sources":[{"kind":"file","path":"/f/a.csv","version":2,"sha256":"abc"}]}`),
		rec(2, "acme", "task.created", "t1", `{}`),
		rec(3, "acme", SourcesAction, "t2", `{"agent_id":"accounting","title":"Pagos","no_sources":true,"sources":null}`),
		rec(4, "otra", SourcesAction, "t9", `{"agent_id":"x","title":"Nómina de otra empresa","no_sources":false,"sources":[{"kind":"file","path":"/secreto"}]}`),
		rec(5, "acme", SourcesAction, "t3", `not json`),
	}
	d := ExtractSources("acme", recs)
	if len(d.Deliverables) != 2 || d.WithoutSrc != 1 {
		t.Fatalf("%+v", d)
	}
	if d.Deliverables[0].TaskID != "t1" || d.Deliverables[0].Seq != 1 || d.Deliverables[0].Hash != "h" || !strings.Contains(string(d.Deliverables[0].Sources), "abc") {
		t.Fatalf("first: %+v", d.Deliverables[0])
	}
	if !d.Deliverables[1].NoSources || string(d.Deliverables[1].Sources) != "[]" {
		t.Fatalf("second: %+v", d.Deliverables[1])
	}
	b, _ := json.Marshal(d)
	if strings.Contains(string(b), "secreto") || strings.Contains(string(b), "otra empresa") {
		t.Fatal("another organization's sources leaked into the file")
	}
}

func TestWriteZipCarriesTheSourcesFile(t *testing.T) {
	recs := []Record{rec(1, "acme", SourcesAction, "t1", `{"agent_id":"a","title":"x","no_sources":true,"sources":[]}`),
		rec(2, "acme", ExecutionAction, "t1", `{"trace_id":"abc","agent_id":"a","agent_version":3}`),
		rec(3, "otra", ExecutionAction, "t9", `{"trace_id":"zzz"}`)}
	doc := BuildDocument("acme", map[string]string{}, recs, Report{}, false, time.Now())
	var buf bytes.Buffer
	if err := WriteZip(&buf, []byte("seq\n"), doc); err != nil {
		t.Fatal(err)
	}
	zr, err := zip.NewReader(bytes.NewReader(buf.Bytes()), int64(buf.Len()))
	if err != nil {
		t.Fatal(err)
	}
	names := map[string]string{}
	for _, f := range zr.File {
		rc, _ := f.Open()
		b, _ := io.ReadAll(rc)
		rc.Close()
		names[f.Name] = string(b)
	}
	for _, n := range []string{"audit.csv", "sources.json", "executions.json", "verification.json", "README.txt"} {
		if _, ok := names[n]; !ok {
			t.Fatalf("missing %s in %v", n, names)
		}
	}
	var sd SourcesDocument
	if err := json.Unmarshal([]byte(names["sources.json"]), &sd); err != nil || len(sd.Deliverables) != 1 || !sd.Deliverables[0].NoSources || sd.WithoutSrc != 1 {
		t.Fatalf("sources.json: %v %+v", err, sd)
	}
	var ed ExecutionsDocument
	if err := json.Unmarshal([]byte(names["executions.json"]), &ed); err != nil || len(ed.Executions) != 1 || ed.Executions[0].TaskID != "t1" || ed.Executions[0].Seq != 2 ||
		!strings.Contains(string(ed.Executions[0].Record), `"agent_version": 3`) || strings.Contains(names["executions.json"], "zzz") {
		t.Fatalf("executions.json: %v %+v", err, ed)
	}
	if !strings.Contains(names["README.txt"], "executions.json") {
		t.Fatal("the README explains the executions file")
	}
	if !strings.Contains(names["README.txt"], "sources.json") {
		t.Fatal("the README explains the sources file")
	}
	if strings.Contains(names["verification.json"], `"records"`) {
		t.Fatal("verification.json stays free of records")
	}
}
