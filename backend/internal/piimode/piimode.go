// Package piimode keeps, per department, what the agents do with national and bank identifiers (RFC, CURP, IBAN,
// CLABE...): hide them from the model (the default), hide them and keep the markers in the answer, or let them through
// because the department's task needs them (payroll). The server decides; the runtime only obeys
// (agent-runtime/app/pii.py). Changing it is for the platform administration (IT) and compliance functions (api layer);
// the leader of the department sees it and can ask for a change. Every change is audited by the api layer (who, when,
// old -> new).
package piimode

import (
	"context"
	"fmt"
	"strings"
	"sync"
	"time"

	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/offices"
)

const (
	Mask   = "mask"
	Strict = "strict"
	Allow  = "allow"
)

// Modes is the closed list, safest first.
var Modes = []string{Mask, Strict, Allow}

// Setting is the stored mode of one department.
type Setting struct {
	OfficeID  string    `json:"office_id"`
	Mode      string    `json:"mode"`
	UpdatedBy string    `json:"updated_by,omitempty"`
	UpdatedAt time.Time `json:"updated_at"`
}

// Store keeps the settings (memory, or Postgres: migration 1180). A department without a row is Mask.
type Store interface {
	Get(ctx context.Context, org, office string) (Setting, bool, error)
	Put(ctx context.Context, org string, s Setting) error
}

// Offices is what the service needs of the offices model.
type Offices interface {
	Model(ctx context.Context, org string) (*offices.Model, error)
}

// Service reads and writes the settings.
type Service struct {
	Store   Store
	Offices Offices
	Now     func() time.Time
}

// View is what a viewer gets of one department.
type View struct {
	OfficeID   string     `json:"office_id"`
	OfficeName string     `json:"office_name"`
	Mode       string     `json:"mode"`
	UpdatedBy  string     `json:"updated_by,omitempty"`
	UpdatedAt  *time.Time `json:"updated_at,omitempty"`
	// CanRequest: the viewer leads the department and may ask the platform administration or compliance for a change.
	CanRequest bool `json:"can_request"`
}

// Valid says whether mode is one of the three.
func Valid(mode string) bool {
	for _, m := range Modes {
		if m == mode {
			return true
		}
	}
	return false
}

func (s *Service) now() time.Time {
	if s.Now != nil {
		return s.Now().UTC()
	}
	return time.Now().UTC()
}

func (s *Service) office(ctx context.Context, org string, v offices.Viewer, office string) (*offices.Model, offices.Office, error) {
	m, err := s.Offices.Model(ctx, org)
	if err != nil {
		return nil, offices.Office{}, err
	}
	o, ok := m.Office(office)
	// An office that does not exist, or one the viewer cannot enter, is not found (a private one is not told apart).
	if !ok || !m.CanEnter(v, office) {
		return nil, offices.Office{}, fmt.Errorf("%w: office", domain.ErrNotFound)
	}
	return m, o, nil
}

// Get is the mode of a department for a viewer who can enter it.
func (s *Service) Get(ctx context.Context, org string, v offices.Viewer, office string) (View, error) {
	m, o, err := s.office(ctx, org, v, strings.TrimSpace(office))
	if err != nil {
		return View{}, err
	}
	out := View{OfficeID: o.ID, OfficeName: o.Name, Mode: Mask, CanRequest: m.CanManage(v, o.ID)}
	cur, ok, err := s.Store.Get(ctx, org, o.ID)
	if err != nil {
		return View{}, err
	}
	if ok {
		at := cur.UpdatedAt
		out.Mode, out.UpdatedBy, out.UpdatedAt = cur.Mode, cur.UpdatedBy, &at
	}
	return out, nil
}

// Set changes the mode. The caller (api layer) has already checked the platform or compliance function; the department
// must exist. It returns the old and the new mode so the change can be audited.
func (s *Service) Set(ctx context.Context, org, actor, office, mode string) (old string, now Setting, err error) {
	mode = strings.ToLower(strings.TrimSpace(mode))
	if !Valid(mode) {
		return "", Setting{}, fmt.Errorf("%w: mode must be mask, strict or allow", domain.ErrInvalid)
	}
	office = strings.TrimSpace(office)
	m, err := s.Offices.Model(ctx, org)
	if err != nil {
		return "", Setting{}, err
	}
	if _, ok := m.Office(office); !ok {
		return "", Setting{}, fmt.Errorf("%w: office", domain.ErrNotFound)
	}
	old = Mask
	if cur, ok, err := s.Store.Get(ctx, org, office); err != nil {
		return "", Setting{}, err
	} else if ok {
		old = cur.Mode
	}
	now = Setting{OfficeID: office, Mode: mode, UpdatedBy: actor, UpdatedAt: s.now()}
	if err := s.Store.Put(ctx, org, now); err != nil {
		return "", Setting{}, err
	}
	return old, now, nil
}

// ModeFor is what travels to the runtime for an agent working for the office: "" (the default, masked) unless the
// department chose otherwise. Errors read as the default: the safest mode.
func (s *Service) ModeFor(ctx context.Context, org, office string) string {
	office = strings.TrimSpace(office)
	if office == "" {
		return ""
	}
	cur, ok, err := s.Store.Get(ctx, org, office)
	if err != nil || !ok || cur.Mode == Mask {
		return ""
	}
	return cur.Mode
}

// MemStore is the in-memory Store (tests and the demo without a database).
type MemStore struct {
	mu   sync.Mutex
	rows map[string]Setting
}

func NewMemStore() *MemStore { return &MemStore{rows: map[string]Setting{}} }

func (m *MemStore) Get(_ context.Context, org, office string) (Setting, bool, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	s, ok := m.rows[org+"|"+office]
	return s, ok, nil
}

func (m *MemStore) Put(_ context.Context, org string, s Setting) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	m.rows[org+"|"+s.OfficeID] = s
	return nil
}
