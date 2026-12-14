package auth

import (
	"context"
	"time"
)

// User is a global account. A user can belong to several organizations.
type User struct {
	ID             string
	Email          string // normalized (lowercase)
	Name           string
	PasswordHash   string
	FailedAttempts int
	LockedUntil    time.Time // zero when not locked
	CreatedAt      time.Time
	VerifiedAt     time.Time // zero until the address is verified
	TrialExpiresAt time.Time // zero for a normal account; a trial account stops working at this instant
}

// Org is the tenant created at registration.
type Org struct {
	ID        string
	Name      string
	Slug      string
	BudgetUSD float64
}

// Membership links a user to an organization with a role.
type Membership struct {
	OrgID     string
	UserID    string
	Role      Role
	CreatedAt time.Time
	// Functions (administrators): nil = not narrowed yet, the administrator holds every function.
	Functions []Function
}

// Member is a membership joined with the user's public data.
type Member struct {
	UserID    string    `json:"user_id"`
	Email     string    `json:"email"`
	Name      string    `json:"name"`
	Role      Role      `json:"role"`
	CreatedAt time.Time `json:"created_at"`
	// Functions are the effective functions (all for the owner, the assigned ones for an administrator).
	Functions []Function `json:"functions"`
}

// RefreshToken is the persisted (hashed) form of a refresh token. Tokens
// rotate on every use; all tokens of a login share a FamilyID so that reuse
// of an already-rotated token revokes the whole family.
type RefreshToken struct {
	ID         string
	UserID     string
	OrgID      string
	FamilyID   string
	TokenHash  string
	ExpiresAt  time.Time
	CreatedAt  time.Time
	RevokedAt  time.Time // zero when active
	ReplacedBy string
	UserAgent  string
	IP         string
}

// Store is the persistence port of the auth module. All methods must be safe
// for concurrent use. Implementations: MemoryStore (tests), PGStore (Postgres).
type Store interface {
	// CreateAccount atomically creates the organization, the user and the
	// owner membership. Returns ErrEmailTaken or ErrSlugTaken on conflicts.
	CreateAccount(ctx context.Context, u User, o Org, m Membership) error

	// CreateUser inserts a bare account with no organization (federated sign-in and SCIM). ErrEmailTaken on a duplicate.
	CreateUser(ctx context.Context, u User) error
	UserByEmail(ctx context.Context, email string) (User, error) // ErrNotFound
	UserByID(ctx context.Context, id string) (User, error)       // ErrNotFound
	// OrgName returns the display name of an organization (ErrNotFound).
	OrgName(ctx context.Context, orgID string) (string, error)

	MembershipsOf(ctx context.Context, userID string) ([]Membership, error) // oldest first
	GetMembership(ctx context.Context, orgID, userID string) (Membership, error)
	ListMembers(ctx context.Context, orgID string) ([]Member, error)
	AddMembership(ctx context.Context, m Membership) error // ErrAlreadyMember
	// SetMemberRole changes a role; ErrNotFound, or ErrLastOwner when it
	// would leave the organization without an owner (atomic).
	SetMemberRole(ctx context.Context, orgID, userID string, role Role) error
	// SetMemberFunctions stores the functions of an administrator (ErrNotFound without membership).
	SetMemberFunctions(ctx context.Context, orgID, userID string, fns []Function) error
	// RemoveMember deletes a membership; ErrNotFound or ErrLastOwner (atomic).
	RemoveMember(ctx context.Context, orgID, userID string) error

	// RecordLoginFailure atomically increments the failure counter (resetting
	// it first if a previous lock already expired) and locks the account for
	// lockFor once max failures are reached. Returns the updated user.
	RecordLoginFailure(ctx context.Context, userID string, max int, lockFor time.Duration, now time.Time) (User, error)
	ResetLoginFailures(ctx context.Context, userID string) error
	UpdatePasswordHash(ctx context.Context, userID, hash string) error

	SaveRefreshToken(ctx context.Context, t RefreshToken) error
	// RotateRefreshToken atomically consumes the token with hash oldHash and
	// stores next, inheriting UserID, OrgID and FamilyID from the consumed
	// token (the caller only fills ID, TokenHash, ExpiresAt, CreatedAt,
	// UserAgent and IP). Returns the consumed token. Errors: ErrInvalidToken (unknown), ErrTokenExpired, and
	// ErrTokenReuse (token was already rotated/revoked; its family is revoked).
	// grace > 0: a token ROTATED (not logged out) at most grace ago is a benign race (two tabs, a reload in the middle of
	// a refresh): next is stored as a sibling in the same family and nothing is revoked.
	RotateRefreshToken(ctx context.Context, oldHash string, next RefreshToken, now time.Time, grace time.Duration) (RefreshToken, error)
	// RevokeFamilyOf revokes every token in the family of the given token
	// hash. Unknown tokens are ignored (idempotent logout).
	RevokeFamilyOf(ctx context.Context, tokenHash string, now time.Time) error
	RevokeUserTokens(ctx context.Context, userID string, now time.Time) error
	RevokeOrgUserTokens(ctx context.Context, orgID, userID string, now time.Time) error

	// Invitations. CreateInvitation revokes any other pending invitation for
	// the same e-mail in the same organization.
	CreateInvitation(ctx context.Context, inv Invitation, now time.Time) error
	ListInvitations(ctx context.Context, orgID string) ([]Invitation, error) // newest first
	GetInvitation(ctx context.Context, orgID, id string) (Invitation, error) // ErrNotFound
	// RevokeInvitation revokes a pending invitation; ErrNotFound if it is not pending.
	RevokeInvitation(ctx context.Context, orgID, id string, now time.Time) error
	// InvitationByTokenHash finds an invitation in any organization (ErrNotFound).
	InvitationByTokenHash(ctx context.Context, tokenHash string) (Invitation, error)
	// AcceptInvitation atomically re-checks that the invitation is still
	// pending and unexpired (ErrInvalidToken / ErrTokenExpired), creates
	// newUser when not nil (ErrEmailTaken), adds the membership
	// (ErrAlreadyMember) and marks the invitation accepted by m.UserID.
	AcceptInvitation(ctx context.Context, tokenHash string, newUser *User, m Membership, now time.Time) error

	// One-time e-mail tokens (address verification and password reset; EmailVerification.Purpose says which).
	// CreateEmailVerification invalidates the user's other pending tokens OF THE SAME PURPOSE.
	CreateEmailVerification(ctx context.Context, v EmailVerification) error
	// ConsumeEmailVerification atomically uses the token: ErrInvalidToken (unknown, already used or another purpose) or
	// ErrTokenExpired; otherwise it marks the user verified (if not yet) and returns the user.
	ConsumeEmailVerification(ctx context.Context, tokenHash, purpose string, now time.Time) (User, error)
	// PeekEmailToken checks a token like ConsumeEmailVerification but changes nothing; it returns the user.
	PeekEmailToken(ctx context.Context, tokenHash, purpose string, now time.Time) (User, error)

	// CreateOrg creates an organization and the first membership of an EXISTING user (a person who registered to join
	// their company by domain but was not let in). ErrSlugTaken on a slug conflict.
	CreateOrg(ctx context.Context, o Org, m Membership) error
	// Team sign-up (profiles.go). GetOrgSetup / GetMemberProfile / TakeSignupIntent return ErrNotFound.
	PutOrgSetup(ctx context.Context, s OrgSetup) error // upsert
	GetOrgSetup(ctx context.Context, orgID string) (OrgSetup, error)
	MarkOrgSetupDone(ctx context.Context, orgID string, at time.Time) error // ErrNotFound without a setup row
	PutMemberProfile(ctx context.Context, p MemberProfile) error            // upsert by (org, user)
	GetMemberProfile(ctx context.Context, orgID, userID string) (MemberProfile, error)
	ListMemberProfiles(ctx context.Context, orgID string) ([]MemberProfile, error)
	PutSignupIntent(ctx context.Context, in SignupIntent) error // upsert by user
	// Proof of consent (consent.go): append-only; the list is newest first.
	PutLegalAcceptance(ctx context.Context, a LegalAcceptance) error
	ListLegalAcceptances(ctx context.Context, orgID, userID string) ([]LegalAcceptance, error)
	// TakeSignupIntent returns the intent and deletes it (single use).
	TakeSignupIntent(ctx context.Context, userID string) (SignupIntent, error)

	// Two-factor authentication. GetMFA returns ErrNotFound when the user never started enrolment.
	GetMFA(ctx context.Context, userID string) (MFARecord, error)
	SaveMFA(ctx context.Context, r MFARecord) error // upsert
	// UseMFAStep records an accepted TOTP step; false when that step (or a later one) was already used.
	UseMFAStep(ctx context.Context, userID string, step int64) (bool, error)
	// ConsumeRecoveryCode removes a recovery-code hash; false when it is not (or no longer) there.
	ConsumeRecoveryCode(ctx context.Context, userID, codeHash string) (bool, error)
	DeleteMFA(ctx context.Context, userID string) error
}
