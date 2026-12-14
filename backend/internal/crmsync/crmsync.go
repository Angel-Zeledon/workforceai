// Package crmsync is how the agents touch the company's CRM without replacing it (ventas-y-servicio.md, C3 and C4).
// The CRM stays the source of truth; the agent READS it (through the company's MCP server or API under one of the
// profiles of internal/erpprofiles) and never writes: a write is a PROPOSED CHANGE that the OWNER OF THE RECORD approves
// in one click, or in batch for the weekly pipeline clean-up. Only fields the department allowed can be proposed, and
// every applied change keeps who proposed it, who approved it, when and the previous value.
package crmsync

import (
	"context"
	"fmt"
	"slices"
	"strings"
	"time"

	"github.com/google/uuid"

	"aiworkforce/backend/internal/erpprofiles"
	"aiworkforce/backend/internal/sdoc"
)

const (
	KindChange   = "crm_change"
	KindSettings = "crm_settings"
)

// Statuses of a proposed change.
const (
	Proposed = "proposed"
	Applied  = "applied"  // approved and written to the CRM
	Approved = "approved" // approved; the CRM write is not wired (the owner copies it) or is pending
	Rejected = "rejected"
	Failed   = "failed" // approved but the CRM refused it; nothing changed there
)

// DefaultAllowed are the fields an agent may propose to change until the department says otherwise. Money and owner
// are deliberately not in it.
var DefaultAllowed = []string{"next_step", "close_date", "stage", "notes"}

// Change is one proposed edit to one CRM record.
type Change struct {
	ID         string `json:"id"`
	OfficeID   string `json:"office_id"`
	Profile    string `json:"profile"`
	Object     string `json:"object"` // opportunity | account | contact
	RecordID   string `json:"record_id"`
	RecordName string `json:"record_name"`
	OwnerID    string `json:"owner_id"` // who answers for the record: the only one who approves it
	Field      string `json:"field"`
	OldValue   string `json:"old_value"` // the version the proposal was made on, sealed with it
	NewValue   string `json:"new_value"`
	Reason     string `json:"reason"`
	// ReasonCode and ReasonArgs: when the system proposed the change ("overdue_push", "stale_cold"), the reason as a code the
	// screens translate; empty when an agent or a person wrote the Reason.
	ReasonCode string     `json:"reason_code,omitempty"`
	ReasonArgs []string   `json:"reason_args,omitempty"`
	Source     string     `json:"source"` // who proposed: "agent:<id>", "hygiene" or a person
	BatchID    string     `json:"batch_id,omitempty"`
	Status     string     `json:"status"`
	ProposedAt time.Time  `json:"proposed_at"`
	DecidedBy  string     `json:"decided_by,omitempty"`
	DecidedAt  *time.Time `json:"decided_at,omitempty"`
	AppliedAt  *time.Time `json:"applied_at,omitempty"`
	Error      string     `json:"error,omitempty"`
}

// Executor writes an approved change to the CRM (through the MCP connection of the profile). Nil: the change stays
// «approved» for the owner to copy.
type Executor interface {
	Apply(ctx context.Context, org string, c Change) error
}

// Settings of a department.
type Settings struct {
	OfficeID string   `json:"office_id"`
	Profile  string   `json:"profile"`
	Allowed  []string `json:"allowed_fields"`
}

// Service holds the rules.
type Service struct {
	Store sdoc.Store
	Exec  Executor
	Now   func() time.Time
	Audit func(ctx context.Context, org, actor, action, id string, d map[string]any)
}

func (s *Service) now() time.Time {
	if s.Now != nil {
		return s.Now().UTC()
	}
	return time.Now().UTC()
}

func (s *Service) audit(ctx context.Context, org, actor, action, id string, d map[string]any) {
	if s.Audit != nil {
		s.Audit(ctx, org, actor, action, id, d)
	}
}

// SetSettings stores the CRM profile and the fields the agents may propose for a department.
func (s *Service) SetSettings(ctx context.Context, org, actor string, st Settings) (Settings, error) {
	if !erpprofiles.Valid(st.Profile) {
		return st, sdoc.Invalid("crm_profile", "Elige uno de los CRM de la lista.")
	}
	for i, f := range st.Allowed {
		st.Allowed[i] = strings.ToLower(strings.TrimSpace(f))
		if st.Allowed[i] == "" || st.Allowed[i] == "owner" || st.Allowed[i] == "opportunity_owner" {
			return st, sdoc.Invalid("crm_field", "El dueño del registro no se puede cambiar desde un agente.")
		}
	}
	if err := sdoc.PutJSON(ctx, s.Store, org, KindSettings, st.OfficeID, st.OfficeID, st, s.now()); err != nil {
		return st, err
	}
	s.audit(ctx, org, actor, "crm.settings_changed", st.OfficeID, map[string]any{"profile": st.Profile, "fields": st.Allowed})
	return st, nil
}

// GetSettings returns the settings of a department (defaults when none).
func (s *Service) GetSettings(ctx context.Context, org, office string) Settings {
	st, err := sdoc.GetJSON[Settings](ctx, s.Store, org, KindSettings, office)
	if err != nil {
		return Settings{OfficeID: office, Allowed: slices.Clone(DefaultAllowed)}
	}
	if len(st.Allowed) == 0 {
		st.Allowed = slices.Clone(DefaultAllowed)
	}
	return st
}

// ProposeInput is what an agent (or a person) proposes.
type ProposeInput struct {
	Profile    string   `json:"profile"`
	Object     string   `json:"object"`
	RecordID   string   `json:"record_id"`
	RecordName string   `json:"record_name"`
	OwnerID    string   `json:"owner_id"`
	Field      string   `json:"field"`
	OldValue   string   `json:"old_value"`
	NewValue   string   `json:"new_value"`
	Reason     string   `json:"reason"`
	ReasonCode string   `json:"-"` // set by the system only
	ReasonArgs []string `json:"-"`
	Source     string   `json:"-"` // always the caller: nobody proposes in another's name
	BatchID    string   `json:"-"`
}

// Propose records a proposed change. It never touches the CRM.
func (s *Service) Propose(ctx context.Context, org, office string, in ProposeInput) (Change, error) {
	st := s.GetSettings(ctx, org, office)
	profile := in.Profile
	if profile == "" {
		profile = st.Profile
	}
	if !erpprofiles.Valid(profile) {
		return Change{}, sdoc.Invalid("crm_profile", "Este departamento todavía no tiene un CRM configurado.")
	}
	field := strings.ToLower(strings.TrimSpace(in.Field))
	if !slices.Contains(st.Allowed, field) {
		return Change{}, sdoc.Forbidden("crm_field_not_allowed", fmt.Sprintf("El campo «%s» no está permitido para cambios propuestos por agentes en este departamento.", in.Field))
	}
	if strings.TrimSpace(in.RecordID) == "" || strings.TrimSpace(in.NewValue) == "" {
		return Change{}, sdoc.Invalid("crm_change_incomplete", "Un cambio propuesto necesita el registro y el valor nuevo.")
	}
	if in.OldValue == in.NewValue {
		return Change{}, sdoc.Invalid("crm_change_same", "El valor nuevo es igual al actual.")
	}
	obj := in.Object
	if obj == "" {
		obj = "opportunity"
	}
	c := Change{ID: uuid.NewString(), OfficeID: office, Profile: profile, Object: obj, RecordID: in.RecordID, RecordName: in.RecordName,
		OwnerID: in.OwnerID, Field: field, OldValue: in.OldValue, NewValue: in.NewValue, Reason: in.Reason, ReasonCode: in.ReasonCode, ReasonArgs: in.ReasonArgs, Source: in.Source,
		BatchID: in.BatchID, Status: Proposed, ProposedAt: s.now()}
	if err := sdoc.PutJSON(ctx, s.Store, org, KindChange, c.ID, office, c, c.ProposedAt); err != nil {
		return Change{}, err
	}
	s.audit(ctx, org, in.Source, "crm.change_proposed", c.ID, map[string]any{"office_id": office, "record": c.RecordID, "field": field})
	return c, nil
}

// List returns the changes of a department with the status (all when empty), newest first.
func (s *Service) List(ctx context.Context, org, office, status string) ([]Change, error) {
	all, err := sdoc.ListJSON[Change](ctx, s.Store, org, KindChange)
	if err != nil {
		return nil, err
	}
	var out []Change
	for i := len(all) - 1; i >= 0; i-- {
		if all[i].OfficeID == office && (status == "" || all[i].Status == status) {
			out = append(out, all[i])
		}
	}
	return out, nil
}

// Decide approves or rejects one change. Only the owner of the record decides; when the CRM names no owner the
// department leader does (asLead). Whoever proposed it never approves it.
func (s *Service) Decide(ctx context.Context, org, office, id, actor string, approve, asLead bool) (Change, error) {
	c, err := sdoc.GetJSON[Change](ctx, s.Store, org, KindChange, id)
	if err != nil || c.OfficeID != office {
		return Change{}, sdoc.NotFound("Ese cambio")
	}
	if c.Status != Proposed {
		return c, sdoc.Conflict("crm_decided", "Este cambio ya se decidió.")
	}
	if c.Source == actor {
		return c, sdoc.Forbidden("crm_self_approve", "Quien propone un cambio no puede aprobarlo.")
	}
	switch {
	case c.OwnerID != "" && c.OwnerID == actor:
	case c.OwnerID == "" && asLead:
	default:
		return c, sdoc.Forbidden("crm_not_owner", "Solo el dueño del registro puede aprobar este cambio.")
	}
	now := s.now()
	c.DecidedBy, c.DecidedAt = actor, &now
	if !approve {
		c.Status = Rejected
	} else {
		c.Status = Approved
		if s.Exec != nil {
			if err := s.Exec.Apply(ctx, org, c); err != nil {
				c.Status, c.Error = Failed, "El CRM no aceptó el cambio; el registro sigue como estaba."
			} else {
				c.Status, c.AppliedAt = Applied, &now
			}
		}
	}
	if err := sdoc.PutJSON(ctx, s.Store, org, KindChange, c.ID, office, c, now); err != nil {
		return c, err
	}
	s.audit(ctx, org, actor, "crm.change_"+c.Status, c.ID, map[string]any{"record": c.RecordID, "field": c.Field, "old": c.OldValue, "new": c.NewValue})
	return c, nil
}

// BatchResult is the outcome for one change of a batch.
type BatchResult struct {
	ID     string `json:"id"`
	Status string `json:"status"`
	Error  string `json:"error,omitempty"`
}

// DecideBatch approves or rejects many changes at once. Each one still needs ITS owner: a batch never approves what
// the actor does not own (those come back with the reason, untouched).
func (s *Service) DecideBatch(ctx context.Context, org, office, actor string, ids []string, approve, asLead bool) []BatchResult {
	out := make([]BatchResult, 0, len(ids))
	for _, id := range ids {
		c, err := s.Decide(ctx, org, office, id, actor, approve, asLead)
		r := BatchResult{ID: id, Status: c.Status}
		if err != nil {
			r.Status = "skipped"
			if e, ok := sdoc.AsError(err); ok {
				r.Error = e.Msg
			} else {
				r.Error = err.Error()
			}
		}
		out = append(out, r)
	}
	return out
}
