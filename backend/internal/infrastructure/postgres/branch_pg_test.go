package postgres

import (
	"context"
	"errors"
	"fmt"
	"math/rand"
	"os"
	"sync"
	"testing"
	"time"

	"aiworkforce/backend/internal/branch"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/orgchart"
)

func chartParents(t *testing.T, oc *OrgChartStore, org string) map[string]string {
	t.Helper()
	got, err := oc.ListDepartments(context.Background(), org)
	if err != nil {
		t.Fatal(err)
	}
	out := map[string]string{}
	for _, d := range got {
		out[d.ID] = d.ParentID
	}
	return out
}

// Migration 1220 (soft delete of branches) and the atomic tree operations: closing keeps the rows and frees the names,
// restoring refuses what is wrong, nothing hangs from a closed department, two moves at the same moment never leave a
// loop, the organizations do not see each other, the down refuses while something is closed and the up can run again.
func TestPGDepartmentArchive(t *testing.T) {
	env := testStore(t)
	st := env.Store
	ctx := context.Background()
	seedOrg(t, st, "org-a")
	seedOrg(t, st, "org-b")
	oc := &OrgChartStore{S: st}
	now := time.Now().UTC().Truncate(time.Second)
	put := func(org, id, name, parent string) error {
		return oc.PutDepartment(ctx, org, orgchart.Department{ID: id, Name: name, ParentID: parent, CreatedAt: now, UpdatedAt: now})
	}
	for _, d := range [][3]string{{"fin", "Finanzas", ""}, {"cxp", "Cuentas por pagar", "fin"}, {"prov", "Proveedores", "cxp"}, {"tes", "Tesorería", "fin"}, {"ven", "Ventas", ""}} {
		if err := put("org-a", d[0], d[1], d[2]); err != nil {
			t.Fatalf("%s: %v", d[0], err)
		}
	}
	if err := put("org-b", "fin", "Finanzas", ""); err != nil {
		t.Fatal(err)
	}

	// closing a branch takes the whole branch and keeps every row
	ids, err := oc.ArchiveBranch(ctx, "org-a", "cxp", orgchart.ArchiveInput{By: "u1", Reason: orgchart.ReasonArchived, Batch: "b1", At: now})
	if err != nil || len(ids) != 2 || ids[0] != "cxp" {
		t.Fatalf("archive = %v %v", ids, err)
	}
	if got := chartParents(t, oc, "org-a"); len(got) != 3 || got["tes"] != "fin" {
		t.Fatalf("live = %v", got)
	}
	var rows int
	_ = env.owner(t).QueryRow(ctx, `SELECT count(*) FROM departments WHERE org_id='org-a'`).Scan(&rows)
	if rows != 5 {
		t.Fatalf("nothing is deleted: %d rows", rows)
	}
	closed, err := oc.ListArchived(ctx, "org-a")
	if err != nil || len(closed) != 2 {
		t.Fatalf("closed = %v %v", closed, err)
	}
	roots := 0
	for _, c := range closed {
		if c.Root {
			roots++
			if c.ID != "cxp" || c.Batch != "b1" || c.RecoverUntil.Sub(now) != orgchart.RecoveryPeriod {
				t.Fatalf("root = %+v", c)
			}
		}
	}
	if roots != 1 {
		t.Fatalf("roots = %d", roots)
	}
	if other, _ := oc.ListArchived(ctx, "org-b"); len(other) != 0 {
		t.Fatalf("another organization sees closed departments: %v", other)
	}
	// a closed department cannot be closed again, moved, deleted or rewritten, and nothing can hang from it
	if _, err := oc.ArchiveBranch(ctx, "org-a", "cxp", orgchart.ArchiveInput{Batch: "b2", At: now}); !errors.Is(err, domain.ErrNotFound) {
		t.Fatalf("twice: %v", err)
	}
	if _, _, err := oc.MoveChecked(ctx, "org-a", "prov", "ven", now); !errors.Is(err, domain.ErrNotFound) {
		t.Fatalf("moving a closed one: %v", err)
	}
	if err := oc.DeleteDepartment(ctx, "org-a", "cxp"); !errors.Is(err, domain.ErrNotFound) {
		t.Fatalf("deleting a closed one: %v", err)
	}
	if err := put("org-a", "cxp", "Cuentas por pagar", "fin"); !errors.Is(err, domain.ErrConflict) {
		t.Fatalf("rewriting a closed one: %v", err)
	}
	if err := put("org-a", "nuevo", "Nuevo", "cxp"); !errors.Is(err, domain.ErrConflict) {
		t.Fatalf("a department under a closed one: %v", err)
	}
	if _, _, err := oc.MoveChecked(ctx, "org-a", "tes", "cxp", now); !errors.Is(err, domain.ErrNotFound) {
		t.Fatalf("moving under a closed one: %v", err)
	}
	// its name is free among the live siblings (the unique index covers the live ones only)
	if err := put("org-a", "cxp2", "cuentas por pagar", "fin"); err != nil {
		t.Fatalf("the name of a closed department must be free: %v", err)
	}
	if _, err := oc.RestoreBranch(ctx, "org-a", "cxp", false, "", now); !errors.Is(err, domain.ErrConflict) {
		t.Fatalf("restoring over a taken name: %v", err)
	}
	if _, err := oc.RestoreBranch(ctx, "org-a", "prov", false, "", now); !errors.Is(err, domain.ErrConflict) {
		t.Fatalf("restoring the child of a batch: %v", err)
	}
	if err := oc.DeleteDepartment(ctx, "org-a", "cxp2"); err != nil {
		t.Fatal(err)
	}
	// the recovery period
	if _, err := oc.RestoreBranch(ctx, "org-a", "cxp", false, "", now.Add(orgchart.RecoveryPeriod+time.Hour)); !errors.Is(err, domain.ErrConflict) {
		t.Fatalf("after the period: %v", err)
	}
	// restoring under a parent that is closed too is refused, and elsewhere is allowed
	if _, err := oc.ArchiveBranch(ctx, "org-a", "fin", orgchart.ArchiveInput{Batch: "b3", At: now}); err != nil {
		t.Fatal(err)
	}
	if _, err := oc.RestoreBranch(ctx, "org-a", "cxp", false, "", now); !errors.Is(err, domain.ErrConflict) {
		t.Fatalf("under a closed parent: %v", err)
	}
	if _, err := oc.RestoreBranch(ctx, "org-a", "cxp", true, "fin", now); !errors.Is(err, domain.ErrConflict) {
		t.Fatalf("under a closed parent chosen by hand: %v", err)
	}
	if _, err := oc.RestoreBranch(ctx, "org-a", "cxp", true, "ven", now); err != nil {
		t.Fatalf("restore under Ventas: %v", err)
	}
	if got := chartParents(t, oc, "org-a"); got["cxp"] != "ven" || got["prov"] != "cxp" || len(got) != 3 {
		t.Fatalf("after the restore = %v", got)
	}
	if closed, _ = oc.ListArchived(ctx, "org-a"); len(closed) != 2 { // fin and tes of batch b3
		t.Fatalf("still closed = %v", closed)
	}

	// the down refuses while something is closed; the up is idempotent
	owner := env.owner(t)
	exec := func(sql string) error { _, err := owner.Exec(ctx, sql); return err }
	down, err := os.ReadFile("../../../migrations/down/1220_department_archive_down.sql")
	if err != nil {
		t.Fatal(err)
	}
	if err := exec(string(down)); err == nil {
		t.Fatal("the down went through with closed departments")
	}
	if _, err := oc.RestoreBranch(ctx, "org-a", "fin", true, "", now); err != nil {
		t.Fatal(err)
	}
	if err := exec(string(down)); err != nil {
		t.Fatalf("down: %v", err)
	}
	var col *string
	_ = owner.QueryRow(ctx, `SELECT column_name FROM information_schema.columns WHERE table_name='departments' AND column_name='deleted_at'`).Scan(&col)
	if col != nil {
		t.Fatal("the down left the column")
	}
	up, err := migrationsFS.ReadFile("migrations/1220_department_archive.sql")
	if err != nil {
		t.Fatal(err)
	}
	for i := 0; i < 2; i++ {
		if err := exec(string(up)); err != nil {
			t.Fatalf("up #%d: %v", i+1, err)
		}
	}
	if _, err := oc.ArchiveBranch(ctx, "org-a", "fin", orgchart.ArchiveInput{Batch: "b9", At: now}); err != nil {
		t.Fatalf("after the up again: %v", err)
	}
}

// Two people moving branches at the same moment: the tree is checked and written in one step, so it is never left with a loop.
func TestPGConcurrentMovesNeverLeaveACycle(t *testing.T) {
	env := testStore(t)
	st := env.Store
	ctx := context.Background()
	seedOrg(t, st, "org-a")
	oc := &OrgChartStore{S: st}
	now := time.Now().UTC().Truncate(time.Second)
	var ids []string
	for i := 0; i < 12; i++ {
		id := fmt.Sprintf("d%02d", i)
		if err := oc.PutDepartment(ctx, "org-a", orgchart.Department{ID: id, Name: id, CreatedAt: now, UpdatedAt: now}); err != nil {
			t.Fatal(err)
		}
		ids = append(ids, id)
	}
	var wg sync.WaitGroup
	for w := 0; w < 8; w++ {
		wg.Add(1)
		go func(seed int64) {
			defer wg.Done()
			r := rand.New(rand.NewSource(seed))
			for i := 0; i < 25; i++ {
				a, b := ids[r.Intn(len(ids))], ids[r.Intn(len(ids))]
				if r.Intn(6) == 0 {
					b = ""
				}
				if _, _, err := oc.MoveChecked(ctx, "org-a", a, b, now); err != nil && !errors.Is(err, domain.ErrInvalid) {
					t.Errorf("move %s under %s: %v", a, b, err)
					return
				}
			}
		}(int64(w))
	}
	wg.Wait()
	got, _ := oc.ListDepartments(ctx, "org-a")
	if err := orgchart.ValidateDepartments(got); err != nil {
		t.Fatalf("the tree is not valid after concurrent moves: %v", err)
	}
	// opposite moves at the same moment: exactly one wins
	for round := 0; round < 10; round++ {
		a, b := fmt.Sprintf("x%d", round), fmt.Sprintf("y%d", round)
		for _, id := range []string{a, b} {
			if err := oc.PutDepartment(ctx, "org-a", orgchart.Department{ID: id, Name: id, CreatedAt: now, UpdatedAt: now}); err != nil {
				t.Fatal(err)
			}
		}
		errs := make([]error, 2)
		wg.Add(2)
		go func() { defer wg.Done(); _, _, errs[0] = oc.MoveChecked(ctx, "org-a", a, b, now) }()
		go func() { defer wg.Done(); _, _, errs[1] = oc.MoveChecked(ctx, "org-a", b, a, now) }()
		wg.Wait()
		if (errs[0] == nil) == (errs[1] == nil) {
			t.Fatalf("round %d: both or none won: %v", round, errs)
		}
	}
	// closing and moving the same branch at the same moment
	for round := 0; round < 5; round++ {
		p, c, dest := fmt.Sprintf("p%d", round), fmt.Sprintf("c%d", round), fmt.Sprintf("t%d", round)
		for _, d := range [][2]string{{p, ""}, {c, p}, {dest, ""}} {
			if err := oc.PutDepartment(ctx, "org-a", orgchart.Department{ID: d[0], Name: d[0], ParentID: d[1], CreatedAt: now, UpdatedAt: now}); err != nil {
				t.Fatal(err)
			}
		}
		wg.Add(2)
		go func() {
			defer wg.Done()
			_, _ = oc.ArchiveBranch(ctx, "org-a", p, orgchart.ArchiveInput{Batch: "r" + p, At: now})
		}()
		go func() { defer wg.Done(); _, _, _ = oc.MoveChecked(ctx, "org-a", c, dest, now) }()
		wg.Wait()
		live, _ := oc.ListDepartments(ctx, "org-a")
		parent := map[string]orgchart.Department{}
		for _, d := range live {
			parent[d.ID] = d
		}
		for _, d := range live {
			if d.ParentID != "" {
				if _, ok := parent[d.ParentID]; !ok {
					t.Fatalf("round %d: %s hangs from a department that is closed or gone (%s)", round, d.ID, d.ParentID)
				}
			}
		}
	}
}

// Migrations 1221 and 1222: ceilings and budget shares, isolated by organization, shares capped at 100 % per parent even
// when two writers race, downs and ups.
func TestPGBranchCeilingsAndShares(t *testing.T) {
	env := testStore(t)
	st := env.Store
	ctx := context.Background()
	seedOrg(t, st, "org-a")
	seedOrg(t, st, "org-b")
	bs := &BranchStore{S: st}
	if err := bs.SetCeiling(ctx, "org-a", "fin", "rules", "u1"); err != nil {
		t.Fatal(err)
	}
	if err := bs.SetCeiling(ctx, "org-a", "fin", "suggest", "u1"); err != nil { // replaces
		t.Fatal(err)
	}
	if err := bs.SetCeiling(ctx, "org-a", "fin", "turbo", "u1"); err == nil {
		t.Fatal("an unknown level was stored")
	}
	if c, _ := bs.Ceilings(ctx, "org-a"); len(c) != 1 || c["fin"] != "suggest" {
		t.Fatalf("ceilings = %v", c)
	}
	if c, _ := bs.Ceilings(ctx, "org-b"); len(c) != 0 {
		t.Fatalf("another organization sees the ceilings: %v", c)
	}
	if err := bs.SetCeiling(ctx, "org-a", "fin", "", "u1"); err != nil {
		t.Fatal(err)
	}
	if c, _ := bs.Ceilings(ctx, "org-a"); len(c) != 0 {
		t.Fatalf("removed: %v", c)
	}

	sh := func(parent, child string, pct float64) branch.Share {
		return branch.Share{ParentID: parent, ChildID: child, Pct: pct}
	}
	if err := bs.SetShares(ctx, "org-a", "fin", []branch.Share{sh("fin", "cxp", 60), sh("fin", "tes", 40)}, "u1"); err != nil {
		t.Fatal(err)
	}
	if err := bs.SetShares(ctx, "org-a", "fin", []branch.Share{sh("fin", "cxp", 60), sh("fin", "tes", 41)}, "u1"); !errors.Is(err, domain.ErrInvalid) {
		t.Fatalf("over 100 %%: %v", err)
	}
	if err := bs.SetShares(ctx, "org-a", "fin", []branch.Share{sh("fin", "cxp", 0)}, "u1"); !errors.Is(err, domain.ErrInvalid) {
		t.Fatalf("zero: %v", err)
	}
	if got, _ := bs.Shares(ctx, "org-a"); len(got) != 2 || got[0].Pct+got[1].Pct != 100 {
		t.Fatalf("a refused split must keep the previous one: %v", got)
	}
	// a child has one share: giving it to another parent replaces the first
	if err := bs.SetShares(ctx, "org-a", "ven", []branch.Share{sh("ven", "cxp", 30)}, "u1"); err != nil {
		t.Fatal(err)
	}
	if got, _ := bs.Shares(ctx, "org-a"); len(got) != 2 {
		t.Fatalf("shares = %v", got)
	}
	if got, _ := bs.Shares(ctx, "org-b"); len(got) != 0 {
		t.Fatalf("another organization sees the shares: %v", got)
	}
	// two writers on the same parent: whoever is last wins whole, and the parent never goes over 100
	var wg sync.WaitGroup
	for i := 0; i < 8; i++ {
		wg.Add(1)
		go func(i int) {
			defer wg.Done()
			_ = bs.SetShares(ctx, "org-a", "fin", []branch.Share{sh("fin", "a", 50), sh("fin", fmt.Sprintf("k%d", i), 50)}, "u")
		}(i)
	}
	wg.Wait()
	var total float64
	got, _ := bs.Shares(ctx, "org-a")
	for _, s := range got {
		if s.ParentID == "fin" {
			total += s.Pct
		}
	}
	if total != 100 {
		t.Fatalf("the parent has %v %% allocated: %v", total, got)
	}
	if err := bs.DropShare(ctx, "org-a", "a"); err != nil {
		t.Fatal(err)
	}
	if err := bs.DropShares(ctx, "org-a", "fin"); err != nil {
		t.Fatal(err)
	}
	if got, _ := bs.Shares(ctx, "org-a"); len(got) != 1 || got[0].ParentID != "ven" {
		t.Fatalf("shares after the drops = %v", got)
	}

	// downs and ups
	owner := env.owner(t)
	for _, n := range []string{"1221_department_autonomy_ceilings", "1222_department_budget_shares"} {
		down, err := os.ReadFile("../../../migrations/down/" + n + "_down.sql")
		if err != nil {
			t.Fatal(err)
		}
		up, err := migrationsFS.ReadFile("migrations/" + n + ".sql")
		if err != nil {
			t.Fatal(err)
		}
		if _, err := owner.Exec(ctx, string(down)); err != nil {
			t.Fatalf("down %s: %v", n, err)
		}
		for i := 0; i < 2; i++ {
			if _, err := owner.Exec(ctx, string(up)); err != nil {
				t.Fatalf("up %s #%d: %v", n, i+1, err)
			}
		}
	}
	if c, _ := bs.Ceilings(ctx, "org-a"); len(c) != 0 {
		t.Fatalf("after down and up: %v", c)
	}
}

// Migration 1223: a closed branch past its period is closed for good: not listed, not restorable, rows kept.
func TestPGPurgeBatch(t *testing.T) {
	env := testStore(t)
	st := env.Store
	ctx := context.Background()
	seedOrg(t, st, "org-a")
	seedOrg(t, st, "org-b")
	oc := &OrgChartStore{S: st}
	now := time.Now().UTC().Truncate(time.Second)
	put := func(org, id, name, parent string) {
		if err := oc.PutDepartment(ctx, org, orgchart.Department{ID: id, Name: name, ParentID: parent, CreatedAt: now, UpdatedAt: now}); err != nil {
			t.Fatal(err)
		}
	}
	put("org-a", "fin", "Finanzas", "")
	put("org-a", "cxp", "Cuentas", "fin")
	put("org-b", "fin", "Finanzas", "")
	for _, org := range []string{"org-a", "org-b"} {
		if _, err := oc.ArchiveBranch(ctx, org, "fin", orgchart.ArchiveInput{Batch: "b1", At: now}); err != nil {
			t.Fatal(err)
		}
	}
	// still recoverable: nothing happens
	if ids, err := oc.PurgeBatch(ctx, "org-a", "b1", now.Add(24*time.Hour)); err != nil || len(ids) != 0 {
		t.Fatalf("early purge = %v %v", ids, err)
	}
	late := now.Add(orgchart.RecoveryPeriod + time.Hour)
	if ids, err := oc.PurgeBatch(ctx, "org-a", "nope", late); err != nil || len(ids) != 0 {
		t.Fatalf("unknown batch = %v %v", ids, err)
	}
	ids, err := oc.PurgeBatch(ctx, "org-a", "b1", late)
	if err != nil || len(ids) != 2 {
		t.Fatalf("purge = %v %v", ids, err)
	}
	if ids, _ = oc.PurgeBatch(ctx, "org-a", "b1", late); len(ids) != 0 {
		t.Fatalf("second purge = %v", ids)
	}
	if l, _ := oc.ListArchived(ctx, "org-a"); len(l) != 0 {
		t.Fatalf("purged branches are not listed: %v", l)
	}
	if l, _ := oc.ListArchived(ctx, "org-b"); len(l) != 1 {
		t.Fatalf("another organization is untouched: %v", l)
	}
	if _, err := oc.RestoreBranch(ctx, "org-a", "fin", false, "", now); err == nil {
		t.Fatal("a purged branch was restored")
	}
	var rows int
	_ = env.owner(t).QueryRow(ctx, `SELECT count(*) FROM departments WHERE org_id='org-a'`).Scan(&rows)
	if rows != 2 {
		t.Fatalf("nothing is physically deleted: %d rows", rows)
	}
	// down and up
	owner := env.owner(t)
	down, err := os.ReadFile("../../../migrations/down/1223_department_purged_down.sql")
	if err != nil {
		t.Fatal(err)
	}
	up, err := migrationsFS.ReadFile("migrations/1223_department_purged.sql")
	if err != nil {
		t.Fatal(err)
	}
	if _, err := owner.Exec(ctx, string(down)); err != nil {
		t.Fatalf("down: %v", err)
	}
	for i := 0; i < 2; i++ {
		if _, err := owner.Exec(ctx, string(up)); err != nil {
			t.Fatalf("up #%d: %v", i+1, err)
		}
	}
}
