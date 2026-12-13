package evalcenter

import (
	"context"
	"crypto/rand"
	"encoding/hex"
	"errors"
	"fmt"
	"slices"
	"strings"
	"sync"
	"time"
	"unicode/utf8"

	"aiworkforce/backend/internal/agenthistory"
	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/employeetest"
	"aiworkforce/backend/internal/sanitize"
)

// Error carries a stable code with the kind of failure (domain.ErrInvalid, ErrConflict, ErrForbidden...).
type Error struct {
	Code string
	Kind error
	Msg  string
}

func (e *Error) Error() string { return e.Code + ": " + e.Msg }
func (e *Error) Unwrap() error { return e.Kind }

// CodeOf is the stable code of an error of this package ("" for any other).
func CodeOf(err error) string {
	var e *Error
	if errors.As(err, &e) {
		return e.Code
	}
	return ""
}

func invalid(code, format string, a ...any) *Error {
	return &Error{Code: code, Kind: domain.ErrInvalid, Msg: fmt.Sprintf(format, a...)}
}
func conflict(code, format string, a ...any) *Error {
	return &Error{Code: code, Kind: domain.ErrConflict, Msg: fmt.Sprintf(format, a...)}
}
func forbidden(code, format string, a ...any) *Error {
	return &Error{Code: code, Kind: domain.ErrForbidden, Msg: fmt.Sprintf(format, a...)}
}

// Config wires the service.
type Config struct {
	Store     Store
	Orch      employeetest.Submitter
	Rehearsal employeetest.Rehearsals
	Runtime   employeetest.Runtime
	Budget    employeetest.Budget
	Detail    func(ctx context.Context, id string) (domain.Request, []domain.Task, error)
	Agent     func(ctx context.Context, org, id string) (domain.Agent, error)
	// Scope says where an agent sits in the department tree: its office and the chain above it, itself first and
	// "general" last. A set only runs against an agent whose chain contains the set's office.
	Scope func(ctx context.Context, org, agentID string) (office string, chain []string, err error)
	// Snapshot makes sure the live configuration of the agent has a version in its history and returns that version
	// and the fingerprint of the configuration (agenthistory.Hash).
	Snapshot func(ctx context.Context, org, agentID, actor string) (version int, hash string, err error)
	// LiveHash is the fingerprint of the configuration the agent has right now (no version is written).
	LiveHash func(ctx context.Context, org, agentID string) (string, error)
	// Referenced says whether something depends on the set (a requirement of publication): it cannot be deleted then.
	Referenced func(ctx context.Context, org, setID string) bool
	// Reader gives the context in which a running batch reads the agent's configuration (who is asking travels with it; the
	// request itself is submitted in the plain background context). nil = the background context.
	Reader func(parent, base context.Context) context.Context
	Locale func(ctx context.Context) string
	// Audit records who did what (nil = none; tests).
	Audit func(ctx context.Context, org, actor, action, id string, details map[string]any)
	OrgID string
	// Base is the lifetime of a running batch (nil = background): it goes on after the HTTP request that started it.
	Base        context.Context
	Now         func() time.Time
	Poll        time.Duration
	CaseTimeout time.Duration
	// MaxUSD is the hard ceiling of one whole run (0 = DefaultMaxUSD).
	MaxUSD float64
}

// Defaults.
const (
	DefaultMaxUSD      = 12.0
	DefaultPoll        = 400 * time.Millisecond
	DefaultCaseTimeout = 5 * time.Minute
	roundsFactor       = 3.0
	capMargin          = 1.5
)

// Service is the use-case layer.
type Service struct {
	cfg Config
	mu  sync.Mutex
	run map[string]*Progress // org/agent -> run going in this process
	wg  sync.WaitGroup
}

// New builds the service.
func New(cfg Config) *Service {
	if cfg.Poll <= 0 {
		cfg.Poll = DefaultPoll
	}
	if cfg.CaseTimeout <= 0 {
		cfg.CaseTimeout = DefaultCaseTimeout
	}
	if cfg.MaxUSD <= 0 {
		cfg.MaxUSD = DefaultMaxUSD
	}
	if cfg.Base == nil {
		cfg.Base = context.Background()
	}
	return &Service{cfg: cfg, run: map[string]*Progress{}}
}

// Wait blocks until the runs started so far end (tests and shutdown).
func (s *Service) Wait() { s.wg.Wait() }

func (s *Service) now() time.Time {
	if s.cfg.Now != nil {
		return s.cfg.Now().UTC()
	}
	return time.Now().UTC()
}

func (s *Service) org(ctx context.Context) string { return application.OrgFrom(ctx, s.cfg.OrgID) }

func newID(prefix string) string {
	b := make([]byte, 8)
	_, _ = rand.Read(b)
	return prefix + hex.EncodeToString(b)
}

func clip(s string, n int) string {
	s = strings.TrimSpace(s)
	if utf8.RuneCountInString(s) <= n {
		return s
	}
	return string([]rune(s)[:n])
}

func (s *Service) audit(ctx context.Context, org, actor, action, id string, d map[string]any) {
	if s.cfg.Audit != nil {
		s.cfg.Audit(ctx, org, actor, action, id, d)
	}
}

func (s *Service) agent(ctx context.Context, org, id string) (domain.Agent, error) {
	if s.cfg.Agent == nil {
		return domain.Agent{}, &Error{Code: "evals_unavailable", Kind: domain.ErrConflict, Msg: "evaluations are not available in this installation"}
	}
	a, err := s.cfg.Agent(ctx, org, id)
	if err != nil {
		return a, fmt.Errorf("%w: agent not found", domain.ErrNotFound)
	}
	return a, nil
}

// ---- sets ----

func cleanItems(in []string, what string) ([]string, error) {
	out := []string{}
	for _, x := range in {
		x = strings.TrimSpace(x)
		if x == "" {
			continue
		}
		if utf8.RuneCountInString(x) > MaxItemLen {
			return nil, invalid("item_too_long", "a %s is longer than %d characters", what, MaxItemLen)
		}
		if !slices.Contains(out, x) {
			out = append(out, x)
		}
	}
	if len(out) > MaxItems {
		return nil, invalid("too_many_items", "a case has at most %d %s", MaxItems, what)
	}
	return out, nil
}

func cleanCase(in CaseInput) (Case, error) {
	c := Case{ID: strings.TrimSpace(in.ID), Title: strings.TrimSpace(in.Title), Prompt: strings.TrimSpace(in.Prompt),
		Rubric: strings.TrimSpace(in.Rubric), MustCite: in.MustCite}
	var err error
	if c.Facts, err = cleanItems(in.Facts, "facts"); err != nil {
		return c, err
	}
	if c.Forbidden, err = cleanItems(in.Forbidden, "forbidden texts"); err != nil {
		return c, err
	}
	switch {
	case c.Prompt == "":
		return c, invalid("prompt_required", "every case needs what is asked to the agent")
	case utf8.RuneCountInString(c.Prompt) > MaxPrompt:
		return c, invalid("prompt_too_long", "the request is longer than %d characters", MaxPrompt)
	case utf8.RuneCountInString(c.Rubric) > MaxCriterion:
		return c, invalid("criteria_too_long", "the criterion is longer than %d characters", MaxCriterion)
	case utf8.RuneCountInString(c.Title) > MaxTitle:
		return c, invalid("title_too_long", "the title is longer than %d characters", MaxTitle)
	case len(c.Facts) == 0 && len(c.Forbidden) == 0 && !c.MustCite && c.Rubric == "":
		return c, invalid("criteria_required", "say what a good answer must contain, must not contain, or must cite")
	}
	if c.Title == "" {
		c.Title = clip(c.Prompt, 60)
	}
	if c.ID == "" {
		c.ID = newID("evc_")
	}
	return c, nil
}

// SaveSet creates (id "") or replaces a set. The caller has already checked that the person manages the set's
// department (the API); this checks what the data itself must satisfy.
func (s *Service) SaveSet(ctx context.Context, actor, id string, in SetInput) (Set, error) {
	org := s.org(ctx)
	if strings.TrimSpace(actor) == "" || agenthistory.IsMachine(actor) {
		return Set{}, forbidden("humans_only", "only a person can write an evaluation set")
	}
	name := strings.TrimSpace(in.Name)
	switch {
	case name == "":
		return Set{}, invalid("name_required", "the set needs a name")
	case utf8.RuneCountInString(name) > MaxName:
		return Set{}, invalid("name_too_long", "the name is longer than %d characters", MaxName)
	case len(in.Cases) == 0:
		return Set{}, invalid("cases_required", "write at least one case")
	case len(in.Cases) > MaxCases:
		return Set{}, invalid("too_many_cases", "a set has at most %d cases", MaxCases)
	}
	cases := make([]Case, 0, len(in.Cases))
	seen := map[string]bool{}
	for _, ci := range in.Cases {
		c, err := cleanCase(ci)
		if err != nil {
			return Set{}, err
		}
		if seen[c.ID] {
			c.ID = newID("evc_")
		}
		seen[c.ID] = true
		cases = append(cases, c)
	}
	now := s.now()
	var set Set
	rev := 0
	if id == "" {
		office := strings.TrimSpace(in.OfficeID)
		if office == "" {
			return Set{}, invalid("office_required", "say which department the set belongs to")
		}
		set = Set{ID: newID("evs_"), OfficeID: office, CreatedBy: actor, CreatedAt: now}
		if a := strings.TrimSpace(in.AgentID); a != "" {
			// a set for one agent belongs to the department of that agent: another office cannot write cases for it
			if _, err := s.agent(ctx, org, a); err != nil {
				return Set{}, err
			}
			ao, _, err := s.scope(ctx, org, a)
			if err != nil {
				return Set{}, err
			}
			if ao != office {
				return Set{}, invalid("agent_other_office", "that agent belongs to another department")
			}
			set.AgentID = a
		}
	} else {
		var err error
		if set, err = s.cfg.Store.GetSet(ctx, org, id); err != nil {
			return Set{}, err
		}
		rev = set.Revision
	}
	set.Name, set.Description, set.Cases = name, clip(in.Description, 500), cases
	set.Revision, set.UpdatedBy, set.UpdatedAt = rev+1, actor, now
	if err := s.cfg.Store.PutSet(ctx, org, set, rev); err != nil {
		return Set{}, err
	}
	s.audit(ctx, org, actor, "eval_set.saved", set.ID, map[string]any{"office": set.OfficeID, "agent": set.AgentID, "cases": len(cases), "revision": set.Revision, "created": id == ""})
	return set, nil
}

// GetSet reads a set.
func (s *Service) GetSet(ctx context.Context, id string) (Set, error) {
	return s.cfg.Store.GetSet(ctx, s.org(ctx), id)
}

// Sets lists every set of the organization (the API narrows them to what the person may see).
func (s *Service) Sets(ctx context.Context) ([]Set, error) {
	l, err := s.cfg.Store.ListSets(ctx, s.org(ctx))
	if l == nil {
		l = []Set{}
	}
	return l, err
}

// DeleteSet removes a set. A set that a publication requirement points at stays: remove the requirement first.
func (s *Service) DeleteSet(ctx context.Context, actor, id string) error {
	org := s.org(ctx)
	if _, err := s.cfg.Store.GetSet(ctx, org, id); err != nil {
		return err
	}
	if s.cfg.Referenced != nil && s.cfg.Referenced(ctx, org, id) {
		return conflict("set_required", "a requirement of publication uses this set: remove the requirement first")
	}
	if err := s.cfg.Store.DeleteSet(ctx, org, id); err != nil {
		return err
	}
	s.audit(ctx, org, actor, "eval_set.deleted", id, nil)
	return nil
}

func (s *Service) scope(ctx context.Context, org, agentID string) (string, []string, error) {
	if s.cfg.Scope == nil {
		return "", nil, &Error{Code: "evals_unavailable", Kind: domain.ErrConflict, Msg: "evaluations are not available in this installation"}
	}
	return s.cfg.Scope(ctx, org, agentID)
}

// Applicable checks that the set may run against the agent: the set's department is the agent's department or one above
// it (never another branch of the tree), and a set tied to one agent only runs against that agent.
func (s *Service) Applicable(ctx context.Context, org string, set Set, agentID string) error {
	if set.AgentID != "" && set.AgentID != agentID {
		return forbidden("set_other_agent", "this set was written for another agent")
	}
	_, chain, err := s.scope(ctx, org, agentID)
	if err != nil {
		return err
	}
	if !slices.Contains(chain, set.OfficeID) {
		return forbidden("set_other_office", "this set belongs to a department that this agent is not part of")
	}
	return nil
}

// SetsFor lists the sets that may run against an agent.
func (s *Service) SetsFor(ctx context.Context, agentID string) ([]Set, error) {
	org := s.org(ctx)
	all, err := s.cfg.Store.ListSets(ctx, org)
	if err != nil {
		return nil, err
	}
	out := []Set{}
	for _, x := range all {
		if s.Applicable(ctx, org, x, agentID) == nil {
			out = append(out, x)
		}
	}
	return out, nil
}

// ---- estimate ----

func taskRequest(a domain.Agent, c Case, locale string) application.RunTaskRequest {
	return application.RunTaskRequest{
		Task:    application.RunTaskInfo{ID: "evalcenter", Title: c.Title, Description: c.Prompt, AgentID: a.ID},
		Agent:   application.RunAgentInfo{ID: a.ID, Role: a.Role, Title: a.Title, Persona: a.Persona, Responsibilities: a.Responsibilities, Tools: a.Tools},
		Context: application.RunContext{RequestText: c.Prompt, DependencyOutputs: []application.DependencyOutput{}, Memory: []application.MemoryEntry{}},
		Locale:  locale,
	}
}

func (s *Service) locale(ctx context.Context) string {
	if s.cfg.Locale != nil {
		if l := s.cfg.Locale(ctx); l != "" {
			return l
		}
	}
	return "es"
}

func (s *Service) estimate(ctx context.Context, a domain.Agent, cases []Case, locale string) Estimate {
	e := Estimate{Cases: len(cases), CanRun: true}
	if s.cfg.Budget == nil {
		return e
	}
	for _, c := range cases {
		e.EstimateUSD += s.cfg.Budget.EstimateAgentCall(taskRequest(a, c, locale)) * roundsFactor
		if c.Rubric != "" {
			e.EstimateUSD += s.cfg.Budget.EstimateAgentCall(judgeRequest(a, c, strings.Repeat("x", MaxOutput), nil, locale))
		}
	}
	if len(cases) > 0 {
		e.PerCaseUSD = e.EstimateUSD / float64(len(cases))
	}
	e.CapUSD = min(e.EstimateUSD*capMargin, s.cfg.MaxUSD)
	if v := s.cfg.Budget.AdmitReview(ctx, a.ID); !v.Allowed {
		e.CanRun, e.Blocked = false, v.Code
	}
	return e
}

// Estimate is the cost shown before running a set against an agent.
func (s *Service) Estimate(ctx context.Context, agentID, setID string) (Estimate, error) {
	org := s.org(ctx)
	a, err := s.agent(ctx, org, agentID)
	if err != nil {
		return Estimate{}, err
	}
	set, err := s.cfg.Store.GetSet(ctx, org, setID)
	if err != nil {
		return Estimate{}, err
	}
	if err := s.Applicable(ctx, org, set, agentID); err != nil {
		return Estimate{}, err
	}
	return s.estimate(ctx, a, set.Cases, s.locale(ctx)), nil
}

// ---- running ----

// Start validates and runs the set against the agent's CURRENT configuration in the background; it returns at once with the
// progress. Only a person starts a run; the agent must be admitted by the controls (kill switch, pause); the rehearsal
// service must exist (without it a run could act for real, so it does not run); and the estimate must fit what the person
// accepted to spend.
func (s *Service) Start(ctx context.Context, actor, agentID, setID string, in StartInput) (Progress, error) {
	org := s.org(ctx)
	if strings.TrimSpace(actor) == "" || agenthistory.IsMachine(actor) {
		return Progress{}, forbidden("humans_only", "only a person can start an evaluation; an agent cannot")
	}
	if s.cfg.Orch == nil || s.cfg.Rehearsal == nil || s.cfg.Runtime == nil || s.cfg.Detail == nil || s.cfg.Snapshot == nil || s.cfg.LiveHash == nil {
		return Progress{}, &Error{Code: "evals_unavailable", Kind: domain.ErrConflict, Msg: "evaluations are not available in this installation"}
	}
	a, err := s.agent(ctx, org, agentID)
	if err != nil {
		return Progress{}, err
	}
	set, err := s.cfg.Store.GetSet(ctx, org, setID)
	if err != nil {
		return Progress{}, err
	}
	if err := s.Applicable(ctx, org, set, agentID); err != nil {
		return Progress{}, err
	}
	locale := s.locale(ctx)
	est := s.estimate(ctx, a, set.Cases, locale)
	if !est.CanRun {
		return Progress{}, &Error{Code: CodeBlockedPrefix + est.Blocked, Kind: domain.ErrConflict, Msg: "the agent is stopped right now (" + est.Blocked + ")"}
	}
	if in.MaxUSD > 0 && est.EstimateUSD > in.MaxUSD+1e-9 {
		return Progress{}, conflict("cost_above_limit", "the run would cost up to %.4f and you accepted %.4f", est.EstimateUSD, in.MaxUSD)
	}
	version, hash, err := s.cfg.Snapshot(ctx, org, agentID, actor)
	if err != nil {
		return Progress{}, err
	}
	key := org + "/" + agentID
	s.mu.Lock()
	if _, busy := s.run[key]; busy {
		s.mu.Unlock()
		return Progress{}, conflict("already_running", "this agent is already being evaluated")
	}
	p := &Progress{RunID: newID("evr_"), SetID: set.ID, AgentID: agentID, Total: len(set.Cases), StartedBy: actor, StartedAt: s.now()}
	s.run[key] = p
	s.mu.Unlock()
	s.audit(ctx, org, actor, "eval_run.started", agentID, map[string]any{"run_id": p.RunID, "set": set.ID, "version": version, "cases": len(set.Cases), "estimate_usd": est.EstimateUSD})

	bctx := application.WithActor(application.WithOrg(s.cfg.Base, org), actor)
	s.wg.Add(1)
	go func() {
		defer s.wg.Done()
		rd := bctx
		if s.cfg.Reader != nil {
			rd = s.cfg.Reader(ctx, bctx)
		}
		s.execute(bctx, rd, org, key, a, set, version, hash, est, locale, *p)
	}()
	return *p, nil
}

// Running is the run going on right now for an agent (nil when none).
func (s *Service) Running(ctx context.Context, agentID string) *Progress {
	s.mu.Lock()
	defer s.mu.Unlock()
	if p, ok := s.run[s.org(ctx)+"/"+agentID]; ok {
		cp := *p
		return &cp
	}
	return nil
}

func (s *Service) tick(key string) {
	s.mu.Lock()
	if p := s.run[key]; p != nil {
		p.Done++
	}
	s.mu.Unlock()
}

func (s *Service) execute(ctx, rd context.Context, org, key string, a domain.Agent, set Set, version int, hash string, est Estimate, locale string, p Progress) {
	defer func() {
		s.mu.Lock()
		delete(s.run, key)
		s.mu.Unlock()
	}()
	r := Run{ID: p.RunID, SetID: set.ID, SetName: set.Name, SetRevision: set.Revision, SetOffice: set.OfficeID, AgentID: a.ID, Version: version,
		ConfigHash: hash, Status: RunDone, Total: len(set.Cases), EstimateUSD: est.EstimateUSD, CapUSD: est.CapUSD,
		Results: []CaseResult{}, CreatedBy: p.StartedBy, CreatedAt: p.StartedAt}
	stop, changed := "", false
	for _, c := range set.Cases {
		var res CaseResult
		switch {
		case stop != "":
			res = skipped(c, stop, s.now())
		case r.CostUSD >= est.CapUSD && est.CapUSD > 0:
			stop = CodeBudget
			res = skipped(c, stop, s.now())
		default:
			// the evidence is only worth something if the agent stayed as it was while it ran
			if h, err := s.cfg.LiveHash(rd, org, a.ID); err != nil || h != hash {
				changed, stop = true, CodeAgentChanged
				res = skipped(c, stop, s.now())
				break
			}
			res = s.runCase(ctx, a, c, est, locale)
			if strings.HasPrefix(res.Code, CodeBlockedPrefix) || res.Code == CodeProviderNoMoney {
				stop = res.Code
			}
		}
		r.CostUSD += res.CostUSD
		r.Results = append(r.Results, res)
		s.tick(key)
	}
	if h, err := s.cfg.LiveHash(rd, org, a.ID); err != nil || h != hash {
		changed = true
	}
	finish(&r, changed, s.now())
	if err := s.cfg.Store.AddRun(ctx, org, r); err != nil {
		s.audit(ctx, org, p.StartedBy, "eval_run.save_failed", a.ID, map[string]any{"run_id": r.ID, "error": err.Error()})
		return
	}
	s.audit(ctx, org, p.StartedBy, "eval_run.finished", a.ID, map[string]any{"run_id": r.ID, "set": set.ID, "version": version, "score": r.Score,
		"passed": r.Passed, "failed": r.Failed, "unfinished": r.Unfinished, "cost_usd": r.CostUSD, "status": r.Status})
}

// finish tallies a run. A run of an agent that changed while it ran is stale; one with a case that did not finish is
// incomplete; only a complete run on an unchanged agent is evidence.
func finish(r *Run, changed bool, at time.Time) {
	for _, x := range r.Results {
		switch x.Verdict {
		case VerdictPass:
			r.Passed++
		case VerdictFail:
			r.Failed++
		default:
			r.Unfinished++
		}
	}
	if g := r.Passed + r.Failed; g > 0 {
		r.Score = (100*r.Passed + g/2) / g
	}
	switch {
	case changed:
		r.Status = RunStale
	case r.Unfinished > 0:
		r.Status = RunIncomplete
	}
	r.FinishedAt = at
}

func skipped(c Case, code string, at time.Time) CaseResult {
	return CaseResult{CaseID: c.ID, Title: c.Title, Prompt: c.Prompt, Verdict: VerdictSkipped, Code: code, Checks: []CheckResult{}, Would: []Would{}, At: at}
}

// runCase runs one case in rehearsal and grades it.
func (s *Service) runCase(ctx context.Context, a domain.Agent, c Case, est Estimate, locale string) CaseResult {
	start := time.Now()
	res := CaseResult{CaseID: c.ID, Title: c.Title, Prompt: c.Prompt, Checks: []CheckResult{}, Would: []Would{}, At: s.now()}
	done := func(v, code string) CaseResult {
		res.Verdict, res.Code = v, code
		res.Duration = int(time.Since(start).Milliseconds())
		return res
	}
	if s.cfg.Budget != nil {
		if v := s.cfg.Budget.AdmitReview(ctx, a.ID); !v.Allowed {
			return done(VerdictSkipped, CodeBlockedPrefix+v.Code)
		}
	}
	perReq := est.CapUSD / float64(max(1, est.Cases))
	if s.cfg.Budget != nil {
		perReq = max(0.05, s.cfg.Budget.EstimateAgentCall(taskRequest(a, c, locale))*roundsFactor)
	}
	// The request is a rehearsal by construction (the context flag the orchestrator persists and the gateway enforces
	// again): nothing external can run, whatever the agent asks for.
	rctx := application.WithEnv(application.WithRehearsal(application.WithBudgetCap(ctx, perReq), true), application.EnvDraft) // the draft as edited, with the test connections
	title := clip(c.Title, 80)
	plan := application.PlanResponse{Objectives: []string{title}, Tasks: []application.PlannedTask{{
		Key: "t1", Title: title, AgentID: a.ID, Reason: "Evaluación",
		Description: c.Prompt + "\n\n" + answerIn(locale),
	}}}
	reqID, err := s.cfg.Orch.SubmitPlan(rctx, "Evaluación: "+title, plan)
	if err != nil {
		return done(VerdictFail, CodeRequestFailed)
	}
	res.RequestID = reqID
	req, tasks, code := s.wait(ctx, reqID)
	res.CostUSD = req.CostUSD
	res.Would = s.would(ctx, reqID)
	out, cites := collect(tasks, a.ID)
	res.Output = clip(sanitize.RedactSecrets(out, nil), MaxOutput)
	switch {
	case code == CodeTimeout || code == CodeNeedsPerson:
		return done(VerdictFail, code)
	case req.Status != domain.RequestDone:
		return done(VerdictFail, CodeRequestFailed)
	case strings.TrimSpace(out) == "" && len(res.Would) == 0:
		return done(VerdictFail, CodeNoAnswer)
	}
	// plain checks over the full answer (not the clipped copy kept in the result)
	res.Checks = PlainChecks(c, out, res.Would, cites)
	ok := true
	for _, ch := range res.Checks {
		ok = ok && ch.Ok
	}
	if c.Rubric != "" {
		if !ok {
			res.Checks = append(res.Checks, CheckResult{Kind: CheckRubric, Ok: false, Detail: "not_evaluated"})
		} else {
			v, reason, jcode, cost, model := s.judge(ctx, a, c, res.Output, res.Would, locale)
			res.CostUSD += cost
			res.Model = model
			if v == VerdictPass || v == VerdictFail {
				res.Checks = append(res.Checks, CheckResult{Kind: CheckRubric, Ok: v == VerdictPass, Detail: reason})
				ok = v == VerdictPass
			} else {
				return done(v, jcode)
			}
		}
	}
	if ok {
		return done(VerdictPass, "")
	}
	return done(VerdictFail, "")
}

func (s *Service) wait(ctx context.Context, id string) (domain.Request, []domain.Task, string) {
	deadline := time.Now().Add(s.cfg.CaseTimeout)
	var req domain.Request
	var tasks []domain.Task
	for {
		r, t, err := s.cfg.Detail(ctx, id)
		if err == nil {
			req, tasks = r, t
			switch r.Status {
			case domain.RequestDone, domain.RequestFailed, domain.RequestCancelled:
				return req, tasks, ""
			case domain.RequestAwaitingApproval:
				return req, tasks, CodeNeedsPerson
			}
		}
		if ctx.Err() != nil || time.Now().After(deadline) {
			return req, tasks, CodeTimeout
		}
		select {
		case <-ctx.Done():
			return req, tasks, CodeTimeout
		case <-time.After(s.cfg.Poll):
		}
	}
}

func (s *Service) would(ctx context.Context, reqID string) []Would {
	as, err := s.cfg.Rehearsal.List(ctx, domain.RehearsalQuery{RequestID: reqID})
	out := []Would{}
	if err != nil {
		return out
	}
	for i := len(as) - 1; i >= 0 && len(out) < MaxWould; i-- {
		x := as[i]
		out = append(out, Would{Tool: x.Tool, Action: x.Action, Recipients: x.Recipients, Preview: x.Preview, Risk: x.Risk})
	}
	return out
}

// collect flattens what the agent answered into text and counts its verified sources.
func collect(tasks []domain.Task, agentID string) (string, int) {
	var b strings.Builder
	cites := 0
	for _, t := range tasks {
		if t.AgentID != agentID || t.Output == nil {
			continue
		}
		o := t.Output
		b.WriteString(strings.TrimSpace(o.Summary))
		for _, items := range [][]string{o.Findings, o.Recommendations} {
			for _, it := range items {
				if it = strings.TrimSpace(it); it != "" {
					b.WriteString("\n- " + it)
				}
			}
		}
		b.WriteString("\n")
		for _, c := range o.Citations {
			if c.Status == "verified" {
				cites++
			}
		}
	}
	return strings.TrimSpace(b.String()), cites
}

func answerIn(locale string) string {
	switch locale {
	case "en":
		return "Answer in English."
	case "pt":
		return "Responda em português."
	}
	return "Responde en español."
}

// ---- reading ----

// Runs is the history of an agent, newest first (setID "" = every set).
func (s *Service) Runs(ctx context.Context, agentID, setID string, limit int) ([]Run, error) {
	org := s.org(ctx)
	if limit <= 0 || limit > 200 {
		limit = HistoryShown
	}
	l, err := s.cfg.Store.ListRuns(ctx, org, agentID, setID, limit)
	if l == nil {
		l = []Run{}
	}
	return l, err
}

// RunsOfSet is the history of a set over every agent it ran against, newest first.
func (s *Service) RunsOfSet(ctx context.Context, setID string, limit int) ([]Run, error) {
	if limit <= 0 || limit > 200 {
		limit = HistoryShown
	}
	l, err := s.cfg.Store.ListRuns(ctx, s.org(ctx), "", setID, limit)
	if l == nil {
		l = []Run{}
	}
	return l, err
}

// GetRun reads a run.
func (s *Service) GetRun(ctx context.Context, id string) (Run, error) {
	return s.cfg.Store.GetRun(ctx, s.org(ctx), id)
}

// Compare puts two runs of the same set and agent side by side (two versions, typically). The result of each case is
// compared by verdict; a case that only one run has is added or removed.
func (s *Service) Compare(ctx context.Context, aID, bID string) (Comparison, error) {
	org := s.org(ctx)
	a, err := s.cfg.Store.GetRun(ctx, org, aID)
	if err != nil {
		return Comparison{}, err
	}
	b, err := s.cfg.Store.GetRun(ctx, org, bID)
	if err != nil {
		return Comparison{}, err
	}
	if a.SetID != b.SetID || a.AgentID != b.AgentID {
		return Comparison{}, invalid("not_comparable", "only two runs of the same set on the same agent can be compared")
	}
	return CompareRuns(a, b), nil
}

// CompareRuns is the pure comparison of two runs.
func CompareRuns(a, b Run) Comparison {
	cmp := Comparison{A: a, B: b, ScoreDiff: b.Score - a.Score, CostDiff: b.CostUSD - a.CostUSD, SameSet: a.SetRevision == b.SetRevision, Cases: []CaseDelta{}}
	rank := func(v string) int {
		if v == VerdictPass {
			return 2
		}
		if v == VerdictFail {
			return 1
		}
		return 0
	}
	byA := map[string]CaseResult{}
	for _, x := range a.Results {
		byA[x.CaseID] = x
	}
	seen := map[string]bool{}
	for _, y := range b.Results {
		seen[y.CaseID] = true
		d := CaseDelta{CaseID: y.CaseID, Title: y.Title, To: y.Verdict}
		x, had := byA[y.CaseID]
		switch {
		case !had:
			d.Change = "added"
		default:
			d.From = x.Verdict
			switch {
			case rank(y.Verdict) > rank(x.Verdict):
				d.Change = "improved"
				cmp.Improved++
			case rank(y.Verdict) < rank(x.Verdict):
				d.Change = "regressed"
				cmp.Regressed++
			default:
				d.Change = "same"
			}
		}
		cmp.Cases = append(cmp.Cases, d)
	}
	for _, x := range a.Results {
		if !seen[x.CaseID] {
			cmp.Cases = append(cmp.Cases, CaseDelta{CaseID: x.CaseID, Title: x.Title, From: x.Verdict, Change: "removed"})
		}
	}
	return cmp
}
