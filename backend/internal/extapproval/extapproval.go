// Package extapproval lets the company's own system (ERP, purchasing, ServiceNow...) decide an approval that is
// pending here, through the public API and a token with the scope approvals:decide. The system names WHO decided (an
// e-mail address or a SCIM id); that person must be a valid approver of that approval exactly as if they had decided it
// in the app: the same rules apply (the delegation chain and its level, "the one who asks does not approve", double
// approval, the minimum role). The decision is audited as "decidido desde sistema externo" with the system's own
// reference. A token never decides by itself: without a valid approver nothing is decided.
package extapproval

import (
	"context"
	"fmt"
	"strings"
	"time"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/governance"
)

// Member is a person of the organization as this package needs them.
type Member struct {
	UserID string
	Email  string
	Role   auth.Role
}

// Store is what the service reads of the approvals.
type Store interface {
	GetApproval(ctx context.Context, orgID, id string) (domain.Approval, error)
	ListApprovals(ctx context.Context, orgID, status string) ([]domain.Approval, error)
}

// Service decides approvals for the public API.
type Service struct {
	Approvals *application.Approvals
	Store     Store
	// Org returns the organization bound to the context by the token.
	Org func(ctx context.Context) string
	// Members lists the people of the organization with their e-mail and role.
	Members func(ctx context.Context, org string) ([]Member, error)
	// Scim resolves a SCIM id (the id the identity provider gave the person, or their user id) to a person of the
	// organization; nil when SCIM is not configured.
	Scim func(ctx context.Context, org, scimID string) (userID string, err error)
	// Ledger (optional) makes the decisions idempotent: a repeated call with the same reference gets the first answer back.
	Ledger Ledger
	// Signing (optional) is the signing secret of the callbacks (signed.go).
	Signing *Signing
}

var _ governance.ExternalApprovals = (*Service)(nil)

func (s *Service) org(ctx context.Context) string { return s.Org(ctx) }

// Pending lists the approvals waiting for a decision, with the people who may decide each one.
func (s *Service) Pending(ctx context.Context) (any, error) {
	org := s.org(ctx)
	aps, err := s.Store.ListApprovals(ctx, org, string(domain.ApprovalPending))
	if err != nil {
		return nil, err
	}
	type row struct {
		domain.Approval
		Approvers []string `json:"approvers,omitempty"`
	}
	out := make([]row, 0, len(aps))
	pol := s.Approvals.Policy()
	for _, ap := range aps {
		r := row{Approval: ap}
		if pol != nil {
			r.Approvers = pol.Approvers(ctx, org, ap)
		}
		out = append(out, r)
	}
	return map[string]any{"approvals": out}, nil
}

// Person resolves who decided: by e-mail or by SCIM id. Exactly one must be given and they must be a person of the
// organization (ErrInvalid otherwise).
func (s *Service) Person(ctx context.Context, org string, in governance.ExternalDecision) (Member, error) {
	email, scimID := strings.ToLower(strings.TrimSpace(in.Email)), strings.TrimSpace(in.ScimID)
	if (email == "") == (scimID == "") {
		return Member{}, fmt.Errorf("%w: name who decided with an email or a scim_id (one of them)", domain.ErrInvalid)
	}
	members, err := s.Members(ctx, org)
	if err != nil {
		return Member{}, err
	}
	uid := ""
	if scimID != "" {
		if s.Scim != nil {
			if uid, err = s.Scim(ctx, org, scimID); err != nil {
				uid = ""
			}
		}
		if uid == "" {
			return Member{}, fmt.Errorf("%w: nobody in the organization has that scim_id", domain.ErrInvalid)
		}
	}
	for _, m := range members {
		if uid != "" && m.UserID == uid || email != "" && strings.ToLower(m.Email) == email {
			return m, nil
		}
	}
	return Member{}, fmt.Errorf("%w: that person is not a member of the organization", domain.ErrInvalid)
}

// Decide decides approval id in the name of the person the system names. They must be a valid approver (one of those
// the delegation chain allows right now, with a role that may decide); otherwise nothing is decided (ErrForbidden).
func (s *Service) Decide(ctx context.Context, id string, in governance.ExternalDecision) (res any, err error) {
	org := s.org(ctx)
	decision := strings.ToLower(strings.TrimSpace(in.Decision))
	if decision != "approve" && decision != "reject" {
		return nil, fmt.Errorf("%w: decision must be approve or reject", domain.ErrInvalid)
	}
	person, err := s.Person(ctx, org, in)
	if err != nil {
		return nil, err
	}
	ap, err := s.Store.GetApproval(ctx, org, id)
	if err != nil {
		return nil, err
	}
	// With the signature on, the call must name the approval it was signed for (the URL alone is not signed) and carry the
	// system's own reference: that is what makes a retry or a replay harmless.
	key := strings.TrimSpace(in.IdempotencyKey)
	if key == "" {
		key = strings.TrimSpace(in.ExternalRef)
	}
	if s.SigningOn(ctx, org) {
		if strings.TrimSpace(in.ApprovalID) != id {
			return nil, fmt.Errorf("%w: a signed call names the approval it decides (approval_id)", domain.ErrInvalid)
		}
		if key == "" {
			return nil, fmt.Errorf("%w: a signed call carries the reference of the system (external_ref) or an Idempotency-Key", domain.ErrInvalid)
		}
	}
	if len(key) > 200 {
		return nil, fmt.Errorf("%w: the reference is too long", domain.ErrInvalid)
	}
	if s.Ledger != nil && key != "" {
		prev, claimed, cerr := s.Ledger.Claim(ctx, org, id, key, decision, person.UserID)
		if cerr != nil {
			return nil, cerr
		}
		if !claimed {
			if prev.Decision != decision || prev.Person != person.UserID {
				return nil, ErrReplayConflict
			}
			return Replay{Approval: ap, Replayed: true}, nil
		}
		defer func() {
			if err != nil { // it was not decided: the system may try again with the same reference
				_ = s.Ledger.Release(ctx, org, id, key)
			}
		}()
	}
	if !application.DecidesApproval(ctx, s.Approvals.Policy(), org, ap, person.UserID, string(person.Role), person.Role.Has(auth.PermApprovalsDecide)) {
		return nil, fmt.Errorf("%w: that person is not a valid approver of this approval (or already decided it)", domain.ErrForbidden)
	}
	ctx = application.WithActor(ctx, person.UserID)
	ctx = application.WithActorRole(ctx, string(person.Role))
	ctx = application.WithChannel(ctx, application.ChannelExternalSystem)
	ctx = application.WithExternalRef(ctx, strings.TrimSpace(in.ExternalRef))
	return s.Approvals.Decide(ctx, id, decision, in.Note)
}

var _ governance.ExternalSigner = (*Service)(nil)

// RequiresSignature says whether the organization turned the signature of the callbacks on.
func (s *Service) RequiresSignature(ctx context.Context) bool { return s.SigningOn(ctx, s.org(ctx)) }

// CheckSignature verifies the signature header of a call over its raw body.
func (s *Service) CheckSignature(ctx context.Context, header string, body []byte) error {
	_, err := s.Verify(ctx, s.org(ctx), header, body, time.Now())
	return err
}
