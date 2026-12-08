package api

import (
	"context"
	"errors"
	"fmt"
	"net/http"
	"time"

	"github.com/go-chi/chi/v5"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/compliance"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/exceptional"
	"aiworkforce/backend/internal/needsyou"
	"aiworkforce/backend/internal/offices"
)

// Functions of direction (owner decision 2026-12-07): Dirección de negocio, Administración de la plataforma (TI),
// Cumplimiento and Finanzas are given to administrators one by one. The server decides (auth/functions.go); this file
// serves the assignment, tells the screens what the caller holds and runs the exceptional access to a private
// department (internal/exceptional).

func (s *server) mountFunctions(r chi.Router) {
	r.Get("/me/functions", s.myFunctions)
	if s.Auth != nil {
		r.With(s.can(auth.PermMembersManage)).Put("/members/{id}/functions", s.putMemberFunctions)
	}
	if s.Exceptional != nil && s.Offices != nil {
		legal := s.requireFunction(auth.FuncCompliance)
		either := s.requireFunction(auth.FuncCompliance, auth.FuncBusiness)
		r.With(legal).Post("/compliance/exceptional-access", s.requestExceptional)
		r.With(either).Get("/compliance/exceptional-access", s.listExceptional)
		r.With(legal).Get("/compliance/exceptional-access/offices", s.privateOffices)
		r.With(either).Post("/compliance/exceptional-access/{id}/decision", s.decideExceptional)
		r.With(legal).Post("/compliance/exceptional-access/{id}/revoke", s.revokeExceptional)
		r.With(legal).Post("/compliance/exceptional-access/{id}/search", s.searchExceptional)
		r.Get("/offices/{id}/exceptional-access", s.officeExceptional)
	}
}

type functionsView struct {
	Functions []auth.Function `json:"functions"`
	Catalog   []auth.Function `json:"catalog"`
}

// GET /me/functions: what the caller holds (presentation only; every route checks again).
func (s *server) myFunctions(w http.ResponseWriter, r *http.Request) {
	out := functionsView{Functions: []auth.Function{}, Catalog: auth.AllFunctions}
	if !s.AuthEnabled {
		out.Functions = auth.AllFunctions
	} else if p, ok := auth.PrincipalFrom(r.Context()); ok {
		for _, f := range auth.AllFunctions {
			if p.HasFunction(f) {
				out.Functions = append(out.Functions, f)
			}
		}
	}
	writeJSON(w, http.StatusOK, out)
}

// PUT /members/{id}/functions {"functions": ["platform", ...]}: gives an administrator their functions. Audited.
func (s *server) putMemberFunctions(w http.ResponseWriter, r *http.Request) {
	var body struct {
		Functions []auth.Function `json:"functions"`
	}
	if err := s.decode(w, r, &body); err != nil {
		return
	}
	if body.Functions == nil {
		body.Functions = []auth.Function{}
	}
	p, _ := auth.PrincipalFrom(r.Context())
	id := chi.URLParam(r, "id")
	before := []auth.Function{}
	if ms, err := s.Auth.ListMembers(r.Context(), p); err == nil {
		for _, m := range ms {
			if m.UserID == id {
				before = m.Functions
			}
		}
	}
	m, err := s.Auth.SetMemberFunctions(r.Context(), p, id, body.Functions)
	if err != nil {
		s.functionsFail(w, err)
		return
	}
	if s.Rec != nil {
		s.Rec.Audit(application.WithOrg(r.Context(), s.org(r)), domain.AuditLog{Actor: s.actor(r), Action: "member.functions_set", Entity: "member", EntityID: id,
			Details: map[string]any{"email": m.Email, "before": before, "after": m.Functions}})
	}
	writeJSON(w, http.StatusOK, m)
}

func (s *server) functionsFail(w http.ResponseWriter, err error) {
	var ve *auth.ValidationError
	switch {
	case errors.Is(err, auth.ErrForbidden):
		codeErr(w, http.StatusForbidden, "forbidden", "you cannot change these functions")
	case errors.Is(err, auth.ErrNotFound):
		codeErr(w, http.StatusNotFound, "not_found", "person not found")
	case errors.As(err, &ve):
		codeErr(w, http.StatusBadRequest, "invalid", "invalid functions")
	default:
		s.fail(w, err)
	}
}

// ---- exceptional access ----

func (s *server) xaFail(w http.ResponseWriter, err error) {
	switch {
	case errors.Is(err, exceptional.ErrSamePerson):
		codeErr(w, http.StatusForbidden, "second_person", "a second person must decide this request")
	case errors.Is(err, exceptional.ErrDecided):
		codeErr(w, http.StatusConflict, "decided", "this request was already decided")
	default:
		s.fail(w, err)
	}
}

func (s *server) xaAudit(r *http.Request, action string, c exceptional.Case, extra map[string]any) {
	if s.Rec == nil {
		return
	}
	d := map[string]any{"office_id": c.OfficeID, "office_name": c.OfficeName, "requested_by": c.RequestedBy, "reason": c.Reason, "hours": c.Hours, "status": c.Status}
	if c.ExpiresAt != nil {
		d["expires_at"] = c.ExpiresAt.Format(time.RFC3339)
	}
	for k, v := range extra {
		d[k] = v
	}
	s.Rec.Audit(application.WithOrg(r.Context(), s.org(r)), domain.AuditLog{Actor: s.actor(r), Action: action, Entity: "exceptional_access", EntityID: c.ID, Details: d})
}

func (s *server) callerID(r *http.Request) string {
	if p, ok := auth.PrincipalFrom(r.Context()); ok {
		return p.UserID
	}
	return s.actor(r)
}

// POST /compliance/exceptional-access {office_id, reason, hours}: asks to read a private department. Opens nothing by
// itself: another person has to approve.
func (s *server) requestExceptional(w http.ResponseWriter, r *http.Request) {
	var body struct {
		OfficeID string `json:"office_id"`
		Reason   string `json:"reason"`
		Hours    int    `json:"hours"`
	}
	if err := s.decode(w, r, &body); err != nil {
		return
	}
	org := s.org(r)
	m, err := s.Offices.Model(r.Context(), org)
	if err != nil {
		s.fail(w, err)
		return
	}
	o, ok := m.Office(body.OfficeID)
	if !ok || o.Visibility != offices.Private {
		codeErr(w, http.StatusNotFound, "not_found", "that department is not private or does not exist")
		return
	}
	c, err := s.Exceptional.Request(r.Context(), org, s.callerID(r), o.ID, o.Name, body.Reason, body.Hours)
	if err != nil {
		s.xaFail(w, err)
		return
	}
	s.xaAudit(r, "exceptional_access.requested", c, nil)
	writeJSON(w, http.StatusCreated, c)
}

type xaView struct {
	exceptional.Case
	State string `json:"state"`
}

func xaViews(cs []exceptional.Case, now time.Time) []xaView {
	out := make([]xaView, 0, len(cs))
	for _, c := range cs {
		out = append(out, xaView{c, c.State(now)})
	}
	return out
}

// GET /compliance/exceptional-access: every case, newest first.
func (s *server) listExceptional(w http.ResponseWriter, r *http.Request) {
	cs, err := s.Exceptional.List(r.Context(), s.org(r), "")
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"cases": xaViews(cs, time.Now().UTC()), "default_hours": exceptional.DefaultHours})
}

// POST /compliance/exceptional-access/{id}/decision {approve, note}: a person with Cumplimiento or Dirección de negocio
// other than the one who asked.
func (s *server) decideExceptional(w http.ResponseWriter, r *http.Request) {
	var body struct {
		Approve bool   `json:"approve"`
		Note    string `json:"note"`
	}
	if err := s.decode(w, r, &body); err != nil {
		return
	}
	c, err := s.Exceptional.Decide(r.Context(), s.org(r), chi.URLParam(r, "id"), s.callerID(r), body.Approve, body.Note)
	if err != nil {
		s.xaFail(w, err)
		return
	}
	action := "exceptional_access.denied"
	if body.Approve {
		action = "exceptional_access.approved"
	}
	s.xaAudit(r, action, c, map[string]any{"note": c.Note})
	writeJSON(w, http.StatusOK, xaView{c, c.State(time.Now().UTC())})
}

// POST /compliance/exceptional-access/{id}/revoke: ends the access before it expires.
func (s *server) revokeExceptional(w http.ResponseWriter, r *http.Request) {
	c, err := s.Exceptional.Revoke(r.Context(), s.org(r), chi.URLParam(r, "id"), s.callerID(r))
	if err != nil {
		s.xaFail(w, err)
		return
	}
	s.xaAudit(r, "exceptional_access.revoked", c, nil)
	writeJSON(w, http.StatusOK, xaView{c, c.State(time.Now().UTC())})
}

// POST /compliance/exceptional-access/{id}/search {text, from, to}: reads the department's content while the access
// is active and only for the person who asked. Every read is audited.
func (s *server) searchExceptional(w http.ResponseWriter, r *http.Request) {
	if s.Governance == nil || s.Governance.Compliance == nil {
		codeErr(w, http.StatusNotFound, "not_found", "the compliance search is not available")
		return
	}
	var body struct {
		Text string `json:"text"`
		From string `json:"from"`
		To   string `json:"to"`
	}
	if err := s.decode(w, r, &body); err != nil {
		return
	}
	org, user := s.org(r), s.callerID(r)
	c, err := s.Exceptional.Get(r.Context(), org, chi.URLParam(r, "id"))
	if err != nil {
		s.fail(w, err)
		return
	}
	if _, ok := s.Exceptional.Active(r.Context(), org, user, c.OfficeID); !ok || c.RequestedBy != user || c.State(time.Now().UTC()) != "active" {
		codeErr(w, http.StatusForbidden, "no_access", "this access is not active for you")
		return
	}
	q := compliance.Query{Department: c.OfficeID, Text: body.Text}
	for i, ref := range []string{body.From, body.To} {
		if ref == "" {
			continue
		}
		t, err := time.Parse("2006-01-02", ref)
		if err != nil {
			codeErr(w, http.StatusBadRequest, "invalid", "dates are YYYY-MM-DD")
			return
		}
		if i == 0 {
			q.From = &t
		} else {
			end := t.AddDate(0, 0, 1)
			q.To = &end
		}
	}
	sum, err := s.Governance.Compliance.Search(r.Context(), org, q)
	if err != nil {
		s.fail(w, err)
		return
	}
	s.xaAudit(r, "exceptional_access.read", c, map[string]any{"text": body.Text, "counts": sum.Counts})
	writeJSON(w, http.StatusOK, sum)
}

// GET /offices/{id}/exceptional-access: what the leader of a department sees afterwards: who asked to read it, why,
// who approved, until when. Leaders of that department and Dirección de negocio only; anybody else gets 404.
func (s *server) officeExceptional(w http.ResponseWriter, r *http.Request) {
	id, org := chi.URLParam(r, "id"), s.org(r)
	m, err := s.Offices.Model(r.Context(), org)
	if err != nil {
		s.fail(w, err)
		return
	}
	v := s.viewer(r)
	if _, ok := m.Office(id); !ok || !(v.Admin || m.IsLead(v.UserID, id)) {
		codeErr(w, http.StatusNotFound, "not_found", "department not found")
		return
	}
	cs, err := s.Exceptional.List(r.Context(), org, id)
	if err != nil {
		s.fail(w, err)
		return
	}
	shown := cs[:0:0]
	for _, c := range cs {
		if c.Status != exceptional.StatusPending { // what was only asked and never decided is not news to the leader
			shown = append(shown, c)
		}
	}
	writeJSON(w, http.StatusOK, map[string]any{"cases": xaViews(shown, time.Now().UTC())})
}

// guardPrivateSearch is the hook of the generic compliance search and export: asking for a private department there
// needs an exceptional access of the caller that is active.
func (s *server) guardPrivateSearch(r *http.Request, q compliance.Query) error {
	if q.Department == "" || s.Offices == nil || s.Exceptional == nil {
		return nil
	}
	org := s.org(r)
	m, err := s.Offices.Model(r.Context(), org)
	if err != nil {
		return err
	}
	o, ok := m.Office(q.Department)
	if !ok || o.Visibility != offices.Private {
		return nil
	}
	if _, ok := s.Exceptional.Active(r.Context(), org, s.callerID(r), o.ID); ok {
		return nil
	}
	return errPrivateNeedsAccess
}

var errPrivateNeedsAccess = errors.New("a private department needs an exceptional access")

// nyExceptional: the pending requests of exceptional access a second person (Cumplimiento or Dirección de negocio, never
// the one who asked) decides.
func (s *server) nyExceptional(r *http.Request, v nyViewer) needsyou.Source {
	if s.Exceptional == nil || !v.person {
		return needsyou.Source{}
	}
	if s.AuthEnabled {
		if p, ok := auth.PrincipalFrom(r.Context()); !ok || !p.HasAnyFunction(auth.FuncCompliance, auth.FuncBusiness) {
			return needsyou.Source{}
		}
	}
	return needsyou.Source{Kind: needsyou.KindExceptional, Collect: func(ctx context.Context, full bool) ([]needsyou.Item, error) {
		cs, err := s.Exceptional.List(ctx, s.org(r), "")
		if err != nil {
			return nil, err
		}
		var out []needsyou.Item
		for _, c := range cs {
			if c.Status != exceptional.StatusPending || c.RequestedBy == v.uid {
				continue
			}
			it := needsyou.Item{ID: c.ID, CreatedAt: c.RequestedAt, Target: "/settings?s=exceptional",
				Params: map[string]string{"office": c.OfficeName, "hours": fmt.Sprint(c.Hours)}}
			if full {
				it.Title = fmt.Sprintf("Piden acceso excepcional al departamento %s", c.OfficeName)
				it.Detail = fmt.Sprintf("Motivo: %s. Durará %d horas y quedará registrado. Lo decide una segunda persona.", c.Reason, c.Hours)
			}
			out = append(out, it)
		}
		return out, nil
	}}
}

// GET /compliance/exceptional-access/offices: the private departments a request can name (id and name only).
func (s *server) privateOffices(w http.ResponseWriter, r *http.Request) {
	m, err := s.Offices.Model(r.Context(), s.org(r))
	if err != nil {
		s.fail(w, err)
		return
	}
	type row struct {
		ID   string `json:"id"`
		Name string `json:"name"`
	}
	out := []row{}
	for _, o := range m.Offices() {
		if o.Visibility == offices.Private && !o.General {
			out = append(out, row{o.ID, o.Name})
		}
	}
	writeJSON(w, http.StatusOK, map[string]any{"offices": out})
}
