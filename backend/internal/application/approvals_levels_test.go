package application_test

import (
	"context"
	"errors"
	"slices"
	"testing"

	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/infrastructure/memory"
)

// levelPolicy decides each level of a chain by the approver of THAT level (what offices.ApprovalPolicy does with
// domain.Approval.Current): the leader level (ana, carla), the budget owner level (bruno, carla) and the direction
// (dora). luis stands in for ana while she is away.
type levelPolicy struct{}

var levelPeople = map[string][]string{"dept_lead": {"ana", "carla"}, "budget_owner": {"bruno", "carla"}, "direction": {"dora"}}

func (levelPolicy) Sees(context.Context, string, string, domain.Approval) bool { return true }
func (levelPolicy) CanDecide(_ context.Context, _, user string, a domain.Approval) (bool, error) {
	c := a.Current()
	if c.ApproverKind == "dept_lead" && user == "luis" {
		return true, nil // the substitute of ana
	}
	return slices.Contains(levelPeople[c.ApproverKind], user), nil
}
func (levelPolicy) Approvers(_ context.Context, _ string, a domain.Approval) []string {
	return levelPeople[a.Current().ApproverKind]
}
func (levelPolicy) OnBehalfOf(_ context.Context, _, user string, a domain.Approval) (string, []domain.OnBehalf) {
	if user == "luis" && a.Current().ApproverKind == "dept_lead" {
		return "Luis", []domain.OnBehalf{{ID: "ana", Name: "Ana"}}
	}
	return "", nil
}

func levelApproval(t *testing.T, st *memory.Store, task string) (func(string) (domain.Approval, error), domain.Approval) {
	t.Helper()
	appr, ctx := newDecideIf(t, st)
	appr.SetPolicy(levelPolicy{})
	ap, _, err := appr.Request(ctx, domain.Approval{TaskID: task, AgentID: "compras", Action: "pay", Risk: "high", Title: "pago", RequiredApprovals: 3, RequestedBy: "marta", NoSelfApproval: true,
		ApproverKind: "dept_lead", Chain: []domain.ApprovalLevel{{Kind: "dept_lead"}, {Kind: "budget_owner"}, {Kind: "direction"}}})
	if err != nil {
		t.Fatal(err)
	}
	return func(user string) (domain.Approval, error) { return appr.Decide(asUser(user), ap.ID, "approve", "") }, ap
}

// Each level is decided by somebody who matches THAT level, in order.
func TestEveryLevelNeedsAnApproverOfThatLevel(t *testing.T) {
	decide, _ := levelApproval(t, memory.New(), "t1")
	// order: the direction cannot jump ahead of the first level, nor the budget owner
	for _, early := range []string{"dora", "bruno"} {
		if _, err := decide(early); !errors.Is(err, domain.ErrForbidden) {
			t.Fatalf("%s before level 1 = %v, want forbidden", early, err)
		}
	}
	ap, err := decide("ana")
	if err != nil || len(ap.Decisions) != 1 || ap.Decisions[0].Level != 1 {
		t.Fatalf("level 1 by the leader: %+v %v", ap, err)
	}
	// wrong person at level 2: only a leader (level 1) is not a budget owner; neither is the direction yet
	for _, wrong := range []string{"dora", "luis"} {
		if _, err := decide(wrong); !errors.Is(err, domain.ErrForbidden) {
			t.Fatalf("%s at level 2 = %v, want forbidden", wrong, err)
		}
	}
	if ap, err = decide("bruno"); err != nil || len(ap.Decisions) != 2 || ap.Decisions[1].Level != 2 {
		t.Fatalf("level 2 by the budget owner: %+v %v", ap, err)
	}
	// level 3 is the direction's: the budget owner cannot decide it again
	if _, err := decide("bruno"); err == nil {
		t.Fatal("a person cannot satisfy level 3 after level 2")
	}
	done, err := decide("dora")
	if err != nil || done.Status != domain.ApprovalApproved || len(done.Decisions) != 3 {
		t.Fatalf("level 3 by the direction: %+v %v", done, err)
	}
}

// The same person never satisfies two levels, even when they qualify for both.
func TestOnePersonCannotSatisfyTwoLevels(t *testing.T) {
	decide, _ := levelApproval(t, memory.New(), "t2")
	if _, err := decide("carla"); err != nil { // carla is a leader AND a budget owner
		t.Fatal(err)
	}
	if _, err := decide("carla"); !errors.Is(err, domain.ErrConflict) {
		t.Fatalf("carla at level 2 after level 1 = %v, want conflict", err)
	}
	if _, err := decide("bruno"); err != nil {
		t.Fatalf("another budget owner decides level 2: %v", err)
	}
}

// A substitute satisfies the level of the person they stand in for, and that person cannot then give the next one.
func TestASubstituteSatisfiesTheLevelOfWhoIsAway(t *testing.T) {
	decide, _ := levelApproval(t, memory.New(), "t3")
	ap, err := decide("luis")
	if err != nil || len(ap.Decisions) != 1 || ap.Decisions[0].Level != 1 || len(ap.Decisions[0].OnBehalfOf) != 1 {
		t.Fatalf("the substitute of ana decides level 1: %+v %v", ap, err)
	}
	// luis qualifies only for the leader level: he cannot also decide level 2
	if _, err := decide("luis"); err == nil {
		t.Fatal("the substitute cannot satisfy two levels")
	}
	if _, err := decide("ana"); !errors.Is(err, domain.ErrForbidden) && !errors.Is(err, domain.ErrConflict) {
		t.Fatalf("ana at level 2 = %v", err)
	}
}
