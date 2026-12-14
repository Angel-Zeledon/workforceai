package doctemplate

import (
	"context"
	"crypto/rand"
	"crypto/sha256"
	"encoding/hex"
	"fmt"
	"sort"
	"strings"
	"sync"
	"time"
	"unicode/utf8"

	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/offices"
)

// The registry of «Mi plantilla»: who uploaded which model file, for which kind of deliverable, which version is the
// current one, and what the person confirmed about its columns and fields. Every change is a new immutable version
// (the file bytes, the analysis and the mapping that were current); the template row only points at the latest one.
//
// Who may do what is decided here, never by the screen: the leader of a department (offices.CanManage; direction for
// General) writes the templates of that department; a person writes their own; a department's templates are read by
// whoever can enter it. An agent can use only the templates of its own department, of the departments above it
// (General included) and of the person it works for (Resolve); a template of a sister department does not exist for it.

const (
	ScopeOffice = "office"
	ScopePerson = "person"

	StatusDraft   = "draft"   // uploaded, the person has not confirmed the mapping
	StatusActive  = "active"  // confirmed: the agents use it
	StatusRetired = "retired" // kept, no longer used

	MaxTemplatesPerOwner = 200
	MaxUses              = 20
)

// Template is the current state of one template.
type Template struct {
	ID          string    `json:"id"`
	Scope       string    `json:"scope"`
	Ref         string    `json:"ref"` // office id or user id
	OfficeName  string    `json:"office_name,omitempty"`
	Name        string    `json:"name"`
	Description string    `json:"description,omitempty"`
	Format      string    `json:"format"`
	Uses        []string  `json:"uses"` // the kinds of request or deliverable it serves
	Status      string    `json:"status"`
	Version     int       `json:"version"`
	FileName    string    `json:"file_name"`
	Size        int       `json:"size"`
	Hash        string    `json:"hash"`
	Analysis    Analysis  `json:"analysis"`
	Mapping     Mapping   `json:"mapping"`
	Confirmed   bool      `json:"confirmed"`
	CreatedBy   string    `json:"created_by"`
	CreatedAt   time.Time `json:"created_at"`
	UpdatedAt   time.Time `json:"updated_at"`
	CanWrite    bool      `json:"can_write"`
}

// Version is one immutable record.
type Version struct {
	TemplateID  string    `json:"template_id"`
	Version     int       `json:"version"`
	FileName    string    `json:"file_name"`
	Size        int       `json:"size"`
	Hash        string    `json:"hash"`
	Analysis    Analysis  `json:"analysis"`
	Mapping     Mapping   `json:"mapping"`
	Confirmed   bool      `json:"confirmed"`
	Note        string    `json:"note,omitempty"`
	ContentFrom int       `json:"content_from,omitempty"` // >0: the bytes are those of that earlier version
	CreatedBy   string    `json:"created_by"`
	CreatedAt   time.Time `json:"created_at"`
}

// Store keeps templates and versions (memory, or Postgres: migration 1520).
type Store interface {
	// Create inserts the template row and its first version.
	Create(ctx context.Context, org string, t Template, v Version, content []byte) error
	// AddVersion appends a version (v.Version is set by the store) and points the template at it. A zero content means
	// the file did not change (v.ContentFrom says which version holds it).
	AddVersion(ctx context.Context, org, id string, v Version, content []byte) (Version, error)
	// SetMeta changes the name, description, uses and status (not versioned: the version history is about the file).
	SetMeta(ctx context.Context, org, id string, name, desc string, uses []string, status string, at time.Time) error
	Get(ctx context.Context, org, id string) (Template, bool, error)
	List(ctx context.Context, org, scope, ref string) ([]Template, error)
	// ListAll returns every non-retired template of the organization (for the prompt and Resolve).
	ListUsable(ctx context.Context, org string) ([]Template, error)
	Versions(ctx context.Context, org, id string) ([]Version, error)
	Content(ctx context.Context, org, id string, version int) ([]byte, bool, error)
}

// Offices is what the service needs of the offices model.
type Offices interface {
	Model(ctx context.Context, org string) (*offices.Model, error)
}

// TermChecker looks for forbidden words (the department's glossary) in the texts that go into a deliverable.
type TermChecker interface {
	Check(ctx context.Context, org, office, text string) []string // readable findings
}

// Service is the registry.
type Service struct {
	Store   Store
	Offices Offices
	Terms   TermChecker // optional
	Now     func() time.Time
}

func (s *Service) now() time.Time {
	if s.Now != nil {
		return s.Now().UTC()
	}
	return time.Now().UTC()
}

func newID() string {
	b := make([]byte, 8)
	_, _ = rand.Read(b)
	return "tpl_" + hex.EncodeToString(b)
}

func invalid(format string, a ...any) error {
	return fmt.Errorf("%w: %s", domain.ErrInvalid, fmt.Sprintf(format, a...))
}

func notFound() error { return fmt.Errorf("%w: plantilla", domain.ErrNotFound) }

func hashOf(b []byte) string { h := sha256.Sum256(b); return hex.EncodeToString(h[:8]) }

func cleanName(s string, max int) string {
	s = strings.Join(strings.Fields(sanitizeLine(s)), " ")
	if utf8.RuneCountInString(s) > max {
		s = string([]rune(s)[:max])
	}
	return s
}

func sanitizeLine(s string) string {
	return strings.Map(func(r rune) rune {
		if r < 0x20 || r == 0x7f || r == 0x2028 || r == 0x2029 {
			return ' '
		}
		return r
	}, s)
}

func cleanUses(in []string) []string {
	seen := map[string]bool{}
	var out []string
	for _, u := range in {
		u = strings.ToLower(cleanName(u, 60))
		if u != "" && !seen[u] && len(out) < MaxUses {
			seen[u] = true
			out = append(out, u)
		}
	}
	return out
}

// access says what a viewer may do with the templates of (scope, ref).
func (s *Service) access(ctx context.Context, org string, v offices.Viewer, scope, ref string) (name string, write bool, err error) {
	switch scope {
	case ScopePerson:
		if ref != v.UserID || v.UserID == "" {
			return "", false, notFound()
		}
		return "", true, nil
	case ScopeOffice:
		m, err := s.Offices.Model(ctx, org)
		if err != nil {
			return "", false, err
		}
		o, ok := m.Office(ref)
		if !ok || !m.CanEnter(v, ref) {
			return "", false, notFound()
		}
		return o.Name, m.CanManage(v, ref), nil
	}
	return "", false, invalid("el alcance debe ser office o person")
}

// Upload stores a new template from a file the person uploaded. The file is analysed; the suggested mapping is saved
// unconfirmed and the template is a draft until the person confirms it.
func (s *Service) Upload(ctx context.Context, org string, v offices.Viewer, by, scope, ref, name, desc, fileName string, uses []string, data []byte) (Template, error) {
	officeName, write, err := s.access(ctx, org, v, scope, ref)
	if err != nil {
		return Template{}, err
	}
	if !write {
		return Template{}, fmt.Errorf("%w: solo quien dirige el departamento puede subir plantillas", domain.ErrForbidden)
	}
	name = cleanName(name, 120)
	if name == "" {
		name = cleanName(strings.TrimSuffix(fileName, "."+strings.ToLower(strings.TrimPrefix(extension(fileName), "."))), 120)
	}
	if name == "" {
		return Template{}, invalid("ponle un nombre a la plantilla")
	}
	an, err := Analyze(fileName, data)
	if err != nil {
		if IsRefused(err) {
			return Template{}, invalid("%s", err.Error())
		}
		return Template{}, err
	}
	existing, err := s.Store.List(ctx, org, scope, ref)
	if err != nil {
		return Template{}, err
	}
	if len(existing) >= MaxTemplatesPerOwner {
		return Template{}, invalid("se llegó al máximo de %d plantillas", MaxTemplatesPerOwner)
	}
	for _, e := range existing {
		if strings.EqualFold(e.Name, name) && e.Status != StatusRetired {
			return Template{}, fmt.Errorf("%w: ya hay una plantilla llamada «%s»; sube una versión nueva de esa o usa otro nombre", domain.ErrConflict, name)
		}
	}
	now := s.now()
	t := Template{ID: newID(), Scope: scope, Ref: ref, OfficeName: officeName, Name: name, Description: cleanName(desc, 400), Format: an.Format,
		Uses: cleanUses(uses), Status: StatusDraft, Version: 1, FileName: cleanName(fileName, 200), Size: len(data), Hash: hashOf(data), Analysis: an,
		Mapping: SuggestMapping(an), CreatedBy: by, CreatedAt: now, UpdatedAt: now, CanWrite: true}
	ver := Version{TemplateID: t.ID, Version: 1, FileName: t.FileName, Size: t.Size, Hash: t.Hash, Analysis: an, Mapping: t.Mapping, Note: "Archivo subido", CreatedBy: by, CreatedAt: now}
	if err := s.Store.Create(ctx, org, t, ver, data); err != nil {
		return Template{}, err
	}
	return t, nil
}

func extension(name string) string {
	if i := strings.LastIndex(name, "."); i >= 0 {
		return name[i:]
	}
	return ""
}

func (s *Service) load(ctx context.Context, org string, v offices.Viewer, id string) (Template, bool, error) {
	t, ok, err := s.Store.Get(ctx, org, id)
	if err != nil {
		return Template{}, false, err
	}
	if !ok {
		return Template{}, false, notFound()
	}
	name, write, err := s.access(ctx, org, v, t.Scope, t.Ref)
	if err != nil {
		return Template{}, false, notFound() // a template the viewer cannot see does not exist for them
	}
	t.OfficeName, t.CanWrite = name, write
	return t, write, nil
}

// Get returns one template the viewer may see.
func (s *Service) Get(ctx context.Context, org string, v offices.Viewer, id string) (Template, error) {
	t, _, err := s.load(ctx, org, v, id)
	return t, err
}

// List returns the templates of an owner (a department or the person) the viewer may see, newest first.
func (s *Service) List(ctx context.Context, org string, v offices.Viewer, scope, ref string) ([]Template, error) {
	name, write, err := s.access(ctx, org, v, scope, ref)
	if err != nil {
		return nil, err
	}
	out, err := s.Store.List(ctx, org, scope, ref)
	if err != nil {
		return nil, err
	}
	for i := range out {
		out[i].OfficeName, out[i].CanWrite = name, write
	}
	return out, nil
}

// Versions is the history of a template (the file hash, who, when, whether the mapping was confirmed).
func (s *Service) Versions(ctx context.Context, org string, v offices.Viewer, id string) ([]Version, error) {
	if _, _, err := s.load(ctx, org, v, id); err != nil {
		return nil, err
	}
	return s.Store.Versions(ctx, org, id)
}

// Download is the file of a version (0 = the current one) for someone who may see the template.
func (s *Service) Download(ctx context.Context, org string, v offices.Viewer, id string, version int) (Template, []byte, error) {
	t, _, err := s.load(ctx, org, v, id)
	if err != nil {
		return t, nil, err
	}
	if version <= 0 {
		version = t.Version
	}
	b, ok, err := s.Store.Content(ctx, org, id, version)
	if err != nil {
		return t, nil, err
	}
	if !ok {
		return t, nil, notFound()
	}
	return t, b, nil
}

// NewVersion replaces the file (the template changed in the department): analysed again, the mapping is kept when the
// structure still fits it and goes back to unconfirmed when it does not.
func (s *Service) NewVersion(ctx context.Context, org string, v offices.Viewer, by, id, fileName, note string, data []byte) (Template, error) {
	t, write, err := s.load(ctx, org, v, id)
	if err != nil {
		return Template{}, err
	}
	if !write {
		return Template{}, fmt.Errorf("%w: solo quien dirige el departamento puede cambiar la plantilla", domain.ErrForbidden)
	}
	an, err := Analyze(fileName, data)
	if err != nil {
		if IsRefused(err) {
			return Template{}, invalid("%s", err.Error())
		}
		return Template{}, err
	}
	if an.Format != t.Format {
		return Template{}, invalid("la versión nueva debe ser del mismo tipo (%s)", t.Format)
	}
	m, confirmed := t.Mapping, t.Confirmed
	if !mappingFits(m, an) {
		m, confirmed = SuggestMapping(an), false
	}
	nv, err := s.Store.AddVersion(ctx, org, id, Version{TemplateID: id, FileName: cleanName(fileName, 200), Size: len(data), Hash: hashOf(data), Analysis: an, Mapping: m,
		Confirmed: confirmed, Note: cleanName(note, 200), CreatedBy: by, CreatedAt: s.now()}, data)
	if err != nil {
		return Template{}, err
	}
	if !confirmed && t.Status == StatusActive { // the agents stop using it until the person looks at the new structure
		_ = s.Store.SetMeta(ctx, org, id, t.Name, t.Description, t.Uses, StatusDraft, s.now())
	}
	_ = nv
	return s.Get(ctx, org, v, id)
}

// ConfirmMapping saves the mapping the person edited and activates the template.
func (s *Service) ConfirmMapping(ctx context.Context, org string, v offices.Viewer, by, id string, m Mapping) (Template, error) {
	t, write, err := s.load(ctx, org, v, id)
	if err != nil {
		return Template{}, err
	}
	if !write {
		return Template{}, fmt.Errorf("%w: solo quien dirige el departamento puede confirmar la plantilla", domain.ErrForbidden)
	}
	if err := validateMapping(m, t.Analysis); err != nil {
		return Template{}, err
	}
	_, err = s.Store.AddVersion(ctx, org, id, Version{TemplateID: id, FileName: t.FileName, Size: t.Size, Hash: t.Hash, Analysis: t.Analysis, Mapping: m, Confirmed: true,
		Note: "Columnas y campos confirmados", ContentFrom: t.Version, CreatedBy: by, CreatedAt: s.now()}, nil)
	if err != nil {
		return Template{}, err
	}
	if t.Status != StatusRetired {
		if err := s.Store.SetMeta(ctx, org, id, t.Name, t.Description, t.Uses, StatusActive, s.now()); err != nil {
			return Template{}, err
		}
	}
	return s.Get(ctx, org, v, id)
}

// Update changes name, description, uses or status (retire / reactivate).
func (s *Service) Update(ctx context.Context, org string, v offices.Viewer, id string, name, desc *string, uses *[]string, status *string) (Template, error) {
	t, write, err := s.load(ctx, org, v, id)
	if err != nil {
		return Template{}, err
	}
	if !write {
		return Template{}, fmt.Errorf("%w: solo quien dirige el departamento puede cambiar la plantilla", domain.ErrForbidden)
	}
	if name != nil {
		if n := cleanName(*name, 120); n != "" {
			t.Name = n
		}
	}
	if desc != nil {
		t.Description = cleanName(*desc, 400)
	}
	if uses != nil {
		t.Uses = cleanUses(*uses)
	}
	if status != nil {
		switch *status {
		case StatusRetired:
			t.Status = StatusRetired
		case StatusActive:
			if !t.Confirmed {
				return Template{}, invalid("confirma primero las columnas y campos de la plantilla")
			}
			t.Status = StatusActive
		default:
			return Template{}, invalid("estado no válido")
		}
	}
	if err := s.Store.SetMeta(ctx, org, id, t.Name, t.Description, t.Uses, t.Status, s.now()); err != nil {
		return Template{}, err
	}
	return s.Get(ctx, org, v, id)
}

// mappingFits tells whether a confirmed mapping still matches the structure of a new version of the file.
func mappingFits(m Mapping, a Analysis) bool {
	if a.Format == FormatDOCX {
		if a.Docx == nil {
			return false
		}
		have := map[string]bool{}
		for _, n := range append(append(append(append([]string{}, a.Docx.Placeholders...), a.Docx.TableFields...), a.Docx.Controls...), a.Docx.Bookmarks...) {
			have[n] = true
		}
		for _, f := range m.Fields {
			if !have[f.Name] {
				return false
			}
		}
		return len(m.Fields) > 0
	}
	if len(m.Sheets) == 0 && len(m.Cells) == 0 {
		return false
	}
	byName := map[string]SheetInfo{}
	for _, sh := range a.Sheets {
		byName[sh.Name] = sh
	}
	for _, sm := range m.Sheets {
		sh, ok := byName[sm.Sheet]
		if !ok || sh.HeaderRow != sm.HeaderRow {
			return false
		}
		hdr := map[string]string{}
		for _, c := range sh.Columns {
			hdr[c.Col] = normHeader(c.Header)
		}
		for _, c := range sm.Columns {
			if hdr[c.Col] != normHeader(c.Header) {
				return false
			}
		}
	}
	for _, c := range m.Cells {
		if _, ok := byName[c.Sheet]; !ok {
			return false
		}
	}
	return true
}

// validateMapping checks what the person confirmed against the analysis: names that are usable, no duplicates, the
// sheets and columns exist.
func validateMapping(m Mapping, a Analysis) error {
	fieldOK := func(n string) bool { return n != "" && n == slug(n) && len(n) <= 40 }
	types := map[string]bool{"text": true, "number": true, "currency": true, "percent": true, "date": true, "money": true}
	seenT := map[string]bool{}
	sheets := map[string]SheetInfo{}
	for _, s := range a.Sheets {
		sheets[s.Name] = s
	}
	total := 0
	for _, sm := range m.Sheets {
		if a.Format != FormatXLSX {
			return invalid("esta plantilla no tiene hojas")
		}
		si, ok := sheets[sm.Sheet]
		if !ok {
			return invalid("la hoja «%s» no existe en la plantilla", sm.Sheet)
		}
		if !fieldOK(sm.Table) || seenT[sm.Table] {
			return invalid("el nombre de tabla «%s» no es válido o está repetido (usa minúsculas, números y guion bajo)", sm.Table)
		}
		seenT[sm.Table] = true
		if sm.HeaderRow != si.HeaderRow || sm.FirstDataRow < sm.HeaderRow+1 || sm.LastDataRow < sm.FirstDataRow-1 || sm.LastDataRow > MaxScanRows+10 {
			return invalid("las filas de la tabla de «%s» no coinciden con la plantilla", sm.Sheet)
		}
		cols := map[string]string{}
		for _, c := range si.Columns {
			cols[c.Col] = c.Header
		}
		seenF := map[string]bool{}
		for _, c := range sm.Columns {
			total++
			if _, ok := cols[c.Col]; !ok {
				return invalid("la columna %s no existe en «%s»", c.Col, sm.Sheet)
			}
			if c.Field == "" {
				continue
			}
			if !fieldOK(c.Field) || seenF[c.Field] {
				return invalid("el nombre de campo «%s» no es válido o está repetido en «%s»", c.Field, sm.Sheet)
			}
			seenF[c.Field] = true
			if !types[c.Type] {
				return invalid("el tipo «%s» no es válido", c.Type)
			}
		}
	}
	seenC := map[string]bool{}
	for _, c := range m.Cells {
		total++
		if _, ok := sheets[c.Sheet]; !ok {
			return invalid("la hoja «%s» no existe en la plantilla", c.Sheet)
		}
		if _, _, err := excelizeCell(c.Cell); err != nil {
			return invalid("la celda «%s» no es válida", c.Cell)
		}
		if !fieldOK(c.Field) || seenC[c.Field] {
			return invalid("el nombre de campo «%s» no es válido o está repetido", c.Field)
		}
		seenC[c.Field] = true
		if !types[c.Type] {
			return invalid("el tipo «%s» no es válido", c.Type)
		}
	}
	if a.Format == FormatDOCX {
		have := map[string]bool{}
		if a.Docx != nil {
			for _, n := range append(append(append(append([]string{}, a.Docx.Placeholders...), a.Docx.TableFields...), a.Docx.Controls...), a.Docx.Bookmarks...) {
				have[n] = true
			}
		}
		seen := map[string]bool{}
		for _, f := range m.Fields {
			total++
			if !have[f.Name] || seen[f.Name] {
				return invalid("el campo «%s» no está en el documento o está repetido", f.Name)
			}
			seen[f.Name] = true
			if !types[f.Type] {
				return invalid("el tipo «%s» no es válido", f.Type)
			}
		}
		if len(m.Sheets)+len(m.Cells) > 0 {
			return invalid("un Word no tiene hojas ni celdas")
		}
	} else if len(m.Fields) > 0 {
		return invalid("un Excel no tiene campos de Word")
	}
	if total == 0 {
		return invalid("confirma al menos un campo de la plantilla")
	}
	if total > 400 {
		return invalid("demasiados campos")
	}
	return nil
}

// ---- use by agents ----

// Use is a template an agent may fill, with its bytes.
type Use struct {
	Template Template
	Content  []byte
}

func (s *Service) lineage(ctx context.Context, org, office string) (map[string]int, error) {
	rank := map[string]int{}
	if office == "" || office == offices.GeneralID {
		rank[offices.GeneralID] = 1
		return rank, nil
	}
	m, err := s.Offices.Model(ctx, org)
	if err != nil {
		return nil, err
	}
	if _, ok := m.Office(office); !ok {
		return nil, notFound()
	}
	rank[office] = 0
	for i, a := range m.Ancestors(office) {
		rank[a] = i + 1
	}
	rank[offices.GeneralID] = len(rank) + 1
	return rank, nil
}

// Usable lists the active, confirmed templates an agent of the office working for the person may use, best first: the
// person's own, then the office's, then those of the departments above it, General last.
func (s *Service) Usable(ctx context.Context, org, office, person string) ([]Template, error) {
	rank, err := s.lineage(ctx, org, office)
	if err != nil {
		return nil, err
	}
	all, err := s.Store.ListUsable(ctx, org)
	if err != nil {
		return nil, err
	}
	type scored struct {
		t Template
		r int
	}
	var sc []scored
	for _, t := range all {
		if t.Status != StatusActive || !t.Confirmed {
			continue
		}
		switch t.Scope {
		case ScopePerson:
			if person != "" && t.Ref == person {
				sc = append(sc, scored{t, -1})
			}
		case ScopeOffice:
			if r, ok := rank[t.Ref]; ok {
				sc = append(sc, scored{t, r})
			}
		}
	}
	sort.SliceStable(sc, func(i, j int) bool {
		if sc[i].r != sc[j].r {
			return sc[i].r < sc[j].r
		}
		return sc[i].t.Name < sc[j].t.Name
	})
	out := make([]Template, len(sc))
	for i, x := range sc {
		out[i] = x.t
	}
	return out, nil
}

// Resolve finds the template an agent asked for: by id, by exact name, or by the kind of deliverable (uses). The
// closest one wins. A template the agent may not use is reported like one that does not exist.
func (s *Service) Resolve(ctx context.Context, org, office, person, selector string) (Use, error) {
	sel := strings.ToLower(strings.TrimSpace(selector))
	if sel == "" {
		return Use{}, invalid("indica la plantilla (id, nombre o tipo de entregable)")
	}
	list, err := s.Usable(ctx, org, office, person)
	if err != nil {
		return Use{}, err
	}
	var pick *Template
	for i := range list {
		if strings.ToLower(list[i].ID) == sel {
			pick = &list[i]
			break
		}
	}
	for i := 0; pick == nil && i < len(list); i++ { // by name or by kind of deliverable: the closest template (the person's, then the office's...) wins
		hit := strings.ToLower(list[i].Name) == sel
		for _, u := range list[i].Uses {
			hit = hit || u == sel
		}
		if hit {
			pick = &list[i]
		}
	}
	if pick == nil {
		return Use{}, notFound()
	}
	b, ok, err := s.Store.Content(ctx, org, pick.ID, pick.Version)
	if err != nil {
		return Use{}, err
	}
	if !ok {
		return Use{}, notFound()
	}
	return Use{Template: *pick, Content: b}, nil
}

// FillResult is a filled deliverable.
type FillResult struct {
	Template Template
	Data     []byte
	Report   Report
}

// Fill resolves the template and fills a copy of it. When the report has errors Data is nil.
func (s *Service) Fill(ctx context.Context, org, office, person, selector string, in FillInput) (FillResult, error) {
	u, err := s.Resolve(ctx, org, office, person, selector)
	if err != nil {
		return FillResult{}, err
	}
	data, rep, err := Fill(u.Template.Format, u.Content, u.Template.Mapping, in)
	if err != nil {
		if IsRefused(err) {
			return FillResult{Template: u.Template}, invalid("%s", err.Error())
		}
		return FillResult{Template: u.Template}, err
	}
	if s.Terms != nil {
		for _, f := range s.Terms.Check(ctx, org, office, textOfInput(in)) {
			rep.add(LevelWarn, "forbidden_term", "forbidden_term", "", "%s", f)
		}
	}
	return FillResult{Template: u.Template, Data: data, Report: rep}, nil
}

func textOfInput(in FillInput) string {
	var b strings.Builder
	for _, v := range in.Values {
		if s, ok := v.(string); ok {
			b.WriteString(s)
			b.WriteString("\n")
		}
	}
	for _, rows := range in.Tables {
		for _, r := range rows {
			for _, v := range r {
				if s, ok := v.(string); ok {
					b.WriteString(s)
					b.WriteString("\n")
				}
			}
		}
	}
	return b.String()
}

// Describe is the short text the agents of an office receive: which templates they have, what each serves and which
// fields or tables it takes. "" when there is none.
func (s *Service) Describe(ctx context.Context, org, office, person string) string {
	list, err := s.Usable(ctx, org, office, person)
	if err != nil || len(list) == 0 {
		return ""
	}
	var b strings.Builder
	for i, t := range list {
		if i >= 12 {
			break
		}
		fmt.Fprintf(&b, "- «%s» (%s)", t.Name, map[string]string{FormatXLSX: "Excel", FormatDOCX: "Word", FormatPPTX: "PowerPoint"}[t.Format])
		if len(t.Uses) > 0 {
			fmt.Fprintf(&b, ", sirve para: %s", strings.Join(t.Uses, ", "))
		}
		if t.Scope == ScopePerson {
			b.WriteString(" [personal]")
		}
		b.WriteString("\n  datos: ")
		b.WriteString(fieldsLine(t))
		b.WriteString("\n")
	}
	out := b.String()
	if r := []rune(out); len(r) > 3500 {
		out = string(r[:3500])
	}
	return out
}

func fieldsLine(t Template) string {
	var parts []string
	for _, c := range t.Mapping.Cells {
		parts = append(parts, c.Field)
	}
	for _, f := range t.Mapping.Fields {
		if f.Kind != "table" {
			parts = append(parts, f.Name)
		}
	}
	for _, sm := range t.Mapping.Sheets {
		var cols []string
		for _, c := range sm.Columns {
			if c.Field != "" {
				cols = append(cols, c.Field)
			}
		}
		parts = append(parts, fmt.Sprintf("tabla %s[%s]", sm.Table, strings.Join(cols, ", ")))
	}
	tab := map[string][]string{}
	for _, f := range t.Mapping.Fields {
		if f.Kind == "table" {
			p := strings.SplitN(f.Name, ".", 2)
			tab[p[0]] = append(tab[p[0]], p[len(p)-1])
		}
	}
	var names []string
	for k := range tab {
		names = append(names, k)
	}
	sort.Strings(names)
	for _, k := range names {
		parts = append(parts, fmt.Sprintf("tabla %s[%s]", k, strings.Join(tab[k], ", ")))
	}
	if len(parts) == 0 {
		return "(ninguno)"
	}
	return strings.Join(parts, "; ")
}

// ---- memory store ----

type memVersion struct {
	v       Version
	content []byte
}

type memTemplate struct {
	t        Template
	versions []memVersion
}

// MemStore is the in-memory Store (tests and a server without a database).
type MemStore struct {
	mu   sync.Mutex
	rows map[string]map[string]*memTemplate // org -> id
}

func NewMemStore() *MemStore { return &MemStore{rows: map[string]map[string]*memTemplate{}} }

func (m *MemStore) org(org string) map[string]*memTemplate {
	if m.rows[org] == nil {
		m.rows[org] = map[string]*memTemplate{}
	}
	return m.rows[org]
}

func fill(mt *memTemplate) Template {
	t := mt.t
	cur := mt.versions[len(mt.versions)-1].v
	t.Version, t.FileName, t.Size, t.Hash, t.Analysis, t.Mapping, t.Confirmed = cur.Version, cur.FileName, cur.Size, cur.Hash, cur.Analysis, cur.Mapping, cur.Confirmed
	t.Uses = append([]string(nil), t.Uses...)
	return t
}

func (m *MemStore) Create(_ context.Context, org string, t Template, v Version, content []byte) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	v.Version = 1
	m.org(org)[t.ID] = &memTemplate{t: t, versions: []memVersion{{v, append([]byte(nil), content...)}}}
	return nil
}

func (m *MemStore) AddVersion(_ context.Context, org, id string, v Version, content []byte) (Version, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	mt := m.org(org)[id]
	if mt == nil {
		return Version{}, notFound()
	}
	v.Version = len(mt.versions) + 1
	if content != nil {
		v.ContentFrom = 0
	}
	mt.versions = append(mt.versions, memVersion{v, append([]byte(nil), content...)})
	mt.t.UpdatedAt = v.CreatedAt
	return v, nil
}

func (m *MemStore) SetMeta(_ context.Context, org, id, name, desc string, uses []string, status string, at time.Time) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	mt := m.org(org)[id]
	if mt == nil {
		return notFound()
	}
	mt.t.Name, mt.t.Description, mt.t.Uses, mt.t.Status, mt.t.UpdatedAt = name, desc, append([]string(nil), uses...), status, at
	return nil
}

func (m *MemStore) Get(_ context.Context, org, id string) (Template, bool, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	mt := m.org(org)[id]
	if mt == nil {
		return Template{}, false, nil
	}
	return fill(mt), true, nil
}

func (m *MemStore) List(_ context.Context, org, scope, ref string) ([]Template, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	var out []Template
	for _, mt := range m.org(org) {
		if mt.t.Scope == scope && mt.t.Ref == ref {
			out = append(out, fill(mt))
		}
	}
	sort.Slice(out, func(i, j int) bool { return out[i].CreatedAt.After(out[j].CreatedAt) })
	return out, nil
}

func (m *MemStore) ListUsable(_ context.Context, org string) ([]Template, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	var out []Template
	for _, mt := range m.org(org) {
		if mt.t.Status != StatusRetired {
			out = append(out, fill(mt))
		}
	}
	return out, nil
}

func (m *MemStore) Versions(_ context.Context, org, id string) ([]Version, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	mt := m.org(org)[id]
	if mt == nil {
		return nil, nil
	}
	out := make([]Version, 0, len(mt.versions))
	for i := len(mt.versions) - 1; i >= 0; i-- {
		out = append(out, mt.versions[i].v)
	}
	return out, nil
}

func (m *MemStore) Content(_ context.Context, org, id string, version int) ([]byte, bool, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	mt := m.org(org)[id]
	if mt == nil || version < 1 || version > len(mt.versions) {
		return nil, false, nil
	}
	for v := version; v >= 1; v-- { // a mapping-only version points at the version that holds the bytes
		if c := mt.versions[v-1]; len(c.content) > 0 {
			return append([]byte(nil), c.content...), true, nil
		}
	}
	return nil, false, nil
}
