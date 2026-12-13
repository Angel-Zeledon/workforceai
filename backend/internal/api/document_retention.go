package api

import (
	"net/http"
	"strconv"
	"strings"
	"time"

	"github.com/go-chi/chi/v5"

	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/docretention"
)

// Retention of documents by type (internal/docretention). The compliance function defines the types and the policies; the
// direction and the platform administration read them. Nothing is deleted by these routes except «run now» (and the janitor,
// which is off until compliance turns it on).
//
//	GET    /document-retention                      types, policies, folder rules and the janitor's settings
//	POST   /document-retention/types                {name, description, start_event, keywords}
//	PUT    /document-retention/types/{id}           {name, description, keywords, archived}
//	PUT    /document-retention/policies             {office_id, type_id, retain_days, max_days, note}
//	DELETE /document-retention/policies             ?office_id=&type_id=
//	GET    /document-retention/rule                 ?office_id=&type_id= the effective rule after the tree
//	PUT    /document-retention/folders/{folder_id}  {type_id}
//	DELETE /document-retention/folders/{folder_id}
//	PUT    /document-retention/files/{file_id}      {type_id, event_date}
//	DELETE /document-retention/files/{file_id}
//	GET    /document-retention/suggestions          files without a type that look like one
//	GET    /document-retention/preview              what the janitor would delete now
//	POST   /document-retention/run                  run it now
//	PUT    /document-retention/janitor              {enabled}
//	GET    /document-retention/log                  the deletions

func (s *server) mountDocRetention(r chi.Router) {
	if s.DocRetention == nil {
		return
	}
	read := s.can(auth.PermAgentsRead)
	see := s.requireFunction(auth.FuncCompliance, auth.FuncBusiness, auth.FuncPlatform)
	write := s.requireFunction(auth.FuncCompliance)
	r.With(read, see).Get("/document-retention", s.getDocRetention)
	r.With(read, see).Get("/document-retention/rule", s.getDocRule)
	r.With(read, see).Get("/document-retention/preview", s.previewDocRetention)
	r.With(read, see).Get("/document-retention/log", s.docRetentionLog)
	r.With(read, see).Get("/document-retention/suggestions", s.docSuggestions)
	r.With(read, write).Post("/document-retention/types", s.createDocType)
	r.With(read, write).Put("/document-retention/types/{id}", s.updateDocType)
	r.With(read, write).Put("/document-retention/policies", s.putDocPolicy)
	r.With(read, write).Delete("/document-retention/policies", s.deleteDocPolicy)
	r.With(read, write).Put("/document-retention/folders/{folder}", s.putDocFolder)
	r.With(read, write).Delete("/document-retention/folders/{folder}", s.deleteDocFolder)
	r.With(read, write).Put("/document-retention/files/{file}", s.putDocFile)
	r.With(read, write).Delete("/document-retention/files/{file}", s.deleteDocFile)
	r.With(read, write).Post("/document-retention/run", s.runDocRetention)
	r.With(read, write).Put("/document-retention/janitor", s.putDocJanitor)
}

func (s *server) canManageDocRetention(r *http.Request) bool {
	if !s.AuthEnabled {
		return true
	}
	p, ok := auth.PrincipalFrom(r.Context())
	return ok && p.HasFunction(auth.FuncCompliance)
}

func (s *server) getDocRetention(w http.ResponseWriter, r *http.Request) {
	ctx, org := r.Context(), s.org(r)
	types, err := s.DocRetention.Types(ctx, org)
	if err != nil {
		s.fail(w, err)
		return
	}
	pols, err := s.DocRetention.Policies(ctx, org)
	if err != nil {
		s.fail(w, err)
		return
	}
	rules, err := s.DocRetention.FolderRules(ctx, org)
	if err != nil {
		s.fail(w, err)
		return
	}
	st, err := s.DocRetention.Settings(ctx, org)
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"types": types, "policies": pols, "folder_rules": rules, "settings": st,
		"can_manage": s.canManageDocRetention(r), "start_events": docretention.StartEvents})
}

type docTypeBody struct {
	Name        *string   `json:"name"`
	Description *string   `json:"description"`
	StartEvent  string    `json:"start_event"`
	Keywords    *[]string `json:"keywords"`
	Archived    *bool     `json:"archived"`
}

func (s *server) createDocType(w http.ResponseWriter, r *http.Request) {
	var in docTypeBody
	if err := s.decode(w, r, &in); err != nil {
		s.fail(w, err)
		return
	}
	var kw []string
	if in.Keywords != nil {
		kw = *in.Keywords
	}
	t, err := s.DocRetention.CreateType(r.Context(), s.org(r), s.actor(r), docretention.TypeInput{Name: deref(in.Name), Description: deref(in.Description), StartEvent: in.StartEvent, Keywords: kw})
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, http.StatusCreated, t)
}

func (s *server) updateDocType(w http.ResponseWriter, r *http.Request) {
	var in docTypeBody
	if err := s.decode(w, r, &in); err != nil {
		s.fail(w, err)
		return
	}
	t, err := s.DocRetention.UpdateType(r.Context(), s.org(r), s.actor(r), chi.URLParam(r, "id"), in.Name, in.Description, in.Keywords, in.Archived)
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, t)
}

type docPolicyBody struct {
	OfficeID   string `json:"office_id"`
	TypeID     string `json:"type_id"`
	RetainDays int    `json:"retain_days"`
	MaxDays    int    `json:"max_days"`
	Note       string `json:"note"`
}

func (s *server) putDocPolicy(w http.ResponseWriter, r *http.Request) {
	var in docPolicyBody
	if err := s.decode(w, r, &in); err != nil {
		s.fail(w, err)
		return
	}
	p, err := s.DocRetention.SetPolicy(r.Context(), s.org(r), s.actor(r), docretention.Policy{OfficeID: in.OfficeID, TypeID: in.TypeID, RetainDays: in.RetainDays, MaxDays: in.MaxDays, Note: in.Note})
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, p)
}

func (s *server) deleteDocPolicy(w http.ResponseWriter, r *http.Request) {
	if err := s.DocRetention.RemovePolicy(r.Context(), s.org(r), s.actor(r), r.URL.Query().Get("office_id"), r.URL.Query().Get("type_id")); err != nil {
		s.fail(w, err)
		return
	}
	w.WriteHeader(http.StatusNoContent)
}

func (s *server) getDocRule(w http.ResponseWriter, r *http.Request) {
	rule, err := s.DocRetention.RuleFor(r.Context(), s.org(r), r.URL.Query().Get("office_id"), r.URL.Query().Get("type_id"))
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, rule)
}

func (s *server) putDocFolder(w http.ResponseWriter, r *http.Request) {
	var in struct {
		TypeID string `json:"type_id"`
	}
	if err := s.decode(w, r, &in); err != nil {
		s.fail(w, err)
		return
	}
	if err := s.DocRetention.SetFolderRule(r.Context(), s.org(r), s.actor(r), chi.URLParam(r, "folder"), in.TypeID); err != nil {
		s.fail(w, err)
		return
	}
	w.WriteHeader(http.StatusNoContent)
}

func (s *server) deleteDocFolder(w http.ResponseWriter, r *http.Request) {
	if err := s.DocRetention.RemoveFolderRule(r.Context(), s.org(r), s.actor(r), chi.URLParam(r, "folder")); err != nil {
		s.fail(w, err)
		return
	}
	w.WriteHeader(http.StatusNoContent)
}

func (s *server) putDocFile(w http.ResponseWriter, r *http.Request) {
	var in struct {
		TypeID    string `json:"type_id"`
		EventDate string `json:"event_date"`
	}
	if err := s.decode(w, r, &in); err != nil {
		s.fail(w, err)
		return
	}
	var ev *time.Time
	if d := strings.TrimSpace(in.EventDate); d != "" {
		t, err := time.Parse("2006-01-02", d[:min(len(d), 10)])
		if err != nil {
			codeErr(w, http.StatusBadRequest, "invalid", "the date of the event must look like 2026-12-31")
			return
		}
		ev = &t
	}
	c, err := s.DocRetention.Classify(r.Context(), s.org(r), s.actor(r), chi.URLParam(r, "file"), in.TypeID, ev)
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, c)
}

func (s *server) deleteDocFile(w http.ResponseWriter, r *http.Request) {
	if err := s.DocRetention.Unclassify(r.Context(), s.org(r), s.actor(r), chi.URLParam(r, "file")); err != nil {
		s.fail(w, err)
		return
	}
	w.WriteHeader(http.StatusNoContent)
}

func (s *server) docSuggestions(w http.ResponseWriter, r *http.Request) {
	limit, _ := strconv.Atoi(r.URL.Query().Get("limit"))
	out, err := s.DocRetention.Suggestions(r.Context(), s.org(r), limit)
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"suggestions": out})
}

func (s *server) previewDocRetention(w http.ResponseWriter, r *http.Request) {
	p, err := s.DocRetention.Preview(r.Context(), s.org(r))
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, p)
}

func (s *server) runDocRetention(w http.ResponseWriter, r *http.Request) {
	res, err := s.DocRetention.Run(r.Context(), s.org(r), s.actor(r))
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, res)
}

func (s *server) putDocJanitor(w http.ResponseWriter, r *http.Request) {
	var in struct {
		Enabled bool `json:"enabled"`
	}
	if err := s.decode(w, r, &in); err != nil {
		s.fail(w, err)
		return
	}
	st, err := s.DocRetention.SetEnabled(r.Context(), s.org(r), s.actor(r), in.Enabled)
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, st)
}

func (s *server) docRetentionLog(w http.ResponseWriter, r *http.Request) {
	limit, _ := strconv.Atoi(r.URL.Query().Get("limit"))
	out, err := s.DocRetention.Log(r.Context(), s.org(r), limit)
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"log": out})
}
