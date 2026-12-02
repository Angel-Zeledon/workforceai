package postgres

import (
	"context"
	"errors"
	"testing"
	"time"

	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/inboxes"
)

// Integration test of migration 803 (data inboxes). Needs TEST_DATABASE_URL (see store_rls_test.go); skipped
// otherwise.
func TestInboxesPostgres(t *testing.T) {
	env := testStore(t)
	ctx := context.Background()
	seedOrg(t, env.Store, "org-a")
	seedOrg(t, env.Store, "org-b")
	st := &InboxStore{S: env.Store}
	now := time.Now().UTC().Truncate(time.Microsecond)

	hash := inboxes.HashToken("aiwi_token-of-org-a")
	i := inboxes.Inbox{ID: "ibx_1", Name: "Pedidos", Slug: "pedidos", Folder: "/Shared/Imports/pedidos", Allowed: []string{"json", "csv"},
		MaxBytes: 1 << 20, RatePerMin: 30, TokenHash: hash, TokenHint: "abcd", CreatedBy: "u1", CreatedAt: now, UpdatedAt: now}
	if err := st.CreateInbox(ctx, "org-a", i); err != nil {
		t.Fatal(err)
	}
	if err := st.CreateInbox(ctx, "org-b", inboxes.Inbox{ID: "ibx_2", Name: "x", Slug: "x", Folder: "/Shared/x", MaxBytes: 1, RatePerMin: 1,
		TokenHash: hash, CreatedAt: now, UpdatedAt: now}); !errors.Is(err, domain.ErrConflict) {
		t.Fatalf("token hashes are globally unique: %v", err)
	}
	got, err := st.GetInbox(ctx, "org-a", "ibx_1")
	if err != nil || got.Name != "Pedidos" || len(got.Allowed) != 2 || got.TokenHint != "abcd" {
		t.Fatalf("get: %+v %v", got, err)
	}
	if _, err := st.GetInbox(ctx, "org-b", "ibx_1"); !errors.Is(err, domain.ErrNotFound) {
		t.Fatalf("RLS: org-b must not see org-a's inbox: %v", err)
	}
	if l, _ := st.ListInboxes(ctx, "org-b"); len(l) != 0 {
		t.Fatal("RLS: org-b lists nothing")
	}
	org, byHash, err := st.InboxByHash(ctx, hash)
	if err != nil || org != "org-a" || byHash.ID != "ibx_1" {
		t.Fatalf("lookup: %q %+v %v", org, byHash, err)
	}
	if _, _, err := st.InboxByHash(ctx, inboxes.HashToken("other")); !errors.Is(err, domain.ErrNotFound) {
		t.Fatalf("unknown hash: %v", err)
	}

	// pushes and idempotency
	p := inboxes.Push{ID: "psh_1", InboxID: "ibx_1", IdemKey: "k1", Size: 10, ReceivedAt: now}
	if err := st.ReservePush(ctx, "org-a", p); err != nil {
		t.Fatal(err)
	}
	if err := st.ReservePush(ctx, "org-a", inboxes.Push{ID: "psh_2", InboxID: "ibx_1", IdemKey: "k1", ReceivedAt: now}); !errors.Is(err, domain.ErrConflict) {
		t.Fatalf("duplicate key: %v", err)
	}
	p.Files = []inboxes.PushedFile{{FileID: "fil_1", Path: "/Shared/Imports/pedidos/a.json", Name: "a.json", Version: 1, Size: 10, Kind: "json", Created: true}}
	if err := st.CompletePush(ctx, "org-a", p); err != nil {
		t.Fatal(err)
	}
	k, err := st.PushByKey(ctx, "org-a", "ibx_1", "k1")
	if err != nil || k.Status != inboxes.PushDone || len(k.Files) != 1 || k.Files[0].FileID != "fil_1" {
		t.Fatalf("by key: %+v %v", k, err)
	}
	if _, err := st.PushByKey(ctx, "org-b", "ibx_1", "k1"); !errors.Is(err, domain.ErrNotFound) {
		t.Fatalf("RLS on pushes: %v", err)
	}
	if err := st.ReservePush(ctx, "org-a", inboxes.Push{ID: "psh_3", InboxID: "ibx_1", ReceivedAt: now}); err != nil {
		t.Fatal(err)
	}
	if err := st.ReleasePush(ctx, "org-a", "ibx_1", "psh_3"); err != nil {
		t.Fatal(err)
	}
	ps, err := st.Pushes(ctx, "org-a", "ibx_1", 10)
	if err != nil || len(ps) != 1 {
		t.Fatalf("pushes: %+v %v", ps, err)
	}
	got, _ = st.GetInbox(ctx, "org-a", "ibx_1")
	if got.PushCount != 1 || got.LastPushAt == nil {
		t.Fatalf("counters: %+v", got)
	}

	// rotate and revoke
	if err := st.SetToken(ctx, "org-a", "ibx_1", inboxes.HashToken("aiwi_new"), "wxyz", now); err != nil {
		t.Fatal(err)
	}
	if _, _, err := st.InboxByHash(ctx, hash); !errors.Is(err, domain.ErrNotFound) {
		t.Fatal("the old hash is gone")
	}
	if err := st.RevokeInbox(ctx, "org-b", "ibx_1", "u", now); !errors.Is(err, domain.ErrNotFound) {
		t.Fatalf("RLS on revoke: %v", err)
	}
	if err := st.RevokeInbox(ctx, "org-a", "ibx_1", "u1", now); err != nil {
		t.Fatal(err)
	}
	got, _ = st.GetInbox(ctx, "org-a", "ibx_1")
	if got.RevokedAt == nil || got.RevokedBy != "u1" {
		t.Fatalf("revoked: %+v", got)
	}
}

// Migration 836: trigger configuration, the per-hour count and the payload-hash dedupe, all under RLS.
func TestInboxTriggersPostgres(t *testing.T) {
	env := testStore(t)
	ctx := context.Background()
	seedOrg(t, env.Store, "org-a")
	seedOrg(t, env.Store, "org-b")
	st := &InboxStore{S: env.Store}
	now := time.Now().UTC().Truncate(time.Microsecond)

	i := inboxes.Inbox{ID: "ibx_t", Name: "Leads", Slug: "leads", Folder: "/Shared/Imports/leads", Allowed: []string{"json"}, MaxBytes: 1 << 20, RatePerMin: 30,
		TokenHash: inboxes.HashToken("aiwi_trigger"), CreatedBy: "u1", CreatedAt: now, UpdatedAt: now}
	if err := st.CreateInbox(ctx, "org-a", i); err != nil {
		t.Fatal(err)
	}
	got, err := st.GetInbox(ctx, "org-a", "ibx_t")
	if err != nil || got.Trigger.Enabled || got.Trigger.MaxPerHour != inboxes.DefaultTriggerHour {
		t.Fatalf("a new inbox has no trigger: %+v %v", got.Trigger, err)
	}

	tr := inboxes.Trigger{Enabled: true, Instruction: "Clasifica este lead", OfficeID: "off1", AgentID: "sales", MaxPerHour: 3, RequestedBy: "u1"}
	if err := st.SetTrigger(ctx, "org-a", "ibx_t", tr, now); err != nil {
		t.Fatal(err)
	}
	if err := st.SetTrigger(ctx, "org-b", "ibx_t", tr, now); !errors.Is(err, domain.ErrNotFound) {
		t.Fatalf("RLS: org-b cannot set the trigger of org-a: %v", err)
	}
	got, _ = st.GetInbox(ctx, "org-a", "ibx_t")
	if got.Trigger != tr {
		t.Fatalf("trigger: %+v", got.Trigger)
	}
	_, byHash, err := st.InboxByHash(ctx, i.TokenHash)
	if err != nil || byHash.Trigger != tr {
		t.Fatalf("the token lookup carries the trigger: %+v %v", byHash.Trigger, err)
	}

	for n, id := range []string{"psh_a", "psh_b"} {
		p := inboxes.Push{ID: id, InboxID: "ibx_t", Size: 1, ReceivedAt: now}
		if err := st.ReservePush(ctx, "org-a", p); err != nil {
			t.Fatal(err)
		}
		if err := st.MarkTriggered(ctx, "org-a", "ibx_t", id, "hash-"+id, "req_"+id, now.Add(time.Duration(-n)*time.Hour*2+time.Minute)); err != nil {
			t.Fatal(err)
		}
	}
	n, dup, err := st.TriggerActivity(ctx, "org-a", "ibx_t", now.Add(-time.Hour), "hash-psh_a")
	if err != nil || n != 1 || !dup {
		t.Fatalf("last hour: n=%d dup=%v err=%v (psh_b is two hours old)", n, dup, err)
	}
	n, dup, _ = st.TriggerActivity(ctx, "org-a", "ibx_t", now.Add(-3*time.Hour), "hash-psh_b")
	if n != 2 || !dup {
		t.Fatalf("last 3 hours: n=%d dup=%v", n, dup)
	}
	if _, dup, _ = st.TriggerActivity(ctx, "org-a", "ibx_t", now.Add(-time.Hour), "other"); dup {
		t.Fatal("a different payload is not a duplicate")
	}
	if _, dup, _ = st.TriggerActivity(ctx, "org-a", "ibx_t", now.Add(-time.Hour), ""); dup {
		t.Fatal("an empty hash never matches")
	}
	if n, _, _ = st.TriggerActivity(ctx, "org-b", "ibx_t", now.Add(-24*time.Hour), ""); n != 0 {
		t.Fatalf("RLS: org-b sees %d triggers of org-a", n)
	}
}

// Migration 839: email mode, sender allowlist and the sealed signing key round-trip and stay per organization.
func TestInboxEmailModePostgres(t *testing.T) {
	env := testStore(t)
	ctx := context.Background()
	seedOrg(t, env.Store, "org-a")
	seedOrg(t, env.Store, "org-b")
	st := &InboxStore{S: env.Store}
	now := time.Now().UTC().Truncate(time.Microsecond)
	i := inboxes.Inbox{ID: "ibx_e1", Name: "Correo", Slug: "correo", Folder: "/Shared/Imports/correo", Allowed: []string{"files"}, MaxBytes: 1 << 20,
		RatePerMin: 30, TokenHash: inboxes.HashToken("aiwi_email-token"), TokenHint: "oken", CreatedBy: "u1", CreatedAt: now, UpdatedAt: now,
		Mode: inboxes.ModeEmail, Email: inboxes.EmailConfig{Provider: inboxes.ProviderMailgun, SenderAllow: []string{"@acme.com", "a@b.io"}, SigningKeySealed: []byte{1, 2, 3}}}
	if err := st.CreateInbox(ctx, "org-a", i); err != nil {
		t.Fatal(err)
	}
	got, err := st.GetInbox(ctx, "org-a", "ibx_e1")
	if err != nil || got.Mode != inboxes.ModeEmail || got.Email.Provider != "mailgun" || len(got.Email.SenderAllow) != 2 || len(got.Email.SigningKeySealed) != 3 {
		t.Fatalf("email inbox: %+v %v", got, err)
	}
	if err := st.SetEmail(ctx, "org-a", "ibx_e1", inboxes.EmailConfig{Provider: inboxes.ProviderPostmark, SenderAllow: []string{}}, now); err != nil {
		t.Fatal(err)
	}
	got, _ = st.GetInbox(ctx, "org-a", "ibx_e1")
	if got.Email.Provider != "postmark" || len(got.Email.SenderAllow) != 0 || len(got.Email.SigningKeySealed) != 0 {
		t.Fatalf("after SetEmail: %+v", got.Email)
	}
	if err := st.SetEmail(ctx, "org-b", "ibx_e1", inboxes.EmailConfig{Provider: "auto"}, now); !errors.Is(err, domain.ErrNotFound) {
		t.Fatalf("RLS: org-b must not touch org-a's inbox: %v", err)
	}
	// a plain data inbox keeps the defaults
	if err := st.CreateInbox(ctx, "org-a", inboxes.Inbox{ID: "ibx_d1", Name: "d", Slug: "d", Folder: "/Shared/d", MaxBytes: 1, RatePerMin: 1,
		TokenHash: inboxes.HashToken("aiwi_other"), CreatedAt: now, UpdatedAt: now}); err != nil {
		t.Fatal(err)
	}
	d, _ := st.GetInbox(ctx, "org-a", "ibx_d1")
	if d.Mode != inboxes.ModeData || d.Email.Provider != "auto" {
		t.Fatalf("defaults: %q %q", d.Mode, d.Email.Provider)
	}
}
