package positions

import (
	"context"
	"testing"

	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/overrides"
)

// toneOps adds the tone reader to the fake agents.
type toneOps struct{ *fakeOps }

func (o toneOps) AgentTone(_ context.Context, _, id string) string { return o.tones[id] }

func inheritEnv(t *testing.T) (*env, toneOps, *overrides.MemStore, Position) {
	t.Helper()
	e := newEnv(t)
	ops := toneOps{newOps()}
	ovr := overrides.NewMemStore()
	e.svc.SetAgentOps(ops)
	e.svc.SetOverrides(ovr)
	p, err := e.svc.Create(e.ctx, owner, "d-acct", Input{Name: "Analista", AutonomyCeiling: ptr("autonomous"), DefaultLevel: ptr("rules"), DefaultTone: ptr("co")})
	if err != nil {
		t.Fatal(err)
	}
	for _, id := range []string{"valeria", "pedro"} {
		if err := e.svc.AssignNew(e.ctx, owner, id, p.ID); err != nil {
			t.Fatal(err)
		}
	}
	return e, ops, ovr, p
}

func TestOwnValuesSurviveAPositionChangeAndInheritedOnesFollow(t *testing.T) {
	e, ops, ovr, p := inheritEnv(t)
	// pedro was given his own level and tone just for him
	_ = ovr.Set(e.ctx, org, "pedro", overrides.SettingLevel, "u-ana")
	_ = ovr.Set(e.ctx, org, "pedro", overrides.SettingTone, "u-ana")
	ops.agents["pedro"] = withLevel(ops.agents["pedro"], "approve_each")
	ops.tones["pedro"] = "mx"
	if ops.agents["valeria"].Autonomy != "rules" || ops.tones["valeria"] != "co" {
		t.Fatalf("valeria starts with the position's values: %+v %v", ops.agents["valeria"], ops.tones)
	}

	in := Input{Name: "Analista", DefaultLevel: ptr("approve_each"), DefaultTone: ptr("ar")}
	// the preview first: one agent changes (level and tone), one keeps its own values, nothing is saved
	imp, err := e.svc.AgentImpact(e.ctx, owner, "d-acct", p.ID, in)
	if err != nil {
		t.Fatal(err)
	}
	s := imp.Summarize()
	if s.AgentsChanging != 1 || s.AgentsKept != 1 || len(s.Changing) != 2 || len(s.Kept) != 2 {
		t.Fatalf("impact = %+v", s)
	}
	if ops.agents["valeria"].Autonomy != "rules" {
		t.Fatal("the preview must not change anything")
	}

	if _, _, err := e.svc.Update(e.ctx, owner, "d-acct", p.ID, in, false); err != nil {
		t.Fatal(err)
	}
	if got := ops.agents["valeria"].Autonomy; got != "approve_each" {
		t.Errorf("the inheriting agent follows the level: %s", got)
	}
	if ops.tones["valeria"] != "ar" {
		t.Errorf("the inheriting agent follows the tone: %v", ops.tones)
	}
	if ops.agents["pedro"].Autonomy != "approve_each" || ops.tones["pedro"] != "mx" {
		t.Errorf("an own tone survives: %+v %v", ops.agents["pedro"], ops.tones)
	}
	// raise the level again: pedro's own level (approve_each) must not follow, valeria must
	if _, _, err := e.svc.Update(e.ctx, owner, "d-acct", p.ID, Input{Name: "Analista", DefaultLevel: ptr("rules")}, false); err != nil {
		t.Fatal(err)
	}
	if ops.agents["valeria"].Autonomy != "rules" || ops.agents["pedro"].Autonomy != "approve_each" {
		t.Errorf("levels after the second change: valeria %s pedro %s", ops.agents["valeria"].Autonomy, ops.agents["pedro"].Autonomy)
	}
	if !e.audit.has("position.own_value_kept") || !e.audit.has("position.inherited_applied") {
		t.Error("the change is audited with who followed and who kept theirs")
	}
}

func TestAnAgentThatChangedByHandBeforeValuesWereTrackedIsNotOverwritten(t *testing.T) {
	e, ops, _, p := inheritEnv(t)
	// no mark is recorded, but pedro does not have what the position gave: he is treated as having his own
	ops.agents["pedro"] = withLevel(ops.agents["pedro"], "suggest")
	imp, err := e.svc.AgentImpact(e.ctx, owner, "d-acct", p.ID, Input{Name: "Analista", DefaultLevel: ptr("approve_each")})
	if err != nil {
		t.Fatal(err)
	}
	if s := imp.Summarize(); s.AgentsChanging != 1 || s.AgentsKept != 1 {
		t.Fatalf("impact = %+v", s)
	}
}

func TestALoweredCeilingReachesOwnValuesToo(t *testing.T) {
	e, ops, ovr, p := inheritEnv(t)
	_ = ovr.Set(e.ctx, org, "pedro", overrides.SettingLevel, "u-ana")
	ops.agents["pedro"] = withLevel(ops.agents["pedro"], "autonomous")
	in := Input{Name: "Analista", AutonomyCeiling: ptr("approve_each"), DefaultLevel: ptr("approve_each")}
	imp, err := e.svc.AgentImpact(e.ctx, owner, "d-acct", p.ID, in)
	if err != nil {
		t.Fatal(err)
	}
	var limit int
	for _, c := range imp.Changing {
		if c.AgentID == "pedro" && c.Reason == overrides.ReasonLimit && c.To == "approve_each" {
			limit++
		}
	}
	if limit != 1 {
		t.Fatalf("a limit lowers an own value: %+v", imp)
	}
	if _, _, err := e.svc.Update(e.ctx, owner, "d-acct", p.ID, in, false); err != nil {
		t.Fatal(err)
	}
	if ops.agents["pedro"].Autonomy != "approve_each" {
		t.Fatalf("pedro = %s", ops.agents["pedro"].Autonomy)
	}
}

func withLevel(a domain.Agent, level string) domain.Agent { a.Autonomy = level; return a }
