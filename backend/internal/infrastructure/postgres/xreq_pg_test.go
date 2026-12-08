package postgres

import (
	"context"
	"errors"
	"os"
	"testing"
	"time"

	"github.com/jackc/pgx/v5"

	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/xreq"
)

// Migration 978 and the Postgres store of the requests between departments: types and requests round-trip (form,
// answers, attachments with their text), a stale update conflicts, an organization never sees another's rows, and the
// migration can run twice (needs TEST_DATABASE_URL).
func TestXreqStore(t *testing.T) {
	env := testStore(t)
	ctx := context.Background()
	seedOrg(t, env.Store, "org-a")
	seedOrg(t, env.Store, "org-b")

	sql, err := os.ReadFile("migrations/978_cross_department_requests.sql")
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

	now := time.Date(2026, 12, 7, 10, 0, 0, 0, time.UTC)
	svc := &xreq.Service{Store: &xreq.PgStore{DB: env.Store}, Now: func() time.Time { return now }}
	st := svc.Store

	ty, err := svc.CreateType(ctx, "org-a", "legal", "marta", xreq.TypeInput{Title: "Revisión de contrato", Description: "d", AllowAttachments: true,
		NeedsApproval: true, TurnaroundDays: 3, Active: true, Fields: []xreq.Field{{Key: "who", Label: "Contraparte", Kind: xreq.KindText, Required: true}}})
	if err != nil {
		t.Fatal(err)
	}
	got, err := st.GetType(ctx, "org-a", ty.ID)
	if err != nil || got.Title != "Revisión de contrato" || len(got.Fields) != 1 || got.Fields[0].Label != "Contraparte" || !got.AllowAttachments || got.TurnaroundDays != 3 {
		t.Fatalf("type: %+v %v", got, err)
	}
	if _, err := svc.UpdateType(ctx, "org-a", ty.ID, "marta", xreq.TypeInput{Title: "Revisión", Active: false}); err != nil {
		t.Fatal(err)
	}
	if got, _ := st.GetType(ctx, "org-a", ty.ID); got.Active || got.Title != "Revisión" || len(got.Fields) != 0 {
		t.Fatalf("type updated: %+v", got)
	}
	if _, err := st.GetType(ctx, "org-b", ty.ID); !errors.Is(err, domain.ErrNotFound) {
		t.Fatalf("another organization reads the type: %v", err)
	}
	if _, err := svc.UpdateType(ctx, "org-a", ty.ID, "marta", xreq.TypeInput{Title: "Revisión de contrato", AllowAttachments: true, NeedsApproval: true,
		TurnaroundDays: 3, Active: true, Fields: []xreq.Field{{Key: "who", Label: "Contraparte", Kind: xreq.KindText, Required: true}}}); err != nil {
		t.Fatal(err)
	}

	r, _, err := svc.Submit(ctx, "org-a", xreq.SubmitInput{TypeID: ty.ID, FromOffice: "ventas", By: "emp", ByName: "Eva", Title: "Contrato ACME",
		Values: map[string]string{"who": "ACME"}, Attachments: []xreq.Attachment{{Name: "c.md", Path: "/Offices/Ventas/c.md", Size: 12, Text: "CLAUSULA-UNO"}}})
	if err != nil {
		t.Fatal(err)
	}
	back, err := st.GetRequest(ctx, "org-a", r.ID)
	if err != nil || back.Status != xreq.StatusSent || back.ToOffice != "legal" || len(back.Answers) != 1 || back.Answers[0].Value != "ACME" ||
		len(back.Attachments) != 1 || back.Attachments[0].Text != "CLAUSULA-UNO" || back.DueAt == nil || !back.NeedsApproval {
		t.Fatalf("request: %+v %v", back, err)
	}
	if _, err := st.GetRequest(ctx, "org-b", r.ID); !errors.Is(err, domain.ErrNotFound) {
		t.Fatalf("another organization reads the request: %v", err)
	}
	if all, _ := st.ListRequests(ctx, "org-b"); len(all) != 0 {
		t.Fatalf("isolation: %v", all)
	}

	// a stale update loses: two answers at once, only one wins
	won := back
	won.Status, won.DecidedBy = xreq.StatusRejected, "marta"
	won.Reason = "no"
	if err := st.UpdateRequest(ctx, "org-a", won, xreq.StatusSent); err != nil {
		t.Fatal(err)
	}
	lost := back
	lost.Status = xreq.StatusAccepted
	if err := st.UpdateRequest(ctx, "org-a", lost, xreq.StatusSent); !errors.Is(err, domain.ErrConflict) {
		t.Fatalf("the second answer must conflict: %v", err)
	}
	if got, _ := st.GetRequest(ctx, "org-a", r.ID); got.Status != xreq.StatusRejected || got.Reason != "no" || got.DecidedBy != "marta" {
		t.Fatalf("what was stored: %+v", got)
	}
	// the status check of the table refuses a status that does not exist
	bad := won
	bad.Status = "lost"
	if err := st.UpdateRequest(ctx, "org-a", bad, xreq.StatusRejected); err == nil {
		t.Fatal("an unknown status is refused by the table")
	}
}
