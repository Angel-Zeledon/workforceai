package postgres

import (
	"context"
	"fmt"
	"os"
	"testing"
	"time"

	"github.com/jackc/pgx/v5"

	"aiworkforce/backend/internal/personquota"
)

// Migration 930 and the Postgres store of the quota per person: settings, exceptions, extras of the month and the
// requests round-trip, an organization never sees another's rows, and the migration can run twice (needs
// TEST_DATABASE_URL).
func TestPersonQuotaStore(t *testing.T) {
	env := testStore(t)
	ctx := context.Background()
	seedOrg(t, env.Store, "org-a")
	seedOrg(t, env.Store, "org-b")

	sql, err := os.ReadFile("migrations/930_person_quota.sql")
	if err != nil {
		t.Fatal(err)
	}
	admin, err := pgx.Connect(ctx, env.rawURL)
	if err != nil {
		t.Fatal(err)
	}
	defer admin.Close(ctx)
	if _, err := admin.Exec(ctx, string(sql)); err != nil { // already applied by Open: a second run changes nothing
		t.Fatalf("idempotent: %v", err)
	}

	n := 0 // the clock is fixed, so the ids cannot come from it
	svc := &personquota.Service{Store: &personquota.PgStore{DB: env.Store}, NewID: func() string { n++; return fmt.Sprintf("pq_%d", n) }, Now: func() time.Time { return time.Date(2026, 12, 10, 12, 0, 0, 0, time.UTC) }}
	st := svc.Store
	if c, err := st.Config(ctx, "org-a"); err != nil || c.DefaultUSD != 0 || c.LeaderMaxUSD != 0 || len(c.AlertPcts) != 0 {
		t.Fatalf("empty config: %v %v", c, err)
	}
	if err := svc.SetConfig(ctx, "org-a", personquota.Config{DefaultUSD: 10, LeaderMaxUSD: 20}); err != nil {
		t.Fatal(err)
	}
	if err := svc.SetConfig(ctx, "org-a", personquota.Config{DefaultUSD: 12, LeaderMaxUSD: 20}); err != nil { // upsert
		t.Fatal(err)
	}
	zero, fifty := 0.0, 15.0
	must := func(err error) {
		t.Helper()
		if err != nil {
			t.Fatal(err)
		}
	}
	must(svc.SetPerson(ctx, "org-a", "ana", &zero, "owner"))
	must(svc.SetPerson(ctx, "org-a", "beto", &fifty, "owner"))
	must(svc.SetPerson(ctx, "org-a", "beto", &fifty, "owner"))
	must(svc.SetPerson(ctx, "org-b", "ana", &fifty, "owner"))

	r, created, err := svc.Ask(ctx, "org-a", "beto", "dept_x", "nota")
	if err != nil || !created || r.Month != "2026-12" {
		t.Fatalf("ask: %v %v %v", r, created, err)
	}
	if again, created, _ := svc.Ask(ctx, "org-a", "beto", "dept_x", "nota"); created || again.ID != r.ID {
		t.Fatalf("one pending request per person and month: %v", again)
	}
	if _, err := svc.Resolve(ctx, "org-a", r.ID, true, 4, "lead"); err != nil {
		t.Fatal(err)
	}
	if _, err := svc.Resolve(ctx, "org-a", r.ID, true, 4, "lead"); err == nil {
		t.Fatal("answered twice")
	}
	sn, err := svc.Load(ctx, "org-a")
	if err != nil {
		t.Fatal(err)
	}
	if b := sn.StatusOf("beto", 0); b.LimitUSD != 19 || !b.Custom { // 15 + 4 of this month
		t.Fatalf("beto: %+v", b)
	}
	if a := sn.StatusOf("ana", 99); a.State != personquota.StateNone { // explicit "no quota"
		t.Fatalf("ana: %+v", a)
	}
	if c := sn.StatusOf("cris", 12); c.State != personquota.StateOver || c.LimitUSD != 12 { // follows the default
		t.Fatalf("cris: %+v", c)
	}
	if open, _ := st.ListRequests(ctx, "org-a", personquota.Pending); len(open) != 0 {
		t.Fatalf("nothing pending: %v", open)
	}
	if done, _ := st.ListRequests(ctx, "org-a", personquota.Approved); len(done) != 1 || done[0].ExtraUSD != 4 || done[0].ResolvedAt == nil {
		t.Fatalf("approved: %v", done)
	}
	// organization b sees only its own rows
	other, _ := svc.Load(ctx, "org-b")
	if other.Cfg.DefaultUSD != 0 || other.Cfg.LeaderMaxUSD != 0 || len(other.Cfg.AlertPcts) != 0 || len(other.Overrides) != 1 || other.Overrides["ana"] != 15 || len(other.Extras) != 0 {
		t.Fatalf("isolation: %+v", other)
	}
	// the monthly limit per account of a department (migration 1671) and a department's request for more
	ninety := 90.0
	must(st.SetDeptQuota(ctx, "org-a", "dept_x", &fifty, "owner"))
	dr, created, err := svc.AskDepartment(ctx, "org-a", "lead", "dept_x", "temporada alta")
	if err != nil || !created {
		t.Fatalf("department request: %v %v", dr, err)
	}
	if got, err := st.GetRequest(ctx, "org-a", dr.ID); err != nil || got.Scope != personquota.ScopeDepartment || got.Note != "temporada alta" {
		t.Fatalf("stored: %+v %v", got, err)
	}
	if _, err := svc.ResolveDepartment(ctx, "org-a", dr.ID, true, ninety, "owner"); err != nil {
		t.Fatal(err)
	}
	if got, _ := st.GetRequest(ctx, "org-a", dr.ID); got.MonthlyUSD != ninety {
		t.Fatalf("approved: %+v", got)
	}
	if d, err := st.DeptQuotas(ctx, "org-a"); err != nil || len(d) != 1 || d["dept_x"] != ninety {
		t.Fatalf("departments: %v %v", d, err)
	}
	if d, _ := st.DeptQuotas(ctx, "org-b"); len(d) != 0 {
		t.Fatalf("isolation: %v", d)
	}
	must(st.SetDeptQuota(ctx, "org-a", "dept_x", nil, "owner"))
	if d, _ := st.DeptQuotas(ctx, "org-a"); len(d) != 0 {
		t.Fatalf("cleared: %v", d)
	}
	must(svc.SetPerson(ctx, "org-a", "beto", nil, "owner")) // back to the default
	if sn, _ := svc.Load(ctx, "org-a"); sn.StatusOf("beto", 0).Custom {
		t.Fatal("exception removed")
	}
}
