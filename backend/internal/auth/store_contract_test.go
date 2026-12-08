package auth

import (
	"errors"
	"testing"
	"time"

	"github.com/google/uuid"
)

// storeContract is run against every Store implementation (memory always,
// Postgres when TEST_DATABASE_URL is set; see pg_integration_test.go).
func storeContract(t *testing.T, st Store) {
	t.Helper()
	now := time.Now().UTC().Truncate(time.Second)
	mkAccount := func(email, slug string) (User, Org, Membership) {
		u := User{ID: uuid.NewString(), Email: email, Name: "N", PasswordHash: "hash", CreatedAt: now}
		o := Org{ID: uuid.NewString(), Name: "Org", Slug: slug}
		return u, o, Membership{OrgID: o.ID, UserID: u.ID, Role: RoleOwner, CreatedAt: now}
	}
	slug := "s-" + randomHex(4)
	u1, o1, m1 := mkAccount("c1-"+randomHex(3)+"@example.com", slug)
	if err := st.CreateAccount(bg, u1, o1, m1); err != nil {
		t.Fatalf("CreateAccount: %v", err)
	}
	// Conflicts.
	u2, o2, m2 := mkAccount(u1.Email, "s-"+randomHex(4))
	if err := st.CreateAccount(bg, u2, o2, m2); !errors.Is(err, ErrEmailTaken) {
		t.Fatalf("duplicate email: %v", err)
	}
	u3, o3, m3 := mkAccount("c3-"+randomHex(3)+"@example.com", slug)
	if err := st.CreateAccount(bg, u3, o3, m3); !errors.Is(err, ErrSlugTaken) {
		t.Fatalf("duplicate slug: %v", err)
	}
	// Failed creations leave nothing behind.
	if _, err := st.UserByID(bg, u3.ID); !errors.Is(err, ErrNotFound) {
		t.Fatalf("partial account persisted: %v", err)
	}
	if _, err := st.GetMembership(bg, o3.ID, u3.ID); !errors.Is(err, ErrNotFound) {
		t.Fatalf("partial membership persisted: %v", err)
	}

	got, err := st.UserByEmail(bg, u1.Email)
	if err != nil || got.ID != u1.ID || got.PasswordHash != "hash" || got.FailedAttempts != 0 || !got.LockedUntil.IsZero() {
		t.Fatalf("UserByEmail: %+v %v", got, err)
	}
	if _, err := st.UserByEmail(bg, "nobody@example.com"); !errors.Is(err, ErrNotFound) {
		t.Fatal(err)
	}

	if name, err := st.OrgName(bg, o1.ID); err != nil || name != "Org" {
		t.Fatalf("OrgName: %q %v", name, err)
	}
	if _, err := st.OrgName(bg, uuid.NewString()); !errors.Is(err, ErrNotFound) {
		t.Fatalf("OrgName missing: %v", err)
	}

	// Memberships / roles / last owner.
	ua, oa, ma := mkAccount("c4-"+randomHex(3)+"@example.com", "s-"+randomHex(4))
	if err := st.CreateAccount(bg, ua, oa, ma); err != nil {
		t.Fatal(err)
	}
	if err := st.AddMembership(bg, Membership{OrgID: o1.ID, UserID: ua.ID, Role: RoleViewer, CreatedAt: now.Add(time.Second)}); err != nil {
		t.Fatalf("AddMembership: %v", err)
	}
	if err := st.AddMembership(bg, Membership{OrgID: o1.ID, UserID: ua.ID, Role: RoleAdmin, CreatedAt: now}); !errors.Is(err, ErrAlreadyMember) {
		t.Fatalf("dup membership: %v", err)
	}
	if err := st.AddMembership(bg, Membership{OrgID: o1.ID, UserID: uuid.NewString(), Role: RoleViewer, CreatedAt: now}); !errors.Is(err, ErrNotFound) {
		t.Fatalf("membership for unknown user: %v", err)
	}
	ms, _ := st.MembershipsOf(bg, ua.ID)
	if len(ms) != 2 || ms[0].OrgID != oa.ID || ms[1].OrgID != o1.ID {
		t.Fatalf("MembershipsOf ordering: %+v", ms)
	}
	members, _ := st.ListMembers(bg, o1.ID)
	if len(members) != 2 {
		t.Fatalf("ListMembers: %+v", members)
	}
	for _, m := range members {
		if m.Email == "" || m.Role == "" {
			t.Fatalf("incomplete member %+v", m)
		}
	}
	if err := st.SetMemberRole(bg, o1.ID, u1.ID, RoleAdmin); !errors.Is(err, ErrLastOwner) {
		t.Fatalf("demote last owner: %v", err)
	}
	if err := st.RemoveMember(bg, o1.ID, u1.ID); !errors.Is(err, ErrLastOwner) {
		t.Fatalf("remove last owner: %v", err)
	}
	if err := st.SetMemberRole(bg, o1.ID, ua.ID, RoleOwner); err != nil {
		t.Fatal(err)
	}
	if err := st.SetMemberRole(bg, o1.ID, u1.ID, RoleAdmin); err != nil {
		t.Fatalf("demote with 2 owners: %v", err)
	}
	if err := st.SetMemberRole(bg, o1.ID, uuid.NewString(), RoleAdmin); !errors.Is(err, ErrNotFound) {
		t.Fatalf("set role on unknown: %v", err)
	}
	// Roles in another org are untouched.
	if m, _ := st.GetMembership(bg, oa.ID, ua.ID); m.Role != RoleOwner {
		t.Fatal("other org changed")
	}
	if err := st.RemoveMember(bg, o1.ID, u1.ID); err != nil {
		t.Fatal(err)
	}
	if err := st.RemoveMember(bg, o1.ID, u1.ID); !errors.Is(err, ErrNotFound) {
		t.Fatalf("double remove: %v", err)
	}

	// Lockout counters.
	for i := 1; i <= 3; i++ {
		u, err := st.RecordLoginFailure(bg, ua.ID, 3, time.Minute, now)
		if err != nil || u.FailedAttempts != i {
			t.Fatalf("failure %d: %+v %v", i, u, err)
		}
		if locked := u.LockedUntil.After(now); locked != (i == 3) {
			t.Fatalf("failure %d: locked=%v", i, locked)
		}
	}
	u, _ := st.RecordLoginFailure(bg, ua.ID, 3, time.Minute, now.Add(2*time.Minute)) // lock expired
	if u.FailedAttempts != 1 || u.LockedUntil.After(now.Add(2*time.Minute)) {
		t.Fatalf("after expiry: %+v", u)
	}
	if err := st.ResetLoginFailures(bg, ua.ID); err != nil {
		t.Fatal(err)
	}
	if u, _ := st.UserByID(bg, ua.ID); u.FailedAttempts != 0 || !u.LockedUntil.IsZero() {
		t.Fatalf("reset: %+v", u)
	}
	if err := st.UpdatePasswordHash(bg, ua.ID, "newhash"); err != nil {
		t.Fatal(err)
	}
	if u, _ := st.UserByID(bg, ua.ID); u.PasswordHash != "newhash" {
		t.Fatal("hash not updated")
	}

	// Refresh tokens.
	tok := func(user, org, family string, ttl time.Duration) RefreshToken {
		return RefreshToken{ID: uuid.NewString(), UserID: user, OrgID: org, FamilyID: family,
			TokenHash: randomHex(16), ExpiresAt: now.Add(ttl), CreatedAt: now}
	}
	fam := uuid.NewString()
	t0 := tok(ua.ID, oa.ID, fam, time.Hour)
	if err := st.SaveRefreshToken(bg, t0); err != nil {
		t.Fatal(err)
	}
	// Grace: a rotated token presented again within the window gets a sibling; nothing is revoked.
	famG := uuid.NewString()
	g0 := tok(ua.ID, oa.ID, famG, time.Hour)
	if err := st.SaveRefreshToken(bg, g0); err != nil {
		t.Fatal(err)
	}
	ga := RefreshToken{ID: uuid.NewString(), TokenHash: randomHex(16), ExpiresAt: now.Add(time.Hour), CreatedAt: now}
	if _, err := st.RotateRefreshToken(bg, g0.TokenHash, ga, now, 20*time.Second); err != nil {
		t.Fatalf("grace rotate: %v", err)
	}
	gb := RefreshToken{ID: uuid.NewString(), TokenHash: randomHex(16), ExpiresAt: now.Add(time.Hour), CreatedAt: now}
	if got, err := st.RotateRefreshToken(bg, g0.TokenHash, gb, now.Add(5*time.Second), 20*time.Second); err != nil || got.FamilyID != famG {
		t.Fatalf("a replay within grace must get a sibling: %+v %v", got, err)
	}
	for _, x := range []RefreshToken{ga, gb} { // both siblings alive
		if _, err := st.RotateRefreshToken(bg, x.TokenHash, RefreshToken{ID: uuid.NewString(), TokenHash: randomHex(16), ExpiresAt: now.Add(time.Hour), CreatedAt: now}, now.Add(6*time.Second), 20*time.Second); err != nil {
			t.Fatalf("sibling must stay alive: %v", err)
		}
	}
	if _, err := st.RotateRefreshToken(bg, g0.TokenHash, RefreshToken{ID: uuid.NewString(), TokenHash: randomHex(16), ExpiresAt: now.Add(time.Hour)}, now.Add(time.Minute), 20*time.Second); !errors.Is(err, ErrTokenReuse) {
		t.Fatalf("a replay after grace is reuse: %v", err)
	}

	next1 := RefreshToken{ID: uuid.NewString(), TokenHash: randomHex(16), ExpiresAt: now.Add(time.Hour), CreatedAt: now}
	old, err := st.RotateRefreshToken(bg, t0.TokenHash, next1, now, 0)
	if err != nil || old.UserID != ua.ID || old.OrgID != oa.ID || old.FamilyID != fam {
		t.Fatalf("rotate: %+v %v", old, err)
	}
	next2 := RefreshToken{ID: uuid.NewString(), TokenHash: randomHex(16), ExpiresAt: now.Add(time.Hour), CreatedAt: now}
	got1, err := st.RotateRefreshToken(bg, next1.TokenHash, next2, now, 0) // proves next1 inherited identity
	if err != nil || got1.FamilyID != fam || got1.UserID != ua.ID || got1.OrgID != oa.ID {
		t.Fatalf("rotate #2: %+v %v", got1, err)
	}
	// Replay of t0 -> reuse; whole family (including next2) dies.
	if _, err := st.RotateRefreshToken(bg, t0.TokenHash, RefreshToken{ID: uuid.NewString(), TokenHash: randomHex(16), ExpiresAt: now.Add(time.Hour)}, now, 0); !errors.Is(err, ErrTokenReuse) {
		t.Fatalf("replay: %v", err)
	}
	if _, err := st.RotateRefreshToken(bg, next2.TokenHash, RefreshToken{ID: uuid.NewString(), TokenHash: randomHex(16), ExpiresAt: now.Add(time.Hour)}, now, 0); !errors.Is(err, ErrTokenReuse) {
		t.Fatalf("family should be revoked: %v", err)
	}
	if _, err := st.RotateRefreshToken(bg, "unknown", RefreshToken{ID: uuid.NewString(), TokenHash: randomHex(16)}, now, 0); !errors.Is(err, ErrInvalidToken) {
		t.Fatalf("unknown: %v", err)
	}
	exp := tok(ua.ID, oa.ID, uuid.NewString(), time.Minute)
	st.SaveRefreshToken(bg, exp)
	if _, err := st.RotateRefreshToken(bg, exp.TokenHash, RefreshToken{ID: uuid.NewString(), TokenHash: randomHex(16), ExpiresAt: now.Add(time.Hour)}, now.Add(time.Hour), 0); !errors.Is(err, ErrTokenExpired) {
		t.Fatalf("expired: %v", err)
	}

	// Bulk revocation.
	a1, a2, b1 := tok(ua.ID, oa.ID, uuid.NewString(), time.Hour), tok(ua.ID, o1.ID, uuid.NewString(), time.Hour), tok(u1.ID, o1.ID, uuid.NewString(), time.Hour)
	for _, x := range []RefreshToken{a1, a2, b1} {
		st.SaveRefreshToken(bg, x)
	}
	revoked := func(x RefreshToken) bool {
		_, err := st.RotateRefreshToken(bg, x.TokenHash, RefreshToken{ID: uuid.NewString(), TokenHash: randomHex(16), ExpiresAt: now.Add(time.Hour)}, now, 0)
		return errors.Is(err, ErrTokenReuse)
	}
	if err := st.RevokeOrgUserTokens(bg, o1.ID, ua.ID, now); err != nil {
		t.Fatal(err)
	}
	if !revoked(a2) {
		t.Fatal("a2 should be revoked")
	}
	if err := st.RevokeFamilyOf(bg, a1.TokenHash, now); err != nil {
		t.Fatal(err)
	}
	if !revoked(a1) {
		t.Fatal("a1 should be revoked")
	}
	if err := st.RevokeFamilyOf(bg, "nope", now); err != nil {
		t.Fatal("unknown family revoke must be a no-op")
	}
	if err := st.RevokeUserTokens(bg, u1.ID, now); err != nil {
		t.Fatal(err)
	}
	if !revoked(b1) {
		t.Fatal("b1 should be revoked")
	}
}

// emailAndTrialContract covers the e-mail verification tokens and the trial-expiry column (memory and Postgres alike).
func emailAndTrialContract(t *testing.T, st Store) {
	t.Helper()
	now := time.Now().UTC().Truncate(time.Second)
	exp := now.Add(24 * time.Hour)
	mk := func(trial time.Time) User {
		u := User{ID: uuid.NewString(), Email: "v-" + randomHex(4) + "@example.com", Name: "N", PasswordHash: "h", CreatedAt: now, TrialExpiresAt: trial}
		o := Org{ID: uuid.NewString(), Name: "Org", Slug: "v-" + randomHex(4)}
		if err := st.CreateAccount(bg, u, o, Membership{OrgID: o.ID, UserID: u.ID, Role: RoleOwner, CreatedAt: now}); err != nil {
			t.Fatalf("CreateAccount: %v", err)
		}
		return u
	}
	// A normal account starts unverified and not a trial; a trial keeps its expiry through the store.
	u := mk(time.Time{})
	if got, _ := st.UserByID(bg, u.ID); !got.VerifiedAt.IsZero() || !got.TrialExpiresAt.IsZero() {
		t.Fatalf("new account: %+v", got)
	}
	tr := mk(exp)
	if got, _ := st.UserByEmail(bg, tr.Email); !got.TrialExpiresAt.Equal(exp) {
		t.Fatalf("trial expiry lost: %v", got.TrialExpiresAt)
	}

	// Tokens: unknown, valid (once), replaced by a newer one, expired.
	if _, err := st.ConsumeEmailVerification(bg, hashToken("nope"), "verify", now); !errors.Is(err, ErrInvalidToken) {
		t.Fatalf("unknown token: %v", err)
	}
	h1 := hashToken("t1-" + randomHex(4))
	if err := st.CreateEmailVerification(bg, EmailVerification{TokenHash: h1, UserID: u.ID, ExpiresAt: now.Add(time.Hour), CreatedAt: now}); err != nil {
		t.Fatal(err)
	}
	h2 := hashToken("t2-" + randomHex(4))
	if err := st.CreateEmailVerification(bg, EmailVerification{TokenHash: h2, UserID: u.ID, ExpiresAt: now.Add(time.Hour), CreatedAt: now}); err != nil {
		t.Fatal(err)
	}
	if _, err := st.ConsumeEmailVerification(bg, h1, "verify", now); !errors.Is(err, ErrInvalidToken) {
		t.Fatalf("a replaced token must be dead: %v", err)
	}
	got, err := st.ConsumeEmailVerification(bg, h2, "verify", now)
	if err != nil || got.ID != u.ID || got.VerifiedAt.IsZero() {
		t.Fatalf("consume: %+v %v", got, err)
	}
	if again, _ := st.UserByID(bg, u.ID); again.VerifiedAt.IsZero() {
		t.Fatal("the user must stay verified")
	}
	if _, err := st.ConsumeEmailVerification(bg, h2, "verify", now); !errors.Is(err, ErrInvalidToken) {
		t.Fatalf("second use: %v", err)
	}
	h3 := hashToken("t3-" + randomHex(4))
	_ = st.CreateEmailVerification(bg, EmailVerification{TokenHash: h3, UserID: tr.ID, ExpiresAt: now.Add(time.Minute), CreatedAt: now})
	if _, err := st.ConsumeEmailVerification(bg, h3, "verify", now.Add(2*time.Minute)); !errors.Is(err, ErrTokenExpired) {
		t.Fatalf("expired token: %v", err)
	}

	// Purposes: a reset token is invisible to the verify purpose, a new token retires only its own purpose, and Peek changes nothing.
	hr := hashToken("r1-" + randomHex(4))
	if err := st.CreateEmailVerification(bg, EmailVerification{TokenHash: hr, UserID: tr.ID, Purpose: "reset", ExpiresAt: now.Add(time.Hour), CreatedAt: now}); err != nil {
		t.Fatal(err)
	}
	hv := hashToken("v-" + randomHex(4))
	if err := st.CreateEmailVerification(bg, EmailVerification{TokenHash: hv, UserID: tr.ID, Purpose: "verify", ExpiresAt: now.Add(time.Hour), CreatedAt: now}); err != nil {
		t.Fatal(err)
	}
	if _, err := st.ConsumeEmailVerification(bg, hr, "verify", now); !errors.Is(err, ErrInvalidToken) {
		t.Fatalf("a reset token must not be usable as a verify token: %v", err)
	}
	if got, err := st.PeekEmailToken(bg, hr, "reset", now); err != nil || got.ID != tr.ID {
		t.Fatalf("peek: %+v %v", got, err)
	}
	if got, err := st.PeekEmailToken(bg, hr, "reset", now); err != nil || got.ID != tr.ID {
		t.Fatalf("peek must not consume: %v", err)
	}
	if _, err := st.ConsumeEmailVerification(bg, hr, "reset", now); err != nil {
		t.Fatalf("consume reset: %v", err)
	}
	if _, err := st.PeekEmailToken(bg, hr, "reset", now); !errors.Is(err, ErrInvalidToken) {
		t.Fatalf("a consumed token must not peek: %v", err)
	}
	if _, err := st.ConsumeEmailVerification(bg, hv, "verify", now); err != nil {
		t.Fatalf("the verify token must survive the reset: %v", err)
	}

	// Two-factor records.
	if _, err := st.GetMFA(bg, u.ID); !errors.Is(err, ErrNotFound) {
		t.Fatalf("no mfa yet: %v", err)
	}
	rec := MFARecord{UserID: u.ID, SecretEnc: "enc", EnabledAt: now, LastStep: 5, RecoveryHashes: []string{"a", "b", "c"}}
	if err := st.SaveMFA(bg, rec); err != nil {
		t.Fatal(err)
	}
	mrec, merr := st.GetMFA(bg, u.ID)
	if merr != nil || !mrec.Enabled() || mrec.SecretEnc != "enc" || mrec.LastStep != 5 || len(mrec.RecoveryHashes) != 3 {
		t.Fatalf("mfa round trip: %+v %v", mrec, merr)
	}
	if ok, _ := st.UseMFAStep(bg, u.ID, 5); ok {
		t.Fatal("the same step must be refused")
	}
	if ok, _ := st.UseMFAStep(bg, u.ID, 6); !ok {
		t.Fatal("a later step must be accepted")
	}
	if ok, _ := st.UseMFAStep(bg, u.ID, 6); ok {
		t.Fatal("and then only once")
	}
	if ok, _ := st.ConsumeRecoveryCode(bg, u.ID, "b"); !ok {
		t.Fatal("recovery code b")
	}
	if ok, _ := st.ConsumeRecoveryCode(bg, u.ID, "b"); ok {
		t.Fatal("recovery codes work once")
	}
	if g2, _ := st.GetMFA(bg, u.ID); len(g2.RecoveryHashes) != 2 {
		t.Fatalf("recovery hashes left: %v", g2.RecoveryHashes)
	}
	pending := MFARecord{UserID: u.ID, SecretEnc: "enc2"}
	if err := st.SaveMFA(bg, pending); err != nil {
		t.Fatal(err)
	}
	if g3, _ := st.GetMFA(bg, u.ID); g3.Enabled() || g3.SecretEnc != "enc2" || len(g3.RecoveryHashes) != 0 {
		t.Fatalf("restarting enrolment must reset the record: %+v", g3)
	}
	if err := st.DeleteMFA(bg, u.ID); err != nil {
		t.Fatal(err)
	}
	if _, err := st.GetMFA(bg, u.ID); !errors.Is(err, ErrNotFound) {
		t.Fatalf("deleted: %v", err)
	}
}

func TestMemoryStoreContract(t *testing.T) {
	st := NewMemoryStore()
	storeContract(t, st)
	emailAndTrialContract(t, st)
	functionsContract(t, st)
}

// functionsContract: the functions of an administrator round-trip, nil means "not narrowed", a role change resets them.
func functionsContract(t *testing.T, st Store) {
	t.Helper()
	now := time.Now().UTC().Truncate(time.Second)
	u := User{ID: uuid.NewString(), Email: "fn-" + randomHex(3) + "@example.com", Name: "N", PasswordHash: "hash", CreatedAt: now}
	o := Org{ID: uuid.NewString(), Name: "Org", Slug: "fn-" + randomHex(4)}
	if err := st.CreateAccount(bg, u, o, Membership{OrgID: o.ID, UserID: u.ID, Role: RoleOwner, CreatedAt: now}); err != nil {
		t.Fatal(err)
	}
	a := User{ID: uuid.NewString(), Email: "fa-" + randomHex(3) + "@example.com", Name: "A", PasswordHash: "hash", CreatedAt: now}
	if err := st.CreateUser(bg, a); err != nil {
		t.Fatal(err)
	}
	if err := st.AddMembership(bg, Membership{OrgID: o.ID, UserID: a.ID, Role: RoleAdmin, CreatedAt: now}); err != nil {
		t.Fatal(err)
	}
	m, _ := st.GetMembership(bg, o.ID, a.ID)
	if m.Functions != nil {
		t.Fatalf("a new administrator is not narrowed: %v", m.Functions)
	}
	if err := st.SetMemberFunctions(bg, o.ID, a.ID, []Function{FuncPlatform, FuncFinance}); err != nil {
		t.Fatal(err)
	}
	m, _ = st.GetMembership(bg, o.ID, a.ID)
	if len(m.Functions) != 2 || m.Functions[0] != FuncPlatform {
		t.Fatalf("functions: %v", m.Functions)
	}
	if err := st.SetMemberFunctions(bg, o.ID, a.ID, []Function{}); err != nil {
		t.Fatal(err)
	}
	if m, _ = st.GetMembership(bg, o.ID, a.ID); m.Functions == nil || len(m.Functions) != 0 {
		t.Fatalf("none must stay none, not unset: %#v", m.Functions)
	}
	ms, _ := st.MembershipsOf(bg, a.ID)
	if len(ms) != 1 || ms[0].Functions == nil {
		t.Fatalf("MembershipsOf drops the functions: %#v", ms)
	}
	if err := st.SetMemberRole(bg, o.ID, a.ID, RoleMember); err != nil {
		t.Fatal(err)
	}
	if m, _ = st.GetMembership(bg, o.ID, a.ID); m.Functions != nil {
		t.Fatalf("a role change must reset the functions: %v", m.Functions)
	}
	if err := st.SetMemberFunctions(bg, o.ID, "nobody", nil); !errors.Is(err, ErrNotFound) {
		t.Fatalf("unknown member: %v", err)
	}
}
