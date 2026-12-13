package application_test

import (
	"context"
	"errors"
	"testing"
	"time"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/domain"
)

type kindsByUser map[string]string

func (k kindsByUser) KindOf(_ context.Context, _, user string) (string, error) {
	if user == "broken" {
		return "", errors.New("store down")
	}
	return k[user], nil
}

// A guest decides no approval; a contractor none about money; an employee both. An unreadable kind decides nothing.
func TestKindOfPersonLimitsWhoDecides(t *testing.T) {
	kinds := kindsByUser{"eva": "external", "audi": "auditor", "cris": "contractor", "ana": "employee", "broken": "employee"}
	mk := func(title string) (*application.Approvals, domain.Approval) {
		appr, _ := newEscApprovals(t, time.Hour)
		appr.SetKindPolicy(kinds)
		ap, _, err := appr.Request(context.Background(), domain.Approval{AgentID: "fin", Action: "make_payment", Title: title, RequestedBy: "owner1", RequiredApprovals: 1})
		if err != nil {
			t.Fatal(err)
		}
		return appr, ap
	}
	as := func(u string) context.Context {
		return application.WithActorRole(application.WithActor(context.Background(), u), "member")
	}
	for _, who := range []string{"eva", "audi"} {
		appr, ap := mk("Publicar el comunicado")
		if _, err := appr.Decide(as(who), ap.ID, "approve", ""); !errors.Is(err, domain.ErrForbidden) {
			t.Fatalf("%s approves: %v", who, err)
		}
		if _, err := appr.Decide(as(who), ap.ID, "reject", "no"); !errors.Is(err, domain.ErrForbidden) {
			t.Fatalf("%s rejects: %v", who, err)
		}
	}
	// the payment: a contractor is refused, an employee decides it
	appr, ap := mk("Pagar la factura 2231 a Proveedores del Sur")
	if _, err := appr.Decide(as("cris"), ap.ID, "approve", ""); !errors.Is(err, domain.ErrForbidden) {
		t.Fatalf("a contractor approves a payment: %v", err)
	}
	if got, err := appr.Decide(as("ana"), ap.ID, "approve", ""); err != nil || got.Status != domain.ApprovalApproved {
		t.Fatalf("an employee approves: %+v %v", got, err)
	}
	// money is detected by the same words the approval rules use, not by the title alone
	appr, ap = mk("Revisar el pedido")
	appr2, ap2 := mk("Revisar el pedido")
	_, _ = appr2, ap2
	if _, err := appr.Decide(as("cris"), ap.ID, "approve", ""); err != nil {
		// action "make_payment" is financial: the contractor is refused even with a neutral title
		if !errors.Is(err, domain.ErrForbidden) {
			t.Fatalf("unexpected: %v", err)
		}
	} else {
		t.Fatal("a contractor approved a make_payment action")
	}
	// a contractor decides what is not about money
	nm, _ := newEscApprovals(t, time.Hour)
	nm.SetKindPolicy(kinds)
	plain, _, _ := nm.Request(context.Background(), domain.Approval{AgentID: "mkt", Action: "publish_post", Title: "Publicar el boletín", RequestedBy: "owner1", RequiredApprovals: 1})
	if got, err := nm.Decide(as("cris"), plain.ID, "approve", ""); err != nil || got.Status != domain.ApprovalApproved {
		t.Fatalf("a contractor decides what is not money: %+v %v", got, err)
	}
	// fail closed
	appr, ap = mk("Publicar")
	if _, err := appr.Decide(as("broken"), ap.ID, "approve", ""); err == nil {
		t.Fatal("when the kind cannot be read nobody decides")
	}
}
