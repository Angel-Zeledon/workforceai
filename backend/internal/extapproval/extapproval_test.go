package extapproval

import (
	"context"
	"errors"
	"io"
	"log/slog"
	"testing"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/events"
	"aiworkforce/backend/internal/governance"
	"aiworkforce/backend/internal/infrastructure/memory"
)

// onlyBoss is an approver policy where only "u-boss" decides the approvals.
type onlyBoss struct{}

func (onlyBoss) CanDecide(_ context.Context, _, u string, _ domain.Approval) (bool, error) {
	return u == "u-boss", nil
}
func (onlyBoss) Sees(context.Context, string, string, domain.Approval) bool { return true }
func (onlyBoss) Approvers(context.Context, string, domain.Approval) []string { return []string{"u-boss"} }

func fixture(t *testing.T) (*Service, *memory.Store, domain.Approval) {
	t.Helper()
	cfg := application.DefaultConfig()
	mem := memory.New()
	log := slog.New(slog.NewTextHandler(io.Discard, nil))
	rec := &application.Recorder{OrgID: cfg.OrgID, Store: mem, Pub: events.LocalBus{Hub: events.NewHub(log)}, Log: log}
	appr := application.NewApprovals(cfg, mem, rec)
	appr.SetPolicy(onlyBoss{})
	ap, _, err := appr.Request(context.Background(), domain.Approval{AgentID: "sales", Action: "pay", Title: "Pagar factura", RequestedBy: "u-ana", NoSelfApproval: true})
	if err != nil {
		t.Fatal(err)
	}
	svc := &Service{Approvals: appr, Store: mem, Org: func(ctx context.Context) string { return application.OrgFrom(ctx, cfg.OrgID) },
		Members: func(context.Context, string) ([]Member, error) {
			return []Member{{UserID: "u-boss", Email: "Boss@acme.com", Role: auth.RoleMember}, {UserID: "u-ana", Email: "ana@acme.com", Role: auth.RoleAdmin},
				{UserID: "u-other", Email: "other@acme.com", Role: auth.RoleAdmin}}, nil
		},
		Scim: func(_ context.Context, _, id string) (string, error) {
			if id == "scim-boss" {
				return "u-boss", nil
			}
			return "", errors.New("not found")
		}}
	return svc, mem, ap
}

func audit(mem *memory.Store, action string) (domain.AuditLog, bool) {
	for _, a := range mem.Audit() {
		if a.Action == action {
			return a, true
		}
	}
	return domain.AuditLog{}, false
}

func TestExternalSystemDecidesInTheNameOfAValidApprover(t *testing.T) {
	svc, mem, ap := fixture(t)
	res, err := svc.Decide(context.Background(), ap.ID, governance.ExternalDecision{Decision: "approve", Email: "boss@ACME.com", ExternalRef: "PO-4711", Note: "OK en SAP"})
	if err != nil {
		t.Fatal(err)
	}
	got := res.(domain.Approval)
	if got.Status != domain.ApprovalApproved || len(got.Decisions) != 1 {
		t.Fatalf("approval = %+v", got)
	}
	d := got.Decisions[0]
	if d.By != "u-boss" || d.Via != application.ChannelExternalSystem || d.ExternalRef != "PO-4711" {
		t.Fatalf("the decision carries who decided and where: %+v", d)
	}
	a, ok := audit(mem, "approval.approved")
	det, _ := a.Details.(map[string]any)
	if !ok || det["channel"] != application.ChannelExternalSystem || det["decided_from"] != "sistema externo" || det["external_ref"] != "PO-4711" {
		t.Fatalf("audit = %+v", a)
	}
}

func TestExternalDecisionBySCIMID(t *testing.T) {
	svc, _, ap := fixture(t)
	if _, err := svc.Decide(context.Background(), ap.ID, governance.ExternalDecision{Decision: "reject", ScimID: "scim-boss"}); err != nil {
		t.Fatal(err)
	}
	if got, _ := svc.Store.GetApproval(context.Background(), svc.Org(context.Background()), ap.ID); got.Status != domain.ApprovalRejected {
		t.Fatalf("status = %s", got.Status)
	}
}

func TestExternalDecisionNeedsAValidApprover(t *testing.T) {
	svc, _, ap := fixture(t)
	ctx := context.Background()
	cases := []struct {
		name string
		in   governance.ExternalDecision
		want error
	}{
		{"an administrator who is not an approver of it", governance.ExternalDecision{Decision: "approve", Email: "other@acme.com"}, domain.ErrForbidden},
		{"the requester", governance.ExternalDecision{Decision: "approve", Email: "ana@acme.com"}, domain.ErrForbidden},
		{"somebody outside the organization", governance.ExternalDecision{Decision: "approve", Email: "mallory@evil.com"}, domain.ErrInvalid},
		{"an unknown scim id", governance.ExternalDecision{Decision: "approve", ScimID: "nope"}, domain.ErrInvalid},
		{"nobody named", governance.ExternalDecision{Decision: "approve"}, domain.ErrInvalid},
		{"both email and scim id", governance.ExternalDecision{Decision: "approve", Email: "boss@acme.com", ScimID: "scim-boss"}, domain.ErrInvalid},
		{"a decision that is not one", governance.ExternalDecision{Decision: "maybe", Email: "boss@acme.com"}, domain.ErrInvalid},
	}
	for _, c := range cases {
		if _, err := svc.Decide(ctx, ap.ID, c.in); !errors.Is(err, c.want) {
			t.Errorf("%s: err = %v, want %v", c.name, err, c.want)
		}
	}
	if got, _ := svc.Store.GetApproval(ctx, svc.Org(ctx), ap.ID); got.Status != domain.ApprovalPending {
		t.Fatalf("nothing was decided, status = %s", got.Status)
	}
	if _, err := svc.Decide(ctx, "missing", governance.ExternalDecision{Decision: "approve", Email: "boss@acme.com"}); !errors.Is(err, domain.ErrNotFound) {
		t.Fatalf("a missing approval: %v", err)
	}
}

func TestExternalPendingListsApprovalsWithTheirApprovers(t *testing.T) {
	svc, _, ap := fixture(t)
	v, err := svc.Pending(context.Background())
	if err != nil {
		t.Fatal(err)
	}
	rows := v.(map[string]any)["approvals"]
	if rows == nil {
		t.Fatal("no approvals listed")
	}
	_ = ap
}
