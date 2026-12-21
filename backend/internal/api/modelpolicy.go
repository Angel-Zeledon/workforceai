package api

import (
	"net/http"

	"github.com/go-chi/chi/v5"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/auth"
)

// mountModelPolicy registers the organization model policy endpoints (A3) and the model routing (tiers, adaptive routing,
// fallback order and a tier ceiling per department).
//
// The policy says where the organization's data may be sent: owners and admins (org:manage) read it. The routing is
// written only by the platform administration (TI): GET is open to who reads the policy, PUT/DELETE need the platform
// function, which the server checks on every call (the screen only shows it).
//
//	GET    /settings/model-routing                    organization values, installation values, what applies, ceilings
//	PUT    /settings/model-routing                    {tiers, adaptive, adaptive_small, order}
//	PUT    /settings/model-routing/departments/{id}   {max_tier: small|standard|large|""}  ("" clears it)
//	DELETE /settings/model-routing/departments/{id}   clears it (the department inherits again)
//
//	PUT    /settings/model-routing/departments/{id}/access  {mode: all|local|list, models: ["provider/model", "provider/*"]}
//
// No-op when Deps.ModelPolicy is nil.
func (s *server) mountModelPolicy(r chi.Router) {
	if s.ModelPolicy == nil {
		return
	}
	manage := s.can(auth.PermOrgManage)
	platform := s.requireFunction(auth.FuncPlatform)
	r.With(manage).Get("/settings/model-policy", s.getModelPolicy)
	r.With(manage).Put("/settings/model-policy", s.putModelPolicy)
	r.With(manage).Get("/settings/model-routing", s.getModelRouting)
	r.With(manage, platform).Put("/settings/model-routing", s.putModelRouting)
	r.With(manage, platform).Put("/settings/model-routing/departments/{id}", s.putModelRoutingDept)
	r.With(manage, platform).Delete("/settings/model-routing/departments/{id}", s.deleteModelRoutingDept)
	r.With(manage, platform).Put("/settings/model-routing/departments/{id}/access", s.putModelRoutingAccess)
}

// canEditRouting: the person holds the platform administration function (without accounts, the demo acts as its owner).
func (s *server) canEditRouting(r *http.Request) bool {
	if !s.AuthEnabled {
		return true
	}
	p, ok := auth.PrincipalFrom(r.Context())
	return ok && p.HasFunction(auth.FuncPlatform)
}

func (s *server) getModelPolicy(w http.ResponseWriter, r *http.Request) {
	v, err := s.ModelPolicy.Get(r.Context())
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, v)
}

func (s *server) putModelPolicy(w http.ResponseWriter, r *http.Request) {
	var in application.ModelPolicy
	if err := s.decode(w, r, &in); err != nil {
		s.fail(w, err)
		return
	}
	// the model per tier, the gateway switches and the order of the providers are the platform administration's
	if (in.ModelTiers != nil || in.Gateway != nil) && !s.canEditRouting(r) {
		codeErr(w, http.StatusForbidden, "forbidden", "Solo quien administra la plataforma (TI) puede cambiar el enrutamiento de modelos.")
		return
	}
	v, err := s.ModelPolicy.Put(r.Context(), in)
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, v)
}

func (s *server) getModelRouting(w http.ResponseWriter, r *http.Request) {
	v, err := s.ModelPolicy.RoutingGet(r.Context(), s.canEditRouting(r))
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, v)
}

func (s *server) putModelRouting(w http.ResponseWriter, r *http.Request) {
	var in application.ModelRouting
	if err := s.decode(w, r, &in); err != nil {
		s.fail(w, err)
		return
	}
	v, err := s.ModelPolicy.RoutingPut(r.Context(), in)
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, v)
}

func (s *server) putModelRoutingDept(w http.ResponseWriter, r *http.Request) {
	var in struct {
		MaxTier string `json:"max_tier"`
	}
	if err := s.decode(w, r, &in); err != nil {
		s.fail(w, err)
		return
	}
	v, err := s.ModelPolicy.SetDeptCap(r.Context(), chi.URLParam(r, "id"), in.MaxTier)
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, v)
}

func (s *server) deleteModelRoutingDept(w http.ResponseWriter, r *http.Request) {
	v, err := s.ModelPolicy.SetDeptCap(r.Context(), chi.URLParam(r, "id"), "")
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, v)
}

// putModelRoutingAccess sets which models the accounts of a department may use.
func (s *server) putModelRoutingAccess(w http.ResponseWriter, r *http.Request) {
	var in application.ModelAccessRule
	if err := s.decode(w, r, &in); err != nil {
		s.fail(w, err)
		return
	}
	v, err := s.ModelPolicy.SetDeptAccess(r.Context(), chi.URLParam(r, "id"), in)
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, v)
}
