package postgres

import (
	"context"
	"errors"
	"testing"
	"time"

	"aiworkforce/backend/internal/extdocs"
)

// Migration 1352: the personal accounts people connect. A company never sees another's rows, a state is single use and
// is read only under its own organization, and the leaver and disconnect deletions return what they removed.
func TestExtDocsUserStore(t *testing.T) {
	env := testStore(t)
	ctx := context.Background()
	seedOrg(t, env.Store, "org-a")
	seedOrg(t, env.Store, "org-b")
	st := &extdocs.PgStore{DB: env.Store}
	now := time.Now().UTC().Truncate(time.Millisecond)

	uc := extdocs.UserConn{Org: "org-a", UserID: "u1", Provider: extdocs.M365, Sealed: []byte("sealed"), Account: "a@x.com", CreatedAt: now, UpdatedAt: now}
	if err := st.PutUserConn(ctx, uc); err != nil {
		t.Fatal(err)
	}
	if err := st.PutUserConn(ctx, uc); err != nil { // upsert
		t.Fatal(err)
	}
	got, err := st.UserConn(ctx, "org-a", "u1", extdocs.M365)
	if err != nil || string(got.Sealed) != "sealed" || got.Account != "a@x.com" {
		t.Fatalf("round trip: %+v %v", got, err)
	}
	if _, err := st.UserConn(ctx, "org-b", "u1", extdocs.M365); !errors.Is(err, extdocs.ErrNotFound) {
		t.Fatalf("another company does not see it: %v", err)
	}
	if n, _ := st.CountUserConns(ctx, "org-a", extdocs.M365); n != 1 {
		t.Fatalf("count %d", n)
	}

	exp := now.Add(10 * time.Minute)
	if err := st.PutOAuthState(ctx, extdocs.OAuthState{Hash: "h1", Org: "org-a", UserID: "u1", Provider: extdocs.M365, Verifier: "v", Expires: exp}); err != nil {
		t.Fatal(err)
	}
	if _, err := st.TakeOAuthState(ctx, "org-b", "h1", now); !errors.Is(err, extdocs.ErrNotFound) {
		t.Fatalf("a state is read only under its own organization: %v", err)
	}
	s, err := st.TakeOAuthState(ctx, "org-a", "h1", now)
	if err != nil || s.UserID != "u1" || s.Verifier != "v" {
		t.Fatalf("take: %+v %v", s, err)
	}
	if _, err := st.TakeOAuthState(ctx, "org-a", "h1", now); !errors.Is(err, extdocs.ErrNotFound) {
		t.Fatalf("single use: %v", err)
	}
	_ = st.PutOAuthState(ctx, extdocs.OAuthState{Hash: "h2", Org: "org-a", UserID: "u1", Provider: extdocs.M365, Verifier: "v", Expires: now.Add(-time.Minute)})
	if _, err := st.TakeOAuthState(ctx, "org-a", "h2", now); !errors.Is(err, extdocs.ErrNotFound) {
		t.Fatalf("expired: %v", err)
	}

	taken, err := st.TakeUserConns(ctx, "org-a", "u1")
	if err != nil || len(taken) != 1 || taken[0].Provider != extdocs.M365 {
		t.Fatalf("leaver: %+v %v", taken, err)
	}
	if _, err := st.UserConn(ctx, "org-a", "u1", extdocs.M365); !errors.Is(err, extdocs.ErrNotFound) {
		t.Fatal("gone")
	}
	_ = st.PutUserConn(ctx, uc)
	if taken, _ := st.TakeProviderUserConns(ctx, "org-a", extdocs.M365); len(taken) != 1 {
		t.Fatalf("source disconnected: %+v", taken)
	}
}
