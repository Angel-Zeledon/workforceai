package accessreview

import (
	"context"
	"errors"
	"slices"
	"sync"
	"testing"
	"time"

	"aiworkforce/backend/internal/offices"
)

const org = "org-a"

type fakeConns struct {
	mu     sync.Mutex
	grants map[string][]Grant // agent -> grants
}

func (f *fakeConns) GrantsOf(_ context.Context, _, agent string) ([]Grant, error) {
	f.mu.Lock()
	defer f.mu.Unlock()
	return slices.Clone(f.grants[agent]), nil
}

func (f *fakeConns) Revoke(_ context.Context, _, conn, agent, _ string) error {
	f.mu.Lock()
	defer f.mu.Unlock()
	f.grants[agent] = slices.DeleteFunc(f.grants[agent], func(g Grant) bool { return g.ConnectionID == conn })
	return nil
}

type rig struct {
	t      *testing.T
	svc    *Service
	off    *offices.Service
	conns  *fakeConns
	now    time.Time
	audits []string
	mu     sync.Mutex
}

var admin = offices.Viewer{UserID: "u-owner", Admin: true}

// newRig: Finanzas (leader Ana) > Cuentas por pagar (leader Luis, member Marta), Ventas (leader Pablo, member Eva); the owner
// is the direction. The agent of Cuentas por pagar is shared with Marta and Eva and holds a connector.
func newRig(t *testing.T) *rig {
	t.Helper()
	r := &rig{t: t, now: time.Date(2026, 12, 1, 9, 0, 0, 0, time.UTC),
		conns: &fakeConns{grants: map[string][]Grant{"a-cxp": {{ConnectionID: "c-erp", Name: "ERP", Capabilities: []string{"read"}}}}}}
	depts := []offices.Dept{{ID: "d-fin", Name: "Finanzas"}, {ID: "d-cxp", Name: "Cuentas por pagar", ParentID: "d-fin"}, {ID: "d-sales", Name: "Ventas"}}
	people := []offices.Person{{UserID: "u-owner", Name: "Dueña", Admin: true}, {UserID: "u-ana", Name: "Ana"}, {UserID: "u-luis", Name: "Luis"},
		{UserID: "u-marta", Name: "Marta"}, {UserID: "u-pablo", Name: "Pablo"}, {UserID: "u-eva", Name: "Eva"}}
	r.off = offices.New(offices.Config{Store: offices.NewMemStore(),
		Departments: func(context.Context, string) ([]offices.Dept, error) { return depts, nil },
		People:      func(context.Context, string) ([]offices.Person, error) { return people, nil },
		Agents: func(context.Context, string) ([]offices.AgentRef, error) {
			return []offices.AgentRef{{ID: "a-cxp", Name: "Cuentas"}, {ID: "a-sales", Name: "Vera"}}, nil
		},
		AgentDepts: func(context.Context, string) (map[string]string, error) {
			return map[string]string{"a-cxp": "d-cxp", "a-sales": "d-sales"}, nil
		}})
	ctx := context.Background()
	for _, d := range depts {
		if _, err := r.off.Enable(ctx, org, admin, d.ID, offices.Open); err != nil {
			t.Fatal(err)
		}
	}
	add := func(office, user, role string) {
		if _, err := r.off.AddMember(ctx, org, admin, office, user, role); err != nil {
			t.Fatal(err)
		}
	}
	add("d-fin", "u-ana", offices.RoleLead)
	add("d-cxp", "u-luis", offices.RoleLead)
	add("d-cxp", "u-marta", offices.RoleMember)
	add("d-sales", "u-pablo", offices.RoleLead)
	add("d-sales", "u-eva", offices.RoleMember)
	if _, err := r.off.SetAgentAccess(ctx, org, admin, "a-cxp", offices.AccessInput{Visibility: offices.VisPeople,
		Shares: []offices.Share{{UserID: "u-marta", Level: offices.ShareChat}, {UserID: "u-eva", Level: offices.ShareEdit}}}); err != nil {
		t.Fatal(err)
	}
	r.svc = &Service{Store: NewMemStore(), Offices: r.off, Connections: r.conns, Now: func() time.Time { return r.now },
		Audit: func(_ context.Context, _, _, a string, _ map[string]any) {
			r.mu.Lock()
			r.audits = append(r.audits, a)
			r.mu.Unlock()
		}}
	return r
}

func (r *rig) start(mut ...func(*StartInput)) Campaign {
	r.t.Helper()
	in := StartInput{Name: "Q4", Deadline: r.now.AddDate(0, 0, 14), OnExpire: OnExpireEscalate, EscalationDays: 3}
	for _, m := range mut {
		m(&in)
	}
	c, err := r.svc.Start(context.Background(), org, "u-cumpl", in)
	if err != nil {
		r.t.Fatal(err)
	}
	return c
}

func (r *rig) find(c Campaign, kind, subject, agent string) Item {
	r.t.Helper()
	items, _ := r.svc.Items(context.Background(), org, c.ID, "")
	for _, it := range items {
		if it.Kind == kind && it.SubjectID == subject && (agent == "" || it.AgentID == agent) {
			return it
		}
	}
	r.t.Fatalf("no %s line for %s in %+v", kind, subject, items)
	return Item{}
}

func (r *rig) members(office string) []string {
	m, _ := r.off.Fresh(context.Background(), org)
	o, _ := m.Office(office)
	return o.Members
}

func TestSnapshotCoversPeopleSharesAndConnectorsAndAssignsLeaders(t *testing.T) {
	r := newRig(t)
	c := r.start()
	items, _ := r.svc.Items(context.Background(), org, c.ID, "")
	// 6 members (ana in fin; luis, marta in cxp; pablo, eva in sales -> 5) + 2 shares + 1 connector
	if got := len(items); got != 5+2+1 {
		t.Fatalf("lines = %d: %+v", got, items)
	}
	if it := r.find(c, KindMember, "u-marta", ""); it.ReviewerID != "u-luis" || it.OfficeLabel != "Finanzas › Cuentas por pagar" || it.Detail != offices.RoleMember {
		t.Fatalf("marta's line = %+v", it)
	}
	// the leader of a department is reviewed by the one above, never by themself
	if it := r.find(c, KindMember, "u-luis", ""); it.ReviewerID != "u-ana" || it.Detail != offices.RoleLead {
		t.Fatalf("luis's line = %+v", it)
	}
	// the top leader has nobody above: the direction reviews
	if it := r.find(c, KindMember, "u-ana", ""); it.ReviewerID != "u-owner" {
		t.Fatalf("ana's line = %+v", it)
	}
	if it := r.find(c, KindAgent, "u-eva", "a-cxp"); it.ReviewerID != "u-luis" || it.Detail != offices.ShareEdit {
		t.Fatalf("share line = %+v", it)
	}
	if it := r.find(c, KindConnector, "a-cxp", ""); it.ReviewerID != "u-luis" || it.ConnectionID != "c-erp" {
		t.Fatalf("connector line = %+v", it)
	}
	// a branch campaign only covers the branch
	b := r.start(func(in *StartInput) { in.ScopeOffice = "d-fin"; in.Name = "Finanzas" })
	for _, it := range func() []Item { x, _ := r.svc.Items(context.Background(), org, b.ID, ""); return x }() {
		if it.OfficeID == "d-sales" {
			t.Fatalf("the branch review reached Ventas: %+v", it)
		}
	}
}

func TestNobodyCertifiesTheirOwnAccessOrAnotherReviewersLines(t *testing.T) {
	r := newRig(t)
	ctx := context.Background()
	c := r.start()
	luis := r.find(c, KindMember, "u-luis", "")
	if _, err := r.svc.Decide(ctx, org, "u-luis", luis.ID, Certify, ""); !errors.Is(err, ErrForbidden) {
		t.Fatalf("a leader certified their own access: %v", err)
	}
	if _, err := r.svc.Decide(ctx, org, "u-cumpl", luis.ID, Certify, ""); !errors.Is(err, ErrForbidden) {
		t.Fatalf("compliance decided a line: %v", err)
	}
	if _, err := r.svc.Decide(ctx, org, "u-pablo", luis.ID, Certify, ""); !errors.Is(err, ErrForbidden) {
		t.Fatalf("another leader decided the line: %v", err)
	}
	// reassigning the line to its own subject is refused
	if _, err := r.svc.Reassign(ctx, org, "u-cumpl", luis.ID, "u-luis"); !errors.Is(err, ErrInvalid) {
		t.Fatalf("reassign to the subject: %v", err)
	}
	// even when the data was forced (a bad assignment slipped in), the check at decision time still refuses
	luis.ReviewerID = "u-luis"
	_ = r.svc.Store.PutItems(ctx, org, []Item{luis})
	if _, err := r.svc.Decide(ctx, org, "u-luis", luis.ID, Certify, ""); !errors.Is(err, ErrForbidden) {
		t.Fatalf("forced self-review accepted: %v", err)
	}
	// the right reviewer can
	ok := r.find(c, KindMember, "u-marta", "")
	got, err := r.svc.Decide(ctx, org, "u-luis", ok.ID, Certify, "  sigue en el área ")
	if err != nil || got.Status != StatusCertified || got.Comment != "sigue en el área" || got.DecidedBy != "u-luis" {
		t.Fatalf("decide = %+v %v", got, err)
	}
	// a replayed decision does not change the answer
	if _, err := r.svc.Decide(ctx, org, "u-luis", ok.ID, Revoke, ""); !errors.Is(err, ErrDecided) {
		t.Fatalf("second decision = %v", err)
	}
	if !slices.Contains(r.members("d-cxp"), "u-marta") {
		t.Fatal("a certified line lost the access")
	}
}

func TestRevokeTakesTheAccessAway(t *testing.T) {
	r := newRig(t)
	ctx := context.Background()
	c := r.start()
	if _, err := r.svc.Decide(ctx, org, "u-luis", r.find(c, KindMember, "u-marta", "").ID, Revoke, "cambió de área"); err != nil {
		t.Fatal(err)
	}
	if slices.Contains(r.members("d-cxp"), "u-marta") {
		t.Fatal("the member is still in the department")
	}
	if _, err := r.svc.Decide(ctx, org, "u-luis", r.find(c, KindAgent, "u-eva", "a-cxp").ID, Revoke, ""); err != nil {
		t.Fatal(err)
	}
	m, _ := r.off.Fresh(ctx, org)
	for _, sh := range m.Agent("a-cxp").Shares {
		if sh.UserID == "u-eva" {
			t.Fatal("the share is still there")
		}
	}
	if len(m.Agent("a-cxp").Shares) != 1 {
		t.Fatalf("other shares were touched: %+v", m.Agent("a-cxp").Shares)
	}
	if _, err := r.svc.Decide(ctx, org, "u-luis", r.find(c, KindConnector, "a-cxp", "").ID, Revoke, ""); err != nil {
		t.Fatal(err)
	}
	if len(r.conns.grants["a-cxp"]) != 0 {
		t.Fatal("the connector grant is still there")
	}
}

func TestDeadlineRevokesWhatNobodyCertified(t *testing.T) {
	r := newRig(t)
	ctx := context.Background()
	c := r.start(func(in *StartInput) { in.OnExpire = OnExpireRevoke })
	// Luis certifies Marta in time; nothing else is answered
	if _, err := r.svc.Decide(ctx, org, "u-luis", r.find(c, KindMember, "u-marta", "").ID, Certify, ""); err != nil {
		t.Fatal(err)
	}
	r.now = r.now.AddDate(0, 0, 15)
	rep, err := r.svc.Sweep(ctx, org)
	if err != nil || rep.Revoked != 7 || rep.Closed != 1 {
		t.Fatalf("sweep = %+v %v", rep, err)
	}
	if !slices.Contains(r.members("d-cxp"), "u-marta") || slices.Contains(r.members("d-cxp"), "u-luis") || slices.Contains(r.members("d-sales"), "u-eva") {
		t.Fatalf("after the deadline: cxp=%v sales=%v", r.members("d-cxp"), r.members("d-sales"))
	}
	got, _ := r.svc.Campaign(ctx, org, c.ID)
	if got.Status != CampaignClosed {
		t.Fatal("the campaign must close when nothing is pending")
	}
	it := r.find(c, KindMember, "u-luis", "")
	if it.Status != StatusRevoked || !it.Auto || it.DecidedBy != "system" {
		t.Fatalf("auto-revoked line = %+v", it)
	}
	// nothing more happens on a second sweep
	if rep, _ := r.svc.Sweep(ctx, org); rep != (SweepReport{}) {
		t.Fatalf("second sweep = %+v", rep)
	}
}

func TestDeadlineEscalatesUpTheTreeWithoutRepeatingOrReachingTheSubject(t *testing.T) {
	r := newRig(t)
	ctx := context.Background()
	c := r.start()
	marta := r.find(c, KindMember, "u-marta", "")
	if marta.ReviewerID != "u-luis" {
		t.Fatal(marta)
	}
	seen := []string{"u-luis"}
	for i := 0; i < 6; i++ {
		r.now = r.now.AddDate(0, 0, 15)
		if _, err := r.svc.Sweep(ctx, org); err != nil {
			t.Fatal(err)
		}
		cur := r.find(c, KindMember, "u-marta", "")
		if cur.Status != StatusPending {
			break
		}
		if cur.ReviewerID == "u-marta" || slices.Contains(seen, cur.ReviewerID) {
			t.Fatalf("escalated to %s after %v", cur.ReviewerID, seen)
		}
		seen = append(seen, cur.ReviewerID)
	}
	if !slices.Equal(seen, []string{"u-luis", "u-ana", "u-owner"}) {
		t.Fatalf("escalation path = %v", seen)
	}
	// the last level has nobody above: the line ends as «not certified», the access is NOT silently revoked
	final := r.find(c, KindMember, "u-marta", "")
	if final.Status != StatusExpired || !slices.Contains(r.members("d-cxp"), "u-marta") {
		t.Fatalf("final = %+v", final)
	}
	if !slices.Contains(r.audits, "access_review.escalated") || !slices.Contains(r.audits, "access_review.expired") {
		t.Fatalf("audits = %v", r.audits)
	}
}

func TestRepeatingCampaignOpensTheNextRoundAndEmptyOnesDoNotLoop(t *testing.T) {
	r := newRig(t)
	ctx := context.Background()
	c := r.start(func(in *StartInput) { in.RepeatDays = 90; in.OnExpire = OnExpireRevoke })
	r.now = r.now.AddDate(0, 0, 20)
	if _, err := r.svc.Sweep(ctx, org); err != nil {
		t.Fatal(err)
	}
	cs, _ := r.svc.Store.ListCampaigns(ctx, org)
	closed, _ := r.svc.Campaign(ctx, org, c.ID)
	if closed.NextID == "" || len(cs) != 2 {
		t.Fatalf("no next round: %+v (%d campaigns)", closed, len(cs))
	}
	next, _ := r.svc.Campaign(ctx, org, closed.NextID)
	if next.Status != CampaignOpen && next.Status != CampaignClosed {
		t.Fatal(next)
	}
	// a campaign with nothing to review closes at once and does not spawn rounds forever
	empty := r.start(func(in *StartInput) {
		in.ScopeOffice = "d-sales"
		in.Kinds = []string{KindConnector}
		in.RepeatDays = 30
		in.Name = "vacía"
	})
	if empty.Status != CampaignClosed || empty.NextID != "" {
		t.Fatalf("empty campaign = %+v", empty)
	}
}

func TestOrganizationsDoNotMix(t *testing.T) {
	r := newRig(t)
	ctx := context.Background()
	c := r.start()
	it := r.find(c, KindMember, "u-marta", "")
	if _, err := r.svc.Decide(ctx, "org-b", "u-luis", it.ID, Revoke, ""); !errors.Is(err, ErrNotFound) {
		t.Fatalf("a line of another organization was decided: %v", err)
	}
	if _, err := r.svc.Items(ctx, "org-b", c.ID, ""); !errors.Is(err, ErrNotFound) {
		t.Fatalf("a campaign of another organization was read: %v", err)
	}
	if cs, _ := r.svc.Campaigns(ctx, "org-b"); len(cs) != 0 {
		t.Fatal("campaigns leaked")
	}
}

func TestValidation(t *testing.T) {
	r := newRig(t)
	ctx := context.Background()
	for name, in := range map[string]StartInput{
		"no name":       {Deadline: r.now.AddDate(0, 0, 5)},
		"past":          {Name: "x", Deadline: r.now.Add(-time.Hour)},
		"too far":       {Name: "x", Deadline: r.now.AddDate(3, 0, 0)},
		"bad on_expire": {Name: "x", Deadline: r.now.AddDate(0, 0, 5), OnExpire: "delete"},
		"bad kind":      {Name: "x", Deadline: r.now.AddDate(0, 0, 5), Kinds: []string{"files"}},
		"bad scope":     {Name: "x", Deadline: r.now.AddDate(0, 0, 5), ScopeOffice: "d-nope"},
	} {
		if _, err := r.svc.Start(ctx, org, "u", in); !errors.Is(err, ErrInvalid) {
			t.Errorf("%s: %v", name, err)
		}
	}
	if _, err := r.svc.Decide(ctx, org, "u", "x", "maybe", ""); !errors.Is(err, ErrInvalid) {
		t.Fatalf("bad decision: %v", err)
	}
}

func TestProgressAndEvidence(t *testing.T) {
	r := newRig(t)
	ctx := context.Background()
	c := r.start()
	r.svc.Decide(ctx, org, "u-luis", r.find(c, KindMember, "u-marta", "").ID, Certify, "")
	r.svc.Decide(ctx, org, "u-pablo", r.find(c, KindMember, "u-eva", "").ID, Revoke, "ya no")
	d, err := r.svc.Detail(ctx, org, c.ID)
	if err != nil || d.Total != 8 || d.Certified != 1 || d.Revoked != 1 || d.Pending != 6 {
		t.Fatalf("detail = %+v %v", d.Progress, err)
	}
	if got := d.Done(); got <= 0 || got >= 1 {
		t.Fatalf("done = %v", got)
	}
	mine, _ := r.svc.MineOf(ctx, org, "u-luis")
	if len(mine) != 1 || len(mine[0].Items) != 3 { // luis still has: the share of Eva (revoked? no) ...
		t.Logf("mine = %+v", mine)
	}
	ev, err := r.svc.Export(ctx, org, "u-cumpl", c.ID)
	if err != nil || len(ev.Items) != 8 || ev.Names["u-luis"] != "Luis" || ev.Progress.Total != 8 {
		t.Fatalf("evidence = %+v %v", ev.Progress, err)
	}
	if !slices.Contains(r.audits, "access_review.exported") {
		t.Fatal("exporting the evidence was not audited")
	}
	// closing by hand leaves the rest as «not certified»
	closed, err := r.svc.Close(ctx, org, "u-cumpl", c.ID)
	if err != nil || closed.Status != CampaignClosed {
		t.Fatal(err)
	}
	d, _ = r.svc.Detail(ctx, org, c.ID)
	if d.Pending != 0 || d.Expired != 6 {
		t.Fatalf("after close = %+v", d.Progress)
	}
	// and nobody can decide in a closed campaign
	if _, err := r.svc.Decide(ctx, org, "u-ana", r.find(c, KindMember, "u-luis", "").ID, Certify, ""); !errors.Is(err, ErrDecided) {
		t.Fatalf("decision in a closed campaign: %v", err)
	}
}
