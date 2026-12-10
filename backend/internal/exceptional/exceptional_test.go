package exceptional

import (
	"context"
	"errors"
	"testing"
	"time"
)

func TestStandardAccessFlow(t *testing.T) {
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
	if err != nil || c.Hours != DefaultHours || c.State(now) != "pending" || c.Kind != KindStandard || c.Mode != ModeRead {
		t.Fatalf("request: %+v %v", c, err)
	}
	if _, ok := s.Active(ctx, "o", "ana", "legal"); ok {
		t.Fatal("a pending request opens nothing")
	}
	if _, err := s.Decide(ctx, "o", c.ID, "ana", RoleLeader, true, ""); !errors.Is(err, ErrSamePerson) {
		t.Fatalf("the person who asked approved their own request: %v", err)
	}
	if _, err := s.Decide(ctx, "o", c.ID, "beto", RoleCompliance, true, ""); !errors.Is(err, ErrNotEligible) {
		t.Fatalf("compliance decided a standard case, which is the leader's: %v", err)
	}
	c, err = s.Decide(ctx, "o", c.ID, "beto", RoleLeader, true, "ok, caso confirmado")
	if err != nil || c.State(now) != "active" || !c.ExpiresAt.Equal(now.Add(72*time.Hour)) || len(c.Approvals) != 1 {
		t.Fatalf("approve: %+v %v", c, err)
	}
	if _, err := s.Decide(ctx, "o", c.ID, "carla", RoleLeader, false, ""); !errors.Is(err, ErrDecided) {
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
	// it expires by itself, to the second
	now = c.ExpiresAt.Add(-time.Second)
	if _, ok := s.Active(ctx, "o", "ana", "legal"); !ok {
		t.Fatal("one second before the end it must still be open")
	}
	now = *c.ExpiresAt
	if _, ok := s.Active(ctx, "o", "ana", "legal"); ok {
		t.Fatal("the access outlived its time")
	}
	cs, _ := s.List(ctx, "o", "legal")
	if len(cs) != 1 || cs[0].State(now) != "expired" || !cs[0].VisibleToLeader(now) {
		t.Fatalf("the leader must still see the case afterwards: %+v", cs)
	}
	// revoke and deny
	c2, _ := s.Request(ctx, "o", "ana", "legal", "Legal", "segunda investigación interna", 24)
	c2, _ = s.Decide(ctx, "o", c2.ID, "beto", RoleLeader, true, "")
	if c2, err = s.Revoke(ctx, "o", c2.ID, "beto"); err != nil || c2.State(now) != "revoked" {
		t.Fatalf("revoke: %+v %v", c2, err)
	}
	if _, ok := s.Active(ctx, "o", "ana", "legal"); ok {
		t.Fatal("a revoked access is still open")
	}
	c3, _ := s.Request(ctx, "o", "ana", "legal", "Legal", "tercera investigación interna", 24)
	if c3, err = s.Decide(ctx, "o", c3.ID, "beto", RoleLeader, false, "no procede"); err != nil || c3.State(now) != "denied" {
		t.Fatalf("deny: %+v %v", c3, err)
	}
}

// An investigation needs two different people of compliance; the clock of the access starts with the second.
func TestInvestigationNeedsTwoApprovers(t *testing.T) {
	ctx := context.Background()
	now := time.Date(2026, 12, 7, 10, 0, 0, 0, time.UTC)
	s := &Service{Store: &MemStore{}, Now: func() time.Time { return now }}
	in := Input{By: "ana", OfficeID: "rrhh", OfficeName: "RR. HH.", Reason: "denuncia interna número 7", Kind: KindInvestigation, Hours: 24}
	c, err := s.Open(ctx, "o", in)
	if err != nil || c.Needed() != 2 {
		t.Fatalf("open: %+v %v", c, err)
	}
	if _, err := s.Decide(ctx, "o", c.ID, "ana", RoleCompliance, true, ""); !errors.Is(err, ErrSamePerson) {
		t.Fatalf("the requester approved their own investigation: %v", err)
	}
	if _, err := s.Decide(ctx, "o", c.ID, "lider", RoleLeader, true, ""); !errors.Is(err, ErrNotEligible) {
		t.Fatalf("the leader approved an investigation alone: %v", err)
	}
	c, err = s.Decide(ctx, "o", c.ID, "beto", RoleCompliance, true, "primero")
	if err != nil || c.State(now) != "pending" || len(c.Approvals) != 1 {
		t.Fatalf("one approval must not open it: %+v %v", c, err)
	}
	if _, ok := s.Active(ctx, "o", "ana", "rrhh"); ok {
		t.Fatal("one approval of two opened the access")
	}
	if _, err := s.Decide(ctx, "o", c.ID, "beto", RoleCompliance, true, "otra vez"); !errors.Is(err, ErrSamePerson) {
		t.Fatalf("the same person approved twice: %v", err)
	}
	now = now.Add(5 * time.Hour)
	c, err = s.Decide(ctx, "o", c.ID, "carla", RoleCompliance, true, "segundo")
	if err != nil || c.State(now) != "active" || !c.ExpiresAt.Equal(now.Add(24*time.Hour)) || len(c.Approvals) != 2 {
		t.Fatalf("second approval: %+v %v", c, err)
	}
	// a single denial closes it
	c2, _ := s.Open(ctx, "o", in)
	if c2, err = s.Decide(ctx, "o", c2.ID, "beto", RoleCompliance, false, "sin base"); err != nil || c2.State(now) != "denied" {
		t.Fatalf("denial: %+v %v", c2, err)
	}
}

// A confidential investigation needs its legal basis and stays out of the leader's sight until it is closed.
func TestConfidentialInvestigation(t *testing.T) {
	ctx := context.Background()
	now := time.Date(2026, 12, 7, 10, 0, 0, 0, time.UTC)
	s := &Service{Store: &MemStore{}, Now: func() time.Time { return now }}
	base := Input{By: "ana", OfficeID: "rrhh", OfficeName: "RR. HH.", Reason: "posible fraude de nómina", Kind: KindInvestigation, Confidential: true}
	if _, err := s.Open(ctx, "o", base); err == nil {
		t.Fatal("a confidential investigation without legal basis was accepted")
	}
	std := base
	std.Kind, std.LegalBasis = KindStandard, "requerimiento judicial 55/2026"
	if _, err := s.Open(ctx, "o", std); err == nil {
		t.Fatal("a confidential standard request was accepted")
	}
	base.LegalBasis = "requerimiento judicial 55/2026"
	c, err := s.Open(ctx, "o", base)
	if err != nil {
		t.Fatal(err)
	}
	if c.VisibleToLeader(now) {
		t.Fatal("the leader sees a pending confidential investigation")
	}
	c, _ = s.Decide(ctx, "o", c.ID, "beto", RoleCompliance, true, "")
	c, _ = s.Decide(ctx, "o", c.ID, "carla", RoleCompliance, true, "")
	if c.State(now) != "active" || c.VisibleToLeader(now) {
		t.Fatalf("an active confidential investigation is hidden from the leader: %+v", c)
	}
	now = now.Add(73 * time.Hour)
	if !c.VisibleToLeader(now) {
		t.Fatal("after closing, the leader is told")
	}
	// a denied confidential one never opened anything: the leader never hears of it
	d, _ := s.Open(ctx, "o", base)
	d, _ = s.Decide(ctx, "o", d.ID, "beto", RoleCompliance, false, "")
	if d.VisibleToLeader(now) {
		t.Fatal("the leader is told about a denied confidential investigation")
	}
}
