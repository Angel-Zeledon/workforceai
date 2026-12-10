package api

import (
	"encoding/json"
	"errors"
	"net/http"

	"github.com/go-chi/chi/v5"

	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/dataguard"
	"aiworkforce/backend/internal/holding"
	ot "aiworkforce/backend/internal/officetemplates"
)

// Holding (internal/holding): several companies under one direction.
//
//	POST   /holding                              {name}      make a holding; the creator is its first director (an owner of the company)
//	GET    /holding/mine                                      the holdings the person directs, and the one the company belongs to
//	GET    /holding/switcher                                  the companies of each holding the person belongs to (the switcher)
//	GET    /holding/{id}/figures                              consolidated cost, usage, agents and compliance (counters only)
//	POST   /holding/{id}/codes                                a single-use code for a company's owner to join
//	POST   /holding/join                 {code}               the OWNER of the company joins the holding of the code
//	POST   /holding/leave                                     the OWNER of the company leaves its holding
//	DELETE /holding/{id}/companies/{org}                      the direction takes a company out
//	GET    /holding/{id}/directors  POST {email}  DELETE /holding/{id}/directors/{user}
//	GET    /holding/{id}/policy     PUT {zero_retention_required, data_regions}   the floor every company must at least apply
//	GET    /holding/{id}/templates  POST {name, template}   DELETE /holding/{id}/templates/{tid}   what the direction shares downward
//	GET    /holding/offers                                    templates the holding offers to MY company (names only)
//	POST   /holding/offers/{tid}/receive                      copy one into MY company's library (the company installs it itself)
//
// A holding direction sees counters, never content: no route here reaches a company's files, memory or conversations, and a
// director is not given any role in a company (they belong to a company only through that company's own membership, and move
// between their companies with the usual switch-org). A template shared downward is a COPY the company receives and installs
// itself; the holding never writes into a company.
func (s *server) mountHolding(r chi.Router) {
	if s.Holding == nil {
		return
	}
	owner := s.requireRole(auth.RoleOwner)
	r.With(owner).Post("/holding", s.holdingCreate)
	r.Get("/holding/mine", s.holdingMine)
	r.Get("/holding/switcher", s.holdingSwitcher)
	r.With(owner).Post("/holding/join", s.holdingJoin)
	r.With(owner).Post("/holding/leave", s.holdingLeave)
	r.With(s.can(auth.PermAgentsRead)).Get("/holding/offers", s.holdingOffers)
	r.With(s.can(auth.PermAgentsWrite), s.requireFunction(auth.FuncBusiness)).Post("/holding/offers/{tid}/receive", s.holdingReceive)
	r.Get("/holding/{id}/figures", s.holdingFigures)
	r.Post("/holding/{id}/codes", s.holdingCode)
	r.Delete("/holding/{id}/companies/{org}", s.holdingExpel)
	r.Get("/holding/{id}/directors", s.holdingDirectors)
	r.Post("/holding/{id}/directors", s.holdingAddDirector)
	r.Delete("/holding/{id}/directors/{user}", s.holdingRemoveDirector)
	r.Get("/holding/{id}/policy", s.holdingGetPolicy)
	r.Put("/holding/{id}/policy", s.holdingPutPolicy)
	r.Get("/holding/{id}/templates", s.holdingTemplates)
	r.Post("/holding/{id}/templates", s.holdingShare)
	r.Delete("/holding/{id}/templates/{tid}", s.holdingRetire)
}

// me is the signed-in person ("" is refused by the service: with auth off nobody directs a holding).
func (s *server) me(r *http.Request) string {
	if p, ok := auth.PrincipalFrom(r.Context()); ok {
		return p.UserID
	}
	return ""
}

func (s *server) holdingFail(w http.ResponseWriter, err error) {
	switch {
	case errors.Is(err, holding.ErrBadCode):
		codeErr(w, http.StatusNotFound, "holding_code_invalid", "Ese código no sirve: ya se usó, venció o no existe. Pide uno nuevo a la dirección del grupo.")
	case errors.Is(err, holding.ErrAlreadyInHolding):
		codeErr(w, http.StatusConflict, "holding_already_member", "Esta empresa ya pertenece a un grupo. Sal de él antes de unirte a otro.")
	case errors.Is(err, holding.ErrNotDirector):
		codeErr(w, http.StatusForbidden, "holding_not_director", "Solo la dirección del grupo puede hacer esto.")
	default:
		s.fail(w, err)
	}
}

// guardChanged drops the cached data-guard rules: a holding's floor reaches its companies at once.
func (s *server) guardChanged() {
	if s.DataGuard != nil {
		s.DataGuard.Refresh()
	}
}

func (s *server) auditHolding(r *http.Request, action, id string, details map[string]any) {
	s.auditGuard(r, action, "holding", id, details)
}

func (s *server) holdingCreate(w http.ResponseWriter, r *http.Request) {
	var in struct {
		Name string `json:"name"`
	}
	if err := s.decode(w, r, &in); err != nil {
		s.fail(w, err)
		return
	}
	h, err := s.Holding.Create(r.Context(), s.me(r), in.Name)
	if err != nil {
		s.holdingFail(w, err)
		return
	}
	s.auditHolding(r, "holding.created", h.ID, map[string]any{"name": h.Name})
	writeJSON(w, http.StatusCreated, h)
}

func (s *server) holdingMine(w http.ResponseWriter, r *http.Request) {
	ctx := r.Context()
	dir, err := s.Holding.Mine(ctx, s.me(r))
	if err != nil {
		s.fail(w, err)
		return
	}
	out := map[string]any{"directing": list(dir), "company": nil}
	if h, ok, err := s.Holding.HoldingOf(ctx, s.org(r)); err != nil {
		s.fail(w, err)
		return
	} else if ok {
		out["company"] = h
	}
	writeJSON(w, http.StatusOK, out)
}

func (s *server) holdingSwitcher(w http.ResponseWriter, r *http.Request) {
	if s.Auth == nil {
		writeJSON(w, http.StatusOK, map[string]any{"groups": []any{}})
		return
	}
	orgs, err := s.Auth.Orgs(r.Context(), s.me(r))
	if err != nil {
		s.fail(w, err)
		return
	}
	ms := make([]holding.Member, 0, len(orgs))
	names := map[string]string{}
	for _, o := range orgs {
		ms = append(ms, holding.Member{OrgID: o.OrgID, Role: string(o.Role)})
		names[o.OrgID] = o.Name
	}
	groups, err := s.Holding.Switcher(r.Context(), s.me(r), s.org(r), ms)
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"groups": list(groups), "names": names})
}

func (s *server) holdingFigures(w http.ResponseWriter, r *http.Request) {
	f, err := s.Holding.Consolidated(r.Context(), s.me(r), chi.URLParam(r, "id"))
	if err != nil {
		s.holdingFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, f)
}

func (s *server) holdingCode(w http.ResponseWriter, r *http.Request) {
	id := chi.URLParam(r, "id")
	code, exp, err := s.Holding.InviteCode(r.Context(), s.me(r), id)
	if err != nil {
		s.holdingFail(w, err)
		return
	}
	s.auditHolding(r, "holding.code_created", id, map[string]any{"expires": exp})
	writeJSON(w, http.StatusCreated, map[string]any{"code": code, "expires_at": exp})
}

func (s *server) holdingJoin(w http.ResponseWriter, r *http.Request) {
	var in struct {
		Code string `json:"code"`
	}
	if err := s.decode(w, r, &in); err != nil {
		s.fail(w, err)
		return
	}
	// a wrong code answers the same whatever the reason; the flood guard is the router's, per address
	h, err := s.Holding.Join(r.Context(), s.org(r), s.me(r), in.Code)
	if err != nil {
		s.holdingFail(w, err)
		return
	}
	s.guardChanged()
	s.auditHolding(r, "holding.joined", h.ID, map[string]any{"holding": h.Name}) // in the company's own audit log
	writeJSON(w, http.StatusOK, h)
}

func (s *server) holdingLeave(w http.ResponseWriter, r *http.Request) {
	id, err := s.Holding.Leave(r.Context(), s.org(r))
	if err != nil {
		s.holdingFail(w, err)
		return
	}
	s.guardChanged()
	s.auditHolding(r, "holding.left", id, nil)
	writeJSON(w, http.StatusOK, map[string]any{"left": true})
}

func (s *server) holdingExpel(w http.ResponseWriter, r *http.Request) {
	id, org := chi.URLParam(r, "id"), chi.URLParam(r, "org")
	if err := s.Holding.Expel(r.Context(), s.me(r), id, org); err != nil {
		s.holdingFail(w, err)
		return
	}
	s.guardChanged()
	s.auditHolding(r, "holding.company_removed", id, map[string]any{"company": org})
	writeJSON(w, http.StatusOK, map[string]any{"removed": true})
}

func (s *server) holdingDirectors(w http.ResponseWriter, r *http.Request) {
	ds, err := s.Holding.Directors(r.Context(), s.me(r), chi.URLParam(r, "id"))
	if err != nil {
		s.holdingFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"directors": list(ds)})
}

func (s *server) holdingAddDirector(w http.ResponseWriter, r *http.Request) {
	var in struct {
		Email string `json:"email"`
	}
	if err := s.decode(w, r, &in); err != nil {
		s.fail(w, err)
		return
	}
	id := chi.URLParam(r, "id")
	u, err := s.Holding.AddDirector(r.Context(), s.me(r), id, in.Email)
	if err != nil {
		s.holdingFail(w, err)
		return
	}
	s.auditHolding(r, "holding.director_added", id, map[string]any{"user": u})
	writeJSON(w, http.StatusOK, map[string]any{"added": true})
}

func (s *server) holdingRemoveDirector(w http.ResponseWriter, r *http.Request) {
	id, u := chi.URLParam(r, "id"), chi.URLParam(r, "user")
	if err := s.Holding.RemoveDirector(r.Context(), s.me(r), id, u); err != nil {
		s.holdingFail(w, err)
		return
	}
	s.auditHolding(r, "holding.director_removed", id, map[string]any{"user": u})
	writeJSON(w, http.StatusOK, map[string]any{"removed": true})
}

func (s *server) holdingGetPolicy(w http.ResponseWriter, r *http.Request) {
	p, err := s.Holding.Policy(r.Context(), s.me(r), chi.URLParam(r, "id"))
	if err != nil {
		s.holdingFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, p)
}

func (s *server) holdingPutPolicy(w http.ResponseWriter, r *http.Request) {
	var in struct {
		ZeroRetention bool     `json:"zero_retention_required"`
		DataRegions   []string `json:"data_regions"`
	}
	if err := s.decode(w, r, &in); err != nil {
		s.fail(w, err)
		return
	}
	for _, x := range in.DataRegions {
		if !validRegion(x) {
			s.fail(w, errInvalid("unknown region "+x))
			return
		}
	}
	id := chi.URLParam(r, "id")
	old, now, err := s.Holding.SetPolicy(r.Context(), s.me(r), id, in.ZeroRetention, in.DataRegions)
	if err != nil {
		s.holdingFail(w, err)
		return
	}
	s.guardChanged()
	s.auditHolding(r, "holding.policy_changed", id, map[string]any{"old": old, "new": now})
	writeJSON(w, http.StatusOK, now)
}

func (s *server) holdingTemplates(w http.ResponseWriter, r *http.Request) {
	ts, err := s.Holding.TemplatesOf(r.Context(), s.me(r), chi.URLParam(r, "id"))
	if err != nil {
		s.holdingFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"templates": list(ts)})
}

func (s *server) holdingShare(w http.ResponseWriter, r *http.Request) {
	var in struct {
		Name     string          `json:"name"`
		Template json.RawMessage `json:"template"`
	}
	if err := s.decode(w, r, &in); err != nil {
		s.fail(w, err)
		return
	}
	// the template is validated like any imported file before it is offered to anybody
	if _, err := ot.Parse(in.Template, s.teamCatalog()); err != nil {
		writeJSON(w, http.StatusBadRequest, map[string]string{"code": "template_invalid", "error": err.Error()})
		return
	}
	id := chi.URLParam(r, "id")
	t, err := s.Holding.ShareTemplate(r.Context(), s.me(r), id, in.Name, in.Template)
	if err != nil {
		s.holdingFail(w, err)
		return
	}
	s.auditHolding(r, "holding.template_shared", id, map[string]any{"template": t.ID, "name": t.Name})
	t.Body = nil
	writeJSON(w, http.StatusCreated, t)
}

func (s *server) holdingRetire(w http.ResponseWriter, r *http.Request) {
	id, tid := chi.URLParam(r, "id"), chi.URLParam(r, "tid")
	if err := s.Holding.RetireTemplate(r.Context(), s.me(r), id, tid); err != nil {
		s.holdingFail(w, err)
		return
	}
	s.auditHolding(r, "holding.template_retired", id, map[string]any{"template": tid})
	writeJSON(w, http.StatusOK, map[string]any{"retired": true})
}

func (s *server) holdingOffers(w http.ResponseWriter, r *http.Request) {
	ts, err := s.Holding.TemplatesFor(r.Context(), s.org(r))
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"templates": list(ts)})
}

func (s *server) holdingReceive(w http.ResponseWriter, r *http.Request) {
	if s.OfficeTemplates == nil {
		s.fail(w, notFound("template library", ""))
		return
	}
	t, err := s.Holding.TemplateForCompany(r.Context(), s.org(r), chi.URLParam(r, "tid"))
	if err != nil {
		s.fail(w, err)
		return
	}
	parsed, err := ot.Parse(t.Body, s.teamCatalog()) // validated again on the way in: what the holding stored is not trusted
	if err != nil {
		writeJSON(w, http.StatusBadRequest, map[string]string{"code": "template_invalid", "error": err.Error()})
		return
	}
	st, created, err := s.OfficeTemplates.Save(r.Context(), s.org(r), s.actor(r), parsed)
	if err != nil {
		s.fail(w, err)
		return
	}
	s.auditHolding(r, "holding.template_received", t.HoldingID, map[string]any{"template": t.ID, "saved_as": st.ID, "created": created})
	writeJSON(w, http.StatusOK, map[string]any{"id": st.ID, "created": created})
}

func validRegion(r string) bool { return dataguard.ValidRegion(r) }
