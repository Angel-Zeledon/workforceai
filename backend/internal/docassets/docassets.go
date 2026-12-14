// Package docassets holds what a department gives its agents to produce office documents the company's way:
//   - the clause PLAYBOOK (standard position, acceptable fallbacks and red lines per clause type), versioned, that the
//     contract review compares a contract against;
//   - the PowerPoint TEMPLATE (.potx or .pptx master) whose layouts and theme every deck of the department reuses.
//
// Both belong to a department and go down the tree: a department without its own inherits the nearest one above it
// (the company-wide one lives in General). Another department's assets are never visible to an agent or a person that
// is not on that branch; the server decides, the screen only presents.
package docassets

import (
	"context"
	"errors"
	"fmt"
	"slices"
	"strings"
	"sync"
	"time"
	"unicode/utf8"

	"aiworkforce/backend/internal/officedoc"
)

// GeneralID is the department id that holds the company-wide asset.
const GeneralID = "general"

// Limits.
const (
	MaxClauses       = 200
	MaxFieldRunes    = 4000
	MaxListItems     = 20
	MaxTemplateBytes = 20 << 20
)

// Errors (the API maps them to plain messages).
var (
	ErrInvalid  = errors.New("docassets: invalid")
	ErrNotFound = errors.New("docassets: not found")
)

func invalid(format string, a ...any) error {
	return fmt.Errorf("%w: %s", ErrInvalid, fmt.Sprintf(format, a...))
}

// Clause is the position of the department on one type of clause.
type Clause struct {
	Type      string   `json:"type"`      // e.g. "Limitación de responsabilidad"
	Standard  string   `json:"standard"`  // the standard position
	Fallbacks []string `json:"fallbacks"` // acceptable alternatives, best first
	RedLines  []string `json:"red_lines"` // what is never accepted
	Notes     string   `json:"notes,omitempty"`
}

// Playbook is one saved version of a department's playbook.
type Playbook struct {
	DepartmentID string    `json:"department_id"`
	Version      int       `json:"version"`
	Name         string    `json:"name"`
	Clauses      []Clause  `json:"clauses"`
	Note         string    `json:"note,omitempty"` // what changed in this version
	CreatedBy    string    `json:"created_by,omitempty"`
	CreatedAt    time.Time `json:"created_at"`
	// FromDepartment is set when the playbook was inherited from a department above.
	FromDepartment string `json:"from_department,omitempty"`
}

// Template is the PowerPoint master of a department (the bytes are not in the listing).
type Template struct {
	DepartmentID   string    `json:"department_id"`
	FileName       string    `json:"file_name"`
	Layouts        []string  `json:"layouts"`
	UploadedBy     string    `json:"uploaded_by,omitempty"`
	UploadedAt     time.Time `json:"uploaded_at"`
	Size           int       `json:"size"`
	FromDepartment string    `json:"from_department,omitempty"`
}

// Store persists both assets (Postgres in production, MemStore in tests).
type Store interface {
	LatestPlaybook(ctx context.Context, org, dept string) (Playbook, bool, error)
	PlaybookVersion(ctx context.Context, org, dept string, version int) (Playbook, bool, error)
	PlaybookVersions(ctx context.Context, org, dept string) ([]Playbook, error)
	AddPlaybook(ctx context.Context, org string, p Playbook) (Playbook, error) // assigns the next version
	GetTemplate(ctx context.Context, org, dept string) (Template, []byte, bool, error)
	PutTemplate(ctx context.Context, org string, t Template, data []byte) error
	DeleteTemplate(ctx context.Context, org, dept string) error
}

// Service is the rules over the store.
type Service struct {
	store Store
	mu    sync.RWMutex
	// chain returns the departments to look at for a department, nearest first and General last (set by the wiring).
	chain func(ctx context.Context, org, dept string) []string
	// officeOf tells the department of an agent ("" = General).
	officeOf func(ctx context.Context, org, agentID string) (string, error)
}

// New builds the service over a store.
func New(store Store) *Service { return &Service{store: store} }

// SetOffices plugs the department tree after construction (offices are built after the drive).
func (s *Service) SetOffices(chain func(ctx context.Context, org, dept string) []string, officeOf func(ctx context.Context, org, agentID string) (string, error)) {
	s.mu.Lock()
	s.chain, s.officeOf = chain, officeOf
	s.mu.Unlock()
}

func (s *Service) hooks() (func(context.Context, string, string) []string, func(context.Context, string, string) (string, error)) {
	s.mu.RLock()
	defer s.mu.RUnlock()
	return s.chain, s.officeOf
}

// Chain is the department followed by those above it, ending in General.
func (s *Service) Chain(ctx context.Context, org, dept string) []string {
	if dept == "" {
		dept = GeneralID
	}
	out := []string{dept}
	if c, _ := s.hooks(); c != nil {
		for _, d := range c(ctx, org, dept) {
			if d != "" && !slices.Contains(out, d) {
				out = append(out, d)
			}
		}
	}
	if !slices.Contains(out, GeneralID) {
		out = append(out, GeneralID)
	}
	return out
}

func clean(s string, n int) string {
	s = strings.TrimSpace(strings.ToValidUTF8(s, ""))
	s = strings.Map(func(r rune) rune {
		if r == '\n' || r == '\t' || r >= 0x20 && r != 0x7f {
			return r
		}
		return -1
	}, s)
	if utf8.RuneCountInString(s) > n {
		return string([]rune(s)[:n])
	}
	return s
}

func cleanList(in []string) []string {
	var out []string
	for _, x := range in {
		if x = clean(x, MaxFieldRunes); x != "" && len(out) < MaxListItems {
			out = append(out, x)
		}
	}
	return out
}

// Normalize validates a playbook and cleans its text.
func Normalize(name string, clauses []Clause) (string, []Clause, error) {
	name = clean(name, 200)
	if len(clauses) == 0 {
		return "", nil, invalid("the playbook needs at least one clause")
	}
	if len(clauses) > MaxClauses {
		return "", nil, invalid("at most %d clauses", MaxClauses)
	}
	seen := map[string]bool{}
	out := make([]Clause, 0, len(clauses))
	for i, c := range clauses {
		c.Type = clean(c.Type, 200)
		if c.Type == "" {
			return "", nil, invalid("clause %d needs a type", i+1)
		}
		if k := strings.ToLower(c.Type); seen[k] {
			return "", nil, invalid("the clause type %q is repeated", c.Type)
		} else {
			seen[k] = true
		}
		c.Standard = clean(c.Standard, MaxFieldRunes)
		c.Notes = clean(c.Notes, MaxFieldRunes)
		c.Fallbacks, c.RedLines = cleanList(c.Fallbacks), cleanList(c.RedLines)
		if c.Standard == "" && len(c.RedLines) == 0 {
			return "", nil, invalid("clause %q needs a standard position or a red line", c.Type)
		}
		out = append(out, c)
	}
	return name, out, nil
}

// SavePlaybook stores a new version of the playbook of a department.
func (s *Service) SavePlaybook(ctx context.Context, org, dept, name, note, by string, clauses []Clause) (Playbook, error) {
	if dept == "" {
		dept = GeneralID
	}
	n, cs, err := Normalize(name, clauses)
	if err != nil {
		return Playbook{}, err
	}
	return s.store.AddPlaybook(ctx, org, Playbook{DepartmentID: dept, Name: n, Clauses: cs, Note: clean(note, 500), CreatedBy: by, CreatedAt: time.Now().UTC()})
}

// Playbook is the latest playbook that applies to a department (its own, else the nearest above).
func (s *Service) Playbook(ctx context.Context, org, dept string) (Playbook, bool, error) {
	for _, d := range s.Chain(ctx, org, dept) {
		p, ok, err := s.store.LatestPlaybook(ctx, org, d)
		if err != nil {
			return Playbook{}, false, err
		}
		if ok {
			if d != dept {
				p.FromDepartment = d
			}
			return p, true, nil
		}
	}
	return Playbook{}, false, nil
}

// PlaybookVersions lists the saved versions of one department's own playbook (newest first).
func (s *Service) PlaybookVersions(ctx context.Context, org, dept string) ([]Playbook, error) {
	if dept == "" {
		dept = GeneralID
	}
	vs, err := s.store.PlaybookVersions(ctx, org, dept)
	if err != nil {
		return nil, err
	}
	slices.SortFunc(vs, func(a, b Playbook) int { return b.Version - a.Version })
	return vs, nil
}

// PlaybookVersion is one saved version of a department's own playbook.
func (s *Service) PlaybookVersion(ctx context.Context, org, dept string, v int) (Playbook, bool, error) {
	if dept == "" {
		dept = GeneralID
	}
	return s.store.PlaybookVersion(ctx, org, dept, v)
}

// PlaybookForAgent is the playbook that applies to the department of an agent: only that branch, never another office.
func (s *Service) PlaybookForAgent(ctx context.Context, org, agentID string) (Playbook, bool, error) {
	dept, err := s.agentDept(ctx, org, agentID)
	if err != nil {
		return Playbook{}, false, err
	}
	return s.Playbook(ctx, org, dept)
}

func (s *Service) agentDept(ctx context.Context, org, agentID string) (string, error) {
	_, of := s.hooks()
	if of == nil {
		return GeneralID, nil
	}
	d, err := of(ctx, org, agentID)
	if err != nil {
		return "", err // fail closed: nothing is served when the office is unknown
	}
	if d == "" {
		d = GeneralID
	}
	return d, nil
}

// UploadTemplate checks and stores the master of a department. A file with macros, one that is not a presentation or
// one without layouts is refused with a plain reason.
func (s *Service) UploadTemplate(ctx context.Context, org, dept, fileName, by string, data []byte) (Template, error) {
	if dept == "" {
		dept = GeneralID
	}
	low := strings.ToLower(fileName)
	switch {
	case strings.HasSuffix(low, ".potm"), strings.HasSuffix(low, ".pptm"):
		return Template{}, invalid("macro-enabled files (.potm, .pptm) are not accepted: save the template as .potx or .pptx")
	case !strings.HasSuffix(low, ".potx") && !strings.HasSuffix(low, ".pptx"):
		return Template{}, invalid("the template must be a .potx or .pptx file")
	case len(data) == 0 || len(data) > MaxTemplateBytes:
		return Template{}, invalid("the template must be smaller than %d MB", MaxTemplateBytes>>20)
	}
	layouts, err := officedoc.TemplateLayouts(data)
	if err != nil {
		var oe *officedoc.Error
		if errors.As(err, &oe) {
			switch oe.Code {
			case officedoc.CodeMacros:
				return Template{}, invalid("files with macros are not accepted: remove the macros and save as .potx or .pptx")
			case "template_no_layouts":
				return Template{}, invalid("the template has no slide layouts")
			}
		}
		return Template{}, invalid("the file is not a valid PowerPoint template")
	}
	// the template must really produce a deck (odd masters are caught here, not by the first agent)
	if _, err := officedoc.BuildPPTX(officedoc.Deck{Slides: []officedoc.Slide{{Title: "Prueba", Bullets: []string{"a"}}}}, data); err != nil {
		return Template{}, invalid("the template could not be used to build a presentation")
	}
	t := Template{DepartmentID: dept, FileName: clean(fileName, 200), Layouts: layouts, UploadedBy: by, UploadedAt: time.Now().UTC(), Size: len(data)}
	return t, s.store.PutTemplate(ctx, org, t, data)
}

// Template is the template that applies to a department (its own, else the nearest above); nil data = the default.
func (s *Service) Template(ctx context.Context, org, dept string) (Template, []byte, bool, error) {
	for _, d := range s.Chain(ctx, org, dept) {
		t, data, ok, err := s.store.GetTemplate(ctx, org, d)
		if err != nil {
			return Template{}, nil, false, err
		}
		if ok {
			if d != dept {
				t.FromDepartment = d
			}
			return t, data, true, nil
		}
	}
	return Template{}, nil, false, nil
}

// DeleteTemplate removes the template of a department (its agents go back to the inherited or default one).
func (s *Service) DeleteTemplate(ctx context.Context, org, dept string) error {
	if dept == "" {
		dept = GeneralID
	}
	return s.store.DeleteTemplate(ctx, org, dept)
}

// TemplateForAgent is what drive.AgentFS.DeckTemplate calls: the bytes, or nil for the default master. Any error
// serves the default one (a deck is still produced) but never another department's template.
func (s *Service) TemplateForAgent(ctx context.Context, org, agentID string) []byte {
	dept, err := s.agentDept(ctx, org, agentID)
	if err != nil {
		return nil
	}
	_, data, ok, err := s.Template(ctx, org, dept)
	if err != nil || !ok {
		return nil
	}
	return data
}

// ---- memory store ----

// MemStore keeps everything in memory (tests and the no-database mode).
type MemStore struct {
	mu   sync.Mutex
	pbs  map[string][]Playbook // org|dept
	tpls map[string]memTpl
}

type memTpl struct {
	t Template
	d []byte
}

// NewMemStore returns an empty store.
func NewMemStore() *MemStore {
	return &MemStore{pbs: map[string][]Playbook{}, tpls: map[string]memTpl{}}
}

func (m *MemStore) LatestPlaybook(_ context.Context, org, dept string) (Playbook, bool, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	l := m.pbs[org+"|"+dept]
	if len(l) == 0 {
		return Playbook{}, false, nil
	}
	return l[len(l)-1], true, nil
}

func (m *MemStore) PlaybookVersion(_ context.Context, org, dept string, v int) (Playbook, bool, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	for _, p := range m.pbs[org+"|"+dept] {
		if p.Version == v {
			return p, true, nil
		}
	}
	return Playbook{}, false, nil
}

func (m *MemStore) PlaybookVersions(_ context.Context, org, dept string) ([]Playbook, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	return slices.Clone(m.pbs[org+"|"+dept]), nil
}

func (m *MemStore) AddPlaybook(_ context.Context, org string, p Playbook) (Playbook, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	k := org + "|" + p.DepartmentID
	p.Version = len(m.pbs[k]) + 1
	m.pbs[k] = append(m.pbs[k], p)
	return p, nil
}

func (m *MemStore) GetTemplate(_ context.Context, org, dept string) (Template, []byte, bool, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	t, ok := m.tpls[org+"|"+dept]
	return t.t, t.d, ok, nil
}

func (m *MemStore) PutTemplate(_ context.Context, org string, t Template, data []byte) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	m.tpls[org+"|"+t.DepartmentID] = memTpl{t, slices.Clone(data)}
	return nil
}

func (m *MemStore) DeleteTemplate(_ context.Context, org, dept string) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	delete(m.tpls, org+"|"+dept)
	return nil
}
