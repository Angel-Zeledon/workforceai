package membership

import (
	"context"
	"errors"
	"testing"
	"time"

	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/domain"
)

const org = "org-1"

var bg = context.Background()

type fix struct {
	svc       *Service
	now       time.Time
	roles     map[string]string
	offboards []string
	notices   []string
	failOff   bool
	joined    map[string]string // office|user -> role
	pending   map[string][]string
	audits    []string
}

func newFix() *fix {
	f := &fix{now: time.Date(2026, 12, 9, 10, 0, 0, 0, time.UTC), joined: map[string]string{}, pending: map[string][]string{},
		roles: map[string]string{"ana": "member", "boss": "admin", "root": "owner", "cris": "member", "eva": "member"}}
	f.svc = &Service{Store: NewMemStore(), Now: func() time.Time { return f.now }, Hooks: Hooks{
		Role:         func(_ context.Context, _, u string) (string, error) { return f.roles[u], nil },
		OfficeExists: func(_ context.Context, _, o string) bool { return o == "d-ventas" || o == "d-fin" },
		AddToOffice: func(_ context.Context, _, u, o, r string) error {
			f.joined[o+"|"+u] = r
			return nil
		},
		RemoveFromOffice: func(_ context.Context, _, u, o string) error { delete(f.joined, o+"|"+u); return nil },
		PendingFor:       func(_ context.Context, _, u string) []string { return f.pending[u] },
		Offboard: func(_ context.Context, _, u string) error {
			if f.failOff {
				return errors.New("boom")
			}
			f.offboards = append(f.offboards, u)
			return nil
		},
		Notify: func(_ context.Context, _, to, subject, kind string, n int) {
			f.notices = append(f.notices, to+":"+subject+":"+kind)
		},
		Audit: func(_ context.Context, _, _, action, _ string, _ map[string]any) { f.audits = append(f.audits, action) },
	}}
	return f
}

func in(d int, from time.Time) *time.Time { t := from.AddDate(0, 0, d); return &t }

func TestNonEmployeeNeedsSponsorAndEndDate(t *testing.T) {
	f := newFix()
	cases := []struct {
		name string
		in   Input
		code string
	}{
		{"no sponsor", Input{UserID: "cris", Kind: KindContractor, EndsAt: in(30, f.now)}, "sponsor_required"},
		{"no end", Input{UserID: "cris", Kind: KindContractor, SponsorID: "ana"}, "end_required"},
		{"end in the past", Input{UserID: "cris", Kind: KindExternal, SponsorID: "ana", EndsAt: in(-1, f.now)}, "end_past"},
		{"end too far", Input{UserID: "cris", Kind: KindExternal, SponsorID: "ana", EndsAt: in(MaxDays+5, f.now)}, "end_far"},
		{"sponsor is themself", Input{UserID: "cris", Kind: KindContractor, SponsorID: "cris", EndsAt: in(30, f.now)}, "sponsor_self"},
		{"sponsor unknown", Input{UserID: "cris", Kind: KindContractor, SponsorID: "nadie", EndsAt: in(30, f.now)}, "sponsor_unknown"},
		{"unknown kind", Input{UserID: "cris", Kind: "vip", SponsorID: "ana", EndsAt: in(30, f.now)}, "kind_invalid"},
		{"admin cannot be a guest", Input{UserID: "boss", Kind: KindExternal, SponsorID: "ana", EndsAt: in(30, f.now)}, "admin_not_guest"},
		{"owner cannot be an auditor", Input{UserID: "root", Kind: KindAuditor, SponsorID: "ana", EndsAt: in(30, f.now)}, "admin_not_guest"},
	}
	for _, c := range cases {
		if _, err := f.svc.Set(bg, org, "boss", c.in); !Is(err, c.code) {
			t.Errorf("%s: got %v, want code %s", c.name, err, c.code)
		}
	}
	if _, err := f.svc.Set(bg, org, "boss", Input{UserID: "cris", Kind: KindContractor, SponsorID: "ana", EndsAt: in(30, f.now)}); err != nil {
		t.Fatal(err)
	}
	// a sponsor must be an internal person: a contractor cannot answer for an external
	if _, err := f.svc.Set(bg, org, "boss", Input{UserID: "eva", Kind: KindExternal, SponsorID: "cris", EndsAt: in(30, f.now)}); !Is(err, "sponsor_internal") {
		t.Fatalf("a contractor as sponsor: %v", err)
	}
}

func TestGateClosesAtTheEndDateWithoutASweep(t *testing.T) {
	f := newFix()
	end := f.now.Add(36 * time.Hour)
	if _, err := f.svc.Set(bg, org, "boss", Input{UserID: "cris", Kind: KindContractor, SponsorID: "ana", EndsAt: &end}); err != nil {
		t.Fatal(err)
	}
	if err := f.svc.Check(bg, org, "cris"); err != nil {
		t.Fatalf("alive: %v", err)
	}
	if err := f.svc.Check(bg, org, "ana"); err != nil {
		t.Fatalf("an employee has no end: %v", err)
	}
	f.now = end // the very instant
	if err := f.svc.Check(bg, org, "cris"); !errors.Is(err, auth.ErrAccessEnded) {
		t.Fatalf("at the end date the access is closed, got %v", err)
	}
	if len(f.offboards) != 0 {
		t.Fatal("the gate must not wait for (or need) the sweep")
	}
}

func TestSweepCleansBehindOnceAndRetriesOnFailure(t *testing.T) {
	f := newFix()
	end := f.now.Add(24 * time.Hour)
	_, _ = f.svc.Set(bg, org, "boss", Input{UserID: "cris", Kind: KindContractor, SponsorID: "ana", EndsAt: &end})
	f.pending["cris"] = []string{"ap1", "ap2"}
	f.now = end.Add(time.Minute)
	f.failOff = true
	if _, err := f.svc.Sweep(bg, org); err == nil {
		t.Fatal("a failed clean-up is reported")
	}
	if p, _, _ := f.svc.Store.GetProfile(bg, org, "cris"); p.CleanedAt != nil {
		t.Fatal("not cleaned: it must be tried again")
	}
	f.failOff = false
	res, err := f.svc.Sweep(bg, org)
	if err != nil || res.Ended != 1 || res.Reassigned != 2 {
		t.Fatalf("sweep: %+v %v", res, err)
	}
	if len(f.offboards) != 1 || f.offboards[0] != "cris" {
		t.Fatalf("offboarded: %v", f.offboards)
	}
	if len(f.notices) == 0 || f.notices[len(f.notices)-1] != "ana:cris:ended" {
		t.Fatalf("the sponsor is told: %v", f.notices)
	}
	if res, _ = f.svc.Sweep(bg, org); res.Ended != 0 || len(f.offboards) != 1 {
		t.Fatalf("idempotent: %+v", res)
	}
}

func TestSponsorIsWarnedOnceBeforeTheEnd(t *testing.T) {
	f := newFix()
	end := f.now.Add(5 * 24 * time.Hour)
	_, _ = f.svc.Set(bg, org, "boss", Input{UserID: "eva", Kind: KindExternal, SponsorID: "ana", EndsAt: &end})
	for i := 0; i < 3; i++ {
		_, _ = f.svc.Sweep(bg, org)
	}
	if len(f.notices) != 1 || f.notices[0] != "ana:eva:ending" {
		t.Fatalf("one notice: %v", f.notices)
	}
}

func TestExtendBringsAnEndedAccessBack(t *testing.T) {
	f := newFix()
	end := f.now.Add(24 * time.Hour)
	_, _ = f.svc.Set(bg, org, "boss", Input{UserID: "cris", Kind: KindContractor, SponsorID: "ana", EndsAt: &end})
	f.now = end.Add(time.Hour)
	_, _ = f.svc.Sweep(bg, org)
	if err := f.svc.Check(bg, org, "cris"); err == nil {
		t.Fatal("ended")
	}
	if _, err := f.svc.Extend(bg, org, "ana", "cris", f.now.AddDate(0, 0, 30)); err != nil {
		t.Fatal(err)
	}
	if err := f.svc.Check(bg, org, "cris"); err != nil {
		t.Fatalf("back: %v", err)
	}
	if p, _, _ := f.svc.Store.GetProfile(bg, org, "cris"); p.CleanedAt != nil {
		t.Fatal("a new term starts clean")
	}
}

func TestSecondaryMembership(t *testing.T) {
	f := newFix()
	a, err := f.svc.Secondary(bg, org, "boss", Affiliation{UserID: "ana", OfficeID: "d-fin", Role: "member", Title: "Analista de datos"}, "d-ventas")
	if err != nil || f.joined["d-fin|ana"] != "member" || a.Title != "Analista de datos" {
		t.Fatalf("secondary: %+v %v joined=%v", a, err, f.joined)
	}
	if _, err := f.svc.Secondary(bg, org, "boss", Affiliation{UserID: "ana", OfficeID: "d-ventas"}, "d-ventas"); !Is(err, "affiliation_primary") {
		t.Fatalf("the primary is not a secondary: %v", err)
	}
	if _, err := f.svc.Secondary(bg, org, "boss", Affiliation{UserID: "ana", OfficeID: "general"}, ""); !Is(err, "affiliation_general") {
		t.Fatalf("general: %v", err)
	}
	if _, err := f.svc.Secondary(bg, org, "boss", Affiliation{UserID: "ana", OfficeID: "d-nada"}, ""); !Is(err, "not_found") {
		t.Fatalf("unknown office: %v", err)
	}
	// a guest never leads, not even in a secondary department
	end := f.now.AddDate(0, 0, 30)
	_, _ = f.svc.Set(bg, org, "boss", Input{UserID: "eva", Kind: KindExternal, SponsorID: "ana", EndsAt: &end})
	if _, err := f.svc.Secondary(bg, org, "boss", Affiliation{UserID: "eva", OfficeID: "d-fin", Role: "lead"}, ""); !Is(err, "guest_cannot_lead") {
		t.Fatalf("guest lead: %v", err)
	}
	// the secondary cannot outlive the person's own end date
	long := f.now.AddDate(0, 0, 200)
	a, err = f.svc.Secondary(bg, org, "boss", Affiliation{UserID: "eva", OfficeID: "d-fin", EndsAt: &long}, "")
	if err != nil || !a.EndsAt.Equal(end) {
		t.Fatalf("capped by the person's end: %+v %v", a, err)
	}
}

func TestSweepEndsSecondariesAtTheirDate(t *testing.T) {
	f := newFix()
	until := f.now.Add(48 * time.Hour)
	_, _ = f.svc.Secondary(bg, org, "boss", Affiliation{UserID: "ana", OfficeID: "d-fin", EndsAt: &until}, "d-ventas")
	_, _ = f.svc.Sweep(bg, org)
	if f.joined["d-fin|ana"] == "" {
		t.Fatal("still inside its dates")
	}
	f.now = until
	res, _ := f.svc.Sweep(bg, org)
	if res.Secondaries != 1 || f.joined["d-fin|ana"] != "" {
		t.Fatalf("ended: %+v %v", res, f.joined)
	}
}

func TestKindRules(t *testing.T) {
	if !Guest(KindExternal) || !Guest(KindAuditor) || Guest(KindContractor) || Guest(KindEmployee) {
		t.Fatal("guests are external and auditor")
	}
	if MayLead(KindAuditor) || MayDecide(KindExternal) || MayDecideFinancial(KindContractor) || !MayDecideFinancial(KindEmployee) || !MayDecideFinancial("") {
		t.Fatal("kind rules")
	}
	_ = domain.ErrInvalid
}
