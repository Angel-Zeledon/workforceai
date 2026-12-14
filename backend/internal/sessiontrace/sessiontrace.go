// Package sessiontrace builds the end-to-end trace of ONE conversation or request: who asked, which agent took it and
// why, every call to a model (model, tokens, cost, latency), every tool or connector the agent asked for (with what
// the policy decided and what the approval said), the handoffs between agents and the final deliverable. It is what a
// corporation needs to answer «what exactly happened with this request» without reading the whole audit log.
//
// It only reads what the platform already keeps (requests, tasks, approvals and the thought audit of internal/application)
// and never invents content: everything free text goes through Redact before it leaves, whatever the department's
// data mode is (a department that lets identifiers reach its model, like payroll, still gets them masked here). Who may
// open a trace is decided by the api layer (the person who asked, the leader of the branch, compliance); this package
// only assembles.
package sessiontrace

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"regexp"
	"sort"
	"strings"
	"time"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/audit"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/sanitize"
	"aiworkforce/backend/internal/tracectx"
)

// Kinds of step of the timeline.
const (
	StepRequest     = "request"
	StepRoute       = "route"
	StepModelCall   = "model_call"
	StepToolCall    = "tool_call"
	StepApproval    = "approval"
	StepHandoff     = "handoff"
	StepDeliverable = "deliverable"
)

// MaxText bounds every free text in a trace.
const MaxText = 400

// Errors.
var ErrNotFound = errors.New("sessiontrace: not found")

// Person is somebody the trace names.
type Person struct {
	ID   string `json:"id"`
	Name string `json:"name"`
}

// Step is one thing that happened, in order.
type Step struct {
	At      time.Time `json:"at"`
	Kind    string    `json:"kind"`
	TaskID  string    `json:"task_id,omitempty"`
	AgentID string    `json:"agent_id,omitempty"`
	Agent   string    `json:"agent,omitempty"`
	// AgentVersion is the version of the agent that ran the task (the one the execution record of the audit chain says);
	// 0 when the record does not carry one, and then it is not sent.
	AgentVersion int `json:"agent_version,omitempty"`
	// Text is what the step says, in the language of the company, already redacted (the request, the reason of the route,
	// the summary of the deliverable, the question of an approval).
	Text string `json:"text,omitempty"`

	// model_call
	Provider     string  `json:"provider,omitempty"`
	Model        string  `json:"model,omitempty"`
	InputTokens  int     `json:"input_tokens,omitempty"`
	OutputTokens int     `json:"output_tokens,omitempty"`
	CostUSD      float64 `json:"cost_usd,omitempty"`
	LatencyMS    int     `json:"latency_ms,omitempty"`
	Status       string  `json:"status,omitempty"` // ok | error (a model call), the status of an approval
	Error        string  `json:"error,omitempty"`

	// tool_call
	Tool     string `json:"tool,omitempty"`
	Action   string `json:"action,omitempty"`
	Risk     string `json:"risk,omitempty"`
	Decision string `json:"decision,omitempty"` // allow | require_approval | deny
	Reason   string `json:"reason,omitempty"`

	// handoff
	FromAgent string `json:"from_agent,omitempty"`
	// approval
	DecidedBy []string `json:"decided_by,omitempty"`
	WaitedMS  int64    `json:"waited_ms,omitempty"`
}

// ToolCall is a tool call of an execution record.
type ToolCall struct {
	Name     string `json:"name"`
	Class    string `json:"class"`
	Decision string `json:"decision"`
}

// Execution is the audit record of one execution (one task): what the chain says about it. It is read from the entry
// "execution.recorded" of the tamper-evident audit trail, so Seq and Hash let anybody check it against the chain.
type Execution struct {
	TaskID           string     `json:"task_id"`
	At               time.Time  `json:"at"`
	Seq              int64      `json:"audit_seq"`
	Hash             string     `json:"audit_hash"`
	Status           string     `json:"status"`
	Env              string     `json:"env,omitempty"`
	TraceID          string     `json:"trace_id"`
	SpanID           string     `json:"span_id,omitempty"`
	Traceparent      string     `json:"traceparent,omitempty"`
	AgentID          string     `json:"agent_id"`
	AgentVersion     int        `json:"agent_version"`
	AgentFingerprint string     `json:"agent_fingerprint,omitempty"`
	OfficeID         string     `json:"office_id,omitempty"`
	OnBehalfOf       string     `json:"on_behalf_of,omitempty"`
	InputHash        string     `json:"input_hash,omitempty"`
	RetrievedDocIDs  []string   `json:"retrieved_doc_ids"`
	ToolCalls        []ToolCall `json:"tool_calls"`
	ApproverIDs      []string   `json:"approver_ids"`
	OutputHash       string     `json:"output_hash,omitempty"`
	OutputHeadline   string     `json:"output_headline,omitempty"`
	CostUSD          float64    `json:"cost_usd"`
	InputTokens      int        `json:"input_tokens,omitempty"`
	OutputTokens     int        `json:"output_tokens,omitempty"`
}

// Totals of the whole session.
type Totals struct {
	ModelCalls   int     `json:"model_calls"`
	ToolCalls    int     `json:"tool_calls"`
	Approvals    int     `json:"approvals"`
	Handoffs     int     `json:"handoffs"`
	InputTokens  int     `json:"input_tokens"`
	OutputTokens int     `json:"output_tokens"`
	CostUSD      float64 `json:"cost_usd"`
	LatencyMS    int64   `json:"latency_ms"` // the sum of the model calls
	Errors       int     `json:"errors"`
}

// Deliverable is what the session produced.
type Deliverable struct {
	TaskID      string  `json:"task_id"`
	AgentID     string  `json:"agent_id"`
	Agent       string  `json:"agent"`
	Summary     string  `json:"summary"`
	Confidence  float64 `json:"confidence"`
	Findings    int     `json:"findings"`
	ReportTitle string  `json:"report_title,omitempty"`
}

// Read is something a task read to do its work (a file with its version, a connector query, a memory, a previous task),
// taken from what the backend recorded for its deliverable.
type Read struct {
	Kind     string `json:"kind"` // file | conn | memory | report | task | request
	Title    string `json:"title,omitempty"`
	Path     string `json:"path,omitempty"`
	Version  int    `json:"version,omitempty"`
	Provider string `json:"provider,omitempty"`
	Tool     string `json:"tool,omitempty"`
	Query    string `json:"query,omitempty"`
	Items    int    `json:"items,omitempty"`
}

// Calc is a figure the backend recomputed (a verified arithmetic citation).
type Calc struct {
	Value   string `json:"value"`
	Label   string `json:"label,omitempty"`
	Formula string `json:"formula"`
}

// TaskFacts is what one task's deliverable says about how it was made: what it read, what it calculated, the method
// its agent declared and how its figures stand. It is what turns «tool_call» rows into «leyó X, calculó Z».
type TaskFacts struct {
	TaskID  string   `json:"task_id"`
	AgentID string   `json:"agent_id"`
	Reads   []Read   `json:"reads,omitempty"`
	Calcs   []Calc   `json:"calcs,omitempty"`
	Method  []string `json:"method,omitempty"`
	// Figures: how many figures are sourced, calculated and without a source.
	Sourced     int `json:"sourced,omitempty"`
	Calculated  int `json:"calculated,omitempty"`
	Unsupported int `json:"unsupported,omitempty"`
}

// Session is the whole trace.
type Session struct {
	RequestID   string       `json:"request_id"`
	Title       string       `json:"title"`
	Status      string       `json:"status"`
	OfficeID    string       `json:"office_id"`
	OfficeName  string       `json:"office_name"`
	AskedBy     Person       `json:"asked_by"`
	CreatedAt   time.Time    `json:"created_at"`
	FinishedAt  *time.Time   `json:"finished_at,omitempty"`
	Steps       []Step       `json:"steps"`
	Totals      Totals       `json:"totals"`
	Deliverable *Deliverable `json:"deliverable,omitempty"`
	// Tasks: what each task's deliverable says about how it was made (the plain-language view uses it).
	Tasks []TaskFacts `json:"tasks,omitempty"`
	// TraceID is the W3C trace id of the request: the one the runtime and the connectors received, and the one of every execution record.
	TraceID string `json:"trace_id"`
	// Executions are the audit records of the tasks that ran, from the tamper-evident chain (empty when the store keeps no chain).
	Executions []Execution `json:"executions"`
	// Redacted says that personal data and secrets were masked in the free texts of this trace.
	Redacted bool `json:"redacted"`
	// Partial: the thought audit of some calls was already purged by the retention of the company.
	Partial bool `json:"partial,omitempty"`
}

// TraceSource reads the thought audit of a request (both stores implement it).
type TraceSource interface {
	TracesByRequest(ctx context.Context, org, requestID string) ([]application.Trace, error)
}

// Builder assembles sessions.
type Builder struct {
	Store  application.Store
	Traces TraceSource // nil: no model calls in the trace
	// Requester returns the person that asked the request ("" unknown).
	Requester func(ctx context.Context, org, requestID string) string
	// PersonName, AgentName and OfficeName say how the screens call something ("" unknown).
	PersonName func(ctx context.Context, org, id string) string
	AgentName  func(ctx context.Context, org, id string) string
	OfficeName func(ctx context.Context, org, id string) string
}

// ---- redaction ----

var (
	emailRe = regexp.MustCompile(`[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}`)
	curpRe  = regexp.MustCompile(`(?i)\b[A-Z]{4}\d{6}[HMX][A-Z]{2}[B-DF-HJ-NP-TV-Z]{3}[A-Z0-9]\d\b`)
	dniRe   = regexp.MustCompile(`(?i)\b(?:\d{8}|[XYZ]\d{7})[- ]?[A-Z]\b`)
	nssRe   = regexp.MustCompile(`(?i)\b(?:nss|seguro social|social security)\D{0,12}\d{8,12}\b`)
	cieRe   = regexp.MustCompile(`(?i)\b(?:cie-?10|diagn[oó]stico|diagnosis)\D{0,12}[A-TV-Z]\d{2}(?:\.\d{1,2})?\b`)
)

// Redact masks secrets and personal data in a free text and shortens it. It is applied to everything free text a
// trace carries: the data mode of the department (which may let identifiers reach its model) does not matter here.
func Redact(s string) string {
	s = strings.ReplaceAll(s, "\x00", "")
	s = sanitize.RedactSecrets(s, nil)
	s = nssRe.ReplaceAllString(s, "[REDACTED:ssn]")
	s = cieRe.ReplaceAllString(s, "[REDACTED:diagnosis]")
	s = curpRe.ReplaceAllString(s, "[REDACTED:national_id]")
	s = dniRe.ReplaceAllString(s, "[REDACTED:national_id]")
	s = emailRe.ReplaceAllString(s, "[REDACTED:email]")
	s = sanitize.RedactPII(s)
	s = strings.Join(strings.Fields(s), " ")
	if r := []rune(s); len(r) > MaxText {
		s = string(r[:MaxText]) + "…"
	}
	return s
}

// ---- assembly ----

func (b *Builder) name(ctx context.Context, f func(context.Context, string, string) string, org, id string) string {
	if f == nil || id == "" {
		return ""
	}
	return Redact(f(ctx, org, id))
}

// Build assembles the trace of a request. The caller has already decided that the viewer may read it.
func (b *Builder) Build(ctx context.Context, org, requestID string) (Session, error) {
	req, err := b.Store.GetRequest(ctx, org, requestID)
	if err != nil {
		if errors.Is(err, domain.ErrNotFound) {
			return Session{}, ErrNotFound
		}
		return Session{}, err
	}
	tasks, err := b.Store.ListTasksByRequest(ctx, org, requestID)
	if err != nil {
		return Session{}, err
	}
	var traces []application.Trace
	if b.Traces != nil {
		if traces, err = b.Traces.TracesByRequest(ctx, org, requestID); err != nil {
			return Session{}, err
		}
	}
	var approvals []domain.Approval
	if lister, ok := b.Store.(application.RequestApprovalLister); ok {
		approvals, err = lister.ListApprovalsByRequest(ctx, org, requestID, nil)
	} else {
		var all []domain.Approval
		if all, err = b.Store.ListApprovals(ctx, org, ""); err == nil {
			ids := map[string]bool{}
			for _, t := range tasks {
				ids[t.ID] = true
			}
			for _, a := range all {
				if ids[a.TaskID] {
					approvals = append(approvals, a)
				}
			}
		}
	}
	if err != nil {
		return Session{}, err
	}

	agent := func(id string) string {
		if n := b.name(ctx, b.AgentName, org, id); n != "" {
			return n
		}
		return id
	}
	asker := ""
	if b.Requester != nil {
		asker = b.Requester(ctx, org, requestID)
	}
	s := Session{RequestID: req.ID, Title: Redact(req.Text), Status: string(req.Status), OfficeID: req.OfficeID, OfficeName: b.name(ctx, b.OfficeName, org, req.OfficeID),
		AskedBy: Person{ID: asker, Name: b.name(ctx, b.PersonName, org, asker)}, CreatedAt: req.CreatedAt, Redacted: true, Steps: []Step{}}
	s.TraceID = tracectx.ForRequest(req.ID, "").TraceID
	s.Executions = b.executions(ctx, org, requestID)
	s.Steps = append(s.Steps, Step{At: req.CreatedAt, Kind: StepRequest, Text: Redact(req.Text)})

	byTask := map[string]domain.Task{}
	for _, t := range tasks {
		byTask[t.ID] = t
	}
	var latest time.Time
	for _, t := range tasks {
		if f, ok := factsOf(t); ok {
			f.AgentID = t.AgentID
			s.Tasks = append(s.Tasks, f)
		}
		at := t.CreatedAt
		a := agent(t.AgentID)
		reason := t.AssignedReason
		if reason == "" {
			reason = t.Title
		}
		s.Steps = append(s.Steps, Step{At: at, Kind: StepRoute, TaskID: t.ID, AgentID: t.AgentID, Agent: a, Text: Redact(reason)})
		if t.ParentTaskID != nil {
			if p, ok := byTask[*t.ParentTaskID]; ok {
				s.Steps = append(s.Steps, Step{At: at.Add(time.Millisecond), Kind: StepHandoff, TaskID: t.ID, AgentID: t.AgentID, Agent: a, FromAgent: agent(p.AgentID), Text: Redact(t.Title)})
				s.Totals.Handoffs++
			}
		}
		if t.FinishedAt != nil && t.FinishedAt.After(latest) {
			latest = *t.FinishedAt
		}
	}
	for _, tr := range traces {
		a := agent(tr.AgentID)
		st := tr.Status
		if st == "" {
			st = "ok"
		}
		s.Steps = append(s.Steps, Step{At: tr.CreatedAt, Kind: StepModelCall, TaskID: tr.TaskID, AgentID: tr.AgentID, Agent: a, Provider: tr.Provider, Model: tr.Model,
			InputTokens: tr.InputTokens, OutputTokens: tr.OutputTokens, CostUSD: tr.CostUSD, LatencyMS: tr.LatencyMS, Status: st, Error: Redact(tr.Error), Text: Redact(tr.Rationale)})
		s.Totals.ModelCalls++
		s.Totals.InputTokens += tr.InputTokens
		s.Totals.OutputTokens += tr.OutputTokens
		s.Totals.CostUSD += tr.CostUSD
		s.Totals.LatencyMS += int64(tr.LatencyMS)
		if st == "error" {
			s.Totals.Errors++
		}
		for i, tl := range tr.ToolRequests {
			s.Steps = append(s.Steps, Step{At: tr.CreatedAt.Add(time.Duration(i+1) * time.Microsecond), Kind: StepToolCall, TaskID: tr.TaskID, AgentID: tr.AgentID, Agent: a,
				Tool: Redact(tl.Tool), Action: Redact(tl.Action), Risk: tl.Risk, Decision: tl.Decision, Reason: Redact(tl.Reason), Status: tl.ApprovalStatus})
			s.Totals.ToolCalls++
		}
		if tr.CreatedAt.After(latest) {
			latest = tr.CreatedAt
		}
	}
	// the thought audit is kept for a limited time: a finished request with tasks but without any model call lost them
	s.Partial = b.Traces != nil && len(traces) == 0 && len(tasks) > 0 && s.Status != string(domain.RequestPlanning)
	for _, ap := range approvals {
		st := Step{At: ap.CreatedAt, Kind: StepApproval, TaskID: ap.TaskID, AgentID: ap.AgentID, Agent: agent(ap.AgentID), Text: Redact(ap.Title), Action: Redact(ap.Action), Risk: ap.Risk, Status: string(ap.Status)}
		if ap.ResolvedAt != nil {
			st.WaitedMS = ap.ResolvedAt.Sub(ap.CreatedAt).Milliseconds()
			if ap.ResolvedAt.After(latest) {
				latest = *ap.ResolvedAt
			}
		}
		for _, d := range ap.Decisions {
			who := d.ByName
			if who == "" {
				who = d.By
			}
			st.DecidedBy = append(st.DecidedBy, Redact(who))
		}
		s.Steps = append(s.Steps, st)
		s.Totals.Approvals++
	}
	// the deliverable: the last task that finished with an output
	var last *domain.Task
	for i := range tasks {
		t := &tasks[i]
		if t.Output != nil && t.Status == domain.TaskDone && (last == nil || (t.FinishedAt != nil && last.FinishedAt != nil && t.FinishedAt.After(*last.FinishedAt))) {
			last = t
		}
	}
	if last != nil {
		d := Deliverable{TaskID: last.ID, AgentID: last.AgentID, Agent: agent(last.AgentID), Summary: Redact(last.Output.Summary), Confidence: last.Output.Confidence, Findings: len(last.Output.Findings)}
		if req.ReportID != nil {
			if rep, err := b.reportTitle(ctx, org, *req.ReportID); err == nil {
				d.ReportTitle = Redact(rep)
			}
		}
		s.Deliverable = &d
		at := req.CreatedAt
		if last.FinishedAt != nil {
			at = *last.FinishedAt
		}
		s.Steps = append(s.Steps, Step{At: at, Kind: StepDeliverable, TaskID: last.ID, AgentID: last.AgentID, Agent: d.Agent, Text: d.Summary})
	}
	if !latest.IsZero() && (s.Status == string(domain.RequestDone) || s.Status == string(domain.RequestFailed)) {
		s.FinishedAt = &latest
	}
	stampVersions(s.Steps, s.Executions)
	sort.SliceStable(s.Steps, func(i, j int) bool { return s.Steps[i].At.Before(s.Steps[j].At) })
	return s, nil
}

// executions reads the execution records of a request from the audit chain, in the order of the chain.
func (b *Builder) executions(ctx context.Context, org, requestID string) []Execution {
	out := []Execution{}
	as, ok := b.Store.(application.AuditStore)
	if !ok {
		return out
	}
	page, err := as.QueryAudit(ctx, org, domain.AuditQuery{RequestID: requestID, Action: audit.ExecutionAction, Limit: domain.MaxAuditPage})
	if err != nil {
		return out
	}
	for _, e := range page.Items {
		raw, _ := json.Marshal(e.Details)
		x := Execution{RetrievedDocIDs: []string{}, ToolCalls: []ToolCall{}, ApproverIDs: []string{}}
		if json.Unmarshal(raw, &x) != nil {
			continue
		}
		x.TaskID, x.At, x.Seq, x.Hash = e.EntityID, e.TS, e.Seq, e.Hash
		x.OutputHeadline = Redact(x.OutputHeadline)
		out = append(out, x)
	}
	sort.SliceStable(out, func(i, j int) bool { return out[i].Seq < out[j].Seq })
	return out
}

// stampVersions puts the version of the agent on every step of a task that has an execution record: the record is what
// the platform wrote when the task ran, so it says which version answered (steps of tasks without a record stay as they are).
func stampVersions(steps []Step, execs []Execution) {
	by := map[string]int{}
	for _, x := range execs {
		if x.AgentVersion > 0 {
			by[x.TaskID] = x.AgentVersion // the last record of a task wins
		}
	}
	if len(by) == 0 {
		return
	}
	for i := range steps {
		if v := by[steps[i].TaskID]; v > 0 && steps[i].TaskID != "" && steps[i].AgentID != "" {
			steps[i].AgentVersion = v
		}
	}
}

func (b *Builder) reportTitle(ctx context.Context, org, id string) (string, error) {
	r, err := b.Store.GetReport(ctx, org, id)
	if err != nil {
		return "", err
	}
	return r.Title, nil
}

// CSV renders the steps for a spreadsheet (every free text is already redacted).
func CSV(s Session) string {
	var sb strings.Builder
	sb.WriteString("at,kind,agent,task,model,input_tokens,output_tokens,cost_usd,latency_ms,tool,action,decision,status,text\n")
	for _, st := range s.Steps {
		fmt.Fprintf(&sb, "%s,%s,%s,%s,%s,%d,%d,%.6f,%d,%s,%s,%s,%s,%s\n", st.At.UTC().Format(time.RFC3339), st.Kind, csvCell(st.Agent), st.TaskID, csvCell(st.Model),
			st.InputTokens, st.OutputTokens, st.CostUSD, st.LatencyMS, csvCell(st.Tool), csvCell(st.Action), st.Decision, st.Status, csvCell(st.Text))
	}
	return sb.String()
}

// csvCell quotes a cell and defuses the formulas a spreadsheet would run (=, +, -, @).
func csvCell(s string) string {
	if s != "" && strings.ContainsAny(s[:1], "=+-@\t\r") {
		s = "'" + s
	}
	return `"` + strings.ReplaceAll(s, `"`, `""`) + `"`
}

// factsOf reads what a task's deliverable says about how it was made. Every text is redacted like the rest of the trace.
func factsOf(t domain.Task) (TaskFacts, bool) {
	o := t.Output
	if o == nil {
		return TaskFacts{}, false
	}
	f := TaskFacts{TaskID: t.ID}
	for _, src := range o.Sources {
		if len(f.Reads) >= 30 {
			break
		}
		if src.Kind == "file" && isSkillFile(src.Path) {
			continue // the instructions of a skill are not a document of the person (older records still list them)
		}
		f.Reads = append(f.Reads, Read{Kind: src.Kind, Title: Redact(src.Title), Path: Redact(src.Path), Version: src.Version, Provider: src.Provider, Tool: src.Tool, Query: Redact(src.Query), Items: src.Items})
	}
	for _, c := range o.Citations {
		if c.Status == domain.CitationVerified && c.Kind == "calc" && len(f.Calcs) < 20 {
			f.Calcs = append(f.Calcs, Calc{Value: Redact(c.Value), Label: Redact(c.Label), Formula: Redact(strings.TrimPrefix(c.Ref, "calc:"))})
		}
	}
	for _, m := range o.Method {
		if len(f.Method) < 12 {
			f.Method = append(f.Method, Redact(m))
		}
	}
	if sg := o.Signals; sg != nil {
		f.Sourced, f.Calculated, f.Unsupported = sg.Sourced, sg.Calculated, sg.Unsupported
	}
	if len(f.Reads) == 0 && len(f.Calcs) == 0 && len(f.Method) == 0 && f.Sourced+f.Calculated+f.Unsupported == 0 {
		return TaskFacts{}, false
	}
	return f, true
}
