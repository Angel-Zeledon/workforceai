// Package opsit is the work of Operaciones / Logística and TI / Service desk
// (docs/auditoria-negocio/departamentos/operaciones-y-ti.md, changes 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 12, 13, 14, 15, 16, 17, 18, 19):
//
//	access.go    joiner / mover / leaver access requests tied to the directory, templates per position, the ledger of grants
//	itdesk.go    IT tickets (the «Ventanilla de TI») with SLA
//	capture.go   photo of a count sheet / delivery note / label -> table, confirmed by a person before anything uses it;
//	             maintenance notice draft; count reconciliation and anomalies
//	sop.go       procedures and checklists imported from Word / Excel / PDF into guided steps; document validity
//	forms.go     guided forms: S&OP, inventory count, carta porte checklist, customs file checklist (verification only)
//	changes.go   IT change windows and freeze, CAB agenda, completeness of an RFC
//	assets.go    assets and licenses from CSV
//	itsm.go      hand-off of a ticket from our chat to the company's ITSM (ServiceNow, Jira Service Management, Freshservice)
//	metrics.go   success metrics per area for «Mi departamento»
//
// Rules are decided here, never in a screen. One table holds everything (migration 1540, opsit_docs).
//
// What this package never does: it never writes to a system of the company (the ERP, the ITSM, the directory): a write is
// an agent action through the connection (mcp.act), which a person approves. It never issues or stamps a carta porte or a
// pedimento: it only verifies a file against a checklist. It never adjusts inventory: a count is reconciled and the
// differences are shown. It never decides anything of safety.
package opsit

import (
	"context"
	"crypto/rand"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"strings"
	"time"
	"unicode/utf8"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/domain"
)

// Actor is who asks, with what the server knows about them. The API fills it; the rules below decide.
type Actor struct {
	ID       string
	Name     string
	Business bool            // dirección de negocio
	Platform bool            // administración de la plataforma (TI)
	Led      map[string]bool // departments they lead, with their whole branch
	Member   map[string]bool // departments they belong to
}

func (a Actor) leads(dept string) bool  { return dept != "" && a.Led[dept] }
func (a Actor) member(dept string) bool { return dept != "" && (a.Member[dept] || a.Led[dept]) }

// sees reports whether the person may read the work of a department: its members, its leaders (and the ones above) and
// the direction. Platform administration sees only what it administers (IT), decided by the caller.
func (a Actor) sees(dept string) bool { return a.Business || a.member(dept) }

// manages reports whether the person manages the work of a department.
func (a Actor) manages(dept string) bool { return a.Business || a.leads(dept) }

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

// PersonInfo is what the platform knows of a person of the company.
type PersonInfo struct {
	ID        string
	Name      string
	Active    bool // false: left the company (or was never activated): nothing is granted to them
	Dept      string
	DeptName  string
	ManagerID string
}

// People reads the people of the company (the directory and the offices).
type People interface {
	Person(ctx context.Context, org, id string) (PersonInfo, bool)
	// ManagersOf returns the chain of managers of a person, nearest first.
	ManagersOf(ctx context.Context, org, id string) []string
	// Find looks a person up by e-mail or by name (an inventory file names its owners that way).
	Find(ctx context.Context, org, text string) (PersonInfo, bool)
	// Members lists the people of a department (to tell them of what waits for them).
	Members(ctx context.Context, org, dept string) []string
}

// OCR reads page images (the orchestrator implements it: budget, data policy and zero retention apply there).
type OCR interface {
	OCR(ctx context.Context, in application.OCRRequest) (application.OCRResponse, error)
}

// Service holds the rules.
type Service struct {
	Store Store
	// Audit writes metadata only (never the cells of a table, nor the text of a ticket).
	Audit  func(ctx context.Context, org, actor, action, entity, id string, d map[string]any)
	Notify func(ctx context.Context, org string, n Notice)
	People People
	Reader OCR
	// ITSM creates the ticket through the connection gateway after a person confirmed it (nil: the number is recorded by hand).
	ITSM ITSMSender
	Now  func() time.Time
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

func (s *Service) notify(ctx context.Context, org string, n Notice) {
	if s.Notify != nil && len(n.To) > 0 {
		s.Notify(ctx, org, n)
	}
}

func newID(prefix string) string {
	b := make([]byte, 8)
	_, _ = rand.Read(b)
	return prefix + "_" + hex.EncodeToString(b)
}

func (s *Service) put(ctx context.Context, org, kind, id, dept, ref, by string, v any) error {
	b, err := json.Marshal(v)
	if err != nil {
		return err
	}
	now := s.now()
	return s.Store.Put(ctx, org, Doc{Kind: kind, ID: id, Dept: dept, Ref: ref, Data: b, CreatedBy: by, CreatedAt: now, UpdatedAt: now})
}

func decode[T any](d Doc) (T, error) {
	var v T
	err := json.Unmarshal(d.Data, &v)
	return v, err
}

func load[T any](ctx context.Context, s *Service, org, kind, id string) (T, bool, error) {
	var zero T
	d, ok, err := s.Store.Get(ctx, org, kind, id)
	if err != nil || !ok {
		return zero, false, err
	}
	v, err := decode[T](d)
	return v, err == nil, err
}

func loadAll[T any](ctx context.Context, s *Service, org, kind string) ([]T, error) {
	docs, err := s.Store.List(ctx, org, kind)
	if err != nil {
		return nil, err
	}
	out := make([]T, 0, len(docs))
	for _, d := range docs {
		if v, err := decode[T](d); err == nil {
			out = append(out, v)
		}
	}
	return out, nil
}

func loadRef[T any](ctx context.Context, s *Service, org, kind, ref string) ([]T, error) {
	docs, err := s.Store.ByRef(ctx, org, kind, ref)
	if err != nil {
		return nil, err
	}
	out := make([]T, 0, len(docs))
	for _, d := range docs {
		if v, err := decode[T](d); err == nil {
			out = append(out, v)
		}
	}
	return out, nil
}

// clean trims a text typed by a person and bounds it.
func clean(s string, max int) string {
	s = strings.TrimSpace(strings.ReplaceAll(s, "\r", ""))
	if utf8.RuneCountInString(s) > max {
		s = string([]rune(s)[:max])
	}
	return s
}

// key is the canonical spelling of a position, a system or a department label: lower case, no accents, single spaces.
func key(s string) string {
	s = strings.ToLower(strings.TrimSpace(s))
	r := strings.NewReplacer("á", "a", "é", "e", "í", "i", "ó", "o", "ú", "u", "ü", "u", "ñ", "n")
	return strings.Join(strings.Fields(r.Replace(s)), " ")
}

func day(t time.Time) time.Time { return time.Date(t.Year(), t.Month(), t.Day(), 0, 0, 0, 0, time.UTC) }

func containsStr(l []string, s string) bool {
	for _, x := range l {
		if x == s {
			return true
		}
	}
	return false
}
