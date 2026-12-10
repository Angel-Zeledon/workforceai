package postgres

import (
	"context"
	"errors"
	"sync"
	"testing"
	"time"

	"aiworkforce/backend/internal/agentid"
)

// Migration 1270: keys, epochs and issued credentials per organization (RLS), one active key, single-use credentials.
func TestAgentIdentityStorePg(t *testing.T) {
	env := testStore(t)
	ctx := context.Background()
	seedOrg(t, env.Store, "org-a")
	seedOrg(t, env.Store, "org-b")
	st := &agentid.PG{DB: env.Store, OrgIDs: func(context.Context) []string { return []string{"org-a", "org-b"} }}
	now := time.Now().UTC().Truncate(time.Microsecond)

	pub := make([]byte, 32)
	pub[0] = 1
	k1 := agentid.Key{KID: "k-00000001", Public: pub, Sealed: []byte("sealed"), Status: agentid.KeyActive, CreatedAt: now}
	if err := st.AddKey(ctx, "org-a", k1); err != nil {
		t.Fatal(err)
	}
	k2 := agentid.Key{KID: "k-00000002", Public: pub, Sealed: []byte("sealed2"), Status: agentid.KeyActive, CreatedAt: now}
	if err := st.AddKey(ctx, "org-a", k2); !errors.Is(err, agentid.ErrActiveExists) {
		t.Fatalf("two active keys: %v", err)
	}
	if err := st.AddKey(ctx, "org-b", k2); err != nil {
		t.Fatalf("another organization has its own active key: %v", err)
	}
	if keys, _ := st.Keys(ctx, "org-a"); len(keys) != 1 || keys[0].KID != "k-00000001" || string(keys[0].Sealed) != "sealed" {
		t.Fatalf("keys of org-a = %+v", keys)
	}
	if err := st.SetKeyStatus(ctx, "org-a", "k-00000001", agentid.KeyRetired, now); err != nil {
		t.Fatal(err)
	}
	if err := st.AddKey(ctx, "org-a", k2); err != nil {
		t.Fatalf("a new active key after retiring the old: %v", err)
	}
	if err := st.SetKeyStatus(ctx, "org-a", "k-00000002", agentid.KeyRevoked, now); err != nil {
		t.Fatal(err)
	}
	if keys, _ := st.Keys(ctx, "org-a"); len(keys) != 1 || keys[0].Status != agentid.KeyRetired || keys[0].RetiredAt.IsZero() {
		t.Fatalf("a revoked key must not be listed: %+v", keys)
	}
	if err := st.SetKeyStatus(ctx, "org-b", "k-00000001", agentid.KeyRevoked, now); !errors.Is(err, agentid.ErrNotFound) {
		t.Fatalf("org-b touched a key of org-a: %v", err)
	}
	if err := st.AddKey(ctx, "org-a", agentid.Key{KID: "k-00000003", Public: pub[:5], Status: agentid.KeyRetired, CreatedAt: now}); err == nil {
		t.Fatal("the database accepted a public key of 5 bytes")
	}

	// epochs
	if s, _ := st.State(ctx, "org-a", "agent:ana"); s.Epoch != 0 {
		t.Fatalf("epoch = %+v", s)
	}
	s1, err := st.Revoke(ctx, "org-a", "agent:ana", "u-ti", "leak", now)
	if err != nil || s1.Epoch != 1 || s1.RevokedBy != "u-ti" || !s1.RevokedAt.Equal(now) {
		t.Fatalf("revoke = %+v %v", s1, err)
	}
	if s2, _ := st.Revoke(ctx, "org-a", "agent:ana", "u-ti", "again", now); s2.Epoch != 2 {
		t.Fatalf("second revoke = %+v", s2)
	}
	if s, _ := st.State(ctx, "org-b", "agent:ana"); s.Epoch != 0 {
		t.Fatal("the epoch leaked to org-b")
	}

	// credentials
	rec := agentid.Record{JTI: "jti-00000001", Subject: "agent:ana", Audience: "conn", OnBehalfOf: "u-7", KID: "k-00000001", IssuedAt: now, ExpiresAt: now.Add(2 * time.Minute)}
	if err := st.Add(ctx, "org-a", rec); err != nil {
		t.Fatal(err)
	}
	if _, err := st.Touch(ctx, "org-b", rec.JTI, false, now); !errors.Is(err, agentid.ErrUnknownJTI) {
		t.Fatalf("org-b sees a credential of org-a: %v", err)
	}
	if _, err := st.Touch(ctx, "org-a", rec.JTI, false, now); err != nil {
		t.Fatal(err)
	}
	var wg sync.WaitGroup
	var mu sync.Mutex
	first, replays := 0, 0
	for range 12 {
		wg.Add(1)
		go func() {
			defer wg.Done()
			_, err := st.Touch(ctx, "org-a", rec.JTI, true, now)
			mu.Lock()
			defer mu.Unlock()
			switch {
			case err == nil:
				first++
			case errors.Is(err, agentid.ErrReplay):
				replays++
			default:
				t.Errorf("touch: %v", err)
			}
		}()
	}
	wg.Wait()
	if first != 1 || replays != 11 {
		t.Fatalf("consumed %d times, %d replays", first, replays)
	}
	got, _ := st.Recent(ctx, "org-a", "agent:ana", now.Add(-time.Hour), 10)
	if len(got) != 1 || got[0].OnBehalfOf != "u-7" || got[0].UsedAt.IsZero() {
		t.Fatalf("recent = %+v", got)
	}
	if got, _ := st.Recent(ctx, "org-b", "agent:ana", now.Add(-time.Hour), 10); len(got) != 0 {
		t.Fatal("recent credentials leaked to org-b")
	}
	if n, err := st.PurgeExpired(ctx, now.Add(time.Hour)); err != nil || n != 1 {
		t.Fatalf("purge = %d %v", n, err)
	}
	if got, _ := st.Recent(ctx, "org-a", "agent:ana", now.Add(-time.Hour), 10); len(got) != 0 {
		t.Fatal("the expired credential was not purged")
	}
}
