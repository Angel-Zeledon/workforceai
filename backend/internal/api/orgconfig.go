package api

import (
	"net/http"
	"slices"

	"github.com/go-chi/chi/v5"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/catalog"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/integrations"
)

// mountOrgConfig registers the (additive, v1) endpoints of workflow templates,
// onboarding, organization settings, regional tone, schedules and tax-template
// examples. It is a no-op when Deps.OrgConfig is nil, so existing deployments
// and tests are unaffected. See docs/architecture/08-api.md section 11.
func (s *server) mountOrgConfig(r chi.Router) {
	if s.OrgConfig == nil {
		return
	}
	read := s.can(auth.PermAgentsRead)
	r.With(read).Get("/workflow-templates", s.listWorkflowTemplates)
	r.With(read).Get("/workflow-templates/{key}", s.getWorkflowTemplate)
	r.With(s.can(auth.PermRequestsCreate)).Post("/workflow-templates/{key}/instantiate", s.instantiateTemplate)

	r.With(read).Get("/onboarding/packs", s.listPacks)
	r.With(read).Get("/onboarding", s.onboardingStatus)
	r.With(s.can(auth.PermOrgManage)).Post("/onboarding", s.completeOnboarding)

	r.With(read).Get("/org/settings", s.getOrgSettings)
	r.With(s.can(auth.PermOrgManage)).Put("/org/settings", s.putOrgSettings)
	r.With(s.can(auth.PermAgentsRead)).Put("/agents/{id}/tone", s.putAgentTone)

	r.With(read).Get("/schedules", s.listSchedules)
	r.With(s.can(auth.PermOrgManage)).Post("/schedules", s.createSchedule)
	r.With(s.can(auth.PermOrgManage), s.workSchedule).Put("/schedules/{id}", s.updateSchedule)
	r.With(s.can(auth.PermOrgManage), s.workSchedule).Delete("/schedules/{id}", s.deleteSchedule)

	r.With(read).Get("/tax-templates", s.listTaxTemplates)
}

func (s *server) locale(r *http.Request) string {
	if q := r.URL.Query().Get("locale"); q != "" {
		return s.OrgConfig.Locale(r.Context(), q)
	}
	// no language asked and none set in the organization's settings: the one the organization signed up with (a trial
	// account asked for Portuguese keeps its department texts in Portuguese, not in Spanish)
	if st, err := s.OrgConfig.Store.GetOrgSettings(r.Context(), s.org(r)); err != nil || st.Locale == "" {
		if l := s.teamLocale(r.Context(), s.org(r)); l != "" {
			return l
		}
	}
	return s.OrgConfig.Locale(r.Context(), "")
}

// workflowView is a workflow template plus the roles of its steps this office has no agent for (E1: a new organization
// only has the agents of its people's work). Those steps go to the assistant; the gallery suggests hiring the role.
type workflowView struct {
	catalog.WorkflowView
	MissingRoles []string `json:"missing_roles"`
}

func (s *server) withMissingRoles(r *http.Request, vs []catalog.WorkflowView) ([]workflowView, error) {
	agents, err := s.Store.ListAgents(r.Context(), s.org(r))
	if err != nil {
		return nil, err
	}
	ix := application.RoleAgents(agents)
	out := make([]workflowView, 0, len(vs))
	for _, v := range vs {
		roles := make([]string, 0, len(v.Steps))
		for _, st := range v.Steps {
			roles = append(roles, st.AgentID)
		}
		out = append(out, workflowView{WorkflowView: v, MissingRoles: ix.Missing(roles)})
	}
	return out, nil
}

func (s *server) listWorkflowTemplates(w http.ResponseWriter, r *http.Request) {
	out, err := s.withMissingRoles(r, s.OrgConfig.Catalog().Workflows(s.locale(r)))
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, 200, out)
}

func (s *server) getWorkflowTemplate(w http.ResponseWriter, r *http.Request) {
	v, ok := s.OrgConfig.Catalog().Workflow(chi.URLParam(r, "key"), s.locale(r))
	if !ok {
		s.fail(w, domain.ErrNotFound)
		return
	}
	out, err := s.withMissingRoles(r, []catalog.WorkflowView{v})
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, 200, out[0])
}

func (s *server) instantiateTemplate(w http.ResponseWriter, r *http.Request) {
	var body struct {
		Params map[string]string `json:"params"`
		Locale string            `json:"locale"`
	}
	if err := s.decode(w, r, &body); err != nil {
		s.fail(w, err)
		return
	}
	id, reassigned, err := s.OrgConfig.InstantiateTemplateNotice(r.Context(), chi.URLParam(r, "key"), body.Params, body.Locale)
	if err != nil {
		s.fail(w, err)
		return
	}
	if reassigned == nil {
		reassigned = []application.Reassigned{}
	}
	// reassigned: the steps that went to the assistant for lack of a specialist; the screen says who does them and why
	writeJSON(w, http.StatusAccepted, map[string]any{"request_id": id, "reassigned": reassigned})
}

func (s *server) listPacks(w http.ResponseWriter, r *http.Request) {
	writeJSON(w, 200, s.OrgConfig.Catalog().Packs(s.locale(r)))
}

type settingsResponse struct {
	application.OrgSettings
	Tones   []string `json:"available_tones"`
	Locales []string `json:"available_locales"`
	// VendorIntegrations is the deployment's v1 switch (VENDOR_INTEGRATIONS): the UI hides vendor connector cards
	// and the Slack channel card when it is off.
	VendorIntegrations integrations.State `json:"vendor_integrations"`
}

func (s *server) settingsJSON(r *http.Request) (settingsResponse, error) {
	st, err := s.OrgConfig.Settings(r.Context())
	return settingsResponse{OrgSettings: st, Tones: catalog.Tones, Locales: append(append([]string{}, catalog.Locales...), "pt"), VendorIntegrations: s.vendorState()}, err
}

func (s *server) onboardingStatus(w http.ResponseWriter, r *http.Request) {
	v, err := s.settingsJSON(r)
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, 200, v)
}

func (s *server) getOrgSettings(w http.ResponseWriter, r *http.Request) { s.onboardingStatus(w, r) }

func (s *server) completeOnboarding(w http.ResponseWriter, r *http.Request) {
	var body application.OnboardInput
	if err := s.decode(w, r, &body); err != nil {
		s.fail(w, err)
		return
	}
	res, err := s.OrgConfig.Onboard(r.Context(), body)
	if err != nil {
		s.fail(w, err)
		return
	}
	if res.Settings.AgentTones == nil {
		res.Settings.AgentTones = map[string]string{}
	}
	writeJSON(w, 200, res)
}

func (s *server) putOrgSettings(w http.ResponseWriter, r *http.Request) {
	var body application.SettingsUpdate
	if err := s.decode(w, r, &body); err != nil {
		s.fail(w, err)
		return
	}
	if _, err := s.OrgConfig.UpdateSettings(r.Context(), body); err != nil {
		s.fail(w, err)
		return
	}
	s.onboardingStatus(w, r)
}

func (s *server) putAgentTone(w http.ResponseWriter, r *http.Request) {
	var body struct {
		Tone string `json:"tone"`
	}
	if err := s.decode(w, r, &body); err != nil {
		s.fail(w, err)
		return
	}
	if _, ok := s.agentRights(w, r, chi.URLParam(r, "id"), setTone); !ok {
		return
	}
	if err := s.OrgConfig.SetAgentTone(r.Context(), chi.URLParam(r, "id"), body.Tone); err != nil {
		s.fail(w, err)
		return
	}
	s.onboardingStatus(w, r)
}

func (s *server) listSchedules(w http.ResponseWriter, r *http.Request) {
	v, err := s.OrgConfig.ListSchedules(r.Context())
	if err != nil {
		s.fail(w, err)
		return
	}
	ws := s.work(r)
	if err := ws.load(); err != nil {
		s.fail(w, err)
		return
	}
	v = slices.DeleteFunc(v, func(sc application.Schedule) bool { return sc.OfficeID != "" && !ws.office(sc.OfficeID) }) // D3: a private office's routines are its members'
	writeJSON(w, 200, list(v))
}

// workSchedule guards the routes about the routine {id}: one of a private office the person is not in answers like a
// missing one (a missing one is left to the handler), as GET /schedules leaves it out.
func (s *server) workSchedule(next http.Handler) http.Handler {
	return s.guardWork("schedule", "id", func(r *http.Request, ws *workScope, id string) (bool, error) {
		v, err := s.OrgConfig.ListSchedules(r.Context())
		if err != nil {
			return false, err
		}
		for _, sc := range v {
			if sc.ID == id {
				return sc.OfficeID == "" || ws.office(sc.OfficeID), nil
			}
		}
		return true, nil
	})(next)
}

func (s *server) createSchedule(w http.ResponseWriter, r *http.Request) {
	var body application.ScheduleInput
	if err := s.decode(w, r, &body); err != nil {
		s.fail(w, err)
		return
	}
	v, err := s.OrgConfig.CreateSchedule(r.Context(), body)
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, http.StatusCreated, v)
}

func (s *server) updateSchedule(w http.ResponseWriter, r *http.Request) {
	var body application.ScheduleInput
	if err := s.decode(w, r, &body); err != nil {
		s.fail(w, err)
		return
	}
	v, err := s.OrgConfig.UpdateSchedule(r.Context(), chi.URLParam(r, "id"), body)
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, 200, v)
}

func (s *server) deleteSchedule(w http.ResponseWriter, r *http.Request) {
	if err := s.OrgConfig.DeleteSchedule(r.Context(), chi.URLParam(r, "id")); err != nil {
		s.fail(w, err)
		return
	}
	w.WriteHeader(http.StatusNoContent)
}

func (s *server) listTaxTemplates(w http.ResponseWriter, r *http.Request) {
	writeJSON(w, 200, s.OrgConfig.Catalog().TaxTemplates(r.URL.Query().Get("country"), s.locale(r)))
}
