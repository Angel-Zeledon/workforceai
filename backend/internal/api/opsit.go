package api

import (
	"io"
	"net/http"
	"strconv"
	"strings"
	"time"

	"github.com/go-chi/chi/v5"

	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/drive"
	"aiworkforce/backend/internal/opsit"
)

// Operations and IT (internal/opsit, migration 1540): frontline capture (photo and voice to a draft that only a person
// confirms), guided forms, procedures with a review date, the IT window (Ventanilla), access flows with evidence, change
// windows and the CAB, the ITSM hand-off, and the asset and license inventory.
//
// Every rule lives in opsit; a handler only says who asks. Drafts, tickets and access requests are never cached.

func (s *server) mountOpsIT(r chi.Router) {
	if s.OpsIT == nil {
		return
	}
	r.Route("/opsit", func(r chi.Router) {
		r.Use(s.can(auth.PermActivityRead)) // every role holds it; opsit decides who may do what
		r.Use(noStore)
		r.Get("/forms", s.opForms)
		r.Post("/forms/check", s.opFormCheck)
		r.Get("/form-runs", s.opFormRuns)
		r.Post("/form-runs", s.opFormSave)

		r.Get("/captures", s.opCaptures)
		r.Post("/captures", s.opCaptureNew)
		r.Post("/captures/notice-draft", s.opNoticeDraft)
		r.Get("/captures/{id}", s.opCaptureGet)
		r.Post("/captures/{id}/confirm", s.opCaptureConfirm)
		r.Post("/captures/{id}/discard", s.opCaptureDiscard)
		r.Get("/captures/{id}/reconcile", s.opCaptureReconcile)
		r.Get("/captures/{id}/export", s.opCaptureExport)
		r.Get("/count-patterns", s.opPatterns)

		r.Get("/sops", s.opSOPs)
		r.Post("/sops/import", s.opSOPImport)
		r.Get("/sops/{id}", s.opSOPGet)
		r.Put("/sops/{id}", s.opSOPEdit)
		r.Post("/sops/{id}/publish", s.opSOPPublish)
		r.Post("/sops/{id}/runs", s.opRunStart)
		r.Get("/runs/{id}", s.opRunGet)
		r.Post("/runs/{id}/steps/{n}", s.opRunStep)
		r.Get("/validity", s.opValidities)
		r.Put("/validity", s.opValiditySet)

		r.Get("/desk/settings", s.opDeskSettings)
		r.Put("/desk/settings", s.opDeskSettingsPut)
		r.Get("/tickets", s.opTickets)
		r.Post("/tickets", s.opTicketOpen)
		r.Get("/tickets/{id}", s.opTicketGet)
		r.Post("/tickets/{id}/notes", s.opTicketNote)
		r.Post("/tickets/{id}/status", s.opTicketStatus)

		r.Get("/access/templates", s.opTemplates)
		r.Put("/access/templates", s.opTemplateSave)
		r.Get("/access/requests", s.opAccessList)
		r.Post("/access/requests", s.opAccessNew)
		r.Post("/access/requests/{id}/approve", s.opAccessApprove)
		r.Post("/access/requests/{id}/reject", s.opAccessReject)
		r.Post("/access/requests/{id}/cancel", s.opAccessCancel)
		r.Post("/access/requests/{id}/items/{idx}/done", s.opAccessDone)
		r.Get("/access/requests/{id}/evidence", s.opAccessEvidence)
		r.Get("/access/holdings/{user}", s.opHoldings)
		r.Get("/access/ghosts", s.opGhosts)
		r.Get("/access/expiring", s.opExpiring)
		r.Get("/access/drift", s.opDrift)

		r.Get("/changes/windows", s.opWindows)
		r.Post("/changes/windows", s.opWindowSave)
		r.Delete("/changes/windows/{id}", s.opWindowDelete)
		r.Get("/changes/rfcs", s.opRFCs)
		r.Post("/changes/rfcs", s.opRFCSave)
		r.Post("/changes/rfcs/{id}/submit", s.opRFCSubmit)
		r.Post("/changes/rfcs/{id}/decide", s.opRFCDecide)
		r.Post("/changes/rfcs/{id}/close", s.opRFCClose)
		r.Get("/changes/agenda", s.opAgenda)

		r.Get("/handoffs", s.opHandoffs)
		r.Post("/handoffs", s.opHandoffNew)
		r.Post("/handoffs/{id}/confirm", s.opHandoffConfirm)
		r.Post("/handoffs/{id}/sent", s.opHandoffSent)
		r.Post("/handoffs/{id}/send", s.opHandoffSend)

		r.Post("/inventory/assets", s.opAssetsImport)
		r.Post("/inventory/licenses", s.opLicensesImport)
		r.Get("/inventory", s.opInventory)

		r.Get("/metrics/ops", s.opMetricsOps)
		r.Get("/metrics/it", s.opMetricsIT)
	})
}

func (s *server) opActor(r *http.Request) opsit.Actor {
	id := s.viewer(r).UserID
	if id == "" && !s.AuthEnabled {
		id = "local-admin"
	}
	a := opsit.Actor{ID: id, Business: s.isBusiness(r), Platform: s.isPlatform(r), Led: s.ledDepartments(r), Member: map[string]bool{}}
	if m := s.quotaModel(r); m != nil {
		for _, o := range m.MemberOfficesOf(id) {
			a.Member[o] = true
		}
	}
	return a
}

// opFail writes the sentence a person can read.
func (s *server) opFail(w http.ResponseWriter, err error) { s.hlFail(w, err) }

// op runs a call and writes its answer as JSON.
func opDo[T any](s *server, w http.ResponseWriter, r *http.Request, fn func(org string, a opsit.Actor) (T, error)) {
	out, err := fn(s.org(r), s.opActor(r))
	if err != nil {
		s.opFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, out)
}

func opBody[T any](s *server, w http.ResponseWriter, r *http.Request) (T, bool) {
	var in T
	if err := s.decode(w, r, &in); err != nil {
		s.fail(w, err)
		return in, false
	}
	return in, true
}

func (s *server) opForms(w http.ResponseWriter, r *http.Request) {
	writeJSON(w, http.StatusOK, map[string]any{"forms": opsit.Forms()})
}

func (s *server) opFormCheck(w http.ResponseWriter, r *http.Request) {
	in, ok := opBody[opsit.FormInput](s, w, r)
	if !ok {
		return
	}
	fs, err := opsit.Verify(in.Form, in.Values, in.Rows, time.Now())
	if err != nil {
		s.opFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"findings": list(fs)})
}

func (s *server) opFormRuns(w http.ResponseWriter, r *http.Request) {
	opDo(s, w, r, func(org string, a opsit.Actor) (map[string]any, error) {
		out, err := s.OpsIT.FormRuns(r.Context(), org, a, r.URL.Query().Get("dept"), r.URL.Query().Get("form"))
		return map[string]any{"runs": list(out)}, err
	})
}

func (s *server) opFormSave(w http.ResponseWriter, r *http.Request) {
	in, ok := opBody[opsit.FormInput](s, w, r)
	if !ok {
		return
	}
	opDo(s, w, r, func(org string, a opsit.Actor) (opsit.FormRun, error) {
		return s.OpsIT.SaveForm(r.Context(), org, a, in)
	})
}

// ---- captures ----

func (s *server) opCaptures(w http.ResponseWriter, r *http.Request) {
	opDo(s, w, r, func(org string, a opsit.Actor) (map[string]any, error) {
		out, err := s.OpsIT.Captures(r.Context(), org, a, r.URL.Query().Get("dept"))
		return map[string]any{"captures": list(out)}, err
	})
}

// opCaptureNew takes a photo (multipart «image») or a dictated text and returns a DRAFT. The image is read and dropped.
func (s *server) opCaptureNew(w http.ResponseWriter, r *http.Request) {
	r.Body = http.MaxBytesReader(w, r.Body, opsit.MaxImageBytes+(1<<20))
	if err := r.ParseMultipartForm(8 << 20); err != nil {
		codeErr(w, http.StatusRequestEntityTooLarge, "too_large", "La foto es demasiado grande. Toma otra con menos resolución.")
		return
	}
	in := opsit.CaptureInput{Dept: r.FormValue("dept"), Kind: r.FormValue("kind"), Shift: r.FormValue("shift"), Text: r.FormValue("text"), Locale: r.FormValue("locale")}
	if f, h, err := r.FormFile("image"); err == nil {
		defer f.Close()
		b, err := io.ReadAll(io.LimitReader(f, opsit.MaxImageBytes+1))
		if err != nil {
			codeErr(w, http.StatusBadRequest, "invalid", "No se pudo leer la foto. Intenta de nuevo.")
			return
		}
		in.Image, in.Name = b, h.Filename
	}
	opDo(s, w, r, func(org string, a opsit.Actor) (opsit.Capture, error) {
		return s.OpsIT.Capture(r.Context(), org, a, in)
	})
}

func (s *server) opNoticeDraft(w http.ResponseWriter, r *http.Request) {
	in, ok := opBody[struct {
		Text string `json:"text"`
	}](s, w, r)
	if !ok {
		return
	}
	if why := opsit.OutOfScope(in.Text); why != "" {
		codeErr(w, http.StatusBadRequest, "invalid", "El texto trae datos de personas (nómina, médicos o de identidad). Quítalos del aviso.")
		return
	}
	writeJSON(w, http.StatusOK, opsit.DraftNotice(in.Text))
}

func (s *server) opCaptureGet(w http.ResponseWriter, r *http.Request) {
	opDo(s, w, r, func(org string, a opsit.Actor) (opsit.Capture, error) {
		return s.OpsIT.CaptureGet(r.Context(), org, a, chi.URLParam(r, "id"))
	})
}

func (s *server) opCaptureConfirm(w http.ResponseWriter, r *http.Request) {
	in, ok := opBody[opsit.ConfirmInput](s, w, r)
	if !ok {
		return
	}
	opDo(s, w, r, func(org string, a opsit.Actor) (opsit.Capture, error) {
		return s.OpsIT.Confirm(r.Context(), org, a, chi.URLParam(r, "id"), in)
	})
}

func (s *server) opCaptureDiscard(w http.ResponseWriter, r *http.Request) {
	opDo(s, w, r, func(org string, a opsit.Actor) (map[string]bool, error) {
		return map[string]bool{"ok": true}, s.OpsIT.Discard(r.Context(), org, a, chi.URLParam(r, "id"))
	})
}

func opTol(r *http.Request) opsit.ReconcileOptions {
	o := opsit.ReconcileOptions{TolerancePct: 2}
	if v, err := strconv.ParseFloat(r.URL.Query().Get("tolerance_pct"), 64); err == nil && v >= 0 && v <= 100 {
		o.TolerancePct = v
	}
	if v, err := strconv.ParseFloat(r.URL.Query().Get("tolerance_abs"), 64); err == nil && v >= 0 {
		o.ToleranceAbs = v
	}
	return o
}

func (s *server) opCaptureReconcile(w http.ResponseWriter, r *http.Request) {
	opDo(s, w, r, func(org string, a opsit.Actor) (opsit.Reconciliation, error) {
		return s.OpsIT.ReconcileCapture(r.Context(), org, a, chi.URLParam(r, "id"), opTol(r))
	})
}

func (s *server) opCaptureExport(w http.ResponseWriter, r *http.Request) {
	b, err := s.OpsIT.ExportCSV(r.Context(), s.org(r), s.opActor(r), chi.URLParam(r, "id"))
	if err != nil {
		s.opFail(w, err)
		return
	}
	w.Header().Set("Content-Type", "text/csv; charset=utf-8")
	w.Header().Set("Content-Disposition", `attachment; filename="captura.csv"`)
	_, _ = w.Write(b)
}

func (s *server) opPatterns(w http.ResponseWriter, r *http.Request) {
	opDo(s, w, r, func(org string, a opsit.Actor) (map[string]any, error) {
		out, err := s.OpsIT.Patterns(r.Context(), org, a, r.URL.Query().Get("dept"), opTol(r))
		return map[string]any{"patterns": list(out)}, err
	})
}

// ---- procedures and validity ----

func (s *server) opSOPs(w http.ResponseWriter, r *http.Request) {
	opDo(s, w, r, func(org string, a opsit.Actor) (map[string]any, error) {
		out, err := s.OpsIT.SOPs(r.Context(), org, a, r.URL.Query().Get("dept"))
		return map[string]any{"sops": list(out)}, err
	})
}

// opSOPImport reads a Word, Excel, PDF or text file (multipart «file») into a draft procedure.
func (s *server) opSOPImport(w http.ResponseWriter, r *http.Request) {
	r.Body = http.MaxBytesReader(w, r.Body, 12<<20)
	if err := r.ParseMultipartForm(8 << 20); err != nil {
		codeErr(w, http.StatusRequestEntityTooLarge, "too_large", "El archivo es demasiado grande (máximo 10 MB).")
		return
	}
	f, h, err := r.FormFile("file")
	if err != nil {
		codeErr(w, http.StatusBadRequest, "invalid", "Elige el archivo del procedimiento (Word, Excel, PDF o texto).")
		return
	}
	defer f.Close()
	b, err := io.ReadAll(io.LimitReader(f, 10<<20+1))
	if err != nil || len(b) > 10<<20 {
		codeErr(w, http.StatusRequestEntityTooLarge, "too_large", "El archivo es demasiado grande (máximo 10 MB).")
		return
	}
	ex := drive.Extract(h.Filename, b, 200000)
	if !ex.Extracted || strings.TrimSpace(ex.Text) == "" {
		msg := "No se pudo leer texto de ese archivo."
		if ex.Scanned {
			msg = "El PDF es una imagen escaneada: no trae texto que leer. Pásalo a Word o Excel, o sube una versión con texto."
		}
		codeErr(w, http.StatusBadRequest, "invalid", msg)
		return
	}
	in := opsit.ImportInput{Dept: r.FormValue("dept"), Name: h.Filename, Text: ex.Text, Layout: r.FormValue("layout")}
	opDo(s, w, r, func(org string, a opsit.Actor) (opsit.SOP, error) { return s.OpsIT.ImportSOP(r.Context(), org, a, in) })
}

func (s *server) opSOPGet(w http.ResponseWriter, r *http.Request) {
	opDo(s, w, r, func(org string, a opsit.Actor) (opsit.SOPView, error) {
		return s.OpsIT.SOPGet(r.Context(), org, a, chi.URLParam(r, "id"))
	})
}

func (s *server) opSOPEdit(w http.ResponseWriter, r *http.Request) {
	in, ok := opBody[opsit.SOPEdit](s, w, r)
	if !ok {
		return
	}
	opDo(s, w, r, func(org string, a opsit.Actor) (opsit.SOP, error) {
		return s.OpsIT.EditSOP(r.Context(), org, a, chi.URLParam(r, "id"), in)
	})
}

func (s *server) opSOPPublish(w http.ResponseWriter, r *http.Request) {
	in, ok := opBody[opsit.PublishInput](s, w, r)
	if !ok {
		return
	}
	opDo(s, w, r, func(org string, a opsit.Actor) (opsit.SOP, error) {
		return s.OpsIT.PublishSOP(r.Context(), org, a, chi.URLParam(r, "id"), in)
	})
}

func (s *server) opRunStart(w http.ResponseWriter, r *http.Request) {
	opDo(s, w, r, func(org string, a opsit.Actor) (opsit.SOPRun, error) {
		return s.OpsIT.StartRun(r.Context(), org, a, chi.URLParam(r, "id"))
	})
}

func (s *server) opRunGet(w http.ResponseWriter, r *http.Request) {
	opDo(s, w, r, func(org string, a opsit.Actor) (opsit.SOPRun, error) {
		return s.OpsIT.RunGet(r.Context(), org, a, chi.URLParam(r, "id"))
	})
}

func (s *server) opRunStep(w http.ResponseWriter, r *http.Request) {
	in, ok := opBody[struct {
		NA   bool   `json:"na"`
		Note string `json:"note"`
	}](s, w, r)
	if !ok {
		return
	}
	n, err := strconv.Atoi(chi.URLParam(r, "n"))
	if err != nil {
		codeErr(w, http.StatusBadRequest, "invalid", "Ese paso no existe.")
		return
	}
	opDo(s, w, r, func(org string, a opsit.Actor) (opsit.SOPRun, error) {
		return s.OpsIT.RunStepDone(r.Context(), org, a, chi.URLParam(r, "id"), n, in.NA, in.Note)
	})
}

func (s *server) opValidities(w http.ResponseWriter, r *http.Request) {
	opDo(s, w, r, func(org string, a opsit.Actor) (map[string]any, error) {
		out, err := s.OpsIT.Validities(r.Context(), org, a, r.URL.Query().Get("dept"))
		return map[string]any{"documents": list(out)}, err
	})
}

func (s *server) opValiditySet(w http.ResponseWriter, r *http.Request) {
	in, ok := opBody[opsit.ValidityInput](s, w, r)
	if !ok {
		return
	}
	opDo(s, w, r, func(org string, a opsit.Actor) (opsit.Validity, error) {
		return s.OpsIT.SetValidity(r.Context(), org, a, in)
	})
}

// ---- IT desk ----

func (s *server) opDeskSettings(w http.ResponseWriter, r *http.Request) {
	opDo(s, w, r, func(org string, a opsit.Actor) (opsit.DeskSettings, error) {
		return s.OpsIT.DeskSettings(r.Context(), org)
	})
}

func (s *server) opDeskSettingsPut(w http.ResponseWriter, r *http.Request) {
	in, ok := opBody[opsit.DeskSettings](s, w, r)
	if !ok {
		return
	}
	opDo(s, w, r, func(org string, a opsit.Actor) (opsit.DeskSettings, error) {
		return s.OpsIT.SaveDeskSettings(r.Context(), org, a, in)
	})
}

func (s *server) opTickets(w http.ResponseWriter, r *http.Request) {
	opDo(s, w, r, func(org string, a opsit.Actor) (map[string]any, error) {
		out, err := s.OpsIT.Tickets(r.Context(), org, a, r.URL.Query().Get("status"))
		return map[string]any{"tickets": list(out)}, err
	})
}

func (s *server) opTicketOpen(w http.ResponseWriter, r *http.Request) {
	in, ok := opBody[opsit.TicketInput](s, w, r)
	if !ok {
		return
	}
	opDo(s, w, r, func(org string, a opsit.Actor) (opsit.Ticket, error) {
		return s.OpsIT.OpenTicket(r.Context(), org, a, in)
	})
}

func (s *server) opTicketGet(w http.ResponseWriter, r *http.Request) {
	opDo(s, w, r, func(org string, a opsit.Actor) (opsit.TicketView, error) {
		return s.OpsIT.TicketGet(r.Context(), org, a, chi.URLParam(r, "id"))
	})
}

func (s *server) opTicketNote(w http.ResponseWriter, r *http.Request) {
	in, ok := opBody[struct {
		Text     string `json:"text"`
		Internal bool   `json:"internal"`
	}](s, w, r)
	if !ok {
		return
	}
	opDo(s, w, r, func(org string, a opsit.Actor) (opsit.TicketView, error) {
		return s.OpsIT.TicketNote(r.Context(), org, a, chi.URLParam(r, "id"), in.Text, in.Internal)
	})
}

func (s *server) opTicketStatus(w http.ResponseWriter, r *http.Request) {
	in, ok := opBody[struct {
		Status   string `json:"status"`
		Assignee string `json:"assignee"`
	}](s, w, r)
	if !ok {
		return
	}
	opDo(s, w, r, func(org string, a opsit.Actor) (opsit.TicketView, error) {
		return s.OpsIT.TicketStatus(r.Context(), org, a, chi.URLParam(r, "id"), in.Status, in.Assignee)
	})
}

// ---- access ----

func (s *server) opTemplates(w http.ResponseWriter, r *http.Request) {
	opDo(s, w, r, func(org string, a opsit.Actor) (map[string]any, error) {
		out, err := s.OpsIT.Templates(r.Context(), org, a)
		return map[string]any{"templates": list(out)}, err
	})
}

func (s *server) opTemplateSave(w http.ResponseWriter, r *http.Request) {
	in, ok := opBody[struct {
		Scope string               `json:"scope"`
		Key   string               `json:"key"`
		Label string               `json:"label"`
		Items []opsit.TemplateItem `json:"items"`
	}](s, w, r)
	if !ok {
		return
	}
	opDo(s, w, r, func(org string, a opsit.Actor) (opsit.Template, error) {
		return s.OpsIT.SaveTemplate(r.Context(), org, a, in.Scope, in.Key, in.Label, in.Items)
	})
}

func (s *server) opAccessList(w http.ResponseWriter, r *http.Request) {
	opDo(s, w, r, func(org string, a opsit.Actor) (map[string]any, error) {
		out, err := s.OpsIT.AccessRequests(r.Context(), org, a, r.URL.Query().Get("status"))
		return map[string]any{"requests": list(out)}, err
	})
}

func (s *server) opAccessNew(w http.ResponseWriter, r *http.Request) {
	in, ok := opBody[opsit.AccessInput](s, w, r)
	if !ok {
		return
	}
	opDo(s, w, r, func(org string, a opsit.Actor) (opsit.AccessRequest, error) {
		return s.OpsIT.RequestAccess(r.Context(), org, a, in)
	})
}

func (s *server) opAccessApprove(w http.ResponseWriter, r *http.Request) {
	in, ok := opBody[struct {
		Note         string `json:"note"`
		ConflictNote string `json:"conflict_note"`
	}](s, w, r)
	if !ok {
		return
	}
	opDo(s, w, r, func(org string, a opsit.Actor) (opsit.AccessRequest, error) {
		return s.OpsIT.Approve(r.Context(), org, a, chi.URLParam(r, "id"), in.Note, in.ConflictNote)
	})
}

func (s *server) opAccessReject(w http.ResponseWriter, r *http.Request) {
	in, ok := opBody[struct {
		Reason string `json:"reason"`
	}](s, w, r)
	if !ok {
		return
	}
	opDo(s, w, r, func(org string, a opsit.Actor) (opsit.AccessRequest, error) {
		return s.OpsIT.Reject(r.Context(), org, a, chi.URLParam(r, "id"), in.Reason)
	})
}

func (s *server) opAccessCancel(w http.ResponseWriter, r *http.Request) {
	opDo(s, w, r, func(org string, a opsit.Actor) (opsit.AccessRequest, error) {
		return s.OpsIT.Cancel(r.Context(), org, a, chi.URLParam(r, "id"))
	})
}

func (s *server) opAccessDone(w http.ResponseWriter, r *http.Request) {
	in, ok := opBody[struct {
		Evidence string `json:"evidence"`
		Skip     bool   `json:"skip"`
	}](s, w, r)
	if !ok {
		return
	}
	idx, err := strconv.Atoi(chi.URLParam(r, "idx"))
	if err != nil {
		codeErr(w, http.StatusBadRequest, "invalid", "Esa línea no existe.")
		return
	}
	opDo(s, w, r, func(org string, a opsit.Actor) (opsit.AccessRequest, error) {
		return s.OpsIT.Done(r.Context(), org, a, chi.URLParam(r, "id"), idx, in.Evidence, in.Skip)
	})
}

func (s *server) opAccessEvidence(w http.ResponseWriter, r *http.Request) {
	b, err := s.OpsIT.Evidence(r.Context(), s.org(r), s.opActor(r), chi.URLParam(r, "id"))
	if err != nil {
		s.opFail(w, err)
		return
	}
	w.Header().Set("Content-Type", "text/csv; charset=utf-8")
	w.Header().Set("Content-Disposition", `attachment; filename="evidencia-accesos.csv"`)
	_, _ = w.Write(b)
}

func (s *server) opHoldings(w http.ResponseWriter, r *http.Request) {
	opDo(s, w, r, func(org string, a opsit.Actor) (map[string]any, error) {
		out, err := s.OpsIT.Holdings(r.Context(), org, a, chi.URLParam(r, "user"))
		return map[string]any{"grants": list(out)}, err
	})
}

func (s *server) opGhosts(w http.ResponseWriter, r *http.Request) {
	opDo(s, w, r, func(org string, a opsit.Actor) (map[string]any, error) {
		out, err := s.OpsIT.GhostAccess(r.Context(), org, a)
		return map[string]any{"ghosts": list(out)}, err
	})
}

func (s *server) opExpiring(w http.ResponseWriter, r *http.Request) {
	days := 30
	if v, err := strconv.Atoi(r.URL.Query().Get("days")); err == nil && v > 0 && v <= 365 {
		days = v
	}
	opDo(s, w, r, func(org string, a opsit.Actor) (map[string]any, error) {
		out, err := s.OpsIT.Expiring(r.Context(), org, a, time.Duration(days)*24*time.Hour)
		return map[string]any{"grants": list(out)}, err
	})
}

func (s *server) opDrift(w http.ResponseWriter, r *http.Request) {
	opDo(s, w, r, func(org string, a opsit.Actor) (map[string]any, error) {
		out, err := s.OpsIT.StaleGrants(r.Context(), org, a)
		return map[string]any{"drift": list(out)}, err
	})
}

// ---- changes ----

func (s *server) opWindows(w http.ResponseWriter, r *http.Request) {
	opDo(s, w, r, func(org string, a opsit.Actor) (map[string]any, error) {
		out, err := s.OpsIT.Windows(r.Context(), org)
		return map[string]any{"windows": list(out)}, err
	})
}

func (s *server) opWindowSave(w http.ResponseWriter, r *http.Request) {
	in, ok := opBody[opsit.ChangeWindow](s, w, r)
	if !ok {
		return
	}
	opDo(s, w, r, func(org string, a opsit.Actor) (opsit.ChangeWindow, error) {
		return s.OpsIT.SaveWindow(r.Context(), org, a, in)
	})
}

func (s *server) opWindowDelete(w http.ResponseWriter, r *http.Request) {
	opDo(s, w, r, func(org string, a opsit.Actor) (map[string]bool, error) {
		return map[string]bool{"ok": true}, s.OpsIT.DeleteWindow(r.Context(), org, a, chi.URLParam(r, "id"))
	})
}

func (s *server) opRFCs(w http.ResponseWriter, r *http.Request) {
	opDo(s, w, r, func(org string, a opsit.Actor) (map[string]any, error) {
		out, err := s.OpsIT.RFCs(r.Context(), org, a, r.URL.Query().Get("status"))
		return map[string]any{"rfcs": list(out)}, err
	})
}

func (s *server) opRFCSave(w http.ResponseWriter, r *http.Request) {
	in, ok := opBody[opsit.RFCInput](s, w, r)
	if !ok {
		return
	}
	opDo(s, w, r, func(org string, a opsit.Actor) (opsit.RFCView, error) {
		return s.OpsIT.SaveRFC(r.Context(), org, a, in)
	})
}

func (s *server) opRFCSubmit(w http.ResponseWriter, r *http.Request) {
	opDo(s, w, r, func(org string, a opsit.Actor) (opsit.RFCView, error) {
		return s.OpsIT.SubmitRFC(r.Context(), org, a, chi.URLParam(r, "id"))
	})
}

func (s *server) opRFCDecide(w http.ResponseWriter, r *http.Request) {
	in, ok := opBody[struct {
		Approve bool   `json:"approve"`
		Note    string `json:"note"`
	}](s, w, r)
	if !ok {
		return
	}
	opDo(s, w, r, func(org string, a opsit.Actor) (opsit.RFCView, error) {
		return s.OpsIT.DecideRFC(r.Context(), org, a, chi.URLParam(r, "id"), in.Approve, in.Note)
	})
}

func (s *server) opRFCClose(w http.ResponseWriter, r *http.Request) {
	in, ok := opBody[struct {
		OK     bool   `json:"ok"`
		Result string `json:"result"`
	}](s, w, r)
	if !ok {
		return
	}
	opDo(s, w, r, func(org string, a opsit.Actor) (opsit.RFCView, error) {
		return s.OpsIT.CloseRFC(r.Context(), org, a, chi.URLParam(r, "id"), in.OK, in.Result)
	})
}

func (s *server) opAgenda(w http.ResponseWriter, r *http.Request) {
	opDo(s, w, r, func(org string, a opsit.Actor) (map[string]any, error) {
		out, err := s.OpsIT.Agenda(r.Context(), org, a)
		return map[string]any{"agenda": list(out)}, err
	})
}

// ---- ITSM hand-off ----

func (s *server) opHandoffs(w http.ResponseWriter, r *http.Request) {
	opDo(s, w, r, func(org string, a opsit.Actor) (map[string]any, error) {
		out, err := s.OpsIT.Handoffs(r.Context(), org, a)
		return map[string]any{"handoffs": list(out)}, err
	})
}

func (s *server) opHandoffNew(w http.ResponseWriter, r *http.Request) {
	in, ok := opBody[opsit.HandoffInput](s, w, r)
	if !ok {
		return
	}
	opDo(s, w, r, func(org string, a opsit.Actor) (opsit.Handoff, error) {
		return s.OpsIT.PrepareHandoff(r.Context(), org, a, in)
	})
}

func (s *server) opHandoffConfirm(w http.ResponseWriter, r *http.Request) {
	in, ok := opBody[struct {
		Title       string `json:"title"`
		Description string `json:"description"`
	}](s, w, r)
	if !ok {
		return
	}
	opDo(s, w, r, func(org string, a opsit.Actor) (opsit.Handoff, error) {
		return s.OpsIT.ConfirmHandoff(r.Context(), org, a, chi.URLParam(r, "id"), in.Title, in.Description)
	})
}

// opHandoffSend creates the ticket in the ITSM through the gateway after the person confirmed it. When it cannot (no
// connection, no write permission) the answer is the same hand-off with send_reason (a code) and the screen offers the
// manual flow; it is not an error.
func (s *server) opHandoffSend(w http.ResponseWriter, r *http.Request) {
	opDo(s, w, r, func(org string, a opsit.Actor) (opsit.Handoff, error) {
		return s.OpsIT.SendHandoff(r.Context(), org, a, chi.URLParam(r, "id"))
	})
}

func (s *server) opHandoffSent(w http.ResponseWriter, r *http.Request) {
	in, ok := opBody[struct {
		Ref string `json:"ref"`
	}](s, w, r)
	if !ok {
		return
	}
	opDo(s, w, r, func(org string, a opsit.Actor) (opsit.Handoff, error) {
		return s.OpsIT.MarkSent(r.Context(), org, a, chi.URLParam(r, "id"), in.Ref)
	})
}

// ---- inventory and metrics ----

func (s *server) opCSV(w http.ResponseWriter, r *http.Request, fn func(org string, a opsit.Actor, rd io.Reader) (opsit.ImportResult, error)) {
	r.Body = http.MaxBytesReader(w, r.Body, opsit.MaxCSVBytes+(1<<20))
	if err := r.ParseMultipartForm(8 << 20); err != nil {
		codeErr(w, http.StatusRequestEntityTooLarge, "too_large", "El archivo es demasiado grande (máximo 5 MB).")
		return
	}
	f, _, err := r.FormFile("file")
	if err != nil {
		codeErr(w, http.StatusBadRequest, "invalid", "Elige el archivo CSV.")
		return
	}
	defer f.Close()
	res, err := fn(s.org(r), s.opActor(r), f)
	if err != nil {
		s.opFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, res)
}

func (s *server) opAssetsImport(w http.ResponseWriter, r *http.Request) {
	s.opCSV(w, r, func(org string, a opsit.Actor, rd io.Reader) (opsit.ImportResult, error) {
		return s.OpsIT.ImportAssets(r.Context(), org, a, rd)
	})
}

func (s *server) opLicensesImport(w http.ResponseWriter, r *http.Request) {
	s.opCSV(w, r, func(org string, a opsit.Actor, rd io.Reader) (opsit.ImportResult, error) {
		return s.OpsIT.ImportLicenses(r.Context(), org, a, rd)
	})
}

func (s *server) opInventory(w http.ResponseWriter, r *http.Request) {
	opDo(s, w, r, func(org string, a opsit.Actor) (opsit.InventoryReport, error) {
		return s.OpsIT.Inventory(r.Context(), org, a)
	})
}

func opDays(r *http.Request) int {
	if v, err := strconv.Atoi(r.URL.Query().Get("days")); err == nil && v > 0 && v <= 365 {
		return v
	}
	return 30
}

func (s *server) opMetricsOps(w http.ResponseWriter, r *http.Request) {
	opDo(s, w, r, func(org string, a opsit.Actor) (opsit.MetricsView, error) {
		return s.OpsIT.OpsMetrics(r.Context(), org, a, r.URL.Query().Get("dept"), opDays(r))
	})
}

func (s *server) opMetricsIT(w http.ResponseWriter, r *http.Request) {
	opDo(s, w, r, func(org string, a opsit.Actor) (opsit.MetricsView, error) {
		return s.OpsIT.ITMetrics(r.Context(), org, a, opDays(r))
	})
}
