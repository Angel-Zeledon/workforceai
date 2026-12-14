package postgres

import (
	"context"
	"encoding/json"
	"os"
	"testing"
	"time"

	"github.com/jackc/pgx/v5"

	"aiworkforce/backend/internal/bizrec"
	"aiworkforce/backend/internal/bizrec/biztest"
	"aiworkforce/backend/internal/grcops"
	"aiworkforce/backend/internal/offices"
	"aiworkforce/backend/internal/opsit"
	"aiworkforce/backend/internal/qehsops"
	"aiworkforce/backend/internal/treasuryops"
)

// opsit_docs (migration 1540): round trip, upsert that keeps the creator, secondary key, delete, and isolation between
// organizations under RLS (the policy is by organization; the isolation between offices is the service's, tested below).
func TestOpsitStorePostgres(t *testing.T) {
	st := testStore(t).Store
	ctx := context.Background()
	seedOrg(t, st, "org-o1")
	seedOrg(t, st, "org-o2")
	p := &opsit.PG{DB: st}
	d := opsit.Doc{Kind: opsit.KindTicket, ID: "t1", Dept: "d-ti", Ref: "u-ask", Data: json.RawMessage(`{"title":"VPN"}`), CreatedBy: "u-ask"}
	if err := p.Put(ctx, "org-o1", d); err != nil {
		t.Fatal(err)
	}
	d2 := d
	d2.Data, d2.CreatedBy = json.RawMessage(`{"title":"VPN caída"}`), "u-it"
	if err := p.Put(ctx, "org-o1", d2); err != nil {
		t.Fatal(err)
	}
	got, ok, err := p.Get(ctx, "org-o1", opsit.KindTicket, "t1")
	var title struct{ Title string }
	_ = json.Unmarshal(got.Data, &title)
	if err != nil || !ok || got.CreatedBy != "u-ask" || got.Dept != "d-ti" || title.Title != "VPN caída" {
		t.Fatalf("upsert keeps the creator: %+v %v %v", got, ok, err)
	}
	// the same id in another kind and in another organization are different documents
	if err := p.Put(ctx, "org-o1", opsit.Doc{Kind: opsit.KindAsset, ID: "t1", Data: json.RawMessage(`{}`)}); err != nil {
		t.Fatal(err)
	}
	if err := p.Put(ctx, "org-o2", opsit.Doc{Kind: opsit.KindTicket, ID: "t1", Dept: "d-ti", Ref: "u-ask", Data: json.RawMessage(`{"title":"otra empresa"}`)}); err != nil {
		t.Fatal(err)
	}
	if l, _ := p.List(ctx, "org-o1", opsit.KindTicket); len(l) != 1 || l[0].CreatedBy != "u-ask" {
		t.Fatalf("list org-o1 = %+v", l)
	}
	if l, _ := p.ByRef(ctx, "org-o2", opsit.KindTicket, "u-ask"); len(l) != 1 {
		t.Fatalf("byref org-o2 = %+v", l)
	}
	if l, _ := p.ByRef(ctx, "org-o1", opsit.KindTicket, "u-other"); len(l) != 0 {
		t.Fatalf("byref other person = %+v", l)
	}
	// org-o2 cannot read, overwrite or delete the documents of org-o1 (its transaction is bound to org-o2)
	if _, ok, _ := p.Get(ctx, "org-o2", opsit.KindAsset, "t1"); ok {
		t.Fatal("org-o2 reads an asset of org-o1")
	}
	if err := p.Delete(ctx, "org-o2", opsit.KindAsset, "t1"); err != nil {
		t.Fatal(err)
	}
	if _, ok, _ := p.Get(ctx, "org-o1", opsit.KindAsset, "t1"); !ok {
		t.Fatal("org-o2 deleted a document of org-o1")
	}
	// a write that names another organization is refused by the policy itself
	err = st.WithOrgTx(ctx, "org-o2", func(tx pgx.Tx) error {
		_, e := tx.Exec(ctx, `INSERT INTO opsit_docs (org_id, kind, id) VALUES ('org-o1','ticket','smuggled')`)
		return e
	})
	if err == nil {
		t.Fatal("the policy let org-o2 write into org-o1")
	}
	if err := p.Delete(ctx, "org-o1", opsit.KindAsset, "t1"); err != nil {
		t.Fatal(err)
	}
	if _, ok, _ := p.Get(ctx, "org-o1", opsit.KindAsset, "t1"); ok {
		t.Fatal("Delete did not delete")
	}
}

// Office isolation of the IT desk on Postgres: a person asking IT reads only their own tickets (never another person's),
// and never those of another organization.
func TestOpsitServiceOfficeIsolationPostgres(t *testing.T) {
	st := testStore(t).Store
	ctx := context.Background()
	seedOrg(t, st, "org-o1")
	seedOrg(t, st, "org-o2")
	now := time.Date(2026, 12, 14, 10, 0, 0, 0, time.UTC)
	svc := &opsit.Service{Store: &opsit.PG{DB: st}, Now: func() time.Time { return now }}
	ana := opsit.Actor{ID: "u-ana", Name: "Ana", Member: map[string]bool{"d-ven": true}}
	beto := opsit.Actor{ID: "u-beto", Name: "Beto", Member: map[string]bool{"d-fin": true}}
	if _, err := svc.OpenTicket(ctx, "org-o1", ana, opsit.TicketInput{Title: "No abre el correo"}); err != nil {
		t.Fatal(err)
	}
	if _, err := svc.OpenTicket(ctx, "org-o2", beto, opsit.TicketInput{Title: "De otra empresa"}); err != nil {
		t.Fatal(err)
	}
	if l, err := svc.Tickets(ctx, "org-o1", ana, ""); err != nil || len(l) != 1 || l[0].Title != "No abre el correo" {
		t.Fatalf("ana tickets %+v %v", l, err)
	}
	if l, _ := svc.Tickets(ctx, "org-o1", beto, ""); len(l) != 0 {
		t.Fatalf("a person of another office reads tickets that are not theirs: %+v", l)
	}
	if l, _ := svc.Tickets(ctx, "org-o2", ana, ""); len(l) != 0 {
		t.Fatalf("a person reads tickets of another organization: %+v", l)
	}
}

// Migration 1540: down removes the table, up (twice, idempotent) brings it back with row level security forced and one
// policy by organization. Two rounds.
func TestOpsitMigration1540DownAndUp(t *testing.T) {
	env := testStore(t)
	ctx := context.Background()
	seedOrg(t, env.Store, "org-o1")
	owner := env.owner(t)
	down, err := os.ReadFile("../../../migrations/down/1540_opsit_down.sql")
	if err != nil {
		t.Fatal(err)
	}
	up, err := migrationsFS.ReadFile("migrations/1540_opsit.sql")
	if err != nil {
		t.Fatal(err)
	}
	for round := 0; round < 2; round++ {
		if _, err := owner.Exec(ctx, string(down)); err != nil {
			t.Fatalf("down (%d): %v", round, err)
		}
		var reg *string
		_ = owner.QueryRow(ctx, `SELECT to_regclass('opsit_docs')::text`).Scan(&reg)
		if reg != nil {
			t.Fatalf("down left %s", *reg)
		}
		for i := 0; i < 2; i++ {
			if _, err := owner.Exec(ctx, string(up)); err != nil {
				t.Fatalf("up (%d,%d): %v", round, i, err)
			}
		}
		var forced bool
		var policies int
		_ = owner.QueryRow(ctx, `SELECT relforcerowsecurity FROM pg_class WHERE oid = to_regclass('opsit_docs')`).Scan(&forced)
		_ = owner.QueryRow(ctx, `SELECT count(*) FROM pg_policies WHERE tablename='opsit_docs' AND schemaname=current_schema()`).Scan(&policies)
		if !forced || policies != 1 {
			t.Fatalf("round %d: forced=%v policies=%d", round, forced, policies)
		}
	}
	p := &opsit.PG{DB: env.Store}
	if err := p.Put(ctx, "org-o1", opsit.Doc{Kind: opsit.KindStamp, ID: "s1", Data: json.RawMessage(`{}`)}); err != nil {
		t.Fatalf("put after up: %v", err)
	}
}

// work_records through treasuryops, grcops and qehsops: what a department writes is read by its own people and by nobody
// of another department, and by nobody of another organization.
func TestWorkRecordsOfTheTradesPostgres(t *testing.T) {
	st := testStore(t).Store
	ctx := context.Background()
	seedOrg(t, st, biztest.Org)
	seedOrg(t, st, "org-other")
	now := time.Date(2026, 12, 14, 10, 0, 0, 0, time.UTC)
	const tre, ven, cum, fin, qua, ope = "d-tre", "d-ven", "d-cum", "d-fin", "d-qua", "d-ope"
	core := biztest.CoreFor(t, &now, biztest.Trade{
		Depts: []offices.Dept{{ID: tre, Name: "Tesorería", HeadUser: "u-tlead"}, {ID: ven, Name: "Ventas", HeadUser: "u-vlead"},
			{ID: cum, Name: "Cumplimiento y auditoría", HeadUser: "u-clead"}, {ID: fin, Name: "Finanzas", HeadUser: "u-flead"},
			{ID: qua, Name: "Calidad y EHS", HeadUser: "u-qlead"}, {ID: ope, Name: "Operaciones", HeadUser: "u-olead"}},
		Place: map[string]string{"u-tlead": tre, "u-vlead": ven, "u-clead": cum, "u-aud1": cum, "u-flead": fin, "u-qlead": qua, "u-olead": ope, "u-o1": ope},
		People: []offices.Person{{UserID: "u-owner", Name: "Dueña", Admin: true}, {UserID: "u-tlead"}, {UserID: "u-vlead"}, {UserID: "u-clead"}, {UserID: "u-aud1"},
			{UserID: "u-flead"}, {UserID: "u-qlead"}, {UserID: "u-olead"}, {UserID: "u-o1"}},
	})
	core.Store = &BizRecStore{S: st}
	tlead, vlead, aud1, flead, qlead, o1 := bizrec.Actor{ID: "u-tlead"}, bizrec.Actor{ID: "u-vlead"}, bizrec.Actor{ID: "u-aud1"},
		bizrec.Actor{ID: "u-flead"}, bizrec.Actor{ID: "u-qlead"}, bizrec.Actor{ID: "u-o1"}
	org := biztest.Org

	ts := treasuryops.New(core)
	if _, err := ts.SaveAccount(ctx, org, tlead, "", treasuryops.AccountInput{OfficeID: tre, Bank: "Banco Ejemplo", Alias: "Operativa MXN", Currency: "mxn", AccountRef: "012345678901234567", JointOver: 500_000,
		Signatories: []treasuryops.Signatory{{PersonID: "u-tlead", Name: "Ana", Class: "A", MaxAmount: 2_000_000, From: "2026-01-01", Until: "2027-12-31", Source: "Poder 1"}}}); err != nil {
		t.Fatalf("account: %v", err)
	}
	if l, err := ts.Accounts(ctx, org, tlead, tre); err != nil || len(l) != 1 || l[0].Last4 != "4567" {
		t.Fatalf("treasury leader reads %+v %v", l, err)
	}
	if l, _ := ts.Accounts(ctx, org, vlead, tre); len(l) != 0 {
		t.Fatalf("Sales reads the accounts of Treasury: %+v", l)
	}
	gs := grcops.New(core)
	if _, err := gs.SaveControl(ctx, org, aud1, "", grcops.ControlInput{OfficeID: cum, Code: "C-AP-01", Name: "Aprobación de pagos", OwnerID: "u-flead", AreaOfficeID: fin, Frequency: "quarterly", Type: "preventive", Key: true}); err != nil {
		t.Fatalf("control: %v", err)
	}
	if l, err := gs.Controls(ctx, org, aud1, cum); err != nil || len(l) != 1 {
		t.Fatalf("compliance reads %+v %v", l, err)
	}
	if l, _ := gs.Controls(ctx, org, o1, cum); len(l) != 0 {
		t.Fatalf("Operations reads the controls of Compliance: %+v", l)
	}
	qs := qehsops.New(core)
	inc, err := qs.ReportIncident(ctx, org, o1, qehsops.IncidentInput{OfficeID: qua, SiteOfficeID: ope, Type: "near_miss", OccurredOn: "2026-12-13", Location: "Muelle 2", Description: "Casi se cae una tarima"})
	if err != nil {
		t.Fatalf("incident: %v", err)
	}
	if l, _ := qs.Incidents(ctx, org, qlead, qua); len(l) != 1 || l[0].ID != inc.ID {
		t.Fatalf("quality reads %+v", l)
	}
	if l, _ := qs.Incidents(ctx, org, flead, qua); len(l) != 0 {
		t.Fatalf("Finance reads the incidents of Quality: %+v", l)
	}
	bs := &BizRecStore{S: st}
	if l, _ := bs.List(ctx, "org-other", ""); len(l) != 0 {
		t.Fatalf("org-other lists %d records", len(l))
	}
	if recs, _ := bs.List(ctx, org, ""); len(recs) < 3 {
		t.Fatalf("the records were not stored: %d", len(recs))
	}
	if _, err := bs.Get(ctx, "org-other", inc.ID); err == nil {
		t.Fatal("org-other reads an incident of another organization")
	}
}
