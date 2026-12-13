package postgres

import (
	"context"
	"errors"
	"os"
	"testing"
	"time"

	"github.com/jackc/pgx/v5"

	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/membership"
	"aiworkforce/backend/internal/projectteams"
	"aiworkforce/backend/internal/sharedsvc"
)

// Migrations 1310-1313: kinds of person with a sponsor and an end date, secondary departments, project teams and shared
// services. The rules live in the database too (a guest without sponsor or end date cannot exist), tenants never see each
// other, and the migrations can run twice (needs TEST_DATABASE_URL).
func TestStructureMigrationsAndStores(t *testing.T) {
	env := testStore(t)
	ctx := context.Background()
	seedOrg(t, env.Store, "org-a")
	seedOrg(t, env.Store, "org-b")

	admin, err := pgx.Connect(ctx, env.rawURL)
	if err != nil {
		t.Fatal(err)
	}
	defer admin.Close(ctx)
	for _, f := range []string{"1310_member_kinds", "1311_secondary_affiliations", "1312_project_teams", "1313_shared_services"} {
		sql, err := os.ReadFile("migrations/" + f + ".sql")
		if err != nil {
			t.Fatal(err)
		}
		if _, err := admin.Exec(ctx, string(sql)); err != nil { // already applied by Open: a second run changes nothing
			t.Fatalf("%s is not idempotent: %v", f, err)
		}
	}

	// the database refuses a guest without a sponsor or an end date, and a sponsor who is the person themself
	for name, q := range map[string]string{
		"no sponsor":   `INSERT INTO member_kinds (org_id, user_id, kind, ends_at) VALUES ('org-a','u1','external', now() + interval '3 days')`,
		"no end date":  `INSERT INTO member_kinds (org_id, user_id, kind, sponsor_id) VALUES ('org-a','u1','contractor','ana')`,
		"self sponsor": `INSERT INTO member_kinds (org_id, user_id, kind, sponsor_id, ends_at) VALUES ('org-a','u1','auditor','u1', now() + interval '3 days')`,
		"unknown kind": `INSERT INTO member_kinds (org_id, user_id, kind, sponsor_id, ends_at) VALUES ('org-a','u1','vip','ana', now() + interval '3 days')`,
	} {
		if _, err := admin.Exec(ctx, q); err == nil {
			t.Fatalf("%s: the database accepted it", name)
		}
	}

	now := time.Date(2026, 12, 9, 10, 0, 0, 0, time.UTC)
	// ---- people ----
	ms := &membership.PgStore{DB: env.Store}
	end := now.AddDate(0, 0, 10)
	if err := ms.PutProfile(ctx, "org-a", membership.Profile{UserID: "cris", Kind: membership.KindContractor, SponsorID: "ana", Company: "Sur SA", EndsAt: &end, UpdatedBy: "boss", UpdatedAt: now}); err != nil {
		t.Fatal(err)
	}
	p, ok, err := ms.GetProfile(ctx, "org-a", "cris")
	if err != nil || !ok || p.Kind != "contractor" || p.SponsorID != "ana" || p.Company != "Sur SA" || p.EndsAt == nil || !p.EndsAt.Equal(end) {
		t.Fatalf("profile: %+v %v %v", p, ok, err)
	}
	if _, ok, _ := ms.GetProfile(ctx, "org-b", "cris"); ok {
		t.Fatal("another organization reads the profile")
	}
	if l, _ := ms.ListProfiles(ctx, "org-b"); len(l) != 0 {
		t.Fatalf("another organization lists %v", l)
	}
	_ = ms.MarkNotice(ctx, "org-a", "cris", now)
	_ = ms.MarkCleaned(ctx, "org-a", "cris", now)
	if p, _, _ = ms.GetProfile(ctx, "org-a", "cris"); p.NoticeAt == nil || p.CleanedAt == nil {
		t.Fatalf("marks: %+v", p)
	}
	// a new term (an extension) starts clean
	later := end.AddDate(0, 0, 30)
	if err := ms.PutProfile(ctx, "org-a", membership.Profile{UserID: "cris", Kind: membership.KindContractor, SponsorID: "ana", EndsAt: &later, UpdatedAt: now}); err != nil {
		t.Fatal(err)
	}
	if p, _, _ = ms.GetProfile(ctx, "org-a", "cris"); p.NoticeAt != nil || p.CleanedAt != nil || !p.EndsAt.Equal(later) {
		t.Fatalf("a new term starts clean: %+v", p)
	}
	// the service on top of it: the gate reads the end date from the database
	svc := &membership.Service{Store: ms, Now: func() time.Time { return later.Add(time.Second) }}
	if err := svc.Check(ctx, "org-a", "cris"); err == nil {
		t.Fatal("past the end date the gate is closed")
	}
	if err := svc.Check(ctx, "org-a", "nadie"); err != nil {
		t.Fatalf("a plain employee has no row and no end: %v", err)
	}
	if err := svc.Check(ctx, "org-b", "cris"); err != nil {
		t.Fatalf("another organization's cris is not this one: %v", err)
	}
	// secondary memberships
	if err := ms.PutAffiliation(ctx, "org-a", membership.Affiliation{UserID: "ana", OfficeID: "d-fin", Role: "member", Title: "Datos", EndsAt: &end, CreatedBy: "boss", CreatedAt: now}); err != nil {
		t.Fatal(err)
	}
	if err := ms.PutAffiliation(ctx, "org-a", membership.Affiliation{UserID: "ana", OfficeID: "d-fin", Role: "lead", Title: "Datos", CreatedBy: "boss", CreatedAt: now}); err != nil { // upsert
		t.Fatal(err)
	}
	if l, _ := ms.ListAffiliations(ctx, "org-a"); len(l) != 1 || l[0].Role != "lead" || l[0].EndsAt != nil {
		t.Fatalf("affiliations: %+v", l)
	}
	if l, _ := ms.ListAffiliations(ctx, "org-b"); len(l) != 0 {
		t.Fatal("another organization lists them")
	}
	if _, err := admin.Exec(ctx, `INSERT INTO secondary_affiliations (org_id, user_id, office_id, role) VALUES ('org-a','x','y','boss')`); err == nil {
		t.Fatal("a role other than lead or member")
	}
	_ = ms.DeleteAffiliation(ctx, "org-a", "ana", "d-fin")
	if l, _ := ms.ListAffiliations(ctx, "org-a"); len(l) != 0 {
		t.Fatalf("deleted: %+v", l)
	}
	_ = ms.DeleteProfile(ctx, "org-a", "cris")

	// ---- project teams ----
	ts := &projectteams.PgStore{DB: env.Store}
	tsvc := &projectteams.Service{Store: ts, Now: func() time.Time { return now }, Hooks: projectteams.Hooks{
		CanLendAgent: func(context.Context, string, string, string) bool { return true }}}
	team, err := tsvc.Create(ctx, "org-a", "ana", projectteams.CreateInput{Name: "Lanzamiento", EndsAt: now.AddDate(0, 0, 30)})
	if err != nil {
		t.Fatal(err)
	}
	if _, err := tsvc.AddMember(ctx, "org-a", "ana", team.ID, "luis", ""); err != nil {
		t.Fatal(err)
	}
	if _, err := tsvc.LendAgent(ctx, "org-a", "ana", team.ID, "a-fin"); err != nil {
		t.Fatal(err)
	}
	if _, err := tsvc.AddNote(ctx, "org-a", "luis", team.ID, "decisión: marzo"); err != nil {
		t.Fatal(err)
	}
	if n, err := tsvc.Notes(ctx, "org-a", "luis", team.ID); err != nil || len(n) != 1 {
		t.Fatalf("notes: %v %v", n, err)
	}
	if us, _ := tsvc.TeamUse(ctx, "org-a"); len(us) != 2 {
		t.Fatalf("use: %+v", us)
	}
	// nothing leaks across organizations, not even by id
	if _, err := ts.GetTeam(ctx, "org-b", team.ID); !errors.Is(err, domain.ErrNotFound) {
		t.Fatalf("another organization reads the team: %v", err)
	}
	if l, _ := ts.ListMembers(ctx, "org-b"); len(l) != 0 {
		t.Fatal("members leak")
	}
	if n, _ := ts.ListNotes(ctx, "org-b", team.ID); len(n) != 0 {
		t.Fatal("notes leak")
	}
	// leaving ends the access; the end date does too, with no sweep
	if err := tsvc.RemoveMember(ctx, "org-a", "luis", team.ID, "luis"); err != nil {
		t.Fatal(err)
	}
	if _, err := tsvc.Notes(ctx, "org-a", "luis", team.ID); !projectteams.Is(err, "not_found") {
		t.Fatalf("after leaving: %v", err)
	}
	tsvc.Now = func() time.Time { return team.EndsAt }
	if _, err := tsvc.Notes(ctx, "org-a", "ana", team.ID); err == nil {
		t.Fatal("an ended team keeps no readers")
	}
	if n, err := tsvc.Sweep(ctx, "org-a"); err != nil || n != 1 {
		t.Fatalf("sweep: %d %v", n, err)
	}
	if as, _ := ts.ListAgents(ctx, "org-a"); len(as) != 0 {
		t.Fatalf("agents taken back: %+v", as)
	}
	if _, err := admin.Exec(ctx, `INSERT INTO project_teams (id, org_id, name, owner_id, starts_at, ends_at) VALUES ('t2','org-a','x','ana', now(), now() - interval '1 day')`); err == nil {
		t.Fatal("a team cannot end before it starts")
	}
	// deleting the team deletes everything of it
	if _, err := admin.Exec(ctx, `DELETE FROM project_teams WHERE org_id='org-a' AND id=$1`, team.ID); err != nil {
		t.Fatal(err)
	}
	var left int
	if err := admin.QueryRow(ctx, `SELECT (SELECT count(*) FROM project_team_members) + (SELECT count(*) FROM project_team_notes) + (SELECT count(*) FROM project_team_agents)`).Scan(&left); err != nil || left != 0 {
		t.Fatalf("orphans: %d %v", left, err)
	}

	// ---- shared services ----
	reg := &sharedsvc.Registry{Store: &sharedsvc.PgStore{DB: env.Store}, Now: func() time.Time { return now }}
	if _, err := reg.Enable(ctx, "org-a", "boss", "d-fin", "Pagos"); err != nil {
		t.Fatal(err)
	}
	if _, err := reg.Enable(ctx, "org-a", "boss", "d-fin", "Pagos y facturas"); err != nil { // upsert
		t.Fatal(err)
	}
	if l, _ := reg.List(ctx, "org-a"); len(l) != 1 || l[0].Description != "Pagos y facturas" {
		t.Fatalf("services: %+v", l)
	}
	if is, _ := reg.Is(ctx, "org-b", "d-fin"); is {
		t.Fatal("another organization's department is not this service")
	}
	if _, err := reg.Enable(ctx, "org-a", "boss", "general", ""); err == nil {
		t.Fatal("General is the whole company: never a service")
	}
	_ = reg.Disable(ctx, "org-a", "boss", "d-fin")
	if l, _ := reg.List(ctx, "org-a"); len(l) != 0 {
		t.Fatalf("disabled: %+v", l)
	}
}
