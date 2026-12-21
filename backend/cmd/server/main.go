// Command server runs the mymlflow Office backend.
package main

import (
	"context"
	"errors"
	"fmt"
	"log/slog"
	"net/http"
	"os"
	"os/signal"
	"slices"
	"strconv"
	"strings"
	"syscall"
	"time"

	"aiworkforce/backend/internal/agenthistory"
	"aiworkforce/backend/internal/api"
	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/config"
	"aiworkforce/backend/internal/counters"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/events"
	"aiworkforce/backend/internal/infrastructure/memory"
	"aiworkforce/backend/internal/infrastructure/postgres"
	redisinfra "aiworkforce/backend/internal/infrastructure/redis"
	"aiworkforce/backend/internal/infrastructure/runtime"
	"aiworkforce/backend/internal/m365"
	"aiworkforce/backend/internal/mailer"
	"aiworkforce/backend/internal/membership"
	"aiworkforce/backend/internal/notify"
	"aiworkforce/backend/internal/orgchart"
	"aiworkforce/backend/internal/outcomes"
	"aiworkforce/backend/internal/policy"
	"aiworkforce/backend/internal/projects"
	"aiworkforce/backend/internal/push"
	"aiworkforce/backend/internal/rewards"
	"aiworkforce/backend/internal/roles"
	"aiworkforce/backend/internal/scim"
	"aiworkforce/backend/internal/slackapp"
	"aiworkforce/backend/internal/sso"
	"aiworkforce/backend/internal/trust"
	"aiworkforce/backend/internal/webhooks"
)

func main() {
	log := slog.New(slog.NewJSONHandler(os.Stdout, nil))
	if err := run(log); err != nil {
		log.Error("fatal", "err", err)
		os.Exit(1)
	}
}

func run(log *slog.Logger) error {
	if len(os.Args) > 1 && os.Args[1] == "ctl" {
		return runCtl(log, os.Args[2:])
	}
	cfg := config.Load()
	applyDeploymentMode(log, &cfg)
	if err := cfg.Validate(); err != nil {
		return fmt.Errorf("invalid configuration: %w", err)
	}
	ctx, stop := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
	defer stop()

	// Store: Postgres is required in real deployments; without DATABASE_URL we
	// fall back to memory (demo only, data is lost on restart).
	var store application.Store
	var pg *postgres.Store
	if cfg.DatabaseURL != "" {
		var err error
		pg, err = connectPostgres(ctx, cfg, log)
		if err != nil {
			return err
		}
		defer pg.Close()
		store = pg
	} else {
		log.Warn("DATABASE_URL not set: using in-memory store (data is not persisted)")
		store = memory.New()
	}
	licenseMgr = initLicense(ctx, log, pg) // on-premise license (hosted: no-op); before the plans are wired
	if err := store.Seed(ctx, domain.SeedOrg(cfg.App.BudgetUSD), roles.SeedAgents()); err != nil {
		return err
	}

	// Events: Redis pub/sub -> hub; degrade to local delivery when Redis is absent.
	hub := events.NewHub(log)
	local := events.LocalBus{Hub: hub}
	var pub application.Publisher = local
	var locker application.Locker = memory.NewLocker()
	var limiter auth.Limiter = auth.NewMemoryLimiter()
	if cfg.RedisURL != "" {
		rc, err := redisinfra.New(ctx, cfg.RedisURL)
		if err != nil {
			log.Warn("redis unavailable, using in-process events and locks", "err", err)
		} else {
			defer rc.Close()
			pub = events.FallbackBus{Primary: rc, Fallback: local, Log: log}
			locker = rc
			presenceScripter = rc.Scripter() // shared presence registry (cmd/server/people.go)
			limiter = auth.NewRedisLimiter(rc.Scripter(), "aiworkforce:rl:")
			go hub.Run(ctx, rc.Subscribe(ctx))
		}
	} else {
		log.Warn("REDIS_URL not set: using in-process events and locks")
	}

	// Web Push (optional): approval.requested also notifies subscribed browsers.
	pushSvc := wirePush(log, pg)
	pushWho := &push.Recipients{} // E0: who each push is for; filled once the identity store exists
	if pushSvc != nil {
		pub = push.Notifier{Inner: pub, Svc: pushSvc, Who: pushWho}
	}

	// Approval notifications (e-mail / Slack / Teams) and the plan-cap notice: bound once the approvals exist.
	notifyObs := &notify.Observer{Inner: pub}
	pub = notifyObs

	// Two-way Slack channel for humans: posts approval requests with buttons and keeps them up to date (bound later).
	slackObs := &slackapp.Observer{Inner: pub}
	pub = slackObs

	// Microsoft 365 (Teams): offers approval requests as cards to the people who decide them (bound later).
	m365Obs := &m365.Observer{Inner: pub}
	pub = m365Obs

	// Coins: the observer sees task.completed / project.status_changed after
	// they were published and pays them in the background (internal/rewards).
	rewardsObs := &rewards.Observer{Inner: pub}
	pub = rewardsObs

	// Trust ladder (B1): after an approval is resolved, a task ends or an agent is hired, the observer re-evaluates
	// that agent in the background (suggested promotions, automatic demotions). Bound once the service exists.
	trustObs := &trust.Observer{Inner: pub}
	pub = trustObs

	// Approval permissions: a newly hired agent gets the factory rules (and the organization's default level) before
	// its first action. Bound once the service exists (permissions.go).
	permObs := &application.PermissionsObserver{Inner: pub}
	pub = permObs

	// F4 agent history: changes of an agent that no request names (an automatic demotion after an incident, a hire)
	// leave a version too. Bound once the API dependencies exist (agent_history.go).
	histObs := &agenthistory.Observer{Inner: pub}
	pub = histObs

	// --- governance (BEGIN): public webhook events (request.done, approval.requested, report.created) ---
	whSvc := &webhooks.Service{Log: log}
	pub = webhooks.Publisher{Inner: pub, Svc: whSvc}
	// --- governance (END) ---

	rt := runtime.New(cfg.RuntimeURL).WithToken(os.Getenv("RUNTIME_TOKEN"))
	if os.Getenv("RUNTIME_TOKEN") == "" {
		log.Warn("RUNTIME_TOKEN not set: calls to the agent runtime are not authenticated (set it in both services)")
	}
	queries := &application.Queries{Store: store, Cfg: cfg.App}
	rec := &application.Recorder{OrgID: cfg.App.OrgID, Store: store, Pub: pub, Log: log}

	// Organization model policy (allowed/preferred providers, model per role),
	// within the operator ceiling ALLOWED_PROVIDERS; sent on every runtime call.
	var modelPolicy *application.ModelPolicyService
	if ps, ok := store.(application.ModelPolicyStore); ok {
		modelPolicy = &application.ModelPolicyService{Store: ps, Rec: rec, Cfg: cfg.App,
			Ceiling: application.ParseProviderList(os.Getenv("ALLOWED_PROVIDERS"))}
		modelPolicy.Providers = rt.Providers
		modelPolicy.RuntimeModels = rt.Models
		modelPolicy.InstallRouting = rt.InstallRouting // the default an organization's own routing replaces
		if cs, ok := store.(application.DeptTierCapStore); ok {
			modelPolicy.Caps = cs // tier ceiling per department (migration 1660)
		}
		if as, ok := store.(application.DeptModelAccessStore); ok {
			modelPolicy.Access = as // which models each department may use (migration 1670)
		}
		rt.WithPolicy(modelPolicy.Runtime).WithModelAccess(modelPolicy.AccessFor)
	}
	approvals := application.NewApprovals(cfg.App, store, rec)
	orch := application.NewOrchestrator(ctx, cfg.App, store, rt, locker, rec, approvals, queries, log)

	notifySvc := wireNotify(log, cfg, pg, store, approvals, orch, notifyObs)
	billingSvc, err := wireBilling(log, notifySvc, rec)
	if err != nil {
		return err
	}

	// Organization configuration: onboarding packs, workflow templates, regional
	// tone and schedules (daily briefing). Both stores implement ConfigStore.
	orch.SetHelperLimits(planLimits) // temporary helpers: helpers at once and parts per request by plan (HELPERS_ENABLED gates the feature)
	var orgCfg *application.OrgConfig
	if cs, ok := store.(application.ConfigStore); ok {
		orgCfg = &application.OrgConfig{Cfg: cfg.App, Store: cs, Core: store, Orch: orch, Rec: rec, Log: log, PlanLimits: planLimits}
		orch.SetStyle(orgCfg)
		var lister application.OrgLister
		if l, ok := store.(application.OrgLister); ok {
			lister = l
		}
		orgCfg.StartScheduler(ctx, 30*time.Second, lister)
	}

	// Connections, vault, Tool Gateway and controls (kill switch, read-only
	// mode, agent pause, plan review). Simulated connections need no key.
	var authStore auth.Store
	if cfg.AuthEnabled {
		authStore = auth.NewPGStore(pg.Pool())
		orch.SetOrgNamer(authStore.OrgName) // agents sign with the company's name
		// E0: an approval is pushed to the people who may decide it, a request's result to whoever asked
		pushWho.Members = func(c context.Context, org string) ([]push.Member, error) {
			ms, err := authStore.ListMembers(c, org)
			out := make([]push.Member, 0, len(ms))
			for _, m := range ms {
				out = append(out, push.Member{UserID: m.UserID, Role: string(m.Role)})
			}
			return out, err
		}
		pushWho.CanDecide = func(c context.Context, org string, ap domain.Approval, userID, role string) bool {
			// D3: the policy is installed with the offices (wireApprovers); until then, today's rules
			return application.DecidesApproval(application.WithOrg(c, org), approvals.Policy(), org, ap, userID, role, auth.Role(role).Has(auth.PermApprovalsDecide))
		}
	}
	cw, err := wireConnections(ctx, cfg, log, pg, authStore, rec, orch)
	if err != nil {
		return err
	}

	// Notifications that need the vault: sealed webhook URLs, the retry queue and the monthly plan reset.
	{
		lister, _ := store.(application.OrgLister)
		startNotifyJobs(ctx, log, notifySvc, cw.vault, lister, orch, rec)
		startBillingJob(ctx, log, billingSvc, lister)
	}

	// Bring-your-own-model: the organization's own provider key (sealed with its data key) is merged
	// into every runtime call; without a choice the platform default (DeepSeek) applies.
	var llmSvc *application.LLMService
	if ls, ok := store.(application.LLMStore); ok && modelPolicy != nil {
		llmSvc = &application.LLMService{Store: ls, Sealer: cw.vault, Tester: rt, Policy: modelPolicy, Rec: rec, Cfg: cfg.App, Suspects: cw.sus}
		modelPolicy.OwnProviders = func(c context.Context) []string { // the providers the organization has its own key for
			recs, err := ls.ListLLMCredentials(c, application.OrgFrom(c, cfg.App.OrgID))
			if err != nil {
				return nil
			}
			out := []string{}
			for _, r := range recs {
				out = append(out, r.Provider)
			}
			return out
		}
		modelPolicy.OwnModels = ownModels(ls, cfg.App.OrgID)
		rt.WithPolicy(func(c context.Context) application.RuntimePolicy { return llmSvc.Apply(c, modelPolicy.Runtime(c)) })
	}

	approvals.Observer = cw.ctl
	orch.SetAnomalyObserver(cw.ctl)

	// Slack channel (bring-your-own app, secrets sealed with the vault; people mapped through the accounts).
	slackSvc := wireSlack(log, cfg, pg, store, approvals, authStore, cw.ctl, cw.vault, rec, slackObs)
	// Microsoft 365: Teams bot and Office add-ins (the company binds its own Microsoft tenant in Settings).
	m365Svc, m365Cfg := wireM365(log, cfg, pg, store, approvals, authStore, cw.ctl, rec, m365Obs)

	// Approval rules and the policy engine (organization rules as data, applied
	// to every tool request) and the tamper-evident audit trail.
	var sodSvc *application.SoD
	var policySvc *application.PolicyService // also told the project / batch of a request (wirePermissions)
	if cs, ok := store.(application.ConfigStore); ok {
		policySvc = &application.PolicyService{Store: cs, Cfg: cfg.App, Counters: counterStore(pg), Log: log}
		orch.SetPolicy(policySvc)
		if orgCfg != nil {
			orgCfg.Policy = policySvc
		}
		sodSvc = &application.SoD{Store: cs, Counters: counterStore(pg), Rec: rec, OrgID: cfg.App.OrgID} // incompatible functions and closed periods
		if authStore != nil {                                                                            // the same person with two accounts is one in the ledger
			sodSvc.Canon = func(ctx context.Context, _, person string) string {
				u, err := authStore.UserByID(ctx, person)
				if err != nil || u.Email == "" {
					return ""
				}
				return policy.CanonEmail(u.Email)
			}
		}
		sodSvc.Policy = policySvc
		orch.SetSoD(sodSvc)
	}
	var auditSvc *application.AuditService
	if as, ok := store.(application.AuditStore); ok {
		auditSvc = &application.AuditService{Store: as, Rec: rec, Cfg: cfg.App}
	}

	// V2: agent work profiles, thought audit (traces, retention) and task intervention.
	var v2Store application.V2Store
	var profiles *application.ProfileService
	var tracer *application.Tracer
	if vs, ok := store.(application.V2Store); ok {
		v2Store = vs
		var tones application.ConfigStore
		if cs, ok := store.(application.ConfigStore); ok {
			tones = cs
		}
		profiles = &application.ProfileService{Store: vs, Core: store, Tones: tones, Rec: rec, Config: cfg.App}
		if orgCfg != nil {
			profiles.Locale = func(c context.Context) string { return orgCfg.Locale(c, "") }
		}
		tracer = &application.Tracer{Store: vs, Log: log, Retention: traceRetention()}
		orch.SetV2(vs, profiles, tracer)
		go purgeTracesLoop(ctx, log, tracer, store)
	}

	// Needs your help: agents may ask a person mid-task; the task waits (needs_input) for the answer.
	if qst, ok := store.(application.QuestionStore); ok {
		orch.SetQuestions(&application.Questions{Store: qst, Rec: rec})
	}

	// Projects (whole workflows with parallel work) and agent workspaces (artifacts).
	custSvc := newCustomers(cfg, log, pg, store, rec, orch, cw) // B12 customer district (consulted by the drive and the projects)
	ws := wireWorkspaces(ctx, cfg, log, pg, store, rt, rec, approvals, orch, orgCfg, cw, modelPolicy, custSvc)
	bindCustomers(custSvc, ws, store)
	skillsSvc := wireSkills(cfg, log, pg, store, rec, orch, orgCfg, cw, ws.drive)
	skillTests := wireSkillTests(log, pg, store, rt, orch, orgCfg, skillsSvc)
	webSvc := wireWeb(log, pg, rec, cw, orch)
	// >>> corporate organization model (orgchart.go): installed after the projects gate, which it wraps
	orgChartSvc := wireOrgChart(pg, store, authStore, rec, orch, ws.projects, cfg.App.OrgID)
	// <<< corporate organization model
	// Passage index (capability 6): embeddings provider, data policy, budget and locale, then the worker.
	var dataProt *dataProtect // built below, once the departments exist (dataprotect.go); the embeddings check reads it lazily
	bindDocIndex(ctx, log, ws.docIndex, store, rec, orch, modelPolicy, llmSvc, orgCfg, func(c context.Context, org, provider string) bool {
		return dataProt.embeddingsBlocked(c, org, provider)
	})
	meetingsSvc := wireMeetings(log, pg, store, rec, orch, cw, ws.drive) // meetings

	// Standing per-project approvals: "always allow this internal, reversible action in this project".
	var standingSvc *application.StandingService
	if ss, ok := store.(application.StandingStore); ok && ws.projects != nil {
		standingSvc = &application.StandingService{Store: ss, Core: store, Projects: ws.projects, Rec: rec, Cfg: cfg.App, Days: cfg.StandingApprovalDays}
		orch.SetStanding(standingSvc)
	}
	// Devil's advocate (B8): the advisory review of high-risk approvals, cached per approval.
	var devilsSvc *application.DevilsAdvocate
	if cs, ok := store.(application.CounterargumentStore); ok {
		devilsSvc = &application.DevilsAdvocate{Store: cs, Core: store, Runtime: rt, Budget: orch, Rec: rec, Cfg: cfg.App}
		if orgCfg != nil {
			devilsSvc.Locale = func(c context.Context) string { return orgCfg.Locale(c, "") }
		}
	}
	// Rehearsal (B9): agents show what they would have sent or paid without doing it. The Tool Gateway enforces it
	// on its own (fail closed), so an approval, the outbox or a held send never turns a rehearsal into a real effect.
	var rehearsalSvc *application.RehearsalService
	if rs, ok := store.(application.RehearsalStore); ok {
		rehearsalSvc = &application.RehearsalService{Store: rs, Rec: rec, Cfg: cfg.App, Suspects: cw.sus}
		if runs, ok := store.(application.RunStore); ok {
			rehearsalSvc.Runs = runs
		}
		orch.SetRehearsal(rehearsalSvc)
		if cw.gw != nil {
			cw.gw.Rehearsal = rehearsalSvc
		}
	}
	// Team debates (B5): advisory, bounded debate before a flagged decision (and on demand).
	debatesSvc := wireDebates(store, rt, orch, rec, cfg.App, orgCfg)
	rewardsSvc := wireRewards(log, pg, store, rec, ws.projects)
	qualitySvc := wireQuality(cfg, log, pg, store, rec)
	employeeTests := wireEmployeeTests(ctx, cfg, log, pg, store, rt, orch, rec, queries, rehearsalSvc, orgCfg)
	agentCatalog := wireAgentCatalog(cfg, log, pg, store, rec, employeeTests)
	tenureSvc := wireTenure(cfg, log, pg, store, rec, cw.ctl) // temporary helpers and the origin of catalog copies
	go tenureLoop(ctx, log, tenureSvc, store)
	intakeSvc := wireIntake(cfg, log, pg, rec, cw.conns, rehearsalSvc, orch) // ficha of the agent: new agents work only in test until approved
	trustSvc, trustShadow := wireTrust(cfg, log, pg, store, rec, cw.ctl, qualitySvc, employeeTests, rehearsalSvc, queries)
	if trustSvc != nil {
		trustObs.Bind(trustSvc)
	}
	awaySvc := wireAway(cfg, log, pg, store)
	chats := wireChatHistory(cfg.App, store, rec, ws.projects)
	rewardsObs.Bind(rewardsSvc)
	// Slash commands: /clear and /compact keep their state in the conversation context store.
	if cc, ok := store.(application.ConvContextStore); ok {
		orch.SetConvContext(cc)
	}

	// Durable execution: resume the requests a previous process left in progress
	// (after the project gate is installed, so project requests are recognized).
	var orgIDs []string
	if l, ok := store.(application.OrgLister); ok {
		if ids, err := l.ListOrgIDs(ctx); err == nil {
			orgIDs = ids
		} else {
			log.Warn("recover: list organizations", "err", err)
		}
	}
	memorySvc := wireMemory(ctx, log, pg, store, rec, orch, cw, ws, orgIDs, cfg.App.OrgID)
	bindCustomerHistory(custSvc, ws, store, memorySvc) // B12: earlier work is assigned to a customer explicitly, never silently
	// D3: departments are sealed BEFORE the resumed requests run (their events, approvals and memory).
	absencesSvc := wireAbsences(pg) // substitute approver ("suplente"): installed on the approver policy by wireDepartments
	officesSvc := wireDepartments(departmentWiring{AuthOn: cfg.AuthEnabled, MultiOffice: cfg.MultiOfficeAgents, PG: pg, Store: store, AuthStore: authStore, Chart: orgChartSvc,
		Absences: absencesSvc, Rec: rec, Memory: memorySvc, Orch: orch, Notify: notifySvc, Slack: slackSvc, Conns: cw.conns, Drive: ws.drive, Skills: skillsSvc, Log: log})
	var placements func(ctx context.Context, org string) (map[string]string, error)
	if orgChartSvc != nil {
		placements = func(ctx context.Context, org string) (map[string]string, error) {
			ps, err := orgChartSvc.Store.ListPlacements(ctx, org)
			out := make(map[string]string, len(ps))
			for _, p := range ps {
				out[p.UserID] = p.DepartmentID
			}
			return out, err
		}
	}
	wireModelAccess(modelPolicy, officesSvc, placements) // which department's model rules each account follows
	// positions inside a department: before Recover, so resumed work already searches only its position's library
	extAgentsSvc := wireExtAgents(log, pg, rec, cw.vault, officesSvc, orch)                                            // agents of other platforms, governed here
	houseRulesSvc, piiModeSvc, docTemplatesSvc, glossarySvc := wireHouseRules(pg, officesSvc, orch, rt, cfg.App.OrgID) // "Cómo trabajamos": before Recover, so resumed work already follows it
	dataProt = wireDataProtect(log, pg, store, authStore, officesSvc, extAgentsSvc, rt, cw.vault, cfg.App.OrgID)       // zero retention, regions, own key, holdings, entry channels (dataprotect.go)
	capsSvc := wireCapabilities(log, pg, rec, officesSvc, orch, skillsSvc)
	positionsSvc := wirePositions(pg, officesSvc, skillsSvc, ws.drive, rec, cfg.App.OrgID, log)
	overridesStore := wireOverrides(pg) // own values of the agents: a position or a department that changes a value leaves them alone
	if orgCfg != nil {
		orgCfg.Overrides = overridesStore
	}
	deptDefaultsSvc := wireDeptDefaults(pg, officesSvc, overridesStore, positionsSvc, store, orch, rec, cfg.App.OrgID) // P5: rules of each department
	goalsSvc := wireGoals(pg, rec, orch, ws.projects, officesSvc, cw.sus)                                              // F1: before Recover, so resumed work keeps its goal
	// Shared job queue (jobs.go): with Postgres, any instance adopts the requests an instance that died left running.
	// Installed before Recover, so a restarted instance takes its own jobs back at once and leaves live ones alone.
	jobsDone := wireJobQueue(ctx, log, pg, orch)
	if n, err := orch.Recover(ctx, orgIDs); err != nil {
		log.Warn("recover in-progress requests", "err", err)
	} else if n > 0 {
		log.Info("resumed in-progress requests", "count", n)
	}
	// Held tasks (outside the working hours of their agent): Recover above resumed their requests and the gate
	// holds them again until the same opening; the watcher resumes the ones whose opening passed unattended.
	holdsDone := startHoldWatcher(ctx, orch, store, 30*time.Second)
	// Launched projects whose request was resumed are already live; the others
	// (their request finished while the process was down) settle their status.
	if ws.projects != nil {
		if n := ws.projects.Recover(ctx, orgIDs); n > 0 {
			log.Info("re-attached launched projects", "count", n)
		}
	}

	// Proactive suggestions (B2): failed tasks become suggestions a person accepts or dismisses; accepting one runs the
	// failed task again (the other signals submit a normal request).
	var initiativeSvc *application.InitiativeService
	if is, ok := store.(application.InitiativeStore); ok {
		initiativeSvc = &application.InitiativeService{Store: is, Submit: orch, Rec: rec, Cfg: cfg.App, RequestOffice: orch.OfficeOfRequest}
		initiativeSvc.SetAction(application.SignalTaskFailed, orch.RetryFailedTask)
		orch.SetInitiative(initiativeSvc)
	}
	// Rituals (B4): daily stand-up and weekly retro, deterministic from tasks and approvals; schedule off until a person turns it on.
	ritualsSvc := wireRituals(ctx, cfg, log, pg, store, rec, orch, orgCfg, qualitySvc, profiles, officesSvc)

	// Outcomes of the work (baselines of the kinds of work, per-person usage detail switch).
	outcomesStore, _ := store.(outcomes.Store)

	// Metric signals (margin / sales / cash in sheets, spend pace, aging approvals, quality drop): same budget, same path.
	initiativeScan := wireInitiativeScanner(initiativeSvc, store, orch, ws.artifacts, qualitySvc, cw.ctl, orgCfg)
	startInitiativeScan(ctx, log, initiativeScan, store, cfg.App.OrgID, initiativeScanInterval(log))
	// F6 stalled-work watchdog: no model call; suggestions through the same budget; retry / reassign / cancel by a person.
	watchdog := wireWatchdog(orch, initiativeSvc, rec, cfg.App, orgCfg)
	startWatchdog(ctx, log, watchdog, store, cfg.App.OrgID, watchdogInterval(log))

	deps := api.Deps{Cfg: cfg.App, SoD: sodSvc, Audit: auditSvc, Outcomes: outcomesStore, Conns: cw.conns, Controls: cw.ctl, Gateway: cw.gw, Queries: queries, Orch: orch, Approvals: approvals,
		Standing: standingSvc, Initiative: initiativeSvc, InitiativeScanner: initiativeScan, Watchdog: watchdog, DevilsAdvocate: devilsSvc, Rehearsal: rehearsalSvc, Debates: debatesSvc,
		Projects: ws.projects, Artifacts: ws.artifacts, Drive: ws.drive, OCR: ws.ocr, DocTemplates: docTemplatesSvc, Glossary: glossarySvc, Sandbox: ws.sandbox.svc, SandboxAvailable: ws.sandbox.available, Web: webSvc, Skills: skillsSvc, Caps: capsSvc, SkillTests: skillTests, Memory: memorySvc, Rewards: rewardsSvc, Quality: qualitySvc, Trust: trustSvc, TrustShadow: trustShadow, EmployeeTests: employeeTests, Feedback: feedbackStore(pg), Rituals: ritualsSvc, Away: awaySvc, Absences: absencesSvc, Customers: custSvc, Chats: chats, Commands: &api.CommandsDeps{LongMemory: longMemoryFor(memorySvc)}, Push: pushSvc, Notify: notifySvc, Contracts: orgContracts, PlanSelfServe: envOn("PLAN_SELF_SERVE"), Billing: billingSvc, Rec: rec, Profiles: profiles, V2: v2Store, Tracer: tracer, HouseRules: houseRulesSvc, PIIMode: piiModeSvc, AgentCatalog: agentCatalog, Tenure: tenureSvc, Intake: intakeSvc, AgentBuilderStore: agentBuilderStore(pg),
		Store: store, Runtime: rt, Hub: hub, Log: log, OrgConfig: orgCfg, ModelPolicy: modelPolicy, LLM: llmSvc, DocIndex: ws.docIndex, Meetings: meetingsSvc,
		AuthEnabled: cfg.AuthEnabled, AllowedOrigins: cfg.AllowedOrigins,
		EnableDemoReset: cfg.EnableDemoReset, MaxBodyBytes: cfg.MaxBodyBytes}
	deps.Slack = slackSvc
	deps.DocAssets = docAssets(pg) // playbooks and PowerPoint templates of a department
	deps.M365, deps.M365Config = m365Svc, m365Cfg
	deps.Gmail = wireGmail(log, cfg, pg, authStore, cw.ctl, rec)          // Gmail add-on (internal/gmailaddon)
	deps.PublicApps, deps.PublicDirectory = wirePublicApps(pg, authStore) // apps of the public API (internal/publicapi)
	deps.MCPConfirms = wireMCPConfirms(pg)
	deps.MCPPending = wireMCPPending(pg) // the same confirmation, on screen in «Te necesitan» (migration 1661)
	deps.MCPRules = wireMCPRules(pg)     // switches of the MCP tools per company and department (internal/mcpserver)
	deps.Goals = goalsSvc
	wireBizWork(&deps, pg, rec, officesSvc, ws.drive)                                                   // marketing and direction records (internal/bizrec, contentops, directionops)
	deps.Academy = wireAcademy(log, pg, authStore)                                                      // training centre and certifications (internal/academy)
	deps.RequestLibrary = wireRequestLibrary(pg)                                                        // library of requests with blanks (internal/requestlib)
	deps.FileComments = wireFileComments(pg, rec, ws.drive, cfg.App.OrgID)                              // F7: comments anchored to a passage of a file
	deps.OfficeTemplates = wireOfficeTemplates(pg)                                                      // F3: a department saved as a template and installed elsewhere
	deps.AgentFolders = agentFolders(ws)                                                                // folder access per agent (folder_access.go)
	orch.SetHelperFileCheck(helperFileCheck(deps.AgentFolders))                                         // temporary helpers never read what their responsible cannot
	deps.LinkImports = wireLinkImports(ctx, cfg, log, pg, rec, cw, ws.drive, custSvc, orgLister(store)) // import from a link (single line)
	deps.VendorIntegrations = &cfg.VendorIntegrations                                                   // v1: vendor-specific integrations (VENDOR_INTEGRATIONS, default Slack and Gmail)
	// Client portal (B13): read-only share links of a project with the firm's branding.
	deps.Portal, deps.PortalLimiter, deps.TrustedProxies = wirePortal(cfg, pg, rec, ws.projects, ws.artifacts, authStore), limiter, cfg.TrustedProxies
	// Data inboxes: a URL + secret token any software can push JSON, CSV or files to; each push is a tainted drive file.
	deps.DataGuard, deps.BYOK, deps.Holding, deps.Channels = dataProt.guard, dataProt.byok, dataProt.holding, dataProt.channels
	deps.Inboxes, deps.InboxLimiter, deps.InboxBaseURL = wireInboxes(cfg, pg, rec, cw.ctl, custSvc, ws.drive), limiter, inboxBaseURL(cfg.UIBaseURL)
	if deps.Inboxes != nil { // inbox triggers: an arrival may start a (tainted) request through the orchestrator
		ir := inboxRequests{orch: orch, agents: store}
		deps.Inboxes.SetRequests(ir, ir)
		deps.Inboxes.SetSealer(cw.vault) // Mailgun signing keys of email inboxes are stored encrypted
	}
	// Data protection (rules per department, connection and agent) and event triggers (signed webhooks, ERP events, new files).
	deps.DLP = wireDLP(pg, cw, officesSvc)
	wireDLPToRuntime(rt, deps.DLP, cfg.App.OrgID) // the same rules also apply to what goes to the model
	deps.Triggers = wireTriggers(ctx, cfg, pg, rec, cw, orch, store, officesSvc, ws.drive)
	deps.Cycles = wireCycles(pg, rec, orch, store, officesSvc, deps.Triggers) // department cycle calendars and one-click recurring tasks
	// Personal scheduled tasks, watched-folder extractions and dictation (personal_automation.go): they ride on the triggers scheduler.
	deps.MyTasks = wireMyTasks(cfg, pg, rec, deps.Triggers, triggerRequests{inboxRequests{orch: orch, agents: store}}, officesSvc, ws.drive)
	deps.Extractions = wireExtractions(cfg, pg, rec, deps.Triggers, cw, dataProt.guard, triggerBudget{orch: orch, of: officesSvc}, triggerDirectory{of: officesSvc, dr: ws.drive}, ws.drive, orch)
	deps.Voice = wireVoice(cfg, pg, cw, dataProt.guard, officesSvc, orch)
	// Network connectors: a program inside the company's network opens an outbound link; MCP servers on the internal network go through it.
	if csvc, chand, err := wireConnectors(pg, rec, log, cfg.UIBaseURL); err != nil {
		return err
	} else {
		deps.Connectors, deps.ConnectorHandler, deps.ConnectorLimiter = csvc, chand, limiter
		cw.conns.Connectors = csvc
	}
	deps.Presence, deps.PeopleChat = wirePeople(ctx, pg, pub, queries, orch) // human presence + people chat
	if meetingsSvc != nil && deps.PeopleChat != nil {
		meetingsSvc.People = meetingPeople{dir: deps.PeopleChat.Store} // attendee picker: the same directory as the people chat
	}
	// GDPR export / deletion of the organization and the purge janitor (internal/tenantdata).
	deps.OrgChart = orgChartSvc                                                                                              // corporate organization model
	deps.Permissions = wirePermissions(cfg, log, store, rec, trustSvc, cw.ctl, orgChartSvc, permObs, policySvc, ws.projects) // approval permissions per agent
	// E2 offices (offices.go): offices, agent owners and visibility; their notes reach the tasks. Sealed by D3 in
	// wireDepartments, before orch.Recover above.
	deps.Offices = officesSvc
	deps.ExtAgents = extAgentsSvc
	deps.Positions = positionsSvc
	deps.Reorg = wireReorg(pg, officesSvc, orgChartSvc, positionsSvc, ws.drive, houseRulesSvc, orch, rec, cfg.App.OrgID) // P9: move an agent, merge departments
	deps.Branch = wireBranch(pg, officesSvc, orgChartSvc, store, trustSvc, orgCfg, houseRulesSvc, rec, cfg.App.OrgID)    // tree: preview of a move, close/restore, ceilings, budget split
	deps.DeptDefaults, deps.Overrides = deptDefaultsSvc, overridesStore
	bindResponsible(officesSvc, trustSvc, deps.Permissions)                                                                                    // a promotion or an exception that raises autonomy is never accepted by the agent's responsible
	bindPositionLimits(positionsSvc, deptDefaultsSvc, overridesStore, policySvc, orch, trustSvc, deps.Permissions, store, orgCfg, deps.Branch) // the limits of positions reach the budget, the ladder and the permissions
	startMemoryBackfill(ctx, log, memorySvc, store, orgIDs, cfg.App.OrgID)                                                                     // after the office scope: see startMemoryBackfill
	deps.TenantData = wireTenantData(ctx, cfg, log, pg, authStore, limiter, ws.objects)
	// Governance: API tokens, reports, retention job, webhooks (internal/governance, internal/webhooks).
	wireGovernance(ctx, log, pg, store, rec, auditSvc, orch, cw.vault, whSvc, officesSvc, &deps)
	if deps.TenantData != nil && deps.Governance != nil && deps.Governance.Holds != nil {
		deps.TenantData.Holds = deps.Governance.Holds // erasing one person respects the legal holds (tenantdata/person.go)
	}
	{ // Marketing and Dirección: reminders of agreements and the erasure of board-pack drafts (bizwork_jobs.go)
		jobs := &bizJobs{log: log, dir: deps.Direction, accts: authStore, nsvc: notifySvc, psvc: pushSvc}
		jobs.orgs, _ = store.(application.OrgLister)
		if deps.Governance != nil {
			jobs.holds = deps.Governance.Holds
		}
		jobs.start(ctx)
	}
	wireEvidence(log, &deps, pg, authStore)                                      // signed audit-evidence export (compliance/platform) and the public status page (evidence.go)
	wirePilotNotices(log, &deps, notifySvc, pushSvc, authStore, deps.TenantData) // pilot reminders and the data handling at the end (internal/pilots)
	wireChargeback(&deps, pg, store, rec, officesSvc)                            // «Imputación»: allocation by cost centre (migration 1140)
	wireSales(ctx, log, pg, rec, &deps, policySvc, officesSvc, pushSvc, func(c context.Context) []string {
		if pg != nil {
			ids, _ := pg.ListOrgIDs(c)
			return append(ids, cfg.App.OrgID)
		}
		return []string{cfg.App.OrgID}
	}) // Sales and Customer Service (internal/sdoc, migration 1510)
	wireXreq(ctx, log, pg, store, orch, &deps)                                                                                                  // requests to another department (internal/xreq, migration 978)
	wireStructure(ctx, log, pg, store, authStore, orgChartSvc, rec, officesSvc, orch, &deps, policySvc)                                         // kinds of person, matrix, project teams, shared services (migrations 1310-1313)
	wireMemberNotices(log, deps.Membership, authStore, notifySvc, pushSvc)                                                                      // the sponsor is told by e-mail and push, not only in «Te necesitan»
	wireCorporate(&deps, pg, store, rec, orch, officesSvc, auditSvc)                                                                            // rollout by waves, invoices, annual budgets, approval SLAs (migrations 1320-1329)
	wireDeptOps(ctx, log, &deps, pg, rec, store, officesSvc, pushSvc, orgCfg)                                                                   // Finanzas and Compras records (internal/deptops)
	wireHRLegal(ctx, log, pg, store, rec, &deps, orch, officesSvc, intakeSvc, rehearsalSvc, houseRulesSvc, pushSvc, cw.vault, ws.drive, orgCfg) // RR. HH. and Legal work (internal/hrlegal, migration 1490)
	wireOpsIT(ctx, log, pg, store, rec, &deps, orch, officesSvc, authStore, pushSvc)                                                            // Operations and IT work: capture, forms, procedures, IT window, access, changes (internal/opsit, migration 1540)
	wireRisk(&deps, pg, rec, cw, officesSvc)                                                                                                    // write allowances of compliance, the switch of a department (migrations 1340, 1341)
	wireSIEM(ctx, log, pg, store, rec, locker, cw.vault, &deps)                                                                                 // audit trail export to the company's SIEM / OpenTelemetry (internal/siem, migration 1360)
	wireExtDocs(ctx, log, pg, authStore, cw.vault, ws.docIndex, ws.drive, store, rec, &deps, cfg.UIBaseURL)                                     // Microsoft 365 and Google Drive read where they live (internal/extdocs, migration 1070)
	if cfg.AuthEnabled {
		if strings.HasPrefix(cfg.JWTSecret, "dev-only-insecure") {
			log.Warn("JWT_SECRET is the local development default from docker-compose.yml: set your own secret before exposing this server")
		}
		var authMailer mailer.Mailer
		if cfg.EmailVerification || cfg.EmailDevLog || cfg.SMTP.Host != "" {
			if cfg.EmailDevLog {
				authMailer = mailer.Log{Log: log}
			} else {
				sm, merr := mailer.NewSMTP(cfg.SMTP)
				if merr != nil {
					return merr
				}
				authMailer = sm
			}
			if cfg.EmailVerification {
				log.Info("email verification is ON for new accounts")
			} else {
				log.Warn("EMAIL_VERIFICATION is off: anyone can register without proving they own the address")
			}
			log.Info("password reset by e-mail is available")
		} else {
			log.Warn("no SMTP configured: new accounts are not verified and passwords cannot be reset by e-mail")
		}
		deps.ChannelMailer = authMailer // the answer to an e-mail received by a department address goes out the same way (nil: no reply)
		idw, err := wireIdentity(pg, authStore, cw.vault, rec, cfg.UIBaseURL)
		if err != nil {
			return err
		}
		idw.startJanitor(ctx, log)
		onFederated := wireDirectory(ctx, log, &deps, pg, store, rec, officesSvc, authStore, cw.conns, idw) // directory from the IdP + access reviews (migrations 1230, 1231)
		branchOrgs, _ := store.(application.OrgLister)
		startBranchJanitor(ctx, log, deps.Branch, branchOrgs)
		svc, err := auth.NewService(auth.Config{
			OnFederated:         onFederated, // the department and manager an OIDC sign-in carries
			Policy:              idw.sso,     // per-organization sign-in policy (require MFA, enforce SSO)
			AutoJoin:            idw.sso,     // join the organization that verified your e-mail domain, once the address is proven
			RequireVerification: cfg.EmailVerification, Mailer: authMailer, AppURL: cfg.UIBaseURL,
			HelpersEnabled: cfg.App.HelpersEnabled, TrialEnabled: cfg.TrialEnabled, TrialTTL: time.Duration(cfg.TrialTTLHours) * time.Hour, TrialGlobalPerDay: cfg.TrialGlobalPerDay, TrialEmailDomain: cfg.TrialEmailDomain,
			Logf:                func(f string, a ...any) { log.Warn(fmt.Sprintf(f, a...)) },
			Store:               authStore,
			Secret:              []byte(cfg.JWTSecret),
			DefaultOrgBudgetUSD: cfg.App.BudgetUSD,
			LoginLimiter:        limiter,
			// E1: an invitation to a team (department) must name one of the organization's departments.
			DepartmentExists: func(dctx context.Context, org, id string) bool {
				if orgChartSvc == nil {
					return false
				}
				ds, derr := orgChartSvc.Store.ListDepartments(dctx, org)
				return derr == nil && slices.ContainsFunc(ds, func(d orgchart.Department) bool { return d.ID == id })
			},
			// The direction may let the responsibles invite people to their own department (Ajustes).
			LeadMayInvite: func(lctx context.Context, org, user, dept string) bool {
				return officesSvc != nil && officesSvc.LeadMayInvite(lctx, org, user, dept)
			},
			SeatLimit: func(sctx context.Context, org string) (int, string) {
				t := planLimits(sctx, org)
				return t.MaxSeats, t.ID
			},
			Audit: func(actx context.Context, e auth.AuditEvent) {
				rec.Audit(application.WithOrg(actx, e.OrgID), domain.AuditLog{Actor: e.Actor, Action: e.Action, Entity: e.Entity, EntityID: e.EntityID, Details: e.Details})
			},
		})
		if err != nil {
			return err
		}
		deps.Auth = svc
		if deps.Membership != nil {
			svc.SetAccessGate(deps.Membership.Check) // the end date of a contractor, guest or auditor closes the access by itself
			// an invitation carries the kind: it is recorded before the membership exists (no window as an employee)
			mem := deps.Membership
			svc.SetKindHooks(mem.CheckSponsorFor, func(ctx context.Context, org, user string, role auth.Role, inv auth.Invitation) error {
				_, err := mem.Provision(ctx, org, inv.InvitedBy, membership.Input{UserID: user, Kind: inv.Kind, SponsorID: inv.SponsorID, Company: inv.Company, EndsAt: inv.EndsAt}, string(role))
				return err
			})
		}
		ah := auth.NewHandler(svc, auth.HandlerConfig{Limiter: limiter, TrustedProxies: cfg.TrustedProxies, FailOpen: true,
			CookieName: cfg.AuthCookieName, CookieSecure: cfg.AuthCookieSecure, AllowedOrigins: cfg.AllowedOrigins,
			SSO:        idw.sso,
			TrialLimit: auth.Limit{Max: cfg.TrialPerIPPerDay, Window: 24 * time.Hour}})
		deps.AuthRoutes, deps.InvitationRoutes = ah.Routes(), ah.InvitationRoutes()
		deps.SSORoutes, deps.IdentityRoutes, deps.SCIMRoutes = idw.routes(svc,
			sso.HandlerConfig{Limiter: limiter, TrustedProxies: cfg.TrustedProxies, FailOpen: true},
			scim.HandlerConfig{Limiter: limiter, TrustedProxies: cfg.TrustedProxies, FailOpen: true})
		if deps.Governance != nil { // the company's own system (ERP, purchasing) may decide approvals with a token of scope approvals:decide
			deps.Governance.ExternalApprovals = externalApprovals(approvals, store, authStore, idw.scim, pg, cw.vault)
		}
		deps.WSMaxAge = 15 * time.Minute // = default access token lifetime
	} else {
		log.Warn("AUTH_ENABLED=false: the API is open and uses the fixed demo organization (development only)")
	}
	if cfg.EnableDemoReset {
		log.Warn("ENABLE_DEMO_RESET=true: POST /api/v1/demo/reset is exposed")
	}
	deps.History = wireAgentHistory(pg, deps, histObs)                                                                      // F4: configuration history of each agent (agent_history.go)
	deps.EvalCenter, deps.Promotion = wireALM(ctx, cfg, log, pg, store, rt, orch, rec, queries, rehearsalSvc, orgCfg, deps) // evaluation center, environments and promotion (alm.go)
	wireObservability(ctx, log, pg, store, rec, officesSvc, extAgentsSvc, cw.ctl, cw.gw, cw.vault, &deps)                   // identity of the agents, session trace, SLOs (migrations 1270, 1271)
	// security tests of the agents (redteam.go, migrations 1620 and 1621): after the promotions, whose gate they join
	deps.RedTeam = wireRedTeam(ctx, cfg, log, pg, store, rt, orch, rec, queries, rehearsalSvc, orgCfg, llmSvc, authStore, pushSvc, deps.Promotion, deps)
	wireOnPrem(log, &deps, rt, authStore) // license and offline screens (onprem.go)
	srv := api.NewHTTPServer(":"+cfg.Port, api.NewRouter(deps), api.Timeouts{
		ReadHeader: cfg.ReadHeaderTimeout, Read: cfg.ReadTimeout, Write: cfg.WriteTimeout, Idle: cfg.IdleTimeout})

	errc := make(chan error, 1)
	go func() {
		log.Info("listening", "addr", srv.Addr, "runtime", cfg.RuntimeURL)
		errc <- srv.ListenAndServe()
	}()
	select {
	case err := <-errc:
		if !errors.Is(err, http.ErrServerClosed) {
			return err
		}
	case <-ctx.Done():
		log.Info("shutting down")
		sctx, cancel := context.WithTimeout(context.Background(), 10*time.Second)
		defer cancel()
		_ = srv.Shutdown(sctx)
		orch.Wait()
		select { // the hold watcher stops with ctx
		case <-holdsDone:
		case <-sctx.Done():
		}
		select { // the job worker stops with ctx
		case <-jobsDone:
		case <-sctx.Done():
		}
	}
	return nil
}

// wireRewards builds the coin service: Postgres when configured, memory
// otherwise. REWARDS_ENABLED=false switches earning off; REWARDS_RULES (JSON)
// overrides the earning rules (docs/architecture/rewards.md).
func wireRewards(log *slog.Logger, pg *postgres.Store, store application.Store, rec *application.Recorder, proj *projects.Service) *rewards.Service {
	cat, err := rewards.LoadCatalog()
	if err != nil {
		log.Error("rewards: catalog", "err", err)
		return nil
	}
	rules, err := rewards.ParseRules(os.Getenv("REWARDS_RULES"))
	if err != nil {
		log.Warn("rewards: using the default rules", "err", err)
		rules = rewards.DefaultRules()
	}
	if v := strings.ToLower(strings.TrimSpace(os.Getenv("REWARDS_ENABLED"))); v == "false" || v == "0" || v == "off" {
		rules.Enabled = false
	}
	var rs rewards.Store = rewards.NewMemStore()
	if pg != nil {
		rs = pg
	}
	svc := &rewards.Service{Store: rs, Catalog: cat, Rules: rules, Rec: rec, Log: log,
		Agents: func(ctx context.Context, org, id string) bool {
			_, err := store.GetAgent(ctx, org, id)
			return err == nil
		},
		// A task with an approval a human rejected earns nothing.
		Rejected: func(ctx context.Context, org, taskID, requestID string) bool {
			var list []domain.Approval
			var err error
			if l, ok := store.(application.RequestApprovalLister); ok && requestID != "" {
				list, err = l.ListApprovalsByRequest(ctx, org, requestID, nil)
			} else {
				list, err = store.ListApprovals(ctx, org, string(domain.ApprovalRejected))
			}
			if err != nil {
				return false
			}
			for _, a := range list {
				if a.TaskID == taskID && a.Status == domain.ApprovalRejected {
					return true
				}
			}
			return false
		},
	}
	if proj != nil {
		svc.Classifier = proj
	}
	// Every organization starts with coins to spend (REWARDS_WELCOME_COINS, default 1000; 0 turns it off).
	// The grant happens lazily, the first time the organization opens the shop or the office.
	svc.Daily = !strings.EqualFold(strings.TrimSpace(os.Getenv("REWARDS_DAILY_GOAL")), "false") // one mini-goal per day (rewards/daily.go)
	svc.WelcomeCoins = 1000
	if v := strings.TrimSpace(os.Getenv("REWARDS_WELCOME_COINS")); v != "" {
		if n, err := strconv.ParseInt(v, 10, 64); err == nil && n >= 0 {
			svc.WelcomeCoins = n
		}
	}
	return svc
}

// counterStore is where windowed counters (policy limits, anomaly detection)
// persist: Postgres when configured, otherwise process memory (lost on restart).
func counterStore(pg *postgres.Store) counters.Store {
	if pg != nil {
		return pg
	}
	return counters.NewMemStore()
}

// connectPostgres retries so that the backend survives starting before the DB.
func connectPostgres(ctx context.Context, cfg config.Config, log *slog.Logger) (*postgres.Store, error) {
	var lastErr error
	for i := 0; i < 30; i++ {
		pg, err := postgres.Open(ctx, postgres.Options{URL: cfg.DatabaseURL, MigrateURL: cfg.MigrateURL, AppRole: cfg.DBAppRole})
		if err == nil {
			return pg, nil
		}
		lastErr = err
		log.Warn("waiting for postgres", "attempt", i+1, "err", err)
		select {
		case <-time.After(2 * time.Second):
		case <-ctx.Done():
			return nil, ctx.Err()
		}
	}
	return nil, lastErr
}

// traceRetention is TRACE_RETENTION_DAYS (default 30): how long thought-audit traces are kept.
func traceRetention() time.Duration {
	days := application.DefaultTraceRetention
	if n, err := strconv.Atoi(strings.TrimSpace(os.Getenv("TRACE_RETENTION_DAYS"))); err == nil && n > 0 {
		days = n
	}
	return time.Duration(days) * 24 * time.Hour
}

// purgeTracesLoop deletes expired traces once an hour, organization by organization (RLS applies).
func purgeTracesLoop(ctx context.Context, log *slog.Logger, tr *application.Tracer, store application.Store) {
	tick := time.NewTicker(time.Hour)
	defer tick.Stop()
	for {
		orgs := []string{domain.DemoOrgID}
		if l, ok := store.(application.OrgLister); ok {
			if ids, err := l.ListOrgIDs(ctx); err == nil {
				orgs = application.WithDefaultOrg(ids, domain.DemoOrgID)
			}
		}
		for _, org := range orgs {
			if n, err := tr.Purge(ctx, org); err != nil {
				log.Warn("trace purge", "org", org, "err", err)
			} else if n > 0 {
				log.Info("expired traces purged", "org", org, "count", n)
			}
		}
		select {
		case <-ctx.Done():
			return
		case <-tick.C:
		}
	}
}

// wireChatHistory builds the chat history service (docs/architecture/chat-history.md)
// over the store, which implements application.ChatHistoryStore in Postgres and in memory.
func wireChatHistory(cfg application.Config, store application.Store, rec *application.Recorder, proj *projects.Service) *application.ChatHistory {
	hs, ok := store.(application.ChatHistoryStore)
	if !ok {
		return nil
	}
	h := &application.ChatHistory{Store: hs, Core: store, Rec: rec, Cfg: cfg}
	if proj != nil {
		h.ProjectOf = proj.ProjectIDForRequest
	}
	return h
}
