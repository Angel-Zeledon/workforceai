package api

import (
	"net/http"
	"time"

	"github.com/go-chi/chi/v5"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/finrules"
)

// Controls of collections and client onboarding (audit 2026-12-09, tabla 2). The people of finance, compliance and
// the business feed what the system enforces: which invoices are in dispute, the promises to pay, the clients with
// their fiscal validation, sanctions screening and approved credit limit, the lists the company screens against and
// the hiring rules. Every change is audited; the service refuses what a role may not do.
//
//	GET  /receivables                              approvals:read
//	POST /receivables/invoices                     finance|business  {id, customer, amount, currency, due_date}
//	POST /receivables/disputes                     any member        {invoice, customer, reason, emails}
//	POST /receivables/disputes/{invoice}/resolve   finance           {note}
//	POST /receivables/promises                     finance|business  {invoice, customer, date, amount}
//	POST /receivables/promises/{invoice}/kept      finance|business
//	GET  /customers                                approvals:read
//	POST /customers                                any member        {name, country, tax_id, related}
//	POST /customers/fiscal                         any member        {name, country, rfc, legal_name, regime, postal_code, cfdi_use}
//	POST /customers/screen                         finance|compliance|business {name}
//	POST /customers/screening/resolve              compliance        {name, decision, note}
//	POST /customers/credit                         finance           {name, amount, currency}
//	POST /customers/rescreen                       finance|compliance
//	GET|PUT /screening/lists                       compliance
//	GET|PUT /fin/config                            business|compliance|finance

func (s *server) mountFinControls(r chi.Router) {
	if s.SoD == nil {
		return
	}
	read := s.can(auth.PermApprovalsRead)
	r.With(read).Get("/receivables", s.listReceivables)
	r.Post("/receivables/invoices", s.finWrite(s.postInvoice, auth.FuncFinance, auth.FuncBusiness))
	r.Post("/receivables/disputes", s.finWrite(s.postDispute))
	r.Post("/receivables/disputes/{invoice}/resolve", s.finWrite(s.resolveDispute, auth.FuncFinance))
	r.Post("/receivables/promises", s.finWrite(s.postPromise, auth.FuncFinance, auth.FuncBusiness))
	r.Post("/receivables/promises/{invoice}/kept", s.finWrite(s.keepPromise, auth.FuncFinance, auth.FuncBusiness))
	r.With(read).Get("/customers", s.listCustomers)
	r.Post("/customers", s.finWrite(s.postCustomer))
	r.Post("/customers/fiscal", s.finWrite(s.postFiscal))
	r.Post("/customers/screen", s.finWrite(s.postScreen, auth.FuncFinance, auth.FuncCompliance, auth.FuncBusiness))
	r.Post("/customers/screening/resolve", s.postScreeningResolve) // the service checks the function and audits the refusal
	r.Post("/customers/credit", s.postCredit)                      // the service checks the function and audits the refusal
	r.Post("/customers/rescreen", s.finWrite(s.postRescreen, auth.FuncFinance, auth.FuncCompliance))
	r.Get("/screening/lists", s.finWrite(s.getScreeningLists, auth.FuncCompliance, auth.FuncFinance))
	r.Put("/screening/lists", s.finWrite(s.putScreeningLists, auth.FuncCompliance))
	r.Get("/fin/config", s.finWrite(s.getFinConfig, auth.FuncBusiness, auth.FuncCompliance, auth.FuncFinance))
	r.Put("/fin/config", s.finWrite(s.putFinConfig, auth.FuncBusiness, auth.FuncCompliance, auth.FuncFinance))
}

// hasFunction reports whether the caller holds one of the functions (everybody, when authentication is off).
func (s *server) hasFunction(r *http.Request, fns ...auth.Function) bool {
	if !s.AuthEnabled || len(fns) == 0 {
		return true
	}
	p, ok := auth.PrincipalFrom(r.Context())
	if !ok {
		return false
	}
	for _, f := range fns {
		if p.HasFunction(f) {
			return true
		}
	}
	return false
}

// finWrite wraps a handler: only the functions listed (any member when none is) get through.
func (s *server) finWrite(h func(http.ResponseWriter, *http.Request), fns ...auth.Function) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		if !s.hasFunction(r, fns...) {
			s.fail(w, domain.ErrForbidden)
			return
		}
		h(w, r)
	}
}

func parseDay(v string) (time.Time, error) {
	t, err := time.Parse("2006-01-02", v)
	if err != nil {
		return time.Time{}, domain.ErrInvalid
	}
	return t, nil
}

// ---- receivables ----

func (s *server) listReceivables(w http.ResponseWriter, r *http.Request) {
	writeJSON(w, 200, map[string]any{"invoices": list(s.SoD.Receivables(application.WithOrg(r.Context(), s.org(r))))})
}

func (s *server) postInvoice(w http.ResponseWriter, r *http.Request) {
	var b struct {
		ID, Customer, Currency string
		DueDate                string `json:"due_date"`
		Amount                 float64
	}
	if err := s.decode(w, r, &b); err != nil {
		s.fail(w, err)
		return
	}
	inv := application.FinInvoice{ID: b.ID, Customer: b.Customer, Amount: b.Amount, Currency: b.Currency}
	if b.DueDate != "" {
		d, err := parseDay(b.DueDate)
		if err != nil {
			s.fail(w, err)
			return
		}
		inv.DueDate = &d
	}
	out, err := s.SoD.RecordInvoice(application.WithOrg(r.Context(), s.org(r)), inv, s.actor(r))
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, 200, out)
}

func (s *server) postDispute(w http.ResponseWriter, r *http.Request) {
	var b struct {
		Invoice, Customer, Reason string
		Emails                    []string
	}
	if err := s.decode(w, r, &b); err != nil {
		s.fail(w, err)
		return
	}
	out, err := s.SoD.OpenDispute(application.WithOrg(r.Context(), s.org(r)), b.Invoice, b.Customer, b.Reason, s.actor(r), b.Emails)
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, 200, out)
}

func (s *server) resolveDispute(w http.ResponseWriter, r *http.Request) {
	var b struct{ Note string }
	if err := s.decode(w, r, &b); err != nil {
		s.fail(w, err)
		return
	}
	out, err := s.SoD.ResolveDispute(application.WithOrg(r.Context(), s.org(r)), chi.URLParam(r, "invoice"), b.Note, s.actor(r))
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, 200, out)
}

func (s *server) postPromise(w http.ResponseWriter, r *http.Request) {
	var b struct {
		Invoice, Customer, Date string
		Amount                  float64
	}
	if err := s.decode(w, r, &b); err != nil {
		s.fail(w, err)
		return
	}
	d, err := parseDay(b.Date)
	if err != nil {
		s.fail(w, err)
		return
	}
	out, err := s.SoD.RecordPromise(application.WithOrg(r.Context(), s.org(r)), b.Invoice, b.Customer, d, b.Amount, s.actor(r))
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, 200, out)
}

func (s *server) keepPromise(w http.ResponseWriter, r *http.Request) {
	out, err := s.SoD.KeepPromise(application.WithOrg(r.Context(), s.org(r)), chi.URLParam(r, "invoice"), s.actor(r))
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, 200, out)
}

// ---- customers ----

type customerView struct {
	application.Customer
	Readiness application.Readiness `json:"readiness"`
}

func (s *server) listCustomers(w http.ResponseWriter, r *http.Request) {
	ctx := application.WithOrg(r.Context(), s.org(r))
	out := []customerView{}
	for _, c := range s.SoD.Customers(ctx) {
		out = append(out, customerView{Customer: c.Public(), Readiness: s.SoD.Readiness(ctx, c)})
	}
	writeJSON(w, 200, map[string]any{"customers": out})
}

func (s *server) postCustomer(w http.ResponseWriter, r *http.Request) {
	var b struct {
		Name, Country string
		TaxID         string `json:"tax_id"`
		Related       []string
	}
	if err := s.decode(w, r, &b); err != nil {
		s.fail(w, err)
		return
	}
	ctx := application.WithOrg(r.Context(), s.org(r))
	c, err := s.SoD.RegisterCustomer(ctx, application.CustomerInput{Name: b.Name, Country: b.Country, TaxID: b.TaxID, Related: b.Related}, s.actor(r))
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, 200, customerView{Customer: c.Public(), Readiness: s.SoD.Readiness(ctx, c)})
}

func (s *server) postFiscal(w http.ResponseWriter, r *http.Request) {
	var b struct {
		Name, Country, RFC string
		LegalName          string `json:"legal_name"`
		Regime             string
		PostalCode         string `json:"postal_code"`
		CFDIUse            string `json:"cfdi_use"`
	}
	if err := s.decode(w, r, &b); err != nil {
		s.fail(w, err)
		return
	}
	ctx := application.WithOrg(r.Context(), s.org(r))
	legal := b.LegalName
	if legal == "" {
		legal = b.Name
	}
	rec, err := s.SoD.CheckFiscal(ctx, b.Name, finrules.MXFiscal{RFC: b.RFC, Name: legal, Regime: b.Regime, PostalCode: b.PostalCode, CFDIUse: b.CFDIUse}, b.Country, s.actor(r))
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, 200, rec.Public())
}

func (s *server) postScreen(w http.ResponseWriter, r *http.Request) {
	var b struct{ Name string }
	if err := s.decode(w, r, &b); err != nil {
		s.fail(w, err)
		return
	}
	out, err := s.SoD.ScreenCustomer(application.WithOrg(r.Context(), s.org(r)), b.Name, s.actor(r))
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, 200, out)
}

func (s *server) postScreeningResolve(w http.ResponseWriter, r *http.Request) {
	var b struct{ Name, Decision, Note string }
	if err := s.decode(w, r, &b); err != nil {
		s.fail(w, err)
		return
	}
	out, err := s.SoD.ResolveScreening(application.WithOrg(r.Context(), s.org(r)), b.Name, b.Decision, b.Note, s.actor(r), s.hasFunction(r, auth.FuncCompliance))
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, 200, out)
}

func (s *server) postCredit(w http.ResponseWriter, r *http.Request) {
	var b struct {
		Name, Currency string
		Amount         float64
	}
	if err := s.decode(w, r, &b); err != nil {
		s.fail(w, err)
		return
	}
	out, err := s.SoD.ApproveCredit(application.WithOrg(r.Context(), s.org(r)), b.Name, b.Amount, b.Currency, s.actor(r), s.hasFunction(r, auth.FuncFinance))
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, 200, out)
}

func (s *server) postRescreen(w http.ResponseWriter, r *http.Request) {
	n := s.SoD.RescreenDue(application.WithOrg(r.Context(), s.org(r)), s.actor(r))
	writeJSON(w, 200, map[string]any{"screened": n})
}

// ---- lists and rules ----

func (s *server) getScreeningLists(w http.ResponseWriter, r *http.Request) {
	writeJSON(w, 200, map[string]any{"lists": list(s.SoD.ScreeningLists(application.WithOrg(r.Context(), s.org(r))))})
}

func (s *server) putScreeningLists(w http.ResponseWriter, r *http.Request) {
	var b struct {
		Lists []finrules.List `json:"lists"`
	}
	if err := s.decode(w, r, &b); err != nil {
		s.fail(w, err)
		return
	}
	ctx := application.WithOrg(r.Context(), s.org(r))
	if err := s.SoD.SetScreeningLists(ctx, b.Lists, s.actor(r)); err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, 200, map[string]any{"lists": list(s.SoD.ScreeningLists(ctx))})
}

func (s *server) getFinConfig(w http.ResponseWriter, r *http.Request) {
	writeJSON(w, 200, s.SoD.FinConfig(application.WithOrg(r.Context(), s.org(r))))
}

func (s *server) putFinConfig(w http.ResponseWriter, r *http.Request) {
	var b application.FinConfig
	if err := s.decode(w, r, &b); err != nil {
		s.fail(w, err)
		return
	}
	ctx := application.WithOrg(r.Context(), s.org(r))
	if err := s.SoD.SetFinConfig(ctx, b, s.actor(r)); err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, 200, s.SoD.FinConfig(ctx))
}
