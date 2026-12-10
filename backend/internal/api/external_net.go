package api

import (
	"net/http"
	"strings"
	"time"

	"github.com/go-chi/chi/v5"

	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/extagents"
)

// Network policy and cost view of the external agents.
//
//	GET /external-agents/network-policy   whether the organization lets external agents reach its private network, and which ranges
//	PUT /external-agents/network-policy   {enabled, allow, ports} the platform administration only
//	GET /external-agents/costs            what the external agents cost each department this month (?period=YYYY-MM)
//
// The policy is off by default. Loopback, link-local and cloud metadata addresses are refused whatever is typed.

func (s *server) mountExternalNet(r chi.Router) {
	read := s.can(auth.PermAgentsRead)
	r.With(read).Get("/external-agents/network-policy", s.getExtNetPolicy)
	r.With(read, s.requireFunction(auth.FuncPlatform)).Put("/external-agents/network-policy", s.putExtNetPolicy)
	r.With(read).Get("/external-agents/costs", s.extCosts)
}

func (s *server) canChangeExtNet(r *http.Request) bool {
	if !s.AuthEnabled {
		return true
	}
	p, ok := auth.PrincipalFrom(r.Context())
	return ok && p.HasFunction(auth.FuncPlatform)
}

func (s *server) getExtNetPolicy(w http.ResponseWriter, r *http.Request) {
	if !s.canChangeExtNet(r) && !s.extFinance(r) {
		codeErr(w, http.StatusForbidden, "forbidden", "only the platform administration and the direction can see this")
		return
	}
	p, err := s.ExtAgents.NetPolicy(r.Context(), s.org(r))
	if err != nil {
		s.extAgentFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"policy": p, "can_change": s.canChangeExtNet(r)})
}

type extNetBody struct {
	Enabled bool     `json:"enabled"`
	Allow   []string `json:"allow"`
	Ports   []int    `json:"ports"`
}

func (s *server) putExtNetPolicy(w http.ResponseWriter, r *http.Request) {
	var in extNetBody
	if err := s.decode(w, r, &in); err != nil {
		s.fail(w, err)
		return
	}
	if !s.canChangeExtNet(r) {
		codeErr(w, http.StatusForbidden, "forbidden", "only the platform administration can change this")
		return
	}
	p, err := s.ExtAgents.SetNetPolicy(r.Context(), s.org(r), s.actor(r), extagents.NetPolicy{Enabled: in.Enabled, Allow: in.Allow, Ports: in.Ports})
	if err != nil {
		s.extAgentFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"policy": p, "can_change": true})
}

type extDeptCostOut struct {
	extagents.DeptCost
	OfficeName string `json:"office_name"`
}

func (s *server) extCosts(w http.ResponseWriter, r *http.Request) {
	since, until := s.ExtAgents.MonthStart(), time.Time{}
	if p := strings.TrimSpace(r.URL.Query().Get("period")); p != "" {
		t, err := time.Parse("2006-01", p)
		if err != nil {
			codeErr(w, http.StatusBadRequest, "invalid", "the period must be a month like 2026-12")
			return
		}
		since, until = t.UTC(), t.UTC().AddDate(0, 1, 0)
	}
	m, v, err := s.extModel(r)
	if err != nil {
		s.fail(w, err)
		return
	}
	rows, err := s.ExtAgents.CostByDepartment(r.Context(), s.org(r), since, until)
	if err != nil {
		s.extAgentFail(w, err)
		return
	}
	finance := s.extFinance(r)
	out := make([]extDeptCostOut, 0, len(rows))
	var total float64
	for _, d := range rows {
		if !finance && !extManage(m, v, d.OfficeID) { // a leader sees the departments of their branch only
			continue
		}
		name := d.OfficeID
		if m != nil {
			if of, ok := m.Office(d.OfficeID); ok {
				name = of.Name
			}
		}
		out = append(out, extDeptCostOut{DeptCost: d, OfficeName: name})
		total += d.CostUSD
	}
	writeJSON(w, http.StatusOK, map[string]any{"period_start": since, "departments": out, "total_usd": total})
}
