package api

import (
	"context"
	"errors"
	"fmt"
	"net/http"
	"net/url"
	"strings"
	"time"

	"github.com/go-chi/chi/v5"

	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/needsyou"
	"aiworkforce/backend/internal/offices"
	"aiworkforce/backend/internal/tenure"
)

// Temporary helpers and copies from the catalog (internal/tenure):
//
//	GET  /agents/{id}/temporary        agents:read    the stay of a temporary helper (404 when it is not one)
//	PUT  /agents/{id}/temporary        {days} or {until: "YYYY-MM-DD"}: make it temporary / move its end / bring it back
//	POST /agents/{id}/temporary/end    let it end now: no new work, it finishes what it has
//
// Who may change a stay: the direction, the leader of the agent's department and the person who answers for the
// agent. Everybody who sees the agent sees its end date (GET /agents/directory, /agents/{id}/access, GET /agents).
// An agent a person may not see answers 404. The end date also arrives in "Te necesitan" for those who may extend it,
// and a helper whose time is over stops taking new work and stops counting toward the plan.

func (s *server) mountAgentTenure(r chi.Router) {
	if s.Tenure == nil {
		return
	}
	read := s.can(auth.PermAgentsRead)
	r.With(read).Get("/agents/{id}/temporary", s.getTemporary)
	r.With(read).Put("/agents/{id}/temporary", s.putTemporary)
	r.With(read).Post("/agents/{id}/temporary/end", s.endTemporary)
}

// tenureOut is the stay as a person sees it. What the helper had in hand is shown only to who may manage it (the
// titles of tasks of another department are not for everybody who sees the agent).
type tenureOut struct {
	EndsOn          string        `json:"ends_on"`
	Status          string        `json:"status"` // active | ending | ended
	DaysLeft        int           `json:"days_left"`
	Extensions      int           `json:"extensions"`
	EndedAt         *time.Time    `json:"ended_at,omitempty"`
	InProgress      []tenure.Work `json:"in_progress,omitempty"`
	InProgressCount int           `json:"in_progress_count"`
	CanManage       bool          `json:"can_manage"`
	NoticeDays      int           `json:"notice_days"`
	MaxDays         int           `json:"max_days"`
}

func toTenureOut(v tenure.View, can bool) *tenureOut {
	o := &tenureOut{EndsOn: v.EndsOn, Status: v.Status, DaysLeft: v.DaysLeft, Extensions: v.Extensions, InProgressCount: len(v.InProgress),
		CanManage: can, NoticeDays: tenure.NoticeDays, MaxDays: tenure.MaxDays}
	if !v.EndedAt.IsZero() {
		t := v.EndedAt
		o.EndedAt = &t
	}
	if can {
		o.InProgress = v.InProgress
	}
	return o
}

// tenureCtx is what one request needs to decorate agents: the stays and the origins of the organization.
type tenureCtx struct {
	stays   map[string]tenure.View
	origins map[string]tenure.Origin
}

func (s *server) tenureFor(ctx context.Context) tenureCtx {
	if s.Tenure == nil {
		return tenureCtx{}
	}
	return tenureCtx{stays: s.Tenure.All(ctx), origins: s.Tenure.Origins(ctx)}
}

// decorate adds the end date and the origin to the access of an agent (what the screens read).
func (s *server) decorateTenure(tc tenureCtx, m *offices.Model, v offices.Viewer, av *accessView, agentID string) {
	if st, ok := tc.stays[agentID]; ok {
		av.Temporary = toTenureOut(st, s.mayManageStay(m, v, agentID))
	}
	if o, ok := tc.origins[agentID]; ok {
		av.CopiedFrom = &copiedFrom{CatalogID: o.CatalogID, Name: o.SourceName, OfficeName: o.SourceOfficeName, At: o.CopiedAt}
	}
}

// copiedFrom is "Copiado del catálogo: {name} de {department}".
type copiedFrom struct {
	CatalogID  string    `json:"catalog_id"`
	Name       string    `json:"name"`
	OfficeName string    `json:"office_name"`
	At         time.Time `json:"at"`
}

// mayManageStay: the direction, the leader of the agent's department and whoever answers for the agent.
func (s *server) mayManageStay(m *offices.Model, v offices.Viewer, agentID string) bool {
	if m == nil {
		return v.Admin
	}
	if m.CanManage(v, m.Agent(agentID).OfficeID) {
		return true
	}
	rs := m.ResponsibleOf(agentID)
	return !rs.Missing && v.UserID != "" && rs.UserID == v.UserID
}

// tenureAgent checks the agent exists and the person sees it (404 otherwise) and returns the model for the rights.
func (s *server) tenureAgent(w http.ResponseWriter, r *http.Request) (*offices.Model, offices.Viewer, string, bool) {
	id := chi.URLParam(r, "id")
	if _, err := s.Store.GetAgent(r.Context(), s.org(r), id); err != nil {
		s.fail(w, fmt.Errorf("%w: agent %s", domain.ErrNotFound, id))
		return nil, offices.Viewer{}, id, false
	}
	v := s.viewer(r)
	if s.Offices == nil {
		return nil, v, id, true
	}
	m, err := s.Offices.Model(r.Context(), s.org(r))
	if err != nil {
		s.fail(w, err)
		return nil, v, id, false
	}
	if !m.Rights(v, id).See {
		s.fail(w, fmt.Errorf("%w: agent %s", domain.ErrNotFound, id)) // do not reveal an agent the viewer cannot see
		return nil, v, id, false
	}
	return m, v, id, true
}

func (s *server) tenureFail(w http.ResponseWriter, err error) {
	code := tenure.CodeOf(err)
	if code == "" {
		s.fail(w, err)
		return
	}
	status := http.StatusBadRequest
	if errors.Is(err, domain.ErrNotFound) {
		status = http.StatusNotFound
	}
	writeJSON(w, status, map[string]string{"code": code, "error": err.Error()})
}

func (s *server) getTemporary(w http.ResponseWriter, r *http.Request) {
	m, v, id, ok := s.tenureAgent(w, r)
	if !ok {
		return
	}
	st, found := s.Tenure.Get(r.Context(), id)
	if !found {
		s.tenureFail(w, &tenure.Error{Kind: domain.ErrNotFound, Code: tenure.CodeNotFound, Msg: "this agent is not a temporary helper"})
		return
	}
	writeJSON(w, http.StatusOK, toTenureOut(st, s.mayManageStay(m, v, id)))
}

func (s *server) putTemporary(w http.ResponseWriter, r *http.Request) {
	var in struct {
		Days  int    `json:"days"`
		Until string `json:"until"`
	}
	if err := s.decode(w, r, &in); err != nil {
		s.fail(w, err)
		return
	}
	m, v, id, ok := s.tenureAgent(w, r)
	if !ok {
		return
	}
	if !s.mayManageStay(m, v, id) {
		codeErr(w, http.StatusForbidden, "forbidden", "only the direction, the leader of the department or the person who answers for the agent can change how long it stays")
		return
	}
	if s.Offices != nil {
		defer s.Offices.Invalidate(s.org(r))
	}
	st, err := s.Tenure.Set(r.Context(), s.actor(r), id, in.Days, in.Until)
	if err != nil {
		s.tenureFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, toTenureOut(st, true))
}

func (s *server) endTemporary(w http.ResponseWriter, r *http.Request) {
	m, v, id, ok := s.tenureAgent(w, r)
	if !ok {
		return
	}
	if !s.mayManageStay(m, v, id) {
		codeErr(w, http.StatusForbidden, "forbidden", "only the direction, the leader of the department or the person who answers for the agent can end it")
		return
	}
	st, err := s.Tenure.Finish(r.Context(), s.actor(r), id)
	if err != nil {
		s.tenureFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, toTenureOut(st, true))
}

// countedAgents is how many agents count toward the plan and the office cap: the helpers whose time is over do not.
func (s *server) countedAgents(ctx context.Context, agents []domain.Agent) int {
	if s.Tenure == nil {
		return len(agents)
	}
	ended := s.Tenure.Ended(ctx)
	n := 0
	for _, a := range agents {
		if !ended[a.ID] {
			n++
		}
	}
	return n
}

// hiredTotal is the number of agents that count toward the plan right now.
func (s *server) hiredTotal(r *http.Request) int {
	agents, err := s.Store.ListAgents(r.Context(), s.org(r))
	if err != nil {
		return 0
	}
	return s.countedAgents(r.Context(), agents)
}

// ---- "Te necesitan": the notice before the end, and the chance to extend after it ----

// endedNoticeDays is how long after its end a helper still waits for someone to extend it or let it be.
const endedNoticeDays = 14

func (s *server) nyHelperEnding(r *http.Request, v nyViewer) needsyou.Source {
	if s.Tenure == nil || s.Offices == nil {
		return needsyou.Source{}
	}
	return needsyou.Source{Kind: needsyou.KindHelperEnding, Collect: func(ctx context.Context, full bool) ([]needsyou.Item, error) {
		m, err := s.Offices.Model(ctx, s.org(r))
		if err != nil {
			return nil, err
		}
		viewer := s.viewer(r)
		lang := s.orgLocaleCode(ctx)
		agents := map[string]domain.Agent{}
		if list, err := s.Store.ListAgents(ctx, s.org(r)); err == nil {
			for _, a := range list {
				agents[a.ID] = a
			}
		}
		var out []needsyou.Item
		for id, st := range s.Tenure.All(ctx) {
			a, ok := agents[id]
			if !ok || st.Status == tenure.StatusActive || !m.Rights(viewer, id).See || !s.mayManageStay(m, viewer, id) {
				continue
			}
			if st.Status == tenure.StatusEnded && st.DaysLeft < -endedNoticeDays {
				continue
			}
			ea := m.Agent(id)
			it := needsyou.Item{ID: id, Title: a.Name, Detail: helperEndingText(lang, st), AgentID: id, AgentName: a.Name, OfficeID: ea.OfficeID,
				Target: "/agents/" + url.PathEscape(id), CreatedAt: st.UpdatedAt,
				Params: map[string]string{"ends_on": st.EndsOn, "status": st.Status}}
			if o, ok := m.Office(ea.OfficeID); ok {
				it.OfficeName = o.Name
			}
			out = append(out, it)
		}
		return out, nil
	}}
}

var monthNames = map[string][12]string{
	"es": {"enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre"},
	"en": {"January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"},
	"pt": {"janeiro", "fevereiro", "março", "abril", "maio", "junho", "julho", "agosto", "setembro", "outubro", "novembro", "dezembro"},
}

// longDate writes a date as "31 de diciembre" / "December 31".
func longDate(lang, iso string) string {
	d, err := time.Parse("2006-01-02", iso)
	if err != nil {
		return iso
	}
	names, ok := monthNames[lang]
	if !ok {
		names = monthNames["es"]
	}
	if lang == "en" {
		return fmt.Sprintf("%s %d", names[d.Month()-1], d.Day())
	}
	// es and pt both write "31 de dezembro"
	return fmt.Sprintf("%d de %s", d.Day(), names[d.Month()-1])
}

func helperEndingText(lang string, st tenure.View) string {
	date := longDate(lang, st.EndsOn)
	switch {
	case st.Status == tenure.StatusEnded && lang == "pt":
		return "Ajudante temporário · terminou em " + date + " e não recebe mais trabalho novo. Prorrogue o prazo se ainda precisar dele."
	case lang == "pt" && st.Status != tenure.StatusEnded:
		return "Ajudante temporário · termina em " + date + ". Prorrogue o prazo ou deixe terminar."
	case st.Status == tenure.StatusEnded && lang == "en":
		return strings.TrimSpace("Temporary helper · ended on " + date + " and takes no new work. Extend it if you still need it.")
	case st.Status == tenure.StatusEnded:
		return "Ayudante temporal · terminó el " + date + " y ya no recibe trabajo nuevo. Amplía el plazo si aún lo necesitas."
	case lang == "en":
		return "Temporary helper · ends on " + date + ". Extend it or let it end."
	}
	return "Ayudante temporal · termina el " + date + ". Amplía el plazo o déjalo terminar."
}
