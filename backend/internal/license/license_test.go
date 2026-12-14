package license

import (
	"bytes"
	"context"
	"crypto/ed25519"
	"crypto/rand"
	"encoding/json"
	"testing"
	"time"
)

var t0 = time.Date(2027, 1, 15, 12, 0, 0, 0, time.UTC)

func keypair(t *testing.T) (ed25519.PublicKey, ed25519.PrivateKey) {
	t.Helper()
	pub, priv, err := ed25519.GenerateKey(rand.Reader)
	if err != nil {
		t.Fatal(err)
	}
	return pub, priv
}

func termLicense(until time.Time) Payload {
	return Payload{ID: "L-1", Customer: "Acme Corp", Edition: "enterprise", Seats: 500, Departments: 20,
		IssuedAt: until.AddDate(-1, 0, 0), ValidUntil: &until, GraceDays: 30}
}

func manager(t *testing.T, now *time.Time, pub ed25519.PublicKey) (*Manager, *MemStore) {
	st := &MemStore{}
	return &Manager{Mode: ModeOnPrem, Keys: KeySet{"k1": pub}, Store: st, Now: func() time.Time { return *now }}, st
}

func TestSignVerifyRoundTrip(t *testing.T) {
	pub, priv := keypair(t)
	raw, err := Sign(priv, "k1", termLicense(t0.AddDate(1, 0, 0)))
	if err != nil {
		t.Fatal(err)
	}
	l, err := Verify(raw, KeySet{"k1": pub})
	if err != nil || l.Customer != "Acme Corp" || l.Seats != 500 {
		t.Fatalf("verify: %v %+v", err, l)
	}
}

// ---- forged and edited licenses ----

func TestEditedPayloadIsRejected(t *testing.T) {
	pub, priv := keypair(t)
	raw, _ := Sign(priv, "k1", termLicense(t0.AddDate(0, 1, 0)))
	var env Envelope
	_ = json.Unmarshal(raw, &env)
	body, _ := enc.DecodeString(env.Payload)
	var p Payload
	_ = json.Unmarshal(body, &p)
	far := t0.AddDate(50, 0, 0)
	p.ValidUntil, p.Seats = &far, 100000 // the customer "extends" the license by hand
	nb, _ := json.Marshal(p)
	env.Payload = enc.EncodeToString(nb)
	forged, _ := json.Marshal(env)
	if _, err := Verify(forged, KeySet{"k1": pub}); err != ErrBadSig {
		t.Fatalf("edited license must fail the signature, got %v", err)
	}
}

func TestEditedBytesAnywhereAreRejected(t *testing.T) {
	pub, priv := keypair(t)
	raw, _ := Sign(priv, "k1", termLicense(t0.AddDate(0, 1, 0)))
	var env Envelope
	_ = json.Unmarshal(raw, &env)
	sig, _ := enc.DecodeString(env.Sig)
	sig[0] ^= 1
	env.Sig = enc.EncodeToString(sig)
	bad, _ := json.Marshal(env)
	if _, err := Verify(bad, KeySet{"k1": pub}); err == nil {
		t.Fatal("a flipped signature bit must not verify")
	}
}

func TestSignedByAnotherKeyIsRejected(t *testing.T) {
	pub, _ := keypair(t)
	_, attacker := keypair(t)
	raw, _ := Sign(attacker, "k1", termLicense(t0.AddDate(10, 0, 0))) // right kid, wrong private key
	if _, err := Verify(raw, KeySet{"k1": pub}); err != ErrBadSig {
		t.Fatalf("got %v", err)
	}
	raw, _ = Sign(attacker, "evil", termLicense(t0.AddDate(10, 0, 0))) // unknown kid
	if _, err := Verify(raw, KeySet{"k1": pub}); err != ErrNoKey {
		t.Fatalf("got %v", err)
	}
}

func TestSignatureForAnotherPurposeIsNotALicense(t *testing.T) {
	pub, priv := keypair(t)
	p := termLicense(t0.AddDate(1, 0, 0))
	p.Version = 1
	body, _ := json.Marshal(p)
	sig := ed25519.Sign(priv, body) // same key, but without the domain tag (e.g. a signed release manifest)
	env, _ := json.Marshal(Envelope{Format: Format, KeyID: "k1", Payload: enc.EncodeToString(body), Sig: enc.EncodeToString(sig)})
	if _, err := Verify(env, KeySet{"k1": pub}); err != ErrBadSig {
		t.Fatalf("a signature made for another purpose must not validate as a license, got %v", err)
	}
}

func TestBuildWithoutKeysRefusesEverything(t *testing.T) {
	_, priv := keypair(t)
	raw, _ := Sign(priv, "k1", termLicense(t0.AddDate(1, 0, 0)))
	if _, err := Verify(raw, KeySet{}); err != ErrNoKey {
		t.Fatalf("got %v", err)
	}
	if _, err := Verify([]byte("not json"), KeySet{}); err != ErrMalformed {
		t.Fatalf("got %v", err)
	}
}

func TestInconsistentContentRefusedAtIssue(t *testing.T) {
	_, priv := keypair(t)
	bad := termLicense(t0)
	bad.ValidUntil = nil // a term license without an end
	if _, err := Sign(priv, "k1", bad); err == nil {
		t.Fatal("must refuse")
	}
	bad = termLicense(t0)
	bad.Modules = []string{"nope"}
	if _, err := Sign(priv, "k1", bad); err == nil {
		t.Fatal("unknown module must be refused")
	}
}

// ---- the life of a license ----

func TestStatesAroundExpiry(t *testing.T) {
	pub, priv := keypair(t)
	until := t0.AddDate(0, 3, 0)
	raw, _ := Sign(priv, "k1", termLicense(until))
	l, _ := Verify(raw, KeySet{"k1": pub})
	cases := []struct {
		at   time.Time
		want State
		ro   bool
	}{
		{until.AddDate(0, -6, 0), StateValid, false},
		{until.AddDate(0, 0, -59), StateExpiring, false},
		{until.AddDate(0, 0, 1), StateGrace, false}, // everything still works during grace
		{until.AddDate(0, 0, 30), StateGrace, false},
		{until.AddDate(0, 0, 31), StateExpired, true}, // read-only afterwards
		{until.AddDate(5, 0, 0), StateExpired, true},
	}
	for _, c := range cases {
		st := Evaluate(l, c.at, time.Time{})
		if st.State != c.want || st.ReadOnly != c.ro {
			t.Errorf("at %v: %s ro=%v, want %s ro=%v", c.at, st.State, st.ReadOnly, c.want, c.ro)
		}
	}
}

func TestPerpetualNeverLocksButReportsMaintenance(t *testing.T) {
	pub, priv := keypair(t)
	m := t0.AddDate(0, -2, 0)
	p := termLicense(t0)
	p.ValidUntil, p.Perpetual, p.MaintenanceUntil = nil, true, &m
	raw, _ := Sign(priv, "k1", p)
	l, _ := Verify(raw, KeySet{"k1": pub})
	st := Evaluate(l, t0.AddDate(30, 0, 0), t0) // 30 years later, build released after maintenance ended
	if st.ReadOnly || st.State != StateValid || !st.MaintenanceExpired {
		t.Fatalf("%+v", st)
	}
	if Evaluate(l, t0, m.AddDate(0, -1, 0)).MaintenanceExpired {
		t.Fatal("a build released inside the maintenance window is covered")
	}
}

// ---- expired license: read-only, never data loss ----

func TestExpiredIsReadOnlyAndNeverDeletes(t *testing.T) {
	pub, priv := keypair(t)
	until := t0.AddDate(0, 0, -100)
	raw, _ := Sign(priv, "k1", termLicense(until))
	now := t0
	m, st := manager(t, &now, pub)
	_ = st.SaveLicense(context.Background(), raw, "x")
	s := m.Refresh(context.Background())
	if s.State != StateExpired || !s.ReadOnly {
		t.Fatalf("%+v", s)
	}
	for _, c := range []struct {
		method, path string
		ok           bool
	}{
		{"GET", "/api/v1/drive/files", true},           // reading and exporting stay open
		{"GET", "/api/v1/audit/export", true},
		{"POST", "/api/v1/requests", false},            // nothing new can be written
		{"PUT", "/api/v1/settings/model-policy", false},
		{"DELETE", "/api/v1/agents/a1", false},         // nor deleted: no data loss path through the API
		{"POST", "/api/v1/auth/login", true},           // the way out stays open
		{"POST", "/api/v1/license", true},
	} {
		if got := m.Allowed(c.method, c.path); got != c.ok {
			t.Errorf("%s %s allowed=%v want %v", c.method, c.path, got, c.ok)
		}
	}
	// the stored file is untouched by the check
	if got, _ := st.LoadLicense(context.Background()); !bytes.Equal(got, raw) {
		t.Fatal("refresh must never modify the stored license")
	}
	// a renewal reopens everything at once
	renewed, _ := Sign(priv, "k1", func() Payload { p := termLicense(t0.AddDate(1, 0, 0)); p.ID = "L-2"; p.IssuedAt = t0; return p }())
	s, err := m.Upload(context.Background(), renewed, "admin")
	if err != nil || s.ReadOnly || s.State != StateValid {
		t.Fatalf("renewal: %v %+v", err, s)
	}
	if !m.Allowed("POST", "/api/v1/requests") {
		t.Fatal("writes must reopen after the renewal")
	}
}

func TestMissingLicenseOnPremIsReadOnlyHostedIsNot(t *testing.T) {
	pub, _ := keypair(t)
	now := t0
	m, _ := manager(t, &now, pub)
	if s := m.Refresh(context.Background()); s.State != StateMissing || !s.ReadOnly {
		t.Fatalf("%+v", s)
	}
	h := &Manager{Mode: ModeHosted, Now: func() time.Time { return now }}
	if s := h.Refresh(context.Background()); s.ReadOnly || !h.Allowed("POST", "/api/v1/requests") || !h.WithinSeats(1_000_000) {
		t.Fatalf("hosted must work without a license file: %+v", s)
	}
}

// ---- clock rollback ----

func TestClockRollbackDoesNotExtendALicense(t *testing.T) {
	pub, priv := keypair(t)
	until := t0.AddDate(0, 0, -45) // expired 45 days ago: past the 30 days of grace
	raw, _ := Sign(priv, "k1", termLicense(until))
	now := t0
	m, st := manager(t, &now, pub)
	_ = st.SaveLicense(context.Background(), raw, "x")
	if s := m.Refresh(context.Background()); s.State != StateExpired {
		t.Fatalf("setup: %+v", s)
	}
	now = until.AddDate(0, 0, -10) // the administrator sets the server clock back to before the end
	s := m.Refresh(context.Background())
	if s.State != StateExpired || !s.ReadOnly || !s.ClockRollback {
		t.Fatalf("a rolled-back clock must not reopen the license: %+v", s)
	}
}

func TestRollbackAcrossARestartIsRemembered(t *testing.T) {
	pub, priv := keypair(t)
	until := t0.AddDate(0, 0, -45)
	raw, _ := Sign(priv, "k1", termLicense(until))
	store := &MemStore{}
	_ = store.SaveLicense(context.Background(), raw, "x")
	now := t0
	m1 := &Manager{Mode: ModeOnPrem, Keys: KeySet{"k1": pub}, Store: store, Now: func() time.Time { return now }}
	m1.Refresh(context.Background())
	now = until.AddDate(0, 0, -5)
	m2 := &Manager{Mode: ModeOnPrem, Keys: KeySet{"k1": pub}, Store: store, Now: func() time.Time { return now }} // restart
	if s := m2.Refresh(context.Background()); !s.ReadOnly {
		t.Fatalf("restart must not forget the latest time seen: %+v", s)
	}
}

func TestWitnessCoversAWipedHighWaterMark(t *testing.T) {
	pub, priv := keypair(t)
	until := t0.AddDate(0, 0, -45)
	raw, _ := Sign(priv, "k1", termLicense(until))
	store := &MemStore{} // high-water mark wiped (fresh database row)...
	_ = store.SaveLicense(context.Background(), raw, "x")
	now := until.AddDate(0, 0, -5)
	m := &Manager{Mode: ModeOnPrem, Keys: KeySet{"k1": pub}, Store: store, Now: func() time.Time { return now },
		Witness: func(context.Context) time.Time { return t0 }} // ...but the audit trail still shows time t0
	if s := m.Refresh(context.Background()); !s.ReadOnly || !s.ClockRollback {
		t.Fatalf("%+v", s)
	}
}

func TestSmallClockDriftIsNotARollback(t *testing.T) {
	pub, priv := keypair(t)
	raw, _ := Sign(priv, "k1", termLicense(t0.AddDate(1, 0, 0)))
	now := t0
	m, st := manager(t, &now, pub)
	_ = st.SaveLicense(context.Background(), raw, "x")
	m.Refresh(context.Background())
	now = t0.Add(-time.Hour)
	if s := m.Refresh(context.Background()); s.ClockRollback || s.ReadOnly {
		t.Fatalf("NTP drift must not alarm: %+v", s)
	}
}

// ---- upload ----

func TestUploadRefusesForgeriesAndKeepsTheCurrentLicense(t *testing.T) {
	pub, priv := keypair(t)
	_, attacker := keypair(t)
	now := t0
	m, _ := manager(t, &now, pub)
	good, _ := Sign(priv, "k1", termLicense(t0.AddDate(1, 0, 0)))
	if _, err := m.Upload(context.Background(), good, "a"); err != nil {
		t.Fatal(err)
	}
	forged, _ := Sign(attacker, "k1", Payload{ID: "L-9", Customer: "Acme", IssuedAt: t0, Perpetual: true})
	if _, err := m.Upload(context.Background(), forged, "a"); err == nil {
		t.Fatal("forged license accepted")
	}
	if s := m.Status(); s.LicenseID != "L-1" || s.ReadOnly {
		t.Fatalf("the installed license must stay: %+v", s)
	}
}

func TestOlderLicenseCannotReplaceNewer(t *testing.T) {
	pub, priv := keypair(t)
	now := t0
	m, _ := manager(t, &now, pub)
	newer := termLicense(t0.AddDate(1, 0, 0))
	older := termLicense(t0.AddDate(9, 0, 0)) // an old, very generous license
	older.ID, older.IssuedAt = "L-OLD", t0.AddDate(-3, 0, 0)
	rn, _ := Sign(priv, "k1", newer)
	ro, _ := Sign(priv, "k1", older)
	_, _ = m.Upload(context.Background(), rn, "a")
	if _, err := m.Upload(context.Background(), ro, "a"); err != ErrOlder {
		t.Fatalf("got %v", err)
	}
}

func TestTamperedStoredLicenseBecomesInvalidReadOnly(t *testing.T) {
	pub, priv := keypair(t)
	raw, _ := Sign(priv, "k1", termLicense(t0.AddDate(1, 0, 0)))
	now := t0
	m, st := manager(t, &now, pub)
	var env Envelope
	_ = json.Unmarshal(raw, &env)
	b, _ := enc.DecodeString(env.Payload)
	env.Payload = enc.EncodeToString(bytes.Replace(b, []byte("Acme"), []byte("Acmf"), 1))
	edited, _ := json.Marshal(env)
	_ = st.SaveLicense(context.Background(), edited, "db-edit") // direct DB edit
	s := m.Refresh(context.Background())
	if s.State == StateValid && !s.ReadOnly {
		t.Fatalf("a tampered file must not grant anything: %+v", s)
	}
}

func TestBoundToAnotherInstallationIsRefused(t *testing.T) {
	pub, priv := keypair(t)
	p := termLicense(t0.AddDate(1, 0, 0))
	p.BoundTo = "install-A"
	raw, _ := Sign(priv, "k1", p)
	now := t0
	m, _ := manager(t, &now, pub)
	m.InstallID = "install-B"
	if _, err := m.Upload(context.Background(), raw, "a"); err != ErrWrongInstall {
		t.Fatalf("got %v", err)
	}
}

func TestSeatsDepartmentsAndModules(t *testing.T) {
	pub, priv := keypair(t)
	p := termLicense(t0.AddDate(1, 0, 0))
	p.Seats, p.Departments, p.Modules = 2, 1, []string{"core", "api"}
	raw, _ := Sign(priv, "k1", p)
	now := t0
	m, _ := manager(t, &now, pub)
	if _, err := m.Upload(context.Background(), raw, "a"); err != nil {
		t.Fatal(err)
	}
	if !m.WithinSeats(1) || m.WithinSeats(2) || !m.WithinDepartments(0) || m.WithinDepartments(1) {
		t.Fatal("limits not enforced")
	}
	if !m.Covers("api") || m.Covers("sso_scim") {
		t.Fatal("modules not enforced")
	}
}

func TestParseKeys(t *testing.T) {
	pub, _ := keypair(t)
	ks, err := ParseKeys("# c\n" + EncodeKey("k1", pub) + "\n")
	if err != nil || !bytes.Equal(ks["k1"], pub) {
		t.Fatalf("%v", err)
	}
	if _, err := ParseKeys("k1:AAAA"); err == nil {
		t.Fatal("short key accepted")
	}
	if ks, err := VendorKeys(); err != nil || len(ks) != 0 {
		t.Fatalf("the repository must not ship a trusted key: %v %v", ks, err)
	}
}
