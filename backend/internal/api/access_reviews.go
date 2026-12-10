package api

import (
	"encoding/csv"
	"errors"
	"net/http"
	"strconv"
	"strings"
	"time"

	"github.com/go-chi/chi/v5"

	"aiworkforce/backend/internal/accessreview"
	"aiworkforce/backend/internal/auth"
)

// Access reviews (internal/accessreview): the periodic certification of who can reach what. Who may do what is decided
// here, never on the screen:
//
//	compliance (and the owner)   opens, closes and re-assigns campaigns, sees every line and the progress, exports the evidence
//	business direction           opens campaigns and sees the progress (no export, no re-assignment)
//	department leader            sees and answers only the lines assigned to them; never their own access
//	anybody else                 nothing
//
//	GET  /access-reviews                      campaigns with progress (direction); a leader gets the campaigns they review
//	POST /access-reviews                      {name, scope_office, kinds, deadline, on_expire, escalation_days, repeat_days}
//	GET  /access-reviews/mine                 the lines waiting for the person, by campaign
//	GET  /access-reviews/{id}                 the campaign with its progress and the progress by reviewer (direction)
//	GET  /access-reviews/{id}/items           every line (direction) or the person's lines
//	POST /access-reviews/{id}/close           compliance
//	GET  /access-reviews/{id}/export          compliance: ?format=csv|json
//	POST /access-reviews/items/{item}/decision   {decision: certify|revoke, comment}: only the assigned reviewer
//	POST /access-reviews/items/{item}/reassign   {reviewer_id}: compliance
func (s *server) mountAccessReviews(r chi.Router) {
	if s.AccessReviews == nil {
		return
	}
	read := s.can(auth.PermActivityRead) // every role holds it; each handler checks who may do what
	r.With(read).Get("/access-reviews", s.arList)
	r.With(read).Post("/access-reviews", s.arStart)
	r.With(read).Get("/access-reviews/mine", s.arMine)
	r.With(read).Get("/access-reviews/{id}", s.arGet)
	r.With(read).Get("/access-reviews/{id}/items", s.arItems)
	r.With(read).Post("/access-reviews/{id}/close", s.arClose)
	r.With(read).Get("/access-reviews/{id}/export", s.arExport)
	r.With(read).Post("/access-reviews/items/{item}/decision", s.arDecide)
	r.With(read).Post("/access-reviews/items/{item}/reassign", s.arReassign)
}

func (s *server) arCompliance(r *http.Request) bool {
	if !s.AuthEnabled {
		return true
	}
	p, ok := auth.PrincipalFrom(r.Context())
	return ok && p.HasFunction(auth.FuncCompliance)
}

func (s *server) arDirection(r *http.Request) bool {
	if !s.AuthEnabled {
		return true
	}
	p, ok := auth.PrincipalFrom(r.Context())
	return ok && p.HasAnyFunction(auth.FuncCompliance, auth.FuncBusiness)
}

func (s *server) arUser(r *http.Request) string {
	if !s.AuthEnabled {
		return ""
	}
	p, _ := auth.PrincipalFrom(r.Context())
	return p.UserID
}

func (s *server) arFail(w http.ResponseWriter, err error) {
	switch {
	case errors.Is(err, accessreview.ErrInvalid):
		codeErr(w, http.StatusBadRequest, "invalid", "revisa el nombre, la fecha límite (futura, dentro de un año) y el departamento elegido")
	case errors.Is(err, accessreview.ErrNotFound):
		codeErr(w, http.StatusNotFound, "not_found", "not found")
	case errors.Is(err, accessreview.ErrForbidden):
		codeErr(w, http.StatusForbidden, "forbidden", "forbidden")
	case errors.Is(err, accessreview.ErrDecided):
		codeErr(w, http.StatusConflict, "already_decided", "esta línea ya tiene respuesta o la campaña está cerrada")
	default:
		s.fail(w, err)
	}
}

func (s *server) arList(w http.ResponseWriter, r *http.Request) {
	ctx, org := r.Context(), s.org(r)
	if s.arDirection(r) {
		ds, err := s.AccessReviews.Campaigns(ctx, org)
		if err != nil {
			s.arFail(w, err)
			return
		}
		writeJSON(w, http.StatusOK, map[string]any{"campaigns": ds, "can_manage": true, "can_export": s.arCompliance(r)})
		return
	}
	mine, err := s.AccessReviews.MineOf(ctx, org, s.arUser(r))
	if err != nil {
		s.arFail(w, err)
		return
	}
	cs := make([]accessreview.Campaign, 0, len(mine))
	for _, m := range mine {
		cs = append(cs, m.Campaign)
	}
	writeJSON(w, http.StatusOK, map[string]any{"campaigns": cs, "can_manage": false, "can_export": false})
}

type arStartBody struct {
	Name           string   `json:"name"`
	ScopeOffice    string   `json:"scope_office"`
	Kinds          []string `json:"kinds"`
	Deadline       string   `json:"deadline"` // RFC 3339 or YYYY-MM-DD (end of that day, UTC)
	OnExpire       string   `json:"on_expire"`
	EscalationDays int      `json:"escalation_days"`
	RepeatDays     int      `json:"repeat_days"`
}

func parseDeadline(v string) (time.Time, bool) {
	v = strings.TrimSpace(v)
	if t, err := time.Parse(time.RFC3339, v); err == nil {
		return t, true
	}
	if t, err := time.Parse("2006-01-02", v); err == nil {
		return t.Add(24*time.Hour - time.Second), true
	}
	return time.Time{}, false
}

func (s *server) arStart(w http.ResponseWriter, r *http.Request) {
	if !s.arDirection(r) {
		codeErr(w, http.StatusForbidden, "forbidden", "forbidden")
		return
	}
	var in arStartBody
	if err := s.decode(w, r, &in); err != nil {
		s.fail(w, err)
		return
	}
	dl, ok := parseDeadline(in.Deadline)
	if !ok {
		s.arFail(w, accessreview.ErrInvalid)
		return
	}
	c, err := s.AccessReviews.Start(r.Context(), s.org(r), s.arActor(r), accessreview.StartInput{Name: in.Name, ScopeOffice: in.ScopeOffice, Kinds: in.Kinds,
		Deadline: dl, OnExpire: in.OnExpire, EscalationDays: in.EscalationDays, RepeatDays: in.RepeatDays})
	if err != nil {
		s.arFail(w, err)
		return
	}
	writeJSON(w, http.StatusCreated, c)
}

// arActor is who is written in the audit: the person (the server never trusts a name from the body).
func (s *server) arActor(r *http.Request) string {
	if u := s.arUser(r); u != "" {
		return u
	}
	return s.actor(r)
}

func (s *server) arMine(w http.ResponseWriter, r *http.Request) {
	mine, err := s.AccessReviews.MineOf(r.Context(), s.org(r), s.arUser(r))
	if err != nil {
		s.arFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"campaigns": mine})
}

func (s *server) arGet(w http.ResponseWriter, r *http.Request) {
	id := chi.URLParam(r, "id")
	if s.arDirection(r) {
		d, err := s.AccessReviews.Detail(r.Context(), s.org(r), id)
		if err != nil {
			s.arFail(w, err)
			return
		}
		writeJSON(w, http.StatusOK, d)
		return
	}
	items, err := s.AccessReviews.Items(r.Context(), s.org(r), id, s.arUser(r))
	if err != nil || len(items) == 0 {
		codeErr(w, http.StatusNotFound, "not_found", "not found") // a leader with no lines there does not even learn it exists
		return
	}
	c, err := s.AccessReviews.Campaign(r.Context(), s.org(r), id)
	if err != nil {
		s.arFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"campaign": c})
}

func (s *server) arItems(w http.ResponseWriter, r *http.Request) {
	who := s.arUser(r)
	if s.arDirection(r) {
		who = ""
	}
	items, err := s.AccessReviews.Items(r.Context(), s.org(r), chi.URLParam(r, "id"), who)
	if err != nil {
		s.arFail(w, err)
		return
	}
	if st := r.URL.Query().Get("status"); st != "" {
		keep := items[:0:0]
		for _, it := range items {
			if it.Status == st {
				keep = append(keep, it)
			}
		}
		items = keep
	}
	writeJSON(w, http.StatusOK, map[string]any{"items": items})
}

type arDecisionBody struct {
	Decision string `json:"decision"`
	Comment  string `json:"comment"`
}

func (s *server) arDecide(w http.ResponseWriter, r *http.Request) {
	var in arDecisionBody
	if err := s.decode(w, r, &in); err != nil {
		s.fail(w, err)
		return
	}
	user := s.arUser(r)
	if user == "" {
		codeErr(w, http.StatusForbidden, "forbidden", "forbidden")
		return
	}
	it, err := s.AccessReviews.Decide(r.Context(), s.org(r), user, chi.URLParam(r, "item"), in.Decision, in.Comment)
	if err != nil {
		s.arFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, it)
}

func (s *server) arReassign(w http.ResponseWriter, r *http.Request) {
	if !s.arCompliance(r) {
		codeErr(w, http.StatusForbidden, "forbidden", "forbidden")
		return
	}
	var in struct {
		ReviewerID string `json:"reviewer_id"`
	}
	if err := s.decode(w, r, &in); err != nil {
		s.fail(w, err)
		return
	}
	it, err := s.AccessReviews.Reassign(r.Context(), s.org(r), s.arActor(r), chi.URLParam(r, "item"), in.ReviewerID)
	if err != nil {
		s.arFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, it)
}

func (s *server) arClose(w http.ResponseWriter, r *http.Request) {
	if !s.arCompliance(r) {
		codeErr(w, http.StatusForbidden, "forbidden", "forbidden")
		return
	}
	c, err := s.AccessReviews.Close(r.Context(), s.org(r), s.arActor(r), chi.URLParam(r, "id"))
	if err != nil {
		s.arFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, c)
}

func (s *server) arExport(w http.ResponseWriter, r *http.Request) {
	if !s.arCompliance(r) {
		codeErr(w, http.StatusForbidden, "forbidden", "forbidden")
		return
	}
	id := chi.URLParam(r, "id")
	ev, err := s.AccessReviews.Export(r.Context(), s.org(r), s.arActor(r), id)
	if err != nil {
		s.arFail(w, err)
		return
	}
	if r.URL.Query().Get("format") == "json" {
		w.Header().Set("Content-Disposition", `attachment; filename="revision-accesos-`+id+`.json"`)
		writeJSON(w, http.StatusOK, ev)
		return
	}
	w.Header().Set("Content-Type", "text/csv; charset=utf-8")
	w.Header().Set("Content-Disposition", `attachment; filename="revision-accesos-`+id+`.csv"`)
	_, _ = w.Write([]byte{0xEF, 0xBB, 0xBF}) // Excel opens the accents right
	cw := csv.NewWriter(w)
	_ = cw.Write([]string{"campaña", "tipo", "departamento", "persona o agente", "agente", "detalle", "revisor inicial", "revisor final", "estado",
		"decidido por", "fecha", "automático", "escalamientos", "comentario"})
	name := func(id string) string {
		if n := ev.Names[id]; n != "" {
			return n
		}
		return id
	}
	for _, it := range ev.Items {
		when := ""
		if it.DecidedAt != nil {
			when = it.DecidedAt.UTC().Format(time.RFC3339)
		}
		by := ""
		if it.DecidedBy != "" {
			by = name(it.DecidedBy)
		}
		_ = cw.Write([]string{csvSafe(ev.Campaign.Name), it.Kind, csvSafe(it.OfficeLabel), csvSafe(it.SubjectLabel), csvSafe(it.AgentLabel), csvSafe(it.Detail),
			csvSafe(name(it.FirstReviewer)), csvSafe(name(it.ReviewerID)), it.Status, csvSafe(by), when, strconv.FormatBool(it.Auto), strconv.Itoa(it.Escalations), csvSafe(it.Comment)})
	}
	cw.Flush()
}

// csvSafe keeps a cell from being read as a formula by a spreadsheet (a comment typed by a person is untrusted).
func csvSafe(v string) string {
	if v != "" && strings.ContainsRune("=+-@\t\r", rune(v[0])) {
		return "'" + v
	}
	return v
}
