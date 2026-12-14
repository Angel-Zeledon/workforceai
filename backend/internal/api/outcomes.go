package api

import (
	"context"
	"net/http"
	"strconv"
	"time"

	"github.com/go-chi/chi/v5"

	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/deptstart"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/offices"
	"aiworkforce/backend/internal/outcomes"
)

// The outcomes of the work (docs/auditoria-negocio/modelo-de-trabajo.md, error 2), in place of the activity counts and
// the estimated hours saved:
//
//	GET    /direction/outcomes?days=30&office=<id>   owner, admins and the leads of the departments they lead
//	PUT    /direction/outcomes/baselines             the lead of that department (or an admin): the time before the agents
//	DELETE /direction/outcomes/baselines?office=&kind=
//	GET    /settings/usage-detail                    any member (employees see whether their use is seen by name)
//	PUT    /settings/usage-detail                    Cumplimiento: turn the per-person detail on/off and set the smallest group
//	                                                 shown (the legal basis is recorded and the change audited)
//
// The figures are per department, per agent and per kind of work; never per person. A private department the viewer is
// not part of shows its own figures only. Nothing here is a saving: without a baseline there is only the trend.
func (s *server) mountOutcomes(r chi.Router) {
	if s.Outcomes == nil || s.Offices == nil {
		return
	}
	r.Get("/direction/outcomes", s.getOutcomes)
	r.Put("/direction/outcomes/baselines", s.putBaseline)
	r.Delete("/direction/outcomes/baselines", s.deleteBaseline)
	r.Get("/settings/usage-detail", s.getUsageDetail)
	r.With(s.requireFunction(auth.FuncCompliance)).Put("/settings/usage-detail", s.putUsageDetail)
}

// ledOffices is the set of departments (General excluded) the viewer leads.
func ledOffices(m *offices.Model, v offices.Viewer) map[string]bool {
	led := map[string]bool{}
	for _, o := range m.Offices() {
		if o.ID != offices.GeneralID && m.IsLead(v.UserID, o.ID) {
			led[o.ID] = true
		}
	}
	return led
}

func (s *server) getOutcomes(w http.ResponseWriter, r *http.Request) {
	ctx, org := r.Context(), s.org(r)
	v := s.viewer(r)
	m, err := s.Offices.Model(ctx, org)
	if err != nil {
		s.fail(w, err)
		return
	}
	led := ledOffices(m, v)
	if !v.Admin && len(led) == 0 {
		codeErr(w, http.StatusForbidden, "forbidden", "only the owner, the admins and the people responsible for a department see the results")
		return
	}
	days := outcomes.DefaultWindowDays
	if q := r.URL.Query().Get("days"); q != "" {
		n, err := strconv.Atoi(q)
		if err != nil || n < 7 || n > outcomes.MaxWindowDays {
			codeErr(w, http.StatusBadRequest, "invalid", "days must be a number between 7 and 180")
			return
		}
		days = n
	}
	known := map[string]bool{}
	for _, o := range m.Offices() {
		known[o.ID] = true
	}
	only := r.URL.Query().Get("office")
	if only != "" {
		if !known[only] {
			codeErr(w, http.StatusNotFound, "not_found", "that department does not exist")
			return
		}
		if !v.Admin && !led[only] {
			codeErr(w, http.StatusForbidden, "forbidden", "you do not lead that department")
			return
		}
	}
	tasks, err := s.Store.ListTasks(ctx, org, "", "")
	if err != nil {
		s.fail(w, err)
		return
	}
	if reqs, err := s.Store.ListRequests(ctx, org); err == nil {
		tasks = deptstart.WithoutPractice(tasks, deptstart.PracticeRequests(reqs)) // practice never flatters a report
	}
	aps, err := s.Store.ListApprovals(ctx, org, string(domain.ApprovalRejected))
	if err != nil {
		s.fail(w, err)
		return
	}
	rejected := map[string]bool{}
	for _, ap := range aps {
		if ap.Status == domain.ApprovalRejected {
			rejected[ap.TaskID] = true
		}
	}
	bases, err := s.Outcomes.ListBaselines(ctx, org)
	if err != nil {
		s.fail(w, err)
		return
	}
	agentName := map[string]string{}
	for _, a := range m.Agents() {
		agentName[a.ID] = a.Name
	}
	var refs []outcomes.OfficeRef
	ud := s.usageDetail(r)
	for _, o := range m.Offices() {
		if (only != "" && o.ID != only) || (!v.Admin && !led[o.ID]) {
			continue
		}
		name := o.Name
		// a department too small to hide the person behind a figure shows its totals only: no agent, no kind of work
		refs = append(refs, outcomes.OfficeRef{ID: o.ID, Name: name,
			CountsOnly: o.Visibility == offices.Private && !m.IsMember(v.UserID, o.ID) && !m.IsDirectLead(v.UserID, o.ID) || ud.SmallGroup(len(o.Members))})
	}
	locale := "es"
	if s.OrgConfig != nil {
		locale = s.locale(r)
	}
	to := adoptionNow().UTC()
	rep := outcomes.Compute(outcomes.In{
		Tasks: tasks, Rejected: rejected, Baselines: bases, From: to.AddDate(0, 0, -days), To: to, Offices: refs,
		OfficeOf: func(id string) string {
			if known[id] && id != "" {
				return id
			}
			return offices.GeneralID
		},
		AgentName: func(id string) string {
			if n := agentName[id]; n != "" {
				return n
			}
			return id
		},
		KindName: func(k string) string {
			if wf, ok := s.teamCatalog().Workflow(k, locale); ok && wf.Name != "" {
				return wf.Name
			}
			return k
		},
	})
	if rep == nil {
		rep = []outcomes.Dept{}
	}
	writeJSON(w, http.StatusOK, map[string]any{"days": days, "min_cases": outcomes.MinCases, "departments": rep})
}

// baselineAccess decides who may touch the baselines of an office: its lead or an admin. A private department answers
// 404 to anyone outside it, so its existence is not revealed.
func (s *server) baselineAccess(w http.ResponseWriter, r *http.Request, office string) (ok bool) {
	ctx := r.Context()
	m, err := s.Offices.Model(ctx, s.org(r))
	if err != nil {
		s.fail(w, err)
		return false
	}
	v := s.viewer(r)
	o, found := m.Office(office)
	if !found || (o.Visibility == offices.Private && !m.IsMember(v.UserID, office) && !m.IsLead(v.UserID, office)) {
		codeErr(w, http.StatusNotFound, "not_found", "that department does not exist")
		return false
	}
	if !v.Admin && !(office != offices.GeneralID && m.IsLead(v.UserID, office)) {
		codeErr(w, http.StatusForbidden, "forbidden", "only the people responsible for the department enter its baseline")
		return false
	}
	return true
}

type baselineIn struct {
	Office        string   `json:"office"`
	Kind          string   `json:"kind"`
	BaselineHours float64  `json:"baseline_hours"`
	TargetHours   *float64 `json:"target_hours"`
	Note          string   `json:"note"`
}

func (s *server) putBaseline(w http.ResponseWriter, r *http.Request) {
	var in baselineIn
	if err := s.decode(w, r, &in); err != nil {
		s.fail(w, err)
		return
	}
	if !s.baselineAccess(w, r, in.Office) {
		return
	}
	b := outcomes.Baseline{Office: in.Office, Kind: in.Kind, BaselineHours: in.BaselineHours, TargetHours: in.TargetHours, Note: in.Note,
		UpdatedBy: s.actor(r), UpdatedAt: time.Now().UTC()}
	if err := b.Validate(); err != nil {
		s.fail(w, err)
		return
	}
	ctx, org := r.Context(), s.org(r)
	if b.Kind != outcomes.AllKind && !s.teamCatalog().HasWorkflow(b.Kind) {
		tasks, err := s.Store.ListTasks(ctx, org, "", "")
		if err != nil {
			s.fail(w, err)
			return
		}
		seen := false
		for _, t := range tasks {
			if outcomes.KindOf(t) == b.Kind {
				seen = true
				break
			}
		}
		if !seen {
			codeErr(w, http.StatusBadRequest, "invalid", "that kind of work does not exist")
			return
		}
	}
	if err := s.Outcomes.PutBaseline(ctx, org, b); err != nil {
		s.fail(w, err)
		return
	}
	s.auditOutcome(ctx, domain.AuditLog{Actor: b.UpdatedBy, Action: "outcomes.baseline_set", Entity: "office", EntityID: b.Office,
		Details: map[string]any{"kind": b.Kind, "baseline_hours": b.BaselineHours, "target_hours": b.TargetHours, "note": b.Note}})
	writeJSON(w, http.StatusOK, b)
}

func (s *server) deleteBaseline(w http.ResponseWriter, r *http.Request) {
	office, kind := r.URL.Query().Get("office"), r.URL.Query().Get("kind")
	if !s.baselineAccess(w, r, office) {
		return
	}
	if err := s.Outcomes.DeleteBaseline(r.Context(), s.org(r), office, kind); err != nil {
		s.fail(w, err)
		return
	}
	s.auditOutcome(r.Context(), domain.AuditLog{Actor: s.actor(r), Action: "outcomes.baseline_removed", Entity: "office", EntityID: office,
		Details: map[string]any{"kind": kind}})
	w.WriteHeader(http.StatusNoContent)
}

// usageDetail reads the switch (disabled when the store fails: aggregated is the safe side).
func (s *server) usageDetail(r *http.Request) outcomes.UsageDetail {
	if s.Outcomes == nil {
		return outcomes.UsageDetail{}
	}
	d, err := s.Outcomes.GetUsageDetail(r.Context(), s.org(r))
	if err != nil {
		return outcomes.UsageDetail{}
	}
	return d
}

// getUsageDetail: everybody learns whether their use is seen by name; only an admin reads the declared legal basis.
func (s *server) getUsageDetail(w http.ResponseWriter, r *http.Request) {
	d := s.usageDetail(r)
	out := map[string]any{"enabled": d.Enabled, "min_group": d.EffectiveMinGroup()}
	if s.viewer(r).Admin {
		out["legal_basis"], out["updated_by"], out["updated_at"] = d.LegalBasis, d.UpdatedBy, d.UpdatedAt
	}
	writeJSON(w, http.StatusOK, out)
}

type usageDetailIn struct {
	Enabled    bool   `json:"enabled"`
	LegalBasis string `json:"legal_basis"`
	MinGroup   int    `json:"min_group"` // 0: the default (5)
}

func (s *server) putUsageDetail(w http.ResponseWriter, r *http.Request) {
	var in usageDetailIn
	if err := s.decode(w, r, &in); err != nil {
		s.fail(w, err)
		return
	}
	d := outcomes.UsageDetail{Enabled: in.Enabled, LegalBasis: in.LegalBasis, MinGroup: in.MinGroup, UpdatedBy: s.actor(r), UpdatedAt: time.Now().UTC()}
	if err := d.Validate(); err != nil {
		s.fail(w, err)
		return
	}
	ctx := r.Context()
	was := s.usageDetail(r).Enabled
	if err := s.Outcomes.PutUsageDetail(ctx, s.org(r), d); err != nil {
		s.fail(w, err)
		return
	}
	s.auditOutcome(ctx, domain.AuditLog{Actor: d.UpdatedBy, Action: "usage_detail.changed", Entity: "settings", EntityID: "usage_detail",
		Details: map[string]any{"was_enabled": was, "enabled": d.Enabled, "legal_basis": d.LegalBasis, "min_group": d.EffectiveMinGroup()}})
	writeJSON(w, http.StatusOK, map[string]any{"enabled": d.Enabled, "legal_basis": d.LegalBasis, "min_group": d.EffectiveMinGroup(), "updated_by": d.UpdatedBy, "updated_at": d.UpdatedAt})
}

// auditOutcome writes to the audit trail when there is one (the report works without it).
func (s *server) auditOutcome(ctx context.Context, e domain.AuditLog) {
	if s.Rec != nil {
		s.Rec.Audit(ctx, e)
	}
}
