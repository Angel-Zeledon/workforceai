package offices

import (
	"context"
	"errors"
	"slices"
	"testing"

	"aiworkforce/backend/internal/domain"
)

// treeFix is a corporate with Finanzas > Cuentas por pagar > Proveedores nacionales, Finanzas > Tesorería and the flat
// Ventas. Ana leads Finanzas, Luis leads Proveedores nacionales, Marta leads Tesorería, Pablo leads Ventas.
func treeFix(t *testing.T) *fixture {
	t.Helper()
	f := newFix(t)
	f.depts = []Dept{
		{ID: "d-fin", Name: "Finanzas"},
		{ID: "d-cxp", Name: "Cuentas por pagar", ParentID: "d-fin"},
		{ID: "d-prov", Name: "Proveedores nacionales", ParentID: "d-cxp"},
		{ID: "d-tes", Name: "Tesorería", ParentID: "d-fin"},
		{ID: "d-sales", Name: "Ventas"},
	}
	f.people = append(f.people, Person{UserID: "u-pablo", Name: "Pablo"})
	f.agents = []AgentRef{{ID: "a-fin"}, {ID: "a-cxp"}, {ID: "a-prov"}, {ID: "a-tes"}, {ID: "a-sales"}}
	f.agentDept = map[string]string{"a-fin": "d-fin", "a-cxp": "d-cxp", "a-prov": "d-prov", "a-tes": "d-tes", "a-sales": "d-sales"}
	f.place = map[string]string{}
	ctx := context.Background()
	for _, d := range f.depts {
		f.enable(t, d.ID, Open)
	}
	for office, lead := range map[string]string{"d-fin": "u-ana", "d-prov": "u-luis", "d-tes": "u-marta", "d-sales": "u-pablo"} {
		if _, err := f.svc.AddMember(ctx, org, admin, office, lead, RoleLead); err != nil {
			t.Fatal(err)
		}
	}
	return f
}

func TestTreeShape(t *testing.T) {
	m := treeFix(t).model(t)
	prov, _ := m.Office("d-prov")
	if prov.ParentID != "d-cxp" || prov.Depth != 3 || prov.Path != "Finanzas › Cuentas por pagar › Proveedores nacionales" {
		t.Fatalf("prov = %+v", prov)
	}
	fin, _ := m.Office("d-fin")
	if fin.ParentID != "" || fin.Depth != 1 || fin.Path != "Finanzas" {
		t.Fatalf("fin = %+v", fin)
	}
	if got := m.Descendants("d-fin"); !slices.Equal(got, []string{"d-cxp", "d-prov", "d-tes"}) {
		t.Fatalf("descendants of Finanzas = %v", got)
	}
	if got := m.Children(GeneralID); !slices.Equal(got, []string{"d-fin", "d-sales"}) {
		t.Fatalf("top level = %v", got)
	}
	if len(m.Descendants(GeneralID)) != 5 {
		t.Fatalf("General covers every office: %v", m.Descendants(GeneralID))
	}
	if !m.IsAncestor("d-fin", "d-prov") || m.IsAncestor("d-prov", "d-fin") || m.IsAncestor("d-tes", "d-prov") {
		t.Fatal("IsAncestor is wrong")
	}
}

func TestLeaderOfTheParentManagesTheChildNotTheOtherWay(t *testing.T) {
	m := treeFix(t).model(t)
	ana, luis, marta, pablo := Viewer{UserID: "u-ana"}, Viewer{UserID: "u-luis"}, Viewer{UserID: "u-marta"}, Viewer{UserID: "u-pablo"}
	for _, off := range []string{"d-fin", "d-cxp", "d-prov", "d-tes"} {
		if !m.IsLead("u-ana", off) || !m.CanManage(ana, off) || !m.CanAdminister(ana, off) {
			t.Fatalf("the leader of Finanzas must lead and manage %s", off)
		}
	}
	if m.IsLead("u-ana", "d-sales") || m.CanManage(ana, "d-sales") {
		t.Fatal("the leader of Finanzas must not manage Ventas")
	}
	// the leader of the child does NOT manage the parent, the middle one or a sibling
	if !m.CanManage(luis, "d-prov") {
		t.Fatal("Luis manages his own department")
	}
	for _, off := range []string{"d-fin", "d-cxp", "d-tes", "d-sales"} {
		if m.IsLead("u-luis", off) || m.CanManage(luis, off) || m.CanAdminister(luis, off) {
			t.Fatalf("the leader of Proveedores must not manage %s", off)
		}
	}
	if m.CanManage(marta, "d-prov") || m.CanManage(marta, "d-cxp") || m.CanManage(pablo, "d-fin") {
		t.Fatal("a sibling or another branch must not manage")
	}
	if got := m.OfficesLedBy("u-ana"); !slices.Equal(got, []string{"d-fin", "d-cxp", "d-prov", "d-tes"}) {
		t.Fatalf("Ana leads %v", got)
	}
	if got := m.OfficesLedBy("u-luis"); !slices.Equal(got, []string{"d-prov"}) {
		t.Fatalf("Luis leads %v", got)
	}
}

func TestLeaderOfTheParentManagesTheChildAgents(t *testing.T) {
	m := treeFix(t).model(t)
	ana, luis := Viewer{UserID: "u-ana"}, Viewer{UserID: "u-luis"}
	r := m.Rights(ana, "a-prov")
	if !r.See || !r.Use || !r.Edit {
		t.Fatalf("Ana over an agent of an open child = %+v", r)
	}
	if !m.CanAdministerAgent(ana, "a-prov") || !m.CanSeeWork(ana, "a-prov") {
		t.Fatal("Ana administers and sees an open child's agent")
	}
	if r := m.Rights(luis, "a-fin"); r.Edit {
		t.Fatalf("the leader of the child must not edit the parent's agent: %+v", r)
	}
	if r := m.Rights(luis, "a-tes"); r.Edit || r.Use && false {
		t.Fatalf("nor a sibling's: %+v", r)
	}
}

func TestPrivateChildStaysSealedForTheLeaderAbove(t *testing.T) {
	f := treeFix(t)
	ctx := context.Background()
	if _, err := f.svc.SetVisibility(ctx, org, admin, "d-cxp", Private); err != nil {
		t.Fatal(err)
	}
	m := f.model(t)
	ana := Viewer{UserID: "u-ana"}
	// Cuentas por pagar is private and so is what hangs from it (the strictest wins)
	cxp, _ := m.Office("d-cxp")
	prov, _ := m.Office("d-prov")
	if cxp.Visibility != Private || prov.Visibility != Private {
		t.Fatalf("visibility cxp=%s prov=%s", cxp.Visibility, prov.Visibility)
	}
	// structure flows down...
	if !m.CanAdminister(ana, "d-cxp") || !m.CanAdminister(ana, "d-prov") || !m.CanAdministerAgent(ana, "a-cxp") {
		t.Fatal("the leader above keeps the structure of a private child")
	}
	r := m.Rights(ana, "a-cxp")
	if !r.Edit || r.Use {
		t.Fatalf("Ana edits the configuration but must not use or read it: %+v", r)
	}
	// ...content does not
	if m.CanSeeWork(ana, "a-cxp") || m.CanSeeWork(ana, "a-prov") {
		t.Fatal("the work of a private child is sealed even for the leader above")
	}
	if m.IsWorkLead("u-ana", "d-cxp") || m.IsWorkLead("u-ana", "d-prov") {
		t.Fatal("IsWorkLead must be false for a private child")
	}
	if !m.IsWorkLead("u-ana", "d-fin") || !m.IsWorkLead("u-ana", "d-tes") {
		t.Fatal("Ana's own and open ones stay visible")
	}
	// a person who is a member of the private office does see it
	if _, err := f.svc.AddMember(ctx, org, admin, "d-cxp", "u-ana", RoleMember); err != nil {
		t.Fatal(err)
	}
	if !f.model(t).CanSeeWork(ana, "a-cxp") {
		t.Fatal("a member sees the work")
	}
	// a child cannot be opened under a private parent
	if _, err := f.svc.SetVisibility(ctx, org, admin, "d-prov", Open); !errors.Is(err, domain.ErrInvalid) {
		t.Fatalf("opening a child of a private office must be refused, got %v", err)
	}
}

func TestOpenChildIsWorkLedByTheParent(t *testing.T) {
	m := treeFix(t).model(t)
	if !m.IsWorkLead("u-ana", "d-prov") || m.IsWorkLead("u-luis", "d-fin") || m.IsWorkLead("u-marta", "d-prov") {
		t.Fatal("IsWorkLead follows the branch downwards only")
	}
}

func TestOfficeWithoutLeaderFallsToTheLeaderAbove(t *testing.T) {
	m := treeFix(t).model(t)
	cxp, _ := m.Office("d-cxp") // no leader of its own: Finanzas' one answers for it
	if !slices.Equal(cxp.Leads, []string{"u-ana"}) {
		t.Fatalf("leads of Cuentas por pagar = %v", cxp.Leads)
	}
	if m.IsDirectLead("u-ana", "d-cxp") || !m.IsLead("u-ana", "d-cxp") {
		t.Fatal("a borrowed leader leads the branch, not the office as a member")
	}
	if got := m.LeadsAbove("d-prov"); !slices.Equal(got, []string{"u-ana"}) {
		t.Fatalf("leaders above Proveedores = %v", got)
	}
	fin, _ := m.Office("d-fin")
	if !slices.Equal(fin.Leads, []string{"u-ana"}) {
		t.Fatalf("leads of Finanzas = %v", fin.Leads)
	}
}

func TestCycleInBadDataDoesNotHang(t *testing.T) {
	f := treeFix(t)
	f.depts[0].ParentID = "d-prov" // Finanzas under its own descendant: bad data
	m := f.model(t)
	_ = m.IsLead("u-ana", "d-prov")
	_ = m.Descendants(GeneralID)
	if o, ok := m.Office("d-fin"); !ok || o.Depth < 1 {
		t.Fatalf("office = %+v", o)
	}
}
