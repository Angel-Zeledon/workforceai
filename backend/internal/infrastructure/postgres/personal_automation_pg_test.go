package postgres

import (
	"context"
	"errors"
	"fmt"
	"sync"
	"testing"
	"time"

	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/extractions"
	"aiworkforce/backend/internal/mytasks"
	"aiworkforce/backend/internal/requestlib"
)

// Integration tests of migrations 1420-1422 (TEST_DATABASE_URL, see store_rls_test.go). Not run without a database.

func TestMyTasksStoreRLSAndRunStamp(t *testing.T) {
	env := testStore(t)
	ctx := context.Background()
	seedOrg(t, env.Store, "org-a")
	seedOrg(t, env.Store, "org-b")
	st := env.Store.MyTasks()
	now := time.Now().UTC().Truncate(time.Millisecond)
	task := mytasks.Task{ID: "mt_00000001", OfficeID: "ventas", Owner: "ana", Title: "Resumen", Instruction: "Resume ventas", Cron: "0 9 * * 1", Timezone: "America/Mexico_City",
		Destination: mytasks.Destination{Kind: mytasks.DestinationChat}, Enabled: true, SharedWith: []string{"luis"}, CreatedAt: now, UpdatedAt: now}
	if err := st.Put(ctx, "org-a", task); err != nil {
		t.Fatal(err)
	}
	if err := st.Touch(ctx, "org-a", task.ID, now); err != nil {
		t.Fatal(err)
	}
	task.Enabled, task.PausedReason = false, mytasks.PausedOwnerGone // an update never erases when it last ran
	if err := st.Put(ctx, "org-a", task); err != nil {
		t.Fatal(err)
	}
	got, err := st.Get(ctx, "org-a", task.ID)
	if err != nil || got.Enabled || got.PausedReason != "owner_left" || got.LastRunAt == nil || len(got.SharedWith) != 1 || got.Owner != "ana" {
		t.Fatalf("%+v %v", got, err)
	}
	if _, err := st.Get(ctx, "org-b", task.ID); !errors.Is(err, domain.ErrNotFound) {
		t.Fatalf("another organization sees the task: %v", err)
	}
	if l, _ := st.List(ctx, "org-b"); len(l) != 0 {
		t.Fatal("another organization lists tasks")
	}
	if err := st.Delete(ctx, "org-b", task.ID); !errors.Is(err, domain.ErrNotFound) {
		t.Fatalf("delete across organizations: %v", err)
	}
	if err := st.Delete(ctx, "org-a", task.ID); err != nil {
		t.Fatal(err)
	}
}

func TestRequestFormVersionsPersist(t *testing.T) {
	env := testStore(t)
	ctx := context.Background()
	seedOrg(t, env.Store, "org-a")
	seedOrg(t, env.Store, "org-b")
	st := &RequestLibraryStore{S: env.Store}
	now := time.Now().UTC().Truncate(time.Millisecond)
	min := 1.0
	it := requestlib.Item{ID: "rl_9", Title: "Informe", Text: "Informe de {{cliente}} por {{monto}}", OfficeID: "ventas", Status: requestlib.Published, Author: "ana",
		Schema:  []requestlib.Field{{Name: "cliente", Label: "Cliente", Type: requestlib.FieldText, Required: true}, {Name: "monto", Label: "Monto", Type: requestlib.FieldNumber, Min: &min}},
		Version: 3, CreatedAt: now, UpdatedAt: now}
	if err := st.Put(ctx, "org-a", it); err != nil {
		t.Fatal(err)
	}
	got, err := st.Get(ctx, "org-a", "rl_9")
	if err != nil || got.Version != 3 || len(got.Schema) != 2 || got.Schema[1].Min == nil || *got.Schema[1].Min != 1 {
		t.Fatalf("%+v %v", got, err)
	}
	for v := 1; v <= 3; v++ {
		if err := st.AddVersion(ctx, "org-a", requestlib.VersionEntry{ItemID: "rl_9", Version: v, Title: "Informe", Text: it.Text, Schema: it.Schema, ChangedBy: "ana", ChangedAt: now}); err != nil {
			t.Fatal(err)
		}
	}
	_ = st.AddVersion(ctx, "org-a", requestlib.VersionEntry{ItemID: "rl_9", Version: 3, Title: "otra vez", ChangedAt: now}) // the same version twice is kept once
	vs, err := st.Versions(ctx, "org-a", "rl_9")
	if err != nil || len(vs) != 3 || vs[2].Title != "Informe" || len(vs[2].Schema) != 2 {
		t.Fatalf("%+v %v", vs, err)
	}
	if vs, _ := st.Versions(ctx, "org-b", "rl_9"); len(vs) != 0 {
		t.Fatal("another organization reads the history")
	}
}

func TestExtractionStoreQueueClaimsEachFileOnce(t *testing.T) {
	env := testStore(t)
	ctx := context.Background()
	seedOrg(t, env.Store, "org-a")
	seedOrg(t, env.Store, "org-b")
	st := env.Store.Extractions()
	now := time.Now().UTC().Truncate(time.Millisecond)
	ex := extractions.Extraction{ID: "ex_0000001", OfficeID: "conta", Name: "Facturas", FolderPath: "/Offices/conta/F", MinConfidence: 0.8, Enabled: true, Version: 1,
		Fields: []extractions.FieldDef{{Key: "total", Label: "Total", Type: extractions.TypeMoney, Required: true}}, CreatedAt: now, UpdatedAt: now}
	ex.Target.XLSXPath = "/Offices/conta/f.xlsx"
	if err := st.PutExtraction(ctx, "org-a", ex); err != nil {
		t.Fatal(err)
	}
	if g, err := st.GetExtraction(ctx, "org-a", ex.ID); err != nil || len(g.Fields) != 1 || g.Target.XLSXPath != ex.Target.XLSXPath {
		t.Fatalf("%+v %v", g, err)
	}
	if _, err := st.GetExtraction(ctx, "org-b", ex.ID); !errors.Is(err, domain.ErrNotFound) {
		t.Fatalf("another organization sees it: %v", err)
	}
	for i := 0; i < 60; i++ {
		fresh, err := st.AddRun(ctx, "org-a", extractions.Run{ID: fmt.Sprintf("xr_%d", i), ExtractionID: ex.ID, OfficeID: "conta", FileID: fmt.Sprintf("f%d", i), Path: "/p", Version: 1,
			Status: extractions.StatusQueued, Values: []extractions.Value{}, CreatedAt: now.Add(time.Duration(i) * time.Millisecond)})
		if err != nil || !fresh {
			t.Fatalf("run %d: %v %v", i, fresh, err)
		}
	}
	if fresh, _ := st.AddRun(ctx, "org-a", extractions.Run{ID: "xr_dup", ExtractionID: ex.ID, OfficeID: "conta", FileID: "f1", Version: 1, Status: extractions.StatusQueued, CreatedAt: now}); fresh {
		t.Fatal("the same file and version queued twice")
	}
	// several servers claim at once: no file is given to two of them
	var mu sync.Mutex
	seen := map[string]int{}
	var wg sync.WaitGroup
	for w := 0; w < 6; w++ {
		wg.Add(1)
		go func() {
			defer wg.Done()
			for {
				rs, err := st.Claim(ctx, "org-a", 7)
				if err != nil || len(rs) == 0 {
					return
				}
				mu.Lock()
				for _, r := range rs {
					seen[r.ID]++
				}
				mu.Unlock()
			}
		}()
	}
	wg.Wait()
	if len(seen) != 60 {
		t.Fatalf("claimed %d of 60", len(seen))
	}
	for id, n := range seen {
		if n != 1 {
			t.Fatalf("%s claimed %d times", id, n)
		}
	}
	if c, _ := st.Counts(ctx, "org-a", ex.ID); c[extractions.StatusRunning] != 60 {
		t.Fatalf("%v", c)
	}
	if n, _ := st.Recover(ctx, "org-a", time.Now().Add(time.Hour)); n != 60 {
		t.Fatalf("recovered %d", n)
	}
	// one row per run, even when asked twice; numbers grow
	n1, _ := st.NextRowN(ctx, "org-a", ex.ID)
	if ok, err := st.AddRow(ctx, "org-a", extractions.Row{ExtractionID: ex.ID, RunID: "xr_1", N: n1, Cells: map[string]string{"total": "10.00"}, At: now}); !ok || err != nil {
		t.Fatalf("%v %v", ok, err)
	}
	if ok, _ := st.AddRow(ctx, "org-a", extractions.Row{ExtractionID: ex.ID, RunID: "xr_1", N: n1 + 1, At: now}); ok {
		t.Fatal("a retry duplicated the row")
	}
	if n2, _ := st.NextRowN(ctx, "org-a", ex.ID); n2 != n1+1 {
		t.Fatalf("%d %d", n1, n2)
	}
	if rows, _ := st.Rows(ctx, "org-b", ex.ID, 10); len(rows) != 0 {
		t.Fatal("another organization reads the rows")
	}
	if err := st.DeleteExtraction(ctx, "org-a", ex.ID); err != nil {
		t.Fatal(err)
	}
	if c, _ := st.Counts(ctx, "org-a", ex.ID); len(c) != 0 {
		t.Fatalf("history left behind: %v", c)
	}
}
