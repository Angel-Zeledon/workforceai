package application

import (
	"context"
	"errors"
	"slices"

	"aiworkforce/backend/internal/domain"
)

// Environments of an agent (internal/promotion): live traffic runs the PRODUCTION snapshot, so editing the agent (the
// draft) changes nothing for the people using it until a promotion is approved. What is pinned is what shapes the work:
// name, title, role, responsibilities, tools, instructions, creativity, routing tags and tone. The controls are NOT
// pinned: a pause, the kill switch, autonomy, permissions, budgets and connection grants apply the moment they change
// (a stricter control must never wait for a promotion). An agent with no production pointer has no environments and
// works exactly as it always did.

// Environments a request can run in.
const (
	EnvProduction = "production" // live traffic: the production snapshot
	EnvTest       = "test"       // what is in the test environment: its snapshot and its connections
	EnvDraft      = "draft"      // the agent as it is being edited (evaluations): live configuration, the test connections
)

// EnvPin is the configuration an environment runs for an agent.
type EnvPin struct {
	Version                        int
	Name, Title, Role              string
	Responsibilities, Tools        []string
	Skills                         []string // routing tags of the work profile
	Instructions, Creativity, Tone string
	HasJob                         bool // the snapshot knows the responsibilities (they are only pinned then)
	// CapabilitiesOff and CapabilitiesOn are the agent's own choices in that snapshot ("skill:name", "tool:ledger",
	// "connection:docusign"; internal/capkits): a draft choice reaches live traffic only when the agent is promoted.
	CapabilitiesOff, CapabilitiesOn []string
}

// ToolFilter returns the tools an agent may not use because a department or the company forbids or turned them off, or
// because its own (promoted) choices turned them off. It is read live: a lock never waits for a promotion. Nil: none.
type ToolFilter func(ctx context.Context, org, agentID string, pin *EnvPin) []string

// SetToolFilter installs the capability policy (cmd/server). Without it every tool of the agent is kept as before.
func (o *Orchestrator) SetToolFilter(f ToolFilter) { o.toolFilter = f }

// PinFrom is the environment snapshot of the work under ctx (nil: none).
func PinFrom(ctx context.Context) *EnvPin { return pinFrom(ctx) }

// applyCaps takes from the agent the tools the capability policy turned off. It only ever removes.
func (o *Orchestrator) applyCaps(ctx context.Context, a domain.Agent, pin *EnvPin) domain.Agent {
	if o.toolFilter == nil {
		return a
	}
	off := o.toolFilter(ctx, o.org(ctx), a.ID, pin)
	if len(off) == 0 {
		return a
	}
	kept := make([]string, 0, len(a.Tools))
	for _, t := range a.Tools {
		if !slices.Contains(off, t) {
			kept = append(kept, t)
		}
	}
	a.Tools = kept
	return a
}

// EnvPinner returns the snapshot an environment runs for an agent; nil, nil = the agent has no environments (live config).
type EnvPinner func(ctx context.Context, org, agentID, env string) (*EnvPin, error)

// SetEnvPinner installs the environments (cmd/server/alm.go). Without it every agent works as before.
func (o *Orchestrator) SetEnvPinner(f EnvPinner) { o.envPin = f }

type envKey struct{}

// WithEnv marks the work under ctx as running in an environment ("" = live traffic = production).
func WithEnv(ctx context.Context, env string) context.Context {
	return context.WithValue(ctx, envKey{}, env)
}

// EnvFrom is the environment of the work under ctx ("" = live traffic).
func EnvFrom(ctx context.Context) string {
	e, _ := ctx.Value(envKey{}).(string)
	return e
}

type pinKey struct{}

func withPin(ctx context.Context, p *EnvPin) context.Context {
	return context.WithValue(ctx, pinKey{}, p)
}

func pinFrom(ctx context.Context) *EnvPin {
	p, _ := ctx.Value(pinKey{}).(*EnvPin)
	return p
}

func (r *run) env() string {
	r.ext.mu.Lock()
	defer r.ext.mu.Unlock()
	return r.ext.env
}

// pinOf is the snapshot of an environment for an agent ("" = nil: no pin). A draft run is the live configuration.
func (o *Orchestrator) pinOf(ctx context.Context, agentID, env string) (*EnvPin, error) {
	if o.envPin == nil || env == EnvDraft {
		return nil, nil
	}
	if env == "" {
		env = EnvProduction
	}
	return o.envPin(ctx, o.org(ctx), agentID, env)
}

// applyPin returns the agent as the environment sees it. Tools are the intersection: a tool added to the draft does not
// reach production, a tool taken away applies at once.
func applyPin(a domain.Agent, p *EnvPin) domain.Agent {
	if p == nil {
		return a
	}
	if p.Name != "" {
		a.Name = p.Name
	}
	if p.Title != "" {
		a.Title = p.Title
	}
	if p.Role != "" {
		a.Role = p.Role
	}
	if p.HasJob {
		a.Responsibilities = slices.Clone(p.Responsibilities)
	}
	var tools []string
	for _, t := range p.Tools {
		if slices.Contains(a.Tools, t) {
			tools = append(tools, t)
		}
	}
	a.Tools = tools
	return a
}

// pinAgents returns the agents as live traffic sees them (the chat, the desk, the people channels) and the style with
// the pinned tones. A snapshot that cannot be read leaves the agent as it is: a chat answer has no side effect, and
// the tasks (which have them) fail closed instead.
func (o *Orchestrator) pinAgents(ctx context.Context, agents []domain.Agent, style *RunStyle) []domain.Agent {
	if o.envPin == nil {
		return agents
	}
	out := make([]domain.Agent, len(agents))
	var tones map[string]string
	for i, a := range agents {
		pin, err := o.pinOf(ctx, a.ID, EnvFrom(ctx))
		if err != nil {
			o.log.Warn("environment snapshot unavailable for a chat", "agent", a.ID, "err", err)
			out[i] = o.applyCaps(ctx, a, nil) // a lock never waits: it applies even when the snapshot cannot be read
			continue
		}
		out[i] = o.applyCaps(ctx, applyPin(a, pin), pin)
		if pin != nil && style != nil {
			if tones == nil {
				tones = make(map[string]string, len(style.AgentTones)+1)
				for k, v := range style.AgentTones {
					tones[k] = v
				}
			}
			tones[a.ID] = pin.Tone
		}
	}
	if tones != nil {
		style.AgentTones = tones
	}
	return out
}

// pinRunProfile puts the snapshot's work profile and tone on a runtime request (decorateRun).
func pinRunProfile(ctx context.Context, in *RunTaskRequest, orgTone string) {
	p := pinFrom(ctx)
	if p == nil {
		return
	}
	in.Agent.Instructions, in.Agent.Creativity, in.Agent.Skills = p.Instructions, p.Creativity, slices.Clone(p.Skills)
	in.Tone = p.Tone
	if in.Tone == "" {
		in.Tone = orgTone // the agent had no tone of its own in that version: the organization's, never the draft's
	}
}

// EnvOfRequest is the environment a request runs in (the Tool Gateway asks it for a call that reaches it without the
// environment in its context: an approved action run later, a retry). Live traffic is production.
func (o *Orchestrator) EnvOfRequest(ctx context.Context, org, requestID string) (string, error) {
	if o.durable.runs == nil {
		return EnvProduction, nil
	}
	m, err := o.durable.runs.GetRunMeta(ctx, org, requestID)
	if errors.Is(err, domain.ErrNotFound) {
		return EnvProduction, nil
	}
	if err != nil {
		return "", err
	}
	if m.Env == "" {
		return EnvProduction, nil
	}
	return m.Env, nil
}
