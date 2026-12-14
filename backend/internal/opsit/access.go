package opsit

import (
	"bytes"
	"context"
	"encoding/csv"
	"fmt"
	"slices"
	"sort"
	"strings"
	"time"
)

// Access flows (change 4 and 19 of the audit): joiner, mover and leaver requests tied to the company's directory, with
// the approval of who answers for the person, the execution by IT (this platform never writes to Entra or AD) and the
// evidence of each step. Templates say which accesses a position starts with.
//
// The rule that matters most: WHAT A PERSON HOLDS comes from the ledger (every access that IT marked as done, with the
// version of the template it came from), never from today's template. A template is edited all the time; if a leaver's
// list were built from the current template, an access granted under an older version would stay alive after they left.

// Kinds of access request.
const (
	AccessJoiner = "joiner"
	AccessMover  = "mover"
	AccessLeaver = "leaver"
	AccessExtra  = "extra" // one more access for somebody who is already here
)

// Statuses of an access request.
const (
	AccessPending   = "pending_approval"
	AccessApproved  = "approved"
	AccessRejected  = "rejected"
	AccessCompleted = "completed"
	AccessCancelled = "cancelled"
)

// Actions of an item.
const (
	ActionGrant  = "grant"
	ActionRevoke = "revoke"
)

// Where an item came from.
const (
	SourceTemplate = "template"
	SourceLedger   = "ledger" // what the person really holds
	SourceManual   = "manual"
	SourceAgent    = "agent" // an agent or connector that answered to the person
	SourceBase     = "base"  // the account itself, the equipment
)

// Limits.
const (
	MaxItems       = 60
	MaxTemplates   = 400
	MaxDaysCeiling = 365
)

// TemplateItem is one access of a template.
type TemplateItem struct {
	System        string   `json:"system"`
	Level         string   `json:"level"`
	Critical      bool     `json:"critical,omitempty"`       // needs a second approval from IT security
	MaxDays       int      `json:"max_days,omitempty"`       // 0 = permanent; otherwise it is retired after that many days
	ConflictsWith []string `json:"conflicts_with,omitempty"` // systems whose access in the same hands is a conflict of duties
}

// TemplateRev is an older version of a template (kept so a grant can always be traced to what the template said then).
type TemplateRev struct {
	Version int            `json:"version"`
	Items   []TemplateItem `json:"items"`
	By      string         `json:"by"`
	At      time.Time      `json:"at"`
}

// Template is the matrix «puesto -> accesos» of one position (or of a whole department as a fallback).
type Template struct {
	ID        string         `json:"id"`    // "position:<key>" or "department:<office id>"
	Scope     string         `json:"scope"` // position | department
	Key       string         `json:"key"`
	Label     string         `json:"label"`
	Items     []TemplateItem `json:"items"`
	Version   int            `json:"version"`
	History   []TemplateRev  `json:"history"`
	UpdatedBy string         `json:"updated_by"`
	UpdatedAt time.Time      `json:"updated_at"`
}

// AccessItem is one thing to give or to take away.
type AccessItem struct {
	System    string     `json:"system"`
	Level     string     `json:"level"`
	Action    string     `json:"action"`
	Source    string     `json:"source"`
	Critical  bool       `json:"critical,omitempty"`
	Expires   *time.Time `json:"expires,omitempty"`
	MaxDays   int        `json:"max_days,omitempty"`
	Reason    string     `json:"reason,omitempty"`
	Warnings  []string   `json:"warnings,omitempty"` // critical | no_expiry | broad | conflict:<system>
	Conflicts []string   `json:"conflicts,omitempty"`
	Skipped   bool       `json:"skipped,omitempty"` // IT says it does not apply (the evidence says why)
	Done      bool       `json:"done"`
	DoneBy    string     `json:"done_by,omitempty"`
	DoneAt    *time.Time `json:"done_at,omitempty"`
	Evidence  string     `json:"evidence,omitempty"`
	GrantID   string     `json:"grant_id,omitempty"`
}

// Approval is one decision on a request.
type Approval struct {
	By   string    `json:"by"`
	Role string    `json:"role"` // manager | it | security
	At   time.Time `json:"at"`
	Note string    `json:"note,omitempty"`
}

// AccessRequest is one joiner / mover / leaver / extra request.
type AccessRequest struct {
	ID              string       `json:"id"`
	Kind            string       `json:"kind"`
	SubjectID       string       `json:"subject_id"`
	SubjectName     string       `json:"subject_name"`
	Position        string       `json:"position,omitempty"`
	Dept            string       `json:"dept"` // the department the person belongs to now (where the approval is looked for)
	FromDept        string       `json:"from_dept,omitempty"`
	TemplateID      string       `json:"template_id,omitempty"`
	TemplateVersion int          `json:"template_version,omitempty"`
	NoTemplate      bool         `json:"no_template,omitempty"`
	Items           []AccessItem `json:"items"`
	Status          string       `json:"status"`
	RequestedBy     string       `json:"requested_by"`
	Approvals       []Approval   `json:"approvals"`
	ConflictNote    string       `json:"conflict_note,omitempty"` // why the approver accepts a conflict of duties
	Rejected        string       `json:"rejected_reason,omitempty"`
	Note            string       `json:"note,omitempty"`
	DueAt           *time.Time   `json:"due_at,omitempty"` // a leaver is due the same day
	CreatedAt       time.Time    `json:"created_at"`
	CompletedAt     *time.Time   `json:"completed_at,omitempty"`
}

// Grant is one entry of the ledger: an access IT put in place (and, once taken away, when).
type Grant struct {
	ID              string     `json:"id"`
	SubjectID       string     `json:"subject_id"`
	System          string     `json:"system"`
	Level           string     `json:"level"`
	Critical        bool       `json:"critical,omitempty"`
	RequestID       string     `json:"request_id"`
	TemplateID      string     `json:"template_id,omitempty"`
	TemplateVersion int        `json:"template_version,omitempty"`
	GrantedBy       string     `json:"granted_by"`
	GrantedAt       time.Time  `json:"granted_at"`
	Expires         *time.Time `json:"expires,omitempty"`
	RevokedAt       *time.Time `json:"revoked_at,omitempty"`
	RevokedBy       string     `json:"revoked_by,omitempty"`
}

func (g Grant) active() bool { return g.RevokedAt == nil }

// ---- templates ----

func templateID(scope, k string) string { return scope + ":" + k }

func cleanItems(in []TemplateItem) ([]TemplateItem, error) {
	if len(in) > MaxItems {
		return nil, invalid("Una plantilla admite hasta %d accesos.", MaxItems)
	}
	seen := map[string]bool{}
	out := make([]TemplateItem, 0, len(in))
	for _, it := range in {
		it.System, it.Level = clean(it.System, 80), clean(it.Level, 60)
		if it.System == "" {
			return nil, invalid("Cada acceso necesita el nombre del sistema.")
		}
		if it.MaxDays < 0 || it.MaxDays > MaxDaysCeiling {
			return nil, invalid("Un acceso temporal dura entre 1 y %d días.", MaxDaysCeiling)
		}
		k := key(it.System) + "|" + key(it.Level)
		if seen[k] {
			continue
		}
		seen[k] = true
		cf := []string{}
		for _, c := range it.ConflictsWith {
			if c = clean(c, 80); c != "" {
				cf = append(cf, c)
			}
		}
		it.ConflictsWith = cf
		out = append(out, it)
	}
	return out, nil
}

// SaveTemplate creates or replaces the template of a position (or of a department). Only IT administration and the
// direction write them; every save is a new version and the old one is kept.
func (s *Service) SaveTemplate(ctx context.Context, org string, a Actor, scope, k, label string, items []TemplateItem) (Template, error) {
	if !a.Platform && !a.Business {
		return Template{}, forbidden("Las plantillas de acceso las define TI o la dirección.")
	}
	if scope != "position" && scope != "department" {
		return Template{}, invalid("La plantilla es de un puesto o de un departamento.")
	}
	k = key(k)
	if k == "" {
		return Template{}, invalid("Escribe el puesto de la plantilla.")
	}
	clean2, err := cleanItems(items)
	if err != nil {
		return Template{}, err
	}
	id := templateID(scope, k)
	all, _ := loadAll[Template](ctx, s, org, KindAccessTemplate)
	if len(all) >= MaxTemplates {
		if _, ok, _ := load[Template](ctx, s, org, KindAccessTemplate, id); !ok {
			return Template{}, invalid("Se alcanzó el máximo de plantillas.")
		}
	}
	t, ok, _ := load[Template](ctx, s, org, KindAccessTemplate, id)
	now := s.now()
	if !ok {
		t = Template{ID: id, Scope: scope, Key: k}
	}
	t.Label = clean(label, 120)
	if t.Label == "" {
		t.Label = k
	}
	t.Version++
	t.Items = clean2
	t.History = append(t.History, TemplateRev{Version: t.Version, Items: clean2, By: a.ID, At: now})
	t.UpdatedBy, t.UpdatedAt = a.ID, now
	if err := s.put(ctx, org, KindAccessTemplate, id, "", scope+":"+k, a.ID, t); err != nil {
		return Template{}, err
	}
	s.audit(ctx, org, a.ID, "opsit.access_template_saved", "template", id, map[string]any{"version": t.Version, "items": len(t.Items)})
	return t, nil
}

// Templates lists them (IT administration, the direction and the leaders read them: they are the matrix of who gets what).
func (s *Service) Templates(ctx context.Context, org string, a Actor) ([]Template, error) {
	if !a.Platform && !a.Business && len(a.Led) == 0 {
		return nil, forbidden("Las plantillas de acceso las ve TI, la dirección y los responsables de departamento.")
	}
	all, err := loadAll[Template](ctx, s, org, KindAccessTemplate)
	sort.Slice(all, func(i, j int) bool { return all[i].ID < all[j].ID })
	return all, err
}

func (s *Service) findTemplate(ctx context.Context, org, position, dept string) (Template, bool) {
	if p := key(position); p != "" {
		if t, ok, _ := load[Template](ctx, s, org, KindAccessTemplate, templateID("position", p)); ok {
			return t, true
		}
	}
	if dept != "" {
		if t, ok, _ := load[Template](ctx, s, org, KindAccessTemplate, templateID("department", dept)); ok {
			return t, true
		}
	}
	return Template{}, false
}

// ---- ledger ----

// Ledger returns what a person holds today (active grants), by the ledger and nothing else.
func (s *Service) holdings(ctx context.Context, org, subject string) ([]Grant, error) {
	all, err := loadRef[Grant](ctx, s, org, KindGrant, subject)
	if err != nil {
		return nil, err
	}
	out := []Grant{}
	for _, g := range all {
		if g.active() {
			out = append(out, g)
		}
	}
	return out, nil
}

// Holdings is what a person holds, for who may see it: the direction, IT, the leader of their department.
func (s *Service) Holdings(ctx context.Context, org string, a Actor, subject string) ([]Grant, error) {
	p, ok := s.person(ctx, org, subject)
	if !ok || !(a.Platform || a.Business || a.leads(p.Dept) || a.ID == subject || s.isIT(ctx, org, a)) {
		return nil, notFound()
	}
	return s.holdings(ctx, org, subject)
}

func (s *Service) person(ctx context.Context, org, id string) (PersonInfo, bool) {
	if s.People == nil {
		return PersonInfo{}, false
	}
	return s.People.Person(ctx, org, id)
}

// ---- review of the items (minimum privilege, conflicts, expiry) ----

var broadLevels = map[string]bool{"admin": true, "administrador": true, "owner": true, "full": true, "total": true, "root": true, "superuser": true, "global admin": true}

// review marks the warnings of each item and the conflicts with what the person holds and with the rest of the request.
func review(items []AccessItem, held []Grant, conflicts map[string][]string) []AccessItem {
	holds := map[string]bool{}
	for _, g := range held {
		holds[key(g.System)] = true
	}
	granting := map[string]bool{}
	for _, it := range items {
		if it.Action == ActionGrant {
			granting[key(it.System)] = true
		}
	}
	for i := range items {
		it := &items[i]
		it.Warnings, it.Conflicts = nil, nil
		if it.Action != ActionGrant {
			continue
		}
		if it.Critical {
			it.Warnings = append(it.Warnings, "critical")
		}
		if broadLevels[key(it.Level)] {
			it.Warnings = append(it.Warnings, "broad")
		}
		if it.MaxDays == 0 && it.Expires == nil && it.Source == SourceManual {
			it.Warnings = append(it.Warnings, "no_expiry")
		}
		for _, c := range conflicts[key(it.System)] {
			if holds[key(c)] || granting[key(c)] {
				it.Conflicts = append(it.Conflicts, c)
				it.Warnings = append(it.Warnings, "conflict:"+c)
			}
		}
	}
	return items
}

func conflictMap(ts ...Template) map[string][]string {
	m := map[string][]string{}
	add := func(a, b string) {
		if !slices.Contains(m[key(a)], b) {
			m[key(a)] = append(m[key(a)], b)
		}
	}
	for _, t := range ts {
		for _, it := range t.Items {
			for _, c := range it.ConflictsWith {
				add(it.System, c)
				add(c, it.System) // a conflict goes both ways
			}
		}
	}
	return m
}

func (s *Service) allConflicts(ctx context.Context, org string) map[string][]string {
	all, _ := loadAll[Template](ctx, s, org, KindAccessTemplate)
	return conflictMap(all...)
}

func itemsOf(t Template, src string) []AccessItem {
	out := make([]AccessItem, 0, len(t.Items))
	for _, it := range t.Items {
		out = append(out, AccessItem{System: it.System, Level: it.Level, Action: ActionGrant, Source: src, Critical: it.Critical, MaxDays: it.MaxDays})
	}
	return out
}

// ---- opening requests ----

// AccessInput is a request typed by a person.
type AccessInput struct {
	Kind      string       `json:"kind"`
	SubjectID string       `json:"subject_id"`
	Position  string       `json:"position"`
	Items     []AccessItem `json:"items"`
	Note      string       `json:"note"`
}

func (s *Service) openRequests(ctx context.Context, org, subject string) []AccessRequest {
	all, _ := loadRef[AccessRequest](ctx, s, org, KindAccessReq, subject)
	out := []AccessRequest{}
	for _, r := range all {
		if r.Status == AccessPending || r.Status == AccessApproved {
			out = append(out, r)
		}
	}
	return out
}

func (s *Service) saveReq(ctx context.Context, org, by string, r AccessRequest) error {
	return s.put(ctx, org, KindAccessReq, r.ID, r.Dept, r.SubjectID, by, r)
}

// RequestAccess opens a request by hand. Whoever answers for the person (their manager, the leader of their department),
// IT and the direction may ask for anybody; a person may ask for themselves (an extra access).
func (s *Service) RequestAccess(ctx context.Context, org string, a Actor, in AccessInput) (AccessRequest, error) {
	p, ok := s.person(ctx, org, in.SubjectID)
	if !ok {
		return AccessRequest{}, invalid("No encuentro a esa persona en la empresa.")
	}
	self := a.ID == in.SubjectID
	if !(self || a.Platform || a.Business || a.leads(p.Dept) || s.isManager(ctx, org, a.ID, in.SubjectID)) {
		return AccessRequest{}, forbidden("Pide accesos para tu equipo o para ti. Para otra persona, que lo pida su responsable.")
	}
	kind := in.Kind
	if kind == "" {
		kind = AccessExtra
	}
	switch kind {
	case AccessJoiner, AccessMover:
		if !p.Active {
			return AccessRequest{}, invalid("Esa persona no está activa en la empresa: no se le dan accesos.")
		}
		return s.openFromDirectory(ctx, org, a.ID, kind, p, in.Position, "", in.Note)
	case AccessLeaver:
		if !(a.Platform || a.Business || a.leads(p.Dept) || s.isManager(ctx, org, a.ID, in.SubjectID)) {
			return AccessRequest{}, forbidden("La baja de accesos la pide TI, RR. HH. o el responsable de la persona.")
		}
		return s.OpenLeaver(ctx, org, a.ID, in.SubjectID, nil, 0)
	case AccessExtra:
	default:
		return AccessRequest{}, invalid("Tipo de solicitud desconocido.")
	}
	if !p.Active {
		return AccessRequest{}, invalid("Esa persona no está activa en la empresa: no se le dan accesos.")
	}
	items := []AccessItem{}
	for _, it := range in.Items {
		it.System, it.Level, it.Reason = clean(it.System, 80), clean(it.Level, 60), clean(it.Reason, 300)
		if it.System == "" {
			return AccessRequest{}, invalid("Cada acceso necesita el nombre del sistema.")
		}
		days := it.MaxDays
		if days < 0 || days > MaxDaysCeiling {
			return AccessRequest{}, invalid("Un acceso temporal dura entre 1 y %d días.", MaxDaysCeiling)
		}
		items = append(items, AccessItem{System: it.System, Level: it.Level, Action: ActionGrant, Source: SourceManual, MaxDays: days, Reason: it.Reason})
	}
	if len(items) == 0 || len(items) > MaxItems {
		return AccessRequest{}, invalid("Escribe al menos un acceso (hasta %d).", MaxItems)
	}
	held, _ := s.holdings(ctx, org, in.SubjectID)
	conf := s.allConflicts(ctx, org)
	for i := range items { // a critical system of any template stays critical when it is asked for by hand
		items[i].Critical = s.systemIsCritical(ctx, org, items[i].System)
	}
	req := AccessRequest{ID: newID("acc"), Kind: AccessExtra, SubjectID: p.ID, SubjectName: p.Name, Position: clean(in.Position, 120), Dept: p.Dept,
		Items: review(items, held, conf), Status: AccessPending, RequestedBy: a.ID, Approvals: []Approval{}, Note: clean(in.Note, 400), CreatedAt: s.now()}
	if err := s.saveReq(ctx, org, a.ID, req); err != nil {
		return AccessRequest{}, err
	}
	s.audit(ctx, org, a.ID, "opsit.access_requested", "access_request", req.ID, map[string]any{"kind": req.Kind, "subject": req.SubjectID, "items": len(req.Items)})
	s.tellApprovers(ctx, org, req)
	return req, nil
}

func (s *Service) systemIsCritical(ctx context.Context, org, system string) bool {
	all, _ := loadAll[Template](ctx, s, org, KindAccessTemplate)
	for _, t := range all {
		for _, it := range t.Items {
			if it.Critical && key(it.System) == key(system) {
				return true
			}
		}
	}
	return false
}

func (s *Service) isManager(ctx context.Context, org, who, subject string) bool {
	if s.People == nil || who == "" {
		return false
	}
	return slices.Contains(s.People.ManagersOf(ctx, org, subject), who)
}

func (s *Service) tellApprovers(ctx context.Context, org string, r AccessRequest) {
	if s.People == nil {
		return
	}
	to := s.People.ManagersOf(ctx, org, r.SubjectID)
	if len(to) > 1 {
		to = to[:1]
	}
	s.notify(ctx, org, Notice{To: to, Title: "Solicitud de accesos para aprobar", Body: r.SubjectName, URL: "/departamento?tab=it"})
}

// OnJoin is called by the directory when a person is added to a department (a joiner) or changes department (a mover).
// It opens the request from the template of the position (or, with no position, of the department): nothing is granted
// until somebody approves it and IT does it.
func (s *Service) OnJoin(ctx context.Context, org, actor, userID, position, fromDept string) (AccessRequest, error) {
	p, ok := s.person(ctx, org, userID)
	if !ok || !p.Active {
		return AccessRequest{}, invalid("Esa persona no está activa.")
	}
	kind := AccessJoiner
	if fromDept != "" && fromDept != p.Dept {
		kind = AccessMover
	}
	return s.openFromDirectory(ctx, org, actor, kind, p, position, fromDept, "")
}

func (s *Service) openFromDirectory(ctx context.Context, org, by, kind string, p PersonInfo, position, fromDept, note string) (AccessRequest, error) {
	for _, o := range s.openRequests(ctx, org, p.ID) {
		if o.Kind == kind && o.Dept == p.Dept {
			return o, nil // one at a time: the directory may send the same event twice
		}
	}
	tpl, hasTpl := s.findTemplate(ctx, org, position, p.Dept)
	held, _ := s.holdings(ctx, org, p.ID)
	items := []AccessItem{}
	req := AccessRequest{ID: newID("acc"), Kind: kind, SubjectID: p.ID, SubjectName: p.Name, Position: clean(position, 120), Dept: p.Dept, FromDept: fromDept,
		Status: AccessPending, RequestedBy: by, Approvals: []Approval{}, Note: clean(note, 400), CreatedAt: s.now()}
	if hasTpl {
		req.TemplateID, req.TemplateVersion = tpl.ID, tpl.Version
		for _, it := range itemsOf(tpl, SourceTemplate) {
			if !holdsItem(held, it) { // do not ask again for what the person already has
				items = append(items, it)
			}
		}
	} else {
		req.NoTemplate = true
	}
	if kind == AccessMover {
		// what came with the old role and the new template does not include is taken away: a mover never carries the old job
		for _, g := range held {
			if hasTpl && g.TemplateID == tpl.ID {
				continue
			}
			if hasTpl && templateGives(tpl, g) {
				continue
			}
			items = append(items, AccessItem{System: g.System, Level: g.Level, Action: ActionRevoke, Source: SourceLedger, Critical: g.Critical, Reason: "ya no corresponde al puesto nuevo"})
		}
	}
	req.Items = review(items, held, s.allConflicts(ctx, org))
	if err := s.saveReq(ctx, org, by, req); err != nil {
		return AccessRequest{}, err
	}
	s.audit(ctx, org, by, "opsit.access_requested", "access_request", req.ID, map[string]any{"kind": kind, "subject": p.ID, "items": len(req.Items), "template_version": req.TemplateVersion})
	s.tellApprovers(ctx, org, req)
	return req, nil
}

func holdsItem(held []Grant, it AccessItem) bool {
	for _, g := range held {
		if key(g.System) == key(it.System) && key(g.Level) == key(it.Level) {
			return true
		}
	}
	return false
}

func templateGives(t Template, g Grant) bool {
	for _, it := range t.Items {
		if key(it.System) == key(g.System) && key(it.Level) == key(g.Level) {
			return true
		}
	}
	return false
}

// OpenLeaver opens the removal of everything a person holds. It is built from THE LEDGER (what was really granted, whatever
// template it came from), plus what today's template says they should hold (in case something was put in place without
// going through here), plus the agents and credentials that answered to them and the equipment on their name. Requests to
// grant them something that were still open are cancelled. It never needs the person to be active.
func (s *Service) OpenLeaver(ctx context.Context, org, by, userID string, agents []string, credentials int) (AccessRequest, error) {
	p, _ := s.person(ctx, org, userID)
	name := p.Name
	if name == "" {
		name = userID
	}
	// 1. nothing new may reach a person who leaves: open grant requests are cancelled
	for _, o := range s.openRequests(ctx, org, userID) {
		if o.Kind == AccessLeaver {
			return o, nil
		}
		o.Status, o.Rejected = AccessCancelled, "la persona dejó la empresa"
		_ = s.saveReq(ctx, org, by, o)
	}
	held, err := s.holdings(ctx, org, userID)
	if err != nil {
		return AccessRequest{}, err
	}
	now := s.now()
	due := day(now).Add(24*time.Hour - time.Second)
	req := AccessRequest{ID: newID("acc"), Kind: AccessLeaver, SubjectID: userID, SubjectName: name, Dept: p.Dept, Status: AccessPending, RequestedBy: by,
		Approvals: []Approval{}, DueAt: &due, CreatedAt: now}
	items := []AccessItem{{System: "Cuenta del directorio y correo", Action: ActionRevoke, Source: SourceBase, Reason: "baja de la persona"}}
	for _, g := range held {
		items = append(items, AccessItem{System: g.System, Level: g.Level, Action: ActionRevoke, Source: SourceLedger, Critical: g.Critical, GrantID: g.ID})
	}
	// what today's template says (the person may hold something IT put in place outside this flow)
	if t, ok := s.findTemplate(ctx, org, "", p.Dept); ok {
		req.TemplateID, req.TemplateVersion = t.ID, t.Version
	}
	if pos := s.lastPosition(ctx, org, userID); pos != "" {
		req.Position = pos
		if t, ok := s.findTemplate(ctx, org, pos, p.Dept); ok {
			req.TemplateID, req.TemplateVersion = t.ID, t.Version
			for _, it := range t.Items {
				cand := AccessItem{System: it.System, Level: it.Level, Action: ActionRevoke, Source: SourceTemplate, Critical: it.Critical, Reason: "la plantilla de su puesto lo incluye: confirma si lo tenía"}
				if !listsItem(items, cand) {
					items = append(items, cand)
				}
			}
		}
	}
	for _, ag := range agents {
		items = append(items, AccessItem{System: "Agente " + ag, Action: ActionRevoke, Source: SourceAgent, Reason: "respondía a esta persona: asigna otro responsable"})
	}
	if credentials > 0 {
		items = append(items, AccessItem{System: fmt.Sprintf("%d token(s) de API de la persona", credentials), Action: ActionRevoke, Source: SourceAgent, Reason: "la plataforma ya los revocó: verifica y deja constancia", Done: true, DoneBy: "system", DoneAt: &now, Evidence: "revocados al dar la baja"})
	}
	for _, as := range s.assetsOf(ctx, org, userID) {
		items = append(items, AccessItem{System: "Equipo " + as.Tag + " " + as.Model, Action: ActionRevoke, Source: SourceBase, Reason: "recuperar el equipo"})
	}
	if len(items) > MaxItems*2 {
		items = items[:MaxItems*2]
	}
	req.Items = items
	if err := s.saveReq(ctx, org, by, req); err != nil {
		return AccessRequest{}, err
	}
	s.audit(ctx, org, by, "opsit.access_requested", "access_request", req.ID, map[string]any{"kind": AccessLeaver, "subject": userID, "items": len(items), "ledger": len(held)})
	s.notify(ctx, org, Notice{To: s.itPeople(ctx, org), Title: "Baja de accesos: hoy", Body: name, URL: "/departamento?tab=it"})
	return req, nil
}

func listsItem(items []AccessItem, c AccessItem) bool {
	for _, it := range items {
		if key(it.System) == key(c.System) && key(it.Level) == key(c.Level) {
			return true
		}
	}
	return false
}

// lastPosition is the position the person's last request carried (the directory does not hold job titles).
func (s *Service) lastPosition(ctx context.Context, org, userID string) string {
	all, _ := loadRef[AccessRequest](ctx, s, org, KindAccessReq, userID)
	for i := len(all) - 1; i >= 0; i-- {
		if all[i].Position != "" && all[i].Kind != AccessLeaver {
			return all[i].Position
		}
	}
	return ""
}

// ---- reading ----

// canSeeReq: IT, the direction, the leader of the department, whoever asked, and the person themselves (their own).
func (s *Service) canSeeReq(ctx context.Context, org string, a Actor, r AccessRequest) bool {
	return a.Platform || a.Business || a.leads(r.Dept) || a.ID == r.RequestedBy || a.ID == r.SubjectID || s.isManager(ctx, org, a.ID, r.SubjectID) || s.isIT(ctx, org, a)
}

// AccessRequests lists what the person may see (newest first). status "" = all.
func (s *Service) AccessRequests(ctx context.Context, org string, a Actor, status string) ([]AccessRequest, error) {
	all, err := loadAll[AccessRequest](ctx, s, org, KindAccessReq)
	if err != nil {
		return nil, err
	}
	out := []AccessRequest{}
	for i := len(all) - 1; i >= 0; i-- {
		r := all[i]
		if (status == "" || r.Status == status) && s.canSeeReq(ctx, org, a, r) {
			out = append(out, r)
		}
	}
	return out, nil
}

func (s *Service) accessReq(ctx context.Context, org string, a Actor, id string) (AccessRequest, error) {
	r, ok, err := load[AccessRequest](ctx, s, org, KindAccessReq, id)
	if err != nil {
		return r, err
	}
	if !ok || !s.canSeeReq(ctx, org, a, r) {
		return AccessRequest{}, notFound()
	}
	return r, nil
}

// ---- approval ----

func (r AccessRequest) hasCritical() bool {
	for _, it := range r.Items {
		if it.Critical && it.Action == ActionGrant && !it.Skipped {
			return true
		}
	}
	return false
}

func (r AccessRequest) conflicted() bool {
	for _, it := range r.Items {
		if len(it.Conflicts) > 0 {
			return true
		}
	}
	return false
}

func (r AccessRequest) approvedBy(role string) []string {
	var out []string
	for _, ap := range r.Approvals {
		if ap.Role == role {
			out = append(out, ap.By)
		}
	}
	return out
}

// Approve records the approval of a request. A grant needs the person who answers for the subject (their manager, the
// leader of their department, the direction); critical accesses also need a second, different person from IT security;
// a removal needs IT. Nobody approves their own access. A conflict of duties needs a written reason.
func (s *Service) Approve(ctx context.Context, org string, a Actor, id, note, conflictNote string) (AccessRequest, error) {
	r, err := s.accessReq(ctx, org, a, id)
	if err != nil {
		return r, err
	}
	if r.Status != AccessPending {
		return r, invalid("Esta solicitud ya no espera aprobación.")
	}
	if a.ID == r.SubjectID {
		return r, forbidden("Nadie aprueba sus propios accesos.")
	}
	isIT := s.isIT(ctx, org, a)
	role := ""
	switch {
	case r.Kind == AccessLeaver:
		if !isIT && !a.Business {
			return r, forbidden("La baja de accesos la aprueba TI.")
		}
		role = "it"
	default:
		p, ok := s.person(ctx, org, r.SubjectID)
		if !ok || !p.Active {
			return r, invalid("Esa persona ya no está activa en la empresa: la solicitud no puede aprobarse.")
		}
		isOwner := a.Business || a.leads(r.Dept) || s.isManager(ctx, org, a.ID, r.SubjectID)
		switch {
		case isOwner && !slices.Contains(r.approvedBy("manager"), a.ID) && len(r.approvedBy("manager")) == 0:
			role = "manager"
		case isIT && r.hasCritical() && len(r.approvedBy("manager")) > 0 && !slices.Contains(r.approvedBy("manager"), a.ID):
			role = "security"
		case isOwner && len(r.approvedBy("manager")) > 0:
			return r, invalid("Ya la aprobó el responsable.%s", map[bool]string{true: " Falta la aprobación de seguridad de TI.", false: ""}[r.hasCritical()])
		case isIT && r.hasCritical() && len(r.approvedBy("manager")) == 0:
			return r, invalid("Primero la aprueba quien responde por la persona; después TI revisa los accesos críticos.")
		default:
			return r, forbidden("La aprueba quien responde por la persona (su responsable o el líder de su departamento).")
		}
	}
	if r.conflicted() {
		cn := clean(conflictNote, 400)
		if cn == "" {
			return r, invalid("Hay un conflicto de funciones. Para aprobar, escribe por qué se acepta.")
		}
		r.ConflictNote = cn
	}
	now := s.now()
	r.Approvals = append(r.Approvals, Approval{By: a.ID, Role: role, At: now, Note: clean(note, 300)})
	complete := r.Kind == AccessLeaver || len(r.approvedBy("manager")) > 0 && (!r.hasCritical() || len(r.approvedBy("security")) > 0)
	if complete {
		r.Status = AccessApproved
	}
	if err := s.saveReq(ctx, org, a.ID, r); err != nil {
		return r, err
	}
	s.audit(ctx, org, a.ID, "opsit.access_approved", "access_request", r.ID, map[string]any{"role": role, "status": r.Status, "kind": r.Kind})
	if complete {
		s.notify(ctx, org, Notice{To: s.itPeople(ctx, org), Title: "Accesos aprobados: listos para ejecutar", Body: r.SubjectName, URL: "/departamento?tab=it"})
	}
	return r, nil
}

// Reject closes a request without granting anything.
func (s *Service) Reject(ctx context.Context, org string, a Actor, id, reason string) (AccessRequest, error) {
	r, err := s.accessReq(ctx, org, a, id)
	if err != nil {
		return r, err
	}
	if r.Status != AccessPending && r.Status != AccessApproved {
		return r, invalid("Esta solicitud ya está cerrada.")
	}
	if r.Kind == AccessLeaver {
		return r, invalid("Una baja no se rechaza: se ejecuta. Si algo no aplica, márcalo en su línea con la razón.")
	}
	if a.ID == r.SubjectID {
		return r, forbidden("Nadie decide sobre sus propios accesos.")
	}
	if !(a.Business || a.leads(r.Dept) || s.isManager(ctx, org, a.ID, r.SubjectID) || s.isIT(ctx, org, a) || a.ID == r.RequestedBy) {
		return r, forbidden("La rechaza quien responde por la persona, TI o quien la pidió.")
	}
	r.Status, r.Rejected = AccessRejected, clean(reason, 300)
	if err := s.saveReq(ctx, org, a.ID, r); err != nil {
		return r, err
	}
	s.audit(ctx, org, a.ID, "opsit.access_rejected", "access_request", r.ID, map[string]any{"kind": r.Kind})
	return r, nil
}

// ---- execution (IT) and evidence ----

// Done is IT saying one line of an approved request is in place (or does not apply), with the evidence.
func (s *Service) Done(ctx context.Context, org string, a Actor, id string, idx int, evidence string, skip bool) (AccessRequest, error) {
	r, err := s.accessReq(ctx, org, a, id)
	if err != nil {
		return r, err
	}
	if !s.isIT(ctx, org, a) {
		return r, forbidden("Los accesos los pone o los quita TI.")
	}
	if r.Status != AccessApproved {
		return r, invalid("La solicitud todavía no está aprobada.")
	}
	if idx < 0 || idx >= len(r.Items) {
		return r, invalid("Esa línea no existe.")
	}
	it := &r.Items[idx]
	if it.Done {
		return r, invalid("Esa línea ya está hecha.")
	}
	evidence = clean(evidence, 400)
	if evidence == "" {
		return r, invalid("Deja la evidencia: el número del ticket o una nota de lo que hiciste.")
	}
	if it.Action == ActionGrant && !skip {
		p, ok := s.person(ctx, org, r.SubjectID)
		if !ok || !p.Active {
			return r, invalid("Esa persona ya no está activa: no se le puede dar este acceso. Cancela la solicitud.")
		}
		// the one who executes a critical access is not the one who approved it
		if it.Critical && slices.Contains(approversOf(r), a.ID) {
			return r, forbidden("Un acceso crítico no lo pone quien lo aprobó.")
		}
	}
	now := s.now()
	it.Done, it.DoneBy, it.DoneAt, it.Evidence, it.Skipped = true, a.ID, &now, evidence, skip
	if !skip {
		if it.Action == ActionGrant {
			g := Grant{ID: newID("gr"), SubjectID: r.SubjectID, System: it.System, Level: it.Level, Critical: it.Critical, RequestID: r.ID, TemplateID: r.TemplateID,
				TemplateVersion: r.TemplateVersion, GrantedBy: a.ID, GrantedAt: now}
			if it.Source == SourceManual {
				g.TemplateID, g.TemplateVersion = "", 0
			}
			if it.MaxDays > 0 {
				e := now.AddDate(0, 0, it.MaxDays)
				g.Expires, it.Expires = &e, &e
			}
			it.GrantID = g.ID
			if err := s.put(ctx, org, KindGrant, g.ID, "", g.SubjectID, a.ID, g); err != nil {
				return r, err
			}
		} else if err := s.revokeLedger(ctx, org, a.ID, r.SubjectID, *it, now); err != nil {
			return r, err
		}
	}
	finished := true
	for _, x := range r.Items {
		finished = finished && x.Done
	}
	if finished {
		r.Status, r.CompletedAt = AccessCompleted, &now
	}
	if err := s.saveReq(ctx, org, a.ID, r); err != nil {
		return r, err
	}
	s.audit(ctx, org, a.ID, "opsit.access_done", "access_request", r.ID, map[string]any{"line": idx, "action": it.Action, "skipped": skip, "completed": finished})
	return r, nil
}

func approversOf(r AccessRequest) []string {
	out := []string{}
	for _, ap := range r.Approvals {
		out = append(out, ap.By)
	}
	return out
}

func (s *Service) revokeLedger(ctx context.Context, org, by, subject string, it AccessItem, now time.Time) error {
	held, err := s.holdings(ctx, org, subject)
	if err != nil {
		return err
	}
	for _, g := range held {
		if key(g.System) != key(it.System) || (it.Level != "" && key(g.Level) != key(it.Level) && it.GrantID != g.ID) {
			continue
		}
		g.RevokedAt, g.RevokedBy = &now, by
		if err := s.put(ctx, org, KindGrant, g.ID, "", g.SubjectID, g.GrantedBy, g); err != nil {
			return err
		}
	}
	return nil
}

// Cancel closes a request nobody will carry out.
func (s *Service) Cancel(ctx context.Context, org string, a Actor, id string) (AccessRequest, error) {
	r, err := s.accessReq(ctx, org, a, id)
	if err != nil {
		return r, err
	}
	if r.Kind == AccessLeaver {
		return r, invalid("Una baja no se cancela.")
	}
	if r.Status != AccessPending && r.Status != AccessApproved {
		return r, invalid("Esta solicitud ya está cerrada.")
	}
	if !(a.ID == r.RequestedBy || s.isIT(ctx, org, a) || a.Business) {
		return r, forbidden("La cancela quien la pidió o TI.")
	}
	r.Status = AccessCancelled
	if err := s.saveReq(ctx, org, a.ID, r); err != nil {
		return r, err
	}
	s.audit(ctx, org, a.ID, "opsit.access_cancelled", "access_request", r.ID, nil)
	return r, nil
}

// Evidence is the record an auditor asks for: who asked, who approved, who did it, when, with what proof.
func (s *Service) Evidence(ctx context.Context, org string, a Actor, id string) ([]byte, error) {
	r, err := s.accessReq(ctx, org, a, id)
	if err != nil {
		return nil, err
	}
	var buf bytes.Buffer
	w := csv.NewWriter(&buf)
	_ = w.Write([]string{"solicitud", "tipo", "persona", "estado", "creada", "vence"})
	due := ""
	if r.DueAt != nil {
		due = r.DueAt.Format(time.RFC3339)
	}
	_ = w.Write([]string{r.ID, r.Kind, r.SubjectName, r.Status, r.CreatedAt.Format(time.RFC3339), due})
	_ = w.Write([]string{})
	_ = w.Write([]string{"aprobación", "rol", "quién", "cuándo", "nota"})
	for _, ap := range r.Approvals {
		_ = w.Write([]string{"", ap.Role, ap.By, ap.At.Format(time.RFC3339), ap.Note})
	}
	_ = w.Write([]string{})
	_ = w.Write([]string{"sistema", "nivel", "acción", "origen", "hecho", "por", "cuándo", "evidencia", "no aplica"})
	for _, it := range r.Items {
		at := ""
		if it.DoneAt != nil {
			at = it.DoneAt.Format(time.RFC3339)
		}
		_ = w.Write([]string{csvSafe(it.System), csvSafe(it.Level), it.Action, it.Source, fmt.Sprint(it.Done), it.DoneBy, at, csvSafe(it.Evidence), fmt.Sprint(it.Skipped)})
	}
	w.Flush()
	s.audit(ctx, org, a.ID, "opsit.access_evidence_exported", "access_request", r.ID, nil)
	return buf.Bytes(), w.Error()
}

// csvSafe neutralises a cell that a spreadsheet would read as a formula.
func csvSafe(s string) string {
	if s != "" && strings.ContainsAny(s[:1], "=+-@\t\r") {
		return "'" + s
	}
	return s
}

// ---- who is IT ----

func (s *Service) itDept(ctx context.Context, org string) string {
	st, _ := s.DeskSettings(ctx, org)
	return st.ITDept
}

func (s *Service) isIT(ctx context.Context, org string, a Actor) bool {
	if a.Platform {
		return true
	}
	d := s.itDept(ctx, org)
	return d != "" && a.member(d)
}

// itPeople are the people of the IT department (they are told of what waits for them).
func (s *Service) itPeople(ctx context.Context, org string) []string {
	d := s.itDept(ctx, org)
	if d == "" || s.People == nil {
		return nil
	}
	return s.People.Members(ctx, org, d)
}

// ---- reports ----

// GhostAccess lists the people who are not active any more and still hold an access in the ledger: the report an IT lead
// reads every morning. It is what a stale template can never show.
type Ghost struct {
	SubjectID string  `json:"subject_id"`
	Name      string  `json:"name"`
	Grants    []Grant `json:"grants"`
}

// GhostAccess is the IT report «personas que se fueron y conservan accesos».
func (s *Service) GhostAccess(ctx context.Context, org string, a Actor) ([]Ghost, error) {
	if !s.isIT(ctx, org, a) && !a.Business {
		return nil, forbidden("Este reporte lo ve TI o la dirección.")
	}
	all, err := loadAll[Grant](ctx, s, org, KindGrant)
	if err != nil {
		return nil, err
	}
	by := map[string][]Grant{}
	for _, g := range all {
		if g.active() {
			by[g.SubjectID] = append(by[g.SubjectID], g)
		}
	}
	out := []Ghost{}
	for sub, gs := range by {
		p, ok := s.person(ctx, org, sub)
		if ok && p.Active {
			continue
		}
		name := p.Name
		if name == "" {
			name = sub
		}
		out = append(out, Ghost{SubjectID: sub, Name: name, Grants: gs})
	}
	sort.Slice(out, func(i, j int) bool { return out[i].SubjectID < out[j].SubjectID })
	return out, nil
}

// Expiring lists the temporary accesses that are over (or end within `within`), for IT to take away.
func (s *Service) Expiring(ctx context.Context, org string, a Actor, within time.Duration) ([]Grant, error) {
	if !s.isIT(ctx, org, a) && !a.Business {
		return nil, forbidden("Este reporte lo ve TI o la dirección.")
	}
	all, err := loadAll[Grant](ctx, s, org, KindGrant)
	if err != nil {
		return nil, err
	}
	lim := s.now().Add(within)
	out := []Grant{}
	for _, g := range all {
		if g.active() && g.Expires != nil && !g.Expires.After(lim) {
			out = append(out, g)
		}
	}
	return out, nil
}

// Drift lists the people whose accesses were given under an older version of their template: what changed since.
type Drift struct {
	SubjectID  string `json:"subject_id"`
	System     string `json:"system"`
	Level      string `json:"level"`
	TemplateID string `json:"template_id"`
	Had        int    `json:"had_version"`
	Now        int    `json:"now_version"`
	Removed    bool   `json:"removed"` // today's template no longer lists it: a candidate to take away
}

// StaleGrants compares the ledger with today's templates.
func (s *Service) StaleGrants(ctx context.Context, org string, a Actor) ([]Drift, error) {
	if !s.isIT(ctx, org, a) && !a.Business {
		return nil, forbidden("Este reporte lo ve TI o la dirección.")
	}
	all, _ := loadAll[Grant](ctx, s, org, KindGrant)
	tpls, _ := loadAll[Template](ctx, s, org, KindAccessTemplate)
	byID := map[string]Template{}
	for _, t := range tpls {
		byID[t.ID] = t
	}
	out := []Drift{}
	for _, g := range all {
		t, ok := byID[g.TemplateID]
		if !g.active() || g.TemplateID == "" || !ok || t.Version == g.TemplateVersion {
			continue
		}
		out = append(out, Drift{SubjectID: g.SubjectID, System: g.System, Level: g.Level, TemplateID: g.TemplateID, Had: g.TemplateVersion, Now: t.Version, Removed: !templateGives(t, g)})
	}
	return out, nil
}
