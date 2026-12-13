package api

import (
	"context"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
	"time"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/membership"
	"aiworkforce/backend/internal/needsyou"
)

func TestMemberEndingDueWindow(t *testing.T) {
	now := time.Date(2026, 12, 9, 10, 0, 0, 0, time.UTC)
	at := func(days int, hours int) membership.Profile {
		e := now.AddDate(0, 0, days).Add(time.Duration(hours) * time.Hour)
		return membership.Profile{UserID: "cris", Kind: membership.KindContractor, SponsorID: "ana", EndsAt: &e}
	}
	cases := []struct {
		name      string
		p         membership.Profile
		ok, ended bool
		left      int
	}{
		{"no end date", membership.Profile{UserID: "x"}, false, false, 0},
		{"far away", at(30, 0), false, false, 0},
		{"8 days left", at(8, 1), false, false, 0},
		{"6 days left", at(6, 1), true, false, 6},
		{"ends today", at(0, 3), true, false, 0},
		{"ended yesterday", at(-1, 0), true, true, 0},
		{"ended long ago", at(-40, 0), false, true, 0},
	}
	for _, c := range cases {
		left, ended, ok := memberEndingDue(c.p, now)
		if ok != c.ok || (ok && (ended != c.ended || left != c.left)) {
			t.Errorf("%s: got left=%d ended=%v ok=%v", c.name, left, ended, ok)
		}
	}
}

// The source lists only the people the viewer sponsors, and only the ones whose access ends within the notice window.
func TestNyMemberEndingOnlyForTheSponsor(t *testing.T) {
	now := time.Now().UTC()
	roles := map[string]string{"ana": "member", "bea": "member", "cris": "member", "dan": "member"}
	svc := &membership.Service{Store: membership.NewMemStore(), Hooks: membership.Hooks{
		Role: func(_ context.Context, _, u string) (string, error) { return roles[u], nil }}}
	in := func(d int) *time.Time { t := now.AddDate(0, 0, d).Add(2 * time.Hour); return &t }
	ctx := context.Background()
	for _, p := range []membership.Input{
		{UserID: "cris", Kind: membership.KindContractor, SponsorID: "ana", EndsAt: in(3)},
		{UserID: "dan", Kind: membership.KindExternal, SponsorID: "ana", EndsAt: in(60)},
	} {
		if _, err := svc.Set(ctx, "org", "root", p); err != nil {
			t.Fatal(err)
		}
	}
	s := &server{Deps: Deps{Membership: svc, Cfg: application.Config{OrgID: "org"}}}
	req := httptest.NewRequest(http.MethodGet, "/", nil)
	collect := func(uid string) []needsyou.Item {
		src := s.nyMemberEnding(req, nyViewer{person: true, uid: uid})
		items, err := src.Collect(ctx, true)
		if err != nil {
			t.Fatal(err)
		}
		return items
	}
	got := collect("ana")
	if len(got) != 1 || got[0].ID != "cris" || !strings.Contains(got[0].Target, "/personas") || got[0].Params["days_left"] != "3" {
		t.Fatalf("the sponsor sees the person whose access ends in 3 days and not the one with 60: %+v", got)
	}
	if other := collect("bea"); len(other) != 0 {
		t.Fatalf("somebody else sees nothing: %+v", other)
	}
}
