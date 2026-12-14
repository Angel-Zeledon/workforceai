package postgres

import (
	"context"
	"testing"
	"time"

	"aiworkforce/backend/internal/chargeback"
	"aiworkforce/backend/internal/deptstart"
	"aiworkforce/backend/internal/domain"
)

// Migration 1461: the practice flag is stored with the request and the chargeback leaves its usage out.
func TestPGRequestPracticeFlagLeavesChargebackAlone(t *testing.T) {
	env := testStore(t)
	ctx := context.Background()
	seedOrg(t, env.Store, "org-a")
	now := time.Now().UTC()
	for _, r := range []domain.Request{
		{ID: "real", Text: "trabajo real", Status: domain.RequestRunning, CreatedAt: now},
		{ID: "prac", Text: "con archivos de ejemplo", Status: domain.RequestRunning, CreatedAt: now, Practice: true},
	} {
		if err := env.Store.CreateRequest(ctx, "org-a", r); err != nil {
			t.Fatal(err)
		}
		if err := env.Store.AddUsage(ctx, "org-a", domain.UsageEntry{ID: "u-" + r.ID, RequestID: r.ID, AgentID: "a", Kind: domain.UsageRunTask, CostUSD: 2, TS: now}); err != nil {
			t.Fatal(err)
		}
	}
	got, _ := env.Store.GetRequest(ctx, "org-a", "prac")
	if !got.Practice {
		t.Fatalf("the flag did not round-trip: %+v", got)
	}
	if got, _ := env.Store.GetRequest(ctx, "org-a", "real"); got.Practice {
		t.Fatal("a real request is not practice")
	}
	uses, err := chargeback.UsageSQL(ctx, env.Store, "org-a", now.Add(-time.Hour), now.Add(time.Hour))
	if err != nil {
		t.Fatal(err)
	}
	if len(uses) != 1 || uses[0].RequestID != "real" {
		t.Fatalf("chargeback must read only real work: %+v", uses)
	}
}

// Migration 1460 (department start): every table round-trips, stays inside its organization and its department, and the
// champion flag of one department says nothing about another.
func TestPGDeptStart(t *testing.T) {
	env := testStore(t)
	ctx := context.Background()
	seedOrg(t, env.Store, "org-a")
	seedOrg(t, env.Store, "org-b")
	st := &deptstart.PgStore{DB: env.Store}
	now := time.Now().UTC().Truncate(time.Second)

	if err := st.SetProfession(ctx, "org-a", "legal", "legal", "boss", now); err != nil {
		t.Fatal(err)
	}
	if p, _ := st.Profession(ctx, "org-a", "legal"); p != "legal" {
		t.Fatalf("profession = %q", p)
	}
	if p, _ := st.Profession(ctx, "org-b", "legal"); p != "" {
		t.Fatalf("org-b sees org-a's department type: %q", p)
	}

	if err := st.SetPractice(ctx, "org-a", deptstart.PracticeState{Office: "legal", On: true, Path: "/Offices/Legal/Práctica", Files: 8, By: "boss", At: now}); err != nil {
		t.Fatal(err)
	}
	if s, _ := st.Practice(ctx, "org-a", "legal"); !s.On || s.Files != 8 {
		t.Fatalf("practice = %+v", s)
	}
	if s, _ := st.Practice(ctx, "org-a", "compras"); s.On {
		t.Fatalf("another department's practice: %+v", s)
	}

	if err := st.SetDone(ctx, "org-a", "legal", "ana", "legal.1", true, now); err != nil {
		t.Fatal(err)
	}
	if err := st.SetDone(ctx, "org-a", "legal", "ana", "legal.2", true, now); err != nil {
		t.Fatal(err)
	}
	if err := st.SetDone(ctx, "org-a", "legal", "ana", "legal.2", false, now); err != nil {
		t.Fatal(err)
	}
	if d, _ := st.DoneOf(ctx, "org-a", "legal"); len(d) != 1 || d[0].Win != "legal.1" {
		t.Fatalf("done = %+v", d)
	}
	if d, _ := st.DoneOf(ctx, "org-b", "legal"); len(d) != 0 {
		t.Fatalf("org-b sees org-a's progress: %+v", d)
	}

	if err := st.SetChampion(ctx, "org-a", "legal", "ana", "boss", true, now); err != nil {
		t.Fatal(err)
	}
	if offs, _ := st.ChampionOffices(ctx, "org-a", "ana"); len(offs) != 1 || offs[0] != "legal" {
		t.Fatalf("champion offices = %v", offs)
	}
	if cs, _ := st.Champions(ctx, "org-a", "compras"); len(cs) != 0 {
		t.Fatalf("champion of another department: %+v", cs)
	}
	if offs, _ := st.ChampionOffices(ctx, "org-b", "ana"); len(offs) != 0 {
		t.Fatalf("org-b: %v", offs)
	}
	if err := st.SetChampion(ctx, "org-a", "legal", "ana", "boss", false, now); err != nil {
		t.Fatal(err)
	}
	if offs, _ := st.ChampionOffices(ctx, "org-a", "ana"); len(offs) != 0 {
		t.Fatalf("removed champion still listed: %v", offs)
	}

	v := 5.5
	if err := st.SetOverride(ctx, "org-a", "legal", "c1", deptstart.Override{Target: 3, Enabled: true, ManualValue: &v, ManualAt: &now, By: "boss", At: now}); err != nil {
		t.Fatal(err)
	}
	o, _ := st.Overrides(ctx, "org-a", "legal")
	if got := o["c1"]; got.Target != 3 || got.ManualValue == nil || *got.ManualValue != 5.5 {
		t.Fatalf("override = %+v", got)
	}
	if o, _ := st.Overrides(ctx, "org-b", "legal"); len(o) != 0 {
		t.Fatalf("org-b sees org-a's criteria: %+v", o)
	}
}
