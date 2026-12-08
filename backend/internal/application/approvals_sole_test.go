package application_test

import (
	"context"
	"errors"
	"testing"
	"time"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/offices"
)

func soleSetup(t *testing.T, roles map[string]string) (*application.Approvals, domain.Approval, func(string) context.Context) {
	t.Helper()
	appr, _ := newEscApprovals(t, time.Hour)
	appr.SetPolicy(offices.ApprovalPolicy{Roles: func(context.Context, string) (map[string]string, error) { return roles, nil }})
	ap, _, err := appr.Request(context.Background(), domain.Approval{AgentID: "sales", Action: "pay", Title: "Pagar", RequestedBy: "owner1", NoSelfApproval: true, RequiredApprovals: 1})
	if err != nil {
		t.Fatal(err)
	}
	as := func(u string) context.Context {
		return application.WithActorRole(application.WithActor(context.Background(), u), roles[u])
	}
	return appr, ap, as
}

// The owner alone (a new company) approves their own request only with a written reason, and it is flagged.
func TestOwnerAloneApprovesOwnRequestWithAReason(t *testing.T) {
	appr, ap, as := soleSetup(t, map[string]string{"owner1": "owner"})
	if !application.DecidesApproval(as("owner1"), appr.Policy(), "org", ap, "owner1", "owner", true) {
		t.Fatal("nobody else can decide it: the owner may")
	}
	if !application.SoleApprover(context.Background(), appr.Policy(), "org", ap, "owner1") {
		t.Fatal("SoleApprover should be true")
	}
	_, err := appr.Decide(as("owner1"), ap.ID, "approve", "ok")
	if !errors.Is(err, domain.ErrInvalid) {
		t.Fatalf("without a real reason it is refused with a clear message, got %v", err)
	}
	res, err := appr.Decide(as("owner1"), ap.ID, "approve", "Único responsable; verificado contra el contrato")
	if err != nil {
		t.Fatal(err)
	}
	if res.Status != domain.ApprovalApproved || len(res.Decisions) != 1 || !res.Decisions[0].SelfApprovedNoOther {
		t.Fatalf("approved and flagged: %+v", res)
	}
}

// With a second admin present the normal rule applies: the owner cannot approve their own request.
func TestOwnerCannotSelfApproveWithAnotherAdmin(t *testing.T) {
	appr, ap, as := soleSetup(t, map[string]string{"owner1": "owner", "admin2": "admin"})
	if application.SoleApprover(context.Background(), appr.Policy(), "org", ap, "owner1") ||
		application.DecidesApproval(as("owner1"), appr.Policy(), "org", ap, "owner1", "owner", true) {
		t.Fatal("a second eligible person exists")
	}
	_, err := appr.Decide(as("owner1"), ap.ID, "approve", "Motivo largo y suficiente")
	if !errors.Is(err, domain.ErrForbidden) {
		t.Fatalf("got %v, want forbidden", err)
	}
	if res, err := appr.Decide(as("admin2"), ap.ID, "approve", ""); err != nil || res.Status != domain.ApprovalApproved || res.Decisions[0].SelfApprovedNoOther {
		t.Fatalf("the other admin decides normally: %v %+v", err, res)
	}
}

// Dual approval is untouched: two different people are still needed.
func TestDualApprovalIsNeverSelfApprovedWhenAlone(t *testing.T) {
	appr, _, as := soleSetup(t, map[string]string{"owner1": "owner"})
	ap, _, err := appr.Request(context.Background(), domain.Approval{AgentID: "sales", Action: "pay", Title: "Pagar", RequestedBy: "owner1", NoSelfApproval: true, RequiredApprovals: 2})
	if err != nil {
		t.Fatal(err)
	}
	if _, err := appr.Decide(as("owner1"), ap.ID, "approve", "Motivo largo y suficiente"); !errors.Is(err, domain.ErrForbidden) {
		t.Fatalf("got %v, want forbidden", err)
	}
}
