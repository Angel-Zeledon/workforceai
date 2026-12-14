package api

import (
	"bytes"
	"context"
	"errors"
	"fmt"
	"io"
	"mime/multipart"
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
	"aiworkforce/backend/internal/imagenorm"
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
	in := audit.PackInput{Org: s.org(r), Period: period, By: by, From: from, To: to, Records: recs, Chain: rep, Now: now}
	// signed with the evidence key of the company (the one of the compliance export) when it is configured
	if sg, ok := s.Evidence.(interface {
		SignManifest(data []byte) (string, string, string, error)
	}); ok && s.Evidence != nil {
		in.Sign = sg.SignManifest
	}
	m, err := audit.WritePeriodPack(&out, in)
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
	if m.KeyFingerprint != "" {
		h.Set("X-Pack-Key-Fingerprint", m.KeyFingerprint)
	}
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
	r.Body = http.MaxBytesReader(w, r.Body, p2pMaxBody)
	if err := r.ParseMultipartForm(8 << 20); err != nil {
		s.fail(w, domain.ErrInvalid)
		return
	}
	ctx := application.WithOrg(r.Context(), s.org(r))
	by := application.ActorFrom(r.Context(), "user")
	country := r.FormValue("country")
	policy := s.SoD.ExpensePolicy(ctx, country)
	var lines []finrules.ExpenseLine
	name := ""
	if fhs := r.MultipartForm.File["file"]; len(fhs) > 0 {
		f, err := fhs[0].Open()
		if err != nil {
			s.fail(w, domain.ErrInvalid)
			return
		}
		data, err := io.ReadAll(io.LimitReader(f, finrules.MaxMatchFile+1))
		f.Close()
		if err != nil || len(data) > finrules.MaxMatchFile {
			s.fail(w, domain.ErrInvalid)
			return
		}
		rows, err := finrules.ReadTable(fhs[0].Filename, data)
		if err != nil {
			s.fail(w, errInvalidWith(err))
			return
		}
		if lines, err = finrules.ExpenseLinesFromTable(rows); err != nil {
			s.fail(w, errInvalidWith(err))
			return
		}
		name = fhs[0].Filename
	}
	var doubts []finrules.ExpenseFinding
	if photos := r.MultipartForm.File["photos"]; len(photos) > 0 {
		if len(photos) > 20 {
			s.fail(w, errInvalidWith(errText("Sube hasta 20 fotos por vez.")))
			return
		}
		person := strings.TrimSpace(r.FormValue("person"))
		if person == "" {
			person = by
		}
		row := len(lines) + 2
		for _, fh := range photos {
			rr, err := s.readReceiptPhoto(ctx, fh, person, policy.Currency, row)
			if err != nil {
				s.fail(w, err)
				return
			}
			if name == "" {
				name = fh.Filename
			}
			for _, d := range rr.Doubts {
				doubts = append(doubts, finrules.ExpenseFinding{Row: row, Person: person, Kind: "photo_doubt", Severity: "review", Message: fh.Filename + ": " + d})
			}
			lines = append(lines, rr.Line)
			row++
		}
	}
	if len(lines) == 0 {
		s.fail(w, errInvalidWith(errText("Sube el reporte de gastos (Excel o CSV) o fotos de los comprobantes.")))
		return
	}
	out, err := s.SoD.ReviewExpenseReport(ctx, by, country, name, lines, parseRates(r.FormValue("rates")))
	if err != nil {
		s.fail(w, err)
		return
	}
	out.Result.Findings = append(out.Result.Findings, doubts...)
	out.Review += len(doubts)
	writeJSON(w, 200, out)
}

// readReceiptPhoto reads one photo of a receipt through the same OCR the drive uses (data policy, budget and ledger
// apply) and turns its text into an expense line. A photo that cannot be read is a sentence, never a failure of the
// whole report.
func (s *server) readReceiptPhoto(ctx context.Context, fh *multipart.FileHeader, person, cur string, row int) (finrules.ReceiptReading, error) {
	f, err := fh.Open()
	if err != nil {
		return finrules.ReceiptReading{}, domain.ErrInvalid
	}
	data, err := io.ReadAll(io.LimitReader(f, imagenorm.DefaultMaxInput+1))
	f.Close()
	if err != nil || len(data) > imagenorm.DefaultMaxInput {
		return finrules.ReceiptReading{}, errInvalidWith(errText("La foto «" + fh.Filename + "» es demasiado grande."))
	}
	bad := func(msg string) finrules.ReceiptReading {
		rr := finrules.ReadReceiptText("", person, cur, row)
		rr.Doubts = []string{msg}
		return rr
	}
	img, err := imagenorm.Normalize(data, imagenorm.Options{})
	if err != nil {
		return bad("El archivo no es una imagen que se pueda leer (usa JPG o PNG)."), nil
	}
	var rd application.OCRRuntime = s.ReceiptOCR
	if rd == nil && s.Orch != nil {
		rd = s.Orch
	}
	if rd == nil {
		return bad("La lectura de fotos no está disponible en este momento: captura el gasto a mano."), nil
	}
	resp, err := rd.OCR(ctx, application.OCRRequest{Images: []application.ImagePart{{Name: fh.Filename, Mime: img.Mime, Data: img.Data, Page: 1, Width: img.Width, Height: img.Height}}})
	if err != nil {
		var ex *application.Exceeded
		switch {
		case errors.As(err, &ex):
			return bad("Se llegó al tope de gasto de la empresa: no se pudo leer la foto."), nil
		case errors.Is(err, application.ErrOCRUnavailable):
			return bad("Ningún proveedor permitido por la empresa puede leer imágenes: captura el gasto a mano."), nil
		}
		return bad("No se pudo leer la foto. Inténtalo de nuevo."), nil
	}
	var text strings.Builder
	for _, p := range resp.Pages {
		text.WriteString(p.Text())
	}
	return finrules.ReadReceiptText(text.String(), person, cur, row), nil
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
