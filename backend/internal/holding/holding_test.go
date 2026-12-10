package holding_test

import (
	"context"
	"encoding/json"
	"errors"
	"testing"
	"time"

	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/holding"
	"aiworkforce/backend/internal/holding/holdingtest"
)

type users map[string]string

func (u users) UserIDByEmail(_ context.Context, e string) (string, bool, error) {
	id, ok := u[e]
	return id, ok, nil
}

type figs map[string]holding.CompanyFigures

func (f figs) Company(_ context.Context, org string) (holding.CompanyFigures, error) {
	c, ok := f[org]
	if !ok {
		return holding.CompanyFigures{}, errors.New("down")
	}
	return c, nil
}

func newSvc() (*holding.Service, *time.Time) {
	now := time.Date(2026, 12, 9, 10, 0, 0, 0, time.UTC)
	return &holding.Service{Store: holding.NewMemStore(), Users: users{"cfo@norte.mx": "u-cfo"}, Now: func() time.Time { return now },
		Figures: figs{
			"org-a": {Name: "Norte Alimentos", Agents: 12, MonthSpendUSD: 100.5, Tasks: 40, LegalHolds: 1, ZeroRetention: true, HomeRegion: "mx", OwnKey: true},
			"org-b": {Name: "Norte Logística", Agents: 8, MonthSpendUSD: 50, Tasks: 10, HomeRegion: "mx"},
		}}, &now
}

func TestMemStoreContract(t *testing.T) {
	holdingtest.Run(t, holding.NewMemStore(), [3]string{"u1", "u2", "u3"}, [3]string{"o1", "o2", "o3"})
}

func TestJoinNeedsADirectorsCodeAndOnlyWorksOnce(t *testing.T) {
	s, now := newSvc()
	ctx := context.Background()
	h, err := s.Create(ctx, "u-ceo", "Grupo Norte")
	if err != nil {
		t.Fatal(err)
	}
	if _, _, err := s.InviteCode(ctx, "u-stranger", h.ID); !errors.Is(err, holding.ErrNotDirector) {
		t.Fatalf("a stranger made a code: %v", err)
	}
	code, exp, err := s.InviteCode(ctx, "u-ceo", h.ID)
	if err != nil || !exp.After(*now) {
		t.Fatal(err)
	}
	if _, err := s.Join(ctx, "org-a", "u-owner-a", "hld_wrong"); !errors.Is(err, holding.ErrBadCode) {
		t.Fatalf("wrong code: %v", err)
	}
	if got, err := s.Join(ctx, "org-a", "u-owner-a", code); err != nil || got.ID != h.ID {
		t.Fatalf("join = %+v %v", got, err)
	}
	if _, err := s.Join(ctx, "org-b", "u-owner-b", code); !errors.Is(err, holding.ErrBadCode) {
		t.Fatalf("a used code joined another company: %v", err)
	}
	code2, _, _ := s.InviteCode(ctx, "u-ceo", h.ID)
	if _, err := s.Join(ctx, "org-a", "u-owner-a", code2); !errors.Is(err, holding.ErrAlreadyInHolding) {
		t.Fatalf("a company joined twice: %v", err)
	}
	// the code is stored hashed and expires
	*now = now.Add(holding.CodeTTL + time.Second)
	if _, err := s.Join(ctx, "org-b", "u-owner-b", code2); !errors.Is(err, holding.ErrBadCode) {
		t.Fatalf("an expired code joined: %v", err)
	}
}

func TestConsolidatedFiguresAreForTheDirectionOnly(t *testing.T) {
	s, _ := newSvc()
	ctx := context.Background()
	h, _ := s.Create(ctx, "u-ceo", "Grupo Norte")
	for _, org := range []string{"org-a", "org-b", "org-down"} {
		code, _, _ := s.InviteCode(ctx, "u-ceo", h.ID)
		if _, err := s.Join(ctx, org, "owner", code); err != nil {
			t.Fatal(err)
		}
	}
	if _, err := s.Consolidated(ctx, "u-owner-a", h.ID); !errors.Is(err, holding.ErrNotDirector) {
		t.Fatalf("the owner of a member company read the group: %v", err)
	}
	f, err := s.Consolidated(ctx, "u-ceo", h.ID)
	if err != nil {
		t.Fatal(err)
	}
	if f.Totals.Companies != 3 || f.Totals.Agents != 20 || f.Totals.MonthSpendUSD != 150.5 || f.Totals.Tasks != 50 || f.Totals.LegalHolds != 1 ||
		f.Totals.ZeroRetention != 1 || f.Totals.OwnKey != 1 || f.Totals.WithRegion != 2 {
		t.Fatalf("totals = %+v", f.Totals)
	}
	var down int
	for _, c := range f.Companies {
		if c.FigureUnavailable {
			down++
		}
	}
	if down != 1 {
		t.Fatalf("a company whose counters fail must be listed as unavailable and left out of the totals: %+v", f.Companies)
	}
	// compliance against the floor
	s.SetPolicy(ctx, "u-ceo", h.ID, true, []string{"mx"})
	f, _ = s.Consolidated(ctx, "u-ceo", h.ID)
	if f.Totals.CompliantCompanies != 1 { // only org-a has zero retention
		t.Fatalf("compliant = %d", f.Totals.CompliantCompanies)
	}
}

func TestFloorPolicyAppliesToMembersOnly(t *testing.T) {
	s, _ := newSvc()
	ctx := context.Background()
	h, _ := s.Create(ctx, "u-ceo", "Grupo Norte")
	code, _, _ := s.InviteCode(ctx, "u-ceo", h.ID)
	s.Join(ctx, "org-a", "o", code)
	if _, _, err := s.SetPolicy(ctx, "u-owner-a", h.ID, true, nil); !errors.Is(err, holding.ErrNotDirector) {
		t.Fatalf("a company owner set the group's policy: %v", err)
	}
	old, now, err := s.SetPolicy(ctx, "u-ceo", h.ID, true, []string{"MX", "mx", " us "})
	if err != nil || old.ZeroRetention || !now.ZeroRetention || len(now.DataRegions) != 2 {
		t.Fatalf("policy = %+v %+v %v", old, now, err)
	}
	if p, _ := s.FloorFor(ctx, "org-a"); !p.ZeroRetention {
		t.Fatal("the member does not see the floor")
	}
	if p, _ := s.FloorFor(ctx, "org-outside"); p.ZeroRetention {
		t.Fatal("a company outside the holding got the floor")
	}
	if _, err := s.Leave(ctx, "org-a"); err != nil {
		t.Fatal(err)
	}
	if p, _ := s.FloorFor(ctx, "org-a"); p.ZeroRetention {
		t.Fatal("the floor stays after leaving")
	}
}

func TestTemplatesGoDownwardOnlyToMembersOfTheSameHolding(t *testing.T) {
	s, _ := newSvc()
	ctx := context.Background()
	h1, _ := s.Create(ctx, "u-ceo", "Grupo Norte")
	h2, _ := s.Create(ctx, "u-other", "Otro grupo")
	c1, _, _ := s.InviteCode(ctx, "u-ceo", h1.ID)
	c2, _, _ := s.InviteCode(ctx, "u-other", h2.ID)
	s.Join(ctx, "org-a", "o", c1)
	s.Join(ctx, "org-x", "o", c2)
	tpl, err := s.ShareTemplate(ctx, "u-ceo", h1.ID, "Cuentas por pagar", json.RawMessage(`{"format":"x"}`))
	if err != nil {
		t.Fatal(err)
	}
	if _, err := s.ShareTemplate(ctx, "u-owner-a", h1.ID, "x", json.RawMessage(`{}`)); !errors.Is(err, holding.ErrNotDirector) {
		t.Fatalf("a company shared into the group: %v", err)
	}
	if _, err := s.ShareTemplate(ctx, "u-ceo", h1.ID, "bad", json.RawMessage(`{nope`)); !errors.Is(err, domain.ErrInvalid) {
		t.Fatalf("invalid JSON accepted: %v", err)
	}
	if got, err := s.TemplateForCompany(ctx, "org-a", tpl.ID); err != nil || string(got.Body) == "" {
		t.Fatalf("member = %+v %v", got, err)
	}
	if _, err := s.TemplateForCompany(ctx, "org-x", tpl.ID); !errors.Is(err, domain.ErrNotFound) {
		t.Fatalf("a company of ANOTHER holding received the template: %v", err)
	}
	if _, err := s.TemplateForCompany(ctx, "org-outside", tpl.ID); !errors.Is(err, domain.ErrNotFound) {
		t.Fatalf("a company outside any holding received it: %v", err)
	}
	if ts, _ := s.TemplatesFor(ctx, "org-a"); len(ts) != 1 || len(ts[0].Body) != 0 {
		t.Fatalf("the list must not carry the body: %+v", ts)
	}
	if err := s.RetireTemplate(ctx, "u-ceo", h1.ID, tpl.ID); err != nil {
		t.Fatal(err)
	}
	if _, err := s.TemplateForCompany(ctx, "org-a", tpl.ID); !errors.Is(err, domain.ErrNotFound) {
		t.Fatalf("a retired template is still offered: %v", err)
	}
}

func TestSwitcherListsOnlyCompaniesThePersonBelongsTo(t *testing.T) {
	s, _ := newSvc()
	ctx := context.Background()
	h, _ := s.Create(ctx, "u-ceo", "Grupo Norte")
	for _, org := range []string{"org-a", "org-b", "org-c"} {
		code, _, _ := s.InviteCode(ctx, "u-ceo", h.ID)
		s.Join(ctx, org, "o", code)
	}
	// Ana belongs to a and b (and to org-z outside the holding); org-c is in the holding but she is not a member
	groups, err := s.Switcher(ctx, "u-ana", "org-b", []holding.Member{{OrgID: "org-a", Role: "member"}, {OrgID: "org-z", Role: "owner"}, {OrgID: "org-b", Role: "admin"}})
	if err != nil || len(groups) != 1 || groups[0].Holding.ID != h.ID || groups[0].Director {
		t.Fatalf("groups = %+v %v", groups, err)
	}
	cs := groups[0].Companies
	if len(cs) != 2 || cs[0].OrgID != "org-a" || cs[1].OrgID != "org-b" || !cs[1].Current || cs[0].Current {
		t.Fatalf("companies = %+v", cs)
	}
	for _, c := range cs {
		if c.OrgID == "org-c" {
			t.Fatal("a company the person does not belong to is in the switcher")
		}
	}
	if g, _ := s.Switcher(ctx, "u-ceo", "org-a", []holding.Member{{OrgID: "org-a", Role: "owner"}}); len(g) != 1 || !g[0].Director {
		t.Fatalf("director flag = %+v", g)
	}
}

func TestDirectorsByEmailAndTheLastOneStays(t *testing.T) {
	s, _ := newSvc()
	ctx := context.Background()
	h, _ := s.Create(ctx, "u-ceo", "Grupo Norte")
	if _, err := s.AddDirector(ctx, "u-ceo", h.ID, "nobody@x.com"); !errors.Is(err, domain.ErrNotFound) {
		t.Fatalf("unknown e-mail: %v", err)
	}
	id, err := s.AddDirector(ctx, "u-ceo", h.ID, " CFO@norte.mx ")
	if err != nil || id != "u-cfo" {
		t.Fatalf("add = %q %v", id, err)
	}
	if err := s.RemoveDirector(ctx, "u-cfo", h.ID, "u-ceo"); err != nil {
		t.Fatal(err)
	}
	if err := s.RemoveDirector(ctx, "u-cfo", h.ID, "u-cfo"); !errors.Is(err, domain.ErrConflict) {
		t.Fatalf("the last director left: %v", err)
	}
	if _, err := s.Consolidated(ctx, "u-ceo", h.ID); !errors.Is(err, holding.ErrNotDirector) {
		t.Fatalf("a removed director still reads: %v", err)
	}
}
