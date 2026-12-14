package application_test

import (
	"context"
	"errors"
	"strings"
	"testing"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/domain"
)

func p2pReq(action string, args map[string]any) application.ToolRequest {
	return application.ToolRequest{Tool: "erp", Action: action, Risk: "low", Args: args}
}

// p2pAsk is a request that waits for a person (the approver is who the test is about).
func p2pAsk(action string, args map[string]any) application.ToolRequest {
	r := p2pReq(action, args)
	r.Risk = "high"
	return r
}

// Purchase to pay: whoever registered the invoice of an order does not approve its payment, whatever spelling the
// order number has in the second request.
func TestP2PInvoiceRegistrarCannotApproveThePayment(t *testing.T) {
	s := newSoD(t, "")
	r1 := s.ask("marta", p2pReq("create_supplier_invoice", map[string]any{"po_number": "PO-0005", "supplier": "Acme", "amount": 900}))
	s.settle(r1)
	s.ask("pedro", p2pAsk("make_payment", map[string]any{"po_number": "oc 5", "supplier": "Otro, S.A.", "amount": 900}))
	ap := s.awaitApproval()
	_, err := s.appr.Decide(application.WithActor(context.Background(), "marta"), ap.ID, "approve", "")
	if !errors.Is(err, domain.ErrForbidden) || !strings.Contains(err.Error(), "incompatibles") {
		t.Fatalf("Marta registered the invoice of that order: %v", err)
	}
	if _, err := s.appr.Decide(application.WithActor(context.Background(), "luis"), ap.ID, "approve", ""); err != nil {
		t.Fatalf("somebody who did nothing in this purchase can approve: %v", err)
	}
}

// The person who prepared the order does not release it.
func TestP2PRequisitionerCannotApproveTheOrder(t *testing.T) {
	s := newSoD(t, "")
	r1 := s.ask("marta", p2pReq("create_purchase_order", map[string]any{"po_number": "7", "supplier": "Acme", "amount": 100}))
	s.settle(r1)
	s.ask("pedro", p2pAsk("release_purchase_order", map[string]any{"po_number": "PO 007", "amount": 100}))
	ap := s.awaitApproval()
	if _, err := s.appr.Decide(application.WithActor(context.Background(), "marta"), ap.ID, "approve", ""); !errors.Is(err, domain.ErrForbidden) {
		t.Fatalf("the buyer does not release her own order: %v", err)
	}
}

// The goods receipt and the invoice of one order are two people.
func TestP2PReceiverAndInvoiceRegistrarAreDifferentPeople(t *testing.T) {
	s := newSoD(t, "")
	r1 := s.ask("marta", p2pReq("post_goods_receipt", map[string]any{"po_number": "PO-9", "quantity": 3}))
	s.settle(r1)
	s.ask("pedro", p2pAsk("create_vendor_bill", map[string]any{"po_number": "PO-9", "amount": 50}))
	ap := s.awaitApproval()
	// the receipt is noted for the person who asked; approving the registration of the invoice after receiving is refused
	if _, err := s.appr.Decide(application.WithActor(context.Background(), "marta"), ap.ID, "approve", ""); !errors.Is(err, domain.ErrForbidden) {
		t.Fatalf("who received the goods does not approve registering their invoice: %v", err)
	}
}

// Two accounts of one human are one person in the ledger.
func TestP2PSamePersonUnderTwoAccountsIsOne(t *testing.T) {
	s := newSoD(t, "")
	s.sod.Canon = func(_ context.Context, _, p string) string {
		if p == "marta" || p == "marta2" {
			return "person:marta@acme.com"
		}
		return ""
	}
	r1 := s.ask("marta", p2pReq("create_supplier_invoice", map[string]any{"po_number": "11", "amount": 10}))
	s.settle(r1)
	s.ask("pedro", p2pAsk("make_payment", map[string]any{"po_number": "11", "amount": 10}))
	ap := s.awaitApproval()
	if _, err := s.appr.Decide(application.WithActor(context.Background(), "marta2"), ap.ID, "approve", ""); !errors.Is(err, domain.ErrForbidden) {
		t.Fatalf("her second account is her: %v", err)
	}
}

// settle lets the first request finish: when it waits for a person, "ana" (who did nothing in the purchase) approves.
func (s *sodHarness) settle(id string) {
	s.t().Helper()
	s.waitFor("request settled", func() bool {
		if ap, ok := s.pendingApproval(); ok {
			_, _ = s.appr.Decide(application.WithActor(context.Background(), "ana"), ap.ID, "approve", "")
		}
		return s.request(id).Status == domain.RequestDone
	})
}
