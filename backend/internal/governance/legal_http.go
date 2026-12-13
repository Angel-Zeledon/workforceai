package governance

import (
	"bytes"
	"context"
	"errors"
	"fmt"
	"net/http"
	"strconv"
	"strings"
	"time"

	"github.com/go-chi/chi/v5"

	"aiworkforce/backend/internal/compliance"
	"aiworkforce/backend/internal/legalhold"
)

// DelegateStore keeps the administrators the owner allowed to search and export (compliance). Optional.
type DelegateStore interface {
	Delegates(ctx context.Context, org string) ([]string, error)
	SetDelegates(ctx context.Context, org string, userIDs []string, by string) error
}

// mountLegal registers the legal hold and the compliance endpoints (only when their services are wired).
//
// Holds are opened, closed and read by owners and administrators. Search and export need the compliance permission:
// the owner has it and may hand it to administrators one by one. Nothing here is reachable by an employee, and no
// employee-facing answer ever mentions a hold.
func (h *Handler) mountLegal(r chi.Router) {
	e := h.Env
	if h.Holds != nil {
		r.With(e.Legal).Get("/legal-holds", h.listHolds)
		r.With(e.Legal).Post("/legal-holds", h.openHold)
		r.With(e.Legal).Post("/legal-holds/{id}/close", h.closeHold)
	}
	if h.Compliance != nil {
		r.With(e.Admin).Get("/compliance/access", h.complianceAccess)
		if h.Delegates != nil {
			r.With(e.Owner).Put("/compliance/delegates", h.putDelegates)
		}
		guard := e.Compliance
		if guard == nil {
			guard = e.Owner
		}
		r.With(guard).Post("/compliance/search", h.complianceSearch)
		r.With(guard).Post("/compliance/export", h.complianceExport)
	}
}

// ---- legal holds ----

func (h *Handler) listHolds(w http.ResponseWriter, r *http.Request) {
	hs, err := h.Holds.List(r.Context(), h.Env.Org(r), false)
	if err != nil {
		h.fail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"holds": hs})
}

func parseDay(s string) (time.Time, error) {
	s = strings.TrimSpace(s)
	if s == "" {
		return time.Time{}, nil
	}
	t, err := time.Parse("2006-01-02", s)
	if err != nil {
		return time.Time{}, fmt.Errorf("%w: dates are YYYY-MM-DD", ErrInvalid)
	}
	return t, nil
}

func (h *Handler) openHold(w http.ResponseWriter, r *http.Request) {
	var body struct {
		Scope  string `json:"scope"`
		Target string `json:"target"`
		Reason string `json:"reason"`
		Date   string `json:"date"`
	}
	if err := h.Env.Decode(w, r, &body); err != nil {
		return
	}
	d, err := parseDay(body.Date)
	if err != nil {
		h.fail(w, err)
		return
	}
	org := h.Env.Org(r)
	hold, err := h.Holds.Open(r.Context(), org, h.Env.Actor(r), legalhold.OpenInput{Scope: body.Scope, Target: body.Target, Reason: body.Reason, Date: d})
	if err != nil {
		h.fail(w, err)
		return
	}
	h.audit(r, "legal_hold.opened", "legal_hold", hold.ID, map[string]any{"scope": hold.Scope, "target": hold.Target, "target_label": hold.TargetLabel,
		"reason": hold.Reason, "date": hold.Date.Format("2006-01-02")})
	writeJSON(w, http.StatusCreated, hold)
}

func (h *Handler) closeHold(w http.ResponseWriter, r *http.Request) {
	var body struct {
		Note string `json:"note"`
	}
	if err := h.Env.Decode(w, r, &body); err != nil {
		return
	}
	id := chi.URLParam(r, "id")
	if err := h.Holds.CloseHold(r.Context(), h.Env.Org(r), id, h.Env.Actor(r), body.Note); err != nil {
		h.fail(w, err)
		return
	}
	h.audit(r, "legal_hold.closed", "legal_hold", id, map[string]any{"note": strings.TrimSpace(body.Note)})
	hs, _ := h.Holds.List(r.Context(), h.Env.Org(r), false)
	writeJSON(w, http.StatusOK, map[string]any{"holds": hs})
}

// ---- compliance ----

// complianceAccess tells the screen what the caller may do and who the owner has delegated to.
func (h *Handler) complianceAccess(w http.ResponseWriter, r *http.Request) {
	can := true
	if h.Env.CanCompliance != nil {
		can = h.Env.CanCompliance(r)
	}
	out := map[string]any{"can_export": can, "delegates": []string{}, "can_delegate": h.Delegates != nil}
	if h.Delegates != nil {
		ids, err := h.Delegates.Delegates(r.Context(), h.Env.Org(r))
		if err != nil {
			h.fail(w, err)
			return
		}
		out["delegates"] = ids
	}
	writeJSON(w, http.StatusOK, out)
}

func (h *Handler) putDelegates(w http.ResponseWriter, r *http.Request) {
	var body struct {
		UserIDs []string `json:"user_ids"`
	}
	if err := h.Env.Decode(w, r, &body); err != nil {
		return
	}
	if len(body.UserIDs) > 200 {
		h.fail(w, fmt.Errorf("%w: too many people", ErrInvalid))
		return
	}
	seen := map[string]bool{}
	var ids []string
	for _, u := range body.UserIDs {
		if u = strings.TrimSpace(u); u != "" && !seen[u] {
			seen[u] = true
			ids = append(ids, u)
		}
	}
	org := h.Env.Org(r)
	if err := h.Delegates.SetDelegates(r.Context(), org, ids, h.Env.Actor(r)); err != nil {
		h.fail(w, err)
		return
	}
	if h.Env.AfterDelegates != nil {
		h.Env.AfterDelegates(r, ids)
	}
	h.audit(r, "compliance.delegates_set", "org", org, map[string]any{"user_ids": ids})
	writeJSON(w, http.StatusOK, map[string]any{"delegates": append([]string{}, ids...)})
}

type complianceBody struct {
	Person     string   `json:"person"`
	Department string   `json:"department"`
	From       string   `json:"from"` // YYYY-MM-DD, inclusive
	To         string   `json:"to"`   // YYYY-MM-DD, inclusive
	Text       string   `json:"text"`
	Kinds      []string `json:"kinds"`
}

func (b complianceBody) query() (compliance.Query, error) {
	q := compliance.Query{Person: b.Person, Department: b.Department, Text: b.Text, Kinds: b.Kinds}
	from, err := parseDay(b.From)
	if err != nil {
		return q, err
	}
	to, err := parseDay(b.To)
	if err != nil {
		return q, err
	}
	if !from.IsZero() {
		q.From = &from
	}
	if !to.IsZero() {
		end := to.AddDate(0, 0, 1) // the last day counts whole
		q.To = &end
	}
	return q, nil
}

// guardQuery answers 403 and reports false when the query reaches into a private department without an access; when
// it passes, it returns the query with what the guard took out of it (the departments and chats the caller may not read).
func (h *Handler) guardQuery(w http.ResponseWriter, r *http.Request, q compliance.Query, via string) (compliance.Query, bool) {
	q.Via = via
	if h.Env.GuardQuery == nil {
		return q, true
	}
	q, err := h.Env.GuardQuery(r, q)
	if err != nil {
		writeJSON(w, http.StatusForbidden, map[string]string{"error": err.Error()})
		return q, false
	}
	q.Via = via
	return q, true
}

func (h *Handler) complianceFail(w http.ResponseWriter, err error) {
	if errors.Is(err, compliance.ErrTooLarge) {
		h.fail(w, ErrTooLarge)
		return
	}
	h.fail(w, err)
}

func queryDetails(b complianceBody) map[string]any {
	return map[string]any{"person": b.Person, "department": b.Department, "from": b.From, "to": b.To, "text": b.Text, "kinds": b.Kinds}
}

func (h *Handler) complianceSearch(w http.ResponseWriter, r *http.Request) {
	var body complianceBody
	if err := h.Env.Decode(w, r, &body); err != nil {
		return
	}
	q, err := body.query()
	if err != nil {
		h.fail(w, err)
		return
	}
	q, ok := h.guardQuery(w, r, q, "compliance.search")
	if !ok {
		return
	}
	sum, err := h.Compliance.Search(r.Context(), h.Env.Org(r), q)
	if err != nil {
		h.complianceFail(w, err)
		return
	}
	d := queryDetails(body)
	d["counts"] = sum.Counts
	h.audit(r, "compliance.searched", "org", h.Env.Org(r), d)
	writeJSON(w, http.StatusOK, sum)
}

func (h *Handler) complianceExport(w http.ResponseWriter, r *http.Request) {
	var body complianceBody
	if err := h.Env.Decode(w, r, &body); err != nil {
		return
	}
	q, err := body.query()
	if err != nil {
		h.fail(w, err)
		return
	}
	q, ok := h.guardQuery(w, r, q, "compliance.export")
	if !ok {
		return
	}
	org := h.Env.Org(r)
	var buf bytes.Buffer
	m, err := h.Compliance.Export(r.Context(), org, h.Env.Actor(r), q, &buf)
	if err != nil {
		h.complianceFail(w, err)
		return
	}
	// who exported what and when: written before the file leaves
	d := m.Audit()
	d["query"] = queryDetails(body)
	h.audit(r, "compliance.exported", "org", org, d)
	w.Header().Set("Content-Type", "application/zip")
	w.Header().Set("Content-Disposition", `attachment; filename="cumplimiento-`+m.GeneratedAt.Format("20060102T150405Z")+`.zip"`)
	w.Header().Set("Content-Length", strconv.Itoa(buf.Len()))
	w.Header().Set("Cache-Control", "no-store")
	w.WriteHeader(http.StatusOK)
	_, _ = w.Write(buf.Bytes())
}
