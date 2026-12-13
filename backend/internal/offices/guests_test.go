package offices

import (
	"context"
	"slices"
	"testing"
	"time"

	"aiworkforce/backend/internal/domain"
)

// profiles installs the kinds of person the way cmd/server does.
func (f *fixture) profiles(p map[string]ProfileInfo) {
	f.svc.SetStructure(func(context.Context, string) (map[string]ProfileInfo, error) { return p, nil }, nil)
	f.svc.Invalidate(org)
}

func TestGuestSeesOnlyWhatWasGiven(t *testing.T) {
	ctx := context.Background()
	f := newFix(t)
	f.enable(t, "d-legal", Open)
	f.enable(t, "d-sales", Private)
	f.people = append(f.people, Person{UserID: "u-eva", Name: "Eva"})
	end := time.Now().Add(24 * time.Hour)
	f.profiles(map[string]ProfileInfo{"u-eva": {Kind: KindExternal, EndsAt: &end}})
	eva := Viewer{UserID: "u-eva"}
	m := f.model(t)

	if !m.Guest("u-eva") || m.Guest("u-ana") {
		t.Fatal("eva is a guest, ana is not")
	}
	if m.IsMember("u-eva", GeneralID) {
		t.Fatal("a guest is not a member of General")
	}
	if slices.Contains(m.offices[0].Members, "u-eva") {
		t.Fatal("General does not list a guest as a member")
	}
	// nothing is open to a guest: not an open office, not the company directory, not the work of General
	if m.CanEnter(eva, "d-legal") || m.CanEnter(eva, GeneralID) {
		t.Fatal("a guest enters no open office")
	}
	if r := m.Rights(eva, "a-elena"); r.See || r.Use {
		t.Fatalf("an agent of an open office is not a guest's: %+v", r)
	}
	if r := m.Rights(eva, "a-sofia"); r.See || r.Use { // an agent of General
		t.Fatalf("an agent of General is not a guest's: %+v", r)
	}
	if m.CanSeeWork(eva, "a-elena") || m.CanSeeWork(eva, "a-sofia") || m.CanSeeOfficeWork(eva, "d-legal") {
		t.Fatal("a guest sees no work they were not given")
	}
	// a directory-visible agent is still not theirs
	if _, err := f.svc.SetAgentAccess(ctx, org, admin, "a-sofia", AccessInput{OwnerKind: OwnerOffice, OwnerID: GeneralID, Visibility: VisDirectory}); err != nil {
		t.Fatal(err)
	}
	if r := f.model(t).Rights(eva, "a-sofia"); r.Use || r.See {
		t.Fatalf("the directory is not for guests: %+v", r)
	}
	// explicitly sharing an agent with them is how they get it, and only that agent
	if _, err := f.svc.SetAgentAccess(ctx, org, admin, "a-elena", AccessInput{OwnerKind: OwnerOffice, OwnerID: "d-legal", Visibility: VisOffice,
		Shares: []Share{{UserID: "u-eva", Level: ShareChat}}}); err != nil {
		t.Fatal(err)
	}
	m = f.model(t)
	if r := m.Rights(eva, "a-elena"); !r.Use || r.Edit {
		t.Fatalf("shared with them to chat: %+v", r)
	}
	if r := m.Rights(eva, "a-valeria"); r.Use || r.See {
		t.Fatalf("the other agent is not shared: %+v", r)
	}
	// explicit membership of an office is explicit access to that office, and to nothing else
	if _, err := f.svc.AddMember(ctx, org, admin, "d-sales", "u-eva", RoleMember); err != nil {
		t.Fatal(err)
	}
	m = f.model(t)
	if !m.IsMember("u-eva", "d-sales") || !m.CanSeeOfficeWork(eva, "d-sales") || m.CanSeeOfficeWork(eva, "d-legal") {
		t.Fatal("explicit membership opens that office only")
	}
}

func TestGuestNeverLeadsEvenIfPutAsLead(t *testing.T) {
	ctx := context.Background()
	f := newFix(t)
	f.enable(t, "d-sales", Open)
	f.people = append(f.people, Person{UserID: "u-eva", Name: "Eva", Admin: true}) // even if the platform said so
	end := time.Now().Add(24 * time.Hour)
	f.profiles(map[string]ProfileInfo{"u-eva": {Kind: KindAuditor, EndsAt: &end}})
	if _, err := f.svc.AddMember(ctx, org, admin, "d-sales", "u-eva", RoleLead); err != nil {
		t.Fatal(err)
	}
	m := f.model(t)
	if m.IsLead("u-eva", "d-sales") || slices.Contains(m.admins, "u-eva") {
		t.Fatal("a guest is neither a leader nor an administrator")
	}
	if m.CanAdminister(Viewer{UserID: "u-eva", Admin: false}, "d-sales") {
		t.Fatal("a guest administers nothing")
	}
}

func TestEndedPersonIsGoneFromTheModel(t *testing.T) {
	ctx := context.Background()
	f := newFix(t)
	f.enable(t, "d-sales", Open)
	if _, err := f.svc.AddMember(ctx, org, admin, "d-sales", "u-luis", RoleLead); err != nil {
		t.Fatal(err)
	}
	if !f.model(t).IsLead("u-luis", "d-sales") {
		t.Fatal("luis leads")
	}
	past := f.svc.now().Add(-time.Hour)
	f.profiles(map[string]ProfileInfo{"u-luis": {Kind: "contractor", EndsAt: &past}})
	m := f.model(t)
	if _, ok := m.Person("u-luis"); ok || m.IsLead("u-luis", "d-sales") || m.IsMember("u-luis", "d-sales") || m.IsMember("u-luis", GeneralID) {
		t.Fatal("a contractor past the end date is nowhere: not a person, not a member, not a leader")
	}
}

// A secondary membership opens that office; the memory of the primary one never goes along.
func TestSecondaryMembershipDoesNotLeakThePrimaryMemory(t *testing.T) {
	ctx := context.Background()
	f := newFix(t)
	f.enable(t, "d-legal", Private) // luis's primary (ana leads)
	f.enable(t, "d-sales", Private) // marta's; luis gets a secondary membership here
	if _, err := f.svc.AddNote(ctx, org, admin, ScopeOffice, "d-legal", "Cláusula secreta del caso Contreras: indemnización máxima"); err != nil {
		t.Fatal(err)
	}
	if _, err := f.svc.AddNote(ctx, org, admin, ScopeOffice, "d-sales", "Descuento de lanzamiento para cuentas grandes"); err != nil {
		t.Fatal(err)
	}
	if _, err := f.svc.AddMember(ctx, org, admin, "d-sales", "u-luis", RoleMember); err != nil { // the secondary
		t.Fatal(err)
	}
	// luis talks to Ventas's agent: it recalls Ventas's notes, never Legal's (his primary)
	got := f.svc.RecallNotes(ctx, org, "a-valeria", "u-luis", "indemnización descuento lanzamiento cláusula contreras cuentas", 10)
	var texts []string
	for _, n := range got {
		texts = append(texts, n.Text)
	}
	if len(got) != 1 || got[0].OwnerRef != "d-sales" {
		t.Fatalf("only the office of the agent is recalled: %v", texts)
	}
	// and the other way: Legal's agent working for luis recalls Legal's notes, not Ventas's
	got = f.svc.RecallNotes(ctx, org, "a-elena", "u-luis", "indemnización descuento lanzamiento cláusula contreras cuentas", 10)
	for _, n := range got {
		if n.OwnerRef != "d-legal" {
			t.Fatalf("Ventas's memory in Legal's answer: %s", n.Text)
		}
	}
	// the secondary membership opens Ventas's notes to luis; Marta (Ventas only) has nothing of Legal
	if l, err := f.svc.Notes(ctx, org, Viewer{UserID: "u-luis"}, ScopeOffice, "d-sales"); err != nil || len(l.Notes) != 1 {
		t.Fatalf("luis reads Ventas's notes: %v %+v", err, l)
	}
	if _, err := f.svc.Notes(ctx, org, marta, ScopeOffice, "d-legal"); err == nil {
		t.Fatal("marta must not read Legal's notes")
	}
	// ending the secondary membership closes it
	if _, err := f.svc.RemoveMember(ctx, org, admin, "d-sales", "u-luis"); err != nil {
		t.Fatal(err)
	}
	if got = f.svc.RecallNotes(ctx, org, "a-valeria", "u-luis", "descuento lanzamiento cuentas", 10); len(got) != 0 {
		t.Fatalf("after the end the agent of a private office recalls nothing of it for luis: %+v", got)
	}
}

func TestGuestGetsNoCompanyKnowledge(t *testing.T) {
	ctx := context.Background()
	f := newFix(t)
	f.people = append(f.people, Person{UserID: "u-eva", Name: "Eva"})
	end := time.Now().Add(24 * time.Hour)
	if _, err := f.svc.AddNote(ctx, org, admin, ScopeCompany, "", "Política de precios confidencial para distribuidores"); err != nil {
		t.Fatal(err)
	}
	if got := f.svc.RecallNotes(ctx, org, "a-sofia", "u-luis", "precios distribuidores política", 5); len(got) != 1 {
		t.Fatalf("an employee recalls it: %+v", got)
	}
	f.profiles(map[string]ProfileInfo{"u-eva": {Kind: KindExternal, EndsAt: &end}})
	if got := f.svc.RecallNotes(ctx, org, "a-sofia", "u-eva", "precios distribuidores política", 5); len(got) != 0 {
		t.Fatalf("a guest must not get company knowledge: %+v", got)
	}
}

func TestProjectTeamLendsAnAgentUntilItEnds(t *testing.T) {
	f := newFix(t)
	f.enable(t, "d-legal", Private)
	until := time.Now().Add(time.Hour)
	f.svc.SetStructure(nil, func(context.Context, string) ([]TeamUse, error) {
		return []TeamUse{{AgentID: "a-elena", UserID: "u-marta", Until: until}}, nil
	})
	f.svc.Invalidate(org)
	m := f.model(t)
	if r := m.Rights(marta, "a-elena"); !r.Use {
		t.Fatalf("the team lends it: %+v", r)
	}
	if r := m.Rights(marta, "a-valeria"); r.Use && !m.IsMember("u-marta", m.Agent("a-valeria").OfficeID) {
		t.Fatal("only the lent agent")
	}
	if m.CanSeeWork(marta, "a-elena") {
		t.Fatal("using a lent agent does not open the work of its private department")
	}
	if m.CanEnter(marta, "d-legal") && !m.CanEnter(Viewer{UserID: "u-marta"}, "d-legal") {
		t.Fatal("unreachable")
	}
	// past its end the right is gone even from a model that was not rebuilt
	m.teamUse["a-elena"]["u-marta"] = time.Now().Add(-time.Second)
	if r := m.Rights(marta, "a-elena"); r.Use {
		t.Fatalf("the team ended: %+v", r)
	}
}

func TestApproversSkipWhoMayNotDecide(t *testing.T) {
	ctx := context.Background()
	f := newFix(t)
	f.enable(t, "d-sales", Open)
	for _, u := range []string{"u-luis", "u-marta"} {
		if _, err := f.svc.AddMember(ctx, org, admin, "d-sales", u, RoleLead); err != nil {
			t.Fatal(err)
		}
	}
	end := time.Now().Add(24 * time.Hour)
	f.profiles(map[string]ProfileInfo{"u-luis": {Kind: "contractor", EndsAt: &end}, "u-marta": {Kind: KindAuditor, EndsAt: &end}})
	p := ApprovalPolicy{Svc: f.svc}
	money := domain.Approval{ID: "m", AgentID: "a-valeria", Title: "Pagar la factura 2231 a Proveedores del Sur"}
	plain := domain.Approval{ID: "p", AgentID: "a-valeria", Title: "Publicar el boletín de ventas"}
	if got := p.Approvers(ctx, org, money); slices.Contains(got, "u-luis") || slices.Contains(got, "u-marta") {
		t.Fatalf("nobody of those kinds decides a payment: %v", got)
	}
	got := p.Approvers(ctx, org, plain)
	if !slices.Contains(got, "u-luis") || slices.Contains(got, "u-marta") {
		t.Fatalf("a contractor decides the rest, an auditor nothing: %v", got)
	}
}
