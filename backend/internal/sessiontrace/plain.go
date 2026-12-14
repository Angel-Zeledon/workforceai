package sessiontrace

import (
	"path"
	"strings"
	"time"
)

// The plain-language view of a trace («Qué hizo», competitive review 2026-12, item 23): the same session, told as numbered
// steps a person without technical knowledge can follow: «Leyó contrato.pdf (versión 3)», «Buscó en el correo»,
// «Calculó 24% = 48500/200000», «Pidió aprobación a Marta», «Envió…». The technical detail (tool, action, model,
// tokens, cost) travels with each step but collapsed: the screen shows it only when the person asks.
//
// Nothing here reads anything new: it re-tells what Build assembled (the same redaction, the same access rule decided by
// the api layer). The wording is not built here: every step carries its KIND and its subject, and the screen writes the
// sentence in the language of the person.

// Kinds of plain step.
const (
	PlainAsked     = "asked"     // the request that started it
	PlainAssigned  = "assigned"  // an agent took it, and why
	PlainRead      = "read"      // read a file / a memory / a previous result / data of a platform
	PlainSearch    = "search"    // looked something up
	PlainCalculate = "calculate" // calculated a figure (verified by the platform)
	PlainMethod    = "method"    // a step of the analysis, as the agent declared it
	PlainApproval  = "approval"  // asked a person to approve
	PlainSend      = "send"      // sent something outside
	PlainWrite     = "write"     // created or changed something
	PlainHandoff   = "handoff"   // passed the work to another agent
	PlainThought   = "thought"   // the agent analysed and wrote its answer
	PlainBlocked   = "blocked"   // a rule did not let an action through
	PlainFailed    = "failed"    // a call failed
	PlainAnswer    = "answer"    // the deliverable
)

// Origins of a step's content.
const (
	OriginPlatform = "platform" // recorded by the platform itself
	OriginAgent    = "agent"    // declared by the agent and not checked by the platform
)

// Technical is the detail behind a step, collapsed in the screen.
type Technical struct {
	Tool         string  `json:"tool,omitempty"`
	Action       string  `json:"action,omitempty"`
	Risk         string  `json:"risk,omitempty"`
	Decision     string  `json:"decision,omitempty"`
	Provider     string  `json:"provider,omitempty"`
	Model        string  `json:"model,omitempty"`
	InputTokens  int     `json:"input_tokens,omitempty"`
	OutputTokens int     `json:"output_tokens,omitempty"`
	CostUSD      float64 `json:"cost_usd,omitempty"`
	LatencyMS    int     `json:"latency_ms,omitempty"`
	TaskID       string  `json:"task_id,omitempty"`
}

// PlainStep is one numbered step.
type PlainStep struct {
	N       int       `json:"n"`
	At      time.Time `json:"at"`
	Kind    string    `json:"kind"`
	Agent   string    `json:"agent,omitempty"`
	From    string    `json:"from,omitempty"` // handoff: the agent that passed it
	Subject string    `json:"subject,omitempty"`
	// What qualifies the subject of a read: file | conn | memory | report | task | request.
	What    string   `json:"what,omitempty"`
	Version int      `json:"version,omitempty"`
	Items   int      `json:"items,omitempty"`
	Status  string   `json:"status,omitempty"` // approval: pending | approved | rejected ...
	By      []string `json:"by,omitempty"`
	WaitMS  int64    `json:"waited_ms,omitempty"`
	Origin  string   `json:"origin"`
	// Figures: on the answer, how its figures stand.
	Sourced     int        `json:"sourced,omitempty"`
	Calculated  int        `json:"calculated,omitempty"`
	Unsupported int        `json:"unsupported,omitempty"`
	Technical   *Technical `json:"technical,omitempty"`
}

// PlainTrace is the whole plain view of one request.
type PlainTrace struct {
	RequestID  string      `json:"request_id"`
	Title      string      `json:"title"`
	Status     string      `json:"status"`
	OfficeName string      `json:"office_name,omitempty"`
	AskedBy    string      `json:"asked_by,omitempty"`
	Steps      []PlainStep `json:"steps"`
	// Partial: the detail of some calls was already purged by the retention of the company.
	Partial bool `json:"partial,omitempty"`
}

// Plain tells a session as numbered plain steps.
func Plain(s Session) PlainTrace {
	pt := PlainTrace{RequestID: s.RequestID, Title: s.Title, Status: s.Status, OfficeName: s.OfficeName, AskedBy: s.AskedBy.Name, Partial: s.Partial, Steps: []PlainStep{}}
	facts := map[string]*TaskFacts{}
	for i := range s.Tasks {
		facts[s.Tasks[i].TaskID] = &s.Tasks[i]
	}
	// what each task read, in the order it will be consumed by its read / search steps
	queues := map[string]*readQueue{}
	for id, f := range facts {
		queues[id] = newReadQueue(f.Reads)
	}
	thought := map[string]bool{} // one «analysed» step per task
	answered := map[string]bool{}
	add := func(st PlainStep) {
		st.N = len(pt.Steps) + 1
		if st.Origin == "" {
			st.Origin = OriginPlatform
		}
		pt.Steps = append(pt.Steps, st)
	}
	for _, st := range s.Steps {
		switch st.Kind {
		case StepRequest:
			add(PlainStep{At: st.At, Kind: PlainAsked, Subject: st.Text})
		case StepRoute:
			add(PlainStep{At: st.At, Kind: PlainAssigned, Agent: st.Agent, Subject: st.Text})
		case StepHandoff:
			add(PlainStep{At: st.At, Kind: PlainHandoff, Agent: st.Agent, From: st.FromAgent, Subject: st.Text})
		case StepModelCall:
			if st.Status == "error" {
				add(PlainStep{At: st.At, Kind: PlainFailed, Agent: st.Agent, Technical: &Technical{TaskID: st.TaskID, Provider: st.Provider, Model: st.Model, LatencyMS: st.LatencyMS}})
				continue
			}
			if !thought[st.TaskID] {
				thought[st.TaskID] = true
				add(PlainStep{At: st.At, Kind: PlainThought, Agent: st.Agent, Technical: &Technical{TaskID: st.TaskID, Provider: st.Provider, Model: st.Model,
					InputTokens: st.InputTokens, OutputTokens: st.OutputTokens, CostUSD: st.CostUSD, LatencyMS: st.LatencyMS}})
			}
		case StepToolCall:
			tech := &Technical{TaskID: st.TaskID, Tool: st.Tool, Action: st.Action, Risk: st.Risk, Decision: st.Decision}
			if st.Decision == "deny" {
				add(PlainStep{At: st.At, Kind: PlainBlocked, Agent: st.Agent, Subject: toolLabel(st.Tool), Technical: tech})
				continue
			}
			kind := classifyTool(st.Tool, st.Action)
			ps := PlainStep{At: st.At, Kind: kind, Agent: st.Agent, Technical: tech}
			if q := queues[st.TaskID]; q != nil && (kind == PlainRead || kind == PlainSearch) {
				if r, ok := q.next(st.Tool); ok {
					ps.Subject, ps.What, ps.Version, ps.Items = readSubject(r), r.Kind, r.Version, r.Items
				}
			}
			if ps.Subject == "" {
				ps.Subject = toolLabel(st.Tool)
			}
			if st.Decision == "require_approval" {
				ps.Status = st.Status // approved / rejected / pending: the matching approval step tells who
			}
			add(ps)
		case StepApproval:
			add(PlainStep{At: st.At, Kind: PlainApproval, Agent: st.Agent, Subject: st.Text, Status: st.Status, By: st.DecidedBy, WaitMS: st.WaitedMS,
				Technical: &Technical{TaskID: st.TaskID, Action: st.Action, Risk: st.Risk}})
		case StepDeliverable:
			f := facts[st.TaskID]
			if f != nil && !answered[st.TaskID] {
				answered[st.TaskID] = true
				for _, c := range f.Calcs {
					add(PlainStep{At: st.At.Add(-2 * time.Microsecond), Kind: PlainCalculate, Agent: st.Agent, Subject: c.Value + " = " + c.Formula, Technical: &Technical{TaskID: st.TaskID}})
				}
				for _, m := range f.Method {
					add(PlainStep{At: st.At.Add(-time.Microsecond), Kind: PlainMethod, Agent: st.Agent, Subject: m, Origin: OriginAgent, Technical: &Technical{TaskID: st.TaskID}})
				}
			}
			a := PlainStep{At: st.At, Kind: PlainAnswer, Agent: st.Agent, Subject: st.Text, Technical: &Technical{TaskID: st.TaskID}}
			if f != nil {
				a.Sourced, a.Calculated, a.Unsupported = f.Sourced, f.Calculated, f.Unsupported
			}
			add(a)
		}
	}
	return pt
}

// ---- helpers ----

// classifyTool says what a tool call is, in the plain sense. Anything unknown is a read-only look until proven otherwise
// only when its action says so; an unknown action that changes something is reported as a change, never hidden as a read.
func classifyTool(tool, action string) string {
	a := strings.ToLower(action)
	t := strings.ToLower(tool)
	has := func(words ...string) bool {
		for _, w := range words {
			if strings.Contains(a, w) {
				return true
			}
		}
		return false
	}
	switch {
	case t == "code" || has("calc", "run_code", "execute"):
		return PlainCalculate
	case has("send", "reply", "forward", "publish", "post", "notify", "pay", "transfer", "submit"):
		return PlainSend
	case has("search", "find", "query", "lookup"):
		return PlainSearch
	case has("read", "get", "list", "fetch", "view", "recent", "open", "load", "income_statement"):
		return PlainRead
	case has("write", "create", "update", "edit", "move", "delete", "remove", "save", "add", "set", "archive", "restore"):
		return PlainWrite
	}
	return PlainRead
}

func toolLabel(tool string) string { return strings.TrimSpace(tool) }

type readQueue struct {
	files, conn, other []Read
}

func newReadQueue(rs []Read) *readQueue {
	q := &readQueue{}
	for _, r := range rs {
		switch r.Kind {
		case "file":
			q.files = append(q.files, r)
		case "conn":
			q.conn = append(q.conn, r)
		default:
			q.other = append(q.other, r)
		}
	}
	return q
}

// next hands out the next thing read by that kind of tool: files for the drive («fs»), platform reads for a connector,
// memories and earlier results for the memory and the plan.
func (q *readQueue) next(tool string) (Read, bool) {
	pop := func(l *[]Read) (Read, bool) {
		if len(*l) == 0 {
			return Read{}, false
		}
		r := (*l)[0]
		*l = (*l)[1:]
		return r, true
	}
	switch strings.ToLower(tool) {
	case "fs", "drive", "files":
		return pop(&q.files)
	case "memory":
		return pop(&q.other)
	}
	if r, ok := pop(&q.conn); ok {
		return r, true
	}
	return Read{}, false
}

func readSubject(r Read) string {
	switch r.Kind {
	case "file":
		if r.Path != "" {
			return path.Base(r.Path)
		}
	case "conn":
		if r.Query != "" {
			return strings.TrimSpace(r.Tool + " " + r.Query)
		}
		return strings.TrimSpace(r.Tool)
	}
	return r.Title
}
