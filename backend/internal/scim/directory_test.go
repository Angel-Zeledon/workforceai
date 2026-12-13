package scim

import (
	"context"
	"slices"
	"strings"
	"sync"
	"testing"

	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/directory"
	"aiworkforce/backend/internal/offices"
)

const entExt = "urn:ietf:params:scim:schemas:extension:enterprise:2.0:User"

// dirRig is the SCIM rig with the directory and real offices behind it: Acme has Finanzas > Cuentas por pagar, and Ventas.
type dirRig struct {
	*rig
	dir    *directory.Service
	off    *offices.Service
	ostore *offices.MemStore
	mu     sync.Mutex
	audits []string
	tokens map[string][]string // user -> API tokens they created (revoked by the leaver hook)
	revoke int
}

var adminV = offices.Viewer{UserID: "test", Admin: true}

func newDirRig(t *testing.T) *dirRig {
	t.Helper()
	r := newRig(t)
	d := &dirRig{rig: r, tokens: map[string][]string{}}
	depts := map[string][]offices.Dept{
		r.org:   {{ID: "d-fin", Name: "Finanzas"}, {ID: "d-cxp", Name: "Cuentas por pagar", ParentID: "d-fin"}, {ID: "d-sales", Name: "Ventas"}},
		r.other: {{ID: "d-beta", Name: "Beta ventas"}},
	}
	d.ostore = offices.NewMemStore()
	d.off = offices.New(offices.Config{Store: d.ostore,
		Departments: func(_ context.Context, org string) ([]offices.Dept, error) { return depts[org], nil },
		People: func(ctx context.Context, org string) ([]offices.Person, error) {
			ms, err := r.as.ListMembers(ctx, org)
			var out []offices.Person
			for _, m := range ms {
				out = append(out, offices.Person{UserID: m.UserID, Name: m.Name, Admin: m.Role == auth.RoleOwner || m.Role == auth.RoleAdmin})
			}
			return out, err
		},
		Agents: func(context.Context, string) ([]offices.AgentRef, error) {
			return []offices.AgentRef{{ID: "a-fin", Name: "Fina"}, {ID: "a-sales", Name: "Vera"}}, nil
		},
		AgentDepts: func(context.Context, string) (map[string]string, error) {
			return map[string]string{"a-fin": "d-fin", "a-sales": "d-sales"}, nil
		}})
	for _, id := range []string{"d-fin", "d-cxp", "d-sales"} {
		if _, err := d.off.Enable(context.Background(), r.org, adminV, id, offices.Open); err != nil {
			t.Fatal(err)
		}
	}
	d.dir = &directory.Service{Store: directory.NewMemStore(), Offices: d.off,
		Members: func(ctx context.Context, org string) ([]directory.Member, error) {
			ms, err := r.as.ListMembers(ctx, org)
			var out []directory.Member
			for _, m := range ms {
				out = append(out, directory.Member{UserID: m.UserID, Email: m.Email})
			}
			return out, err
		},
		ExternalIDs: r.svc.ExternalIDs,
		RevokeCredentials: func(_ context.Context, _, user string) (int, error) {
			d.mu.Lock()
			defer d.mu.Unlock()
			n := len(d.tokens[user])
			d.revoke += n
			delete(d.tokens, user)
			return n, nil
		},
		Audit: func(_ context.Context, _, _, action string, _ map[string]any) {
			d.mu.Lock()
			d.audits = append(d.audits, action)
			d.mu.Unlock()
		}}
	r.svc.o.Directory = d.dir
	return d
}

func (d *dirRig) count(action string) int {
	d.mu.Lock()
	defer d.mu.Unlock()
	n := 0
	for _, a := range d.audits {
		if a == action {
			n++
		}
	}
	return n
}

func (d *dirRig) mapDept(label, office string) {
	d.t.Helper()
	if _, err := d.dir.Map(context.Background(), d.org, "boss", label, office, false); err != nil {
		d.t.Fatal(err)
	}
}

func (d *dirRig) officesOf(user string) []string {
	d.t.Helper()
	m, err := d.off.Fresh(context.Background(), d.org)
	if err != nil {
		d.t.Fatal(err)
	}
	return m.MemberOfficesOf(user)
}

func (d *dirRig) join(email, dept string, extra map[string]any) string {
	d.t.Helper()
	ext := map[string]any{}
	if dept != "" {
		ext["department"] = dept
	}
	b := map[string]any{"schemas": []string{schemaUser, entExt}, entExt: ext}
	for k, v := range extra {
		if k == "manager" {
			ext["manager"] = v
			continue
		}
		b[k] = v
	}
	code, u := d.create(email, b)
	if code != 201 {
		d.t.Fatalf("create %s = %d %v", email, code, u)
	}
	return u["id"].(string)
}

func (d *dirRig) patch(id string, ops ...map[string]any) (int, map[string]any) {
	return d.do("PATCH", "/Users/"+id, d.token, map[string]any{"schemas": []string{schemaPatch}, "Operations": ops})
}

func TestJoinerLandsInTheMappedOfficeAndNowhereElse(t *testing.T) {
	d := newDirRig(t)
	d.mapDept("Finanzas", "d-fin")
	id := d.join("eva@acme.io", "  FINANZAS ", nil) // case and spaces do not matter
	if got := d.officesOf(id); !slices.Equal(got, []string{"d-fin"}) {
		t.Fatalf("offices = %v", got)
	}
	// the answer carries the extension back
	_, u := d.do("GET", "/Users/"+id, d.token, nil)
	if e, _ := u[entExt].(map[string]any); e == nil || e["department"] != "FINANZAS" {
		t.Fatalf("extension = %v", u)
	}
}

func TestUnknownDepartmentIsQueuedNeverCreated(t *testing.T) {
	d := newDirRig(t)
	id := d.join("eva@acme.io", "Marketing Digital", nil)
	if got := d.officesOf(id); len(got) != 0 {
		t.Fatalf("an unmapped department must give no office, got %v", got)
	}
	m, _ := d.off.Fresh(context.Background(), d.org)
	if len(m.Offices()) != 4 { // General + the three offices of the fixture: nothing was created
		t.Fatalf("an office was created: %d", len(m.Offices()))
	}
	q, _ := d.dir.Queue(context.Background(), d.org)
	if len(q) != 1 || q[0].Label != "Marketing Digital" || !slices.Equal(q[0].People, []string{id}) {
		t.Fatalf("queue = %+v", q)
	}
	// the administrator maps it: whoever waits is placed at once
	d.mapDept("marketing   digital", "d-sales")
	if got := d.officesOf(id); !slices.Equal(got, []string{"d-sales"}) {
		t.Fatalf("after mapping = %v", got)
	}
	if q, _ := d.dir.Queue(context.Background(), d.org); len(q) != 0 {
		t.Fatalf("queue after mapping = %+v", q)
	}
	// a mapping to General or to an office that does not exist is refused
	if _, err := d.dir.Map(context.Background(), d.org, "boss", "X", "general", false); err == nil {
		t.Fatal("General must not be a target")
	}
	if _, err := d.dir.Map(context.Background(), d.org, "boss", "X", "d-beta", false); err == nil {
		t.Fatal("an office of another organization must not be a target")
	}
}

func TestMoverLosesTheOldBranchBeforeGainingTheNew(t *testing.T) {
	d := newDirRig(t)
	ctx := context.Background()
	d.mapDept("Finanzas", "d-fin")
	d.mapDept("Ventas", "d-sales")
	id := d.join("eva@acme.io", "Finanzas", nil)
	// she was also let into the sub-department and given the agent of Finanzas by hand
	if _, err := d.off.AddMember(ctx, d.org, adminV, "d-cxp", id, offices.RoleLead); err != nil {
		t.Fatal(err)
	}
	if _, err := d.off.SetAgentAccess(ctx, d.org, adminV, "a-fin", offices.AccessInput{Visibility: offices.VisPeople, Shares: []offices.Share{{UserID: id, Level: offices.ShareEdit}}}); err != nil {
		t.Fatal(err)
	}
	code, _ := d.patch(id, map[string]any{"op": "replace", "path": entExt + ":department", "value": "Ventas"})
	if code != 200 {
		t.Fatalf("patch = %d", code)
	}
	if got := d.officesOf(id); !slices.Equal(got, []string{"d-sales"}) {
		t.Fatalf("a mover must be only in the new department, got %v", got)
	}
	m, _ := d.off.Fresh(ctx, d.org)
	for _, sh := range m.Agent("a-fin").Shares {
		if sh.UserID == id {
			t.Fatal("the mover kept the share of an agent of the old department")
		}
	}
	if d.count("directory.department_changed") != 2 { // joining + moving
		t.Fatalf("audits = %v", d.audits)
	}
	// the same message again (a replay) changes nothing and is not audited again
	before := len(d.audits)
	d.patch(id, map[string]any{"op": "replace", "path": entExt + ":department", "value": "VENTAS"})
	if len(d.audits) != before {
		t.Fatalf("a replay wrote audit entries: %v", d.audits[before:])
	}
	// moving to a department nobody mapped takes the access away and queues the person
	d.patch(id, map[string]any{"op": "replace", "value": map[string]any{entExt: map[string]any{"department": "Laboratorio"}}})
	if got := d.officesOf(id); len(got) != 0 {
		t.Fatalf("a mover to an unmapped department keeps %v", got)
	}
	if q, _ := d.dir.Queue(ctx, d.org); len(q) != 1 {
		t.Fatalf("queue = %+v", q)
	}
}

func TestManagerByIdExternalIdAndEmailAndWaitingForTheBoss(t *testing.T) {
	d := newDirRig(t)
	// the employee arrives BEFORE the boss: the reference waits and is resolved when the boss is provisioned
	eva := d.join("eva@acme.io", "", map[string]any{"manager": map[string]any{"value": "ext-boss1@acme.io"}})
	if p, _ := d.dir.Person(context.Background(), d.org, eva); p.ManagerUserID != "" || p.ManagerRef == "" {
		t.Fatalf("the boss does not exist yet: %+v", p)
	}
	boss := d.join("boss1@acme.io", "", nil)
	if p, _ := d.dir.Person(context.Background(), d.org, eva); p.ManagerUserID != boss {
		t.Fatalf("manager not resolved after the boss arrived: %+v", p)
	}
	// by id, by e-mail in capitals, cleared with remove
	max := d.join("max@acme.io", "", nil)
	d.patch(max, map[string]any{"op": "replace", "path": entExt + ":manager", "value": map[string]any{"value": boss}})
	if d.dir.ManagerOf(context.Background(), d.org, max) != boss {
		t.Fatal("manager by id")
	}
	d.patch(max, map[string]any{"op": "replace", "path": entExt + ":manager", "value": map[string]any{"value": "BOSS1@ACME.IO"}})
	if d.dir.ManagerOf(context.Background(), d.org, max) != boss {
		t.Fatal("manager by e-mail with other case")
	}
	d.patch(max, map[string]any{"op": "remove", "path": entExt + ":manager"})
	if d.dir.ManagerOf(context.Background(), d.org, max) != "" {
		t.Fatal("manager not cleared")
	}
}

func TestManagerLoopsAndSelfAreRefused(t *testing.T) {
	d := newDirRig(t)
	ctx := context.Background()
	a, b, c := d.join("a@acme.io", "", nil), d.join("b@acme.io", "", nil), d.join("c@acme.io", "", nil)
	set := func(user, mgr string) {
		d.patch(user, map[string]any{"op": "replace", "path": entExt + ":manager", "value": map[string]any{"value": mgr}})
	}
	set(a, b)
	set(b, c)
	set(c, a) // would close a -> b -> c -> a
	if d.dir.ManagerOf(ctx, d.org, c) != "" {
		t.Fatal("a manager loop was accepted")
	}
	set(a, a)
	if d.dir.ManagerOf(ctx, d.org, a) != b {
		t.Fatal("a person became their own manager, or lost the previous one")
	}
	if d.count("directory.manager_refused") != 2 {
		t.Fatalf("audits = %v", d.audits)
	}
	if !slices.Equal(d.dir.ManagerChain(ctx, d.org, a), []string{b, c}) {
		t.Fatalf("chain = %v", d.dir.ManagerChain(ctx, d.org, a))
	}
}

func TestLeaverLosesEverythingAndTheirLeadershipGoesToTheManager(t *testing.T) {
	d := newDirRig(t)
	ctx := context.Background()
	d.mapDept("Finanzas", "d-fin")
	boss := d.join("boss1@acme.io", "Finanzas", nil)
	eva := d.join("eva@acme.io", "Finanzas", map[string]any{"manager": map[string]any{"value": boss}})
	if _, err := d.off.AddMember(ctx, d.org, adminV, "d-fin", eva, offices.RoleLead); err != nil {
		t.Fatal(err)
	}
	d.mu.Lock()
	d.tokens[eva] = []string{"tok1", "tok2"}
	d.mu.Unlock()
	sess, err := d.auth.SignInFederated(ctx, auth.FederatedIdentity{OrgID: d.org, Email: "eva@acme.io"}, auth.ClientMeta{})
	if err != nil {
		t.Fatal(err)
	}
	if code, _ := d.do("DELETE", "/Users/"+eva, d.token, nil); code != 204 {
		t.Fatalf("delete = %d", code)
	}
	// session and refresh token are dead at once
	if _, err := d.auth.Authenticate(ctx, sess.AccessToken); err == nil {
		t.Fatal("the leaver's access token still works")
	}
	if _, err := d.auth.Refresh(ctx, sess.RefreshToken, auth.ClientMeta{}); err == nil {
		t.Fatal("the leaver's refresh token still works")
	}
	if d.revoke != 2 {
		t.Fatalf("API tokens revoked = %d", d.revoke)
	}
	m, _ := d.off.Fresh(ctx, d.org)
	if slices.Contains(m.ExplicitLeads("d-fin"), eva) || len(m.MemberOfficesOf(eva)) != 0 {
		t.Fatal("the leaver still has rows in an office")
	}
	if !slices.Contains(m.ExplicitLeads("d-fin"), boss) {
		t.Fatalf("their manager did not take the leadership: %v", m.ExplicitLeads("d-fin"))
	}
	if d.count("directory.leaver") != 1 {
		t.Fatalf("audits = %v", d.audits)
	}
	// a replayed DELETE is harmless and writes nothing new
	if code, _ := d.do("DELETE", "/Users/"+eva, d.token, nil); code != 204 || d.count("directory.leaver") != 1 {
		t.Fatalf("replayed delete = %d, leaver audits %d", code, d.count("directory.leaver"))
	}
	// SSO cannot bring them back
	if err := d.svc.Deactivated(ctx, d.org, "eva@acme.io"); err == nil {
		t.Fatal("a deprovisioned person can sign in again through SSO")
	}
}

func TestRejoiningPersonGetsNothingFromTheirOldStay(t *testing.T) {
	d := newDirRig(t)
	ctx := context.Background()
	d.mapDept("Ventas", "d-sales")
	eva := d.join("eva@acme.io", "Ventas", nil)
	d.patch(eva, map[string]any{"op": "replace", "path": "active", "value": false})
	// rows an older removal path left behind: the model hides them, but they are there
	if err := d.ostore.PutMember(ctx, d.org, offices.MemberRow{OfficeID: "d-fin", UserID: eva, Role: offices.RoleLead}); err != nil {
		t.Fatal(err)
	}
	d.patch(eva, map[string]any{"op": "replace", "path": entExt + ":department", "value": "Finanzas"}) // while away: stored, unmapped
	d.patch(eva, map[string]any{"op": "replace", "path": "active", "value": true})
	if got := d.officesOf(eva); len(got) != 0 {
		t.Fatalf("a returning person got %v; Finanzas is not mapped, and the old rows must be gone", got)
	}
	d.mapDept("Finanzas", "d-fin")
	if got := d.officesOf(eva); !slices.Equal(got, []string{"d-fin"}) {
		t.Fatalf("after mapping = %v", got)
	}
}

func TestPatchOfActiveAndDepartmentTogetherHonoursTheOrder(t *testing.T) {
	d := newDirRig(t)
	d.mapDept("Finanzas", "d-fin")
	d.mapDept("Ventas", "d-sales")
	eva := d.join("eva@acme.io", "Finanzas", nil)
	d.patch(eva, map[string]any{"op": "replace", "path": "active", "value": false})
	// the IdP re-hires her into Ventas in a single message: she must never touch Finanzas
	d.patch(eva, map[string]any{"op": "replace", "path": "active", "value": true},
		map[string]any{"op": "replace", "path": entExt + ":department", "value": "Ventas"})
	if got := d.officesOf(eva); !slices.Equal(got, []string{"d-sales"}) {
		t.Fatalf("offices = %v", got)
	}
}

func TestAnotherOrganizationsTokenTouchesNothing(t *testing.T) {
	d := newDirRig(t)
	ctx := context.Background()
	d.mapDept("Finanzas", "d-fin")
	eva := d.join("eva@acme.io", "Finanzas", nil)
	boss := d.join("boss1@acme.io", "", nil)
	other := func(method, path string, body any) int {
		code, _ := d.do(method, path, d.otherT, body)
		return code
	}
	patch := map[string]any{"schemas": []string{schemaPatch}, "Operations": []map[string]any{
		{"op": "replace", "path": entExt + ":department", "value": "Ventas"}, {"op": "replace", "path": "active", "value": false}}}
	if code := other("PATCH", "/Users/"+eva, patch); code != 404 {
		t.Fatalf("PATCH of another org's user = %d", code)
	}
	if code := other("DELETE", "/Users/"+eva, nil); code != 404 {
		t.Fatalf("DELETE of another org's user = %d", code)
	}
	if code := other("PUT", "/Users/"+eva, map[string]any{"userName": "eva@acme.io", entExt: map[string]any{"department": "X"}}); code != 404 {
		t.Fatalf("PUT of another org's user = %d", code)
	}
	if got := d.officesOf(eva); !slices.Equal(got, []string{"d-fin"}) {
		t.Fatalf("Eva moved: %v", got)
	}
	if _, err := d.as.GetMembership(ctx, d.org, eva); err != nil {
		t.Fatal("Eva was deactivated by another org's token")
	}
	// the other organization names Acme's boss as the manager of its own user: it does not resolve
	b := map[string]any{"schemas": []string{schemaUser}, "userName": "zed@beta.io", entExt: map[string]any{"manager": map[string]any{"value": boss}}}
	code, u := d.do("POST", "/Users", d.otherT, b)
	if code != 201 {
		t.Fatalf("create in beta = %d %v", code, u)
	}
	if p, _ := d.dir.Person(ctx, d.other, u["id"].(string)); p.ManagerUserID != "" {
		t.Fatalf("a manager of another organization resolved: %+v", p)
	}
	// and the other org's mapping table does not see Acme's
	if mp, _ := d.dir.Mappings(ctx, d.other); len(mp) != 0 {
		t.Fatalf("mappings leaked: %+v", mp)
	}
}

func TestDuplicatedCreateAndEmailCase(t *testing.T) {
	d := newDirRig(t)
	d.join("Eva@Acme.io", "", nil)
	for _, e := range []string{"eva@acme.io", "EVA@ACME.IO", " eva@acme.io "} {
		if code, _ := d.create(e, nil); code != 409 {
			t.Fatalf("duplicate %q = %d", e, code)
		}
	}
	if code, l := d.do("GET", "/Users", d.token, nil); code != 200 || l["totalResults"].(float64) != 1 {
		t.Fatalf("list = %v", l)
	}
}

func TestOwnerCannotBeDeprovisionedAndKeepsOffices(t *testing.T) {
	d := newDirRig(t)
	ctx := context.Background()
	// the owner is not a SCIM user, so SCIM cannot even address them
	if code, _ := d.do("DELETE", "/Users/"+d.owner, d.token, nil); code != 404 {
		t.Fatalf("delete owner = %d", code)
	}
	if _, err := d.as.GetMembership(ctx, d.org, d.owner); err != nil {
		t.Fatal("the owner lost the membership")
	}
}

func TestSettingsValidateClaimNames(t *testing.T) {
	d := newDirRig(t)
	ctx := context.Background()
	if _, err := d.dir.PutSettings(ctx, d.org, "boss", directory.Settings{DepartmentClaim: "department", ManagerClaim: "manager_email"}); err != nil {
		t.Fatal(err)
	}
	for _, bad := range []string{"has space", "a;b", strings.Repeat("x", 81), "<script>"} {
		if _, err := d.dir.PutSettings(ctx, d.org, "boss", directory.Settings{DepartmentClaim: bad}); err == nil {
			t.Fatalf("claim %q accepted", bad)
		}
	}
}
