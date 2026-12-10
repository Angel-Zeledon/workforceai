package channels_test

import (
	"context"
	"errors"
	"strings"
	"testing"
	"time"

	"aiworkforce/backend/internal/channels"
	"aiworkforce/backend/internal/domain"
)

func svc() (*channels.Service, *time.Time) {
	now := time.Date(2026, 12, 9, 10, 0, 0, 0, time.UTC)
	return &channels.Service{Store: channels.NewMemStore(), InboundDomain: "in.example.com",
		SigningKey: []byte(strings.Repeat("k", 32)), Now: func() time.Time { return now }}, &now
}

func TestAPIChannelAuthenticatesByTokenAndKind(t *testing.T) {
	s, _ := svc()
	ctx := context.Background()
	c, sec, err := s.Create(ctx, "org-a", channels.New{Kind: channels.KindAPI, Name: "ERP", OfficeID: "off-1", SponsorID: "u1"})
	if err != nil || !strings.HasPrefix(sec.Token, channels.PrefixAPI) {
		t.Fatalf("create = %v %+v", err, sec)
	}
	got, err := s.Authenticate(ctx, channels.KindAPI, sec.Token)
	if err != nil || got.ID != c.ID || got.OrgID != "org-a" {
		t.Fatalf("auth = %+v %v", got, err)
	}
	if _, err := s.Authenticate(ctx, channels.KindEmail, sec.Token); !errors.Is(err, channels.ErrUnauthorized) {
		t.Fatalf("an API token worked as an e-mail secret: %v", err)
	}
	if _, err := s.Authenticate(ctx, channels.KindWidget, sec.Token); !errors.Is(err, channels.ErrUnauthorized) {
		t.Fatalf("an API token worked as a widget key: %v", err)
	}
	if _, err := s.Authenticate(ctx, channels.KindAPI, sec.Token+"x"); !errors.Is(err, channels.ErrUnauthorized) {
		t.Fatal("a wrong token worked")
	}
	s.Revoke(ctx, "org-a", c.ID)
	if _, err := s.Authenticate(ctx, channels.KindAPI, sec.Token); !errors.Is(err, channels.ErrUnauthorized) {
		t.Fatal("a revoked token worked")
	}
}

func TestDailyLimit(t *testing.T) {
	s, now := svc()
	ctx := context.Background()
	c, _, _ := s.Create(ctx, "o", channels.New{Kind: channels.KindAPI, Name: "x", SponsorID: "u", DailyLimit: 2})
	if s.Allow(ctx, c) != nil || s.Allow(ctx, c) != nil {
		t.Fatal("within limit")
	}
	if !errors.Is(s.Allow(ctx, c), channels.ErrLimit) {
		t.Fatal("limit not enforced")
	}
	*now = now.Add(24 * time.Hour)
	if s.Allow(ctx, c) != nil {
		t.Fatal("next day resets")
	}
}

func TestEmailAddressIsSecretAndDistinctPerChannel(t *testing.T) {
	s, _ := svc()
	ctx := context.Background()
	c1, s1, err := s.Create(ctx, "o", channels.New{Kind: channels.KindEmail, Name: "RRHH", OfficeSlug: "RR. HH.", SponsorID: "u", AllowedSenders: []string{"A@x.com", "@corp.com"}})
	if err != nil {
		t.Fatal(err)
	}
	_, s2, _ := s.Create(ctx, "o", channels.New{Kind: channels.KindEmail, Name: "Ventas", OfficeSlug: "ventas", SponsorID: "u"})
	if s1.Address == s2.Address || !strings.HasSuffix(s1.Address, "@in.example.com") || !strings.HasPrefix(s1.Address, "rr-hh-") {
		t.Fatalf("addresses %q %q", s1.Address, s2.Address)
	}
	local, ok := s.LocalPart(strings.ToUpper(s1.Address))
	if !ok {
		t.Fatal("local part")
	}
	got, err := s.AuthenticateAddress(ctx, local)
	if err != nil || got.ID != c1.ID {
		t.Fatalf("address auth = %+v %v", got, err)
	}
	if _, err := s.AuthenticateAddress(ctx, "rr-hh"); !errors.Is(err, channels.ErrUnauthorized) {
		t.Fatal("a guessed address worked")
	}
	if _, ok := s.LocalPart("x@evil.com"); ok {
		t.Fatal("foreign domain accepted")
	}
	if !channels.SenderAllowed(c1.AllowedSenders, "a@x.com") || !channels.SenderAllowed(c1.AllowedSenders, "bob@CORP.com") ||
		channels.SenderAllowed(c1.AllowedSenders, "bob@evilcorp.com") || channels.SenderAllowed(c1.AllowedSenders, "bob@corp.com.evil.com") {
		t.Fatal("sender rules")
	}
	if !channels.SenderAllowed(nil, "anyone@x.com") {
		t.Fatal("empty list means everybody")
	}
}

func TestEmailNeedsInboundDomain(t *testing.T) {
	s, _ := svc()
	s.InboundDomain = ""
	if _, _, err := s.Create(context.Background(), "o", channels.New{Kind: channels.KindEmail, Name: "x", SponsorID: "u"}); !errors.Is(err, channels.ErrNoInboundDomain) {
		t.Fatalf("err = %v", err)
	}
}

func TestWidgetSessionBindsOrgOriginAndChannel(t *testing.T) {
	s, now := svc()
	ctx := context.Background()
	c, sec, err := s.Create(ctx, "org-a", channels.New{Kind: channels.KindWidget, Name: "Intranet", SponsorID: "u", AllowedOrigins: []string{"https://Intranet.Corp.com", "https://intranet.corp.com"}})
	if err != nil || len(c.AllowedOrigins) != 1 {
		t.Fatalf("create = %+v %v", c, err)
	}
	if _, _, _, err := s.OpenSession(ctx, sec.Token, "https://evil.com"); !errors.Is(err, channels.ErrOriginNotAllowed) {
		t.Fatalf("foreign origin opened a session: %v", err)
	}
	if _, _, _, err := s.OpenSession(ctx, sec.Token, "https://intranet.corp.com.evil.com"); !errors.Is(err, channels.ErrOriginNotAllowed) {
		t.Fatalf("suffix origin opened a session: %v", err)
	}
	tok, _, _, err := s.OpenSession(ctx, sec.Token, "https://intranet.corp.com")
	if err != nil {
		t.Fatal(err)
	}
	ss, ch, err := s.VerifySession(ctx, tok, "https://intranet.corp.com")
	if err != nil || ss.Org != "org-a" || ch.ID != c.ID {
		t.Fatalf("verify = %+v %v", ss, err)
	}
	// reuse from another origin
	if _, _, err := s.VerifySession(ctx, tok, "https://evil.com"); !errors.Is(err, channels.ErrOriginNotAllowed) {
		t.Fatalf("token reused from another origin: %v", err)
	}
	if _, _, err := s.VerifySession(ctx, tok, ""); err == nil {
		t.Fatal("token without origin accepted")
	}
	// tampered payload (another org) and truncated signature
	parts := strings.SplitN(strings.TrimPrefix(tok, "wgs_"), ".", 2)
	if _, _, err := s.VerifySession(ctx, "wgs_"+parts[0]+"A."+parts[1], "https://intranet.corp.com"); err == nil {
		t.Fatal("tampered payload accepted")
	}
	if _, _, err := s.VerifySession(ctx, "wgs_"+parts[0]+"."+parts[1][:10], "https://intranet.corp.com"); err == nil {
		t.Fatal("short signature accepted")
	}
	// a token signed by another server (another key)
	other := &channels.Service{Store: s.Store, SigningKey: []byte(strings.Repeat("z", 32)), Now: s.Now}
	if _, _, err := other.VerifySession(ctx, tok, "https://intranet.corp.com"); err == nil {
		t.Fatal("token verified with another key")
	}
	// an API token is not a widget session, a widget key is not a session
	if _, _, err := s.VerifySession(ctx, sec.Token, "https://intranet.corp.com"); err == nil {
		t.Fatal("the public key worked as a session")
	}
	// expiry
	*now = now.Add(channels.SessionTTL + time.Second)
	if _, _, err := s.VerifySession(ctx, tok, "https://intranet.corp.com"); err == nil {
		t.Fatal("expired session accepted")
	}
	*now = now.Add(-channels.SessionTTL)
	// revoking the channel kills live sessions
	s.Revoke(ctx, "org-a", c.ID)
	if _, _, err := s.VerifySession(ctx, tok, "https://intranet.corp.com"); err == nil {
		t.Fatal("session of a revoked channel accepted")
	}
}

func TestWidgetSessionOfOneOrgNeverLoadsAnotherOrgsChannel(t *testing.T) {
	s, _ := svc()
	ctx := context.Background()
	_, secA, _ := s.Create(ctx, "org-a", channels.New{Kind: channels.KindWidget, Name: "A", SponsorID: "u", AllowedOrigins: []string{"https://a.com"}})
	tokA, _, _, _ := s.OpenSession(ctx, secA.Token, "https://a.com")
	ss, ch, err := s.VerifySession(ctx, tokA, "https://a.com")
	if err != nil || ss.Org != "org-a" || ch.OrgID != "org-a" {
		t.Fatalf("%+v %+v %v", ss, ch, err)
	}
}

func TestWidgetNeedsSigningKeyAndOrigins(t *testing.T) {
	s, _ := svc()
	ctx := context.Background()
	if _, _, err := s.Create(ctx, "o", channels.New{Kind: channels.KindWidget, Name: "x", SponsorID: "u"}); !errors.Is(err, domain.ErrInvalid) {
		t.Fatalf("no origins: %v", err)
	}
	for _, bad := range []string{"*", "https://*.corp.com", "https://corp.com/path", "javascript:alert(1)", "https://user@corp.com", "corp.com", "https://corp.com?x=1"} {
		if _, err := channels.NormalizeOrigin(bad); err == nil {
			t.Errorf("origin %q accepted", bad)
		}
	}
	s.SigningKey = nil
	if _, _, err := s.Create(ctx, "o", channels.New{Kind: channels.KindWidget, Name: "x", SponsorID: "u", AllowedOrigins: []string{"https://a.com"}}); err == nil {
		t.Fatal("widget created without a signing key")
	}
}

func TestPersonIsVirtualAndStable(t *testing.T) {
	a := channels.Person("ch_abc", "Visitor1")
	if a != channels.Person("ch_abc", "visitor1") || a == channels.Person("ch_abc", "visitor2") || a == channels.Person("ch_xyz", "visitor1") {
		t.Fatal("person ids")
	}
	if strings.ContainsAny(a, ": @") {
		t.Fatalf("person id %q has forbidden chars", a)
	}
}

func TestCreateValidation(t *testing.T) {
	s, _ := svc()
	ctx := context.Background()
	for _, in := range []channels.New{{Kind: "sms", Name: "x", SponsorID: "u"}, {Kind: channels.KindAPI, SponsorID: "u"}, {Kind: channels.KindAPI, Name: "x"}, {Kind: channels.KindAPI, Name: "x", SponsorID: "u", DailyLimit: -1}} {
		if _, _, err := s.Create(ctx, "o", in); !errors.Is(err, domain.ErrInvalid) {
			t.Errorf("%+v accepted: %v", in, err)
		}
	}
}
