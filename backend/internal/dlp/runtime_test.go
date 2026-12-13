package dlp

import (
	"context"
	"errors"
	"reflect"
	"testing"

	"aiworkforce/backend/internal/offices"
)

// What goes to the model carries the rules of the request's department and the ones above it, never another branch's.
func TestRuntimeRulesFollowTheTreeAndNeverCrossBranches(t *testing.T) {
	ctx := context.Background()
	svc := &Service{Store: NewMemStore(), Offices: treeOffices(t)}
	mk := func(target, dir, action string, kws []string, dets ...string) {
		if _, err := svc.Create(ctx, "org", "u1", Input{Scope: ScopeOffice, TargetID: target, Direction: dir, Detectors: dets, Keywords: kws, Action: action}); err != nil {
			t.Fatal(err)
		}
	}
	mk("fin", DirBoth, ActionMask, nil, DetEmail)
	mk("ap", DirOut, ActionBlock, nil, DetEmail)                             // stricter, only for the sub-department
	mk("ap", DirIn, ActionMask, []string{"Proyecto Fénix"}, DetKeywords)     // reserved words
	mk("ventas", DirBoth, ActionBlock, []string{"cartera vip"}, DetKeywords) // another branch
	mk(offices.GeneralID, DirBoth, ActionMask, nil, DetCard, DetSecret)

	ap, ok := svc.RuntimeRulesFor(ctx, "org", "ap")
	if !ok {
		t.Fatal("rules not read")
	}
	dets := ap["detectors"].(map[string]string)
	if dets[DetEmail] != ActionBlock || dets[DetCard] != ActionMask {
		t.Fatalf("ap detectors: %v", dets)
	}
	if _, has := dets[DetSecret]; has {
		t.Fatalf("credentials are the runtime's own business: %v", dets)
	}
	if kws := ap["keywords"].([]string); !reflect.DeepEqual(kws, []string{NormalizeKeyword("Proyecto Fénix")}) {
		t.Fatalf("ap keywords: %v", kws)
	}
	fin, _ := svc.RuntimeRulesFor(ctx, "org", "fin") // the department above does not get the sub-department's rules
	if fin["detectors"].(map[string]string)[DetEmail] != ActionMask || fin["keywords"] != nil {
		t.Fatalf("fin: %v", fin)
	}
	ven, _ := svc.RuntimeRulesFor(ctx, "org", "ventas") // another branch: its own words, none of Finanzas'
	if ven["detectors"].(map[string]string)[DetEmail] != "" || ven["keyword_action"] != ActionBlock {
		t.Fatalf("ventas: %v", ven)
	}
	for _, k := range ven["keywords"].([]string) {
		if k == NormalizeKeyword("Proyecto Fénix") {
			t.Fatal("a keyword of another branch leaked")
		}
	}
	if gen, _ := svc.RuntimeRulesFor(ctx, "org", ""); gen["keywords"] != nil || gen["detectors"].(map[string]string)[DetCard] != ActionMask {
		t.Fatalf("general: %v", gen)
	}
}

type failStore struct{ MemStore }

func (*failStore) ListRules(context.Context, string) ([]Rule, error) { return nil, errors.New("db down") }

func TestRuntimeRulesNothingAndUnreadable(t *testing.T) {
	ctx := context.Background()
	svc := &Service{Store: NewMemStore(), Offices: treeOffices(t)}
	if r, ok := svc.RuntimeRulesFor(ctx, "org", "ap"); !ok || r != nil {
		t.Fatalf("no rules: %v %v", r, ok)
	}
	if _, err := svc.Create(ctx, "org", "u1", Input{Scope: ScopeOffice, TargetID: offices.GeneralID, Direction: DirBoth, Detectors: []string{DetCard}, Action: ActionBlock}); err != nil {
		t.Fatal(err)
	}
	// an office the model does not know still gets the company-wide rules (never none)
	if r, ok := svc.RuntimeRulesFor(ctx, "org", "no-such-office"); !ok || r["detectors"].(map[string]string)[DetCard] != ActionBlock {
		t.Fatalf("unknown office: %v %v", r, ok)
	}
	failing := &Service{Store: &failStore{*NewMemStore()}, Offices: treeOffices(t)}
	if _, ok := failing.RuntimeRulesFor(ctx, "org", "ap"); ok {
		t.Fatal("unreadable rules must fail closed")
	}
	var nilSvc *Service
	if r, ok := nilSvc.RuntimeRulesFor(ctx, "org", "ap"); !ok || r != nil {
		t.Fatal("no service = nothing to apply")
	}
}
