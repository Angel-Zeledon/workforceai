package compliance

import (
	"archive/zip"
	"bytes"
	"context"
	"errors"
	"io"
	"strings"
	"testing"
	"time"

	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/legalhold"
)

type fakeSource struct {
	n    int
	last Filter
}

func (f *fakeSource) Count(_ context.Context, _ string, fl Filter) (map[string]int, error) {
	f.last = fl
	return map[string]int{KindConversations: f.n, KindRequests: 1, KindApprovals: 0, KindAudit: 1}, nil
}

func (f *fakeSource) Rows(_ context.Context, _ string, _ Filter, kind string, limit int) (Table, error) {
	t := Table{Columns: []string{"fecha", "texto"}}
	n := 1
	if kind == KindConversations {
		n = f.n
	}
	if kind == KindApprovals {
		n = 0
	}
	for i := 0; i < n && i < limit; i++ {
		t.Rows = append(t.Rows, []string{"2026-01-01T00:00:00Z", "=HYPERLINK(\"x\")"})
	}
	return t, nil
}

func TestExportZipHasIndexJSONAndCSV(t *testing.T) {
	src := &fakeSource{n: 3}
	s := &Service{Source: src, Expand: legalhold.StaticExpander{"ventas": {"agent-v"}}, Now: func() time.Time { return time.Date(2026, 12, 1, 10, 0, 0, 0, time.UTC) }}
	var buf bytes.Buffer
	m, err := s.Export(context.Background(), "org", "owner-1", Query{Department: "ventas", Text: "contrato"}, &buf)
	if err != nil {
		t.Fatal(err)
	}
	if len(src.last.DeptIDs) != 2 || src.last.Text != "contrato" {
		t.Fatalf("filter = %+v (the department must expand to its agents)", src.last)
	}
	zr, err := zip.NewReader(bytes.NewReader(buf.Bytes()), int64(buf.Len()))
	if err != nil {
		t.Fatal(err)
	}
	got := map[string]string{}
	for _, f := range zr.File {
		r, _ := f.Open()
		b, _ := io.ReadAll(r)
		got[f.Name] = string(b)
	}
	for _, n := range []string{"indice.json", "indice.txt", "conversaciones.json", "conversaciones.csv", "pedidos.csv", "aprobaciones.json", "auditoria.csv"} {
		if _, ok := got[n]; !ok {
			t.Errorf("the ZIP lacks %s (has %d files)", n, len(got))
		}
	}
	if !strings.Contains(got["indice.txt"], "owner-1") || !strings.Contains(got["indice.txt"], "contrato") || !strings.Contains(got["indice.txt"], "Conversaciones: 3 filas") {
		t.Errorf("index = %s", got["indice.txt"])
	}
	if strings.Contains(got["conversaciones.csv"], ",=HYPERLINK") || !strings.Contains(got["conversaciones.csv"], "'=HYPERLINK") {
		t.Errorf("a cell that starts with = must not run as a formula: %s", got["conversaciones.csv"])
	}
	if m.Counts[KindConversations] != 3 || len(m.Files) != 8 || m.Audit()["bytes"].(int) == 0 {
		t.Errorf("manifest = %+v", m)
	}
}

func TestExportTooLargeAndBadQuery(t *testing.T) {
	s := &Service{Source: &fakeSource{n: 50}, MaxRows: 10}
	var buf bytes.Buffer
	if _, err := s.Export(context.Background(), "o", "u", Query{}, &buf); !errors.Is(err, ErrTooLarge) || buf.Len() != 0 {
		t.Fatalf("err = %v, wrote %d bytes", err, buf.Len())
	}
	sum, err := s.Search(context.Background(), "o", Query{Kinds: []string{KindConversations}})
	if err != nil || len(sum.TooLarge) != 1 || len(sum.Preview[KindConversations]) != PreviewRows {
		t.Fatalf("search = %+v %v", sum, err)
	}
	from, to := time.Now(), time.Now().Add(-time.Hour)
	for _, q := range []Query{{Kinds: []string{"nope"}}, {From: &from, To: &to}, {Text: strings.Repeat("a", 300)}} {
		if _, err := s.Search(context.Background(), "o", q); !errors.Is(err, domain.ErrInvalid) {
			t.Errorf("%+v: err = %v", q, err)
		}
	}
	tiny := &Service{Source: &fakeSource{n: 5}, MaxBytes: 10}
	if _, err := tiny.Export(context.Background(), "o", "u", Query{}, &buf); !errors.Is(err, ErrTooLarge) {
		t.Fatalf("size limit = %v", err)
	}
}
