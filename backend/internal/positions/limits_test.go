package positions

import (
	"context"
	"errors"
	"testing"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/domain"
)

func ptr[T any](v T) *T { return &v }

// fakeOps records what the positions write on the agents.
type fakeOps struct {
	agents map[string]domain.Agent
	tones  map[string]string
}

func newOps() *fakeOps {
	return &fakeOps{agents: map[string]domain.Agent{
		"valeria": {ID: "valeria", Role: "accounting", Autonomy: "approve_each"}, // specialty ceiling: rules
		"pedro":   {ID: "pedro", Role: "analyst", Autonomy: "autonomous"},        // specialty ceiling: autonomous
	}, tones: map[string]string{}}
}

func (f *fakeOps) GetAgent(_ context.Context, _, id string) (domain.Agent, error) {
	a, ok := f.agents[id]
	if !ok {
		return domain.Agent{}, domain.ErrNotFound
	}
	return a, nil
}

func (f *fakeOps) SetLevel(_ context.Context, _, id, level, _ string) error {
	a := f.agents[id]
	a.Autonomy = level
	f.agents[id] = a
	return nil
}

func (f *fakeOps) SetTone(_ context.Context, _, id, tone string) error { f.tones[id] = tone; return nil }

func TestRulesExtendToCeilingAndSpendCap(t *testing.T) {
	sup := Package{AutonomyCeiling: "rules", SpendCapUSD: 50}
	for name, c := range map[string]struct {
		sub  Package
		want bool // exceeds
	}{
		"lower both":       {Package{AutonomyCeiling: "approve_each", SpendCapUSD: 20}, false},
		"equal":            {Package{AutonomyCeiling: "rules", SpendCapUSD: 50}, false},
		"higher ceiling":   {Package{AutonomyCeiling: "autonomous"}, true},
		"higher cap":       {Package{SpendCapUSD: 80}, true},
		"empty inherits":   {Package{}, false}, // no value of its own: the chain gives it its superior's
		"free superior":    {Package{AutonomyCeiling: "autonomous", SpendCapUSD: 999}, true},
		"only cap is over": {Package{AutonomyCeiling: "suggest", SpendCapUSD: 51}, true},
	} {
		got := !Exceeds(sup, c.sub, bounds).Empty()
		if got != c.want {
			t.Errorf("%s: exceeds = %v, want %v", name, got, c.want)
		}
	}
	// a superior without limits never makes a subordinate exceed
	if !Exceeds(Package{}, Package{AutonomyCeiling: "autonomous", SpendCapUSD: 1000}, bounds).Empty() {
		t.Error("a superior without limits does not limit")
	}
	ex := Exceeds(sup, Package{AutonomyCeiling: "autonomous", SpendCapUSD: 80}, bounds)
	if ex.AutonomyCeiling != "autonomous" || ex.SpendCapUSD != 80 {
		t.Errorf("excess says what is over: %+v", ex)
	}
	got, _, _ := Clamp(sup, Package{AutonomyCeiling: "autonomous", SpendCapUSD: 80, Skills: []string{}}, bounds)
	if got.AutonomyCeiling != "rules" || got.SpendCapUSD != 50 {
		t.Errorf("clamp = %+v", got)
	}
	got, _, _ = Clamp(sup, Package{AutonomyCeiling: "suggest", SpendCapUSD: 10}, bounds)
	if got.AutonomyCeiling != "suggest" || got.SpendCapUSD != 10 {
		t.Errorf("clamp keeps what is already lower: %+v", got)
	}
}

func TestSubordinateLimitsFollowTheManager(t *testing.T) {
	e := newEnv(t)
	boss := manager()
	boss.AutonomyCeiling, boss.SpendCapUSD = ptr("rules"), ptr(100.0)
	b, err := e.svc.Create(e.ctx, owner, "d-acct", boss)
	if err != nil {
		t.Fatal(err)
	}
	if b.AutonomyCeiling != "rules" || b.SpendCapUSD != 100 {
		t.Fatalf("created = %+v", b)
	}
	// an assistant above its manager is refused, saying what exceeds
	_, err = e.svc.Create(e.ctx, owner, "d-acct", Input{Name: "Asistente", ReportsTo: b.ID, AutonomyCeiling: ptr("autonomous"), SpendCapUSD: ptr(500.0)})
	var pe *Error
	if !errors.As(err, &pe) || pe.Code != "exceeds_superior" {
		t.Fatalf("above the manager: %v", err)
	}
	if ex, _ := pe.Details.(Excess); ex.AutonomyCeiling != "autonomous" || ex.SpendCapUSD != 500 {
		t.Fatalf("details = %+v", pe.Details)
	}
	asst, err := e.svc.Create(e.ctx, owner, "d-acct", Input{Name: "Asistente", ReportsTo: b.ID, Library: boss.Library, AutonomyCeiling: ptr("approve_each"), SpendCapUSD: ptr(30.0)})
	if err != nil {
		t.Fatal(err)
	}
	free, err := e.svc.Create(e.ctx, owner, "d-acct", Input{Name: "Practicante", ReportsTo: b.ID, Library: boss.Library}) // no limit of its own
	if err != nil {
		t.Fatal(err)
	}
	// seated agents: the ceiling of the position or of a position above it reaches them (strictest wins)
	if err := e.svc.Assign(e.ctx, owner, "valeria", free.ID); err != nil {
		t.Fatal(err)
	}
	lim, err := e.svc.PositionLimits(e.ctx, org, "valeria")
	if err != nil || lim.AutonomyCeiling != "rules" || lim.SpendCapUSD != 100 {
		t.Fatalf("a position without limits inherits its manager's: %+v %v", lim, err)
	}
	if err := e.svc.Assign(e.ctx, owner, "valeria", asst.ID); err != nil {
		t.Fatal(err)
	}
	if lim, _ = e.svc.PositionLimits(e.ctx, org, "valeria"); lim.AutonomyCeiling != "approve_each" || lim.SpendCapUSD != 30 {
		t.Fatalf("own limits are stricter: %+v", lim)
	}
	if lim, err = e.svc.PositionLimits(e.ctx, org, "pedro"); err != nil || lim != (application.PositionLimits{}) {
		t.Fatalf("no position, no limits: %+v %v", lim, err)
	}
	// lowering the manager cuts the assistant (limits are part of what a subordinate never exceeds) and says so
	upd := Input{Name: boss.Name, Template: TemplateManager, Skills: boss.Skills, Library: boss.Library, AutonomyCeiling: ptr("approve_each"), SpendCapUSD: ptr(20.0)}
	_, imp, err := e.svc.Update(e.ctx, owner, "d-acct", b.ID, upd, true)
	if err != nil || len(imp.Changed) != 1 || imp.Changed[0].SpendTo != 20 || imp.Changed[0].SpendFrom != 30 || imp.Changed[0].CeilingTo != "" {
		t.Fatalf("preview of the cut: %+v %v", imp, err)
	}
	if _, _, err := e.svc.Update(e.ctx, owner, "d-acct", b.ID, upd, false); err != nil {
		t.Fatal(err)
	}
	if lim, _ = e.svc.PositionLimits(e.ctx, org, "valeria"); lim.SpendCapUSD != 20 {
		t.Fatalf("after the cut: %+v", lim)
	}
	// omitting the new fields keeps them (an old client does not wipe the limits)
	got, _, err := e.svc.Update(e.ctx, owner, "d-acct", b.ID, Input{Name: boss.Name, Template: TemplateManager, Skills: boss.Skills, Library: boss.Library}, false)
	if err != nil || got.SpendCapUSD != 20 || got.AutonomyCeiling != "approve_each" {
		t.Fatalf("omitted fields keep what there is: %+v %v", got, err)
	}
}

func TestValidationOfTheNewFields(t *testing.T) {
	e := newEnv(t)
	for code, in := range map[string]Input{
		"capacity_invalid":            {Name: "A", Capacity: ptr(-1)},
		"specialty_invalid":           {Name: "B", SuggestedSpecialty: ptr("brujo")},
		"ceiling_invalid":             {Name: "C", AutonomyCeiling: ptr("todo")},
		"spend_cap_invalid":           {Name: "D", SpendCapUSD: ptr(-5.0)},
		"default_level_invalid":       {Name: "E", DefaultLevel: ptr("loco")},
		"tone_invalid":                {Name: "F", DefaultTone: ptr("klingon")},
		"default_level_above_ceiling": {Name: "G", AutonomyCeiling: ptr("approve_each"), DefaultLevel: ptr("rules")},
	} {
		if _, err := e.svc.Create(e.ctx, owner, "d-acct", in); CodeOf(err) != code {
			t.Errorf("%s: %v", code, err)
		}
	}
	p, err := e.svc.Create(e.ctx, owner, "d-acct", Input{Name: "Ok", Capacity: ptr(2), SuggestedSpecialty: ptr("accounting"), DefaultLevel: ptr("approve_each"), DefaultTone: ptr("MX")})
	if err != nil || p.Capacity != 2 || p.SuggestedSpecialty != "accounting" || p.DefaultTone != "mx" {
		t.Fatalf("valid = %+v %v", p, err)
	}
}

func TestLeaderOnlyLowersWhatTheDirectionSet(t *testing.T) {
	e := newEnv(t)
	p, err := e.svc.Create(e.ctx, owner, "d-acct", Input{Name: "Gerente", AutonomyCeiling: ptr("rules"), SpendCapUSD: ptr(100.0)})
	if err != nil {
		t.Fatal(err)
	}
	same := func(in Input) Input { in.Name = "Gerente"; return in }
	for name, in := range map[string]Input{
		"raise the ceiling": same(Input{AutonomyCeiling: ptr("autonomous")}),
		"remove the ceiling": same(Input{AutonomyCeiling: ptr("")}),
		"raise the cap":      same(Input{SpendCapUSD: ptr(200.0)}),
		"remove the cap":     same(Input{SpendCapUSD: ptr(0.0)}),
	} {
		if _, _, err := e.svc.Update(e.ctx, lead, "d-acct", p.ID, in, false); CodeOf(err) != "limits_only_down" || !errors.Is(err, domain.ErrForbidden) {
			t.Errorf("leader, %s: %v", name, err)
		}
	}
	if got, _, err := e.svc.Update(e.ctx, lead, "d-acct", p.ID, same(Input{AutonomyCeiling: ptr("suggest"), SpendCapUSD: ptr(40.0)}), false); err != nil || got.SpendCapUSD != 40 {
		t.Fatalf("leader lowers: %+v %v", got, err)
	}
	if got, _, err := e.svc.Update(e.ctx, owner, "d-acct", p.ID, same(Input{AutonomyCeiling: ptr("autonomous"), SpendCapUSD: ptr(0.0)}), false); err != nil || got.SpendCapUSD != 0 || got.AutonomyCeiling != "autonomous" {
		t.Fatalf("the direction loosens: %+v %v", got, err)
	}
	// a leader may set a limit where there was none
	q, _ := e.svc.Create(e.ctx, owner, "d-acct", Input{Name: "Libre"})
	if got, _, err := e.svc.Update(e.ctx, lead, "d-acct", q.ID, Input{Name: "Libre", SpendCapUSD: ptr(10.0)}, false); err != nil || got.SpendCapUSD != 10 {
		t.Fatalf("leader sets a first limit: %+v %v", got, err)
	}
}

func TestFullPositionRefusesNewHolders(t *testing.T) {
	e := newEnv(t)
	p, err := e.svc.Create(e.ctx, owner, "d-acct", Input{Name: "Jefe", Capacity: ptr(1)})
	if err != nil {
		t.Fatal(err)
	}
	if _, err := e.svc.Check(e.ctx, owner, "d-acct", p.ID); err != nil {
		t.Fatalf("a free place: %v", err)
	}
	if err := e.svc.Assign(e.ctx, owner, "valeria", p.ID); err != nil {
		t.Fatal(err)
	}
	// the same agent again is not a second holder
	if err := e.svc.Assign(e.ctx, owner, "valeria", p.ID); err != nil {
		t.Fatalf("already holds it: %v", err)
	}
	if _, err := e.svc.Check(e.ctx, owner, "d-acct", p.ID); CodeOf(err) != "position_full" || !errors.Is(err, domain.ErrConflict) {
		t.Fatalf("hiring into a full position: %v", err)
	}
	if _, err := e.svc.Peek(e.ctx, owner, "d-acct", p.ID); err != nil {
		t.Fatalf("looking at a full position is allowed: %v", err)
	}
	for _, f := range []func() error{
		func() error { return e.svc.Assign(e.ctx, owner, "pedro", p.ID) },
		func() error { return e.svc.AssignNew(e.ctx, owner, "pedro", p.ID) },
	} {
		if err := f(); CodeOf(err) != "position_full" {
			t.Fatalf("seating a second agent: %v", err)
		}
	}
	if _, held, _ := e.svc.PositionOf(e.ctx, org, "pedro"); held {
		t.Fatal("the refused agent holds nothing")
	}
	// capacity cannot go below the holders; with room it can grow and a second agent sits
	if _, _, err := e.svc.Update(e.ctx, owner, "d-acct", p.ID, Input{Name: "Jefe", Capacity: ptr(0)}, false); err != nil {
		t.Fatalf("unlimited: %v", err)
	}
	if err := e.svc.Assign(e.ctx, owner, "pedro", p.ID); err != nil {
		t.Fatalf("unlimited again: %v", err)
	}
	if _, _, err := e.svc.Update(e.ctx, owner, "d-acct", p.ID, Input{Name: "Jefe", Capacity: ptr(1)}, false); CodeOf(err) != "capacity_below_occupants" {
		t.Fatalf("below the holders: %v", err)
	}
	// holders of a deleted position do not fit in a full destination
	dest, _ := e.svc.Create(e.ctx, owner, "d-acct", Input{Name: "Destino", Capacity: ptr(1)})
	if _, err := e.svc.Delete(e.ctx, owner, "d-acct", p.ID, DeleteOptions{MoveTo: dest.ID}); CodeOf(err) != "position_full" {
		t.Fatalf("two holders into one place: %v", err)
	}
	if _, err := e.svc.Delete(e.ctx, owner, "d-acct", p.ID, DeleteOptions{MoveTo: MoveNone}); err != nil {
		t.Fatalf("to nobody: %v", err)
	}
}

func TestSeatingStartsWithTheDefaultsAndStaysUnderTheCeiling(t *testing.T) {
	e := newEnv(t)
	ops := newOps()
	e.svc.SetAgentOps(ops)
	p, err := e.svc.Create(e.ctx, owner, "d-acct", Input{Name: "Analista", AutonomyCeiling: ptr("rules"), DefaultLevel: ptr("rules"), DefaultTone: ptr("co")})
	if err != nil {
		t.Fatal(err)
	}
	// hired into it: level and tone of the position
	if err := e.svc.AssignNew(e.ctx, owner, "valeria", p.ID); err != nil {
		t.Fatal(err)
	}
	if ops.agents["valeria"].Autonomy != "rules" || ops.tones["valeria"] != "co" {
		t.Fatalf("new holder: %+v %v", ops.agents["valeria"], ops.tones)
	}
	if !e.audit.has("position.level_applied") {
		t.Error("the level change is audited")
	}
	// moving an existing agent never raises it, but a ceiling lowers it: pedro (autonomous) is brought down to the ceiling
	low, _ := e.svc.Create(e.ctx, owner, "d-acct", Input{Name: "Bajo", AutonomyCeiling: ptr("approve_each"), DefaultLevel: ptr("approve_each")})
	ops.agents["valeria"] = domain.Agent{ID: "valeria", Role: "accounting", Autonomy: "suggest"}
	if err := e.svc.Assign(e.ctx, owner, "valeria", low.ID); err != nil {
		t.Fatal(err)
	}
	if got := ops.agents["valeria"].Autonomy; got != "suggest" {
		t.Fatalf("an agent that is moved keeps its lower level: %s", got)
	}
	if err := e.svc.Assign(e.ctx, owner, "pedro", low.ID); err != nil {
		t.Fatal(err)
	}
	if got := ops.agents["pedro"].Autonomy; got != "approve_each" {
		t.Fatalf("above the ceiling of the position: %s", got)
	}
	// lowering the ceiling of a position lowers the agents already sitting there
	if _, _, err := e.svc.Update(e.ctx, owner, "d-acct", low.ID, Input{Name: "Bajo", AutonomyCeiling: ptr("suggest"), DefaultLevel: ptr("suggest")}, false); err != nil {
		t.Fatal(err)
	}
	if got := ops.agents["pedro"].Autonomy; got != "suggest" {
		t.Fatalf("after lowering the ceiling: %s", got)
	}
	// a start above the specialty's ceiling is held at it (accounting: rules)
	hi, _ := e.svc.Create(e.ctx, owner, "d-acct", Input{Name: "Alto", AutonomyCeiling: ptr("autonomous"), DefaultLevel: ptr("autonomous")})
	ops.agents["valeria"] = domain.Agent{ID: "valeria", Role: "accounting", Autonomy: "approve_each"}
	if err := e.svc.AssignNew(e.ctx, owner, "valeria", hi.ID); err != nil {
		t.Fatal(err)
	}
	if got := ops.agents["valeria"].Autonomy; got != "rules" {
		t.Fatalf("the specialty's ceiling holds the start: %s", got)
	}
}
