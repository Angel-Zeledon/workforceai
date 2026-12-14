package api

import (
	"encoding/json"
	"errors"
	"io"
	"mime"
	"net/http"
	"strconv"
	"strings"

	"github.com/go-chi/chi/v5"

	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/doctemplate"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/glossary"
)

// «Mi plantilla» (internal/doctemplate) and the glossaries (internal/glossary).
//
//	GET  /doc-templates?scope=office|person&ref=      the templates of a department (or the person's own)
//	POST /doc-templates                               multipart: file, scope, ref, name, description, uses
//	GET  /doc-templates/{id}                          one template with what the system learned of it
//	PUT  /doc-templates/{id}                          {name, description, uses, status} (status: retired | active)
//	POST /doc-templates/{id}/versions                 multipart: file, note  (a new file for the same template)
//	PUT  /doc-templates/{id}/mapping                  {mapping}  the person confirms columns and fields; it becomes active
//	GET  /doc-templates/{id}/versions                 the history
//	GET  /doc-templates/{id}/download?version=        the file
//	POST /doc-templates/{id}/check                    {values, tables}  fill with sample data and return the report only
//
//	GET    /glossary?scope=company|office&ref=        the terms of a layer, its countries and whether the viewer writes
//	POST   /glossary/terms                            {scope, ref, id?, term, definition, country, aliases, forbidden}
//	DELETE /glossary/terms/{id}?scope=&ref=
//	POST   /glossary/import                           multipart: file (.xlsx or .csv), scope, ref
//	GET    /glossary/starters                         the starter glossaries per department and country
//	POST   /glossary/starters                         {scope, ref, pack}
//	PUT    /glossary/countries                        {scope, ref, countries}
//	POST   /glossary/check                            {office, text}  forbidden words found in a text
//
// The server decides who reads and who writes (offices model): the leader of a department writes its templates and
// glossary, direction writes the company's, everybody else reads what they can enter. Every change is audited.
func (s *server) mountDocTemplates(r chi.Router) {
	read := s.can(auth.PermAgentsRead)
	if s.DocTemplates != nil {
		r.Route("/doc-templates", func(r chi.Router) {
			r.With(read).Get("/", s.listDocTemplates)
			r.With(read).Post("/", s.uploadDocTemplate)
			r.With(read).Get("/{id}", s.getDocTemplate)
			r.With(read).Put("/{id}", s.updateDocTemplate)
			r.With(read).Post("/{id}/versions", s.newDocTemplateVersion)
			r.With(read).Get("/{id}/versions", s.docTemplateVersions)
			r.With(read).Put("/{id}/mapping", s.confirmDocTemplate)
			r.With(read).Get("/{id}/download", s.downloadDocTemplate)
			r.With(read).Post("/{id}/check", s.checkDocTemplate)
		})
	}
	if s.Glossary != nil {
		r.Route("/glossary", func(r chi.Router) {
			r.With(read).Get("/", s.getGlossary)
			r.With(read).Post("/terms", s.putGlossaryTerm)
			r.With(read).Delete("/terms/{id}", s.deleteGlossaryTerm)
			r.With(read).Post("/import", s.importGlossary)
			r.With(read).Get("/starters", s.glossaryStarters)
			r.With(read).Post("/starters", s.loadGlossaryStarter)
			r.With(read).Put("/countries", s.putGlossaryCountries)
			r.With(read).Post("/check", s.checkGlossary)
		})
	}
}

const maxTemplateUpload = doctemplate.MaxTemplateBytes

// templateUpload reads the multipart form of an upload: the file bytes and its name.
func (s *server) templateUpload(w http.ResponseWriter, r *http.Request, max int64) (name string, data []byte, ok bool) {
	r.Body = http.MaxBytesReader(w, r.Body, max+(256<<10))
	if err := r.ParseMultipartForm(1 << 20); err != nil {
		var mbe *http.MaxBytesError
		if errors.As(err, &mbe) {
			writeJSON(w, http.StatusRequestEntityTooLarge, map[string]string{"code": "upload_too_large", "error": "El archivo es demasiado grande.", "message": "El archivo es demasiado grande."})
			return "", nil, false
		}
		writeJSON(w, http.StatusBadRequest, map[string]string{"code": "upload_invalid", "error": "Elige un archivo para subir.", "message": "Elige un archivo para subir."})
		return "", nil, false
	}
	f, hdr, err := r.FormFile("file")
	if err != nil {
		writeJSON(w, http.StatusBadRequest, map[string]string{"code": "upload_invalid", "error": "Elige un archivo para subir.", "message": "Elige un archivo para subir."})
		return "", nil, false
	}
	defer f.Close()
	data, err = io.ReadAll(io.LimitReader(f, max+1))
	if err != nil || int64(len(data)) > max {
		writeJSON(w, http.StatusRequestEntityTooLarge, map[string]string{"code": "upload_too_large", "error": "El archivo es demasiado grande.", "message": "El archivo es demasiado grande."})
		return "", nil, false
	}
	return hdr.Filename, data, true
}

func listParam(v string) []string {
	v = strings.TrimSpace(v)
	if v == "" {
		return nil
	}
	if strings.HasPrefix(v, "[") {
		var out []string
		if json.Unmarshal([]byte(v), &out) == nil {
			return out
		}
	}
	return strings.Split(v, ",")
}

func (s *server) auditDocTemplate(r *http.Request, action string, t doctemplate.Template) {
	if s.Rec == nil {
		return
	}
	s.Rec.Audit(r.Context(), domain.AuditLog{Actor: s.actor(r), Action: action, Entity: "doc_template", EntityID: t.ID,
		Details: map[string]any{"scope": t.Scope, "owner": t.Ref, "name": t.Name, "format": t.Format, "version": t.Version, "status": t.Status}})
}

func (s *server) listDocTemplates(w http.ResponseWriter, r *http.Request) {
	q := r.URL.Query()
	scope, ref := q.Get("scope"), q.Get("ref")
	if scope == doctemplate.ScopePerson && ref == "" {
		ref = s.viewer(r).UserID
	}
	out, err := s.DocTemplates.List(r.Context(), s.org(r), s.viewer(r), scope, ref)
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, list(out))
}

func (s *server) uploadDocTemplate(w http.ResponseWriter, r *http.Request) {
	name, data, ok := s.templateUpload(w, r, maxTemplateUpload)
	if !ok {
		return
	}
	scope, ref := r.FormValue("scope"), r.FormValue("ref")
	if scope == doctemplate.ScopePerson && ref == "" {
		ref = s.viewer(r).UserID
	}
	t, err := s.DocTemplates.Upload(r.Context(), s.org(r), s.viewer(r), s.viewer(r).UserID, scope, ref, r.FormValue("name"), r.FormValue("description"), name, listParam(r.FormValue("uses")), data)
	if err != nil {
		s.fail(w, err)
		return
	}
	s.auditDocTemplate(r, "doc_template.uploaded", t)
	writeJSON(w, http.StatusCreated, t)
}

func (s *server) getDocTemplate(w http.ResponseWriter, r *http.Request) {
	t, err := s.DocTemplates.Get(r.Context(), s.org(r), s.viewer(r), chi.URLParam(r, "id"))
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, t)
}

func (s *server) updateDocTemplate(w http.ResponseWriter, r *http.Request) {
	var in struct {
		Name        *string   `json:"name"`
		Description *string   `json:"description"`
		Uses        *[]string `json:"uses"`
		Status      *string   `json:"status"`
	}
	if err := s.decode(w, r, &in); err != nil {
		s.fail(w, err)
		return
	}
	t, err := s.DocTemplates.Update(r.Context(), s.org(r), s.viewer(r), chi.URLParam(r, "id"), in.Name, in.Description, in.Uses, in.Status)
	if err != nil {
		s.fail(w, err)
		return
	}
	s.auditDocTemplate(r, "doc_template.updated", t)
	writeJSON(w, http.StatusOK, t)
}

func (s *server) newDocTemplateVersion(w http.ResponseWriter, r *http.Request) {
	name, data, ok := s.templateUpload(w, r, maxTemplateUpload)
	if !ok {
		return
	}
	t, err := s.DocTemplates.NewVersion(r.Context(), s.org(r), s.viewer(r), s.viewer(r).UserID, chi.URLParam(r, "id"), name, r.FormValue("note"), data)
	if err != nil {
		s.fail(w, err)
		return
	}
	s.auditDocTemplate(r, "doc_template.new_version", t)
	writeJSON(w, http.StatusOK, t)
}

func (s *server) docTemplateVersions(w http.ResponseWriter, r *http.Request) {
	vs, err := s.DocTemplates.Versions(r.Context(), s.org(r), s.viewer(r), chi.URLParam(r, "id"))
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, list(vs))
}

func (s *server) confirmDocTemplate(w http.ResponseWriter, r *http.Request) {
	var in struct {
		Mapping doctemplate.Mapping `json:"mapping"`
	}
	if err := s.decode(w, r, &in); err != nil {
		s.fail(w, err)
		return
	}
	t, err := s.DocTemplates.ConfirmMapping(r.Context(), s.org(r), s.viewer(r), s.viewer(r).UserID, chi.URLParam(r, "id"), in.Mapping)
	if err != nil {
		s.fail(w, err)
		return
	}
	s.auditDocTemplate(r, "doc_template.confirmed", t)
	writeJSON(w, http.StatusOK, t)
}

func (s *server) downloadDocTemplate(w http.ResponseWriter, r *http.Request) {
	v, _ := strconv.Atoi(r.URL.Query().Get("version"))
	t, data, err := s.DocTemplates.Download(r.Context(), s.org(r), s.viewer(r), chi.URLParam(r, "id"), v)
	if err != nil {
		s.fail(w, err)
		return
	}
	name := t.FileName
	if name == "" {
		name = t.Name + "." + t.Format
	}
	w.Header().Set("Content-Type", mime.TypeByExtension("."+t.Format))
	w.Header().Set("Content-Disposition", mime.FormatMediaType("attachment", map[string]string{"filename": name}))
	w.Header().Set("X-Content-Type-Options", "nosniff")
	_, _ = w.Write(data)
}

func (s *server) checkDocTemplate(w http.ResponseWriter, r *http.Request) {
	var in doctemplate.FillInput
	if err := s.decode(w, r, &in); err != nil {
		s.fail(w, err)
		return
	}
	rep, err := s.DocTemplates.TryFill(r.Context(), s.org(r), s.viewer(r), chi.URLParam(r, "id"), in)
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"ok": rep.Errors() == 0, "errors": rep.Errors(), "warnings": rep.Warnings(), "items": list(rep.Items)})
}

// ---- glossary ----

type glossaryBody struct {
	Scope      string   `json:"scope"`
	Ref        string   `json:"ref"`
	ID         string   `json:"id"`
	Term       string   `json:"term"`
	Definition string   `json:"definition"`
	Country    string   `json:"country"`
	Aliases    []string `json:"aliases"`
	Forbidden  []string `json:"forbidden"`
	Pack       string   `json:"pack"`
	Countries  []string `json:"countries"`
	Office     string   `json:"office"`
	Text       string   `json:"text"`
}

func (s *server) auditGlossary(r *http.Request, action, scope, ref string, details map[string]any) {
	if s.Rec == nil {
		return
	}
	if details == nil {
		details = map[string]any{}
	}
	details["scope"], details["office"] = scope, ref
	id := scope
	if ref != "" {
		id += ":" + ref
	}
	s.Rec.Audit(r.Context(), domain.AuditLog{Actor: s.actor(r), Action: action, Entity: "glossary", EntityID: id, Details: details})
}

func (s *server) getGlossary(w http.ResponseWriter, r *http.Request) {
	q := r.URL.Query()
	v, err := s.Glossary.Get(r.Context(), s.org(r), s.viewer(r), q.Get("scope"), q.Get("ref"))
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, v)
}

func (s *server) putGlossaryTerm(w http.ResponseWriter, r *http.Request) {
	var in glossaryBody
	if err := s.decode(w, r, &in); err != nil {
		s.fail(w, err)
		return
	}
	t, err := s.Glossary.Upsert(r.Context(), s.org(r), s.viewer(r), in.Scope, in.Ref, glossary.Input{ID: in.ID, Country: in.Country, Term: in.Term, Definition: in.Definition, Aliases: in.Aliases, Forbidden: in.Forbidden})
	if err != nil {
		s.fail(w, err)
		return
	}
	s.auditGlossary(r, "glossary.term_saved", in.Scope, in.Ref, map[string]any{"term": t.Term, "country": t.Country})
	writeJSON(w, http.StatusOK, t)
}

func (s *server) deleteGlossaryTerm(w http.ResponseWriter, r *http.Request) {
	q := r.URL.Query()
	id := chi.URLParam(r, "id")
	if err := s.Glossary.Delete(r.Context(), s.org(r), s.viewer(r), q.Get("scope"), q.Get("ref"), id); err != nil {
		s.fail(w, err)
		return
	}
	s.auditGlossary(r, "glossary.term_deleted", q.Get("scope"), q.Get("ref"), map[string]any{"term_id": id})
	writeJSON(w, http.StatusOK, map[string]bool{"ok": true})
}

func (s *server) importGlossary(w http.ResponseWriter, r *http.Request) {
	name, data, ok := s.templateUpload(w, r, glossary.MaxImportBytes)
	if !ok {
		return
	}
	scope, ref := r.FormValue("scope"), r.FormValue("ref")
	res, err := s.Glossary.Import(r.Context(), s.org(r), s.viewer(r), scope, ref, name, data)
	if err != nil {
		s.fail(w, err)
		return
	}
	s.auditGlossary(r, "glossary.imported", scope, ref, map[string]any{"added": res.Added, "skipped": res.Skipped, "invalid": res.Invalid})
	writeJSON(w, http.StatusOK, res)
}

func (s *server) glossaryStarters(w http.ResponseWriter, _ *http.Request) {
	writeJSON(w, http.StatusOK, list(glossary.Packs()))
}

func (s *server) loadGlossaryStarter(w http.ResponseWriter, r *http.Request) {
	var in glossaryBody
	if err := s.decode(w, r, &in); err != nil {
		s.fail(w, err)
		return
	}
	added, skipped, err := s.Glossary.LoadStarter(r.Context(), s.org(r), s.viewer(r), in.Scope, in.Ref, in.Pack)
	if err != nil {
		s.fail(w, err)
		return
	}
	s.auditGlossary(r, "glossary.starter_loaded", in.Scope, in.Ref, map[string]any{"pack": in.Pack, "added": added, "skipped": skipped})
	writeJSON(w, http.StatusOK, map[string]int{"added": added, "skipped": skipped})
}

func (s *server) putGlossaryCountries(w http.ResponseWriter, r *http.Request) {
	var in glossaryBody
	if err := s.decode(w, r, &in); err != nil {
		s.fail(w, err)
		return
	}
	cs, err := s.Glossary.SetCountries(r.Context(), s.org(r), s.viewer(r), in.Scope, in.Ref, in.Countries)
	if err != nil {
		s.fail(w, err)
		return
	}
	s.auditGlossary(r, "glossary.countries_saved", in.Scope, in.Ref, map[string]any{"countries": cs})
	writeJSON(w, http.StatusOK, map[string]any{"countries": list(cs)})
}

func (s *server) checkGlossary(w http.ResponseWriter, r *http.Request) {
	var in glossaryBody
	if err := s.decode(w, r, &in); err != nil {
		s.fail(w, err)
		return
	}
	found, err := s.Glossary.CheckText(r.Context(), s.org(r), s.viewer(r), in.Office, in.Text)
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"findings": list(found)})
}
