package postgres

import (
	"context"
	"errors"
	"os"
	"testing"
	"time"

	"github.com/jackc/pgx/v5"

	"aiworkforce/backend/internal/m365"
)

// Microsoft 365 (migration 1430): the tenant binding is unique across the platform and found without an organization only by the
// tenant that announces itself; links, references and dedupe keys are isolated per organization by RLS.
func TestM365StoreAndIsolation(t *testing.T) {
	st := testStore(t).Store
	ctx := context.Background()
	seedOrg(t, st, "org-a")
	seedOrg(t, st, "org-b")
	db := &m365.PG{DB: st}
	const ta, tb = "11111111-1111-1111-1111-111111111111", "22222222-2222-2222-2222-222222222222"

	if _, ok, err := db.GetByOrg(ctx, "org-a"); err != nil || ok {
		t.Fatalf("empty = %v %v", ok, err)
	}
	now := time.Now().UTC().Truncate(time.Microsecond)
	rec := m365.Record{OrgID: "org-a", TenantID: ta, Enabled: true, Offices: []string{"ventas", "rrhh"}, Locale: "pt", HighRiskInApp: true, UpdatedBy: "u1", UpdatedAt: now}
	if err := db.Put(ctx, rec); err != nil {
		t.Fatal(err)
	}
	got, ok, err := db.GetByOrg(ctx, "org-a")
	if err != nil || !ok || got.TenantID != ta || len(got.Offices) != 2 || got.Locale != "pt" || !got.HighRiskInApp {
		t.Fatalf("round trip = %+v %v %v", got, ok, err)
	}
	// a claim is PENDING: it is never served by tenant until an administrator proved it
	if _, ok, _ := db.ByTenant(ctx, ta); ok {
		t.Fatal("a pending claim was served")
	}
	if err := db.Verify(ctx, "org-a", ta, "root (oid)"); err != nil {
		t.Fatal(err)
	}
	// found by tenant with no organization in the session, in any letter case
	byT, ok, err := db.ByTenant(ctx, "11111111-1111-1111-1111-111111111111")
	if err != nil || !ok || byT.OrgID != "org-a" {
		t.Fatalf("by tenant = %+v %v %v", byT, ok, err)
	}
	if _, ok, _ := db.ByTenant(ctx, tb); ok {
		t.Fatal("an unbound tenant was found")
	}
	// the tenant cannot be bound to a second organization
	if err := db.Put(ctx, m365.Record{OrgID: "org-b", TenantID: ta, Enabled: true, Locale: "es", UpdatedAt: now}); !errors.Is(err, m365.ErrTenantTaken) {
		t.Fatalf("second org on the same tenant: %v", err)
	}
	if err := db.Put(ctx, m365.Record{OrgID: "org-b", TenantID: tb, Enabled: true, Locale: "es", HighRiskInApp: true, UpdatedAt: now}); err != nil {
		t.Fatal(err)
	}

	// links, refs, dedupe
	if err := db.PutLink(ctx, "org-a", ta, "OID-1", "user-1"); err != nil {
		t.Fatal(err)
	}
	if u, ok, _ := db.GetLink(ctx, "org-a", ta, "oid-1"); !ok || u != "user-1" {
		t.Fatalf("link = %q %v", u, ok)
	}
	if _, ok, _ := db.GetLink(ctx, "org-b", ta, "oid-1"); ok {
		t.Fatal("org-b sees org-a's link")
	}
	if err := db.PutRef(ctx, m365.Ref{OrgID: "org-a", UserID: "user-1", Conversation: "a:1", ServiceURL: "https://smba.trafficmanager.net/emea/"}); err != nil {
		t.Fatal(err)
	}
	if r, ok, _ := db.GetRef(ctx, "org-a", "user-1"); !ok || r.Conversation != "a:1" {
		t.Fatalf("ref = %+v %v", r, ok)
	}
	if _, ok, _ := db.GetRef(ctx, "org-b", "user-1"); ok {
		t.Fatal("org-b sees org-a's reference")
	}
	if won, _ := db.Claim(ctx, "org-a", "k1"); !won {
		t.Fatal("first claim must win")
	}
	if won, _ := db.Claim(ctx, "org-a", "k1"); won {
		t.Fatal("a replayed key won twice")
	}
	if won, _ := db.Claim(ctx, "org-b", "k1"); !won {
		t.Fatal("the same key in another organization is another key")
	}

	// RLS: org-b cannot read or write org-a's rows
	err = st.WithOrgTx(ctx, "org-b", func(tx pgx.Tx) error {
		var n int
		if err := tx.QueryRow(ctx, `SELECT count(*) FROM m365_tenants WHERE org_id='org-a'`).Scan(&n); err != nil {
			return err
		}
		if n != 0 {
			t.Errorf("org-b sees %d org-a bindings", n)
		}
		return nil
	})
	if err != nil {
		t.Fatal(err)
	}
	if err := st.exec(ctx, "org-b", `INSERT INTO m365_user_links (org_id, tenant_id, aad_oid, user_id) VALUES ('org-a','x','y','z')`); err == nil {
		t.Error("org-b wrote an org-a link")
	}

	// moving org-a to another tenant drops its old links
	if err := db.Put(ctx, m365.Record{OrgID: "org-a", TenantID: "33333333-3333-3333-3333-333333333333", Enabled: true, Locale: "es", UpdatedAt: now}); err != nil {
		t.Fatal(err)
	}
	if _, ok, _ := db.GetLink(ctx, "org-a", ta, "oid-1"); ok {
		t.Fatal("a link survived the change of tenant")
	}
	// disconnect removes org-a only
	if err := db.Delete(ctx, "org-a"); err != nil {
		t.Fatal(err)
	}
	if _, ok, _ := db.GetByOrg(ctx, "org-a"); ok {
		t.Fatal("still bound after disconnect")
	}
	if _, ok, _ := db.GetByOrg(ctx, "org-b"); !ok {
		t.Fatal("disconnecting org-a removed org-b")
	}
}

func TestMigration1430DownThenUpAgain(t *testing.T) {
	env := testStore(t)
	ctx := context.Background()
	down, err := os.ReadFile("../../../migrations/down/1430_m365_down.sql")
	if err != nil {
		t.Fatal(err)
	}
	owner := env.owner(t)
	if _, err := owner.Exec(ctx, string(down)); err != nil {
		t.Fatalf("down migration: %v", err)
	}
	var reg *string
	_ = owner.QueryRow(ctx, `SELECT to_regclass('m365_tenants')::text`).Scan(&reg)
	if reg != nil {
		t.Fatalf("down left the table: %s", *reg)
	}
	up, err := migrationsFS.ReadFile("migrations/1430_m365.sql")
	if err != nil {
		t.Fatal(err)
	}
	for i := 0; i < 2; i++ { // idempotent
		if _, err := owner.Exec(ctx, string(up)); err != nil {
			t.Fatalf("up after down (%d): %v", i, err)
		}
	}
	for _, tbl := range []string{"m365_tenants", "m365_user_links", "m365_refs", "m365_dedupe"} {
		var forced bool
		_ = owner.QueryRow(ctx, `SELECT relforcerowsecurity FROM pg_class WHERE relname=$1`, tbl).Scan(&forced)
		if !forced {
			t.Errorf("RLS not forced on %s after re-applying", tbl)
		}
	}
}

func TestM365ProofOfTheTenant(t *testing.T) {
	st := testStore(t).Store
	ctx := context.Background()
	seedOrg(t, st, "org-p")
	seedOrg(t, st, "org-q")
	db := &m365.PG{DB: st}
	const ta, tb = "aaaaaaaa-0000-0000-0000-000000000001", "bbbbbbbb-0000-0000-0000-000000000002"
	now := time.Now().UTC().Truncate(time.Microsecond)
	claim := func(org, tenant string) error {
		return db.Put(ctx, m365.Record{OrgID: org, TenantID: tenant, Enabled: true, Locale: "es", UpdatedAt: now})
	}
	// two pending claims on the same tenant are allowed; neither is served
	if err := claim("org-p", ta); err != nil {
		t.Fatal(err)
	}
	if err := claim("org-q", ta); err != nil {
		t.Fatalf("pending claim of a second organization: %v", err)
	}
	if _, ok, _ := db.ByTenant(ctx, ta); ok {
		t.Fatal("pending claims are served")
	}
	// a proof for a tenant the organization does not claim is refused
	if err := db.Verify(ctx, "org-p", tb, "x"); !errors.Is(err, m365.ErrNotFound) {
		t.Fatalf("proof of an unclaimed tenant: %v", err)
	}
	// the first proof wins; the second is refused by the database itself
	if err := db.Verify(ctx, "org-p", ta, "root (oid)"); err != nil {
		t.Fatal(err)
	}
	if err := db.Verify(ctx, "org-q", ta, "root (oid)"); !errors.Is(err, m365.ErrTenantTaken) {
		t.Fatalf("second proof: %v", err)
	}
	if rec, ok, _ := db.ByTenant(ctx, ta); !ok || rec.OrgID != "org-p" || !rec.Verified || rec.VerifiedBy == "" {
		t.Fatalf("served = %+v %v", rec, ok)
	}
	// editing the settings keeps the proof; a proven tenant cannot be claimed by another organization any more
	if err := claim("org-p", ta); err != nil {
		t.Fatal(err)
	}
	if rec, _, _ := db.GetByOrg(ctx, "org-p"); !rec.Verified {
		t.Fatal("saving the settings dropped the proof")
	}
	if err := claim("org-q", ta); !errors.Is(err, m365.ErrTenantTaken) {
		t.Fatalf("claim of a proven tenant: %v", err)
	}
	// changing the tenant drops the proof of the old one
	if err := claim("org-p", tb); err != nil {
		t.Fatal(err)
	}
	if rec, _, _ := db.GetByOrg(ctx, "org-p"); rec.Verified {
		t.Fatal("the proof followed the organization to another tenant")
	}
	if _, ok, _ := db.ByTenant(ctx, ta); ok {
		t.Fatal("the old tenant is still served")
	}
}
