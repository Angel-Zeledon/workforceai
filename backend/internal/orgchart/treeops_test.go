package orgchart

import (
	"context"
	"errors"
	"fmt"
	"math/rand"
	"sync"
	"testing"
	"time"

	"aiworkforce/backend/internal/domain"
)

// Two people reorganizing at the same moment must never leave a loop: the store checks and writes in one step.
func TestConcurrentMovesNeverLeaveACycle(t *testing.T) {
	ctx := context.Background()
	svc, _, _ := newSvc(t)
	var ids []string
	parent := ""
	for i := 0; i < 24; i++ {
		d, err := svc.CreateDepartment(ctx, DepartmentInput{Name: fmt.Sprintf("D%02d", i), ParentID: ""})
		if err != nil {
			t.Fatal(err)
		}
		ids = append(ids, d.ID)
		_ = parent
	}
	var wg sync.WaitGroup
	for w := 0; w < 16; w++ {
		wg.Add(1)
		go func(seed int64) {
			defer wg.Done()
			r := rand.New(rand.NewSource(seed))
			for i := 0; i < 80; i++ {
				a, b := ids[r.Intn(len(ids))], ids[r.Intn(len(ids))]
				if r.Intn(8) == 0 {
					b = ""
				}
				if _, err := svc.MoveDepartment(ctx, a, b); err != nil && !errors.Is(err, domain.ErrInvalid) {
					t.Errorf("move %s under %s: %v", a, b, err)
					return
				}
			}
		}(int64(w))
	}
	wg.Wait()
	all, _ := svc.Departments(ctx)
	if err := ValidateDepartments(all); err != nil {
		t.Fatalf("the tree is not valid after concurrent moves: %v", err)
	}
	if len(all) != len(ids) {
		t.Fatalf("departments = %d, want %d", len(all), len(ids))
	}
}

func TestOppositeMovesAtTheSameMomentOnlyOneWins(t *testing.T) {
	ctx := context.Background()
	for round := 0; round < 40; round++ {
		svc, _, _ := newSvc(t)
		a, _ := svc.CreateDepartment(ctx, DepartmentInput{Name: "A"})
		b, _ := svc.CreateDepartment(ctx, DepartmentInput{Name: "B"})
		var wg sync.WaitGroup
		errs := make([]error, 2)
		wg.Add(2)
		go func() { defer wg.Done(); _, errs[0] = svc.MoveDepartment(ctx, a.ID, b.ID) }()
		go func() { defer wg.Done(); _, errs[1] = svc.MoveDepartment(ctx, b.ID, a.ID) }()
		wg.Wait()
		ok := 0
		for _, e := range errs {
			if e == nil {
				ok++
			} else if !errors.Is(e, domain.ErrInvalid) {
				t.Fatalf("the loser must be refused as invalid: %v", e)
			}
		}
		if ok != 1 {
			t.Fatalf("round %d: %d moves won (%v)", round, ok, errs)
		}
		all, _ := svc.Departments(ctx)
		if err := ValidateDepartments(all); err != nil {
			t.Fatal(err)
		}
	}
}

func TestArchiveAndRestoreKeepEverythingAndRefuseWhatIsWrong(t *testing.T) {
	ctx := context.Background()
	svc, _, _ := newSvc(t)
	now := time.Date(2026, 12, 9, 9, 0, 0, 0, time.UTC)
	svc.Now = func() time.Time { return now }
	fin, _ := svc.CreateDepartment(ctx, DepartmentInput{Name: "Finanzas"})
	cxp, _ := svc.CreateDepartment(ctx, DepartmentInput{Name: "Cuentas", ParentID: fin.ID})
	prov, _ := svc.CreateDepartment(ctx, DepartmentInput{Name: "Proveedores", ParentID: cxp.ID})
	if _, err := svc.ArchiveBranch(ctx, "ghost", "", ""); !errors.Is(err, domain.ErrNotFound) {
		t.Fatalf("unknown: %v", err)
	}
	ids, err := svc.ArchiveBranch(ctx, cxp.ID, "", "")
	if err != nil || len(ids) != 2 || ids[0] != cxp.ID {
		t.Fatalf("archive = %v %v", ids, err)
	}
	if all, _ := svc.Departments(ctx); len(all) != 1 {
		t.Fatalf("live = %v", all)
	}
	// a closed department cannot be closed again, moved, nor used as a parent
	if _, err := svc.ArchiveBranch(ctx, cxp.ID, "", ""); !errors.Is(err, domain.ErrNotFound) {
		t.Fatalf("twice: %v", err)
	}
	if _, err := svc.MoveDepartment(ctx, prov.ID, ""); !errors.Is(err, domain.ErrNotFound) {
		t.Fatalf("moving a closed one: %v", err)
	}
	if _, err := svc.CreateDepartment(ctx, DepartmentInput{Name: "Otra", ParentID: cxp.ID}); !errors.Is(err, domain.ErrInvalid) {
		t.Fatalf("under a closed parent: %v", err)
	}
	// its name is free
	again, err := svc.CreateDepartment(ctx, DepartmentInput{Name: "Cuentas", ParentID: fin.ID})
	if err != nil {
		t.Fatalf("a closed department must not hold its name: %v", err)
	}
	if _, err := svc.RestoreBranch(ctx, cxp.ID, false, ""); !errors.Is(err, domain.ErrConflict) {
		t.Fatalf("restore over a taken name: %v", err)
	}
	if err := svc.DeleteDepartment(ctx, again.ID); err != nil {
		t.Fatal(err)
	}
	// a department that is not the root of its batch is restored through the root
	if _, err := svc.RestoreBranch(ctx, prov.ID, false, ""); !errors.Is(err, domain.ErrConflict) {
		t.Fatalf("restoring the child of a batch: %v", err)
	}
	// restore at the top level
	if _, err := svc.RestoreBranch(ctx, cxp.ID, true, ""); err != nil {
		t.Fatal(err)
	}
	all, _ := svc.Departments(ctx)
	byID := map[string]string{}
	for _, d := range all {
		byID[d.ID] = d.ParentID
	}
	if len(all) != 3 || byID[cxp.ID] != "" || byID[prov.ID] != cxp.ID {
		t.Fatalf("restored = %v", byID)
	}
	// the archive keeps the period; after it nothing comes back
	if _, err := svc.ArchiveBranch(ctx, cxp.ID, ReasonMerged, fin.ID); err != nil {
		t.Fatal(err)
	}
	cl, _ := svc.Archived(ctx)
	if len(cl) != 2 || cl[0].Reason != ReasonMerged || cl[0].MergedInto != fin.ID && cl[1].MergedInto != fin.ID {
		t.Fatalf("closed = %+v", cl)
	}
	now = now.Add(RecoveryPeriod + time.Minute)
	if _, err := svc.RestoreBranch(ctx, cxp.ID, false, ""); !errors.Is(err, domain.ErrConflict) {
		t.Fatalf("after the period: %v", err)
	}
}
