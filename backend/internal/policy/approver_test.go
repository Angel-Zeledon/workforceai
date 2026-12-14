package policy

import (
	"testing"
	"time"
)

func TestMatrixRoutesByAmountToBusinessApprovers(t *testing.T) {
	g := Governance{AmountTiers: []AmountTier{
		{AmountAbove: 1000, Approver: Approver{Kind: ApproverBudgetOwner}},
		{AmountAbove: 10000, Approver: Approver{Kind: ApproverParentLead}, DeadlineHours: 8},
		{AmountAbove: 50000, Approver: Approver{Kind: ApproverDirection}},
	}}
	if err := g.Validate(); err != nil {
		t.Fatal(err)
	}
	cases := []struct {
		amount   any
		want     ApproverKind
		deadline int
	}{
		{500, "", DefaultDeadlineHours}, {2000, ApproverBudgetOwner, DefaultDeadlineHours},
		{20000, ApproverParentLead, 8}, {60000, ApproverDirection, DefaultDeadlineHours},
	}
	for _, c := range cases {
		req := g.RequirementsFor("finance", "pay", map[string]any{"amount": c.amount}, "low")
		if req.Approver.Kind != c.want || req.DeadlineHours != c.deadline {
			t.Errorf("amount %v: approver %q deadline %d, want %q %d", c.amount, req.Approver.Kind, req.DeadlineHours, c.want, c.deadline)
		}
		if req.RequiredRole != "" {
			t.Errorf("a business approver needs no platform role, got %q", req.RequiredRole)
		}
	}
}

func TestMatrixAcceptsPersonAndPositionOnlyWithAReference(t *testing.T) {
	bad := Governance{AmountTiers: []AmountTier{{AmountAbove: 1, Approver: Approver{Kind: ApproverPerson}}}}
	if bad.Validate() == nil {
		t.Fatal("a person approver needs who")
	}
	ok := Governance{AmountTiers: []AmountTier{{AmountAbove: 1, Approver: Approver{Kind: ApproverPosition, Ref: "pos-1"}}}}
	if err := ok.Validate(); err != nil {
		t.Fatal(err)
	}
	if (Governance{AmountTiers: []AmountTier{{AmountAbove: 1}}}).Validate() == nil {
		t.Fatal("a tier without an approver is refused")
	}
	if (Governance{AmountTiers: []AmountTier{{AmountAbove: 1, Approver: Approver{Kind: "boss"}}}}).Validate() == nil {
		t.Fatal("an unknown approver is refused")
	}
}

// An old rule with admin or owner still means the same: the direction, with that minimum platform role.
func TestLegacyRoleTiersBecomeTheDirection(t *testing.T) {
	g := Governance{AmountTiers: []AmountTier{{AmountAbove: 10000, Role: "admin"}, {AmountAbove: 100000, Role: "owner"}}}
	if err := g.Validate(); err != nil {
		t.Fatal(err)
	}
	req := g.RequirementsFor("finance", "pay", map[string]any{"amount": 200000}, "low")
	if req.Approver.Kind != ApproverDirection || req.RequiredRole != "owner" || req.TierRule != "org.amount_tier:owner>100000" {
		t.Fatalf("legacy owner tier = %+v", req)
	}
	req = g.RequirementsFor("finance", "pay", map[string]any{"amount": 20000}, "low")
	if req.Approver.Kind != ApproverDirection || req.RequiredRole != "admin" {
		t.Fatalf("legacy admin tier = %+v", req)
	}
}

func TestAmountsCarryACurrency(t *testing.T) {
	g := Governance{Currency: "MXN", AmountTiers: []AmountTier{
		{AmountAbove: 100000, Approver: Approver{Kind: ApproverDeptLead}},                                   // the organization's currency: pesos
		{AmountAbove: 5000, Currency: "usd", Approver: Approver{Kind: ApproverDirection}, DeadlineHours: 4}, // dollars
	}}
	if err := g.Validate(); err != nil {
		t.Fatal(err)
	}
	// 150,000 pesos by default (no currency in the call): the peso tier
	req := g.RequirementsFor("finance", "pay", map[string]any{"amount": 150000}, "low")
	if req.Approver.Kind != ApproverDeptLead {
		t.Fatalf("pesos = %+v", req)
	}
	// 6,000 dollars: the dollar tier, the peso one is not compared with dollars
	req = g.RequirementsFor("finance", "pay", map[string]any{"amount": 6000, "currency": "USD"}, "low")
	if req.Approver.Kind != ApproverDirection || req.DeadlineHours != 4 {
		t.Fatalf("dollars = %+v", req)
	}
	if req = g.RequirementsFor("finance", "pay", map[string]any{"amount": 100, "currency": "usd"}, "low"); !req.Approver.IsZero() {
		t.Fatalf("100 dollars is below the dollar tier: %+v", req)
	}
	// a currency without any tier counts as above (the strictest applies)
	req = g.RequirementsFor("finance", "pay", map[string]any{"amount": 1, "currency": "EUR"}, "low")
	if req.Approver.Kind != ApproverDirection {
		t.Fatalf("euros with no tier = %+v", req)
	}
	if (Governance{Currency: "dollars"}).Validate() == nil {
		t.Fatal("a currency is a three-letter code")
	}
	if (Governance{}).OrgCurrency() != "USD" {
		t.Fatal("the default currency stays USD")
	}
}

func TestMatrixByTypeOfCommitment(t *testing.T) {
	g := Governance{
		AmountTiers: []AmountTier{{AmountAbove: 0, Commitment: CommitmentContract, Approver: Approver{Kind: ApproverParentLead}}},
		ActionRoles: []ActionRole{{Action: "email.send", Commitment: CommitmentExternalSend, Approver: Approver{Kind: ApproverDeptLead}}},
	}
	if err := g.Validate(); err != nil {
		t.Fatal(err)
	}
	req := g.RequirementsFor("email", "send", map[string]any{"to": "a@b.com", "subject": "Contrato de servicio", "amount": 10}, "low")
	if req.Approver.Kind != ApproverParentLead {
		t.Fatalf("a contract goes to the leader above: %+v", req)
	}
	req = g.RequirementsFor("email", "send", map[string]any{"to": "a@b.com", "subject": "Hola"}, "low")
	if req.Approver.Kind != ApproverDeptLead {
		t.Fatalf("an external send goes to the leader: %+v", req)
	}
	req = g.RequirementsFor("drive", "share", map[string]any{"name": "informe"}, "low")
	if !req.Approver.IsZero() {
		t.Fatalf("nothing matches: %+v", req)
	}
	if (Governance{AmountTiers: []AmountTier{{Commitment: "chocolate", Approver: Approver{Kind: ApproverDeptLead}}}}).Validate() == nil {
		t.Fatal("an unknown commitment is refused")
	}
}

// "The one who asks does not approve" is on for every organization unless the direction turns it off.
func TestSelfApprovalIsForbiddenByDefault(t *testing.T) {
	var none *Governance
	if !none.SelfApprovalForbidden() {
		t.Fatal("an organization without rules forbids self-approval")
	}
	g := Governance{}
	if req := g.RequirementsFor("x", "y", nil, "low"); !req.NoSelfApproval {
		t.Fatal("empty governance forbids self-approval")
	}
	g = Governance{ForbidSelfApproval: false, AmountTiers: []AmountTier{{AmountAbove: 1, Role: "admin"}}}
	if req := g.RequirementsFor("x", "y", map[string]any{"amount": 5}, "low"); !req.NoSelfApproval {
		t.Fatal("the default is on")
	}
	g.AllowSelfApproval = true
	if req := g.RequirementsFor("x", "y", map[string]any{"amount": 5}, "low"); req.NoSelfApproval {
		t.Fatal("the direction turned it off")
	}
	if (Governance{AllowSelfApproval: true}).IsZero() {
		t.Fatal("turning it off is a rule that must be stored")
	}
	// double approval never lets the requester approve
	g.DualApproval = &DualApproval{AmountAbove: 1}
	if req := g.RequirementsFor("x", "y", map[string]any{"amount": 5}, "low"); !req.NoSelfApproval {
		t.Fatal("double approval excludes the requester whatever the setting")
	}
}

func TestBusinessTime(t *testing.T) {
	fri := time.Date(2026, 12, 4, 12, 0, 0, 0, time.UTC)
	if got := AddBusiness(fri, 24*time.Hour); !got.Equal(time.Date(2026, 12, 7, 12, 0, 0, 0, time.UTC)) {
		t.Fatalf("24 business hours after Friday noon = %v", got)
	}
	if d := BusinessElapsed(fri, time.Date(2026, 12, 7, 12, 0, 0, 0, time.UTC)); d != 24*time.Hour {
		t.Fatalf("Friday noon to Monday noon = %v business hours", d)
	}
	if d := BusinessElapsed(time.Date(2026, 12, 5, 9, 0, 0, 0, time.UTC), time.Date(2026, 12, 6, 20, 0, 0, 0, time.UTC)); d != 0 {
		t.Fatalf("a weekend is no business time: %v", d)
	}
	created := time.Date(2026, 12, 7, 10, 0, 0, 0, time.UTC)
	for _, c := range []struct {
		now  time.Time
		want int
	}{
		{created.Add(23 * time.Hour), 0}, {created.Add(25 * time.Hour), 1}, {created.Add(49 * time.Hour), 2}, {created.Add(500 * time.Hour), 2},
	} {
		if got := EscalationLevel(created, c.now, 24*time.Hour, 2); got != c.want {
			t.Errorf("%v after: level %d, want %d", c.now.Sub(created), got, c.want)
		}
	}
}
