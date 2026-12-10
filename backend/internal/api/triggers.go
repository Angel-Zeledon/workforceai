package api

import (
	"errors"
	"io"
	"net/http"
	"strconv"
	"time"

	"github.com/go-chi/chi/v5"

	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/erpprofiles"
	"aiworkforce/backend/internal/triggers"
)

// Event triggers of a department (internal/triggers).
//
//	GET    /offices/{id}/triggers          the triggers of a department (who leads it, or the direction)
//	POST   /offices/{id}/triggers          create one; the secret of a webhook or connector trigger is returned once
//	GET    /triggers/{id}                  one trigger
//	PATCH  /triggers/{id}                  edit, switch on or off (a person resumes what the system paused)
//	DELETE /triggers/{id}
//	POST   /triggers/{id}/rotate-secret    a new secret, shown once; the old one works for ten more minutes
//	GET    /triggers/{id}/runs             what happened to the latest events, started or skipped and why
//	GET    /erp-profiles                   the ready-made ERP profiles (events a trigger can listen to included)
//	GET    /connections/{id}/erp-report    the live tools of an ERP connection against the profile
//
// Public (no login; the signature is the credential):
//
//	POST /triggers/{id}/events             headers X-AIW-Timestamp (unix seconds), X-AIW-Signature ("v1=" + hex HMAC-SHA256 of
//	                                       "<timestamp>.<body>" with the trigger secret), X-AIW-Event-Id, X-AIW-Event-Type
//
// The server decides who manages a department; the screen only shows.
func (s *server) mountTriggers(r chi.Router) {
	read := s.can(auth.PermAgentsRead)
	r.With(read).Get("/erp-profiles", s.listERPProfiles)
	if s.Conns != nil {
		r.With(s.can(auth.PermConnectionsRead)).Get("/connections/{id}/erp-report", s.erpReport)
	}
	if s.Triggers == nil || s.Offices == nil {
		return
	}
	r.With(read).Get("/offices/{id}/triggers", s.listTriggers)
	r.With(read).Post("/offices/{id}/triggers", s.createTrigger)
	r.With(read).Get("/triggers/{id}", s.getTrigger)
	r.With(read).Patch("/triggers/{id}", s.patchTrigger)
	r.With(read).Delete("/triggers/{id}", s.deleteTrigger)
	r.With(read).Post("/triggers/{id}/rotate-secret", s.rotateTrigger)
	r.With(read).Get("/triggers/{id}/runs", s.triggerRuns)
}

var triggerPublicLimit = auth.Limit{Max: 600, Window: time.Minute}

func (s *server) mountTriggersPublic(r chi.Router) {
	if s.Triggers == nil {
		return
	}
	lim := s.InboxLimiter
	if lim == nil {
		lim = auth.NewMemoryLimiter()
	}
	r.Group(func(r chi.Router) {
		r.Use(publicInboxHeaders, auth.RateLimit(lim, triggerPublicLimit, auth.IPKey("trigger", s.TrustedProxies), true))
		r.Post("/triggers/{id}/events", s.triggerEvent)
	})
}

// manages answers whether the viewer leads the office (or is direction). A department the person cannot manage does not
// exist for them: the same 404 as an unknown one.
func (s *server) managesOffice(r *http.Request, office string) bool {
	m, err := s.Offices.Model(r.Context(), s.org(r))
	if err != nil {
		return false
	}
	if _, ok := m.Office(office); !ok {
		return false
	}
	return m.CanManage(s.viewer(r), office)
}

func (s *server) triggerOf(w http.ResponseWriter, r *http.Request) (triggers.View, bool) {
	v, err := s.Triggers.Get(r.Context(), s.org(r), chi.URLParam(r, "id"))
	if err != nil {
		s.fail(w, err)
		return triggers.View{}, false
	}
	if !s.managesOffice(r, v.OfficeID) {
		s.fail(w, domain.ErrNotFound)
		return triggers.View{}, false
	}
	return v, true
}

func (s *server) auditTrigger(r *http.Request, action, id string, d map[string]any) {
	if s.Rec == nil {
		return
	}
	s.Rec.Audit(r.Context(), domain.AuditLog{Actor: s.actor(r), Action: action, Entity: "trigger", EntityID: id, Details: d})
}

func (s *server) listTriggers(w http.ResponseWriter, r *http.Request) {
	office := chi.URLParam(r, "id")
	if !s.managesOffice(r, office) {
		s.fail(w, domain.ErrNotFound)
		return
	}
	list, err := s.Triggers.List(r.Context(), s.org(r), office)
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"office_id": office, "triggers": list, "kinds": triggers.Kinds})
}

func (s *server) createTrigger(w http.ResponseWriter, r *http.Request) {
	office := chi.URLParam(r, "id")
	if !s.managesOffice(r, office) {
		s.fail(w, domain.ErrNotFound)
		return
	}
	var in triggers.Input
	if err := s.decode(w, r, &in); err != nil {
		s.fail(w, err)
		return
	}
	out, err := s.Triggers.Create(r.Context(), s.org(r), s.actor(r), office, in)
	if err != nil {
		s.fail(w, err)
		return
	}
	w.Header().Set("Cache-Control", "no-store")
	writeJSON(w, http.StatusCreated, out)
}

func (s *server) getTrigger(w http.ResponseWriter, r *http.Request) {
	if v, ok := s.triggerOf(w, r); ok {
		writeJSON(w, http.StatusOK, v)
	}
}

func (s *server) patchTrigger(w http.ResponseWriter, r *http.Request) {
	cur, ok := s.triggerOf(w, r)
	if !ok {
		return
	}
	var in triggers.Input
	if err := s.decode(w, r, &in); err != nil {
		s.fail(w, err)
		return
	}
	v, err := s.Triggers.Update(r.Context(), s.org(r), s.actor(r), cur.ID, in)
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, v)
}

func (s *server) deleteTrigger(w http.ResponseWriter, r *http.Request) {
	cur, ok := s.triggerOf(w, r)
	if !ok {
		return
	}
	if err := s.Triggers.Delete(r.Context(), s.org(r), s.actor(r), cur.ID); err != nil {
		s.fail(w, err)
		return
	}
	w.WriteHeader(http.StatusNoContent)
}

func (s *server) rotateTrigger(w http.ResponseWriter, r *http.Request) {
	cur, ok := s.triggerOf(w, r)
	if !ok {
		return
	}
	out, err := s.Triggers.Rotate(r.Context(), s.org(r), s.actor(r), cur.ID)
	if err != nil {
		s.fail(w, err)
		return
	}
	w.Header().Set("Cache-Control", "no-store")
	writeJSON(w, http.StatusOK, out)
}

func (s *server) triggerRuns(w http.ResponseWriter, r *http.Request) {
	cur, ok := s.triggerOf(w, r)
	if !ok {
		return
	}
	limit, _ := strconv.Atoi(r.URL.Query().Get("limit"))
	runs, err := s.Triggers.Runs(r.Context(), s.org(r), cur.ID, limit)
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"runs": runs})
}

// triggerEvent is the public endpoint. Whatever is wrong with the credentials is the same 401.
func (s *server) triggerEvent(w http.ResponseWriter, r *http.Request) {
	r.Body = http.MaxBytesReader(w, r.Body, triggers.MaxBody)
	body, err := io.ReadAll(r.Body)
	if err != nil {
		var mbe *http.MaxBytesError
		if errors.As(err, &mbe) {
			codeErr(w, http.StatusRequestEntityTooLarge, "payload_too_large", "the event is larger than the limit")
			return
		}
		codeErr(w, http.StatusBadRequest, "bad_payload", "the body could not be read")
		return
	}
	h := triggers.Headers{Timestamp: r.Header.Get("X-AIW-Timestamp"), Signature: r.Header.Get("X-AIW-Signature"),
		EventID: r.Header.Get("X-AIW-Event-Id"), EventType: r.Header.Get("X-AIW-Event-Type")}
	out, err := s.Triggers.Receive(r.Context(), chi.URLParam(r, "id"), h, body)
	switch {
	case errors.Is(err, triggers.ErrUnauthorized):
		w.Header().Set("WWW-Authenticate", `HMAC realm="trigger"`)
		codeErr(w, http.StatusUnauthorized, "unauthorized", "the signature is missing, wrong or stale")
		return
	case errors.Is(err, triggers.ErrTooLarge):
		codeErr(w, http.StatusRequestEntityTooLarge, "payload_too_large", "the event is larger than the limit")
		return
	case err != nil:
		s.Log.Error("trigger event", "err", err)
		codeErr(w, http.StatusInternalServerError, "internal", "the event could not be processed")
		return
	}
	switch out.Reason {
	case triggers.SkipRate, triggers.SkipOrgRate, triggers.SkipCooldown:
		w.Header().Set("Retry-After", "60")
		writeJSON(w, http.StatusTooManyRequests, out)
	case triggers.SkipOrgBlocked, triggers.SkipUnavailable:
		w.Header().Set("Retry-After", "60")
		writeJSON(w, http.StatusServiceUnavailable, out)
	default:
		writeJSON(w, http.StatusOK, out)
	}
}

func (s *server) listERPProfiles(w http.ResponseWriter, r *http.Request) {
	writeJSON(w, http.StatusOK, map[string]any{"profiles": erpprofiles.List()})
}

// erpReport compares the live tools of an ERP connection with its profile: what was found, what it writes, what needs a
// person, which expected tools are missing. Nothing is called on the ERP.
func (s *server) erpReport(w http.ResponseWriter, r *http.Request) {
	c, err := s.Conns.Get(r.Context(), s.org(r), chi.URLParam(r, "id"))
	if err != nil {
		s.connErr(w, err)
		return
	}
	if _, err := s.connScope(r); err != nil {
		s.connErr(w, err)
		return
	}
	if c.Source == nil || c.Source.Profile == "" {
		codeErr(w, http.StatusConflict, "no_erp_profile", "this connection has no ERP profile")
		return
	}
	live := make([]erpprofiles.LiveTool, 0, len(c.Source.Tools))
	for _, t := range c.Source.Tools {
		live = append(live, erpprofiles.LiveTool{Name: t.Name, Description: t.Description, ReadOnly: t.ReadOnly})
	}
	rep, ok := erpprofiles.Compare(c.Source.Profile, live)
	if !ok {
		codeErr(w, http.StatusConflict, "no_erp_profile", "this connection has no ERP profile")
		return
	}
	writeJSON(w, http.StatusOK, rep)
}
