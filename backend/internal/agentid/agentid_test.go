package agentid

import (
	"context"
	"crypto/ed25519"
	"crypto/rand"
	"encoding/json"
	"errors"
	"strings"
	"sync"
	"testing"
	"time"
)

type fakeDir struct {
	mu    sync.Mutex
	facts map[string]Facts // org|kind|id
}

func (d *fakeDir) set(org string, f Facts) {
	d.mu.Lock()
	defer d.mu.Unlock()
	if d.facts == nil {
		d.facts = map[string]Facts{}
	}
	d.facts[org+"|"+f.Kind+"|"+f.ID] = f
}

func (d *fakeDir) Facts(_ context.Context, org, kind, id string) (Facts, error) {
	d.mu.Lock()
	defer d.mu.Unlock()
	f, ok := d.facts[org+"|"+kind+"|"+id]
	if !ok {
		return Facts{}, ErrNotFound
	}
	return f, nil
}

type clock struct {
	mu sync.Mutex
	t  time.Time
}

func (c *clock) now() time.Time { c.mu.Lock(); defer c.mu.Unlock(); return c.t }
func (c *clock) add(d time.Duration) {
	c.mu.Lock()
	c.t = c.t.Add(d)
	c.mu.Unlock()
}

func setup(t *testing.T) (*Service, *fakeDir, *clock) {
	t.Helper()
	dir := &fakeDir{}
	clk := &clock{t: time.Date(2026, 12, 9, 10, 0, 0, 0, time.UTC)}
	for _, org := range []string{"org-a", "org-b"} {
		dir.set(org, Facts{ID: "ana", Kind: KindInternal, Name: "Ana", OfficeID: "of-fin", OfficeName: "Finanzas", OwnerID: "u-1", OwnerName: "Marta", Purpose: "Cuentas por pagar", Version: 3,
			Permissions: []string{"read_files", "send_email"}})
	}
	var audits []string
	_ = audits
	return New(Config{Store: NewMemStore(), Directory: dir, Now: clk.now}), dir, clk
}

func issue(t *testing.T, s *Service, org, aud, obo string) Credential {
	t.Helper()
	c, err := s.Issue(context.Background(), org, IssueRequest{Kind: KindInternal, Agent: "ana", Audience: aud, OnBehalfOf: obo})
	if err != nil {
		t.Fatalf("issue: %v", err)
	}
	return c
}

func TestIssueAndVerifyRoundTrip(t *testing.T) {
	s, _, _ := setup(t)
	ctx := context.Background()
	c := issue(t, s, "org-a", "conn-erp", "u-7")
	cl, err := s.Verify(ctx, "org-a", c.Token, VerifyOptions{Audience: "conn-erp"})
	if err != nil {
		t.Fatalf("verify: %v", err)
	}
	if cl.Sub != "agent:ana" || cl.OnBehalfOf != "u-7" || cl.Dept != "of-fin" || cl.Org != "org-a" || cl.Aud != "conn-erp" || cl.Ver != 3 {
		t.Fatalf("claims = %+v", cl)
	}
	if cl.Exp-cl.Iat > int64(MaxLifetime.Seconds()) {
		t.Fatalf("lifetime too long: %d", cl.Exp-cl.Iat)
	}
	if len(cl.Perms) != 2 {
		t.Fatalf("the receiver must learn the live permissions: %+v", cl.Perms)
	}
}

func TestCardSaysWhoTheAgentIs(t *testing.T) {
	s, _, _ := setup(t)
	issue(t, s, "org-a", "conn-erp", "u-7")
	card, err := s.Card(context.Background(), "org-a", KindInternal, "ana")
	if err != nil {
		t.Fatal(err)
	}
	if card.Subject != "agent:ana" || card.OwnerName != "Marta" || card.OfficeName != "Finanzas" || card.Version != 3 || card.State != StateActive ||
		card.Issued24h != 1 || card.KeyID == "" || !strings.HasPrefix(card.Fingerprint, "sha256:") || card.JWKSPath != "/.well-known/agent-jwks/org-a" {
		t.Fatalf("card = %+v", card)
	}
}

func TestExpiredCredentialIsRefused(t *testing.T) {
	s, _, clk := setup(t)
	c := issue(t, s, "org-a", "x", "")
	clk.add(DefaultLifetime + time.Second)
	if _, err := s.Verify(context.Background(), "org-a", c.Token, VerifyOptions{}); !errors.Is(err, ErrExpired) {
		t.Fatalf("expired = %v", err)
	}
}

func TestReplayOfAConsumedCredential(t *testing.T) {
	s, _, _ := setup(t)
	ctx := context.Background()
	c := issue(t, s, "org-a", "x", "")
	if _, err := s.Verify(ctx, "org-a", c.Token, VerifyOptions{Consume: true}); err != nil {
		t.Fatal(err)
	}
	if _, err := s.Verify(ctx, "org-a", c.Token, VerifyOptions{Consume: true}); !errors.Is(err, ErrReplay) {
		t.Fatalf("replay = %v", err)
	}
	// without Consume the receiver chose not to make it single use
	c2 := issue(t, s, "org-a", "x", "")
	for range 3 {
		if _, err := s.Verify(ctx, "org-a", c2.Token, VerifyOptions{}); err != nil {
			t.Fatal(err)
		}
	}
}

func TestConcurrentConsumeAdmitsExactlyOne(t *testing.T) {
	s, _, _ := setup(t)
	c := issue(t, s, "org-a", "x", "")
	var wg sync.WaitGroup
	var mu sync.Mutex
	ok := 0
	for range 20 {
		wg.Add(1)
		go func() {
			defer wg.Done()
			if _, err := s.Verify(context.Background(), "org-a", c.Token, VerifyOptions{Consume: true}); err == nil {
				mu.Lock()
				ok++
				mu.Unlock()
			}
		}()
	}
	wg.Wait()
	if ok != 1 {
		t.Fatalf("%d verifications consumed the same credential", ok)
	}
}

func TestAudienceMismatch(t *testing.T) {
	s, _, _ := setup(t)
	c := issue(t, s, "org-a", "conn-erp", "")
	if _, err := s.Verify(context.Background(), "org-a", c.Token, VerifyOptions{Audience: "conn-other"}); !errors.Is(err, ErrAudience) {
		t.Fatalf("audience = %v", err)
	}
}

func TestPausedOrRetiredAgentStopsAtOnce(t *testing.T) {
	s, dir, _ := setup(t)
	ctx := context.Background()
	c := issue(t, s, "org-a", "x", "")
	f, _ := dir.Facts(ctx, "org-a", KindInternal, "ana")
	f.Inactive = "paused"
	dir.set("org-a", f)
	if _, err := s.Verify(ctx, "org-a", c.Token, VerifyOptions{}); !errors.Is(err, ErrInactive) {
		t.Fatalf("paused agent verified: %v", err)
	}
	if _, err := s.Issue(ctx, "org-a", IssueRequest{Kind: KindInternal, Agent: "ana", Audience: "x"}); !errors.Is(err, ErrInactive) {
		t.Fatalf("a paused agent got a credential: %v", err)
	}
	card, _ := s.Card(ctx, "org-a", KindInternal, "ana")
	if card.State != StateSuspended || card.Reason != "paused" {
		t.Fatalf("card = %+v", card)
	}
	// retired for good: the directory does not know it any more
	delete(dir.facts, "org-a|agent|ana")
	if _, err := s.Verify(ctx, "org-a", c.Token, VerifyOptions{}); !errors.Is(err, ErrInactive) {
		t.Fatalf("retired agent verified: %v", err)
	}
	if _, err := s.Issue(ctx, "org-a", IssueRequest{Kind: KindInternal, Agent: "ana", Audience: "x"}); !errors.Is(err, ErrInactive) {
		t.Fatalf("a retired agent got a credential: %v", err)
	}
}

func TestResumedAgentDoesNotRevivePauseTimeCredentials(t *testing.T) {
	s, dir, _ := setup(t)
	ctx := context.Background()
	c := issue(t, s, "org-a", "x", "")
	// the pause revokes quietly (the API does it when the agent is paused)
	s.RevokeQuietly(ctx, "org-a", KindInternal, "ana", "paused")
	f, _ := dir.Facts(ctx, "org-a", KindInternal, "ana")
	dir.set("org-a", f) // resumed: it works again
	if _, err := s.Verify(ctx, "org-a", c.Token, VerifyOptions{}); !errors.Is(err, ErrRevoked) {
		t.Fatalf("an old credential came back to life: %v", err)
	}
	if _, err := s.Verify(ctx, "org-a", issue(t, s, "org-a", "x", "").Token, VerifyOptions{}); err != nil {
		t.Fatalf("a fresh credential must work: %v", err)
	}
}

func TestRevokeKillsEverythingIssuedBefore(t *testing.T) {
	s, _, _ := setup(t)
	ctx := context.Background()
	a, b := issue(t, s, "org-a", "x", ""), issue(t, s, "org-a", "y", "u")
	card, err := s.Revoke(ctx, "org-a", KindInternal, "ana", "u-ti", "key leaked")
	if err != nil || card.Epoch != 1 || card.RevokedBy != "u-ti" || card.RevokedAt == nil {
		t.Fatalf("revoke = %+v %v", card, err)
	}
	for _, c := range []Credential{a, b} {
		if _, err := s.Verify(ctx, "org-a", c.Token, VerifyOptions{}); !errors.Is(err, ErrRevoked) {
			t.Fatalf("revoked credential verified: %v", err)
		}
	}
	if _, err := s.Verify(ctx, "org-a", issue(t, s, "org-a", "x", "").Token, VerifyOptions{}); err != nil {
		t.Fatal(err)
	}
}

func TestRotationKeepsOldCredentialsUntilTheyExpireAndCompromiseKillsThem(t *testing.T) {
	s, _, clk := setup(t)
	ctx := context.Background()
	old := issue(t, s, "org-a", "x", "")
	before, _ := s.JWKS(ctx, "org-a")
	if len(before.Keys) != 1 {
		t.Fatalf("jwks = %+v", before)
	}
	if _, err := s.Rotate(ctx, "org-a", "u-ti", false); err != nil {
		t.Fatal(err)
	}
	if cl, err := s.Verify(ctx, "org-a", old.Token, VerifyOptions{}); err != nil {
		t.Fatalf("a credential signed before the rotation must live until it expires: %v %v", cl, err)
	}
	mid, _ := s.JWKS(ctx, "org-a")
	if len(mid.Keys) != 2 {
		t.Fatalf("both keys verify during the overlap: %+v", mid)
	}
	clk.add(MaxLifetime + 2*time.Minute)
	after, _ := s.JWKS(ctx, "org-a")
	if len(after.Keys) != 1 || after.Keys[0].Kid == before.Keys[0].Kid {
		t.Fatalf("the retired key must leave the jwks after the overlap: %+v", after)
	}
	// compromise
	cur := issue(t, s, "org-a", "x", "")
	if _, err := s.Rotate(ctx, "org-a", "u-ti", true); err != nil {
		t.Fatal(err)
	}
	if _, err := s.Verify(ctx, "org-a", cur.Token, VerifyOptions{}); !errors.Is(err, ErrBadToken) {
		t.Fatalf("a credential of a compromised key verified: %v", err)
	}
	if _, err := s.Verify(ctx, "org-a", issue(t, s, "org-a", "x", "").Token, VerifyOptions{}); err != nil {
		t.Fatal(err)
	}
}

func TestOnlyOnePrivateKeyNeverInJWKS(t *testing.T) {
	s, _, _ := setup(t)
	set, _ := s.JWKS(context.Background(), "org-a")
	raw, _ := json.Marshal(set)
	if strings.Contains(string(raw), `"d"`) || strings.Contains(string(raw), "private") {
		t.Fatalf("the jwks leaks something: %s", raw)
	}
}

// ---- trying to break it ----

func TestForgedCredentials(t *testing.T) {
	s, _, _ := setup(t)
	ctx := context.Background()
	real := issue(t, s, "org-a", "x", "u-7")
	parts := strings.Split(real.Token, ".")
	cl, kid, _, _, _ := parse(real.Token)

	// 1. signed with a key of the attacker, same kid
	_, evil, _ := ed25519.GenerateKey(rand.Reader)
	forged, _ := sign(evil, kid, cl)
	// 2. the payload changed (another person, another agent) with the real signature
	cl2 := cl
	cl2.OnBehalfOf = "u-ceo"
	pb, _ := json.Marshal(cl2)
	tampered := parts[0] + "." + b64(pb) + "." + parts[2]
	// 3. alg none
	hdr := b64([]byte(`{"alg":"none","typ":"JWT","kid":"` + kid + `"}`))
	none := hdr + "." + parts[1] + "."
	// 4. HS256 with the public key as secret
	hs := b64([]byte(`{"alg":"HS256","typ":"JWT","kid":"`+kid+`"}`)) + "." + parts[1] + "." + parts[2]
	// 5. an unknown key id
	unknown, _ := sign(evil, "k-unknown00", cl)
	// 6. trailing garbage and truncation
	cases := map[string]string{
		"wrong key": forged, "tampered payload": tampered, "alg none": none, "hs256": hs, "unknown kid": unknown,
		"empty": "", "garbage": "a.b.c", "two parts": parts[0] + "." + parts[1], "four parts": real.Token + ".x",
		"huge": strings.Repeat("a", MaxTokenBytes+1), "bearer prefix": "Bearer " + real.Token,
	}
	for name, tok := range cases {
		if _, err := s.Verify(ctx, "org-a", tok, VerifyOptions{}); err == nil {
			t.Errorf("%s: a forged credential was accepted", name)
		}
	}
	// a credential that claims a longer life than the maximum is refused even if it is signed
	long := cl
	long.Exp = long.Iat + int64(time.Hour.Seconds())
	k, priv, _ := s.signing(ctx, "org-a")
	tok, _ := sign(priv, k.KID, long)
	_ = s.c.Store.Add(ctx, "org-a", Record{JTI: long.JTI + "x"})
	if _, err := s.Verify(ctx, "org-a", tok, VerifyOptions{}); err == nil {
		t.Error("a one-hour credential was accepted")
	}
}

func TestACredentialOfAnotherOrganizationNeverVerifies(t *testing.T) {
	s, _, _ := setup(t)
	ctx := context.Background()
	b := issue(t, s, "org-b", "x", "")
	if _, err := s.Verify(ctx, "org-a", b.Token, VerifyOptions{}); !errors.Is(err, ErrBadToken) {
		t.Fatalf("org-a verified a credential of org-b: %v", err)
	}
	// the claims rewritten to org-a, signed with the key of org-b
	cl, kid, _, _, _ := parse(b.Token)
	cl.Org, cl.Iss = "org-a", IssuerOf("org-a")
	k, priv, _ := s.signing(ctx, "org-b")
	tok, _ := sign(priv, k.KID, cl)
	_ = kid
	if _, err := s.Verify(ctx, "org-a", tok, VerifyOptions{}); err == nil {
		t.Fatal("a credential signed by org-b with org-a claims was accepted by org-a")
	}
	// the jwks of one org does not list the keys of the other (a key exists once the org has issued)
	issue(t, s, "org-a", "x", "")
	ja, _ := s.JWKS(ctx, "org-a")
	jb, _ := s.JWKS(ctx, "org-b")
	if ja.Keys[0].Kid == jb.Keys[0].Kid || ja.Keys[0].X == jb.Keys[0].X {
		t.Fatal("the organizations share a key")
	}
	if ja.Issuer == jb.Issuer {
		t.Fatal("same issuer")
	}
}

func TestIssueValidatesItsInput(t *testing.T) {
	s, _, _ := setup(t)
	ctx := context.Background()
	for name, r := range map[string]IssueRequest{
		"no audience":      {Kind: KindInternal, Agent: "ana"},
		"audience spaces":  {Kind: KindInternal, Agent: "ana", Audience: "a b"},
		"audience newline": {Kind: KindInternal, Agent: "ana", Audience: "a\nb"},
		"audience long":    {Kind: KindInternal, Agent: "ana", Audience: strings.Repeat("a", MaxAudience+1)},
		"bad kind":         {Kind: "robot", Agent: "ana", Audience: "x"},
		"no agent":         {Kind: KindInternal, Audience: "x"},
	} {
		if _, err := s.Issue(ctx, "org-a", r); !errors.Is(err, ErrInvalid) {
			t.Errorf("%s: %v", name, err)
		}
	}
	if _, err := s.Issue(ctx, "org-a", IssueRequest{Kind: KindInternal, Agent: "ghost", Audience: "x"}); !errors.Is(err, ErrInactive) {
		t.Errorf("an unknown agent got a credential: %v", err)
	}
	// an agent of org-a is not an agent of org-b
	s.c.Directory.(*fakeDir).set("org-a", Facts{ID: "only-a", Kind: KindInternal, Name: "x"})
	if _, err := s.Issue(ctx, "org-b", IssueRequest{Kind: KindInternal, Agent: "only-a", Audience: "x"}); !errors.Is(err, ErrInactive) {
		t.Errorf("org-b issued for an agent of org-a: %v", err)
	}
}

func TestContextCarriesTheCredential(t *testing.T) {
	ctx := WithCredential(context.Background(), "tok")
	if CredentialFrom(ctx) != "tok" || CredentialFrom(context.Background()) != "" {
		t.Fatal("context")
	}
}
