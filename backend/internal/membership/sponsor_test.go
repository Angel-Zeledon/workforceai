package membership

import (
	"context"
	"testing"
)

// When the sponsor leaves the company, the people they answered for go to the leader of their department, with an audit
// event; a sponsor who is still here keeps theirs; with nobody to take it nothing is invented (it is retried).
func TestSponsorLeavesAndTheLeaderTakesOver(t *testing.T) {
	f := newFix()
	f.roles["lia"] = "member"                  // leader of the department of cris
	leaders := []string{"cris", "ana", "lia"} // the person themself and the leaving sponsor are never chosen
	f.svc.Hooks.LeadersOf = func(_ context.Context, _, _, _ string) []string { return leaders }
	_, _ = f.svc.Set(bg, org, "boss", Input{UserID: "cris", Kind: KindContractor, SponsorID: "ana", EndsAt: in(40, f.now)})
	_, _ = f.svc.Set(bg, org, "boss", Input{UserID: "eva", Kind: KindExternal, SponsorID: "lia", EndsAt: in(40, f.now)})

	if res, _ := f.svc.Sweep(bg, org); res.SponsorsMoved != 0 {
		t.Fatalf("nobody left yet: %+v", res)
	}
	delete(f.roles, "ana") // ana leaves the company
	res, err := f.svc.Sweep(bg, org)
	if err != nil || res.SponsorsMoved != 1 {
		t.Fatalf("sweep: %+v %v", res, err)
	}
	if p, _, _ := f.svc.Store.GetProfile(bg, org, "cris"); p.SponsorID != "lia" || p.UpdatedBy != "system" {
		t.Fatalf("the leader answers now: %+v", p)
	}
	if p, _, _ := f.svc.Store.GetProfile(bg, org, "eva"); p.SponsorID != "lia" {
		t.Fatalf("an unrelated sponsorship is untouched: %+v", p)
	}
	found := false
	for _, a := range f.audits {
		found = found || a == "member.sponsor_reassigned"
	}
	if !found {
		t.Fatalf("audited: %v", f.audits)
	}
	if n := f.notices[len(f.notices)-1]; n != "lia:cris:sponsor_assigned" {
		t.Fatalf("the new sponsor is told: %v", f.notices)
	}
	if res, _ = f.svc.Sweep(bg, org); res.SponsorsMoved != 0 {
		t.Fatalf("idempotent: %+v", res)
	}

	// no leader to take it: it stays and is retried
	f2 := newFix()
	f2.svc.Hooks.LeadersOf = func(context.Context, string, string, string) []string { return nil }
	_, _ = f2.svc.Set(bg, org, "boss", Input{UserID: "cris", Kind: KindContractor, SponsorID: "ana", EndsAt: in(40, f2.now)})
	delete(f2.roles, "ana")
	if res, _ := f2.svc.Sweep(bg, org); res.SponsorsMoved != 0 {
		t.Fatalf("no leader: %+v", res)
	}
	if p, _, _ := f2.svc.Store.GetProfile(bg, org, "cris"); p.SponsorID != "ana" {
		t.Fatalf("unchanged: %+v", p)
	}
}
