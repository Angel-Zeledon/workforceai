package governance

import (
	"context"
	"slices"
	"sort"
	"strings"
	"time"

	"aiworkforce/backend/internal/offices"
)

// DeptRef is a real department of the organization: an office (General included).
type DeptRef struct {
	ID   string `json:"id"`
	Name string `json:"name"`
	// Path is the branch of the department («Finanzas › Cuentas por pagar»), unique in the company; the budget guard
	// speaks in it. "" = the name (a flat or legacy department).
	Path string `json:"path,omitempty"`
}

// Key is what the budget guard calls the department: its path.
func (d DeptRef) Key() string {
	if d.Path != "" {
		return d.Path
	}
	return d.Name
}

// Directory tells the console which departments exist and where each agent works. Spend, reports and budgets
// group by it instead of the free-text tag that used to be typed on every agent. nil Directory = the old tag.
type Directory interface {
	// Departments lists every office, General first.
	Departments(ctx context.Context, org string) ([]DeptRef, error)
	// DepartmentOf is the department of an agent (its base office). tag is the legacy text label of the agent.
	DepartmentOf(ctx context.Context, org, agentID, tag string) (DeptRef, bool)
	// Notified are the people to warn about a department budget: its leads and the direction.
	Notified(ctx context.Context, org, deptID string) []string
	// LeadOf lists the departments a person leads (never General: that one belongs to the direction).
	LeadOf(ctx context.Context, org, user string) []string
}

// OfficeDirectory is the Directory over the offices model.
//
// Legacy tag: an agent that has no office of its own (the model puts it in General) but carries a hand-typed tag that
// names another office (case-insensitive) is counted in that office. Any other tag is ignored (the agent counts in
// General); the tag stays in the database, it is just not shown or edited any more.
type OfficeDirectory struct{ Svc *offices.Service }

func (d OfficeDirectory) Departments(ctx context.Context, org string) ([]DeptRef, error) {
	m, err := d.Svc.Model(ctx, org)
	if err != nil {
		return nil, err
	}
	var out []DeptRef
	for _, o := range m.Offices() {
		out = append(out, DeptRef{ID: o.ID, Name: o.Name, Path: o.Path})
	}
	return out, nil
}

func (d OfficeDirectory) DepartmentOf(ctx context.Context, org, agentID, tag string) (DeptRef, bool) {
	m, err := d.Svc.Model(ctx, org)
	if err != nil {
		return DeptRef{}, false
	}
	if !slices.ContainsFunc(m.Agents(), func(a offices.AgentRef) bool { return a.ID == agentID }) {
		return DeptRef{}, false // removed agent or the assistant: no department
	}
	id := m.Agent(agentID).OfficeID
	if id == offices.GeneralID && strings.TrimSpace(tag) != "" {
		for _, o := range m.Offices() {
			if !o.General && strings.EqualFold(strings.TrimSpace(o.Name), strings.TrimSpace(tag)) {
				id = o.ID
				break
			}
		}
	}
	o, ok := m.Office(id)
	if !ok {
		return DeptRef{}, false
	}
	return DeptRef{ID: o.ID, Name: o.Name, Path: o.Path}, true
}

func (d OfficeDirectory) Notified(ctx context.Context, org, deptID string) []string {
	m, err := d.Svc.Model(ctx, org)
	if err != nil {
		return nil
	}
	var out []string
	if o, ok := m.Office(deptID); ok {
		out = append(out, o.Leads...)
		// a budget of a branch is the concern of whoever leads the branch above too
		for _, u := range m.LeadsAbove(deptID) {
			if !slices.Contains(out, u) {
				out = append(out, u)
			}
		}
	}
	if g, ok := m.Office(offices.GeneralID); ok {
		for _, u := range g.Leads {
			if !slices.Contains(out, u) {
				out = append(out, u)
			}
		}
	}
	sort.Strings(out)
	return out
}

func (d OfficeDirectory) LeadOf(ctx context.Context, org, user string) []string {
	m, err := d.Svc.Model(ctx, org)
	if err != nil || user == "" {
		return nil
	}
	var out []string
	for _, o := range m.Offices() {
		if !o.General && m.IsLead(user, o.ID) {
			out = append(out, o.ID)
		}
	}
	return out
}

// DeptReports regroups the cost ledger by the real department of each agent (by=department) and writes the real
// department on the by=agent rows. Other dimensions pass through.
type DeptReports struct {
	Inner ReportStore
	Dir   Directory
}

func (r DeptReports) Usage(ctx context.Context, org, by string, from, to time.Time) ([]UsageRow, error) {
	if by != ByDepartment && by != ByAgent {
		return r.Inner.Usage(ctx, org, by, from, to)
	}
	rows, err := r.Inner.Usage(ctx, org, ByAgent, from, to)
	if err != nil {
		return nil, err
	}
	if by == ByAgent {
		for i := range rows {
			if d, ok := r.Dir.DepartmentOf(ctx, org, rows[i].Key, rows[i].Department); ok {
				rows[i].Department = d.Name
			} else {
				rows[i].Department = ""
			}
		}
		return rows, nil
	}
	by2 := map[string]*UsageRow{}
	order := []string{}
	for _, x := range rows {
		d, ok := r.Dir.DepartmentOf(ctx, org, x.Key, x.Department)
		if !ok {
			d = DeptRef{} // an agent that no longer exists: unassigned
		}
		g := by2[d.ID]
		if g == nil {
			g = &UsageRow{Key: d.ID, Label: d.Name, Department: d.Name}
			by2[d.ID] = g
			order = append(order, d.ID)
		}
		g.Requests += x.Requests // a request that crossed two departments counts in both: an upper bound
		g.Calls += x.Calls
		g.InputTokens += x.InputTokens
		g.OutputTokens += x.OutputTokens
		g.CostUSD += x.CostUSD
	}
	out := make([]UsageRow, 0, len(order))
	for _, k := range order {
		out = append(out, *by2[k])
	}
	return out, nil
}
