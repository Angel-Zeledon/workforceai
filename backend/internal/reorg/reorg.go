// Package reorg is P9 of docs/superpowers/specs/2026-12-07-puesto-agente-configuracion-design.md: reorganisations.
// Moving an agent to another department and merging a department into another (deleting a department that still has
// agents or people is a merge into the department they go to). Both run in two steps: a preview that says what moves
// and what stays, then the change, audited. The steps are written so that running a merge again after a failure
// finishes it instead of repeating what was done.
//
// Who may: moving an agent is for the direction, or for a person who leads BOTH departments (then nobody is given
// anything they did not already manage). Merging is for the direction only. A private department answers "not found"
// to whoever is not in it, the direction included.
package reorg

import (
	"context"
	"errors"
	"fmt"
	"sort"
	"strings"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/branch"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/drive"
	"aiworkforce/backend/internal/houserules"
	"aiworkforce/backend/internal/legalhold"
	"aiworkforce/backend/internal/offices"
	"aiworkforce/backend/internal/positions"
)

// Error is a reorganisation refusal with a stable code the screen turns into plain words.
type Error struct {
	Code    string
	Kind    error
	Msg     string
	Details any
}

func (e *Error) Error() string { return e.Code + ": " + e.Msg }
func (e *Error) Unwrap() error { return e.Kind }

func invalid(code, f string, a ...any) *Error {
	return &Error{Code: code, Kind: domain.ErrInvalid, Msg: fmt.Sprintf(f, a...)}
}
func conflict(code, f string, a ...any) *Error {
	return &Error{Code: code, Kind: domain.ErrConflict, Msg: fmt.Sprintf(f, a...)}
}
func forbidden(code, f string, a ...any) *Error {
	return &Error{Code: code, Kind: domain.ErrForbidden, Msg: fmt.Sprintf(f, a...)}
}
func notFound(what string) *Error {
	return &Error{Code: "not_found", Kind: domain.ErrNotFound, Msg: what + " not found"}
}

// CodeOf is the code of a reorganisation error ("" when it has none).
func CodeOf(err error) string {
	var e *Error
	if errors.As(err, &e) {
		return e.Code
	}
	return ""
}

// Actor is the person asking (Open: the demo without accounts, where nobody is told apart).
type Actor struct {
	UserID string
	Admin  bool
	Open   bool
}

func (a Actor) viewer() offices.Viewer { return offices.Viewer{UserID: a.UserID, Admin: a.Admin} }
func (a Actor) pos() positions.Actor {
	return positions.Actor{ID: a.UserID, Admin: a.Admin, Open: a.Open}
}

// Chart is the org chart (internal/orgchart): the department of each agent and the places of the people.
type Chart interface {
	AssignAgent(ctx context.Context, agentID, departmentID string) error // "" = General
	MovePlacements(ctx context.Context, from, to string) (int, error)
	CountPlacements(ctx context.Context, dept string) (int, error)
	SubDepartments(ctx context.Context, dept string) (int, error)
	DeleteDepartment(ctx context.Context, dept string) error
}

// TreeChart is what the org chart adds for departments that have sub-departments and for closing without deleting. A
// chart that does not implement it keeps the old behavior: a department with sub-departments is not merged, and the
// old department is deleted.
type TreeChart interface {
	// Reparent hangs the department from another one ("" = top level).
	Reparent(ctx context.Context, dept, newParent string) error
	// CloseMerged closes the department as merged into another: nothing is deleted, it can be restored for a period.
	CloseMerged(ctx context.Context, dept, into string) error
}

// Positions is internal/positions.
type Positions interface {
	Transfer(ctx context.Context, a positions.Actor, from, to string, opt positions.TransferOptions) (positions.TransferPlan, error)
	Reseat(ctx context.Context, seated []positions.Assignment) error
	Assign(ctx context.Context, a positions.Actor, agentID, positionID string) error
	Unassign(ctx context.Context, a positions.Actor, agentID string) error
	Check(ctx context.Context, a positions.Actor, officeID, positionID string) (positions.Position, error)
	PositionOf(ctx context.Context, org, agentID string) (positions.Position, bool, error)
	List(ctx context.Context, a positions.Actor, officeID string) (positions.OfficeView, error)
}

// Drive is the drive (internal/drive).
type Drive interface {
	OfficeFolder(ctx context.Context, officeID string) (drive.Folder, error)
	List(ctx context.Context, path string) (drive.Listing, error)
	Mkdir(ctx context.Context, p drive.Principal, path string) (drive.Folder, error)
	MoveFolder(ctx context.Context, p drive.Principal, folderID, newPath string) (drive.Folder, error)
	MoveFile(ctx context.Context, p drive.Principal, fileID, newPath string) (drive.File, error)
}

// Counts is what is keyed to a department besides what the offices and the positions keep.
type Counts struct {
	Memory      int `json:"memory"` // what the agents learned working for it
	Skills      int `json:"skills"`
	Connections int `json:"connections"`
	Goals       int `json:"goals"`
	Schedules   int `json:"schedules"`
	Meetings    int `json:"meetings"`
	Library     int `json:"library"` // saved requests
	Catalog     int `json:"catalog"`
	Shares      int `json:"shares"`
	History     int `json:"history"` // requests, tasks and messages
}

// Total is every counted thing.
func (c Counts) Total() int {
	return c.Memory + c.Skills + c.Connections + c.Goals + c.Schedules + c.Meetings + c.Library + c.Catalog + c.Shares + c.History
}

// Relocator re-keys what hangs from a department id (migrations 818-860, 900, 960): Postgres, or nothing in the demo.
type Relocator interface {
	Count(ctx context.Context, org, office string) (Counts, error)
	// Move gives everything keyed to `from` to `to`; the paths of the files shared between departments that lay under
	// pathFrom now lie under pathTo ("" = leave them).
	Move(ctx context.Context, org, from, to, pathFrom, pathTo string) (Counts, error)
}

// Budgets reads and clears the monthly limit of a department (governance).
type Budgets interface {
	DepartmentLimits(ctx context.Context, org string) (map[string]float64, error)
	SetDepartmentLimit(ctx context.Context, org, department string, usd float64, actor string) error
}

// Rules are the house rules (internal/houserules).
type Rules interface {
	Get(ctx context.Context, org string, v offices.Viewer, scope, ref string) (houserules.View, error)
	ArchiveInto(ctx context.Context, org string, v offices.Viewer, from, fromName, to string) (bool, error)
}

// Tasks is the pending work of the agents (the orchestrator).
type Tasks interface {
	PendingFor(ctx context.Context, org, agentID, office string) (int, error)
	Block(ctx context.Context, org, agentID, office string) (int, error)
}

// Config wires the service. Only Offices, Chart and Positions are required.
type Config struct {
	Offices   *offices.Service
	Chart     Chart
	Positions Positions
	Drive     Drive
	Relocator Relocator
	Budgets   Budgets
	Rules     Rules
	Tasks     Tasks
	// Holds (optional): a department under a legal hold is not merged away. A nil service holds nothing.
	Holds      *legalhold.Service
	Audit      func(ctx context.Context, org, actor, action, id string, d map[string]any)
	OrgID      string
	MaxFiles   int // cap of the files counted for a preview (default 5000)
	FolderName func(officeName string) string
}

// Service is the reorganisations use-case layer.
type Service struct{ cfg Config }

// New builds the service.
func New(cfg Config) *Service {
	if cfg.MaxFiles <= 0 {
		cfg.MaxFiles = 5000
	}
	if cfg.FolderName == nil {
		cfg.FolderName = func(n string) string { return "De " + n }
	}
	return &Service{cfg: cfg}
}

func (s *Service) org(ctx context.Context) string { return application.OrgFrom(ctx, s.cfg.OrgID) }

func (s *Service) audit(ctx context.Context, org string, a Actor, action, id string, d map[string]any) {
	if s.cfg.Audit != nil {
		s.cfg.Audit(ctx, org, a.UserID, action, id, d)
	}
}

// SetLegalHolds installs the legal holds (wiring: they are built after the departments). Call it before serving.
func (s *Service) SetLegalHolds(h *legalhold.Service) { s.cfg.Holds = h }

// person: only people reorganise; an agent, a token or the platform never does.
func person(a Actor) error {
	if a.Open || application.PersonID(a.UserID) != "" {
		return nil
	}
	return forbidden("humans_only", "only a person reorganises departments")
}

// visible loads a department the actor may look at: General is not one of the departments here, and a private one
// answers as if it did not exist to whoever is not a member (D3).
func visible(m *offices.Model, a Actor, id string, allowGeneral bool) (offices.Office, error) {
	o, ok := m.Office(id)
	if !ok || (o.General && !allowGeneral) {
		return o, notFound("department")
	}
	if !a.Open && o.Visibility == offices.Private && !m.IsMember(a.UserID, id) {
		return o, notFound("department")
	}
	return o, nil
}

// ---- who is in a department ----

// Ref names an agent or a person.
type Ref struct {
	ID       string `json:"id"`
	Name     string `json:"name"`
	Position string `json:"position,omitempty"`
}

// OfficeRef names a department.
type OfficeRef struct {
	ID   string `json:"id"`
	Name string `json:"name"`
}

func agentsOfBase(m *offices.Model, office string) []offices.AgentRef {
	var out []offices.AgentRef
	for _, a := range m.Agents() {
		ea := m.Agent(a.ID)
		if ea.OfficeID == office && ea.OwnerKind != offices.OwnerPerson {
			out = append(out, a)
		}
	}
	return out
}

func personRefs(m *offices.Model, ids []string) []Ref {
	out := make([]Ref, 0, len(ids))
	for _, id := range ids {
		p, _ := m.Person(id)
		out = append(out, Ref{ID: id, Name: p.Name})
	}
	return out
}

// ---- move an agent ----

// Pending-work choices when an agent leaves a department.
const (
	PendingCancel = "cancel"
	PendingFinish = "finish"
)

// MoveInput is what the person decided.
type MoveInput struct {
	ToOffice      string `json:"to_office"`
	PositionID    string `json:"position_id"`    // a position of the new department with a free place ("" = none)
	ResponsibleID string `json:"responsible_id"` // "" = the leader of the new department
	Pending       string `json:"pending"`        // cancel | finish ("" = cancel when there is pending work is not assumed)
	DryRun        bool   `json:"dry_run"`
}

// MovePlan says what moves, what stays and what changes.
type MovePlan struct {
	Applied bool      `json:"applied"`
	Agent   Ref       `json:"agent"`
	From    OfficeRef `json:"from"`
	To      OfficeRef `json:"to"`
	// Position it holds now (it is freed) and the one it will take in the new department.
	FreedPosition *Ref `json:"freed_position,omitempty"`
	NewPosition   *Ref `json:"new_position,omitempty"`
	// Responsible now and after the move.
	ResponsibleFrom Ref `json:"responsible_from"`
	ResponsibleTo   Ref `json:"responsible_to"`
	PendingTasks    int `json:"pending_tasks"`
	// Cancelled is how many pending tasks were cancelled (apply only).
	Cancelled int `json:"cancelled"`
}

func (s *Service) loadAgent(ctx context.Context, org string, a Actor, agentID string) (*offices.Model, offices.AgentRef, error) {
	m, err := s.cfg.Offices.Fresh(ctx, org)
	if err != nil {
		return nil, offices.AgentRef{}, err
	}
	var ag offices.AgentRef
	for _, x := range m.Agents() {
		if x.ID == agentID {
			ag = x
		}
	}
	if ag.ID == "" || (!a.Open && !m.CanSeeWork(a.viewer(), agentID)) {
		return nil, ag, notFound("agent")
	}
	return m, ag, nil
}

// MoveAgent previews (DryRun) or moves an agent to another department.
func (s *Service) MoveAgent(ctx context.Context, a Actor, agentID string, in MoveInput) (MovePlan, error) {
	if err := person(a); err != nil {
		return MovePlan{}, err
	}
	org := s.org(ctx)
	ctx = application.WithOrg(ctx, org)
	m, ag, err := s.loadAgent(ctx, org, a, agentID)
	if err != nil {
		return MovePlan{}, err
	}
	ea := m.Agent(agentID)
	if ea.OwnerKind == offices.OwnerPerson {
		return MovePlan{}, invalid("personal_agent", "a personal agent works for its person and does not change department")
	}
	from, err := visible(m, a, ea.OfficeID, true)
	if err != nil {
		return MovePlan{}, err
	}
	to, err := visible(m, a, strings.TrimSpace(in.ToOffice), true)
	if err != nil {
		return MovePlan{}, err
	}
	if from.ID == to.ID {
		return MovePlan{}, invalid("same_department", "the agent already works in that department")
	}
	if !a.Open && !a.Admin && !(m.IsLead(a.UserID, from.ID) && m.IsLead(a.UserID, to.ID) && !from.General && !to.General) {
		return MovePlan{}, forbidden("only_direction", "only the direction, or who leads both departments, moves an agent between them")
	}
	plan := MovePlan{Agent: Ref{ID: ag.ID, Name: ag.Name}, From: OfficeRef{from.ID, from.Name}, To: OfficeRef{to.ID, to.Name}}
	if cur, ok, err := s.cfg.Positions.PositionOf(ctx, org, agentID); err == nil && ok {
		plan.FreedPosition = &Ref{ID: cur.ID, Name: cur.Name}
	}
	if pid := strings.TrimSpace(in.PositionID); pid != "" {
		if to.General {
			return MovePlan{}, invalid("no_positions", "General has no positions")
		}
		p, err := s.cfg.Positions.Check(ctx, a.pos(), to.ID, pid) // position_full when it has no free place
		if err != nil {
			return MovePlan{}, err
		}
		plan.NewPosition = &Ref{ID: p.ID, Name: p.Name}
	}
	// who answers for it afterwards
	st := m.ResponsibleOf(agentID)
	pf, _ := m.Person(st.UserID)
	plan.ResponsibleFrom = Ref{ID: st.UserID, Name: pf.Name}
	newResp := strings.TrimSpace(in.ResponsibleID)
	if newResp != "" {
		if err := s.cfg.Offices.CheckResponsibleFor(ctx, org, to.ID, newResp); err != nil {
			return MovePlan{}, err
		}
	} else if len(to.Leads) > 0 {
		newResp = to.Leads[0]
	}
	pt, _ := m.Person(newResp)
	plan.ResponsibleTo = Ref{ID: newResp, Name: pt.Name}
	if s.cfg.Tasks != nil {
		if plan.PendingTasks, err = s.cfg.Tasks.PendingFor(ctx, org, agentID, from.ID); err != nil {
			return MovePlan{}, err
		}
	}
	if in.DryRun {
		return plan, nil
	}
	if plan.PendingTasks > 0 && in.Pending != PendingCancel {
		return plan, conflict("pending_work", "the agent has %d pending tasks in %s: let it finish them or choose to cancel them", plan.PendingTasks, from.Name)
	}
	// 1. the position of the old department is freed
	if plan.FreedPosition != nil {
		if err := s.cfg.Positions.Unassign(ctx, a.pos(), agentID); err != nil {
			return plan, err
		}
	}
	// 2. its department changes: the configuration (role, tone, skills, level, budget) goes with it; its memory about
	// the old department (written with that department's scope) and the files stay where they were
	dept := to.ID
	if to.General {
		dept = ""
	}
	if err := s.cfg.Chart.AssignAgent(ctx, agentID, dept); err != nil {
		return plan, err
	}
	if err := s.cfg.Offices.SetBaseOffice(ctx, org, a.viewer(), agentID, to.ID); err != nil {
		return plan, err
	}
	if _, err := s.cfg.Offices.Fresh(ctx, org); err != nil {
		return plan, err
	}
	// 3. pending work of the old department is cancelled (the other choice was refused above)
	if plan.PendingTasks > 0 && s.cfg.Tasks != nil {
		if plan.Cancelled, err = s.cfg.Tasks.Block(ctx, org, agentID, from.ID); err != nil {
			return plan, err
		}
	}
	// 4. who answers for it
	if newResp != "" {
		if _, err := s.cfg.Offices.SetResponsible(ctx, org, a.viewer(), agentID, newResp); err != nil {
			return plan, err
		}
	}
	// 5. its place in the new department
	if plan.NewPosition != nil {
		if err := s.cfg.Positions.Assign(ctx, a.pos(), agentID, plan.NewPosition.ID); err != nil {
			return plan, err
		}
	}
	plan.Applied = true
	s.audit(ctx, org, a, "agent.moved_office", agentID, map[string]any{"from": from.ID, "to": to.ID, "freed_position": plan.FreedPosition,
		"new_position": plan.NewPosition, "responsible": newResp, "cancelled": plan.Cancelled})
	return plan, nil
}

// ---- merge ----

// MergeInput is what the direction decided.
type MergeInput struct {
	Into        string   `json:"into"`
	KeepLeaders []string `json:"keep_leaders"` // leaders of the old department that lead the new one too
	DryRun      bool     `json:"dry_run"`
}

// Budget says what the monthly limit of each department is (the new one's applies).
type Budget struct {
	FromUSD float64 `json:"from_usd"`
	IntoUSD float64 `json:"into_usd"`
}

// MergePlan says what moves and what changes.
type MergePlan struct {
	Applied   bool      `json:"applied"`
	From      OfficeRef `json:"from"`
	Into      OfficeRef `json:"into"`
	Agents    []Ref     `json:"agents"`
	Positions []struct {
		Name      string `json:"name"`
		NewName   string `json:"new_name"`
		Occupants int    `json:"occupants"`
	} `json:"positions"`
	Members []Ref `json:"members"`
	// Children are the sub-departments of the old one: they go under the new one with everything they hold (their
	// agents, files and memory stay with each of them: a merge never mixes the content of a sub-department).
	Children    []OfficeRef `json:"children"`
	Leaders     []Ref       `json:"leaders"` // leaders of the old department: who may keep leading
	KeepLeaders []string    `json:"keep_leaders"`
	Placements  int         `json:"placements"`
	Notes       int         `json:"notes"`
	Folder      string      `json:"folder"` // the folder that receives its files: «De Ventas»
	Folders     int         `json:"folders"`
	Files       int         `json:"files"`
	Counts      Counts      `json:"counts"`
	Budget      Budget      `json:"budget"`
	HouseRules  bool        `json:"house_rules"` // it has instructions: they stay as an archived version
	Moved       struct {
		Members int `json:"members"`
		Notes   int `json:"notes"`
	} `json:"moved"`
}

// HasContent says whether deleting the department would lose agents, people, positions or work.
func (p MergePlan) HasContent() bool {
	return len(p.Agents) > 0 || len(p.Positions) > 0 || len(p.Members) > 0 || p.Placements > 0 || p.Notes > 0 || p.Files > 0 || p.Folders > 0 ||
		p.Counts.Total() > 0 || p.HouseRules
}

func (s *Service) countFiles(ctx context.Context, path string, depth int, folders, files *int) {
	if s.cfg.Drive == nil || depth > 12 || *files > s.cfg.MaxFiles {
		return
	}
	l, err := s.cfg.Drive.List(ctx, path)
	if err != nil {
		return
	}
	*files += len(l.Files)
	for _, f := range l.Folders {
		*folders++
		s.countFiles(ctx, f.Path, depth+1, folders, files)
	}
}

func (s *Service) mergePlan(ctx context.Context, org string, m *offices.Model, from, into offices.Office, keep []string) (MergePlan, error) {
	p := MergePlan{From: OfficeRef{from.ID, from.Name}, Into: OfficeRef{into.ID, into.Name}, Agents: []Ref{}, Members: []Ref{}, Leaders: []Ref{}, KeepLeaders: []string{}}
	p.Folder = s.cfg.FolderName(from.Name)
	for _, ag := range agentsOfBase(m, from.ID) {
		r := Ref{ID: ag.ID, Name: ag.Name}
		if cur, ok, err := s.cfg.Positions.PositionOf(ctx, org, ag.ID); err == nil && ok {
			r.Position = cur.Name
		}
		p.Agents = append(p.Agents, r)
	}
	p.Members = personRefs(m, from.Members)
	p.Children = []OfficeRef{}
	for _, c := range m.Children(from.ID) {
		if co, ok := m.Office(c); ok {
			p.Children = append(p.Children, OfficeRef{c, co.Name})
		}
	}
	real := []string{}
	for _, l := range from.Leads {
		if m.IsLead(l, from.ID) && slicesContains(from.Members, l) {
			real = append(real, l)
		}
	}
	p.Leaders = personRefs(m, real)
	for _, k := range keep {
		if slicesContains(real, k) {
			p.KeepLeaders = append(p.KeepLeaders, k)
		}
	}
	if !from.General {
		tp, err := s.cfg.Positions.Transfer(ctx, positions.Actor{Admin: true, Open: true}, from.ID, into.ID, positions.TransferOptions{Folder: p.Folder, DryRun: true})
		if err != nil {
			return p, err
		}
		for _, mv := range tp.Moves {
			p.Positions = append(p.Positions, struct {
				Name      string `json:"name"`
				NewName   string `json:"new_name"`
				Occupants int    `json:"occupants"`
			}{mv.Name, mv.NewName, len(mv.Occupants)})
		}
	}
	if s.cfg.Chart != nil {
		p.Placements, _ = s.cfg.Chart.CountPlacements(ctx, from.ID)
	}
	if notes, err := s.cfg.Offices.NotesOf(ctx, org, from.ID); err == nil {
		p.Notes = notes
	}
	if s.cfg.Drive != nil {
		if f, err := s.cfg.Drive.OfficeFolder(ctx, from.ID); err == nil {
			s.countFiles(ctx, f.Path, 0, &p.Folders, &p.Files)
		}
	}
	if s.cfg.Relocator != nil {
		c, err := s.cfg.Relocator.Count(ctx, org, from.ID)
		if err != nil {
			return p, err
		}
		p.Counts = c
	}
	if s.cfg.Budgets != nil {
		if lim, err := s.cfg.Budgets.DepartmentLimits(ctx, org); err == nil {
			p.Budget = Budget{FromUSD: lim[from.ID], IntoUSD: lim[into.ID]}
		}
	}
	if s.cfg.Rules != nil {
		if v, err := s.cfg.Rules.Get(ctx, org, offices.Viewer{Admin: true}, houserules.ScopeOffice, from.ID); err == nil && strings.TrimSpace(v.Body) != "" {
			p.HouseRules = true
		}
	}
	sort.Slice(p.Agents, func(i, j int) bool { return p.Agents[i].Name < p.Agents[j].Name })
	return p, nil
}

func slicesContains(list []string, s string) bool {
	for _, x := range list {
		if x == s {
			return true
		}
	}
	return false
}

// mergeChecks are the refusals shared by the preview and the change.
func (s *Service) mergeChecks(ctx context.Context, m *offices.Model, a Actor, fromID, intoID string) (offices.Office, offices.Office, error) {
	if !a.Open && !a.Admin {
		return offices.Office{}, offices.Office{}, forbidden("only_direction", "only the direction merges or deletes departments")
	}
	from, err := visible(m, a, fromID, false)
	if err != nil {
		return from, offices.Office{}, err
	}
	into, err := visible(m, a, intoID, false)
	if err != nil {
		return from, into, err
	}
	if from.ID == into.ID {
		return from, into, invalid("same_department", "choose two different departments")
	}
	if from.Visibility == offices.Private {
		return from, into, conflict("private_department", "a private department cannot be merged or deleted: open it first (its history becomes visible to the company)")
	}
	if s.cfg.Chart != nil {
		if n, err := s.cfg.Chart.SubDepartments(ctx, from.ID); err != nil {
			return from, into, err
		} else if n > 0 {
			if _, ok := s.cfg.Chart.(TreeChart); !ok {
				return from, into, conflict("has_subdepartments", "the department has sub-departments: move or delete them first")
			}
		}
	}
	if m.IsAncestor(from.ID, into.ID) {
		return from, into, conflict("into_own_branch", "a department cannot be merged into one of its own sub-departments: choose another destination")
	}
	if s.cfg.Holds != nil {
		// the department itself, the ones above it and the ones under it: a hold anywhere on the branch keeps it where it is
		ids := append(append([]string{from.ID}, m.Ancestors(from.ID)...), m.Descendants(from.ID)...)
		if s.cfg.Holds.Covers(ctx, s.org(ctx), ids...) {
			return from, into, conflict("legal_hold", "the department is under a legal hold: it cannot be merged until the hold is closed")
		}
	}
	// its sub-departments go under the destination: their names must not repeat among the new siblings, the tree must
	// have the room, and an open sub-department does not go under a private destination
	sealed := m.OwnVisibility(into.ID) == offices.Private || m.PrivateAbove(into.ID) != ""
	for _, c := range m.Children(from.ID) {
		co, _ := m.Office(c)
		for _, k := range m.Children(into.ID) {
			if ko, ok := m.Office(k); ok && strings.EqualFold(ko.Name, co.Name) {
				return from, into, conflict("child_name_taken", "%q already exists in %s: rename one of them first", co.Name, into.Name)
			}
		}
		if m.Depth(into.ID)+branchHeight(m, c, 0) > offices.MaxTreeDepth {
			return from, into, conflict("too_deep", "the sub-departments would go deeper than %d levels under %s", offices.MaxTreeDepth, into.Name)
		}
		if sealed && m.OwnVisibility(c) == offices.Open {
			return from, into, conflict("private_into_open_children", "%s is private: close its sub-department %q first (its history becomes sealed)", into.Name, co.Name)
		}
	}
	// the limits of its sub-departments must fit in the limit of the destination (what the department above allows)
	if s.cfg.Budgets != nil && len(m.Children(from.ID)) > 0 {
		if limits, err := s.cfg.Budgets.DepartmentLimits(ctx, s.org(ctx)); err == nil {
			t, after := branch.Tree{}, branch.Tree{}
			for _, o := range m.Offices() {
				if !o.General {
					t[o.ID] = m.Parent(o.ID)
					if o.ID != from.ID {
						after[o.ID] = m.Parent(o.ID)
					}
				}
			}
			for _, c := range m.Children(from.ID) {
				after[c] = into.ID
			}
			next := map[string]float64{}
			for k, v := range limits {
				if k != from.ID {
					next[k] = v
				}
			}
			if viol := branch.NewViolations(t.Violations(limits), after.Violations(next)); len(viol) > 0 {
				e := conflict("budget_over_allocated", "the limits of the sub-departments do not fit in the limit of the destination: lower them first")
				e.Details = map[string]any{"department": viol[0].Department, "limit_usd": viol[0].Limit, "allocated_usd": viol[0].Allocated}
				return from, into, e
			}
		}
	}
	return from, into, nil
}

// branchHeight is how many levels the branch of an office has (an office without children is 1).
func branchHeight(m *offices.Model, id string, hops int) int {
	best := 0
	if hops > 2*offices.MaxTreeDepth {
		return 1
	}
	for _, c := range m.Children(id) {
		best = max(best, branchHeight(m, c, hops+1))
	}
	return best + 1
}

// MergePreview says what merging department `from` into `in.Into` would do.
func (s *Service) MergePreview(ctx context.Context, a Actor, fromID string, in MergeInput) (MergePlan, error) {
	if err := person(a); err != nil {
		return MergePlan{}, err
	}
	org := s.org(ctx)
	ctx = application.WithOrg(ctx, org)
	m, err := s.cfg.Offices.Fresh(ctx, org)
	if err != nil {
		return MergePlan{}, err
	}
	from, into, err := s.mergeChecks(ctx, m, a, fromID, strings.TrimSpace(in.Into))
	if err != nil {
		return MergePlan{}, err
	}
	return s.mergePlan(ctx, org, m, from, into, in.KeepLeaders)
}

// Contents is what a department holds, for the check before deleting it (nothing to merge into yet).
func (s *Service) Contents(ctx context.Context, a Actor, id string) (MergePlan, error) {
	org := s.org(ctx)
	ctx = application.WithOrg(ctx, org)
	m, err := s.cfg.Offices.Fresh(ctx, org)
	if err != nil {
		return MergePlan{}, err
	}
	if _, isOffice := m.Office(id); !isOffice {
		return MergePlan{}, nil // a plain department of the org chart (not turned into an office) holds nothing of ours
	}
	from, err := visible(m, a, id, false)
	if err != nil {
		return MergePlan{}, err
	}
	// the positions of a department that has nowhere to go yet are counted against General's (none): only listed
	p, err := s.mergePlanNoDest(ctx, org, m, from)
	return p, err
}

func (s *Service) mergePlanNoDest(ctx context.Context, org string, m *offices.Model, from offices.Office) (MergePlan, error) {
	p := MergePlan{From: OfficeRef{from.ID, from.Name}, Agents: []Ref{}, Members: personRefs(m, from.Members), Leaders: []Ref{}, KeepLeaders: []string{}}
	for _, ag := range agentsOfBase(m, from.ID) {
		p.Agents = append(p.Agents, Ref{ID: ag.ID, Name: ag.Name})
	}
	if v, err := s.cfg.Positions.List(ctx, positions.Actor{Admin: true, Open: true}, from.ID); err == nil {
		for _, pp := range v.Positions {
			p.Positions = append(p.Positions, struct {
				Name      string `json:"name"`
				NewName   string `json:"new_name"`
				Occupants int    `json:"occupants"`
			}{pp.Name, pp.Name, len(pp.Occupants)})
		}
	}
	if s.cfg.Chart != nil {
		p.Placements, _ = s.cfg.Chart.CountPlacements(ctx, from.ID)
	}
	if n, err := s.cfg.Offices.NotesOf(ctx, org, from.ID); err == nil {
		p.Notes = n
	}
	if s.cfg.Drive != nil {
		if f, err := s.cfg.Drive.OfficeFolder(ctx, from.ID); err == nil {
			s.countFiles(ctx, f.Path, 0, &p.Folders, &p.Files)
		}
	}
	if s.cfg.Relocator != nil {
		c, err := s.cfg.Relocator.Count(ctx, org, from.ID)
		if err != nil {
			return p, err
		}
		p.Counts = c
	}
	if s.cfg.Rules != nil {
		if v, err := s.cfg.Rules.Get(ctx, org, offices.Viewer{Admin: true}, houserules.ScopeOffice, from.ID); err == nil && strings.TrimSpace(v.Body) != "" {
			p.HouseRules = true
		}
	}
	return p, nil
}

// Merge applies the merge of department `fromID` into `in.Into`. Everything it did is audited in one entry.
func (s *Service) Merge(ctx context.Context, a Actor, fromID string, in MergeInput) (MergePlan, error) {
	if err := person(a); err != nil {
		return MergePlan{}, err
	}
	org := s.org(ctx)
	ctx = application.WithOrg(ctx, org)
	m, err := s.cfg.Offices.Fresh(ctx, org)
	if err != nil {
		return MergePlan{}, err
	}
	from, into, err := s.mergeChecks(ctx, m, a, fromID, strings.TrimSpace(in.Into))
	if err != nil {
		return MergePlan{}, err
	}
	plan, err := s.mergePlan(ctx, org, m, from, into, in.KeepLeaders)
	if err != nil || in.DryRun {
		return plan, err
	}
	v := a.viewer()
	retry := func(step string, err error) (MergePlan, error) {
		return plan, fmt.Errorf("the merge stopped at %q (%w); what was already moved stays moved: try again to finish it", step, err)
	}
	// 1. positions, with whoever holds them
	tp, err := s.cfg.Positions.Transfer(ctx, a.pos(), from.ID, into.ID, positions.TransferOptions{Folder: plan.Folder})
	if err != nil {
		return retry("positions", err)
	}
	// 2. agents: configuration and memory go with them
	for _, ag := range plan.Agents {
		if err := s.cfg.Chart.AssignAgent(ctx, ag.ID, into.ID); err != nil {
			return retry("agents", err)
		}
		if err := s.cfg.Offices.SetBaseOffice(ctx, org, v, ag.ID, into.ID); err != nil {
			return retry("agents", err)
		}
	}
	if _, err := s.cfg.Offices.Fresh(ctx, org); err != nil {
		return retry("agents", err)
	}
	if err := s.cfg.Positions.Reseat(ctx, tp.Seated); err != nil {
		return retry("positions", err)
	}
	// 3. people and notes
	ab, err := s.cfg.Offices.AbsorbOffice(ctx, org, v, from.ID, into.ID, plan.KeepLeaders)
	if err != nil {
		return retry("people", err)
	}
	plan.Moved.Members, plan.Moved.Notes = ab.Members, ab.Notes
	if s.cfg.Chart != nil {
		if _, err := s.cfg.Chart.MovePlacements(ctx, from.ID, into.ID); err != nil {
			return retry("people", err)
		}
	}
	// 4. who answers for each moved agent: kept when still valid, else the leader of the new department
	m2, err := s.cfg.Offices.Fresh(ctx, org)
	if err != nil {
		return retry("responsibles", err)
	}
	for _, ag := range plan.Agents {
		if st := m2.ResponsibleOf(ag.ID); st.Missing || st.Deputy {
			if o, ok := m2.Office(into.ID); ok && len(o.Leads) > 0 {
				if _, err := s.cfg.Offices.SetResponsible(ctx, org, v, ag.ID, o.Leads[0]); err != nil {
					return retry("responsibles", err)
				}
			}
		}
	}
	// 5. files: under «De {old}» in the new department's folder
	pathFrom, pathTo := "", ""
	if s.cfg.Drive != nil {
		var err error
		if pathFrom, pathTo, err = s.moveFiles(ctx, from, into, plan.Folder); err != nil {
			return retry("files", err)
		}
	}
	// 6. everything else keyed to the department
	if s.cfg.Relocator != nil {
		if _, err := s.cfg.Relocator.Move(ctx, org, from.ID, into.ID, pathFrom, pathTo); err != nil {
			return retry("work", err)
		}
	}
	// 7. the new department's limit applies; the old one's is dropped; its instructions stay as an archived version
	if s.cfg.Budgets != nil && plan.Budget.FromUSD > 0 {
		if err := s.cfg.Budgets.SetDepartmentLimit(ctx, org, from.ID, 0, a.UserID); err != nil {
			return retry("budget", err)
		}
	}
	if s.cfg.Rules != nil && plan.HouseRules {
		if _, err := s.cfg.Rules.ArchiveInto(ctx, org, v, from.ID, from.Name, into.ID); err != nil {
			return retry("instructions", err)
		}
	}
	// 8. its sub-departments go under the new one (each keeps its own agents, files and memory)
	tc, hasTree := s.cfg.Chart.(TreeChart)
	if hasTree {
		for _, c := range plan.Children {
			if err := tc.Reparent(ctx, c.ID, into.ID); err != nil {
				return retry("sub-departments", err)
			}
		}
		if _, err := s.cfg.Offices.Fresh(ctx, org); err != nil {
			return retry("sub-departments", err)
		}
	}
	// 9. the old department goes: closed when the chart can (restorable for a period, nothing deleted), else deleted
	if hasTree {
		if err := tc.CloseMerged(ctx, from.ID, into.ID); err != nil && !errors.Is(err, domain.ErrNotFound) {
			return retry("closing", err)
		}
		if _, err := s.cfg.Offices.Fresh(ctx, org); err != nil {
			return retry("closing", err)
		}
	} else {
		if err := s.cfg.Offices.Disable(ctx, org, v, from.ID); err != nil && !errors.Is(err, domain.ErrNotFound) {
			return retry("closing", err)
		}
		if err := s.cfg.Chart.DeleteDepartment(ctx, from.ID); err != nil && !errors.Is(err, domain.ErrNotFound) {
			return retry("closing", err)
		}
	}
	plan.Applied = true
	s.audit(ctx, org, a, "office.merged", from.ID, map[string]any{"into": into.ID, "from_name": from.Name, "into_name": into.Name,
		"agents": len(plan.Agents), "positions": len(plan.Positions), "members": ab.Members, "leaders": ab.Leaders, "notes": ab.Notes,
		"files": plan.Files, "children": len(plan.Children), "budget_from": plan.Budget.FromUSD, "budget_into": plan.Budget.IntoUSD, "house_rules": plan.HouseRules, "moved": plan.Counts})
	return plan, nil
}

// moveFiles moves what is in the old department's folder under «De {old}» in the new one's. A department without a
// folder moves nothing. It returns the old and the new path of the moved tree.
func (s *Service) moveFiles(ctx context.Context, from, into offices.Office, name string) (string, string, error) {
	src, err := s.cfg.Drive.OfficeFolder(ctx, from.ID)
	if err != nil {
		return "", "", nil // no folder, nothing to move
	}
	dst, err := s.cfg.Drive.OfficeFolder(ctx, into.ID)
	if err != nil {
		return "", "", fmt.Errorf("the new department has no folder: %w", err)
	}
	target := strings.TrimRight(dst.Path, "/") + "/" + name
	if _, err := s.cfg.Drive.Mkdir(ctx, drive.System(), target); err != nil && !errors.Is(err, domain.ErrConflict) {
		return "", "", err
	}
	l, err := s.cfg.Drive.List(ctx, src.Path)
	if err != nil {
		return "", "", err
	}
	for _, f := range l.Folders {
		if _, err := s.cfg.Drive.MoveFolder(ctx, drive.System(), f.ID, target+"/"+f.Name); err != nil {
			return "", "", err
		}
	}
	for _, f := range l.Files {
		if _, err := s.cfg.Drive.MoveFile(ctx, drive.System(), f.ID, target+"/"+f.Name); err != nil {
			return "", "", err
		}
	}
	return src.Path, target, nil
}

// DeleteDepartment deletes a department. One that still holds agents, people, positions or work needs a destination
// (`into`): the deletion is then a merge into it. Without a destination it answers destination_required with what the
// department holds.
func (s *Service) DeleteDepartment(ctx context.Context, a Actor, id, into string) (MergePlan, error) {
	if err := person(a); err != nil {
		return MergePlan{}, err
	}
	if strings.TrimSpace(into) != "" {
		return s.Merge(ctx, a, id, MergeInput{Into: into})
	}
	if !a.Open && !a.Admin {
		return MergePlan{}, forbidden("only_direction", "only the direction merges or deletes departments")
	}
	p, err := s.Contents(ctx, a, id)
	if err != nil {
		return p, err
	}
	if p.HasContent() {
		return p, &Error{Code: "destination_required", Kind: domain.ErrConflict, Details: p,
			Msg: "the department still has agents, people or work: choose the department they go to"}
	}
	return p, nil
}
