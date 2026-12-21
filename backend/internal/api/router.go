// Package api exposes the REST API and the WebSocket endpoint.
package api

import (
	"aiworkforce/backend/internal/bizrec"
	"aiworkforce/backend/internal/byok"
	"aiworkforce/backend/internal/channels"
	"aiworkforce/backend/internal/contentops"
	"aiworkforce/backend/internal/dataguard"
	"aiworkforce/backend/internal/deptops"
	"aiworkforce/backend/internal/directionops"
	"aiworkforce/backend/internal/docassets"
	"aiworkforce/backend/internal/finrules"
	"aiworkforce/backend/internal/grcops"
	"aiworkforce/backend/internal/holding"
	"aiworkforce/backend/internal/license"
	"aiworkforce/backend/internal/m365"
	"aiworkforce/backend/internal/mailer"
	"aiworkforce/backend/internal/onprem"
	"aiworkforce/backend/internal/qehsops"
	"aiworkforce/backend/internal/siem"
	"aiworkforce/backend/internal/treasuryops"
	"cmp"
	"context"
	"crypto/rand"
	"encoding/hex"
	"encoding/json"
	"errors"
	"log/slog"
	"net/http"
	"net/netip"
	"slices"
	"strconv"
	"strings"
	"sync"
	"time"

	"github.com/go-chi/chi/v5"
	"github.com/go-chi/chi/v5/middleware"
	"github.com/gorilla/websocket"

	"aiworkforce/backend/internal/absences"
	"aiworkforce/backend/internal/academy"
	"aiworkforce/backend/internal/accessreview"
	"aiworkforce/backend/internal/agentbuilder"
	"aiworkforce/backend/internal/agentcatalog"
	"aiworkforce/backend/internal/agentchange"
	"aiworkforce/backend/internal/agenthistory"
	"aiworkforce/backend/internal/agentid"
	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/artifacts"
	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/away"
	"aiworkforce/backend/internal/billing"
	"aiworkforce/backend/internal/branch"
	"aiworkforce/backend/internal/budgetcaps"
	"aiworkforce/backend/internal/capkits"
	"aiworkforce/backend/internal/chargeback"
	"aiworkforce/backend/internal/chatread"
	"aiworkforce/backend/internal/connections"
	"aiworkforce/backend/internal/connectors"
	"aiworkforce/backend/internal/contract"
	"aiworkforce/backend/internal/controls"
	"aiworkforce/backend/internal/customers"
	"aiworkforce/backend/internal/cycles"
	"aiworkforce/backend/internal/deptdefaults"
	"aiworkforce/backend/internal/deptstart"
	"aiworkforce/backend/internal/desk"
	"aiworkforce/backend/internal/directory"
	"aiworkforce/backend/internal/dlp"
	"aiworkforce/backend/internal/docindex"
	"aiworkforce/backend/internal/docretention"
	"aiworkforce/backend/internal/doctemplate"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/drive"
	"aiworkforce/backend/internal/employeetest"
	"aiworkforce/backend/internal/evalcenter"
	"aiworkforce/backend/internal/events"
	"aiworkforce/backend/internal/exceptional"
	"aiworkforce/backend/internal/extagents"
	"aiworkforce/backend/internal/extdocs"
	"aiworkforce/backend/internal/extractions"
	"aiworkforce/backend/internal/feedback"
	"aiworkforce/backend/internal/filecomments"
	"aiworkforce/backend/internal/finreport"
	"aiworkforce/backend/internal/gateway"
	"aiworkforce/backend/internal/glossary"
	"aiworkforce/backend/internal/gmailaddon"
	"aiworkforce/backend/internal/goals"
	"aiworkforce/backend/internal/houserules"
	"aiworkforce/backend/internal/hrlegal"
	"aiworkforce/backend/internal/inboxes"
	"aiworkforce/backend/internal/intake"
	"aiworkforce/backend/internal/integrations"
	"aiworkforce/backend/internal/legalhold"
	"aiworkforce/backend/internal/linkimports"
	"aiworkforce/backend/internal/mcpserver"
	"aiworkforce/backend/internal/meetings" // meetings-block
	"aiworkforce/backend/internal/membership"
	"aiworkforce/backend/internal/memory"
	"aiworkforce/backend/internal/mytasks"
	"aiworkforce/backend/internal/notify"
	"aiworkforce/backend/internal/offices"
	"aiworkforce/backend/internal/officetemplates"
	"aiworkforce/backend/internal/opsit"
	"aiworkforce/backend/internal/orgchart"
	"aiworkforce/backend/internal/outcomes"
	"aiworkforce/backend/internal/overrides"
	"aiworkforce/backend/internal/peoplechat"
	"aiworkforce/backend/internal/personquota"
	"aiworkforce/backend/internal/piimode"
	"aiworkforce/backend/internal/pilots"
	"aiworkforce/backend/internal/portal"
	"aiworkforce/backend/internal/positions"
	"aiworkforce/backend/internal/presence"
	"aiworkforce/backend/internal/projects"
	"aiworkforce/backend/internal/projectteams"
	"aiworkforce/backend/internal/promotion"
	"aiworkforce/backend/internal/publicapi"
	"aiworkforce/backend/internal/push"
	"aiworkforce/backend/internal/quality"
	"aiworkforce/backend/internal/reconreview"
	"aiworkforce/backend/internal/redteam"
	"aiworkforce/backend/internal/reorg"
	"aiworkforce/backend/internal/requestlib"
	"aiworkforce/backend/internal/rewards"
	"aiworkforce/backend/internal/rituals"
	"aiworkforce/backend/internal/rollout"
	"aiworkforce/backend/internal/sandbox"
	"aiworkforce/backend/internal/sessiontrace"
	"aiworkforce/backend/internal/sharedsvc"
	"aiworkforce/backend/internal/skills"
	"aiworkforce/backend/internal/slackapp"
	"aiworkforce/backend/internal/slo"
	"aiworkforce/backend/internal/status"
	"aiworkforce/backend/internal/tenantdata"
	"aiworkforce/backend/internal/tenure"
	"aiworkforce/backend/internal/triggers"
	"aiworkforce/backend/internal/trust"
	"aiworkforce/backend/internal/webtool"
	"aiworkforce/backend/internal/xreq"
)

// Deps are the collaborators of the HTTP layer.
type Deps struct {
	Cfg     application.Config
	Queries *application.Queries
	Orch    *application.Orchestrator
	// ReceiptOCR reads photos of receipts for the expense review (nil = the orchestrator's OCR).
	ReceiptOCR application.OCRRuntime
	Approvals  *application.Approvals
	// Standing serves "always allow this kind of action in this project" (standing.go). Optional.
	Standing *application.StandingService
	// Initiative serves the proactive suggestions and their budget (initiative.go). Optional.
	Initiative *application.InitiativeService
	// Outcomes keeps the baselines of the kinds of work and the per-person usage detail switch (outcomes.go). Optional.
	Outcomes outcomes.Store
	// InitiativeScanner evaluates the metric signals on demand (POST /initiatives/scan). Optional.
	InitiativeScanner *application.InitiativeScanner
	// Watchdog serves /stalled-work and /tasks/{id}/stall (watchdog.go): stalled work and its recovery. Optional.
	Watchdog *application.Watchdog
	// DevilsAdvocate serves /approvals/{id}/counterargument (devils_advocate.go): the advisory review of a
	// high-risk approval. Optional: nil leaves the routes unmounted.
	DevilsAdvocate *application.DevilsAdvocate
	// Rehearsal serves the rehearsal switches, the "would have done" log and the human verdicts (rehearsal.go, B9). Optional.
	Rehearsal *application.RehearsalService
	// Debates serves /debates (debates.go): team debates before a decision (B5). Optional: nil leaves the routes
	// unmounted.
	Debates *application.Debates
	// Audit serves GET /audit, /audit/export and /audit/verify; Policy-related
	// rules are served from OrgConfig (/policy/rules). Both optional.
	Audit   *application.AuditService
	Store   application.Store
	Runtime application.Runtime
	Hub     *events.Hub
	Log     *slog.Logger

	// AuthEnabled protects /api/v1 (except /healthz and /auth/*) and /ws with
	// JWT bearer tokens; the tenant then comes from the token. Auth must be
	// set and AuthRoutes (login/register/refresh...) is mounted at /api/v1/auth.
	AuthEnabled bool
	Auth        *auth.Service
	// License gates writes when an on-premise license is missing or expired (license.go); LicenseUsage reports seats and
	// departments in use; RuntimeEndpoints lists the model hosts the runtime reports (offline audit). All optional.
	License          *license.Manager
	LicenseUsage     func(ctx context.Context, org string) (seats, departments int)
	RuntimeEndpoints func(ctx context.Context) []onprem.Endpoint
	// OrgConfig serves workflow templates, onboarding, org settings/tone and
	// schedules (see orgconfig.go). Optional: nil leaves those routes unmounted.
	OrgConfig *application.OrgConfig
	// ModelPolicy serves GET/PUT /settings/model-policy (owner/admin). Optional.
	ModelPolicy *application.ModelPolicyService
	// LLM serves /settings/llm (bring-your-own-model credentials; owner/admin). Optional.
	LLM        *application.LLMService
	AuthRoutes http.Handler
	// InvitationRoutes (auth on) is mounted at /api/v1/invitations.
	InvitationRoutes http.Handler
	// Enterprise identity (docs/architecture/identity.md). All optional; they exist only when auth is on.
	// SSORoutes (public) -> /api/v1/sso, IdentityRoutes (org admins) -> /api/v1/identity, SCIMRoutes (IdP bearer token) -> /api/v1/scim/v2.
	SSORoutes, IdentityRoutes, SCIMRoutes http.Handler
	// Conns, Controls and Gateway serve the connections / controls endpoints
	// (see connections.go and controls.go). All optional: when nil the routes
	// are not mounted and the API is exactly as before.
	Conns    *connections.Service
	Controls *controls.Service
	Gateway  *gateway.Gateway
	// Projects serves /projects, /project-templates and /approvals/batch
	// (projects.go); Artifacts serves /artifacts and /projects/{id}/workspace
	// (artifacts.go). Both optional: when nil the routes are not mounted.
	Projects  *projects.Service
	Artifacts *artifacts.Service
	// Drive serves /drive/* (drive.go): the organization's files. Optional.
	Drive *drive.Service
	// OCR (optional) reads scanned pages into text with their position (answer_sources.go).
	OCR *drive.OCRService
	// AgentFolders (optional) evaluates the folder access of agents for /agents/{id}/folder-access and
	// /drive/folder-access (folder_access.go) with the project directory; nil = Drive without project folders.
	AgentFolders *drive.AgentFS
	// DocIndex serves /drive/passages, /drive/index/status and /settings/doc-index (docsearch.go):
	// passage search with citations over the drive (capability 6). Optional.
	DocIndex *docindex.Service
	// --- meetings (BEGIN) --- docs/architecture/meetings.md
	// Meetings serves /meetings/* (meetings.go) and the public ICS feed /calendar/feed/{token}.ics. Optional.
	Meetings *meetings.Service
	// --- meetings (END) ---
	// Sandbox serves /settings/code-execution and /code-runs (code.go); SandboxAvailable
	// says whether a runner is configured. Optional.
	Sandbox          *sandbox.Service
	SandboxAvailable bool
	// Web serves /settings/web (web.go): the web tool setting and today's usage. Optional.
	Web *webtool.Service
	// >>> corporate organization model (orgchart.go): departments, org chart, job descriptions, delegation, industries. Optional.
	OrgChart *orgchart.Service
	// Offices serves /offices/*, /agents/directory, /agents/{id}/access and /memory/notes (offices.go): E2 offices,
	// agent owners and visibility, office and personal memory. Optional.
	Offices *offices.Service
	// DocAssets serves the clause playbook and the PowerPoint template of a department (docassets.go). Optional.
	DocAssets *docassets.Service
	// <<< corporate organization model
	// SoD serves /periods (periods closed by a sign-off and their reopening, periods.go). Optional.
	SoD *application.SoD
	// Skills serves /skills/* and /agents/{id}/skills (skills.go). Optional.
	Skills *skills.Service
	// Caps serves /capabilities/*, /offices/{id}/capabilities and /agents/{id}/capabilities (capabilities.go). Optional.
	Caps *capkits.Service
	// Positions serves /offices/{id}/positions/* and /agents/{id}/position (positions.go): the positions inside a
	// department with their skills and library. Optional.
	Positions *positions.Service
	// Reorg serves /agents/{id}/move and /offices/{id}/merge (reorg.go): move an agent, merge departments. Optional.
	Reorg *reorg.Service
	// Branch serves the branch operations of the department tree (office_branch.go): the preview and the confirmed move,
	// closing and restoring a branch, autonomy ceilings and the split of a budget. Optional.
	Branch *branch.Service
	// DeptDefaults serves /offices/{id}/defaults (dept_defaults.go): the rules of a department (starting level, monthly
	// cap per agent, "nothing leaves without approval") that its positions and agents inherit. Optional.
	DeptDefaults *deptdefaults.Service
	// Overrides serves DELETE /agents/{id}/overrides/{setting} and tells /agents/{id}/config which values are the
	// agent's own (overrides.go). Optional.
	Overrides overrides.Store
	// SkillTests serves /skills/{id}/tests/* (skill_tests.go): saved cases and test runs of a skill. Optional.
	SkillTests *skills.Tester
	// Memory serves /agents/{id}/memory (memory.go): the long-term memory. Optional.
	Memory *memory.Service
	// Rewards serves /rewards/* and /shop/* (rewards.go): the coin wallet,
	// ledger, catalog, purchases, equipment and office items. Optional.
	Rewards *rewards.Service
	// Quality serves /quality/agents, /agents/{id}/quality and the golden cases (quality.go): the advisory score. Optional.
	Quality *quality.Service
	// Trust serves /agents/{id}/trust, /trust/agents and /trust/proposals/* (trust.go): the trust ladder (B1). Optional.
	Trust *trust.Service
	// TrustShadow serves shadow mode (/agents/{id}/shadow/*): the agent proposes in rehearsal, a person decides alone first. Optional.
	TrustShadow *trust.ShadowService
	// EmployeeTests serves /agents/{id}/employee-test/* (employee_test.go): the owner's cases run in rehearsal. Optional.
	EmployeeTests *employeetest.Service
	// EvalCenter serves /eval-sets, /agents/{id}/evals and /eval-runs (alm.go): batch evaluations in rehearsal. Optional.
	EvalCenter *evalcenter.Service
	// Promotion serves /agents/{id}/environments, /promotions and /promotion-requirements (alm.go): draft, test, production, with approvals and mandatory evaluations. Optional.
	Promotion *promotion.Service
	// RedTeam serves /redteam/* and /agents/{id}/redteam (redteam.go): the automatic security tests of the agents, with a report for auditors. Optional.
	RedTeam *redteam.Service
	// Feedback keeps the thumbs of usefulness on the answers of the agents (feedback.go). Optional.
	Feedback feedback.Store
	// AgentCatalog serves /agent-catalog/* (agent_catalog.go): agents shared with the other departments after a review. Optional.
	AgentCatalog *agentcatalog.Service
	// AgentBuilderStore keeps the drafts of "Crear un agente" and of the imports from other platforms (agent_builder.go). nil = off.
	AgentBuilderStore agentbuilder.Store
	// Tenure keeps the end dates of temporary helpers and where a catalog copy came from (agent_tenure.go). Optional.
	Tenure *tenure.Service
	// Intake keeps the ficha of each agent (purpose, data, risk, approval) that lets a new agent work for real (agent_intake.go). Optional.
	Intake *intake.Service
	// ExtAgents is the registry of external agents (agents built on other platforms) with governed calls (external_agents.go). Optional.
	ExtAgents *extagents.Service
	// DocRetention is the retention of documents by type with a janitor and a preview (document_retention.go). Optional.
	DocRetention *docretention.Service
	// Evidence builds the signed audit-evidence package for SOC 2 / ISO 27001 reviews (evidence_status.go). Optional.
	Evidence EvidenceBuilder
	// Status serves the public status page data (evidence_status.go). Optional.
	Status *status.Service
	// Pilots is the bounded pilot of a corporation: sponsor, named people, criteria, dashboard, decision (pilots.go). Optional.
	Pilots *pilots.Service
	// Academy serves /academy/* (academy.go): the training centre, the certification exams and Mi equipo. Optional.
	Academy *academy.Service
	// DeptStart serves the first week, the practice mode, the success criteria and the champions (dept_start.go). Optional.
	DeptStart deptstart.Store
	// DeptMetrics measures the success criteria with the data the platform keeps, never with practice work. Optional.
	DeptMetrics pilots.Metrics
	// RequestLibrary serves /request-library (request_library.go): ready-to-use requests with blanks per department. Optional.
	RequestLibrary requestlib.Store
	// Permissions serves /permissions and /agents/{id}/permissions/* (permissions.go): approval permissions per agent. Optional.
	Permissions *application.PermissionsService
	// Rituals serves /rituals/* and /settings/rituals (rituals.go): the daily stand-up and the weekly retro. Optional.
	Rituals *rituals.Service
	// Away serves /away-summary (away.go): "while you were away", what happened since the caller's last visit. Optional.
	Away *away.Service
	// Absences serves /me/absence and /absences (absences.go): the substitute approver while someone is away. Optional.
	Absences *absences.Service
	// HouseRules serves /rules (house_rules.go): "Cómo trabajamos", the instructions every agent follows. Optional.
	HouseRules *houserules.Service
	// DocTemplates and Glossary serve /doc-templates and /glossary (doc_templates.go): «Mi plantilla» and the words of each department. Optional.
	DocTemplates *doctemplate.Service
	// FinMappings and ReconReviews serve /finance/bank-mappings and /finance/reviews (finreport.go). Optional.
	FinMappings  finreport.Mappings
	ReconReviews *reconreview.Service
	Glossary     *glossary.Service
	// DataGuard (zero retention, regions), BYOK (the company's own key), Holding (several companies) and Channels (API, department
	// e-mail and intranet widget entry points) serve dataguard.go, holding.go and channels.go. All optional: nil leaves its routes off.
	DataGuard *dataguard.Service
	BYOK      *byok.Manager
	// SIEM serves /settings/siem (siem.go): export of the audit trail to the company's security systems. Optional.
	SIEM     *siem.Service
	Holding  *holding.Service
	Channels *channels.Service
	// ChannelMailer answers e-mails received by a department address (nil = no reply by e-mail).
	ChannelMailer mailer.Mailer
	// PIIMode serves /offices/{id}/pii-mode (pii_mode.go): what the agents of a department do with national and bank identifiers. Optional.
	PIIMode *piimode.Service
	// AgentID serves the identity card of every agent, the revocation of its credentials, the key rotation, the public JWKS
	// and the introspection of the public API (agent_identity.go). Optional.
	AgentID *agentid.Service
	// Sessions serves /requests/{id}/trace and /session-traces: the end-to-end trace of one conversation (session_trace.go). Optional.
	Sessions *sessiontrace.Builder
	// RequestedBy (optional) tells who asked for a request; nil = the orchestrator's run record. Used by the trace.
	RequestedBy func(ctx context.Context, org, id string) string
	// SLO serves /observability/slo and the Prometheus metrics of the public API (observability.go). Optional.
	SLO *slo.Service
	// Triggers serves the event triggers of a department (triggers.go) and the public POST /triggers/{id}/events. Optional.
	Triggers *triggers.Service
	// Cycles serves the calendar of a department (country, business days, its cycle and the one-click recurring tasks) and the
	// suggestions of the chat that follow the moment of the cycle (cycles.go). Optional.
	Cycles *cycles.Service
	// MyTasks serves the scheduled tasks of a person (my_tasks.go), Extractions the extraction of a watched folder to a table
	// (extractions.go) and Voice the dictation of the composer (voice.go). All optional: nil leaves its routes off.
	MyTasks     *mytasks.Service
	Extractions *extractions.Service
	Voice       *VoiceDeps
	// DLP serves the data-protection rules (dlp.go); the gateway reads the same service. Optional.
	DLP *dlp.Service
	// Customers serves /customers/* (customers.go): the customer district, clones and scoped folders (B12). Optional.
	Customers *customers.Service
	// Content serves the claim library, brand voice, editorial calendar, AI-content register and comment classifier
	// (bizwork.go); Direction the agreements, OKR, portfolio, board packs and budget capture. Optional.
	Content   *contentops.Service
	Direction *directionops.Service
	// Treasury, Compliance and Quality serve the working records of Tesorería, Cumplimiento/Riesgos/Auditoría interna and Calidad y EHS (trades.go). Optional.
	Treasury   *treasuryops.Service
	Compliance *grcops.Service
	QualityOps *qehsops.Service
	// DeptOps serves /deptops/* and /fin/tax-id/validate (deptops.go): month close, FP&A, supplier file, frameworks,
	// orders, quotation table and spend. VIES is the optional EU VAT checker (without it, «sin verificar»). Optional.
	DeptOps *deptops.Service
	VIES    finrules.VIESChecker
	// Goals serves /goals and the "contributes to" of requests and reports (F1, goals.go). Optional.
	Goals *goals.Service
	// FileComments serves the comments anchored to a passage of a file and the request "change this passage" (F7, drive_comments.go). Optional.
	FileComments *filecomments.Service
	// OfficeTemplates serves /office-templates (F3, office_templates.go): save a department as a template file and
	// install it in another organization. Optional: nil leaves the routes unmounted.
	OfficeTemplates *officetemplates.Library
	// LinkImports serves /link-imports/* (linkimports.go): import from a link, once or on a schedule. Optional.
	LinkImports *linkimports.Service
	// Portal serves the client portal (portal.go): branding, share links and the public read-only page.
	// PortalLimiter throttles the public endpoints per client address (TrustedProxies decides when
	// X-Forwarded-For is honoured); nil = an in-process limiter. Optional: nil Portal leaves the routes off.
	Portal         *portal.Service
	PortalLimiter  auth.Limiter
	TrustedProxies []netip.Prefix
	// Inboxes serves the data inboxes (inboxes.go): admin routes under /data-inboxes and the public
	// POST /inbox/{id} (bearer token only). InboxLimiter counts the public pushes per client address and per
	// inbox (nil = an in-process limiter). InboxBaseURL is the public API base (".../api/v1") used to show the
	// absolute push URL ("" = the UI composes it). Optional: nil Inboxes leaves the routes off.
	Inboxes      *inboxes.Service
	InboxLimiter auth.Limiter
	InboxBaseURL string
	// Connectors serves the network connectors (connectors.go): admin routes under /connectors and, through
	// ConnectorHandler, the public routes the connector program calls (/connector/enrol, /link, /download).
	// ConnectorLimiter throttles those per client address (nil = an in-process limiter). Optional.
	Connectors       *connectors.Service
	ConnectorHandler *connectors.Handler
	ConnectorLimiter auth.Limiter
	// Chats serves the chat history (chat_history.go): the enriched GET /conversations,
	// rename/archive/delete and /chats/*. Optional: nil keeps the plain list.
	Chats *application.ChatHistory
	// Commands serves the slash commands (commands.go): /commands, /commands/run ... Optional.
	Commands *CommandsDeps
	// Push serves /push/* (push.go); nil disables Web Push. Rec audits
	// subscription changes (optional).
	Push *push.Service
	Rec  *application.Recorder
	// Profiles, V2 and Tracer serve the agent work profile and the thought audit
	// (v2.go); all optional. The intervention endpoints use Orch.
	Profiles *application.ProfileService
	V2       application.V2Store
	Tracer   *application.Tracer
	// History keeps the configuration history of every agent and serves /agents/{id}/versions (agent_history.go, F4):
	// build it with NewAgentHistory. Optional: nil leaves the routes and the recording hook off.
	History *agenthistory.Service
	// TenantData serves /org/export and /org/deletion (tenantdata.go): GDPR export and deletion. Optional.
	TenantData *tenantdata.Service
	// --- governance (BEGIN): admin console, reports, retention, API tokens, webhooks (governance_wire.go) ---
	Governance *GovernanceDeps
	// Contracts (optional) keeps the contract of the organizations on the Corporativo plan: GET /contract (contract.go).
	Contracts contract.Store
	// Exceptional (optional) is the exceptional access to a private department (functions.go); nil leaves the routes off.
	Exceptional *exceptional.Service
	// ChatRead (optional) is the company's rule on reading the personal chats of the people (chat_read.go); nil: the
	// settings and the employee's notice are off, and nobody's personal chat is readable by compliance.
	ChatRead *chatread.Service
	// PersonQuota (optional) is the monthly quota per person (person_quota.go); nil leaves the routes and the gate off.
	PersonQuota *personquota.Service
	// BudgetCaps (optional) is the mode and period of the spending caps and the requests for an extra amount
	// (budget_caps.go); nil leaves the routes off.
	BudgetCaps *budgetcaps.Service
	// Chargeback (optional) is «Imputación»: the monthly allocation to cost centres, its close and export (chargeback.go); nil
	// leaves the routes off.
	Chargeback *chargeback.Service
	// Directory (optional) is the company's directory from its identity provider: department and manager, the mapping to
	// offices and its review queue (directory.go); nil leaves the routes off. AccessReviews (optional) is the periodic
	// certification of access (access_reviews.go); nil leaves the routes off.
	Directory     *directory.Service
	AccessReviews *accessreview.Service
	// Corporate (optional) groups the corporate-purchase features: deployment by waves, invoices and annual budgets,
	// approval SLAs and the signed external approval (corporate.go); nil leaves their routes off.
	Corporate *CorporateDeps
	// HRLegal (optional) is the work of RR. HH. and Legal: contract calendar, transparency pack, payroll pre-review,
	// confidential cases, e-signature hand-off, records of processing (hr_legal.go); HRRoster lists the people of
	// departments for the training calendar. nil leaves the routes off.
	HRLegal  *hrlegal.Service
	HRRoster hrlegal.Roster
	// OpsIT (optional) is the work of Operations and IT: frontline capture, guided forms, procedures with a review date,
	// the IT window, access flows, change windows, ITSM hand-off and inventory (internal/opsit, migration 1540).
	OpsIT *opsit.Service
	// ExtDocs (optional) reads the company's Microsoft 365 and Google Drive where they live, with each person's permissions
	// (extdocs.go); nil leaves the routes off.
	ExtDocs *extdocs.Service
	// Desk (optional) is the department help desk, «Ventanilla» (desk.go); nil leaves the routes off. DeskLibrary is
	// the door to the published documents (used here only to name the folder).
	Desk        *desk.Service
	DeskLibrary desk.Library
	// Xreq (optional) is "Pedir a otro departamento" (xreq.go); nil leaves the routes off.
	Xreq *xreq.Service
	// Sales (optional) groups the services of Sales and Customer Service (sales_service.go); nil leaves the routes off.
	Sales *SalesHub
	// Membership (kinds of person, sponsors, end dates, secondary departments), Teams (cross-department project teams) and
	// Shared (departments marked as shared services) are structure.go; nil leaves their routes off. PrimaryOffice (optional)
	// is the department of a person in the org chart.
	Membership    *membership.Service
	Teams         *projectteams.Service
	Shared        *sharedsvc.Registry
	PrimaryOffice func(ctx context.Context, org, user string) string
	// AgentChange (optional) is "Pedir un cambio a mi agente" (agent_change.go); nil leaves the routes off. Needs Offices.
	AgentChange *agentchange.Service
	// --- governance (END) ---
	// >>> human presence (docs/architecture/presence.md); both optional, nil leaves the routes and the ws hooks off.
	Presence   *presence.Hub
	PeopleChat *peoplechat.Service
	// <<< human presence
	// ---- BEGIN approvals-notify (docs/architecture/approvals-notify.md) ----
	// Notify serves /notify/* (signed approval links, channel settings) and /plan/usage; Daily-goal
	// reads Rewards. Optional: nil leaves those routes unmounted.
	Notify *notify.Service
	// PlanSelfServe lets an owner change the plan with PUT /plan (PLAN_SELF_SERVE): there is no payment provider yet,
	// so it is for early access and demos; off, the UI offers to write to sales instead.
	PlanSelfServe bool
	// Billing charges the plans with ONVO Pay (ONVO_SECRET_KEY): subscribe, confirm, cancel and the webhook
	// (billing.go). When it is set, plan changes only happen by paying (PUT /plan is off). Optional.
	Billing *billing.Service
	// ---- END approvals-notify ----
	// Slack serves the two-way Slack channel for humans (slack_mount.go): the signed public request URLs, the
	// settings card and the account link. Optional: nil leaves the routes unmounted.
	Slack *slackapp.Service
	// Gmail serves the Gmail add-on (gmail_mount.go): the identity-token authenticated calls of the side panel and the
	// settings card. Optional: nil leaves the routes unmounted.
	Gmail *gmailaddon.Service
	// PublicApps are the apps of the public API (public_apps.go); PublicDirectory resolves the person a service key acts
	// for. Optional: nil leaves them off (the legacy API tokens keep working).
	PublicApps      *publicapi.Service
	PublicDirectory publicapi.Directory
	// MCPRules keeps the company's and departments' switches of the MCP tools (mcp_wire.go); nil = in memory.
	MCPRules mcpserver.RuleStore
	// MCPConfirms keeps the second-confirmation codes of the destructive MCP tools; nil = in memory.
	MCPConfirms mcpserver.ConfirmStore
	// MCPPending keeps the confirmations of destructive MCP tools that the person decides on screen; nil = in memory.
	MCPPending mcpserver.PendingStore
	// VendorIntegrations is the v1 switch of vendor-specific integrations (VENDOR_INTEGRATIONS, internal/integrations):
	// it gates the Slack channel routes and is reported to the UI in GET /org/settings. nil = every vendor
	// integration on (package tests); the server always sets it (default off).
	VendorIntegrations *integrations.Policy
	// M365 is the Microsoft 365 entry (Teams bot and Office add-ins, internal/m365); M365Config what the deployment registered in
	// Microsoft. Optional: nil leaves the routes unmounted.
	M365       *m365.Service
	M365Config M365Config
	// AllowedOrigins is the CORS/WebSocket origin allow-list (see originPolicy).
	AllowedOrigins []string
	// EnableDemoReset registers POST /api/v1/demo/reset (admin role when auth is on).
	EnableDemoReset bool
	// MaxBodyBytes caps JSON request bodies (default 1 MiB).
	MaxBodyBytes int64
	// WSMaxAge closes a WebSocket after this long so that clients must
	// reconnect with a fresh access token (0 = unlimited; main sets the access
	// token lifetime when auth is on).
	WSMaxAge time.Duration
}

type server struct {
	Deps
	origins  originPolicy
	upgrader websocket.Upgrader
	seeded   sync.Map // org id -> struct{}: orgs whose agents were verified
	// provisioned: org|user -> struct{}: people whose E1 profile (agents, team) was checked (teams.go)
	provisioned sync.Map
	cmds        *commandsState
	builder     *agentbuilder.Service // "Crear un agente" (agent_builder.go)
	// mcp is the first-party MCP server; its tools run through mcpRouter, the router of this same server (mcp_wire.go).
	mcp       *mcpserver.Server
	mcpRouter http.Handler
}

// OfficeTree is the departments as the model rules need them (nil when they cannot be read).
func OfficeTree(offs *offices.Service) func(ctx context.Context, org string) []application.OfficeNode {
	return func(ctx context.Context, org string) []application.OfficeNode {
		m, err := offs.Model(ctx, org)
		if err != nil {
			return nil
		}
		out := []application.OfficeNode{}
		for _, o := range m.Offices() {
			out = append(out, application.OfficeNode{ID: o.ID, Name: o.Name, ParentID: o.ParentID, General: o.General})
		}
		return out
	}
}

// NewRouter builds the chi router.
func NewRouter(d Deps) http.Handler {
	if d.MaxBodyBytes <= 0 {
		d.MaxBodyBytes = 1 << 20
	}
	s := &server{Deps: d, origins: newOriginPolicy(d.AllowedOrigins, d.AuthEnabled)}
	if d.ModelPolicy != nil && d.Offices != nil && d.ModelPolicy.OfficeTree == nil {
		d.ModelPolicy.OfficeTree = OfficeTree(d.Offices) // the tree the department ceilings of the model routing go down
	}
	if d.PersonQuota != nil && d.Offices != nil && d.PersonQuota.Branches == nil {
		d.PersonQuota.Branches = d.Offices.AccountBranches // the limit of an account follows its department
	}
	if d.AgentBuilderStore != nil {
		s.builder = s.newAgentBuilder()
	}
	if d.M365 != nil {
		d.M365.Assistant = m365Assistant{s} // the router of /asistente run as a person (m365.go)
	}
	// The channels that bring a person's question in answer through the same router as the employee chat.
	if d.Slack != nil {
		d.Slack.Ask = s.EntryAsker()
	}
	if d.Gmail != nil {
		d.Gmail.Ask, d.Gmail.Requests, d.Gmail.Files = s.EntryAsker(), s.EntryRequester(), s.EntryDeliverables()
	}
	if d.PublicApps != nil {
		s.mcp = mcpserver.New(mcpBackend{s}, d.MCPRules)
		if d.MCPConfirms != nil {
			s.mcp.Confirms = d.MCPConfirms
		}
		if d.MCPPending != nil {
			s.mcp.Pending = d.MCPPending
		}
	}
	s.upgrader = websocket.Upgrader{ReadBufferSize: 1024, WriteBufferSize: 4096, CheckOrigin: s.checkOrigin}
	r := chi.NewRouter()
	r.Use(middleware.RequestID, middleware.Recoverer, s.cors)
	r.Get("/healthz", s.healthz)
	r.With(s.wsToken, s.authenticate, s.tenant).Get("/ws", s.ws)
	r.Route("/api/v1", func(r chi.Router) {
		r.Use(s.licenseGate)
		r.Get("/healthz", s.healthz)
		if d.AuthEnabled && d.AuthRoutes != nil {
			r.Mount("/auth", d.AuthRoutes)
			if d.InvitationRoutes != nil {
				r.Mount("/invitations", d.InvitationRoutes)
			}
		} else {
			// Open demo: the frontend asks here whether to show the login.
			r.Get("/auth/config", auth.AuthConfigHandlerHelpers(false, false, false, false, d.Cfg.HelpersEnabled))
		}
		// ---- enterprise identity: SSO, verified domains, policy, SCIM (own auth inside each handler) ----
		if d.AuthEnabled {
			if d.SSORoutes != nil {
				r.Mount("/sso", d.SSORoutes)
			}
			if d.IdentityRoutes != nil {
				r.Mount("/identity", d.IdentityRoutes)
			}
			if d.SCIMRoutes != nil {
				r.Mount("/scim/v2", d.SCIMRoutes)
			}
		}
		// ---- end enterprise identity ----
		// The OAuth callback is public (the browser comes back from the provider
		// without a bearer token); it is verified by its single-use state.
		s.mountOAuthCallback(r)
		s.mountStatusPublic(r)    // public status page: health of the components and the published incidents
		s.mountNotifyPublic(r)    // approvals-notify: the public landing page of the signed links
		s.mountBillingPublic(r)   // ONVO webhook, authenticated by the X-Webhook-Secret header
		s.mountSlackPublic(r)     // Slack channel: request URLs authenticated by the Slack signature
		s.mountM365Public(r)      // Microsoft 365: the Teams bot endpoint and the Office add-ins (m365.go)
		s.mountGmailPublic(r)     // Gmail add-on: calls authenticated by the Google identity token of the person
		s.mountMeetingsPublic(r)  // meetings: public ICS feed (secret token in the URL)
		s.mountPortalPublic(r)    // client portal: the read-only page of a share link (token in the body)
		s.mountInboxesPublic(r)   // data inboxes: POST /inbox/{id}, Authorization: Bearer <inbox token>
		s.mountTriggersPublic(r)  // event triggers: POST /triggers/{id}/events, authenticated by its HMAC signature
		s.mountChannelsPublic(r)  // entry points: API token, department e-mail webhook, intranet widget (channels.go)
		s.mountConnectorPublic(r) // network connectors: enrol, link, download (each authenticated by its own token)
		s.mountExtDocsPublic(r)   // Microsoft 365 / Google Drive: where the consent screen returns the person
		s.mountAcademyPublic(r)   // training centre: the catalogue and the public verification of a certificate
		r.Group(func(r chi.Router) {
			r.Use(s.authenticate, s.tenant, s.pilotGate, s.historyHook) // F4: every change of an agent leaves a version (agent_history.go)
			r.With(s.can(auth.PermAgentsRead)).Get("/agents", s.listAgents)
			r.With(s.can(auth.PermAgentsRead)).Get("/agents/{id}", s.getAgent)
			r.With(s.can(auth.PermAgentsRead)).Get("/agents/{id}/detail", s.agentDetail)
			r.With(s.can(auth.PermTasksRead)).Get("/tasks", s.listTasks)
			r.With(s.can(auth.PermTasksRead)).Get("/tasks/{id}", s.getTask)
			r.With(s.can(auth.PermRequestsCreate)).Post("/requests", s.createRequest)
			r.With(s.can(auth.PermRequestsRead)).Get("/requests", s.listRequests)
			r.With(s.can(auth.PermRequestsRead)).Get("/requests/{id}", s.getRequest)
			r.With(s.can(auth.PermRequestsRead)).Get("/requests/{id}/audit", s.getRequestAudit)
			s.mountHelpers(r) // temporary helpers: accept, decline, stop, retry (helpers.go); 404 while HELPERS_ENABLED is off
			r.With(s.can(auth.PermConversationsRead)).Get("/conversations", s.listConversations)
			s.mountChatHistory(r)
			r.With(s.can(auth.PermConversationsRead)).Get("/conversations/{id}/messages", s.listMessages)
			r.With(s.can(auth.PermConversationsPost)).Post("/messages", s.postChat)
			r.With(s.can(auth.PermConversationsPost)).Post("/conversations/{id}/messages", s.postMessage)
			r.With(s.can(auth.PermApprovalsRead)).Get("/approvals", s.listApprovals)
			r.With(s.can(auth.PermApprovalsRead)).Get("/approvals/inbox", s.getApprovalInbox)
			// Deciding approvals is a privileged action: admin/owner, or (D3) a responsible of the agent's office.
			r.With(s.workApproval, s.canDecide).Post("/approvals/{id}/decision", s.decide)
			r.With(s.can(auth.PermReportsRead)).Get("/reports", s.listReports)
			r.With(s.can(auth.PermReportsRead)).Get("/reports/{id}", s.getReport)
			r.With(s.can(auth.PermReportsRead)).Get("/reports/{id}/evidence", s.reportEvidence) // B6 evidence chain
			r.With(s.can(auth.PermActivityRead)).Get("/activity", s.activity)
			r.With(s.can(auth.PermMetricsRead)).Get("/metrics", s.metrics)
			s.mountOrgConfig(r)
			s.mountModelPolicy(r)
			s.mountLLM(r)
			s.mountLicense(r)
			s.mountAudit(r)
			s.mountCost(r)
			s.mountConnections(r)
			s.mountControls(r)
			s.mountProjects(r)
			s.mountGoals(r)
			s.mountContentOps(r)
			s.mountDirectionOps(r)
			s.mountTrades(r)
			s.mountDeptOps(r)
			s.mountProjectInputs(r)
			s.mountStanding(r)
			s.mountInitiative(r)
			s.mountWatchdog(r) // F6: stalled work and its recovery (watchdog.go)
			s.mountOutcomes(r)
			s.mountDevilsAdvocate(r)
			s.mountRehearsal(r)
			s.mountDebates(r)
			s.mountRoles(r)
			s.mountArtifacts(r)
			s.mountDrive(r)
			s.mountFolderAccess(r) // folder access per agent
			s.mountDocSearch(r)
			s.mountMeetings(r) // meetings
			s.mountCode(r)
			s.mountWeb(r)
			s.mountOrgChart(r)  // corporate organization model
			s.mountOffices(r)   // E2 offices, agent owners and visibility, team memory
			s.mountDocAssets(r) // playbooks and PowerPoint templates of a department (docassets.go)
			s.mountFunctions(r) // functions of direction and exceptional access (functions.go)
			s.mountDirection(r) // panel of direction (direction.go)
			s.mountReorg(r)
			s.mountPositions(r)     // positions inside a department: skills and library per position (positions.go)
			s.mountDeptAuthority(r) // approval tiers of a department on top of the company's matrix (dept_authority.go)
			s.mountDeptDefaults(r)  // rules of a department: what its positions and agents inherit (dept_defaults.go)
			s.mountOverrides(r)     // go back to the inherited value of a setting (overrides.go)
			s.mountAgentConfig(r)   // one screen "Configurar agente": every setting with its origin (agent_config.go)
			s.mountSkills(r)
			s.mountCapabilities(r) // kits, catalog and inheritance of skills, tools and connections (capabilities.go)
			s.mountMemory(r)
			s.mountRewards(r)
			s.mountQuality(r)
			s.mountTrust(r)
			s.mountTrustEvidence(r)
			s.mountEmployeeTests(r)
			s.mountFeedback(r)       // thumb of usefulness per answer, utility per agent and department (feedback.go)
			s.mountAgentCatalog(r)   // company catalog of agents with a quality gate (agent_catalog.go)
			s.mountAgentBuilder(r)   // no-code builder of agents and importer from other platforms (agent_builder.go)
			s.mountExternalAgents(r) // agents of other platforms registered here: governed calls, kill switch (external_agents.go)
			s.mountEvidence(r)       // signed evidence package for the auditor: compliance or platform function (evidence_status.go)
			s.mountDocRetention(r)   // retention of documents by type: policies down the tree, janitor, preview (document_retention.go)
			s.mountPilots(r)         // bounded pilot: named people, criteria, dashboard, decision (pilots.go)
			s.mountAgentIntake(r)    // ficha of the agent: purpose, data, risk, go-live approval, inventory export (agent_intake.go)
			s.mountAgentTenure(r)    // temporary helpers: end date, extend, let it end (agent_tenure.go)
			s.mountAcademy(r)        // training centre: progress, exams and Mi equipo (academy.go)
			s.mountDeptStart(r)      // first week, practice mode, success criteria, champions (dept_start.go)
			s.mountRequestLibrary(r) // library of ready-to-use requests (request_library.go)
			s.mountPermissions(r)    // approval permissions per agent (permissions.go)
			s.mountAgentHistory(r)   // F4: configuration history of each agent, "go back to how it was" (agent_history.go)
			s.mountALM(r)            // evaluation center, environments and promotion (alm.go)
			s.mountRedTeam(r)        // security tests of the agents: attack library, runs, requirements, report (redteam.go)
			s.mountAgentBulk(r)      // P7: change several agents at once and clone an agent (agent_bulk.go, agent_clone.go)
			s.mountRituals(r)
			s.mountAway(r)
			s.mountAbsences(r)
			s.mountHouseRules(r)   // "Cómo trabajamos": instructions of the company and of each department (house_rules.go)
			s.mountDocTemplates(r) // «Mi plantilla» and the glossary of each department (doc_templates.go)
			s.mountPIIMode(r)
			s.mountAgentIdentity(r) // identity card, revocation and key rotation (agent_identity.go)
			s.mountSessionTrace(r)  // end-to-end trace of one conversation (session_trace.go)
			s.mountObservability(r) // SLOs, error budget and alerts for IT (observability.go)
			s.mountMyTasks(r)       // scheduled tasks of a person (my_tasks.go)
			s.mountExtractions(r)   // watched folder -> table (extractions.go)
			s.mountVoice(r)         // dictation in the composer (voice.go)
			s.mountTriggers(r)      // event triggers per department, ERP profiles and report (triggers.go)
			s.mountCycles(r)        // calendar of a department and its recurring tasks; /me/suggestions (cycles.go)
			s.mountDLP(r)           // data-protection rules per department, connection and agent (dlp.go)
			s.mountCustomers(r)
			s.mountLinkImports(r) // import from a link (single line)
			s.mountPortal(r)
			s.mountInboxes(r)    // data inboxes: admin routes
			s.mountSIEM(r)       // audit trail export (OTLP, syslog CEF, signed webhook) with cursor and lag (siem.go)
			s.mountDataGuard(r)  // zero retention per provider, regions and the company's own key (dataguard.go)
			s.mountHolding(r)    // several companies under one direction (holding.go)
			s.mountChannels(r)   // entry points: admin routes (channels.go)
			s.mountConnectors(r) // network connectors: create, list, rotate, revoke
			s.mountPush(r)
			s.mountNotify(r)     // approvals-notify: channel settings, plan usage, daily goal
			s.mountSlack(r)      // Slack channel: settings card and account link
			s.mountM365(r)       // Microsoft 365: tenant, Teams app and add-in manifests (m365.go)
			s.mountGmail(r)      // Gmail add-on: settings card
			s.mountPublicApps(r) // apps of the public API: keys, scopes, OAuth consent
			s.mountMCPAdmin(r)   // MCP server: endpoint, tool switches per company and department (mcp_wire.go)
			s.mountV2(r)
			s.mountQuestions(r)     // needs your help: the questions agents ask people (questions.go)
			s.mountPersonQuota(r)   // monthly quota per person (person_quota.go)
			s.mountExtDocs(r)       // Microsoft 365 and Google Drive read where they live (extdocs.go)
			s.mountBudgetCaps(r)    // mode and period of the caps, extra amounts (budget_caps.go)
			s.mountChargeback(r)    // «Imputación»: allocation by cost centre, close, export (chargeback.go)
			s.mountHRLegal(r)       // RR. HH. and Legal work: contracts, packs, payroll review, cases, signing (hr_legal.go)
			s.mountOpsIT(r)         // Operations and IT work: capture, forms, procedures, IT window, access, changes (opsit.go)
			s.mountCorporate(r)     // rollout by waves, invoices, annual budgets, approval SLAs (corporate.go)
			s.mountDirectory(r)     // directory from the IdP: claims, department mapping, review queue (directory.go)
			s.mountAccessReviews(r) // periodic certification of access (access_reviews.go)
			s.mountDesk(r)          // department help desk, «Ventanilla» (desk.go)
			s.mountXreq(r)          // requests to another department (xreq.go)
			s.mountSales(r)         // Sales and Customer Service: price lists, CRM, cases, knowledge, complaints (sales_service.go)
			s.mountStructure(r)     // kinds of person, matrix, project teams, shared services (structure.go)
			s.mountAgentChange(r)   // "Pedir un cambio a mi agente" (agent_change.go)
			s.mountMCPConfirm(r)    // destructive MCP tools: confirm or reject on screen (mcp_confirm.go)
			s.mountNeedsYou(r)      // "Te necesitan": one list of what waits for the person (needs_you.go)
			s.mountCommands(r)
			s.mountTenantData(r)
			s.mountGovernance(r)      // governance (single line)
			s.mountPresence(r)        // human presence + people chat (presence_people.go)
			s.mountEntry(r)           // the employee's single entry: who answers a message (entry_route.go)
			s.mountHome(r)            // the simple (one agent) or full home per person (home.go)
			s.mountTeams(r)           // E1: welcome per person and team set-up (teams.go)
			s.mountTeamCatalog(r)     // F2: ready-to-hire teams with a preview (teams_catalog.go)
			s.mountOfficeTemplates(r) // F3: a department saved as a template and installed elsewhere (office_templates.go)
			if d.EnableDemoReset {
				r.With(s.requireRole(auth.RoleAdmin)).Post("/demo/reset", s.reset)
			}
		})
	})
	s.mountAgentJWKS(r) // the public keys that verify the credentials of the agents (agent_identity.go)
	s.mountPublicAPI(r) // governance (single line): token-authenticated API at /api/public/v1
	s.mcpRouter = r     // the tools of the MCP server run through this same router
	s.mountMCPPublic(r) // the first-party MCP server: /mcp (mcp_wire.go)
	return r
}

// ---- helpers ----

func writeJSON(w http.ResponseWriter, status int, v any) {
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(status)
	_ = json.NewEncoder(w).Encode(v)
}

func (s *server) fail(w http.ResponseWriter, err error) {
	status := http.StatusInternalServerError
	// a refusal of the working records (treasury, compliance, quality) carries a CODE, never a sentence: the screen renders it
	if code, ok := bizrec.CodeOf(err); ok {
		switch {
		case errors.Is(err, domain.ErrNotFound):
			status = http.StatusNotFound
		case errors.Is(err, domain.ErrForbidden):
			status = http.StatusForbidden
		case errors.Is(err, domain.ErrConflict):
			status = http.StatusConflict
		default:
			status = http.StatusBadRequest
		}
		writeJSON(w, status, map[string]string{"error": code, "code": code})
		return
	}
	switch {
	case errors.Is(err, domain.ErrNotFound):
		status = http.StatusNotFound
	case errors.Is(err, domain.ErrInvalid):
		status = http.StatusBadRequest
	case errors.Is(err, domain.ErrConflict):
		status = http.StatusConflict
	case errors.Is(err, domain.ErrForbidden):
		status = http.StatusForbidden
	case errors.Is(err, application.ErrDeptWithoutModel):
		status = http.StatusUnprocessableEntity
	case errors.Is(err, errTooLarge):
		status = http.StatusRequestEntityTooLarge
	case errors.Is(err, legalhold.ErrHeld):
		writeJSON(w, http.StatusConflict, map[string]string{"error": "legal_hold", "code": "legal_hold",
			"message": "La empresa tiene una conservación legal abierta: esta acción borraría datos y no está permitida hasta que se cierre."})
		return
	}
	if status == http.StatusInternalServerError {
		s.internalFail(w, err)
		return
	}
	if ce, ok := domain.AsCoded(err); ok { // a refusal that is a code: the screen writes the sentence in the person's language
		writeJSON(w, status, map[string]any{"error": ce.Code, "code": ce.Code, "params": ce.Params})
		return
	}
	var notInWave *rollout.NotInWaveError
	if errors.As(err, &notInWave) { // the department is not in a started wave: a clear phrase, never a bare 403
		writeJSON(w, status, map[string]string{"error": err.Error(), "code": "dept_not_in_wave", "message": err.Error()})
		return
	}
	var bad *badRequestError
	if errors.As(err, &bad) {
		s.Log.Debug("malformed request body", "err", bad.cause)
		writeJSON(w, status, map[string]string{"error": bad.Error(), "code": "bad_request", "message": bad.Error()})
		return
	}
	if pe, ok := domain.AsPlanLimit(err); ok {
		writeJSON(w, status, map[string]any{"error": err.Error(), "code": "plan_limit", "limit_kind": pe.Kind, "limit": pe.Limit, "plan": pe.Plan})
		return
	}
	writeJSON(w, status, map[string]string{"error": err.Error()})
}

// internalMessage is the only text an unexpected failure ever shows: the details (database, wrapping, paths) stay in the log.
const internalMessage = "Algo salió mal de nuestro lado. Inténtalo de nuevo en unos minutos."

// internalFail answers an unexpected failure (HTTP 500) without leaking its text: a stable code, a safe phrase and a
// short reference that is also written to the log with the full error, so support can find it.
func (s *server) internalFail(w http.ResponseWriter, err error) {
	ref := newErrorRef()
	s.Log.Error("request failed", "ref", ref, "err", err)
	writeJSON(w, http.StatusInternalServerError, map[string]string{"error": "internal", "code": "internal", "message": internalMessage, "ref": ref})
}

// newErrorRef returns a short random reference (8 hex chars) people can quote to support.
func newErrorRef() string {
	var b [4]byte
	if _, err := rand.Read(b[:]); err != nil {
		return strconv.FormatInt(time.Now().UnixNano()%0xffffffff, 16)
	}
	return hex.EncodeToString(b[:])
}

// badRequestError is a body that is not valid JSON: it reads as a generic sentence, never the decoder's text.
type badRequestError struct{ cause error }

func (e *badRequestError) Error() string   { return "La solicitud no tiene un formato válido" }
func (e *badRequestError) Unwrap() []error { return []error{domain.ErrInvalid, e.cause} } // callers still test errors.Is(err, io.EOF)

// errTooLarge marks a body that exceeded MaxBodyBytes (HTTP 413).
var errTooLarge = errors.New("request body too large")

// decode reads a JSON body capped at MaxBodyBytes. The real ResponseWriter is
// handed to http.MaxBytesReader so the server closes the connection on oversized bodies.
func (s *server) decode(w http.ResponseWriter, r *http.Request, dst any) error {
	r.Body = http.MaxBytesReader(w, r.Body, s.MaxBodyBytes)
	if err := json.NewDecoder(r.Body).Decode(dst); err != nil {
		var mbe *http.MaxBytesError
		if errors.As(err, &mbe) {
			return errTooLarge
		}
		return &badRequestError{cause: err}
	}
	return nil
}

// list guarantees a JSON array instead of null.
func list[T any](v []T) []T {
	if v == nil {
		return []T{}
	}
	return v
}

// org is the tenant of the request: from the JWT when auth is on (set by the
// tenant middleware), the fixed demo org otherwise. Never from client input.
func (s *server) org(r *http.Request) string {
	return application.OrgFrom(r.Context(), s.Cfg.OrgID)
}

// ---- handlers ----

func (s *server) healthz(w http.ResponseWriter, r *http.Request) {
	ctx, cancel := context.WithTimeout(r.Context(), 2*time.Second)
	defer cancel()
	out := map[string]string{"status": "ok", "runtime": "up"}
	mode, err := s.Runtime.Health(ctx)
	if err != nil {
		out["runtime"] = "down"
	} else {
		out["runtime_mode"] = mode
	}
	writeJSON(w, http.StatusOK, out)
}

func (s *server) listAgents(w http.ResponseWriter, r *http.Request) {
	a, err := s.Queries.Agents(r.Context())
	if err != nil {
		s.fail(w, err)
		return
	}
	out, err := s.visibleAgents(r, a) // E2: only the agents the person sees, with their access (offices_agents.go)
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, 200, out)
}

func (s *server) getAgent(w http.ResponseWriter, r *http.Request) {
	if s.hideAgent(w, r) {
		return
	}
	a, err := s.Queries.Agent(r.Context(), chi.URLParam(r, "id"))
	if err != nil {
		s.fail(w, err)
		return
	}
	ws := s.work(r)
	if err := ws.load(); err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, 200, ws.liveAgent(a)) // D3: the agent is listed, not what it is working on (nor for which office)
}

func (s *server) agentDetail(w http.ResponseWriter, r *http.Request) {
	if s.hideAgent(w, r) {
		return
	}
	d, err := s.Queries.AgentDetail(r.Context(), chi.URLParam(r, "id"))
	if err != nil {
		s.fail(w, err)
		return
	}
	ws := s.work(r)
	if err := ws.load(); err != nil {
		s.fail(w, err)
		return
	}
	d.Agent = ws.liveAgent(d.Agent)
	if !ws.agent(d.Agent.ID) { // D3: the agent is listed (an admin manages it), its work is not
		d.Tasks, d.Conversations, d.Memory, d.RecentActivity = nil, nil, nil, nil
	} else if !ws.open() {
		ws.index(d.Tasks)
		// a General agent's page holds no task asked from an office the person cannot see, nor what it remembers for it
		d.Tasks = slices.DeleteFunc(d.Tasks, func(t domain.Task) bool { return !ws.task(t) })
		d.Memory = slices.DeleteFunc(d.Memory, func(m domain.Memory) bool { return !ws.agentMemory(m) })
		d.Conversations = slices.DeleteFunc(d.Conversations, func(c domain.Conversation) bool { return !ws.conversation(c) })
	}
	d.Tasks, d.Conversations, d.Memory, d.RecentActivity = list(d.Tasks), list(d.Conversations), list(d.Memory), list(d.RecentActivity)
	writeJSON(w, 200, d)
}

func (s *server) listTasks(w http.ResponseWriter, r *http.Request) {
	t, err := s.Store.ListTasks(r.Context(), s.org(r), r.URL.Query().Get("agent_id"), r.URL.Query().Get("status"))
	if err != nil {
		s.fail(w, err)
		return
	}
	ws := s.work(r)
	if err := ws.load(); err != nil {
		s.fail(w, err)
		return
	}
	t = slices.DeleteFunc(t, func(x domain.Task) bool { return !ws.task(x) }) // D3
	writeJSON(w, 200, list(t))
}

func (s *server) getTask(w http.ResponseWriter, r *http.Request) {
	t, err := s.Store.GetTask(r.Context(), s.org(r), chi.URLParam(r, "id"))
	if err != nil {
		s.fail(w, err)
		return
	}
	if ws := s.work(r); !ws.task(t) { // D3
		s.fail(w, cmp.Or(ws.err, notFound("task", t.ID)))
		return
	}
	writeJSON(w, 200, t)
}

func (s *server) createRequest(w http.ResponseWriter, r *http.Request) {
	var body struct {
		Text string `json:"text"`
		// BudgetCapUSD is the optional hard cap of this request (0 = configured default).
		BudgetCapUSD float64 `json:"budget_cap_usd"`
		// Rehearsal (B9, optional): run the request without executing any side effect (rehearsal.go).
		Rehearsal bool `json:"rehearsal"`
		// CustomerID (B12, optional) scopes the request to one customer: its tasks only ever see that
		// customer's memories and files. The orchestrator stores the scope before the request exists.
		CustomerID string `json:"customer_id"`
		// Debate (B5, optional): the team debates the plan's decision before it runs (adds the [[debate]] marker).
		Debate bool `json:"debate"`
		// GoalID (F1, optional): the company goal the request contributes to. A goal of another organization, one
		// the person cannot see or one that is not active refuses the request (400).
		GoalID string `json:"goal_id"`
		// OfficeID (optional): the office the request is asked from (the person must be able to enter it, else 404).
		OfficeID string `json:"office_id"`
	}
	if err := s.decode(w, r, &body); err != nil {
		s.fail(w, err)
		return
	}
	if !s.quotaGate(w, r) { // the person's monthly quota is used: nothing new starts
		return
	}
	office, err := s.enterOffice(r, strings.TrimSpace(body.OfficeID))
	if err != nil {
		s.fail(w, err)
		return
	}
	if body.Debate && strings.TrimSpace(body.Text) != "" {
		body.Text = application.WithDebateMarker(body.Text)
	}
	ctx := application.WithCustomer(application.WithBudgetCap(r.Context(), body.BudgetCapUSD), body.CustomerID)
	ctx = application.WithRequestOffice(application.WithGoal(ctx, body.GoalID), office)
	if body.Rehearsal {
		ctx = application.WithRehearsal(ctx, true)
	}
	id, err := s.Orch.Submit(ctx, body.Text)
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, http.StatusAccepted, map[string]string{"request_id": id})
}

func (s *server) listRequests(w http.ResponseWriter, r *http.Request) {
	v, err := s.Store.ListRequests(r.Context(), s.org(r))
	if err != nil {
		s.fail(w, err)
		return
	}
	ws := s.work(r)
	if err := ws.indexAll(); err != nil {
		s.fail(w, err)
		return
	}
	officeAsked := strings.TrimSpace(r.URL.Query().Get("office_id"))
	if _, err := s.enterOffice(r, officeAsked); err != nil {
		s.fail(w, err)
		return
	}
	v = slices.DeleteFunc(v, func(x domain.Request) bool { // D3
		return !ws.request(x.ID) || officeAsked != "" && !sameOffice(x.OfficeID, officeAsked)
	})
	s.hideGoals(r, v) // F1: a hidden goal reads as none
	writeJSON(w, 200, list(v))
}

func (s *server) getRequest(w http.ResponseWriter, r *http.Request) {
	d, err := s.Queries.RequestDetail(r.Context(), chi.URLParam(r, "id"))
	if err != nil {
		s.fail(w, err)
		return
	}
	ws := s.work(r)
	if ws.index(d.Tasks); !ws.request(d.ID) { // D3
		s.fail(w, cmp.Or(ws.err, notFound("request", d.ID)))
		return
	}
	d.Tasks = list(d.Tasks)
	out := s.withCost(r, d)
	out.HelperGroup = s.helperGroupView(r, d.ID)           // nil without helpers (flag off, no group)
	if out.Goal = s.goalOf(r, d.GoalID); out.Goal == nil { // F1: what it contributes to (a hidden goal reads as none)
		out.GoalID = ""
	}
	writeJSON(w, 200, out)
}

// getRequestAudit: GET /requests/{id}/audit, the internal auditor's stamp of a request (B7).
func (s *server) getRequestAudit(w http.ResponseWriter, r *http.Request) {
	if ws, id := s.work(r), chi.URLParam(r, "id"); !ws.request(id) { // D3
		s.fail(w, cmp.Or(ws.err, notFound("request", id)))
		return
	}
	v, err := s.Queries.RequestAudit(r.Context(), chi.URLParam(r, "id"))
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, 200, v)
}

func (s *server) listConversations(w http.ResponseWriter, r *http.Request) {
	if s.Chats != nil {
		s.listConversationsHistory(w, r)
		return
	}
	v, err := s.Store.ListConversations(r.Context(), s.org(r))
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, 200, list(v))
}

func (s *server) postMessage(w http.ResponseWriter, r *http.Request) {
	var body struct {
		Text string `json:"text"`
	}
	if err := s.decode(w, r, &body); err != nil {
		s.fail(w, err)
		return
	}
	if !s.quotaGate(w, r) {
		return
	}
	id := chi.URLParam(r, "id")
	if err := s.checkAgentUse(r, id); err != nil { // E2 + D3: an agent the person may not use, or whose work is hidden
		s.fail(w, err)
		return
	}
	if ok, err := s.work(r).conversationID(id, false); err != nil || !ok {
		s.fail(w, cmp.Or(err, notFound("conversation", id)))
		return
	}
	m, err := s.Orch.PostUserMessage(r.Context(), id, body.Text)
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, http.StatusCreated, m)
}

func (s *server) listApprovals(w http.ResponseWriter, r *http.Request) {
	v, err := s.Store.ListApprovals(r.Context(), s.org(r), r.URL.Query().Get("status"))
	if err == nil {
		v, err = s.visibleApprovals(r, v) // D3: a private department's approvals are its members'
	}
	if err != nil {
		s.fail(w, err)
		return
	}
	for i := range v {
		if v[i].Status == domain.ApprovalPending {
			v[i].Context = s.approvalContext(v[i].ID)
		}
	}
	s.addRecipientHistory(r, v)
	writeJSON(w, 200, s.withDeciders(r, v)) // D3: who may decide each pending one
}

// decidedApproval is the approval (flat) plus the outcome of the "always allow" choice.
type decidedApproval struct {
	domain.Approval
	Standing      *application.StandingApproval `json:"standing,omitempty"`
	StandingError string                        `json:"standing_error,omitempty"`
}

func (s *server) decide(w http.ResponseWriter, r *http.Request) {
	var body struct {
		Decision string `json:"decision"`
		Note     string `json:"note"`
		// AlwaysAllow (approve only) also stores a standing approval for this kind
		// of action in the approval's project; AlwaysAllowAnyAgent widens it from
		// this agent to every agent of the project. The server accepts it only for
		// internal, reversible actions (application.StandingEligibility).
		AlwaysAllow         bool `json:"always_allow"`
		AlwaysAllowAnyAgent bool `json:"always_allow_any_agent"`
		AlwaysAllowDays     int  `json:"always_allow_days"`
		// Scope is the three-way choice of the approval card (approvals-notify.md): "once" (default),
		// "session" (a standing approval of SessionStandingTTL) or "project" (the usual standing
		// approval). It only applies when approving and reuses the standing approvals; it is
		// shorthand for always_allow, so every eligibility rule stays in one place.
		Scope string `json:"scope"`
	}
	if err := s.decode(w, r, &body); err != nil {
		s.fail(w, err)
		return
	}
	id := chi.URLParam(r, "id")
	var sessionTTL time.Duration
	switch strings.ToLower(strings.TrimSpace(body.Scope)) {
	case "", "once":
	case "session":
		body.AlwaysAllow, sessionTTL = true, application.SessionStandingTTL
	case "project":
		body.AlwaysAllow = true
	default:
		codeErr(w, http.StatusBadRequest, "invalid", "scope must be once, session or project")
		return
	}
	// D3: "for every agent of the project" widens the permission beyond the approval's office: approvals:decide only
	// (a responsible without it may only allow this same agent)
	if body.AlwaysAllowAnyAgent && s.AuthEnabled {
		if p, _ := auth.PrincipalFrom(r.Context()); !p.Can(auth.PermApprovalsDecide) {
			codeErr(w, http.StatusForbidden, "forbidden", "allowing every agent of the project needs the approvals:decide permission")
			return
		}
	}
	if body.AlwaysAllow && (s.Standing == nil || !strings.EqualFold(body.Decision, "approve")) {
		codeErr(w, http.StatusBadRequest, "invalid", "always_allow only applies when approving, and standing approvals must be enabled")
		return
	}
	ap, err := s.Approvals.Decide(r.Context(), id, body.Decision, body.Note)
	if err != nil {
		s.fail(w, err)
		return
	}
	if !body.AlwaysAllow || ap.Status != domain.ApprovalApproved {
		writeJSON(w, 200, ap)
		return
	}
	// The approval itself is already decided; the standing permission is a separate,
	// stricter step. If it is refused (not eligible) the approval stands and says why.
	st, err := s.Standing.Grant(r.Context(), application.StandingGrantInput{ApprovalID: id, AnyAgent: body.AlwaysAllowAnyAgent, Days: body.AlwaysAllowDays, TTL: sessionTTL})
	if err != nil {
		writeJSON(w, 200, decidedApproval{Approval: ap, StandingError: err.Error()})
		return
	}
	writeJSON(w, 200, decidedApproval{Approval: ap, Standing: &st})
}

func (s *server) listReports(w http.ResponseWriter, r *http.Request) {
	v, err := s.Store.ListReports(r.Context(), s.org(r))
	if err != nil {
		s.fail(w, err)
		return
	}
	ws := s.work(r)
	if err := ws.indexAll(); err != nil {
		s.fail(w, err)
		return
	}
	v = slices.DeleteFunc(v, func(x domain.Report) bool { return !ws.request(x.RequestID) }) // D3
	writeJSON(w, 200, list(s.reportViews(r, v)))
}

func (s *server) getReport(w http.ResponseWriter, r *http.Request) {
	v, err := s.Store.GetReport(r.Context(), s.org(r), chi.URLParam(r, "id"))
	if err != nil {
		s.fail(w, err)
		return
	}
	if ws := s.work(r); !ws.request(v.RequestID) { // D3
		s.fail(w, cmp.Or(ws.err, notFound("report", v.ID)))
		return
	}
	writeJSON(w, 200, s.reportViews(r, []domain.Report{v})[0])
}

// reportEvidence is GET /reports/{id}/evidence (B6): the checked citations of
// the tasks behind the report.
func (s *server) reportEvidence(w http.ResponseWriter, r *http.Request) {
	rep, err := s.Store.GetReport(r.Context(), s.org(r), chi.URLParam(r, "id"))
	if err != nil {
		s.fail(w, err)
		return
	}
	if ws := s.work(r); !ws.request(rep.RequestID) { // D3
		s.fail(w, cmp.Or(ws.err, notFound("report", rep.ID)))
		return
	}
	v, err := s.Queries.ReportEvidence(r.Context(), rep.ID)
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, 200, v)
}

func (s *server) activity(w http.ResponseWriter, r *http.Request) {
	limit := 100
	if n, err := strconv.Atoi(r.URL.Query().Get("limit")); err == nil && n > 0 {
		limit = min(n, 1000)
	}
	ws := s.work(r)
	if err := ws.load(); err != nil {
		s.fail(w, err)
		return
	}
	read := limit
	if !ws.open() {
		read = 1000 // D3: room for what is left out, so the page stays full
	}
	var v []domain.ActivityItem
	for {
		all, err := s.Store.ListActivity(r.Context(), s.org(r), "", read)
		if err != nil {
			s.fail(w, err)
			return
		}
		v = slices.DeleteFunc(all, func(x domain.ActivityItem) bool { return x.AgentID != nil && !ws.agent(*x.AgentID) })
		// D3: still short after leaving out: read a wider window, until the page is full, nothing older is left or
		// the window reaches its ceiling
		if len(v) >= limit || len(all) < read || read >= maxActivityRead {
			break
		}
		read = min(read*4, maxActivityRead)
	}
	writeJSON(w, 200, list(v[:min(len(v), limit)]))
}

// maxActivityRead is the widest window GET /activity reads to fill a page that leaves out a private department's lines.
const maxActivityRead = 16000

func (s *server) metrics(w http.ResponseWriter, r *http.Request) {
	m, err := s.Queries.Metrics(r.Context())
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, 200, m)
}

func (s *server) reset(w http.ResponseWriter, r *http.Request) {
	if err := s.Orch.Reset(r.Context()); err != nil {
		s.fail(w, err)
		return
	}
	if s.Memory != nil {
		if err := s.Memory.Reset(r.Context(), s.org(r)); err != nil {
			s.fail(w, err)
			return
		}
	}
	if s.Trust != nil { // agents the trust ladder moved go back to their seed level
		if err := s.Trust.Reset(r.Context()); err != nil {
			s.fail(w, err)
			return
		}
	}
	writeJSON(w, 200, map[string]string{"status": "ok"})
}
