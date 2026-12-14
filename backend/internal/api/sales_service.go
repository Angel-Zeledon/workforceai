package api

import (
	"encoding/base64"
	"encoding/json"
	"errors"
	"io"
	"net/http"
	"strings"
	"time"

	"github.com/go-chi/chi/v5"

	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/cases"
	"aiworkforce/backend/internal/consumer"
	"aiworkforce/backend/internal/crmsync"
	"aiworkforce/backend/internal/doctemplate"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/erpprofiles"
	"aiworkforce/backend/internal/handoffs"
	"aiworkforce/backend/internal/kb"
	"aiworkforce/backend/internal/offices"
	"aiworkforce/backend/internal/pricelist"
	"aiworkforce/backend/internal/salesops"
	"aiworkforce/backend/internal/sdoc"
	"aiworkforce/backend/internal/tickets"
)

// SalesHub groups the services of Sales and Customer Service (ventas-y-servicio.md, C2 to C19). Any may be nil: its routes stay off.
type SalesHub struct {
	Prices     *pricelist.Service
	CRM        *crmsync.Service
	Cases      *cases.Service
	KB         *kb.Service
	Complaints *consumer.Service
	Ops        *salesops.Service
	// Templates (optional): «Mi plantilla». The quote and the forecast leave in the department's own Excel or Word when
	// one is mapped for them (sales_templates.go).
	Templates *doctemplate.Service
}

// Routes of Sales and Customer Service. Everything is per department (office_id; General when empty); a person who is
// not in that department, and does not lead it or hold the direction, gets «not found» as if it did not exist.
//
//	Price lists   GET/POST /sales/pricelists · POST /sales/pricelists/quote
//	CRM           GET /sales/crm/profiles · GET/PUT /sales/crm/settings · GET/POST /sales/crm/changes ·
//	              POST /sales/crm/changes/{id}/decision · POST /sales/crm/changes/batch · POST /sales/crm/review
//	Cases         GET/POST /sales/cases · GET /sales/cases/{id} · POST /sales/cases/{id}/messages|status|assign|human|survey ·
//	              POST /sales/cases/import · GET /sales/cases/alerts · GET/PUT /sales/sla · POST /sales/surveys/{id}/answer ·
//	              GET /sales/detractors · POST /sales/detractors/{id}/close · GET /sales/scores
//	Knowledge     POST /sales/kb/import · GET/POST /sales/kb/articles · POST /sales/kb/articles/{id}/decision ·
//	              GET /sales/kb/search · GET /sales/kb/misses
//	Handoffs      GET /sales/handoffs/presets · POST /sales/handoffs/install
//	Complaints    GET/POST /sales/complaints · POST /sales/complaints/{id}/... · GET /sales/complaints/upcoming
//	Renewals      POST /sales/renewals/import · GET /sales/renewals/calendar · POST /sales/renewals/plans · POST /sales/renewals/plans/{id}/approve
//	Forecast      PUT /sales/forecast/config · POST /sales/forecast/load
func (s *server) mountSales(r chi.Router) {
	h := s.Sales
	if h == nil || s.Offices == nil {
		return
	}
	read := s.can(auth.PermRequestsRead)
	if h.Prices != nil {
		r.With(read).Get("/sales/pricelists", s.slPriceLists)
		r.With(read).Post("/sales/pricelists", s.slPriceImport)
		r.With(read).Post("/sales/pricelists/quote", s.slQuote)
	}
	if h.CRM != nil {
		r.With(read).Get("/sales/crm/profiles", s.slCRMProfiles)
		r.With(read).Get("/sales/crm/settings", s.slCRMSettings)
		r.With(read).Put("/sales/crm/settings", s.slCRMSettingsPut)
		r.With(read).Get("/sales/crm/changes", s.slCRMChanges)
		r.With(read).Post("/sales/crm/changes", s.slCRMPropose)
		r.With(read).Post("/sales/crm/changes/batch", s.slCRMBatch)
		r.With(read).Post("/sales/crm/changes/{id}/decision", s.slCRMDecide)
		r.With(read).Post("/sales/crm/review", s.slCRMReview)
	}
	if h.Cases != nil {
		r.With(read).Get("/sales/cases", s.slCases)
		r.With(read).Post("/sales/cases", s.slCaseOpen)
		r.With(read).Post("/sales/cases/import", s.slCaseImport)
		r.With(read).Get("/sales/cases/alerts", s.slAlerts)
		r.With(read).Get("/sales/cases/{id}", s.slCaseGet)
		r.With(read).Post("/sales/cases/{id}/messages", s.slCaseSay)
		r.With(read).Post("/sales/cases/{id}/status", s.slCaseStatus)
		r.With(read).Post("/sales/cases/{id}/assign", s.slCaseAssign)
		r.With(read).Post("/sales/cases/{id}/human", s.slCaseHuman)
		r.With(read).Post("/sales/cases/{id}/survey", s.slSurveyAsk)
		r.With(read).Post("/sales/surveys/{id}/answer", s.slSurveyAnswer)
		r.With(read).Get("/sales/detractors", s.slDetractors)
		r.With(read).Post("/sales/detractors/{id}/close", s.slDetractorClose)
		r.With(read).Get("/sales/scores", s.slScores)
		r.With(read).Get("/sales/sla", s.slSLAGet)
		r.With(read).Put("/sales/sla", s.slSLAPut)
	}
	if h.KB != nil {
		r.With(read).Post("/sales/kb/import", s.slKBImport)
		r.With(read).Get("/sales/kb/articles", s.slKBList)
		r.With(read).Post("/sales/kb/articles", s.slKBWrite)
		r.With(read).Post("/sales/kb/articles/{id}/decision", s.slKBDecide)
		r.With(read).Get("/sales/kb/search", s.slKBSearch)
		r.With(read).Get("/sales/kb/misses", s.slKBMisses)
	}
	if s.Xreq != nil {
		r.With(read).Get("/sales/handoffs/presets", s.slPresets)
		r.With(read).Post("/sales/handoffs/install", s.slInstall)
	}
	if h.Complaints != nil {
		r.With(read).Get("/sales/complaints", s.slComplaints)
		r.With(read).Post("/sales/complaints", s.slComplaintNew)
		r.With(read).Get("/sales/complaints/upcoming", s.slComplaintUpcoming)
		r.With(read).Post("/sales/complaints/{id}/{op}", s.slComplaintOp)
	}
	if h.Ops != nil {
		r.With(read).Post("/sales/renewals/import", s.slRenewImport)
		r.With(read).Get("/sales/renewals/calendar", s.slRenewCalendar)
		r.With(read).Post("/sales/renewals/plans", s.slRenewPlan)
		r.With(read).Post("/sales/renewals/plans/{id}/approve", s.slRenewApprove)
		r.With(read).Put("/sales/forecast/config", s.slForecastConfig)
		r.With(read).Post("/sales/forecast/load", s.slForecastLoad)
	}
}

// ---- common ----

func (s *server) slFail(w http.ResponseWriter, err error) {
	var e *sdoc.Error
	if errors.As(err, &e) {
		status := http.StatusBadRequest
		switch {
		case errors.Is(e.Kind, domain.ErrNotFound):
			status = http.StatusNotFound
		case errors.Is(e.Kind, domain.ErrForbidden):
			status = http.StatusForbidden
		case errors.Is(e.Kind, domain.ErrConflict):
			status = http.StatusConflict
		}
		codeErr(w, status, e.Code, e.Msg)
		return
	}
	s.fail(w, err)
}

func (s *server) slBody(w http.ResponseWriter, r *http.Request, v any) bool {
	data, err := io.ReadAll(http.MaxBytesReader(w, r.Body, 24<<20))
	if err != nil {
		codeErr(w, http.StatusRequestEntityTooLarge, "too_large", "El archivo es demasiado grande. Divídelo en partes.")
		return false
	}
	if len(data) > 0 {
		if err := json.Unmarshal(data, v); err != nil {
			codeErr(w, http.StatusBadRequest, "invalid", "No pude leer lo que mandaste. Revisa los datos e inténtalo de nuevo.")
			return false
		}
	}
	return true
}

type slFile struct {
	FileName string `json:"file_name"`
	Data     string `json:"data_base64"` // the file as the person picked it (CSV or Excel)
	Text     string `json:"text"`        // or the text of a CSV
}

func (f slFile) bytes() ([]byte, error) {
	if f.Data != "" {
		return base64.StdEncoding.DecodeString(f.Data)
	}
	return []byte(f.Text), nil
}

// slOffice resolves the department of the request and checks the caller. manage: leader (or the direction) only.
// A department the caller cannot see answers 404, never 403, so its existence is not revealed.
func (s *server) slOffice(w http.ResponseWriter, r *http.Request, office string, manage bool) (xreqWho, string, bool) {
	who, err := s.xreqWho(r)
	if err != nil {
		s.fail(w, err)
		return who, "", false
	}
	office = normOffice(office)
	if _, ok := who.m.Office(office); !ok || !who.seesQueue(office) && !who.manages(office) {
		codeErr(w, http.StatusNotFound, "not_found", "Ese departamento no existe.")
		return who, "", false
	}
	if manage && !who.manages(office) {
		codeErr(w, http.StatusForbidden, "forbidden", "Solo quien lidera el departamento puede hacer esto.")
		return who, "", false
	}
	return who, office, true
}

func qOffice(r *http.Request) string { return r.URL.Query().Get("office_id") }

func (s *server) slActor(r *http.Request) string {
	if u := s.viewer(r).UserID; u != "" {
		return u
	}
	return "demo"
}

// slRole: Legal and Finance approvals of a complaint. The leader of a department named like it, or the function.
func (s *server) slRole(r *http.Request, who xreqWho, role string) bool {
	if s.AuthEnabled {
		if p, ok := auth.PrincipalFrom(r.Context()); ok {
			if role == "legal" && p.HasFunction(auth.FuncCompliance) || role == "finance" && p.HasFunction(auth.FuncFinance) {
				return true
			}
		}
	} else {
		return true
	}
	words := map[string][]string{"legal": {"legal", "jurídic", "juridic"}, "finance": {"financ", "contab", "tesorer"}}[role]
	for _, o := range who.m.Offices() {
		name := strings.ToLower(o.Name)
		for _, w := range words {
			if strings.Contains(name, w) && who.m.IsLead(who.user, o.ID) {
				return true
			}
		}
	}
	return false
}

// ---- price lists (C2) ----

func (s *server) slPriceLists(w http.ResponseWriter, r *http.Request) {
	_, office, ok := s.slOffice(w, r, qOffice(r), false)
	if !ok {
		return
	}
	out, err := s.Sales.Prices.Lists(r.Context(), s.org(r), office)
	if err != nil {
		s.slFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, out)
}

func (s *server) slPriceImport(w http.ResponseWriter, r *http.Request) {
	var in struct {
		OfficeID string `json:"office_id"`
		Name     string `json:"name"`
		slFile
	}
	if !s.slBody(w, r, &in) {
		return
	}
	_, office, ok := s.slOffice(w, r, in.OfficeID, true)
	if !ok {
		return
	}
	data, err := in.bytes()
	if err != nil {
		codeErr(w, http.StatusBadRequest, "invalid", "No pude leer el archivo.")
		return
	}
	l, err := s.Sales.Prices.Import(r.Context(), s.org(r), office, s.slActor(r), in.Name, in.FileName, data)
	if err != nil {
		s.slFail(w, err)
		return
	}
	writeJSON(w, http.StatusCreated, l.Summary())
}

func (s *server) slQuote(w http.ResponseWriter, r *http.Request) {
	var in struct {
		OfficeID string           `json:"office_id"`
		Customer string           `json:"customer"`
		Segment  string           `json:"segment"`
		Day      string           `json:"day"`
		Format   string           `json:"format"` // "file": the quote as a file, in the department's template when it has one
		Lines    []pricelist.Line `json:"lines"`
	}
	if !s.slBody(w, r, &in) {
		return
	}
	_, office, ok := s.slOffice(w, r, in.OfficeID, false)
	if !ok {
		return
	}
	q, err := s.Sales.Prices.Quote(r.Context(), s.org(r), office, pricelist.Customer{Name: in.Customer, Segment: in.Segment}, in.Day, in.Lines)
	if err != nil {
		s.slFail(w, err)
		return
	}
	if in.Format == "file" {
		for _, l := range q {
			if l.Blocked() {
				codeErr(w, http.StatusConflict, "quote_blocked", "No se puede armar la cotización: hay precios que no se pueden usar ("+l.SKU+": "+l.Message+"). Corrígelos primero.")
				return
			}
		}
		day := in.Day
		if day == "" {
			day = time.Now().Format("2006-01-02")
		}
		cur := ""
		if len(q) > 0 {
			cur = q[0].Currency
		}
		if done, _ := s.slTemplated(w, r, office, selQuote, "cotizacion", quoteInput(in.Customer, day, cur, q)); done {
			return
		}
		b, err := defaultQuoteXLSX(in.Customer, day, q)
		if err != nil {
			s.fail(w, err)
			return
		}
		w.Header().Set("Content-Type", contentTypeOf("xlsx"))
		w.Header().Set("Content-Disposition", `attachment; filename="cotizacion.xlsx"`)
		_, _ = w.Write(b)
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"lines": q})
}

// ---- CRM (C3, C4) ----

func (s *server) slCRMProfiles(w http.ResponseWriter, r *http.Request) {
	var out []erpprofiles.Profile
	for _, p := range erpprofiles.List() {
		switch p.ID {
		case "salesforce", "hubspot", "dynamics365_sales", "zoho_crm", "pipedrive":
			out = append(out, p)
		}
	}
	writeJSON(w, http.StatusOK, map[string]any{"profiles": out, "default_allowed_fields": crmsync.DefaultAllowed})
}

func (s *server) slCRMSettings(w http.ResponseWriter, r *http.Request) {
	_, office, ok := s.slOffice(w, r, qOffice(r), false)
	if !ok {
		return
	}
	writeJSON(w, http.StatusOK, s.Sales.CRM.GetSettings(r.Context(), s.org(r), office))
}

func (s *server) slCRMSettingsPut(w http.ResponseWriter, r *http.Request) {
	var in crmsync.Settings
	if !s.slBody(w, r, &in) {
		return
	}
	_, office, ok := s.slOffice(w, r, in.OfficeID, true)
	if !ok {
		return
	}
	in.OfficeID = office
	out, err := s.Sales.CRM.SetSettings(r.Context(), s.org(r), s.slActor(r), in)
	if err != nil {
		s.slFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, out)
}

func (s *server) slCRMChanges(w http.ResponseWriter, r *http.Request) {
	_, office, ok := s.slOffice(w, r, qOffice(r), false)
	if !ok {
		return
	}
	out, err := s.Sales.CRM.List(r.Context(), s.org(r), office, r.URL.Query().Get("status"))
	if err != nil {
		s.slFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, out)
}

func (s *server) slCRMPropose(w http.ResponseWriter, r *http.Request) {
	var in struct {
		OfficeID string `json:"office_id"`
		crmsync.ProposeInput
	}
	if !s.slBody(w, r, &in) {
		return
	}
	_, office, ok := s.slOffice(w, r, in.OfficeID, false)
	if !ok {
		return
	}
	in.Source = s.slActor(r)
	c, err := s.Sales.CRM.Propose(r.Context(), s.org(r), office, in.ProposeInput)
	if err != nil {
		s.slFail(w, err)
		return
	}
	writeJSON(w, http.StatusCreated, c)
}

func (s *server) slCRMDecide(w http.ResponseWriter, r *http.Request) {
	var in struct {
		OfficeID string `json:"office_id"`
		Approve  bool   `json:"approve"`
	}
	if !s.slBody(w, r, &in) {
		return
	}
	who, office, ok := s.slOffice(w, r, in.OfficeID, false)
	if !ok {
		return
	}
	c, err := s.Sales.CRM.Decide(r.Context(), s.org(r), office, chi.URLParam(r, "id"), s.slActor(r), in.Approve, who.manages(office))
	if err != nil {
		s.slFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, c)
}

func (s *server) slCRMBatch(w http.ResponseWriter, r *http.Request) {
	var in struct {
		OfficeID string   `json:"office_id"`
		IDs      []string `json:"ids"`
		Approve  bool     `json:"approve"`
	}
	if !s.slBody(w, r, &in) {
		return
	}
	who, office, ok := s.slOffice(w, r, in.OfficeID, false)
	if !ok {
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"results": s.Sales.CRM.DecideBatch(r.Context(), s.org(r), office, s.slActor(r), in.IDs, in.Approve, who.manages(office))})
}

func (s *server) slCRMReview(w http.ResponseWriter, r *http.Request) {
	var in struct {
		OfficeID string        `json:"office_id"`
		Rules    crmsync.Rules `json:"rules"`
		Format   string        `json:"format"`
		slFile
	}
	if !s.slBody(w, r, &in) {
		return
	}
	_, office, ok := s.slOffice(w, r, in.OfficeID, true)
	if !ok {
		return
	}
	data, err := in.bytes()
	if err != nil {
		codeErr(w, http.StatusBadRequest, "invalid", "No pude leer el archivo.")
		return
	}
	recs, err := crmsync.ParseRecords(in.FileName, data)
	if err != nil {
		s.slFail(w, err)
		return
	}
	rv, err := s.Sales.CRM.Review(r.Context(), s.org(r), office, s.slActor(r), recs, in.Rules)
	if err != nil {
		s.slFail(w, err)
		return
	}
	if in.Format == "xlsx" {
		b, err := rv.XLSX()
		if err != nil {
			s.fail(w, err)
			return
		}
		w.Header().Set("Content-Type", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
		w.Header().Set("Content-Disposition", `attachment; filename="revision-pipeline.xlsx"`)
		_, _ = w.Write(b)
		return
	}
	writeJSON(w, http.StatusOK, rv)
}

// ---- cases (C5, C6, C18, C19) ----

func (s *server) slCases(w http.ResponseWriter, r *http.Request) {
	_, office, ok := s.slOffice(w, r, qOffice(r), false)
	if !ok {
		return
	}
	out, err := s.Sales.Cases.List(r.Context(), s.org(r), office, r.URL.Query().Get("status"))
	if err != nil {
		s.slFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, out)
}

func (s *server) slCaseOpen(w http.ResponseWriter, r *http.Request) {
	var in struct {
		OfficeID string `json:"office_id"`
		cases.OpenInput
	}
	if !s.slBody(w, r, &in) {
		return
	}
	_, office, ok := s.slOffice(w, r, in.OfficeID, false)
	if !ok {
		return
	}
	c, err := s.Sales.Cases.Open(r.Context(), s.org(r), office, s.slActor(r), in.OpenInput)
	if err != nil {
		s.slFail(w, err)
		return
	}
	writeJSON(w, http.StatusCreated, c)
}

func (s *server) slCaseImport(w http.ResponseWriter, r *http.Request) {
	var in struct {
		OfficeID string `json:"office_id"`
		slFile
	}
	if !s.slBody(w, r, &in) {
		return
	}
	_, office, ok := s.slOffice(w, r, in.OfficeID, true)
	if !ok {
		return
	}
	data, err := in.bytes()
	if err != nil {
		codeErr(w, http.StatusBadRequest, "invalid", "No pude leer el archivo.")
		return
	}
	rows, err := tickets.Parse(in.FileName, data)
	if err != nil {
		s.slFail(w, err)
		return
	}
	n := 0
	for _, t := range rows {
		_, err := s.Sales.Cases.ImportCase(r.Context(), s.org(r), office, s.slActor(r), cases.OpenInput{Channel: "import", Customer: t.Requester, Subject: t.Subject,
			Category: t.Category, Priority: strings.ToLower(t.Priority), Message: t.Body, ExternalID: t.ExternalID}, t.Resolved())
		if err == nil {
			n++
		}
	}
	writeJSON(w, http.StatusCreated, map[string]any{"imported": n, "rows": len(rows)})
}

func (s *server) slCaseGet(w http.ResponseWriter, r *http.Request) {
	_, office, ok := s.slOffice(w, r, qOffice(r), false)
	if !ok {
		return
	}
	c, err := s.Sales.Cases.Get(r.Context(), s.org(r), office, chi.URLParam(r, "id"))
	if err != nil {
		s.slFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, c)
}

func (s *server) slCaseSay(w http.ResponseWriter, r *http.Request) {
	var in struct {
		OfficeID string `json:"office_id"`
		From     string `json:"from"` // customer | agent | person
		Text     string `json:"text"`
	}
	if !s.slBody(w, r, &in) {
		return
	}
	_, office, ok := s.slOffice(w, r, in.OfficeID, false)
	if !ok {
		return
	}
	if in.From == "" {
		in.From = "person"
	}
	c, err := s.Sales.Cases.Say(r.Context(), s.org(r), office, chi.URLParam(r, "id"), s.slActor(r), in.From, in.Text)
	if err != nil {
		s.slFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, c)
}

func (s *server) slCaseStatus(w http.ResponseWriter, r *http.Request) {
	var in struct {
		OfficeID string `json:"office_id"`
		Status   string `json:"status"`
	}
	if !s.slBody(w, r, &in) {
		return
	}
	_, office, ok := s.slOffice(w, r, in.OfficeID, false)
	if !ok {
		return
	}
	c, err := s.Sales.Cases.SetStatus(r.Context(), s.org(r), office, chi.URLParam(r, "id"), s.slActor(r), in.Status)
	if err != nil {
		s.slFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, c)
}

func (s *server) slCaseAssign(w http.ResponseWriter, r *http.Request) {
	var in struct {
		OfficeID string `json:"office_id"`
		Owner    string `json:"owner_id"`
	}
	if !s.slBody(w, r, &in) {
		return
	}
	who, office, ok := s.slOffice(w, r, in.OfficeID, false)
	if !ok {
		return
	}
	if in.Owner != "" && in.Owner != who.user && !who.manages(office) {
		codeErr(w, http.StatusForbidden, "forbidden", "Solo quien lidera el departamento asigna casos a otras personas.")
		return
	}
	c, err := s.Sales.Cases.Assign(r.Context(), s.org(r), office, chi.URLParam(r, "id"), s.slActor(r), in.Owner)
	if err != nil {
		s.slFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, c)
}

// slCaseHuman is «Hablar con una persona».
func (s *server) slCaseHuman(w http.ResponseWriter, r *http.Request) {
	var in struct {
		OfficeID string `json:"office_id"`
		Reason   string `json:"reason"`
	}
	if !s.slBody(w, r, &in) {
		return
	}
	_, office, ok := s.slOffice(w, r, in.OfficeID, false)
	if !ok {
		return
	}
	c, err := s.Sales.Cases.RequestPerson(r.Context(), s.org(r), office, chi.URLParam(r, "id"), s.slActor(r), in.Reason)
	if err != nil {
		s.slFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, c)
}

func (s *server) slAlerts(w http.ResponseWriter, r *http.Request) {
	_, office, ok := s.slOffice(w, r, qOffice(r), false)
	if !ok {
		return
	}
	out, err := s.Sales.Cases.Sweep(r.Context(), s.org(r), office)
	if err != nil {
		s.slFail(w, err)
		return
	}
	if out == nil {
		out = []cases.Alert{}
	}
	writeJSON(w, http.StatusOK, out)
}

func (s *server) slSLAGet(w http.ResponseWriter, r *http.Request) {
	_, office, ok := s.slOffice(w, r, qOffice(r), false)
	if !ok {
		return
	}
	p := s.Sales.Cases.PolicyOf(r.Context(), s.org(r), office)
	writeJSON(w, http.StatusOK, map[string]any{"policy": p, "calendar": s.Sales.Cases.CalendarOf(r.Context(), s.org(r), office, p.CalendarID)})
}

func (s *server) slSLAPut(w http.ResponseWriter, r *http.Request) {
	var in struct {
		OfficeID string          `json:"office_id"`
		Policy   *cases.Policy   `json:"policy"`
		Calendar *cases.Calendar `json:"calendar"`
	}
	if !s.slBody(w, r, &in) {
		return
	}
	_, office, ok := s.slOffice(w, r, in.OfficeID, true)
	if !ok {
		return
	}
	if in.Calendar != nil {
		if _, err := s.Sales.Cases.SetCalendar(r.Context(), s.org(r), office, s.slActor(r), *in.Calendar); err != nil {
			s.slFail(w, err)
			return
		}
	}
	if in.Policy != nil {
		in.Policy.OfficeID = office
		if _, err := s.Sales.Cases.SetPolicy(r.Context(), s.org(r), s.slActor(r), *in.Policy); err != nil {
			s.slFail(w, err)
			return
		}
	}
	p := s.Sales.Cases.PolicyOf(r.Context(), s.org(r), office)
	writeJSON(w, http.StatusOK, map[string]any{"policy": p, "calendar": s.Sales.Cases.CalendarOf(r.Context(), s.org(r), office, p.CalendarID)})
}

func (s *server) slSurveyAsk(w http.ResponseWriter, r *http.Request) {
	var in struct {
		OfficeID string `json:"office_id"`
		Kind     string `json:"kind"`
	}
	if !s.slBody(w, r, &in) {
		return
	}
	_, office, ok := s.slOffice(w, r, in.OfficeID, false)
	if !ok {
		return
	}
	sv, err := s.Sales.Cases.Ask(r.Context(), s.org(r), office, chi.URLParam(r, "id"), in.Kind)
	if err != nil {
		s.slFail(w, err)
		return
	}
	writeJSON(w, http.StatusCreated, sv)
}

func (s *server) slSurveyAnswer(w http.ResponseWriter, r *http.Request) {
	var in struct {
		OfficeID string `json:"office_id"`
		Score    int    `json:"score"`
		Comment  string `json:"comment"`
	}
	if !s.slBody(w, r, &in) {
		return
	}
	who, office, ok := s.slOffice(w, r, in.OfficeID, false)
	if !ok {
		return
	}
	lead := ""
	if o, ok := who.m.Office(office); ok && len(o.Leads) > 0 {
		lead = o.Leads[0]
	}
	sv, err := s.Sales.Cases.Answer(r.Context(), s.org(r), office, chi.URLParam(r, "id"), in.Score, in.Comment, lead)
	if err != nil {
		s.slFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, sv)
}

func (s *server) slDetractors(w http.ResponseWriter, r *http.Request) {
	_, office, ok := s.slOffice(w, r, qOffice(r), false)
	if !ok {
		return
	}
	out, err := s.Sales.Cases.Detractors(r.Context(), s.org(r), office)
	if err != nil {
		s.slFail(w, err)
		return
	}
	if out == nil {
		out = []cases.Survey{}
	}
	writeJSON(w, http.StatusOK, out)
}

func (s *server) slDetractorClose(w http.ResponseWriter, r *http.Request) {
	var in struct {
		OfficeID string `json:"office_id"`
		Note     string `json:"note"`
	}
	if !s.slBody(w, r, &in) {
		return
	}
	_, office, ok := s.slOffice(w, r, in.OfficeID, false)
	if !ok {
		return
	}
	sv, err := s.Sales.Cases.CloseFollowUp(r.Context(), s.org(r), office, chi.URLParam(r, "id"), s.slActor(r), in.Note)
	if err != nil {
		s.slFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, sv)
}

func (s *server) slScores(w http.ResponseWriter, r *http.Request) {
	_, office, ok := s.slOffice(w, r, qOffice(r), false)
	if !ok {
		return
	}
	sc, err := s.Sales.Cases.Scores(r.Context(), s.org(r), office)
	if err != nil {
		s.slFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, sc)
}

// ---- knowledge base (C7) ----

func (s *server) slKBImport(w http.ResponseWriter, r *http.Request) {
	var in struct {
		OfficeID string `json:"office_id"`
		Macros   bool   `json:"macros"`
		slFile
	}
	if !s.slBody(w, r, &in) {
		return
	}
	_, office, ok := s.slOffice(w, r, in.OfficeID, true)
	if !ok {
		return
	}
	data, err := in.bytes()
	if err != nil {
		codeErr(w, http.StatusBadRequest, "invalid", "No pude leer el archivo.")
		return
	}
	rows, err := tickets.Parse(in.FileName, data)
	if err != nil {
		s.slFail(w, err)
		return
	}
	var arts []kb.Article
	if in.Macros {
		arts, err = s.Sales.KB.ProposeMacros(r.Context(), s.org(r), office, s.slActor(r), rows)
	} else {
		arts, err = s.Sales.KB.Propose(r.Context(), s.org(r), office, s.slActor(r), rows)
	}
	if err != nil {
		s.slFail(w, err)
		return
	}
	if arts == nil {
		arts = []kb.Article{}
	}
	writeJSON(w, http.StatusCreated, map[string]any{"proposed": arts, "tickets": len(rows)})
}

func (s *server) slKBList(w http.ResponseWriter, r *http.Request) {
	_, office, ok := s.slOffice(w, r, qOffice(r), false)
	if !ok {
		return
	}
	out, err := s.Sales.KB.List(r.Context(), s.org(r), office, r.URL.Query().Get("status"))
	if err != nil {
		s.slFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, out)
}

func (s *server) slKBWrite(w http.ResponseWriter, r *http.Request) {
	var raw struct {
		OfficeID string `json:"office_id"`
		Question string `json:"question"`
		Answer   string `json:"answer"`
	}
	if !s.slBody(w, r, &raw) {
		return
	}
	_, office, ok := s.slOffice(w, r, raw.OfficeID, false)
	if !ok {
		return
	}
	a, err := s.Sales.KB.Write(r.Context(), s.org(r), office, s.slActor(r), raw.Question, raw.Answer)
	if err != nil {
		s.slFail(w, err)
		return
	}
	writeJSON(w, http.StatusCreated, a)
}

func (s *server) slKBDecide(w http.ResponseWriter, r *http.Request) {
	var in struct {
		OfficeID string `json:"office_id"`
		Approve  bool   `json:"approve"`
		Title    string `json:"title"`
		Answer   string `json:"answer"`
	}
	if !s.slBody(w, r, &in) {
		return
	}
	_, office, ok := s.slOffice(w, r, in.OfficeID, true) // only the leader publishes
	if !ok {
		return
	}
	a, err := s.Sales.KB.Decide(r.Context(), s.org(r), office, chi.URLParam(r, "id"), s.slActor(r), in.Approve, in.Title, in.Answer)
	if err != nil {
		s.slFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, a)
}

func (s *server) slKBSearch(w http.ResponseWriter, r *http.Request) {
	_, office, ok := s.slOffice(w, r, qOffice(r), false)
	if !ok {
		return
	}
	out, err := s.Sales.KB.Find(r.Context(), s.org(r), office, r.URL.Query().Get("q"), 5)
	if err != nil {
		s.slFail(w, err)
		return
	}
	if out == nil {
		out = []kb.Hit{}
	}
	writeJSON(w, http.StatusOK, out)
}

func (s *server) slKBMisses(w http.ResponseWriter, r *http.Request) {
	_, office, ok := s.slOffice(w, r, qOffice(r), true)
	if !ok {
		return
	}
	out, err := s.Sales.KB.Misses(r.Context(), s.org(r), office)
	if err != nil {
		s.slFail(w, err)
		return
	}
	if out == nil {
		out = []kb.Miss{}
	}
	writeJSON(w, http.StatusOK, out)
}

// ---- handoff forms (C11) ----

func (s *server) slPresets(w http.ResponseWriter, r *http.Request) {
	writeJSON(w, http.StatusOK, handoffs.Presets())
}

// slInstall publishes forms as request types of the RECEIVING department (Finance, Legal, Operations): its leader.
func (s *server) slInstall(w http.ResponseWriter, r *http.Request) {
	var in struct {
		OfficeID string   `json:"office_id"`
		Keys     []string `json:"keys"`
	}
	if !s.slBody(w, r, &in) {
		return
	}
	_, office, ok := s.slOffice(w, r, in.OfficeID, true)
	if !ok {
		return
	}
	ts, err := handoffs.Install(r.Context(), s.Xreq, s.org(r), office, s.slActor(r), in.Keys)
	if err != nil {
		s.slFail(w, err)
		return
	}
	writeJSON(w, http.StatusCreated, ts)
}

// ---- PROFECO (C12) ----

func (s *server) slComplaints(w http.ResponseWriter, r *http.Request) {
	_, office, ok := s.slOffice(w, r, qOffice(r), false)
	if !ok {
		return
	}
	out, err := s.Sales.Complaints.List(r.Context(), s.org(r), office)
	if err != nil {
		s.slFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, out)
}

func (s *server) slComplaintNew(w http.ResponseWriter, r *http.Request) {
	var in struct {
		OfficeID string `json:"office_id"`
		consumer.RegisterInput
	}
	if !s.slBody(w, r, &in) {
		return
	}
	_, office, ok := s.slOffice(w, r, in.OfficeID, false)
	if !ok {
		return
	}
	c, err := s.Sales.Complaints.Register(r.Context(), s.org(r), office, s.slActor(r), in.RegisterInput)
	if err != nil {
		s.slFail(w, err)
		return
	}
	writeJSON(w, http.StatusCreated, c)
}

func (s *server) slComplaintUpcoming(w http.ResponseWriter, r *http.Request) {
	_, office, ok := s.slOffice(w, r, qOffice(r), false)
	if !ok {
		return
	}
	out, err := s.Sales.Complaints.Upcoming(r.Context(), s.org(r), office, 14)
	if err != nil {
		s.slFail(w, err)
		return
	}
	if out == nil {
		out = []consumer.Alert{}
	}
	writeJSON(w, http.StatusOK, out)
}

// slComplaintOp: contact | draft-report | proposal | approve-legal | approve-finance | verify-date | sent
func (s *server) slComplaintOp(w http.ResponseWriter, r *http.Request) {
	var in struct {
		OfficeID string  `json:"office_id"`
		Via      string  `json:"via"`
		Note     string  `json:"note"`
		Amount   float64 `json:"amount"`
		Currency string  `json:"currency"`
		Terms    string  `json:"terms"`
		Label    string  `json:"label"`
		Date     string  `json:"date"`
	}
	if !s.slBody(w, r, &in) {
		return
	}
	who, office, ok := s.slOffice(w, r, in.OfficeID, false)
	if !ok {
		return
	}
	ctx, org, id, actor := r.Context(), s.org(r), chi.URLParam(r, "id"), s.slActor(r)
	var c consumer.Complaint
	var err error
	switch op := chi.URLParam(r, "op"); op {
	case "contact":
		c, err = s.Sales.Complaints.LogContact(ctx, org, office, id, actor, in.Via, in.Note)
	case "draft-report":
		c, err = s.Sales.Complaints.DraftReportFor(ctx, org, office, id, actor)
	case "proposal":
		c, err = s.Sales.Complaints.Propose(ctx, org, office, id, actor, in.Amount, in.Currency, in.Terms)
	case "approve-legal", "approve-finance", "verify-date":
		role := "legal"
		if op == "approve-finance" {
			role = "finance"
		}
		if !s.slRole(r, who, role) {
			codeErr(w, http.StatusForbidden, "forbidden", "Esta aprobación le corresponde a "+map[string]string{"legal": "Legal", "finance": "Finanzas"}[role]+".")
			return
		}
		if op == "verify-date" {
			c, err = s.Sales.Complaints.VerifyDate(ctx, org, office, id, actor, in.Label, in.Date)
		} else {
			c, err = s.Sales.Complaints.Approve(ctx, org, office, id, actor, role)
		}
	case "sent":
		c, err = s.Sales.Complaints.MarkSent(ctx, org, office, id, actor)
	default:
		codeErr(w, http.StatusNotFound, "not_found", "Esa acción no existe.")
		return
	}
	if err != nil {
		s.slFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, c)
}

// ---- renewals (C15) and forecast (C14) ----

func (s *server) slRenewImport(w http.ResponseWriter, r *http.Request) {
	var in struct {
		OfficeID string `json:"office_id"`
		slFile
	}
	if !s.slBody(w, r, &in) {
		return
	}
	_, office, ok := s.slOffice(w, r, in.OfficeID, true)
	if !ok {
		return
	}
	data, err := in.bytes()
	if err != nil {
		codeErr(w, http.StatusBadRequest, "invalid", "No pude leer el archivo.")
		return
	}
	cs, issues, err := s.Sales.Ops.ImportContracts(r.Context(), s.org(r), office, in.FileName, data)
	if err != nil {
		s.slFail(w, err)
		return
	}
	writeJSON(w, http.StatusCreated, map[string]any{"imported": len(cs), "issues": issues})
}

func (s *server) slRenewCalendar(w http.ResponseWriter, r *http.Request) {
	_, office, ok := s.slOffice(w, r, qOffice(r), false)
	if !ok {
		return
	}
	out, err := s.Sales.Ops.Calendar(r.Context(), s.org(r), office)
	if err != nil {
		s.slFail(w, err)
		return
	}
	if out == nil {
		out = []salesops.Milestone{}
	}
	writeJSON(w, http.StatusOK, out)
}

func (s *server) slRenewPlan(w http.ResponseWriter, r *http.Request) {
	var in struct {
		OfficeID string `json:"office_id"`
		salesops.Plan
		MaxIncreasePct float64 `json:"max_increase_pct"`
	}
	if !s.slBody(w, r, &in) {
		return
	}
	_, office, ok := s.slOffice(w, r, in.OfficeID, false)
	if !ok {
		return
	}
	p, err := s.Sales.Ops.SavePlan(r.Context(), s.org(r), office, in.Plan, salesops.Guardrails{MaxIncreasePct: in.MaxIncreasePct})
	if err != nil {
		s.slFail(w, err)
		return
	}
	writeJSON(w, http.StatusCreated, p)
}

func (s *server) slRenewApprove(w http.ResponseWriter, r *http.Request) {
	var in struct {
		OfficeID string `json:"office_id"`
	}
	if !s.slBody(w, r, &in) {
		return
	}
	_, office, ok := s.slOffice(w, r, in.OfficeID, true) // the leader approves the increase or discount
	if !ok {
		return
	}
	p, err := s.Sales.Ops.ApprovePlan(r.Context(), s.org(r), office, chi.URLParam(r, "id"), s.slActor(r))
	if err != nil {
		s.slFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, p)
}

func (s *server) slForecastConfig(w http.ResponseWriter, r *http.Request) {
	var in salesops.ForecastConfig
	if !s.slBody(w, r, &in) {
		return
	}
	_, office, ok := s.slOffice(w, r, in.OfficeID, true)
	if !ok {
		return
	}
	in.OfficeID = office
	c, err := s.Sales.Ops.SetForecastConfig(r.Context(), s.org(r), in)
	if err != nil {
		s.slFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, c)
}

func (s *server) slForecastLoad(w http.ResponseWriter, r *http.Request) {
	var in struct {
		OfficeID string `json:"office_id"`
		Format   string `json:"format"`
		slFile
	}
	if !s.slBody(w, r, &in) {
		return
	}
	_, office, ok := s.slOffice(w, r, in.OfficeID, true)
	if !ok {
		return
	}
	data, err := in.bytes()
	if err != nil {
		codeErr(w, http.StatusBadRequest, "invalid", "No pude leer el archivo.")
		return
	}
	rp, err := s.Sales.Ops.Load(r.Context(), s.org(r), office, in.FileName, data)
	if err != nil {
		s.slFail(w, err)
		return
	}
	if in.Format == "xlsx" {
		cfg, _ := s.Sales.Ops.ForecastConfigOf(r.Context(), s.org(r), office)
		if done, _ := s.slTemplated(w, r, office, selForecast, "pronostico", forecastInput(rp, cfg.Quota)); done {
			return
		}
		b, err := rp.XLSX()
		if err != nil {
			s.fail(w, err)
			return
		}
		w.Header().Set("Content-Type", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
		w.Header().Set("Content-Disposition", `attachment; filename="pronostico.xlsx"`)
		_, _ = w.Write(b)
		return
	}
	writeJSON(w, http.StatusOK, rp)
}

var _ = offices.GeneralID
