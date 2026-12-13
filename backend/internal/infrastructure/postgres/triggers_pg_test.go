package postgres

import (
	"context"
	"errors"
	"testing"
	"time"

	"aiworkforce/backend/internal/dlp"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/triggers"
)

// Integration test of migrations 1250 and 1251 (TEST_DATABASE_URL, see store_rls_test.go).
func TestTriggersPostgres(t *testing.T) {
	env := testStore(t)
	st := env.Store.Triggers()
	ctx := context.Background()
	seedOrg(t, env.Store, "org-a")
	seedOrg(t, env.Store, "org-b")
	now := time.Now().UTC().Truncate(time.Microsecond)

	tr := triggers.Trigger{ID: "trg_aaaaaaaaaaaa", OfficeID: "ap", Name: "Facturas", Kind: triggers.KindWebhook, Instruction: "revisa",
		Enabled: true, MaxPerHour: 20, CooldownSeconds: 30, EventTypes: []string{"invoice.created"}, SecretSealed: []byte("sealed"),
		SecretHint: "abcd", RequestedBy: "u1", CreatedBy: "u1", CreatedAt: now, UpdatedAt: now}
	if err := st.CreateTrigger(ctx, "org-a", tr); err != nil {
		t.Fatal(err)
	}
	if err := st.CreateTrigger(ctx, "org-a", tr); !errors.Is(err, domain.ErrConflict) {
		t.Fatalf("duplicate id: %v", err)
	}
	// the id is unique across organizations: nobody can shadow the public address of another organization's trigger
	if err := st.CreateTrigger(ctx, "org-b", tr); err == nil {
		t.Fatal("another organization reused the id")
	}
	got, err := st.GetTrigger(ctx, "org-a", tr.ID)
	if err != nil || got.Name != "Facturas" || len(got.EventTypes) != 1 || string(got.SecretSealed) != "sealed" || !got.CreatedAt.Equal(now) {
		t.Fatalf("stored: %+v %v", got, err)
	}
	if _, err := st.GetTrigger(ctx, "org-b", tr.ID); !errors.Is(err, domain.ErrNotFound) {
		t.Fatalf("another organization read it: %v", err)
	}
	// public lookup by id
	org, pub, err := st.TriggerByID(ctx, tr.ID)
	if err != nil || org != "org-a" || pub.ID != tr.ID {
		t.Fatalf("lookup: %q %+v %v", org, pub, err)
	}
	if _, _, err := st.TriggerByID(ctx, "trg_unknown00000"); !errors.Is(err, domain.ErrNotFound) {
		t.Fatalf("unknown id: %v", err)
	}
	// edit
	tr.Name, tr.Enabled, tr.PausedReason = "Otras", false, "loop_suspected"
	until := now.Add(time.Minute)
	tr.PrevSecretSealed, tr.PrevUntil = []byte("old"), &until
	if err := st.UpdateTrigger(ctx, "org-a", tr); err != nil {
		t.Fatal(err)
	}
	got, _ = st.GetTrigger(ctx, "org-a", tr.ID)
	if got.Name != "Otras" || got.Enabled || got.PausedReason != "loop_suspected" || string(got.PrevSecretSealed) != "old" || got.PrevUntil == nil {
		t.Fatalf("updated: %+v", got)
	}
	if err := st.TouchTrigger(ctx, "org-a", tr.ID, now); err != nil {
		t.Fatal(err)
	}
	if got, _ = st.GetTrigger(ctx, "org-a", tr.ID); got.LastFiredAt == nil {
		t.Fatal("touch")
	}
	// schedule triggers and the scheduler lease
	sch := tr
	sch.ID, sch.Kind, sch.Cron, sch.Timezone, sch.EventTypes, sch.SecretSealed = "trg_eeeeeeeeeeee", triggers.KindSchedule, "0 9 * * *", "America/Mexico_City", []string{}, nil
	if err := st.CreateTrigger(ctx, "org-a", sch); err != nil {
		t.Fatalf("schedule: %v", err)
	}
	if g, _ := st.GetTrigger(ctx, "org-a", sch.ID); g.Cron != "0 9 * * *" || g.Timezone != "America/Mexico_City" {
		t.Errorf("schedule stored as %+v", g)
	}
	noZone := sch
	noZone.ID, noZone.Timezone = "trg_ffffffffffff", ""
	if err := st.CreateTrigger(ctx, "org-a", noZone); err == nil {
		t.Error("a schedule without a time zone accepted")
	}
	if ok, err := st.TryLease(ctx, "sched-test", "a", time.Minute, now); err != nil || !ok {
		t.Fatalf("first lease: %v %v", ok, err)
	}
	if ok, _ := st.TryLease(ctx, "sched-test", "b", time.Minute, now.Add(time.Second)); ok {
		t.Error("two holders of one lease")
	}
	if ok, _ := st.TryLease(ctx, "sched-test", "a", time.Minute, now.Add(30*time.Second)); !ok {
		t.Error("the holder must renew")
	}
	if ok, _ := st.TryLease(ctx, "sched-test", "b", time.Minute, now.Add(5*time.Minute)); !ok {
		t.Error("an expired lease must be taken over")
	}
	if err := st.DeleteTrigger(ctx, "org-a", sch.ID); err != nil {
		t.Fatal(err)
	}
	// a folder trigger without a folder, an agent-event webhook and a bad kind are refused by the database
	bad := tr
	bad.ID, bad.Kind, bad.FolderPath = "trg_bbbbbbbbbbbb", triggers.KindFolder, ""
	if err := st.CreateTrigger(ctx, "org-a", bad); err == nil {
		t.Error("folder trigger without folder accepted")
	}
	bad.ID, bad.Kind, bad.AllowAgentEvents = "trg_cccccccccccc", triggers.KindWebhook, true
	if err := st.CreateTrigger(ctx, "org-a", bad); err == nil {
		t.Error("webhook trigger reacting to agents accepted")
	}
	bad.ID, bad.Kind, bad.AllowAgentEvents = "trg_dddddddddddd", "email", false
	if err := st.CreateTrigger(ctx, "org-a", bad); err == nil {
		t.Error("unknown kind accepted")
	}
	if list, _ := st.ListTriggers(ctx, "org-a", "ap"); len(list) != 1 {
		t.Fatalf("list: %d", len(list))
	}
	if list, _ := st.ListTriggers(ctx, "org-a", "ventas"); len(list) != 0 {
		t.Fatalf("list other office: %d", len(list))
	}

	// replay cache: the first claim wins, every other loses, an organization's keys are its own
	if ok, err := st.ClaimKey(ctx, "org-a", tr.ID, "evt:1", now); err != nil || !ok {
		t.Fatalf("first claim: %v %v", ok, err)
	}
	if ok, _ := st.ClaimKey(ctx, "org-a", tr.ID, "evt:1", now); ok {
		t.Fatal("second claim won")
	}
	if ok, _ := st.ClaimKey(ctx, "org-a", tr.ID, "evt:2", now); !ok {
		t.Fatal("another key lost")
	}
	// runs and counters
	add := func(id, status, reason, hash string, at time.Time) {
		if err := st.AddRun(ctx, "org-a", triggers.Run{ID: id, TriggerID: tr.ID, OfficeID: "ap", At: at, Status: status, Reason: reason, PayloadHash: hash, Lineage: []string{"x"}}); err != nil {
			t.Fatal(err)
		}
	}
	add("r1", triggers.RunStarted, "", "h1", now.Add(-2*time.Minute))
	add("r2", triggers.RunSkipped, triggers.SkipLoop, "h2", now.Add(-time.Minute))
	add("r3", triggers.RunSkipped, triggers.SkipTooDeep, "h3", now)
	if n, _ := st.CountStarted(ctx, "org-a", tr.ID, now.Add(-time.Hour)); n != 1 {
		t.Errorf("started: %d", n)
	}
	if n, _ := st.CountStarted(ctx, "org-a", "", now.Add(-time.Hour)); n != 1 {
		t.Errorf("started org: %d", n)
	}
	if n, _ := st.CountStarted(ctx, "org-b", "", now.Add(-time.Hour)); n != 0 {
		t.Errorf("another organization counted: %d", n)
	}
	if dup, _ := st.StartedWithPayload(ctx, "org-a", tr.ID, "h1", now.Add(-time.Hour)); !dup {
		t.Error("payload dedupe")
	}
	if dup, _ := st.StartedWithPayload(ctx, "org-a", tr.ID, "h2", now.Add(-time.Hour)); dup {
		t.Error("a skipped run is not a start")
	}
	if n, _ := st.CountSkipped(ctx, "org-a", tr.ID, []string{triggers.SkipLoop, triggers.SkipTooDeep}, now.Add(-time.Hour)); n != 2 {
		t.Errorf("skipped: %d", n)
	}
	if at, ok, _ := st.LastStarted(ctx, "org-a", tr.ID); !ok || !at.Equal(now.Add(-2*time.Minute)) {
		t.Errorf("last started: %v %v", at, ok)
	}
	if rs, _ := st.RecentStarted(ctx, "org-a", now.Add(-time.Hour)); len(rs) != 1 || len(rs[0].Lineage) != 1 {
		t.Errorf("recent: %+v", rs)
	}
	if rs, _ := st.Runs(ctx, "org-a", tr.ID, 10); len(rs) != 3 || rs[0].ID != "r3" {
		t.Errorf("runs: %+v", rs)
	}
	if err := st.AddRun(ctx, "org-a", triggers.Run{ID: "r4", TriggerID: tr.ID, At: now, Status: "weird"}); err == nil {
		t.Error("unknown status accepted")
	}
	// prune, then delete takes everything of the trigger with it
	if err := st.Prune(ctx, "org-a", now.Add(time.Hour), now.Add(-90*time.Second)); err != nil {
		t.Fatal(err)
	}
	if rs, _ := st.Runs(ctx, "org-a", tr.ID, 10); len(rs) != 2 {
		t.Errorf("after prune: %d", len(rs))
	}
	if ok, _ := st.ClaimKey(ctx, "org-a", tr.ID, "evt:1", now); !ok {
		t.Error("the pruned key must be claimable again")
	}
	if err := st.DeleteTrigger(ctx, "org-b", tr.ID); !errors.Is(err, domain.ErrNotFound) {
		t.Fatalf("another organization deleted it: %v", err)
	}
	if err := st.DeleteTrigger(ctx, "org-a", tr.ID); err != nil {
		t.Fatal(err)
	}
	if rs, _ := st.Runs(ctx, "org-a", tr.ID, 10); len(rs) != 0 {
		t.Errorf("history survived: %d", len(rs))
	}
	if _, _, err := st.TriggerByID(ctx, tr.ID); !errors.Is(err, domain.ErrNotFound) {
		t.Errorf("deleted trigger still found: %v", err)
	}
}

func TestDLPRulesPostgres(t *testing.T) {
	env := testStore(t)
	st := env.Store.DLPRules()
	ctx := context.Background()
	seedOrg(t, env.Store, "org-a")
	seedOrg(t, env.Store, "org-b")
	now := time.Now().UTC().Truncate(time.Microsecond)
	r := dlp.Rule{ID: "r1", Scope: dlp.ScopeOffice, TargetID: "ap", Direction: dlp.DirBoth, Detectors: []string{"iban"}, Keywords: []string{"secreto"},
		Action: dlp.ActionBlock, Note: "n", CreatedBy: "u1", CreatedAt: now, UpdatedAt: now}
	if err := st.PutRule(ctx, "org-a", r); err != nil {
		t.Fatal(err)
	}
	got, ok, err := st.GetRule(ctx, "org-a", "r1")
	if err != nil || !ok || got.Action != dlp.ActionBlock || len(got.Detectors) != 1 || len(got.Keywords) != 1 || !got.CreatedAt.Equal(now) {
		t.Fatalf("stored: %+v %v %v", got, ok, err)
	}
	r.Action, r.UpdatedAt = dlp.ActionMask, now.Add(time.Minute)
	r.CreatedBy = "somebody-else" // an update never rewrites who created it
	if err := st.PutRule(ctx, "org-a", r); err != nil {
		t.Fatal(err)
	}
	got, _, _ = st.GetRule(ctx, "org-a", "r1")
	if got.Action != dlp.ActionMask || got.CreatedBy != "u1" {
		t.Fatalf("updated: %+v", got)
	}
	if _, ok, _ := st.GetRule(ctx, "org-b", "r1"); ok {
		t.Fatal("another organization saw the rule")
	}
	if list, _ := st.ListRules(ctx, "org-b"); len(list) != 0 {
		t.Fatal("another organization listed it")
	}
	// the same id in another organization is its own rule
	if err := st.PutRule(ctx, "org-b", dlp.Rule{ID: "r1", Scope: dlp.ScopeAgent, TargetID: "a", Direction: dlp.DirOut, Action: dlp.ActionMask, CreatedAt: now, UpdatedAt: now}); err != nil {
		t.Fatal(err)
	}
	if got, _, _ := st.GetRule(ctx, "org-a", "r1"); got.Scope != dlp.ScopeOffice {
		t.Fatal("rules of two organizations mixed")
	}
	for name, bad := range map[string]dlp.Rule{
		"scope":     {ID: "x1", Scope: "everything", TargetID: "a", Direction: dlp.DirOut, Action: dlp.ActionMask},
		"direction": {ID: "x2", Scope: dlp.ScopeAgent, TargetID: "a", Direction: "sideways", Action: dlp.ActionMask},
		"action":    {ID: "x3", Scope: dlp.ScopeAgent, TargetID: "a", Direction: dlp.DirOut, Action: "ignore"},
		"target":    {ID: "x4", Scope: dlp.ScopeAgent, TargetID: "", Direction: dlp.DirOut, Action: dlp.ActionMask},
	} {
		bad.CreatedAt, bad.UpdatedAt = now, now
		if err := st.PutRule(ctx, "org-a", bad); err == nil {
			t.Errorf("%s: the database accepted it", name)
		}
	}
	if err := st.DeleteRule(ctx, "org-b", "nope"); !errors.Is(err, domain.ErrNotFound) {
		t.Fatalf("delete missing: %v", err)
	}
	if err := st.DeleteRule(ctx, "org-a", "r1"); err != nil {
		t.Fatal(err)
	}
	if _, ok, _ := st.GetRule(ctx, "org-a", "r1"); ok {
		t.Fatal("not deleted")
	}
}
