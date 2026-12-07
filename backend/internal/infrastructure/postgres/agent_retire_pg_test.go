package postgres

import (
	"context"
	"errors"
	"os"
	"testing"
	"time"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/memory"
)

// Migration 960 and the retired state: a retired agent leaves ListAgents and GetAgent, its state is never overwritten
// (not by UpdateAgentState, not by Reset), the record comes back with it in the list of retired agents, another
// organization sees nothing, the rehire brings it back, and the notes can be handed over or removed.
func TestPGAgentRetirement(t *testing.T) {
	env := testStore(t)
	st := env.Store
	ctx := context.Background()
	seedOrg(t, st, "org-a")
	seedOrg(t, st, "org-b")
	ags, err := st.ListAgents(ctx, "org-a")
	if err != nil || len(ags) < 3 {
		t.Fatalf("seed agents = %d %v", len(ags), err)
	}
	a, b := ags[0].ID, ags[1].ID
	n := len(ags)

	now := time.Now().UTC().Truncate(time.Second)
	rec := application.Retirement{AgentID: a, RetiredBy: "u-1", RetiredAt: now, Reason: "ya no hace falta", Memory: "handover", MemoryTo: b,
		Tasks: "reassign", TasksTo: b, TasksCancelled: 1, TasksMoved: 2, PositionID: "p1", OfficeID: "d1"}
	if err := st.RetireAgent(ctx, "org-a", rec); err != nil {
		t.Fatal(err)
	}
	if err := st.RetireAgent(ctx, "org-a", rec); !errors.Is(err, domain.ErrNotFound) {
		t.Fatalf("retiring twice = %v", err)
	}
	if err := st.RetireAgent(ctx, "org-b", application.Retirement{AgentID: "nobody"}); !errors.Is(err, domain.ErrNotFound) {
		t.Fatalf("unknown agent = %v", err)
	}
	// gone from every normal read, and its state is not overwritten
	if got, _ := st.ListAgents(ctx, "org-a"); len(got) != n-1 {
		t.Fatalf("listed %d, want %d", len(got), n-1)
	}
	if _, err := st.GetAgent(ctx, "org-a", a); !errors.Is(err, domain.ErrNotFound) {
		t.Fatalf("GetAgent of a retired agent = %v", err)
	}
	if err := st.UpdateAgentState(ctx, "org-a", a, domain.StateWorking, "trabajando", nil, 50); err != nil {
		t.Fatal(err)
	}
	if err := st.Reset(ctx, "org-a"); err != nil {
		t.Fatal(err)
	}
	got, err := st.GetRetiredAgent(ctx, "org-a", a)
	if err != nil || got.Agent.State != domain.StateRetired || !got.Retirement.RetiredAt.Equal(now) {
		t.Fatalf("retired = %+v %v", got, err)
	}
	got.Retirement.RetiredAt = now // the same instant, another zone
	if got.Retirement != rec {
		t.Fatalf("retirement = %+v\nwant %+v", got.Retirement, rec)
	}
	if list, _ := st.ListRetiredAgents(ctx, "org-a"); len(list) != 1 || list[0].Agent.ID != a {
		t.Fatalf("retired list = %+v", list)
	}
	if list, _ := st.ListRetiredAgents(ctx, "org-b"); len(list) != 0 {
		t.Fatalf("another organization sees %+v", list)
	}
	if _, err := st.GetRetiredAgent(ctx, "org-b", a); !errors.Is(err, domain.ErrNotFound) {
		t.Fatalf("another organization reads it: %v", err)
	}

	// the rehire
	if err := st.ReinstateAgent(ctx, "org-a", a); err != nil {
		t.Fatal(err)
	}
	if err := st.ReinstateAgent(ctx, "org-a", a); !errors.Is(err, domain.ErrNotFound) {
		t.Fatalf("rehiring twice = %v", err)
	}
	back, err := st.GetAgent(ctx, "org-a", a)
	if err != nil || back.State != domain.StateIdle || back.Name != ags[0].Name {
		t.Fatalf("rehired = %+v %v", back, err)
	}
	if list, _ := st.ListRetiredAgents(ctx, "org-a"); len(list) != 0 {
		t.Fatalf("still retired: %+v", list)
	}

	// the notes: handed over, then removed
	ms := &MemoryStore{S: st}
	for _, d := range []memory.Doc{
		{ID: "n1", Kind: memory.KindNote, Ref: "memory:t1.1", Title: "nota", Body: "una nota", AgentID: a, Scope: memory.ScopeAgent},
		{ID: "k1", Kind: memory.KindTask, Ref: "task:t1", Title: "tarea", Body: "su trabajo", AgentID: a, Scope: memory.ScopeOrg},
	} {
		if err := ms.Upsert(ctx, "org-a", d); err != nil {
			t.Fatal(err)
		}
	}
	if m, err := ms.ReassignAgentNotes(ctx, "org-b", a, b); err != nil || m != 0 {
		t.Fatalf("handover crossed organizations: %d %v", m, err)
	}
	if m, err := ms.ReassignAgentNotes(ctx, "org-a", a, b); err != nil || m != 1 {
		t.Fatalf("handover = %d %v, want 1 (its finished work stays)", m, err)
	}
	if d, _ := ms.Get(ctx, "org-a", "n1"); d.AgentID != b {
		t.Fatalf("note after handover = %+v", d)
	}
	if d, _ := ms.Get(ctx, "org-a", "k1"); d.AgentID != a {
		t.Fatalf("task document moved: %+v", d)
	}
	if m, err := ms.SuppressAgentNotes(ctx, "org-a", b, "u-1", now); err != nil || m != 1 {
		t.Fatalf("delete = %d %v", m, err)
	}
	if d, _ := ms.Get(ctx, "org-a", "n1"); !d.Suppressed {
		t.Fatalf("note not removed: %+v", d)
	}

	// the migration: the down brings retired agents back and drops the table; the up is idempotent
	if err := st.RetireAgent(ctx, "org-a", application.Retirement{AgentID: b}); err != nil {
		t.Fatal(err)
	}
	owner := env.owner(t)
	exec := func(sql string) {
		t.Helper()
		if _, err := owner.Exec(ctx, sql); err != nil {
			t.Fatalf("%s: %v", sql, err)
		}
	}
	down, err := os.ReadFile("../../../migrations/down/960_agent_retirement_down.sql")
	if err != nil {
		t.Fatal(err)
	}
	exec(string(down))
	var reg *string
	_ = owner.QueryRow(ctx, `SELECT to_regclass('agent_retirements')::text`).Scan(&reg)
	if reg != nil {
		t.Fatalf("down left the table: %s", *reg)
	}
	if _, err := st.GetAgent(ctx, "org-a", b); err != nil {
		t.Fatalf("down left a retired agent hidden: %v", err)
	}
	up, err := migrationsFS.ReadFile("migrations/960_agent_retirement.sql")
	if err != nil {
		t.Fatal(err)
	}
	for i := 0; i < 2; i++ {
		exec(string(up))
	}
	var forced bool
	_ = owner.QueryRow(ctx, `SELECT relforcerowsecurity FROM pg_class WHERE relname='agent_retirements'`).Scan(&forced)
	if !forced {
		t.Error("row level security is not forced after the up migration")
	}
}
