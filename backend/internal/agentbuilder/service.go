package agentbuilder

import (
	"context"
	"crypto/rand"
	"encoding/hex"
	"errors"
	"slices"
	"strings"
	"sync"
	"time"
	"unicode/utf8"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/roles"
)

// StatusCreating is the claim of the one request that is turning the draft into an agent right now (never shown).
const StatusCreating = "creating"

// Codes of the refusals (the screen phrases them; they are also the Problem codes).
const (
	CodeNameRequired     = "name_required"
	CodePurposeRequired  = "purpose_required"
	CodeInstrRequired    = "instructions_required"
	CodeTooLong          = "too_long"
	CodeTooMany          = "too_many"
	CodeToolNotAllowed   = "tool_not_allowed"
	CodeToolDestructive  = "tool_destructive"
	CodeToolNeedsLeader  = "tool_needs_leader"
	CodeLevelInvalid     = "level_invalid"
	CodeLevelAboveCeil   = "level_above_ceiling"
	CodeFolderNotAllowed = "folder_not_allowed"
	CodeAudienceInvalid  = "audience_invalid"
	CodePersonNotInDept  = "person_not_in_department"
	CodeTemplateUnknown  = "template_unknown"
	CodeUnsafeText       = "unsafe_text"
	CodeSelfApproval     = "self_approval"
	CodeNotLeader        = "not_leader"
	CodeNotYours         = "not_yours"
	CodeBadStatus        = "bad_status"
	CodePreviewLimit     = "preview_limit"
	CodeOfficeUnknown    = "office_unknown"
	CodeUnavailable      = "unavailable"
)

// Error carries a stable code next to the domain kind.
type Error struct {
	Kind     error
	Code     string
	Msg      string
	Problems []Problem
}

func (e *Error) Error() string { return e.Code + ": " + e.Msg }
func (e *Error) Unwrap() error { return e.Kind }

// CodeOf is the code of an error of this package, "" otherwise.
func CodeOf(err error) string {
	var e *Error
	if errors.As(err, &e) {
		return e.Code
	}
	return ""
}

// ProblemsOf returns the list of problems carried by a refusal.
func ProblemsOf(err error) []Problem {
	var e *Error
	if errors.As(err, &e) {
		return e.Problems
	}
	return nil
}

func invalid(code, msg string, ps ...Problem) *Error {
	return &Error{Kind: domain.ErrInvalid, Code: code, Msg: msg, Problems: ps}
}
func forbidden(code, msg string) *Error {
	return &Error{Kind: domain.ErrForbidden, Code: code, Msg: msg}
}
func conflict(code, msg string) *Error { return &Error{Kind: domain.ErrConflict, Code: code, Msg: msg} }

// Store keeps the drafts. Every call is scoped by organization.
type Store interface {
	List(ctx context.Context, org, officeID string) ([]Draft, error)
	Get(ctx context.Context, org, id string) (Draft, error)
	Put(ctx context.Context, org string, d Draft) error
	// Transition replaces the draft only while it still has status `from` (domain.ErrConflict otherwise).
	Transition(ctx context.Context, org string, d Draft, from string) error
}

// Policy is what the department allows. It is read on every check: a tool or a ceiling that changed after the draft was
// written applies to the draft at once.
type Policy interface {
	OfficeExists(ctx context.Context, org, officeID string) bool
	// Tools lists the capabilities the department allows (its connections and the company's), each with its class.
	Tools(ctx context.Context, org, officeID string) ([]Tool, error)
	// Folders lists the sources of the department the agent may read.
	Folders(ctx context.Context, org, officeID string) ([]Folder, error)
	Ceiling(ctx context.Context, org, officeID string) (Ceiling, error)
	InOffice(ctx context.Context, org, officeID, userID string) bool
}

// CreateReq is what the hiring path receives. Spec has been validated and cleaned.
type CreateReq struct {
	DraftID    string
	OfficeID   string
	Spec       Spec
	Imported   bool
	CreatedBy  string
	ApprovedBy string
}

// Creator turns a validated draft into a held agent through the normal hiring path.
type Creator interface {
	Create(ctx context.Context, org string, req CreateReq) (agentID string, err error)
}

// PreviewIn / PreviewOut: one try against practice data. A preview never calls a tool, never reads real data and never
// sends anything: it is the instructions and the practice data, nothing else.
type PreviewIn struct {
	OfficeID string
	Spec     Spec
	Prompt   string
	By       string
}

type PreviewOut struct {
	Output string `json:"output"`
	// WouldUse lists the tools of the draft the answer would have needed (named, never run).
	WouldUse []string `json:"would_use"`
	// CostMicro is what the try cost, in millionths of a dollar (0 when the runtime does not say).
	CostMicro int64 `json:"-"`
}

// Previewer answers a request as the draft would.
type Previewer interface {
	Preview(ctx context.Context, org string, in PreviewIn) (PreviewOut, error)
}

// Config wires the service.
type Config struct {
	Store     Store
	Policy    Policy
	Creator   Creator
	Previewer Previewer
	OrgID     string
	Audit     func(ctx context.Context, org, actor, action, id string, d map[string]any)
	Now       func() time.Time
}

// Service is the builder.
type Service struct {
	cfg   Config
	mu    sync.Mutex
	locks map[string]*sync.Mutex
}

func New(cfg Config) *Service { return &Service{cfg: cfg, locks: map[string]*sync.Mutex{}} }

func (s *Service) now() time.Time {
	if s.cfg.Now != nil {
		return s.cfg.Now().UTC()
	}
	return time.Now().UTC()
}

func (s *Service) org(ctx context.Context) string { return application.OrgFrom(ctx, s.cfg.OrgID) }

func (s *Service) audit(ctx context.Context, org, actor, action, id string, d map[string]any) {
	if s.cfg.Audit != nil {
		s.cfg.Audit(ctx, org, actor, action, id, d)
	}
}

func (s *Service) lock(id string) func() {
	s.mu.Lock()
	l := s.locks[id]
	if l == nil {
		l = &sync.Mutex{}
		s.locks[id] = l
	}
	s.mu.Unlock()
	l.Lock()
	return l.Unlock
}

func newID() string {
	b := make([]byte, 8)
	_, _ = rand.Read(b)
	return "agd_" + hex.EncodeToString(b)
}

var levelRank = map[string]int{"suggest": 1, "approve_each": 2, "rules": 3, "autonomous": 4}

func capLevel(c Ceiling, template string) string {
	max := c.MaxLevel
	if levelRank[max] == 0 {
		max = "approve_each"
	}
	if t := roles.AutonomyCeiling(template); levelRank[t] > 0 && levelRank[t] < levelRank[max] {
		max = t
	}
	return max
}

func runes(s string) int { return utf8.RuneCountInString(s) }

// Check validates a spec against the department as it is NOW. leader says whether the person acting leads the department.
// It returns the problems; an empty list means the spec may become an agent.
func (s *Service) Check(ctx context.Context, org, officeID string, sp Spec, leader bool) ([]Problem, error) {
	var ps []Problem
	add := func(code, field, ref string) { ps = append(ps, Problem{Code: code, Field: field, Ref: ref}) }
	if strings.TrimSpace(sp.Name) == "" {
		add(CodeNameRequired, "name", "")
	}
	if strings.TrimSpace(sp.Purpose) == "" {
		add(CodePurposeRequired, "purpose", "")
	}
	if strings.TrimSpace(sp.Instructions) == "" {
		add(CodeInstrRequired, "instructions", "")
	}
	for _, c := range []struct {
		f string
		v string
		n int
	}{{"name", sp.Name, MaxName}, {"title", sp.Title, MaxTitle}, {"purpose", sp.Purpose, MaxPurpose}, {"instructions", sp.Instructions, MaxInstructions}} {
		if runes(c.v) > c.n {
			add(CodeTooLong, c.f, "")
		}
	}
	if len(sp.Starters) > MaxStarters {
		add(CodeTooMany, "starters", "")
	}
	for _, st := range sp.Starters {
		if runes(st) > MaxStarterLen {
			add(CodeTooLong, "starters", "")
			break
		}
	}
	if len(sp.Folders) > MaxFolders {
		add(CodeTooMany, "folders", "")
	}
	if len(sp.Tools) > MaxTools {
		add(CodeTooMany, "tools", "")
	}
	tpl := strings.TrimSpace(sp.TemplateID)
	if tpl == "" {
		tpl = "assistant"
	}
	if _, ok := roles.Get(tpl); !ok {
		add(CodeTemplateUnknown, "template_id", tpl)
	}

	// Tools: only what the department allows, by the class the department's own connection says (never by what the draft says).
	if len(sp.Tools) > 0 {
		allowed, err := s.cfg.Policy.Tools(ctx, org, officeID)
		if err != nil {
			return nil, err
		}
		byKey := map[string]Tool{}
		for _, t := range allowed {
			byKey[t.Key()] = t
		}
		seen := map[string]bool{}
		for _, r := range sp.Tools {
			if seen[r.Key()] {
				continue
			}
			seen[r.Key()] = true
			t, ok := byKey[r.Key()]
			switch {
			case !ok:
				add(CodeToolNotAllowed, "tools", r.Capability)
			case t.Class == ClassDestructive:
				add(CodeToolDestructive, "tools", r.Capability)
			case t.Class != ClassRead && t.Class != ClassDraft && !leader:
				add(CodeToolNeedsLeader, "tools", r.Capability)
			}
		}
	}

	if len(sp.Folders) > 0 {
		fs, err := s.cfg.Policy.Folders(ctx, org, officeID)
		if err != nil {
			return nil, err
		}
		have := map[string]bool{}
		for _, f := range fs {
			have[f.ID] = true
		}
		for _, id := range sp.Folders {
			if !have[id] {
				add(CodeFolderNotAllowed, "folders", id)
			}
		}
	}

	if sp.Level != "" {
		if levelRank[sp.Level] == 0 {
			add(CodeLevelInvalid, "level", sp.Level)
		} else {
			c, err := s.cfg.Policy.Ceiling(ctx, org, officeID)
			if err != nil {
				return nil, err
			}
			if levelRank[sp.Level] > levelRank[capLevel(c, tpl)] {
				add(CodeLevelAboveCeil, "level", sp.Level)
			}
		}
	}

	switch sp.Audience.Mode {
	case "", "department":
		if len(sp.Audience.People) > 0 {
			add(CodeAudienceInvalid, "audience", "")
		}
	case "people":
		if len(sp.Audience.People) == 0 || len(sp.Audience.People) > MaxPeople {
			add(CodeAudienceInvalid, "audience", "")
		}
		for _, p := range sp.Audience.People {
			if !s.cfg.Policy.InOffice(ctx, org, officeID, p) {
				add(CodePersonNotInDept, "audience", p)
			}
		}
	default:
		add(CodeAudienceInvalid, "audience", "")
	}
	return ps, nil
}

func normalize(sp Spec) Spec {
	sp.Name, sp.Title, sp.Purpose = strings.TrimSpace(sp.Name), strings.TrimSpace(sp.Title), strings.TrimSpace(sp.Purpose)
	sp.Instructions = strings.TrimSpace(sp.Instructions)
	var st []string
	for _, x := range sp.Starters {
		if x = strings.TrimSpace(x); x != "" {
			st = append(st, x)
		}
	}
	sp.Starters = st
	sp.Folders = uniq(sp.Folders)
	sp.Audience.People = uniq(sp.Audience.People)
	if sp.Audience.Mode == "" {
		sp.Audience.Mode = "department"
	}
	if sp.Audience.Mode == "department" {
		sp.Audience.People = nil
	}
	sp.TemplateID = strings.TrimSpace(sp.TemplateID)
	return sp
}

func uniq(in []string) []string {
	var out []string
	for _, x := range in {
		if x = strings.TrimSpace(x); x != "" && !slices.Contains(out, x) {
			out = append(out, x)
		}
	}
	return out
}

// Import is what package agentimport hands over: the spec has no tools and no level by construction.
type Import struct {
	Format    string
	Spec      Spec
	Knowledge []KnowledgeItem
	Proposed  []ProposedConnection
	Unmapped  []Unmapped
	Findings  []Finding
}

// Create stores a new draft in a department. Any member of the department may write one; it is only a description.
// An imported draft arrives with no tools and no level whatever the original said.
func (s *Service) Create(ctx context.Context, a Actor, officeID string, sp Spec, imp *Import) (Draft, error) {
	org := s.org(ctx)
	if a.UserID == "" || strings.HasPrefix(a.UserID, "agent:") {
		return Draft{}, forbidden(CodeNotYours, "only a person writes a draft")
	}
	if !s.cfg.Policy.OfficeExists(ctx, org, officeID) {
		return Draft{}, invalid(CodeOfficeUnknown, "unknown department")
	}
	if !a.Member && !a.Leads {
		return Draft{}, forbidden(CodeNotYours, "only members of the department write a draft")
	}
	sp = normalize(sp)
	d := Draft{ID: newID(), OfficeID: officeID, Origin: OriginBuilder, Status: StatusDraft, CreatedBy: a.UserID, CreatedAt: s.now(), UpdatedAt: s.now(),
		Knowledge: []KnowledgeItem{}, Proposed: []ProposedConnection{}, Unmapped: []Unmapped{}, Findings: []Finding{}}
	if imp != nil {
		d.Origin = OriginImport + ":" + imp.Format
		sp.Tools, sp.Level = nil, "" // an import never switches a tool or a level on, whatever the file said
		d.Knowledge = capSlice(imp.Knowledge, MaxKnowledge)
		d.Proposed = capSlice(imp.Proposed, MaxProposed)
		for i := range d.Proposed {
			d.Proposed[i].Status = "needs_admin_approval"
		}
		d.Unmapped = capSlice(imp.Unmapped, 200)
		d.Findings = imp.Findings
	}
	if err := s.fit(&sp); err != nil {
		return Draft{}, err
	}
	d.Findings = mergeFindings(d.Findings, ScanSpec(&sp))
	d.Spec = sp
	if err := s.cfg.Store.Put(ctx, org, d); err != nil {
		return Draft{}, err
	}
	s.audit(ctx, org, a.UserID, "agent_builder.draft_created", d.ID, map[string]any{"office_id": officeID, "origin": d.Origin,
		"findings": len(d.Findings), "unmapped": len(d.Unmapped), "proposed_connections": len(d.Proposed)})
	return d, nil
}

// fit enforces the sizes that make the draft storable (what is a policy question is answered by Check).
func (s *Service) fit(sp *Spec) error {
	if runes(sp.Name) > MaxName || runes(sp.Title) > MaxTitle || runes(sp.Purpose) > MaxPurpose || runes(sp.Instructions) > MaxInstructions {
		return invalid(CodeTooLong, "a text is too long")
	}
	if len(sp.Starters) > MaxStarters || len(sp.Folders) > MaxFolders || len(sp.Tools) > MaxTools || len(sp.Audience.People) > MaxPeople {
		return invalid(CodeTooMany, "too many items")
	}
	for _, st := range sp.Starters {
		if runes(st) > MaxStarterLen {
			return invalid(CodeTooLong, "a starter is too long")
		}
	}
	return nil
}

func capSlice[T any](in []T, n int) []T {
	if len(in) > n {
		in = in[:n]
	}
	if in == nil {
		return []T{}
	}
	return in
}

func mergeFindings(a, b []Finding) []Finding {
	out := append([]Finding{}, a...)
	for _, f := range b {
		if !slices.Contains(out, f) {
			out = append(out, f)
		}
	}
	return out
}

func (s *Service) load(ctx context.Context, id string) (string, Draft, error) {
	org := s.org(ctx)
	d, err := s.cfg.Store.Get(ctx, org, id)
	return org, d, err
}

// Options is what the builder offers in a department to the person: only what the department allows (destructive tools never,
// write tools only to a leader).
type Options struct {
	Tools   []Tool   `json:"tools"`
	Folders []Folder `json:"folders"`
	Ceiling Ceiling  `json:"ceiling"`
}

func (s *Service) Options(ctx context.Context, a Actor, officeID string) (Options, error) {
	org := s.org(ctx)
	if !s.cfg.Policy.OfficeExists(ctx, org, officeID) {
		return Options{}, invalid(CodeOfficeUnknown, "unknown department")
	}
	if !a.Member && !a.Leads {
		return Options{}, domain.ErrNotFound
	}
	ts, err := s.cfg.Policy.Tools(ctx, org, officeID)
	if err != nil {
		return Options{}, err
	}
	out := Options{Tools: []Tool{}}
	for _, t := range ts {
		switch {
		case t.Class == ClassDestructive:
		case t.Class != ClassRead && t.Class != ClassDraft && !a.Leads:
		default:
			out.Tools = append(out.Tools, t)
		}
	}
	if out.Folders, err = s.cfg.Policy.Folders(ctx, org, officeID); err != nil {
		return Options{}, err
	}
	if out.Folders == nil {
		out.Folders = []Folder{}
	}
	if out.Ceiling, err = s.cfg.Policy.Ceiling(ctx, org, officeID); err != nil {
		return Options{}, err
	}
	return out, nil
}

// OfficeOf is the department of a draft, for the API to work out what the person may do there (it reveals nothing else;
// every other call checks that the person may see the draft).
func (s *Service) OfficeOf(ctx context.Context, id string) (string, error) {
	_, d, err := s.load(ctx, id)
	return d.OfficeID, err
}

// canSee: the author sees their draft, the leader sees every draft of the department. Other people see nothing (not found).
func canSee(a Actor, d Draft) bool { return d.CreatedBy == a.UserID || a.Leads }

// Get returns one draft the person may see.
func (s *Service) Get(ctx context.Context, a Actor, id string) (Draft, error) {
	_, d, err := s.load(ctx, id)
	if err != nil {
		return Draft{}, err
	}
	if !canSee(a, d) {
		return Draft{}, domain.ErrNotFound
	}
	return d, nil
}

// List returns the drafts of a department the person may see, newest first.
func (s *Service) List(ctx context.Context, a Actor, officeID string) ([]Draft, error) {
	all, err := s.cfg.Store.List(ctx, s.org(ctx), officeID)
	if err != nil {
		return nil, err
	}
	out := []Draft{}
	for _, d := range all {
		if canSee(a, d) {
			out = append(out, d)
		}
	}
	slices.SortFunc(out, func(x, y Draft) int { return y.CreatedAt.Compare(x.CreatedAt) })
	return out, nil
}

// Update replaces the spec of a draft while it is being written (or after the leader sent it back). Only its author.
func (s *Service) Update(ctx context.Context, a Actor, id string, sp Spec) (Draft, error) {
	defer s.lock(id)()
	org, d, err := s.load(ctx, id)
	if err != nil {
		return Draft{}, err
	}
	if d.CreatedBy != a.UserID {
		if canSee(a, d) {
			return Draft{}, forbidden(CodeNotYours, "only the author edits a draft")
		}
		return Draft{}, domain.ErrNotFound
	}
	if d.Status != StatusDraft && d.Status != StatusRejected {
		return Draft{}, conflict(CodeBadStatus, "the draft cannot be edited now")
	}
	sp = normalize(sp)
	if err := s.fit(&sp); err != nil {
		return Draft{}, err
	}
	// the findings of the original import stay; the ones of the text are recomputed
	keep := []Finding{}
	for _, f := range d.Findings {
		if f.Field == "" {
			keep = append(keep, f)
		}
	}
	d.Findings = mergeFindings(keep, ScanSpec(&sp))
	d.Spec, d.UpdatedAt, d.Status = sp, s.now(), StatusDraft
	if err := s.cfg.Store.Put(ctx, org, d); err != nil {
		return Draft{}, err
	}
	s.audit(ctx, org, a.UserID, "agent_builder.draft_updated", d.ID, map[string]any{"office_id": d.OfficeID})
	return d, nil
}

// SetKnowledge ticks a file of the checklist of an imported draft.
func (s *Service) SetKnowledge(ctx context.Context, a Actor, id string, idx int, done bool) (Draft, error) {
	defer s.lock(id)()
	org, d, err := s.load(ctx, id)
	if err != nil {
		return Draft{}, err
	}
	if !canSee(a, d) {
		return Draft{}, domain.ErrNotFound
	}
	if idx < 0 || idx >= len(d.Knowledge) {
		return Draft{}, invalid(CodeTooMany, "unknown file")
	}
	d.Knowledge[idx].Done = done
	d.UpdatedAt = s.now()
	if err := s.cfg.Store.Put(ctx, org, d); err != nil {
		return Draft{}, err
	}
	return d, nil
}

// Preview tries the draft against practice data. The author and the leader may; it costs one model call and is capped per draft.
func (s *Service) Preview(ctx context.Context, a Actor, id, prompt string) (PreviewOut, Draft, error) {
	defer s.lock(id)()
	org, d, err := s.load(ctx, id)
	if err != nil {
		return PreviewOut{}, Draft{}, err
	}
	if !canSee(a, d) {
		return PreviewOut{}, Draft{}, domain.ErrNotFound
	}
	if s.cfg.Previewer == nil {
		return PreviewOut{}, Draft{}, conflict(CodeUnavailable, "the practice panel is not available")
	}
	prompt, _ = Clean(prompt)
	prompt = strings.TrimSpace(prompt)
	if prompt == "" || runes(prompt) > MaxPreviewText {
		return PreviewOut{}, Draft{}, invalid(CodeTooLong, "the request is empty or too long")
	}
	if Blocking(d.Findings) {
		return PreviewOut{}, Draft{}, invalid(CodeUnsafeText, "the text must be rewritten before trying it", Problem{Code: CodeUnsafeText})
	}
	if d.Previews >= MaxPreviews || d.PreviewCostMicro >= MaxDraftCostMicro {
		return PreviewOut{}, Draft{}, conflict(CodePreviewLimit, "this draft has used all its practice tries")
	}
	out, err := s.cfg.Previewer.Preview(ctx, org, PreviewIn{OfficeID: d.OfficeID, Spec: d.Spec, Prompt: prompt, By: a.UserID})
	if err != nil {
		return PreviewOut{}, Draft{}, err
	}
	d.Previews++
	d.PreviewCostMicro += out.CostMicro
	if out.CostMicro > MaxPreviewCostMicro {
		d.PreviewCostMicro = max(d.PreviewCostMicro, MaxDraftCostMicro) // one try cost more than the cap: no more tries on this draft
	}
	d.UpdatedAt = s.now()
	_ = s.cfg.Store.Put(ctx, org, d)
	s.audit(ctx, org, a.UserID, "agent_builder.draft_previewed", d.ID, map[string]any{"office_id": d.OfficeID, "n": d.Previews, "cost_micro": out.CostMicro})
	return out, d, nil
}

// Propose sends the draft of an employee to the leader. The checks are the ones of an employee: no WRITE tool.
func (s *Service) Propose(ctx context.Context, a Actor, id string) (Draft, error) {
	defer s.lock(id)()
	org, d, err := s.load(ctx, id)
	if err != nil {
		return Draft{}, err
	}
	if d.CreatedBy != a.UserID {
		return Draft{}, domainOrForbidden(a, d)
	}
	if d.Status != StatusDraft && d.Status != StatusRejected {
		return Draft{}, conflict(CodeBadStatus, "the draft was already sent")
	}
	if err := s.ready(ctx, org, d, a.Leads); err != nil {
		return Draft{}, err
	}
	from := d.Status
	t := s.now()
	d.Status, d.ProposedBy, d.ProposedAt, d.UpdatedAt, d.Note = StatusProposed, a.UserID, &t, t, ""
	if err := s.cfg.Store.Transition(ctx, org, d, from); err != nil {
		return Draft{}, err
	}
	s.audit(ctx, org, a.UserID, "agent_builder.proposed", d.ID, map[string]any{"office_id": d.OfficeID, "name": d.Spec.Name})
	return d, nil
}

func domainOrForbidden(a Actor, d Draft) error {
	if canSee(a, d) {
		return forbidden(CodeNotYours, "only the author does this")
	}
	return domain.ErrNotFound
}

// ready: the draft may become an agent as of now.
func (s *Service) ready(ctx context.Context, org string, d Draft, leader bool) error {
	sp := d.Spec
	// scan again: what is stored must still be clean, whatever the store holds
	fs := mergeFindings(nil, ScanSpec(&sp))
	if Blocking(fs) || Blocking(d.Findings) {
		return invalid(CodeUnsafeText, "the text has instructions aimed at the model; rewrite it", Problem{Code: CodeUnsafeText})
	}
	ps, err := s.Check(ctx, org, d.OfficeID, sp, leader)
	if err != nil {
		return err
	}
	if len(ps) > 0 {
		return invalid(ps[0].Code, "the draft does not meet the rules of its department", ps...)
	}
	return nil
}

// Approve is the leader (never the proposer) turning an employee's proposal into an agent.
func (s *Service) Approve(ctx context.Context, a Actor, id, note string) (Draft, error) {
	defer s.lock(id)()
	org, d, err := s.load(ctx, id)
	if err != nil {
		return Draft{}, err
	}
	if !a.Leads {
		if canSee(a, d) {
			return Draft{}, forbidden(CodeNotLeader, "only the leader of the department approves")
		}
		return Draft{}, domain.ErrNotFound
	}
	if d.Status != StatusProposed {
		return Draft{}, conflict(CodeBadStatus, "there is nothing to approve")
	}
	if d.CreatedBy == a.UserID || d.ProposedBy == a.UserID {
		return Draft{}, forbidden(CodeSelfApproval, "nobody approves their own proposal")
	}
	return s.materialize(ctx, org, a, d, d.Status, note)
}

// Finish is the leader turning their OWN draft into an agent (no second person: a leader creates for their department).
func (s *Service) Finish(ctx context.Context, a Actor, id string) (Draft, error) {
	defer s.lock(id)()
	org, d, err := s.load(ctx, id)
	if err != nil {
		return Draft{}, err
	}
	if !a.Leads {
		if canSee(a, d) {
			return Draft{}, forbidden(CodeNotLeader, "only the leader of the department creates the agent")
		}
		return Draft{}, domain.ErrNotFound
	}
	if d.CreatedBy != a.UserID {
		// somebody else's draft only goes through the proposal (and its approval), never around it
		return Draft{}, forbidden(CodeNotYours, "only the author finishes a draft; others send it as a proposal")
	}
	if d.Status != StatusDraft && d.Status != StatusRejected {
		return Draft{}, conflict(CodeBadStatus, "the draft cannot be finished now")
	}
	return s.materialize(ctx, org, a, d, d.Status, "")
}

func (s *Service) materialize(ctx context.Context, org string, a Actor, d Draft, from, note string) (Draft, error) {
	if s.cfg.Creator == nil {
		return Draft{}, conflict(CodeUnavailable, "agents cannot be created now")
	}
	if err := s.ready(ctx, org, d, a.Leads); err != nil {
		return Draft{}, err
	}
	// claim: only one request turns the draft into an agent
	claim := d
	claim.Status, claim.UpdatedAt = StatusCreating, s.now()
	if err := s.cfg.Store.Transition(ctx, org, claim, from); err != nil {
		return Draft{}, err
	}
	sp := normalize(d.Spec)
	agentID, err := s.cfg.Creator.Create(ctx, org, CreateReq{DraftID: d.ID, OfficeID: d.OfficeID, Spec: sp, Imported: d.Imported(), CreatedBy: d.CreatedBy, ApprovedBy: a.UserID})
	if err != nil {
		back := d
		back.UpdatedAt = s.now()
		_ = s.cfg.Store.Transition(ctx, org, back, StatusCreating) // give the draft back
		return Draft{}, err
	}
	t := s.now()
	d.Status, d.AgentID, d.DecidedBy, d.DecidedAt, d.UpdatedAt, d.Note = StatusCreated, agentID, a.UserID, &t, t, clip(note)
	if err := s.cfg.Store.Transition(ctx, org, d, StatusCreating); err != nil {
		return Draft{}, err
	}
	s.audit(ctx, org, a.UserID, "agent_builder.agent_created", d.ID, map[string]any{"office_id": d.OfficeID, "agent_id": agentID,
		"created_by": d.CreatedBy, "origin": d.Origin, "tools": len(d.Spec.Tools), "level": d.Spec.Level, "imported": d.Imported()})
	return d, nil
}

func clip(s string) string {
	s = strings.TrimSpace(s)
	if r := []rune(s); len(r) > MaxNote {
		return string(r[:MaxNote])
	}
	return s
}

// Reject sends a proposal back with a reason.
func (s *Service) Reject(ctx context.Context, a Actor, id, note string) (Draft, error) {
	defer s.lock(id)()
	org, d, err := s.load(ctx, id)
	if err != nil {
		return Draft{}, err
	}
	if !a.Leads {
		if canSee(a, d) {
			return Draft{}, forbidden(CodeNotLeader, "only the leader of the department decides")
		}
		return Draft{}, domain.ErrNotFound
	}
	if d.Status != StatusProposed {
		return Draft{}, conflict(CodeBadStatus, "there is nothing to reject")
	}
	t := s.now()
	d.Status, d.DecidedBy, d.DecidedAt, d.UpdatedAt, d.Note = StatusRejected, a.UserID, &t, t, clip(note)
	if err := s.cfg.Store.Transition(ctx, org, d, StatusProposed); err != nil {
		return Draft{}, err
	}
	s.audit(ctx, org, a.UserID, "agent_builder.rejected", d.ID, map[string]any{"office_id": d.OfficeID})
	return d, nil
}

// Problems checks a draft now and returns what is missing, for the screen (never writes).
func (s *Service) Problems(ctx context.Context, a Actor, id string) ([]Problem, error) {
	org, d, err := s.load(ctx, id)
	if err != nil {
		return nil, err
	}
	if !canSee(a, d) {
		return nil, domain.ErrNotFound
	}
	ps, err := s.Check(ctx, org, d.OfficeID, d.Spec, a.Leads)
	if err != nil {
		return nil, err
	}
	if Blocking(d.Findings) {
		ps = append(ps, Problem{Code: CodeUnsafeText})
	}
	return ps, nil
}
