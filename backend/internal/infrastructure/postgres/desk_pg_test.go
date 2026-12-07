package postgres

import (
	"context"
	"errors"
	"os"
	"testing"
	"time"

	"aiworkforce/backend/internal/desk"
)

// Migrations 975 and 976 and the Postgres store of the department help desk: settings and questions round-trip, the
// waiting questions are the escalated ones, the per-person counter counts only that person's, an organization never
// sees another's rows, the migrations can run twice and the down migrations drop the tables (needs TEST_DATABASE_URL).
func TestPGDeskStore(t *testing.T) {
	env := testStore(t)
	ctx := context.Background()
	seedOrg(t, env.Store, "org-a")
	seedOrg(t, env.Store, "org-b")
	owner := env.owner(t)
	exec := func(sql string) {
		t.Helper()
		if _, err := owner.Exec(ctx, sql); err != nil {
			t.Fatalf("%v", err)
		}
	}
	for _, f := range []string{"975_desk_settings", "976_desk_questions"} {
		up, err := migrationsFS.ReadFile("migrations/" + f + ".sql")
		if err != nil {
			t.Fatal(err)
		}
		exec(string(up)) // already applied by Open: a second run changes nothing
	}

	st := &desk.PgStore{DB: env.Store}
	now := time.Date(2026, 12, 8, 10, 0, 0, 0, time.UTC)

	if _, ok, err := st.GetSettings(ctx, "org-a", "hr"); err != nil || ok {
		t.Fatalf("nothing yet: %v %v", ok, err)
	}
	must := func(err error) {
		t.Helper()
		if err != nil {
			t.Fatal(err)
		}
	}
	must(st.PutSettings(ctx, "org-a", desk.Settings{OfficeID: "hr", Enabled: true, AgentID: "rita", Paths: []string{"/Offices/RR. HH./Guia.pdf"}, UpdatedBy: "ana", UpdatedAt: now}))
	must(st.PutSettings(ctx, "org-a", desk.Settings{OfficeID: "hr", Enabled: true, AgentID: "rita", Paths: nil, UpdatedBy: "ana", UpdatedAt: now})) // upsert
	must(st.PutSettings(ctx, "org-a", desk.Settings{OfficeID: "legal", Enabled: false, AgentID: "elena", UpdatedAt: now}))
	must(st.PutSettings(ctx, "org-b", desk.Settings{OfficeID: "hr", Enabled: true, AgentID: "otra", Paths: []string{"/x"}, UpdatedAt: now}))
	got, ok, err := st.GetSettings(ctx, "org-a", "hr")
	if err != nil || !ok || got.AgentID != "rita" || len(got.Paths) != 0 || !got.Enabled {
		t.Fatalf("settings: %+v %v %v", got, ok, err)
	}
	if on, _ := st.ListEnabled(ctx, "org-a"); len(on) != 1 || on[0].OfficeID != "hr" {
		t.Fatalf("only the departments with the desk on: %+v", on)
	}

	q := desk.Question{ID: "dq_1", OfficeID: "hr", AskerID: "ana", AskerName: "Ana", Text: "¿Cuántos días?", Status: desk.StatusAnsweredAgent, Answer: "15",
		Cites: []string{"Politica.pdf"}, AgentID: "rita", CreatedAt: now, AnsweredAt: &now}
	must(st.AddQuestion(ctx, "org-a", q))
	e := desk.Question{ID: "dq_2", OfficeID: "hr", AskerID: "ana", AskerName: "Ana", Text: "¿Puedo?", Status: desk.StatusEscalated, Reason: desk.ReasonNotInDocs,
		CreatedAt: now.Add(time.Minute), AgentID: "rita"}
	must(st.AddQuestion(ctx, "org-a", e))
	must(st.AddQuestion(ctx, "org-a", desk.Question{ID: "dq_3", OfficeID: "legal", AskerID: "beto", Text: "NDA", Status: desk.StatusEscalated, CreatedAt: now.Add(2 * time.Minute)}))
	must(st.AddQuestion(ctx, "org-b", desk.Question{ID: "dq_9", OfficeID: "hr", AskerID: "ana", Text: "otra empresa", Status: desk.StatusEscalated, CreatedAt: now}))

	back, err := st.GetQuestion(ctx, "org-a", "dq_1")
	if err != nil || back.Answer != "15" || len(back.Cites) != 1 || back.Cites[0] != "Politica.pdf" || back.AnsweredAt == nil {
		t.Fatalf("question: %+v %v", back, err)
	}
	if _, err := st.GetQuestion(ctx, "org-a", "dq_9"); !errors.Is(err, desk.ErrNotFound) {
		t.Fatalf("another organization's question: %v", err)
	}
	if n, _ := st.CountSince(ctx, "org-a", "ana", now.Add(-time.Hour)); n != 2 {
		t.Fatalf("count of ana: %d", n)
	}
	if n, _ := st.CountSince(ctx, "org-a", "ana", now.Add(30*time.Second)); n != 1 {
		t.Fatalf("count since: %d", n)
	}
	if mine, _ := st.ByAsker(ctx, "org-a", "ana", 10); len(mine) != 2 || mine[0].ID != "dq_2" {
		t.Fatalf("mine, newest first: %+v", mine)
	}
	if hr, _ := st.ByOffice(ctx, "org-a", "hr", "", 10); len(hr) != 2 {
		t.Fatalf("office: %+v", hr)
	}
	if hr, _ := st.ByOffice(ctx, "org-a", "hr", desk.StatusEscalated, 10); len(hr) != 1 || hr[0].ID != "dq_2" {
		t.Fatalf("office by status: %+v", hr)
	}
	if w, _ := st.Escalated(ctx, "org-a"); len(w) != 2 || w[0].ID != "dq_2" {
		t.Fatalf("waiting, oldest first: %+v", w)
	}

	// a person answers: it leaves the waiting list; then it is marked as wrong
	at := now.Add(time.Hour)
	e.Status, e.Answer, e.AnsweredBy, e.AnsweredByName, e.AnsweredAt = desk.StatusAnsweredPerson, "Sí", "hector", "Héctor", &at
	must(st.UpdateQuestion(ctx, "org-a", e))
	q.Wrong, q.WrongNote, q.CaseID = true, "son 20", "etc_1"
	must(st.UpdateQuestion(ctx, "org-a", q))
	if w, _ := st.Escalated(ctx, "org-a"); len(w) != 1 || w[0].ID != "dq_3" {
		t.Fatalf("waiting: %+v", w)
	}
	if b, _ := st.GetQuestion(ctx, "org-a", "dq_1"); !b.Wrong || b.CaseID != "etc_1" {
		t.Fatalf("wrong: %+v", b)
	}
	if err := st.UpdateQuestion(ctx, "org-a", desk.Question{ID: "dq_9"}); !errors.Is(err, desk.ErrNotFound) {
		t.Fatalf("update of another organization's question: %v", err)
	}
	if w, _ := st.Escalated(ctx, "org-b"); len(w) != 1 || w[0].ID != "dq_9" {
		t.Fatalf("organization b sees only its own: %+v", w)
	}

	for _, f := range []string{"976_desk_questions", "975_desk_settings"} {
		down, err := os.ReadFile("../../../migrations/down/" + f + "_down.sql")
		if err != nil {
			t.Fatal(err)
		}
		exec(string(down))
	}
	for _, tbl := range []string{"desk_questions", "desk_settings"} {
		var reg *string
		_ = owner.QueryRow(ctx, `SELECT to_regclass('`+tbl+`')::text`).Scan(&reg)
		if reg != nil {
			t.Fatalf("down left the table %s", tbl)
		}
	}
	for _, f := range []string{"975_desk_settings", "976_desk_questions"} {
		up, _ := migrationsFS.ReadFile("migrations/" + f + ".sql")
		exec(string(up))
	}
	var forced bool
	_ = owner.QueryRow(ctx, `SELECT relforcerowsecurity FROM pg_class WHERE relname='desk_questions'`).Scan(&forced)
	if !forced {
		t.Error("row level security is not forced after the up migration")
	}
}
