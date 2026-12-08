package postgres

import (
	"context"
	"errors"
	"strings"
	"sync"
	"testing"
	"time"

	"aiworkforce/backend/internal/connectors"
)

// Integration test of migration 987 (TEST_DATABASE_URL, see store_rls_test.go): the registry of network connectors keeps
// one organization per connector, finds a connector by the hash of its token before the organization is known without
// opening any other row, and lets a token be used once.
func TestConnectorsPostgres(t *testing.T) {
	env := testStore(t)
	ctx := context.Background()
	seedOrg(t, env.Store, "org-a")
	seedOrg(t, env.Store, "org-b")
	st := &ConnectorStore{S: env.Store}
	svc, err := connectors.New(connectors.Config{Store: st})
	if err != nil {
		t.Fatal(err)
	}

	a, err := svc.Create(ctx, "org-a", "ana", "Sede central")
	if err != nil {
		t.Fatal(err)
	}
	b, err := svc.Create(ctx, "org-b", "bea", "Otra sede")
	if err != nil {
		t.Fatal(err)
	}

	// Organizations do not mix.
	if _, err := st.Get(ctx, "org-b", a.Connector.ID); !errors.Is(err, connectors.ErrNotFound) {
		t.Fatalf("org B reads org A's connector: %v", err)
	}
	if l, _ := svc.List(ctx, "org-a"); len(l) != 1 || l[0].ID != a.Connector.ID || l[0].State != "waiting" {
		t.Fatalf("list A = %+v", l)
	}
	if _, err := svc.Revoke(ctx, "org-b", a.Connector.ID, "bea"); !errors.Is(err, connectors.ErrNotFound) {
		t.Fatalf("org B revokes org A's connector: %v", err)
	}
	// Without a tenant (what the application role sees before ByHash announces anything) the table is empty.
	var n int
	if err := env.Pool().QueryRow(ctx, `SELECT count(*) FROM network_connectors`).Scan(&n); err != nil || n != 0 {
		t.Fatalf("rows visible without a tenant = %d (%v)", n, err)
	}

	// A token is used once, also when two programs race for it.
	var wg sync.WaitGroup
	var mu sync.Mutex
	var won []connectors.Enrolled
	for i := 0; i < 6; i++ {
		wg.Add(1)
		go func() {
			defer wg.Done()
			if e, err := svc.Enrol(ctx, a.Token, "1.0.0", "linux/amd64"); err == nil {
				mu.Lock()
				won = append(won, e)
				mu.Unlock()
			}
		}()
	}
	wg.Wait()
	if len(won) != 1 || won[0].ConnectorID != a.Connector.ID {
		t.Fatalf("exactly one enrolment may win: %+v", won)
	}
	cred := won[0].Credential

	// Stored hashed only.
	got, err := st.Get(ctx, "org-a", a.Connector.ID)
	if err != nil || got.Status != connectors.StatusActive || got.EnrolHash != "" || got.CredHash == "" || strings.Contains(got.CredHash, cred) {
		t.Fatalf("stored = %+v %v", got, err)
	}
	// ByHash finds the connector by its credential and tells which organization it is, and nothing else.
	c, err := svc.Authenticate(ctx, cred)
	if err != nil || c.ID != a.Connector.ID || c.OrgID != "org-a" {
		t.Fatalf("authenticate = %+v %v", c, err)
	}
	if _, err := svc.Authenticate(ctx, "wfc_nope"); !errors.Is(err, connectors.ErrUnauthorized) {
		t.Fatalf("unknown credential: %v", err)
	}
	if _, err := svc.Authenticate(ctx, b.Token); !errors.Is(err, connectors.ErrUnauthorized) {
		t.Fatalf("an enrolment token is not a credential: %v", err)
	}

	// Touch and the view.
	at := time.Now().UTC().Truncate(time.Microsecond)
	if err := st.Touch(ctx, "org-a", a.Connector.ID, at, "1.2.0", ""); err != nil {
		t.Fatal(err)
	}
	if got, _ = st.Get(ctx, "org-a", a.Connector.ID); got.LastSeenAt == nil || !got.LastSeenAt.Equal(at) || got.Version != "1.2.0" || got.Platform != "linux/amd64" {
		t.Fatalf("after touch = %+v", got)
	}

	// A rotation in progress accepts both credentials; the first use of the new one retires the old.
	got.NextCredHash = "next-hash"
	if err := st.Update(ctx, got); err != nil {
		t.Fatal(err)
	}
	if byNext, err := st.ByHash(ctx, "next-hash"); err != nil || byNext.ID != got.ID || byNext.OrgID != "org-a" {
		t.Fatalf("by next hash = %+v %v", byNext, err)
	}

	// Revoking clears every hash: the credential never works again.
	if v, err := svc.Revoke(ctx, "org-a", a.Connector.ID, "ana"); err != nil || v.State != "revoked" {
		t.Fatalf("revoke = %+v %v", v, err)
	}
	if _, err := svc.Authenticate(ctx, cred); !errors.Is(err, connectors.ErrUnauthorized) {
		t.Fatalf("revoked credential: %v", err)
	}
	if _, err := st.ByHash(ctx, "next-hash"); !errors.Is(err, connectors.ErrNotFound) {
		t.Fatalf("revoked rotation hash: %v", err)
	}
	if err := svc.Usable(ctx, "org-a", a.Connector.ID); err == nil {
		t.Fatal("a revoked connector is not usable")
	}
	// The database refuses a malformed row.
	if err := st.Create(ctx, connectors.Connector{ID: "cn_bad", OrgID: "org-a", Name: "", Status: "pending", CreatedAt: time.Now()}); err == nil {
		t.Fatal("an empty name must be refused by the database")
	}
	if err := st.Create(ctx, connectors.Connector{ID: "cn_bad2", OrgID: "org-a", Name: "x", Status: "weird", CreatedAt: time.Now()}); err == nil {
		t.Fatal("an unknown status must be refused by the database")
	}
}
