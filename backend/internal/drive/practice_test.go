package drive_test

import (
	"context"
	"testing"

	"aiworkforce/backend/internal/drive"
	"aiworkforce/backend/internal/objstore"
)

// Practice files are found by a search only when the work is a practice request.
func TestSearchHidesPracticeFilesFromRealWork(t *testing.T) {
	practice := false
	svc := drive.New(drive.Config{Store: drive.NewMemStore(), Objects: objstore.NewMemory(), OrgID: "o1",
		IsPractice: func(context.Context) bool { return practice }})
	ctx := context.Background()
	write := func(path, text string) {
		t.Helper()
		if _, err := svc.Write(ctx, drive.System(), drive.WriteInput{Path: path, Data: []byte(text)}); err != nil {
			t.Fatal(err)
		}
	}
	write("/Shared/contrato_real.md", "contrato de arrendamiento firmado")
	write("/Shared/Práctica (datos de ejemplo)/ejemplo_contrato.md", "contrato de arrendamiento ficticio")

	found := func() map[string]bool {
		hits, err := svc.Retrieve(ctx, drive.RetrieveQuery{Query: "contrato arrendamiento"})
		if err != nil {
			t.Fatal(err)
		}
		m := map[string]bool{}
		for _, h := range hits {
			m[h.Name] = true
		}
		return m
	}
	if got := found(); !got["contrato_real.md"] || got["ejemplo_contrato.md"] {
		t.Fatalf("real work must not see practice files: %v", got)
	}
	practice = true
	if got := found(); !got["ejemplo_contrato.md"] {
		t.Fatalf("a practice request must find its sample files: %v", got)
	}
}
