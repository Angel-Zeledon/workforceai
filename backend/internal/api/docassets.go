package api

import (
	"errors"
	"io"
	"net/http"
	"slices"
	"strconv"

	"github.com/go-chi/chi/v5"

	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/docassets"
	"aiworkforce/backend/internal/drive"
)

// What a department gives its agents to work the company's way (internal/docassets), and the tracked changes of a
// Word file.
//
//	GET    /offices/{id}/playbook                    the playbook that applies (own or inherited) and its saved versions
//	PUT    /offices/{id}/playbook                    {name, note, clauses}: saves a NEW version
//	GET    /offices/{id}/playbook/versions/{n}       one saved version
//	GET    /offices/{id}/deck-template               the PowerPoint template that applies (without the file)
//	PUT    /offices/{id}/deck-template               multipart file (.potx or .pptx): replaces the department's template
//	DELETE /offices/{id}/deck-template
//	GET    /drive/files/{id}/changes                 tracked changes and comments of a .docx
//	POST   /drive/files/{id}/changes/resolve         {action: accept|reject, ids?}: a new version
//
// Who may change the assets: the leader of the department or of one above it, the direction of the business and the
// administration of the platform (General: those two). Who may read them: those, and the members of the department
// or of one below it. The server decides; the screen only presents.

func (s *server) mountDocAssets(r chi.Router) {
	if s.DocAssets == nil {
		return
	}
	read := s.can(auth.PermActivityRead) // each handler decides who sees and who changes
	r.With(read).Get("/offices/{id}/playbook", s.playbookGet)
	r.With(read).Put("/offices/{id}/playbook", s.playbookPut)
	r.With(read).Get("/offices/{id}/playbook/versions/{n}", s.playbookVersion)
	r.With(read).Get("/offices/{id}/deck-template", s.deckTemplateGet)
	r.With(read).Put("/offices/{id}/deck-template", s.deckTemplatePut)
	r.With(read).Delete("/offices/{id}/deck-template", s.deckTemplateDelete)
}

func (s *server) mountDocxChanges(r chi.Router, read, write func(http.Handler) http.Handler) {
	r.With(read).Get("/drive/files/{id}/changes", s.driveChanges)
	r.With(write).Post("/drive/files/{id}/changes/resolve", s.driveResolveChanges)
}

func deptParam(r *http.Request) string {
	id := chi.URLParam(r, "id")
	if id == "" {
		return docassets.GeneralID
	}
	return id
}

func (s *server) mayManageAssets(r *http.Request, dept string) bool {
	if s.isBusiness(r) || s.isPlatform(r) {
		return true
	}
	if dept == docassets.GeneralID {
		return false
	}
	return s.ledDepartments(r)[dept]
}

func (s *server) mayViewAssets(r *http.Request, dept string) bool {
	if s.mayManageAssets(r, dept) || dept == docassets.GeneralID {
		return true
	}
	m := s.quotaModel(r)
	if m == nil {
		return false
	}
	mine := m.OfficesOf(s.viewer(r).UserID)
	if slices.Contains(mine, dept) {
		return true
	}
	for _, d := range m.Descendants(dept) {
		if slices.Contains(mine, d) {
			return true
		}
	}
	return false
}

func (s *server) assetsDeny(w http.ResponseWriter, manage bool) {
	if manage {
		codeErr(w, http.StatusForbidden, "forbidden", "Solo los responsables del departamento o de uno superior, y la dirección, pueden cambiarlo.")
		return
	}
	codeErr(w, http.StatusForbidden, "forbidden", "Esto es de otro departamento: solo lo ven su gente y sus responsables.")
}

func (s *server) assetsFail(w http.ResponseWriter, err error) {
	if errors.Is(err, docassets.ErrInvalid) {
		msg := err.Error()
		if i := len("docassets: invalid: "); len(msg) > i {
			msg = msg[i:]
		}
		codeErr(w, http.StatusBadRequest, "invalid", "No se pudo guardar: "+msg)
		return
	}
	s.connErr(w, err)
}

func (s *server) playbookGet(w http.ResponseWriter, r *http.Request) {
	dept := deptParam(r)
	if !s.mayViewAssets(r, dept) {
		s.assetsDeny(w, false)
		return
	}
	p, ok, err := s.DocAssets.Playbook(r.Context(), s.org(r), dept)
	if err != nil {
		s.assetsFail(w, err)
		return
	}
	vs, err := s.DocAssets.PlaybookVersions(r.Context(), s.org(r), dept)
	if err != nil {
		s.assetsFail(w, err)
		return
	}
	type ver struct {
		Version   int    `json:"version"`
		Note      string `json:"note,omitempty"`
		CreatedBy string `json:"created_by,omitempty"`
		CreatedAt any    `json:"created_at"`
		Clauses   int    `json:"clauses"`
	}
	list := []ver{}
	for _, v := range vs {
		list = append(list, ver{v.Version, v.Note, s.personName(r.Context(), s.org(r), v.CreatedBy), v.CreatedAt, len(v.Clauses)})
	}
	out := map[string]any{"playbook": nil, "versions": list, "can_manage": s.mayManageAssets(r, dept)}
	if ok {
		out["playbook"] = p
	}
	writeJSON(w, http.StatusOK, out)
}

func (s *server) playbookPut(w http.ResponseWriter, r *http.Request) {
	dept := deptParam(r)
	if !s.mayManageAssets(r, dept) {
		s.assetsDeny(w, true)
		return
	}
	var body struct {
		Name    string             `json:"name"`
		Note    string             `json:"note"`
		Clauses []docassets.Clause `json:"clauses"`
	}
	if err := s.decode(w, r, &body); err != nil {
		s.connErr(w, err)
		return
	}
	p, err := s.DocAssets.SavePlaybook(r.Context(), s.org(r), dept, body.Name, body.Note, s.actor(r), body.Clauses)
	if err != nil {
		s.assetsFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"playbook": p})
}

func (s *server) playbookVersion(w http.ResponseWriter, r *http.Request) {
	dept := deptParam(r)
	if !s.mayViewAssets(r, dept) {
		s.assetsDeny(w, false)
		return
	}
	n, err := strconv.Atoi(chi.URLParam(r, "n"))
	if err != nil {
		codeErr(w, http.StatusBadRequest, "invalid", "La versión no es válida.")
		return
	}
	p, ok, err := s.DocAssets.PlaybookVersion(r.Context(), s.org(r), dept, n)
	if err != nil {
		s.assetsFail(w, err)
		return
	}
	if !ok {
		codeErr(w, http.StatusNotFound, "not_found", "Esa versión del playbook no existe.")
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"playbook": p})
}

func (s *server) deckTemplateGet(w http.ResponseWriter, r *http.Request) {
	dept := deptParam(r)
	if !s.mayViewAssets(r, dept) {
		s.assetsDeny(w, false)
		return
	}
	t, _, ok, err := s.DocAssets.Template(r.Context(), s.org(r), dept)
	if err != nil {
		s.assetsFail(w, err)
		return
	}
	out := map[string]any{"template": nil, "can_manage": s.mayManageAssets(r, dept)}
	if ok {
		out["template"] = t
	}
	writeJSON(w, http.StatusOK, out)
}

func (s *server) deckTemplatePut(w http.ResponseWriter, r *http.Request) {
	dept := deptParam(r)
	if !s.mayManageAssets(r, dept) {
		s.assetsDeny(w, true)
		return
	}
	r.Body = http.MaxBytesReader(w, r.Body, docassets.MaxTemplateBytes+(1<<20))
	if err := r.ParseMultipartForm(8 << 20); err != nil {
		codeErr(w, http.StatusBadRequest, "invalid", "No se pudo leer el archivo: sube una plantilla .potx o .pptx de menos de 20 MB.")
		return
	}
	file, hdr, err := r.FormFile("file")
	if err != nil {
		codeErr(w, http.StatusBadRequest, "invalid", "Falta el archivo de la plantilla (.potx o .pptx).")
		return
	}
	defer file.Close()
	data, err := io.ReadAll(io.LimitReader(file, docassets.MaxTemplateBytes+1))
	if err != nil {
		codeErr(w, http.StatusBadRequest, "invalid", "No se pudo leer el archivo.")
		return
	}
	t, err := s.DocAssets.UploadTemplate(r.Context(), s.org(r), dept, hdr.Filename, s.actor(r), data)
	if err != nil {
		s.assetsFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"template": t})
}

func (s *server) deckTemplateDelete(w http.ResponseWriter, r *http.Request) {
	dept := deptParam(r)
	if !s.mayManageAssets(r, dept) {
		s.assetsDeny(w, true)
		return
	}
	if err := s.DocAssets.DeleteTemplate(r.Context(), s.org(r), dept); err != nil {
		s.assetsFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"ok": true})
}

// driveChanges: GET /drive/files/{id}/changes?version=
func (s *server) driveChanges(w http.ResponseWriter, r *http.Request) {
	f, ok := s.driveFileFor(w, r, drive.AccessRead)
	if !ok {
		return
	}
	ch, err := s.Drive.DocxChanges(r.Context(), f, queryInt(r, "version"))
	if err != nil {
		s.driveFail(w, err)
		return
	}
	w.Header().Set("Cache-Control", "private, no-store")
	writeJSON(w, http.StatusOK, map[string]any{"file_id": f.ID, "changes": ch})
}

// driveResolveChanges: POST /drive/files/{id}/changes/resolve {action, ids?}
func (s *server) driveResolveChanges(w http.ResponseWriter, r *http.Request) {
	f, ok := s.driveFileFor(w, r, drive.AccessEdit)
	if !ok {
		return
	}
	var body struct {
		Action string `json:"action"`
		IDs    []int  `json:"ids"`
	}
	if err := s.decode(w, r, &body); err != nil {
		s.connErr(w, err)
		return
	}
	if body.Action != "accept" && body.Action != "reject" {
		codeErr(w, http.StatusBadRequest, "invalid", "Elige aceptar o rechazar los cambios.")
		return
	}
	nf, n, err := s.Drive.ResolveDocxChanges(r.Context(), s.drivePrincipal(r), f, body.Action == "accept", body.IDs, expectedVersion(r))
	if err != nil {
		s.driveFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"file": nf, "resolved": n})
}
