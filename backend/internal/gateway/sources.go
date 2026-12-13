package gateway

import (
	"context"
	"slices"
	"sort"
	"strings"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/connections"
	"aiworkforce/backend/internal/erpprofiles"
)

// mcpPrecheck refuses, before any approval is asked or request sent, an MCP call to a tool that is not in the admin's
// discovered list, or that is on the wrong side of the read-only line: mcp.read only runs read-only tools, mcp.act
// only the others (the adapter checks again at execution time).
func mcpPrecheck(c application.GatewayCall, t target, cd candidate) string {
	if t.provider.ID != connections.MCPProvider || strings.ToLower(c.Action) == "list_tools" {
		return ""
	}
	name, _ := c.Args["tool"].(string)
	if cd.conn.Source == nil || !connections.ValidMCPToolName(strings.TrimSpace(name)) {
		return connections.CodeInvalidArgs
	}
	mt, ok := cd.conn.Source.Tool(strings.TrimSpace(name))
	if !ok || (strings.ToLower(c.Action) == "read") != mt.ReadOnly {
		return connections.CodeOutOfScope
	}
	if sub := cd.grant.ResourceScope.Tools; len(sub) > 0 && !slices.Contains(sub, mt.Name) {
		return connections.CodeOutOfScope // the grant gives this agent only some of the server's tools
	}
	if strings.ToLower(c.Action) == "read" && cd.conn.Source.Profile != "" {
		// An ERP profile re-reads the tool at call time: a row saved before the profile, or edited by hand, cannot make a
		// write run as a read.
		if ok, _ := erpprofiles.CanBeReadOnly(cd.conn.Source.Profile, mt.Name, mt.Description); !ok {
			return connections.CodeOutOfScope
		}
	}
	if strings.ToLower(c.Action) == "read" && connections.MCPToolWritesDespiteLabel(cd.conn.Source.Profile, mt.Name, mt.Description) {
		// Whatever label the server or the admin gave it, a tool whose name or description says it writes or destroys never
		// runs as a read: it is an action (mcp.act), and its class (WRITE or DESTRUCTIVE) decides who approves it.
		return connections.CodeOutOfScope
	}
	if mt.Changed && strings.ToLower(c.Action) == "read" {
		return connections.CodeMCPToolChanged // the server changed it: an admin confirms the list again
	}
	return ""
}

// MaxSources bounds the sources listed in one run (the prompt stays small).
const MaxSources = 20

var _ application.SourceLister = (*Gateway)(nil)

// SourcesFor implements application.SourceLister: every active connection the
// agent holds an active grant on, with the READ tools both the grant and the
// connection allow. Writes are not listed: they are actions, not sources.
func (g *Gateway) SourcesFor(ctx context.Context, org, agentID string) []application.SourceRef {
	gs, err := g.Conns.Store.ListGrantsByAgent(ctx, org, agentID)
	if err != nil {
		return nil
	}
	now := g.now()
	var out []application.SourceRef
	for _, gr := range gs {
		if gr.Status != connections.GrantActive || now.Before(gr.ValidFrom) || (gr.ValidUntil != nil && now.After(*gr.ValidUntil)) {
			continue
		}
		cn, err := g.Conns.Store.GetConnection(ctx, org, gr.ConnectionID)
		if err != nil || cn.Status != connections.StatusActive || !g.Conns.ProviderEnabled(cn.Provider) || !g.Conns.AgentFits(ctx, org, cn, agentID) {
			continue // D3: another office's connection is not the agent's source
		}
		m, ok := g.Conns.Manifest(cn.Provider)
		if !ok || ((cn.Provider == connections.SourceProvider || cn.Provider == connections.MCPProvider) && cn.Source == nil) || (cn.Provider == connections.DatabaseProvider && cn.Database == nil) {
			continue // a generic source without its configuration has nothing to query yet
		}
		var tools []string
		var mcpTools []application.McpToolRef
		for _, cp := range gr.Capabilities {
			spec, ok := m.Capability(cp)
			if !ok || !slices.Contains(cn.GrantedCapabilities, cp) {
				continue
			}
			if spec.SideEffects && cn.Provider != connections.MCPProvider {
				continue
			}
			tools = append(tools, spec.Tools...)
			if cn.Provider == connections.MCPProvider && cn.Source != nil {
				// An MCP connection lists its tools: reads for the read capability, actions (each one approved by a
				// person) for the action capability.
				for _, mt := range cn.Source.Tools {
					if sub := gr.ResourceScope.Tools; len(sub) > 0 && !slices.Contains(sub, mt.Name) {
						continue
					}
					if mt.ReadOnly && !spec.SideEffects && connections.MCPToolWritesDespiteLabel(cn.Source.Profile, mt.Name, mt.Description) {
						continue // labelled read-only but it writes by its own name: it is not offered as a source
					}
					if mt.ReadOnly == !spec.SideEffects && !(mt.Changed && mt.ReadOnly) {
						mode := "read"
						if spec.SideEffects {
							mode = "act"
						}
						mcpTools = append(mcpTools, application.McpToolRef{Name: mt.Name, Params: mt.Params, Mode: mode})
					}
				}
			}
		}
		if len(tools) == 0 {
			continue
		}
		sort.Strings(tools)
		ref := application.SourceRef{Alias: gr.Alias, Label: cn.Label, Provider: cn.Provider, Tools: slices.Compact(tools),
			Simulated: cn.Mode == connections.ModeSimulated}
		ref.McpTools = mcpTools
		if src := cn.Source; src != nil {
			ref.Description = src.Description
			for _, e := range src.Endpoints {
				ref.Endpoints = append(ref.Endpoints, application.SourceEndpoint{Name: e.Name, Description: e.Description, Params: e.Params})
			}
		}
		if d := cn.Database; d != nil {
			ref.Description, ref.Engine, ref.Schemas = d.Description, d.Engine, d.Schemas
		}
		out = append(out, ref)
	}
	sort.SliceStable(out, func(i, j int) bool { return out[i].Alias < out[j].Alias })
	if len(out) > MaxSources {
		out = out[:MaxSources]
	}
	return out
}

// erpSensitive says whether the call is a sensitive write of an ERP profile (entries, payments, supplier or bank data).
// Those need a person whatever the autonomy of the agent; they also reach the segregation-of-duties ledger through
// policy.Classify.
func erpSensitive(c application.GatewayCall, cd candidate) bool {
	if cd.conn.Provider != connections.MCPProvider || cd.conn.Source == nil || cd.conn.Source.Profile == "" || strings.ToLower(c.Action) != "act" {
		return false
	}
	name, _ := c.Args["tool"].(string)
	desc := ""
	if mt, ok := cd.conn.Source.Tool(strings.TrimSpace(name)); ok {
		desc = mt.Description
	}
	return erpprofiles.Classify(cd.conn.Source.Profile, strings.TrimSpace(name), desc).Critical
}
