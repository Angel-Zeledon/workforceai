package api

import (
	"context"
	"net/http"
	"net/url"

	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/connections"
	"aiworkforce/backend/internal/needsyou"
)

// MCP servers that ask the company to log in with OAuth. The wizard asks whether a server wants a login before any
// connection exists (it lists who would log them in and the scopes); the login itself is the generic
// POST /connections/{id}/oauth/start + GET /connections/oauth/callback. Tokens never reach the browser.

// mcpOAuthDetect: POST /connections/mcp/oauth/detect {base_url, office_id}. Same rights as creating the connection.
func (s *server) mcpOAuthDetect(w http.ResponseWriter, r *http.Request) {
	var body struct {
		BaseURL  string `json:"base_url"`
		OfficeID string `json:"office_id"`
	}
	if err := s.decode(w, r, &body); err != nil {
		s.connErr(w, err)
		return
	}
	sc, err := s.connScope(r)
	if err != nil {
		s.connErr(w, err)
		return
	}
	if !s.officeOK(w, r, sc, connections.NormOffice(body.OfficeID)) {
		return
	}
	res, err := s.Conns.MCPOAuthDetect(r.Context(), s.org(r), s.actor(r), body.BaseURL)
	if err != nil {
		s.dbErr(w, err)
		return
	}
	writeJSON(w, http.StatusOK, res)
}

// nyConnections: "Te necesitan" for whoever manages a connection whose login or key stopped working (status
// needs_reauth): the admins, and the responsible of the connection's department. A connection the person does not see
// (a private department they are not in) is not listed.
func (s *server) nyConnections(r *http.Request, v nyViewer) needsyou.Source {
	if s.Conns == nil {
		return needsyou.Source{}
	}
	return needsyou.Source{Kind: needsyou.KindConnection, Collect: func(ctx context.Context, _ bool) ([]needsyou.Item, error) {
		cs, err := s.Conns.Store.ListConnections(ctx, s.org(r), "", connections.StatusNeedsReauth)
		if err != nil {
			return nil, err
		}
		if len(cs) == 0 {
			return nil, nil
		}
		sc, err := s.connScope(r)
		if err != nil {
			return nil, err
		}
		var out []needsyou.Item
		for _, c := range cs {
			if !s.Conns.ProviderEnabled(c.Provider) || !sc.sees(c) || !(v.can(auth.PermConnectionsManage) || sc.leads(c.OfficeID)) {
				continue
			}
			it := needsyou.Item{ID: c.ID, Title: c.Label, CreatedAt: c.UpdatedAt, Target: "/connections?connection=" + url.QueryEscape(c.ID),
				Params: map[string]string{"provider": c.Provider}}
			if office := connections.NormOffice(c.OfficeID); office != "" {
				it.OfficeID = office
				if sc.m != nil {
					if o, ok := sc.m.Office(office); ok {
						it.OfficeName = o.Name
					}
				}
			}
			if c.IsMCPOAuth() {
				it.Signal = "oauth" // the fix is to log in again, not to paste a key
			}
			out = append(out, it)
		}
		return out, nil
	}}
}
