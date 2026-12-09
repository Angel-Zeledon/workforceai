package api

import (
	"errors"
	"net/http"
	"strconv"
	"strings"

	"github.com/go-chi/chi/v5"

	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/extdocs"
)

// Documents read where they live: Microsoft 365 (SharePoint, OneDrive) and Google Drive (internal/extdocs, owner
// decision 2026-12-07). The administration of the platform (function «platform», permission connections:manage)
// connects and configures them; every person reads, in the Archivos screen, what they themselves may open at the source.
//
//	GET    /extdocs/connections                                  both sources: connected or not, last round, counts, labels seen
//	PUT    /extdocs/{provider}/connection                        connect or change the settings (the credentials are tried first)
//	DELETE /extdocs/{provider}/connection                        disconnect and erase what was indexed
//	POST   /extdocs/{provider}/sync                              start a round now
//	PUT    /extdocs/{provider}/labels                            {allowed: [...]}: sensitivity labels that may be indexed
//	GET    /extdocs/{provider}/offices/{office}/groups           the groups that stand for a department
//	PUT    /extdocs/{provider}/offices/{office}/groups           {groups: [...]}
//	GET    /extdocs/documents?q=                                 what the person can open (files:read; no query = the newest)
//
// provider is m365 or google.

func (s *server) mountExtDocs(r chi.Router) {
	if s.ExtDocs == nil {
		return
	}
	manage := s.can(auth.PermConnectionsManage)
	r.With(manage).Get("/extdocs/connections", s.extList)
	r.With(manage).Put("/extdocs/{provider}/connection", s.extConnect)
	r.With(manage).Delete("/extdocs/{provider}/connection", s.extDisconnect)
	r.With(manage).Post("/extdocs/{provider}/sync", s.extSync)
	r.With(manage).Put("/extdocs/{provider}/labels", s.extLabels)
	r.With(manage).Get("/extdocs/{provider}/offices/{office}/groups", s.extGroups)
	r.With(manage).Put("/extdocs/{provider}/offices/{office}/groups", s.extSetGroups)
	r.With(s.can(auth.PermFilesRead)).Get("/extdocs/documents", s.extDocuments)
}

func (s *server) extFail(w http.ResponseWriter, err error) {
	switch {
	case errors.Is(err, extdocs.ErrAuth):
		codeErr(w, http.StatusBadRequest, "extdocs_auth_failed", "the source refused these credentials")
	case errors.Is(err, extdocs.ErrInvalid):
		codeErr(w, http.StatusBadRequest, "extdocs_invalid", "some of the data is missing or wrong")
	case errors.Is(err, extdocs.ErrUnavailable):
		codeErr(w, http.StatusBadGateway, "extdocs_unavailable", "the source is not answering")
	case errors.Is(err, extdocs.ErrNotFound), errors.Is(err, extdocs.ErrGone):
		codeErr(w, http.StatusNotFound, "not_found", "not found")
	default:
		s.fail(w, err)
	}
}

func extProvider(r *http.Request) (extdocs.Provider, bool) {
	p := extdocs.Provider(chi.URLParam(r, "provider"))
	return p, p.Valid()
}

func (s *server) extList(w http.ResponseWriter, r *http.Request) {
	st, err := s.ExtDocs.Statuses(r.Context(), s.org(r))
	if err != nil {
		s.extFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"sources": st})
}

type extConnectBody struct {
	TenantID           string   `json:"tenant_id"`
	ClientID           string   `json:"client_id"`
	ClientSecret       string   `json:"client_secret"`
	SiteIDs            []string `json:"site_ids"`
	DriveIDs           []string `json:"drive_ids"`
	SyncUser           string   `json:"sync_user"`
	Domain             string   `json:"domain"`
	LabelIDs           []string `json:"label_ids"`
	ServiceAccountJSON string   `json:"service_account_json"`
}

func (s *server) extConnect(w http.ResponseWriter, r *http.Request) {
	p, ok := extProvider(r)
	if !ok {
		codeErr(w, http.StatusNotFound, "not_found", "not found")
		return
	}
	var b extConnectBody
	if err := s.decode(w, r, &b); err != nil {
		s.fail(w, err)
		return
	}
	cfg := extdocs.Config{TenantID: b.TenantID, ClientID: b.ClientID, SiteIDs: b.SiteIDs, DriveIDs: b.DriveIDs, SyncUser: b.SyncUser, Domain: b.Domain, LabelIDs: b.LabelIDs}
	sec := extdocs.Secret{ClientSecret: strings.TrimSpace(b.ClientSecret), ServiceAccountJSON: strings.TrimSpace(b.ServiceAccountJSON)}
	if p == extdocs.M365 {
		sec.ServiceAccountJSON = ""
	} else {
		sec.ClientSecret = ""
	}
	if err := s.ExtDocs.Connect(r.Context(), s.org(r), s.actor(r), p, cfg, sec); err != nil {
		s.extFail(w, err)
		return
	}
	s.extList(w, r)
}

func (s *server) extDisconnect(w http.ResponseWriter, r *http.Request) {
	p, ok := extProvider(r)
	if !ok {
		codeErr(w, http.StatusNotFound, "not_found", "not found")
		return
	}
	if err := s.ExtDocs.Disconnect(r.Context(), s.org(r), s.actor(r), p); err != nil {
		s.extFail(w, err)
		return
	}
	s.extList(w, r)
}

func (s *server) extSync(w http.ResponseWriter, r *http.Request) {
	p, ok := extProvider(r)
	if !ok {
		codeErr(w, http.StatusNotFound, "not_found", "not found")
		return
	}
	if !s.ExtDocs.Connected(r.Context(), s.org(r), p) {
		codeErr(w, http.StatusNotFound, "not_found", "not found")
		return
	}
	s.ExtDocs.RequestSync(s.org(r), p)
	writeJSON(w, http.StatusAccepted, map[string]any{"ok": true})
}

func (s *server) extLabels(w http.ResponseWriter, r *http.Request) {
	p, ok := extProvider(r)
	if !ok {
		codeErr(w, http.StatusNotFound, "not_found", "not found")
		return
	}
	var b struct {
		Allowed []string `json:"allowed"`
	}
	if err := s.decode(w, r, &b); err != nil {
		s.fail(w, err)
		return
	}
	if err := s.ExtDocs.SetAllowedLabels(r.Context(), s.org(r), s.actor(r), p, b.Allowed); err != nil {
		s.extFail(w, err)
		return
	}
	s.extList(w, r)
}

// extOffice answers 404 when the department does not exist or the person cannot enter it (private departments do not
// reveal themselves to outsiders).
func (s *server) extOffice(w http.ResponseWriter, r *http.Request) (string, bool) {
	id := chi.URLParam(r, "office")
	if m := s.quotaModel(r); m != nil {
		if _, ok := m.Office(id); !ok || !m.CanEnter(s.viewer(r), id) {
			codeErr(w, http.StatusNotFound, "not_found", "not found")
			return "", false
		}
		return id, true
	}
	codeErr(w, http.StatusNotFound, "not_found", "not found")
	return "", false
}

func (s *server) extGroups(w http.ResponseWriter, r *http.Request) {
	p, ok := extProvider(r)
	if !ok {
		codeErr(w, http.StatusNotFound, "not_found", "not found")
		return
	}
	office, ok := s.extOffice(w, r)
	if !ok {
		return
	}
	gs, err := s.ExtDocs.OfficeGroups(r.Context(), s.org(r), p, office)
	if err != nil {
		s.extFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"groups": list(gs)})
}

func (s *server) extSetGroups(w http.ResponseWriter, r *http.Request) {
	p, ok := extProvider(r)
	if !ok {
		codeErr(w, http.StatusNotFound, "not_found", "not found")
		return
	}
	office, ok := s.extOffice(w, r)
	if !ok {
		return
	}
	var b struct {
		Groups []string `json:"groups"`
	}
	if err := s.decode(w, r, &b); err != nil {
		s.fail(w, err)
		return
	}
	if err := s.ExtDocs.SetOfficeGroups(r.Context(), s.org(r), s.actor(r), p, office, b.Groups); err != nil {
		s.extFail(w, err)
		return
	}
	s.extGroups(w, r)
}

func (s *server) extDocuments(w http.ResponseWriter, r *http.Request) {
	ctx, org := r.Context(), s.org(r)
	person := ""
	if pr, ok := auth.PrincipalFrom(ctx); ok && s.AuthEnabled {
		person = pr.UserID
	}
	limit, _ := strconv.Atoi(r.URL.Query().Get("limit"))
	hits, err := s.ExtDocs.ListFor(ctx, org, person, r.URL.Query().Get("q"), limit)
	if err != nil {
		s.extFail(w, err)
		return
	}
	if hits == nil {
		hits = []extdocs.Hit{}
	}
	writeJSON(w, http.StatusOK, map[string]any{"connected": s.ExtDocs.AnyConnected(ctx, org), "documents": hits})
}
