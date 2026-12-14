package drive_test

import (
	"archive/zip"
	"bytes"
	"strings"
	"testing"

	"aiworkforce/backend/internal/drive"
)

func zipOf(t *testing.T, files map[string]string) []byte {
	t.Helper()
	var b bytes.Buffer
	w := zip.NewWriter(&b)
	for n, c := range files {
		f, err := w.Create(n)
		if err != nil {
			t.Fatal(err)
		}
		f.Write([]byte(c))
	}
	w.Close()
	return b.Bytes()
}

func TestDriveAcceptsAZipOfInvoicesOnly(t *testing.T) {
	e := newAgentEnv(t)
	h := drive.Human("u")
	put := func(p string, d []byte) error {
		_, err := e.svc.Write(e.ctx, h, drive.WriteInput{Path: p, Data: d})
		return err
	}
	if err := put("/Agents/sales/nov.zip", zipOf(t, map[string]string{"a.xml": finCFDI("U1"), "sub/b.xml": finCFDI("U2"), "a.pdf": "%PDF-1.4"})); err != nil {
		t.Fatalf("a bundle of invoices must be stored: %v", err)
	}
	for name, d := range map[string][]byte{
		"exe.zip":    zipOf(t, map[string]string{"a.xml": "<x/>", "run.exe": "MZ"}),
		"script.zip": zipOf(t, map[string]string{"a.html": "<script>"}),
		"nested.zip": zipOf(t, map[string]string{"in.zip": "PK"}),
		"climb.zip":  zipOf(t, map[string]string{"../evil.xml": "<x/>"}),
		"empty.zip":  zipOf(t, nil),
		"fake.zip":   []byte("not a zip at all"),
	} {
		err := put("/Agents/sales/"+name, d)
		if err == nil || !strings.Contains(err.Error(), "content_mismatch") {
			t.Fatalf("%s must be refused as content_mismatch: %v", name, err)
		}
	}
	// a decompression bomb: one entry that inflates 5000x
	big := strings.Repeat("0", 8<<20)
	if err := put("/Agents/sales/bomb.zip", zipOf(t, map[string]string{"a.xml": big})); err == nil {
		t.Fatal("a bomb was stored")
	}
}

func TestFinanceReportReadsAZipFromTheDrive(t *testing.T) {
	e := newAgentEnv(t)
	h := drive.Human("u")
	z := zipOf(t, map[string]string{"a.xml": finCFDI("U1"), "b.xml": finCFDI("U1"), "c.xml": finCFDI("U2")})
	if _, err := e.svc.Write(e.ctx, h, drive.WriteInput{Path: "/Agents/sales/nov.zip", Data: z}); err != nil {
		t.Fatal(err)
	}
	args := map[string]any{"kind": "cfdi_register", "path": "/Agents/sales/registro.xlsx", "sources": []any{"/Agents/sales/nov.zip"}}
	r := e.fs.Run(e.ctx, "sales", drive.ActFinanceReport, args, false)
	if !r.OK || r.Data["invoices"] != 3 || r.Data["duplicates"] != 1 {
		t.Fatalf("%+v", r)
	}
}
