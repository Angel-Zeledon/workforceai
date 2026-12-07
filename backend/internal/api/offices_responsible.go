package api

import (
	"context"
	"fmt"
	"net/http"
	"net/url"
	"strings"

	"github.com/go-chi/chi/v5"

	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/needsyou"
	"aiworkforce/backend/internal/offices"
)

// putAgentResponsible changes who answers for an agent: PUT /agents/{id}/responsible {"user_id": "..."}. Only the
// direction and the leader of the agent's office (the service decides); the person must belong to that office.
func (s *server) putAgentResponsible(w http.ResponseWriter, r *http.Request) {
	var in struct {
		UserID string `json:"user_id"`
	}
	if err := s.decode(w, r, &in); err != nil {
		s.fail(w, err)
		return
	}
	v, id := s.viewer(r), chi.URLParam(r, "id")
	user := strings.TrimSpace(in.UserID)
	if user == "" {
		s.fail(w, fmt.Errorf("%w: user_id is required", domain.ErrInvalid))
		return
	}
	if m, err := s.Offices.Model(r.Context(), s.org(r)); err == nil && knownAgent(m, id) && !m.Rights(v, id).See {
		s.fail(w, fmt.Errorf("%w: agent %s", domain.ErrNotFound, id)) // do not reveal an agent the viewer cannot see
		return
	}
	if _, err := s.Offices.SetResponsible(r.Context(), s.org(r), v, id, user); err != nil {
		s.fail(w, err)
		return
	}
	m, err := s.Offices.Model(r.Context(), s.org(r))
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, 200, s.accessOf(m, v, id))
}

// nyUnowned: "Te necesitan" for the direction and the leaders: the agents of their offices nobody answers for.
func (s *server) nyUnowned(r *http.Request, v nyViewer) needsyou.Source {
	if s.Offices == nil {
		return needsyou.Source{}
	}
	return needsyou.Source{Kind: needsyou.KindUnowned, Collect: func(ctx context.Context, full bool) ([]needsyou.Item, error) {
		m, err := s.Offices.Model(ctx, s.org(r))
		if err != nil {
			return nil, err
		}
		var out []needsyou.Item
		for _, u := range m.Unowned(s.viewer(r)) {
			it := needsyou.Item{ID: u.AgentID, Title: u.Name, AgentID: u.AgentID, OfficeID: u.OfficeID,
				Target: "/agents/" + url.PathEscape(u.AgentID)}
			if o, ok := m.Office(u.OfficeID); ok {
				it.OfficeName = o.Name
			}
			if u.Deputy { // P8: the leader answers meanwhile; the direction confirms or picks another person
				it.Action = "deputy"
				if p, ok := m.Person(u.Now); ok {
					it.Detail = p.Name
				}
			}
			out = append(out, it)
		}
		return out, nil
	}}
}

// listUnownedAgents answers the agents without a responsible that the viewer manages (the direction: all of them; a
// leader: those of their offices): GET /agents/unowned.
func (s *server) listUnownedAgents(w http.ResponseWriter, r *http.Request) {
	v := s.viewer(r)
	m, err := s.Offices.Model(r.Context(), s.org(r))
	if err != nil {
		s.fail(w, err)
		return
	}
	type row struct {
		offices.UnownedAgent
		OfficeName   string `json:"office_name"`
		PreviousName string `json:"previous_name"`
		NowName      string `json:"now_name"` // the deputy who answers meanwhile (P8)
	}
	out := []row{}
	for _, u := range m.Unowned(v) {
		x := row{UnownedAgent: u}
		if o, ok := m.Office(u.OfficeID); ok {
			x.OfficeName = o.Name
		}
		if p, ok := m.Person(u.Previous); ok {
			x.PreviousName = p.Name
		}
		if p, ok := m.Person(u.Now); ok {
			x.NowName = p.Name
		}
		out = append(out, x)
	}
	writeJSON(w, 200, map[string]any{"agents": out})
}
