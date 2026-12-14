package offices

import (
	"context"
	"slices"
	"testing"

	"aiworkforce/backend/internal/domain"
)

func chained() domain.Approval {
	a := pending("budget_owner", "")
	a.RequiredApprovals = 3
	a.Chain = []domain.ApprovalLevel{{Kind: "budget_owner"}, {Kind: "position", Ref: "pos-1"}, {Kind: "direction"}}
	return a
}

// Each level of the chain is decided by who matches THAT level: the budget owner, then the holder of a position, then
// the direction. Somebody who only qualifies for another level is refused, and order is enforced because the next
// level is the one after the decisions already received.
func TestEachLevelOfTheChainIsDecidedByItsOwnApprover(t *testing.T) {
	ctx := context.Background()
	_, p, _ := doaFix(t)
	a := chained()
	can := func(user string) bool { ok, _ := p.CanDecide(ctx, org, user, a); return ok }

	// level 1: the budget owner only
	if !can("u-bruno") || can("u-pos") || can("u-owner") || can("u-fina") {
		t.Fatalf("level 1 is the budget owner's: bruno=%v paz=%v owner=%v fina=%v", can("u-bruno"), can("u-pos"), can("u-owner"), can("u-fina"))
	}
	a.Decisions = []domain.ApprovalDecision{{By: "u-bruno", Level: 1}}
	// level 2: the holder of the position, not the budget owner again, not the direction yet
	if !can("u-pos") || can("u-bruno") || can("u-owner") || can("u-fina") {
		t.Fatalf("level 2 is the position's: paz=%v bruno=%v owner=%v fina=%v", can("u-pos"), can("u-bruno"), can("u-owner"), can("u-fina"))
	}
	a.Decisions = append(a.Decisions, domain.ApprovalDecision{By: "u-pos", Level: 2})
	// level 3: the direction
	if !can("u-owner") || can("u-pos") || can("u-bruno") {
		t.Fatalf("level 3 is the direction's: owner=%v paz=%v bruno=%v", can("u-owner"), can("u-pos"), can("u-bruno"))
	}
}

// Whoever decides a later level sees the approval before their turn (they are in its chain).
func TestWhoDecidesALaterLevelSeesItBeforeTheirTurn(t *testing.T) {
	_, p, _ := doaFix(t)
	if !p.Sees(context.Background(), org, "u-pos", chained()) {
		t.Fatal("the holder of the position of level 2 sees the approval from the start")
	}
}

// A substitute stands in for the approver of THAT level only, while the absence lasts.
func TestSubstituteStandsInForTheirLevelOnly(t *testing.T) {
	ctx := context.Background()
	_, p, _ := doaFix(t)
	p.Substitutes = func(context.Context, string) (map[string]string, error) {
		return map[string]string{"u-bruno": "u-fina"}, nil
	}
	a := chained()
	if got := ids(t, p, a); !slices.Equal(got, []string{"u-bruno", "u-fina"}) {
		t.Fatalf("level 1 with the budget owner away: %v", got)
	}
	if by, of := p.OnBehalfOf(ctx, org, "u-fina", a); by == "" || len(of) != 1 || of[0].ID != "u-bruno" {
		t.Fatalf("fina decides level 1 on behalf of bruno: %q %+v", by, of)
	}
	a.Decisions = []domain.ApprovalDecision{{By: "u-fina", Level: 1}}
	// level 2 is the position's: the substitute of the budget owner does not stand in there, and bruno is not its holder
	if ok, _ := p.CanDecide(ctx, org, "u-bruno", a); ok {
		t.Fatal("the budget owner cannot decide level 2")
	}
	if got := ids(t, p, a); !slices.Equal(got, []string{"u-pos"}) {
		t.Fatalf("level 2: %v", got)
	}
}
