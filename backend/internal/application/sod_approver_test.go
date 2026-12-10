package application_test

import (
	"context"
	"errors"
	"strings"
	"testing"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/domain"
)

// Whoever APPROVES the registration of a supplier (asked by somebody else) is as close to the master data as the one
// who asked: they cannot approve its first payment in another request either.
func TestSoDApproverOfASupplierCannotApproveItsPayment(t *testing.T) {
	s := newSoD(t, "")
	hi := createSupplier("Proveedor Beta, S.A.")
	hi.Risk = "high"
	s.ask("pedro", hi)
	reg := s.awaitApproval()
	if _, err := s.appr.Decide(application.WithActor(context.Background(), "marta"), reg.ID, "approve", ""); err != nil {
		t.Fatalf("Marta approves the registration asked by Pedro: %v", err)
	}
	s.waitFor("registered", func() bool { return s.reload(reg.ID).Status == domain.ApprovalApproved })
	s.ask("luis", payTo("Proveedor Beta"))
	pay := s.awaitApproval()
	_, err := s.appr.Decide(application.WithActor(context.Background(), "marta"), pay.ID, "approve", "")
	if !errors.Is(err, domain.ErrForbidden) || !strings.Contains(err.Error(), "incompatibles") {
		t.Fatalf("the approver of the supplier does not approve its payment: %v", err)
	}
	if _, err := s.appr.Decide(application.WithActor(context.Background(), "ana"), pay.ID, "approve", ""); err != nil {
		t.Fatalf("somebody else can: %v", err)
	}
}

// Adversarial: a REJECTED registration leaves nothing in the ledger.
func TestSoDRejectedRegistrationLeavesNothingInTheLedger(t *testing.T) {
	s := newSoD(t, "")
	hi := createSupplier("Proveedor Gamma")
	hi.Risk = "high"
	s.ask("pedro", hi)
	reg := s.awaitApproval()
	if _, err := s.appr.Decide(application.WithActor(context.Background(), "marta"), reg.ID, "reject", "no"); err != nil {
		t.Fatal(err)
	}
	s.ask("luis", payTo("Proveedor Gamma"))
	pay := s.awaitApproval()
	if _, err := s.appr.Decide(application.WithActor(context.Background(), "marta"), pay.ID, "approve", ""); err != nil {
		t.Fatalf("a rejected registration is no earlier work: %v", err)
	}
}

// Adversarial: approving supplier X binds nobody to supplier Y.
func TestSoDApproverOfASupplierIsNotBoundToAnotherSupplier(t *testing.T) {
	s := newSoD(t, "")
	hi := createSupplier("Proveedor Delta")
	hi.Risk = "high"
	s.ask("pedro", hi)
	reg := s.awaitApproval()
	if _, err := s.appr.Decide(application.WithActor(context.Background(), "marta"), reg.ID, "approve", ""); err != nil {
		t.Fatal(err)
	}
	s.waitFor("registered", func() bool { return s.reload(reg.ID).Status == domain.ApprovalApproved })
	s.ask("luis", payTo("Otro Proveedor Distinto"))
	pay := s.awaitApproval()
	if _, err := s.appr.Decide(application.WithActor(context.Background(), "marta"), pay.ID, "approve", ""); err != nil {
		t.Fatalf("another supplier is unrelated: %v", err)
	}
}
