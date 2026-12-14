package scim

import (
	"context"
	"net/http/httptest"
	"slices"
	"strings"
	"sync"
	"testing"

	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/offices"
	"github.com/go-chi/chi/v5"
)

type grpRig struct {
	*dirRig
	amu    sync.Mutex
	events []string
}

func newGrpRig(t *testing.T) *grpRig {
	t.Helper()
	g := &grpRig{dirRig: newDirRig(t)}
	g.svc.SetAccess(OfficeAccess{Offices: g.off, Auth: g.as})
	prev := g.svc.o.Audit
	g.svc.o.Audit = func(ctx context.Context, org, actor, action string, d map[string]any) {
		g.amu.Lock()
		g.events = append(g.events, action)
		g.amu.Unlock()
		prev(ctx, org, actor, action, d)
	}
	// the other organization has a department of its own
	if _, err := g.off.Enable(context.Background(), g.other, adminV, "d-beta", offices.Open); err != nil {
		t.Fatal(err)
	}
	return g
}

func (g *grpRig) saw(action string) int {
	g.amu.Lock()
	defer g.amu.Unlock()
	n := 0
	for _, e := range g.events {
		if e == action {
			n++
		}
	}
	return n
}

func (g *grpRig) newGroup(name string, members ...string) string {
	g.t.Helper()
	ms := []map[string]string{}
	for _, m := range members {
		ms = append(ms, map[string]string{"value": m})
	}
	code, out := g.do("POST", "/Groups", g.token, map[string]any{"schemas": []string{schemaGroup}, "displayName": name, "externalId": "ext-" + name, "members": ms})
	if code != 201 {
		g.t.Fatalf("create group %s = %d %v", name, code, out)
	}
	return out["id"].(string)
}

func (g *grpRig) mapTo(id string, kind TargetKind, target string) error {
	_, err := g.svc.SetGroupMapping(context.Background(), g.org, "boss", id, kind, target)
	return err
}

func (g *grpRig) fns(user string) []auth.Function {
	m, err := g.as.GetMembership(context.Background(), g.org, user)
	if err != nil {
		g.t.Fatal(err)
	}
	return auth.EffectiveFunctions(m.Role, m.Functions)
}

func TestUnmappedGroupGrantsNothingAndWaitsInTheQueue(t *testing.T) {
	g := newGrpRig(t)
	ana := g.join("ana@acme.io", "", nil)
	id := g.newGroup("Finanzas-AP", ana)
	if len(g.officesOf(ana)) != 0 {
		t.Fatalf("an unmapped group granted %v", g.officesOf(ana))
	}
	sums, err := g.svc.GroupSummaries(context.Background(), g.org)
	if err != nil || len(sums) != 1 || !sums[0].Review || sums[0].Members != 1 || sums[0].Applied != 0 {
		t.Fatalf("queue = %+v %v", sums, err)
	}
	// SCIM sees it like any group, by id and by displayName filter
	if code, out := g.do("GET", "/Groups/"+id, g.token, nil); code != 200 || out["displayName"] != "Finanzas-AP" {
		t.Fatalf("get = %d %v", code, out)
	}
	if code, out := g.do("GET", `/Groups?filter=displayName%20eq%20%22finanzas-ap%22`, g.token, nil); code != 200 || out["totalResults"].(float64) != 1 {
		t.Fatalf("filter = %d %v", code, out)
	}
	if g.saw("scim.group_created") != 1 || g.saw("scim.group_member_added") != 1 {
		t.Fatalf("audit %v", g.events)
	}
	// the name is unique and the role names are reserved for the role groups
	if code, _ := g.do("POST", "/Groups", g.token, map[string]any{"displayName": "FINANZAS-ap"}); code != 409 {
		t.Fatalf("duplicate name = %d", code)
	}
}

func TestMappingToADepartmentGrantsAndTakesBackExactlyWhatItGave(t *testing.T) {
	g := newGrpRig(t)
	ana, luis := g.join("ana@acme.io", "", nil), g.join("luis@acme.io", "", nil)
	// luis is already in Finanzas by his own right (an administrator put him there)
	if _, err := g.off.AddMember(context.Background(), g.org, adminV, "d-fin", luis, offices.RoleMember); err != nil {
		t.Fatal(err)
	}
	id := g.newGroup("Finanzas", ana, luis)
	if err := g.mapTo(id, TargetOffice, "d-fin"); err != nil {
		t.Fatal(err)
	}
	if !slices.Contains(g.officesOf(ana), "d-fin") {
		t.Fatal("mapping did not give the office to the members")
	}
	// a new member of the group gets it at once
	eva := g.join("eva@acme.io", "", nil)
	if code, _ := g.patchGroup(id, map[string]any{"op": "add", "path": "members", "value": []map[string]string{{"value": eva}}}); code != 204 {
		t.Fatalf("patch add = %d", code)
	}
	if !slices.Contains(g.officesOf(eva), "d-fin") {
		t.Fatal("a person added to the group did not get the office")
	}
	// removed from the group: the office goes, except for the person who had it before the group
	for _, u := range []string{ana, luis, eva} {
		if code, _ := g.patchGroup(id, map[string]any{"op": "remove", "path": `members[value eq "` + u + `"]`}); code != 204 {
			t.Fatalf("patch remove = %d", code)
		}
	}
	if slices.Contains(g.officesOf(ana), "d-fin") || slices.Contains(g.officesOf(eva), "d-fin") {
		t.Fatal("leaving the group kept the office")
	}
	if !slices.Contains(g.officesOf(luis), "d-fin") {
		t.Fatal("the group took away an office it did not give")
	}
	if g.saw("scim.group_mapped") != 1 || g.saw("scim.group_member_removed") != 3 {
		t.Fatalf("audit %v", g.events)
	}
}

func (g *grpRig) patchGroup(id string, ops ...map[string]any) (int, map[string]any) {
	return g.do("PATCH", "/Groups/"+id, g.token, map[string]any{"schemas": []string{schemaPatch}, "Operations": ops})
}

func TestTwoGroupsOfTheSameDepartmentKeepTheAccessUntilTheLastLetsGo(t *testing.T) {
	g := newGrpRig(t)
	ana := g.join("ana@acme.io", "", nil)
	a, b := g.newGroup("AP-1", ana), g.newGroup("AP-2", ana)
	if err := g.mapTo(a, TargetOffice, "d-cxp"); err != nil {
		t.Fatal(err)
	}
	if err := g.mapTo(b, TargetOffice, "d-cxp"); err != nil {
		t.Fatal(err)
	}
	g.patchGroup(a, map[string]any{"op": "remove", "path": "members"})
	if !slices.Contains(g.officesOf(ana), "d-cxp") {
		t.Fatal("the office went although another group still maps to it")
	}
	g.patchGroup(b, map[string]any{"op": "remove", "path": "members"})
	if slices.Contains(g.officesOf(ana), "d-cxp") {
		t.Fatal("the office stayed after the last group let go")
	}
}

func TestRemappingMovesTheMembersAndDeletingTheGroupTakesItBack(t *testing.T) {
	g := newGrpRig(t)
	ana := g.join("ana@acme.io", "", nil)
	id := g.newGroup("Equipo", ana)
	_ = g.mapTo(id, TargetOffice, "d-fin")
	if err := g.mapTo(id, TargetOffice, "d-sales"); err != nil {
		t.Fatal(err)
	}
	if o := g.officesOf(ana); !slices.Contains(o, "d-sales") || slices.Contains(o, "d-fin") {
		t.Fatalf("remap left %v", o)
	}
	if err := g.mapTo(id, TargetIgnored, ""); err != nil || len(g.officesOf(ana)) != 0 {
		t.Fatalf("marking it as no-access left %v %v", g.officesOf(ana), err)
	}
	_ = g.mapTo(id, TargetOffice, "d-fin")
	if code, _ := g.do("DELETE", "/Groups/"+id, g.token, nil); code != 204 {
		t.Fatalf("delete = %d", code)
	}
	if len(g.officesOf(ana)) != 0 {
		t.Fatalf("deleting the group left %v", g.officesOf(ana))
	}
	if code, _ := g.do("GET", "/Groups/"+id, g.token, nil); code != 404 {
		t.Fatalf("deleted group = %d", code)
	}
}

func TestAGroupCannotBeMappedToADepartmentOfAnotherOrganizationOrToGeneral(t *testing.T) {
	g := newGrpRig(t)
	ana := g.join("ana@acme.io", "", nil)
	id := g.newGroup("Ventas", ana)
	for _, target := range []string{"d-beta", offices.GeneralID, "d-nope", ""} {
		if err := g.mapTo(id, TargetOffice, target); err != ErrBadTarget {
			t.Errorf("target %q accepted: %v", target, err)
		}
	}
	if err := g.mapTo(id, TargetFunction, "emperor"); err != ErrBadTarget {
		t.Errorf("unknown function accepted: %v", err)
	}
	if len(g.officesOf(ana)) != 0 {
		t.Fatalf("a refused mapping granted %v", g.officesOf(ana))
	}
	// Another organization's token sees none of this organization's groups and cannot touch them.
	if code, _ := g.do("GET", "/Groups/"+id, g.otherT, nil); code != 404 {
		t.Fatalf("other organization reads the group = %d", code)
	}
	if code, _ := g.do("DELETE", "/Groups/"+id, g.otherT, nil); code != 404 {
		t.Fatalf("other organization deletes the group = %d", code)
	}
	if _, err := g.svc.SetGroupMapping(context.Background(), g.other, "x", id, TargetOffice, "d-beta"); err == nil {
		t.Fatal("another organization mapped this organization's group")
	}
	// A person of another organization cannot be put in a group
	bob := ""
	if code, u := g.do("POST", "/Users", g.otherT, map[string]any{"schemas": []string{schemaUser}, "userName": "bob@beta.io", "active": true}); code == 201 {
		bob = u["id"].(string)
	}
	if code, _ := g.patchGroup(id, map[string]any{"op": "add", "path": "members", "value": []map[string]string{{"value": bob}}}); code != 400 {
		t.Fatalf("foreign member accepted = %d", code)
	}
}

func TestFunctionGroupsOnlyAdministratorsHoldAFunctionAndOnlyWhatTheGroupGave(t *testing.T) {
	g := newGrpRig(t)
	ctx := context.Background()
	ana := g.join("ana@acme.io", "", map[string]any{"roles": []map[string]string{{"value": "admin"}}})
	luis := g.join("luis@acme.io", "", nil) // a plain member
	if _, err := g.svc.SetRole(ctx, g.org, "boss", ana, auth.RoleAdmin); err != nil {
		t.Fatal(err)
	}
	// ana already holds finance by the owner's own hand
	_ = g.as.SetMemberFunctions(ctx, g.org, ana, []auth.Function{auth.FuncPlatform, auth.FuncFinance})
	id := g.newGroup("Cumplimiento", ana, luis)
	if err := g.mapTo(id, TargetFunction, "compliance"); err != nil {
		t.Fatal(err)
	}
	if !slices.Contains(g.fns(ana), auth.FuncCompliance) {
		t.Fatalf("the administrator did not get the function: %v", g.fns(ana))
	}
	if len(g.fns(luis)) != 0 {
		t.Fatalf("a member got functions: %v", g.fns(luis))
	}
	sums, _ := g.svc.GroupSummaries(ctx, g.org)
	if sums[0].Applied != 1 || sums[0].HeldBack != 1 {
		t.Fatalf("summary %+v", sums[0])
	}
	// luis becomes an administrator: the function that was held back applies now
	if _, err := g.svc.SetRole(ctx, g.org, "boss", luis, auth.RoleAdmin); err != nil {
		t.Fatal(err)
	}
	if !slices.Contains(g.fns(luis), auth.FuncCompliance) {
		t.Fatalf("held-back function did not apply once they became an administrator: %v", g.fns(luis))
	}
	// and loses it when demoted (it only works for administrators, and must not wait there to come back by itself)
	if _, err := g.svc.SetRole(ctx, g.org, "boss", luis, auth.RoleMember); err != nil {
		t.Fatal(err)
	}
	if m, _ := g.as.GetMembership(ctx, g.org, luis); slices.Contains(m.Functions, auth.FuncCompliance) {
		t.Fatalf("demoted person keeps the stored function: %v", m.Functions)
	}
	// ana leaves the group: compliance goes, finance (hers before) stays
	g.patchGroup(id, map[string]any{"op": "remove", "path": `members[value eq "` + ana + `"]`})
	if f := g.fns(ana); slices.Contains(f, auth.FuncCompliance) || !slices.Contains(f, auth.FuncFinance) || !slices.Contains(f, auth.FuncPlatform) {
		t.Fatalf("after leaving the group: %v", f)
	}
}

func TestOnlyTheOwnerMapsAGroupToAFunction(t *testing.T) {
	g := newGrpRig(t)
	ana := g.join("ana@acme.io", "", nil)
	id := g.newGroup("Finanzas-dir", ana)
	call := func(p auth.Principal, body string) int {
		req := httptest.NewRequest("PUT", "/scim/groups/"+id+"/mapping", strings.NewReader(body))
		req = req.WithContext(auth.WithPrincipal(req.Context(), p))
		rc := chi.NewRouteContext()
		rc.URLParams.Add("id", id)
		req = req.WithContext(context.WithValue(req.Context(), chi.RouteCtxKey, rc))
		rec := httptest.NewRecorder()
		NewHandler(g.svc, HandlerConfig{}).adminMapGroup(rec, req)
		return rec.Code
	}
	admin := auth.Principal{OrgID: g.org, UserID: "adm", Role: auth.RoleAdmin}
	owner := auth.Principal{OrgID: g.org, UserID: g.owner, Role: auth.RoleOwner}
	if c := call(admin, `{"kind":"function","target":"finance"}`); c != 403 {
		t.Fatalf("an administrator mapped a function = %d", c)
	}
	if c := call(admin, `{"kind":"office","target":"d-fin"}`); c != 200 {
		t.Fatalf("an administrator could not map a department = %d", c)
	}
	if c := call(owner, `{"kind":"function","target":"finance"}`); c != 200 {
		t.Fatalf("the owner could not map a function = %d", c)
	}
	// once it is a function group, an administrator cannot release it either
	if c := call(admin, `{"kind":"none"}`); c != 403 {
		t.Fatalf("an administrator released a function group = %d", c)
	}
}

func TestLeaverLosesGroupAccessAndTheReturningPersonGetsTheCurrentMapping(t *testing.T) {
	g := newGrpRig(t)
	ana := g.join("ana@acme.io", "", nil)
	id := g.newGroup("Finanzas", ana)
	_ = g.mapTo(id, TargetOffice, "d-fin")
	if !slices.Contains(g.officesOf(ana), "d-fin") {
		t.Fatal("setup")
	}
	if code, _ := g.patch(ana, map[string]any{"op": "replace", "path": "active", "value": false}); code != 200 {
		t.Fatalf("deactivate = %d", code)
	}
	if len(g.officesOf(ana)) != 0 {
		t.Fatalf("a leaver keeps %v", g.officesOf(ana))
	}
	rows, _ := g.ss.MembershipsOf(context.Background(), g.org, ana)
	if len(rows) != 1 || rows[0].Applied || rows[0].Added {
		t.Fatalf("rows of a leaver = %+v", rows)
	}
	// the group is mapped elsewhere while they are away; coming back gives the CURRENT mapping, nothing from the old stay
	_ = g.mapTo(id, TargetOffice, "d-sales")
	if code, _ := g.patch(ana, map[string]any{"op": "replace", "path": "active", "value": true}); code != 200 {
		t.Fatalf("reactivate = %d", code)
	}
	if o := g.officesOf(ana); !slices.Contains(o, "d-sales") || slices.Contains(o, "d-fin") {
		t.Fatalf("returning person has %v", o)
	}
	// someone who is not active never gets the access of a group they are put in
	luis := g.join("luis@acme.io", "", map[string]any{"active": false})
	g.patchGroup(id, map[string]any{"op": "add", "path": "members", "value": []map[string]string{{"value": luis}}})
	if len(g.officesOf(luis)) != 0 {
		t.Fatalf("an inactive person got %v", g.officesOf(luis))
	}
}

func TestGroupPatchRenameReplaceAndPut(t *testing.T) {
	g := newGrpRig(t)
	ana, luis := g.join("ana@acme.io", "", nil), g.join("luis@acme.io", "", nil)
	id := g.newGroup("Viejo", ana)
	_ = g.mapTo(id, TargetOffice, "d-fin")
	if code, _ := g.patchGroup(id, map[string]any{"op": "replace", "path": "displayName", "value": "Nuevo"}); code != 204 {
		t.Fatalf("rename = %d", code)
	}
	if code, out := g.do("GET", "/Groups/"+id, g.token, nil); code != 200 || out["displayName"] != "Nuevo" {
		t.Fatalf("renamed = %d %v", code, out)
	}
	if s, _ := g.svc.GroupSummaries(context.Background(), g.org); s[0].Kind != TargetOffice || s[0].Target != "d-fin" {
		t.Fatalf("renaming lost the mapping: %+v", s[0])
	}
	// PUT replaces the members: ana out, luis in
	if code, _ := g.do("PUT", "/Groups/"+id, g.token, map[string]any{"displayName": "Nuevo", "members": []map[string]string{{"value": luis}}}); code != 200 {
		t.Fatalf("put = %d", code)
	}
	if slices.Contains(g.officesOf(ana), "d-fin") || !slices.Contains(g.officesOf(luis), "d-fin") {
		t.Fatalf("put: ana %v luis %v", g.officesOf(ana), g.officesOf(luis))
	}
	// the three role groups are untouched by all of this
	if code, out := g.do("GET", "/Groups/member", g.token, nil); code != 200 || out["displayName"] != "member" {
		t.Fatalf("role group = %d %v", code, out)
	}
	if code, _ := g.do("DELETE", "/Groups/member", g.token, nil); code != 403 {
		t.Fatalf("role group deleted = %d", code)
	}
	if code, _ := g.do("POST", "/Groups", g.token, map[string]any{"displayName": "Admin"}); code != 201 {
		t.Fatalf("the role group name keeps working as before = %d", code)
	}
}
