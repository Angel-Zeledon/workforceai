// Package hrlegal is the work of Recursos Humanos and Legal y Cumplimiento (docs/auditoria-negocio/departamentos/rrhh-y-legal.md,
// changes C-02, C-03, C-04, C-06, C-07, C-08, C-10, C-11, C-16, C-17, C-18):
//
//	contracts.go      calendar of contracts: key dates with citations, notice deadlines, reminders, renewals as tasks
//	transparency.go   pack for the works council / union / DPO (ET art. 64.4.d, AI Act art. 26(7)) and its delivery
//	payroll.go        pre-review of the payroll file: anomalies for the payroll owner ONLY; it never computes payroll
//	cases.go          confidential case with a closed circle, access log and legal hold
//	sensitive.go      sensitive narrative in the HR chat: route to the COMPANY's own channel, store nothing
//	signing.go        powers matrix, hand-off of the final document to an e-signature provider, archive of the signed copy
//	records.go        records of processing (RoPA) per agent, rights requests (ARCO/DSAR), training calendar, offboarding
//
// Rules are decided here, never in a screen. Two tables hold everything (migration 1490): hl_docs for work objects and
// hl_private for what only named people may read (cases, payroll). hl_private is excluded from the organization export.
//
// The whistleblowing channel is the COMPANY's own (owner decision 2026-12-13): this package never records or investigates
// a report. It only routes the person to the channel Legal/compliance configured. A confidential case is an internal
// matter opened by HR or Legal staff (investigation, litigation); it is not an intake of reports.
package hrlegal

import (
	"context"
	"crypto/rand"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"slices"
	"sort"
	"strings"
	"sync"
	"time"

	"aiworkforce/backend/internal/domain"
)

// Kinds of document. Private kinds live in hl_private.
const (
	KindSettings   = "settings"
	KindContract   = "contract"
	KindTask       = "task"
	KindPack       = "pack"
	KindDelivery   = "pack_delivery"
	KindPower      = "power"
	KindEnvelope   = "envelope"
	KindProcessing = "processing"
	KindDPIA       = "dpia"
	KindRights     = "rights_request"
	KindTraining   = "training"
	KindCert       = "training_cert"
	KindLeaver     = "leaver_checklist"
	KindSalaryRec  = "salary_change"

	KindCase        = "case"
	KindCaseNote    = "case_note"
	KindCaseAccess  = "case_access"
	KindPayrollRun  = "payroll_review"
	KindPayrollSnap = "payroll_snapshot"
)

var privateKinds = map[string]bool{KindCase: true, KindCaseNote: true, KindCaseAccess: true, KindPayrollRun: true, KindPayrollSnap: true,
	KindBand: true, KindNom035: true}

// IsPrivate reports whether a kind lives in hl_private.
func IsPrivate(kind string) bool { return privateKinds[kind] }

// Doc is one stored document.
type Doc struct {
	Kind      string
	ID        string
	Dept      string // work objects only
	CaseID    string // private kinds only
	Data      json.RawMessage
	CreatedBy string
	CreatedAt time.Time
	UpdatedAt time.Time
}

// Store keeps the documents of an organization.
type Store interface {
	Put(ctx context.Context, org string, d Doc) error
	Get(ctx context.Context, org, kind, id string) (Doc, bool, error)
	// List returns the documents of a kind, oldest first.
	List(ctx context.Context, org, kind string) ([]Doc, error)
}

// Mem is the Store in memory (tests and the demo without Postgres).
type Mem struct {
	mu   sync.Mutex
	docs map[string]map[string]Doc // org|kind -> id
}

// NewMem builds an empty Mem.
func NewMem() *Mem { return &Mem{docs: map[string]map[string]Doc{}} }

func (m *Mem) Put(_ context.Context, org string, d Doc) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	k := org + "|" + d.Kind
	if m.docs[k] == nil {
		m.docs[k] = map[string]Doc{}
	}
	if old, ok := m.docs[k][d.ID]; ok {
		d.CreatedAt, d.CreatedBy = old.CreatedAt, old.CreatedBy
	}
	m.docs[k][d.ID] = d
	return nil
}

func (m *Mem) Get(_ context.Context, org, kind, id string) (Doc, bool, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	d, ok := m.docs[org+"|"+kind][id]
	return d, ok, nil
}

func (m *Mem) List(_ context.Context, org, kind string) ([]Doc, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	out := []Doc{}
	for _, d := range m.docs[org+"|"+kind] {
		out = append(out, d)
	}
	sort.Slice(out, func(i, j int) bool {
		if !out[i].CreatedAt.Equal(out[j].CreatedAt) {
			return out[i].CreatedAt.Before(out[j].CreatedAt)
		}
		return out[i].ID < out[j].ID
	})
	return out, nil
}

// Actor is who asks, with what the server knows about them. The API fills it; the rules below decide.
type Actor struct {
	ID         string
	Business   bool            // dirección de negocio
	Compliance bool            // cumplimiento
	Platform   bool            // administración de la plataforma (TI): NEVER reads cases or payroll
	Led        map[string]bool // departments they lead, with their whole branch
}

func (a Actor) leads(dept string) bool { return dept != "" && a.Led[dept] }
func (a Actor) manages() bool          { return a.Business || a.Compliance }

func invalid(f string, a ...any) error {
	return fmt.Errorf("%w: %s", domain.ErrInvalid, fmt.Sprintf(f, a...))
}
func forbidden(f string, a ...any) error {
	return fmt.Errorf("%w: %s", domain.ErrForbidden, fmt.Sprintf(f, a...))
}

// notFound is what a person who is not allowed gets: the same as when it does not exist.
func notFound() error { return fmt.Errorf("%w: no existe o no tienes acceso", domain.ErrNotFound) }

// Notice is a reminder to a few people.
type Notice struct {
	To    []string
	Title string
	Body  string
	URL   string
}

// Service holds the rules.
type Service struct {
	Store Store
	// Audit writes metadata only (never a title, a name, an amount or a text of a case or of payroll).
	Audit func(ctx context.Context, org, actor, action, entity, id string, d map[string]any)
	// Notify delivers a reminder (push, e-mail). Optional.
	Notify func(ctx context.Context, org string, n Notice)
	// Hold opens a legal hold on a person for a case (legalhold). Optional.
	Hold  func(ctx context.Context, org, by, person, reason string) error
	Facts FactsSource // agent facts for packs and records of processing
	Send  Sender      // e-signature hand-off (nil: the hand-off is refused with a clear message)
	Docs  DocIO       // drive access for the document to send and the signed copy
	Seal  Sealer      // secrets of the providers
	Now   func() time.Time
}

func (s *Service) now() time.Time {
	if s.Now != nil {
		return s.Now().UTC()
	}
	return time.Now().UTC()
}

func (s *Service) audit(ctx context.Context, org, actor, action, entity, id string, d map[string]any) {
	if s.Audit != nil {
		s.Audit(ctx, org, actor, action, entity, id, d)
	}
}

func newID(prefix string) string {
	b := make([]byte, 8)
	_, _ = rand.Read(b)
	return prefix + "_" + hex.EncodeToString(b)
}

func (s *Service) put(ctx context.Context, org, kind, id, dept, caseID, by string, v any) error {
	b, err := json.Marshal(v)
	if err != nil {
		return err
	}
	now := s.now()
	return s.Store.Put(ctx, org, Doc{Kind: kind, ID: id, Dept: dept, CaseID: caseID, Data: b, CreatedBy: by, CreatedAt: now, UpdatedAt: now})
}

func load[T any](ctx context.Context, s *Service, org, kind, id string) (T, bool, error) {
	var v T
	d, ok, err := s.Store.Get(ctx, org, kind, id)
	if err != nil || !ok {
		return v, false, err
	}
	if err := json.Unmarshal(d.Data, &v); err != nil {
		return v, false, err
	}
	return v, true, nil
}

func loadAll[T any](ctx context.Context, s *Service, org, kind string) ([]T, error) {
	ds, err := s.Store.List(ctx, org, kind)
	if err != nil {
		return nil, err
	}
	out := make([]T, 0, len(ds))
	for _, d := range ds {
		var v T
		if json.Unmarshal(d.Data, &v) == nil {
			out = append(out, v)
		}
	}
	return out, nil
}

// ---- settings ----

// Channel is the company's own whistleblowing / ethics channel of a country (sensitive.go).
type Channel struct {
	Country  string `json:"country"` // ISO code, "*" = every country without its own
	Name     string `json:"name"`
	URL      string `json:"url"`
	Contact  string `json:"contact"`
	Note     string `json:"note"`
	Reviewed string `json:"reviewed"` // date Legal last checked it
}

// MinWage is a floor loaded by the client with its date (nothing is hard-coded).
type MinWage struct {
	Amount  float64 `json:"amount"`
	Period  string  `json:"period"` // "monthly" | "daily"
	AsOf    string  `json:"as_of"`
	Country string  `json:"country"`
	Source  string  `json:"source"`
}

// Provider is the connection to an e-signature provider.
type Provider struct {
	Kind      string `json:"kind"` // docusign | adobe | webhook
	BaseURL   string `json:"base_url"`
	AccountID string `json:"account_id,omitempty"`
	Secret    []byte `json:"secret,omitempty"` // sealed token or signing secret
}

// Settings are the choices of the company for these areas. Only Dirección de negocio and cumplimiento change them.
type Settings struct {
	LegalContacts []string `json:"legal_contacts"` // receive the contract reminders
	PayrollOwners []string `json:"payroll_owners"` // the only people who run and read payroll reviews
	// HRConfidential: the HR people who read the compensation bands and the NOM-035 aggregates (with the payroll owners).
	// Not the leader of a department, not the administration of the platform, not the direction.
	HRConfidential     []string            `json:"hr_confidential"`
	CaseOpeners        []string            `json:"case_openers"` // may open a confidential case (besides compliance)
	DPOs               []string            `json:"dpos"`         // sign records and DPIAs
	HROffices          []string            `json:"hr_offices"`   // departments where the sensitive-narrative rule applies
	Signatories        []string            `json:"signatories"`  // who may approve the hand-off to e-signature (besides legal contacts)
	RequirePack        bool                `json:"require_pack"` // an agent that affects employment waits for its pack to be delivered
	Channels           []Channel           `json:"channels"`
	MinWages           []MinWage           `json:"min_wages"`
	SalaryJumpPct      float64             `json:"salary_jump_pct"` // change vs last period that always gets flagged (0 = 15)
	Providers          map[string]Provider `json:"providers"`
	DefaultArchivePath string              `json:"default_archive_path"`
}

// Settings reads them (empty settings when none were saved).
func (s *Service) Settings(ctx context.Context, org string) (Settings, error) {
	v, _, err := load[Settings](ctx, s, org, KindSettings, "main")
	if v.Providers == nil {
		v.Providers = map[string]Provider{}
	}
	return v, err
}

// SettingsView hides the sealed secrets.
func SettingsView(st Settings) Settings {
	out := st
	out.Providers = map[string]Provider{}
	for k, p := range st.Providers {
		p.Secret = nil
		out.Providers[k] = p
	}
	return out
}

// PutSettings stores the settings. A provider sent without a secret keeps the one it had.
func (s *Service) PutSettings(ctx context.Context, org string, a Actor, in Settings, secrets map[string]string) (Settings, error) {
	if !a.manages() {
		return Settings{}, forbidden("Estas opciones las fija la dirección de negocio o cumplimiento.")
	}
	old, err := s.Settings(ctx, org)
	if err != nil {
		return Settings{}, err
	}
	for i := range in.Channels {
		c := &in.Channels[i]
		c.Country = strings.ToUpper(strings.TrimSpace(c.Country))
		if c.Country == "" || (c.URL == "" && c.Contact == "") {
			return Settings{}, invalid("cada canal necesita el país y un enlace o un contacto")
		}
		if c.URL != "" && !strings.HasPrefix(c.URL, "https://") {
			return Settings{}, invalid("el enlace del canal debe empezar por https://")
		}
	}
	if in.Providers == nil {
		in.Providers = map[string]Provider{}
	}
	for k, p := range in.Providers {
		if k != "docusign" && k != "adobe" && k != "webhook" {
			return Settings{}, invalid("proveedor de firma desconocido")
		}
		p.Kind = k
		if !strings.HasPrefix(p.BaseURL, "https://") {
			return Settings{}, invalid("la dirección del proveedor de firma debe empezar por https://")
		}
		if sec := secrets[k]; sec != "" {
			if s.Seal == nil || !s.Seal.Enabled() {
				return Settings{}, invalid("no hay bóveda de secretos configurada: no se puede guardar la credencial del proveedor")
			}
			sealed, err := s.Seal.Seal(ctx, org, "hrlegal.provider."+k, []byte(sec))
			if err != nil {
				return Settings{}, err
			}
			p.Secret = sealed
		} else {
			p.Secret = old.Providers[k].Secret
		}
		in.Providers[k] = p
	}
	in.LegalContacts, in.PayrollOwners, in.CaseOpeners = uniq(in.LegalContacts), uniq(in.PayrollOwners), uniq(in.CaseOpeners)
	in.HRConfidential = uniq(in.HRConfidential)
	in.DPOs, in.HROffices, in.Signatories = uniq(in.DPOs), uniq(in.HROffices), uniq(in.Signatories)
	if err := s.put(ctx, org, KindSettings, "main", "", "", a.ID, in); err != nil {
		return Settings{}, err
	}
	s.audit(ctx, org, a.ID, "hrlegal.settings", "hrlegal", "main", map[string]any{"payroll_owners": len(in.PayrollOwners),
		"legal_contacts": len(in.LegalContacts), "channels": len(in.Channels), "require_pack": in.RequirePack,
		"hr_confidential": len(in.HRConfidential), "hr_confidential_before": len(old.HRConfidential)})
	return in, nil
}

// SetHRConfidential names the HR people who read the compensation bands and the NOM-035 aggregates (besides the payroll
// owners). Only the direction or compliance, and it is audited with who was added and who was removed (counts, not salaries).
func (s *Service) SetHRConfidential(ctx context.Context, org string, a Actor, people []string) (Settings, error) {
	if !a.manages() {
		return Settings{}, forbidden("Estas opciones las fija la dirección de negocio o cumplimiento.")
	}
	st, err := s.Settings(ctx, org)
	if err != nil {
		return Settings{}, err
	}
	next := uniq(people)
	if len(next) > 200 {
		return Settings{}, coded(domain.ErrInvalid, "hr_confidential_too_many")
	}
	added, removed := 0, 0
	for _, p := range next {
		if !slices.Contains(st.HRConfidential, p) {
			added++
		}
	}
	for _, p := range st.HRConfidential {
		if !slices.Contains(next, p) {
			removed++
		}
	}
	st.HRConfidential = next
	if err := s.put(ctx, org, KindSettings, "main", "", "", a.ID, st); err != nil {
		return Settings{}, err
	}
	s.audit(ctx, org, a.ID, "hrlegal.hr_confidential", "hrlegal", "main", map[string]any{"added": added, "removed": removed, "total": len(next)})
	return st, nil
}

func uniq(in []string) []string {
	out := []string{}
	for _, v := range in {
		v = strings.TrimSpace(v)
		if v != "" && !slices.Contains(out, v) {
			out = append(out, v)
		}
	}
	return out
}

// isLegal: legal contact, compliance or business.
func (s *Service) isLegal(a Actor, st Settings) bool {
	return a.Compliance || a.Business || slices.Contains(st.LegalContacts, a.ID)
}
