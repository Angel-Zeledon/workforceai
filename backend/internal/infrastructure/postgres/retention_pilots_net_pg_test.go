package postgres

import (
	"context"
	"errors"
	"fmt"
	"os"
	"testing"
	"time"

	"github.com/jackc/pgx/v5"

	"aiworkforce/backend/internal/docretention"
	"aiworkforce/backend/internal/extagents"
	"aiworkforce/backend/internal/legalhold"
	"aiworkforce/backend/internal/pilots"
)

// Migration 1240 (the network policy of external agents): the policy round-trips, stays inside its organization, an
// organization that never set it is off, and the validation of the service refuses metadata ranges on a real database.
func TestPGExternalNetPolicy(t *testing.T) {
	env := testStore(t)
	ctx := context.Background()
	seedOrg(t, env.Store, "org-a")
	seedOrg(t, env.Store, "org-b")
	st := &ExtAgentStore{S: env.Store}
	svc := extagents.New(extagents.Config{Store: st, Sealer: pgFakeSealer{}, Transport: &pgFakeTransport{}})

	if p, err := svc.NetPolicy(ctx, "org-a"); err != nil || p.Enabled {
		t.Fatalf("never set = off: %+v %v", p, err)
	}
	if _, err := svc.SetNetPolicy(ctx, "org-a", "ti", extagents.NetPolicy{Enabled: true, Allow: []string{"169.254.169.254"}}); !errors.Is(err, extagents.ErrInvalid) {
		t.Fatalf("metadata: %v", err)
	}
	if _, err := svc.SetNetPolicy(ctx, "org-a", "ti", extagents.NetPolicy{Enabled: true, Allow: []string{"10.20.0.0/16", "erp.corp.example.local"}, Ports: []int{8443}}); err != nil {
		t.Fatal(err)
	}
	p, _ := svc.NetPolicy(ctx, "org-a")
	if !p.Enabled || len(p.Allow) != 2 || len(p.Ports) != 1 || p.Ports[0] != 8443 || p.UpdatedBy != "ti" || p.UpdatedAt.IsZero() {
		t.Fatalf("round trip: %+v", p)
	}
	if o, _ := svc.NetPolicy(ctx, "org-b"); o.Enabled || len(o.Allow) != 0 {
		t.Fatalf("org-b sees the policy of org-a: %+v", o)
	}
	if svc.Internal(ctx, "org-a") == nil || svc.Internal(ctx, "org-b") != nil {
		t.Fatal("only org-a reaches its private network")
	}
	// turning it off keeps the list but closes the door
	if _, err := svc.SetNetPolicy(ctx, "org-a", "ti", extagents.NetPolicy{Enabled: false, Allow: p.Allow}); err != nil {
		t.Fatal(err)
	}
	if svc.Internal(ctx, "org-a") != nil {
		t.Fatal("off is off")
	}
	// the migration runs twice and the down migration drops the table
	owner := env.owner(t)
	up, err := migrationsFS.ReadFile("migrations/1240_external_net_policy.sql")
	if err != nil {
		t.Fatal(err)
	}
	if _, err := owner.Exec(ctx, string(up)); err != nil {
		t.Fatalf("1240 twice: %v", err)
	}
	down, err := os.ReadFile("../../../migrations/down/1240_external_net_policy_down.sql")
	if err != nil {
		t.Fatal(err)
	}
	if _, err := owner.Exec(ctx, string(down)); err != nil {
		t.Fatal(err)
	}
	var reg *string
	if err := owner.QueryRow(ctx, `SELECT to_regclass('external_net_policy')::text`).Scan(&reg); err != nil || reg != nil {
		t.Fatalf("down drops the table: %v %v", reg, err)
	}
}

// Migration 1241 and the drive: classification by folder, tag and explicit choice; the department of a file; the legal hold
// as a veto in the SQL that deletes; nothing crosses organizations; the log is append-only; the migration is idempotent.
func TestPGDocumentRetention(t *testing.T) {
	env := testStore(t)
	ctx := context.Background()
	seedOrg(t, env.Store, "org-a")
	seedOrg(t, env.Store, "org-b")
	now := time.Now().UTC().Truncate(time.Microsecond)
	old := now.AddDate(0, 0, -400)

	folder := func(org, id, parent, name, path, kind, ref string) {
		t.Helper()
		if err := env.exec(ctx, org, `INSERT INTO drive_folders (org_id, id, parent_id, name, path, root_kind, ref_id, created_by) VALUES ($1,$2,NULLIF($3,''),$4,$5,$6,$7,'{}')`,
			org, id, parent, name, path, kind, ref); err != nil {
			t.Fatal(err)
		}
	}
	file := func(org, id, folderID, author, tags string, created time.Time) {
		t.Helper()
		if err := env.exec(ctx, org, `INSERT INTO drive_files (org_id, id, folder_id, name, mime, size_bytes, current_version, tags, created_by, updated_by, created_at, updated_at)
			VALUES ($1,$2,$3,$4,'application/pdf',10,1,$5::jsonb, $6::jsonb, $6::jsonb, $7, $7)`,
			org, id, folderID, id+".pdf", tags, fmt.Sprintf(`{"kind":"user","id":"%s"}`, author), created); err != nil {
			t.Fatal(err)
		}
	}
	folder("org-a", "f-off", "", "offices", "/offices", "offices", "")
	folder("org-a", "f-ventas", "f-off", "Ventas", "/offices/Ventas", "offices", "ventas")
	folder("org-a", "f-ventas-mx", "f-ventas", "MX", "/offices/Ventas/MX", "offices", "ventas-mx")
	folder("org-a", "f-ventas-sub", "f-ventas", "Facturas", "/offices/Ventas/Facturas", "shared", "")
	folder("org-a", "f-legal", "f-off", "Legal", "/offices/Legal", "offices", "legal")
	folder("org-b", "f-b", "", "Shared", "/Shared", "shared", "")
	file("org-a", "inv-folder", "f-ventas-sub", "luis", `[]`, old)                 // classified by the rule of its folder
	file("org-a", "inv-mx", "f-ventas-mx", "luis", `["doctype:PLACEHOLDER"]`, old) // classified by tag; the department is ventas-mx
	file("org-a", "inv-explicit", "f-legal", "luis", `[]`, old)                    // explicit
	file("org-a", "inv-held", "f-legal", "ana", `[]`, old)                         // written by a held person
	file("org-a", "inv-new", "f-legal", "luis", `[]`, now.AddDate(0, 0, -5))       // not over
	file("org-a", "untyped", "f-legal", "luis", `[]`, old)                         // never classified
	file("org-b", "other-org", "f-b", "luis", `[]`, old)

	st := &docretention.PgStore{DB: env.Store}
	lh := &legalhold.PgStore{DB: env.Store}
	holds := &legalhold.Service{Store: lh, Expand: lh}
	n := 0
	svc := &docretention.Service{Store: st, Files: st, Holds: holds, NewID: func() string { n++; return fmt.Sprintf("%04d", n) },
		Tree: docretention.MemTree{"ventas": "", "ventas-mx": "ventas", "legal": ""}}
	inv, err := svc.CreateType(ctx, "org-a", "cumplimiento", docretention.TypeInput{Name: "Factura"})
	if err != nil {
		t.Fatal(err)
	}
	// the tag names the type created above
	if err := env.exec(ctx, "org-a", `UPDATE drive_files SET tags=$1::jsonb WHERE org_id='org-a' AND id='inv-mx'`, fmt.Sprintf(`["doctype:%s"]`, inv.ID)); err != nil {
		t.Fatal(err)
	}
	if _, err := svc.SetPolicy(ctx, "org-a", "cumplimiento", docretention.Policy{TypeID: inv.ID, RetainDays: 365}); err != nil {
		t.Fatal(err)
	}
	if _, err := svc.SetPolicy(ctx, "org-a", "cumplimiento", docretention.Policy{OfficeID: "ventas-mx", TypeID: inv.ID, RetainDays: 1000}); err != nil { // the branch keeps it longer
		t.Fatal(err)
	}
	if err := svc.SetFolderRule(ctx, "org-a", "cumplimiento", "f-ventas-sub", inv.ID); err != nil {
		t.Fatal(err)
	}
	if err := svc.SetFolderRule(ctx, "org-a", "cumplimiento", "f-nope", inv.ID); err == nil {
		t.Fatal("a folder that does not exist")
	}
	if _, err := svc.Classify(ctx, "org-a", "ana", "inv-explicit", inv.ID, nil); err != nil {
		t.Fatal(err)
	}
	if _, err := svc.Classify(ctx, "org-a", "ana", "inv-held", inv.ID, nil); err != nil {
		t.Fatal(err)
	}
	if _, err := svc.Classify(ctx, "org-a", "ana", "inv-new", inv.ID, nil); err != nil {
		t.Fatal(err)
	}
	if _, err := svc.Classify(ctx, "org-a", "ana", "other-org", inv.ID, nil); !errors.Is(err, docretention.ErrNotFound) {
		t.Fatalf("a file of another organization: %v", err)
	}
	if _, err := svc.CreateType(ctx, "org-b", "x", docretention.TypeInput{Name: "factura"}); err != nil {
		t.Fatalf("names are per organization: %v", err)
	}
	if _, err := holds.Open(ctx, "org-a", "legal", legalhold.OpenInput{Scope: legalhold.ScopePerson, Target: "ana", Reason: "investigación interna"}); err != nil {
		t.Fatal(err)
	}

	plan, err := svc.Preview(ctx, "org-a")
	if err != nil {
		t.Fatal(err)
	}
	// inv-folder and inv-explicit are due (365 days); inv-mx is kept (its branch says 1000); inv-held is held; inv-new is not over
	if plan.Counts[docretention.StateDue] != 2 || plan.Counts[docretention.StateHeld] != 1 || plan.Counts[docretention.StateNotDue] != 2 || plan.Unclassified != 1 {
		t.Fatalf("plan: %+v unclassified %d", plan.Counts, plan.Unclassified)
	}
	res, err := svc.Run(ctx, "org-a", "cumplimiento")
	if err != nil || res.Trashed != 2 {
		t.Fatalf("run: %+v %v", res, err)
	}
	alive := func(org, id string) bool {
		var n int
		if err := env.Store.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
			return tx.QueryRow(ctx, `SELECT count(*) FROM drive_files WHERE org_id=$1 AND id=$2 AND deleted_at IS NULL`, org, id).Scan(&n)
		}); err != nil {
			t.Fatal(err)
		}
		return n == 1
	}
	for id, want := range map[string]bool{"inv-folder": false, "inv-explicit": false, "inv-mx": true, "inv-held": true, "inv-new": true, "untyped": true} {
		if alive("org-a", id) != want {
			t.Errorf("%s alive = %v, want %v", id, !want, want)
		}
	}
	if !alive("org-b", "other-org") {
		t.Fatal("another organization is never touched")
	}
	log, _ := svc.Log(ctx, "org-a", 10)
	if len(log) != 2 || log[0].TypeName != "Factura" || log[0].Rule.RetainDays != 365 {
		t.Fatalf("log: %+v", log)
	}
	if other, _ := svc.Log(ctx, "org-b", 10); len(other) != 0 {
		t.Fatalf("org-b reads the log of org-a: %+v", other)
	}
	// the janitor's own SQL judges the hold again: a hold opened after the plan saves the file
	if _, err := holds.Open(ctx, "org-a", "legal", legalhold.OpenInput{Scope: legalhold.ScopePerson, Target: "luis", Reason: "otra investigación"}); err != nil {
		t.Fatal(err)
	}
	done, err := st.Trash(ctx, "org-a", []docretention.TrashItem{{FileID: "inv-mx", UpdatedAt: old}}, []string{"luis"})
	if err != nil || len(done) != 0 || !alive("org-a", "inv-mx") {
		t.Fatalf("held at the moment of deleting: %v %v", done, err)
	}
	// a file edited after the plan is left alone
	done, err = st.Trash(ctx, "org-a", []docretention.TrashItem{{FileID: "inv-mx", UpdatedAt: old.Add(-time.Hour)}}, nil)
	if err != nil || len(done) != 0 || !alive("org-a", "inv-mx") {
		t.Fatalf("changed since the plan: %v %v", done, err)
	}
	// the log is append-only for the application
	if err := env.exec(ctx, "org-a", `DELETE FROM doc_retention_log WHERE org_id='org-a'`); err == nil {
		t.Fatal("the deletion log must not be erasable by the application")
	}
	if err := env.exec(ctx, "org-a", `UPDATE doc_retention_log SET file_name='x' WHERE org_id='org-a'`); err == nil {
		t.Fatal("the deletion log must not be editable by the application")
	}
	// settings and the claim of the schedule
	if _, err := svc.SetEnabled(ctx, "org-a", "cumplimiento", true); err != nil {
		t.Fatal(err)
	}
	ok1, _ := st.ClaimRun(ctx, "org-a", now, 24*time.Hour)
	ok2, _ := st.ClaimRun(ctx, "org-a", now.Add(time.Hour), 24*time.Hour)
	ok3, _ := st.ClaimRun(ctx, "org-b", now, 24*time.Hour)
	if !ok1 || ok2 || ok3 {
		t.Fatalf("claim: %v %v %v (only an enabled organization, once per period)", ok1, ok2, ok3)
	}
	s, _ := svc.Settings(ctx, "org-a")
	if !s.Enabled || s.LastResult == nil || s.LastResult.Trashed != 2 {
		t.Fatalf("settings: %+v", s)
	}
	// migration twice, down
	owner := env.owner(t)
	up, _ := migrationsFS.ReadFile("migrations/1241_doc_retention.sql")
	if _, err := owner.Exec(ctx, string(up)); err != nil {
		t.Fatalf("1241 twice: %v", err)
	}
	down, err := os.ReadFile("../../../migrations/down/1241_doc_retention_down.sql")
	if err != nil {
		t.Fatal(err)
	}
	if _, err := owner.Exec(ctx, string(down)); err != nil {
		t.Fatal(err)
	}
	var reg *string
	if err := owner.QueryRow(ctx, `SELECT to_regclass('doc_types')::text`).Scan(&reg); err != nil || reg != nil {
		t.Fatalf("down drops the tables: %v %v", reg, err)
	}
}

// Migration 1242 (pilots): the pilot and its decisions round-trip with their dates, a decision date before the start is
// refused by the database, another organization never sees a pilot, the reminders are claimed once per tier, and the gate
// follows the named people.
func TestPGPilots(t *testing.T) {
	env := testStore(t)
	ctx := context.Background()
	seedOrg(t, env.Store, "org-a")
	seedOrg(t, env.Store, "org-b")
	st := &pilots.PgStore{DB: env.Store}
	clock := time.Date(2026, 12, 9, 10, 0, 0, 0, time.UTC)
	n := 0
	svc := &pilots.Service{Store: st, People: pgPeople{"org-a": {"ana": "Ana", "luis": "Luis", "boss": "Dirección"}, "org-b": {"zoe": "Zoe"}},
		Now: func() time.Time { return clock }, NewID: func() string { n++; return fmt.Sprintf("%03d", n) }}
	in := pilots.Input{Name: "Piloto de contratos", SponsorID: "boss", StartDate: "2026-12-10", DecisionDate: "2027-01-20", BudgetUSD: 300, Offices: []string{"legal"},
		Participants: []string{"ana"}, Criteria: []pilots.CriterionInput{{Name: "Casos", Metric: pilots.MetricCases, Target: 20}}}
	p, err := svc.Create(ctx, "org-a", "boss", in)
	if err != nil {
		t.Fatal(err)
	}
	got, err := svc.Get(ctx, "org-a", p.ID)
	if err != nil || got.StartDate != "2026-12-10" || got.DecisionDate != "2027-01-20" || got.BudgetUSD != 300 || len(got.Criteria) != 1 || got.Participants[0].Name != "Ana" || !got.RestrictAccess {
		t.Fatalf("round trip: %+v %v", got, err)
	}
	if _, err := svc.Get(ctx, "org-b", p.ID); !errors.Is(err, pilots.ErrNotFound) {
		t.Fatalf("org-b sees the pilot of org-a: %v", err)
	}
	if l, _ := svc.List(ctx, "org-b"); len(l) != 0 {
		t.Fatal("org-b lists the pilots of org-a")
	}
	if err := env.exec(ctx, "org-a", `UPDATE pilots SET decision_date='2026-11-01' WHERE org_id='org-a'`); err == nil {
		t.Fatal("the database refuses a decision date before the start")
	}
	if err := env.exec(ctx, "org-b", `UPDATE pilots SET status='ended' WHERE org_id='org-a'`); err != nil {
		t.Logf("cross-org update refused: %v", err)
	}
	if again, _ := svc.Get(ctx, "org-a", p.ID); again.Status != pilots.StatusOpen {
		t.Fatal("RLS: another organization cannot change a pilot")
	}
	if svc.Allowed(ctx, "org-a", "luis", false) || !svc.Allowed(ctx, "org-a", "ana", false) || !svc.Allowed(ctx, "org-b", "zoe", false) {
		t.Fatal("the gate follows the named people of the organization")
	}
	// reminders: once per tier and date
	clock = time.Date(2027, 1, 13, 8, 0, 0, 0, time.UTC)
	if d, err := svc.Reminders(ctx, "org-a"); err != nil || len(d) != 1 || d[0].Tier != pilots.Tier7 {
		t.Fatalf("reminder: %+v %v", d, err)
	}
	if d, _ := svc.Reminders(ctx, "org-a"); len(d) != 0 {
		t.Fatalf("the same reminder twice: %+v", d)
	}
	// extend and end keep the decisions
	x, err := svc.Decide(ctx, "org-a", "boss", p.ID, pilots.DecideInput{Outcome: pilots.DecideExtend, NewDecisionDate: "2027-02-15", Note: "más casos"})
	if err != nil || x.Extensions != 1 || x.DecisionDate != "2027-02-15" {
		t.Fatalf("extend: %+v %v", x, err)
	}
	e, err := svc.Decide(ctx, "org-a", "boss", p.ID, pilots.DecideInput{Outcome: pilots.DecideEnd})
	if err != nil || e.Status != pilots.StatusEnded || len(e.Decisions) != 2 || e.ClosedAt == nil {
		t.Fatalf("end: %+v %v", e, err)
	}
	if re, _ := svc.Get(ctx, "org-a", p.ID); len(re.Decisions) != 2 || re.Decisions[0].Outcome != pilots.DecideExtend {
		t.Fatalf("decisions persisted: %+v", re.Decisions)
	}
	if svc.Allowed(ctx, "org-a", "ana", false) {
		t.Fatal("after the end only administrators get in")
	}
	// migration twice, down
	owner := env.owner(t)
	up, _ := migrationsFS.ReadFile("migrations/1242_pilots.sql")
	if _, err := owner.Exec(ctx, string(up)); err != nil {
		t.Fatalf("1242 twice: %v", err)
	}
	down, err := os.ReadFile("../../../migrations/down/1242_pilots_down.sql")
	if err != nil {
		t.Fatal(err)
	}
	if _, err := owner.Exec(ctx, string(down)); err != nil {
		t.Fatal(err)
	}
	var reg *string
	if err := owner.QueryRow(ctx, `SELECT to_regclass('pilots')::text`).Scan(&reg); err != nil || reg != nil {
		t.Fatalf("down drops the table: %v %v", reg, err)
	}
}

type pgPeople map[string]map[string]string

func (p pgPeople) Member(_ context.Context, org, user string) (string, bool) {
	n, ok := p[org][user]
	return n, ok
}
