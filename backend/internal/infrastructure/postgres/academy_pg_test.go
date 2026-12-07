package postgres

import (
	"context"
	"errors"
	"testing"
	"time"

	"github.com/jackc/pgx/v5"

	"aiworkforce/backend/internal/academy"
	"aiworkforce/backend/internal/domain"
)

// Integration test of migration 840 (see store_rls_test.go: TEST_DATABASE_URL). Not run without a database.

func TestAcademyStoreRLSAndPublicVerification(t *testing.T) {
	env := testStore(t)
	ctx := context.Background()
	seedOrg(t, env.Store, "org-a")
	seedOrg(t, env.Store, "org-b")
	st := &AcademyStore{S: env.Store}
	now := time.Now().UTC().Truncate(time.Millisecond)

	// progress
	if err := st.SetProgress(ctx, "org-a", "u1", "empleado/m/u", true, now); err != nil {
		t.Fatal(err)
	}
	if err := st.SetProgress(ctx, "org-a", "u1", "empleado/m/u", true, now); err != nil {
		t.Fatalf("marking twice: %v", err)
	}
	if l, _ := st.ListProgress(ctx, "org-a", "u1"); len(l) != 1 {
		t.Fatalf("progress: %v", l)
	}
	if l, _ := st.ListProgress(ctx, "org-b", "u1"); len(l) != 0 {
		t.Fatalf("another organization sees the progress: %v", l)
	}
	if rows, _ := st.ListOrgProgress(ctx, "org-a"); len(rows) != 1 || rows[0].UserID != "u1" {
		t.Fatalf("org progress: %+v", rows)
	}
	if err := st.SetProgress(ctx, "org-a", "u1", "empleado/m/u", false, now); err != nil {
		t.Fatal(err)
	}
	if l, _ := st.ListProgress(ctx, "org-a", "u1"); len(l) != 0 {
		t.Fatalf("unmarked: %v", l)
	}

	// exams: one open attempt per person and certification; answers keep their nulls; a closed one cannot change
	one := 1
	e := academy.Exam{ID: "ex_1", UserID: "u1", Cert: "empleado", StartedAt: now, EndsAt: now.Add(time.Hour),
		Items:   []academy.Item{{ID: "q1", Module: "m", Q: "¿?", Options: []string{"a", "b", "c"}, Correct: 1}, {ID: "q2", Module: "m", Q: "¿?", Options: []string{"a", "b", "c"}, Correct: 0}},
		Answers: make([]*int, 2)}
	if err := st.CreateExam(ctx, "org-a", e); err != nil {
		t.Fatal(err)
	}
	e2 := e
	e2.ID = "ex_2"
	if err := st.CreateExam(ctx, "org-a", e2); !errors.Is(err, domain.ErrConflict) {
		t.Fatalf("a second open exam: %v", err)
	}
	if _, err := st.GetExam(ctx, "org-b", "ex_1"); !errors.Is(err, domain.ErrNotFound) {
		t.Fatalf("another organization reads the exam: %v", err)
	}
	if ok, err := st.SaveAnswers(ctx, "org-a", "ex_1", []*int{&one, nil}); err != nil || !ok {
		t.Fatalf("save: %v %v", ok, err)
	}
	got, err := st.GetExam(ctx, "org-a", "ex_1")
	if err != nil || got.Answers[0] == nil || *got.Answers[0] != 1 || got.Answers[1] != nil || len(got.Items) != 2 || got.Items[0].Correct != 1 || got.SubmittedAt != nil {
		t.Fatalf("exam: %+v %v", got, err)
	}
	done := now.Add(10 * time.Minute)
	got.Answers, got.SubmittedAt, got.Score, got.Passed = []*int{&one, &one}, &done, 1, false
	if ok, err := st.FinishExam(ctx, "org-a", got); err != nil || !ok {
		t.Fatalf("finish: %v %v", ok, err)
	}
	if ok, _ := st.FinishExam(ctx, "org-a", got); ok {
		t.Fatal("an exam closes once")
	}
	if ok, err := st.SaveAnswers(ctx, "org-a", "ex_1", []*int{nil, nil}); err != nil || ok {
		t.Fatalf("save after closing: %v %v", ok, err)
	}
	if _, err := st.SaveAnswers(ctx, "org-a", "nope", nil); !errors.Is(err, domain.ErrNotFound) {
		t.Fatalf("save to nothing: %v", err)
	}
	// a closed attempt frees the slot
	if err := st.CreateExam(ctx, "org-a", e2); err != nil {
		t.Fatalf("a new attempt after closing: %v", err)
	}
	list, _ := st.ListExams(ctx, "org-a", "u1")
	if len(list) != 2 || list[0].ID != "ex_2" && list[1].ID != "ex_2" {
		t.Fatalf("exams: %+v", list)
	}
	if all, _ := st.ListOrgExams(ctx, "org-a"); len(all) != 2 || all[0].Items != nil {
		t.Fatalf("org exams: %+v", all)
	}
	if other, _ := st.ListOrgExams(ctx, "org-b"); len(other) != 0 {
		t.Fatalf("org-b exams: %+v", other)
	}

	// certificates: unique per code and per person+cert, append-only, readable across tenants only by exact code
	c := academy.Certificate{Code: "WFA-ABCD-2345", UserID: "u1", Cert: "empleado", FullName: "Ana Pérez", IssuedAt: now, ExamID: "ex_1"}
	if err := st.AddCertificate(ctx, "org-a", c); err != nil {
		t.Fatal(err)
	}
	if err := st.AddCertificate(ctx, "org-a", c); !errors.Is(err, domain.ErrConflict) {
		t.Fatalf("same code: %v", err)
	}
	c2 := c
	c2.Code = "WFA-ZZZZ-9999"
	if err := st.AddCertificate(ctx, "org-a", c2); !errors.Is(err, domain.ErrConflict) {
		t.Fatalf("same person and certification: %v", err)
	}
	bad := c
	bad.Code, bad.UserID = "wfa-abcd", "u9"
	if err := st.AddCertificate(ctx, "org-a", bad); err == nil {
		t.Fatal("a malformed code must not be stored")
	}
	pub, err := st.CertificateByCode(ctx, "WFA-ABCD-2345")
	if err != nil || pub.FullName != "Ana Pérez" || pub.Cert != "empleado" || !pub.IssuedAt.Equal(now) {
		t.Fatalf("public verification: %+v %v", pub, err)
	}
	if _, err := st.CertificateByCode(ctx, "WFA-ABCD-2346"); !errors.Is(err, domain.ErrNotFound) {
		t.Fatalf("unknown code: %v", err)
	}
	if l, _ := st.ListCertificates(ctx, "org-b", "u1"); len(l) != 0 {
		t.Fatalf("org-b lists the certificates of org-a: %+v", l)
	}
	if l, _ := st.ListOrgCertificates(ctx, "org-a"); len(l) != 1 {
		t.Fatalf("org certificates: %+v", l)
	}
	// the verification setting does not open the table: with no code set, a plain read across tenants finds nothing
	if err := env.Store.WithOrgTx(ctx, "org-b", func(tx pgx.Tx) error {
		var n int
		if err := tx.QueryRow(ctx, `SELECT count(*) FROM academy_certificates`).Scan(&n); err != nil {
			return err
		}
		if n != 0 {
			t.Errorf("org-b counts %d certificates of org-a", n)
		}
		return nil
	}); err != nil {
		t.Fatal(err)
	}
}
