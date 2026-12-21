package application

import (
	"context"
	"errors"
	"fmt"
	"log/slog"
	"slices"
	"strings"
	"sync"
	"sync/atomic"
	"time"

	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/legalhold"
	"aiworkforce/backend/internal/policy"
	"aiworkforce/backend/internal/roles"
	"aiworkforce/backend/internal/tracectx"
)

const assistantID = "assistant"

var errBudget = errors.New("presupuesto de la organización agotado")

// EvProviderNoBalance tells the UI the model provider has no balance left (a banner with what to do).
const EvProviderNoBalance = "provider.no_balance"

// EvProviderAuthFailed tells the UI the model provider's key, model or policy stops the work (a banner with
// what to do); the payload carries code and key_source (whose key: the platform's or the organization's own).
const EvProviderAuthFailed = "provider.auth_failed"

// Orchestrator turns a user request into a plan, executes it with the
// scheduler, handles consults and approvals, and produces a report.
type Orchestrator struct {
	localOnly LocalOnly    // folders whose content only reaches a local model (localonly.go)
	company   companyNames // the organization name agents sign with (company_name.go)
	cfg       Config
	store     Store
	rt        Runtime
	locks     Locker
	rec       *Recorder
	approvals *Approvals
	q         *Queries
	log       *slog.Logger
	holds     *legalhold.Service // legal hold: nothing held is deleted (SetLegalHolds); nil = nothing is held

	style  StyleProvider  // optional: locale/regional tone per organization and agent
	budget *Budget        // hard caps: reserve before each runtime call, reconcile after
	conn   connState      // optional: controls guard, Tool Gateway, plan review (connections_flow.go)
	policy *PolicyService // optional: organization rules and the policy engine (policyflow.go)
	sod    *SoD           // optional: incompatible functions across requests and closed periods (sod.go)
	// standing (optional) remembers "always allow this internal, reversible action in this project" (standing.go).
	standing *StandingService
	code     CodeRunner     // optional: approval-gated code sandbox (code_flow.go)
	web      WebRunner      // optional: web search and fetch, served as reads between turns (web_flow.go)
	ext      ExtAgentRunner // optional: calls to external agents registered here, served between turns (ext_flow.go)

	chatIdem idemCache        // Idempotency-Key of POST /messages (chat.go)
	chatQ    chatQueue        // per-conversation FIFO of chat turns (chat.go)
	convCtx  ConvContextStore // /clear and /compact: what the model still sees of a conversation (commands_support.go)

	ctxSrc     ContextSource                                    // optional: artifact text for project tasks (context_flow.go)
	docExpired func(ctx context.Context, org, path string) bool // optional: a document past its review date is never cited
	citeLoc    FileLocator                                      // optional: the exact place of a file citation (evidence_places.go)
	citeRes    CitationResolver                                 // optional: artifact cells for the evidence chain (evidence.go)
	// peopleScope (optional) reads the ficha category «decisiones sobre personas» (peopledecision.go).
	peopleScope PeopleDecisionScope
	// sensitive (optional) routes a sensitive narrative to the company's own channel before any agent sees it (chat_sensitive.go).
	sensitive SensitiveGuard
	wsSrc     WorkspaceSource // optional: the agent's drive folders (workspace_flow.go)
	files     chatFiles       // files agents wrote per task and the resolver of paths (chat_files.go)
	skillSrc  SkillSource     // optional: the agent's active skills (skills_flow.go)
	memSrc    MemorySource    // optional: long-term memory (memory_flow.go)
	// officeScope (optional) says where an agent works for the office a request was asked from (office_scope.go).
	officeScope OfficeScope
	// practice (optional) marks the requests made with practice files (practice.go).
	practice PracticeClassifier
	// useGate (optional) is the deployment by waves (use_gate.go).
	useGate UseGate
	// customers (optional) scopes requests to one customer of the organization (customer.go, B12).
	customers CustomerScope
	// goals (optional) validates the company goal a request points to and hands it to the agents (goal.go, F1).
	goals      GoalSource
	houseRules HouseRulesSource // "Cómo trabajamos": the instructions of the company and of the office (house_rules.go)

	initiative InitiativeRaiser                          // optional: failed tasks become suggestions (initiative.go)
	onHire     func(ctx context.Context, a domain.Agent) // optional: runs when an agent is hired from a template (SetOnHire)
	toolFilter ToolFilter                                // optional: tools a department or the company turned off (envpin.go)
	envPin     EnvPinner                                 // optional: the environments of the agents (envpin.go)
	rehearsal  *RehearsalService                         // optional: per-agent rehearsal switch and the "would have done" log (rehearsal.go)
	debates    DebateRunner                              // optional: team debate before a flagged decision (orchestrator_debate.go)

	v2 v2State // work profiles, thought audit and intervention (intervene.go); zero value = off

	help helpState // "needs your help" questions (help_flow.go); zero value = off

	durable durableState // run meta, task checkpoints and restart recovery (durable.go)

	helpers helperState // temporary helpers (helpers.go); zero value = off

	watch watchState // stalled-work watchdog: execution handles and recovery orders (watchdog_exec.go)

	stateMu sync.Map // org|agent -> *sync.Mutex: serializes setState of one agent (see setState)

	// >>> organization model hooks (delegation_hook.go, hold.go): optional, zero value = off
	hooks delegationHooks
	hold  holdState
	// <<<

	queue      orgQueue        // per-org slots for runtime calls (orgqueue.go)
	queuedMu   sync.Mutex      // guards queuedSeen
	queuedSeen map[string]bool // requests already announced as queued

	mu     sync.Mutex      // guards base/cancel and serializes Reset vs. start
	root   context.Context // process lifetime
	base   context.Context // parent of in-flight runs; cancelled by Reset
	cancel context.CancelFunc
	wg     sync.WaitGroup
}

func NewOrchestrator(ctx context.Context, cfg Config, store Store, rt Runtime, locks Locker, rec *Recorder, approvals *Approvals, q *Queries, log *slog.Logger) *Orchestrator {
	o := &Orchestrator{cfg: cfg, store: store, rt: rt, locks: locks, rec: rec, approvals: approvals, q: q, log: log}
	o.budget = NewBudget(cfg, store, rec, log)
	o.durable.runs, _ = store.(RunStore)
	o.helpers.store, _ = store.(HelperStore)
	o.budget.onHelperSpend = func(c context.Context, org, group string) { o.helperNotify(c, org, group) }
	o.root = ctx
	o.base, o.cancel = context.WithCancel(ctx)
	return o
}

// Wait blocks until all in-flight requests finished (used on shutdown and tests).
func (o *Orchestrator) Wait() { o.wg.Wait() }

// run is the in-memory state of one request execution.
type run struct {
	// execs: what the audit record of each task's execution accumulates (execrecord.go); task id -> *execAcc.
	execs sync.Map
	// failedWrites: drive writes of a task that failed (write_fix.go): the agent gets one round to correct them.
	failedWrites sync.Map // task id -> []failedWrite
	req          domain.Request
	convID       string
	agents       map[string]domain.Agent

	mu       sync.Mutex
	done     map[string]domain.Task // finished tasks by id
	involved map[string]bool
	// budgetOut is set by the first task stopped by the exhausted organization
	// budget: the others stop quietly (one message, not one per task).
	budgetOut atomic.Bool

	preset *PlanResponse // plan from a workflow template: skips the runtime planner
	style  RunStyle      // locale and regional tone captured when the run started
	// requestedBy is the human who submitted the request ("" without auth):
	// the "on behalf of" of every tool request and the requester of its approvals.
	requestedBy string
	// account is whose department rules the run follows (WithModelAccount; "" = nobody is behind it). Kept in the run meta.
	account     string
	ext         runExt      // taint, read-only request flag (connections_flow.go)
	removed     []string    // task ids removed in the plan review (persisted in the run meta)
	chat        *chatLink   // set when the request was born in a chat turn (chat.go)
	projOwned   atomic.Bool // the request belongs to a project (recovery.go): its human waits never expire
	gate        *RunGate    // human gate in progress before the start (persisted in the run meta; guarded by mu)
	maxParallel int         // per-request override of Config.MaxParallel (WithRunParallel); 0 = config
	customer    string      // the customer the request is scoped to (customer.go); "" = none
	// debateNote is the team debate recalled by the deciding task (orchestrator_debate.go; guarded by mu).
	debateNote map[string]RecalledMemory
	// omitted are the tasks left undone because a person skipped a task they depend on (help_skip.go; guarded by
	// mu): task id -> title of the skipped task.
	omitted map[string]string
}

func (r *run) touch(agentID string) {
	r.mu.Lock()
	r.involved[agentID] = true
	r.mu.Unlock()
}

// Submit registers a request and starts processing it asynchronously.
func (o *Orchestrator) Submit(ctx context.Context, text string) (string, error) {
	return o.submit(ctx, text, nil)
}

// SubmitPlan registers a request whose plan is already known (a workflow
// template instantiated with parameters). It skips the runtime planner but
// follows exactly the same path as Submit afterwards: dependency validation,
// parallel scheduling, approvals, report.
func (o *Orchestrator) SubmitPlan(ctx context.Context, text string, plan PlanResponse) (string, error) {
	if len(plan.Tasks) == 0 {
		return "", fmt.Errorf("%w: plan without tasks", domain.ErrInvalid)
	}
	return o.submit(ctx, text, &plan)
}

func (o *Orchestrator) submit(ctx context.Context, text string, preset *PlanResponse) (string, error) {
	text = strings.TrimSpace(text)
	if text == "" {
		return "", fmt.Errorf("%w: text is required", domain.ErrInvalid)
	}
	if err := o.checkUse(ctx); err != nil { // the department is not in a started wave (use_gate.go)
		return "", err
	}
	agents, err := o.store.ListAgents(ctx, o.org(ctx))
	if err != nil {
		return "", err
	}
	office := RequestOfficeFrom(ctx)
	agents = o.officeAgents(ctx, office, agents) // only the agents that work for the office the request is asked from
	if preset != nil && o.hooks.deleg != nil {   // delegation rules: a preset plan (/assign, projects, meetings) is refused up front
		known := make(map[string]domain.Agent, len(agents))
		for _, a := range agents {
			known[a.ID] = a
		}
		if err := o.checkPlanDelegation(ctx, ActorFrom(ctx, ""), known, *preset); err != nil {
			return "", err
		}
	}
	goalID, err := o.checkGoal(ctx) // F1: a goal of another organization, hidden or not active refuses the request
	if err != nil {
		return "", err
	}
	now := time.Now().UTC()
	req := domain.Request{ID: newID(), Text: text, Status: domain.RequestPlanning, CreatedAt: now, GoalID: goalID, OfficeID: office, Practice: o.classifyPractice(ctx, office, text)}
	// B12: the customer scope is stored BEFORE the request exists, so no task can ever run unscoped.
	if err := o.linkCustomer(ctx, req.ID); err != nil {
		return "", err
	}
	if err := o.store.CreateRequest(ctx, o.org(ctx), req); err != nil {
		return "", err
	}
	o.initRequestCap(ctx, req.ID)
	// who asked and from which office, for the adoption report (metadata only, never the text)
	o.rec.Audit(ctx, domain.AuditLog{Actor: ActorFrom(ctx, "user"), Action: "request.created", Entity: "request", EntityID: req.ID, RequestID: req.ID,
		Details: map[string]any{"office": office, "practice": req.Practice}})
	conv := domain.Conversation{ID: newID(), Title: truncate(text, 80), Participants: []string{"user", assistantID}, RequestID: &req.ID, LastMessageAt: now}
	if err := o.store.CreateConversation(ctx, o.org(ctx), conv); err != nil {
		return "", err
	}
	rs := &run{req: req, convID: conv.ID, agents: map[string]domain.Agent{}, done: map[string]domain.Task{}, involved: map[string]bool{assistantID: true}}
	for _, a := range agents {
		rs.agents[a.ID] = a
	}
	rs.preset = preset
	rs.maxParallel = RunParallelFrom(ctx)
	rs.requestedBy = ActorFrom(ctx, "")
	rs.account = ModelAccountFrom(ctx)
	rs.style = withRequestLanguage(o.loadStyle(ctx), text) // a request in another language is worked in that language
	rs.chat = chatLinkFrom(ctx)
	received := map[string]any{"request_id": req.ID, "text": text}
	if req.OfficeID != "" {
		received["office_id"] = req.OfficeID // the screens of that office show it at once
	}
	rs.ext.env = EnvFrom(ctx) // "" = live traffic (the production snapshot); "draft" = an evaluation of the draft (persisted in the run meta)
	if RehearsalFrom(ctx) {   // B9: the whole request is a rehearsal (persisted in the run meta)
		rs.ext.rehearsal = true
		o.rehearsal.MarkRequest(o.org(ctx), req.ID)
		received["rehearsal"] = true
	}
	if TaintedRequestFrom(ctx) { // started by third-party content: tasks start tainted (persisted in the run meta)
		rs.ext.tainted = true
		received["tainted"] = true
	}
	rs.customer = CustomerFrom(ctx)
	// D3: until its plan exists, the request is the work of the agents it was addressed to (its chat, a preset plan),
	// so its live events reach whoever may see their work (Recorder.SetAudienceFor); and whoever asked for it always
	// receives them, from the first one (the run meta that also says it is saved later).
	addressed, asker := addressedAgents(rs), PersonID(rs.requestedBy)
	ctx = WithWorkPeople(WithWorkAgents(ctx, addressed...), asker)
	o.rec.Emit(ctx, Action{Type: domain.EvRequestReceived, Entity: "request", EntityID: req.ID,
		Payload: received, Text: "Nuevo pedido: " + truncate(text, 100)})
	o.sendMessage(ctx, rs, "user", assistantID, "chat", text, nil)
	o.emitMetrics(ctx)

	o.mu.Lock()
	defer o.mu.Unlock()
	// The background run keeps the lifetime of the orchestrator but carries the
	// tenant of the request that started it.
	rctx := WithModelAccount(WithRequestOffice(WithRequestID(WithOrg(o.base, o.org(ctx)), req.ID), req.OfficeID), rs.account)
	rctx = WithCustomer(rctx, rs.customer)                           // B12: the run works for this customer (tools re-resolve it from the request id)
	rctx = WithWorkPriority(rctx, WorkPriorityFrom(ctx))             // queue priority (orgqueue.go)
	rctx = WithWorkPeople(WithWorkAgents(rctx, addressed...), asker) // D3: who receives its live events
	o.track(req.ID)
	o.acquireJob(ctx, o.org(ctx), req.ID)         // shared lease (jobs.go): a new request has no other owner
	rctx, stopDone := o.withRunStop(rctx, req.ID) // CancelRequest stops it
	o.wg.Add(1)
	go func() {
		defer o.wg.Done()
		defer stopDone()
		o.process(rctx, rs)
	}()
	return req.ID, nil
}

func (o *Orchestrator) process(ctx context.Context, rs *run) {
	defer o.releaseAgents(ctx, rs)
	defer o.untrack(rs.req.ID)
	o.saveRunMeta(ctx, rs)
	o.setState(ctx, assistantID, domain.StateThinking, "Analizando el pedido", nil, 10)

	var plan PlanResponse
	var err error
	if rs.preset != nil {
		plan = *rs.preset
	} else {
		err = o.call(ctx, "plan", func(c context.Context) (err error) {
			agents := make([]PlanAgent, 0, len(rs.agents))
			skills := o.skillsByAgent(c)
			for _, a := range o.plannerAgents(c, rs, sortedAgents(rs.agents)) {
				pa := NewPlanAgent(a, rs.style.Locale)
				pa.Skills = skills[a.ID]
				agents = append(agents, pa)
			}
			preq := PlanRequest{RequestText: rs.req.Text, Agents: agents, BudgetUSD: o.cfg.BudgetUSD,
				Locale: rs.style.Locale, Tone: rs.style.Tone}
			if note, ok := o.goalNote(c, rs, ""); ok { // F1: what the work is for, as untrusted data
				preq.Recalled = []RecalledMemory{note}
			}
			plan, err = o.rt.Plan(c, preq)
			return err
		})
	}
	if err != nil {
		o.failRequest(ctx, rs, assistantID, "No pude planificar el pedido", err)
		return
	}
	if plan.Usage != nil && rs.preset == nil { // the planner call spends too (additive field; old runtimes omit it)
		o.recordUsage(ctx, rs, "", assistantID, domain.UsagePlan, *plan.Usage, nil, nil)
	}
	rs.req.Plan = domain.Plan{Objectives: plan.Objectives, ClarifyingQuestions: plan.ClarifyingQuestions}
	if len(plan.Tasks) == 0 {
		if len(plan.ClarifyingQuestions) > 0 {
			o.sendMessage(ctx, rs, assistantID, "user", "chat", "Necesito aclarar antes de continuar:\n- "+strings.Join(plan.ClarifyingQuestions, "\n- "), nil)
		}
		o.failRequest(ctx, rs, assistantID, "Pedido sin tareas ejecutables", Phrased(Failure{Code: FailInternal}, "El plan no contiene tareas ejecutables: reformula el pedido con más detalle."))
		return
	}
	tasks, err := o.createTasks(ctx, rs, plan)
	if err != nil {
		o.failRequest(ctx, rs, assistantID, "Plan inválido", err)
		return
	}
	if !o.reviewPlan(ctx, rs, tasks) {
		return // plan rejected or not reviewed: the request is already failed with an explanation
	}
	tasks, helpersOn, ok := o.helperProposalStep(ctx, rs, tasks) // temporary helpers: offered only with HELPERS_ENABLED
	if !ok {
		return
	}
	if helpersOn {
		o.estimateAccepted(ctx, rs, tasks) // the person accepted the helpers and their cap: no second cost prompt
	} else if !o.confirmEstimate(ctx, rs, tasks) {
		return // cancelled or not confirmed: the request is already failed with an explanation
	}
	o.debateBeforeDecision(ctx, rs, plan, tasks) // B5: at most one advisory debate; never blocks the plan
	o.setRequestStatus(ctx, rs, domain.RequestRunning)
	o.setState(ctx, assistantID, domain.StateWaiting, "Coordinando a los agentes", nil, 30)
	o.execute(ctx, rs, tasks, func(c context.Context, t domain.Task) Outcome { return o.runTask(c, rs, t) })
}

// execute schedules the tasks of a request (parallel where dependencies allow)
// and writes the report. exec runs one task; a resumed request passes one that
// returns the outcome of the tasks that finished before the restart.
func (o *Orchestrator) execute(ctx context.Context, rs *run, tasks []domain.Task, exec func(context.Context, domain.Task) Outcome) {
	lr := o.registerLive(rs, tasks, true)
	sched := Scheduler{MaxParallel: o.parallelFor(rs), Live: lr.h}
	outcomes := sched.Run(ctx, lr.nodes(tasks),
		func(c context.Context, id string) Outcome {
			t := lr.task(id)
			out := o.supervise(c, rs, t, func(c context.Context) Outcome { return exec(c, t) }) // F6 watchdog
			if c.Err() == nil {
				o.dropCheckpoint(c, id) // the task is over; a shutdown keeps it for Recover
			}
			return out
		},
		func(id string) { o.skipTask(ctx, rs, lr.task(id)) })
	tasks = o.unregisterLive(lr) // includes the tasks added while it ran (plan_dynamic.go)
	if ctx.Err() != nil {
		return // demo reset or shutdown
	}
	o.finish(ctx, rs, tasks, outcomes)
}

// finish synthesizes the report from completed tasks.
func (o *Orchestrator) finish(ctx context.Context, rs *run, tasks []domain.Task, outcomes map[string]Outcome) {
	var outs []SynthOutput
	var wfKeys []string // workflow of each output (grouping hint for hierarchical synthesis)
	var unfinished []string
	contributors := []string{}
	joined := map[string]bool{} // helper groups whose responsible joined the parts: the report carries that result, not every part
	for _, t := range tasks {
		if isFinalUnion(t.Helper) && outcomes[t.ID] == OutcomeDone {
			joined[t.Helper.GroupID] = true
		}
	}
	for _, t := range tasks {
		if (isHelperPart(t) || isMidUnion(t.Helper)) && joined[t.Helper.GroupID] {
			continue
		}
		if outcomes[t.ID] == OutcomeDone {
			d := rs.done[t.ID]
			outs = append(outs, SynthOutput{TaskID: t.ID, AgentID: t.AgentID, Title: t.Title, Output: *d.Output})
			wf := ""
			if t.WorkflowID != nil {
				wf = *t.WorkflowID
			}
			wfKeys = append(wfKeys, wf)
			if !slices.Contains(contributors, t.AgentID) {
				contributors = append(contributors, t.AgentID)
			}
		} else {
			unfinished = append(unfinished, fmt.Sprintf("%s (%s)", t.Title, statusLabel(outcomes[t.ID])))
		}
	}
	if len(outs) == 0 {
		// say which tasks did not finish and how (QA 2026-12-02: an approval nobody answered in 12 h ended as
		// "No hubo resultados que consolidar", which explained nothing)
		why := "No hubo resultados que consolidar."
		if len(unfinished) > 0 {
			why = "No terminó ninguna tarea: " + strings.Join(unfinished, "; ") + ". Puedes reintentarlo desde «Te necesitan»."
		}
		o.failRequest(ctx, rs, assistantID, "Ninguna tarea se completó", Phrased(Failure{Code: FailInternal}, why))
		return
	}
	o.setState(ctx, assistantID, domain.StateWorking, "Consolidando resultados", nil, 85)
	qt := o.qualityOf(ctx, rs) // Q1: empty (and a no-op) unless tasks were reviewed or audited
	if !qt.empty() {
		outs = append(outs, qt.synthOutput(rs.style.Locale))
		wfKeys = append(wfKeys, "")
	}
	if len(unfinished) > 0 { // the synthesis must not claim what did not happen (a rejected send did not go out)
		outs = append(outs, unfinishedSynthOutput(unfinished))
		wfKeys = append(wfKeys, "")
	}
	syn, ok := o.synthesize(ctx, rs, outs, wfKeys)
	if !ok {
		return
	}
	if !qt.empty() {
		syn.Sections = append(syn.Sections, qt.section(rs.style.Locale))
	}
	if len(unfinished) > 0 {
		syn.Sections = append(syn.Sections, domain.Section{Heading: "Tareas no completadas", Body: "- " + strings.Join(unfinished, "\n- ")})
	}
	if syn.Sections == nil {
		syn.Sections = []domain.Section{}
	}
	if !slices.Contains(contributors, assistantID) {
		contributors = append(contributors, assistantID)
	}
	cur, err := o.store.GetRequest(ctx, o.org(ctx), rs.req.ID)
	if err != nil {
		o.failRequest(ctx, rs, assistantID, "No pude leer el pedido", err)
		return
	}
	syn.Title, syn.Summary = humanizeInternals(syn.Title), humanizeInternals(syn.Summary) // never the machinery's names (QA 2026-11-30)
	for i := range syn.Sections {
		syn.Sections[i].Heading, syn.Sections[i].Body = humanizeInternals(syn.Sections[i].Heading), humanizeInternals(syn.Sections[i].Body)
	}
	report := domain.Report{ID: newID(), RequestID: rs.req.ID, Title: syn.Title, Summary: syn.Summary, Sections: syn.Sections,
		Contributors: contributors, CostUSD: cur.CostUSD, CreatedAt: time.Now().UTC()}
	if err := o.store.CreateReport(ctx, o.org(ctx), report); err != nil {
		o.failRequest(ctx, rs, assistantID, "No pude guardar el informe", err)
		return
	}
	rs.req.ReportID = &report.ID
	if o.memSrc != nil {
		o.memSrc.RememberReport(ctx, o.org(ctx), report)
	}
	o.setRequestStatus(ctx, rs, domain.RequestDone)
	o.rec.Emit(ctx, Action{Type: domain.EvReportCreated, AgentID: assistantID, Entity: "report", EntityID: report.ID,
		Payload: map[string]any{"report": report}, Text: "Informe listo: " + report.Title})
	o.setState(ctx, assistantID, domain.StateCompleted, "Informe entregado", nil, 100)
	ready := "El informe está listo: " + report.Title
	if len(unfinished) > 0 {
		ready += ". Ojo, estas tareas no se completaron: " + strings.Join(unfinished, "; ")
	}
	o.sendMessage(ctx, rs, assistantID, "user", "chat", ready, nil)
	o.chatEchoReport(ctx, rs, report.Title)
	o.rec.Emit(ctx, Action{Type: domain.EvRequestCompleted, Entity: "request", EntityID: rs.req.ID,
		Payload: map[string]any{"request_id": rs.req.ID, "report_id": report.ID, "requested_by": PersonID(rs.requestedBy)}, Text: "Pedido completado"})
	o.emitMetrics(ctx)
}

// unfinishedSynthOutput tells the synthesis what was not done, as plain facts it must respect.
func unfinishedSynthOutput(unfinished []string) SynthOutput {
	out := domain.StructuredOutput{Summary: "Estas tareas no se completaron. No afirmes que ocurrió lo que dependía de ellas: " +
		"si un envío quedó bloqueado, nada se envió (por ejemplo, porque la persona no aprobó la acción). Dilo con claridad en el informe.",
		Findings: append([]string{}, unfinished...), Confidence: 1}
	out.Normalize()
	return SynthOutput{TaskID: "unfinished", AgentID: assistantID, Title: "Lo que no se completó", Output: out}
}

func statusLabel(o Outcome) string {
	switch o {
	case OutcomeFailed:
		return "fallida"
	case OutcomeBlocked:
		return "detenida (una aprobación sin respuesta, un permiso o un paso anterior)"
	}
	return "no ejecutada"
}

// createTasks validates the plan (keys, agents, cycles, depth) and persists tasks.
func (o *Orchestrator) createTasks(ctx context.Context, rs *run, plan PlanResponse) ([]domain.Task, error) {
	ids := map[string]string{}
	byKey := map[string]PlannedTask{}
	for i := range plan.Tasks {
		pt := &plan.Tasks[i]
		if pt.Key == "" {
			pt.Key = fmt.Sprintf("t%d", i+1)
		}
		if _, dup := byKey[pt.Key]; dup {
			return nil, fmt.Errorf("clave de tarea duplicada: %s", pt.Key)
		}
		byKey[pt.Key] = *pt
		ids[pt.Key] = newID()
	}
	depth := map[string]int{}
	visiting := map[string]bool{}
	var dfs func(key string) (int, error)
	dfs = func(key string) (int, error) {
		if d, ok := depth[key]; ok {
			return d, nil
		}
		if visiting[key] {
			return 0, fmt.Errorf("dependencia circular en %s", key)
		}
		visiting[key] = true
		d := 1
		for _, dep := range byKey[key].DependsOn {
			if _, ok := byKey[dep]; !ok {
				return 0, fmt.Errorf("la tarea %s depende de una clave desconocida: %s", key, dep)
			}
			dd, err := dfs(dep)
			if err != nil {
				return 0, err
			}
			d = max(d, dd+1)
		}
		visiting[key] = false
		depth[key] = d
		return d, nil
	}
	for _, pt := range plan.Tasks {
		d, err := dfs(pt.Key)
		if err != nil {
			return nil, err
		}
		if maxDepth := max(o.cfg.MaxDepth, o.cfg.MaxPlanDepth, plan.MaxDepth); d > maxDepth { // plan.MaxDepth: long project chains (projects_hooks.go)
			o.rec.Audit(ctx, domain.AuditLog{Actor: assistantID, Action: "delegation.depth_exceeded", Entity: "request", EntityID: rs.req.ID,
				Details: map[string]any{"task": pt.Key, "depth": d, "max": maxDepth}})
			return nil, fmt.Errorf("profundidad de delegación %d supera el máximo %d", d, maxDepth)
		}
	}

	if err := o.checkPlanDelegation(ctx, rs.requestedBy, rs.agents, plan); err != nil { // delegation rules (delegation_hook.go)
		return nil, err
	}
	now := time.Now().UTC()
	tasks := make([]domain.Task, 0, len(plan.Tasks))
	for _, pt := range plan.Tasks {
		agent := pt.AgentID
		if _, ok := rs.agents[agent]; !ok {
			o.rec.Audit(ctx, domain.AuditLog{Actor: assistantID, Action: "plan.agent_reassigned", Entity: "request", EntityID: rs.req.ID,
				Details: map[string]any{"task": pt.Key, "unknown_agent": agent}})
			agent = assistantID
		}
		deps := make([]string, 0, len(pt.DependsOn))
		for _, k := range pt.DependsOn {
			deps = append(deps, ids[k])
		}
		reason := cleanReason(pt.Reason)
		if a, why := o.chatReassign(ctx, rs, agent, pt); why != "" { // the addressed agent declined it: the topic owner takes it
			agent, reason = a, why
		}
		if reason == "" {
			reason = defaultAssignReason(rs.style.Locale, rs.agents[agent])
		}
		t := domain.Task{ID: ids[pt.Key], RequestID: rs.req.ID, Title: humanTaskTitle(pt.Title), Description: pt.Description, AgentID: agent,
			Status: domain.TaskPending, DependsOn: deps, CreatedAt: now, Depth: depth[pt.Key], AssignedReason: reason, OfficeID: rs.req.OfficeID, SignOff: pt.SignOff}
		if err := o.store.CreateTask(ctx, o.org(ctx), t); err != nil {
			return nil, err
		}
		rs.touch(agent)
		tasks = append(tasks, t)
		o.sod.NotePlanned(ctx, rs.requestedBy, t, pt) // what the step means for the matrix of incompatible functions
		if o.hooks.deleg != nil {                     // audit the decision of every task (a denial never gets here)
			_, _ = o.enforceDelegation(ctx, rs.requestedBy, rs.agents, agent, "task", t.ID, true)
		}
	}
	if err := o.store.UpdateRequest(ctx, o.org(ctx), rs.req); err != nil {
		return nil, err
	}
	o.rec.Emit(ctx, Action{Type: domain.EvPlanCreated, AgentID: assistantID, Entity: "request", EntityID: rs.req.ID,
		Payload: map[string]any{"request_id": rs.req.ID, "tasks": planTasks(tasks)},
		Text:    fmt.Sprintf("Plan creado con %d tareas", len(tasks))})
	for _, t := range tasks {
		o.rec.Emit(ctx, Action{Type: domain.EvTaskCreated, AgentID: t.AgentID, Entity: "task", EntityID: t.ID,
			Payload: map[string]any{"task": t, "assigned_reason": t.AssignedReason}})
		if t.AgentID != assistantID {
			tid := t.ID
			o.sendMessage(ctx, rs, assistantID, t.AgentID, "delegation", "Te asigno: "+t.Title, &tid)
		}
	}
	o.announceAssignments(ctx, rs, tasks) // chat-born requests: who got what and why, in plain language
	return tasks, nil
}

// runTask executes one task end to end. It is called by the scheduler.
func (o *Orchestrator) runTask(ctx context.Context, rs *run, t domain.Task) Outcome {
	if t.Helper != nil {
		out := o.runTaskLocked(ctx, rs, t)
		if out == OutcomeFailed && isHelperPart(t) { // a part stopped by the cap of its group is finished, not failed
			if cur, err := o.store.GetTask(context.WithoutCancel(ctx), o.org(ctx), t.ID); err == nil && cur.Status == domain.TaskDone {
				out = OutcomeDone
			}
		}
		o.helperAfterRun(ctx, t)
		return out
	}
	return o.runTaskLocked(ctx, rs, t)
}

func (o *Orchestrator) runTaskLocked(ctx context.Context, rs *run, t domain.Task) Outcome {
	// Lock per task so that a second instance never runs it twice.
	unlock, ok, err := o.locks.Lock(ctx, "task:"+t.ID, o.cfg.LockTTL)
	if err != nil {
		o.log.Warn("task lock unavailable, continuing without it", "task", t.ID, "err", err)
	} else if !ok {
		o.failTask(ctx, rs, t, errors.New("la tarea ya está siendo ejecutada por otro worker"))
		return OutcomeFailed
	} else {
		defer unlock()
	}

	for { // needs your help (help_flow.go): a task that asked a person waits for the answer, then runs again
		if out, handled := o.helpGate(ctx, rs, &t); handled {
			return out
		}
		out, asked := o.runTaskOnce(ctx, rs, t)
		if !asked {
			return out
		}
		if cur, err := o.store.GetTask(ctx, o.org(ctx), t.ID); err == nil {
			t = cur
		}
	}
}

// runTaskOnce is one run of a task: guards, budget, the runtime call, tools and completion. asked=true means the
// agent asked a person for help instead: the task is needs_input and runTask waits for the answer.
func (o *Orchestrator) runTaskOnce(ctx context.Context, rs *run, t domain.Task) (Outcome, bool) {
	if out, handled := o.officeGate(ctx, rs, t); handled { // taken out of the request's office before starting
		return out, false
	}
	if t.Helper != nil { // temporary helpers (helpers_run.go): stopped groups, the cap and the slots; the run itself is restricted below
		hctx, release, out, handled := o.helperEnter(ctx, rs, t)
		if handled {
			return out, false
		}
		defer release()
		ctx = hctx
	}
	if !o.admitTask(ctx, rs, t) {
		return OutcomeFailed, false // kill switch / pause never released before shutdown
	}
	if out, handled := o.delegationApproval(ctx, rs, t); handled {
		return out, false // the rule of the delegation asks a named approver first (delegation_hook.go)
	}
	if period, closed := o.sod.PlannedBlocked(ctx, t.ID); closed && !t.SignOff {
		o.rec.Audit(ctx, domain.AuditLog{Actor: "system", Action: "period.entry_blocked", Entity: "task", EntityID: t.ID, Details: map[string]any{"period": period}})
		o.blockTask(ctx, rs, t, "El periodo "+period+" ya está cerrado: no se preparan asientos en él. Una persona autorizada de finanzas debe reabrirlo primero.")
		return OutcomeBlocked, false
	}
	if t.SignOff {
		return o.signOffTask(ctx, rs, t), false // a person signs this step; no agent runs it (signoff.go)
	}
	if out, handled := o.projectGate(ctx, rs, t); handled {
		return out, false // project paused/cancelled, human gate or milestone (projects_hooks.go)
	}
	if cur, err := o.store.GetTask(ctx, o.org(ctx), t.ID); err == nil && cur.Status == domain.TaskPending && cur.AgentID != t.AgentID {
		t.AgentID, t.AssignedReason = cur.AgentID, cur.AssignedReason // reassigned by a human while it waited
	}
	agent, known := rs.agents[t.AgentID]
	if !known {
		agent, _ = o.store.GetAgent(ctx, o.org(ctx), t.AgentID)
	}
	if o.sod.IsExpenseAuditStep(ctx, t.ID) { // the audit of expenses is not done by whoever recorded them (fin_independence.go)
		// the company's internal auditor, when it has one, takes the audit; otherwise the agent of the step stays if it
		// is independent, else an independent agent of another area; else the step stops and says what to do
		alt, why, refused := "", "", false
		if agent.Role != AuditorRole {
			alt = o.sod.PickAuditor(ctx, t.ID, rs.agents)
		}
		if alt == "" {
			if ok, w := o.sod.Independent(ctx, t.ID, agent); !ok {
				refused, why = true, w
				alt = o.sod.PickIndependent(ctx, t.ID, rs.agents)
			}
		}
		if alt != "" || refused {
			if refused {
				o.rec.Audit(ctx, domain.AuditLog{Actor: "system", Action: "audit.independence_refused", Entity: "task", EntityID: t.ID,
					Details: map[string]any{"agent": agent.ID, "reassigned_to": alt, "on_behalf_of": rs.requestedBy}})
			}
			if alt == "" {
				o.blockTask(ctx, rs, t, why+" Asigna la revisión a auditoría interna o a un agente de otro departamento.")
				return OutcomeBlocked, false
			}
			agent = rs.agents[alt]
			t.AgentID = alt
			t.AssignedReason = "Auditoría independiente: no la hace quien registró los gastos."
			if err := o.store.UpdateTask(ctx, o.org(ctx), t); err != nil {
				o.log.Warn("update task", "err", err)
			}
		}
	}
	// Environments (envpin.go): the task runs ONE snapshot from start to end (a promotion that lands while it runs
	// does not change it halfway), and its tools reach the connections of its environment. It fails closed: when the
	// snapshot cannot be read, the draft is never the substitute.
	env := rs.env()
	pin, perr := o.pinOf(ctx, t.AgentID, env)
	if perr != nil {
		o.failTask(ctx, rs, t, perr)
		return OutcomeFailed, false
	}
	agent = o.applyCaps(ctx, applyPin(agent, pin), pin)
	if env == "" {
		env = EnvProduction
	}
	ctx = WithEnv(withPin(ctx, pin), env)
	// The trace of this execution (W3C): the runtime and the connectors receive it as traceparent, and the audit record carries the
	// same trace id; what decides along the way (policy, approvals) notes into the accumulator of the record (execrecord.go).
	acc := rs.execAcc(t.ID)
	acc.mu.Lock()
	acc.env, acc.fingerprint = env, fingerprintOf(agent)
	if pin != nil {
		acc.agentVersion = pin.Version
	}
	acc.mu.Unlock()
	ctx = withExec(tracectx.With(ctx, tracectx.ForRequest(rs.req.ID, t.ID)), acc)
	// Hold budget for the call first; a request/agent cap pauses here (visibly) until raised.
	res, err := o.reserveOrPause(ctx, rs, t.AgentID, t.ID, domain.UsageRunTask)
	if err != nil {
		if ctx.Err() != nil {
			return OutcomeFailed, false
		}
		o.failTask(ctx, rs, t, err)
		return OutcomeFailed, false
	}
	now := time.Now().UTC()
	t.Status, t.StartedAt = domain.TaskRunning, &now
	if err := o.store.UpdateTask(ctx, o.org(ctx), t); err != nil {
		res.Release()
		o.failTask(ctx, rs, t, err)
		return OutcomeFailed, false
	}
	tid := t.ID
	o.setState(ctx, t.AgentID, domain.StateWorking, t.Title, &tid, 10)
	o.rec.Emit(ctx, Action{Type: domain.EvTaskStarted, AgentID: t.AgentID, Entity: "task", EntityID: t.ID,
		Payload: map[string]any{"task": t}, Text: fmt.Sprintf("%s empezó: %s", agent.Name, t.Title)})
	o.emitMetrics(ctx)

	in := o.buildRunRequest(ctx, rs, t, agent)
	o.decorateRun(ctx, &in)
	pinRunProfile(ctx, &in, rs.style.Tone)
	if o.peopleDecisionKind(ctx, rs, t, agent) != "" {
		peopleDecisionNote(&in) // the agent only recommends
	}
	helperPart := isHelperPart(t)
	if helperPart { // the whole request of a part is rebuilt; no help flow, no vision of the request's attachments, no review
		in = o.sanitizeHelperRun(rs, agent, in)
	} else {
		o.helpContext(ctx, &in)
		// Vision: images the user attached to the chat message, read as the agent.
		o.firstPassImages(ctx, rs, &t, agent, &in)
	}
	spec := o.reviewSpecOf(ctx, t) // Q1: off (zero spec) unless the project enabled the review
	if helperPart {
		spec = ReviewSpec{} // the quality review only looks at the responsible's own result
	}
	if len(spec.Criteria) > 0 {
		in.Task.Acceptance = spec.Criteria
	} else {
		spec = ReviewSpec{}
	}
	// Live runtime: re-check the budget with the real payload BEFORE the call and tell the runtime how much it may cost.
	res, in.MaxCostUSD, err = o.sizeReservation(ctx, rs, t.AgentID, t.ID, domain.UsageRunTask, res, in)
	if err != nil {
		if ctx.Err() == nil {
			o.failTask(ctx, rs, t, err)
		}
		return OutcomeFailed, false
	}
	var resp RunTaskResponse
	attempt := 1
	for { // W2: task-level retry of transient runtime failures (recovery.go)
		acc.mu.Lock()
		acc.inputHash = inputHashOf(in)
		acc.mu.Unlock()
		cctx, endCall := o.beginInflight(ctx, t.ID)
		err = o.call(cctx, "run-task", func(c context.Context) (err error) {
			resp, err = o.rtRunTask(c, rs, "run-task", in)
			return err
		})
		restart := endCall()
		if restart && ctx.Err() == nil { // V2 "apply now": a human steer note replaces this call
			if err == nil { // it finished before the cancel took effect: its cost is real, record it
				o.recordUsage(ctx, rs, t.ID, t.AgentID, domain.UsageRunTask, resp.Usage, nil, res)
			} else {
				res.Release()
			}
			o.traceEvent(ctx, t.ID, "apply_now", map[string]any{"completed_before_cancel": err == nil})
			o.applyGuidance(ctx, &in)
			if !o.admitTask(ctx, rs, t) {
				return OutcomeFailed, false
			}
			next, rerr := o.reserveOrPause(ctx, rs, t.AgentID, t.ID, domain.UsageRunTask)
			if rerr != nil {
				if ctx.Err() == nil {
					o.failTask(ctx, rs, t, rerr)
				}
				return OutcomeFailed, false
			}
			res = next
			if res, in.MaxCostUSD, err = o.sizeReservation(ctx, rs, t.AgentID, t.ID, domain.UsageRunTask, res, in); err != nil {
				if ctx.Err() == nil {
					o.failTask(ctx, rs, t, err)
				}
				return OutcomeFailed, false
			}
			continue
		}
		if err == nil {
			break
		}
		res.Release() // a failed attempt holds no budget; its (zero) usage was never recorded
		if ctx.Err() != nil {
			return OutcomeFailed, false
		}
		if attempt >= max(1, o.cfg.TaskMaxAttempts) || !retryableTaskErr(err) {
			o.failTask(ctx, rs, t, err)
			return OutcomeFailed, false
		}
		next, out, ok := o.beginRetry(ctx, rs, t, attempt, err)
		if !ok {
			return out, false
		}
		o.applyGuidance(ctx, &in) // notes sent while it failed ride on the retry
		// The retry is a NEW call: size it from its real payload again and refresh the allowance sent to the
		// runtime, so a retry can never cross the cap the first attempt was checked against.
		if next, in.MaxCostUSD, err = o.sizeReservation(ctx, rs, t.AgentID, t.ID, domain.UsageRunTask, next, in); err != nil {
			if ctx.Err() == nil {
				o.failTask(ctx, rs, t, err)
			}
			return OutcomeFailed, false
		}
		res = next
		attempt++
	}
	o.recordUsage(ctx, rs, t.ID, t.AgentID, domain.UsageRunTask, resp.Usage, resp.ToolRequests, res)
	if resp.HelpRequest != nil && in.HelpAllowed { // the agent asks a person instead of inventing or failing
		return o.askForHelp(ctx, rs, t, agent, *resp.HelpRequest)
	}
	resp.Output.Normalize()
	if attempt > 1 {
		if resp.Output.Metrics == nil {
			resp.Output.Metrics = map[string]any{}
		}
		resp.Output.Metrics["attempts"] = attempt
	}
	resp = o.connectionReads(ctx, rs, &t, agent, in, resp)
	resp.Output.Normalize()
	o.checkEvidence(ctx, rs, t, in, &resp.Output) // B6: every cited source must be one the task really saw
	acc.mu.Lock()
	acc.sources = slices.Clone(resp.Output.Sources)
	acc.mu.Unlock()
	acc.noteTools(o.toolClass(ctx, agent), resp.ToolRequests)
	o.visionNotices(ctx, rs, t, agent, &resp.Output, resp.Notices)
	if agent.Role == AuditorRole {
		enforceAuditEvidence(&resp.Output) // never "verified" without evidence references
	}
	if spec.Mode != "" {
		var out Outcome
		var stop bool
		if resp, out, stop = o.qualityReview(ctx, rs, &t, agent, in, resp, spec); stop {
			return out, false
		}
	}
	if stop, notes := hiringOutputIssues(t.Title, t.Description, &resp.Output); stop != "" || len(notes) > 0 {
		resp.Output.Evidence = append(resp.Output.Evidence, notes...)
		if stop != "" { // never ask a candidate for their previous pay (fin_hiring.go)
			o.rec.Audit(ctx, domain.AuditLog{Actor: agent.ID, Action: "hiring.previous_salary_blocked", Entity: "task", EntityID: t.ID,
				Details: map[string]any{"on_behalf_of": rs.requestedBy, "where": "output"}})
			t.Output = &resp.Output
			o.blockTask(ctx, rs, t, stop)
			return OutcomeBlocked, false
		}
	}
	t.Output = &resp.Output
	o.setState(ctx, t.AgentID, domain.StateWorking, "Revisando resultados: "+t.Title, &tid, 60)

	o.handleConsults(ctx, rs, &t, agent, resp.Consults)
	// A decision about people waits for a person (peopledecision.go) BEFORE the tools run: what the agent asked to do
	// with the people (send the rejection, change the record) is not done until somebody signs.
	if kind := o.peopleDecisionKind(ctx, rs, t, agent); kind != "" {
		if out := o.peopleDecisionGate(ctx, rs, &t, agent, kind); out != OutcomeDone {
			return out, false
		}
	}
	if out := o.handleTools(ctx, rs, &t, agent, resp.ToolRequests); out != OutcomeDone {
		return out, false
	}
	if out := o.fixFailedWrites(ctx, rs, &t, agent, in); out != OutcomeDone {
		return out, false
	}
	return o.completeTask(ctx, rs, t, agent), false
}

// completeTask stores a finished task, remembers it and frees its agent.
func (o *Orchestrator) completeTask(ctx context.Context, rs *run, t domain.Task, agent domain.Agent) Outcome {
	tid := t.ID
	fin := time.Now().UTC()
	t.Status, t.FinishedAt = domain.TaskDone, &fin
	if files := o.peekTaskFiles(t.ID); len(files) > 0 && t.Output != nil { // the node shows what the task produced
		t.Output.Files = files[:min(len(files), 20)]
	}
	if err := o.store.UpdateTask(ctx, o.org(ctx), t); err != nil {
		o.failTask(ctx, rs, t, err)
		return OutcomeFailed
	}
	rs.mu.Lock()
	rs.done[t.ID] = t
	rs.mu.Unlock()
	if !isHelperPart(t) { // a helper leaves nothing behind but its result and the log: no memory
		if err := o.store.SetMemory(ctx, o.org(ctx), t.AgentID, domain.Memory{Scope: o.agentMemoryScope(ctx, t.AgentID), Key: "last_task", Value: t.Title + ": " + t.Output.Summary}); err != nil {
			o.log.Warn("set memory", "err", err)
		}
		if o.memSrc != nil {
			o.memSrc.RememberTask(ctx, o.org(ctx), t, rs.req.Text)
		}
	}
	o.setState(ctx, t.AgentID, domain.StateCompleted, "Completó: "+t.Title, &tid, 100)
	o.rec.Emit(ctx, Action{Type: domain.EvTaskCompleted, AgentID: t.AgentID, Entity: "task", EntityID: t.ID,
		Payload: map[string]any{"task": t}, Text: fmt.Sprintf("%s completó: %s", agent.Name, t.Title)})
	o.emitMetrics(ctx)
	o.chatTaskFiles(ctx, rs, t, agent)
	o.recordExecution(ctx, rs, t, "done")
	return OutcomeDone
}

func (o *Orchestrator) buildRunRequest(ctx context.Context, rs *run, t domain.Task, agent domain.Agent) RunTaskRequest {
	if isHelperPart(t) { // helpers_run.go: neutral persona, no memory, no recalled memories, no folder
		return o.buildHelperRunRequest(rs, t, agent)
	}
	rc := RunContext{RequestText: rs.req.Text, DependencyOutputs: []DependencyOutput{}, Memory: []MemoryEntry{}}
	var deps, others []domain.Task
	rs.mu.Lock()
	isDep := make(map[string]bool, len(t.DependsOn))
	for _, d := range t.DependsOn {
		isDep[d] = true
		if dt, ok := rs.done[d]; ok && dt.Output != nil {
			deps = append(deps, dt)
		}
	}
	for id, dt := range rs.done {
		if !isDep[id] && id != t.ID && dt.Output != nil {
			others = append(others, dt)
		}
	}
	rs.mu.Unlock()
	// W3: bounded dependency context and read-only project context.
	rc.DependencyOutputs, rc.DependencyOmitted = fitDependencies(deps, t.AgentID, o.cfg.depBudget())
	rc.ProjectContext = o.projectContext(ctx, rs, t, others)
	mem, err := o.store.ListMemory(ctx, o.org(ctx), t.AgentID)
	if err != nil {
		o.log.Warn("list memory", "err", err)
	}
	mem = o.scopedMemory(ctx, t.AgentID, mem) // only the memory of the office the request was asked from
	for _, m := range mem {
		rc.Memory = append(rc.Memory, MemoryEntry{Scope: m.Scope, Key: m.Key, Value: m.Value})
	}
	recalled := o.recallFor(ctx, rs, t)
	if note, ok := o.goalNote(ctx, rs, t.AgentID); ok { // F1: the goal first, so the memory budget never drops it
		recalled = append([]RecalledMemory{note}, recalled...)
	}
	if note, ok := rs.debateNoteFor(t.ID); ok { // B5: the team debate, as untrusted recalled data
		recalled = append(recalled, note)
	}
	return RunTaskRequest{
		Company:     o.companyName(ctx),
		HouseRules:  o.houseRulesFor(ctx, agent.ID),
		CodeAutoRun: o.codeAutoRunHint(ctx, agent),
		Recalled:    recalled,
		Task:        RunTaskInfo{ID: t.ID, Title: t.Title, Description: t.Description, AgentID: t.AgentID},
		Agent:       RunAgentInfo{ID: agent.ID, Name: agent.Name, Role: agent.Role, Title: agent.Title, Persona: agent.Persona, Responsibilities: agent.Responsibilities, Tools: agent.Tools, Area: areaOf(agent.Role, rs.style.Locale)},
		Context:     rc,
		Locale:      rs.style.Locale,
		Tone:        rs.style.ToneFor(t.AgentID),
		Workspace:   o.workspaceFor(ctx, rs, agent),
		Skills:      o.skillsFor(ctx, agent.ID),
		Sources:     o.sourcesFor(ctx, agent.ID),
	}
}

// handleConsults performs agent-to-agent consultations requested by a task.
func (o *Orchestrator) handleConsults(ctx context.Context, rs *run, t *domain.Task, from domain.Agent, consults []ConsultRequestItem) {
	for _, c := range consults {
		to, ok := rs.agents[c.ToAgentID]
		if !ok || to.ID == from.ID {
			o.rec.Audit(ctx, domain.AuditLog{Actor: from.ID, Action: "consult.rejected", Entity: "task", EntityID: t.ID, Details: map[string]any{"to": c.ToAgentID}})
			continue
		}
		if t.Depth+1 > o.cfg.MaxDepth {
			o.rec.Audit(ctx, domain.AuditLog{Actor: from.ID, Action: "delegation.depth_exceeded", Entity: "task", EntityID: t.ID,
				Details: map[string]any{"to": to.ID, "depth": t.Depth + 1, "max": o.cfg.MaxDepth}})
			continue
		}
		if _, derr := o.enforceDelegation(ctx, from.ID, rs.agents, to.ID, "task", t.ID, true); derr != nil { // agent to agent (delegation_hook.go)
			o.rec.Audit(ctx, domain.AuditLog{Actor: from.ID, Action: "consult.rejected", Entity: "task", EntityID: t.ID, Details: map[string]any{"to": to.ID, "reason": "delegation"}})
			continue
		}
		rs.touch(to.ID)
		tid := t.ID
		prev, _ := o.store.GetAgent(ctx, o.org(ctx), to.ID)
		o.sendMessage(ctx, rs, from.ID, to.ID, "consult", c.Question, &tid)
		o.setState(ctx, from.ID, domain.StateTalking, "Consultando a "+to.Name, &tid, 65)
		o.setState(ctx, to.ID, domain.StateTalking, "Respondiendo a "+from.Name, prev.CurrentTaskID, prev.Progress)

		var ans ConsultResponse
		creq := ConsultRequest{FromAgentID: from.ID, ToAgentID: to.ID, Question: c.Question,
			Locale: rs.style.Locale, Tone: rs.style.ToneFor(to.ID),
			Context: fmt.Sprintf("Solicitud: %s\nTarea: %s\nResumen parcial: %s", rs.req.Text, t.Title, t.Output.Summary)}
		cres, err := o.reserveOrPause(ctx, rs, to.ID, t.ID, domain.UsageConsult)
		if err == nil {
			cres, creq.MaxCostUSD, err = o.sizeReservation(ctx, rs, to.ID, t.ID, domain.UsageConsult, cres, creq)
		}
		if err == nil {
			err = o.call(ctx, "consult", func(cc context.Context) (err error) {
				ans, err = o.rt.Consult(cc, creq)
				return err
			})
		}
		if err == nil {
			o.recordUsage(ctx, rs, t.ID, to.ID, domain.UsageConsult, ans.Usage, nil, cres)
			o.sendMessage(ctx, rs, to.ID, from.ID, "answer", ans.Answer, &tid)
			t.Output.Evidence = append(t.Output.Evidence, fmt.Sprintf("Consulta a %s: %s", to.Name, ans.Answer))
		} else if ctx.Err() == nil {
			cres.Release()
			cf, phrase := o.describe(ctx, "consult", err)
			o.reportFailure(ctx, to.ID, cf, fmt.Sprintf("la consulta de %s a %s falló: %s", from.Name, to.Name, phrase))
		}
		o.setState(ctx, from.ID, domain.StateWorking, "Revisando resultados: "+t.Title, &tid, 70)
		restore := prev.State
		if restore == domain.StateTalking || restore == domain.StateCompleted {
			restore = domain.StateIdle
		}
		o.setState(ctx, to.ID, restore, prev.Activity, prev.CurrentTaskID, prev.Progress)
	}
}

// needsApproval is the baseline rule every organization gets (high runtime
// risk, the APPROVAL_ACTIONS list, suggest/approve_each autonomy). With a
// PolicyService installed it is its floor: the organization rules can only add
// to it.
func (o *Orchestrator) needsApproval(a domain.Agent, tr ToolRequest) bool {
	return strings.EqualFold(tr.Risk, "high") || o.cfg.ApprovalActions[tr.Action] ||
		a.Autonomy == "suggest" || a.Autonomy == "approve_each"
}

// SetPolicy installs the policy service (internal/policy engine plus the
// organization rules). Without it the baseline rule decides, as before.
func (o *Orchestrator) SetPolicy(p *PolicyService) { o.policy = p }

// SetSoD installs the matrix of incompatible functions and the lock of closed periods (nil disables them).
func (o *Orchestrator) SetSoD(s *SoD) {
	o.sod = s
	if s == nil {
		o.approvals.SetDutyGuard(nil)
		return
	}
	o.approvals.SetDutyGuard(s)
}

// SetStanding installs the standing per-project approvals (nil disables them).
func (o *Orchestrator) SetStanding(s *StandingService) { o.standing = s }

// markStanding tags an approval with the tool and project it is about, decides
// whether the approver may choose "always allow this in the project" and, when
// a live standing approval already covers it, returns that one. Never for
// code.run, external or irreversible actions (StandingEligibility).
func (o *Orchestrator) markStanding(ctx context.Context, rs *run, ap *domain.Approval, agent domain.Agent, tool, rule string) (StandingApproval, bool) {
	ap.Tool = strings.ToLower(tool)
	if o.standing == nil {
		return StandingApproval{}, false
	}
	res, ok := o.conn.gate.(ProjectResolver)
	if !ok {
		return StandingApproval{}, false
	}
	pid, active := res.ProjectOfRequest(ctx, o.org(ctx), rs.req.ID)
	if pid == "" || !active {
		return StandingApproval{}, false
	}
	ap.ProjectID = pid
	if ok, _ := StandingEligibility(ap.Tool, ap.Action, ap.Risk, rule, ap.RequiredApprovals, ap.RequiredRole); !ok {
		return StandingApproval{}, false
	}
	ap.StandingEligible = true
	return o.standing.Match(ctx, pid, agent.ID, ap.Tool, ap.Action, ap.Risk, rule, ap.RequiredApprovals, ap.RequiredRole)
}

func (o *Orchestrator) routeOf(ctx context.Context, agent domain.Agent, tr ToolRequest) GatewayRoute {
	if o.conn.gw == nil {
		return RouteNone
	}
	return o.conn.gw.Route(ctx, o.org(ctx), agent.ID, tr.Tool, tr.Action)
}

func (o *Orchestrator) policyInput(rs *run, agent domain.Agent, tr ToolRequest) PolicyInput {
	return PolicyInput{Agent: agent, Tool: tr.Tool, Action: tr.Action, Args: tr.Args, Risk: tr.Risk, RequestedBy: rs.requestedBy}
}

// decideTool asks the policy layer about a tool request and audits the
// decision (metadata only: never the arguments).
func (o *Orchestrator) decideTool(ctx context.Context, rs *run, t *domain.Task, agent domain.Agent, tr ToolRequest) PolicyVerdict {
	if period, closed := o.sod.ToolBlocked(ctx, tr); closed { // a closed period takes no new entries until it is reopened
		v := PolicyVerdict{Effect: string(policy.EffectDeny), RuleID: "period.closed", Reason: "el periodo " + period + " está cerrado", Source: "engine", RequiredApprovals: 1}
		o.rec.Audit(ctx, domain.AuditLog{Actor: agent.ID, Action: "period.entry_blocked", Entity: "task", EntityID: t.ID,
			Details: map[string]any{"tool": tr.Tool, "action": tr.Action, "period": period, "on_behalf_of": rs.requestedBy}})
		return v
	}
	// Controls of collections, onboarding, hiring (fin_guard.go): they judge what the request does, not the tool.
	fd := o.sod.FinGuard(ctx, agent, tr)
	if fd.denied() {
		o.rec.Audit(ctx, domain.AuditLog{Actor: agent.ID, Action: "controls.denied", Entity: "task", EntityID: t.ID,
			Details: map[string]any{"tool": tr.Tool, "action": tr.Action, "rule_id": fd.RuleID, "on_behalf_of": rs.requestedBy}})
		return fd.apply(PolicyVerdict{})
	}
	v := fd.apply(o.decideToolRules(ctx, rs, t, agent, tr))
	if fd.needsApproval() {
		o.rec.Audit(ctx, domain.AuditLog{Actor: agent.ID, Action: "controls.approval_required", Entity: "task", EntityID: t.ID,
			Details: map[string]any{"tool": tr.Tool, "action": tr.Action, "rule_id": fd.RuleID, "on_behalf_of": rs.requestedBy}})
	}
	if !v.Denied() {
		o.sod.NoteTool(ctx, rs.requestedBy, tr, t.ID) // what this person does, for the approvals of other requests
		o.sod.NoteExpenseTool(ctx, agent, tr)         // which agent and department recorded expenses (independence of the audit)
	}
	return v
}

func (o *Orchestrator) decideToolRules(ctx context.Context, rs *run, t *domain.Task, agent domain.Agent, tr ToolRequest) PolicyVerdict {
	if o.policy == nil {
		v := PolicyVerdict{Effect: "allow", RequiredApprovals: 1, Source: "baseline", Autonomy: agent.Autonomy}
		if o.needsApproval(agent, tr) {
			v.Effect, v.RuleID = "require_approval", "baseline"
		}
		o.traceEvent(ctx, t.ID, "tool_decision", map[string]any{"tool": tr.Tool, "action": tr.Action, "effect": v.Effect, "rule_id": v.RuleID})
		return v
	}
	in := o.policyInput(rs, agent, tr)
	in.TaskID = t.ID
	v := o.policy.Decide(ctx, in)
	o.traceEvent(ctx, t.ID, "tool_decision", map[string]any{"tool": tr.Tool, "action": tr.Action, "effect": v.Effect, "rule_id": v.RuleID, "reason": v.Reason})
	o.rec.Audit(ctx, domain.AuditLog{Actor: agent.ID, Action: "policy.decision", Entity: "task", EntityID: t.ID, Details: map[string]any{
		"tool": tr.Tool, "action": tr.Action, "risk": tr.Risk, "effect": v.Effect, "rule_id": v.RuleID, "reason": v.Reason, "source": v.Source,
		"trace": v.Trace, "required_role": v.RequiredRole, "required_approvals": v.RequiredApprovals, "autonomy": v.Autonomy,
		"args_hash": v.ArgsHash, "amount": v.Amount, "on_behalf_of": rs.requestedBy}})
	return v
}

// policyDenied records a denied tool request and tells the task about it.
func (o *Orchestrator) policyDenied(ctx context.Context, t *domain.Task, agent domain.Agent, tr ToolRequest, v PolicyVerdict, simulated bool) {
	d := map[string]any{"tool": tr.Tool, "action": tr.Action, "reason": "policy:" + v.RuleID}
	if simulated {
		d["simulated"] = true
	}
	o.rec.Audit(ctx, domain.AuditLog{Actor: agent.ID, Action: "tool.denied", Entity: "task", EntityID: t.ID, Details: d})
	execFrom(ctx).decide(tr.Tool, tr.Action, "deny")
	if t.Output != nil {
		if v.Source == finSource && v.Reason != "" { // a control of collections, onboarding or hiring: its reason is already plain words
			t.Output.Evidence = append(t.Output.Evidence, fmt.Sprintf("Acción %s.%s no realizada: %s", tr.Tool, tr.Action, v.Reason))
		} else {
			t.Output.Evidence = append(t.Output.Evidence, fmt.Sprintf("Acción %s.%s denegada por política (%s)", tr.Tool, tr.Action, v.RuleID))
		}
	}
}

// governApproval copies the governance requirements of the verdict into the approval.
func governApproval(ap *domain.Approval, rs *run, v PolicyVerdict) {
	ap.RequiredApprovals, ap.RequiredRole, ap.NoSelfApproval, ap.PolicyRule = max(v.RequiredApprovals, 1), v.RequiredRole, v.NoSelfApproval, v.RuleID
	ap.ApproverKind, ap.ApproverRef, ap.DeadlineHours = v.ApproverKind, v.ApproverRef, v.DeadlineHours
	ap.Chain = v.Chain
	ap.RequestedBy = rs.requestedBy
}

func approverIDs(ap domain.Approval) []string {
	out := make([]string, 0, len(ap.Decisions))
	for _, d := range ap.Decisions {
		out = append(out, d.By)
	}
	return out
}

// handleTools applies the approval policy to the runtime's tool requests.
// Phase 1 has no real tools: approved/allowed actions are recorded as executed.
func (o *Orchestrator) handleTools(ctx context.Context, rs *run, t *domain.Task, agent domain.Agent, reqs []ToolRequest) Outcome {
	if isHelperPart(*t) { // a helper never asks for approvals or acts: only whitelisted reads reach the loop below
		reqs = o.helperFilterTools(ctx, *t, agent, reqs)
	}
	return o.handleToolsFrom(ctx, rs, t, agent, reqs, 0)
}

// handleToolsFrom handles reqs[start:] (a resumed task skips the tool requests
// handled before the restart).
func (o *Orchestrator) handleToolsFrom(ctx context.Context, rs *run, t *domain.Task, agent domain.Agent, reqs []ToolRequest, start int) Outcome {
	for i := start; i < len(reqs); i++ {
		tr := reqs[i]
		if isWebTool(tr) { // a read served between turns by webReads; it is never an action
			execFrom(ctx).decide(tr.Tool, tr.Action, "allow")
			o.webSkipped(ctx, t, agent, tr)
			continue
		}
		if isExtTool(tr) { // served between turns by extReads, with its own approvals
			execFrom(ctx).decide(tr.Tool, tr.Action, "allow")
			continue
		}
		// B9 rehearsal: every side-effect request is recorded as "would have done"
		// and not executed (no approval is asked either). Reads keep their path.
		if scope := o.rehearsalScope(ctx, rs, agent); scope != "" {
			if route := o.routeOf(ctx, agent, tr); isCodeRun(tr) || route == RouteWrite || (route == RouteNone && o.rehearsalSideEffect(tr)) {
				o.rehearseTool(ctx, rs, t, agent, tr, route, scope)
				execFrom(ctx).decide(tr.Tool, tr.Action, "rehearsed")
				continue
			}
		}
		if isCodeRun(tr) { // never auto-approved: see code_flow.go
			if out := o.handleCodeRun(ctx, rs, t, agent, tr, i, reqs); out != OutcomeDone {
				return out
			}
			continue
		}
		route := o.routeOf(ctx, agent, tr)
		if route == RouteRead {
			execFrom(ctx).decide(tr.Tool, tr.Action, "allow")
			// Reads never need approval; the gateway skips the ones that survived the read rounds.
			if _, out := o.gatewayTool(ctx, rs, t, agent, tr, PolicyVerdict{}, nil); out != OutcomeDone {
				return out
			}
			continue
		}
		if route == RouteNone && o.legacyBlocked(ctx, rs, t, agent, tr) {
			execFrom(ctx).decide(tr.Tool, tr.Action, "deny")
			continue
		}
		pv := o.decideTool(ctx, rs, t, agent, tr)
		if pv.Denied() {
			o.policyDenied(ctx, t, agent, tr, pv, route == RouteNone)
			continue
		}
		if route != RouteNone {
			// Durable point of a gateway action: its approval card and what the task
			// still has to do survive a restart.
			idx := i
			onPending := func(apID string, p GatewayPending) { o.saveCheckpoint(ctx, rs, *t, reqs, idx, apID, &p) }
			if _, out := o.gatewayTool(ctx, rs, t, agent, tr, pv, onPending); out != OutcomeDone {
				return out
			}
			continue
		}
		if !pv.NeedsApproval() {
			if o.policy != nil {
				if rv := o.policy.Reserve(ctx, o.policyInput(rs, agent, tr)); rv.Denied() {
					o.policyDenied(ctx, t, agent, tr, rv, true)
					continue
				}
			}
			o.rec.Audit(ctx, domain.AuditLog{Actor: agent.ID, Action: "tool.executed", Entity: "task", EntityID: t.ID,
				Details: map[string]any{"tool": tr.Tool, "action": tr.Action, "risk": tr.Risk, "arg_keys": argKeys(tr.Args), "simulated": true}})
			execFrom(ctx).decide(tr.Tool, tr.Action, "allow")
			continue
		}
		risk := strings.ToLower(tr.Risk)
		if risk != "low" && risk != "medium" && risk != "high" {
			risk = "medium"
		}
		execFrom(ctx).decide(tr.Tool, tr.Action, "require_approval")
		apTitle, apDetails := approvalTextIn(rs.style.Locale, tr, t.Title) // readable: never JSON (QA 2026-11-29)
		ap := domain.Approval{TaskID: t.ID, AgentID: agent.ID, Action: tr.Action, Risk: risk, Title: apTitle, Details: apDetails}
		governApproval(&ap, rs, pv)
		standing, hasStanding := o.markStanding(ctx, rs, &ap, agent, tr.Tool, pv.RuleID)
		t.Status = domain.TaskAwaitingApproval
		if err := o.store.UpdateTask(ctx, o.org(ctx), *t); err != nil {
			o.failTask(ctx, rs, *t, err)
			return OutcomeFailed
		}
		var ch <-chan domain.Approval
		var err error
		if hasStanding {
			ap, ch, err = o.approvals.RequestAuto(ctx, ap, standing.ID)
			if err == nil {
				o.standing.Used(ctx, standing, ap.ID, t.ID)
			}
		} else {
			ap, ch, err = o.approvals.Request(ctx, ap)
		}
		if err != nil {
			o.failTask(ctx, rs, *t, err)
			return OutcomeFailed
		}
		// Durable point: what the task still has to do survives a restart.
		o.saveCheckpoint(ctx, rs, *t, reqs, i, ap.ID, nil)
		if out := o.waitToolApproval(ctx, rs, t, agent, tr, ap, ch, o.approvals.Deadline(ap)); out != OutcomeDone {
			return out
		}
	}
	return OutcomeDone
}

// waitToolApproval waits for the human decision on a (simulated) tool action
// and records its execution once approved. It is also the resume point of a
// task interrupted by a restart, which keeps the approval's original deadline.
func (o *Orchestrator) waitToolApproval(ctx context.Context, rs *run, t *domain.Task, agent domain.Agent, tr ToolRequest, ap domain.Approval, ch <-chan domain.Approval, deadline time.Time) Outcome {
	tid := t.ID
	{
		o.setRequestStatus(ctx, rs, domain.RequestAwaitingApproval)
		o.setState(ctx, agent.ID, domain.StateAwaitingApproval, "Esperando aprobación: "+ap.Title, &tid, 80)
		o.emitMetrics(ctx)
		resume := YieldSlot(ctx) // a task waiting for a human does not hold a scheduler slot
		res, err := o.awaitApproval(ctx, rs, ch, ap, deadline)
		resume()
		if err != nil {
			return OutcomeFailed // cancelled
		}
		o.setRequestStatus(ctx, rs, domain.RequestRunning)
		approved := res.Status == domain.ApprovalApproved
		o.traceEvent(ctx, t.ID, "approval", map[string]any{"tool": tr.Tool, "action": tr.Action, "approval_id": res.ID, "status": string(res.Status)})
		if approved && o.policy != nil {
			// The rules may have changed while the approval waited: re-validate.
			if rv := o.policy.Recheck(ctx, o.policyInput(rs, agent, tr), res.ID, approverIDs(res)); rv.Denied() {
				approved = false
				o.policyDenied(ctx, t, agent, tr, rv, true)
			}
		}
		if !approved {
			fin := time.Now().UTC()
			t.Status, t.FinishedAt = domain.TaskBlocked, &fin
			if err := o.store.UpdateTask(ctx, o.org(ctx), *t); err != nil {
				o.log.Warn("update task", "err", err)
			}
			o.setState(ctx, agent.ID, domain.StateBlocked, "Acción rechazada: "+ap.Title, &tid, 80)
			o.rec.Emit(ctx, Action{Type: domain.EvTaskBlocked, AgentID: agent.ID, Entity: "task", EntityID: t.ID,
				Payload: map[string]any{"task": *t}, Text: fmt.Sprintf("Tarea bloqueada (aprobación rechazada): %s", t.Title)})
			o.emitMetrics(ctx)
			o.approvalExpired(ctx, *t, res)
			o.recordExecution(ctx, rs, *t, "blocked")
			return OutcomeBlocked
		}
		t.Status = domain.TaskRunning
		if scope := o.rehearsalScope(ctx, rs, agent); scope != "" {
			// B9: the agent (or request) went into rehearsal while the approval waited:
			// the approval never overrides a rehearsal. Recorded, not executed.
			o.rehearseTool(ctx, rs, t, agent, tr, RouteNone, scope)
			o.setState(ctx, agent.ID, domain.StateWorking, "Probando sin enviar, finalizando: "+t.Title, &tid, 90)
			return OutcomeDone
		}
		// At most once: mark the checkpoint before recording the execution, so a
		// restart in between never executes the approved action a second time,
		// and claim the approval id in the execution ledger (any process).
		o.markExecuted(ctx, t.ID, res.ID)
		if ok, why := o.claimExecution(ctx, *t, res.ID, tr, argsHashOf(tr)); !ok {
			o.rec.Audit(ctx, domain.AuditLog{Actor: agent.ID, Action: "tool.execution_skipped", Entity: "task", EntityID: t.ID,
				Details: map[string]any{"tool": tr.Tool, "action": tr.Action, "approval_id": res.ID, "reason": why, "simulated": true}})
		} else {
			o.rec.Audit(ctx, domain.AuditLog{Actor: agent.ID, Action: "tool.executed", Entity: "task", EntityID: t.ID,
				Details: map[string]any{"tool": tr.Tool, "action": tr.Action, "arg_keys": argKeys(tr.Args), "approval_id": res.ID, "approvers": approverIDs(res), "simulated": true}})
			o.finishExecution(ctx, res.ID, "simulated")
		}
		o.setState(ctx, agent.ID, domain.StateWorking, "Acción aprobada, finalizando: "+t.Title, &tid, 90)
	}
	return OutcomeDone
}

func (o *Orchestrator) failTask(ctx context.Context, rs *run, t domain.Task, cause error) {
	if ctx.Err() != nil && errors.Is(context.Cause(ctx), errStallRecover) {
		return // a person is recovering this stalled task: supervise re-runs or blocks it (watchdog_exec.go)
	}
	if errors.Is(cause, errBudget) && isHelperPart(t) && o.helperCapStopped(ctx, t) {
		o.helperSkipPart(ctx, rs, t, "tope de gasto alcanzado") // the cap of the helpers, not of the company: the part is simply not done
		return
	}
	if errors.Is(cause, errBudget) {
		o.stopForBudget(ctx, rs, t)
		return
	}
	f, phrase := o.describe(ctx, "failTask", cause)
	if f.Stops { // permanent (key, balance, model, policy, call cap): blocked with one notice per request
		o.stopTask(ctx, rs, t, f, phrase)
		return
	}
	fin := time.Now().UTC()
	t.Status, t.FinishedAt = domain.TaskFailed, &fin
	defer o.recordExecution(ctx, rs, t, "failed")
	if err := o.store.UpdateTask(context.WithoutCancel(ctx), o.org(ctx), t); err != nil {
		o.log.Warn("update task", "err", err)
	}
	tid := t.ID
	o.setState(ctx, t.AgentID, domain.StateError, "Error: "+truncate(phrase, 120), &tid, 0)
	o.reportFailure(ctx, t.AgentID, f, fmt.Sprintf("la tarea %q falló: %s", t.Title, phrase))
	o.rec.Emit(ctx, Action{Type: domain.EvTaskFailed, AgentID: t.AgentID, Entity: "task", EntityID: t.ID,
		Payload: map[string]any{"task": t, "error": truncate(phrase, 300), "code": f.Code, "ref": f.Ref, "key_source": f.KeySource}, Text: fmt.Sprintf("Tarea fallida: %s", t.Title)})
	o.emitMetrics(ctx)
	if o.initiative != nil { // proactive suggestion only; a person decides (initiative.go)
		o.initiative.TaskFailed(ctx, t, Phrased(f, phrase)) // the phrase, never the raw error
	}
}

// SetInitiative installs the proactive-suggestion hook (nil removes it).
func (o *Orchestrator) SetInitiative(r InitiativeRaiser) { o.initiative = r }

// stopForBudget stops a task that never ran because the organization budget is
// exhausted: it did not fail (nothing was tried), it is blocked, and only the
// first one of the run tells the user. Live, a large project otherwise showed
// 98 "failed" tasks and 98 error messages for one cause.
func (o *Orchestrator) stopForBudget(ctx context.Context, rs *run, t domain.Task) {
	f := Classify(errBudget)
	o.stopTask(ctx, rs, t, f, Phrase(f, o.loadStyle(ctx).Locale))
}

// stopTask blocks a task that could not run for a reason a person must fix
// (budget, provider without balance): one message per run, not one per task.
func (o *Orchestrator) stopTask(ctx context.Context, rs *run, t domain.Task, f Failure, message string) {
	reason := f.Code
	fin := time.Now().UTC()
	t.Status, t.FinishedAt = domain.TaskBlocked, &fin
	defer o.recordExecution(ctx, rs, t, "blocked")
	if err := o.store.UpdateTask(context.WithoutCancel(ctx), o.org(ctx), t); err != nil {
		o.log.Warn("update task", "err", err)
	}
	o.setState(ctx, t.AgentID, domain.StateIdle, "", nil, 0)
	if rs == nil || !rs.budgetOut.Swap(true) {
		o.noticeStop(ctx, t.AgentID, f, message)
	}
	o.rec.Emit(ctx, Action{Type: domain.EvTaskBlocked, AgentID: t.AgentID, Entity: "task", EntityID: t.ID,
		Payload: map[string]any{"task": t, "reason": reason, "code": f.Code, "ref": f.Ref}, Text: fmt.Sprintf("Tarea en espera (%s): %s", reason, t.Title)})
	o.emitMetrics(ctx)
}

func (o *Orchestrator) skipTask(ctx context.Context, rs *run, t domain.Task) {
	if ctx.Err() != nil {
		return
	}
	fin := time.Now().UTC()
	t.Status, t.FinishedAt = domain.TaskBlocked, &fin
	by := ""
	if rs != nil {
		by = rs.omittedBy(t.ID)
	}
	if by != "" { // a person skipped a task this one depends on: left undone on purpose, not broken
		t.Output = omittedOutput(by)
	}
	if err := o.store.UpdateTask(ctx, o.org(ctx), t); err != nil {
		o.log.Warn("update task", "err", err)
	}
	if by != "" {
		o.rec.Emit(ctx, Action{Type: domain.EvTaskBlocked, AgentID: t.AgentID, Entity: "task", EntityID: t.ID,
			Payload: map[string]any{"task": t, "reason": "omitted"}, Text: fmt.Sprintf("Tarea omitida (dependía de %s): %s", by, t.Title)})
		o.emitMetrics(ctx)
		return
	}
	o.rec.Emit(ctx, Action{Type: domain.EvTaskBlocked, AgentID: t.AgentID, Entity: "task", EntityID: t.ID,
		Payload: map[string]any{"task": t}, Text: fmt.Sprintf("Tarea bloqueada por dependencias: %s", t.Title)})
	o.emitMetrics(ctx)
}

// failRequest marks the request failed and makes the failure visible.
func (o *Orchestrator) failRequest(ctx context.Context, rs *run, agentID, what string, cause error) {
	if ctx.Err() != nil {
		return
	}
	f, phrase := o.describe(ctx, "failRequest", cause)
	o.setRequestStatus(ctx, rs, domain.RequestFailed)
	o.setState(ctx, agentID, domain.StateError, what, nil, 0)
	if f.Stops { // key, balance, model or budget: the same single notice as a blocked task (once per request)
		if !rs.budgetOut.Swap(true) {
			o.noticeStop(ctx, agentID, f, phrase)
		}
	} else if !rs.budgetOut.Load() { // a stop notice already told the person why: the follow-up failure adds none
		o.reportFailure(ctx, agentID, f, fmt.Sprintf("%s: %s", what, phrase))
	}
	o.sendMessage(ctx, rs, "system", "user", "chat", fmt.Sprintf("%s: %s", what, phrase), nil)
	o.chatEchoFailure(ctx, rs, what, cause)
	// E0: the person who asked is told (push), nobody else
	o.rec.Emit(ctx, Action{Type: domain.EvRequestFailed, Entity: "request", EntityID: rs.req.ID, SkipAudit: true,
		Payload: map[string]any{"request_id": rs.req.ID, "requested_by": PersonID(rs.requestedBy)}})
	o.emitMetrics(ctx)
}

// reportFailure is reportError with the failure's code and reference in the event; msg must already be the
// person-safe phrase (never an error's text).
func (o *Orchestrator) reportFailure(ctx context.Context, agentID string, f Failure, msg string) {
	o.log.Warn("orchestrator error", "agent", agentID, "msg", msg, "code", f.Code, "ref", f.Ref)
	p := map[string]any{"agent_id": agentID, "message": msg}
	if f.Code != "" {
		p["code"], p["ref"] = f.Code, f.Ref
	}
	o.rec.Emit(ctx, Action{Type: domain.EvError, AgentID: agentID, Entity: "agent", EntityID: agentID,
		Payload: p, Text: "Error: " + truncate(msg, 140)})
}

// describe classifies cause in the organization's language and logs the raw text once with its reference.
func (o *Orchestrator) describe(ctx context.Context, where string, cause error) (Failure, string) {
	return Describe(o.log, where, cause, o.loadStyle(ctx).Locale)
}

// noticeStop tells the person why work stopped: the error message, the balance banner or the key banner.
func (o *Orchestrator) noticeStop(ctx context.Context, agentID string, f Failure, message string) {
	o.reportFailure(ctx, agentID, f, message)
	payload := map[string]any{"reason": f.Code, "code": f.Code, "key_source": f.KeySource, "ref": f.Ref}
	switch f.Code {
	case FailNoBalance:
		o.rec.Emit(ctx, Action{Type: EvProviderNoBalance, AgentID: agentID, Entity: "org", EntityID: o.org(ctx), Payload: payload, Text: message})
	case FailAuth, FailModelNotFound, FailNoAllowed:
		o.rec.Emit(ctx, Action{Type: EvProviderAuthFailed, AgentID: agentID, Entity: "org", EntityID: o.org(ctx), Payload: payload, Text: message})
	}
}

func (o *Orchestrator) setRequestStatus(ctx context.Context, rs *run, st domain.RequestStatus) {
	if st != domain.RequestCancelled && o.requestCancelled(rs.req.ID) {
		return // a person cancelled it: a run that was stopping never moves it out of that state
	}
	rs.mu.Lock()
	prev := rs.req.Status
	rs.req.Status = st
	r := rs.req
	rs.mu.Unlock()
	if err := o.store.UpdateRequest(context.WithoutCancel(ctx), o.org(ctx), r); err != nil {
		o.log.Warn("update request", "err", err)
	}
	if prev != st && (isCostGate(st) || isCostGate(prev)) {
		o.rec.Emit(ctx, Action{Type: domain.EvRequestStatus, Entity: "request", EntityID: r.ID, SkipAudit: true,
			Payload: map[string]any{"request_id": r.ID, "status": st}})
	}
	o.rec.Audit(ctx, domain.AuditLog{Actor: "system", Action: "request.status." + string(st), Entity: "request", EntityID: r.ID})
}

// setState records what an agent is doing. One agent can work on tasks of
// several requests at once and its state is a single slot: a task of another
// request finishing (or the release at the end of its request) must not hide
// that the agent is waiting on a human for a still-pending approval. Live and
// under load, request B's "completed"/"Disponible" overwrote request A's
// "awaiting approval" and the agent showed idle with an approval open.
func (o *Orchestrator) setState(ctx context.Context, agentID string, st domain.AgentState, activity string, taskID *string, progress int) {
	ctx = context.WithoutCancel(ctx)
	org := o.org(ctx)
	mu, _ := o.stateMu.LoadOrStore(org+"|"+agentID, &sync.Mutex{})
	mu.(*sync.Mutex).Lock()
	defer mu.(*sync.Mutex).Unlock()
	if st != domain.StateAwaitingApproval && st != domain.StateError && o.awaitingOtherTask(ctx, org, agentID, taskID) {
		return
	}
	if err := o.store.UpdateAgentState(ctx, org, agentID, st, activity, taskID, progress); err != nil {
		o.log.Warn("update agent state", "agent", agentID, "err", err)
	}
	o.rec.Emit(ctx, Action{Type: domain.EvAgentState, AgentID: agentID, SkipAudit: true,
		Payload: map[string]any{"agent_id": agentID, "state": st, "activity": activity, "task_id": taskID, "progress": progress}})
}

// awaitingOtherTask says whether the agent is waiting on a human for a task
// other than taskID whose approval is still pending (its state must stay).
func (o *Orchestrator) awaitingOtherTask(ctx context.Context, org, agentID string, taskID *string) bool {
	a, err := o.store.GetAgent(ctx, org, agentID)
	if err != nil || a.State != domain.StateAwaitingApproval || a.CurrentTaskID == nil {
		return false
	}
	if taskID != nil && *taskID == *a.CurrentTaskID {
		return false // the same task moves on (approved, rejected, expired)
	}
	ps, err := o.store.ListApprovals(ctx, org, string(domain.ApprovalPending))
	if err != nil {
		return false
	}
	for _, p := range ps {
		if p.TaskID == *a.CurrentTaskID {
			return true
		}
	}
	return false
}

// releaseAgents returns involved agents to idle once the request is over.
func (o *Orchestrator) releaseAgents(ctx context.Context, rs *run) {
	if o.cfg.IdleDelay > 0 {
		select {
		case <-time.After(o.cfg.IdleDelay):
		case <-ctx.Done():
		}
	}
	if ctx.Err() != nil {
		return
	}
	rs.mu.Lock()
	ids := make([]string, 0, len(rs.involved))
	for id := range rs.involved {
		ids = append(ids, id)
	}
	rs.mu.Unlock()
	for _, id := range ids {
		a, err := o.store.GetAgent(ctx, o.org(ctx), id)
		if err != nil || a.State == domain.StateError || a.State == domain.StateAwaitingApproval {
			continue
		}
		o.setState(ctx, id, domain.StateIdle, "Disponible", nil, 0)
	}
}

func (o *Orchestrator) emitMetrics(ctx context.Context) {
	m, err := o.q.Metrics(context.WithoutCancel(ctx))
	if err != nil {
		o.log.Warn("metrics", "err", err)
		return
	}
	o.rec.Emit(ctx, Action{Type: domain.EvMetricsUpdated, SkipAudit: true, Payload: map[string]any{"metrics": m}})
}

// sendMessage stores a message and emits message.sent.
func (o *Orchestrator) sendMessage(ctx context.Context, rs *run, from, to, kind, text string, taskID *string) {
	m := domain.Message{ID: newID(), ConversationID: rs.convID, From: from, To: to, Kind: kind, Text: text, TaskID: taskID, TS: time.Now().UTC(), OfficeID: messageOffice(rs.req.OfficeID)}
	if err := o.store.AddMessage(ctx, o.org(ctx), m); err != nil {
		o.log.Warn("add message", "err", err)
		return
	}
	act := Action{Type: domain.EvMessageSent, Entity: "message", EntityID: m.ID, Payload: map[string]any{"message": m}}
	if from != "user" && from != "system" {
		act.AgentID = from
	}
	if kind != "chat" {
		act.Text = fmt.Sprintf("%s → %s: %s", from, to, truncate(text, 100))
	}
	o.rec.Emit(ctx, act)
}

// call runs a runtime call with budget guard, per-attempt timeout and
// exponential backoff retries.
func (o *Orchestrator) call(ctx context.Context, name string, fn func(ctx context.Context) error) error {
	attempts := max(1, o.cfg.MaxRetries)
	var err error
	var retryAfter time.Duration
	for i := 0; i < attempts; i++ {
		if used, e := o.budget.OrgSpent(ctx, o.org(ctx)); e == nil && o.cfg.BudgetUSD > 0 && used >= o.cfg.BudgetUSD {
			o.rec.Audit(ctx, domain.AuditLog{Actor: "system", Action: "budget.exceeded", Entity: "org", EntityID: o.org(ctx),
				Details: map[string]any{"used_usd": used, "budget_usd": o.cfg.BudgetUSD, "call": name}})
			return errBudget
		}
		if i > 0 {
			wait := o.cfg.RetryBase << (i - 1)
			if retryAfter > wait { // the provider asked for a longer pause (rate limit)
				wait = min(retryAfter, maxRateLimitWait)
			}
			select {
			case <-time.After(wait):
			case <-ctx.Done():
				return ctx.Err()
			}
		}
		release, qerr := o.acquireSlot(ctx, name) // per-org queue; waits visibly when full
		if qerr != nil {
			return qerr
		}
		cctx, cancel := context.WithTimeout(ctx, o.cfg.TaskTimeout)
		err = fn(cctx)
		cancel()
		release()
		if err == nil || ctx.Err() != nil {
			return err
		}
		cf := Classify(err)
		retryAfter = cf.RetryAfter
		o.log.Warn("runtime call failed", "call", name, "attempt", i+1, "of", attempts, "ref", cf.Ref, "code", cf.Code, "err", err)
		o.rec.Audit(ctx, domain.AuditLog{Actor: "system", Action: "runtime.call_failed", Entity: "runtime", EntityID: name,
			Details: map[string]any{"attempt": i + 1, "code": cf.Code, "ref": cf.Ref}}) // the raw text stays in the log
		if errors.Is(err, ErrNonRetryable) {
			break // the runtime refused the request itself: the same call cannot succeed
		}
	}
	return fmt.Errorf("agent-runtime no disponible (%s): %w", name, err)
}

// PostUserMessage lets the user intervene in a conversation. The note is also
// stored in the memory of the conversation's agents so later tasks see it.
func (o *Orchestrator) PostUserMessage(ctx context.Context, convID, text string) (domain.Message, error) {
	text = SanitizeChatText(text)
	if text == "" {
		return domain.Message{}, fmt.Errorf("%w: text is required", domain.ErrInvalid)
	}
	if len([]rune(text)) > maxChatTextRunes {
		return domain.Message{}, fmt.Errorf("%w: text is too long (max %d characters)", domain.ErrInvalid, maxChatTextRunes)
	}
	if err := o.checkUse(ctx); err != nil { // the department is not in a started wave (use_gate.go)
		return domain.Message{}, err
	}
	conv, err := o.store.GetConversation(ctx, o.org(ctx), convID)
	if err != nil {
		return domain.Message{}, err
	}
	to := "all"
	if len(conv.Participants) == 2 {
		to = assistantID
	}
	m := domain.Message{ID: newID(), ConversationID: convID, From: "user", To: to, Kind: "chat", Text: text, TS: time.Now().UTC()}
	stampOffice(ctx, &m)
	if err := o.store.AddMessage(ctx, o.org(ctx), m); err != nil {
		return m, err
	}
	for _, p := range conv.Participants {
		if p == "user" {
			continue
		}
		if err := o.store.SetMemory(ctx, o.org(ctx), p, domain.Memory{Scope: "conversation", Key: "user_note:" + m.ID, Value: text}); err != nil {
			o.log.Warn("set memory", "err", err)
		}
	}
	o.rec.Emit(ctx, Action{Type: domain.EvMessageSent, Entity: "message", EntityID: m.ID, Payload: map[string]any{"message": m},
		Text: "Intervención del usuario: " + truncate(text, 100)})
	return m, nil
}

// Reset cancels running work, clears execution data and reseeds.
func (o *Orchestrator) Reset(ctx context.Context) error {
	// Legal hold: resetting wipes the requests, approvals, conversations and memory of the organization.
	if o.holds.AnyActive(ctx, o.org(ctx)) {
		return legalhold.ErrHeld
	}
	o.mu.Lock()
	defer o.mu.Unlock()
	o.cancel()
	o.wg.Wait()
	o.chatIdem.mu.Lock()
	o.chatIdem.m = nil // the conversations are about to be wiped: their keys must not replay
	o.chatIdem.mu.Unlock()
	parent := context.WithoutCancel(ctx)
	if err := o.store.Reset(parent, o.org(ctx)); err != nil {
		return err
	}
	if err := o.store.Seed(parent, domain.SeedOrg(o.cfg.BudgetUSD), roles.SeedAgents()); err != nil {
		return err
	}
	o.base, o.cancel = context.WithCancel(o.root)
	o.budget.reset()
	o.rec.Audit(ctx, domain.AuditLog{Actor: "user", Action: "demo.reset", Entity: "org", EntityID: o.org(ctx)})
	agents, err := o.store.ListAgents(ctx, o.org(ctx))
	if err != nil {
		return err
	}
	for _, a := range agents {
		o.setState(ctx, a.ID, a.State, a.Activity, nil, 0)
	}
	o.emitMetrics(ctx)
	return nil
}

func sortedAgents(m map[string]domain.Agent) []domain.Agent {
	out := make([]domain.Agent, 0, len(m))
	for _, a := range m {
		out = append(out, a)
	}
	slices.SortFunc(out, func(a, b domain.Agent) int { return strings.Compare(a.ID, b.ID) })
	return out
}

func truncate(s string, n int) string {
	r := []rune(s)
	if len(r) <= n {
		return s
	}
	return string(r[:n]) + "…"
}

// approvalExpired: a task blocked because nobody answered its approval in time (nobody decided against it) gets a
// suggestion whose Reintentar asks for the approval again (initiative_retry.go). A person's rejection raises nothing.
func (o *Orchestrator) approvalExpired(ctx context.Context, t domain.Task, ap domain.Approval) {
	if ap.Note != ApprovalExpiredNote || o.initiative == nil {
		return
	}
	o.initiative.TaskFailed(ctx, t, Phrased(Failure{Code: "approval_expired"},
		"Nadie respondió a la aprobación a tiempo. Al reintentar se vuelve a pedir."))
}
