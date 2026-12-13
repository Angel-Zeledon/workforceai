package reorg

import (
	"context"
	"errors"
	"slices"
	"sync"
	"testing"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/drive"
	"aiworkforce/backend/internal/legalhold"
	"aiworkforce/backend/internal/offices"
	"aiworkforce/backend/internal/positions"
)

// treeChart is the chart of a company with sub-departments: it can hang a department from another and close a merged one.
type treeChart struct {
	*fakeChart
	dmu    sync.Mutex
	depts  []offices.Dept
	closed map[string]string // department -> the one it was merged into
}

func (c *treeChart) Reparent(_ context.Context, dept, to string) error {
	c.dmu.Lock()
	defer c.dmu.Unlock()
	for i := range c.depts {
		if c.depts[i].ID == dept {
			c.depts[i].ParentID = to
		}
	}
	return nil
}

func (c *treeChart) CloseMerged(_ context.Context, dept, into string) error {
	c.dmu.Lock()
	defer c.dmu.Unlock()
	c.closed[dept] = into
	c.depts = slices.DeleteFunc(c.depts, func(d offices.Dept) bool { return d.ID == dept })
	return nil
}

func (c *treeChart) SubDepartments(_ context.Context, dept string) (int, error) {
	c.dmu.Lock()
	defer c.dmu.Unlock()
	n := 0
	for _, d := range c.depts {
		if d.ParentID == dept {
			n++
		}
	}
	return n, nil
}

type treeEnv struct {
	*env
	tc *treeChart
}

// newTreeEnv: Ventas > LatAm > Chile, Marketing > LatAm (a repeated name under another branch), Legal.
func newTreeEnv(t *testing.T) *treeEnv {
	t.Helper()
	fc := &fakeChart{agent: map[string]string{"a-ventas": "d-v", "a-lat": "d-v-lat", "a-mkt": "d-m"}, place: map[string]string{"u-ana": "d-v"}, subs: map[string]int{}}
	tc := &treeChart{fakeChart: fc, closed: map[string]string{}, depts: []offices.Dept{{ID: "d-v", Name: "Ventas"}, {ID: "d-v-lat", Name: "LatAm", ParentID: "d-v"},
		{ID: "d-v-cl", Name: "Chile", ParentID: "d-v-lat"}, {ID: "d-m", Name: "Marketing"}, {ID: "d-m-lat", Name: "LatAm", ParentID: "d-m"}, {ID: "d-l", Name: "Legal"}}}
	people := []offices.Person{{UserID: "u-owner", Name: "Dueña", Admin: true}, {UserID: "u-ana", Name: "Ana"}}
	agents := []offices.AgentRef{{ID: "a-ventas", Name: "Ventas"}, {ID: "a-lat", Name: "Lat"}, {ID: "a-mkt", Name: "Mkt"}}
	off := offices.New(offices.Config{Store: offices.NewMemStore(), TTL: 1,
		Departments: func(context.Context, string) ([]offices.Dept, error) {
			tc.dmu.Lock()
			defer tc.dmu.Unlock()
			return slices.Clone(tc.depts), nil
		},
		Placements: func(context.Context, string) (map[string]string, error) { return map[string]string{}, nil },
		AgentDepts: func(context.Context, string) (map[string]string, error) {
			fc.mu.Lock()
			defer fc.mu.Unlock()
			out := map[string]string{}
			for k, v := range fc.agent {
				out[k] = v
			}
			return out, nil
		},
		People: func(context.Context, string) ([]offices.Person, error) { return people, nil },
		Agents: func(context.Context, string) ([]offices.AgentRef, error) { return agents, nil }})
	ctx := application.WithOrg(context.Background(), org)
	adm := offices.Viewer{UserID: "u-owner", Admin: true}
	for _, d := range tc.depts {
		if _, err := off.Enable(ctx, org, adm, d.ID, offices.Open); err != nil {
			t.Fatal(err)
		}
	}
	e := &env{ctx: ctx, off: off, chart: fc, drv: &fakeDrive{listed: map[string]drive.Listing{}}, reloc: &fakeReloc{}, bud: &fakeBudgets{m: map[string]float64{}}, tasks: &fakeTasks{}}
	e.pos = positions.New(positions.Config{Store: positions.NewMemStore(), Model: off.Model, Folders: fakeFolders{}, OrgID: org})
	e.svc = New(Config{Offices: off, Chart: tc, Positions: e.pos, Relocator: e.reloc, Budgets: e.bud, Tasks: e.tasks, OrgID: org,
		Audit: func(_ context.Context, _, _, action, _ string, _ map[string]any) { e.audits = append(e.audits, action) }})
	return &treeEnv{env: e, tc: tc}
}

func (e *treeEnv) parent(id string) string {
	m, _ := e.off.Fresh(e.ctx, org)
	return m.DepartmentParent(id)
}

func TestMergeBringsTheSubdepartmentsAlong(t *testing.T) {
	e := newTreeEnv(t)
	// Ventas goes into Legal: LatAm (with Chile under it) hangs from Legal now; its agent and its place in the tree stay its own
	plan, err := e.svc.Merge(e.ctx, owner, "d-v", MergeInput{Into: "d-l"})
	if err != nil || !plan.Applied || len(plan.Children) != 1 || plan.Children[0].ID != "d-v-lat" {
		t.Fatalf("merge = %+v %v", plan, err)
	}
	if e.parent("d-v-lat") != "d-l" || e.parent("d-v-cl") != "d-v-lat" {
		t.Fatalf("the sub-departments must hang from the destination: lat=%q cl=%q", e.parent("d-v-lat"), e.parent("d-v-cl"))
	}
	if e.tc.closed["d-v"] != "d-l" {
		t.Fatalf("the merged department is closed, not deleted: %v (deleted %v)", e.tc.closed, e.chart.deleted)
	}
	if len(e.chart.deleted) != 0 {
		t.Fatalf("nothing is deleted: %v", e.chart.deleted)
	}
	// isolation: the agent of the sub-department did NOT go to the destination, the agent of Ventas did
	if e.office(t, "a-lat") != "d-v-lat" || e.office(t, "a-ventas") != "d-l" || e.office(t, "a-mkt") != "d-m" {
		t.Fatalf("offices: lat=%s ventas=%s mkt=%s", e.office(t, "a-lat"), e.office(t, "a-ventas"), e.office(t, "a-mkt"))
	}
	for _, m := range e.reloc.moved {
		if m[0] != "d-v" {
			t.Fatalf("only the content of the merged department moves: %v", e.reloc.moved)
		}
	}
	if !slices.Contains(e.audits, "office.merged") {
		t.Fatalf("audits = %v", e.audits)
	}
}

func TestMergeRefusals(t *testing.T) {
	e := newTreeEnv(t)
	// into its own branch: the loop that would result is refused
	for _, into := range []string{"d-v-lat", "d-v-cl"} {
		if _, err := e.svc.Merge(e.ctx, owner, "d-v", MergeInput{Into: into, DryRun: true}); CodeOf(err) != "into_own_branch" {
			t.Fatalf("into %s: %v", into, err)
		}
	}
	// two LatAm among the new siblings
	if _, err := e.svc.Merge(e.ctx, owner, "d-v", MergeInput{Into: "d-m", DryRun: true}); CodeOf(err) != "child_name_taken" {
		t.Fatalf("name taken: %v", err)
	}
	// a department that is not there (closed) or does not exist is not found
	if _, err := e.svc.Merge(e.ctx, owner, "d-l", MergeInput{Into: "d-gone"}); !errors.Is(err, domain.ErrNotFound) {
		t.Fatalf("into a closed department: %v", err)
	}
	if _, err := e.svc.Merge(e.ctx, owner, "d-gone", MergeInput{Into: "d-l"}); !errors.Is(err, domain.ErrNotFound) {
		t.Fatalf("from a closed department: %v", err)
	}
	// a legal hold on the department, on one above it or on one under it keeps it from being merged away
	holds := &legalhold.Service{Store: legalhold.NewMemoryStore()}
	e.svc.SetLegalHolds(holds)
	if _, err := holds.Open(e.ctx, org, "u-owner", legalhold.OpenInput{Scope: legalhold.ScopeDepartment, Target: "d-v-cl", Reason: "litigio"}); err != nil {
		t.Fatal(err)
	}
	if _, err := e.svc.Merge(e.ctx, owner, "d-v", MergeInput{Into: "d-l"}); CodeOf(err) != "legal_hold" {
		t.Fatalf("hold under it: %v", err)
	}
	if _, err := e.svc.Merge(e.ctx, owner, "d-v-lat", MergeInput{Into: "d-l"}); CodeOf(err) != "legal_hold" {
		t.Fatalf("hold in its branch: %v", err)
	}
	if e.parent("d-v-lat") != "d-v" || len(e.tc.closed) != 0 {
		t.Fatal("a refused merge changed the tree")
	}
	// the budget of the sub-departments must fit in the destination
	e2 := newTreeEnv(t)
	e2.bud.m["d-l"], e2.bud.m["d-v-lat"] = 100, 300
	if _, err := e2.svc.Merge(e2.ctx, owner, "d-v", MergeInput{Into: "d-l", DryRun: true}); CodeOf(err) != "budget_over_allocated" {
		t.Fatalf("budget: %v", err)
	}
}

func TestMergeDepthLimit(t *testing.T) {
	e := newTreeEnv(t)
	// Legal gets a chain down to the sixth level: LatAm (2 levels with Chile) no longer fits under it
	e.tc.depts = append(e.tc.depts, offices.Dept{ID: "l1", Name: "L1", ParentID: "d-l"}, offices.Dept{ID: "l2", Name: "L2", ParentID: "l1"},
		offices.Dept{ID: "l3", Name: "L3", ParentID: "l2"}, offices.Dept{ID: "l4", Name: "L4", ParentID: "l3"})
	for _, id := range []string{"l1", "l2", "l3", "l4"} {
		if _, err := e.off.Enable(e.ctx, org, offices.Viewer{UserID: "u-owner", Admin: true}, id, offices.Open); err != nil {
			t.Fatal(err)
		}
	}
	if _, err := e.svc.Merge(e.ctx, owner, "d-v", MergeInput{Into: "l4", DryRun: true}); CodeOf(err) != "too_deep" {
		t.Fatalf("depth: %v", err)
	}
}
