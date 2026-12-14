package auth

import (
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/policy"
	"context"
	"errors"
	"strings"
	"time"

	"github.com/google/uuid"
)

// Invitation lets a person join an organization with a given role. Only the
// SHA-256 of the token is stored; the plaintext is returned once, at creation,
// for the inviter to share as a link (no e-mail is sent by the server yet).
type Invitation struct {
	ID         string    `json:"id"`
	OrgID      string    `json:"org_id"`
	Email      string    `json:"email"`
	Role       Role      `json:"role"`
	TokenHash  string    `json:"-"`
	InvitedBy  string    `json:"invited_by"`
	CreatedAt  time.Time `json:"created_at"`
	ExpiresAt  time.Time `json:"expires_at"`
	AcceptedAt time.Time `json:"-"`
	AcceptedBy string    `json:"accepted_by,omitempty"`
	RevokedAt  time.Time `json:"-"`
	// E1: the team (department) the person joins, their profession (suggested agents) and whether they are the
	// responsible of that team. All optional.
	DepartmentID string `json:"department_id"`
	Profession   string `json:"profession"`
	Lead         bool   `json:"lead"`
	// The kind of person the invitation creates (empty = employee: invitations from before carry none), with the sponsor,
	// company and end date of a non-employee. Accepting it gives the member this kind from the first instant.
	Kind      string     `json:"kind"`
	SponsorID string     `json:"sponsor_id,omitempty"`
	Company   string     `json:"company,omitempty"`
	EndsAt    *time.Time `json:"ends_at,omitempty"`
}

// Kinds of person an invitation can carry (the same words as internal/membership).
const (
	KindEmployee   = "employee"
	KindContractor = "contractor"
	KindExternal   = "external"
	KindAuditor    = "auditor"
	// maxKindDays is the longest access of a non-employee in one go (membership.MaxDays).
	maxKindDays = 365
)

func kindOrEmployee(k string) string {
	if k == "" {
		return KindEmployee
	}
	return k
}

// NonEmployee reports whether the invitation creates a contractor, an external person or an auditor.
func (i Invitation) NonEmployee() bool { return i.Kind != "" && i.Kind != KindEmployee }

// KindProvisioner gives a new member their kind (sponsor, company, end date) BEFORE their membership exists, so no request
// of theirs is ever served as an employee. KindChecker validates a sponsor at invitation time ("" = fine, else a sentence).
type KindProvisioner func(ctx context.Context, org, user string, role Role, in Invitation) error
type KindChecker func(ctx context.Context, org, sponsor string) string

// SetKindHooks installs the kind rules of internal/membership (call it before serving).
func (s *Service) SetKindHooks(check KindChecker, provision KindProvisioner) {
	s.kindCheck, s.kindProvision = check, provision
}

// parseInviteEnd reads a date ("2027-03-31": through the end of that day) or an RFC 3339 instant.
func parseInviteEnd(raw string) (time.Time, bool) {
	raw = strings.TrimSpace(raw)
	if t, err := time.Parse("2006-01-02", raw); err == nil {
		return t.AddDate(0, 0, 1).UTC(), true
	}
	if t, err := time.Parse(time.RFC3339, raw); err == nil {
		return t.UTC(), true
	}
	return time.Time{}, false
}

// validateInviteKind checks the kind of person of an invitation (server side: the screen only helps) and parses the end.
func (s *Service) validateInviteKind(ctx context.Context, org string, role Role, in *InviteInput, end **time.Time, ve *ValidationError) {
	in.Kind, in.SponsorID, in.Company = strings.TrimSpace(in.Kind), strings.TrimSpace(in.SponsorID), strings.TrimSpace(in.Company)
	if in.Kind == "" {
		in.Kind = KindEmployee
	}
	switch in.Kind {
	case KindEmployee, KindContractor, KindExternal, KindAuditor:
	default:
		ve.add("kind", "unknown kind")
		return
	}
	if len([]rune(in.Company)) > 160 {
		ve.add("company", "too long")
	}
	now := s.now()
	if strings.TrimSpace(in.EndsAt) != "" {
		t, ok := parseInviteEnd(in.EndsAt)
		switch {
		case !ok:
			ve.add("ends_at", "write the date as year-month-day")
		case !t.After(now):
			ve.add("ends_at", "the end date must be in the future")
		case in.Kind != KindEmployee && t.After(now.AddDate(0, 0, maxKindDays)):
			ve.add("ends_at", "the access can last one year at most")
		default:
			*end = &t
		}
	}
	if in.Kind == KindEmployee {
		in.SponsorID, in.Company = "", ""
		return
	}
	if role == RoleOwner || role == RoleAdmin {
		ve.add("role", "an owner or administrator cannot be a contractor, external person or auditor")
	}
	if in.Lead && (in.Kind == KindExternal || in.Kind == KindAuditor) {
		ve.add("lead", "an external person or auditor cannot lead a team")
	}
	if strings.TrimSpace(in.EndsAt) == "" {
		ve.add("ends_at", "say until when the access lasts")
	}
	switch {
	case in.SponsorID == "":
		ve.add("sponsor_id", "say who answers for this person")
	case s.kindCheck != nil:
		if m := s.kindCheck(ctx, org, in.SponsorID); m != "" {
			ve.add("sponsor_id", m)
		}
	}
}

// Invitation states (derived, never stored).
const (
	InvitationPending  = "pending"
	InvitationAccepted = "accepted"
	InvitationRevoked  = "revoked"
	InvitationExpired  = "expired"
)

// Status derives the state of the invitation at `now`.
func (i Invitation) Status(now time.Time) string {
	switch {
	case !i.AcceptedAt.IsZero():
		return InvitationAccepted
	case !i.RevokedAt.IsZero():
		return InvitationRevoked
	case !i.ExpiresAt.After(now):
		return InvitationExpired
	}
	return InvitationPending
}

// InvitationView is the API representation of an invitation (no token).
type InvitationView struct {
	Invitation
	Status     string     `json:"status"`
	AcceptedAt *time.Time `json:"accepted_at"`
	RevokedAt  *time.Time `json:"revoked_at"`
}

func (s *Service) view(i Invitation) InvitationView {
	return InvitationView{Invitation: i, Status: i.Status(s.now()), AcceptedAt: nullTime(i.AcceptedAt), RevokedAt: nullTime(i.RevokedAt)}
}

// CreatedInvitation is returned once, at creation: Token is the only copy of
// the secret and must be shared with the invitee (e.g. inside a link).
type CreatedInvitation struct {
	InvitationView
	Token string `json:"token"`
}

// AcceptInput accepts an invitation. A new user sets Name and Password; an
// existing user (same e-mail) proves ownership with their current Password.
type AcceptInput struct {
	Token    string `json:"token"`
	Name     string `json:"name,omitempty"`
	Password string `json:"password"`
	// Consent (consent.go): required when joining by invitation, as at sign-up.
	AcceptTerms  bool   `json:"accept_terms"`
	LegalVersion string `json:"legal_version,omitempty"`
}

const defaultInvitationTTL = 7 * 24 * time.Hour

func (s *Service) invitationTTL() time.Duration {
	if s.cfg.InvitationTTL > 0 {
		return s.cfg.InvitationTTL
	}
	return defaultInvitationTTL
}

// CreateInvitation invites an e-mail address to the actor's organization.
// The role must be assignable by the actor (CanAssign): admins can invite
// members and viewers only, owners anyone. A previous pending invitation for
// the same e-mail in the same organization is revoked.
func (s *Service) CreateInvitation(ctx context.Context, actor Principal, email string, role Role) (*CreatedInvitation, error) {
	return s.Invite(ctx, actor, InviteInput{Email: email, Role: role})
}

// Invite is CreateInvitation with the E1 fields: the team (department) the person joins, their profession (their
// suggested agents) and whether they are the responsible of that team.
func (s *Service) Invite(ctx context.Context, actor Principal, in InviteInput) (*CreatedInvitation, error) {
	am, err := s.authorize(ctx, actor, "")
	if err != nil {
		return nil, err
	}
	// A responsible whom the direction delegated invitations to: not a role right but a delegation (see leadMayInvite).
	delegated := !am.Can(PermMembersInvite)
	if delegated && (s.cfg.LeadMayInvite == nil || !am.Role.Has(PermMembersRead) || am.Role != RoleMember) {
		return nil, ErrForbidden
	}
	email, role := NormalizeEmail(in.Email), in.Role
	ve := &ValidationError{}
	if m := ValidateEmail(email); m != "" {
		ve.add("email", m)
	}
	if !role.Valid() {
		ve.add("role", "unknown role")
	}
	s.validateInviteTeam(ctx, actor.OrgID, &in, ve)
	var endsAt *time.Time
	s.validateInviteKind(ctx, actor.OrgID, role, &in, &endsAt, ve)
	if err := ve.orNil(); err != nil {
		return nil, err
	}
	if delegated {
		if !s.leadMayInvite(ctx, actor, role, in.DepartmentID, in.Lead) {
			s.audit(ctx, actor.OrgID, actor.UserID, "invitation.refused", "", map[string]any{"reason": "not_delegated", "role": role, "department_id": in.DepartmentID})
			return nil, ErrForbidden
		}
	} else if !CanAssign(am.Role, role) {
		s.audit(ctx, actor.OrgID, actor.UserID, "invitation.refused", "", map[string]any{"reason": "role_escalation", "role": role})
		return nil, ErrForbidden
	}
	if u, err := s.store.UserByEmail(ctx, email); err == nil {
		if _, err := s.store.GetMembership(ctx, actor.OrgID, u.ID); err == nil {
			return nil, ErrAlreadyMember
		}
	} else if !errors.Is(err, ErrNotFound) {
		return nil, err
	}
	if s.cfg.SeatLimit != nil {
		if lim, plan := s.cfg.SeatLimit(ctx, actor.OrgID); lim > 0 {
			n, err := s.Seats(ctx, actor.OrgID)
			if err != nil {
				return nil, err
			}
			// The pending invitation of this same address is revoked by CreateInvitation, so it frees its seat.
			if n-s.pendingFor(ctx, actor.OrgID, email) >= lim {
				return nil, &domain.PlanLimitError{Kind: policy.LimitSeats, Limit: lim, Plan: plan}
			}
		}
	}
	plain, hash, err := newOpaqueToken()
	if err != nil {
		return nil, err
	}
	now := s.now()
	inv := Invitation{ID: uuid.NewString(), OrgID: actor.OrgID, Email: email, Role: role, TokenHash: hash,
		InvitedBy: actor.UserID, CreatedAt: now, ExpiresAt: now.Add(s.invitationTTL()),
		DepartmentID: in.DepartmentID, Profession: in.Profession, Lead: in.Lead,
		Kind: in.Kind, SponsorID: in.SponsorID, Company: in.Company, EndsAt: endsAt}
	if err := s.store.CreateInvitation(ctx, inv, now); err != nil {
		return nil, err
	}
	// The e-mail is personal data: the audit keeps its domain only.
	s.audit(ctx, actor.OrgID, actor.UserID, "invitation.created", inv.ID, map[string]any{"role": role, "email_domain": emailDomain(email), "expires_at": inv.ExpiresAt,
		"department_id": inv.DepartmentID, "profession": inv.Profession, "lead": inv.Lead, "delegated": delegated, "kind": inv.Kind, "sponsor": inv.SponsorID})
	return &CreatedInvitation{InvitationView: s.view(inv), Token: plain}, nil
}

// leadMayInvite: the delegated invitation of a responsible. Only a member, never a responsible, to a department the
// person leads and the direction delegated invitations for.
func (s *Service) leadMayInvite(ctx context.Context, actor Principal, role Role, dept string, lead bool) bool {
	return s.cfg.LeadMayInvite != nil && role == RoleMember && !lead && dept != "" && s.cfg.LeadMayInvite(ctx, actor.OrgID, actor.UserID, dept)
}

// Seats counts what the plan's seats cover: the members of org plus its pending invitations.
func (s *Service) Seats(ctx context.Context, org string) (int, error) {
	ms, err := s.store.ListMembers(ctx, org)
	if err != nil {
		return 0, err
	}
	invs, err := s.store.ListInvitations(ctx, org)
	if err != nil {
		return 0, err
	}
	n, now := len(ms), s.now()
	for _, i := range invs {
		if i.Status(now) == InvitationPending {
			n++
		}
	}
	return n, nil
}

// pendingFor is 1 when org has a pending invitation for email (it will be replaced, not added), else 0.
func (s *Service) pendingFor(ctx context.Context, org, email string) int {
	invs, err := s.store.ListInvitations(ctx, org)
	if err != nil {
		return 0
	}
	now := s.now()
	for _, i := range invs {
		if i.Email == email && i.Status(now) == InvitationPending {
			return 1
		}
	}
	return 0
}

// ListInvitations lists the invitations of the actor's organization, newest first.
func (s *Service) ListInvitations(ctx context.Context, actor Principal) ([]InvitationView, error) {
	if _, err := s.authorize(ctx, actor, PermMembersRead); err != nil {
		return nil, err
	}
	invs, err := s.store.ListInvitations(ctx, actor.OrgID)
	if err != nil {
		return nil, err
	}
	out := make([]InvitationView, 0, len(invs))
	for _, i := range invs {
		out = append(out, s.view(i))
	}
	return out, nil
}

// RevokeInvitation cancels a pending invitation of the actor's organization.
// Revoking needs the same power as inviting with that role.
func (s *Service) RevokeInvitation(ctx context.Context, actor Principal, id string) error {
	am, err := s.authorize(ctx, actor, "")
	if err != nil {
		return err
	}
	inv, err := s.store.GetInvitation(ctx, actor.OrgID, id)
	if err != nil {
		return err
	}
	if am.Can(PermMembersInvite) {
		if !CanAssign(am.Role, inv.Role) {
			return ErrForbidden
		}
	} else if inv.InvitedBy != actor.UserID || !s.leadMayInvite(ctx, actor, inv.Role, inv.DepartmentID, inv.Lead) {
		// a responsible only takes back what they invited themselves, while the delegation lasts
		return ErrForbidden
	}
	if err := s.store.RevokeInvitation(ctx, actor.OrgID, id, s.now()); err != nil {
		return err
	}
	s.audit(ctx, actor.OrgID, actor.UserID, "invitation.revoked", id, map[string]any{"role": inv.Role})
	return nil
}

// AcceptInvitation joins the invitation's organization and opens a session in
// it. Unknown, revoked, already accepted and expired tokens all fail the same
// way for the caller (invalid or expired token). The inviter must still be a
// member allowed to grant the role, so a demoted or removed inviter's
// invitations stop working.
func (s *Service) AcceptInvitation(ctx context.Context, in AcceptInput, meta ClientMeta) (*Session, error) {
	if in.Token == "" || len(in.Token) > 256 {
		return nil, ErrInvalidToken
	}
	hash := hashToken(in.Token)
	inv, err := s.store.InvitationByTokenHash(ctx, hash)
	if errors.Is(err, ErrNotFound) {
		return nil, ErrInvalidToken
	}
	if err != nil {
		return nil, err
	}
	now := s.now()
	switch inv.Status(now) {
	case InvitationExpired:
		s.audit(ctx, inv.OrgID, "anonymous", "invitation.accept_refused", inv.ID, map[string]any{"reason": "expired"})
		return nil, ErrTokenExpired
	case InvitationAccepted, InvitationRevoked:
		s.audit(ctx, inv.OrgID, "anonymous", "invitation.accept_refused", inv.ID, map[string]any{"reason": inv.Status(now)})
		return nil, ErrInvalidToken
	}
	inviter, err := s.store.GetMembership(ctx, inv.OrgID, inv.InvitedBy)
	if err != nil || !CanAssign(inviter.Role, inv.Role) && !(inviter.Role == RoleMember && s.leadMayInvite(ctx, Principal{UserID: inv.InvitedBy, OrgID: inv.OrgID}, inv.Role, inv.DepartmentID, inv.Lead)) {
		s.audit(ctx, inv.OrgID, "anonymous", "invitation.accept_refused", inv.ID, map[string]any{"reason": "inviter_lost_rights"})
		return nil, ErrInvalidToken
	}

	var newUser *User
	u, err := s.store.UserByEmail(ctx, inv.Email)
	switch {
	case errors.Is(err, ErrNotFound):
		name := strings.TrimSpace(in.Name)
		ve := &ValidationError{}
		if m := ValidateName(name, 1); m != "" {
			ve.add("name", m)
		}
		if m := ValidatePassword(in.Password, inv.Email); m != "" {
			ve.add("password", m)
		}
		if err := ve.orNil(); err != nil {
			return nil, err
		}
		h, err := s.hasher.Hash(in.Password)
		if err != nil {
			return nil, err
		}
		u = User{ID: uuid.NewString(), Email: inv.Email, Name: name, PasswordHash: h, CreatedAt: now, VerifiedAt: now}
		newUser = &u
	case err != nil:
		return nil, err
	default:
		// Linking an existing account: the token alone is not enough, the
		// person must also know that account's password (same lockout as login).
		if u.LockedUntil.After(now) {
			return nil, &LockedError{Until: u.LockedUntil}
		}
		ok, _, verr := s.hasher.Verify(in.Password, u.PasswordHash)
		if verr != nil || !ok {
			upd, ferr := s.store.RecordLoginFailure(ctx, u.ID, s.cfg.MaxFailedAttempts, s.cfg.LockDuration, now)
			if ferr == nil && upd.LockedUntil.After(now) {
				return nil, &LockedError{Until: upd.LockedUntil}
			}
			return nil, ErrInvalidCredentials
		}
	}
	m := Membership{OrgID: inv.OrgID, UserID: u.ID, Role: inv.Role, CreatedAt: now}
	if inv.Kind == KindAuditor {
		m.Role = RoleViewer // an auditor only reads: the membership is born read-only
	}
	// The kind (sponsor, end date) is recorded BEFORE the membership exists: the access gate reads it on the very first
	// request, so there is no instant in which the person is served as a plain employee. If it cannot be recorded, nobody joins.
	if inv.NonEmployee() || inv.EndsAt != nil {
		if s.kindProvision == nil {
			s.audit(ctx, inv.OrgID, "anonymous", "invitation.accept_refused", inv.ID, map[string]any{"reason": "kind_unavailable"})
			return nil, ErrInvalidToken
		}
		if err := s.kindProvision(ctx, inv.OrgID, u.ID, m.Role, inv); err != nil {
			s.audit(ctx, inv.OrgID, "anonymous", "invitation.accept_refused", inv.ID, map[string]any{"reason": "kind_refused"})
			ve := &ValidationError{}
			ve.add("invitation", err.Error())
			return nil, ve
		}
	}
	if err := s.store.AcceptInvitation(ctx, hash, newUser, m, now); err != nil {
		return nil, err
	}
	s.profileFromInvitation(ctx, inv, u.ID)
	s.recordConsent(ctx, inv.OrgID, u.ID, "", ViaInvitation, in.LegalVersion)
	s.audit(ctx, inv.OrgID, u.ID, "invitation.accepted", inv.ID, map[string]any{"role": inv.Role, "new_user": newUser != nil, "invited_by": inv.InvitedBy})
	// Joined either way, but the session follows the same rules as a password login: an organization that enforces
	// single sign-on or requires a second factor gets them here too (a new account has no factor yet, so it is sent to
	// enrolment), and an existing second factor is still asked for.
	if err := s.enforcePolicy(ctx, u, m, true); err != nil {
		return nil, err
	}
	if err := s.mfaGate(ctx, u, inv.OrgID); err != nil {
		return nil, err
	}
	return s.issueSession(ctx, u, m, uuid.NewString(), meta)
}

// audit forwards an event to the configured audit sink (no-op without one).
// Details never carry secrets, tokens or full e-mail addresses.
func (s *Service) audit(ctx context.Context, orgID, actor, action, entityID string, details map[string]any) {
	if s.cfg.Audit != nil {
		s.cfg.Audit(ctx, AuditEvent{OrgID: orgID, Actor: actor, Action: action, Entity: "invitation", EntityID: entityID, Details: details})
	}
}

// AuditEvent is what the auth module reports to the application audit trail.
type AuditEvent struct {
	OrgID    string
	Actor    string
	Action   string
	Entity   string
	EntityID string
	Details  map[string]any
}

func emailDomain(email string) string {
	if i := strings.LastIndexByte(email, '@'); i >= 0 {
		return email[i+1:]
	}
	return ""
}
