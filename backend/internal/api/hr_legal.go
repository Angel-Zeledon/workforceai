package api

import (
	"errors"
	"fmt"
	"io"
	"net/http"
	"strconv"
	"strings"
	"time"

	"github.com/go-chi/chi/v5"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/drive"
	"aiworkforce/backend/internal/hrlegal"
	"aiworkforce/backend/internal/officedoc"
)

// RR. HH. and Legal (internal/hrlegal): contract calendar, transparency pack, payroll pre-review, confidential cases,
// e-signature hand-off with the powers matrix, records of processing, rights requests, training and offboarding.
//
//	GET|PUT /hr-legal/settings                       who is who for these areas; channels, minimum wages, providers (direction, compliance)
//	GET     /hr-legal/report-channel?country=        the company's own channel for a sensitive matter (any member)
//	GET|POST /hr-legal/contracts, POST .../extract, POST /hr-legal/scan, GET /hr-legal/tasks, POST /hr-legal/tasks/{id}/done
//	GET /hr-legal/packs, POST .../{agent}/generate|sign|deliver, GET .../{agent}?format=json|docx|pdf|md
//	POST|GET /hr-legal/payroll/reviews ... ONLY the payroll owners the company named
//	/hr-legal/cases ... ONLY the people named in each case
//	/hr-legal/powers, /hr-legal/envelopes, /hr-legal/signing/check
//	/hr-legal/records, /hr-legal/dpia/{agent}, /hr-legal/rights, /hr-legal/training, /hr-legal/leavers
//
// Every rule is in hrlegal; a handler only says who asks. The cases and payroll answers are never cached.

func (s *server) mountHRLegal(r chi.Router) {
	if s.HRLegal == nil {
		return
	}
	read := s.can(auth.PermActivityRead) // every role holds it; hrlegal decides who may do what
	r.Route("/hr-legal", func(r chi.Router) {
		r.Use(read)
		r.Use(noStore)
		r.Get("/settings", s.hlSettingsGet)
		r.Put("/settings", s.hlSettingsPut)
		r.Get("/report-channel", s.hlChannel)
		s.mountHRLegalOps(r)

		r.Get("/contracts", s.hlContracts)
		r.Post("/contracts", s.hlContractSave)
		r.Post("/contracts/extract", s.hlContractExtract)
		r.Post("/scan", s.hlScan)
		r.Get("/tasks", s.hlTasks)
		r.Post("/tasks/{id}/done", s.hlTaskDone)

		r.Get("/packs", s.hlPacks)
		r.Post("/packs/{agent}/generate", s.hlPackGenerate)
		r.Get("/packs/{agent}", s.hlPackGet)
		r.Post("/packs/{agent}/sign", s.hlPackSign)
		r.Post("/packs/{agent}/deliver", s.hlPackDeliver)

		r.Get("/payroll/reviews", s.hlPayList)
		r.Post("/payroll/reviews", s.hlPayRun)
		r.Get("/payroll/reviews/{id}", s.hlPayGet)
		r.Post("/payroll/reviews/{id}/findings/{idx}/resolve", s.hlPayResolve)
		r.Post("/payroll/salary-changes", s.hlPaySalary)

		r.Get("/cases", s.hlCases)
		r.Post("/cases", s.hlCaseOpen)
		r.Get("/cases/{id}", s.hlCaseGet)
		r.Get("/cases/{id}/notes", s.hlCaseNotes)
		r.Post("/cases/{id}/notes", s.hlCaseNoteAdd)
		r.Post("/cases/{id}/members", s.hlCaseMember)
		r.Post("/cases/{id}/close", s.hlCaseClose)
		r.Post("/cases/{id}/release-hold", s.hlCaseRelease)
		r.Get("/cases/{id}/access-log", s.hlCaseLog)
		r.Get("/cases/{id}/export", s.hlCaseExport)

		r.Get("/powers", s.hlPowers)
		r.Post("/powers", s.hlPowerSave)
		r.Post("/signing/check", s.hlSignCheck)
		r.Get("/envelopes", s.hlEnvelopes)
		r.Post("/envelopes", s.hlEnvelopePrepare)
		r.Post("/envelopes/{id}/approve", s.hlEnvelopeApprove)
		r.Post("/envelopes/{id}/refresh", s.hlEnvelopeRefresh)
		r.Post("/envelopes/{id}/status", s.hlEnvelopeStatus)

		r.Get("/records", s.hlRecords)
		r.Post("/records/refresh", s.hlRecordsRefresh)
		r.Post("/records/{agent}/sign", s.hlRecordSign)
		r.Get("/dpia/{agent}", s.hlDPIAGet)
		r.Post("/dpia/{agent}/draft", s.hlDPIADraft)
		r.Post("/dpia/{agent}/sign", s.hlDPIASign)

		r.Get("/rights", s.hlRights)
		r.Post("/rights", s.hlRightsFile)
		r.Post("/rights/{id}", s.hlRightsUpdate)

		r.Get("/training", s.hlTraining)
		r.Post("/training/courses", s.hlCourse)
		r.Post("/training/certs", s.hlCert)
		r.Get("/leavers", s.hlLeavers)
	})
}

func noStore(next http.Handler) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Cache-Control", "private, no-store")
		next.ServeHTTP(w, r)
	})
}

func (s *server) hlActor(r *http.Request) hrlegal.Actor {
	id := s.viewer(r).UserID
	if id == "" && !s.AuthEnabled {
		id = "local-admin"
	}
	return hrlegal.Actor{ID: id, Business: s.isBusiness(r), Compliance: s.isCompliance(r), Platform: s.isPlatform(r), Led: s.ledDepartments(r)}
}

// hlFail writes a sentence a person can read: the text after the domain prefix.
func (s *server) hlFail(w http.ResponseWriter, err error) {
	if _, ok := domain.AsCoded(err); ok { // a refusal that is already a code the screen translates
		s.fail(w, err)
		return
	}
	if errors.Is(err, domain.ErrNotFound) || errors.Is(err, domain.ErrInvalid) || errors.Is(err, domain.ErrForbidden) {
		status := http.StatusBadRequest
		code := "invalid"
		switch {
		case errors.Is(err, domain.ErrNotFound):
			status, code = http.StatusNotFound, "not_found"
		case errors.Is(err, domain.ErrForbidden):
			status, code = http.StatusForbidden, "forbidden"
		}
		msg := err.Error()
		if i := strings.Index(msg, ": "); i >= 0 {
			msg = msg[i+2:]
		}
		codeErr(w, status, code, msg)
		return
	}
	s.fail(w, err)
}

func (s *server) hlBody(w http.ResponseWriter, r *http.Request, dst any) bool {
	if err := s.decode(w, r, dst); err != nil {
		s.fail(w, err)
		return false
	}
	return true
}

func (s *server) hlDownload(w http.ResponseWriter, doc officedoc.Doc, format, name string) {
	if format == "" {
		format = officedoc.FormatDOCX
	}
	pd, err := officedoc.Prepare(doc)
	if err != nil {
		codeErr(w, http.StatusBadRequest, "invalid", "El documento no se pudo preparar.")
		return
	}
	data, err := officedoc.Build(format, pd)
	if err != nil {
		codeErr(w, http.StatusBadRequest, "invalid", "Ese formato no está disponible: elige Word, PDF, Excel o texto.")
		return
	}
	ct := map[string]string{"docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document", "pdf": "application/pdf",
		"xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", "md": "text/markdown; charset=utf-8", "csv": "text/csv; charset=utf-8"}[format]
	w.Header().Set("Content-Type", ct)
	w.Header().Set("Content-Disposition", fmt.Sprintf(`attachment; filename="%s.%s"`, name, format))
	_, _ = w.Write(data)
}

// ---- settings ----

func (s *server) hlSettingsGet(w http.ResponseWriter, r *http.Request) {
	a := s.hlActor(r)
	st, err := s.HRLegal.Settings(r.Context(), s.org(r))
	if err != nil {
		s.fail(w, err)
		return
	}
	if !a.Business && !a.Compliance && !sliceHas(st.LegalContacts, a.ID) {
		codeErr(w, http.StatusForbidden, "forbidden", "Estas opciones las ven la dirección de negocio, cumplimiento y Legal.")
		return
	}
	writeJSON(w, http.StatusOK, hrlegal.SettingsView(st))
}

func sliceHas(l []string, v string) bool {
	for _, x := range l {
		if x == v {
			return true
		}
	}
	return false
}

func (s *server) hlSettingsPut(w http.ResponseWriter, r *http.Request) {
	var in struct {
		hrlegal.Settings
		Secrets map[string]string `json:"secrets"`
	}
	if !s.hlBody(w, r, &in) {
		return
	}
	st, err := s.HRLegal.PutSettings(r.Context(), s.org(r), s.hlActor(r), in.Settings, in.Secrets)
	if err != nil {
		s.hlFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, hrlegal.SettingsView(st))
}

// hlChannel answers anybody with the company's channel for their country: it is what the agent tells a person in need.
func (s *server) hlChannel(w http.ResponseWriter, r *http.Request) {
	st, err := s.HRLegal.Settings(r.Context(), s.org(r))
	if err != nil {
		s.fail(w, err)
		return
	}
	ch, ok := hrlegal.ChannelFor(st, r.URL.Query().Get("country"))
	writeJSON(w, http.StatusOK, map[string]any{"configured": ok, "channel": ch})
}

// ---- contracts ----

func (s *server) hlContracts(w http.ResponseWriter, r *http.Request) {
	out, err := s.HRLegal.ListContracts(r.Context(), s.org(r), s.hlActor(r), r.URL.Query().Get("no_owner") == "1")
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"contracts": list(out)})
}

func (s *server) hlContractSave(w http.ResponseWriter, r *http.Request) {
	var in hrlegal.ContractInput
	if !s.hlBody(w, r, &in) {
		return
	}
	c, err := s.HRLegal.SaveContract(r.Context(), s.org(r), s.hlActor(r), in)
	if err != nil {
		s.hlFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, c)
}

// hlContractExtract reads a contract from the drive with the PERSON's own permission: what they cannot open, the
// extraction cannot read either.
func (s *server) hlContractExtract(w http.ResponseWriter, r *http.Request) {
	var in struct {
		Path string `json:"path"`
	}
	if !s.hlBody(w, r, &in) {
		return
	}
	if s.Drive == nil {
		codeErr(w, http.StatusServiceUnavailable, "unavailable", "El archivo de la empresa no está disponible en esta instalación.")
		return
	}
	f, err := s.Drive.FileByPath(r.Context(), in.Path)
	if err == nil {
		err = s.driveNeedAt(r.Context(), f.Path, drive.AccessRead, "file")
	}
	if err != nil {
		s.driveFail(w, err)
		return
	}
	t, err := s.Drive.ReadText(r.Context(), f, 0, 0, drive.MaxReadChars)
	if err != nil {
		s.driveFail(w, err)
		return
	}
	if strings.TrimSpace(t.Text) == "" {
		codeErr(w, http.StatusBadRequest, "invalid", "No pude leer texto en ese archivo (puede ser un escaneo). Escribe los datos a mano.")
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"source": f.Path, "extracted": hrlegal.ExtractContract(t.Text)})
}

func (s *server) hlScan(w http.ResponseWriter, r *http.Request) {
	a := s.hlActor(r)
	if !a.Business && !a.Compliance {
		codeErr(w, http.StatusForbidden, "forbidden", "Los avisos corren solos; solo la dirección o cumplimiento los lanzan a mano.")
		return
	}
	n, err := s.HRLegal.Scan(r.Context(), s.org(r))
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, map[string]int{"reminders_sent": n})
}

func (s *server) hlTasks(w http.ResponseWriter, r *http.Request) {
	out, err := s.HRLegal.ListTasks(r.Context(), s.org(r), s.hlActor(r))
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"tasks": list(out)})
}

func (s *server) hlTaskDone(w http.ResponseWriter, r *http.Request) {
	var in struct {
		Renewed bool `json:"renewed"`
	}
	_ = s.decode(w, r, &in)
	if err := s.HRLegal.CompleteTask(r.Context(), s.org(r), s.hlActor(r), chi.URLParam(r, "id"), in.Renewed); err != nil {
		s.hlFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, map[string]bool{"ok": true})
}

// ---- transparency pack ----

func (s *server) hlPacks(w http.ResponseWriter, r *http.Request) {
	out, err := s.HRLegal.ListPacks(r.Context(), s.org(r), s.hlActor(r))
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"agents": list(out)})
}

func (s *server) hlPackGenerate(w http.ResponseWriter, r *http.Request) {
	p, err := s.HRLegal.GeneratePack(r.Context(), s.org(r), s.hlActor(r), chi.URLParam(r, "agent"))
	if err != nil {
		s.hlFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, p)
}

func (s *server) hlPackGet(w http.ResponseWriter, r *http.Request) {
	p, err := s.HRLegal.LatestPack(r.Context(), s.org(r), s.hlActor(r), chi.URLParam(r, "agent"))
	if err != nil {
		s.hlFail(w, err)
		return
	}
	if f := r.URL.Query().Get("format"); f != "" && f != "json" {
		s.hlDownload(w, hrlegal.PackDoc(p), f, "informacion-comite-v"+strconv.Itoa(p.Version))
		return
	}
	writeJSON(w, http.StatusOK, p)
}

func (s *server) hlPackSign(w http.ResponseWriter, r *http.Request) {
	a := s.hlActor(r)
	p, err := s.HRLegal.LatestPack(r.Context(), s.org(r), a, chi.URLParam(r, "agent"))
	if err == nil {
		p, err = s.HRLegal.SignPack(r.Context(), s.org(r), a, p.ID)
	}
	if err != nil {
		s.hlFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, p)
}

func (s *server) hlPackDeliver(w http.ResponseWriter, r *http.Request) {
	var in struct{ To, Date, Note string }
	if !s.hlBody(w, r, &in) {
		return
	}
	d, err := s.HRLegal.Deliver(r.Context(), s.org(r), s.hlActor(r), chi.URLParam(r, "agent"), in.To, in.Date, in.Note)
	if err != nil {
		s.hlFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, d)
}

// ---- payroll (payroll owners only) ----

func (s *server) hlPayList(w http.ResponseWriter, r *http.Request) {
	out, err := s.HRLegal.ListReviews(r.Context(), s.org(r), s.hlActor(r))
	if err != nil {
		s.hlFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"reviews": list(out)})
}

func (s *server) hlPayRun(w http.ResponseWriter, r *http.Request) {
	r.Body = http.MaxBytesReader(w, r.Body, hrlegal.MaxPayrollBytes+(1<<20))
	if err := r.ParseMultipartForm(8 << 20); err != nil {
		codeErr(w, http.StatusBadRequest, "invalid", "No pude leer el archivo. Súbelo como Excel (.xlsx), CSV o XML de nómina, de hasta 20 MB.")
		return
	}
	var files []hrlegal.PayFile
	if r.MultipartForm != nil {
		for _, hdrs := range r.MultipartForm.File {
			for _, h := range hdrs {
				f, err := h.Open()
				if err != nil {
					continue
				}
				b, _ := io.ReadAll(io.LimitReader(f, hrlegal.MaxPayrollBytes+1))
				_ = f.Close()
				files = append(files, hrlegal.PayFile{Name: h.Filename, Data: b})
			}
		}
	}
	rev, err := s.HRLegal.RunPayroll(r.Context(), s.org(r), s.hlActor(r), r.FormValue("period"), r.FormValue("country"), files)
	if err != nil {
		s.hlFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, rev)
}

func (s *server) hlPayGet(w http.ResponseWriter, r *http.Request) {
	rev, err := s.HRLegal.GetReview(r.Context(), s.org(r), s.hlActor(r), chi.URLParam(r, "id"))
	if err != nil {
		s.hlFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, rev)
}

func (s *server) hlPayResolve(w http.ResponseWriter, r *http.Request) {
	var in struct{ Note string }
	if !s.hlBody(w, r, &in) {
		return
	}
	idx, _ := strconv.Atoi(chi.URLParam(r, "idx"))
	rev, err := s.HRLegal.ResolveFinding(r.Context(), s.org(r), s.hlActor(r), chi.URLParam(r, "id"), idx, in.Note)
	if err != nil {
		s.hlFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, rev)
}

func (s *server) hlPaySalary(w http.ResponseWriter, r *http.Request) {
	var in struct{ Employee, Period, Note string }
	if !s.hlBody(w, r, &in) {
		return
	}
	c, err := s.HRLegal.RecordSalaryChange(r.Context(), s.org(r), s.hlActor(r), in.Employee, in.Period, in.Note)
	if err != nil {
		s.hlFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, c)
}

// ---- confidential cases (the circle only) ----

func (s *server) hlCases(w http.ResponseWriter, r *http.Request) {
	out, err := s.HRLegal.MyCases(r.Context(), s.org(r), s.hlActor(r))
	if err != nil {
		s.fail(w, err)
		return
	}
	st, _ := s.HRLegal.Settings(r.Context(), s.org(r))
	a := s.hlActor(r)
	writeJSON(w, http.StatusOK, map[string]any{"cases": list(out), "can_open": a.Compliance || sliceHas(st.CaseOpeners, a.ID)})
}

func (s *server) hlCaseOpen(w http.ResponseWriter, r *http.Request) {
	var in hrlegal.CaseInput
	if !s.hlBody(w, r, &in) {
		return
	}
	c, err := s.HRLegal.OpenCase(r.Context(), s.org(r), s.hlActor(r), in)
	if err != nil {
		s.hlFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, c)
}

func (s *server) hlCaseGet(w http.ResponseWriter, r *http.Request) {
	c, err := s.HRLegal.GetCase(r.Context(), s.org(r), s.hlActor(r), chi.URLParam(r, "id"))
	if err != nil {
		s.hlFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, c)
}

func (s *server) hlCaseNotes(w http.ResponseWriter, r *http.Request) {
	n, err := s.HRLegal.Notes(r.Context(), s.org(r), s.hlActor(r), chi.URLParam(r, "id"))
	if err != nil {
		s.hlFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"notes": list(n)})
}

func (s *server) hlCaseNoteAdd(w http.ResponseWriter, r *http.Request) {
	var in struct{ Text string }
	if !s.hlBody(w, r, &in) {
		return
	}
	n, err := s.HRLegal.AddNote(r.Context(), s.org(r), s.hlActor(r), chi.URLParam(r, "id"), in.Text)
	if err != nil {
		s.hlFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, n)
}

func (s *server) hlCaseMember(w http.ResponseWriter, r *http.Request) {
	var in struct {
		Person string `json:"person"`
		Add    bool   `json:"add"`
	}
	if !s.hlBody(w, r, &in) {
		return
	}
	c, err := s.HRLegal.SetMember(r.Context(), s.org(r), s.hlActor(r), chi.URLParam(r, "id"), in.Person, in.Add)
	if err != nil {
		s.hlFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, c)
}

func (s *server) hlCaseClose(w http.ResponseWriter, r *http.Request) {
	c, err := s.HRLegal.CloseCase(r.Context(), s.org(r), s.hlActor(r), chi.URLParam(r, "id"))
	if err != nil {
		s.hlFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, c)
}

func (s *server) hlCaseRelease(w http.ResponseWriter, r *http.Request) {
	var in struct{ Note string }
	if !s.hlBody(w, r, &in) {
		return
	}
	if err := s.HRLegal.ReleaseHold(r.Context(), s.org(r), s.hlActor(r), chi.URLParam(r, "id"), in.Note); err != nil {
		s.hlFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, map[string]bool{"ok": true})
}

func (s *server) hlCaseLog(w http.ResponseWriter, r *http.Request) {
	l, err := s.HRLegal.AccessLog(r.Context(), s.org(r), s.hlActor(r), chi.URLParam(r, "id"))
	if err != nil {
		s.hlFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"log": list(l)})
}

func (s *server) hlCaseExport(w http.ResponseWriter, r *http.Request) {
	doc, err := s.HRLegal.ExportCase(r.Context(), s.org(r), s.hlActor(r), chi.URLParam(r, "id"))
	if err != nil {
		s.hlFail(w, err)
		return
	}
	s.hlDownload(w, doc, r.URL.Query().Get("format"), "expediente")
}

// ---- powers and signing ----

func (s *server) hlPowers(w http.ResponseWriter, r *http.Request) {
	out, err := s.HRLegal.Powers(r.Context(), s.org(r), s.hlActor(r))
	if err != nil {
		s.hlFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"powers": list(out)})
}

func (s *server) hlPowerSave(w http.ResponseWriter, r *http.Request) {
	var in hrlegal.Power
	if !s.hlBody(w, r, &in) {
		return
	}
	p, err := s.HRLegal.SavePower(r.Context(), s.org(r), s.hlActor(r), in)
	if err != nil {
		s.hlFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, p)
}

func (s *server) hlSignCheck(w http.ResponseWriter, r *http.Request) {
	var in struct {
		DocType  string           `json:"doc_type"`
		Amount   float64          `json:"amount"`
		Currency string           `json:"currency"`
		Signers  []hrlegal.Signer `json:"signers"`
	}
	if !s.hlBody(w, r, &in) {
		return
	}
	for i := range in.Signers {
		in.Signers[i].Company = true
	}
	if err := s.HRLegal.CheckSigners(r.Context(), s.org(r), in.DocType, in.Amount, strings.ToUpper(in.Currency), in.Signers, time.Now().UTC()); err != nil {
		msg := err.Error()
		if i := strings.Index(msg, ": "); i >= 0 {
			msg = msg[i+2:]
		}
		writeJSON(w, http.StatusOK, map[string]any{"allowed": false, "reason": msg})
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"allowed": true})
}

// hlCanReadFile: the person must be able to open the document they put in an envelope.
func (s *server) hlCanReadFile(r *http.Request, path string) bool {
	if s.Drive == nil || path == "" {
		return false
	}
	return s.Drive.PersonAccess(r.Context(), application.PersonFrom(r.Context()), path) != drive.AccessNone
}

func (s *server) hlEnvelopes(w http.ResponseWriter, r *http.Request) {
	out, err := s.HRLegal.ListEnvelopes(r.Context(), s.org(r), s.hlActor(r))
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"envelopes": list(out)})
}

func (s *server) hlEnvelopePrepare(w http.ResponseWriter, r *http.Request) {
	var in hrlegal.EnvelopeInput
	if !s.hlBody(w, r, &in) {
		return
	}
	if !s.hlCanReadFile(r, in.File) {
		codeErr(w, http.StatusNotFound, "not_found", "No encuentro ese documento en el archivo de la empresa o no tienes permiso para abrirlo.")
		return
	}
	e, err := s.HRLegal.PrepareEnvelope(r.Context(), s.org(r), s.hlActor(r), in)
	if err != nil {
		s.hlFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, e)
}

func (s *server) hlEnvelopeApprove(w http.ResponseWriter, r *http.Request) {
	e, err := s.HRLegal.ApproveAndSend(r.Context(), s.org(r), s.hlActor(r), chi.URLParam(r, "id"))
	if err != nil {
		s.hlFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, e)
}

func (s *server) hlEnvelopeRefresh(w http.ResponseWriter, r *http.Request) {
	e, err := s.HRLegal.Refresh(r.Context(), s.org(r), s.hlActor(r), chi.URLParam(r, "id"))
	if err != nil {
		s.hlFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, e)
}

// hlEnvelopeStatus lets the company's own system (or a Legal person) report the status of a webhook provider.
func (s *server) hlEnvelopeStatus(w http.ResponseWriter, r *http.Request) {
	r.Body = http.MaxBytesReader(w, r.Body, 64<<20)
	if err := r.ParseMultipartForm(8 << 20); err != nil && !errors.Is(err, http.ErrNotMultipart) {
		codeErr(w, http.StatusBadRequest, "invalid", "No pude leer los archivos adjuntos.")
		return
	}
	var signed, cert []byte
	read := func(name string) []byte {
		if r.MultipartForm == nil {
			return nil
		}
		for _, h := range r.MultipartForm.File[name] {
			if f, err := h.Open(); err == nil {
				b, _ := io.ReadAll(io.LimitReader(f, 40<<20))
				_ = f.Close()
				return b
			}
		}
		return nil
	}
	signed, cert = read("signed"), read("certificate")
	e, err := s.HRLegal.ApplyStatus(r.Context(), s.org(r), s.hlActor(r), chi.URLParam(r, "id"), r.FormValue("status"), signed, cert)
	if err != nil {
		s.hlFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, e)
}

// ---- records, rights, training, leavers ----

func (s *server) hlRecords(w http.ResponseWriter, r *http.Request) {
	out, err := s.HRLegal.Records(r.Context(), s.org(r), s.hlActor(r))
	if err != nil {
		s.hlFail(w, err)
		return
	}
	if f := r.URL.Query().Get("format"); f != "" && f != "json" {
		s.hlDownload(w, hrlegal.RecordsDoc(out), f, "registro-de-tratamientos")
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"records": list(out)})
}

func (s *server) hlRecordsRefresh(w http.ResponseWriter, r *http.Request) {
	out, err := s.HRLegal.RefreshRecords(r.Context(), s.org(r), s.hlActor(r))
	if err != nil {
		s.hlFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"records": list(out)})
}

func (s *server) hlRecordSign(w http.ResponseWriter, r *http.Request) {
	var in struct {
		LegalBasis string `json:"legal_basis"`
	}
	if !s.hlBody(w, r, &in) {
		return
	}
	p, err := s.HRLegal.SignRecord(r.Context(), s.org(r), s.hlActor(r), chi.URLParam(r, "agent"), in.LegalBasis)
	if err != nil {
		s.hlFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, p)
}

func (s *server) hlDPIAGet(w http.ResponseWriter, r *http.Request) {
	d, err := s.HRLegal.GetDPIA(r.Context(), s.org(r), s.hlActor(r), chi.URLParam(r, "agent"))
	if err != nil {
		s.hlFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, d)
}

func (s *server) hlDPIADraft(w http.ResponseWriter, r *http.Request) {
	d, err := s.HRLegal.DraftDPIA(r.Context(), s.org(r), s.hlActor(r), chi.URLParam(r, "agent"))
	if err != nil {
		s.hlFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, d)
}

func (s *server) hlDPIASign(w http.ResponseWriter, r *http.Request) {
	var in struct {
		Risks    []string `json:"risks"`
		Measures []string `json:"measures"`
		Opinion  string   `json:"opinion"`
	}
	if !s.hlBody(w, r, &in) {
		return
	}
	d, err := s.HRLegal.SignDPIA(r.Context(), s.org(r), s.hlActor(r), chi.URLParam(r, "agent"), in.Risks, in.Measures, in.Opinion)
	if err != nil {
		s.hlFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, d)
}

func (s *server) hlRights(w http.ResponseWriter, r *http.Request) {
	out, err := s.HRLegal.ListRights(r.Context(), s.org(r), s.hlActor(r))
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"requests": list(out)})
}

func (s *server) hlRightsFile(w http.ResponseWriter, r *http.Request) {
	var in hrlegal.RightsRequest
	if !s.hlBody(w, r, &in) {
		return
	}
	rr, err := s.HRLegal.FileRights(r.Context(), s.org(r), s.hlActor(r), in)
	if err != nil {
		s.hlFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, rr)
}

func (s *server) hlRightsUpdate(w http.ResponseWriter, r *http.Request) {
	var in struct {
		Status   string `json:"status"`
		Note     string `json:"note"`
		Verified bool   `json:"verified"`
	}
	if !s.hlBody(w, r, &in) {
		return
	}
	rr, err := s.HRLegal.UpdateRights(r.Context(), s.org(r), s.hlActor(r), chi.URLParam(r, "id"), in.Status, in.Note, in.Verified)
	if err != nil {
		s.hlFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, rr)
}

func (s *server) hlTraining(w http.ResponseWriter, r *http.Request) {
	out, err := s.HRLegal.TrainingStatus(r.Context(), s.org(r), s.hlActor(r), s.HRRoster)
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"rows": list(out)})
}

func (s *server) hlCourse(w http.ResponseWriter, r *http.Request) {
	var in hrlegal.Course
	if !s.hlBody(w, r, &in) {
		return
	}
	c, err := s.HRLegal.SaveCourse(r.Context(), s.org(r), s.hlActor(r), in)
	if err != nil {
		s.hlFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, c)
}

func (s *server) hlCert(w http.ResponseWriter, r *http.Request) {
	var in struct{ Course, Person, Date, File string }
	if !s.hlBody(w, r, &in) {
		return
	}
	c, err := s.HRLegal.AddCert(r.Context(), s.org(r), s.hlActor(r), in.Course, in.Person, in.Date, in.File)
	if err != nil {
		s.hlFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, c)
}

func (s *server) hlLeavers(w http.ResponseWriter, r *http.Request) {
	out, err := s.HRLegal.ListLeavers(r.Context(), s.org(r), s.hlActor(r))
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"leavers": list(out)})
}
