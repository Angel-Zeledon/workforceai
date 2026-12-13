package api

import (
	"net/http"
	"sort"

	"github.com/go-chi/chi/v5"

	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/connections"
	"aiworkforce/backend/internal/riskallow"
)

// Risk classes of the tools and the permissions of compliance to run a WRITE without a person (riskallow).
//
//	GET    /connections/risk-classes             every capability of every provider with its class (any member who reads connections)
//	GET    /compliance/write-allowances          the allowances and refusals set (compliance, direction and IT read; a leader sees their branch)
//	PUT    /compliance/write-allowances          {dept_id ("" = whole company), capability "provider/capability", allow, reason}: compliance only
//	DELETE /compliance/write-allowances          {dept_id, capability}: compliance only
//
// DESTRUCTIVE actions cannot be allowed: they are refused when saved. The allowance goes down the department tree and
// the strictest reading wins.

func (s *server) mountWriteAllowances(r chi.Router) {
	if s.Corporate == nil || s.Corporate.RiskAllow == nil {
		return
	}
	read := s.can(auth.PermActivityRead)
	r.With(read).Get("/compliance/write-allowances", s.allowanceList)
	r.With(read).Put("/compliance/write-allowances", s.allowancePut)
	r.With(read).Delete("/compliance/write-allowances", s.allowanceDelete)
}

type capClass struct {
	Capability string `json:"capability"` // provider/capability
	Provider   string `json:"provider"`
	Name       string `json:"name"`
	Class      string `json:"class"`
	LabelKey   string `json:"label_key"`
	PerTool    bool   `json:"per_tool,omitempty"`
	// CanAllow: a WRITE capability, the only kind compliance may allow.
	CanAllow bool `json:"can_allow"`
}

func (s *server) riskClasses(w http.ResponseWriter, r *http.Request) {
	ms := s.Conns.Manifests()
	out := []capClass{}
	for id, m := range ms {
		for name, spec := range m.Capabilities {
			c := spec.RiskClass()
			out = append(out, capClass{Capability: riskallow.Key(id, name), Provider: id, Name: name, Class: c, LabelKey: spec.LabelKey,
				PerTool: spec.PerToolClass, CanAllow: c == connections.ClassWrite})
		}
	}
	sort.Slice(out, func(i, j int) bool { return out[i].Capability < out[j].Capability })
	writeJSON(w, http.StatusOK, map[string]any{"capabilities": out})
}

func (s *server) isCompliance(r *http.Request) bool {
	return s.hasFunction(r, auth.FuncCompliance)
}

func (s *server) allowanceList(w http.ResponseWriter, r *http.Request) {
	full := s.isCompliance(r) || s.isBusiness(r) || s.isPlatform(r)
	led := map[string]bool{}
	if !full {
		if led = s.ledDepartments(r); len(led) == 0 {
			codeErr(w, http.StatusForbidden, "forbidden", "Los permisos de escritura los ve cumplimiento, la dirección y los responsables de departamento.")
			return
		}
	}
	all, err := s.Corporate.RiskAllow.List(r.Context(), s.org(r))
	if err != nil {
		s.fail(w, err)
		return
	}
	out := []riskallow.Allowance{}
	for _, a := range all {
		if full || a.DeptID == riskallow.OrgKey || led[a.DeptID] {
			out = append(out, a)
		}
	}
	writeJSON(w, http.StatusOK, map[string]any{"allowances": out, "can_edit": s.isCompliance(r)})
}

func (s *server) allowancePut(w http.ResponseWriter, r *http.Request) {
	if !s.isCompliance(r) {
		codeErr(w, http.StatusForbidden, "forbidden", "Solo la función de cumplimiento da permisos de escritura sin aprobación.")
		return
	}
	var a riskallow.Allowance
	if err := s.decode(w, r, &a); err != nil {
		s.fail(w, err)
		return
	}
	if err := s.Corporate.RiskAllow.Set(r.Context(), s.org(r), a, s.Conns.Manifests(), s.actor(r)); err != nil {
		s.fail(w, err)
		return
	}
	s.allowanceList(w, r)
}

func (s *server) allowanceDelete(w http.ResponseWriter, r *http.Request) {
	if !s.isCompliance(r) {
		codeErr(w, http.StatusForbidden, "forbidden", "Solo la función de cumplimiento quita permisos de escritura.")
		return
	}
	var body struct {
		DeptID     string `json:"dept_id"`
		Capability string `json:"capability"`
	}
	if err := s.decode(w, r, &body); err != nil {
		s.fail(w, err)
		return
	}
	if err := s.Corporate.RiskAllow.Clear(r.Context(), s.org(r), body.DeptID, body.Capability, s.actor(r)); err != nil {
		s.fail(w, err)
		return
	}
	s.allowanceList(w, r)
}
