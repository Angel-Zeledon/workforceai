package membership

import "testing"

// Provision records the kind of a person who has not joined yet (no role in the company, no offices): the gate knows them from
// their first request, the sponsor rules still hold, and nothing touches roles or offices.
func TestProvisionBeforeTheMembershipExists(t *testing.T) {
	f := newFix()
	f.roles["nueva"] = "" // not a member yet
	end := in(30, f.now)
	p, err := f.svc.Provision(bg, org, "ana", Input{UserID: "nueva", Kind: KindContractor, SponsorID: "ana", EndsAt: end}, "member")
	if err != nil || p.Kind != KindContractor || p.SponsorID != "ana" {
		t.Fatalf("provision: %+v %v", p, err)
	}
	if got, _ := f.svc.Profile(bg, org, "nueva"); got.Kind != KindContractor || got.EndsAt == nil {
		t.Fatalf("the profile is there before the person joins: %+v", got)
	}
	if err := f.svc.Check(bg, org, "nueva"); err != nil {
		t.Fatalf("alive access: %v", err)
	}
	// the rules are the same as Set
	if _, err := f.svc.Provision(bg, org, "ana", Input{UserID: "nueva", Kind: KindExternal, SponsorID: "nueva", EndsAt: end}, "member"); !Is(err, "sponsor_self") {
		t.Fatalf("sponsor_self: %v", err)
	}
	if _, err := f.svc.Provision(bg, org, "ana", Input{UserID: "nueva", Kind: KindExternal, EndsAt: end}, "member"); !Is(err, "sponsor_required") {
		t.Fatalf("sponsor_required: %v", err)
	}
	if _, err := f.svc.Provision(bg, org, "ana", Input{UserID: "nueva", Kind: KindExternal, SponsorID: "ana"}, "member"); !Is(err, "end_required") {
		t.Fatalf("end_required: %v", err)
	}
	if _, err := f.svc.Provision(bg, org, "ana", Input{UserID: "nueva", Kind: KindExternal, SponsorID: "ana", EndsAt: end}, "admin"); !Is(err, "admin_not_guest") {
		t.Fatalf("admin_not_guest: %v", err)
	}
	if msg := f.svc.CheckSponsorFor(bg, org, "nadie"); msg == "" {
		t.Fatal("an unknown sponsor is refused with a sentence")
	}
	if msg := f.svc.CheckSponsorFor(bg, org, "ana"); msg != "" {
		t.Fatalf("an employee can sponsor: %q", msg)
	}
}
