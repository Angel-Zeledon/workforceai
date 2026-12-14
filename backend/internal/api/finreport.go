package api

import (
	"encoding/base64"
	"encoding/json"
	"errors"
	"io"
	"net/http"
	"net/url"
	"strings"

	"github.com/go-chi/chi/v5"

	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/bankstmt"
	"aiworkforce/backend/internal/doctemplate"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/finreport"
	"aiworkforce/backend/internal/recon"
	"aiworkforce/backend/internal/reconreview"
)

const finReportBodyLimit = 160 << 20

// Finance files computed in code (internal/finreport), reviewed by people (internal/reconreview).
//
//	POST   /finance/report                          multipart: kind, args (JSON), mappings (JSON), office?, account?, template?,
//	                                                save? ("1": keep the reconciliation for review), title?, and the files
//	GET    /finance/bank-mappings?office=           the column mappings remembered for a department
//	PUT    /finance/bank-mappings/{account}?office=&role=   {mapping}
//	DELETE /finance/bank-mappings/{account}?office=&role=
//	GET    /finance/reviews?office=                 reconciliations kept for review
//	GET    /finance/reviews/{id}                    suggestions with their reasons, matched, unmatched, totals
//	POST   /finance/reviews/{id}/decisions          {confirm:[pair], reject:[pair]}  in batch, audited
//	GET    /finance/reviews/{id}/export?template=   the .xlsx again with the decisions (in the department's template if it has one)
//
// A person enters a department's data only if the offices model lets them in (the same rule as «Mi departamento»).
// 200 {code:"needs_mapping", role, headers, preview} asks for the columns once; 400 invalid; 413 too_large; 404 not found.

// finOffice normalizes a department id: General is stored as "".
func finOffice(id string) string {
	id = strings.TrimSpace(id)
	if id == "general" {
		return ""
	}
	return id
}

// finEnter checks that the person may enter the department; with no office it only needs a signed-in person.
func (s *server) finEnter(w http.ResponseWriter, r *http.Request, office string) bool {
	if strings.TrimSpace(office) == "" {
		return true
	}
	if s.Offices == nil {
		return true
	}
	m, err := s.Offices.Model(r.Context(), s.org(r))
	if err != nil {
		s.fail(w, err)
		return false
	}
	o := finOffice(office)
	id := o
	if o == "" {
		id = "general"
	}
	if _, ok := m.Office(id); !ok || !m.CanEnter(s.viewer(r), id) {
		s.fail(w, domain.ErrNotFound)
		return false
	}
	return true
}

func (s *server) finAudit(r *http.Request, action, entity, id string, d map[string]any) {
	if s.Rec != nil {
		s.Rec.Audit(r.Context(), domain.AuditLog{Actor: s.actor(r), Action: action, Entity: entity, EntityID: id, Details: d})
	}
}

func (s *server) postFinanceReport(w http.ResponseWriter, r *http.Request) {
	r.Body = http.MaxBytesReader(w, r.Body, finReportBodyLimit)
	if err := r.ParseMultipartForm(32 << 20); err != nil {
		var mbe *http.MaxBytesError
		if errors.As(err, &mbe) {
			codeErr(w, http.StatusRequestEntityTooLarge, "too_large", "the files exceed the upload limit")
			return
		}
		s.fail(w, errors.Join(domain.ErrInvalid, err))
		return
	}
	office := r.FormValue("office")
	if !s.finEnter(w, r, office) {
		return
	}
	req := finreport.Request{Kind: strings.ToLower(r.FormValue("kind")), Args: map[string]any{}, Mappings: map[string]bankstmt.Mapping{}}
	if v := r.FormValue("args"); v != "" && json.Unmarshal([]byte(v), &req.Args) != nil {
		s.fail(w, domain.ErrInvalid)
		return
	}
	explicit := map[string]bankstmt.Mapping{}
	if v := r.FormValue("mappings"); v != "" && json.Unmarshal([]byte(v), &explicit) != nil {
		s.fail(w, domain.ErrInvalid)
		return
	}
	account := strings.TrimSpace(r.FormValue("account"))
	org, off := s.org(r), finOffice(office)
	for role, m := range explicit {
		req.Mappings[role] = m
	}
	if len(explicit) == 0 && s.FinMappings != nil && account != "" && strings.TrimSpace(office) != "" {
		for _, role := range []string{"bank", "ledger"} {
			if m, ok := s.FinMappings.Get(r.Context(), org, off, account, role); ok {
				req.Mappings[role] = m
			}
		}
	}
	if r.MultipartForm != nil {
		for field, hs := range r.MultipartForm.File {
			for _, h := range hs {
				f, err := h.Open()
				if err != nil {
					s.fail(w, domain.ErrInvalid)
					return
				}
				b, rerr := io.ReadAll(io.LimitReader(f, finReportBodyLimit))
				f.Close()
				if rerr != nil {
					s.fail(w, domain.ErrInvalid)
					return
				}
				role := strings.ToLower(field)
				if role == "file" || role == "files" {
					role = ""
				}
				req.Sources = append(req.Sources, finreport.Source{Name: h.Filename, Role: role, Data: b})
			}
		}
	}
	out, err := finreport.Build(req)
	var nm *finreport.NeedsMappingError
	switch {
	case errors.As(err, &nm):
		head := nm.Guess.Headers
		if len(head) == 0 && len(nm.Guess.Preview) > 0 {
			head = nm.Guess.Preview[0]
		}
		writeJSON(w, http.StatusOK, map[string]any{"code": "needs_mapping", "role": nm.Role, "headers": head, "preview": nm.Guess.Preview})
		return
	case errors.Is(err, finreport.ErrInvalid):
		codeErr(w, http.StatusBadRequest, "invalid", strings.TrimPrefix(err.Error(), finreport.ErrInvalid.Error()+": "))
		return
	case err != nil:
		s.fail(w, err)
		return
	}
	resp := map[string]any{"summary": out.Summary, "data": out.Data, "warnings": out.Warnings, "pending": out.Pending, "mapping_used": out.MappingUsed}
	// the mapping the person just confirmed is remembered for that bank account
	if len(explicit) > 0 && s.FinMappings != nil && account != "" && strings.TrimSpace(office) != "" {
		for role := range explicit {
			if m, ok := out.MappingUsed[role]; ok {
				_ = s.FinMappings.Put(r.Context(), org, off, account, role, s.actor(r), m)
			}
		}
	}
	if out.Recon != nil {
		if note := s.fillReconTemplate(r, &out, off, r.FormValue("template"), strings.TrimSpace(office) != ""); note != "" {
			resp["template_note"] = note
		}
		if r.FormValue("save") == "1" && s.ReconReviews != nil && strings.TrimSpace(office) != "" {
			rv, err := s.ReconReviews.Create(r.Context(), org, officeKey(off), s.actor(r), r.FormValue("title"), *out.Recon)
			switch {
			case errors.Is(err, reconreview.ErrInvalid):
				resp["review_note"] = strings.TrimPrefix(err.Error(), reconreview.ErrInvalid.Error()+": ")
			case err != nil:
				s.fail(w, err)
				return
			default:
				resp["review_id"] = rv.ID
				s.finAudit(r, "recon_review.created", "recon_review", rv.ID, map[string]any{"office": rv.OfficeID, "pending": out.Pending})
			}
		}
	}
	files := make([]map[string]any, 0, len(out.Files))
	for _, f := range out.Files {
		files = append(files, map[string]any{"name": f.Name, "content_base64": base64.StdEncoding.EncodeToString(f.Data)})
	}
	resp["files"] = files
	writeJSON(w, http.StatusOK, resp)
}

// officeKey is the department id the review is stored under ("general" for the company's own office).
func officeKey(off string) string {
	if off == "" {
		return "general"
	}
	return off
}

// fillReconTemplate puts the reconciliation into the department's own Excel («Mi plantilla») when it has one mapped: the
// one named by the person, or the one of the deliverable "conciliacion". Without a template the standard workbook stays.
func (s *server) fillReconTemplate(r *http.Request, out *finreport.Output, office, selector string, hasOffice bool) string {
	if s.DocTemplates == nil || out.Recon == nil || len(out.Files) == 0 || !hasOffice {
		return ""
	}
	sel, explicit := strings.TrimSpace(selector), true
	if sel == "" {
		sel, explicit = "conciliacion", false
	}
	data, note, err := s.fillReconWith(r, out.Recon, office, sel)
	if err != nil {
		if explicit {
			return "No se pudo usar la plantilla: " + err.Error()
		}
		return ""
	}
	out.Files[0].Data = data
	return note
}

func (s *server) fillReconWith(r *http.Request, res *recon.Result, office, sel string) ([]byte, string, error) {
	vals, tabs := res.Tables()
	person := ""
	if s.AuthEnabled {
		person = s.viewer(r).UserID
	}
	fr, err := s.DocTemplates.Fill(r.Context(), s.org(r), office, person, sel, doctemplate.FillInput{Values: vals, Tables: tabs})
	if err != nil {
		return nil, "", err
	}
	if fr.Data == nil || fr.Report.Errors() > 0 || fr.Template.Format != doctemplate.FormatXLSX {
		return nil, "", errors.New(fr.Report.Summary())
	}
	return fr.Data, "Entregado en tu plantilla «" + fr.Template.Name + "».", nil
}

// ---- bank mappings ----

func (s *server) listBankMappings(w http.ResponseWriter, r *http.Request) {
	office := r.URL.Query().Get("office")
	if !s.finEnter(w, r, office) {
		return
	}
	l, err := s.FinMappings.List(r.Context(), s.org(r), finOffice(office))
	if err != nil {
		s.fail(w, err)
		return
	}
	if l == nil {
		l = []finreport.SavedMapping{}
	}
	writeJSON(w, http.StatusOK, map[string]any{"mappings": l})
}

func finRole(r *http.Request) (string, bool) {
	role := r.URL.Query().Get("role")
	return role, role == "bank" || role == "ledger"
}

func (s *server) putBankMapping(w http.ResponseWriter, r *http.Request) {
	office := r.URL.Query().Get("office")
	account := strings.TrimSpace(chi.URLParam(r, "account"))
	role, ok := finRole(r)
	var b struct {
		Mapping bankstmt.Mapping `json:"mapping"`
	}
	if err := s.decode(w, r, &b); err != nil {
		s.fail(w, err)
		return
	}
	if !s.finEnter(w, r, office) {
		return
	}
	if !ok || account == "" || len(account) > 80 || len(b.Mapping.Cols) == 0 {
		codeErr(w, http.StatusBadRequest, "invalid", "indica la cuenta, el rol (bank o ledger) y las columnas")
		return
	}
	_, hasDate := b.Mapping.Cols["date"]
	_, hasAmt := b.Mapping.Cols["amount"]
	_, hasDeb := b.Mapping.Cols["debit"]
	_, hasCre := b.Mapping.Cols["credit"]
	if !hasDate || !(hasAmt || (hasDeb && hasCre)) {
		codeErr(w, http.StatusBadRequest, "invalid", "hacen falta al menos la fecha y el importe (o cargos y abonos)")
		return
	}
	if err := s.FinMappings.Put(r.Context(), s.org(r), finOffice(office), account, role, s.actor(r), b.Mapping); err != nil {
		s.fail(w, err)
		return
	}
	s.finAudit(r, "bank_mapping.saved", "bank_mapping", account, map[string]any{"office": finOffice(office), "role": role})
	writeJSON(w, http.StatusOK, finreport.SavedMapping{Account: account, Role: role, Mapping: b.Mapping})
}

func (s *server) deleteBankMapping(w http.ResponseWriter, r *http.Request) {
	office := r.URL.Query().Get("office")
	role, ok := finRole(r)
	if !s.finEnter(w, r, office) {
		return
	}
	if !ok {
		codeErr(w, http.StatusBadRequest, "invalid", "indica el rol (bank o ledger)")
		return
	}
	account := chi.URLParam(r, "account")
	if err := s.FinMappings.Delete(r.Context(), s.org(r), finOffice(office), account, role); err != nil {
		s.fail(w, err)
		return
	}
	s.finAudit(r, "bank_mapping.deleted", "bank_mapping", account, map[string]any{"office": finOffice(office), "role": role})
	writeJSON(w, http.StatusOK, map[string]any{"ok": true})
}

// ---- reviews ----

type itemView struct {
	ID     string  `json:"id"`
	Source string  `json:"source"`
	Date   string  `json:"date"`
	Amount float64 `json:"amount"`
	Ref    string  `json:"ref"`
	Text   string  `json:"text"`
}

type pairView struct {
	ID         string     `json:"id"`
	Layer      string     `json:"layer"`
	A          []itemView `json:"a"`
	B          []itemView `json:"b"`
	Diff       float64    `json:"diff"`
	Days       int        `json:"days"`
	Reason     string     `json:"reason"` // Spanish; the screens word ReasonCode
	ReasonCode string     `json:"reason_code,omitempty"`
	ReasonArgs []string   `json:"reason_args,omitempty"`
	ConfirmBy  string     `json:"confirmed_by,omitempty"`
}

type restView struct {
	itemView
	Code   string   `json:"code"`
	Reason string   `json:"reason"` // Spanish; the screens word Code with Args
	Args   []string `json:"args,omitempty"`
}

func reviewView(rv reconreview.Review) map[string]any {
	res := &rv.Result
	item := func(side string, ids []string) []itemView {
		out := make([]itemView, 0, len(ids))
		for _, id := range ids {
			it, _ := res.Item(side, id)
			out = append(out, itemView{ID: it.ID, Source: it.Source, Date: it.Date, Amount: float64(it.Amount) / 100, Ref: it.Ref, Text: it.Text})
		}
		return out
	}
	pairs := func(ps []recon.Pair) []pairView {
		out := make([]pairView, 0, len(ps))
		for _, p := range ps {
			out = append(out, pairView{ID: p.ID, Layer: p.Layer, A: item("A", p.A), B: item("B", p.B), Diff: float64(p.Diff) / 100, Days: p.DateDiff, Reason: p.Reason, ReasonCode: p.ReasonCode, ReasonArgs: p.ReasonArgs, ConfirmBy: p.ConfirmBy})
		}
		return out
	}
	rest := func(us []recon.Unmatched) []restView {
		out := make([]restView, 0, len(us))
		for _, u := range us {
			out = append(out, restView{itemView{u.Item.ID, u.Item.Source, u.Item.Date, float64(u.Item.Amount) / 100, u.Item.Ref, u.Item.Text}, u.Code, u.Reason, u.Args})
		}
		return out
	}
	t := res.Totals()
	return map[string]any{
		"id": rv.ID, "office_id": rv.OfficeID, "title": rv.Title, "created_by": rv.CreatedBy, "created_at": rv.CreatedAt, "updated_at": rv.UpdatedAt,
		"label_a": res.Opt.LabelA, "label_b": res.Opt.LabelB,
		"suggested": pairs(res.Suggested), "matched": pairs(res.Matched), "unmatched_a": rest(res.UnmatchedA), "unmatched_b": rest(res.UnmatchedB),
		"decisions": rv.Decisions, "warnings": res.Warnings,
		"totals": map[string]any{"sum_a": float64(t.SumA) / 100, "sum_b": float64(t.SumB) / 100, "pending_difference": float64(t.PendingDifference) / 100, "parts_add_up": t.Check,
			"matched": len(res.Matched), "suggested": len(res.Suggested), "unmatched_a": t.UnmatchedCountA, "unmatched_b": t.UnmatchedCountB},
	}
}

// reviewOf loads a review and checks that the person may enter its department (another department's is «not found»).
func (s *server) reviewOf(w http.ResponseWriter, r *http.Request) (reconreview.Review, bool) {
	rv, err := s.ReconReviews.Get(r.Context(), s.org(r), chi.URLParam(r, "id"))
	if err != nil {
		if errors.Is(err, reconreview.ErrNotFound) {
			err = domain.ErrNotFound
		}
		s.fail(w, err)
		return reconreview.Review{}, false
	}
	if !s.finEnter(w, r, rv.OfficeID) {
		return reconreview.Review{}, false
	}
	return rv, true
}

func (s *server) listReviews(w http.ResponseWriter, r *http.Request) {
	office := r.URL.Query().Get("office")
	if !s.finEnter(w, r, office) || strings.TrimSpace(office) == "" {
		if strings.TrimSpace(office) == "" {
			codeErr(w, http.StatusBadRequest, "invalid", "indica el departamento")
		}
		return
	}
	l, err := s.ReconReviews.List(r.Context(), s.org(r), officeKey(finOffice(office)), 50)
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"reviews": l})
}

func (s *server) getReview(w http.ResponseWriter, r *http.Request) {
	if rv, ok := s.reviewOf(w, r); ok {
		writeJSON(w, http.StatusOK, reviewView(rv))
	}
}

func (s *server) decideReview(w http.ResponseWriter, r *http.Request) {
	rv, ok := s.reviewOf(w, r)
	if !ok {
		return
	}
	var b struct {
		Confirm []string `json:"confirm"`
		Reject  []string `json:"reject"`
	}
	if err := s.decode(w, r, &b); err != nil {
		s.fail(w, err)
		return
	}
	after, out, err := s.ReconReviews.Decide(r.Context(), s.org(r), rv.ID, s.actor(r), b.Confirm, b.Reject)
	switch {
	case errors.Is(err, reconreview.ErrInvalid):
		codeErr(w, http.StatusBadRequest, "invalid", strings.TrimPrefix(err.Error(), reconreview.ErrInvalid.Error()+": "))
		return
	case errors.Is(err, reconreview.ErrConflict):
		codeErr(w, http.StatusConflict, "conflict", "otra persona cambió esta conciliación: vuelve a abrirla")
		return
	case err != nil:
		s.fail(w, err)
		return
	}
	if out.Confirmed+out.Rejected > 0 {
		s.finAudit(r, "recon_review.decided", "recon_review", rv.ID, map[string]any{"office": rv.OfficeID, "confirmed": out.Confirmed, "rejected": out.Rejected, "skipped": len(out.Skipped), "pending_left": len(after.Result.Suggested)})
	}
	writeJSON(w, http.StatusOK, map[string]any{"outcome": out, "review": reviewView(after)})
}

func (s *server) exportReview(w http.ResponseWriter, r *http.Request) {
	rv, ok := s.reviewOf(w, r)
	if !ok {
		return
	}
	var data []byte
	sel := strings.TrimSpace(r.URL.Query().Get("template"))
	if s.DocTemplates != nil {
		useSel, explicit := sel, true
		if useSel == "" {
			useSel, explicit = "conciliacion", false
		}
		off := rv.OfficeID
		if off == "general" {
			off = ""
		}
		if b, _, err := s.fillReconWith(r, &rv.Result, off, useSel); err == nil {
			data = b
		} else if explicit {
			codeErr(w, http.StatusBadRequest, "invalid", "No se pudo usar la plantilla: "+err.Error())
			return
		}
	}
	if data == nil {
		doc := rv.Result.Workbook(recon.Layout{})
		b, err := finreport.Render(doc)
		if err != nil {
			s.fail(w, err)
			return
		}
		data = b
	}
	s.finAudit(r, "recon_review.exported", "recon_review", rv.ID, map[string]any{"office": rv.OfficeID, "pending": len(rv.Result.Suggested)})
	w.Header().Set("Content-Type", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
	w.Header().Set("Content-Disposition", `attachment; filename="`+url.PathEscape("conciliacion-"+rv.ID)+`.xlsx"`)
	_, _ = w.Write(data)
}

func (s *server) mountFinReport(r chi.Router) {
	read := s.can(auth.PermApprovalsRead)
	r.With(read).Post("/finance/report", s.postFinanceReport)
	if s.FinMappings != nil {
		r.With(read).Get("/finance/bank-mappings", s.listBankMappings)
		r.With(read).Put("/finance/bank-mappings/{account}", s.putBankMapping)
		r.With(read).Delete("/finance/bank-mappings/{account}", s.deleteBankMapping)
	}
	if s.ReconReviews != nil {
		r.With(read).Get("/finance/reviews", s.listReviews)
		r.With(read).Get("/finance/reviews/{id}", s.getReview)
		r.With(read).Post("/finance/reviews/{id}/decisions", s.decideReview)
		r.With(read).Get("/finance/reviews/{id}/export", s.exportReview)
	}
}
