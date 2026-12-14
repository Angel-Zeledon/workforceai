package application

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"slices"
	"strconv"
	"strings"
	"sync"
	"time"

	"aiworkforce/backend/internal/audit"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/sanitize"
	"aiworkforce/backend/internal/tracectx"
)

// One complete audit record per execution (audit 2026-12-13, «auditoría completa por ejecución»): when a task ends (done, failed or
// blocked) the backend writes ONE entry, "execution.recorded", into the organization's tamper-evident hash chain with everything an
// auditor asks about that run: which trace (W3C trace id, the same one the runtime and the connectors received in their traceparent),
// when, for which department and person, WHICH agent in WHICH version (the production snapshot and a fingerprint of what shaped the
// work), a hash of the inputs, what it read (file + version, memories, connector queries: the backend's own Sources), what tools it
// asked for with their class and the decision, who approved, a hash and a short headline of the output, and the cost. Only metadata
// goes in: the prompt, the arguments and the output are represented by hashes, never stored (audit.Scrub would remove them anyway).
// The record is exposed by the session trace (internal/sessiontrace) and by the audit bundle (executions.json).

// ExecutionAction is the audit action of the record.
const ExecutionAction = audit.ExecutionAction

const (
	maxExecTools   = 40
	maxExecDocs    = 40
	execHeadlineLn = 160
)

// execTool is one tool call of the run.
type execTool struct {
	Name     string `json:"name"`     // tool.action
	Class    string `json:"class"`    // read | write | code | web | external_docs | simulated
	Decision string `json:"decision"` // requested | allow | deny | require_approval | approved | rejected | expired | rehearsed
}

// execAcc accumulates what the record needs while a task runs. One per task; also carried in the context so the places that decide
// something (policy denial, approval) can note it without knowing the run.
type execAcc struct {
	mu           sync.Mutex
	done         bool
	env          string
	agentVersion int
	fingerprint  string
	inputHash    string
	model        string
	costUSD      float64
	inTokens     int
	outTokens    int
	sources      []domain.OutputSource
	tools        []execTool
	approvers    []string
}

type execAccKey struct{}

func withExec(ctx context.Context, a *execAcc) context.Context {
	return context.WithValue(ctx, execAccKey{}, a)
}

func execFrom(ctx context.Context) *execAcc {
	a, _ := ctx.Value(execAccKey{}).(*execAcc)
	return a
}

func (r *run) execAcc(taskID string) *execAcc {
	v, _ := r.execs.LoadOrStore(taskID, &execAcc{})
	return v.(*execAcc)
}

// noteTools registers the tool calls the runtime asked for (all "requested" until a decision is noted).
func (a *execAcc) noteTools(class func(ToolRequest) string, reqs []ToolRequest) {
	if a == nil {
		return
	}
	a.mu.Lock()
	defer a.mu.Unlock()
	a.tools = a.tools[:0]
	for _, tr := range reqs {
		a.tools = append(a.tools, execTool{Name: tr.Tool + "." + tr.Action, Class: class(tr), Decision: "requested"})
	}
}

// decide sets the decision of the first call of tool.action that has not been decided yet (a repeated call is a new entry).
func (a *execAcc) decide(tool, action, decision string) {
	if a == nil {
		return
	}
	a.mu.Lock()
	defer a.mu.Unlock()
	name := tool + "." + action
	for i := range a.tools {
		if a.tools[i].Name == name && (a.tools[i].Decision == "requested" || a.tools[i].Decision == "require_approval") {
			a.tools[i].Decision = decision
			return
		}
	}
}

func (a *execAcc) approval(action string, ap domain.Approval) {
	if a == nil {
		return
	}
	a.mu.Lock()
	for _, id := range approverIDs(ap) {
		if !slices.Contains(a.approvers, id) {
			a.approvers = append(a.approvers, id)
		}
	}
	a.mu.Unlock()
	d := string(ap.Status)
	switch ap.Status {
	case domain.ApprovalApproved:
		d = "approved"
	case domain.ApprovalRejected:
		d = "rejected"
	}
	a.mu.Lock()
	for i := range a.tools {
		if strings.HasSuffix(a.tools[i].Name, "."+action) && (a.tools[i].Decision == "requested" || a.tools[i].Decision == "require_approval") {
			a.tools[i].Decision = d
			break
		}
	}
	a.mu.Unlock()
}

func (a *execAcc) addUsage(u Usage) {
	if a == nil {
		return
	}
	a.mu.Lock()
	a.costUSD += u.CostUSD
	a.inTokens += u.InputTokens
	a.outTokens += u.OutputTokens
	if u.Model != "" {
		a.model = u.Model
	}
	a.mu.Unlock()
}

// toolClass says what kind of action a tool call is.
func (o *Orchestrator) toolClass(ctx context.Context, agent domain.Agent) func(ToolRequest) string {
	return func(tr ToolRequest) string {
		switch {
		case isWebTool(tr):
			return "web"
		case isExtTool(tr):
			return "external_docs"
		case isCodeRun(tr):
			return "code"
		}
		switch o.routeOf(ctx, agent, tr) {
		case RouteRead:
			return "read"
		case RouteWrite:
			return "write"
		}
		return "simulated"
	}
}

// fingerprintOf identifies the configuration that shaped the work (the production snapshot when the agent has environments).
func fingerprintOf(a domain.Agent) string {
	b, _ := json.Marshal([]any{a.Name, a.Title, a.Role, a.Responsibilities, a.Tools, a.Persona})
	sum := sha256.Sum256(b)
	return hex.EncodeToString(sum[:])[:32]
}

func hashJSON(v any) string {
	b, _ := json.Marshal(v)
	sum := sha256.Sum256(b)
	return hex.EncodeToString(sum[:])
}

// inputHashOf is the hash of the prompt inputs of a run (everything the runtime receives except the spending allowance).
func inputHashOf(in RunTaskRequest) string {
	in.MaxCostUSD = 0
	return hashJSON(in)
}

// docRefs lists what the run read as stable references: file id + version, memory and task refs, connector queries.
func docRefs(srcs []domain.OutputSource) []string {
	out := make([]string, 0, len(srcs))
	for _, s := range srcs {
		var ref string
		switch s.Kind {
		case domain.SourceKindFile:
			id := s.FileID
			if id == "" {
				id = s.Ref
			}
			ref = "file:" + id
			if s.Version > 0 {
				ref += "@v" + strconv.Itoa(s.Version)
			}
		case domain.SourceKindConn:
			ref = "conn:" + s.Provider + "." + s.Tool
			if s.Items > 0 {
				ref += "#" + strconv.Itoa(s.Items)
			}
		case domain.SourceKindRequest:
			continue
		default:
			ref = s.Ref
		}
		if ref != "" && !slices.Contains(out, ref) {
			out = append(out, ref)
		}
		if len(out) >= maxExecDocs {
			break
		}
	}
	return out
}

func headlineOf(o *domain.StructuredOutput) string {
	if o == nil {
		return ""
	}
	s := sanitize.RedactPII(sanitize.RedactSecrets(strings.Join(strings.Fields(o.Summary), " "), nil))
	if r := []rune(s); len(r) > execHeadlineLn {
		s = string(r[:execHeadlineLn]) + "…"
	}
	return s
}

// recordExecution writes the record of a task that ended. It runs once per task: the first terminal state wins.
func (o *Orchestrator) recordExecution(ctx context.Context, rs *run, t domain.Task, status string) {
	a := rs.execAcc(t.ID)
	a.mu.Lock()
	if a.done {
		a.mu.Unlock()
		return
	}
	a.done = true
	tools := slices.Clone(a.tools)
	if len(tools) > maxExecTools {
		tools = tools[:maxExecTools]
	}
	approvers := slices.Clone(a.approvers)
	slices.Sort(approvers)
	srcs := slices.Clone(a.sources)
	d := map[string]any{
		"status": status, "env": orElse(a.env, EnvProduction), "agent_id": t.AgentID, "agent_version": a.agentVersion, "agent_fingerprint": a.fingerprint,
		"office_id": rs.req.OfficeID, "on_behalf_of": rs.requestedBy, "input_hash": a.inputHash, "retrieved_doc_ids": docRefs(srcs),
		"tool_calls": tools, "approver_ids": approvers, "model": a.model, "input_tokens": a.inTokens, "output_tokens": a.outTokens, "cost_usd": a.costUSD,
	}
	a.mu.Unlock()
	tc := tracectx.ForRequest(rs.req.ID, t.ID)
	d["trace_id"], d["span_id"], d["traceparent"] = tc.TraceID, tc.SpanID, tc.String()
	if t.StartedAt != nil {
		d["started_at"] = t.StartedAt.UTC().Format(time.RFC3339Nano)
	}
	if t.FinishedAt != nil {
		d["finished_at"] = t.FinishedAt.UTC().Format(time.RFC3339Nano)
	}
	if t.Output != nil {
		d["output_hash"] = hashJSON(t.Output)
		d["output_headline"] = headlineOf(t.Output)
		d["output_confidence"] = t.Output.Confidence
		d["no_sources"] = t.Output.NoSources
	}
	o.rec.Audit(context.WithoutCancel(ctx), domain.AuditLog{Actor: "system", Action: ExecutionAction, Entity: "task", EntityID: t.ID, RequestID: t.RequestID, Details: d})
}
