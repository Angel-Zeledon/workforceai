package api

import (
	"errors"
	"net/http"
	"net/url"

	"github.com/go-chi/chi/v5"

	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/directory"
	"aiworkforce/backend/internal/domain"
)

// The company's directory from its identity provider (internal/directory): the OIDC claims that carry the department
// and the manager, the mapping of the IdP's department names to offices, and the queue of departments nobody mapped.
// It is the platform administration (TI): the same people who run SSO and SCIM.
//
//	GET    /directory                    claims, mappings, queue, and the people the directory placed
//	PUT    /directory/settings           {department_claim, manager_claim}
//	PUT    /directory/mappings           {label, office_id, ignored}: map (or ignore) a department; waiting people are placed at once
//	DELETE /directory/mappings/{key}     take a mapping away; its people go back to the queue and lose that office
func (s *server) mountDirectory(r chi.Router) {
	if s.Directory == nil {
		return
	}
	plat := s.requireFunction(auth.FuncPlatform)
	r.With(s.can(auth.PermMembersManage), plat).Get("/directory", s.getDirectory)
	r.With(s.can(auth.PermMembersManage), plat).Put("/directory/settings", s.putDirectorySettings)
	r.With(s.can(auth.PermMembersManage), plat).Put("/directory/mappings", s.putDirectoryMapping)
	r.With(s.can(auth.PermMembersManage), plat).Delete("/directory/mappings/{key}", s.deleteDirectoryMapping)
}

type directoryPerson struct {
	UserID     string `json:"user_id"`
	Department string `json:"department"`
	OfficeID   string `json:"office_id"`
	Review     bool   `json:"review"`
	ManagerID  string `json:"manager_id"`
	Source     string `json:"source"`
}

func (s *server) dirFail(w http.ResponseWriter, err error) {
	if errors.Is(err, directory.ErrInvalid) {
		codeErr(w, http.StatusBadRequest, "invalid", "revisa el nombre del departamento, el área elegida o los nombres de los campos")
		return
	}
	if errors.Is(err, directory.ErrNotFound) {
		codeErr(w, http.StatusNotFound, "not_found", "not found")
		return
	}
	s.fail(w, err)
}

func (s *server) getDirectory(w http.ResponseWriter, r *http.Request) {
	org := s.org(r)
	set, err := s.Directory.GetSettings(r.Context(), org)
	if err != nil {
		s.fail(w, err)
		return
	}
	maps, err := s.Directory.Mappings(r.Context(), org)
	if err != nil {
		s.fail(w, err)
		return
	}
	queue, err := s.Directory.Queue(r.Context(), org)
	if err != nil {
		s.fail(w, err)
		return
	}
	people, err := s.Directory.People(r.Context(), org)
	if err != nil {
		s.fail(w, err)
		return
	}
	ps := make([]directoryPerson, 0, len(people))
	for _, p := range people {
		ps = append(ps, directoryPerson{UserID: p.UserID, Department: p.Department, OfficeID: p.OfficeID, Review: p.Review, ManagerID: p.ManagerUserID, Source: p.Source})
	}
	writeJSON(w, http.StatusOK, map[string]any{"settings": set, "mappings": maps, "queue": queue, "people": ps})
}

func (s *server) putDirectorySettings(w http.ResponseWriter, r *http.Request) {
	var in directory.Settings
	if err := s.decode(w, r, &in); err != nil {
		s.fail(w, err)
		return
	}
	out, err := s.Directory.PutSettings(r.Context(), s.org(r), s.actor(r), in)
	if err != nil {
		s.dirFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, out)
}

func (s *server) putDirectoryMapping(w http.ResponseWriter, r *http.Request) {
	var in struct {
		Label    string `json:"label"`
		OfficeID string `json:"office_id"`
		Ignored  bool   `json:"ignored"`
	}
	if err := s.decode(w, r, &in); err != nil {
		s.fail(w, err)
		return
	}
	out, err := s.Directory.Map(r.Context(), s.org(r), s.actor(r), in.Label, in.OfficeID, in.Ignored)
	if err != nil {
		s.dirFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, out)
}

func (s *server) deleteDirectoryMapping(w http.ResponseWriter, r *http.Request) {
	key, err := url.PathUnescape(chi.URLParam(r, "key"))
	if err != nil {
		s.fail(w, domain.ErrInvalid)
		return
	}
	if err := s.Directory.Unmap(r.Context(), s.org(r), s.actor(r), key); err != nil {
		s.dirFail(w, err)
		return
	}
	w.WriteHeader(http.StatusNoContent)
}
