// Package chatread is the company's rule on reading the chats an employee has with the agents
// (docs/auditoria-negocio/estructura-y-personas.md, #3). Whether the company (its compliance function) may read a
// person's chats is a decision per country (the legal entity the person works for), because the law differs: in the
// European Union the worker must be told beforehand and the reading must be proportionate, in Germany the works council
// has to agree. So:
//
//   - by default NO personal chat is readable by anybody but its owner, wherever the person is;
//   - a country (or the company-wide default "*") may allow the compliance function to read them, and only with a legal
//     basis (the law, the agreement with the workers' representatives) recorded in the rule;
//   - the employee always sees which rule applies to them, who can read, on which basis, and, where the rule says so
//     (the default when it allows reading), every read of their chats with its date and basis;
//   - every read is written to a log nobody can edit or delete.
//
// The leader of a department never reads the personal chats of the people (they see results and activity of the
// department, not text): that is not a rule of this package but of how the chats are stored (private threads belong to
// their owner), and this package is what the one path that could read them (the compliance search and export) asks.
package chatread

import (
	"context"
	"crypto/rand"
	"encoding/hex"
	"errors"
	"fmt"
	"regexp"
	"sort"
	"strings"
	"sync"
	"time"

	"aiworkforce/backend/internal/domain"
)

// Modes of a rule.
const (
	// ModeNone: the chats are readable by nobody but their owner (the default everywhere).
	ModeNone = "none"
	// ModeLegalBasis: the compliance function may read them, with the legal basis recorded in the rule.
	ModeLegalBasis = "legal_basis"
)

// DefaultCountry is the key of the company-wide rule, used for the people whose country is not set or has no rule.
const DefaultCountry = "*"

// Limits.
const (
	MinBasis = 10
	MaxBasis = 600
)

var countryRE = regexp.MustCompile(`^[A-Z]{2}$`)

// Rule is the rule of one country (an ISO 3166 alpha-2 code) or, with DefaultCountry, of everybody else.
type Rule struct {
	Country string `json:"country"`
	Mode    string `json:"mode"`
	// LegalBasis names what allows reading: the law, the agreement with the works council, the policy accepted by the
	// worker. Required (and shown to the employees) when Mode is ModeLegalBasis.
	LegalBasis string `json:"legal_basis"`
	// NotifyEmployee: every read of a person's chats is shown to that person (the default for a rule that allows
	// reading; some countries require it).
	NotifyEmployee bool      `json:"notify_employee"`
	UpdatedBy      string    `json:"updated_by,omitempty"`
	UpdatedAt      time.Time `json:"updated_at"`
}

// Allows reports whether the rule lets compliance read personal chats.
func (r Rule) Allows() bool {
	return r.Mode == ModeLegalBasis && len([]rune(strings.TrimSpace(r.LegalBasis))) >= MinBasis
}

// Validate normalizes and checks a rule.
func (r *Rule) Validate() error {
	r.Country = strings.ToUpper(strings.TrimSpace(r.Country))
	if r.Country != DefaultCountry && !countryRE.MatchString(r.Country) {
		return fmt.Errorf("%w: the country is a two-letter code (for example MX, ES, DE) or * for everybody else", domain.ErrInvalid)
	}
	r.LegalBasis = strings.TrimSpace(r.LegalBasis)
	switch r.Mode {
	case ModeNone:
		r.LegalBasis, r.NotifyEmployee = "", false
	case ModeLegalBasis:
		if n := len([]rune(r.LegalBasis)); n < MinBasis || n > MaxBasis {
			return fmt.Errorf("%w: record the legal basis or the agreement with the workers' representatives (%d to %d characters)", domain.ErrInvalid, MinBasis, MaxBasis)
		}
	default:
		return fmt.Errorf("%w: unknown mode", domain.ErrInvalid)
	}
	return nil
}

// Read is one entry of the log: the chats of OwnerID were included in a query of ReaderID.
type Read struct {
	ID       string    `json:"id"`
	OwnerID  string    `json:"owner_id"`
	ReaderID string    `json:"reader_id"`
	Via      string    `json:"via"`   // what read them: the compliance search, an export, an exceptional access case
	Basis    string    `json:"basis"` // the legal basis of the rule at that moment
	At       time.Time `json:"at"`
	// Notify: the rule of that person said they are shown the read.
	Notify bool `json:"notify"`
}

// Store keeps the rules, the country of each person and the log (memory in tests, Postgres in production).
type Store interface {
	Rules(ctx context.Context, org string) ([]Rule, error)
	PutRule(ctx context.Context, org string, r Rule) error
	DeleteRule(ctx context.Context, org, country string) error
	// Countries maps a user id to its country code (people without one are not in the map).
	Countries(ctx context.Context, org string) (map[string]string, error)
	// SetCountry stores the country of a person ("" removes it).
	SetCountry(ctx context.Context, org, user, country, by string) error
	AddReads(ctx context.Context, org string, rs []Read) error
	// Reads returns the reads of one person's chats, newest first.
	Reads(ctx context.Context, org, owner string, limit int) ([]Read, error)
}

// Service applies the rules.
type Service struct {
	Store Store
	Now   func() time.Time
	// OnRead (optional) runs after the reads were stored; the host writes them to the audit trail.
	OnRead func(ctx context.Context, org string, reads []Read)
}

func (s *Service) now() time.Time {
	if s != nil && s.Now != nil {
		return s.Now().UTC()
	}
	return time.Now().UTC()
}

func newID() string {
	b := make([]byte, 8)
	_, _ = rand.Read(b)
	return "cr-" + hex.EncodeToString(b)
}

// Effective is the rule that applies to one person and the country it came from.
type Effective struct {
	Rule Rule
	// Country is the person's country ("" when it is not set); the rule may still be the default one.
	Country string
}

func resolve(rules map[string]Rule, countries map[string]string, user string) Effective {
	c := countries[user]
	if r, ok := rules[c]; ok && c != "" {
		return Effective{Rule: r, Country: c}
	}
	if r, ok := rules[DefaultCountry]; ok {
		return Effective{Rule: r, Country: c}
	}
	return Effective{Rule: Rule{Country: DefaultCountry, Mode: ModeNone}, Country: c}
}

func (s *Service) load(ctx context.Context, org string) (map[string]Rule, map[string]string, error) {
	rs, err := s.Store.Rules(ctx, org)
	if err != nil {
		return nil, nil, err
	}
	cs, err := s.Store.Countries(ctx, org)
	if err != nil {
		return nil, nil, err
	}
	m := map[string]Rule{}
	for _, r := range rs {
		m[r.Country] = r
	}
	return m, cs, nil
}

// For returns the rule that applies to a person.
func (s *Service) For(ctx context.Context, org, user string) (Effective, error) {
	rules, countries, err := s.load(ctx, org)
	if err != nil {
		return Effective{}, err
	}
	return resolve(rules, countries, user), nil
}

// Rules returns the rules of the company, the default one first, then by country.
func (s *Service) Rules(ctx context.Context, org string) ([]Rule, error) {
	rs, err := s.Store.Rules(ctx, org)
	if err != nil {
		return nil, err
	}
	sort.Slice(rs, func(i, j int) bool {
		if (rs[i].Country == DefaultCountry) != (rs[j].Country == DefaultCountry) {
			return rs[i].Country == DefaultCountry
		}
		return rs[i].Country < rs[j].Country
	})
	return rs, nil
}

// Put stores a rule of the company. Changing it is audited by the caller.
func (s *Service) Put(ctx context.Context, org string, r Rule, by string) (Rule, error) {
	if err := r.Validate(); err != nil {
		return Rule{}, err
	}
	r.UpdatedBy, r.UpdatedAt = by, s.now()
	return r, s.Store.PutRule(ctx, org, r)
}

// Delete removes the rule of a country (its people fall back to the default rule).
func (s *Service) Delete(ctx context.Context, org, country string) error {
	country = strings.ToUpper(strings.TrimSpace(country))
	return s.Store.DeleteRule(ctx, org, country)
}

// SetCountry sets the country of a person ("" clears it).
func (s *Service) SetCountry(ctx context.Context, org, user, country, by string) error {
	country = strings.ToUpper(strings.TrimSpace(country))
	if country != "" && !countryRE.MatchString(country) {
		return fmt.Errorf("%w: the country is a two-letter code (for example MX, ES, DE)", domain.ErrInvalid)
	}
	if strings.TrimSpace(user) == "" {
		return fmt.Errorf("%w: choose a person", domain.ErrInvalid)
	}
	return s.Store.SetCountry(ctx, org, user, country, by)
}

// Allow returns, of the given owners, the ones whose personal chats the reader may read under the rules (it
// implements compliance.ChatPolicy). Anybody not named by a rule that allows it is left out.
func (s *Service) Allow(ctx context.Context, org, reader string, owners []string) ([]string, error) {
	if len(owners) == 0 {
		return nil, nil
	}
	rules, countries, err := s.load(ctx, org)
	if err != nil {
		return nil, err
	}
	var out []string
	for _, o := range owners {
		if resolve(rules, countries, o).Rule.Allows() {
			out = append(out, o)
		}
	}
	return out, nil
}

// Read records that the reader's query included the chats of the owners (it implements compliance.ChatPolicy). It is
// written before the result leaves, with the legal basis in force at that moment.
func (s *Service) Read(ctx context.Context, org, reader, via string, owners []string) error {
	if len(owners) == 0 {
		return nil
	}
	rules, countries, err := s.load(ctx, org)
	if err != nil {
		return err
	}
	at := s.now()
	rows := make([]Read, 0, len(owners))
	for _, o := range owners {
		e := resolve(rules, countries, o)
		rows = append(rows, Read{ID: newID(), OwnerID: o, ReaderID: reader, Via: via, Basis: e.Rule.LegalBasis, At: at, Notify: e.Rule.NotifyEmployee})
	}
	if err := s.Store.AddReads(ctx, org, rows); err != nil {
		return err
	}
	if s.OnRead != nil {
		s.OnRead(ctx, org, rows)
	}
	return nil
}

// Notice is what one person is told about their own chats.
type Notice struct {
	// Readable: somebody other than them can read their personal chats.
	Readable bool `json:"readable"`
	// Readers names who can (the function, never a person); empty when nobody can.
	Readers []string `json:"readers"`
	Country string   `json:"country"`
	// LegalBasis is shown when Readable.
	LegalBasis string `json:"legal_basis,omitempty"`
	// ReadsShown: every read of their chats is listed to them (Reads).
	ReadsShown bool `json:"reads_shown"`
	// LeaderReads is always false: the leader of a department never reads the text of a personal chat.
	LeaderReads bool   `json:"leader_reads"`
	Reads       []Read `json:"reads"`
}

// NoticeFor builds the notice of a person, with their reads when the rule shows them.
func (s *Service) NoticeFor(ctx context.Context, org, user string) (Notice, error) {
	e, err := s.For(ctx, org, user)
	if err != nil {
		return Notice{}, err
	}
	n := Notice{Readers: []string{}, Country: e.Country, Reads: []Read{}}
	if e.Rule.Allows() {
		n.Readable, n.Readers, n.LegalBasis, n.ReadsShown = true, []string{"compliance"}, e.Rule.LegalBasis, e.Rule.NotifyEmployee
	}
	// reads that happened while a rule that shows them was in force stay visible even if the rule changed later
	reads, err := s.Store.Reads(ctx, org, user, 200)
	if err != nil {
		return Notice{}, err
	}
	for _, r := range reads {
		if r.Notify {
			r.ReaderID = "" // the employee is told it was Cumplimiento, never which person
			n.Reads = append(n.Reads, r)
		}
	}
	n.ReadsShown = n.ReadsShown || len(n.Reads) > 0
	return n, nil
}

// ErrNotFound is returned when there is no such rule.
var ErrNotFound = errors.New("chatread: not found")

// MemStore is the in-memory Store (tests).
type MemStore struct {
	mu    sync.Mutex
	rules map[string]map[string]Rule
	ctry  map[string]map[string]string
	reads map[string][]Read
}

func (m *MemStore) Rules(_ context.Context, org string) ([]Rule, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	var out []Rule
	for _, r := range m.rules[org] {
		out = append(out, r)
	}
	return out, nil
}

func (m *MemStore) PutRule(_ context.Context, org string, r Rule) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	if m.rules == nil {
		m.rules = map[string]map[string]Rule{}
	}
	if m.rules[org] == nil {
		m.rules[org] = map[string]Rule{}
	}
	m.rules[org][r.Country] = r
	return nil
}

func (m *MemStore) DeleteRule(_ context.Context, org, country string) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	delete(m.rules[org], country)
	return nil
}

func (m *MemStore) Countries(_ context.Context, org string) (map[string]string, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	out := map[string]string{}
	for k, v := range m.ctry[org] {
		out[k] = v
	}
	return out, nil
}

func (m *MemStore) SetCountry(_ context.Context, org, user, country, _ string) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	if m.ctry == nil {
		m.ctry = map[string]map[string]string{}
	}
	if m.ctry[org] == nil {
		m.ctry[org] = map[string]string{}
	}
	if country == "" {
		delete(m.ctry[org], user)
	} else {
		m.ctry[org][user] = country
	}
	return nil
}

func (m *MemStore) AddReads(_ context.Context, org string, rs []Read) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	if m.reads == nil {
		m.reads = map[string][]Read{}
	}
	m.reads[org] = append(m.reads[org], rs...)
	return nil
}

func (m *MemStore) Reads(_ context.Context, org, owner string, limit int) ([]Read, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	var out []Read
	all := m.reads[org]
	for i := len(all) - 1; i >= 0 && len(out) < limit; i-- {
		if all[i].OwnerID == owner {
			out = append(out, all[i])
		}
	}
	return out, nil
}
