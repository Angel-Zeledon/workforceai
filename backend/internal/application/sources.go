package application

import (
	"context"
	"slices"
	"strconv"
	"strings"

	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/policy"
)

// Sources of a deliverable (audit 2026-12-09, «datos y conocimiento»): the backend records, from what the run
// REALLY saw (the reads of the task, what it was handed as context), what the deliverable was built from: files
// with their version and hash, the connector queries, the memories and the previous tasks. Whatever «sources» the
// runtime sends is discarded: the list is only ever the backend's own. A deliverable of a financial nature that
// read nothing is marked «sin fuentes» so the person sees the warning before relying on it.

const (
	maxOutputSources  = 40
	maxSourceTitle    = 120
	maxFileSources    = 20
	financialRoleHint = "financ contab tesor cuentas accounting treasury payable receivable fiscal impuest nomina payroll cobranz"
)

// checkEvidence checks the citations of a fresh runtime output and records its sources.
func (o *Orchestrator) checkEvidence(ctx context.Context, rs *run, t domain.Task, in RunTaskRequest, out *domain.StructuredOutput) {
	o.checkCitations(ctx, rs, t, in, out)
	o.recordOutputSources(ctx, rs, t, in, out)
	o.recordSignals(ctx, t, out)
}

// recordSignals marks every figure of the deliverable (sourced / calculated / unsupported) from the citations that
// were just checked, bounds the declared method, and leaves the unsupported figures in the audit trail. Whatever
// «signals» the runtime sent is discarded.
func (o *Orchestrator) recordSignals(ctx context.Context, t domain.Task, out *domain.StructuredOutput) {
	if out == nil {
		return
	}
	out.Signals = nil
	out.Method = cleanMethod(out.Method)
	sig := buildSignals(*out)
	out.Signals = sig
	if sig == nil || !sig.Banner {
		return
	}
	var un []map[string]string
	for _, it := range sig.Items {
		if it.Status != domain.SignalUnsupported || len(un) >= 10 {
			continue
		}
		m := map[string]string{"value": it.Value, "where": it.Where}
		if it.Reason != "" {
			m["reason"] = it.Reason
		}
		un = append(un, m)
	}
	o.rec.Audit(ctx, domain.AuditLog{Actor: "system", Action: "evidence.unsupported_figures", Entity: "task", EntityID: t.ID, RequestID: t.RequestID,
		Details: map[string]any{"agent_id": t.AgentID, "unsupported": sig.Unsupported, "sourced": sig.Sourced, "calculated": sig.Calculated, "figures": un}})
}

func (o *Orchestrator) recordOutputSources(ctx context.Context, rs *run, t domain.Task, in RunTaskRequest, out *domain.StructuredOutput) {
	if out == nil {
		return
	}
	out.Sources, out.NoSources = nil, false // never what the runtime says
	srcs := buildSources(rs.seenOf(t.ID), in, out)
	out.Sources = srcs
	if len(srcs) == 0 {
		agent, _ := o.store.GetAgent(ctx, o.org(ctx), t.AgentID)
		out.NoSources = isFinancialDeliverable(agent, t)
	}
	if len(srcs) == 0 && !out.NoSources {
		return
	}
	list := make([]map[string]any, 0, len(srcs))
	for _, s := range srcs {
		m := map[string]any{"kind": s.Kind}
		for k, v := range map[string]string{"ref": s.Ref, "title": s.Title, "path": s.Path, "sha256": s.SHA256, "provider": s.Provider, "tool": s.Tool, "query": s.Query} {
			if v != "" {
				m[k] = v
			}
		}
		if s.Version > 0 {
			m["version"] = s.Version
		}
		if s.Items > 0 {
			m["items"] = s.Items
		}
		list = append(list, m)
	}
	o.rec.Audit(ctx, domain.AuditLog{Actor: "system", Action: "evidence.sources_recorded", Entity: "task", EntityID: t.ID, RequestID: t.RequestID,
		Details: map[string]any{"agent_id": t.AgentID, "title": oneLine(t.Title, maxSourceTitle), "count": len(srcs), "no_sources": out.NoSources, "sources": list}})
}

// buildSources lists what the task saw, in a stable order.
func buildSources(seen taskSeen, in RunTaskRequest, out *domain.StructuredOutput) []domain.OutputSource {
	var res []domain.OutputSource
	have := map[string]bool{}
	add := func(key string, s domain.OutputSource) {
		if key != "" && have[key] {
			return
		}
		have[key] = true
		s.Title = oneLine(s.Title, maxSourceTitle)
		res = append(res, s)
	}
	// files: the version and hash that were read (the same file read twice at two versions lists both)
	files := slices.Clone(seen.files)
	slices.SortFunc(files, func(a, b seenItem) int {
		return strings.Compare(a.src.Path+"\x00"+strconv.Itoa(a.src.Version)+a.src.FileID, b.src.Path+"\x00"+strconv.Itoa(b.src.Version)+b.src.FileID)
	})
	nFiles := 0
	for _, f := range files {
		if IsInternalSkillFile(f.src.Path) {
			continue // the instructions of a skill are the agent's own, not a document of the person
		}
		if nFiles >= maxFileSources {
			break
		}
		at := f.at
		key := "file\x00" + f.src.FileID + "\x00" + strconv.Itoa(f.src.Version) + "\x00" + f.src.Hash
		if _, dup := have[key]; dup {
			continue
		}
		nFiles++
		add(key, domain.OutputSource{Kind: domain.SourceKindFile, FileID: f.src.FileID, Path: f.src.Path, Version: f.src.Version, SHA256: f.src.Hash,
			Ref: "file:" + f.src.FileID, Title: baseName(f.src.Path), ReadAt: &at})
	}
	// connector reads grouped by tool and query
	type grp struct {
		src domain.OutputSource
	}
	groups := map[string]*grp{}
	var order []string
	for _, it := range seen.conn {
		k := it.src.Provider + "\x00" + strings.ToLower(it.src.Tool) + "\x00" + it.src.Query
		g := groups[k]
		if g == nil {
			at := it.at
			g = &grp{src: domain.OutputSource{Kind: domain.SourceKindConn, Provider: it.src.Provider, Tool: strings.ToLower(it.src.Tool), Query: it.src.Query, ReadAt: &at}}
			groups[k] = g
			order = append(order, k)
		}
		g.src.Items++
		if it.at.Before(*g.src.ReadAt) {
			at := it.at
			g.src.ReadAt = &at
		}
	}
	slices.Sort(order)
	for _, k := range order {
		add("conn\x00"+k, groups[k].src)
	}
	// memories and tasks the task was handed or searched for
	refs := map[string]string{}
	for ref, title := range seen.recall {
		refs[ref] = title
	}
	for _, m := range in.Recalled {
		if m.Ref != "" {
			refs[m.Ref] = m.Title
		}
	}
	keys := make([]string, 0, len(refs))
	for ref := range refs {
		keys = append(keys, ref)
	}
	slices.Sort(keys)
	for _, ref := range keys {
		kind, rest, _ := strings.Cut(ref, ":")
		switch kind {
		case "task":
			add("task:"+rest, domain.OutputSource{Kind: domain.SourceKindTask, Ref: ref, Title: refs[ref]})
		case "report":
			add(ref, domain.OutputSource{Kind: domain.SourceKindReport, Ref: ref, Title: refs[ref]})
		case "file":
			add("pathref\x00"+rest, domain.OutputSource{Kind: domain.SourceKindFile, Ref: ref, Path: rest, Title: orElse(refs[ref], baseName(rest))})
		default:
			add(ref, domain.OutputSource{Kind: domain.SourceKindMemory, Ref: ref, Title: refs[ref]})
		}
	}
	// previous tasks of the plan whose output this one received
	for _, d := range in.Context.DependencyOutputs {
		if d.TaskID != "" {
			add("task:"+d.TaskID, domain.OutputSource{Kind: domain.SourceKindTask, Ref: "task:" + d.TaskID, Title: orElse(d.Title, d.Output.Summary)})
		}
	}
	// a figure the person wrote in their own request is a source too (the citation was checked)
	if out != nil {
		for _, c := range out.Citations {
			if c.Kind == CiteRequest && c.Status == domain.CitationVerified {
				add("request", domain.OutputSource{Kind: domain.SourceKindRequest, Title: "Tu pedido"})
				break
			}
		}
	}
	if len(res) > maxOutputSources {
		res = res[:maxOutputSources]
	}
	return res
}

func orElse(a, b string) string {
	if strings.TrimSpace(a) != "" {
		return a
	}
	return b
}

func baseName(p string) string {
	if i := strings.LastIndex(p, "/"); i >= 0 {
		return p[i+1:]
	}
	return p
}

// isFinancialDeliverable says whether the work is of a financial nature: its agent works in a finance department
// or role, or the task speaks of invoices, payments or payroll.
func isFinancialDeliverable(a domain.Agent, t domain.Task) bool {
	hay := strings.ToLower(a.Role + " " + a.ID)
	if a.Department != nil {
		hay += " " + strings.ToLower(*a.Department)
	}
	for _, w := range strings.Fields(financialRoleHint) {
		if strings.Contains(hay, w) {
			return true
		}
	}
	return policy.FinancialText(t.Title + " " + t.Description)
}
