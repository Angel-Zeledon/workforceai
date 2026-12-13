// Package sharedsvc is "Servicios compartidos": a department (Finanzas, RR. HH., TI) marked as a service of the whole
// company (docs/auditoria-negocio/estructura-y-personas.md #7).
//
// Marking a department changes three things and nothing else:
//   - the other departments see it in the directory as a service and send it requests (internal/xreq: a form, the
//     attachments of the requester's own department, the service's leader approves, its own agents work);
//   - the requester sees only the status and the delivered result of its own requests, never the service's files, memory
//     or other requests; the service sees only what each requester sent, never the requester's other files;
//   - what the work costs is charged back to the department that asked, not to the service (internal/chargeback).
//
// The department stays as sealed as before: marking it opens a door for requests, not for reading.
package sharedsvc

import (
	"context"
	"errors"
	"sort"
	"strings"
	"sync"
	"time"

	"aiworkforce/backend/internal/domain"
)

// MaxDescription bounds the text that says what the service offers.
const MaxDescription = 600

// Service is a department marked as a shared service.
type Service struct {
	OfficeID    string    `json:"office_id"`
	Description string    `json:"description,omitempty"`
	EnabledBy   string    `json:"enabled_by,omitempty"`
	EnabledAt   time.Time `json:"enabled_at"`
}

// Store is the persistence (memory for tests and the demo, Postgres in production).
type Store interface {
	Put(ctx context.Context, org string, s Service) error
	Delete(ctx context.Context, org, office string) error
	List(ctx context.Context, org string) ([]Service, error)
}

// Error carries a stable code and a plain sentence (in Spanish).
type Error struct {
	Code string
	Msg  string
	Kind error
}

func (e *Error) Error() string { return e.Msg }
func (e *Error) Unwrap() error { return e.Kind }

// Registry marks and lists shared services.
type Registry struct {
	Store Store
	Now   func() time.Time
	Audit func(ctx context.Context, org, actor, action, id string, details map[string]any)
}

func (r *Registry) now() time.Time {
	if r.Now != nil {
		return r.Now().UTC()
	}
	return time.Now().UTC()
}

// Enable marks the office as a shared service (General is the whole company: it is never one).
func (r *Registry) Enable(ctx context.Context, org, by, office, description string) (Service, error) {
	office = strings.TrimSpace(office)
	if office == "" || office == "general" {
		return Service{}, &Error{Code: "office_invalid", Msg: "Elige un departamento: General es de toda la empresa.", Kind: domain.ErrInvalid}
	}
	description = strings.TrimSpace(description)
	if rs := []rune(description); len(rs) > MaxDescription {
		description = string(rs[:MaxDescription])
	}
	s := Service{OfficeID: office, Description: description, EnabledBy: by, EnabledAt: r.now()}
	if err := r.Store.Put(ctx, org, s); err != nil {
		return Service{}, err
	}
	if r.Audit != nil {
		r.Audit(ctx, org, by, "shared_service.enabled", office, nil)
	}
	return s, nil
}

// Disable stops the department being a shared service: its request types stay, the charge goes back to it.
func (r *Registry) Disable(ctx context.Context, org, by, office string) error {
	if err := r.Store.Delete(ctx, org, office); err != nil {
		return err
	}
	if r.Audit != nil {
		r.Audit(ctx, org, by, "shared_service.disabled", office, nil)
	}
	return nil
}

// List returns the shared services of the organization.
func (r *Registry) List(ctx context.Context, org string) ([]Service, error) {
	return r.Store.List(ctx, org)
}

// Is reports whether the office is a shared service.
func (r *Registry) Is(ctx context.Context, org, office string) (bool, error) {
	all, err := r.Store.List(ctx, org)
	if err != nil {
		return false, err
	}
	for _, s := range all {
		if s.OfficeID == office {
			return true, nil
		}
	}
	return false, nil
}

// MemStore is the Store in memory.
type MemStore struct {
	mu sync.Mutex
	m  map[string]Service
}

var _ Store = (*MemStore)(nil)

// NewMemStore builds an empty store.
func NewMemStore() *MemStore { return &MemStore{m: map[string]Service{}} }

func (m *MemStore) Put(_ context.Context, org string, s Service) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	m.m[org+"\x00"+s.OfficeID] = s
	return nil
}

func (m *MemStore) Delete(_ context.Context, org, office string) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	delete(m.m, org+"\x00"+office)
	return nil
}

func (m *MemStore) List(_ context.Context, org string) ([]Service, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	var out []Service
	for k, s := range m.m {
		if strings.HasPrefix(k, org+"\x00") {
			out = append(out, s)
		}
	}
	sort.Slice(out, func(i, j int) bool { return out[i].OfficeID < out[j].OfficeID })
	return out, nil
}

// ErrNotShared is returned by callers that need a shared service and got another department.
var ErrNotShared = errors.New("not a shared service")
