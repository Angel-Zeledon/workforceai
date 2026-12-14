package offices

import (
	"context"
	"slices"
	"strconv"
	"time"

	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/policy"
)

// The chain of approvers of an approval (delegation of authority). It is a list of groups, from the first to decide
// to the last: the approver the rule names (the budget owner of the agent's department, its leader, the leader above,
// a person, a position), then the leaders of each department above it up the tree, then the direction (the owner and
// the administrators), always last. A department with no leader is skipped, so its approvals go UP the tree before
// reaching the direction; an administrator never decides a business approval only because they are an administrator,
// only as the last level. The person who asked is left out of every group when "the one who asks does not approve"
// applies, so a request of the leader goes to the next one up instead of staying blocked.
//
// An approval starts at the first group; each deadline without an answer adds the next group (the earlier ones keep
// deciding). The last group is the top: after its deadline the approval expires.

const maxTreeDepth = 32

func (m *Model) parentOf(dept string) string {
	for _, d := range m.depts {
		if d.ID == dept {
			return d.ParentID
		}
	}
	return ""
}

// businessLeads are the people who lead a department: those the office names, else the head of the department of the
// org chart. Unlike Office.Leads it never falls back to the administrators: a department without a leader is skipped.
func (m *Model) businessLeads(dept string) []string {
	if o, ok := m.byID[dept]; ok && !o.General {
		if l := keys(m.lead[dept]); len(l) > 0 {
			return l
		}
	}
	for _, d := range m.depts {
		if d.ID == dept && d.HeadUser != "" {
			if _, ok := m.people[d.HeadUser]; ok {
				return []string{d.HeadUser}
			}
		}
	}
	return nil
}

func (p ApprovalPolicy) budgetOwners(ctx context.Context, org string) (map[string]string, error) {
	if p.BudgetOwners == nil {
		return nil, nil
	}
	return remembered(ctx, func(o *onceReads) map[string]onceRead[map[string]string] { return o.budget }, org, func() (map[string]string, error) {
		return p.BudgetOwners(ctx, org)
	})
}

func (p ApprovalPolicy) now() time.Time {
	if p.Now != nil {
		return p.Now()
	}
	return time.Now()
}

// chain returns the groups of approvers of the approval (see above). An empty chain means "today's rules".
func (p ApprovalPolicy) chain(ctx context.Context, org string, m *Model, a domain.Approval) ([][]string, error) {
	officeID, err := p.officeOf(ctx, org, m, a)
	if err != nil {
		return nil, err
	}
	o, ok := m.Office(officeID)
	kind := policy.ApproverKind(a.ApproverKind)
	if (!ok || o.General) && kind != policy.ApproverPerson && kind != policy.ApproverPosition {
		return nil, nil // an agent of General keeps today's rules
	}
	var roles map[string]string
	if p.Roles != nil && a.RequiredRole != "" {
		if roles, err = p.roles(ctx, org); err != nil {
			return nil, err
		}
	}
	taken := map[string]bool{}
	var groups [][]string
	push := func(users []string, mustSee bool) {
		var g []string
		for _, u := range users {
			if u == "" || taken[u] {
				continue
			}
			if _, member := m.people[u]; !member {
				continue
			}
			if a.NoSelfApproval && a.RequestedBy != "" && a.RequestedBy == u {
				continue
			}
			if a.RequiredRole != "" && roles != nil && policy.RoleRank(roles[u]) < policy.RoleRank(a.RequiredRole) {
				continue
			}
			if mustSee && !p.sees(ctx, org, m, Viewer{UserID: u}, a) {
				continue
			}
			taken[u] = true
			g = append(g, u)
		}
		if len(g) > 0 {
			slices.Sort(g)
			groups = append(groups, g)
		}
	}
	dept := o.ID
	if !ok || o.General {
		dept = ""
	}
	switch kind {
	case policy.ApproverDirection:
		push(m.admins, true)
		return groups, nil
	case policy.ApproverPerson:
		push([]string{a.ApproverRef}, false)
	case policy.ApproverPosition:
		if p.PositionHolders != nil {
			users, err := p.PositionHolders(ctx, org, a.ApproverRef)
			if err != nil {
				return nil, err
			}
			push(users, false)
		}
	case policy.ApproverBudgetOwner:
		owners, err := p.budgetOwners(ctx, org)
		if err != nil {
			return nil, err
		}
		for d, guard := dept, 0; d != "" && guard < maxTreeDepth; d, guard = m.parentOf(d), guard+1 {
			if owner := owners[d]; owner != "" {
				push([]string{owner}, false)
				break
			}
			if l := m.businessLeads(d); len(l) > 0 {
				break // its leader is the budget owner: the leaders loop below adds them
			}
		}
		push(m.businessLeads(dept), false)
	case policy.ApproverParentLead:
		// the leaders above, below
	default: // "" and dept_lead
		push(m.businessLeads(dept), false)
	}
	for d, guard := m.parentOf(dept), 0; d != "" && guard < maxTreeDepth; d, guard = m.parentOf(d), guard+1 {
		push(m.businessLeads(d), false)
	}
	push(m.admins, true)
	return groups, nil
}

// levelOf is the level an approval has reached: one more for every deadline without an answer, never past the last
// group. It never goes back (the level stored with the approval counts too).
func (p ApprovalPolicy) levelOf(a domain.Approval, groups int) int {
	if groups <= 1 {
		return 0
	}
	hours := a.DeadlineHours
	if hours <= 0 {
		hours = policy.DefaultDeadlineHours
	}
	top := groups - 1
	lvl := policy.EscalationLevel(a.CreatedAt, p.now(), time.Duration(hours)*time.Hour, top)
	return max(lvl, min(a.EscalationLevel, top))
}

// Levels says how many levels the approval can go through (the groups of its chain, at least 1).
func (p ApprovalPolicy) Levels(ctx context.Context, org string, a domain.Approval) int {
	m, err := p.model(ctx, org)
	if err != nil || m == nil {
		return 1
	}
	g, err := p.chain(ctx, org, m, a)
	if err != nil {
		return 1
	}
	return max(len(g), 1)
}

// inChain reports whether the person is in any group of the chain (any level).
func (p ApprovalPolicy) inChain(ctx context.Context, org string, m *Model, userID string, a domain.Approval) bool {
	if userID == "" {
		return false
	}
	views := []domain.Approval{a}
	for i := range a.Chain {
		views = append(views, a.AtLevel(i)) // somebody who decides a later level sees it before their turn
	}
	for _, v := range views {
		g, err := p.chain(ctx, org, m, v)
		if err != nil {
			return false
		}
		for _, grp := range g {
			if slices.Contains(grp, userID) {
				return true
			}
		}
	}
	return false
}

// Authority says what lets the person decide the approval right now: "<approver kind>@<level>", for the audit
// ("" when the approval is decided by today's rules).
func (p ApprovalPolicy) Authority(ctx context.Context, org, userID string, a domain.Approval) string {
	m, err := p.model(ctx, org)
	if err != nil || m == nil {
		return ""
	}
	a = a.Current()
	g, err := p.chain(ctx, org, m, a)
	if err != nil {
		return ""
	}
	for i, grp := range g {
		if slices.Contains(grp, userID) {
			kind := a.ApproverKind
			if kind == "" {
				kind = "dept_lead"
			}
			if i == len(g)-1 && i > 0 {
				kind = "direction"
			}
			return kind + "@" + strconv.Itoa(i)
		}
	}
	return ""
}
