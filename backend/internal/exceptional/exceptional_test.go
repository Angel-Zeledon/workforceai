package exceptional

import (
	"context"
	"errors"
	"testing"
	"time"
)

func TestExceptionalAccessFlow(t *testing.T) {
	ctx := context.Background()
	now := time.Date(2026, 12, 7, 10, 0, 0, 0, time.UTC)
	s := &Service{Store: &MemStore{}, Now: func() time.Time { return now }}

	if _, err := s.Request(ctx, "o", "ana", "legal", "Legal", "corto", 0); err == nil {
		t.Fatal("a request without a real reason was accepted")
	}
	if _, err := s.Request(ctx, "o", "ana", "legal", "Legal", "investigación interna caso 12", 500); err == nil {
		t.Fatal("more than a week was accepted")
	}
	c, err := s.Request(ctx, "o", "ana", "legal", "Legal", "investigación interna caso 12", 0)
	if err != nil || c.Hours != DefaultHours || c.State(now) != "pending" {
		t.Fatalf("request: %+v %v", c, err)
	}
	if _, ok := s.Active(ctx, "o", "ana", "legal"); ok {
		t.Fatal("a pending request opens nothing")
	}
	if _, err := s.Decide(ctx, "o", c.ID, "ana", true, ""); !errors.Is(err, ErrSamePerson) {
		t.Fatalf("the person who asked approved their own request: %v", err)
	}
	c, err = s.Decide(ctx, "o", c.ID, "beto", true, "ok, caso confirmado")
	if err != nil || c.State(now) != "active" || !c.ExpiresAt.Equal(now.Add(72*time.Hour)) {
		t.Fatalf("approve: %+v %v", c, err)
	}
	if _, err := s.Decide(ctx, "o", c.ID, "carla", false, ""); !errors.Is(err, ErrDecided) {
		t.Fatalf("a decided case was decided again: %v", err)
	}
	if _, ok := s.Active(ctx, "o", "ana", "legal"); !ok {
		t.Fatal("the approved access must be active for who asked")
	}
	if _, ok := s.Active(ctx, "o", "beto", "legal"); ok {
		t.Fatal("the approver must not get the access")
	}
	if _, ok := s.Active(ctx, "o", "ana", "ventas"); ok {
		t.Fatal("the access is for that department only")
	}
	if _, ok := s.Active(ctx, "other-org", "ana", "legal"); ok {
		t.Fatal("the access must not cross organizations")
	}
	// it expires by itself
	now = now.Add(73 * time.Hour)
	if _, ok := s.Active(ctx, "o", "ana", "legal"); ok {
		t.Fatal("the access outlived its time")
	}
	cs, _ := s.List(ctx, "o", "legal")
	if len(cs) != 1 || cs[0].State(now) != "expired" {
		t.Fatalf("the leader must still see the case afterwards: %+v", cs)
	}
	// revoke and deny
	c2, _ := s.Request(ctx, "o", "ana", "legal", "Legal", "segunda investigación interna", 24)
	c2, _ = s.Decide(ctx, "o", c2.ID, "beto", true, "")
	if c2, err = s.Revoke(ctx, "o", c2.ID, "beto"); err != nil || c2.State(now) != "revoked" {
		t.Fatalf("revoke: %+v %v", c2, err)
	}
	if _, ok := s.Active(ctx, "o", "ana", "legal"); ok {
		t.Fatal("a revoked access is still open")
	}
	c3, _ := s.Request(ctx, "o", "ana", "legal", "Legal", "tercera investigación interna", 24)
	if c3, err = s.Decide(ctx, "o", c3.ID, "beto", false, "no procede"); err != nil || c3.State(now) != "denied" {
		t.Fatalf("deny: %+v %v", c3, err)
	}
}
