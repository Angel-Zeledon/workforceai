package postgres

import (
	"context"
	"testing"
	"time"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/slo"
)

// Migration 1271: the objectives and the alerts per organization (RLS), one open alert per entity and kind, and the
// database refuses an objective that makes no sense.
func TestSLOStorePg(t *testing.T) {
	env := testStore(t)
	ctx := context.Background()
	seedOrg(t, env.Store, "org-a")
	seedOrg(t, env.Store, "org-b")
	st := &slo.PG{DB: env.Store}
	now := time.Now().UTC().Truncate(time.Microsecond)

	put := func(org string, tg slo.Target) error {
		tg.UpdatedAt = now
		return st.PutTarget(ctx, org, tg)
	}
	if err := put("org-a", slo.Target{Scope: slo.ScopeOrg, SuccessPct: 99.5, P95MS: 3000, WindowDays: 28, UpdatedBy: "u-ti"}); err != nil {
		t.Fatal(err)
	}
	if err := put("org-a", slo.Target{Scope: slo.ScopeAgent, ScopeID: "ana", SuccessPct: 99.9, WindowDays: 7}); err != nil {
		t.Fatal(err)
	}
	if err := put("org-a", slo.Target{Scope: slo.ScopeAgent, ScopeID: "ana", SuccessPct: 98, WindowDays: 7}); err != nil {
		t.Fatalf("an objective is overwritten by the next: %v", err)
	}
	ts, err := st.Targets(ctx, "org-a")
	if err != nil || len(ts) != 2 {
		t.Fatalf("targets = %+v %v", ts, err)
	}
	for _, x := range ts {
		if x.Scope == slo.ScopeAgent && (x.SuccessPct != 98 || x.WindowDays != 7) {
			t.Fatalf("overwrite = %+v", x)
		}
		if x.Scope == slo.ScopeOrg && (x.SuccessPct != 99.5 || x.P95MS != 3000 || x.UpdatedBy != "u-ti") {
			t.Fatalf("org target = %+v", x)
		}
	}
	if ts, _ := st.Targets(ctx, "org-b"); len(ts) != 0 {
		t.Fatalf("org-b sees the objectives of org-a: %+v", ts)
	}
	for name, bad := range map[string]slo.Target{
		"over 100":         {Scope: slo.ScopeOrg, SuccessPct: 100.5, WindowDays: 28},
		"zero":             {Scope: slo.ScopeOrg, SuccessPct: 0, WindowDays: 28},
		"window":           {Scope: slo.ScopeOrg, SuccessPct: 99, WindowDays: 400},
		"org with id":      {Scope: slo.ScopeOrg, ScopeID: "x", SuccessPct: 99, WindowDays: 28},
		"agent without id": {Scope: slo.ScopeAgent, SuccessPct: 99, WindowDays: 28},
		"bad scope":        {Scope: "team", ScopeID: "x", SuccessPct: 99, WindowDays: 28},
	} {
		if err := put("org-a", bad); err == nil {
			t.Errorf("%s: the database accepted it", name)
		}
	}
	if err := st.DeleteTarget(ctx, "org-b", slo.ScopeAgent, "ana"); err != nil {
		t.Fatal(err)
	}
	if ts, _ := st.Targets(ctx, "org-a"); len(ts) != 2 {
		t.Fatal("org-b deleted a target of org-a")
	}
	if err := st.DeleteTarget(ctx, "org-a", slo.ScopeAgent, "ana"); err != nil {
		t.Fatal(err)
	}

	a := slo.Alert{ID: "al-1", Scope: slo.ScopeAgent, ScopeID: "ana", Kind: slo.AlertBudget, State: "open", Burn: 2.5, OpenedAt: now, Detail: map[string]any{"tasks": 100}}
	if created, err := st.OpenAlert(ctx, "org-a", a); err != nil || !created {
		t.Fatalf("open = %v %v", created, err)
	}
	a2 := a
	a2.ID, a2.Burn = "al-2", 4
	if created, err := st.OpenAlert(ctx, "org-a", a2); err != nil || created {
		t.Fatalf("a second open alert for the same entity and kind: %v %v", created, err)
	}
	if al, _ := st.Alerts(ctx, "org-a", 10); len(al) != 1 || al[0].Burn != 4 || al[0].ID != "al-1" {
		t.Fatalf("the open alert is refreshed, not duplicated: %+v", al)
	}
	if al, _ := st.Alerts(ctx, "org-b", 10); len(al) != 0 {
		t.Fatal("org-b sees the alerts of org-a")
	}
	if ok, _ := st.CloseAlert(ctx, "org-b", slo.ScopeAgent, "ana", slo.AlertBudget, now); ok {
		t.Fatal("org-b closed an alert of org-a")
	}
	if ok, err := st.CloseAlert(ctx, "org-a", slo.ScopeAgent, "ana", slo.AlertBudget, now.Add(time.Hour)); err != nil || !ok {
		t.Fatalf("close = %v %v", ok, err)
	}
	if created, _ := st.OpenAlert(ctx, "org-a", a2); !created {
		t.Fatal("after closing, a new alert can open")
	}
	if al, _ := st.Alerts(ctx, "org-a", 10); len(al) != 2 {
		t.Fatalf("history kept: %+v", al)
	}
}

// The traces of one request and since a moment (the session trace and the error categories) never cross organizations.
func TestTracesByRequestAndSincePg(t *testing.T) {
	env := testStore(t)
	ctx := context.Background()
	seedOrg(t, env.Store, "org-a")
	seedOrg(t, env.Store, "org-b")
	now := time.Now().UTC().Truncate(time.Microsecond)
	add := func(org, id, req string, at time.Time, status string) {
		t.Helper()
		if err := env.Store.AddTrace(ctx, org, application.Trace{ID: id, AgentID: "sales", TaskID: "tk-" + id, RequestID: req, CreatedAt: at, Status: status, Model: "m"}); err != nil {
			t.Fatal(err)
		}
	}
	add("org-a", "t1", "r-1", now.Add(-2*time.Hour), "ok")
	add("org-a", "t2", "r-1", now.Add(-time.Hour), "error")
	add("org-a", "t3", "r-2", now, "ok")
	add("org-b", "t4", "r-1", now, "ok")
	got, err := env.Store.TracesByRequest(ctx, "org-a", "r-1")
	if err != nil || len(got) != 2 || got[0].ID != "t1" || got[1].ID != "t2" {
		t.Fatalf("by request = %+v %v", got, err)
	}
	if got, _ := env.Store.TracesByRequest(ctx, "org-b", "r-1"); len(got) != 1 || got[0].ID != "t4" {
		t.Fatalf("org-b = %+v", got)
	}
	since, err := env.Store.TracesSince(ctx, "org-a", now.Add(-90*time.Minute), 10)
	if err != nil || len(since) != 2 || since[0].ID != "t3" {
		t.Fatalf("since = %+v %v", since, err)
	}
}
