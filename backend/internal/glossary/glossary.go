// Package glossary keeps the words of each department: the terms its people use (póliza, finiquito, carta porte,
// remisión...), what each means, the other names people give it (understood by the agents and the chat) and the
// words that must not be used for it (flagged on what the agents write). It is written by the leader of the
// department or imported from Excel; direction writes the company's. Terms can be tied to a country (MX, ES): a
// «presupuesto» is a budget in Mexico and a quote in Spain.
//
// The glossary of a department flows down the tree like «Cómo trabajamos»: the company's terms, then those of every
// department above, then the department's own (the closest wins when the same term is defined twice). What an agent
// receives is the block Prompt builds for ITS department, never another one's.
package glossary

import (
	"context"
	"crypto/rand"
	"encoding/hex"
	"fmt"
	"sort"
	"strings"
	"sync"
	"time"
	"unicode"
	"unicode/utf8"

	"golang.org/x/text/runes"
	"golang.org/x/text/transform"
	"golang.org/x/text/unicode/norm"

	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/offices"
)

const (
	ScopeCompany = "company"
	ScopeOffice  = "office"

	SourceManual  = "manual"
	SourceImport  = "import"
	SourceStarter = "starter"

	MaxTermsPerLayer = 1500
	MaxAliases       = 10
	MaxPromptChars   = 3800 // the runtime keeps 4000 characters of each house-rules block
)

// Term is one entry of a glossary.
type Term struct {
	ID         string    `json:"id"`
	Scope      string    `json:"scope"`
	Ref        string    `json:"ref"` // office id; "" for the company
	Country    string    `json:"country"`
	Term       string    `json:"term"`
	Definition string    `json:"definition"`
	Aliases    []string  `json:"aliases"`   // other names people use: understood as this term
	Forbidden  []string  `json:"forbidden"` // words not to use for it
	Source     string    `json:"source"`
	Pack       string    `json:"pack,omitempty"`
	UpdatedBy  string    `json:"updated_by"`
	UpdatedAt  time.Time `json:"updated_at"`
}

// View is what a viewer gets of one layer.
type View struct {
	Scope     string   `json:"scope"`
	Ref       string   `json:"ref"`
	Name      string   `json:"name"`
	Terms     []Term   `json:"terms"`
	Countries []string `json:"countries"`
	CanWrite  bool     `json:"can_write"`
}

// Store keeps terms and the countries of each layer (memory, or Postgres: migration 1521).
type Store interface {
	List(ctx context.Context, org, scope, ref string) ([]Term, error)
	Get(ctx context.Context, org, id string) (Term, bool, error)
	Put(ctx context.Context, org string, t Term) error
	Delete(ctx context.Context, org, id string) error
	Countries(ctx context.Context, org, scope, ref string) ([]string, error)
	SetCountries(ctx context.Context, org, scope, ref string, countries []string) error
}

// Offices is what the service needs of the offices model.
type Offices interface {
	Model(ctx context.Context, org string) (*offices.Model, error)
}

// Service reads and writes glossaries.
type Service struct {
	Store   Store
	Offices Offices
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
	return "gl_" + hex.EncodeToString(b)
}

func invalid(format string, a ...any) error {
	return fmt.Errorf("%w: %s", domain.ErrInvalid, fmt.Sprintf(format, a...))
}

var fold = transform.Chain(norm.NFD, runes.Remove(runes.In(unicode.Mn)), norm.NFC)

// key folds a word for comparison: no accents, lower case, single spaces.
func key(s string) string {
	out, _, err := transform.String(fold, strings.ToLower(s))
	if err != nil {
		out = strings.ToLower(s)
	}
	return strings.Join(strings.Fields(out), " ")
}

func clean(s string, max int) string {
	s = strings.Map(func(r rune) rune {
		if r == '\n' || r == '\t' || r == '\r' {
			return ' '
		}
		if unicode.IsControl(r) || r == 0x2028 || r == 0x2029 || r == 0xFEFF || r == 0x200B {
			return -1
		}
		return r
	}, s)
	s = strings.Join(strings.Fields(s), " ")
	if utf8.RuneCountInString(s) > max {
		s = string([]rune(s)[:max])
	}
	return s
}

func cleanList(in []string, max, n int) []string {
	seen := map[string]bool{}
	var out []string
	for _, x := range in {
		x = clean(x, max)
		if k := key(x); k != "" && !seen[k] && len(out) < n {
			seen[k] = true
			out = append(out, x)
		}
	}
	return out
}

// normalizeCountry accepts MX, ES (any case) or "" (all countries).
func normalizeCountry(c string) (string, error) {
	c = strings.ToUpper(strings.TrimSpace(c))
	if c == "" || c == "TODOS" || c == "*" {
		return "", nil
	}
	if len(c) != 2 || c[0] < 'A' || c[0] > 'Z' || c[1] < 'A' || c[1] > 'Z' {
		return "", invalid("el país debe ser un código de dos letras como MX o ES")
	}
	return c, nil
}

func (s *Service) rights(ctx context.Context, org string, v offices.Viewer, scope, ref string) (name string, write bool, err error) {
	switch scope {
	case ScopeCompany:
		return "", v.Admin, nil
	case ScopeOffice:
		m, err := s.Offices.Model(ctx, org)
		if err != nil {
			return "", false, err
		}
		o, ok := m.Office(ref)
		if !ok || ref == offices.GeneralID || !m.CanEnter(v, ref) {
			return "", false, fmt.Errorf("%w: office", domain.ErrNotFound)
		}
		return o.Name, m.CanManage(v, ref), nil
	}
	return "", false, invalid("el alcance debe ser company u office")
}

func (s *Service) writer(ctx context.Context, org string, v offices.Viewer, scope, ref string) error {
	_, write, err := s.rights(ctx, org, v, scope, ref)
	if err != nil {
		return err
	}
	if !write {
		return fmt.Errorf("%w: solo quien dirige el departamento puede cambiar su glosario", domain.ErrForbidden)
	}
	return nil
}

// Get returns one layer.
func (s *Service) Get(ctx context.Context, org string, v offices.Viewer, scope, ref string) (View, error) {
	name, write, err := s.rights(ctx, org, v, scope, ref)
	if err != nil {
		return View{}, err
	}
	terms, err := s.Store.List(ctx, org, scope, ref)
	if err != nil {
		return View{}, err
	}
	sort.Slice(terms, func(i, j int) bool { return key(terms[i].Term) < key(terms[j].Term) })
	cs, err := s.Store.Countries(ctx, org, scope, ref)
	if err != nil {
		return View{}, err
	}
	if terms == nil {
		terms = []Term{}
	}
	if cs == nil {
		cs = []string{}
	}
	return View{Scope: scope, Ref: ref, Name: name, Terms: terms, Countries: cs, CanWrite: write}, nil
}

// Input is a term as written by a person.
type Input struct {
	ID         string   `json:"id"`
	Country    string   `json:"country"`
	Term       string   `json:"term"`
	Definition string   `json:"definition"`
	Aliases    []string `json:"aliases"`
	Forbidden  []string `json:"forbidden"`
}

func build(in Input, scope, ref, source, pack, by string, at time.Time) (Term, error) {
	c, err := normalizeCountry(in.Country)
	if err != nil {
		return Term{}, err
	}
	t := Term{ID: in.ID, Scope: scope, Ref: ref, Country: c, Term: clean(in.Term, 80), Definition: clean(in.Definition, 600),
		Aliases: cleanList(in.Aliases, 80, MaxAliases), Forbidden: cleanList(in.Forbidden, 80, MaxAliases), Source: source, Pack: pack, UpdatedBy: by, UpdatedAt: at}
	if t.Term == "" {
		return Term{}, invalid("escribe el término")
	}
	if t.Definition == "" {
		return Term{}, invalid("escribe qué significa «%s»", t.Term)
	}
	own := key(t.Term)
	for _, f := range t.Forbidden { // a term cannot forbid itself
		if key(f) == own {
			return Term{}, invalid("«%s» no puede ser a la vez el término y una palabra prohibida", f)
		}
	}
	for _, a := range t.Aliases {
		for _, f := range t.Forbidden {
			if key(a) == key(f) {
				return Term{}, invalid("«%s» no puede ser a la vez sinónimo y palabra prohibida", a)
			}
		}
	}
	if t.Aliases == nil {
		t.Aliases = []string{}
	}
	if t.Forbidden == nil {
		t.Forbidden = []string{}
	}
	return t, nil
}

// Upsert creates or changes one term.
func (s *Service) Upsert(ctx context.Context, org string, v offices.Viewer, scope, ref string, in Input) (Term, error) {
	if err := s.writer(ctx, org, v, scope, ref); err != nil {
		return Term{}, err
	}
	existing, err := s.Store.List(ctx, org, scope, ref)
	if err != nil {
		return Term{}, err
	}
	source := SourceManual
	pack := ""
	if in.ID != "" {
		found := false
		for _, e := range existing {
			if e.ID == in.ID {
				found, source, pack = true, e.Source, e.Pack
				if source == SourceStarter { // a starter term the leader edited is theirs now
					source = SourceManual
				}
			}
		}
		if !found {
			return Term{}, fmt.Errorf("%w: término", domain.ErrNotFound)
		}
	} else {
		if len(existing) >= MaxTermsPerLayer {
			return Term{}, invalid("se llegó al máximo de %d términos", MaxTermsPerLayer)
		}
		in.ID = newID()
	}
	t, err := build(in, scope, ref, source, pack, v.UserID, s.now())
	if err != nil {
		return Term{}, err
	}
	for _, e := range existing {
		if e.ID != t.ID && key(e.Term) == key(t.Term) && e.Country == t.Country {
			return Term{}, fmt.Errorf("%w: «%s» ya está en el glosario", domain.ErrConflict, t.Term)
		}
	}
	if err := s.Store.Put(ctx, org, t); err != nil {
		return Term{}, err
	}
	return t, nil
}

// Delete removes a term.
func (s *Service) Delete(ctx context.Context, org string, v offices.Viewer, scope, ref, id string) error {
	if err := s.writer(ctx, org, v, scope, ref); err != nil {
		return err
	}
	t, ok, err := s.Store.Get(ctx, org, id)
	if err != nil {
		return err
	}
	if !ok || t.Scope != scope || t.Ref != ref {
		return fmt.Errorf("%w: término", domain.ErrNotFound)
	}
	return s.Store.Delete(ctx, org, id)
}

// SetCountries chooses the countries whose terms apply to a layer (an empty list: every term applies).
func (s *Service) SetCountries(ctx context.Context, org string, v offices.Viewer, scope, ref string, countries []string) ([]string, error) {
	if err := s.writer(ctx, org, v, scope, ref); err != nil {
		return nil, err
	}
	var out []string
	seen := map[string]bool{}
	for _, c := range countries {
		n, err := normalizeCountry(c)
		if err != nil {
			return nil, err
		}
		if n != "" && !seen[n] && len(out) < 10 {
			seen[n] = true
			out = append(out, n)
		}
	}
	return out, s.Store.SetCountries(ctx, org, scope, ref, out)
}

// AddMany stores terms that came from an import or a starter pack. A term already there (same word, same country) is
// kept as it is. It returns how many were added and how many skipped.
func (s *Service) addMany(ctx context.Context, org string, v offices.Viewer, scope, ref, source, pack string, ins []Input) (added, skipped int, err error) {
	existing, err := s.Store.List(ctx, org, scope, ref)
	if err != nil {
		return 0, 0, err
	}
	have := map[string]bool{}
	for _, e := range existing {
		have[key(e.Term)+"|"+e.Country] = true
	}
	n := len(existing)
	for _, in := range ins {
		in.ID = newID()
		t, err := build(in, scope, ref, source, pack, v.UserID, s.now())
		if err != nil {
			skipped++
			continue
		}
		k := key(t.Term) + "|" + t.Country
		if have[k] || n >= MaxTermsPerLayer {
			skipped++
			continue
		}
		if err := s.Store.Put(ctx, org, t); err != nil {
			return added, skipped, err
		}
		have[k] = true
		n++
		added++
	}
	return added, skipped, nil
}

// ---- what an agent receives ----

// layers returns the layers that apply to an office, top first: the company's, each department above, the office's.
func (s *Service) layers(ctx context.Context, org, office string) ([][2]string, error) {
	out := [][2]string{{ScopeCompany, ""}}
	office = strings.TrimSpace(office)
	if office == "" || office == offices.GeneralID {
		return out, nil
	}
	m, err := s.Offices.Model(ctx, org)
	if err != nil {
		return out, err
	}
	if _, ok := m.Office(office); !ok {
		return out, nil
	}
	chain := m.Ancestors(office)
	for i := len(chain) - 1; i >= 0; i-- {
		out = append(out, [2]string{ScopeOffice, chain[i]})
	}
	return append(out, [2]string{ScopeOffice, office}), nil
}

// Effective is the glossary of an office: the terms of its layers that apply to its countries; the closest layer wins
// when it defines the same term for the same country. Errors read as "less glossary": the agent keeps working.
func (s *Service) Effective(ctx context.Context, org, office string) []Term {
	ls, _ := s.layers(ctx, org, office)
	var countries []string // the nearest layer that chose countries decides
	for i := len(ls) - 1; i >= 0 && len(countries) == 0; i-- {
		countries, _ = s.Store.Countries(ctx, org, ls[i][0], ls[i][1])
	}
	byKey := map[string]Term{}
	var order []string
	for _, l := range ls {
		terms, err := s.Store.List(ctx, org, l[0], l[1])
		if err != nil {
			continue
		}
		for _, t := range terms {
			if len(countries) > 0 && t.Country != "" && !contains(countries, t.Country) {
				continue
			}
			k := key(t.Term)
			if t.Country != "" {
				k += "|" + t.Country
			}
			if _, seen := byKey[k]; !seen {
				order = append(order, k)
			}
			byKey[k] = t
		}
	}
	out := make([]Term, 0, len(order))
	for _, k := range order {
		out = append(out, byKey[k])
	}
	return out
}

func contains(l []string, s string) bool {
	for _, x := range l {
		if x == s {
			return true
		}
	}
	return false
}

// Prompt is the glossary block of an agent working for the office ("" when there is none): what each term means,
// the other names to understand as it and the words not to use. Capped for the prompt.
func (s *Service) Prompt(ctx context.Context, org, office string) string {
	terms := s.Effective(ctx, org, office)
	if len(terms) == 0 {
		return ""
	}
	var b strings.Builder
	for _, t := range terms {
		line := "- " + t.Term + ": " + t.Definition
		if t.Country != "" {
			line += " [" + t.Country + "]"
		}
		if len(t.Aliases) > 0 {
			line += " También le dicen: " + strings.Join(t.Aliases, ", ") + " (entiéndelos como «" + t.Term + "»)."
		}
		if len(t.Forbidden) > 0 {
			line += " No uses: " + strings.Join(t.Forbidden, ", ") + "; di «" + t.Term + "»."
		}
		if b.Len()+len(line) > MaxPromptChars {
			break
		}
		b.WriteString(line + "\n")
	}
	return strings.TrimRight(b.String(), "\n")
}

// Check looks for forbidden words in a text an agent wrote and returns one readable line per finding.
func (s *Service) Check(ctx context.Context, org, office, text string) []string {
	if strings.TrimSpace(text) == "" {
		return nil
	}
	hay := " " + key(punctToSpace(text)) + " "
	var out []string
	seen := map[string]bool{}
	for _, t := range s.Effective(ctx, org, office) {
		for _, f := range t.Forbidden {
			k := key(punctToSpace(f))
			if k == "" || seen[k] {
				continue
			}
			if strings.Contains(hay, " "+k+" ") {
				seen[k] = true
				out = append(out, fmt.Sprintf("El texto usa «%s»; en este departamento se dice «%s».", f, t.Term))
			}
		}
	}
	return out
}

func punctToSpace(s string) string {
	return strings.Map(func(r rune) rune {
		if unicode.IsLetter(r) || unicode.IsDigit(r) {
			return r
		}
		return ' '
	}, s)
}

// ---- memory store ----

// MemStore is the in-memory Store.
type MemStore struct {
	mu        sync.Mutex
	terms     map[string]map[string]Term // org -> id
	countries map[string][]string        // org|scope|ref
}

func NewMemStore() *MemStore {
	return &MemStore{terms: map[string]map[string]Term{}, countries: map[string][]string{}}
}

func (m *MemStore) List(_ context.Context, org, scope, ref string) ([]Term, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	var out []Term
	for _, t := range m.terms[org] {
		if t.Scope == scope && t.Ref == ref {
			out = append(out, t)
		}
	}
	return out, nil
}

func (m *MemStore) Get(_ context.Context, org, id string) (Term, bool, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	t, ok := m.terms[org][id]
	return t, ok, nil
}

func (m *MemStore) Put(_ context.Context, org string, t Term) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	if m.terms[org] == nil {
		m.terms[org] = map[string]Term{}
	}
	m.terms[org][t.ID] = t
	return nil
}

func (m *MemStore) Delete(_ context.Context, org, id string) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	delete(m.terms[org], id)
	return nil
}

func (m *MemStore) Countries(_ context.Context, org, scope, ref string) ([]string, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	return append([]string(nil), m.countries[org+"|"+scope+"|"+ref]...), nil
}

func (m *MemStore) SetCountries(_ context.Context, org, scope, ref string, cs []string) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	m.countries[org+"|"+scope+"|"+ref] = append([]string(nil), cs...)
	return nil
}
