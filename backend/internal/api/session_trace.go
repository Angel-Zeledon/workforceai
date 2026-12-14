package api

import (
	"context"
	"errors"
	"fmt"
	"net/http"
	"slices"
	"strconv"

	"github.com/go-chi/chi/v5"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/offices"
	"aiworkforce/backend/internal/sessiontrace"
)

// The trace of one conversation or request, end to end (internal/sessiontrace): who asked, which agent took it and why,
// every model call (model, tokens, cost, latency), every tool the agent asked for and what was decided, the approvals,
// the handoffs and the final deliverable. Free texts are always masked (personal data, secrets), whatever the data mode
// of the department.
//
//	GET /requests/{id}/trace                   the trace
//	GET /requests/{id}/trace/export?format=    json (default) or csv, audited
//	GET /session-traces?scope=mine|branch|all  the recent ones the viewer may open
//
// Who may open one (the server decides, a trace out of reach answers 404 exactly like one that does not exist):
//
//	the person who asked           always, their own
//	the leader of the department   the requests of their department and of the ones below it
//	compliance and the direction   every department, except a private one they are not in (D3)
//	anybody else                   nothing

func (s *server) mountSessionTrace(r chi.Router) {
	if s.Sessions == nil {
		return
	}
	read := s.can(auth.PermActivityRead) // every role holds it; each handler checks who may open what
	r.With(read).Get("/requests/{id}/trace", s.getSessionTrace)
	r.With(read).Get("/requests/{id}/trace/plain", s.getPlainTrace)
	r.With(read).Get("/requests/{id}/trace/export", s.exportSessionTrace)
	r.With(read).Get("/session-traces", s.listSessionTraces)
}

// traceAccess says how the viewer relates to a request: why they may open it ("" = they may not).
type traceAccess string

const (
	accessOwn        traceAccess = "own"
	accessLeader     traceAccess = "leader"
	accessCompliance traceAccess = "compliance"
)

// canOpenTrace is the whole rule of who opens a trace (see above).
func (s *server) canOpenTrace(ctx context.Context, org string, m *offices.Model, p auth.Principal, authed bool, req domain.Request, asker string) traceAccess {
	if !s.AuthEnabled {
		return accessCompliance
	}
	if !authed {
		return ""
	}
	if asker != "" && asker == p.UserID {
		return accessOwn
	}
	office := req.OfficeID
	if office == "" {
		office = offices.GeneralID
	}
	if m != nil {
		if o, ok := m.Office(office); ok && !o.General && o.Visibility == offices.Private && !m.IsMember(p.UserID, office) {
			return "" // D3: the work of a private department is its members'
		}
		if office != offices.GeneralID && m.IsLead(p.UserID, office) {
			return accessLeader
		}
	}
	if p.HasAnyFunction(auth.FuncCompliance, auth.FuncBusiness) {
		return accessCompliance
	}
	return ""
}

// sessionBuilder gives the builder the names the screens use, read once per request from the offices model.
func (s *server) sessionBuilder(r *http.Request, m *offices.Model) *sessiontrace.Builder {
	b := *s.Sessions
	b.Requester = func(ctx context.Context, org, id string) string {
		if s.Deps.RequestedBy != nil {
			return s.Deps.RequestedBy(ctx, org, id)
		}
		if s.Orch == nil {
			return ""
		}
		return s.Orch.RequestedBy(application.WithOrg(ctx, org), id)
	}
	if m != nil {
		b.PersonName = func(_ context.Context, _, id string) string {
			if p, ok := m.Person(id); ok {
				return p.Name
			}
			return ""
		}
		b.OfficeName = func(_ context.Context, _, id string) string {
			if id == "" {
				id = offices.GeneralID
			}
			if o, ok := m.Office(id); ok {
				return o.Name
			}
			return ""
		}
	}
	names := map[string]string{}
	loaded := false
	b.AgentName = func(ctx context.Context, org, id string) string {
		if !loaded {
			loaded = true
			if as, err := s.Store.ListAgents(ctx, org); err == nil {
				for _, a := range as {
					names[a.ID] = a.Name
				}
			}
		}
		return names[id]
	}
	return &b
}

func (s *server) traceViewer(r *http.Request) (auth.Principal, bool) {
	if !s.AuthEnabled {
		return auth.Principal{}, true
	}
	return auth.PrincipalFrom(r.Context())
}

// openTrace reads the request, applies the rule and builds the trace; it answers 404 for anything out of reach.
func (s *server) openTrace(w http.ResponseWriter, r *http.Request) (sessiontrace.Session, traceAccess, bool) {
	org, id := s.org(r), chi.URLParam(r, "id")
	req, err := s.Store.GetRequest(r.Context(), org, id)
	if err != nil {
		codeErr(w, http.StatusNotFound, "not_found", "not found")
		return sessiontrace.Session{}, "", false
	}
	var m *offices.Model
	if s.Offices != nil {
		if m, err = s.Offices.Model(r.Context(), org); err != nil {
			s.fail(w, err)
			return sessiontrace.Session{}, "", false
		}
	}
	p, authed := s.traceViewer(r)
	b := s.sessionBuilder(r, m)
	asker := b.Requester(r.Context(), org, id)
	acc := s.canOpenTrace(r.Context(), org, m, p, authed, req, asker)
	if acc == "" {
		codeErr(w, http.StatusNotFound, "not_found", "not found")
		return sessiontrace.Session{}, "", false
	}
	sess, err := b.Build(r.Context(), org, id)
	if err != nil {
		if errors.Is(err, sessiontrace.ErrNotFound) {
			codeErr(w, http.StatusNotFound, "not_found", "not found")
			return sessiontrace.Session{}, "", false
		}
		s.fail(w, err)
		return sessiontrace.Session{}, "", false
	}
	if acc != accessOwn && s.Rec != nil { // somebody else reads a person's request: it is left in the audit trail (metadata only)
		s.Rec.Audit(r.Context(), domain.AuditLog{Actor: s.actor(r), Action: "session_trace.viewed", Entity: "request", EntityID: id, Details: map[string]any{"as": string(acc)}})
	}
	return sess, acc, true
}

func (s *server) getSessionTrace(w http.ResponseWriter, r *http.Request) {
	sess, acc, ok := s.openTrace(w, r)
	if !ok {
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"trace": sess, "access": acc})
}

func (s *server) exportSessionTrace(w http.ResponseWriter, r *http.Request) {
	format := r.URL.Query().Get("format")
	if format == "" {
		format = "json"
	}
	if format != "json" && format != "csv" {
		codeErr(w, http.StatusBadRequest, "invalid", "format must be json or csv")
		return
	}
	sess, acc, ok := s.openTrace(w, r)
	if !ok {
		return
	}
	if s.Rec != nil {
		s.Rec.Audit(r.Context(), domain.AuditLog{Actor: s.actor(r), Action: "session_trace.exported", Entity: "request", EntityID: sess.RequestID,
			Details: map[string]any{"format": format, "as": string(acc), "steps": len(sess.Steps)}})
	}
	name := fmt.Sprintf("trace-%s.%s", sess.RequestID, format)
	w.Header().Set("Content-Disposition", fmt.Sprintf(`attachment; filename=%q`, name))
	w.Header().Set("Cache-Control", "no-store")
	if format == "csv" {
		w.Header().Set("Content-Type", "text/csv; charset=utf-8")
		_, _ = w.Write([]byte(sessiontrace.CSV(sess)))
		return
	}
	writeJSON(w, http.StatusOK, sess)
}

// sessionRow is a line of the list.
type sessionRow struct {
	RequestID  string `json:"request_id"`
	Title      string `json:"title"`
	Status     string `json:"status"`
	OfficeID   string `json:"office_id"`
	OfficeName string `json:"office_name"`
	AskedBy    string `json:"asked_by"`
	AskedByID  string `json:"asked_by_id"`
	CreatedAt  string `json:"created_at"`
	Access     string `json:"access"`
}

func (s *server) listSessionTraces(w http.ResponseWriter, r *http.Request) {
	org := s.org(r)
	scope := r.URL.Query().Get("scope")
	if scope == "" {
		scope = "mine"
	}
	if scope != "mine" && scope != "branch" && scope != "all" {
		codeErr(w, http.StatusBadRequest, "invalid", "scope must be mine, branch or all")
		return
	}
	limit := 50
	if n, err := strconv.Atoi(r.URL.Query().Get("limit")); err == nil && n > 0 {
		limit = min(n, 200)
	}
	reqs, err := s.Store.ListRequests(r.Context(), org)
	if err != nil {
		s.fail(w, err)
		return
	}
	var m *offices.Model
	if s.Offices != nil {
		if m, err = s.Offices.Model(r.Context(), org); err != nil {
			s.fail(w, err)
			return
		}
	}
	p, authed := s.traceViewer(r)
	b := s.sessionBuilder(r, m)
	out := []sessionRow{}
	slices.SortFunc(reqs, func(a, b domain.Request) int { return b.CreatedAt.Compare(a.CreatedAt) }) // newest first, whatever the store gives
	for i := 0; i < len(reqs) && len(out) < limit && i < 1000; i++ {
		req := reqs[i]
		asker := b.Requester(r.Context(), org, req.ID)
		acc := s.canOpenTrace(r.Context(), org, m, p, authed, req, asker)
		if acc == "" || (scope == "mine" && acc != accessOwn) || (scope == "branch" && acc == accessCompliance) {
			continue
		}
		row := sessionRow{RequestID: req.ID, Title: sessiontrace.Redact(req.Text), Status: string(req.Status), OfficeID: req.OfficeID, AskedByID: asker,
			CreatedAt: req.CreatedAt.UTC().Format("2006-01-02T15:04:05Z"), Access: string(acc)}
		if b.OfficeName != nil {
			row.OfficeName = b.OfficeName(r.Context(), org, req.OfficeID)
		}
		if b.PersonName != nil {
			row.AskedBy = b.PersonName(r.Context(), org, asker)
		}
		out = append(out, row)
	}
	writeJSON(w, http.StatusOK, map[string]any{"sessions": out, "scope": scope})
}
