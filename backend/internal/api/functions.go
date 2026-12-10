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
	s.mountChatRead(r) // what can be read of the personal chats, and the notice the employee sees (chat_read.go)
	if s.Auth != nil {
		r.With(s.can(auth.PermMembersManage)).Put("/members/{id}/functions", s.putMemberFunctions)
	}
	if s.Exceptional != nil && s.Offices != nil {
		// who may ASK: compliance, the business direction and IT (the auditor is a person of compliance). Who DECIDES
		// is checked in the handler from the case: the leader of the department (standard) or two of compliance.
		askers := s.requireFunction(auth.FuncCompliance, auth.FuncBusiness, auth.FuncPlatform)
		r.With(askers).Post("/compliance/exceptional-access", s.requestExceptional)
		r.With(askers).Get("/compliance/exceptional-access", s.listExceptional)
		r.With(askers).Get("/compliance/exceptional-access/offices", s.privateOffices)
		r.Post("/compliance/exceptional-access/{id}/decision", s.decideExceptional)
		r.Post("/compliance/exceptional-access/{id}/revoke", s.revokeExceptional)
		r.With(askers).Post("/compliance/exceptional-access/{id}/search", s.searchExceptional)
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
	case errors.Is(err, exceptional.ErrNotEligible):
		codeErr(w, http.StatusForbidden, "not_eligible", "you cannot decide this request")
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
	d := map[string]any{"office_id": c.OfficeID, "office_name": c.OfficeName, "requested_by": c.RequestedBy, "reason": c.Reason, "hours": c.Hours, "status": c.Status,
		"kind": c.Kind, "mode": c.Mode, "confidential": c.Confidential, "approvals": len(c.Approvals)}
	if c.Confidential {
		d["legal_basis"] = c.LegalBasis
	}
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

// callerHas reports whether the caller holds one of the functions (everything when sign-in is off, as in a demo).
func (s *server) callerHas(r *http.Request, fs ...auth.Function) bool {
	if !s.AuthEnabled {
		return true
	}
	p, ok := auth.PrincipalFrom(r.Context())
	return ok && p.HasAnyFunction(fs...)
}

// POST /compliance/exceptional-access {office_id, reason, hours, kind, confidential, legal_basis}: asks to read a
// private department, read-only, for a limited time. Opens nothing by itself: the leader of the department decides a
// standard request; an investigation (compliance only) needs two people of compliance.
func (s *server) requestExceptional(w http.ResponseWriter, r *http.Request) {
	var body struct {
		OfficeID     string `json:"office_id"`
		Reason       string `json:"reason"`
		Hours        int    `json:"hours"`
		Kind         string `json:"kind"`
		Confidential bool   `json:"confidential"`
		LegalBasis   string `json:"legal_basis"`
	}
	if err := s.decode(w, r, &body); err != nil {
		return
	}
	if (body.Kind == exceptional.KindInvestigation || body.Confidential) && !s.callerHas(r, auth.FuncCompliance) {
		codeErr(w, http.StatusForbidden, "forbidden", "only Cumplimiento opens an investigation")
		return
	}
	org := s.org(r)
	m, err := s.Offices.Model(r.Context(), org)
	if err != nil {
		s.fail(w, err)
		return
	}
	o, ok := m.Office(body.OfficeID)
	if !ok || o.Visibility != offices.Private || o.General {
		codeErr(w, http.StatusNotFound, "not_found", "that department is not private or does not exist")
		return
	}
	caller := s.callerID(r)
	if m.IsDirectLead(caller, o.ID) && s.AuthEnabled {
		codeErr(w, http.StatusConflict, "own_department", "the leader of a department does not need to ask to read it")
		return
	}
	c, err := s.Exceptional.Open(r.Context(), org, exceptional.Input{By: caller, OfficeID: o.ID, OfficeName: o.Name, Reason: body.Reason, Hours: body.Hours,
		Kind: body.Kind, Confidential: body.Confidential, LegalBasis: body.LegalBasis})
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

// GET /compliance/exceptional-access: Cumplimiento sees every case, newest first; Dirección de negocio and TI only
// the ones they asked for themselves (a confidential investigation is Cumplimiento's alone).
func (s *server) listExceptional(w http.ResponseWriter, r *http.Request) {
	cs, err := s.Exceptional.List(r.Context(), s.org(r), "")
	if err != nil {
		s.fail(w, err)
		return
	}
	if !s.callerHas(r, auth.FuncCompliance) {
		me, mine := s.callerID(r), cs[:0:0]
		for _, c := range cs {
			if c.RequestedBy == me {
				mine = append(mine, c)
			}
		}
		cs = mine
	}
	writeJSON(w, http.StatusOK, map[string]any{"cases": xaViews(cs, time.Now().UTC()), "default_hours": exceptional.DefaultHours})
}

// xaRoleOf is the role the caller would decide case c with ("" = none): the direct leader of that department for a
// standard case (not the leader of the branch above), a person of Cumplimiento for an investigation.
func (s *server) xaRoleOf(r *http.Request, c exceptional.Case) (string, error) {
	if c.Kind == exceptional.KindInvestigation {
		if s.callerHas(r, auth.FuncCompliance) {
			return exceptional.RoleCompliance, nil
		}
		return "", nil
	}
	m, err := s.Offices.Model(r.Context(), s.org(r))
	if err != nil {
		return "", err
	}
	if m.IsDirectLead(s.callerID(r), c.OfficeID) {
		return exceptional.RoleLeader, nil
	}
	return "", nil
}

// POST /compliance/exceptional-access/{id}/decision {approve, note}: the leader of the department decides a standard
// request; a person of Cumplimiento (other than the one who asked, and a different one for each of the two
// approvals) decides an investigation. Anybody else gets 404, as if the case did not exist.
func (s *server) decideExceptional(w http.ResponseWriter, r *http.Request) {
	var body struct {
		Approve bool   `json:"approve"`
		Note    string `json:"note"`
	}
	if err := s.decode(w, r, &body); err != nil {
		return
	}
	org := s.org(r)
	c, err := s.Exceptional.Get(r.Context(), org, chi.URLParam(r, "id"))
	if err != nil {
		s.fail(w, err)
		return
	}
	role, err := s.xaRoleOf(r, c)
	if err != nil {
		s.fail(w, err)
		return
	}
	if role == "" {
		codeErr(w, http.StatusNotFound, "not_found", "access request not found")
		return
	}
	c, err = s.Exceptional.Decide(r.Context(), org, c.ID, s.callerID(r), role, body.Approve, body.Note)
	if err != nil {
		s.xaFail(w, err)
		return
	}
	action := "exceptional_access.denied"
	if body.Approve {
		action = "exceptional_access.approved"
	}
	s.xaAudit(r, action, c, map[string]any{"note": c.Note, "role": role})
	writeJSON(w, http.StatusOK, xaView{c, c.State(time.Now().UTC())})
}

// POST /compliance/exceptional-access/{id}/revoke: ends the access before it expires. The requester, the leader of the
// department (when the case is not confidential) and Cumplimiento can.
func (s *server) revokeExceptional(w http.ResponseWriter, r *http.Request) {
	org := s.org(r)
	c, err := s.Exceptional.Get(r.Context(), org, chi.URLParam(r, "id"))
	if err != nil {
		s.fail(w, err)
		return
	}
	allowed := c.RequestedBy == s.callerID(r) || s.callerHas(r, auth.FuncCompliance)
	if !allowed && !c.Confidential && c.Kind == exceptional.KindStandard {
		role, _ := s.xaRoleOf(r, c)
		allowed = role == exceptional.RoleLeader
	}
	if !allowed {
		codeErr(w, http.StatusNotFound, "not_found", "access request not found")
		return
	}
	c, err = s.Exceptional.Revoke(r.Context(), org, c.ID, s.callerID(r))
	if err != nil {
		s.xaFail(w, err)
		return
	}
	s.xaAudit(r, "exceptional_access.revoked", c, nil)
	writeJSON(w, http.StatusOK, xaView{c, c.State(time.Now().UTC())})
}

// POST /compliance/exceptional-access/{id}/search {text, from, to}: reads the department's content while the access
// is active and only for the person who asked. Every read is audited. What it reads is the department's shared
// work: the personal chats of its members stay under the chat-reading rules of the company (chat_read.go).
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
	q, err = s.guardPrivateSearch(r, q) // the same limits as the generic search: other private departments, personal chats
	if err != nil {
		s.fail(w, err)
		return
	}
	q.Via = "exceptional_access:" + c.ID
	sum, err := s.Governance.Compliance.Search(r.Context(), org, q)
	if err != nil {
		s.fail(w, err)
		return
	}
	s.xaAudit(r, "exceptional_access.read", c, map[string]any{"text": body.Text, "counts": sum.Counts})
	writeJSON(w, http.StatusOK, sum)
}

// GET /offices/{id}/exceptional-access: what the leader of a department sees: who asked to read it, why, who
// approved, until when. Only the leader of THAT department (and Dirección, who sees every department); anybody else
// gets 404. A confidential investigation appears only after it was closed.
func (s *server) officeExceptional(w http.ResponseWriter, r *http.Request) {
	id, org := chi.URLParam(r, "id"), s.org(r)
	m, err := s.Offices.Model(r.Context(), org)
	if err != nil {
		s.fail(w, err)
		return
	}
	v := s.viewer(r)
	if _, ok := m.Office(id); !ok || !(v.Admin && s.callerHas(r, auth.FuncCompliance, auth.FuncBusiness) || m.IsDirectLead(v.UserID, id)) {
		codeErr(w, http.StatusNotFound, "not_found", "department not found")
		return
	}
	cs, err := s.Exceptional.List(r.Context(), org, id)
	if err != nil {
		s.fail(w, err)
		return
	}
	now := time.Now().UTC()
	shown := cs[:0:0]
	for _, c := range cs {
		if c.VisibleToLeader(now) || s.callerHas(r, auth.FuncCompliance) {
			shown = append(shown, c)
		}
	}
	writeJSON(w, http.StatusOK, map[string]any{"cases": xaViews(shown, now)})
}

// guardPrivateSearch is the hook of the compliance search and export. It never lets a query read a private
// department the caller has no active access to, whichever way it is asked: naming the department (or a person or text
// that would reach into it) is not a way around. Departments without an active access are taken out of the
// query, and the personal chats of the people are limited by the company's chat-reading rules.
func (s *server) guardPrivateSearch(r *http.Request, q compliance.Query) (compliance.Query, error) {
	if s.Offices == nil {
		return q, nil
	}
	org := s.org(r)
	m, err := s.Offices.Model(r.Context(), org)
	if err != nil {
		return q, err
	}
	caller := s.callerID(r)
	hasAccess := func(office string) bool {
		if s.Exceptional == nil {
			return false
		}
		_, ok := s.Exceptional.Active(r.Context(), org, caller, office)
		return ok
	}
	if q.Department != "" {
		o, ok := m.Office(q.Department)
		if ok && o.Visibility == offices.Private && !o.General && !hasAccess(o.ID) {
			return q, errPrivateNeedsAccess
		}
	}
	// every private department (and the agents of each) the caller has no active access to is left out
	agents := map[string][]string{}
	for _, a := range m.Agents() {
		off := m.Agent(a.ID).OfficeID
		agents[off] = append(agents[off], a.ID)
	}
	q.ExcludeIDs = nil
	for _, o := range m.Offices() {
		if o.Visibility == offices.Private && !o.General && !hasAccess(o.ID) {
			q.ExcludeIDs = append(q.ExcludeIDs, o.ID)
			q.ExcludeIDs = append(q.ExcludeIDs, agents[o.ID]...)
		}
	}
	q.Reader = caller // the log of reads of personal chats (chatread) names who read
	return q, nil
}

var errPrivateNeedsAccess = errors.New("a private department needs an exceptional access")

// nyExceptional: what waits for the person about exceptional access. A request to decide (the leader of the
// department for a standard one; a person of Cumplimiento, never the one who asked or who already approved, for an
// investigation) and, for the leader, the notice that somebody has access to their department (a confidential
// investigation is told only after it was closed, for two weeks).
func (s *server) nyExceptional(r *http.Request, v nyViewer) needsyou.Source {
	if s.Exceptional == nil || s.Offices == nil || !v.person {
		return needsyou.Source{}
	}
	return needsyou.Source{Kind: needsyou.KindExceptional, Collect: func(ctx context.Context, full bool) ([]needsyou.Item, error) {
		org := s.org(r)
		cs, err := s.Exceptional.List(ctx, org, "")
		if err != nil {
			return nil, err
		}
		m, err := s.Offices.Model(ctx, org)
		if err != nil {
			return nil, err
		}
		compliant := !s.AuthEnabled || s.callerHas(r, auth.FuncCompliance)
		now := time.Now().UTC()
		var out []needsyou.Item
		for _, c := range cs {
			lead := m.IsDirectLead(v.uid, c.OfficeID) && s.AuthEnabled
			approved := false
			for _, a := range c.Approvals {
				approved = approved || a.By == v.uid
			}
			switch {
			case c.Status == exceptional.StatusPending && c.RequestedBy != v.uid && !approved &&
				(c.Kind == exceptional.KindInvestigation && compliant || c.Kind == exceptional.KindStandard && lead):
				it := needsyou.Item{ID: c.ID, CreatedAt: c.RequestedAt, Target: "/settings?s=exceptional", Params: map[string]string{"office": c.OfficeName, "hours": fmt.Sprint(c.Hours), "state": "decide"}}
				if full {
					it.Title = fmt.Sprintf("Piden acceso excepcional al departamento %s", c.OfficeName)
					it.Detail = fmt.Sprintf("Motivo: %s. Solo lectura, durará %d horas y quedará registrado.", c.Reason, c.Hours)
				}
				out = append(out, it)
			case lead && c.Status != exceptional.StatusPending && c.VisibleToLeader(now) && !c.Closed(now) && c.RequestedBy != v.uid:
				// somebody holds an access to the department right now: the leader is told (it is not asked)
				it := needsyou.Item{ID: c.ID, CreatedAt: c.RequestedAt, Target: "/settings?s=exceptional", Params: map[string]string{"office": c.OfficeName, "hours": fmt.Sprint(c.Hours), "state": "notice"}}
				if full {
					it.Title = fmt.Sprintf("Alguien tiene acceso excepcional de lectura a %s", c.OfficeName)
					it.Detail = fmt.Sprintf("Motivo: %s. Termina solo y cada lectura queda registrada.", c.Reason)
				}
				out = append(out, it)
			case lead && c.Confidential && (c.Status == exceptional.StatusApproved || c.Status == exceptional.StatusRevoked) && c.Closed(now) && c.ExpiresAt != nil && now.Sub(*c.ExpiresAt) < 14*24*time.Hour:
				it := needsyou.Item{ID: c.ID, CreatedAt: *c.ExpiresAt, Target: "/settings?s=exceptional", Params: map[string]string{"office": c.OfficeName, "state": "closed"}}
				if full {
					it.Title = fmt.Sprintf("Se cerró una revisión confidencial en %s", c.OfficeName)
					it.Detail = fmt.Sprintf("Motivo: %s. Ya puedes ver el detalle en el historial del departamento.", c.Reason)
				}
				out = append(out, it)
			}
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
