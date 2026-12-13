package branch

import (
	"context"
	"errors"
	"fmt"
	"strings"
	"sync"
	"testing"
	"time"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/legalhold"
	"aiworkforce/backend/internal/offices"
	"aiworkforce/backend/internal/orgchart"
)

const org = "o1"

type fakeAgents struct {
	mu    sync.Mutex
	list  []domain.Agent
	dept  map[string]string // agent -> department id
	level []string          // log of SetLevel calls: agent=level
}

func (f *fakeAgents) ListAgents(context.Context, string) ([]domain.Agent, error) {
	f.mu.Lock()
	defer f.mu.Unlock()
	return append([]domain.Agent{}, f.list...), nil
}

func (f *fakeAgents) SetLevel(_ context.Context, _, id, level, _ string) error {
	f.mu.Lock()
	defer f.mu.Unlock()
	for i := range f.list {
		if f.list[i].ID == id {
			f.list[i].Autonomy = level
		}
	}
	f.level = append(f.level, id+"="+level)
	return nil
}

type fakeLimits struct {
	mu sync.Mutex
	m  map[string]float64
}

func (f *fakeLimits) DepartmentLimits(context.Context, string) (map[string]float64, error) {
	f.mu.Lock()
	defer f.mu.Unlock()
	out := map[string]float64{}
	for k, v := range f.m {
		out[k] = v
	}
	return out, nil
}

func (f *fakeLimits) SetDepartmentLimit(_ context.Context, _, d string, usd float64, _ string) error {
	f.mu.Lock()
	defer f.mu.Unlock()
	if usd <= 0 {
		delete(f.m, d)
	} else {
		f.m[d] = usd
	}
	return nil
}

type fakeWork struct{ by map[string]int }

func (f fakeWork) PendingApprovals(context.Context, string) (map[string]int, error) { return f.by, nil }

type env struct {
	t      *testing.T
	ctx    context.Context
	chart  *orgchart.Service
	off    *offices.Service
	svc    *Service
	agents *fakeAgents
	limits *fakeLimits
	work   fakeWork
	place  map[string]string
	rules  map[string]string
	audits []string
	holds  *legalhold.Service
	id     map[string]string // name -> department id
	now    time.Time
	mu     sync.Mutex
}

var (
	owner = Actor{UserID: "u-owner", Admin: true}
	ana   = Actor{UserID: "u-ana"}   // leads Finanzas
	luis  = Actor{UserID: "u-luis"}  // leads Proveedores nacionales
	marta = Actor{UserID: "u-marta"} // leads Tesorería
	pablo = Actor{UserID: "u-pablo"} // leads Ventas
)

type chartAgents struct{ f *fakeAgents }

func (c chartAgents) ListAgents(ctx context.Context, _ string) ([]domain.Agent, error) {
	return c.f.ListAgents(ctx, "")
}

// newEnv builds Finanzas > Cuentas por pagar > Proveedores nacionales, Finanzas > Tesorería, and Ventas, with a real
// org chart (memory store) feeding a real offices model, so every move really changes what the model sees.
func newEnv(t *testing.T) *env {
	t.Helper()
	e := &env{t: t, id: map[string]string{}, place: map[string]string{}, rules: map[string]string{}, work: fakeWork{by: map[string]int{}},
		limits: &fakeLimits{m: map[string]float64{}}, now: time.Date(2026, 12, 9, 10, 0, 0, 0, time.UTC)}
	e.ctx = application.WithOrg(context.Background(), org)
	e.agents = &fakeAgents{dept: map[string]string{}}
	e.chart = &orgchart.Service{Store: orgchart.NewMemoryStore(), Agents: chartAgents{e.agents}, DefaultOrg: org,
		People: func(context.Context, string) ([]orgchart.Person, error) {
			return []orgchart.Person{{UserID: "u-owner", Name: "Dueña", Role: "owner"}}, nil
		},
		Now: func() time.Time { e.mu.Lock(); defer e.mu.Unlock(); return e.now },
		Audit: func(_ context.Context, a domain.AuditLog) {
			e.mu.Lock()
			e.audits = append(e.audits, a.Action)
			e.mu.Unlock()
		}}
	e.off = offices.New(offices.Config{Store: offices.NewMemStore(), TTL: 1,
		Departments: func(ctx context.Context, _ string) ([]offices.Dept, error) {
			ds, err := e.chart.Departments(ctx)
			out := make([]offices.Dept, 0, len(ds))
			for _, d := range ds {
				out = append(out, offices.Dept{ID: d.ID, Name: d.Name, ParentID: d.ParentID})
			}
			return out, err
		},
		Placements: func(context.Context, string) (map[string]string, error) {
			e.mu.Lock()
			defer e.mu.Unlock()
			out := map[string]string{}
			for k, v := range e.place {
				out[k] = v
			}
			return out, nil
		},
		AgentDepts: func(context.Context, string) (map[string]string, error) {
			e.agents.mu.Lock()
			defer e.agents.mu.Unlock()
			out := map[string]string{}
			for k, v := range e.agents.dept {
				out[k] = v
			}
			return out, nil
		},
		People: func(context.Context, string) ([]offices.Person, error) {
			return []offices.Person{{UserID: "u-owner", Name: "Dueña", Admin: true}, {UserID: "u-ana", Name: "Ana"}, {UserID: "u-luis", Name: "Luis"},
				{UserID: "u-marta", Name: "Marta"}, {UserID: "u-pablo", Name: "Pablo"}}, nil
		},
		Agents: func(context.Context, string) ([]offices.AgentRef, error) {
			e.agents.mu.Lock()
			defer e.agents.mu.Unlock()
			out := []offices.AgentRef{}
			for _, a := range e.agents.list {
				out = append(out, offices.AgentRef{ID: a.ID, Name: a.Name})
			}
			return out, nil
		}})
	e.holds = &legalhold.Service{Store: legalhold.NewMemoryStore()}
	e.svc = New(Config{Offices: e.off, Chart: e.chart, Store: NewMemStore(), Limits: e.limits, Agents: e.agents, Work: e.work, Holds: e.holds, OrgID: org,
		Rules:      func(_ context.Context, _, office string) string { return e.rules[office] },
		Placements: func(context.Context, string) (map[string]int, error) { return e.placements(), nil },
		Now:        func() time.Time { e.mu.Lock(); defer e.mu.Unlock(); return e.now },
		Audit: func(_ context.Context, _, _, action, _ string, _ map[string]any) {
			e.mu.Lock()
			e.audits = append(e.audits, action)
			e.mu.Unlock()
		}})
	adm := offices.Viewer{UserID: "u-owner", Admin: true}
	e.mk("Finanzas", "")
	e.mk("Cuentas por pagar", "Finanzas")
	e.mk("Proveedores nacionales", "Cuentas por pagar")
	e.mk("Tesorería", "Finanzas")
	e.mk("Ventas", "")
	for dept, lead := range map[string]string{"Finanzas": "u-ana", "Proveedores nacionales": "u-luis", "Tesorería": "u-marta", "Ventas": "u-pablo"} {
		if _, err := e.off.AddMember(e.ctx, org, adm, e.id[dept], lead, offices.RoleLead); err != nil {
			t.Fatal(err)
		}
	}
	return e
}

func (e *env) placements() map[string]int {
	e.mu.Lock()
	defer e.mu.Unlock()
	out := map[string]int{}
	for _, d := range e.place {
		out[d]++
	}
	return out
}

func (e *env) mk(name, parent string) string {
	e.t.Helper()
	d, err := e.chart.CreateDepartment(e.ctx, orgchart.DepartmentInput{Name: name, ParentID: e.id[parent]})
	if err != nil {
		e.t.Fatalf("create %s: %v", name, err)
	}
	e.id[name] = d.ID
	if _, err := e.off.Enable(e.ctx, org, offices.Viewer{UserID: "u-owner", Admin: true}, d.ID, offices.Open); err != nil {
		e.t.Fatalf("enable %s: %v", name, err)
	}
	return d.ID
}

func (e *env) agent(id, dept, level string) {
	e.agents.mu.Lock()
	defer e.agents.mu.Unlock()
	e.agents.list = append(e.agents.list, domain.Agent{ID: id, Name: id, Autonomy: level})
	e.agents.dept[id] = e.id[dept]
}

func (e *env) model() *offices.Model {
	m, err := e.off.Fresh(e.ctx, org)
	if err != nil {
		e.t.Fatal(err)
	}
	return m
}

func (e *env) parentOf(name string) string {
	return e.model().DepartmentParent(e.id[name])
}

func code(err error) string { return CodeOf(err) }

// ---- tests ----

func TestPreviewMoveSaysWhatChanges(t *testing.T) {
	e := newEnv(t)
	e.agent("a-cxp", "Cuentas por pagar", "autonomous")
	e.agent("a-prov", "Proveedores nacionales", "rules")
	e.limits.m[e.id["Finanzas"]] = 1000
	e.rules[e.id["Finanzas"]] = "Todo gasto de más de 500 se aprueba."
	e.work.by[e.id["Proveedores nacionales"]] = 3
	if _, err := e.svc.SetCeiling(e.ctx, owner, e.id["Ventas"], "approve_each", false); err != nil {
		t.Fatal(err)
	}
	p, err := e.svc.PreviewMove(e.ctx, owner, e.id["Cuentas por pagar"], e.id["Ventas"])
	if err != nil {
		t.Fatal(err)
	}
	if p.Token == "" || p.FromPath != "Finanzas › Cuentas por pagar" || p.ToPath != "Ventas › Cuentas por pagar" {
		t.Fatalf("paths/token = %+v", p)
	}
	if p.Departments != 2 || p.Agents != 2 || p.PendingApprovals != 3 {
		t.Fatalf("counts = %+v", p)
	}
	if p.Depth.Before != 2 || p.Depth.After != 2 || p.Depth.Max != offices.MaxTreeDepth {
		t.Fatalf("depth = %+v", p.Depth)
	}
	// it leaves Finanzas (limit 1000, rules) and goes under Ventas, which caps autonomy
	if p.Budget.Direction != Looser || p.Budget.AboveBeforeUSD != 1000 || p.Budget.AboveAfterUSD != 0 {
		t.Fatalf("budget = %+v", p.Budget)
	}
	if p.Autonomy.Direction != Stricter || p.Autonomy.After != "approve_each" || p.Autonomy.LoweredTotal != 2 {
		t.Fatalf("autonomy = %+v", p.Autonomy)
	}
	if len(p.Rules) != 1 || p.Rules[0].Change != "removed" || p.Rules[0].Office.ID != e.id["Finanzas"] {
		t.Fatalf("rules = %+v", p.Rules)
	}
	// Ana leads Finanzas and stops leading it; Pablo leads Ventas and starts
	if len(p.Leaders.Lose) != 1 || p.Leaders.Lose[0].ID != "u-ana" || len(p.Leaders.Gain) != 1 || p.Leaders.Gain[0].ID != "u-pablo" {
		t.Fatalf("leaders = %+v", p.Leaders)
	}
	// previewing changed nothing
	if e.parentOf("Cuentas por pagar") != e.id["Finanzas"] {
		t.Fatal("the preview moved the branch")
	}
}

func TestMoveNeedsTheConfirmationOfThePreview(t *testing.T) {
	e := newEnv(t)
	e.agent("a-prov", "Proveedores nacionales", "autonomous")
	cxp, ven := e.id["Cuentas por pagar"], e.id["Ventas"]
	if _, err := e.svc.Move(e.ctx, owner, cxp, ven, ""); code(err) != "confirmation_required" {
		t.Fatalf("without a token: %v", err)
	}
	p, err := e.svc.PreviewMove(e.ctx, owner, cxp, ven)
	if err != nil {
		t.Fatal(err)
	}
	// the tree changes while the person reads the preview: a ceiling of Ventas lowers what the move does
	if _, err := e.svc.SetCeiling(e.ctx, owner, ven, "suggest", false); err != nil {
		t.Fatal(err)
	}
	_, err = e.svc.Move(e.ctx, owner, cxp, ven, p.Token)
	var tc *TreeChangedError
	if !errors.As(err, &tc) || !errors.Is(err, domain.ErrConflict) {
		t.Fatalf("a stale preview must be rejected as a conflict: %v", err)
	}
	if tc.Preview.Token == p.Token || e.parentOf("Cuentas por pagar") != e.id["Finanzas"] {
		t.Fatal("the stale confirmation moved something")
	}
	// confirming the new preview moves it, puts the agent under the ceiling and audits it
	p2, _ := e.svc.PreviewMove(e.ctx, owner, cxp, ven)
	got, err := e.svc.Move(e.ctx, owner, cxp, ven, p2.Token)
	if err != nil || got.ToPath != "Ventas › Cuentas por pagar" {
		t.Fatalf("move = %+v %v", got, err)
	}
	if e.parentOf("Cuentas por pagar") != ven || e.parentOf("Proveedores nacionales") != cxp {
		t.Fatal("the branch must travel with its root")
	}
	if len(e.agents.level) != 1 || e.agents.level[0] != "a-prov=suggest" {
		t.Fatalf("levels = %v", e.agents.level)
	}
	if !contains(e.audits, "branch.moved") || !contains(e.audits, "department.moved") {
		t.Fatalf("audits = %v", e.audits)
	}
}

func contains(l []string, s string) bool {
	for _, x := range l {
		if x == s {
			return true
		}
	}
	return false
}

func TestMoveCannotMakeACycle(t *testing.T) {
	e := newEnv(t)
	fin, prov, cxp := e.id["Finanzas"], e.id["Proveedores nacionales"], e.id["Cuentas por pagar"]
	for _, c := range [][2]string{{fin, prov}, {fin, cxp}, {fin, fin}, {cxp, prov}} {
		if _, err := e.svc.PreviewMove(e.ctx, owner, c[0], c[1]); !errors.Is(err, domain.ErrInvalid) {
			t.Fatalf("preview %s under %s: %v", c[0], c[1], err)
		}
		if _, err := e.svc.Move(e.ctx, owner, c[0], c[1], "x"); !errors.Is(err, domain.ErrInvalid) {
			t.Fatalf("move %s under %s: %v", c[0], c[1], err)
		}
	}
	if e.parentOf("Finanzas") != "" || e.parentOf("Cuentas por pagar") != fin {
		t.Fatal("a refused move changed the tree")
	}
}

func TestLeaderOfASubBranchCannotReorganizeUp(t *testing.T) {
	e := newEnv(t)
	fin, cxp, prov, tes, ven := e.id["Finanzas"], e.id["Cuentas por pagar"], e.id["Proveedores nacionales"], e.id["Tesorería"], e.id["Ventas"]
	// Luis leads Proveedores nacionales: not its parent, not its sibling, not another branch
	for _, tc := range []struct{ id, to string }{{cxp, ven}, {fin, ven}, {tes, prov}, {prov, ven}, {prov, ""}, {prov, tes}} {
		if _, err := e.svc.PreviewMove(e.ctx, luis, tc.id, tc.to); err == nil {
			t.Fatalf("Luis previewed moving %s under %q", tc.id, tc.to)
		}
	}
	if _, err := e.svc.PreviewArchive(e.ctx, luis, prov); !errors.Is(err, domain.ErrForbidden) {
		t.Fatalf("a leader closes his own department: %v", err)
	}
	for _, id := range []string{cxp, fin, tes} {
		if _, err := e.svc.SetCeiling(e.ctx, luis, id, "suggest", false); err == nil {
			t.Fatalf("Luis set a ceiling on %s", id)
		}
		if _, err := e.svc.SetSplit(e.ctx, luis, id, nil, false); err == nil {
			t.Fatalf("Luis split the budget of %s", id)
		}
	}
	// Ana leads Finanzas: she reorganizes inside her branch but not out of it, and does not touch Ventas
	if _, err := e.svc.PreviewMove(e.ctx, ana, prov, tes); err != nil {
		t.Fatalf("Ana moves inside her branch: %v", err)
	}
	if _, err := e.svc.PreviewMove(e.ctx, ana, cxp, ven); err == nil {
		t.Fatal("Ana moved a branch into Ventas, which she does not lead")
	}
	if _, err := e.svc.PreviewMove(e.ctx, ana, fin, ""); err == nil {
		t.Fatal("Ana moved her own department")
	}
	// and the leader of a department closes a sub-department of hers but not her own or a sibling's
	if _, err := e.svc.PreviewArchive(e.ctx, ana, tes); err != nil {
		t.Fatalf("Ana closes Tesorería: %v", err)
	}
	if _, err := e.svc.PreviewArchive(e.ctx, ana, fin); err == nil {
		t.Fatal("Ana closed her own department")
	}
	if _, err := e.svc.PreviewArchive(e.ctx, ana, ven); err == nil {
		t.Fatal("Ana closed Ventas")
	}
}

func TestBudgetOfAMovedBranchMustFitWhereItGoes(t *testing.T) {
	e := newEnv(t)
	cxp, tes, ven := e.id["Cuentas por pagar"], e.id["Tesorería"], e.id["Ventas"]
	e.limits.m[ven] = 500
	e.limits.m[cxp] = 800
	p, err := e.svc.PreviewMove(e.ctx, owner, cxp, ven)
	if err != nil {
		t.Fatal(err)
	}
	if len(p.Blockers) != 1 || p.Blockers[0].Code != "budget_over_allocated" || p.Blockers[0].Department.ID != ven {
		t.Fatalf("blockers = %+v", p.Blockers)
	}
	if _, err := e.svc.Move(e.ctx, owner, cxp, ven, p.Token); code(err) != "blocked" {
		t.Fatalf("a move that breaks the allocation must be blocked: %v", err)
	}
	// where it fits it goes
	e.limits.m[tes] = 900
	if p, err = e.svc.PreviewMove(e.ctx, owner, cxp, tes); err != nil || len(p.Blockers) != 0 {
		t.Fatalf("fits: %+v %v", p.Blockers, err)
	}
}

func TestMoveRefusesDeepAndRepeatedNames(t *testing.T) {
	e := newEnv(t)
	// a sibling with the same name at the destination
	e.mk("Proveedores nacionales ", "Ventas")
	_ = e.id
	p, err := e.svc.PreviewMove(e.ctx, owner, e.id["Proveedores nacionales"], e.id["Ventas"])
	if err == nil && len(p.Blockers) == 0 {
		t.Fatal("a name taken by a sibling must be reported")
	}
}

func TestFiftyLevelTreeIsRefusedCleanlyAndTheHelpersHold(t *testing.T) {
	e := newEnv(t)
	parent := ""
	var depth int
	for i := 1; i <= 50; i++ {
		d, err := e.chart.CreateDepartment(e.ctx, orgchart.DepartmentInput{Name: fmt.Sprintf("Nivel %d", i), ParentID: parent})
		if err != nil {
			if !errors.Is(err, domain.ErrInvalid) {
				t.Fatalf("level %d: %v", i, err)
			}
			depth = i - 1
			break
		}
		parent = d.ID
	}
	if depth != orgchart.MaxDepth {
		t.Fatalf("the chart accepted %d levels, want %d", depth, orgchart.MaxDepth)
	}
	// the pure helpers are bounded and correct on a very deep chain (data that came from elsewhere)
	tr := Tree{}
	prev := ""
	for i := 0; i < 50; i++ {
		id := fmt.Sprintf("n%d", i)
		tr[id] = prev
		prev = id
	}
	if len(tr.Chain("n49")) != 50 || tr.Height("n0") != 50 || len(tr.Branch("n0")) != 50 {
		t.Fatalf("chain=%d height=%d branch=%d", len(tr.Chain("n49")), tr.Height("n0"), len(tr.Branch("n0")))
	}
	if c := tr.EffectiveCeiling(map[string]string{"n0": "rules", "n30": "suggest"}, "n49"); c != "suggest" {
		t.Fatalf("ceiling = %q", c)
	}
	// a loop in the data ends the walk instead of hanging
	loop := Tree{"a": "b", "b": "a"}
	if len(loop.Chain("a")) != 2 || len(loop.Branch("a")) != 2 {
		t.Fatalf("loop: %v %v", loop.Chain("a"), loop.Branch("a"))
	}
}

func TestArchiveAndRestoreABranch(t *testing.T) {
	e := newEnv(t)
	fin, cxp, prov := e.id["Finanzas"], e.id["Cuentas por pagar"], e.id["Proveedores nacionales"]
	e.agent("a-prov", "Proveedores nacionales", "rules")
	// with an agent inside it cannot be closed
	p, err := e.svc.PreviewArchive(e.ctx, owner, cxp)
	if err != nil || len(p.Blockers) == 0 || p.Blockers[0].Code != "has_agents" || len(p.Departments) != 2 {
		t.Fatalf("preview = %+v %v", p, err)
	}
	if _, err := e.svc.Archive(e.ctx, owner, cxp, p.Token); code(err) != "blocked" {
		t.Fatalf("blocked: %v", err)
	}
	e.agents.mu.Lock()
	delete(e.agents.dept, "a-prov")
	e.agents.list = nil
	e.agents.mu.Unlock()
	// placed people block it too
	e.place["u-x"] = prov
	if p, _ = e.svc.PreviewArchive(e.ctx, owner, cxp); len(p.Blockers) == 0 || p.Blockers[0].Code != "has_people" {
		t.Fatalf("people: %+v", p.Blockers)
	}
	delete(e.place, "u-x")
	// a legal hold anywhere on the branch (or above it) keeps it
	h, err := e.holds.Open(e.ctx, org, "u-owner", legalhold.OpenInput{Scope: legalhold.ScopeDepartment, Target: prov, Reason: "litigio"})
	if err != nil {
		t.Fatal(err)
	}
	if p, _ = e.svc.PreviewArchive(e.ctx, owner, cxp); len(p.Blockers) != 1 || p.Blockers[0].Code != "legal_hold" {
		t.Fatalf("hold: %+v", p.Blockers)
	}
	if err := e.holds.CloseHold(e.ctx, org, h.ID, "u-owner", ""); err != nil {
		t.Fatal(err)
	}
	p, _ = e.svc.PreviewArchive(e.ctx, owner, cxp)
	if len(p.Blockers) != 0 {
		t.Fatalf("blockers = %+v", p.Blockers)
	}
	if _, err := e.svc.Archive(e.ctx, owner, cxp, ""); code(err) != "confirmation_required" {
		t.Fatalf("no token: %v", err)
	}
	if _, err := e.svc.Archive(e.ctx, owner, cxp, p.Token); err != nil {
		t.Fatal(err)
	}
	// nothing was deleted: the rows are there, closed; the live tree no longer shows them
	m := e.model()
	if _, ok := m.Office(cxp); ok {
		t.Fatal("a closed department is still an office")
	}
	if _, ok := m.Office(prov); ok {
		t.Fatal("a closed department's child is still an office")
	}
	closed, err := e.chart.Archived(e.ctx)
	if err != nil || len(closed) != 2 {
		t.Fatalf("closed = %v %v", closed, err)
	}
	list, _ := e.svc.Closed(e.ctx, owner)
	if len(list) != 1 || list[0].ID != cxp || list[0].Departments != 2 || !list[0].CanRestore {
		t.Fatalf("closed list = %+v", list)
	}
	// the name is free again among the live siblings
	e.mk("Cuentas por pagar", "Finanzas")
	if _, err := e.svc.Restore(e.ctx, owner, cxp, false, ""); !errors.Is(err, domain.ErrConflict) {
		t.Fatalf("a name taken by a new sibling must refuse the restore: %v", err)
	}
	if err := e.chart.DeleteDepartment(e.ctx, e.id["Cuentas por pagar"]); err != nil {
		t.Fatal(err)
	}
	ids, err := e.svc.Restore(e.ctx, owner, cxp, false, "")
	if err != nil || len(ids) != 2 {
		t.Fatalf("restore = %v %v", ids, err)
	}
	if m := e.model(); m.DepartmentParent(cxp) != fin || m.DepartmentParent(prov) != cxp {
		t.Fatal("the branch came back in another place")
	}
	if !contains(e.audits, "branch.archived") || !contains(e.audits, "branch.restored") {
		t.Fatalf("audits = %v", e.audits)
	}
}

func TestRestoreUnderAClosedParentAndExpiry(t *testing.T) {
	e := newEnv(t)
	fin, cxp, prov, ven := e.id["Finanzas"], e.id["Cuentas por pagar"], e.id["Proveedores nacionales"], e.id["Ventas"]
	// close the leaf, then its parent's whole branch (Finanzas), so the leaf's parent is closed
	p, _ := e.svc.PreviewArchive(e.ctx, owner, prov)
	if _, err := e.svc.Archive(e.ctx, owner, prov, p.Token); err != nil {
		t.Fatal(err)
	}
	// moving a closed branch is not possible: it is not in the tree
	if _, err := e.svc.PreviewMove(e.ctx, owner, prov, ven); !errors.Is(err, domain.ErrNotFound) {
		t.Fatalf("moving a closed branch: %v", err)
	}
	for _, d := range []string{"Tesorería", "Cuentas por pagar"} {
		pp, _ := e.svc.PreviewArchive(e.ctx, owner, e.id[d])
		if _, err := e.svc.Archive(e.ctx, owner, e.id[d], pp.Token); err != nil {
			t.Fatal(err)
		}
	}
	p, _ = e.svc.PreviewArchive(e.ctx, owner, fin)
	if _, err := e.svc.Archive(e.ctx, owner, fin, p.Token); err != nil {
		t.Fatal(err)
	}
	// the leaf cannot return under a closed parent...
	if _, err := e.svc.Restore(e.ctx, owner, prov, false, ""); !errors.Is(err, domain.ErrConflict) {
		t.Fatalf("restore under a closed parent: %v", err)
	}
	// ...nor into one that does not exist, nor into a closed one chosen by hand
	if _, err := e.svc.Restore(e.ctx, owner, prov, true, "ghost"); err == nil {
		t.Fatal("restored under a department that does not exist")
	}
	if _, err := e.svc.Restore(e.ctx, owner, prov, true, cxp); !errors.Is(err, domain.ErrConflict) {
		t.Fatalf("restore under a closed department: %v", err)
	}
	// a leader cannot restore it to the top level or under what they do not manage
	if _, err := e.svc.Restore(e.ctx, pablo, prov, true, ""); !errors.Is(err, domain.ErrForbidden) {
		t.Fatalf("a leader restoring to the top: %v", err)
	}
	if _, err := e.svc.Restore(e.ctx, luis, prov, true, ven); !errors.Is(err, domain.ErrForbidden) {
		t.Fatalf("a leader restoring under another branch: %v", err)
	}
	if _, err := e.svc.Restore(e.ctx, pablo, prov, true, ven); err != nil {
		t.Fatalf("Pablo restores it under Ventas: %v", err)
	}
	if e.parentOf("Proveedores nacionales") != ven {
		t.Fatal("not under Ventas")
	}
	// the recovery period ends
	e.mu.Lock()
	e.now = e.now.Add(orgchart.RecoveryPeriod + time.Hour)
	e.mu.Unlock()
	list, _ := e.svc.Closed(e.ctx, owner)
	if len(list) != 3 {
		t.Fatalf("closed = %+v", list)
	}
	for _, c := range list {
		if c.CanRestore {
			t.Fatalf("after the period nothing can be restored: %+v", c)
		}
	}
	if _, err := e.svc.Restore(e.ctx, owner, fin, false, ""); !errors.Is(err, domain.ErrConflict) {
		t.Fatalf("after the period: %v", err)
	}
	// a non-root of a batch is restored through its root
	if _, err := e.svc.Restore(e.ctx, owner, cxp, true, ven); !errors.Is(err, domain.ErrConflict) && !errors.Is(err, domain.ErrNotFound) {
		t.Fatalf("cxp: %v", err)
	}
}

func TestCeilingsTheStrictestOfThePathWins(t *testing.T) {
	e := newEnv(t)
	fin, cxp, prov := e.id["Finanzas"], e.id["Cuentas por pagar"], e.id["Proveedores nacionales"]
	e.agent("a-prov", "Proveedores nacionales", "autonomous")
	e.agent("a-ven", "Ventas", "autonomous")
	if _, err := e.svc.SetCeiling(e.ctx, owner, fin, "rules", false); err != nil {
		t.Fatal(err)
	}
	if c, _ := e.svc.CeilingFor(e.ctx, org, "a-prov"); c != "rules" {
		t.Fatalf("inherited ceiling = %q", c)
	}
	// the agent was above it: it is put down, audited, and the one of Ventas is untouched
	if len(e.agents.level) != 1 || e.agents.level[0] != "a-prov=rules" {
		t.Fatalf("levels = %v", e.agents.level)
	}
	// a child cannot loosen what is above it
	if _, err := e.svc.SetCeiling(e.ctx, owner, prov, "autonomous", false); code(err) != "above_inherited" {
		t.Fatalf("loosening: %v", err)
	}
	// a child may tighten, and the strictest wins
	if _, err := e.svc.SetCeiling(e.ctx, owner, cxp, "approve_each", false); err != nil {
		t.Fatal(err)
	}
	if c, _ := e.svc.CeilingFor(e.ctx, org, "a-prov"); c != "approve_each" {
		t.Fatalf("ceiling = %q", c)
	}
	v, _ := e.svc.Ceiling(e.ctx, owner, prov)
	if v.Own != "" || v.Inherited != "approve_each" || v.Effective != "approve_each" || v.By.ID != cxp {
		t.Fatalf("view = %+v", v)
	}
	// a leader only lowers: Ana (Finanzas) cannot raise or remove, can lower
	if _, err := e.svc.SetCeiling(e.ctx, ana, fin, "autonomous", false); !errors.Is(err, domain.ErrForbidden) {
		t.Fatalf("raise by a leader: %v", err)
	}
	if _, err := e.svc.SetCeiling(e.ctx, ana, fin, "", false); !errors.Is(err, domain.ErrForbidden) {
		t.Fatalf("remove by a leader: %v", err)
	}
	if _, err := e.svc.SetCeiling(e.ctx, ana, fin, "suggest", false); err != nil {
		t.Fatalf("lowering by a leader: %v", err)
	}
	if _, err := e.svc.SetCeiling(e.ctx, ana, e.id["Ventas"], "suggest", false); err == nil {
		t.Fatal("Ana set a ceiling on Ventas")
	}
	if c, _ := e.svc.CeilingFor(e.ctx, org, "a-ven"); c != "" {
		t.Fatalf("Ventas has no ceiling: %q", c)
	}
	// a dry run changes nothing and says who would go down
	before := len(e.agents.level)
	res, err := e.svc.SetCeiling(e.ctx, owner, fin, "suggest", true)
	if err != nil || res.Applied || len(res.Lowered) != 0 {
		t.Fatalf("dry run = %+v %v", res, err)
	}
	if len(e.agents.level) != before {
		t.Fatal("a dry run wrote a level")
	}
	if _, err := e.svc.SetCeiling(e.ctx, owner, fin, "nonsense", false); code(err) != "ceiling_invalid" {
		t.Fatalf("invalid level: %v", err)
	}
}

func TestBudgetSplit(t *testing.T) {
	e := newEnv(t)
	fin, cxp, tes := e.id["Finanzas"], e.id["Cuentas por pagar"], e.id["Tesorería"]
	if _, err := e.svc.SetSplit(e.ctx, owner, fin, []SplitInput{{cxp, 50}}, false); code(err) != "no_limit_to_split" {
		t.Fatalf("no limit: %v", err)
	}
	e.limits.m[fin] = 1000
	// more than 100 % is refused, so is a department that is not a child, a repeated one and nonsense
	if _, err := e.svc.SetSplit(e.ctx, owner, fin, []SplitInput{{cxp, 60}, {tes, 50}}, false); code(err) != "over_100" {
		t.Fatalf("over 100: %v", err)
	}
	for _, bad := range [][]SplitInput{{{e.id["Proveedores nacionales"], 10}}, {{cxp, 10}, {cxp, 10}}, {{cxp, -5}}, {{cxp, 0}}, {{cxp, 101}}} {
		if _, err := e.svc.SetSplit(e.ctx, owner, fin, bad, false); !errors.Is(err, domain.ErrInvalid) {
			t.Fatalf("%v: %v", bad, err)
		}
	}
	if len(e.limits.m) != 1 {
		t.Fatalf("a refused split wrote limits: %v", e.limits.m)
	}
	v, err := e.svc.SetSplit(e.ctx, owner, fin, []SplitInput{{cxp, 60}, {tes, 40}}, false)
	if err != nil || e.limits.m[cxp] != 600 || e.limits.m[tes] != 400 || v.Pct != 100 || v.FreeUSD != 0 {
		t.Fatalf("split = %+v %v limits=%v", v, err, e.limits.m)
	}
	// the console cannot give a child more than its parent allows, nor take the parent below what is allocated
	if err := e.svc.CheckLimit(e.ctx, org, cxp, 700); code(err) != "over_allocated" {
		t.Fatalf("a child over its parent: %v", err)
	}
	if err := e.svc.CheckLimit(e.ctx, org, cxp, 500); err != nil {
		t.Fatalf("lowering a child is fine: %v", err)
	}
	// the parent follows the shares: lowering it to 500 moves the children with it, raising it too
	if err := e.svc.CheckLimit(e.ctx, org, fin, 500); err != nil {
		t.Fatalf("a parent that splits carries its children down: %v", err)
	}
	e.limits.m[fin] = 500
	e.svc.Rebalance(e.ctx, org, fin, "u-owner")
	if e.limits.m[cxp] != 300 || e.limits.m[tes] != 200 {
		t.Fatalf("rebalance = %v", e.limits.m)
	}
	// a grandchild cannot get more than its parent has either (an unlimited middle level counts against the one above)
	prov := e.id["Proveedores nacionales"]
	if err := e.svc.CheckLimit(e.ctx, org, prov, 301); code(err) != "over_allocated" {
		t.Fatalf("grandchild over the limited ancestor: %v", err)
	}
	if err := e.svc.CheckLimit(e.ctx, org, prov, 300); err != nil {
		t.Fatalf("grandchild at the limit: %v", err)
	}
	// without a split, a parent cannot drop below what its children hold
	e2 := newEnv(t)
	e2.limits.m[e2.id["Finanzas"]], e2.limits.m[e2.id["Cuentas por pagar"]], e2.limits.m[e2.id["Tesorería"]] = 1000, 400, 300
	if err := e2.svc.CheckLimit(e2.ctx, org, e2.id["Finanzas"], 600); !errors.Is(err, domain.ErrConflict) {
		t.Fatalf("a parent below its children: %v", err)
	}
	if err := e2.svc.CheckLimit(e2.ctx, org, e2.id["Finanzas"], 700); err != nil {
		t.Fatalf("a parent at what its children add up to: %v", err)
	}
	// removing the limit of a middle department moves its children's weight to the one above
	if err := e2.svc.CheckLimit(e2.ctx, org, e2.id["Finanzas"], 0); err != nil {
		t.Fatalf("removing a limit is fine: %v", err)
	}
	// a leader splits his own department's budget only
	if _, err := e.svc.SetSplit(e.ctx, ana, fin, []SplitInput{{cxp, 20}}, true); err != nil {
		t.Fatalf("Ana splits the budget of her department: %v", err)
	}
	if _, err := e.svc.SetSplit(e.ctx, marta, fin, []SplitInput{{cxp, 20}}, true); err == nil {
		t.Fatal("a sibling's leader split the budget of Finanzas")
	}
}

func TestMovingABranchDropsItsShareAndCloseKeepsCeilings(t *testing.T) {
	e := newEnv(t)
	fin, cxp, tes, ven := e.id["Finanzas"], e.id["Cuentas por pagar"], e.id["Tesorería"], e.id["Ventas"]
	e.limits.m[fin] = 1000
	if _, err := e.svc.SetSplit(e.ctx, owner, fin, []SplitInput{{cxp, 50}, {tes, 50}}, false); err != nil {
		t.Fatal(err)
	}
	p, _ := e.svc.PreviewMove(e.ctx, owner, cxp, ven)
	if !p.Budget.SplitShareLost || p.Budget.SplitShareOfOld != 50 {
		t.Fatalf("the preview must say the share is lost: %+v", p.Budget)
	}
	if _, err := e.svc.Move(e.ctx, owner, cxp, ven, p.Token); err != nil {
		t.Fatal(err)
	}
	v, _ := e.svc.Split(e.ctx, owner, fin)
	if v.Pct != 50 || len(v.Children) != 1 {
		t.Fatalf("split after the move = %+v", v)
	}
	// a ceiling stays with a closed branch and applies again when it is restored
	if _, err := e.svc.SetCeiling(e.ctx, owner, tes, "suggest", false); err != nil {
		t.Fatal(err)
	}
	a, _ := e.svc.PreviewArchive(e.ctx, owner, tes)
	if _, err := e.svc.Archive(e.ctx, owner, tes, a.Token); err != nil {
		t.Fatal(err)
	}
	if _, err := e.svc.Restore(e.ctx, owner, tes, false, ""); err != nil {
		t.Fatal(err)
	}
	if c, _ := e.svc.Ceiling(e.ctx, owner, tes); c.Own != "suggest" {
		t.Fatalf("the ceiling was lost: %+v", c)
	}
}

func TestPrivateBranchAnswersNotFoundToOthers(t *testing.T) {
	e := newEnv(t)
	// Ventas turns private: its leader reaches it, a leader of another branch does not know it exists
	if _, err := e.off.SetVisibility(e.ctx, org, offices.Viewer{UserID: "u-owner", Admin: true}, e.id["Ventas"], offices.Private); err != nil {
		t.Fatal(err)
	}
	if _, err := e.svc.PreviewMove(e.ctx, ana, e.id["Ventas"], e.id["Finanzas"]); !errors.Is(err, domain.ErrNotFound) {
		t.Fatalf("a private department must answer not found: %v", err)
	}
	if _, err := e.svc.PreviewArchive(e.ctx, ana, e.id["Ventas"]); !errors.Is(err, domain.ErrNotFound) {
		t.Fatalf("archive: %v", err)
	}
	if _, err := e.svc.Ceiling(e.ctx, ana, e.id["Ventas"]); !errors.Is(err, domain.ErrNotFound) {
		t.Fatalf("ceiling: %v", err)
	}
	if _, err := e.svc.Split(e.ctx, ana, e.id["Ventas"]); !errors.Is(err, domain.ErrNotFound) {
		t.Fatalf("split: %v", err)
	}
	if list, _ := e.svc.Closed(e.ctx, ana); strings.Contains(fmt.Sprint(list), "Ventas") {
		t.Fatal("leaked")
	}
}

func TestSweepClosesForGoodOnlyWhatIsPastItsPeriodAndNotHeld(t *testing.T) {
	e := newEnv(t)
	cxp, prov, tes := e.id["Cuentas por pagar"], e.id["Proveedores nacionales"], e.id["Tesorería"]
	closeIt := func(id string) {
		p, _ := e.svc.PreviewArchive(e.ctx, owner, id)
		if _, err := e.svc.Archive(e.ctx, owner, id, p.Token); err != nil {
			t.Fatal(err)
		}
	}
	closeIt(cxp)
	// nothing is old enough: nothing changes
	if rep := e.svc.Sweep(e.ctx); rep.Purged != 0 || rep.Held != 0 || rep.Errors != 0 {
		t.Fatalf("early sweep = %+v", rep)
	}
	e.mu.Lock()
	e.now = e.now.Add(10 * 24 * time.Hour)
	e.mu.Unlock()
	closeIt(tes) // closed 10 days later: still recoverable when the first one expires
	e.mu.Lock()
	e.now = e.now.Add(orgchart.RecoveryPeriod - 5*24*time.Hour)
	e.mu.Unlock()
	// the first branch is past its period but a legal hold covers a department under it: it stays closed
	h, err := e.holds.Open(e.ctx, org, "u-owner", legalhold.OpenInput{Scope: legalhold.ScopeDepartment, Target: prov, Reason: "litigio"})
	if err != nil {
		t.Fatal(err)
	}
	rep := e.svc.Sweep(e.ctx)
	if rep.Purged != 0 || rep.Held != 1 {
		t.Fatalf("held sweep = %+v", rep)
	}
	if list, _ := e.svc.Closed(e.ctx, owner); len(list) != 2 {
		t.Fatalf("a held branch must stay in the list: %+v", list)
	}
	// the hold ends: now it is closed for good, the younger one stays, and the audit says so
	if err := e.holds.CloseHold(e.ctx, org, h.ID, "u-owner", ""); err != nil {
		t.Fatal(err)
	}
	rep = e.svc.Sweep(e.ctx)
	if rep.Purged != 1 || rep.Held != 0 || len(rep.Batches) != 1 {
		t.Fatalf("sweep = %+v", rep)
	}
	list, _ := e.svc.Closed(e.ctx, owner)
	if len(list) != 1 || list[0].ID != tes || !list[0].CanRestore {
		t.Fatalf("closed after the sweep = %+v", list)
	}
	if _, err := e.svc.Restore(e.ctx, owner, cxp, false, ""); err == nil {
		t.Fatal("a branch closed for good was restored")
	}
	if rep = e.svc.Sweep(e.ctx); rep.Purged != 0 {
		t.Fatalf("a second pass must do nothing: %+v", rep)
	}
	if !contains(e.audits, "branch.purged") || !contains(e.audits, "department.purged") {
		t.Fatalf("closing for good must be audited: %v", e.audits)
	}
}

func TestSweepAllVisitsEveryOrganizationAndKeepsThemApart(t *testing.T) {
	e := newEnv(t)
	ctxA := e.ctx
	ctxB := application.WithOrg(context.Background(), "org-b")
	ctxC := application.WithOrg(context.Background(), "org-c")
	mk := func(ctx context.Context, name string) string {
		d, err := e.chart.CreateDepartment(ctx, orgchart.DepartmentInput{Name: name})
		if err != nil {
			t.Fatal(err)
		}
		return d.ID
	}
	a, b, c := mk(ctxA, "Legal A"), mk(ctxB, "Legal B"), mk(ctxC, "Legal C")
	for ctx, id := range map[context.Context]string{ctxA: a, ctxB: b} {
		if _, err := e.chart.ArchiveBranch(ctx, id, "", ""); err != nil {
			t.Fatal(err)
		}
	}
	e.mu.Lock()
	e.now = e.now.Add(20 * 24 * time.Hour)
	e.mu.Unlock()
	if _, err := e.chart.ArchiveBranch(ctxC, c, "", ""); err != nil { // closed 20 days later: still recoverable
		t.Fatal(err)
	}
	e.mu.Lock()
	e.now = e.now.Add(orgchart.RecoveryPeriod - 10*24*time.Hour) // A and B are past their period, C is not
	e.mu.Unlock()
	rep := e.svc.SweepAll(context.Background(), []string{"org-b", "org-c", "org-b", ""})
	if rep.Purged != 2 || rep.Errors != 0 {
		t.Fatalf("sweep = %+v (the default organization and org-b were due)", rep)
	}
	left := func(ctx context.Context) int { l, _ := e.chart.Archived(ctx); return len(l) }
	if left(ctxA) != 0 || left(ctxB) != 0 || left(ctxC) != 1 {
		t.Fatalf("closed left: A=%d B=%d C=%d", left(ctxA), left(ctxB), left(ctxC))
	}
	if rep = e.svc.SweepAll(context.Background(), []string{"org-b", "org-c"}); rep.Purged != 0 {
		t.Fatalf("second pass = %+v", rep)
	}
}
