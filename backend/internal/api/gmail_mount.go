package api

import (
	"net/http"

	"github.com/go-chi/chi/v5"

	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/gmailaddon"
	"aiworkforce/backend/internal/integrations"
)

// The Gmail add-on (internal/gmailaddon, docs/runbooks/slack-y-gmail.md).
//
//	POST   /channels/gmail/{org}/addon/{context|summarize|draft-reply|extract-request|attach}
//	                                    public: authenticated by the Google identity token of the person
//	GET    /channels/gmail/settings     platform function: the add-on of the organization
//	PUT    /channels/gmail/settings     workspace domain, OAuth client id, departments, inbound addresses (audited)
//	DELETE /channels/gmail/settings     disconnect
//
// The add-on never sends e-mail: there is no such route.
func (s *server) mountGmailPublic(r chi.Router) {
	if s.Gmail == nil || !s.vendorEnabled("google_gmail") {
		return
	}
	orgOf := func(r *http.Request) string { return chi.URLParam(r, "org") }
	r.Handle("/channels/gmail/{org}/addon/*", s.Gmail.Handler(orgOf))
}

func (s *server) mountGmail(r chi.Router) {
	if s.Gmail == nil {
		return
	}
	platform := s.requireFunction(auth.FuncPlatform)
	if !s.vendorEnabled("google_gmail") {
		off := func(w http.ResponseWriter, _ *http.Request) {
			codeErr(w, http.StatusForbidden, integrations.CodeDisabled, "El complemento de Gmail está desactivado en este despliegue.")
		}
		r.With(platform).Get("/channels/gmail/settings", func(w http.ResponseWriter, _ *http.Request) {
			writeJSON(w, http.StatusOK, map[string]any{"available": false, "enabled": false, "configured": false, "code": integrations.CodeDisabled})
		})
		r.With(platform).Put("/channels/gmail/settings", off)
		r.With(platform).Delete("/channels/gmail/settings", off)
		return
	}
	a := gmailaddon.API{Svc: s.Gmail, Org: s.org, Actor: s.actor, Fail: s.fail, Write: writeJSON}
	r.With(platform).Get("/channels/gmail/settings", a.Get)
	r.With(platform).Put("/channels/gmail/settings", a.Put)
	r.With(platform).Delete("/channels/gmail/settings", a.Delete)
}
