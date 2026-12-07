package api

import (
	"errors"
	"io"
	"net/http"
	"time"

	"github.com/go-chi/chi/v5"

	"aiworkforce/backend/internal/academy"
	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/offices"
)

// Training centre and certifications (docs/superpowers/specs/2026-12-06-capacitacion-y-certificaciones-design.md):
//
//	GET  /academy/certifications          public   the catalogue (available: false while a bank is missing)
//	GET  /academy/certificates/{code}     public   verification of a certificate (name, certification, level, date)
//	GET  /academy/me                      session  progress and the state of each certification
//	PUT  /academy/progress                session  {unit, done}
//	POST /academy/exams                   session  {cert}: the open exam or a new one (429 retry_at, 409 passed)
//	PUT  /academy/exams/{id}/answers      session  {answers: [n|null]} until ends_at + 60 s
//	POST /academy/exams/{id}/submit       session  {answers?}: grades on the server
//	GET  /academy/team[?format=csv]       session  owner/admins: everybody; a lead: the people of their departments
//
// Any role may study and sit the exam (trial accounts included): it is about the person, not about the company's data.

var academyPublicLimit = auth.Limit{Max: 60, Window: time.Minute}

func (s *server) mountAcademyPublic(r chi.Router) {
	if s.Academy == nil {
		return
	}
	lim := s.PortalLimiter
	if lim == nil {
		lim = auth.NewMemoryLimiter()
	}
	r.Group(func(r chi.Router) {
		r.Use(auth.RateLimit(lim, academyPublicLimit, auth.IPKey("academy", s.TrustedProxies), true))
		r.Get("/academy/certifications", s.academyCertifications)
		r.Get("/academy/certificates/{code}", s.academyCertificate)
	})
}

func (s *server) mountAcademy(r chi.Router) {
	if s.Academy == nil {
		return
	}
	r.Get("/academy/me", s.academyMe)
	r.Put("/academy/progress", s.academyProgress)
	r.Post("/academy/exams", s.academyStart)
	r.Put("/academy/exams/{id}/answers", s.academySave)
	r.Post("/academy/exams/{id}/submit", s.academySubmit)
	r.Get("/academy/team", s.academyTeam)
}

// academyUser is the person asking (the single local user when authentication is off).
func (s *server) academyUser(r *http.Request) string {
	if id := s.viewer(r).UserID; id != "" {
		return id
	}
	return "local"
}

func (s *server) academyFail(w http.ResponseWriter, err error) {
	var soon *academy.TooSoonError
	switch {
	case errors.As(err, &soon):
		writeJSON(w, http.StatusTooManyRequests, map[string]any{"code": "retry_later", "error": "the next attempt opens later", "retry_at": soon.RetryAt})
	case errors.Is(err, academy.ErrNotAvailable):
		codeErr(w, http.StatusConflict, "not_available", "this certification is not available yet")
	case errors.Is(err, academy.ErrAlreadyPassed):
		codeErr(w, http.StatusConflict, "already_passed", "this certification is already passed")
	case errors.Is(err, academy.ErrClosed):
		codeErr(w, http.StatusConflict, "closed", "the exam is closed")
	default:
		s.fail(w, err)
	}
}

func (s *server) academyCertifications(w http.ResponseWriter, _ *http.Request) {
	writeJSON(w, http.StatusOK, s.Academy.Certifications())
}

func (s *server) academyCertificate(w http.ResponseWriter, r *http.Request) {
	v, err := s.Academy.Verify(r.Context(), chi.URLParam(r, "code"))
	if err != nil {
		if errors.Is(err, domain.ErrNotFound) {
			codeErr(w, http.StatusNotFound, "not_found", "no certificate with that code")
			return
		}
		s.fail(w, err)
		return
	}
	w.Header().Set("Cache-Control", "no-store")
	writeJSON(w, http.StatusOK, v)
}

func (s *server) academyMe(w http.ResponseWriter, r *http.Request) {
	me, err := s.Academy.Me(r.Context(), s.org(r), s.academyUser(r))
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, me)
}

func (s *server) academyProgress(w http.ResponseWriter, r *http.Request) {
	var in struct {
		Unit string `json:"unit"`
		Done bool   `json:"done"`
	}
	if err := s.decode(w, r, &in); err != nil {
		s.fail(w, err)
		return
	}
	if err := s.Academy.SetProgress(r.Context(), s.org(r), s.academyUser(r), in.Unit, in.Done); err != nil {
		s.academyFail(w, err)
		return
	}
	w.WriteHeader(http.StatusNoContent)
}

func (s *server) academyStart(w http.ResponseWriter, r *http.Request) {
	var in struct {
		Cert string `json:"cert"`
	}
	if err := s.decode(w, r, &in); err != nil {
		s.fail(w, err)
		return
	}
	v, err := s.Academy.StartExam(r.Context(), s.org(r), s.academyUser(r), in.Cert)
	if err != nil {
		s.academyFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, v)
}

func (s *server) academySave(w http.ResponseWriter, r *http.Request) {
	var in struct {
		Answers []*int `json:"answers"`
	}
	if err := s.decode(w, r, &in); err != nil {
		s.fail(w, err)
		return
	}
	if err := s.Academy.SaveAnswers(r.Context(), s.org(r), s.academyUser(r), chi.URLParam(r, "id"), in.Answers); err != nil {
		s.academyFail(w, err)
		return
	}
	w.WriteHeader(http.StatusNoContent)
}

func (s *server) academySubmit(w http.ResponseWriter, r *http.Request) {
	var in struct {
		Answers []*int `json:"answers"`
	}
	if err := s.decode(w, r, &in); err != nil && !errors.Is(err, io.EOF) { // the body is optional
		s.fail(w, err)
		return
	}
	res, err := s.Academy.Submit(r.Context(), s.org(r), s.academyUser(r), chi.URLParam(r, "id"), in.Answers)
	if err != nil {
		s.academyFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, res)
}

// academyTeam is "Mi equipo": the owner and the admins see the whole company, a lead the people of their
// departments, everybody else gets 403.
func (s *server) academyTeam(w http.ResponseWriter, r *http.Request) {
	v := s.viewer(r)
	var m *offices.Model
	if s.Offices != nil {
		var err error
		if m, err = s.Offices.Model(r.Context(), s.org(r)); err != nil {
			s.fail(w, err)
			return
		}
	}
	led := map[string]bool{}
	if !v.Admin {
		if m != nil {
			for _, o := range m.Offices() {
				if o.ID != offices.GeneralID && m.IsLead(v.UserID, o.ID) {
					led[o.ID] = true
				}
			}
		}
		if len(led) == 0 {
			codeErr(w, http.StatusForbidden, "forbidden", "only the owner, the admins and the people responsible for a department see the team")
			return
		}
	}
	scope := func(user string) ([]string, bool) {
		names := []string{}
		if m != nil {
			for _, o := range m.Offices() {
				if o.ID == offices.GeneralID || !m.IsMember(user, o.ID) || (!v.Admin && !led[o.ID]) {
					continue
				}
				names = append(names, o.Name)
			}
		}
		return names, v.Admin || len(names) > 0
	}
	rows, err := s.Academy.Team(r.Context(), s.org(r), scope)
	if err != nil {
		s.fail(w, err)
		return
	}
	if r.URL.Query().Get("format") == "csv" {
		w.Header().Set("Content-Type", "text/csv; charset=utf-8")
		w.Header().Set("Content-Disposition", `attachment; filename="mi-equipo.csv"`)
		_, _ = w.Write(academy.TeamCSV(rows))
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"rows": rows})
}
