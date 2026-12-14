package positions

import (
	"context"
	"crypto/rand"
	"encoding/hex"
	"errors"
	"log/slog"
	"slices"
	"sort"
	"strings"
	"sync"
	"time"
	"unicode/utf8"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/drive"
	"aiworkforce/backend/internal/offices"
	"aiworkforce/backend/internal/overrides"
	"aiworkforce/backend/internal/roles"
)

// Actor is the person asking. Admin: owner or administrator. Open: the demo without accounts (no people to tell
// apart: everything is visible and manageable, like the rest of the demo).
type Actor struct {
	ID    string
	Admin bool
	Open  bool
}

// SkillInfo is a skill of the library as positions see it.
type SkillInfo struct {
	ID          string `json:"id"`
	Name        string `json:"name"`
	Description string `json:"description"`
	OfficeID    string `json:"office_id"`
}

// Catalog lists the live skills of an organization (every one, the department ones included).
type Catalog interface {
	Skills(ctx context.Context, org string) ([]SkillInfo, error)
}

// Folders knows the drive side of a department: its bounds and whether a folder exists.
type Folders interface {
	Bounds(ctx context.Context, org, officeID string) (Bounds, error)
	FolderExists(ctx context.Context, org, path string) (bool, error)
}

// Config wires the service.
type Config struct {
	Store Store
	// Model is the offices model (departments, members, responsibles, the office of each agent).
	Model func(ctx context.Context, org string) (*offices.Model, error)
	// Skills (optional): without it a position carries no skills.
	Skills Catalog
	// Folders (optional): without it a position carries no library.
	Folders Folders
	// Audit records every change (nil = none).
	Audit func(ctx context.Context, org, actor, action, id string, d map[string]any)
	OrgID string
	Now   func() time.Time
	Log   *slog.Logger
}

// AgentOps is what the positions need from the agents: to read one and to give a newly seated occupant its level and
// tone (the level goes through the trust ladder: ceiling, controls, audit). Optional: without it the limits still bind
// at runtime (application.PositionLimitsFunc) but no level or tone is written when somebody sits down.
type AgentOps interface {
	GetAgent(ctx context.Context, org, id string) (domain.Agent, error)
	SetLevel(ctx context.Context, org, agentID, autonomy, actor string) error
	SetTone(ctx context.Context, org, agentID, tone string) error
}

// Service is the positions use-case layer.
type Service struct {
	cfg   Config
	ops   AgentOps
	ovr   overrides.Store
	below LevelBelow
	locks sync.Map // org -> *sync.Mutex: changes of one organization run one at a time (a change cuts its subordinates)
}

// New builds the service.
func New(cfg Config) *Service {
	if cfg.Log == nil {
		cfg.Log = slog.Default()
	}
	return &Service{cfg: cfg}
}

// SetAgentOps binds the agents (wiring: they exist after the positions).
func (s *Service) SetAgentOps(o AgentOps) { s.ops = o }

// SetOverrides binds the own values of the agents: those are left alone when the position changes a value.
func (s *Service) SetOverrides(o overrides.Store) { s.ovr = o }

// LevelBelow gives the level an agent inherits when its position says nothing: its department's, else the
// company's or its specialty's ("" = unknown).
type LevelBelow func(ctx context.Context, org, officeID string, a domain.Agent) string

// SetLevelBelow binds the department defaults (wiring: they are built after the positions).
func (s *Service) SetLevelBelow(f LevelBelow) { s.below = f }

func (s *Service) org(ctx context.Context) string { return application.OrgFrom(ctx, s.cfg.OrgID) }

func (s *Service) now() time.Time {
	if s.cfg.Now != nil {
		return s.cfg.Now().UTC()
	}
	return time.Now().UTC()
}

func (s *Service) lock(org string) func() {
	m, _ := s.locks.LoadOrStore(org, &sync.Mutex{})
	mu := m.(*sync.Mutex)
	mu.Lock()
	return mu.Unlock
}

func (s *Service) audit(ctx context.Context, org string, a Actor, action, id string, d map[string]any) {
	if s.cfg.Audit != nil {
		s.cfg.Audit(ctx, org, a.ID, action, id, d)
	}
}

func newID() string {
	b := make([]byte, 8)
	_, _ = rand.Read(b)
	return "pos_" + hex.EncodeToString(b)
}

// ---- who sees and who manages ----

func (s *Service) model(ctx context.Context, org string) (*offices.Model, error) {
	if s.cfg.Model == nil {
		return nil, forbidden("office_unavailable", "departments are not available")
	}
	m, err := s.cfg.Model(ctx, org)
	if err != nil || m == nil {
		return nil, forbidden("office_unavailable", "the departments cannot be read right now; try again")
	}
	return m, nil
}

// office loads a department the actor may look at: General is not a department, and a private one answers as if it
// did not exist to whoever is not a member (administrators included, D3).
func (s *Service) office(ctx context.Context, org string, a Actor, officeID string) (*offices.Model, offices.Office, error) {
	m, err := s.model(ctx, org)
	if err != nil {
		return nil, offices.Office{}, err
	}
	o, ok := m.Office(officeID)
	if !ok || o.General {
		return nil, offices.Office{}, notFound("department not found")
	}
	// the structure of a private department (its positions) is managed by the direction and its leaders; its content
	// stays sealed (D3)
	if !a.Open && o.Visibility == offices.Private && !m.IsMember(a.ID, officeID) && !m.CanAdminister(offices.Viewer{UserID: a.ID, Admin: a.Admin}, officeID) {
		return nil, offices.Office{}, notFound("department not found")
	}
	return m, o, nil
}

// canManage: administrators and the responsibles of the department (the demo: everybody).
func canManage(m *offices.Model, a Actor, officeID string) bool {
	return a.Open || a.Admin || m.IsLead(a.ID, officeID)
}

// person: only people change positions; an agent, a token or the platform never does.
func person(a Actor) error {
	if a.Open || application.PersonID(a.ID) != "" {
		return nil
	}
	return forbidden("humans_only", "only a person changes positions")
}

func (s *Service) manage(ctx context.Context, org string, a Actor, officeID string) (*offices.Model, offices.Office, error) {
	if err := person(a); err != nil {
		return nil, offices.Office{}, err
	}
	m, o, err := s.office(ctx, org, a, officeID)
	if err != nil {
		return nil, o, err
	}
	if !canManage(m, a, officeID) {
		return nil, o, forbidden("forbidden", "only an administrator or the responsible of the department changes its positions")
	}
	return m, o, nil
}

func (s *Service) bounds(ctx context.Context, org, officeID string) (Bounds, error) {
	if s.cfg.Folders == nil {
		return Bounds{Shared: "/" + drive.RootShared}, nil
	}
	b, err := s.cfg.Folders.Bounds(ctx, org, officeID)
	if err != nil {
		return Bounds{}, err
	}
	if b.Shared == "" {
		b.Shared = "/" + drive.RootShared
	}
	return b, nil
}

// ---- listing ----

// AgentRef is an agent of the department and the position it holds ("" none).
type AgentRef struct {
	ID         string `json:"id"`
	Name       string `json:"name"`
	PositionID string `json:"position_id"`
}

// OfficeView is the "Puestos" screen of a department.
type OfficeView struct {
	Office    offices.Office
	CanManage bool
	Positions []Position
	Agents    []AgentRef
	Skills    []SkillInfo
	Bounds    Bounds
}

// agentsOf lists the agents of a department.
func agentsOf(m *offices.Model, officeID string) []offices.AgentRef {
	var out []offices.AgentRef
	for _, a := range m.Agents() {
		if m.Agent(a.ID).OfficeID == officeID {
			out = append(out, a)
		}
	}
	return out
}

// valid keeps the assignments still in force: the agent is in the department it got the position in.
func valid(m *offices.Model, as []Assignment, byID map[string]Position) map[string]string {
	out := map[string]string{}
	for _, x := range as {
		p, ok := byID[x.PositionID]
		if ok && m.Agent(x.AgentID).OfficeID == x.OfficeID && p.OfficeID == x.OfficeID {
			out[x.AgentID] = x.PositionID
		}
	}
	return out
}

func (s *Service) positionsOf(ctx context.Context, org string, m *offices.Model, officeID string) ([]Position, map[string]string, error) {
	ps, err := s.cfg.Store.ListPositions(ctx, org, officeID)
	if err != nil {
		return nil, nil, err
	}
	as, err := s.cfg.Store.ListAssignments(ctx, org)
	if err != nil {
		return nil, nil, err
	}
	byID := map[string]Position{}
	for _, p := range ps {
		byID[p.ID] = p
	}
	held := valid(m, as, byID)
	for i := range ps {
		ps[i].Occupants = []string{}
		for agent, pid := range held {
			if pid == ps[i].ID {
				ps[i].Occupants = append(ps[i].Occupants, agent)
			}
		}
		sort.Strings(ps[i].Occupants)
	}
	return ps, held, nil
}

// skillsFor lists the skills a position of the department may carry: the company's and the department's own.
func (s *Service) skillsFor(ctx context.Context, org, officeID string) ([]SkillInfo, error) {
	if s.cfg.Skills == nil {
		return []SkillInfo{}, nil
	}
	all, err := s.cfg.Skills.Skills(ctx, org)
	if err != nil {
		return nil, err
	}
	out := []SkillInfo{}
	for _, sk := range all {
		if sk.OfficeID == "" || sk.OfficeID == officeID {
			out = append(out, sk)
		}
	}
	sort.Slice(out, func(i, j int) bool { return out[i].Name < out[j].Name })
	return out, nil
}

// List is the positions screen of a department.
func (s *Service) List(ctx context.Context, a Actor, officeID string) (OfficeView, error) {
	org := s.org(ctx)
	m, o, err := s.office(ctx, org, a, officeID)
	if err != nil {
		return OfficeView{}, err
	}
	ps, held, err := s.positionsOf(ctx, org, m, officeID)
	if err != nil {
		return OfficeView{}, err
	}
	v := OfficeView{Office: o, CanManage: canManage(m, a, officeID) && person(a) == nil, Positions: ps, Agents: []AgentRef{}}
	for _, ag := range agentsOf(m, officeID) {
		v.Agents = append(v.Agents, AgentRef{ID: ag.ID, Name: ag.Name, PositionID: held[ag.ID]})
	}
	if v.Skills, err = s.skillsFor(ctx, org, officeID); err != nil {
		return OfficeView{}, err
	}
	if v.Bounds, err = s.bounds(ctx, org, officeID); err != nil {
		return OfficeView{}, err
	}
	if v.Bounds.SharedIn == nil {
		v.Bounds.SharedIn = []string{}
	}
	return v, nil
}

// ---- create, change, delete ----

// Input is what a person writes on a position.
type Input struct {
	Name      string   `json:"name"`
	ReportsTo string   `json:"reports_to"`
	Skills    []string `json:"skills"`
	Library   []Folder `json:"library"`
	Template  string   `json:"template"`
	// The fields below are optional: omitted (null) keeps what the position has (none, when it is created).
	Capacity           *int     `json:"capacity"`
	SuggestedSpecialty *string  `json:"suggested_specialty"`
	AutonomyCeiling    *string  `json:"autonomy_ceiling"`
	SpendCapUSD        *float64 `json:"spend_cap_usd"`
	DefaultLevel       *string  `json:"default_level"`
	DefaultTone        *string  `json:"default_tone"`
}

// normalize validates an input against the department and returns the position to store (without ids or dates).
func (s *Service) normalize(ctx context.Context, org, officeID, selfID string, in Input, all []Position, b Bounds) (Position, error) {
	p := Position{OfficeID: officeID, Name: strings.TrimSpace(in.Name), ReportsTo: strings.TrimSpace(in.ReportsTo), Template: strings.TrimSpace(in.Template)}
	if p.Name == "" {
		return p, invalid("name_required", "a position needs a name")
	}
	if utf8.RuneCountInString(p.Name) > MaxName {
		return p, invalid("name_too_long", "the name is too long")
	}
	for _, x := range all {
		if x.ID != selfID && strings.EqualFold(x.Name, p.Name) {
			return p, invalid("name_taken", "the department already has a position with that name")
		}
	}
	if !validTemplate(p.Template) {
		return p, invalid("template_invalid", "unknown template")
	}
	// the superior: another position of the same department, never itself nor one of its own subordinates
	if p.ReportsTo != "" {
		byID := map[string]Position{}
		for _, x := range all {
			byID[x.ID] = x
		}
		if _, ok := byID[p.ReportsTo]; !ok || p.ReportsTo == selfID {
			return p, invalid("reports_to_invalid", "the superior must be another position of the same department")
		}
		for id, n := p.ReportsTo, 0; id != "" && n <= len(all); n++ {
			if id == selfID {
				return p, invalid("cycle", "a position cannot report to one of its own subordinates")
			}
			id = byID[id].ReportsTo
		}
	}
	// skills: the company's or this department's
	if len(in.Skills) > MaxSkills {
		return p, invalid("too_many_skills", "a position carries at most %d skills", MaxSkills)
	}
	p.Skills = []string{}
	if len(in.Skills) > 0 {
		allowed, err := s.skillsFor(ctx, org, officeID)
		if err != nil {
			return p, err
		}
		for _, id := range in.Skills {
			id = strings.TrimSpace(id)
			if slices.Contains(p.Skills, id) {
				continue
			}
			// a skill of another department answers like one that does not exist (D3: it is not revealed)
			if !slices.ContainsFunc(allowed, func(x SkillInfo) bool { return x.ID == id }) {
				return p, invalid("skill_invalid", "a skill of the position does not exist or belongs to another department")
			}
			p.Skills = append(p.Skills, id)
		}
		sort.Strings(p.Skills)
	}
	// library: inside the department, /Shared or what is shared with it (read only there)
	if len(in.Library) > MaxFolders {
		return p, invalid("too_many_folders", "a library has at most %d folders", MaxFolders)
	}
	p.Library = []Folder{}
	for _, f := range in.Library {
		c, err := drive.CleanPath(f.Path)
		if err != nil || c == "/" {
			return p, invalid("folder_invalid", "a folder of the library is not valid")
		}
		level := strings.ToLower(strings.TrimSpace(f.Level))
		if level != LevelNone && level != LevelRead && level != LevelEdit {
			return p, invalid("folder_invalid", "a folder level must be read, edit or none")
		}
		switch b.Within(c) {
		case "":
			return p, invalid("folder_outside", "the library can only hold folders of the department, /Shared or shared with the department")
		case kindSharedIn:
			if level == LevelEdit {
				return p, invalid("folder_level_invalid", "what another department shares can only be read")
			}
		}
		if slices.ContainsFunc(p.Library, func(x Folder) bool { return strings.EqualFold(x.Path, c) }) {
			return p, invalid("folder_invalid", "a folder appears twice in the library")
		}
		if s.cfg.Folders == nil {
			return p, invalid("folder_invalid", "folders are not available")
		}
		ok, err := s.cfg.Folders.FolderExists(ctx, org, c)
		if err != nil {
			return p, err
		}
		if !ok {
			return p, invalid("folder_invalid", "a folder of the library does not exist")
		}
		p.Library = append(p.Library, Folder{Path: c, Level: level})
	}
	sort.SliceStable(p.Library, func(i, j int) bool {
		if di, dj := depth(p.Library[i].Path), depth(p.Library[j].Path); di != dj {
			return di < dj
		}
		return strings.ToLower(p.Library[i].Path) < strings.ToLower(p.Library[j].Path)
	})
	return p, nil
}

func exceedsErr(ex Excess) error {
	return &Error{Code: "exceeds_superior", Kind: domain.ErrInvalid, Msg: "a position cannot have more than the position it reports to", Details: ex}
}

// cascade cuts the subordinates (and theirs) of a changed position to what it now has. It returns the positions that
// change and what each loses.
func cascade(all []Position, root Position, b Bounds) ([]Position, Impact) {
	byID := map[string]Position{root.ID: root}
	kids := map[string][]Position{}
	for _, p := range all {
		if p.ID != root.ID {
			byID[p.ID] = p
			kids[p.ReportsTo] = append(kids[p.ReportsTo], p)
		}
	}
	imp := Impact{Changed: []Change{}}
	var changed []Position
	queue := []Position{root}
	for n := 0; len(queue) > 0 && n <= len(all); n++ {
		sup := queue[0]
		queue = queue[1:]
		for _, c := range kids[sup.ID] {
			if Exceeds(sup.Package(), c.Package(), b).Empty() {
				continue
			}
			pkg, lostSkills, lostFolders := Clamp(sup.Package(), c.Package(), b)
			ch := Change{PositionID: c.ID, Name: c.Name, SkillsRemoved: lostSkills, Folders: lostFolders}
			if pkg.AutonomyCeiling != c.AutonomyCeiling {
				ch.CeilingFrom, ch.CeilingTo = c.AutonomyCeiling, pkg.AutonomyCeiling
			}
			if pkg.SpendCapUSD != c.SpendCapUSD {
				ch.SpendFrom, ch.SpendTo = c.SpendCapUSD, pkg.SpendCapUSD
			}
			c.Skills, c.Library, c.AutonomyCeiling, c.SpendCapUSD = pkg.Skills, pkg.Library, pkg.AutonomyCeiling, pkg.SpendCapUSD
			if c.AutonomyCeiling != "" && roles.AutonomyRank(c.DefaultLevel) > roles.AutonomyRank(c.AutonomyCeiling) {
				c.DefaultLevel = c.AutonomyCeiling // a starting level never passes the ceiling
			}
			changed = append(changed, c)
			imp.Changed = append(imp.Changed, ch)
			queue = append(queue, c)
		}
	}
	return changed, imp
}

// Create adds a position to a department. A position that reports to another must fit inside it.
func (s *Service) Create(ctx context.Context, a Actor, officeID string, in Input) (Position, error) {
	org := s.org(ctx)
	defer s.lock(org)()
	if _, _, err := s.manage(ctx, org, a, officeID); err != nil {
		return Position{}, err
	}
	all, err := s.cfg.Store.ListPositions(ctx, org, officeID)
	if err != nil {
		return Position{}, err
	}
	if len(all) >= MaxPositionsPerOffice {
		return Position{}, invalid("too_many", "a department has at most %d positions", MaxPositionsPerOffice)
	}
	b, err := s.bounds(ctx, org, officeID)
	if err != nil {
		return Position{}, err
	}
	p, err := s.normalize(ctx, org, officeID, "", in, all, b)
	if err != nil {
		return Position{}, err
	}
	if err := applyInput(a, in, Position{}, &p, all); err != nil {
		return Position{}, err
	}
	if p.ReportsTo != "" {
		sup := find(all, p.ReportsTo)
		if ex := Exceeds(sup.Package(), p.Package(), b); !ex.Empty() {
			return Position{}, exceedsErr(ex)
		}
	}
	now := s.now()
	p.ID, p.CreatedBy, p.CreatedAt, p.UpdatedBy, p.UpdatedAt = newID(), a.ID, now, a.ID, now
	if err := s.cfg.Store.SavePositions(ctx, org, []Position{p}); err != nil {
		return Position{}, err
	}
	s.audit(ctx, org, a, "position.created", p.ID, map[string]any{"office_id": officeID, "name": p.Name, "reports_to": p.ReportsTo,
		"template": p.Template, "skills": p.Skills, "library": p.Library, "capacity": p.Capacity, "suggested_specialty": p.SuggestedSpecialty,
		"autonomy_ceiling": p.AutonomyCeiling, "spend_cap_usd": p.SpendCapUSD, "default_level": p.DefaultLevel, "default_tone": p.DefaultTone})
	p.Occupants = []string{}
	return p, nil
}

func find(all []Position, id string) Position {
	for _, p := range all {
		if p.ID == id {
			return p
		}
	}
	return Position{}
}

// planned is a change of a position, validated and not yet saved.
type planned struct {
	p, cur  Position
	all     []Position
	changed []Position
	imp     Impact
}

// prepare validates a change of a position against its department and works out what it cuts below it.
func (s *Service) prepare(ctx context.Context, org string, a Actor, officeID, id string, in Input) (planned, error) {
	m, _, err := s.manage(ctx, org, a, officeID)
	if err != nil {
		return planned{}, err
	}
	all, _, err := s.positionsOf(ctx, org, m, officeID)
	if err != nil {
		return planned{}, err
	}
	cur := find(all, id)
	if cur.ID == "" {
		return planned{}, notFound("position not found")
	}
	b, err := s.bounds(ctx, org, officeID)
	if err != nil {
		return planned{}, err
	}
	p, err := s.normalize(ctx, org, officeID, id, in, all, b)
	if err != nil {
		return planned{}, err
	}
	if err := applyInput(a, in, cur, &p, all); err != nil {
		return planned{}, err
	}
	if p.Capacity > 0 && len(cur.Occupants) > p.Capacity {
		return planned{}, conflict("capacity_below_occupants", "the position has %d holders: move some before lowering its capacity", len(cur.Occupants))
	}
	if p.ReportsTo != "" {
		if ex := Exceeds(find(all, p.ReportsTo).Package(), p.Package(), b); !ex.Empty() {
			return planned{}, exceedsErr(ex)
		}
	}
	if in.Template == "" {
		p.Template = cur.Template // a template marks where a position came from; editing it keeps the mark
	}
	p.ID, p.CreatedBy, p.CreatedAt, p.UpdatedBy, p.UpdatedAt = cur.ID, cur.CreatedBy, cur.CreatedAt, a.ID, s.now()
	changed, imp := cascade(all, p, b)
	p.Occupants = cur.Occupants
	return planned{p: p, cur: cur, all: all, changed: changed, imp: imp}, nil
}

// after is the positions of the department as they will be once the change is saved.
func (pl planned) after() []Position {
	now := make([]Position, 0, len(pl.all))
	for _, x := range pl.all {
		switch {
		case x.ID == pl.p.ID:
			x = pl.p
			x.Occupants = pl.cur.Occupants
		default:
			if i := slices.IndexFunc(pl.changed, func(c Position) bool { return c.ID == x.ID }); i >= 0 {
				occ := x.Occupants
				x = pl.changed[i]
				x.Occupants = occ
			}
		}
		now = append(now, x)
	}
	return now
}

// Update changes a position. It must still fit inside its superior; its subordinates are cut to what it now has
// (Impact says what each loses). With dryRun nothing is saved: the screen asks before cutting. The agents that hold
// it follow a changed starting level or tone unless they have an own value (AgentImpact says who).
func (s *Service) Update(ctx context.Context, a Actor, officeID, id string, in Input, dryRun bool) (Position, Impact, error) {
	org := s.org(ctx)
	defer s.lock(org)()
	pl, err := s.prepare(ctx, org, a, officeID, id, in)
	if err != nil {
		return Position{}, Impact{}, err
	}
	p, cur, changed, imp := pl.p, pl.cur, pl.changed, pl.imp
	if dryRun {
		return p, imp, nil
	}
	save := append([]Position{p}, changed...)
	for i := range save {
		save[i].Occupants = nil
		if i > 0 {
			save[i].UpdatedBy, save[i].UpdatedAt = a.ID, p.UpdatedAt
		}
	}
	if err := s.cfg.Store.SavePositions(ctx, org, save); err != nil {
		return Position{}, Impact{}, err
	}
	s.audit(ctx, org, a, "position.updated", p.ID, map[string]any{"office_id": officeID, "name": p.Name, "reports_to": p.ReportsTo,
		"skills": p.Skills, "library": p.Library, "subordinates_cut": len(imp.Changed), "capacity": p.Capacity, "suggested_specialty": p.SuggestedSpecialty,
		"autonomy_ceiling": p.AutonomyCeiling, "spend_cap_usd": p.SpendCapUSD, "default_level": p.DefaultLevel, "default_tone": p.DefaultTone})
	for _, c := range imp.Changed {
		s.audit(ctx, org, a, "position.cut", c.PositionID, map[string]any{"office_id": officeID, "name": c.Name, "because_of": p.ID,
			"skills_removed": c.SkillsRemoved, "folders": c.Folders, "ceiling_to": c.CeilingTo, "spend_to": c.SpendTo})
	}
	now := pl.after()
	followers := s.agentImpact(ctx, org, pl, now) // before the ceiling reaches the occupants: it says who followed what
	if p.AutonomyCeiling != cur.AutonomyCeiling || len(imp.Changed) > 0 { // a lowered ceiling reaches whoever already sits there
		s.settleAll(ctx, org, a, now)
	}
	s.followInherited(ctx, org, a, pl, followers)
	return p, imp, nil
}

// AgentImpact says what a change of a position does to the agents that hold it (and to the ones of the positions it
// cuts): who follows the new starting level or tone, who keeps an own value and who a lowered ceiling forces down.
// Nothing is saved.
func (s *Service) AgentImpact(ctx context.Context, a Actor, officeID, id string, in Input) (overrides.Impact, error) {
	org := s.org(ctx)
	pl, err := s.prepare(ctx, org, a, officeID, id, in)
	if err != nil {
		return overrides.Impact{}, err
	}
	return s.agentImpact(ctx, org, pl, pl.after()), nil
}

// MoveNone is the destination "no position" of the holders of a deleted position.
const MoveNone = "none"

// DeleteOptions says where the holders of a deleted position go: MoveTo is another position of the same department
// or MoveNone ("sin puesto"); "" means nobody chose yet (refused when the position has holders). DryRun only reports.
type DeleteOptions struct {
	MoveTo string
	DryRun bool
}

// DeleteImpact is what deleting a position does to its holders: where they go and what they stop having (the skills
// and folders that came from the position and the destination does not give).
type DeleteImpact struct {
	Occupants     []string     `json:"occupants"`
	MoveTo        string       `json:"move_to"`
	MoveToName    string       `json:"move_to_name"`
	SkillsRemoved []string     `json:"skills_removed"`
	Folders       []FolderLoss `json:"folders"`
	// Reparented are the positions that reported to the deleted one and now report to its superior.
	Reparented []string `json:"reparented"`
}

// Delete removes a position: its subordinates report to its superior (they already fit inside it) and the agents
// that held it go to the chosen position of the department or to none (a position with holders cannot be deleted
// without choosing). It returns what the holders lose; with DryRun nothing changes.
func (s *Service) Delete(ctx context.Context, a Actor, officeID, id string, opt DeleteOptions) (DeleteImpact, error) {
	org := s.org(ctx)
	defer s.lock(org)()
	m, _, err := s.manage(ctx, org, a, officeID)
	if err != nil {
		return DeleteImpact{}, err
	}
	all, _, err := s.positionsOf(ctx, org, m, officeID)
	if err != nil {
		return DeleteImpact{}, err
	}
	p := find(all, id)
	if p.ID == "" {
		return DeleteImpact{}, notFound("position not found")
	}
	imp := DeleteImpact{Occupants: p.Occupants, MoveTo: strings.TrimSpace(opt.MoveTo), SkillsRemoved: []string{}, Folders: []FolderLoss{}, Reparented: []string{}}
	for _, c := range all {
		if c.ReportsTo == id {
			imp.Reparented = append(imp.Reparented, c.Name)
		}
	}
	var dest Package
	if len(p.Occupants) > 0 {
		switch imp.MoveTo {
		case "":
			return imp, &Error{Code: "destination_required", Kind: domain.ErrInvalid, Msg: "choose where the holders go", Details: imp}
		case MoveNone:
		default:
			d := find(all, imp.MoveTo)
			if d.ID == "" || d.ID == id {
				return imp, invalid("destination_invalid", "the destination must be another position of the same department")
			}
			dest, imp.MoveToName = d.Package(), d.Name
			if d.Capacity > 0 && len(d.Occupants)+len(p.Occupants) > d.Capacity {
				return imp, fullErr(d) // the holders do not fit in the destination
			}
		}
		b, err := s.bounds(ctx, org, officeID)
		if err != nil {
			return imp, err
		}
		_, removed, losses := Clamp(dest, p.Package(), b)
		imp.SkillsRemoved, imp.Folders = removed, losses
	}
	if opt.DryRun {
		return imp, nil
	}
	if len(p.Occupants) > 0 && imp.MoveTo != MoveNone {
		for _, agent := range p.Occupants {
			if err := s.cfg.Store.SetAssignment(ctx, org, Assignment{AgentID: agent, PositionID: imp.MoveTo, OfficeID: officeID, AssignedBy: a.ID, AssignedAt: s.now()}); err != nil {
				return imp, err
			}
		}
	}
	if err := s.cfg.Store.DeletePosition(ctx, org, id); err != nil {
		if errors.Is(err, domain.ErrNotFound) {
			return imp, notFound("position not found")
		}
		return imp, err
	}
	s.audit(ctx, org, a, "position.deleted", id, map[string]any{"office_id": officeID, "name": p.Name, "occupants": p.Occupants,
		"move_to": imp.MoveTo, "skills_removed": imp.SkillsRemoved, "folders": imp.Folders})
	return imp, nil
}

// Templates proposes the starter positions of a department; the subordinates' proposal is already cut to the
// department's manager (the first position made from the manager template, or the first one at the top).
func (s *Service) Templates(ctx context.Context, a Actor, officeID string) ([]Template, error) {
	org := s.org(ctx)
	if _, _, err := s.office(ctx, org, a, officeID); err != nil {
		return nil, err
	}
	all, err := s.cfg.Store.ListPositions(ctx, org, officeID)
	if err != nil {
		return nil, err
	}
	b, err := s.bounds(ctx, org, officeID)
	if err != nil {
		return nil, err
	}
	allowed, err := s.skillsFor(ctx, org, officeID)
	if err != nil {
		return nil, err
	}
	ids := func(names []string) []string {
		out := []string{}
		for _, n := range names {
			if i := slices.IndexFunc(allowed, func(x SkillInfo) bool { return x.Name == n }); i >= 0 {
				out = append(out, allowed[i].ID)
			}
		}
		sort.Strings(out)
		return out
	}
	var boss Position
	for _, p := range all {
		if p.Template == TemplateManager {
			boss = p
			break
		}
	}
	if boss.ID == "" {
		for _, p := range all {
			if p.ReportsTo == "" {
				boss = p
				break
			}
		}
	}
	out := []Template{}
	for _, k := range templateKeys {
		t := Template{Key: k, Proposal: starter(k, b, ids)}
		if k != TemplateManager && boss.ID != "" {
			t.ReportsTo = boss.ID
			if !Exceeds(boss.Package(), t.Proposal, b).Empty() {
				t.Proposal, _, _ = Clamp(boss.Package(), t.Proposal, b)
			}
		}
		out = append(out, t)
	}
	return out, nil
}

// ---- who holds a position ----

// AgentView is "Su puesto" of an agent.
type AgentView struct {
	Position   *Position  `json:"position"`
	OfficeID   string     `json:"office_id"`
	OfficeName string     `json:"office_name"`
	CanManage  bool       `json:"can_manage"`
	Positions  []Position `json:"positions"`
}

// agent loads an agent the actor may look at: an agent of a private department answers as if it did not exist to
// whoever is not a member.
func (s *Service) agent(ctx context.Context, org string, a Actor, agentID string) (*offices.Model, string, error) {
	m, err := s.model(ctx, org)
	if err != nil {
		return nil, "", err
	}
	if !slices.ContainsFunc(m.Agents(), func(x offices.AgentRef) bool { return x.ID == agentID }) {
		return nil, "", notFound("agent not found")
	}
	if !a.Open && !m.CanSeeAgent(offices.Viewer{UserID: a.ID, Admin: a.Admin}, agentID) {
		return nil, "", notFound("agent not found")
	}
	return m, m.Agent(agentID).OfficeID, nil
}

// Agent is the position of an agent and the positions of its department.
func (s *Service) Agent(ctx context.Context, a Actor, agentID string) (AgentView, error) {
	org := s.org(ctx)
	m, office, err := s.agent(ctx, org, a, agentID)
	if err != nil {
		return AgentView{}, err
	}
	v := AgentView{OfficeID: office, Positions: []Position{}}
	o, ok := m.Office(office)
	if !ok || o.General {
		return v, nil // General is not a department: no positions
	}
	v.OfficeName, v.CanManage = o.Name, canManage(m, a, office) && person(a) == nil
	ps, held, err := s.positionsOf(ctx, org, m, office)
	if err != nil {
		return AgentView{}, err
	}
	v.Positions = ps
	if pid := held[agentID]; pid != "" {
		p := find(ps, pid)
		v.Position = &p
	}
	return v, nil
}

// Assign gives an agent a position of its own department (one per agent: it replaces the one it had).
func (s *Service) Assign(ctx context.Context, a Actor, agentID, positionID string) error {
	return s.assign(ctx, a, agentID, positionID, false)
}

// AssignNew seats an agent that has just been hired: besides holding the position it starts with the position's
// level and tone (never above the ceiling). The hire calls it; moving an existing agent never raises what it has.
func (s *Service) AssignNew(ctx context.Context, a Actor, agentID, positionID string) error {
	return s.assign(ctx, a, agentID, positionID, true)
}

func (s *Service) assign(ctx context.Context, a Actor, agentID, positionID string, fresh bool) error {
	org := s.org(ctx)
	defer s.lock(org)()
	m, office, err := s.agent(ctx, org, a, agentID)
	if err != nil {
		return err
	}
	p, err := s.cfg.Store.GetPosition(ctx, org, positionID)
	if errors.Is(err, domain.ErrNotFound) {
		return notFound("position not found")
	}
	if err != nil {
		return err
	}
	if _, _, err := s.manage(ctx, org, a, p.OfficeID); err != nil {
		return err
	}
	if p.OfficeID != office {
		return invalid("position_other_office", "an agent can only hold a position of its own department")
	}
	all, _, err := s.positionsOf(ctx, org, m, office)
	if err != nil {
		return err
	}
	cur := find(all, p.ID)
	if cur.ID == "" {
		return notFound("position not found")
	}
	if full(cur, agentID) {
		return fullErr(cur)
	}
	prev := ""
	if x, err := s.cfg.Store.AssignmentOf(ctx, org, agentID); err == nil {
		prev = x.PositionID
	}
	if err := s.cfg.Store.SetAssignment(ctx, org, Assignment{AgentID: agentID, PositionID: p.ID, OfficeID: office, AssignedBy: a.ID, AssignedAt: s.now()}); err != nil {
		return err
	}
	s.audit(ctx, org, a, "position.assigned", p.ID, map[string]any{"office_id": office, "agent_id": agentID, "name": p.Name, "previous": prev})
	s.settle(ctx, org, a, agentID, cur, chainLimits(all, cur), fresh)
	return nil
}

// Unassign leaves an agent without a position (it keeps what its trade and its own rules give it).
func (s *Service) Unassign(ctx context.Context, a Actor, agentID string) error {
	org := s.org(ctx)
	defer s.lock(org)()
	_, office, err := s.agent(ctx, org, a, agentID)
	if err != nil {
		return err
	}
	x, err := s.cfg.Store.AssignmentOf(ctx, org, agentID)
	if errors.Is(err, domain.ErrNotFound) {
		return nil
	}
	if err != nil {
		return err
	}
	// whoever manages the department the agent is in now decides (an agent that moved already lost it at runtime)
	if _, _, err := s.manage(ctx, org, a, office); err != nil {
		return err
	}
	if err := s.cfg.Store.DeleteAssignment(ctx, org, agentID); err != nil {
		return err
	}
	s.audit(ctx, org, a, "position.unassigned", x.PositionID, map[string]any{"office_id": x.OfficeID, "agent_id": agentID})
	return nil
}

// ---- runtime: what the position gives the agent right now ----

// PositionOf is the position an agent holds right now. An agent moved to another department loses it here, at once
// (the assignment is removed and audited). Without departments (no model) nothing is held. An error means "unknown":
// callers fail closed.
func (s *Service) PositionOf(ctx context.Context, org, agentID string) (Position, bool, error) {
	x, err := s.cfg.Store.AssignmentOf(ctx, org, agentID)
	if errors.Is(err, domain.ErrNotFound) {
		return Position{}, false, nil
	}
	if err != nil {
		return Position{}, false, err
	}
	if s.cfg.Model == nil {
		return Position{}, false, nil
	}
	m, err := s.cfg.Model(ctx, org)
	if err != nil || m == nil {
		return Position{}, false, errors.Join(errors.New("positions: offices model unavailable"), err)
	}
	if m.Agent(agentID).OfficeID != x.OfficeID {
		if err := s.cfg.Store.DeleteAssignment(ctx, org, agentID); err == nil {
			s.audit(ctx, org, Actor{ID: "system"}, "position.unassigned", x.PositionID, map[string]any{"office_id": x.OfficeID, "agent_id": agentID, "reason": "moved_department"})
		}
		return Position{}, false, nil
	}
	p, err := s.cfg.Store.GetPosition(ctx, org, x.PositionID)
	if errors.Is(err, domain.ErrNotFound) {
		return Position{}, false, nil
	}
	if err != nil {
		return Position{}, false, err
	}
	if p.OfficeID != x.OfficeID {
		return Position{}, false, nil
	}
	return p, true, nil
}

// AgentLibrary implements drive.AgentLibraries: the library of the agent's position (none = no library).
func (s *Service) AgentLibrary(ctx context.Context, org, agentID string) (drive.Library, error) {
	p, ok, err := s.PositionOf(ctx, org, agentID)
	if err != nil || !ok {
		return drive.Library{}, err
	}
	lib := drive.Library{PositionID: p.ID, PositionName: p.Name}
	for _, f := range p.Library {
		lib.Rules = append(lib.Rules, drive.LibraryRule{Path: f.Path, Level: f.Level})
	}
	return lib, nil
}

// PositionSkills is the name and the skills of the agent's position (skills.Config.PositionSkills).
func (s *Service) PositionSkills(ctx context.Context, org, agentID string) (string, []string, error) {
	p, ok, err := s.PositionOf(ctx, org, agentID)
	if err != nil || !ok {
		return "", nil, err
	}
	return p.Name, p.Skills, nil
}

// FindByTitle returns the positions of the organization whose name is title (case and accents aside, loosely): the
// authority matrix names positions as «Gerente de compras». More than one hit means the title is ambiguous.
func (s *Service) FindByTitle(ctx context.Context, org, title string, fold func(string) string) []Position {
	ps, err := s.cfg.Store.ListPositions(ctx, org, "")
	if err != nil {
		return nil
	}
	want := fold(title)
	var out []Position
	for _, p := range ps {
		if want != "" && fold(p.Name) == want {
			out = append(out, p)
		}
	}
	return out
}
