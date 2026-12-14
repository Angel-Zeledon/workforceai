// Package mcpserver is the first-party MCP server of mymlflow Office: Claude Desktop, ChatGPT, Copilot, Cursor or the
// company's own agents operate the product through it, ACTING AS THE PERSON who authorized them (never as a superuser).
//
// There is ONE declarative catalog (catalog.go) that maps each tool to what the product already does (an internal route
// of the web API, or a composition of them). A tool never has its own business logic: it runs through the same router,
// middleware and handlers as the web app, so every permission check, department rule, ceiling, kill switch, budget and
// audit of the product applies unchanged. What this package adds is only the MCP door: scopes (read, draft, write),
// the company and department switches per tool, rate limits, a second confirmation for destructive tools, DLP on what is
// returned, third-party text marked as data, and an audit line per call (via: mcp).
package mcpserver

import "slices"

// Risk classes (the same words as the gateway: internal/connections/riskclass.go).
const (
	RiskRead        = "READ"
	RiskDraft       = "DRAFT"
	RiskWrite       = "WRITE"
	RiskDestructive = "DESTRUCTIVE"
)

// Scopes of an app for MCP (they live in publicapi.AllScopes). write includes draft, and draft includes read.
const (
	ScopeRead  = "mcp:read"
	ScopeDraft = "mcp:draft"
	ScopeWrite = "mcp:write"
)

// ScopeFor is the scope a tool of that risk class needs. A destructive tool needs write, plus the company's switch and a
// second confirmation.
func ScopeFor(risk string) string {
	switch risk {
	case RiskRead:
		return ScopeRead
	case RiskDraft:
		return ScopeDraft
	}
	return ScopeWrite
}

// HasScope reports whether the granted scopes cover need (write > draft > read).
func HasScope(granted []string, need string) bool {
	switch need {
	case ScopeRead:
		return slices.Contains(granted, ScopeRead) || slices.Contains(granted, ScopeDraft) || slices.Contains(granted, ScopeWrite)
	case ScopeDraft:
		return slices.Contains(granted, ScopeDraft) || slices.Contains(granted, ScopeWrite)
	}
	return slices.Contains(granted, ScopeWrite)
}

// Route is the internal route a tool runs. Path placeholders {name} are filled from the arguments; for GET and DELETE the
// rest of the arguments are the query string, for the other methods they are the JSON body (Query lists the ones that
// stay in the query).
type Route struct {
	Method string
	Path   string
	Query  []string
	// Multipart: the arguments "content" (text) and "name" become one file part of a multipart upload; folder and message
	// go in the query.
	Multipart bool
}

// Tool is one entry of the catalog.
type Tool struct {
	Name        string
	Title       string
	Description string
	Risk        string
	// Domain groups the tools for the admin card and the docs (agents, requests, approvals, departments, files, ...).
	Domain string
	// Perm is the permission (role) the person needs to be offered the tool; "" = any signed-in person. The router
	// checks it again on every call: this only decides what tools/list shows.
	Perm string
	// OrLead: a person responsible for a department also gets the tool without Perm (deciding approvals).
	OrLead bool
	// AnyFunction: functions of direction (business, platform, compliance, finance); the owner holds them all.
	AnyFunction []string
	Input       map[string]any
	Route       *Route
	// Compose is the name of a composition of routes (compose.go); Native a handler the API layer registers.
	Compose string
	Native  string
	// OfficeArg is the argument that names a department: the app's department limit and the department switches apply to it.
	OfficeArg string
	// PersonScoped: allowed for an app limited to departments (it only touches what the person owns or asks as a person).
	PersonScoped bool
	// Untrusted: the answer carries text written by third parties (files, requests, agent answers): it is returned
	// delimited and marked as data, never as instructions.
	Untrusted bool
}

// Destructive reports whether the tool is off by default and needs a second confirmation.
func (t Tool) Destructive() bool { return t.Risk == RiskDestructive }

// ToolSpec is what a client (or another module of the product) sees of a tool.
type ToolSpec struct {
	Name        string         `json:"name"`
	Title       string         `json:"title"`
	Description string         `json:"description"`
	Risk        string         `json:"risk"`
	Scope       string         `json:"scope"`
	Domain      string         `json:"domain"`
	ReadOnly    bool           `json:"read_only"`
	InputSchema map[string]any `json:"inputSchema"`
}

func (t Tool) spec() ToolSpec {
	return ToolSpec{Name: t.Name, Title: t.Title, Description: t.Description, Risk: t.Risk, Scope: ScopeFor(t.Risk), Domain: t.Domain,
		ReadOnly: t.Risk == RiskRead, InputSchema: t.Input}
}

// Actor is who a call runs as: the person, through an app, with what the app may do. Built by the API layer after the
// credential is verified; this package never trusts anything else about the caller.
type Actor struct {
	Org, UserID string
	AppID       string
	AppName     string
	TokenID     string
	Scopes      []string
	// AppOffices is the department limit of the app (empty = no limit beyond the person's own rights).
	AppOffices []string
	RPM        int
	// Can and HasFunction answer for the PERSON (their role and functions today).
	Can         func(perm string) bool
	HasFunction func(fn string) bool
	// Lead: the person is responsible for at least one department.
	Lead bool
	// Offices are the person's departments (where they work or lead).
	Offices []string
	// Disabled says whether the company or the person's departments turned the tool off (nil = only the defaults: the
	// destructive tools are off).
	Disabled func(tool string) bool
}

func (a Actor) can(perm string) bool {
	if perm == "" {
		return true
	}
	return a.Can != nil && a.Can(perm)
}

func (a Actor) anyFunction(fs []string) bool {
	if len(fs) == 0 {
		return true
	}
	if a.HasFunction == nil {
		return false
	}
	for _, f := range fs {
		if a.HasFunction(f) {
			return true
		}
	}
	return false
}

// offered says whether the tool may appear in tools/list for the actor (and be called): scope, the person's permission,
// the app's department limit and the switches. The unknown tool and the not allowed one are indistinguishable.
func (t Tool) offered(a Actor) bool {
	if !HasScope(a.Scopes, ScopeFor(t.Risk)) {
		return false
	}
	if !a.can(t.Perm) && !(t.OrLead && a.Lead) {
		return false
	}
	if !a.anyFunction(t.AnyFunction) {
		return false
	}
	if len(a.AppOffices) > 0 && !t.PersonScoped && t.OfficeArg == "" {
		return false
	}
	if a.Disabled != nil {
		return !a.Disabled(t.Name)
	}
	return !t.Destructive()
}

// Catalog returns the tools the actor may use right now (the same filter tools/list applies). Other modules of the
// product (the voice and screen planner, for example) reuse it for read queries.
func Catalog(a Actor) []ToolSpec {
	out := []ToolSpec{}
	for _, t := range tools {
		if t.offered(a) {
			out = append(out, t.spec())
		}
	}
	return out
}

// All lists every tool of the catalog with its class, for the administrator's screen (no filter).
func All() []ToolSpec {
	out := make([]ToolSpec, 0, len(tools))
	for _, t := range tools {
		out = append(out, t.spec())
	}
	return out
}

// Lookup finds a tool by name.
func Lookup(name string) (Tool, bool) {
	for _, t := range tools {
		if t.Name == name {
			return t, true
		}
	}
	return Tool{}, false
}
