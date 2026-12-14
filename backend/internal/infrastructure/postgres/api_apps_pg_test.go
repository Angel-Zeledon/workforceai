package postgres

import (
	"context"
	"crypto/sha256"
	"encoding/base64"
	"errors"
	"strings"
	"testing"
	"time"

	"github.com/jackc/pgx/v5"

	"aiworkforce/backend/internal/publicapi"
)

type appsDB struct{ *Store }

func (d appsDB) Begin(ctx context.Context) (pgx.Tx, error) { return d.Pool().Begin(ctx) }

// Migration 1532: apps of the public API per organization (RLS), lookups by hash across organizations, single-use codes,
// refresh rotation with family revocation.
func TestPublicAppsStorePg(t *testing.T) {
	env := testStore(t)
	ctx := context.Background()
	seedOrg(t, env.Store, "org-a")
	seedOrg(t, env.Store, "org-b")
	svc := &publicapi.Service{Store: &publicapi.PG{DB: appsDB{env.Store}}}
	a, key, err := svc.Create(ctx, "org-a", "admin", publicapi.Input{Name: "ERP", Scopes: []string{publicapi.ScopeChatWrite}, RedirectURIs: []string{"https://app.acme.com/cb"}})
	if err != nil {
		t.Fatal(err)
	}
	b, keyB, err := svc.Create(ctx, "org-b", "admin", publicapi.Input{Name: "B", Scopes: []string{publicapi.ScopeChatWrite}})
	if err != nil {
		t.Fatal(err)
	}
	// each key resolves to its own organization without knowing it (lookup by hash)
	if p, err := svc.Authenticate(ctx, key); err != nil || p.Org != "org-a" || p.App.ID != a.ID {
		t.Fatalf("%+v %v", p, err)
	}
	if p, err := svc.Authenticate(ctx, keyB); err != nil || p.Org != "org-b" || p.App.ID != b.ID {
		t.Fatalf("%+v %v", p, err)
	}
	if _, err := svc.Authenticate(ctx, key+"x"); !errors.Is(err, publicapi.ErrUnauthorized) {
		t.Fatalf("forged key: %v", err)
	}
	// org B can neither read, list nor revoke the app of org A
	if _, err := svc.Store.Get(ctx, "org-b", a.ID); !errors.Is(err, publicapi.ErrNotFound) {
		t.Fatalf("org-b read an app of org-a: %v", err)
	}
	if l, _ := svc.Store.List(ctx, "org-b"); len(l) != 1 || l[0].ID != b.ID {
		t.Fatalf("list of org-b = %+v", l)
	}
	if err := svc.Revoke(ctx, "org-b", a.ID); !errors.Is(err, publicapi.ErrNotFound) {
		t.Fatalf("org-b revoked an app of org-a: %v", err)
	}
	// OAuth: code once, refresh rotation, reuse kills the family
	ver := strings.Repeat("v", 50)
	h := sha256.Sum256([]byte(ver))
	to, err := svc.Authorize(ctx, "org-a", "user-1", publicapi.AuthorizeInput{ClientID: a.ID, RedirectURI: "https://app.acme.com/cb", Scope: "chat:write",
		CodeChallenge: base64.RawURLEncoding.EncodeToString(h[:]), CodeChallengeMethod: "S256"})
	if err != nil {
		t.Fatal(err)
	}
	code := to[strings.Index(to, "code=")+5:]
	in := publicapi.TokenInput{GrantType: "authorization_code", Code: code, CodeVerifier: ver, RedirectURI: "https://app.acme.com/cb", ClientID: a.ID}
	ts, err := svc.Exchange(ctx, in)
	if err != nil {
		t.Fatal(err)
	}
	if _, err := svc.Exchange(ctx, in); !errors.Is(err, publicapi.ErrInvalidGrant) {
		t.Fatalf("code twice: %v", err)
	}
	if p, err := svc.Authenticate(ctx, ts.AccessToken); err != nil || p.UserID != "user-1" || p.Org != "org-a" {
		t.Fatalf("%+v %v", p, err)
	}
	r1, err := svc.Exchange(ctx, publicapi.TokenInput{GrantType: "refresh_token", RefreshToken: ts.RefreshToken, ClientID: a.ID})
	if err != nil {
		t.Fatal(err)
	}
	if _, err := svc.Exchange(ctx, publicapi.TokenInput{GrantType: "refresh_token", RefreshToken: ts.RefreshToken, ClientID: a.ID}); !errors.Is(err, publicapi.ErrInvalidGrant) {
		t.Fatalf("refresh reuse: %v", err)
	}
	if _, err := svc.Authenticate(ctx, r1.AccessToken); !errors.Is(err, publicapi.ErrUnauthorized) {
		t.Fatal("the family survived the reuse")
	}
	if err := svc.Store.Count(ctx, "org-a", a.ID, time.Now(), false); err != nil {
		t.Fatal(err)
	}
	if err := svc.Revoke(ctx, "org-a", a.ID); err != nil {
		t.Fatal(err)
	}
	if _, err := svc.Authenticate(ctx, key); !errors.Is(err, publicapi.ErrUnauthorized) {
		t.Fatalf("revoked key: %v", err)
	}
}
