package api

import (
	"context"
	"encoding/base64"
	"net/http"
	"strconv"
	"strings"

	"github.com/go-chi/chi/v5"
	"github.com/xuri/excelize/v2"

	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/bizrec"
	"aiworkforce/backend/internal/doctemplate"
	"aiworkforce/backend/internal/grcops"
	"aiworkforce/backend/internal/qehsops"
	"aiworkforce/backend/internal/treasuryops"
)

// The trades of Tesorería, Cumplimiento/Riesgos/Auditoría interna and Calidad y EHS
// (docs/auditoria-negocio/2026-12-14-completitud-por-departamento.md, WP-5 and WP-8). The services decide who sees and does
// what (bizrec.Guard and the rules of each package); the routes only ask for the usual read or write permission. Every
// refusal is a CODE the screen renders (bizrec.Coded), never a sentence.

type none struct{}

// ep adapts a service call: it decodes the body (when there is one), calls and writes the JSON answer.
func ep[In any](s *server, status int, f func(ctx context.Context, org string, a bizrec.Actor, r *http.Request, in In) (any, error)) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		var in In
		if r.Method != http.MethodGet && r.Method != http.MethodDelete {
			if err := s.decodeOptional(w, r, &in); err != nil {
				s.fail(w, err)
				return
			}
		}
		out, err := f(r.Context(), s.org(r), s.bizActor(r), r, in)
		if err != nil {
			s.fail(w, err)
			return
		}
		writeJSON(w, status, out)
	}
}

func office(r *http.Request) string { return strings.TrimSpace(r.URL.Query().Get("office")) }

const maxTradeFile = 15 << 20

func b64(s string) ([]byte, error) {
	if s == "" {
		return nil, nil
	}
	if len(s) > maxTradeFile*4/3+16 {
		return nil, errTooLarge
	}
	b, err := base64.StdEncoding.DecodeString(s)
	if err != nil {
		return nil, bizrec.BadInput("ofi_bad_file")
	}
	return b, nil
}

func (s *server) mountTrades(r chi.Router) {
	read, write := s.can(auth.PermRequestsRead), s.can(auth.PermRequestsCreate)
	if s.Treasury != nil {
		s.mountTreasury(r, read, write)
	}
	if s.Compliance != nil {
		s.mountCompliance(r, read, write)
	}
	if s.QualityOps != nil {
		s.mountQualityOps(r, read, write)
	}
}

// ---- Tesorería ----

type forecastReq struct {
	treasuryops.ForecastInput
	Statement string `json:"statement_base64"` // a bank statement: its closing balance is the opening balance
	AR        string `json:"ar_base64"`        // receivables: a table with date, amount and document
	AP        string `json:"ap_base64"`        // payables
}

type scanReq struct {
	OfficeID  string `json:"office_id"`
	Statement string `json:"statement_base64"`
	RoundFrom int64  `json:"round_from"`
}

type flagReq struct {
	Status string `json:"status"`
	Note   string `json:"note"`
}

func (s *server) mountTreasury(r chi.Router, read, write func(http.Handler) http.Handler) {
	t := s.Treasury
	r.With(read).Get("/treasury/summary", ep(s, 200, func(c context.Context, o string, a bizrec.Actor, r *http.Request, _ none) (any, error) {
		return t.Summary(c, o, a, office(r))
	}))
	r.With(read).Get("/treasury/accounts", ep(s, 200, func(c context.Context, o string, a bizrec.Actor, r *http.Request, _ none) (any, error) {
		l, err := t.Accounts(c, o, a, office(r))
		if err != nil {
			return nil, err
		}
		al, err := t.PowerAlerts(c, o, a, office(r), 30)
		return map[string]any{"accounts": list(l), "power_alerts": list(al)}, err
	}))
	r.With(write).Post("/treasury/accounts", ep(s, 201, func(c context.Context, o string, a bizrec.Actor, _ *http.Request, in treasuryops.AccountInput) (any, error) {
		return t.SaveAccount(c, o, a, "", in)
	}))
	r.With(write).Put("/treasury/accounts/{id}", ep(s, 200, func(c context.Context, o string, a bizrec.Actor, r *http.Request, in treasuryops.AccountInput) (any, error) {
		return t.SaveAccount(c, o, a, chi.URLParam(r, "id"), in)
	}))
	r.With(read).Get("/treasury/beneficiaries", ep(s, 200, func(c context.Context, o string, a bizrec.Actor, r *http.Request, _ none) (any, error) {
		l, err := t.Beneficiaries(c, o, a, office(r))
		return map[string]any{"beneficiaries": list(l)}, err
	}))
	r.With(write).Post("/treasury/beneficiaries", ep(s, 201, func(c context.Context, o string, a bizrec.Actor, _ *http.Request, in treasuryops.BeneficiaryInput) (any, error) {
		return t.SaveBeneficiary(c, o, a, "", in)
	}))
	r.With(write).Put("/treasury/beneficiaries/{id}", ep(s, 200, func(c context.Context, o string, a bizrec.Actor, r *http.Request, in treasuryops.BeneficiaryInput) (any, error) {
		return t.SaveBeneficiary(c, o, a, chi.URLParam(r, "id"), in)
	}))
	r.With(write).Post("/treasury/beneficiaries/{id}/verify", ep(s, 200, func(c context.Context, o string, a bizrec.Actor, r *http.Request, in treasuryops.Callback) (any, error) {
		return t.VerifyBeneficiary(c, o, a, chi.URLParam(r, "id"), in)
	}))
	r.With(write).Post("/treasury/beneficiaries/{id}/block", ep(s, 200, func(c context.Context, o string, a bizrec.Actor, r *http.Request, _ none) (any, error) {
		return t.BlockBeneficiary(c, o, a, chi.URLParam(r, "id"))
	}))

	r.With(read).Get("/treasury/batches", ep(s, 200, func(c context.Context, o string, a bizrec.Actor, r *http.Request, _ none) (any, error) {
		l, err := t.Batches(c, o, a, office(r))
		return map[string]any{"batches": list(l)}, err
	}))
	r.With(read).Get("/treasury/batches/{id}", ep(s, 200, func(c context.Context, o string, a bizrec.Actor, r *http.Request, _ none) (any, error) {
		b, is, err := t.GetBatch(c, o, a, chi.URLParam(r, "id"))
		return map[string]any{"batch": b, "issues": list(is)}, err
	}))
	r.With(write).Post("/treasury/batches", ep(s, 201, func(c context.Context, o string, a bizrec.Actor, _ *http.Request, in treasuryops.BatchInput) (any, error) {
		return t.CreateBatch(c, o, a, in)
	}))
	r.With(write).Put("/treasury/batches/{id}", ep(s, 200, func(c context.Context, o string, a bizrec.Actor, r *http.Request, in treasuryops.BatchInput) (any, error) {
		return t.UpdateBatch(c, o, a, chi.URLParam(r, "id"), in)
	}))
	r.With(write).Post("/treasury/batches/{id}/submit", ep(s, 200, func(c context.Context, o string, a bizrec.Actor, r *http.Request, _ none) (any, error) {
		return t.Submit(c, o, a, chi.URLParam(r, "id"))
	}))
	r.With(write).Post("/treasury/batches/{id}/approve", ep(s, 200, func(c context.Context, o string, a bizrec.Actor, r *http.Request, _ none) (any, error) {
		return t.Approve(c, o, a, chi.URLParam(r, "id"))
	}))
	r.With(write).Post("/treasury/batches/{id}/release", ep(s, 200, func(c context.Context, o string, a bizrec.Actor, r *http.Request, in struct {
		Ref string `json:"ref"`
	}) (any, error) {
		return t.Release(c, o, a, chi.URLParam(r, "id"), in.Ref)
	}))
	r.With(write).Post("/treasury/batches/{id}/reject", ep(s, 200, func(c context.Context, o string, a bizrec.Actor, r *http.Request, in struct {
		Note string `json:"note"`
	}) (any, error) {
		return t.Reject(c, o, a, chi.URLParam(r, "id"), in.Note)
	}))

	r.With(read).Get("/treasury/forecasts", ep(s, 200, func(c context.Context, o string, a bizrec.Actor, r *http.Request, _ none) (any, error) {
		l, err := t.Forecasts(c, o, a, office(r))
		return map[string]any{"forecasts": list(l)}, err
	}))
	r.With(read).Get("/treasury/forecasts/{id}", ep(s, 200, func(c context.Context, o string, a bizrec.Actor, r *http.Request, _ none) (any, error) {
		return t.GetForecast(c, o, a, chi.URLParam(r, "id"))
	}))
	r.With(write).Post("/treasury/forecasts", ep(s, 201, func(c context.Context, o string, a bizrec.Actor, _ *http.Request, in forecastReq) (any, error) {
		f := in.ForecastInput
		warn := map[string]int{}
		if raw, err := b64(in.Statement); err != nil {
			return nil, err
		} else if raw != nil {
			st, err := treasuryops.ReadStatement(raw)
			if err != nil {
				return nil, err
			}
			if cents, cur, asOf, ok := treasuryops.OpeningFrom(st); ok {
				f.Opening = cents
				if f.Currency == "" {
					f.Currency = cur
				}
				f.OpeningSource = "statement:" + asOf
			}
		}
		for kind, enc := range map[string]string{treasuryops.ItemAR: in.AR, treasuryops.ItemAP: in.AP} {
			raw, err := b64(enc)
			if err != nil {
				return nil, err
			}
			if raw == nil {
				continue
			}
			items, skipped, err := treasuryops.ParseItems(raw, kind)
			if err != nil {
				return nil, err
			}
			f.Items = append(f.Items, items...)
			warn[kind+"_skipped"] = skipped
		}
		saved, err := t.SaveForecast(c, o, a, f)
		if err != nil {
			return nil, err
		}
		return map[string]any{"forecast": saved, "skipped": warn}, nil
	}))
	r.With(write).Post("/treasury/forecasts/{id}/approve", ep(s, 200, func(c context.Context, o string, a bizrec.Actor, r *http.Request, _ none) (any, error) {
		return t.ApproveForecast(c, o, a, chi.URLParam(r, "id"))
	}))
	r.With(read).Get("/treasury/forecasts/{id}/export", s.exportForecast)

	r.With(read).Get("/treasury/scans", ep(s, 200, func(c context.Context, o string, a bizrec.Actor, r *http.Request, _ none) (any, error) {
		l, err := t.Scans(c, o, a, office(r))
		return map[string]any{"scans": list(l)}, err
	}))
	r.With(write).Post("/treasury/scans", ep(s, 201, func(c context.Context, o string, a bizrec.Actor, _ *http.Request, in scanReq) (any, error) {
		raw, err := b64(in.Statement)
		if err != nil || raw == nil {
			return nil, bizrec.BadInput("tre_statement_unreadable")
		}
		return t.RunScan(c, o, a, in.OfficeID, raw, in.RoundFrom)
	}))
	r.With(write).Post("/treasury/scans/{id}/flags/{index}", ep(s, 200, func(c context.Context, o string, a bizrec.Actor, r *http.Request, in flagReq) (any, error) {
		i, err := strconv.Atoi(chi.URLParam(r, "index"))
		if err != nil {
			return nil, bizrec.BadInput("ofi_bad_state")
		}
		return t.ReviewFlag(c, o, a, chi.URLParam(r, "id"), i, in.Status, in.Note)
	}))
	r.With(write).Post("/treasury/fx", ep(s, 200, func(c context.Context, o string, a bizrec.Actor, _ *http.Request, in treasuryops.FXInput) (any, error) {
		return treasuryops.Exposure(in, t.Clock())
	}))
}

// exportForecast hands the forecast over in the company's own template when the department mapped one («Mi plantilla»,
// deliverable «pronostico13» or the one named in ?template=), else in a standard workbook.
func (s *server) exportForecast(w http.ResponseWriter, r *http.Request) {
	a := s.bizActor(r)
	f, err := s.Treasury.GetForecast(r.Context(), s.org(r), a, chi.URLParam(r, "id"))
	if err != nil {
		s.fail(w, err)
		return
	}
	sel, explicit := strings.TrimSpace(r.URL.Query().Get("template")), true
	if sel == "" {
		sel, explicit = "pronostico13", false
	}
	if s.DocTemplates != nil {
		person := ""
		if s.AuthEnabled {
			person = s.viewer(r).UserID
		}
		vals, tabs := f.Tables()
		fr, err := s.DocTemplates.Fill(r.Context(), s.org(r), f.OfficeID, person, sel, doctemplate.FillInput{Values: vals, Tables: tabs})
		switch {
		case err == nil && fr.Data != nil && fr.Report.Errors() == 0 && fr.Template.Format == doctemplate.FormatXLSX:
			s.auditTrade(r, "treasury.forecast_exported", f.ID, map[string]any{"template": true})
			sendXLSX(w, "pronostico-13-semanas.xlsx", fr.Data)
			return
		case explicit:
			s.fail(w, bizrec.BadInput("tre_template_unusable"))
			return
		}
	}
	x := excelize.NewFile()
	defer x.Close()
	sh := "13 semanas"
	_ = x.SetSheetName("Sheet1", sh)
	rows := [][]any{{"Pronóstico de caja a 13 semanas", f.Input.Name, f.Input.Currency}, {"Saldo inicial", float64(f.Result.Opening) / 100}, {},
		{"Semana", "Desde", "Hasta", "Entradas", "Salidas", "Neto", "Saldo final"}}
	for _, wk := range f.Result.Weeks {
		rows = append(rows, []any{wk.N, wk.From, wk.To, float64(wk.Inflows) / 100, float64(-wk.Outflows) / 100, float64(wk.Net) / 100, float64(wk.Closing) / 100})
	}
	rows = append(rows, []any{}, []any{"Supuestos"})
	for _, as := range f.Input.Assumptions {
		rows = append(rows, []any{as})
	}
	for i, row := range rows {
		cell, _ := excelize.CoordinatesToCellName(1, i+1)
		_ = x.SetSheetRow(sh, cell, &row)
	}
	buf, err := x.WriteToBuffer()
	if err != nil {
		s.fail(w, err)
		return
	}
	s.auditTrade(r, "treasury.forecast_exported", f.ID, map[string]any{"template": false})
	sendXLSX(w, "pronostico-13-semanas.xlsx", buf.Bytes())
}

func sendXLSX(w http.ResponseWriter, name string, data []byte) {
	w.Header().Set("Content-Type", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
	w.Header().Set("Content-Disposition", `attachment; filename="`+name+`"`)
	_, _ = w.Write(data)
}

func (s *server) auditTrade(r *http.Request, action, id string, d map[string]any) {
	if s.Treasury != nil {
		s.Treasury.Log(r.Context(), s.org(r), s.bizActor(r), action, id, d)
	}
}

// ---- Cumplimiento, riesgos y auditoría interna ----

type testReq struct {
	grcops.TestInput
}

type reasonReq struct {
	Note string `json:"note"`
}

func (s *server) mountCompliance(r chi.Router, read, write func(http.Handler) http.Handler) {
	g := s.Compliance
	r.With(read).Get("/compliance/summary", ep(s, 200, func(c context.Context, o string, a bizrec.Actor, r *http.Request, _ none) (any, error) {
		return g.Summary(c, o, a, office(r))
	}))
	r.With(read).Get("/compliance/risks", ep(s, 200, func(c context.Context, o string, a bizrec.Actor, r *http.Request, _ none) (any, error) {
		l, err := g.Risks(c, o, a, office(r))
		return map[string]any{"risks": list(l)}, err
	}))
	r.With(write).Post("/compliance/risks", ep(s, 201, func(c context.Context, o string, a bizrec.Actor, _ *http.Request, in grcops.RiskInput) (any, error) {
		return g.SaveRisk(c, o, a, "", in)
	}))
	r.With(write).Put("/compliance/risks/{id}", ep(s, 200, func(c context.Context, o string, a bizrec.Actor, r *http.Request, in grcops.RiskInput) (any, error) {
		return g.SaveRisk(c, o, a, chi.URLParam(r, "id"), in)
	}))
	r.With(write).Post("/compliance/risks/{id}/accept", ep(s, 200, func(c context.Context, o string, a bizrec.Actor, r *http.Request, _ none) (any, error) {
		return g.AcceptRisk(c, o, a, chi.URLParam(r, "id"))
	}))
	r.With(write).Post("/compliance/risks/{id}/close", ep(s, 200, func(c context.Context, o string, a bizrec.Actor, r *http.Request, _ none) (any, error) {
		return g.CloseRisk(c, o, a, chi.URLParam(r, "id"))
	}))
	r.With(read).Get("/compliance/controls", ep(s, 200, func(c context.Context, o string, a bizrec.Actor, r *http.Request, _ none) (any, error) {
		l, err := g.Controls(c, o, a, office(r))
		return map[string]any{"controls": list(l)}, err
	}))
	r.With(write).Post("/compliance/controls", ep(s, 201, func(c context.Context, o string, a bizrec.Actor, _ *http.Request, in grcops.ControlInput) (any, error) {
		return g.SaveControl(c, o, a, "", in)
	}))
	r.With(write).Put("/compliance/controls/{id}", ep(s, 200, func(c context.Context, o string, a bizrec.Actor, r *http.Request, in grcops.ControlInput) (any, error) {
		return g.SaveControl(c, o, a, chi.URLParam(r, "id"), in)
	}))
	r.With(read).Get("/compliance/tests", ep(s, 200, func(c context.Context, o string, a bizrec.Actor, r *http.Request, _ none) (any, error) {
		l, err := g.Tests(c, o, a, office(r), r.URL.Query().Get("control"))
		return map[string]any{"tests": list(l)}, err
	}))
	r.With(write).Post("/compliance/tests", ep(s, 201, func(c context.Context, o string, a bizrec.Actor, _ *http.Request, in testReq) (any, error) {
		return g.RecordTest(c, o, a, in.TestInput)
	}))
	r.With(read).Get("/compliance/audits", ep(s, 200, func(c context.Context, o string, a bizrec.Actor, r *http.Request, _ none) (any, error) {
		l, err := g.Audits(c, o, a, office(r))
		return map[string]any{"audits": list(l)}, err
	}))
	r.With(write).Post("/compliance/audits", ep(s, 201, func(c context.Context, o string, a bizrec.Actor, _ *http.Request, in grcops.AuditInput) (any, error) {
		return g.PlanAudit(c, o, a, in)
	}))
	r.With(write).Post("/compliance/audits/{id}/advance", ep(s, 200, func(c context.Context, o string, a bizrec.Actor, r *http.Request, _ none) (any, error) {
		return g.AdvanceAudit(c, o, a, chi.URLParam(r, "id"))
	}))
	r.With(write).Post("/compliance/audits/{id}/fieldwork", ep(s, 200, func(c context.Context, o string, a bizrec.Actor, r *http.Request, in reasonReq) (any, error) {
		return g.AddFieldwork(c, o, a, chi.URLParam(r, "id"), in.Note)
	}))
	r.With(read).Get("/compliance/findings", ep(s, 200, func(c context.Context, o string, a bizrec.Actor, r *http.Request, _ none) (any, error) {
		l, err := g.Findings(c, o, a, office(r))
		return map[string]any{"findings": list(l)}, err
	}))
	r.With(write).Post("/compliance/findings", ep(s, 201, func(c context.Context, o string, a bizrec.Actor, _ *http.Request, in grcops.FindingInput) (any, error) {
		return g.RaiseFinding(c, o, a, in)
	}))
	r.With(write).Post("/compliance/findings/{id}/plan", ep(s, 200, func(c context.Context, o string, a bizrec.Actor, r *http.Request, in struct {
		Actions []grcops.ActionInput `json:"actions"`
	}) (any, error) {
		return g.AgreePlan(c, o, a, chi.URLParam(r, "id"), in.Actions)
	}))
	r.With(write).Post("/compliance/findings/{id}/followup", ep(s, 200, func(c context.Context, o string, a bizrec.Actor, r *http.Request, in reasonReq) (any, error) {
		return g.AddFollowup(c, o, a, chi.URLParam(r, "id"), in.Note)
	}))
	r.With(write).Post("/compliance/findings/{id}/close", ep(s, 200, func(c context.Context, o string, a bizrec.Actor, r *http.Request, in reasonReq) (any, error) {
		return g.CloseFinding(c, o, a, chi.URLParam(r, "id"), in.Note)
	}))
	r.With(write).Post("/compliance/findings/{id}/accept-risk", ep(s, 200, func(c context.Context, o string, a bizrec.Actor, r *http.Request, in reasonReq) (any, error) {
		return g.AcceptFindingRisk(c, o, a, chi.URLParam(r, "id"), in.Note)
	}))
	// what a person owes, wherever it is kept: reached by anybody, shows only their own lines
	r.With(read).Get("/compliance/my-actions", ep(s, 200, func(c context.Context, o string, a bizrec.Actor, _ *http.Request, _ none) (any, error) {
		l, err := g.MyActions(c, o, a)
		return map[string]any{"actions": list(l)}, err
	}))
	r.With(write).Post("/compliance/findings/{id}/actions/{aid}/complete", ep(s, 200, func(c context.Context, o string, a bizrec.Actor, r *http.Request, in reasonReq) (any, error) {
		f, err := g.CompleteAction(c, o, a, chi.URLParam(r, "id"), chi.URLParam(r, "aid"), in.Note)
		if err != nil {
			return nil, err
		}
		return map[string]any{"status": f.Status}, nil // the owner of a step gets nothing of the audit file back
	}))
	r.With(read).Get("/compliance/campaigns", ep(s, 200, func(c context.Context, o string, a bizrec.Actor, r *http.Request, _ none) (any, error) {
		l, err := g.Campaigns(c, o, a, office(r))
		return map[string]any{"campaigns": list(l)}, err
	}))
	r.With(write).Post("/compliance/campaigns", ep(s, 201, func(c context.Context, o string, a bizrec.Actor, _ *http.Request, in grcops.CampaignInput) (any, error) {
		return g.OpenCampaign(c, o, a, in)
	}))
	r.With(write).Post("/compliance/campaigns/{id}/close", ep(s, 200, func(c context.Context, o string, a bizrec.Actor, r *http.Request, _ none) (any, error) {
		return g.CloseCampaign(c, o, a, chi.URLParam(r, "id"))
	}))
	r.With(read).Get("/compliance/my-attestations", ep(s, 200, func(c context.Context, o string, a bizrec.Actor, _ *http.Request, _ none) (any, error) {
		l, err := g.MyAttestations(c, o, a)
		return map[string]any{"attestations": list(l)}, err
	}))
	r.With(write).Post("/compliance/campaigns/{id}/attest", ep(s, 200, func(c context.Context, o string, a bizrec.Actor, r *http.Request, _ none) (any, error) {
		if _, err := g.Attest(c, o, a, chi.URLParam(r, "id")); err != nil {
			return nil, err
		}
		return map[string]any{"ok": true}, nil
	}))
}

// ---- Calidad y Seguridad e Higiene ----

type verifyReq struct {
	Effective bool   `json:"effective"`
	Note      string `json:"note"`
}

type investigateReq struct {
	Cause    string `json:"cause"`
	Learned  string `json:"learned"`
	LostDays int    `json:"lost_days"`
}

type competenceReq struct {
	RequirementID string `json:"requirement_id"`
	PersonID      string `json:"person_id"`
	CompletedOn   string `json:"completed_on"`
	Evidence      string `json:"evidence"`
}

func (s *server) mountQualityOps(r chi.Router, read, write func(http.Handler) http.Handler) {
	q := s.QualityOps
	s.mountQualityPhoto(r, write)
	r.With(read).Get("/quality/indicators", ep(s, 200, func(c context.Context, o string, a bizrec.Actor, r *http.Request, _ none) (any, error) {
		return q.Indicators(c, o, a, office(r))
	}))
	r.With(read).Get("/quality/ncs", ep(s, 200, func(c context.Context, o string, a bizrec.Actor, r *http.Request, _ none) (any, error) {
		l, err := q.NCs(c, o, a, office(r))
		return map[string]any{"ncs": list(l)}, err
	}))
	r.With(write).Post("/quality/ncs", ep(s, 201, func(c context.Context, o string, a bizrec.Actor, _ *http.Request, in qehsops.NCInput) (any, error) {
		return q.RaiseNC(c, o, a, in)
	}))
	r.With(write).Post("/quality/ncs/{id}/root-cause", ep(s, 200, func(c context.Context, o string, a bizrec.Actor, r *http.Request, in qehsops.RootCause) (any, error) {
		return q.SetRootCause(c, o, a, chi.URLParam(r, "id"), in)
	}))
	r.With(write).Post("/quality/ncs/{id}/plan", ep(s, 200, func(c context.Context, o string, a bizrec.Actor, r *http.Request, in struct {
		Actions []qehsops.ActionInput `json:"actions"`
	}) (any, error) {
		return q.SetPlan(c, o, a, chi.URLParam(r, "id"), in.Actions)
	}))
	r.With(write).Post("/quality/ncs/{id}/verify", ep(s, 200, func(c context.Context, o string, a bizrec.Actor, r *http.Request, in verifyReq) (any, error) {
		return q.VerifyEffectiveness(c, o, a, chi.URLParam(r, "id"), in.Effective, in.Note)
	}))
	r.With(read).Get("/quality/my-actions", ep(s, 200, func(c context.Context, o string, a bizrec.Actor, _ *http.Request, _ none) (any, error) {
		l, err := q.MyActions(c, o, a)
		return map[string]any{"actions": list(l)}, err
	}))
	r.With(write).Post("/quality/ncs/{id}/actions/{aid}/complete", ep(s, 200, func(c context.Context, o string, a bizrec.Actor, r *http.Request, in reasonReq) (any, error) {
		n, err := q.CompleteAction(c, o, a, chi.URLParam(r, "id"), chi.URLParam(r, "aid"), in.Note)
		if err != nil {
			return nil, err
		}
		return map[string]any{"status": n.Status}, nil
	}))

	r.With(read).Get("/quality/incidents", ep(s, 200, func(c context.Context, o string, a bizrec.Actor, r *http.Request, _ none) (any, error) {
		l, err := q.Incidents(c, o, a, office(r))
		return map[string]any{"incidents": list(l)}, err
	}))
	r.With(write).Post("/quality/incidents", ep(s, 201, func(c context.Context, o string, a bizrec.Actor, _ *http.Request, in qehsops.IncidentInput) (any, error) {
		return q.ReportIncident(c, o, a, in)
	}))
	r.With(write).Post("/quality/incidents/{id}/investigate", ep(s, 200, func(c context.Context, o string, a bizrec.Actor, r *http.Request, in investigateReq) (any, error) {
		return q.InvestigateIncident(c, o, a, chi.URLParam(r, "id"), in.Cause, in.Learned, in.LostDays)
	}))
	r.With(write).Post("/quality/incidents/{id}/close", ep(s, 200, func(c context.Context, o string, a bizrec.Actor, r *http.Request, _ none) (any, error) {
		return q.CloseIncident(c, o, a, chi.URLParam(r, "id"))
	}))
	r.With(write).Post("/quality/incidents/{id}/nc", ep(s, 201, func(c context.Context, o string, a bizrec.Actor, r *http.Request, in struct {
		OwnerID string `json:"owner_id"`
	}) (any, error) {
		return q.NCFromIncident(c, o, a, chi.URLParam(r, "id"), in.OwnerID)
	}))

	r.With(read).Get("/quality/checklists", ep(s, 200, func(c context.Context, o string, a bizrec.Actor, r *http.Request, _ none) (any, error) {
		l, err := q.Checklists(c, o, a, office(r))
		return map[string]any{"checklists": list(l)}, err
	}))
	r.With(write).Post("/quality/checklists", ep(s, 201, func(c context.Context, o string, a bizrec.Actor, _ *http.Request, in qehsops.ChecklistInput) (any, error) {
		return q.SaveChecklist(c, o, a, in)
	}))
	r.With(read).Get("/quality/inspections", ep(s, 200, func(c context.Context, o string, a bizrec.Actor, r *http.Request, _ none) (any, error) {
		l, err := q.Inspections(c, o, a, office(r))
		return map[string]any{"inspections": list(l)}, err
	}))
	r.With(write).Post("/quality/inspections", ep(s, 201, func(c context.Context, o string, a bizrec.Actor, _ *http.Request, in qehsops.InspectionInput) (any, error) {
		return q.RecordInspection(c, o, a, in)
	}))

	r.With(read).Get("/quality/docs", ep(s, 200, func(c context.Context, o string, a bizrec.Actor, r *http.Request, _ none) (any, error) {
		l, err := q.Docs(c, o, a, office(r))
		return map[string]any{"docs": list(l)}, err
	}))
	r.With(write).Post("/quality/docs", ep(s, 201, func(c context.Context, o string, a bizrec.Actor, _ *http.Request, in qehsops.DocInput) (any, error) {
		return q.SaveDoc(c, o, a, in)
	}))
	r.With(write).Post("/quality/docs/{id}/approve", ep(s, 200, func(c context.Context, o string, a bizrec.Actor, r *http.Request, _ none) (any, error) {
		return q.ApproveDoc(c, o, a, chi.URLParam(r, "id"))
	}))
	// «may I cite this?»: yes only for the current version (the agents and the screens ask before quoting a procedure)
	r.With(read).Get("/quality/docs/{id}/cite", ep(s, 200, func(c context.Context, o string, a bizrec.Actor, r *http.Request, _ none) (any, error) {
		return q.Cite(c, o, a, chi.URLParam(r, "id"))
	}))

	r.With(read).Get("/quality/competence", ep(s, 200, func(c context.Context, o string, a bizrec.Actor, r *http.Request, _ none) (any, error) {
		return q.Matrix(c, o, a, office(r))
	}))
	r.With(write).Post("/quality/requirements", ep(s, 201, func(c context.Context, o string, a bizrec.Actor, _ *http.Request, in qehsops.RequirementInput) (any, error) {
		return q.SaveRequirement(c, o, a, in)
	}))
	r.With(write).Post("/quality/competence", ep(s, 201, func(c context.Context, o string, a bizrec.Actor, _ *http.Request, in competenceReq) (any, error) {
		return q.RecordCompetence(c, o, a, in.RequirementID, in.PersonID, in.CompletedOn, in.Evidence)
	}))
	r.With(write).Post("/quality/hours", ep(s, 200, func(c context.Context, o string, a bizrec.Actor, _ *http.Request, in qehsops.HoursInput) (any, error) {
		return q.SaveHours(c, o, a, in)
	}))
}
