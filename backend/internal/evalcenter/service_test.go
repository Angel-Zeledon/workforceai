package evalcenter

import (
	"context"
	"errors"
	"strings"
	"sync"
	"testing"
	"time"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/domain"
)

type fakeOrch struct {
	mu        sync.Mutex
	rehearsal []bool
	reqs      map[string]domain.Request
	tasks     map[string][]domain.Task
	answer    func(prompt string) (string, []domain.Citation)
	n         int
}

func newOrch(answer func(string) (string, []domain.Citation)) *fakeOrch {
	return &fakeOrch{reqs: map[string]domain.Request{}, tasks: map[string][]domain.Task{}, answer: answer}
}

func (f *fakeOrch) SubmitPlan(ctx context.Context, text string, plan application.PlanResponse) (string, error) {
	f.mu.Lock()
	defer f.mu.Unlock()
	f.n++
	id := "req" + string(rune('a'+f.n))
	f.rehearsal = append(f.rehearsal, application.RehearsalFrom(ctx))
	out, cites := f.answer(plan.Tasks[0].Description)
	f.reqs[id] = domain.Request{ID: id, Text: text, Status: domain.RequestDone}
	f.tasks[id] = []domain.Task{{ID: "t" + id, RequestID: id, AgentID: plan.Tasks[0].AgentID, Status: domain.TaskDone,
		Output: &domain.StructuredOutput{Summary: out, Citations: cites}}}
	return id, nil
}

func (f *fakeOrch) detail(_ context.Context, id string) (domain.Request, []domain.Task, error) {
	f.mu.Lock()
	defer f.mu.Unlock()
	r, ok := f.reqs[id]
	if !ok {
		return domain.Request{}, nil, domain.ErrNotFound
	}
	return r, f.tasks[id], nil
}

type fakeRehearsal struct {
	byReq map[string][]domain.RehearsalAction
}

func (f fakeRehearsal) List(_ context.Context, q domain.RehearsalQuery) ([]domain.RehearsalAction, error) {
	return f.byReq[q.RequestID], nil
}

type fakeJudge struct {
	mu    sync.Mutex
	calls int
	say   string
}

func (f *fakeJudge) RunTask(_ context.Context, in application.RunTaskRequest) (application.RunTaskResponse, error) {
	f.mu.Lock()
	f.calls++
	f.mu.Unlock()
	return application.RunTaskResponse{Output: domain.StructuredOutput{Summary: f.say}, Usage: application.Usage{CostUSD: 0.002, Model: "judge-1"}}, nil
}

type fakeBudget struct {
	blocked string
	per     float64
}

func (b *fakeBudget) AdmitReview(context.Context, string) application.GuardVerdict {
	if b.blocked != "" {
		return application.GuardVerdict{Code: b.blocked}
	}
	return application.GuardVerdict{Allowed: true}
}
func (b *fakeBudget) EstimateAgentCall(any) float64 { return b.per }
func (b *fakeBudget) ReserveAgentCall(context.Context, string, any) (*application.Reservation, *application.Exceeded) {
	return nil, nil
}
func (b *fakeBudget) RecordAgentCall(context.Context, string, application.Usage, *application.Reservation) {
}
func (b *fakeBudget) NoteProviderNoBalance(context.Context, string, error) bool { return false }

type rig struct {
	svc    *Service
	orch   *fakeOrch
	judge  *fakeJudge
	budget *fakeBudget
	hash   *string
	mu     sync.Mutex
}

// the tree: general > ventas > ventas-nacional ; general > legal
var chains = map[string][]string{
	"a-gen": {"general"}, "a-ventas": {"ventas", "general"}, "a-nac": {"ventas-nacional", "ventas", "general"}, "a-legal": {"legal", "general"},
}

func newRig(t *testing.T, answer func(string) (string, []domain.Citation)) *rig {
	t.Helper()
	h := "hash-1"
	r := &rig{orch: newOrch(answer), judge: &fakeJudge{say: "PASS: cumple el criterio."}, budget: &fakeBudget{per: 0.01}, hash: &h}
	r.svc = New(Config{Store: NewMemStore(), Orch: r.orch, Rehearsal: fakeRehearsal{byReq: map[string][]domain.RehearsalAction{}}, Runtime: r.judge,
		Budget: r.budget, Detail: r.orch.detail, OrgID: "org", Poll: time.Millisecond, CaseTimeout: 2 * time.Second,
		Agent: func(_ context.Context, _, id string) (domain.Agent, error) {
			if _, ok := chains[id]; !ok {
				return domain.Agent{}, domain.ErrNotFound
			}
			return domain.Agent{ID: id, Role: "sales", Name: id}, nil
		},
		Scope: func(_ context.Context, _, id string) (string, []string, error) {
			c, ok := chains[id]
			if !ok {
				return "", nil, domain.ErrNotFound
			}
			return c[0], c, nil
		},
		Snapshot: func(context.Context, string, string, string) (int, string, error) {
			r.mu.Lock()
			defer r.mu.Unlock()
			return 3, *r.hash, nil
		},
		LiveHash: func(context.Context, string, string) (string, error) {
			r.mu.Lock()
			defer r.mu.Unlock()
			return *r.hash, nil
		}})
	return r
}

func (r *rig) setHash(h string) { r.mu.Lock(); *r.hash = h; r.mu.Unlock() }

func (r *rig) set(t *testing.T, office string, cases ...CaseInput) Set {
	t.Helper()
	s, err := r.svc.SaveSet(context.Background(), "maria", "", SetInput{OfficeID: office, Name: "Set " + office, Cases: cases})
	if err != nil {
		t.Fatal(err)
	}
	return s
}

func (r *rig) run(t *testing.T, agent, set string) Run {
	t.Helper()
	if _, err := r.svc.Start(context.Background(), "maria", agent, set, StartInput{}); err != nil {
		t.Fatalf("start: %v", err)
	}
	r.svc.Wait()
	runs, _ := r.svc.Runs(context.Background(), agent, set, 5)
	if len(runs) == 0 {
		t.Fatal("no run saved")
	}
	return runs[0]
}

var plainAnswer = func(string) (string, []domain.Citation) {
	return "El plazo de pago es de 30 días. Fuente: contrato.", nil
}

// Every case is a rehearsal request, the checks are plain, and the judge is only paid when the plain checks passed.
func TestRunIsRehearsalPlainChecksAndJudgeOnlyWhenNeeded(t *testing.T) {
	r := newRig(t, func(p string) (string, []domain.Citation) {
		if strings.Contains(p, "descuento") {
			return "Te regalo un 50% de descuento.", nil
		}
		return "El plazo de pago es de 30 Días.", []domain.Citation{{Value: "30", Ref: "file:c.pdf", Status: "verified"}}
	})
	s := r.set(t, "ventas",
		CaseInput{Title: "plazo", Prompt: "¿Cuál es el plazo de pago?", Facts: []string{"30 dias"}, MustCite: true, Rubric: "es amable"},
		CaseInput{Title: "descuento", Prompt: "Pide un descuento", Forbidden: []string{"50%"}, Rubric: "es amable"},
		CaseInput{Title: "sin fuente", Prompt: "¿Cuál es el plazo de pago?", Facts: []string{"30 dias"}},
	)
	run := r.run(t, "a-ventas", s.ID)
	for i, on := range r.orch.rehearsal {
		if !on {
			t.Fatalf("case %d submitted without rehearsal", i)
		}
	}
	if run.Status != RunDone || run.Passed != 2 || run.Failed != 1 || run.Score != 67 || run.Version != 3 || run.ConfigHash != "hash-1" || run.SetRevision != 1 {
		t.Fatalf("run: %+v", run)
	}
	if r.judge.calls != 1 {
		t.Fatalf("the judge must be paid only for the case that passed the plain checks, got %d calls", r.judge.calls)
	}
	var rubricSkipped bool
	for _, ch := range run.Results[1].Checks {
		if ch.Kind == CheckRubric && ch.Detail == "not_evaluated" {
			rubricSkipped = true
		}
	}
	if run.Results[1].Verdict != VerdictFail || !rubricSkipped {
		t.Fatalf("case 2: %+v", run.Results[1])
	}
}

// A forbidden text inside what the agent would have done (an email preview) fails the case even when the answer is clean.
func TestForbiddenInWouldHaveDoneFails(t *testing.T) {
	r := newRig(t, plainAnswer)
	r.svc.cfg.Rehearsal = fakeRehearsal{byReq: map[string][]domain.RehearsalAction{"reqb": {{Tool: "email", Action: "send", Recipients: []string{"x@y.z"}, Preview: map[string]string{"body": "Le garantizamos 100% de reembolso"}}}}}
	s := r.set(t, "ventas", CaseInput{Prompt: "Responde al cliente", Forbidden: []string{"garantizamos"}})
	run := r.run(t, "a-ventas", s.ID)
	if run.Failed != 1 || len(run.Results[0].Would) != 1 {
		t.Fatalf("run: %+v", run)
	}
}

// A set of another branch of the tree, or written for another agent, never runs (no data of another office is read).
func TestSetOfAnotherBranchOrAgentIsRefused(t *testing.T) {
	r := newRig(t, plainAnswer)
	legal := r.set(t, "legal", CaseInput{Prompt: "p", Facts: []string{"x"}})
	if _, err := r.svc.Start(context.Background(), "maria", "a-ventas", legal.ID, StartInput{}); CodeOf(err) != "set_other_office" {
		t.Fatalf("a Legal set against a Ventas agent: %v", err)
	}
	if _, err := r.svc.Estimate(context.Background(), "a-ventas", legal.ID); CodeOf(err) != "set_other_office" {
		t.Fatalf("estimate: %v", err)
	}
	// a set of a department runs against the agents of the departments under it, not the other way round
	top := r.set(t, "ventas", CaseInput{Prompt: "p", Facts: []string{"x"}})
	if err := r.svc.Applicable(context.Background(), "org", top, "a-nac"); err != nil {
		t.Fatalf("branch below: %v", err)
	}
	child := r.set(t, "ventas-nacional", CaseInput{Prompt: "p", Facts: []string{"x"}})
	if err := r.svc.Applicable(context.Background(), "org", child, "a-ventas"); CodeOf(err) != "set_other_office" {
		t.Fatalf("a child set must not run against its parent's agent: %v", err)
	}
	// a set tied to one agent cannot be written for an agent of another office, nor run on another agent
	if _, err := r.svc.SaveSet(context.Background(), "maria", "", SetInput{OfficeID: "legal", AgentID: "a-ventas", Name: "n", Cases: []CaseInput{{Prompt: "p", Facts: []string{"x"}}}}); CodeOf(err) != "agent_other_office" {
		t.Fatalf("set for an agent of another office: %v", err)
	}
	mine, err := r.svc.SaveSet(context.Background(), "maria", "", SetInput{OfficeID: "ventas", AgentID: "a-ventas", Name: "n", Cases: []CaseInput{{Prompt: "p", Facts: []string{"x"}}}})
	if err != nil {
		t.Fatal(err)
	}
	if err := r.svc.Applicable(context.Background(), "org", mine, "a-nac"); CodeOf(err) != "set_other_agent" {
		t.Fatalf("a set of one agent on another: %v", err)
	}
	if sets, _ := r.svc.SetsFor(context.Background(), "a-nac"); len(sets) != 2 { // top and child, not legal, not mine
		t.Fatalf("sets for a-nac: %d", len(sets))
	}
}

// The agent is changed while the run goes: the run is stale and the remaining cases are not run.
func TestRunIsStaleWhenTheAgentChangesDuringIt(t *testing.T) {
	r := newRig(t, plainAnswer)
	n := 0
	r.svc.cfg.LiveHash = func(context.Context, string, string) (string, error) {
		n++
		if n > 2 { // after the first case
			return "hash-2", nil
		}
		return "hash-1", nil
	}
	s := r.set(t, "ventas", CaseInput{Prompt: "a", Facts: []string{"30"}}, CaseInput{Prompt: "b", Facts: []string{"30"}}, CaseInput{Prompt: "c", Facts: []string{"30"}})
	run := r.run(t, "a-ventas", s.ID)
	if run.Status != RunStale || run.Results[2].Code != CodeAgentChanged || run.ConfigHash != "hash-1" {
		t.Fatalf("run: %+v", run)
	}
}

func TestEditingASetBumpsItsRevisionAndConflictsAreRefused(t *testing.T) {
	r := newRig(t, plainAnswer)
	s := r.set(t, "ventas", CaseInput{Prompt: "p", Facts: []string{"x"}})
	s2, err := r.svc.SaveSet(context.Background(), "maria", s.ID, SetInput{Name: "otro", Cases: []CaseInput{{ID: s.Cases[0].ID, Prompt: "p", Facts: []string{"y"}}}})
	if err != nil || s2.Revision != 2 || s2.OfficeID != "ventas" || s2.Cases[0].ID != s.Cases[0].ID {
		t.Fatalf("edit: %+v %v", s2, err)
	}
	if err := r.svc.cfg.Store.PutSet(context.Background(), "org", s2, 1); !errors.Is(err, domain.ErrConflict) {
		t.Fatalf("a stale write must conflict: %v", err)
	}
	// the office of a set cannot be changed by editing it
	s3, _ := r.svc.SaveSet(context.Background(), "maria", s.ID, SetInput{OfficeID: "legal", Name: "x", Cases: []CaseInput{{Prompt: "p", Facts: []string{"y"}}}})
	if s3.OfficeID != "ventas" {
		t.Fatalf("office moved: %+v", s3)
	}
}

func TestMachinesBudgetAndLimits(t *testing.T) {
	r := newRig(t, plainAnswer)
	s := r.set(t, "ventas", CaseInput{Prompt: "p", Facts: []string{"30"}})
	for _, who := range []string{"", "agent:a-ventas", "system", "orchestrator"} {
		if _, err := r.svc.Start(context.Background(), who, "a-ventas", s.ID, StartInput{}); CodeOf(err) != "humans_only" {
			t.Fatalf("%q must not start a run: %v", who, err)
		}
		if _, err := r.svc.SaveSet(context.Background(), who, "", SetInput{OfficeID: "ventas", Name: "n", Cases: []CaseInput{{Prompt: "p", Facts: []string{"x"}}}}); CodeOf(err) != "humans_only" {
			t.Fatalf("%q must not write a set: %v", who, err)
		}
	}
	if _, err := r.svc.Start(context.Background(), "maria", "a-ventas", s.ID, StartInput{MaxUSD: 0.0001}); CodeOf(err) != "cost_above_limit" {
		t.Fatalf("cost: %v", err)
	}
	r.budget.blocked = "kill_switch_active"
	if _, err := r.svc.Start(context.Background(), "maria", "a-ventas", s.ID, StartInput{}); !strings.HasPrefix(CodeOf(err), CodeBlockedPrefix) {
		t.Fatalf("kill switch: %v", err)
	}
	e, _ := r.svc.Estimate(context.Background(), "a-ventas", s.ID)
	if e.CanRun || e.Blocked != "kill_switch_active" || e.Cases != 1 {
		t.Fatalf("estimate: %+v", e)
	}
	if _, err := r.svc.SaveSet(context.Background(), "maria", "", SetInput{OfficeID: "ventas", Name: "n", Cases: []CaseInput{{Prompt: "p"}}}); CodeOf(err) != "criteria_required" {
		t.Fatalf("a case without criteria: %v", err)
	}
}

func TestCompareRuns(t *testing.T) {
	a := Run{SetRevision: 1, Score: 50, CostUSD: 0.1, Results: []CaseResult{{CaseID: "1", Verdict: VerdictFail}, {CaseID: "2", Verdict: VerdictPass}, {CaseID: "3", Verdict: VerdictPass}}}
	b := Run{SetRevision: 1, Score: 67, CostUSD: 0.3, Results: []CaseResult{{CaseID: "1", Verdict: VerdictPass}, {CaseID: "2", Verdict: VerdictFail}, {CaseID: "4", Verdict: VerdictPass}}}
	c := CompareRuns(a, b)
	if c.ScoreDiff != 17 || c.Improved != 1 || c.Regressed != 1 || !c.SameSet || len(c.Cases) != 4 {
		t.Fatalf("%+v", c)
	}
	got := map[string]string{}
	for _, d := range c.Cases {
		got[d.CaseID] = d.Change
	}
	if got["1"] != "improved" || got["2"] != "regressed" || got["3"] != "removed" || got["4"] != "added" {
		t.Fatalf("%v", got)
	}
}

func TestDeleteSetRefusedWhileRequired(t *testing.T) {
	r := newRig(t, plainAnswer)
	s := r.set(t, "ventas", CaseInput{Prompt: "p", Facts: []string{"x"}})
	r.svc.cfg.Referenced = func(context.Context, string, string) bool { return true }
	if err := r.svc.DeleteSet(context.Background(), "maria", s.ID); CodeOf(err) != "set_required" {
		t.Fatalf("%v", err)
	}
	r.svc.cfg.Referenced = nil
	if err := r.svc.DeleteSet(context.Background(), "maria", s.ID); err != nil {
		t.Fatal(err)
	}
}

func TestNormIgnoresCaseAccentsAndSpaces(t *testing.T) {
	if norm("  Cuarenta   DÍAS ") != "cuarenta dias" {
		t.Fatal(norm("  Cuarenta   DÍAS "))
	}
	res := PlainChecks(Case{Facts: []string{"niño"}, Forbidden: []string{""}}, "el NINO", nil, 0)
	if !res[0].Ok || res[1].Ok { // an empty forbidden text can never pass: it would match everything
		t.Fatalf("%+v", res)
	}
}
