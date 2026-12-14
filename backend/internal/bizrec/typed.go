package bizrec

import (
	"context"
	"errors"
	"strings"
	"time"

	"aiworkforce/backend/internal/domain"
)

// Coded is an error whose message is a CODE, never a sentence: the screens render the code in the language of the
// person (frontend/src/lib/errors.ts, «err.c.*»). Base says the class (ErrInvalid, ErrForbidden, ErrNotFound, ErrConflict).
type Coded struct {
	Code string
	Base error
}

func (e *Coded) Error() string { return e.Code }
func (e *Coded) Unwrap() error { return e.Base }

// Refuse builds a coded refusal of the class base.
func Refuse(base error, code string) error { return &Coded{Code: code, Base: base} }

// CodeOf returns the code of a coded error.
func CodeOf(err error) (string, bool) {
	var c *Coded
	if errors.As(err, &c) {
		return c.Code, true
	}
	return "", false
}

// Shortcuts for the four classes.
func BadInput(code string) error   { return Refuse(domain.ErrInvalid, code) }
func NotAllowed(code string) error { return Refuse(domain.ErrForbidden, code) }
func Missing(code string) error    { return Refuse(domain.ErrNotFound, code) }
func Clash(code string) error      { return Refuse(domain.ErrConflict, code) }

// Meta is what every typed record carries besides its own fields (it mirrors the columns of Record).
type Meta struct {
	ID        string    `json:"id"`
	OfficeID  string    `json:"office_id"`
	ParentID  string    `json:"parent_id,omitempty"`
	Status    string    `json:"status"`
	CreatedBy string    `json:"created_by"`
	CreatedAt time.Time `json:"created_at"`
	UpdatedAt time.Time `json:"updated_at"`
}

// GetMeta lets a typed record (that embeds Meta) be stored through ToRecord.
func (m *Meta) GetMeta() *Meta { return m }

// HasMeta is implemented by every struct that embeds Meta (through a pointer).
type HasMeta interface{ GetMeta() *Meta }

// FromRecord decodes the typed content and restores the columns over it (the columns win).
func FromRecord[T any](r Record) T {
	var v T
	_ = r.Decode(&v)
	if h, ok := any(&v).(HasMeta); ok {
		m := h.GetMeta()
		m.ID, m.OfficeID, m.ParentID, m.Status, m.CreatedBy, m.CreatedAt, m.UpdatedAt = r.ID, r.OfficeID, r.ParentID, r.Status, r.CreatedBy, r.CreatedAt, r.UpdatedAt
	}
	return v
}

// ToRecord packs a typed record of a kind for the store.
func ToRecord(kind string, v HasMeta) (Record, error) {
	m := v.GetMeta()
	r := Record{ID: m.ID, Kind: kind, OfficeID: m.OfficeID, ParentID: m.ParentID, Status: m.Status, CreatedBy: m.CreatedBy, CreatedAt: m.CreatedAt, UpdatedAt: m.UpdatedAt}
	if err := r.Encode(v); err != nil {
		return Record{}, err
	}
	return r, nil
}

// Save stores a typed record, stamping the update time.
func (c Core) Save(ctx context.Context, org, kind string, v HasMeta) error {
	m := v.GetMeta()
	m.UpdatedAt = c.Clock()
	r, err := ToRecord(kind, v)
	if err != nil {
		return err
	}
	return c.Store.Put(ctx, org, r)
}

// NewMeta starts the meta of a new record of an office.
func (c Core) NewMeta(a Actor, office, status string) Meta {
	now := c.Clock()
	return Meta{ID: NewID(), OfficeID: office, Status: status, CreatedBy: a.ID, CreatedAt: now, UpdatedAt: now}
}

// ReadTyped loads a record of the kind the actor may read and decodes it. A record the actor may not read, one of
// another kind and a missing one all answer the same «not found».
func ReadTyped[T any](ctx context.Context, c Core, org string, a Actor, kind, id string) (T, View, error) {
	var zero T
	r, v, err := c.Load(ctx, org, a, kind, id)
	if err != nil {
		return zero, v, Missing("ofi_not_found")
	}
	return FromRecord[T](r), v, nil
}

// ListTyped returns the typed records of a kind the actor may read, newest first.
func ListTyped[T any](ctx context.Context, c Core, org string, a Actor, kind string) ([]T, View, error) {
	rs, v, err := c.ListVisible(ctx, org, a, kind)
	if err != nil {
		return nil, v, err
	}
	out := make([]T, 0, len(rs))
	for _, r := range rs {
		out = append(out, FromRecord[T](r))
	}
	return out, v, nil
}

// RequireOffice checks the office of a new record: given, existing and one the actor belongs to (or leads the branch of).
// The administrators are not exempt: a record is written from the department it belongs to.
func (c Core) RequireOffice(ctx context.Context, org string, a Actor, office string) (View, error) {
	v := c.View(ctx, org)
	if office == "" {
		return v, BadInput("ofi_office_required")
	}
	if m := v.Model(); m != nil {
		o, ok := m.Office(office)
		if !ok {
			return v, Missing("ofi_not_found")
		}
		if o.General {
			return v, BadInput("ofi_not_a_department") // the company-wide office keeps no working records of a trade
		}
	}
	if !v.Member(a, office) {
		return v, NotAllowed("ofi_other_office")
	}
	return v, nil
}

// Text cleans a free text and answers with codes.
func (c Core) Text(s string, max int, required bool) (string, error) {
	t, err := c.Clean("x", s, max, required)
	if err == nil {
		return t, nil
	}
	if required && strings.TrimSpace(s) == "" {
		return "", BadInput("ofi_required")
	}
	if len([]rune(s)) > max {
		return "", BadInput("ofi_too_long")
	}
	return "", BadInput("ofi_instructions")
}
