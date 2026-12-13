package branch

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"sort"
	"strings"
	"sync"
	"time"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/legalhold"
	"aiworkforce/backend/internal/offices"
	"aiworkforce/backend/internal/orgchart"
	"aiworkforce/backend/internal/roles"
)

// Error is a refusal with a stable code the screen turns into plain words.
type Error struct {
	Code    string
	Kind    error
	Msg     string
	Details any
}

func (e *Error) Error() string { return e.Code + ": " + e.Msg }
func (e *Error) Unwrap() error { return e.Kind }

func newErr(kind error, code, f string, a ...any) *Error {
	return &Error{Code: code, Kind: kind, Msg: fmt.Sprintf(f, a...)}
}
func invalid(code, f string, a ...any) *Error   { return newErr(domain.ErrInvalid, code, f, a...) }
func conflict(code, f string, a ...any) *Error  { return newErr(domain.ErrConflict, code, f, a...) }
func forbidden(code, f string, a ...any) *Error { return newErr(domain.ErrForbidden, code, f, a...) }
func notFound(what string) *Error {
	return &Error{Code: "not_found", Kind: domain.ErrNotFound, Msg: what + " not found"}
}

// CodeOf is the code of a refusal ("" when it has none).
func CodeOf(err error) string {
	var e *Error
	if errors.As(err, &e) {
		return e.Code
	}
	return ""
}

// Chart is the org chart as the branch operations use it (internal/orgchart.Service).
type Chart interface {
	MoveDepartment(ctx context.Context, id, newParent string) (orgchart.Department, error)
	ArchiveBranch(ctx context.Context, id, reason, mergedInto string) ([]string, error)
	RestoreBranch(ctx context.Context, id string, setParent bool, newParent string) ([]string, error)
	Archived(ctx context.Context) ([]orgchart.ArchivedDepartment, error)
	PurgeBatch(ctx context.Context, batch string) ([]string, error)
}

// Limits reads and writes the monthly limit of each department (governance).
type Limits interface {
	DepartmentLimits(ctx context.Context, org string) (map[string]float64, error)
	SetDepartmentLimit(ctx context.Context, org, department string, usd float64, actor string) error
}

// Agents is what the branch needs of the agents: read them and lower the level of one that is over a ceiling (through
// the trust ladder: controls and audit).
type Agents interface {
	ListAgents(ctx context.Context, org string) ([]domain.Agent, error)
	SetLevel(ctx context.Context, org, agentID, autonomy, actor string) error
}

// Work counts the approvals waiting, by office (the approvals in flight a move leaves behind or takes along).
type Work interface {
	PendingApprovals(ctx context.Context, org string) (map[string]int, error)
}

// Config wires the service. Offices, Chart and Store are required; the rest is optional (nil = nothing to count).
type Config struct {
	Offices *offices.Service
	Chart   Chart
	Store   Store
	Limits  Limits
	Holds   *legalhold.Service
	Agents  Agents
	Work    Work
	// Rules returns the text of the house rules written for an office ("" = none).
	Rules func(ctx context.Context, org, office string) string
	// Placements counts the people placed in each department of the org chart.
	Placements func(ctx context.Context, org string) (map[string]int, error)
	// Audit records a change (nil = none).
	Audit func(ctx context.Context, org, actor, action, id string, d map[string]any)
	// OnLimitChange is called after the limit of a department changed (the budget guard wakes the calls it paused).
	OnLimitChange func()
	OrgID         string
	Now           func() time.Time
}

// Actor is the person asking. Open: the demo without accounts, where nobody is told apart (and nobody is refused).
type Actor struct {
	UserID string
	Admin  bool
	Open   bool
}

func (a Actor) viewer() offices.Viewer {
	return offices.Viewer{UserID: a.UserID, Admin: a.Admin || a.Open}
}

// Service is the branch operations use-case layer.
type Service struct {
	cfg Config
	mu  sync.Mutex // one reorganization of the tree at a time in this process; the stores serialize across processes

	cmu     sync.Mutex
	ceilAt  map[string]time.Time
	ceilVal map[string]map[string]string
}

// New builds the service.
func New(cfg Config) *Service {
	return &Service{cfg: cfg, ceilAt: map[string]time.Time{}, ceilVal: map[string]map[string]string{}}
}

// SetLegalHolds installs the legal holds (wiring: they are built after the departments). Call it before serving.
func (s *Service) SetLegalHolds(h *legalhold.Service) { s.cfg.Holds = h }

// SetOnLimitChange sets what runs after the limits of children were rewritten (the budget guard wakes what it paused).
func (s *Service) SetOnLimitChange(f func()) { s.cfg.OnLimitChange = f }

func (s *Service) org(ctx context.Context) string { return application.OrgFrom(ctx, s.cfg.OrgID) }

func (s *Service) now() time.Time {
	if s.cfg.Now != nil {
		return s.cfg.Now().UTC()
	}
	return time.Now().UTC()
}

func (s *Service) audit(ctx context.Context, org string, a Actor, action, id string, d map[string]any) {
	if s.cfg.Audit != nil {
		s.cfg.Audit(ctx, org, a.UserID, action, id, d)
	}
}

// person: only people reorganize; an agent, a token or the platform never does.
func person(a Actor) error {
	if a.Open || application.PersonID(a.UserID) != "" {
		return nil
	}
	return forbidden("humans_only", "only a person reorganizes departments")
}

// ---- the tree as the offices model sees it ----

func treeOf(m *offices.Model) Tree {
	t := Tree{}
	for _, o := range m.Offices() {
		if !o.General {
			t[o.ID] = m.Parent(o.ID)
		}
	}
	return t
}

// visibleOffice loads a department the actor may know exists: a private one answers "not found" to whoever neither is in
// it nor administers it (structure, never content).
func visibleOffice(m *offices.Model, v offices.Viewer, id string) (offices.Office, error) {
	o, ok := m.Office(id)
	if !ok || (o.Visibility == offices.Private && !m.CanEnter(v, id) && !m.CanAdminister(v, id)) {
		return o, notFound("department")
	}
	return o, nil
}

func (s *Service) nameOf(m *offices.Model, id string) string {
	if o, ok := m.Office(id); ok {
		return o.Name
	}
	return id
}

func (s *Service) pathOf(m *offices.Model, id string) string {
	if o, ok := m.Office(id); ok && o.Path != "" {
		return o.Path
	}
	return s.nameOf(m, id)
}

func (s *Service) agentsIn(m *offices.Model, branch map[string]bool) []offices.AgentRef {
	var out []offices.AgentRef
	for _, a := range m.Agents() {
		if branch[m.Agent(a.ID).OfficeID] {
			out = append(out, a)
		}
	}
	return out
}

func set(ids []string) map[string]bool {
	out := make(map[string]bool, len(ids))
	for _, id := range ids {
		out[id] = true
	}
	return out
}

// ---- preview of a move ----

// Ref names a department or a person.
type Ref struct {
	ID   string `json:"id"`
	Name string `json:"name"`
	Path string `json:"path,omitempty"`
}

// Direction says whether a change makes what applies to the branch stricter, looser or leaves it as it is.
const (
	Stricter = "stricter"
	Looser   = "looser"
	Same     = "same"
)

// Issue is something that stops the change: the screen explains it from the code and the numbers.
type Issue struct {
	Code       string  `json:"code"`
	Department Ref     `json:"department,omitempty"`
	LimitUSD   float64 `json:"limit_usd,omitempty"`
	USD        float64 `json:"usd,omitempty"`
}

// RuleChange is a layer of the house rules the branch starts or stops inheriting.
type RuleChange struct {
	Office Ref    `json:"office"`
	Change string `json:"change"` // added | removed
}

// LevelChange is an agent that will be put under the new ceiling.
type LevelChange struct {
	AgentID string `json:"agent_id"`
	Name    string `json:"name"`
	From    string `json:"from"`
	To      string `json:"to"`
}

// MovePreview is what moving a branch changes. Token confirms it: the move is refused when what the person looked at
// is not what would happen now.
type MovePreview struct {
	Token      string `json:"token"`
	Office     Ref    `json:"office"`
	FromParent Ref    `json:"from_parent"`
	ToParent   Ref    `json:"to_parent"`
	FromPath   string `json:"from_path"`
	ToPath     string `json:"to_path"`
	Depth      struct {
		Before int `json:"before"`
		After  int `json:"after"`
		Max    int `json:"max"`
	} `json:"depth"`
	Departments      int `json:"departments"` // the branch: the department and everything under it
	People           int `json:"people"`
	Agents           int `json:"agents"`
	PendingApprovals int `json:"pending_approvals"`
	Leaders          struct {
		Lose []Ref `json:"lose"` // stop leading this branch
		Gain []Ref `json:"gain"` // start leading it
	} `json:"leaders"`
	Rules      []RuleChange `json:"rules"`
	Visibility struct {
		Before string `json:"before"`
		After  string `json:"after"`
	} `json:"visibility"`
	Budget struct {
		// The strictest monthly limit above the branch, before and after (0 = none), and who sets it.
		AboveBeforeUSD  float64 `json:"above_before_usd"`
		AboveBefore     Ref     `json:"above_before"`
		AboveAfterUSD   float64 `json:"above_after_usd"`
		AboveAfter      Ref     `json:"above_after"`
		Direction       string  `json:"direction"`
		AllocatedUSD    float64 `json:"allocated_usd"` // what the branch asks of the department above it
		SplitShareLost  bool    `json:"split_share_lost"`
		SplitShareOfOld float64 `json:"split_share_pct,omitempty"`
	} `json:"budget"`
	Autonomy struct {
		Before        string        `json:"before"` // the ceiling the branch has from its departments ("" = none)
		After         string        `json:"after"`
		Direction     string        `json:"direction"`
		Lowered       []LevelChange `json:"lowered"` // agents that will be put down to the new ceiling
		LoweredTotal  int           `json:"lowered_total"`
		AgentsChecked bool          `json:"agents_checked"`
	} `json:"autonomy"`
	Blockers []Issue `json:"blockers"`
}

// TreeChangedError: the tree is not what the person confirmed.
type TreeChangedError struct{ Preview MovePreview }

func (e *TreeChangedError) Error() string {
	return "tree_changed: the departments changed since the preview"
}
func (e *TreeChangedError) Unwrap() error { return domain.ErrConflict }

func strictness(l float64) float64 {
	if l <= 0 {
		return 1e18
	}
	return l
}

// tightest is the lowest positive limit among the departments (0 = none) and the one that sets it.
func tightest(chain []string, limits map[string]float64) (float64, string) {
	best, who := 0.0, ""
	for _, n := range chain {
		if l := limits[n]; l > 0 && (best == 0 || l < best) {
			best, who = l, n
		}
	}
	return best, who
}

func people(m *offices.Model, ids []string) []Ref {
	out := make([]Ref, 0, len(ids))
	for _, id := range ids {
		p, _ := m.Person(id)
		out = append(out, Ref{ID: id, Name: p.Name})
	}
	sort.Slice(out, func(i, j int) bool {
		return out[i].Name < out[j].Name || (out[i].Name == out[j].Name && out[i].ID < out[j].ID)
	})
	return out
}

// businessLeaders are the leaders that answer for the offices of the chain: the people who are not already
// administrators (they manage everything whatever the tree says).
func businessLeaders(m *offices.Model, chain []string) []string {
	seen := map[string]bool{}
	var out []string
	for _, id := range chain {
		o, ok := m.Office(id)
		if !ok {
			continue
		}
		for _, u := range o.Leads {
			if p, ok := m.Person(u); ok && !p.Admin && !seen[u] {
				seen[u] = true
				out = append(out, u)
			}
		}
	}
	return out
}

func minus(a, b []string) []string {
	in := set(b)
	var out []string
	for _, x := range a {
		if !in[x] {
			out = append(out, x)
		}
	}
	return out
}

func (s *Service) loadLimits(ctx context.Context, org string) (map[string]float64, error) {
	if s.cfg.Limits == nil {
		return map[string]float64{}, nil
	}
	l, err := s.cfg.Limits.DepartmentLimits(ctx, org)
	if l == nil {
		l = map[string]float64{}
	}
	return l, err
}

func (s *Service) movePreview(ctx context.Context, org string, m *offices.Model, v offices.Viewer, id, newParent string) (MovePreview, error) {
	var p MovePreview
	o, err := visibleOffice(m, v, id)
	if err != nil || o.General {
		return p, notFound("department")
	}
	if newParent == offices.GeneralID {
		newParent = ""
	}
	tree := treeOf(m)
	after := tree.With(id, newParent)
	branch := tree.Branch(id)
	inBranch := set(branch)
	oldParent := tree[id]

	p.Office = Ref{ID: id, Name: o.Name, Path: o.Path}
	p.FromParent = Ref{ID: oldParent, Name: s.nameOf(m, oldParent), Path: s.pathOf(m, oldParent)}
	p.ToParent = Ref{ID: newParent, Name: s.nameOf(m, newParent), Path: s.pathOf(m, newParent)}
	if newParent == "" {
		p.ToParent.Name, p.ToParent.Path = "", ""
	}
	if oldParent == "" {
		p.FromParent.Name, p.FromParent.Path = "", ""
	}
	p.FromPath = o.Path
	p.ToPath = o.Name
	if newParent != "" {
		p.ToPath = s.pathOf(m, newParent) + offices.PathSep + o.Name
	}
	p.Depth.Before, p.Depth.After, p.Depth.Max = len(tree.Chain(id)), len(after.Chain(id)), offices.MaxTreeDepth
	p.Departments = len(branch)

	// who and what travels with it
	ppl := map[string]bool{}
	for _, b := range branch {
		if bo, ok := m.Office(b); ok {
			for _, u := range bo.Members {
				ppl[u] = true
			}
		}
	}
	p.People = len(ppl)
	p.Agents = len(s.agentsIn(m, inBranch))
	if s.cfg.Work != nil {
		by, err := s.cfg.Work.PendingApprovals(ctx, org)
		if err != nil {
			return p, err
		}
		for b := range inBranch {
			p.PendingApprovals += by[b]
		}
	}

	// leaders of the branch: those above it before, those above it after
	beforeLeads := businessLeaders(m, tree.Above(id))
	afterLeads := businessLeaders(m, after.Above(id))
	p.Leaders.Lose, p.Leaders.Gain = people(m, minus(beforeLeads, afterLeads)), people(m, minus(afterLeads, beforeLeads))

	// the house rules it inherits: the layers of the departments above
	if s.cfg.Rules != nil {
		has := func(ids []string) map[string]bool {
			out := map[string]bool{}
			for _, a := range ids {
				if strings.TrimSpace(s.cfg.Rules(ctx, org, a)) != "" {
					out[a] = true
				}
			}
			return out
		}
		b4, af := has(tree.Above(id)), has(after.Above(id))
		for _, a := range tree.Above(id) {
			if b4[a] && !af[a] {
				p.Rules = append(p.Rules, RuleChange{Office: Ref{ID: a, Name: s.nameOf(m, a)}, Change: "removed"})
			}
		}
		for _, a := range after.Above(id) {
			if af[a] && !b4[a] {
				p.Rules = append(p.Rules, RuleChange{Office: Ref{ID: a, Name: s.nameOf(m, a)}, Change: "added"})
			}
		}
	}
	p.Visibility.Before, p.Visibility.After = o.Visibility, m.OwnVisibility(id)
	if m.OwnVisibility(id) != offices.Private && newParent != "" && (m.OwnVisibility(newParent) == offices.Private || m.PrivateAbove(newParent) != "") {
		p.Visibility.After = offices.Private // sealed by the department it goes under
	}

	// budgets
	limits, err := s.loadLimits(ctx, org)
	if err != nil {
		return p, err
	}
	bUSD, bWho := tightest(tree.Above(id), limits)
	aUSD, aWho := tightest(after.Above(id), limits)
	p.Budget.AboveBeforeUSD, p.Budget.AboveBefore = bUSD, Ref{ID: bWho, Name: s.nameOf(m, bWho)}
	p.Budget.AboveAfterUSD, p.Budget.AboveAfter = aUSD, Ref{ID: aWho, Name: s.nameOf(m, aWho)}
	switch {
	case strictness(aUSD) < strictness(bUSD):
		p.Budget.Direction = Stricter
	case strictness(aUSD) > strictness(bUSD):
		p.Budget.Direction = Looser
	default:
		p.Budget.Direction = Same
	}
	if l := limits[id]; l > 0 {
		p.Budget.AllocatedUSD = l
	} else {
		// an unlimited root asks of the department above what its top limited departments ask
		for _, b := range branch[1:] {
			if limits[b] > 0 && !inBranch[tree.nearestLimited(limits, b)] {
				p.Budget.AllocatedUSD += limits[b]
			}
		}
	}
	if shares, err := s.cfg.Store.Shares(ctx, org); err == nil {
		for _, sh := range shares {
			if sh.ChildID == id && sh.ParentID != newParent {
				p.Budget.SplitShareLost, p.Budget.SplitShareOfOld = true, sh.Pct
			}
		}
	}
	for _, viol := range NewViolations(tree.Violations(limits), after.Violations(limits)) {
		p.Blockers = append(p.Blockers, Issue{Code: "budget_over_allocated", Department: Ref{ID: viol.Department, Name: s.nameOf(m, viol.Department)},
			LimitUSD: viol.Limit, USD: viol.Allocated})
	}

	// autonomy ceilings
	ceilings, err := s.cfg.Store.Ceilings(ctx, org)
	if err != nil {
		return p, err
	}
	cb, ca := tree.EffectiveCeiling(ceilings, id), after.EffectiveCeiling(ceilings, id)
	p.Autonomy.Before, p.Autonomy.After = cb, ca
	rank := func(c string) int {
		if c == "" {
			return 99
		}
		return roles.AutonomyRank(c)
	}
	switch {
	case rank(ca) < rank(cb):
		p.Autonomy.Direction = Stricter
	case rank(ca) > rank(cb):
		p.Autonomy.Direction = Looser
	default:
		p.Autonomy.Direction = Same
	}
	if s.cfg.Agents != nil {
		list, err := s.cfg.Agents.ListAgents(ctx, org)
		if err != nil {
			return p, err
		}
		p.Autonomy.AgentsChecked = true
		byID := map[string]domain.Agent{}
		for _, a := range list {
			byID[a.ID] = a
		}
		for _, ag := range s.agentsIn(m, inBranch) {
			a, ok := byID[ag.ID]
			if !ok {
				continue
			}
			c := after.EffectiveCeiling(ceilings, m.Agent(ag.ID).OfficeID)
			if c != "" && roles.AutonomyRank(a.Autonomy) > roles.AutonomyRank(c) {
				p.Autonomy.LoweredTotal++
				if len(p.Autonomy.Lowered) < 50 {
					p.Autonomy.Lowered = append(p.Autonomy.Lowered, LevelChange{AgentID: ag.ID, Name: ag.Name, From: a.Autonomy, To: c})
				}
			}
		}
		sort.Slice(p.Autonomy.Lowered, func(i, j int) bool { return p.Autonomy.Lowered[i].AgentID < p.Autonomy.Lowered[j].AgentID })
	}

	// what stops it
	if height := tree.Height(id); len(after.Chain(newParent))+height > offices.MaxTreeDepth {
		p.Blockers = append(p.Blockers, Issue{Code: "too_deep", USD: float64(offices.MaxTreeDepth)})
	}
	kids := m.Children(offices.GeneralID)
	if newParent != "" {
		kids = m.Children(newParent)
	}
	for _, k := range kids {
		if k != id && strings.EqualFold(s.nameOf(m, k), o.Name) {
			p.Blockers = append(p.Blockers, Issue{Code: "name_taken", Department: Ref{ID: k, Name: s.nameOf(m, k)}})
		}
	}
	p.Token = tokenOf(p, id, newParent)
	return p, nil
}

// tokenOf is the confirmation of a preview: a digest of everything the person was shown.
func tokenOf(p MovePreview, id, newParent string) string {
	p.Token = ""
	b, _ := json.Marshal(struct {
		P      MovePreview
		ID, To string
	}{p, id, newParent})
	h := sha256.Sum256(b)
	return hex.EncodeToString(h[:16])
}

// PreviewMove says what moving the branch id under newParent ("" or General = the top level) changes. It moves nothing.
func (s *Service) PreviewMove(ctx context.Context, a Actor, id, newParent string) (MovePreview, error) {
	if err := person(a); err != nil {
		return MovePreview{}, err
	}
	org := s.org(ctx)
	ctx = application.WithOrg(ctx, org)
	newParent = strings.TrimSpace(newParent)
	m, err := s.cfg.Offices.Fresh(ctx, org)
	if err != nil {
		return MovePreview{}, err
	}
	if err := s.checkMove(ctx, org, m, a, id, newParent); err != nil {
		return MovePreview{}, err
	}
	return s.movePreview(ctx, org, m, a.viewer(), id, newParent)
}

func (s *Service) checkMove(ctx context.Context, org string, m *offices.Model, a Actor, id, newParent string) error {
	v := a.viewer()
	if _, err := visibleOffice(m, v, id); err != nil {
		return err
	}
	if newParent != "" && newParent != offices.GeneralID {
		if _, err := visibleOffice(m, v, newParent); err != nil {
			// an administrator may place it under a plain department of the org chart that is not an office yet
			if _, isOffice := m.Office(newParent); isOffice || !v.Admin {
				return notFound("department")
			}
		}
	}
	if id == offices.GeneralID {
		return invalid("general_root", "General is the root and does not move")
	}
	return s.cfg.Offices.CheckMove(ctx, org, v, id, newParent)
}

// Move moves the branch after the person confirmed the preview (token). When the tree is not what the preview showed
// it answers *TreeChangedError with the new preview; when the preview has blockers it answers blocked.
func (s *Service) Move(ctx context.Context, a Actor, id, newParent, token string) (MovePreview, error) {
	if err := person(a); err != nil {
		return MovePreview{}, err
	}
	org := s.org(ctx)
	ctx = application.WithOrg(ctx, org)
	newParent = strings.TrimSpace(newParent)
	if newParent == offices.GeneralID {
		newParent = ""
	}
	s.mu.Lock()
	defer s.mu.Unlock()
	m, err := s.cfg.Offices.Fresh(ctx, org)
	if err != nil {
		return MovePreview{}, err
	}
	if err := s.checkMove(ctx, org, m, a, id, newParent); err != nil {
		return MovePreview{}, err
	}
	p, err := s.movePreview(ctx, org, m, a.viewer(), id, newParent)
	if err != nil {
		return p, err
	}
	if strings.TrimSpace(token) == "" {
		return p, invalid("confirmation_required", "review what the move changes and confirm it")
	}
	if token != p.Token {
		return p, &TreeChangedError{Preview: p}
	}
	if len(p.Blockers) > 0 {
		e := conflict("blocked", "the move would break a rule of the tree: fix it first")
		e.Details = p
		return p, e
	}
	from := m.DepartmentParent(id)
	if _, err := s.cfg.Chart.MoveDepartment(ctx, id, newParent); err != nil {
		return p, err
	}
	s.cfg.Offices.AuditMove(ctx, org, a.viewer(), id, from, newParent)
	if p.Budget.SplitShareLost {
		// the share named the old parent: it no longer means anything (the limit stays as it was)
		if err := s.cfg.Store.DropShares(ctx, org, id); err != nil {
			return p, err
		}
	}
	lowered := s.settleBranch(ctx, org, a, id)
	s.audit(ctx, org, a, "branch.moved", id, map[string]any{"from_parent": from, "to_parent": newParent, "from_path": p.FromPath, "to_path": p.ToPath,
		"departments": p.Departments, "people": p.People, "agents": p.Agents, "pending_approvals": p.PendingApprovals,
		"budget": p.Budget.Direction, "autonomy": p.Autonomy.Direction, "levels_lowered": lowered})
	return p, nil
}
