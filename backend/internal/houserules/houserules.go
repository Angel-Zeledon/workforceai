// Package houserules keeps "Cómo trabajamos": the instructions every agent of the company follows. Direction writes the
// company's (tone, language, signature, data that is never shared, whom to escalate to, glossary) and the responsible of
// a department writes the department's. An agent working for an office receives the company's text and then that
// office's, in that order, and never another office's (Effective). The text is trusted (the company wrote it) but the
// platform's security and approval rules always come first: the runtime says so in the prompt.
//
// Every save is a new version (who, when, the text); going back to an earlier one is another new version, so nothing is
// lost. The server decides who reads and who writes (offices.Model): direction writes the company's and any office's, the
// responsible writes their own office's, everybody else reads what applies to them.
package houserules

import (
	"context"
	"crypto/rand"
	"encoding/hex"
	"fmt"
	"strings"
	"sync"
	"time"
	"unicode"
	"unicode/utf8"

	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/offices"
)

// MaxChars is the longest text of one layer (the company's or one office's). Both layers together stay under
// 2*MaxChars in the prompt.
const MaxChars = 4000

// HistoryLimit is how many versions the history lists.
const HistoryLimit = 50

const (
	ScopeCompany = "company"
	ScopeOffice  = "office"
)

// Version is one saved text of one layer. Version numbers grow by one per layer; RestoredFrom is set when the version
// is a return to an earlier one.
type Version struct {
	ID           string    `json:"id"`
	Scope        string    `json:"scope"`
	Ref          string    `json:"ref"` // office id; "" for the company
	Version      int       `json:"version"`
	Body         string    `json:"body"`
	AuthorID     string    `json:"author_id"`
	AuthorName   string    `json:"author_name"`
	RestoredFrom int       `json:"restored_from,omitempty"`
	CreatedAt    time.Time `json:"created_at"`
}

// Store keeps the versions (memory, or Postgres: migration 890).
type Store interface {
	// Append stores v as the next version of its layer (it sets Version) and returns it.
	Append(ctx context.Context, org string, v Version) (Version, error)
	Latest(ctx context.Context, org, scope, ref string) (Version, bool, error)
	Get(ctx context.Context, org, scope, ref string, version int) (Version, bool, error)
	// History is newest first, at most limit.
	History(ctx context.Context, org, scope, ref string, limit int) ([]Version, error)
}

// Offices is what the service needs of the offices model.
type Offices interface {
	Model(ctx context.Context, org string) (*offices.Model, error)
}

// Service reads and writes the instructions.
type Service struct {
	Store   Store
	Offices Offices
	Now     func() time.Time
}

// View is what a viewer gets of one layer.
type View struct {
	Scope    string     `json:"scope"`
	Ref      string     `json:"ref"`
	Name     string     `json:"name"` // the office's name; "" for the company
	Body     string     `json:"body"`
	Version  int        `json:"version"` // 0 = nothing written yet
	Author   string     `json:"author_name,omitempty"`
	At       *time.Time `json:"updated_at,omitempty"`
	CanWrite bool       `json:"can_write"`
	MaxChars int        `json:"max_chars"`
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
	return "hr_" + hex.EncodeToString(b)
}

func invalid(format string, a ...any) error {
	return fmt.Errorf("%w: %s", domain.ErrInvalid, fmt.Sprintf(format, a...))
}

// normalize unifies the line breaks, drops control characters and trims each end.
func normalize(text string) string {
	text = strings.ReplaceAll(strings.ReplaceAll(text, "\r\n", "\n"), "\r", "\n")
	var b strings.Builder
	for _, r := range text {
		if r == '\n' || r == '\t' || !unicode.IsControl(r) {
			b.WriteRune(r)
		}
	}
	return strings.TrimSpace(b.String())
}

// rights says what the viewer may do with a layer. An office that does not exist, or one the viewer cannot enter, is
// not found (a private office is not told from a missing one). The company's layer is read by everybody and written by
// direction; General's instructions ARE the company's.
func rights(m *offices.Model, v offices.Viewer, scope, ref string) (name string, write bool, err error) {
	switch scope {
	case ScopeCompany:
		return "", v.Admin, nil
	case ScopeOffice:
		o, ok := m.Office(ref)
		if !ok || ref == offices.GeneralID || !m.CanEnter(v, ref) {
			return "", false, fmt.Errorf("%w: office", domain.ErrNotFound)
		}
		return o.Name, m.CanManage(v, ref), nil
	}
	return "", false, invalid("scope must be company or office")
}

func (s *Service) check(ctx context.Context, org string, v offices.Viewer, scope, ref string) (name string, write bool, err error) {
	m, err := s.Offices.Model(ctx, org)
	if err != nil {
		return "", false, err
	}
	return rights(m, v, scope, ref)
}

// Get returns the current text of a layer for the viewer.
func (s *Service) Get(ctx context.Context, org string, v offices.Viewer, scope, ref string) (View, error) {
	if scope == ScopeCompany {
		ref = ""
	}
	name, write, err := s.check(ctx, org, v, scope, ref)
	if err != nil {
		return View{}, err
	}
	out := View{Scope: scope, Ref: ref, Name: name, CanWrite: write, MaxChars: MaxChars}
	cur, ok, err := s.Store.Latest(ctx, org, scope, ref)
	if err != nil {
		return View{}, err
	}
	if ok {
		at := cur.CreatedAt
		out.Body, out.Version, out.Author, out.At = cur.Body, cur.Version, cur.AuthorName, &at
	}
	return out, nil
}

// Set saves text as the next version of a layer. Saving the same text again is not a new version.
func (s *Service) Set(ctx context.Context, org string, v offices.Viewer, scope, ref, text string) (Version, error) {
	return s.write(ctx, org, v, scope, ref, text, 0)
}

// Restore saves the text of an earlier version as a new one.
func (s *Service) Restore(ctx context.Context, org string, v offices.Viewer, scope, ref string, version int) (Version, error) {
	if scope == ScopeCompany {
		ref = ""
	}
	_, write, err := s.check(ctx, org, v, scope, ref)
	if err != nil {
		return Version{}, err
	}
	if !write {
		return Version{}, fmt.Errorf("%w: you cannot change these instructions", domain.ErrForbidden)
	}
	old, ok, err := s.Store.Get(ctx, org, scope, ref, version)
	if err != nil {
		return Version{}, err
	}
	if !ok {
		return Version{}, fmt.Errorf("%w: version", domain.ErrNotFound)
	}
	return s.write(ctx, org, v, scope, ref, old.Body, version)
}

func (s *Service) write(ctx context.Context, org string, v offices.Viewer, scope, ref, text string, restoredFrom int) (Version, error) {
	if scope == ScopeCompany {
		ref = ""
	}
	_, write, err := s.check(ctx, org, v, scope, ref)
	if err != nil {
		return Version{}, err
	}
	if !write {
		return Version{}, fmt.Errorf("%w: you cannot change these instructions", domain.ErrForbidden)
	}
	text = normalize(text)
	if utf8.RuneCountInString(text) > MaxChars {
		return Version{}, invalid("the instructions have at most %d characters", MaxChars)
	}
	cur, ok, err := s.Store.Latest(ctx, org, scope, ref)
	if err != nil {
		return Version{}, err
	}
	if ok && cur.Body == text {
		return cur, nil
	}
	if !ok && text == "" {
		return Version{}, invalid("there is nothing to save yet")
	}
	name := ""
	if m, err := s.Offices.Model(ctx, org); err == nil {
		if p, ok := m.Person(v.UserID); ok {
			name = p.Name
		}
	}
	return s.Store.Append(ctx, org, Version{ID: newID(), Scope: scope, Ref: ref, Body: text, AuthorID: v.UserID, AuthorName: name,
		RestoredFrom: restoredFrom, CreatedAt: s.now()})
}

// History lists the versions of a layer, newest first. Only the people who can change it see it.
func (s *Service) History(ctx context.Context, org string, v offices.Viewer, scope, ref string) ([]Version, error) {
	if scope == ScopeCompany {
		ref = ""
	}
	_, write, err := s.check(ctx, org, v, scope, ref)
	if err != nil {
		return nil, err
	}
	if !write {
		return nil, fmt.Errorf("%w: you cannot see the history", domain.ErrForbidden)
	}
	return s.Store.History(ctx, org, scope, ref, HistoryLimit)
}

// Text is what an agent follows: the company's text and, after it, the office's.
type Text struct {
	Company    string
	Office     string
	OfficeName string
}

// Effective is the text an agent working for the office follows: the company's and that office's, nothing else. An
// unknown or empty office, or General, gets only the company's. Errors read as "no text" for the layer they hit: the
// agent keeps working with what could be read.
func (s *Service) Effective(ctx context.Context, org, office string) Text {
	var t Text
	if cur, ok, err := s.Store.Latest(ctx, org, ScopeCompany, ""); err == nil && ok {
		t.Company = cur.Body
	}
	office = strings.TrimSpace(office)
	if office == "" || office == offices.GeneralID {
		return t
	}
	m, err := s.Offices.Model(ctx, org)
	if err != nil {
		return t
	}
	o, ok := m.Office(office)
	if !ok {
		return t
	}
	// «Cómo trabajamos» flows down the tree: the company's text, then each department above (top first), then the
	// office's own. A child cannot drop or contradict what is above it; the total is capped for the prompt.
	var parts []string
	chain := m.Ancestors(office) // nearest first
	for i := len(chain) - 1; i >= 0; i-- {
		a, ok := m.Office(chain[i])
		if !ok {
			continue
		}
		if cur, ok, err := s.Store.Latest(ctx, org, ScopeOffice, chain[i]); err == nil && ok && strings.TrimSpace(cur.Body) != "" {
			parts = append(parts, "["+a.Name+"] "+strings.TrimSpace(cur.Body))
		}
	}
	if cur, ok, err := s.Store.Latest(ctx, org, ScopeOffice, office); err == nil && ok && strings.TrimSpace(cur.Body) != "" {
		if len(parts) == 0 {
			parts = append(parts, cur.Body)
		} else {
			parts = append(parts, "["+o.Name+"] "+strings.TrimSpace(cur.Body))
		}
	}
	if len(parts) > 0 {
		t.Office, t.OfficeName = limitRunes(strings.Join(parts, "\n\n"), MaxChainLen), o.Name
	}
	return t
}

// MaxChainLen caps the text an agent receives from the departments of its branch together.
const MaxChainLen = 12000

func limitRunes(s string, n int) string {
	if r := []rune(s); len(r) > n {
		return string(r[:n])
	}
	return s
}

// MemStore is the in-memory Store (tests and the demo without a database).
type MemStore struct {
	mu   sync.Mutex
	rows map[string][]Version // org|scope|ref -> versions in order
}

func NewMemStore() *MemStore { return &MemStore{rows: map[string][]Version{}} }

func key(org, scope, ref string) string { return org + "|" + scope + "|" + ref }

func (m *MemStore) Append(_ context.Context, org string, v Version) (Version, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	k := key(org, v.Scope, v.Ref)
	v.Version = len(m.rows[k]) + 1
	m.rows[k] = append(m.rows[k], v)
	return v, nil
}

func (m *MemStore) Latest(_ context.Context, org, scope, ref string) (Version, bool, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	rows := m.rows[key(org, scope, ref)]
	if len(rows) == 0 {
		return Version{}, false, nil
	}
	return rows[len(rows)-1], true, nil
}

func (m *MemStore) Get(_ context.Context, org, scope, ref string, version int) (Version, bool, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	rows := m.rows[key(org, scope, ref)]
	if version < 1 || version > len(rows) {
		return Version{}, false, nil
	}
	return rows[version-1], true, nil
}

func (m *MemStore) History(_ context.Context, org, scope, ref string, limit int) ([]Version, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	rows := m.rows[key(org, scope, ref)]
	out := []Version{}
	for i := len(rows) - 1; i >= 0 && len(out) < limit; i-- {
		out = append(out, rows[i])
	}
	return out, nil
}
