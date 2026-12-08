package reorg

import (
	"context"
	"errors"
	"slices"
	"strings"
	"sync"
	"testing"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/drive"
	"aiworkforce/backend/internal/houserules"
	"aiworkforce/backend/internal/offices"
	"aiworkforce/backend/internal/positions"
)

const org = "o1"

type fakeChart struct {
	mu      sync.Mutex
	agent   map[string]string
	place   map[string]string
	deleted []string
	subs    map[string]int
}

func (c *fakeChart) AssignAgent(_ context.Context, agent, dept string) error {
	c.mu.Lock()
	defer c.mu.Unlock()
	c.agent[agent] = dept
	return nil
}
func (c *fakeChart) MovePlacements(_ context.Context, from, to string) (int, error) {
	c.mu.Lock()
	defer c.mu.Unlock()
	n := 0
	for u, d := range c.place {
		if d == from {
			c.place[u], n = to, n+1
		}
	}
	return n, nil
}
func (c *fakeChart) CountPlacements(_ context.Context, dept string) (int, error) {
	c.mu.Lock()
	defer c.mu.Unlock()
	n := 0
	for _, d := range c.place {
		if d == dept {
			n++
		}
	}
	return n, nil
}
func (c *fakeChart) SubDepartments(_ context.Context, dept string) (int, error) { return c.subs[dept], nil }
func (c *fakeChart) DeleteDepartment(_ context.Context, dept string) error {
	c.mu.Lock()
	defer c.mu.Unlock()
	c.deleted = append(c.deleted, dept)
	return nil
}

type fakeFolders struct{}

func (fakeFolders) Bounds(_ context.Context, _, office string) (positions.Bounds, error) {
	n := map[string]string{"d-ventas": "Ventas", "d-mkt": "Marketing", "d-priv": "Secreto"}[office]
	return positions.Bounds{Office: "/Offices/" + n, Shared: "/Shared"}, nil
}
func (fakeFolders) FolderExists(context.Context, string, string) (bool, error) { return true, nil }

type fakeDrive struct {
	mu     sync.Mutex
	moved  []string
	made   []string
	listed map[string]drive.Listing
}

func (d *fakeDrive) OfficeFolder(_ context.Context, id string) (drive.Folder, error) {
	n := map[string]string{"d-ventas": "Ventas", "d-mkt": "Marketing"}[id]
	if n == "" {
		return drive.Folder{}, domain.ErrNotFound
	}
	return drive.Folder{ID: "f-" + id, Path: "/Offices/" + n}, nil
}
func (d *fakeDrive) List(_ context.Context, path string) (drive.Listing, error) {
	return d.listed[path], nil
}
func (d *fakeDrive) Mkdir(_ context.Context, _ drive.Principal, path string) (drive.Folder, error) {
	d.made = append(d.made, path)
	return drive.Folder{Path: path}, nil
}
func (d *fakeDrive) MoveFolder(_ context.Context, _ drive.Principal, id, to string) (drive.Folder, error) {
	d.moved = append(d.moved, id+"->"+to)
	return drive.Folder{}, nil
}
func (d *fakeDrive) MoveFile(_ context.Context, _ drive.Principal, id, to string) (drive.File, error) {
	d.moved = append(d.moved, id+"->"+to)
	return drive.File{}, nil
}

type fakeReloc struct{ moved [][2]string; pathTo string }

func (r *fakeReloc) Count(context.Context, string, string) (Counts, error) {
	return Counts{Skills: 2, History: 5}, nil
}
func (r *fakeReloc) Move(_ context.Context, _, from, to, _, pathTo string) (Counts, error) {
	r.moved = append(r.moved, [2]string{from, to})
	r.pathTo = pathTo
	return Counts{}, nil
}

type fakeBudgets struct{ m map[string]float64 }

func (b *fakeBudgets) DepartmentLimits(context.Context, string) (map[string]float64, error) {
	return b.m, nil
}
func (b *fakeBudgets) SetDepartmentLimit(_ context.Context, _, d string, usd float64, _ string) error {
	if usd <= 0 {
		delete(b.m, d)
	} else {
		b.m[d] = usd
	}
	return nil
}

type fakeTasks struct{ pending, blocked int }

func (t *fakeTasks) PendingFor(context.Context, string, string, string) (int, error) {
	return t.pending, nil
}
func (t *fakeTasks) Block(context.Context, string, string, string) (int, error) {
	t.blocked = t.pending
	return t.pending, nil
}

type env struct {
	svc    *Service
	ctx    context.Context
	off    *offices.Service
	pos    *positions.Service
	chart  *fakeChart
	drv    *fakeDrive
	reloc  *fakeReloc
	bud    *fakeBudgets
	rules  *houserules.Service
	tasks  *fakeTasks
	audits []string
}

var (
	owner = Actor{UserID: "u-owner", Admin: true}
	ana   = Actor{UserID: "u-ana"}  // leads Ventas
	beto  = Actor{UserID: "u-beto"} // leads Marketing
	both  = Actor{UserID: "u-dual"} // leads Ventas and Marketing
)

func newEnv(t *testing.T) *env {
	t.Helper()
	depts := []offices.Dept{{ID: "d-ventas", Name: "Ventas", HeadUser: "u-ana"}, {ID: "d-mkt", Name: "Marketing", HeadUser: "u-beto"}, {ID: "d-priv", Name: "Secreto", HeadUser: "u-sec"}}
	chart := &fakeChart{agent: map[string]string{"valeria": "d-ventas", "pedro": "d-ventas", "lucia": "d-mkt"},
		place: map[string]string{"u-ana": "d-ventas", "u-luis": "d-ventas", "u-beto": "d-mkt", "u-carla": "d-mkt", "u-dual": "d-mkt", "u-sec": "d-priv"}, subs: map[string]int{}}
	people := []offices.Person{{UserID: "u-owner", Name: "Dueña", Admin: true}, {UserID: "u-ana", Name: "Ana"}, {UserID: "u-luis", Name: "Luis"},
		{UserID: "u-beto", Name: "Beto"}, {UserID: "u-carla", Name: "Carla"}, {UserID: "u-dual", Name: "Dual"}, {UserID: "u-sec", Name: "Sec"}}
	agents := []offices.AgentRef{{ID: "valeria", Name: "Valeria"}, {ID: "pedro", Name: "Pedro"}, {ID: "lucia", Name: "Lucía"}}
	off := offices.New(offices.Config{Store: offices.NewMemStore(), TTL: 1,
		Departments: func(context.Context, string) ([]offices.Dept, error) { return depts, nil },
		Placements: func(context.Context, string) (map[string]string, error) {
			chart.mu.Lock()
			defer chart.mu.Unlock()
			out := map[string]string{}
			for k, v := range chart.place {
				out[k] = v
			}
			return out, nil
		},
		AgentDepts: func(context.Context, string) (map[string]string, error) {
			chart.mu.Lock()
			defer chart.mu.Unlock()
			out := map[string]string{}
			for k, v := range chart.agent {
				out[k] = v
			}
			return out, nil
		},
		People: func(context.Context, string) ([]offices.Person, error) { return people, nil },
		Agents: func(context.Context, string) ([]offices.AgentRef, error) { return agents, nil }})
	ctx := application.WithOrg(context.Background(), org)
	adm := offices.Viewer{UserID: "u-owner", Admin: true}
	for d, vis := range map[string]string{"d-ventas": offices.Open, "d-mkt": offices.Open, "d-priv": offices.Private} {
		if _, err := off.Enable(ctx, org, adm, d, vis); err != nil {
			t.Fatal(err)
		}
	}
	// u-dual leads both departments
	for _, d := range []string{"d-ventas", "d-mkt"} {
		if _, err := off.AddMember(ctx, org, adm, d, "u-dual", offices.RoleLead); err != nil {
			t.Fatal(err)
		}
	}
	e := &env{ctx: ctx, off: off, chart: chart, drv: &fakeDrive{listed: map[string]drive.Listing{}}, reloc: &fakeReloc{},
		bud: &fakeBudgets{m: map[string]float64{"d-ventas": 100, "d-mkt": 300}}, tasks: &fakeTasks{}}
	e.pos = positions.New(positions.Config{Store: positions.NewMemStore(), Model: off.Model, Folders: fakeFolders{}, OrgID: org,
		Audit: func(_ context.Context, _, _, action, _ string, _ map[string]any) { e.audits = append(e.audits, action) }})
	e.rules = &houserules.Service{Store: houserules.NewMemStore(), Offices: off}
	e.svc = New(Config{Offices: off, Chart: chart, Positions: e.pos, Drive: e.drv, Relocator: e.reloc, Budgets: e.bud, Rules: e.rules, Tasks: e.tasks, OrgID: org,
		Audit: func(_ context.Context, _, _, action, _ string, _ map[string]any) { e.audits = append(e.audits, action) }})
	return e
}

func (e *env) position(t *testing.T, office, name string, capacity int, lib ...positions.Folder) positions.Position {
	t.Helper()
	p, err := e.pos.Create(e.ctx, positions.Actor{ID: "u-owner", Admin: true}, office, positions.Input{Name: name, Capacity: &capacity, Library: lib})
	if err != nil {
		t.Fatalf("create position %s: %v", name, err)
	}
	return p
}

func (e *env) seat(t *testing.T, agent, positionID string) {
	t.Helper()
	if _, err := e.off.Fresh(e.ctx, org); err != nil {
		t.Fatal(err)
	}
	if err := e.pos.Assign(e.ctx, positions.Actor{ID: "u-owner", Admin: true}, agent, positionID); err != nil {
		t.Fatalf("assign: %v", err)
	}
}

func (e *env) office(t *testing.T, agent string) string {
	t.Helper()
	m, err := e.off.Fresh(e.ctx, org)
	if err != nil {
		t.Fatal(err)
	}
	return m.Agent(agent).OfficeID
}

func TestMoveAgentFreesPositionTakesNewOneAndChangesResponsible(t *testing.T) {
	e := newEnv(t)
	old := e.position(t, "d-ventas", "Ejecutivo", 0)
	e.seat(t, "valeria", old.ID)
	full := e.position(t, "d-mkt", "Analista", 1)
	e.seat(t, "lucia", full.ID)
	free := e.position(t, "d-mkt", "Redactor", 2)

	// the place is full: refused before anything changes
	if _, err := e.svc.MoveAgent(e.ctx, owner, "valeria", MoveInput{ToOffice: "d-mkt", PositionID: full.ID}); positions.CodeOf(err) != "position_full" {
		t.Fatalf("full position: %v", err)
	}
	if e.office(t, "valeria") != "d-ventas" {
		t.Fatal("a refused move must not change anything")
	}
	plan, err := e.svc.MoveAgent(e.ctx, owner, "valeria", MoveInput{ToOffice: "d-mkt", PositionID: free.ID, DryRun: true})
	if err != nil || plan.Applied || plan.FreedPosition == nil || plan.FreedPosition.Name != "Ejecutivo" || plan.NewPosition.Name != "Redactor" {
		t.Fatalf("preview: %+v %v", plan, err)
	}
	if plan.ResponsibleTo.ID != "u-beto" && plan.ResponsibleTo.ID != "u-dual" {
		t.Fatalf("the responsible becomes a leader of the new department: %+v", plan.ResponsibleTo)
	}
	if e.office(t, "valeria") != "d-ventas" {
		t.Fatal("a preview must not change anything")
	}
	plan, err = e.svc.MoveAgent(e.ctx, owner, "valeria", MoveInput{ToOffice: "d-mkt", PositionID: free.ID, ResponsibleID: "u-carla"})
	if err != nil || !plan.Applied {
		t.Fatalf("move: %+v %v", plan, err)
	}
	if e.office(t, "valeria") != "d-mkt" || e.chart.agent["valeria"] != "d-mkt" {
		t.Fatal("the agent works in the new department")
	}
	m, _ := e.off.Fresh(e.ctx, org)
	if m.ResponsibleOf("valeria").UserID != "u-carla" {
		t.Fatalf("chosen responsible: %+v", m.ResponsibleOf("valeria"))
	}
	pv, err := e.pos.Agent(e.ctx, positions.Actor{ID: "u-owner", Admin: true}, "valeria")
	if err != nil || pv.Position == nil || pv.Position.ID != free.ID {
		t.Fatalf("new position: %+v %v", pv.Position, err)
	}
	ps, _ := e.pos.List(e.ctx, positions.Actor{ID: "u-owner", Admin: true}, "d-ventas")
	for _, p := range ps.Positions {
		if p.ID == old.ID && len(p.Occupants) != 0 {
			t.Fatalf("the old position is free again: %+v", p)
		}
	}
	if !slices.Contains(e.audits, "agent.moved_office") {
		t.Fatalf("audited: %v", e.audits)
	}
}

func TestMoveAgentWhoMayAndPendingWork(t *testing.T) {
	e := newEnv(t)
	if _, err := e.svc.MoveAgent(e.ctx, ana, "valeria", MoveInput{ToOffice: "d-mkt"}); !errors.Is(err, domain.ErrForbidden) {
		t.Fatalf("a leader of one department: %v", err)
	}
	if _, err := e.svc.MoveAgent(e.ctx, both, "valeria", MoveInput{ToOffice: "d-mkt", DryRun: true}); err != nil {
		t.Fatalf("who leads both: %v", err)
	}
	// a private destination answers as if it did not exist to the direction when it is not a member
	if _, err := e.svc.MoveAgent(e.ctx, owner, "valeria", MoveInput{ToOffice: "d-priv"}); !errors.Is(err, domain.ErrNotFound) {
		t.Fatalf("private: %v", err)
	}
	e.tasks.pending = 3
	plan, err := e.svc.MoveAgent(e.ctx, owner, "pedro", MoveInput{ToOffice: "d-mkt", DryRun: true})
	if err != nil || plan.PendingTasks != 3 {
		t.Fatalf("preview counts pending work: %+v %v", plan, err)
	}
	if _, err := e.svc.MoveAgent(e.ctx, owner, "pedro", MoveInput{ToOffice: "d-mkt"}); CodeOf(err) != "pending_work" {
		t.Fatalf("without a choice it waits: %v", err)
	}
	if e.office(t, "pedro") != "d-ventas" {
		t.Fatal("nothing moved")
	}
	plan, err = e.svc.MoveAgent(e.ctx, owner, "pedro", MoveInput{ToOffice: "d-mkt", Pending: PendingCancel})
	if err != nil || plan.Cancelled != 3 || e.tasks.blocked != 3 {
		t.Fatalf("cancel: %+v %v", plan, err)
	}
}

func TestMergeMovesEverything(t *testing.T) {
	e := newEnv(t)
	// positions: one name clashes
	e.position(t, "d-mkt", "Analista", 0)
	b := e.position(t, "d-ventas", "Analista", 0, positions.Folder{Path: "/Offices/Ventas/Contratos", Level: positions.LevelRead})
	e.position(t, "d-ventas", "Cierre", 0)
	e.seat(t, "valeria", b.ID)
	// notes, rules, files
	adm := offices.Viewer{UserID: "u-owner", Admin: true}
	if _, err := e.off.AddNote(e.ctx, org, adm, "office", "d-ventas", "Los clientes pagan a 30 días"); err != nil {
		t.Fatalf("note: %v", err)
	}
	if _, err := e.rules.Set(e.ctx, org, adm, houserules.ScopeOffice, "d-ventas", "Tutear al cliente"); err != nil {
		t.Fatal(err)
	}
	if _, err := e.rules.Set(e.ctx, org, adm, houserules.ScopeOffice, "d-mkt", "Tono formal"); err != nil {
		t.Fatal(err)
	}
	e.drv.listed["/Offices/Ventas"] = drive.Listing{Folders: []drive.Folder{{ID: "fo1", Name: "Contratos", Path: "/Offices/Ventas/Contratos"}}, Files: []drive.File{{ID: "fi1", Name: "lista.txt"}}}

	if _, err := e.svc.Merge(e.ctx, ana, "d-ventas", MergeInput{Into: "d-mkt"}); !errors.Is(err, domain.ErrForbidden) {
		t.Fatalf("only the direction: %v", err)
	}
	if _, err := e.svc.Merge(e.ctx, owner, "d-priv", MergeInput{Into: "d-mkt"}); !errors.Is(err, domain.ErrNotFound) {
		t.Fatalf("private: %v", err)
	}
	pre, err := e.svc.Merge(e.ctx, owner, "d-ventas", MergeInput{Into: "d-mkt", DryRun: true})
	if err != nil || pre.Applied || len(pre.Agents) != 2 || len(pre.Positions) != 2 || pre.Folder != "De Ventas" || !pre.HouseRules ||
		pre.Budget.FromUSD != 100 || pre.Budget.IntoUSD != 300 || pre.Notes != 1 || pre.Files != 1 {
		t.Fatalf("preview: %+v %v", pre, err)
	}
	if len(e.chart.deleted) != 0 {
		t.Fatal("a preview deletes nothing")
	}
	plan, err := e.svc.Merge(e.ctx, owner, "d-ventas", MergeInput{Into: "d-mkt", KeepLeaders: []string{"u-ana"}})
	if err != nil || !plan.Applied {
		t.Fatalf("merge: %+v %v", plan, err)
	}
	// agents
	for _, a := range []string{"valeria", "pedro"} {
		if e.office(t, a) != "d-mkt" {
			t.Fatalf("%s did not move", a)
		}
	}
	// positions: renamed on clash, kept by the agent
	m, _ := e.off.Fresh(e.ctx, org)
	pv, _ := e.pos.List(e.ctx, positions.Actor{ID: "u-owner", Admin: true}, "d-mkt")
	names := []string{}
	for _, p := range pv.Positions {
		names = append(names, p.Name)
		if p.ID == b.ID {
			if p.Name != "Analista (Ventas)" || !slices.Equal(p.Occupants, []string{"valeria"}) {
				t.Fatalf("moved position: %+v", p)
			}
			if len(p.Library) != 1 || p.Library[0].Path != "/Offices/Marketing/De Ventas/Contratos" {
				t.Fatalf("library rewritten: %+v", p.Library)
			}
		}
	}
	if len(names) != 3 || !slices.Contains(names, "Cierre") {
		t.Fatalf("positions: %v", names)
	}
	// members: leaders only when chosen; placements moved
	if !m.IsMember("u-luis", "d-mkt") || !m.IsLead("u-ana", "d-mkt") {
		t.Fatalf("members: luis=%v ana-lead=%v", m.IsMember("u-luis", "d-mkt"), m.IsLead("u-ana", "d-mkt"))
	}
	if e.chart.place["u-luis"] != "d-mkt" {
		t.Fatal("placements moved")
	}
	// notes
	ns, _ := e.off.Notes(e.ctx, org, adm, "office", "d-mkt")
	if len(ns.Notes) != 1 {
		t.Fatalf("notes moved: %v", ns)
	}
	// files, work, budget, rules
	if !slices.Contains(e.drv.made, "/Offices/Marketing/De Ventas") || !slices.Contains(e.drv.moved, "fo1->/Offices/Marketing/De Ventas/Contratos") ||
		!slices.Contains(e.drv.moved, "fi1->/Offices/Marketing/De Ventas/lista.txt") {
		t.Fatalf("files: made=%v moved=%v", e.drv.made, e.drv.moved)
	}
	if len(e.reloc.moved) != 1 || e.reloc.moved[0] != [2]string{"d-ventas", "d-mkt"} {
		t.Fatalf("work re-keyed: %v", e.reloc.moved)
	}
	if _, ok := e.bud.m["d-ventas"]; ok || e.bud.m["d-mkt"] != 300 {
		t.Fatalf("budget: %v", e.bud.m)
	}
	cur, _ := e.rules.Get(e.ctx, org, adm, houserules.ScopeOffice, "d-mkt")
	hist, _ := e.rules.History(e.ctx, org, adm, houserules.ScopeOffice, "d-mkt")
	archived := false
	for _, h := range hist {
		archived = archived || strings.Contains(h.Body, "Tutear al cliente") && strings.Contains(h.Body, "Archivado")
	}
	if cur.Body != "Tono formal" || !archived {
		t.Fatalf("rules: now %q archived=%v", cur.Body, archived)
	}
	// the old department is gone
	if !slices.Equal(e.chart.deleted, []string{"d-ventas"}) {
		t.Fatalf("deleted: %v", e.chart.deleted)
	}
	if _, ok := m.Office("d-ventas"); ok {
		t.Fatal("the old office is closed")
	}
	if !slices.Contains(e.audits, "office.merged") {
		t.Fatalf("audited: %v", e.audits)
	}
}

func TestDeleteNeedsDestinationWhenThereIsContent(t *testing.T) {
	e := newEnv(t)
	_, err := e.svc.DeleteDepartment(e.ctx, owner, "d-ventas", "")
	if CodeOf(err) != "destination_required" || !errors.Is(err, domain.ErrConflict) {
		t.Fatalf("with agents and people: %v", err)
	}
	var re *Error
	if !errors.As(err, &re) || len(re.Details.(MergePlan).Agents) != 2 {
		t.Fatalf("details: %+v", re)
	}
	if len(e.chart.deleted) != 0 {
		t.Fatal("nothing deleted")
	}
	if _, err := e.svc.DeleteDepartment(e.ctx, owner, "d-ventas", "d-mkt"); err != nil {
		t.Fatalf("with destination: %v", err)
	}
	if !slices.Equal(e.chart.deleted, []string{"d-ventas"}) || e.office(t, "valeria") != "d-mkt" {
		t.Fatalf("merged and deleted: %v", e.chart.deleted)
	}
	if _, err := e.svc.DeleteDepartment(e.ctx, ana, "d-mkt", ""); !errors.Is(err, domain.ErrForbidden) {
		t.Fatalf("only the direction: %v", err)
	}
}

func TestMergeRefusesSubdepartments(t *testing.T) {
	e := newEnv(t)
	e.chart.subs["d-ventas"] = 1
	if _, err := e.svc.Merge(e.ctx, owner, "d-ventas", MergeInput{Into: "d-mkt", DryRun: true}); CodeOf(err) != "has_subdepartments" {
		t.Fatalf("subdepartments: %v", err)
	}
	if _, err := e.svc.Merge(e.ctx, owner, "d-ventas", MergeInput{Into: "d-ventas", DryRun: true}); CodeOf(err) != "same_department" {
		t.Fatalf("same: %v", err)
	}
}
