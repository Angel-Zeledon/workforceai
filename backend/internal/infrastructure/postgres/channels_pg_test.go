package postgres

import (
	"context"
	"errors"
	"strings"
	"testing"

	"aiworkforce/backend/internal/channels"
	"aiworkforce/backend/internal/domain"
)

// Integration test of migration 1283: secret lookup without an org, RLS between companies, the atomic daily limit.
func TestChannelsPostgres(t *testing.T) {
	env := testStore(t)
	ctx := context.Background()
	seedOrg(t, env.Store, "org-ch-a")
	seedOrg(t, env.Store, "org-ch-b")
	svc := &channels.Service{Store: env.Store.Channels(), InboundDomain: "in.example.com", SigningKey: []byte(strings.Repeat("k", 32))}

	a, secA, err := svc.Create(ctx, "org-ch-a", channels.New{Kind: channels.KindAPI, Name: "ERP", OfficeID: "off", SponsorID: "u1", DailyLimit: 2})
	if err != nil {
		t.Fatal(err)
	}
	e, secE, err := svc.Create(ctx, "org-ch-a", channels.New{Kind: channels.KindEmail, Name: "RRHH", OfficeSlug: "rrhh", SponsorID: "u1", AllowedSenders: []string{"@corp.com"}})
	if err != nil {
		t.Fatal(err)
	}
	w, secW, err := svc.Create(ctx, "org-ch-b", channels.New{Kind: channels.KindWidget, Name: "Intranet", SponsorID: "u2", AllowedOrigins: []string{"https://i.corp.com"}})
	if err != nil {
		t.Fatal(err)
	}

	got, err := svc.Authenticate(ctx, channels.KindAPI, secA.Token)
	if err != nil || got.ID != a.ID || got.OrgID != "org-ch-a" {
		t.Fatalf("auth = %+v %v", got, err)
	}
	local, _ := svc.LocalPart(secE.Address)
	if got, err := svc.AuthenticateAddress(ctx, local); err != nil || got.ID != e.ID || len(got.AllowedSenders) != 1 {
		t.Fatalf("address = %+v %v", got, err)
	}
	if _, err := svc.AuthenticateAddress(ctx, "rrhh"); !errors.Is(err, channels.ErrUnauthorized) {
		t.Fatal("guessed address worked")
	}
	if _, err := svc.Authenticate(ctx, channels.KindAPI, secE.Token); !errors.Is(err, channels.ErrUnauthorized) {
		t.Fatal("e-mail secret worked as API token")
	}
	// RLS: company B cannot read or revoke A's channels through the org-scoped calls
	if cs, _ := svc.List(ctx, "org-ch-b"); len(cs) != 1 || cs[0].ID != w.ID {
		t.Fatalf("org B lists %+v", cs)
	}
	if _, err := svc.Get(ctx, "org-ch-b", a.ID); !errors.Is(err, domain.ErrNotFound) {
		t.Fatalf("org B read A's channel: %v", err)
	}
	if err := svc.Revoke(ctx, "org-ch-b", a.ID); !errors.Is(err, domain.ErrNotFound) {
		t.Fatalf("org B revoked A's channel: %v", err)
	}
	tok, _, _, err := svc.OpenSession(ctx, secW.Token, "https://i.corp.com")
	if err != nil {
		t.Fatal(err)
	}
	if ss, c, err := svc.VerifySession(ctx, tok, "https://i.corp.com"); err != nil || ss.Org != "org-ch-b" || c.OrgID != "org-ch-b" {
		t.Fatalf("session = %+v %v", ss, err)
	}
	if svc.Allow(ctx, a) != nil || svc.Allow(ctx, a) != nil || !errors.Is(svc.Allow(ctx, a), channels.ErrLimit) {
		t.Fatal("daily limit")
	}
	svc.Touch(ctx, a)
	if g, _ := svc.Get(ctx, "org-ch-a", a.ID); g.LastUsedAt == nil {
		t.Fatal("last use not recorded")
	}
	if err := svc.Revoke(ctx, "org-ch-a", a.ID); err != nil {
		t.Fatal(err)
	}
	if _, err := svc.Authenticate(ctx, channels.KindAPI, secA.Token); !errors.Is(err, channels.ErrUnauthorized) {
		t.Fatal("revoked token worked")
	}
}
