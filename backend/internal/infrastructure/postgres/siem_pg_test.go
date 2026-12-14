package postgres

import (
	"context"
	"testing"
	"time"

	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/siem"
)

type okSender struct{ seqs []int64 }

func (o *okSender) Send(_ context.Context, _ siem.Sink, _ siem.Credentials, b []siem.Event) error {
	for _, e := range b {
		o.seqs = append(o.seqs, e.Seq)
	}
	return nil
}

// Migration 1360 with the REAL audit chain: the streamer reads what AddAudit wrote, the cursor survives a "restart" (a new service over
// the same tables), it moves by compare-and-set only, and companies do not see each other's destinations.
func TestSIEMPostgres(t *testing.T) {
	env := testStore(t)
	ctx := context.Background()
	seedOrg(t, env.Store, "org-a")
	seedOrg(t, env.Store, "org-b")
	for i := 0; i < 7; i++ {
		if err := env.Store.AddAudit(ctx, "org-a", domain.AuditLog{Actor: "u1", Action: "task.completed", Entity: "task", EntityID: "t1", Details: map[string]any{"i": i}}); err != nil {
			t.Fatal(err)
		}
	}
	snd := &okSender{}
	mk := func() *siem.Service {
		return &siem.Service{Store: &siem.PgStore{DB: env.Store}, Source: env.Store, Net: &siem.Net{AllowInsecure: true}, BatchSize: 3,
			Senders: map[string]siem.Sender{siem.KindWebhook: snd}}
	}
	svc := mk()
	sk, err := svc.Create(ctx, "org-a", "u-ti", siem.Input{Kind: siem.KindWebhook, Name: "Splunk", URL: "https://siem.example.com/h", FromStart: true})
	if err != nil {
		t.Fatal(err)
	}
	if !svc.Pump(ctx, "org-a", sk.ID) || len(snd.seqs) != 7 {
		t.Fatalf("first pump: %v", snd.seqs)
	}
	for i := 0; i < 3; i++ {
		_ = env.Store.AddAudit(ctx, "org-a", domain.AuditLog{Actor: "u1", Action: "agent.updated", Entity: "agent", EntityID: "a1"})
	}
	svc2 := mk() // a restart: nothing in memory, only the tables
	if !svc2.Pump(ctx, "org-a", sk.ID) {
		t.Fatal("second pump not caught up")
	}
	for i, s := range snd.seqs {
		if s != int64(i+1) {
			t.Fatalf("delivered %v: gap or duplicate", snd.seqs)
		}
	}
	if len(snd.seqs) != 10 {
		t.Fatalf("delivered %d, want 10", len(snd.seqs))
	}
	got, _, ok, err := svc2.Store.Get(ctx, "org-a", sk.ID)
	if err != nil || !ok || got.CursorSeq != 10 || got.Delivered != 10 || got.Status != siem.StatusOK || got.LastOKAt == nil {
		t.Fatalf("stored = %+v %v %v", got, ok, err)
	}
	// compare-and-set
	moved, err := svc2.Store.Advance(ctx, "org-a", sk.ID, 4, 6, "x", 2, time.Now())
	if err != nil || moved {
		t.Fatalf("a stale advance moved the cursor: %v %v", moved, err)
	}
	// isolation
	if l, _ := svc2.Store.List(ctx, "org-b"); len(l) != 0 {
		t.Fatal("org-b sees org-a's destinations")
	}
	if _, _, ok, _ := svc2.Store.Get(ctx, "org-b", sk.ID); ok {
		t.Fatal("org-b reads org-a's destination")
	}
	views, err := svc2.Status(ctx, "org-a")
	if err != nil || len(views) != 1 || views[0].LagEntries != 0 || views[0].HeadSeq != 10 {
		t.Fatalf("status = %+v %v", views, err)
	}
	if err := svc2.Remove(ctx, "org-a", "u-ti", sk.ID); err != nil {
		t.Fatal(err)
	}
}
