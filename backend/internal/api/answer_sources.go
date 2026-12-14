package api

import (
	"net/http"

	"github.com/go-chi/chi/v5"

	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/drive"
	"aiworkforce/backend/internal/fileplace"
	"aiworkforce/backend/internal/sessiontrace"
)

// Exact sources of an answer and the plain-language trace (competitive review 2026-12, items 6, 13, 20, 21, 23):
//
//	GET  /drive/files/{id}/locate?version=&page=|sheet=&range=|slide=&quote=   the passage a citation points to
//	POST /drive/files/{id}/ocr?version=&from=&to=                               read the scanned pages (bounded, resumable)
//	GET  /drive/files/{id}/ocr?version=&page=                                   the structured reading of one page
//	GET  /requests/{id}/trace/plain                                             «Qué hizo»: the trace in plain steps
//
// Every one of them opens the file the same way the viewer does (driveFileFor): somebody who may not read the file gets
// 404, exactly like a file that does not exist, so a cell reference to another person's file tells nothing.

func (s *server) mountAnswerSources(r chi.Router) {
	read := s.can(auth.PermFilesRead)
	r.With(read).Get("/drive/files/{id}/locate", s.driveLocate)
	r.With(read).Get("/drive/files/{id}/ocr", s.driveOCRPage)
	r.With(s.can(auth.PermFilesWrite)).Post("/drive/files/{id}/ocr", s.driveOCRRun)
}

func (s *server) driveLocate(w http.ResponseWriter, r *http.Request) {
	f, ok := s.driveFileFor(w, r, drive.AccessRead)
	if !ok {
		return
	}
	q := r.URL.Query()
	a := fileplace.Anchor{Page: queryInt(r, "page"), Sheet: q.Get("sheet"), Range: q.Get("range"), Slide: queryInt(r, "slide")}
	switch {
	case a.Page > 0:
		a.Kind = fileplace.Page
	case a.Slide > 0:
		a.Kind = fileplace.Slide
	case a.Sheet != "":
		a.Kind = fileplace.Sheet
	}
	if !a.Valid() {
		codeErr(w, http.StatusBadRequest, "invalid", "indica una página, una hoja o una diapositiva")
		return
	}
	quote := q.Get("quote")
	if len([]rune(quote)) > 500 {
		quote = string([]rune(quote)[:500])
	}
	g, err := s.Drive.Locate(r.Context(), f, queryInt(r, "version"), a, quote)
	if err != nil {
		s.driveFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, g)
}

func (s *server) driveOCRPage(w http.ResponseWriter, r *http.Request) {
	f, ok := s.driveFileFor(w, r, drive.AccessRead)
	if !ok {
		return
	}
	if s.OCR == nil {
		codeErr(w, http.StatusNotFound, "not_found", "not found")
		return
	}
	p, found, err := s.OCR.Page(r.Context(), f, queryInt(r, "version"), queryInt(r, "page"))
	if err != nil {
		s.driveFail(w, err)
		return
	}
	if !found {
		codeErr(w, http.StatusNotFound, "not_found", "not found")
		return
	}
	writeJSON(w, http.StatusOK, p)
}

func (s *server) driveOCRRun(w http.ResponseWriter, r *http.Request) {
	f, ok := s.driveFileFor(w, r, drive.AccessRead)
	if !ok {
		return
	}
	if s.OCR == nil {
		codeErr(w, http.StatusServiceUnavailable, "unavailable", "la lectura de escaneos no está activa")
		return
	}
	prog, err := s.OCR.Run(r.Context(), f, queryInt(r, "version"), queryInt(r, "from"), queryInt(r, "to"))
	if err != nil {
		s.driveFail(w, err)
		return
	}
	if s.Rec != nil {
		s.Rec.Audit(r.Context(), domain.AuditLog{Actor: s.actor(r), Action: "drive.ocr_read", Entity: "file", EntityID: f.ID,
			Details: map[string]any{"version": prog.Version, "read": prog.Read, "done": prog.Done, "needed": prog.Needed, "reason": prog.Reason}})
	}
	writeJSON(w, http.StatusOK, prog)
}

// getPlainTrace: «Qué hizo». Same access rule and the same 404 for another office as the full trace (openTrace).
func (s *server) getPlainTrace(w http.ResponseWriter, r *http.Request) {
	sess, acc, ok := s.openTrace(w, r)
	if !ok {
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"plain": sessiontrace.Plain(sess), "access": acc})
}

// artifactMethod: GET /artifacts/{id}/method?version=&lang=. The formulas of a sheet in plain language; the download with
// the formulas is /artifacts/{id}/export?format=xlsx (workArtifact decides who may open the artifact, like every read).
func (s *server) artifactMethod(w http.ResponseWriter, r *http.Request) {
	m, err := s.Artifacts.Method(r.Context(), chi.URLParam(r, "id"), queryInt(r, "version"), r.URL.Query().Get("lang"))
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, m)
}
