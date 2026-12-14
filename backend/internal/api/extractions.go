package api

import (
	"net/http"
	"strconv"

	"github.com/go-chi/chi/v5"

	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/extractions"
)

// Extraction to tables from a watched folder (internal/extractions). Everything is managed by who leads the department (or
// direction); a department the person does not lead does not exist for them (404).
//
//	GET    /offices/{id}/extractions                         the extractions of a department
//	POST   /offices/{id}/extractions                         {name, folder_path, fields, target:{xlsx_path}, min_confidence}
//	GET    /extractions/{id}                                 one, with how many files are in each state
//	PATCH  /extractions/{id}                                 edit the fields / sheet / threshold, switch on or off (new version)
//	DELETE /extractions/{id}
//	GET    /extractions/{id}/runs[?status=review|failed|ok]  the log: per file, with every value, its confidence and citation
//	GET    /extractions/{id}/rows                            the table
//	POST   /extractions/{id}/runs/{run}/review               {approve, values}: a person settles a file that waited for review
//	POST   /extractions/{id}/runs/{run}/retry                a file that failed goes back to the queue
func (s *server) mountExtractions(r chi.Router) {
	if s.Extractions == nil || s.Offices == nil {
		return
	}
	read := s.can(auth.PermAgentsRead)
	r.With(read).Get("/offices/{id}/extractions", s.exList)
	r.With(read).Post("/offices/{id}/extractions", s.exCreate)
	r.With(read).Get("/extractions/{id}", s.exGet)
	r.With(read).Patch("/extractions/{id}", s.exPatch)
	r.With(read).Delete("/extractions/{id}", s.exDelete)
	r.With(read).Get("/extractions/{id}/runs", s.exRuns)
	r.With(read).Get("/extractions/{id}/rows", s.exRows)
	r.With(read).Post("/extractions/{id}/runs/{run}/review", s.exReview)
	r.With(read).Post("/extractions/{id}/runs/{run}/retry", s.exRetry)
}

func (s *server) exOf(w http.ResponseWriter, r *http.Request) (extractions.Extraction, bool) {
	e, err := s.Extractions.Get(r.Context(), s.org(r), chi.URLParam(r, "id"))
	if err != nil {
		s.fail(w, err)
		return e, false
	}
	if !s.managesOffice(r, e.OfficeID) {
		s.fail(w, domain.ErrNotFound)
		return e, false
	}
	return e, true
}

func (s *server) exList(w http.ResponseWriter, r *http.Request) {
	office := chi.URLParam(r, "id")
	if !s.managesOffice(r, office) {
		s.fail(w, domain.ErrNotFound)
		return
	}
	list, err := s.Extractions.List(r.Context(), s.org(r), office)
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"office_id": office, "extractions": list})
}

func (s *server) exCreate(w http.ResponseWriter, r *http.Request) {
	office := chi.URLParam(r, "id")
	if !s.managesOffice(r, office) {
		s.fail(w, domain.ErrNotFound)
		return
	}
	var in extractions.Input
	if err := s.decode(w, r, &in); err != nil {
		s.fail(w, err)
		return
	}
	e, err := s.Extractions.Create(r.Context(), s.org(r), s.actor(r), office, in)
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, http.StatusCreated, e)
}

func (s *server) exGet(w http.ResponseWriter, r *http.Request) {
	e, ok := s.exOf(w, r)
	if !ok {
		return
	}
	c, _ := s.Extractions.Counts(r.Context(), s.org(r), e.ID)
	writeJSON(w, http.StatusOK, map[string]any{"extraction": e, "counts": c})
}

func (s *server) exPatch(w http.ResponseWriter, r *http.Request) {
	e, ok := s.exOf(w, r)
	if !ok {
		return
	}
	var in extractions.Input
	if err := s.decode(w, r, &in); err != nil {
		s.fail(w, err)
		return
	}
	if in.Name == "" { // a switch on/off alone keeps the rest
		in.Name, in.Fields, in.Target, in.MinConfidence = e.Name, e.Fields, e.Target, e.MinConfidence
	}
	out, err := s.Extractions.Update(r.Context(), s.org(r), s.actor(r), e.ID, in)
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, out)
}

func (s *server) exDelete(w http.ResponseWriter, r *http.Request) {
	e, ok := s.exOf(w, r)
	if !ok {
		return
	}
	if err := s.Extractions.Delete(r.Context(), s.org(r), s.actor(r), e.ID); err != nil {
		s.fail(w, err)
		return
	}
	w.WriteHeader(http.StatusNoContent)
}

func (s *server) exRuns(w http.ResponseWriter, r *http.Request) {
	e, ok := s.exOf(w, r)
	if !ok {
		return
	}
	limit, _ := strconv.Atoi(r.URL.Query().Get("limit"))
	runs, err := s.Extractions.Runs(r.Context(), s.org(r), e.ID, r.URL.Query().Get("status"), limit)
	if err != nil {
		s.fail(w, err)
		return
	}
	c, _ := s.Extractions.Counts(r.Context(), s.org(r), e.ID)
	writeJSON(w, http.StatusOK, map[string]any{"runs": runs, "counts": c})
}

func (s *server) exRows(w http.ResponseWriter, r *http.Request) {
	e, ok := s.exOf(w, r)
	if !ok {
		return
	}
	limit, _ := strconv.Atoi(r.URL.Query().Get("limit"))
	rows, err := s.Extractions.Rows(r.Context(), s.org(r), e.ID, limit)
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"fields": e.Fields, "rows": rows})
}

// exRun loads the run and hides one that belongs to another extraction.
func (s *server) exRun(w http.ResponseWriter, r *http.Request, e extractions.Extraction) (extractions.Run, bool) {
	runs, err := s.Extractions.Runs(r.Context(), s.org(r), e.ID, "", extractions.MaxRunsListed)
	if err != nil {
		s.fail(w, err)
		return extractions.Run{}, false
	}
	id := chi.URLParam(r, "run")
	for _, x := range runs {
		if x.ID == id {
			return x, true
		}
	}
	s.fail(w, domain.ErrNotFound)
	return extractions.Run{}, false
}

func (s *server) exReview(w http.ResponseWriter, r *http.Request) {
	e, ok := s.exOf(w, r)
	if !ok {
		return
	}
	run, ok := s.exRun(w, r, e)
	if !ok {
		return
	}
	var in struct {
		Approve bool              `json:"approve"`
		Values  map[string]string `json:"values"`
	}
	if err := s.decode(w, r, &in); err != nil {
		s.fail(w, err)
		return
	}
	out, err := s.Extractions.Review(r.Context(), s.org(r), s.actor(r), run.ID, in.Approve, in.Values)
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, out)
}

func (s *server) exRetry(w http.ResponseWriter, r *http.Request) {
	e, ok := s.exOf(w, r)
	if !ok {
		return
	}
	run, ok := s.exRun(w, r, e)
	if !ok {
		return
	}
	out, err := s.Extractions.Requeue(r.Context(), s.org(r), s.actor(r), run.ID)
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, out)
}
