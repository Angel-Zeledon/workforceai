package api

import (
	"bytes"
	"fmt"
	"net/http"
	"strconv"
	"strings"
	"time"

	"github.com/go-chi/chi/v5"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/audit"
	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/finrules"
)

// GET  /finance/periods/{period}/auditor-pack   finance|compliance   signed zip of the period (YYYY-MM, YYYY-Qn or YYYY)
// POST /finance/expenses/review                 finance|compliance|business   multipart «file» + country (+ rates=USD:18.5,EUR:20)
// GET|PUT /finance/expenses/policy              finance|business     ?country=MX
func (s *server) mountFinPack(r chi.Router) {
	if s.SoD == nil {
		return
	}
	r.Get("/finance/periods/{period}/auditor-pack", s.finWrite(s.auditorPack, auth.FuncFinance, auth.FuncCompliance))
	r.Post("/finance/expenses/review", s.finWrite(s.expenseReview, auth.FuncFinance, auth.FuncCompliance, auth.FuncBusiness))
	r.Get("/finance/expenses/policy", s.finWrite(s.expensePolicyGet, auth.FuncFinance, auth.FuncCompliance, auth.FuncBusiness))
	r.Put("/finance/expenses/policy", s.finWrite(s.expensePolicyPut, auth.FuncFinance, auth.FuncBusiness))
}

func (s *server) auditorPack(w http.ResponseWriter, r *http.Request) {
	period := chi.URLParam(r, "period")
	from, to, ok := audit.PeriodRange(period)
	if !ok || s.Audit == nil {
		s.fail(w, errInvalidWith(errText("El periodo va como 2026-11, 2026-Q4 o 2026.")))
		return
	}
	_ = http.NewResponseController(w).SetWriteDeadline(time.Now().Add(10 * time.Minute))
	var buf bytes.Buffer
	res, err := s.Audit.Export(r.Context(), domain.AuditQuery{From: &from, To: &to}, application.ExportJSONL, &buf)
	if err != nil {
		s.fail(w, err)
		return
	}
	if res.Capped {
		s.fail(w, errInvalidWith(errText("El periodo tiene demasiados movimientos para un solo paquete: pide un periodo más corto (por mes).")))
		return
	}
	recs, err := audit.ReadJSONL(buf.Bytes())
	if err != nil {
		s.fail(w, err)
		return
	}
	rep, err := s.Audit.Verify(r.Context(), nil)
	if err != nil {
		s.fail(w, err)
		return
	}
	by := application.ActorFrom(r.Context(), "user")
	now := time.Now().UTC()
	var out bytes.Buffer
	m, err := audit.WritePeriodPack(&out, audit.PackInput{Org: s.org(r), Period: period, By: by, From: from, To: to, Records: recs, Chain: rep, Now: now})
	if err != nil {
		s.fail(w, err)
		return
	}
	if s.SoD.Rec != nil { // the issue itself is in the chain: the manifest hash is what proves the pack is the issued one
		s.SoD.Rec.Audit(application.WithOrg(r.Context(), s.org(r)), domain.AuditLog{Actor: by, Action: audit.PackAction, Entity: "period", EntityID: period,
			Details: map[string]any{"manifest_sha256": audit.PackSum(m), "head_seq": m.HeadSeq, "head_hash": m.HeadHash, "entries": len(recs), "chain_ok": m.ChainOK}})
	}
	h := w.Header()
	h.Set("Content-Type", "application/zip")
	h.Set("Content-Disposition", fmt.Sprintf(`attachment; filename="paquete-auditor-%s.zip"`, strings.NewReplacer("/", "-", " ", "").Replace(period)))
	h.Set("Cache-Control", "no-store")
	h.Set("X-Pack-Manifest-Sha256", audit.PackSum(m))
	h.Set("X-Audit-Chain-OK", strconv.FormatBool(m.ChainOK))
	_, _ = w.Write(out.Bytes())
}

func parseRates(v string) map[string]float64 {
	out := map[string]float64{}
	for _, p := range strings.FieldsFunc(v, func(r rune) bool { return r == ',' || r == ';' }) {
		kv := strings.SplitN(strings.TrimSpace(p), ":", 2)
		if len(kv) != 2 {
			continue
		}
		if n, err := strconv.ParseFloat(strings.TrimSpace(kv[1]), 64); err == nil && n > 0 {
			out[strings.ToUpper(strings.TrimSpace(kv[0]))] = n
		}
	}
	return out
}

func (s *server) expenseReview(w http.ResponseWriter, r *http.Request) {
	name, data, ok := s.readFile(w, r, "file")
	if !ok {
		return
	}
	rows, err := finrules.ReadTable(name, data)
	if err != nil {
		s.fail(w, errInvalidWith(err))
		return
	}
	lines, err := finrules.ExpenseLinesFromTable(rows)
	if err != nil {
		s.fail(w, errInvalidWith(err))
		return
	}
	ctx := application.WithOrg(r.Context(), s.org(r))
	out, err := s.SoD.ReviewExpenseReport(ctx, application.ActorFrom(r.Context(), "user"), r.FormValue("country"), name, lines, parseRates(r.FormValue("rates")))
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, 200, out)
}

func (s *server) expensePolicyGet(w http.ResponseWriter, r *http.Request) {
	writeJSON(w, 200, s.SoD.ExpensePolicy(application.WithOrg(r.Context(), s.org(r)), r.URL.Query().Get("country")))
}

func (s *server) expensePolicyPut(w http.ResponseWriter, r *http.Request) {
	var p finrules.ExpensePolicy
	if err := s.decode(w, r, &p); err != nil {
		s.fail(w, err)
		return
	}
	ctx := application.WithOrg(r.Context(), s.org(r))
	if err := s.SoD.SetExpensePolicy(ctx, application.ActorFrom(r.Context(), "user"), p); err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, 200, s.SoD.ExpensePolicy(ctx, p.Country))
}

