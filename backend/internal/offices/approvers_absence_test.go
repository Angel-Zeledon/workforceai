package offices

import (
	"context"
	"errors"
	"slices"
	"testing"
	"time"

	"aiworkforce/backend/internal/absences"
	"aiworkforce/backend/internal/domain"
)

// substituteFix is a private Legal office led by ana (members: luis) with the substitute approver wired like
// cmd/server does: the active windows of an absences.Service on a controlled clock.
type substituteFix struct {
	f     *fixture
	pol   ApprovalPolicy
	abs   *absences.Service
	now   time.Time
	roles map[string]string
}

func newSubstituteFix(t *testing.T) *substituteFix {
	t.Helper()
	f := newFix(t)
	f.enable(t, "d-legal", Private) // ana leads, luis is a member, marta and the owner are outside
	s := &substituteFix{f: f, now: time.Date(2026, 11, 30, 9, 0, 0, 0, time.UTC),
		roles: map[string]string{"u-owner": "owner", "u-ana": "admin", "u-luis": "member", "u-marta": "member"}}
	s.abs = &absences.Service{Store: absences.NewMemStore(), Now: func() time.Time { return s.now }}
	s.pol = ApprovalPolicy{Svc: f.svc, Roles: func(context.Context, string) (map[string]string, error) { return s.roles, nil },
		Substitutes: s.abs.Substitutes}
	s.abs.Eligible = s.pol.CanSubstitute
	return s
}

func (s *substituteFix) away(t *testing.T, absent, sub string, from, until time.Duration) {
	t.Helper()
	if _, err := s.abs.Set(context.Background(), org, absent, absences.Absence{UserID: absent, SubstituteID: sub, From: s.now.Add(from), Until: s.now.Add(until)}); err != nil {
		t.Fatalf("set absence: %v", err)
	}
}

func (s *substituteFix) approvers(a domain.Approval) []string {
	return s.pol.Approvers(context.Background(), org, a)
}

func TestSubstituteDecidesOnlyWhileTheAbsenceIsActive(t *testing.T) {
	ctx := context.Background()
	s := newSubstituteFix(t)
	legal := domain.Approval{ID: "ap-1", AgentID: "a-elena"}
	if got := s.approvers(legal); !slices.Equal(got, []string{"u-ana"}) {
		t.Fatalf("without an absence: %v", got)
	}
	s.away(t, "u-ana", "u-luis", time.Hour, 48*time.Hour) // starts in an hour

	if got := s.approvers(legal); !slices.Equal(got, []string{"u-ana"}) {
		t.Fatalf("before the window: %v", got)
	}
	s.now = s.now.Add(2 * time.Hour) // active
	if got := s.approvers(legal); !slices.Equal(got, []string{"u-ana", "u-luis"}) {
		t.Fatalf("during the window: %v", got)
	}
	if ok, err := s.pol.CanDecide(ctx, org, "u-luis", legal); !ok || err != nil {
		t.Fatalf("the substitute decides: %v %v", ok, err)
	}
	if ok, _ := s.pol.CanDecide(ctx, org, "u-ana", legal); !ok {
		t.Fatal("the absent person still can")
	}
	if ok, _ := s.pol.CanDecide(ctx, org, "u-marta", legal); ok {
		t.Fatal("a third person never decides")
	}
	s.now = s.now.Add(48 * time.Hour) // after until: stops by itself
	if got := s.approvers(legal); !slices.Equal(got, []string{"u-ana"}) {
		t.Fatalf("after until: %v", got)
	}
	if ok, _ := s.pol.CanDecide(ctx, org, "u-luis", legal); ok {
		t.Fatal("the substitute decides after the window")
	}
	// ending it early
	s.now = s.now.Add(-24 * time.Hour)
	if got := s.approvers(legal); len(got) != 2 {
		t.Fatalf("window open again: %v", got)
	}
	if err := s.abs.Delete(ctx, org, "u-ana"); err != nil {
		t.Fatal(err)
	}
	if got := s.approvers(legal); !slices.Equal(got, []string{"u-ana"}) {
		t.Fatalf("after deleting: %v", got)
	}
}

func TestSubstituteMustSeeTheOfficeAndBeAMember(t *testing.T) {
	s := newSubstituteFix(t)
	set := func(sub string) error {
		_, err := s.abs.Set(context.Background(), org, "u-ana", absences.Absence{UserID: "u-ana", SubstituteID: sub, From: s.now, Until: s.now.Add(time.Hour)})
		return err
	}
	for _, sub := range []string{"u-marta", "u-owner"} { // outside the private office, even an owner
		if err := set(sub); !errors.Is(err, domain.ErrInvalid) {
			t.Errorf("substitute %s who does not see Legal = %v, want invalid", sub, err)
		}
	}
	if err := set("u-nobody"); !errors.Is(err, domain.ErrInvalid) {
		t.Errorf("a stranger = %v, want invalid", err)
	}
	if err := set("u-ana"); !errors.Is(err, domain.ErrInvalid) {
		t.Errorf("yourself = %v, want invalid", err)
	}
	s.roles["u-luis"] = "viewer" // cannot decide approvals
	if err := set("u-luis"); !errors.Is(err, domain.ErrInvalid) {
		t.Errorf("a viewer = %v, want invalid", err)
	}
	s.roles["u-luis"] = "member"
	if err := set("u-luis"); err != nil {
		t.Errorf("luis = %v", err)
	}
	if list, _ := s.abs.List(context.Background(), org); len(list) != 1 {
		t.Fatalf("refused absences were stored: %v", list)
	}
}

// The substitute stands in only where they could decide it themselves: the role of the approval and the requester.
func TestSubstituteStillMeetsEachApprovalsRules(t *testing.T) {
	s := newSubstituteFix(t)
	s.away(t, "u-ana", "u-luis", -time.Hour, time.Hour)

	// an approval that needs an admin: luis (member) does not reach it, so he does not stand in
	tier := domain.Approval{ID: "ap-tier", AgentID: "a-elena", RequiredRole: "admin"}
	if got := s.approvers(tier); !slices.Equal(got, []string{"u-ana"}) {
		t.Fatalf("a member covers an admin approval: %v", got)
	}
	// ...and when the role of the substitute is raised, he does
	s.roles["u-luis"] = "admin"
	if got := s.approvers(tier); !slices.Equal(got, []string{"u-ana", "u-luis"}) {
		t.Fatalf("an admin substitute: %v", got)
	}
	s.roles["u-luis"] = "member"

	// the requester never approves their own request, not even as a substitute
	own := domain.Approval{ID: "ap-own", AgentID: "a-elena", RequestedBy: "u-luis", NoSelfApproval: true, RequiredApprovals: 2}
	if got := s.approvers(own); !slices.Equal(got, []string{"u-ana"}) {
		t.Fatalf("the requester as substitute: %v", got)
	}
	ok, err := s.pol.CanDecide(context.Background(), org, "u-luis", own)
	if err != nil || ok {
		t.Fatalf("the requester decides as substitute: %v %v", ok, err)
	}
	// without NoSelfApproval the person who asked may decide (as today)
	if got := s.approvers(domain.Approval{ID: "ap-own2", AgentID: "a-elena", RequestedBy: "u-luis"}); len(got) != 2 {
		t.Fatalf("no self-approval rule: %v", got)
	}

	// a substitute who lost access to the office (removed from it) no longer covers its approvals
	delete(s.roles, "u-luis") // no longer in the organization's roles: below the member role
	if got := s.approvers(domain.Approval{ID: "ap-x", AgentID: "a-elena"}); !slices.Equal(got, []string{"u-ana"}) {
		t.Fatalf("a substitute without a role: %v", got)
	}
}

func TestOnBehalfOfNamesWhoTheSubstituteStandsInFor(t *testing.T) {
	ctx := context.Background()
	s := newSubstituteFix(t)
	legal := domain.Approval{ID: "ap-1", AgentID: "a-elena"}
	if by, of := s.pol.OnBehalfOf(ctx, org, "u-luis", legal); by != "" || of != nil {
		t.Fatalf("no absence: %q %v", by, of)
	}
	s.away(t, "u-ana", "u-luis", -time.Hour, time.Hour)
	by, of := s.pol.OnBehalfOf(ctx, org, "u-luis", legal)
	if by != "Luis" || len(of) != 1 || of[0].ID != "u-ana" || of[0].Name != "Ana" {
		t.Fatalf("luis = %q %v", by, of)
	}
	if by, of := s.pol.OnBehalfOf(ctx, org, "u-ana", legal); by != "" || of != nil {
		t.Fatalf("the absent person decides for themselves: %q %v", by, of)
	}
	// General's approvals keep today's rules: nobody stands in for anyone there
	if by, of := s.pol.OnBehalfOf(ctx, org, "u-luis", domain.Approval{ID: "ap-g", AgentID: "a-sofia"}); by != "" || of != nil {
		t.Fatalf("General: %q %v", by, of)
	}
}

// A listing asks again and again: under Once the substitutes are read once.
func TestSubstitutesAreReadOncePerListing(t *testing.T) {
	s := newSubstituteFix(t)
	s.away(t, "u-ana", "u-luis", -time.Hour, time.Hour)
	reads := 0
	s.pol.Substitutes = func(ctx context.Context, o string) (map[string]string, error) { reads++; return s.abs.Substitutes(ctx, o) }
	ctx := Once(context.Background())
	for i := range 5 {
		if got := s.pol.Approvers(ctx, org, domain.Approval{ID: "ap", AgentID: "a-elena"}); len(got) != 2 {
			t.Fatalf("approvers %d = %v", i, got)
		}
	}
	if reads != 1 {
		t.Fatalf("%d reads under Once, want 1", reads)
	}
}

// A failing read of the absences never widens who decides: the approval keeps its own approvers.
func TestSubstitutesFailClosed(t *testing.T) {
	s := newSubstituteFix(t)
	s.pol.Substitutes = func(context.Context, string) (map[string]string, error) { return nil, errors.New("db down") }
	if got := s.approvers(domain.Approval{ID: "ap", AgentID: "a-elena"}); !slices.Equal(got, []string{"u-ana"}) {
		t.Fatalf("approvers = %v", got)
	}
}
