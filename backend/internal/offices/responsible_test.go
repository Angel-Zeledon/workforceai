package offices

import (
	"context"
	"errors"
	"slices"
	"testing"

	"aiworkforce/backend/internal/domain"
)

func TestResponsibleLifecycle(t *testing.T) {
	f := multiFix(t, false)
	ctx := context.Background()
	resp := func(agent string) ResponsibleState { return f.model(t).ResponsibleOf(agent) }

	// never set: the leader of the office answers by default
	if st := resp("a-elena"); st.UserID != "u-ana" || !st.Implicit || st.Missing {
		t.Fatalf("default = %+v", st)
	}
	// hiring: the leader who hires, else the leader of the office; a stranger to the office is refused
	if u, err := f.svc.AssignOnHire(ctx, org, ana, "a-new", "d-legal", ""); err != nil || u != "u-ana" {
		t.Fatalf("lead hires = %q %v", u, err)
	}
	if u, err := f.svc.AssignOnHire(ctx, org, admin, "a-new2", "d-legal", ""); err != nil || u != "u-ana" {
		t.Fatalf("admin outside the office hires = %q %v", u, err)
	}
	if _, err := f.svc.AssignOnHire(ctx, org, admin, "a-new3", "d-legal", "u-marta"); !errors.Is(err, domain.ErrInvalid) {
		t.Fatalf("a member of another office: %v", err)
	}
	if u, err := f.svc.AssignOnHire(ctx, org, admin, "a-gen", GeneralID, ""); err != nil || u != admin.UserID {
		t.Fatalf("General = %q %v", u, err)
	}
	if _, err := f.svc.AssignOnHire(ctx, org, admin, "a-gen2", GeneralID, "u-luis"); !errors.Is(err, domain.ErrInvalid) {
		t.Fatalf("a plain member for General: %v", err)
	}

	// who changes it
	if _, err := f.svc.SetResponsible(ctx, org, luis, "a-elena", "u-luis"); !errors.Is(err, domain.ErrForbidden) {
		t.Fatalf("member: %v", err)
	}
	if _, err := f.svc.SetResponsible(ctx, org, ana, "a-elena", "u-marta"); !errors.Is(err, domain.ErrInvalid) {
		t.Fatalf("outsider as responsible: %v", err)
	}
	if _, err := f.svc.SetResponsible(ctx, org, ana, "a-ghost", "u-luis"); !errors.Is(err, domain.ErrNotFound) {
		t.Fatalf("unknown agent: %v", err)
	}
	if st, err := f.svc.SetResponsible(ctx, org, ana, "a-elena", "u-luis"); err != nil || st.UserID != "u-luis" {
		t.Fatalf("leader sets a member: %+v %v", st, err)
	}
	// he leaves the office: no responsible, and the leader and the direction are shown the agent
	if _, err := f.svc.RemoveMember(ctx, org, admin, "d-legal", "u-luis"); err != nil {
		t.Fatal(err)
	}
	// P8: the leader of the office answers meanwhile (the deputy) and only the direction is told
	st := resp("a-elena")
	if st.Missing || !st.Deputy || st.UserID != "u-ana" || st.Previous != "u-luis" {
		t.Fatalf("after leaving = %+v", st)
	}
	m := f.model(t)
	if got := m.Unowned(ana); len(got) != 0 {
		t.Fatalf("the leader is the deputy, nothing to tell her: %+v", got)
	}
	if got := m.Unowned(admin); len(got) != 1 || got[0].AgentID != "a-elena" || !got[0].Deputy || got[0].Now != "u-ana" {
		t.Fatalf("direction sees %+v", got)
	}
	if got := m.Unowned(marta); len(got) != 0 {
		t.Fatalf("another leader sees %+v", got)
	}
	// reassigning is one call
	if _, err := f.svc.SetResponsible(ctx, org, ana, "a-elena", "u-ana"); err != nil {
		t.Fatal(err)
	}
	if len(f.model(t).Unowned(admin)) != 0 {
		t.Fatal("still unowned")
	}
	// a leader who stops leading loses the agents she answered for as leader
	if _, err := f.svc.AddMember(ctx, org, admin, "d-legal", "u-ana", RoleMember); err != nil {
		t.Fatal(err)
	}
	if st := resp("a-elena"); !st.Missing || st.Previous != "u-ana" {
		t.Fatalf("lost the lead = %+v", st)
	}
	// ForgetAgent leaves no responsible behind
	if err := f.svc.ForgetAgent(ctx, org, "a-new"); err != nil {
		t.Fatal(err)
	}
	if rows, _ := f.store.ListResponsible(ctx, org); slices.ContainsFunc(rows, func(r Responsible) bool { return r.AgentID == "a-new" }) {
		t.Fatalf("rows = %+v", rows)
	}
	for _, want := range []string{"agent.responsible_set", "agent.responsible_changed"} {
		if !slices.Contains(f.audits, want) {
			t.Fatalf("audits = %v, missing %s", f.audits, want)
		}
	}
}
