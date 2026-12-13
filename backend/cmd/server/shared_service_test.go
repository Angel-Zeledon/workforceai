package main

import (
	"context"
	"testing"
	"time"

	"aiworkforce/backend/internal/api"
	"aiworkforce/backend/internal/chargeback"
	"aiworkforce/backend/internal/sharedsvc"
	"aiworkforce/backend/internal/xreq"
)

// What a shared service's work costs is charged to the department that asked for it, not to the service; the work of a
// department that is not a shared service stays where it was.
func TestSharedServiceWorkIsChargedToTheRequester(t *testing.T) {
	ctx := context.Background()
	deps := &api.Deps{Xreq: &xreq.Service{Store: xreq.NewMemStore()}, Shared: &sharedsvc.Registry{Store: sharedsvc.NewMemStore()}}
	if _, err := deps.Shared.Enable(ctx, "o", "boss", "d-fin", "Pagos y facturas"); err != nil {
		t.Fatal(err)
	}
	now := time.Now()
	mk := func(id, from, to, work string) {
		if err := deps.Xreq.Store.CreateRequest(ctx, "o", xreq.Request{ID: id, TypeID: "t", FromOffice: from, ToOffice: to, WorkRequestID: work, Title: "x", Status: xreq.StatusRunning, CreatedAt: now, UpdatedAt: now}); err != nil {
			t.Fatal(err)
		}
	}
	mk("r1", "d-ventas", "d-fin", "w1")   // asked of the shared service
	mk("r2", "d-ventas", "d-legal", "w2") // asked of an ordinary department
	src := &chargebackSource{rebill: sharedServiceRebill(deps), usage: func(context.Context, string, time.Time, time.Time) ([]chargeback.Use, error) {
		return []chargeback.Use{
			{AgentID: "fin-agent", OfficeID: "d-fin", CostUSD: 1, RequestID: "w1"},
			{AgentID: "legal-agent", OfficeID: "d-legal", CostUSD: 2, RequestID: "w2"},
			{AgentID: "fin-agent", OfficeID: "d-fin", CostUSD: 3, RequestID: "own-work"},
			{AgentID: "fin-agent", OfficeID: "d-fin", CostUSD: 4},
		}, nil
	}}
	got, err := src.Usage(ctx, "o", now, now)
	if err != nil {
		t.Fatal(err)
	}
	want := []string{"d-ventas", "d-legal", "d-fin", "d-fin"}
	for i, u := range got {
		if u.OfficeID != want[i] {
			t.Errorf("use %d charged to %s, want %s", i, u.OfficeID, want[i])
		}
	}
	// unmarking the service sends the charge back to it
	if err := deps.Shared.Disable(ctx, "o", "boss", "d-fin"); err != nil {
		t.Fatal(err)
	}
	got, _ = src.Usage(ctx, "o", now, now)
	if got[0].OfficeID != "d-fin" {
		t.Errorf("after unmarking: %s", got[0].OfficeID)
	}
}
