package auth

import (
	"context"
	"errors"
	"strings"
	"time"

	"github.com/google/uuid"
)

// Proof of consent (migration 1650). A person who creates a company account, a trial account or who joins by an
// invitation must tick, unticked by default, that they accept the terms of use and have been informed of the privacy
// notice. The server refuses the request without it (ErrConsentRequired) and keeps which version was accepted, when, in
// which language and by which way in. The version is the date of the last change of the public documents
// (mymlflow.com/legal/terms and /legal/privacy); bump it when they change and every new sign-up records the new one.

// LegalVersion is the version of the terms and the privacy notice shown at sign-up.
const LegalVersion = "2026-12-14"

// Documents a person accepts or is informed of at sign-up.
const (
	DocTerms   = "terms"
	DocPrivacy = "privacy"
)

// ViaTrial is the way in of a trial account (the other ways are in profiles.go).
const ViaTrial = "trial"

// ErrConsentRequired is returned when a sign-up, a trial or an invitation acceptance arrives without the consent box.
var ErrConsentRequired = errors.New("auth: acceptance of the terms is required")

// LegalAcceptance is one row of proof.
type LegalAcceptance struct {
	ID         string    `json:"id"`
	OrgID      string    `json:"org_id"`
	UserID     string    `json:"user_id"`
	Document   string    `json:"document"`
	Version    string    `json:"version"`
	Locale     string    `json:"locale"`
	Via        string    `json:"via"`
	AcceptedAt time.Time `json:"accepted_at"`
}

// RequireConsent is the check the HTTP layer makes before any account is created.
func (s *Service) RequireConsent(accepted bool) error {
	if !accepted {
		return ErrConsentRequired
	}
	return nil
}

// recordConsent writes the proof (terms and privacy) under the organization. A failure is logged, never silent; the
// account already exists by then, so it does not undo it.
func (s *Service) recordConsent(ctx context.Context, orgID, userID, locale, via, version string) {
	if orgID == "" || userID == "" {
		return
	}
	if version == "" || len(version) > 40 {
		version = LegalVersion
	}
	loc := normLocaleTeams(locale)
	now := s.now()
	for _, doc := range []string{DocTerms, DocPrivacy} {
		a := LegalAcceptance{ID: uuid.NewString(), OrgID: orgID, UserID: userID, Document: doc, Version: version, Locale: loc, Via: via, AcceptedAt: now}
		if err := s.store.PutLegalAcceptance(ctx, a); err != nil {
			s.cfg.Logf("auth: proof of consent not saved (%s, %s): %v", doc, via, err)
			return
		}
	}
	if s.cfg.Audit != nil {
		s.cfg.Audit(ctx, AuditEvent{OrgID: orgID, Actor: userID, Action: "legal.accepted", Entity: "user", EntityID: userID,
			Details: map[string]any{"version": version, "via": via, "locale": loc}})
	}
}

// LegalAcceptancesOf lists the proof kept for a person in an organization (newest first).
func (s *Service) LegalAcceptancesOf(ctx context.Context, orgID, userID string) ([]LegalAcceptance, error) {
	return s.store.ListLegalAcceptances(ctx, orgID, strings.TrimSpace(userID))
}
