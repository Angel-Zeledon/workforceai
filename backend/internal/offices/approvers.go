package offices

import (
	"context"
	"fmt"
	"slices"
	"sync"
	"time"

	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/policy"
)

// ApprovalPolicy is the D3 rule of who decides an approval (equipos-oficinas.md §4.2), application.ApproverPolicy:
// the approvals of an agent of an office (not General) go to the responsibles of that office (the admins when it has
// none) who see its work; an agent of General keeps today's rules. Whoever does not see the work of the agent
// (CanSeeWork) does not see its approvals. In an organization without offices or rules nothing changes.
type ApprovalPolicy struct {
	Svc *Service
	// Roles (optional) returns the organization role of each person. When an approval needs a minimum role (an amount
	// tier, a role per action), a responsible below it does not count: without one who reaches it the approval keeps
	// today's rules (the admins with that role who see the work). Without Roles every responsible counts.
	Roles func(ctx context.Context, org string) (map[string]string, error)
	// TaskOffice (optional) returns the office the request of a task was asked from ("" = none or unknown). An approval
	// belongs to that office when it has one (a General agent working for a private office asks that office), else to
	// the base office of its agent. An error means unknown: the caller fails closed.
	TaskOffice func(ctx context.Context, org, taskID string) (string, error)
	// Substitutes (optional) returns who stands in for whom right now (absent person -> substitute, only the active
	// windows of internal/absences). While a responsible is away their substitute is also an approver of what the
	// responsible would approve: they must see the approval's work, reach its minimum role and not be its requester
	// when the requester cannot approve (NoSelfApproval). Errors fail closed: no substitutes.
	Substitutes func(ctx context.Context, org string) (map[string]string, error)
	// BudgetOwners (optional) returns who answers for the budget of each department (department -> person). A
	// department without one has its leader as budget owner.
	BudgetOwners func(ctx context.Context, org string) (map[string]string, error)
	// PositionHolders (optional) returns the people who answer for the agents that hold a position (the position as
	// an approver of the delegation-of-authority matrix). Empty: the approval goes on to the next level.
	PositionHolders func(ctx context.Context, org, positionID string) ([]string, error)
	// Now (optional) is the clock that decides how far an approval has escalated; time.Now when nil. Tests inject it.
	Now func() time.Time
}

// officeOf is the office an approval belongs to: the one its task's request was asked from, else its agent's base.
func (p ApprovalPolicy) officeOf(ctx context.Context, org string, m *Model, a domain.Approval) (string, error) {
	if p.TaskOffice != nil && a.TaskID != "" {
		office, err := p.TaskOffice(ctx, org, a.TaskID)
		if err != nil {
			return "", err
		}
		if _, ok := m.Office(office); ok && office != "" {
			return office, nil
		}
	}
	return m.Agent(a.AgentID).OfficeID, nil
}

// sees reports whether the viewer sees the work of the approval: the work of its agent and of its office.
func (p ApprovalPolicy) sees(ctx context.Context, org string, m *Model, v Viewer, a domain.Approval) bool {
	office, err := p.officeOf(ctx, org, m, a)
	return err == nil && m.CanSeeWork(v, a.AgentID) && m.CanSeeOfficeWork(v, office)
}

// onceKey carries the reads of one listing (Once).
type onceKey struct{}

type onceReads struct {
	mu     sync.Mutex
	models map[string]onceRead[*Model]
	roles  map[string]onceRead[map[string]string]
	subs   map[string]onceRead[map[string]string]
	budget map[string]onceRead[map[string]string]
}

type onceRead[T any] struct {
	v   T
	err error
}

// Once returns a context in which the approval policy reads the model and the roles of an organization once: a
// listing asks it about many approvals of one request (the inbox, the away summary, can_decide of a list) and each
// question would read them again (the roles are a database query). Only for the life of one request.
func Once(ctx context.Context) context.Context {
	if _, ok := ctx.Value(onceKey{}).(*onceReads); ok {
		return ctx
	}
	return context.WithValue(ctx, onceKey{}, &onceReads{models: map[string]onceRead[*Model]{}, roles: map[string]onceRead[map[string]string]{}, subs: map[string]onceRead[map[string]string]{}, budget: map[string]onceRead[map[string]string]{}})
}

// remembered returns what read gives for key, read once per Once context (every time without one).
func remembered[T any](ctx context.Context, cache func(*onceReads) map[string]onceRead[T], key string, read func() (T, error)) (T, error) {
	o, ok := ctx.Value(onceKey{}).(*onceReads)
	if !ok {
		return read()
	}
	o.mu.Lock()
	defer o.mu.Unlock()
	if r, ok := cache(o)[key]; ok {
		return r.v, r.err
	}
	v, err := read()
	cache(o)[key] = onceRead[T]{v, err}
	return v, err
}

func (p ApprovalPolicy) model(ctx context.Context, org string) (*Model, error) {
	if p.Svc == nil {
		return nil, nil
	}
	m, err := remembered(ctx, func(o *onceReads) map[string]onceRead[*Model] { return o.models }, org, func() (*Model, error) {
		return p.Svc.Model(ctx, org)
	})
	if err != nil || !m.Restricted() {
		return nil, err
	}
	return m, nil
}

func (p ApprovalPolicy) roles(ctx context.Context, org string) (map[string]string, error) {
	return remembered(ctx, func(o *onceReads) map[string]onceRead[map[string]string] { return o.roles }, org, func() (map[string]string, error) {
		return p.Roles(ctx, org)
	})
}

// Sees reports whether the person sees the approval: the work of its agent, or they asked for the action (they see
// it, they do not decide it). Fails closed.
func (p ApprovalPolicy) Sees(ctx context.Context, org, userID string, a domain.Approval) bool {
	m, err := p.model(ctx, org)
	if err != nil {
		return false
	}
	if m == nil || p.sees(ctx, org, m, Viewer{UserID: userID}, a) || userID != "" && a.RequestedBy == userID {
		return true
	}
	// whoever the delegation chain names (the leader above, the budget owner) sees what they must decide
	return p.inChain(ctx, org, m, userID, a)
}

// Audience says who an approval is for: the office of its agent (ok false for General, or without offices), and the
// responsibles who decide it (none: today's rules). An error means it cannot be told (the caller fails closed).
func (p ApprovalPolicy) Audience(ctx context.Context, org string, a domain.Approval) (office Office, ok bool, leads []string, err error) {
	m, err := p.model(ctx, org)
	if err != nil || m == nil {
		return Office{}, false, nil, err
	}
	officeID, err := p.officeOf(ctx, org, m, a)
	if err != nil {
		return Office{}, false, nil, err
	}
	o, found := m.Office(officeID)
	if !found || o.General {
		return Office{}, false, nil, nil
	}
	leads, err = p.approvers(ctx, org, m, a)
	return o, true, leads, err
}

// Approvers returns the responsibles who decide the approval: the leads of its agent's office who see the work and
// reach its minimum role. None: today's rules.
func (p ApprovalPolicy) Approvers(ctx context.Context, org string, a domain.Approval) []string {
	m, err := p.model(ctx, org)
	if err != nil || m == nil {
		return nil
	}
	out, _ := p.approvers(ctx, org, m, a)
	return out
}

func (p ApprovalPolicy) approvers(ctx context.Context, org string, m *Model, a domain.Approval) ([]string, error) {
	base, covered, err := p.resolve(ctx, org, m, a)
	if err != nil {
		return nil, err
	}
	out := base
	for _, sub := range sortedKeys(covered) {
		out = append(out, sub)
	}
	return out, nil
}

// resolve splits the approvers of an approval: base are the responsibles of its office who see the work and reach its
// minimum role; covered maps each substitute who also decides it (not already one of base) to the absent
// responsibles they stand in for.
func (p ApprovalPolicy) resolve(ctx context.Context, org string, m *Model, a domain.Approval) (base []string, covered map[string][]string, err error) {
	a = a.Current() // an approval with a chain is decided level by level, in order
	groups, err := p.chain(ctx, org, m, a)
	if err != nil || len(groups) == 0 {
		return nil, nil, err
	}
	level := p.levelOf(a, len(groups))
	for i := 0; i <= level; i++ {
		base = append(base, groups[i]...)
	}
	base = m.onlyWhoMayDecide(base, a) // a contractor does not decide money, a guest decides nothing
	var roles map[string]string
	if p.Roles != nil && (a.RequiredRole != "" || p.Substitutes != nil) {
		r, err := p.roles(ctx, org)
		if err != nil {
			return nil, nil, err
		}
		roles = r
	}
	reaches := func(u string) bool {
		return a.RequiredRole == "" || roles == nil || policy.RoleRank(roles[u]) >= policy.RoleRank(a.RequiredRole)
	}
	if p.Substitutes == nil || len(base) == 0 {
		return base, nil, nil
	}
	subs, serr := p.substitutes(ctx, org)
	if serr != nil || len(subs) == 0 {
		return base, nil, nil // fails closed: no substitutes
	}
	for _, u := range base {
		sub := subs[u]
		if sub == "" || slices.Contains(base, sub) {
			continue // not away, or the substitute already decides it on their own
		}
		// the substitute stands in only where they could decide it themselves
		if !p.sees(ctx, org, m, Viewer{UserID: sub}, a) || !reaches(sub) || roles != nil && policy.RoleRank(roles[sub]) < policy.RoleRank("member") {
			continue
		}
		if a.NoSelfApproval && a.RequestedBy != "" && a.RequestedBy == sub {
			continue
		}
		if covered == nil {
			covered = map[string][]string{}
		}
		covered[sub] = append(covered[sub], u)
	}
	return base, covered, nil
}

func sortedKeys(m map[string][]string) []string {
	out := make([]string, 0, len(m))
	for k := range m {
		out = append(out, k)
	}
	slices.Sort(out)
	return out
}

func (p ApprovalPolicy) substitutes(ctx context.Context, org string) (map[string]string, error) {
	return remembered(ctx, func(o *onceReads) map[string]onceRead[map[string]string] { return o.subs }, org, func() (map[string]string, error) {
		return p.Substitutes(ctx, org)
	})
}

// OnBehalfOf returns the absent responsibles the person decides this approval for: empty when they are one of its
// responsibles themselves (they decide for themselves) or no active absence covers them. application.Approvals.Decide
// records them with the decision.
func (p ApprovalPolicy) OnBehalfOf(ctx context.Context, org, userID string, a domain.Approval) (by string, of []domain.OnBehalf) {
	m, err := p.model(ctx, org)
	if err != nil || m == nil || userID == "" {
		return "", nil
	}
	base, covered, err := p.resolve(ctx, org, m, a)
	if err != nil || slices.Contains(base, userID) {
		return "", nil
	}
	for _, u := range covered[userID] {
		of = append(of, domain.OnBehalf{ID: u, Name: p.personName(m, u)})
	}
	if len(of) == 0 {
		return "", nil
	}
	return p.personName(m, userID), of
}

func (p ApprovalPolicy) personName(m *Model, id string) string {
	if pe, ok := m.Person(id); ok && pe.Name != "" {
		return pe.Name
	}
	return id
}

// CanSubstitute says whether substitute may stand in for absent while they are away (a nil error), or why not: they must
// be a member who may decide approvals (member role or higher) and see the work of every office absent is responsible
// for. Each approval is checked again when it is read (its minimum role, its requester).
func (p ApprovalPolicy) CanSubstitute(ctx context.Context, org, absent, substitute string) error {
	if p.Svc == nil {
		return nil
	}
	m, err := p.Svc.Model(ctx, org)
	if err != nil {
		return err
	}
	if _, ok := m.Person(substitute); !ok {
		return fmt.Errorf("%w: the substitute must be a member of the organization", domain.ErrInvalid)
	}
	if p.Roles != nil {
		roles, err := p.Roles(ctx, org)
		if err != nil {
			return err
		}
		if policy.RoleRank(roles[substitute]) < policy.RoleRank("member") {
			return fmt.Errorf("%w: the substitute's role cannot decide approvals", domain.ErrInvalid)
		}
	}
	if !m.Restricted() {
		return nil
	}
	for _, o := range m.Offices() {
		if o.General || !slices.Contains(o.Leads, absent) {
			continue
		}
		if !m.CanSeeOfficeWork(Viewer{UserID: substitute}, o.ID) {
			return fmt.Errorf("%w: the substitute does not see the work of %s", domain.ErrInvalid, o.Name)
		}
	}
	return nil
}

// CanDecide reports whether the office rule lets the person decide the approval: they see it, and when its office
// has responsibles who may decide it they are one of them.
func (p ApprovalPolicy) CanDecide(ctx context.Context, org, userID string, a domain.Approval) (bool, error) {
	m, err := p.model(ctx, org)
	if err != nil || m == nil {
		return err == nil, err
	}
	if !p.sees(ctx, org, m, Viewer{UserID: userID}, a) {
		return false, nil
	}
	leads, err := p.approvers(ctx, org, m, a)
	if err != nil {
		return false, err
	}
	if len(leads) == 0 {
		return true, nil
	}
	for _, u := range leads {
		if u == userID {
			return true, nil
		}
	}
	return false, nil
}
