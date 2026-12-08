package postgres

import (
	"context"
	"errors"
	"testing"
	"time"

	"github.com/jackc/pgx/v5"

	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/offices"
	"aiworkforce/backend/internal/positions"
)

// Integration test of the reorganisations (P9; TEST_DATABASE_URL, see store_rls_test.go): positions change
// department with their holders and keep their names unique, the notes of an office go to another one, and the
// re-keying of everything that hangs from a department id runs on every table it names.
func TestReorgPostgres(t *testing.T) {
	env := testStore(t)
	ctx := context.Background()
	seedOrg(t, env.Store, "org-a")
	seedOrg(t, env.Store, "org-b")
	now := time.Now().UTC()

	ps := &PositionsStore{S: env.Store}
	a := positions.Position{ID: "pos_a", OfficeID: "d-old", Name: "Analista", Library: []positions.Folder{{Path: "/Offices/Old", Level: positions.LevelEdit}}, CreatedAt: now, UpdatedAt: now}
	b := positions.Position{ID: "pos_b", OfficeID: "d-old", Name: "Cierre", CreatedAt: now, UpdatedAt: now}
	other := positions.Position{ID: "pos_x", OfficeID: "d-new", Name: "Analista", CreatedAt: now, UpdatedAt: now}
	if err := ps.SavePositions(ctx, "org-a", []positions.Position{a, b, other}); err != nil {
		t.Fatal(err)
	}
	if err := ps.SetAssignment(ctx, "org-a", positions.Assignment{AgentID: "valeria", PositionID: a.ID, OfficeID: "d-old", AssignedAt: now}); err != nil {
		t.Fatal(err)
	}
	// the same name in the destination is refused
	if err := ps.TransferPositions(ctx, "org-a", "d-new", []positions.Position{a}); !errors.Is(err, domain.ErrConflict) {
		t.Fatalf("name clash: %v", err)
	}
	a.Name, a.Library = "Analista (Old)", []positions.Folder{{Path: "/Offices/New/De Old", Level: positions.LevelEdit}}
	if err := ps.TransferPositions(ctx, "org-a", "d-new", []positions.Position{a, b}); err != nil {
		t.Fatalf("transfer: %v", err)
	}
	got, err := ps.GetPosition(ctx, "org-a", a.ID)
	if err != nil || got.OfficeID != "d-new" || got.Name != "Analista (Old)" || got.Library[0].Path != "/Offices/New/De Old" {
		t.Fatalf("moved position: %+v %v", got, err)
	}
	if x, err := ps.AssignmentOf(ctx, "org-a", "valeria"); err != nil || x.OfficeID != "d-new" || x.PositionID != a.ID {
		t.Fatalf("holder follows: %+v %v", x, err)
	}
	if list, _ := ps.ListPositions(ctx, "org-a", "d-old"); len(list) != 0 {
		t.Fatalf("nothing left behind: %v", list)
	}

	// notes of an office
	os := &OfficesStore{S: env.Store}
	if err := os.PutNote(ctx, "org-a", offices.Note{ID: "n1", Scope: offices.ScopeOffice, OwnerRef: "d-old", Text: "x", CreatedBy: "u", CreatedAt: now}); err != nil {
		t.Fatal(err)
	}
	if err := os.PutNote(ctx, "org-a", offices.Note{ID: "n2", Scope: offices.ScopePerson, OwnerRef: "d-old", Text: "y", CreatedBy: "u", CreatedAt: now}); err != nil {
		t.Fatal(err)
	}
	if n, err := os.MoveNotes(ctx, "org-a", "d-old", "d-new"); err != nil || n != 1 {
		t.Fatalf("notes moved = %d %v", n, err)
	}
	if ns, _ := os.ListNotes(ctx, "org-a", offices.ScopeOffice, "d-new"); len(ns) != 1 {
		t.Fatalf("notes in the new office: %v", ns)
	}
	if ns, _ := os.ListNotes(ctx, "org-a", offices.ScopePerson, "d-old"); len(ns) != 1 {
		t.Fatalf("a personal note is not an office note: %v", ns)
	}

	// everything else: a share between departments, and the tables exist with the columns named
	if err := env.Store.exec(ctx, "org-a", `INSERT INTO drive_office_shares (org_id, id, path, kind, owner_office_id, target_office_id, status, requested_by)
		VALUES ('org-a','s1','/Offices/Old/Contratos','folder','d-old','d-other','active','u'), ('org-a','s2','/Offices/Other/Doc','file','d-other','d-old','active','u')`); err != nil {
		t.Fatal(err)
	}
	rs := &ReorgStore{S: env.Store}
	c, err := rs.Count(ctx, "org-a", "d-old")
	if err != nil || c.Shares != 1 {
		t.Fatalf("count = %+v %v", c, err)
	}
	if _, err := rs.Move(ctx, "org-a", "d-old", "d-new", "/Offices/Old", "/Offices/New/De Old"); err != nil {
		t.Fatalf("move: %v", err)
	}
	err = env.Store.WithOrgTx(ctx, "org-a", func(tx pgx.Tx) error {
		var owner, path, target string
		if err := tx.QueryRow(ctx, `SELECT owner_office_id, path FROM drive_office_shares WHERE id='s1'`).Scan(&owner, &path); err != nil {
			return err
		}
		if err := tx.QueryRow(ctx, `SELECT target_office_id FROM drive_office_shares WHERE id='s2'`).Scan(&target); err != nil {
			return err
		}
		if owner != "d-new" || path != "/Offices/New/De Old/Contratos" || target != "d-new" {
			t.Fatalf("shares: owner=%s path=%s target=%s", owner, path, target)
		}
		return nil
	})
	if err != nil {
		t.Fatal(err)
	}
	if c, _ := rs.Count(ctx, "org-b", "d-old"); c.Total() != 0 {
		t.Fatalf("another organization counts nothing: %+v", c)
	}
}
