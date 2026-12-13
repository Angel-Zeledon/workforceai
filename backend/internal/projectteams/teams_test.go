package projectteams

import (
	"context"
	"testing"
	"time"
)

const org = "org-1"

var bg = context.Background()

type fix struct {
	svc     *Service
	now     time.Time
	kinds   map[string]string
	admins  map[string]bool
	lenders map[string]string // user -> agent they answer for
	changes int
}

func newFix() *fix {
	f := &fix{now: time.Date(2026, 12, 9, 10, 0, 0, 0, time.UTC), kinds: map[string]string{"eva": "external"},
		admins: map[string]bool{"boss": true}, lenders: map[string]string{"fin-lead": "a-fin"}}
	f.svc = &Service{Store: NewMemStore(), Now: func() time.Time { return f.now }, Hooks: Hooks{
		Kind:         func(_ context.Context, _, u string) (string, error) { return f.kinds[u], nil },
		IsMember:     func(_ context.Context, _, u string) bool { return u != "nadie" },
		IsAdmin:      func(_ context.Context, _, u string) bool { return f.admins[u] },
		CanLendAgent: func(_ context.Context, _, u, a string) bool { return f.lenders[u] == a || f.admins[u] },
		Changed:      func(string) { f.changes++ },
	}}
	return f
}

func (f *fix) team(t *testing.T) Team {
	t.Helper()
	tm, err := f.svc.Create(bg, org, "ana", CreateInput{Name: "Lanzamiento", EndsAt: f.now.AddDate(0, 0, 30)})
	if err != nil {
		t.Fatal(err)
	}
	return tm
}

func TestCreateNeedsAFutureEndAndNoGuest(t *testing.T) {
	f := newFix()
	if _, err := f.svc.Create(bg, org, "ana", CreateInput{Name: "x", EndsAt: f.now.Add(-time.Hour)}); !Is(err, "end_required") {
		t.Fatalf("past end: %v", err)
	}
	if _, err := f.svc.Create(bg, org, "ana", CreateInput{Name: "x", EndsAt: f.now.AddDate(5, 0, 0)}); !Is(err, "end_far") {
		t.Fatalf("far end: %v", err)
	}
	if _, err := f.svc.Create(bg, org, "ana", CreateInput{Name: " ", EndsAt: f.now.AddDate(0, 0, 3)}); !Is(err, "name_required") {
		t.Fatalf("name: %v", err)
	}
	if _, err := f.svc.Create(bg, org, "eva", CreateInput{Name: "x", EndsAt: f.now.AddDate(0, 0, 3)}); !Is(err, "guest_cannot_lead") {
		t.Fatalf("guest creates: %v", err)
	}
}

// Access is explicit: nobody is in a team unless a leader put them there, and an outsider does not even learn it exists.
func TestAccessIsExplicitNeverImplicit(t *testing.T) {
	f := newFix()
	tm := f.team(t)
	if _, err := f.svc.AddMember(bg, org, "ana", tm.ID, "luis", ""); err != nil {
		t.Fatal(err)
	}
	for _, who := range []string{"marta", "fin-lead", "eva"} {
		if in, _ := f.svc.IsActiveMember(bg, org, who, tm.ID); in {
			t.Fatalf("%s was never added", who)
		}
		if _, err := f.svc.Notes(bg, org, who, tm.ID); !Is(err, "not_found") {
			t.Fatalf("%s reads the notes: %v", who, err)
		}
		if _, err := f.svc.AddNote(bg, org, who, tm.ID, "hola"); !Is(err, "not_found") {
			t.Fatalf("%s writes a note: %v", who, err)
		}
		if _, err := f.svc.Get(bg, org, who, tm.ID); !Is(err, "not_found") {
			t.Fatalf("%s sees the team: %v", who, err)
		}
		if _, err := f.svc.AddMember(bg, org, who, tm.ID, who, ""); !Is(err, "not_found") {
			t.Fatalf("%s adds themself: %v", who, err)
		}
	}
	// a plain member cannot add people either
	if _, err := f.svc.AddMember(bg, org, "luis", tm.ID, "marta", ""); !Is(err, "not_found") {
		t.Fatalf("a member adds: %v", err)
	}
	// an administrator manages the structure but is not in the team: they cannot add themself to read its memory
	if _, err := f.svc.AddMember(bg, org, "boss", tm.ID, "boss", ""); !Is(err, "not_found") {
		t.Fatalf("admin adds themself: %v", err)
	}
	if _, err := f.svc.Notes(bg, org, "boss", tm.ID); err == nil {
		t.Fatal("an administrator does not read a team's memory")
	}
}

func TestGuestInATeamIsMemberOnly(t *testing.T) {
	f := newFix()
	tm := f.team(t)
	if _, err := f.svc.AddMember(bg, org, "ana", tm.ID, "eva", RoleLead); !Is(err, "guest_cannot_lead") {
		t.Fatalf("guest lead: %v", err)
	}
	if _, err := f.svc.AddMember(bg, org, "ana", tm.ID, "eva", RoleMember); err != nil {
		t.Fatalf("an external can be put in explicitly: %v", err)
	}
	if _, err := f.svc.AddMember(bg, org, "ana", tm.ID, "nadie", ""); !Is(err, "user_unknown") {
		t.Fatalf("unknown person: %v", err)
	}
}

func TestLeavingRemovesTheAccessAtOnce(t *testing.T) {
	f := newFix()
	tm := f.team(t)
	_, _ = f.svc.AddMember(bg, org, "ana", tm.ID, "luis", "")
	_, _ = f.svc.AddNote(bg, org, "luis", tm.ID, "decisión: lanzar en marzo")
	_, _ = f.svc.LendAgent(bg, org, "fin-lead", tm.ID, "a-fin")
	if us, _ := f.svc.TeamUse(bg, org); len(us) != 2 { // ana and luis may use the agent
		t.Fatalf("use: %+v", us)
	}
	before := f.changes
	if err := f.svc.RemoveMember(bg, org, "luis", tm.ID, "luis"); err != nil { // leaves by themself
		t.Fatal(err)
	}
	if f.changes == before {
		t.Fatal("the offices model must be told so the right ends at once")
	}
	if _, err := f.svc.Notes(bg, org, "luis", tm.ID); !Is(err, "not_found") {
		t.Fatalf("the memory after leaving: %v", err)
	}
	us, _ := f.svc.TeamUse(bg, org)
	for _, u := range us {
		if u.UserID == "luis" {
			t.Fatalf("still uses the agent: %+v", us)
		}
	}
	// the team never stays without a leader
	if err := f.svc.RemoveMember(bg, org, "ana", tm.ID, "ana"); !Is(err, "last_lead") {
		t.Fatalf("last lead: %v", err)
	}
}

// The team ends on its date: nobody reads its memory or uses its agents from that second, with or without the sweep.
func TestAccessEndsWithTheTeam(t *testing.T) {
	f := newFix()
	tm := f.team(t)
	_, _ = f.svc.AddMember(bg, org, "ana", tm.ID, "luis", "")
	_, _ = f.svc.AddNote(bg, org, "luis", tm.ID, "secreto del proyecto")
	_, _ = f.svc.LendAgent(bg, org, "fin-lead", tm.ID, "a-fin")

	f.now = tm.EndsAt // the instant it ends; no sweep has run
	for _, who := range []string{"ana", "luis"} {
		if in, _ := f.svc.IsActiveMember(bg, org, who, tm.ID); in {
			t.Fatalf("%s is still a member after the end", who)
		}
		if _, err := f.svc.Notes(bg, org, who, tm.ID); err == nil {
			t.Fatalf("%s reads the memory of an ended team", who)
		}
		if _, err := f.svc.AddNote(bg, org, who, tm.ID, "tarde"); err == nil {
			t.Fatalf("%s writes to an ended team", who)
		}
	}
	if us, _ := f.svc.TeamUse(bg, org); len(us) != 0 {
		t.Fatalf("agents are still lent: %+v", us)
	}
	if _, err := f.svc.AddMember(bg, org, "ana", tm.ID, "marta", ""); !Is(err, "team_ended") {
		t.Fatalf("adding to an ended team: %v", err)
	}
	if _, err := f.svc.LendAgent(bg, org, "fin-lead", tm.ID, "a-fin"); !Is(err, "team_ended") {
		t.Fatalf("lending to an ended team: %v", err)
	}
	// a member who is not a leader no longer sees it listed; its leaders still do, for the record
	if l, _ := f.svc.List(bg, org, "luis"); len(l) != 0 {
		t.Fatalf("luis lists: %+v", l)
	}
	if l, _ := f.svc.List(bg, org, "ana"); len(l) != 1 || l[0].Active {
		t.Fatalf("ana lists: %+v", l)
	}
	n, err := f.svc.Sweep(bg, org)
	if err != nil || n != 1 {
		t.Fatalf("sweep: %d %v", n, err)
	}
	if as, _ := f.svc.Store.ListAgents(bg, org); len(as) != 0 {
		t.Fatalf("the sweep takes the agents back: %+v", as)
	}
	if n, _ := f.svc.Sweep(bg, org); n != 0 {
		t.Fatal("idempotent")
	}
	// extending brings the team back
	if _, err := f.svc.Extend(bg, org, "ana", tm.ID, f.now.AddDate(0, 0, 10)); err != nil {
		t.Fatal(err)
	}
	if in, _ := f.svc.IsActiveMember(bg, org, "luis", tm.ID); !in {
		t.Fatal("extended: luis is in again")
	}
}

func TestCloseEndsItNow(t *testing.T) {
	f := newFix()
	tm := f.team(t)
	_, _ = f.svc.AddMember(bg, org, "ana", tm.ID, "luis", "")
	if _, err := f.svc.Close(bg, org, "luis", tm.ID); !Is(err, "not_found") {
		t.Fatalf("a member closes: %v", err)
	}
	if _, err := f.svc.Close(bg, org, "ana", tm.ID); err != nil {
		t.Fatal(err)
	}
	if in, _ := f.svc.IsActiveMember(bg, org, "luis", tm.ID); in {
		t.Fatal("closed")
	}
}

// A team never reaches into a department by itself: only who answers for the agent's department lends it.
func TestOnlyTheDepartmentLendsItsAgent(t *testing.T) {
	f := newFix()
	tm := f.team(t)
	if _, err := f.svc.LendAgent(bg, org, "ana", tm.ID, "a-fin"); !Is(err, "not_agent_owner") {
		t.Fatalf("the team leader lends an agent that is not theirs: %v", err)
	}
	if _, err := f.svc.LendAgent(bg, org, "fin-lead", tm.ID, "a-fin"); err != nil {
		t.Fatal(err)
	}
	if err := f.svc.RecallAgent(bg, org, "luis", tm.ID, "a-fin"); !Is(err, "not_found") {
		t.Fatalf("a stranger recalls: %v", err)
	}
	if err := f.svc.RecallAgent(bg, org, "fin-lead", tm.ID, "a-fin"); err != nil {
		t.Fatal(err)
	}
	if us, _ := f.svc.TeamUse(bg, org); len(us) != 0 {
		t.Fatalf("recalled: %+v", us)
	}
}

func TestUserEverywhere(t *testing.T) {
	f := newFix()
	t1, t2 := f.team(t), f.team(t)
	_, _ = f.svc.AddMember(bg, org, "ana", t1.ID, "luis", "")
	_, _ = f.svc.AddMember(bg, org, "ana", t2.ID, "luis", "")
	if n, _ := f.svc.RemoveUserEverywhere(bg, org, "luis"); n != 2 {
		t.Fatalf("removed from %d teams", n)
	}
}
