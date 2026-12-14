package application_test

import (
	"context"
	"errors"
	"slices"
	"testing"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/infrastructure/memory"
)

// behalfPolicy is an approver policy with a substitute: ana is away, luis decides for her; carla is a responsible too.
type behalfPolicy struct{ approvers []string }

func (p behalfPolicy) Sees(context.Context, string, string, domain.Approval) bool { return true }
func (p behalfPolicy) CanDecide(_ context.Context, _, user string, _ domain.Approval) (bool, error) {
	return slices.Contains(p.approvers, user), nil
}
func (p behalfPolicy) Approvers(context.Context, string, domain.Approval) []string {
	return p.approvers
}
func (p behalfPolicy) OnBehalfOf(_ context.Context, _, user string, _ domain.Approval) (string, []domain.OnBehalf) {
	if user == "luis" {
		return "Luis", []domain.OnBehalf{{ID: "ana", Name: "Ana"}}
	}
	return "", nil
}

func asUser(user string) context.Context {
	return application.WithActorRole(application.WithActor(application.WithOrg(context.Background(), application.DefaultConfig().OrgID), user), "member")
}

func auditOf(st *memory.Store, action string) []domain.AuditLog {
	var out []domain.AuditLog
	for _, a := range st.Audit() {
		if a.Action == action {
			out = append(out, a)
		}
	}
	return out
}

// A substitute's decision carries both names, in the decision, in the audit entry and in the event text.
func TestSubstituteDecisionIsAuditedWithBothNames(t *testing.T) {
	st := memory.New()
	appr, ctx := newDecideIf(t, st)
	appr.SetPolicy(behalfPolicy{approvers: []string{"ana", "luis", "carla"}})
	ap, _, err := appr.Request(ctx, domain.Approval{TaskID: "t1", AgentID: "legal", Action: "send", Risk: "low", Title: "contrato", RequiredApprovals: 1})
	if err != nil {
		t.Fatal(err)
	}
	if got := appr.OnBehalfOf(ctx, "luis", ap); len(got) != 1 || got[0].Name != "Ana" {
		t.Fatalf("OnBehalfOf for the listing = %+v", got)
	}
	if got := appr.OnBehalfOf(ctx, "carla", ap); len(got) != 0 {
		t.Fatalf("carla decides for herself: %+v", got)
	}
	done, err := appr.Decide(asUser("luis"), ap.ID, "approve", "ok")
	if err != nil || done.Status != domain.ApprovalApproved || len(done.Decisions) != 1 {
		t.Fatalf("decide = %+v %v", done, err)
	}
	d := done.Decisions[0]
	if d.By != "luis" || d.ByName != "Luis" || len(d.OnBehalfOf) != 1 || d.OnBehalfOf[0].ID != "ana" || d.OnBehalfOf[0].Name != "Ana" {
		t.Fatalf("decision = %+v", d)
	}
	entries := auditOf(st, "approval.approved")
	if len(entries) != 1 || entries[0].Actor != "luis" {
		t.Fatalf("audit = %+v", entries)
	}
	det := entries[0].Details.(map[string]any)
	if det["delegation"] != "decided by Luis on behalf of Ana" || det["decided_by_name"] != "Luis" {
		t.Fatalf("audit details = %v", det)
	}

	// someone deciding for themselves leaves no "on behalf of"
	ap2, _, _ := appr.Request(ctx, domain.Approval{TaskID: "t2", AgentID: "legal", Action: "send", Risk: "low", Title: "otro", RequiredApprovals: 1})
	done2, err := appr.Decide(asUser("carla"), ap2.ID, "approve", "")
	if err != nil || len(done2.Decisions[0].OnBehalfOf) != 0 {
		t.Fatalf("own decision = %+v %v", done2, err)
	}
	if _, ok := auditOf(st, "approval.approved")[1].Details.(map[string]any)["delegation"]; ok {
		t.Fatal("an own decision carries a substitute summary")
	}
}

// Dual approval still needs two DISTINCT humans: a substitute and the person they stand in for are one seat.
func TestDualApprovalWithASubstituteNeedsTwoDistinctSeats(t *testing.T) {
	st := memory.New()
	appr, ctx := newDecideIf(t, st)
	appr.SetPolicy(behalfPolicy{approvers: []string{"ana", "luis", "carla"}})
	req := func(task string) domain.Approval {
		ap, _, err := appr.Request(ctx, domain.Approval{TaskID: task, AgentID: "legal", Action: "pay", Risk: "high", Title: "pago", RequiredApprovals: 2, RequestedBy: "marta", NoSelfApproval: true})
		if err != nil {
			t.Fatal(err)
		}
		return ap
	}

	// luis for ana first: ana cannot give the second approval, and luis cannot repeat
	ap := req("t1")
	first, err := appr.Decide(asUser("luis"), ap.ID, "approve", "")
	if err != nil || first.Status != domain.ApprovalPending || len(first.Decisions) != 1 {
		t.Fatalf("first = %+v %v", first, err)
	}
	if _, err := appr.Decide(asUser("ana"), ap.ID, "approve", ""); !errors.Is(err, domain.ErrConflict) {
		t.Fatalf("ana after her substitute = %v, want conflict", err)
	}
	if _, err := appr.Decide(asUser("luis"), ap.ID, "approve", ""); !errors.Is(err, domain.ErrConflict) {
		t.Fatalf("luis twice = %v, want conflict", err)
	}
	done, err := appr.Decide(asUser("carla"), ap.ID, "approve", "")
	if err != nil || done.Status != domain.ApprovalApproved || len(done.Decisions) != 2 {
		t.Fatalf("second distinct human = %+v %v", done, err)
	}

	// ana first: her substitute cannot be the second vote
	ap = req("t2")
	if _, err := appr.Decide(asUser("ana"), ap.ID, "approve", ""); err != nil {
		t.Fatal(err)
	}
	if _, err := appr.Decide(asUser("luis"), ap.ID, "approve", ""); !errors.Is(err, domain.ErrConflict) {
		t.Fatalf("luis for ana after ana = %v, want conflict", err)
	}
	if done, err := appr.Decide(asUser("carla"), ap.ID, "approve", ""); err != nil || done.Status != domain.ApprovalApproved {
		t.Fatalf("carla = %+v %v", done, err)
	}

	// the requester is never a substitute's vote either: the existing rule still applies to whoever decides
	ap = req("t3")
	if _, err := appr.Decide(asUser("marta"), ap.ID, "approve", ""); !errors.Is(err, domain.ErrForbidden) {
		t.Fatalf("requester = %v, want forbidden", err)
	}
}
