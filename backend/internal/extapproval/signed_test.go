package extapproval

import (
	"context"
	"errors"
	"testing"
	"time"

	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/governance"
	"aiworkforce/backend/internal/webhooks"
)

type plainSealer struct{}

func (plainSealer) Enabled() bool { return true }
func (plainSealer) Seal(_ context.Context, _, _ string, p []byte) ([]byte, error) {
	return append([]byte("sealed:"), p...), nil
}
func (plainSealer) Unseal(_ context.Context, _, _ string, s []byte) ([]byte, error) {
	return s[len("sealed:"):], nil
}

func signedFixture(t *testing.T) (*Service, string, domain.Approval) {
	t.Helper()
	svc, _, ap := fixture(t)
	svc.Ledger = NewMemLedger()
	svc.Signing = &Signing{Store: NewMemSigning(), Sealer: plainSealer{}}
	secret, err := svc.Signing.Rotate(context.Background(), svc.Org(context.Background()), "ti")
	if err != nil {
		t.Fatal(err)
	}
	return svc, secret, ap
}

func TestSignedCallbackVerification(t *testing.T) {
	svc, secret, _ := signedFixture(t)
	ctx := context.Background()
	body := []byte(`{"decision":"approve"}`)
	now := time.Now()
	org := svc.Org(ctx)
	if _, err := svc.Verify(ctx, org, webhooks.Sign(secret, now, body), body, now); err != nil {
		t.Fatalf("a good signature: %v", err)
	}
	for name, hdr := range map[string]string{
		"no header":       "",
		"wrong secret":    webhooks.Sign("whsec_other", now, body),
		"stale timestamp": webhooks.Sign(secret, now.Add(-time.Hour), body),
		"future":          webhooks.Sign(secret, now.Add(time.Hour), body),
		"garbage":         "t=abc,v1=zz",
	} {
		if _, err := svc.Verify(ctx, org, hdr, body, now); !errors.Is(err, ErrSignature) {
			t.Errorf("%s: %v", name, err)
		}
	}
	if _, err := svc.Verify(ctx, org, webhooks.Sign(secret, now, body), []byte(`{"decision":"reject"}`), now); !errors.Is(err, ErrSignature) {
		t.Fatalf("a signature over another body: %v", err)
	}
	if err := svc.Signing.Disable(ctx, org); err != nil {
		t.Fatal(err)
	}
	if on := svc.SigningOn(ctx, org); on {
		t.Fatal("signing still on")
	}
}

func TestSignedCallbackIsBoundToTheApprovalAndNeedsAReference(t *testing.T) {
	svc, _, ap := signedFixture(t)
	ctx := context.Background()
	in := governance.ExternalDecision{Decision: "approve", Email: "boss@acme.com", ExternalRef: "PO-1", ApprovalID: "another-approval"}
	if _, err := svc.Decide(ctx, ap.ID, in); !errors.Is(err, domain.ErrInvalid) {
		t.Fatalf("a call signed for another approval: %v", err)
	}
	in.ApprovalID, in.ExternalRef = ap.ID, ""
	if _, err := svc.Decide(ctx, ap.ID, in); !errors.Is(err, domain.ErrInvalid) {
		t.Fatalf("a signed call without a reference: %v", err)
	}
	if got, _ := svc.Store.GetApproval(ctx, svc.Org(ctx), ap.ID); got.Status != domain.ApprovalPending {
		t.Fatalf("nothing was decided: %s", got.Status)
	}
}

func TestReplayedCallbackDecidesOnce(t *testing.T) {
	svc, _, ap := signedFixture(t)
	ctx := context.Background()
	in := governance.ExternalDecision{Decision: "approve", Email: "boss@acme.com", ExternalRef: "PO-1", ApprovalID: ap.ID}
	first, err := svc.Decide(ctx, ap.ID, in)
	if err != nil {
		t.Fatal(err)
	}
	if got := first.(domain.Approval); got.Status != domain.ApprovalApproved {
		t.Fatalf("%+v", got)
	}
	for i := 0; i < 3; i++ { // the system retried, or somebody replayed the captured request
		res, err := svc.Decide(ctx, ap.ID, in)
		rp, ok := res.(Replay)
		if err != nil || !ok || !rp.Replayed || rp.Approval.Status != domain.ApprovalApproved || len(rp.Approval.Decisions) != 1 {
			t.Fatalf("replay %d: %+v %v", i, res, err)
		}
	}
	// the same reference with the opposite decision is refused, not applied
	rev := in
	rev.Decision = "reject"
	if _, err := svc.Decide(ctx, ap.ID, rev); !errors.Is(err, ErrReplayConflict) {
		t.Fatalf("same reference, other decision: %v", err)
	}
	// the same reference from another person is refused too
	other := in
	other.Email = "other@acme.com"
	if _, err := svc.Decide(ctx, ap.ID, other); !errors.Is(err, ErrReplayConflict) {
		t.Fatalf("same reference, other person: %v", err)
	}
	// a NEW reference on an already decided approval is refused (conflict or forbidden), never a second decision
	fresh := in
	fresh.ExternalRef = "PO-2"
	if _, err := svc.Decide(ctx, ap.ID, fresh); err == nil {
		t.Fatal("a decided approval cannot be decided again")
	}
	if n := 0; n == 0 {
		a, _ := svc.Store.GetApproval(ctx, svc.Org(ctx), ap.ID)
		if len(a.Decisions) != 1 {
			t.Fatalf("decisions = %d", len(a.Decisions))
		}
	}
}

func TestFailedDecisionReleasesTheReference(t *testing.T) {
	svc, _, ap := signedFixture(t)
	ctx := context.Background()
	// nobody who is not an approver can burn a reference: the failed call gives it back
	bad := governance.ExternalDecision{Decision: "approve", Email: "other@acme.com", ExternalRef: "PO-9", ApprovalID: ap.ID}
	if _, err := svc.Decide(ctx, ap.ID, bad); !errors.Is(err, domain.ErrForbidden) {
		t.Fatalf("%v", err)
	}
	good := governance.ExternalDecision{Decision: "approve", Email: "boss@acme.com", ExternalRef: "PO-9", ApprovalID: ap.ID}
	if _, err := svc.Decide(ctx, ap.ID, good); err != nil {
		t.Fatalf("the reference must be free again: %v", err)
	}
}

func TestIdempotencyKeyWorksWithoutSigning(t *testing.T) {
	svc, _, ap := fixture(t)
	svc.Ledger = NewMemLedger()
	ctx := context.Background()
	in := governance.ExternalDecision{Decision: "approve", Email: "boss@acme.com", IdempotencyKey: "k-1"}
	if _, err := svc.Decide(ctx, ap.ID, in); err != nil {
		t.Fatal(err)
	}
	res, err := svc.Decide(ctx, ap.ID, in)
	if rp, ok := res.(Replay); err != nil || !ok || !rp.Replayed {
		t.Fatalf("%+v %v", res, err)
	}
}
