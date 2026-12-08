package api

import (
	"errors"
	"net/http"
	"time"

	"github.com/go-chi/chi/v5"

	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/connectors"
)

// Network connectors (internal/connectors): the program a company's IT runs inside its network so agents can use MCP
// servers that are not on the internet. Two sets of routes:
//   - admin routes (/connectors...), behind the session and the connection permissions: create (one-time token), list
//     with live state, rotate, issue a new token, revoke;
//   - the routes the connector program itself calls (/connector/enrol, /connector/link, /connector/download/...): public,
//     each authenticated by its own token, with a per-address rate limit in front.

var (
	connectorEnrolLimit = auth.Limit{Max: 30, Window: time.Minute}
	connectorLinkLimit  = auth.Limit{Max: 120, Window: time.Minute}
	connectorFileLimit  = auth.Limit{Max: 60, Window: time.Minute}
)

func (s *server) connectorErr(w http.ResponseWriter, err error) {
	switch {
	case errors.Is(err, connectors.ErrNotFound):
		codeErr(w, http.StatusNotFound, "not_found", "not found")
	case errors.Is(err, connectors.ErrInvalid):
		codeErr(w, http.StatusBadRequest, "invalid", "a name is required (max 80 characters)")
	case errors.Is(err, connectors.ErrLimit):
		codeErr(w, http.StatusConflict, "connector_limit", "too many connectors: revoke one you no longer use")
	case errors.Is(err, connectors.ErrOffline):
		codeErr(w, http.StatusConflict, "connector_offline", "the connector is not connected right now")
	case errors.Is(err, connectors.ErrTimeout):
		codeErr(w, http.StatusGatewayTimeout, "connector_no_answer", "the connector did not confirm in time")
	case errors.Is(err, connectors.ErrConflict):
		codeErr(w, http.StatusConflict, "conflict", "the connector is revoked or not active")
	default:
		s.connErr(w, err)
	}
}

func (s *server) mountConnectors(r chi.Router) {
	if s.Connectors == nil {
		return
	}
	read := s.can(auth.PermConnectionsRead)
	manage := s.can(auth.PermConnectionsManage)
	revoke := s.can(auth.PermConnectionsRevoke)
	r.With(read).Get("/connectors", s.connectorList)
	r.With(manage).Post("/connectors", s.connectorCreate)
	r.With(manage).Post("/connectors/{id}/rotate", s.connectorRotate)
	r.With(manage).Post("/connectors/{id}/token", s.connectorToken)
	r.With(revoke).Post("/connectors/{id}/revoke", s.connectorRevoke)
}

func (s *server) mountConnectorPublic(r chi.Router) {
	if s.Connectors == nil || s.ConnectorHandler == nil {
		return
	}
	lim := s.ConnectorLimiter
	if lim == nil {
		lim = auth.NewMemoryLimiter()
	}
	h := s.ConnectorHandler
	ip := auth.IPKey("connector", s.TrustedProxies)
	r.Route("/connector", func(r chi.Router) {
		r.Use(publicInboxHeaders) // never cached nor sniffed
		r.With(auth.RateLimit(lim, connectorEnrolLimit, ip, true)).Post("/enrol", h.Enrol)
		r.With(auth.RateLimit(lim, connectorLinkLimit, ip, true)).Get("/link", h.Link)
		r.With(auth.RateLimit(lim, connectorFileLimit, ip, true)).Get("/download/{name}", h.Download)
	})
}

func (s *server) connectorList(w http.ResponseWriter, r *http.Request) {
	list, err := s.Connectors.List(r.Context(), s.org(r))
	if err != nil {
		s.connectorErr(w, err)
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"connectors": list, "download": s.ConnectorHandler != nil && s.ConnectorHandler.DistDir != ""})
}

func (s *server) connectorCreate(w http.ResponseWriter, r *http.Request) {
	var body struct {
		Name string `json:"name"`
	}
	if err := s.decode(w, r, &body); err != nil {
		s.connErr(w, err)
		return
	}
	out, err := s.Connectors.Create(r.Context(), s.org(r), s.actor(r), body.Name)
	if err != nil {
		s.connectorErr(w, err)
		return
	}
	w.Header().Set("Cache-Control", "no-store") // the token is shown once
	writeJSON(w, http.StatusCreated, out)
}

func (s *server) connectorRotate(w http.ResponseWriter, r *http.Request) {
	v, err := s.Connectors.Rotate(r.Context(), s.org(r), chi.URLParam(r, "id"), s.actor(r))
	if err != nil {
		s.connectorErr(w, err)
		return
	}
	writeJSON(w, http.StatusOK, v)
}

func (s *server) connectorToken(w http.ResponseWriter, r *http.Request) {
	out, err := s.Connectors.ReissueToken(r.Context(), s.org(r), chi.URLParam(r, "id"), s.actor(r))
	if err != nil {
		s.connectorErr(w, err)
		return
	}
	w.Header().Set("Cache-Control", "no-store")
	writeJSON(w, http.StatusOK, out)
}

func (s *server) connectorRevoke(w http.ResponseWriter, r *http.Request) {
	v, err := s.Connectors.Revoke(r.Context(), s.org(r), chi.URLParam(r, "id"), s.actor(r))
	if err != nil {
		s.connectorErr(w, err)
		return
	}
	writeJSON(w, http.StatusOK, v)
}
