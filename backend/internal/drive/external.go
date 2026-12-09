package drive

import (
	"context"
	"fmt"
	"strings"
)

// External documents (decision 2026-12-07): the company's SharePoint/OneDrive and Google Drive are read where they live
// (internal/extdocs). fs.search adds their passages, each with the link to the original, and only those the person the
// call works for can read at the source. The drive only declares the contract, like ChunkSearcher.

// ExternalQuery is a search over the connected sources.
type ExternalQuery struct {
	Query string
	// Person is the person the call works for ("" = nobody: a scheduled or system run). The source answers for them.
	Person string
	// Office is the office of the agent ("" = General or none): with no person, only what is shared with its group.
	Office string
	Limit  int
}

// ExternalHit is a passage of a document that lives in another system.
type ExternalHit struct {
	Provider string `json:"provider"` // m365 | google
	Name     string `json:"name"`
	Link     string `json:"link"`
	Snippet  string `json:"snippet"`
	Modified string `json:"modified,omitempty"`
}

// ExternalSearcher is implemented by internal/extdocs. It must fail closed: an error or an unknown person gives nothing.
type ExternalSearcher interface {
	SearchExternal(ctx context.Context, org string, q ExternalQuery) ([]ExternalHit, error)
}

// SetExternal plugs the connected sources after construction. Call it before serving.
func (s *Service) SetExternal(e ExternalSearcher) { s.cfg.External = e }

// withExternal adds the passages of the connected sources to the result of fs.search.
func (a *AgentFS) withExternal(ctx context.Context, args map[string]any, sc scope, rr RunResult) RunResult {
	ext := a.Svc.cfg.External
	q := strings.TrimSpace(argStr(args, "query"))
	if ext == nil || q == "" || !rr.OK || sc.foreign || sc.customer != "" {
		return rr // a requester the drive cannot tell, or a customer-scoped task, never reads the company's other systems
	}
	lim, _ := argInt(args, "limit")
	if lim <= 0 || lim > 10 {
		lim = 5
	}
	hits, err := ext.SearchExternal(ctx, a.Svc.org(ctx), ExternalQuery{Query: q, Person: sc.person, Office: sc.officeID, Limit: lim})
	if err != nil || len(hits) == 0 {
		return rr
	}
	var b strings.Builder
	for _, line := range strings.SplitAfter(rr.Text, "\n") {
		if !strings.HasPrefix(line, "(no matches") {
			b.WriteString(line)
		}
	}
	data := make([]map[string]any, 0, len(hits))
	for _, h := range hits {
		fmt.Fprintf(&b, "[%s] %s | external source, read where it lives | %s\n  %s\n", h.Name, h.Provider, h.Link, h.Snippet)
		data = append(data, map[string]any{"name": h.Name, "provider": h.Provider, "link": h.Link})
	}
	rr.Text = b.String()
	rr.Summary = fmt.Sprintf("%s + %d external passage(s)", rr.Summary, len(hits))
	if rr.Data == nil {
		rr.Data = map[string]any{}
	}
	rr.Data["external"] = data
	rr.AuthoredByOthers = true
	return rr
}
