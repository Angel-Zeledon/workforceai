package policy

import (
	"math/rand"
	"testing"
)

func fl(v float64) *float64 { return &v }

func subj(kind string, dept ...string) AccessSubject {
	return AccessSubject{Requester: Requester{ID: "u1", Roles: []string{"member"}, Kind: kind, DeptPath: dept, AgentDeptPath: dept},
		Agent: "a1", Tool: "erp", Action: "delete_invoice"}
}

func TestClassOf(t *testing.T) {
	for a, want := range map[string]CapClass{"read_file": ClassRead, "list_users": ClassRead, "draft_email": ClassDraft,
		"send_email": ClassWrite, "delete_invoice": ClassDestructive, "cancel": ClassDestructive, "frobnicate": ClassWrite} {
		if got := ClassOf(a); got != want {
			t.Errorf("%s: %s want %s", a, got, want)
		}
	}
}

func TestAccessNoRulesIsFree(t *testing.T) {
	if r := (Governance{}).EvalAccess(subj("contractor"), true); r.Effect != EffectAllow || len(r.Evals) != 0 {
		t.Fatalf("%+v", r)
	}
}

// A contractor allowed by an older broad rule (known domain, amount tier) is still denied by the access rule.
func TestAccessDenyOverridesBroadLegacyRules(t *testing.T) {
	g := Governance{KnownDomains: []string{"acme.com"}, NewRecipient: true,
		AccessRules: []AccessRule{
			{ID: "z-broad", Effect: EffectRequireApproval, Tool: "erp"},
			{ID: "a-contractor", Effect: EffectDeny, When: AccessWhen{Kinds: []string{"contractor"}, Classes: []CapClass{ClassDestructive}}},
		}}
	if err := g.Validate(); err != nil {
		t.Fatal(err)
	}
	r := g.EvalAccess(subj("contractor"), false)
	if !r.Denied() || r.RuleID != "access:a-contractor" || len(r.Matched) != 2 {
		t.Fatalf("%+v", r)
	}
	if e := g.EvalAccess(subj("employee"), false); !e.NeedsApproval() || e.RuleID != "access:z-broad" {
		t.Fatalf("employee: %+v", e)
	}
}

// The order of the list never changes the verdict nor the rule reported.
func TestAccessOrderIndependent(t *testing.T) {
	rules := []AccessRule{
		{ID: "r1", Effect: EffectRequireApproval, Tool: "erp"},
		{ID: "r2", Effect: EffectDeny, Tool: "erp"},
		{ID: "r3", Effect: EffectDeny, Tool: "erp"},
		{ID: "r4", Effect: EffectRequireApproval, Tool: "erp"},
	}
	for i := 0; i < 50; i++ {
		rand.Shuffle(len(rules), func(a, b int) { rules[a], rules[b] = rules[b], rules[a] })
		r := Governance{AccessRules: rules}.EvalAccess(subj(""), false)
		if !r.Denied() || r.RuleID != "access:r2" {
			t.Fatalf("shuffle %d: %+v", i, r)
		}
	}
}

func TestAccessBranchSemantics(t *testing.T) {
	g := Governance{AccessRules: []AccessRule{{ID: "fin", Effect: EffectDeny, When: AccessWhen{Departments: []string{"finanzas"}, Branch: true}}}}
	// requester in Finanzas > Cuentas por pagar > Proveedores: inside the branch
	if r := g.EvalAccess(subj("", "empresa", "finanzas", "cxp", "prov"), false); !r.Denied() {
		t.Fatalf("branch: %+v", r)
	}
	// parent of the listed department is NOT in the branch
	if r := g.EvalAccess(subj("", "empresa"), false); r.Denied() {
		t.Fatal("the parent must not match")
	}
	// sibling
	if r := g.EvalAccess(subj("", "empresa", "ventas"), false); r.Denied() {
		t.Fatal("sibling must not match")
	}
	// without branch only the department itself
	g.AccessRules[0].When.Branch = false
	if r := g.EvalAccess(subj("", "empresa", "finanzas", "cxp"), false); r.Denied() {
		t.Fatal("no branch: a child must not match")
	}
	if r := g.EvalAccess(subj("", "empresa", "finanzas"), false); !r.Denied() {
		t.Fatal("no branch: the department itself matches")
	}
}

func TestAccessResourceAttributes(t *testing.T) {
	g := Governance{AccessRules: []AccessRule{
		{ID: "ext-mail", Effect: EffectRequireApproval, When: AccessWhen{Classes: []CapClass{ClassWrite}, RecipientNotIn: []string{"acme.com"}}},
		{ID: "pii", Effect: EffectDeny, When: AccessWhen{Labels: []string{"PII"}, Kinds: []string{"contractor"}}},
		{ID: "big", Effect: EffectRequireApproval, When: AccessWhen{Connectors: []string{"erp*"}, AmountAbove: fl(1000)}},
	}}
	s := AccessSubject{Requester: Requester{ID: "u"}, Agent: "a", Tool: "mail", Action: "send_email", Args: map[string]any{"to": "x@evil.com"}}
	if r := g.EvalAccess(s, false); !r.NeedsApproval() || r.RuleID != "access:ext-mail" {
		t.Fatalf("external: %+v", r)
	}
	s.Args = map[string]any{"to": "x@acme.com"}
	if r := g.EvalAccess(s, false); r.Effect != EffectAllow {
		t.Fatalf("internal: %+v", r)
	}
	s.Args = map[string]any{"to": "x@acme.com", "labels": []any{"pii"}}
	s.Requester.Kind = "contractor"
	if r := g.EvalAccess(s, false); !r.Denied() {
		t.Fatalf("pii: %+v", r)
	}
	s = AccessSubject{Requester: Requester{ID: "u"}, Agent: "a", Tool: "erp_x", Action: "update_po", Args: map[string]any{"amount": 5000}}
	if r := g.EvalAccess(s, false); !r.NeedsApproval() || r.RuleID != "access:big" {
		t.Fatalf("amount: %+v", r)
	}
	s.Args = map[string]any{"amount": "garbage"} // unreadable amounts count as above
	if r := g.EvalAccess(s, false); !r.NeedsApproval() {
		t.Fatalf("garbage amount: %+v", r)
	}
}

func TestAccessRequesterUnknownAndAnonymous(t *testing.T) {
	g := Governance{AccessRules: []AccessRule{{ID: "c", Effect: EffectDeny, When: AccessWhen{Kinds: []string{"contractor"}}}}}
	s := subj("")
	s.Requester = Requester{Anonymous: true}
	if r := g.EvalAccess(s, false); r.Denied() {
		t.Fatal("a schedule has no person to restrict")
	}
	s.Requester = Requester{ID: "u", Unreadable: true}
	if r := g.EvalAccess(s, false); !r.Denied() {
		t.Fatal("an unreadable person fails towards supervision")
	}
}

func TestAccessValidation(t *testing.T) {
	bad := []AccessRule{
		{ID: "", Effect: EffectDeny, Tool: "x"},
		{ID: "a", Effect: EffectAllow, Tool: "x"},
		{ID: "b", Effect: EffectDeny}, // matches every call
		{ID: "c", Effect: EffectDeny, When: AccessWhen{Kinds: []string{"alien"}}},
		{ID: "d", Effect: EffectDeny, When: AccessWhen{Classes: []CapClass{"NUKE"}}},
		{ID: "e", Effect: EffectDeny, When: AccessWhen{Branch: true}},
	}
	for _, r := range bad {
		if err := (Governance{AccessRules: []AccessRule{r}}).Validate(); err == nil {
			t.Errorf("%q must be rejected", r.ID)
		}
	}
	if err := (Governance{AccessRules: []AccessRule{{ID: "a", Effect: EffectDeny, Tool: "x"}, {ID: "a", Effect: EffectDeny, Tool: "y"}}}).Validate(); err == nil {
		t.Error("duplicate ids")
	}
}

func TestAccessExplain(t *testing.T) {
	g := Governance{AccessRules: []AccessRule{{ID: "c", Effect: EffectDeny, When: AccessWhen{Kinds: []string{"contractor"}}},
		{ID: "d", Effect: EffectDeny, Tool: "other"}}}
	r := g.EvalAccess(subj("employee"), true)
	if len(r.Evals) != 2 || r.Evals[0].Matched || r.Evals[0].Why == nil {
		t.Fatalf("%+v", r.Evals)
	}
}

func TestGovernanceZeroWithAccessRules(t *testing.T) {
	if (Governance{AccessRules: []AccessRule{{ID: "a"}}}).IsZero() {
		t.Fatal("access rules count as configured")
	}
}

func BenchmarkAccessNoRules(b *testing.B) {
	g, s := Governance{}, subj("")
	for i := 0; i < b.N; i++ {
		g.EvalAccess(s, false)
	}
}
