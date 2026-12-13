package auth

import (
	"context"
	"errors"
	"sync/atomic"
	"testing"
	"time"
)

// An access with an end date: at the date every door closes at once (requests, refresh, new login), with no sweep.
func TestAccessGateClosesEveryDoor(t *testing.T) {
	e := newEnv(t)
	ctx := context.Background()
	owner := e.register(t, "boss@acme.test", "Acme")
	cid := e.addUserTo(t, owner, "cris@ext.test", RoleMember)
	op := e.principal(t, owner)
	var ended atomic.Bool
	e.svc.SetAccessGate(func(_ context.Context, org, user string) error {
		if ended.Load() && user == cid {
			return ErrAccessEnded
		}
		return nil
	})
	cs, err := e.svc.Login(ctx, LoginInput{Email: "cris@ext.test", Password: goodPW, OrgID: op.OrgID}, ClientMeta{})
	if err != nil {
		t.Fatalf("login before the end: %v", err)
	}
	if _, err := e.svc.Authenticate(ctx, cs.AccessToken); err != nil {
		t.Fatalf("authenticate before the end: %v", err)
	}
	ended.Store(true)
	e.clock.Advance(time.Second)
	if _, err := e.svc.Authenticate(ctx, cs.AccessToken); !errors.Is(err, ErrUnauthenticated) {
		t.Fatalf("a live token after the end date: %v", err)
	}
	if _, err := e.svc.Refresh(ctx, cs.RefreshToken, ClientMeta{}); !errors.Is(err, ErrAccessEnded) {
		t.Fatalf("refresh after the end date: %v", err)
	}
	if _, err := e.svc.Refresh(ctx, cs.RefreshToken, ClientMeta{}); err == nil {
		t.Fatal("the family died with the first refused refresh")
	}
	if _, err := e.svc.Login(ctx, LoginInput{Email: "cris@ext.test", Password: goodPW, OrgID: op.OrgID}, ClientMeta{}); !errors.Is(err, ErrAccessEnded) {
		t.Fatalf("a new login after the end date: %v", err)
	}
	// the owner is untouched
	if _, err := e.svc.Authenticate(ctx, owner.AccessToken); err != nil {
		t.Fatalf("owner: %v", err)
	}
	// a gate that cannot tell fails closed
	e.svc.SetAccessGate(func(context.Context, string, string) error { return errors.New("down") })
	if _, err := e.svc.Authenticate(ctx, owner.AccessToken); err == nil {
		t.Fatal("an unreadable gate must not let anybody in")
	}
}
