package api

import (
	"context"
	"encoding/json"
	"errors"
	"net/http"
	"net/url"
	"strings"
	"time"

	"github.com/go-chi/chi/v5"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/entryask"
	"aiworkforce/backend/internal/governance"
	"aiworkforce/backend/internal/publicapi"
)

// The apps of the public API (internal/publicapi): the company's own applications, each with a key, scopes, a department
// limit, a rate and one of two ways to act:
//
//	service key + X-On-Behalf-Of: <e-mail of a member>   the call runs with THAT person's rights, audited as app + person
//	OAuth 2.0 authorization code + PKCE                  the person signs in and authorizes the app; the call runs as them
//
// Administration (a platform function):
//
//	GET    /api-apps            the apps, the scopes that exist and the calls of the last 30 days
//	POST   /api-apps            create an app (the key is shown once)
//	DELETE /api-apps/{id}       revoke (the key and every token of the people who authorized it stop at once)
//
// OAuth (the person is signed in to the platform):
//
//	GET    /oauth/consent       what the consent page shows (validates client_id, redirect_uri, scope and the PKCE challenge)
//	POST   /oauth/authorize     approve or deny: returns where to send the browser (with the code)
//	POST   /api/public/oauth/token   public, form encoded: authorization_code (+ code_verifier) and refresh_token
//
// Public routes added for people-scoped work (they run as the acting person, never as the organization):
//
//	POST   /api/public/v1/chat                       scope chat:write
//	GET    /api/public/v1/files, /files/{id}, /files/{id}/content   scope files:read
//	POST   /api/public/v1/files                      scope files:write
//	GET    /api/public/v1/requests/{id}/trace        scope traces:read

func (s *server) mountPublicApps(r chi.Router) {
	if s.PublicApps == nil {
		return
	}
	platform := s.requireFunction(auth.FuncPlatform)
	r.With(platform).Get("/api-apps", s.appList)
	r.With(platform).Post("/api-apps", s.appCreate)
	r.With(platform).Delete("/api-apps/{id}", s.appRevoke)
	signedIn := s.can(auth.PermAgentsRead)
	r.With(signedIn).Get("/oauth/consent", s.oauthConsent)
	r.With(signedIn).Post("/oauth/authorize", s.oauthAuthorize)
}

func (s *server) mountPublicOAuth(r chi.Router) {
	if s.PublicApps == nil {
		return
	}
	r.Post("/api/public/oauth/token", s.oauthToken)
}

func (s *server) appFail(w http.ResponseWriter, err error) {
	switch {
	case errors.Is(err, publicapi.ErrInvalid):
		codeErr(w, http.StatusBadRequest, "invalid", cleanErr(err))
	case errors.Is(err, publicapi.ErrLimit):
		codeErr(w, http.StatusConflict, "limit", "Ya hay demasiadas aplicaciones activas. Revoca alguna que no uses.")
	case errors.Is(err, publicapi.ErrNotFound):
		codeErr(w, http.StatusNotFound, "not_found", "No encontré esa aplicación.")
	default:
		s.fail(w, err)
	}
}

func cleanErr(err error) string {
	m := err.Error()
	return strings.TrimPrefix(m, "publicapi: invalid: ")
}

type appUsage struct {
	Calls30 int `json:"calls_30d"`
}

func (s *server) appList(w http.ResponseWriter, r *http.Request) {
	org := s.org(r)
	apps, err := s.PublicApps.Store.List(r.Context(), org)
	if err != nil {
		s.appFail(w, err)
		return
	}
	use, err := s.PublicApps.Store.Usage(r.Context(), org, time.Now().AddDate(0, 0, -30))
	if err != nil {
		s.appFail(w, err)
		return
	}
	calls := map[string]int{}
	for _, u := range use {
		calls[u.AppID] += u.Calls
	}
	type row struct {
		publicapi.App
		appUsage
	}
	items := make([]row, 0, len(apps))
	for _, a := range apps {
		items = append(items, row{a, appUsage{Calls30: calls[a.ID]}})
	}
	writeJSON(w, http.StatusOK, map[string]any{"items": items, "scopes": publicapi.AllScopes, "max_rpm": publicapi.MaxRPM, "default_rpm": publicapi.DefaultRPM})
}

func (s *server) appCreate(w http.ResponseWriter, r *http.Request) {
	var in publicapi.Input
	if err := s.decode(w, r, &in); err != nil {
		s.fail(w, err)
		return
	}
	a, key, err := s.PublicApps.Create(r.Context(), s.org(r), s.actor(r), in)
	if err != nil {
		s.appFail(w, err)
		return
	}
	if s.Rec != nil {
		s.Rec.Audit(r.Context(), domain.AuditLog{Actor: s.actor(r), Action: "api_app.created", Entity: "api_app", EntityID: a.ID,
			Details: map[string]any{"name": a.Name, "kind": a.Kind, "scopes": a.Scopes, "office_ids": a.OfficeIDs, "on_behalf": a.OnBehalf, "rpm": a.RPM}})
	}
	writeJSON(w, http.StatusCreated, map[string]any{"app": a, "key": key})
}

func (s *server) appRevoke(w http.ResponseWriter, r *http.Request) {
	id := chi.URLParam(r, "id")
	if err := s.PublicApps.Revoke(r.Context(), s.org(r), id); err != nil {
		s.appFail(w, err)
		return
	}
	if s.Rec != nil {
		s.Rec.Audit(r.Context(), domain.AuditLog{Actor: s.actor(r), Action: "api_app.revoked", Entity: "api_app", EntityID: id})
	}
	writeJSON(w, http.StatusOK, map[string]bool{"revoked": true})
}

// ---- OAuth ----

func authorizeInputFrom(q url.Values) publicapi.AuthorizeInput {
	return publicapi.AuthorizeInput{ClientID: q.Get("client_id"), RedirectURI: q.Get("redirect_uri"), Scope: q.Get("scope"), State: q.Get("state"),
		CodeChallenge: q.Get("code_challenge"), CodeChallengeMethod: q.Get("code_challenge_method")}
}

func (s *server) oauthRefusal(w http.ResponseWriter, err error) {
	msg := "La solicitud de la aplicación no es válida. Vuelve a empezar desde la aplicación."
	if errors.Is(err, publicapi.ErrInvalidScope) {
		msg = "La aplicación pide permisos que el administrador no le dio."
	}
	codeErr(w, http.StatusBadRequest, err.Error(), msg)
}

func (s *server) oauthConsent(w http.ResponseWriter, r *http.Request) {
	info, _, _, err := s.PublicApps.Preview(r.Context(), s.org(r), authorizeInputFrom(r.URL.Query()))
	if err != nil {
		s.oauthRefusal(w, err)
		return
	}
	writeJSON(w, http.StatusOK, info)
}

func (s *server) oauthAuthorize(w http.ResponseWriter, r *http.Request) {
	var body struct {
		publicapi.AuthorizeInput
		Approve bool `json:"approve"`
	}
	if err := s.decode(w, r, &body); err != nil {
		s.fail(w, err)
		return
	}
	org, user := s.org(r), application.ActorFrom(r.Context(), "")
	if s.AuthEnabled {
		if p, ok := auth.PrincipalFrom(r.Context()); ok {
			user = p.UserID
		}
	}
	if user == "" {
		codeErr(w, http.StatusUnauthorized, "unauthorized", "Inicia sesión para autorizar la aplicación.")
		return
	}
	if !body.Approve {
		if _, _, _, err := s.PublicApps.Preview(r.Context(), org, body.AuthorizeInput); err != nil {
			s.oauthRefusal(w, err)
			return
		}
		u, _ := url.Parse(body.RedirectURI)
		q := u.Query()
		q.Set("error", "access_denied")
		if body.State != "" {
			q.Set("state", body.State)
		}
		u.RawQuery = q.Encode()
		writeJSON(w, http.StatusOK, map[string]string{"redirect": u.String()})
		return
	}
	to, err := s.PublicApps.Authorize(r.Context(), org, user, body.AuthorizeInput)
	if err != nil {
		s.oauthRefusal(w, err)
		return
	}
	if s.Rec != nil {
		s.Rec.Audit(r.Context(), domain.AuditLog{Actor: user, Action: "api_app.authorized", Entity: "api_app", EntityID: body.ClientID, Details: map[string]any{"scope": body.Scope}})
	}
	writeJSON(w, http.StatusOK, map[string]string{"redirect": to})
}

func (s *server) oauthToken(w http.ResponseWriter, r *http.Request) {
	r.Body = http.MaxBytesReader(w, r.Body, 16<<10)
	if err := r.ParseForm(); err != nil {
		writeJSON(w, http.StatusBadRequest, map[string]string{"error": "invalid_request"})
		return
	}
	w.Header().Set("Cache-Control", "no-store")
	w.Header().Set("Pragma", "no-cache")
	ts, err := s.PublicApps.Exchange(r.Context(), publicapi.TokenInput{GrantType: r.PostForm.Get("grant_type"), Code: r.PostForm.Get("code"),
		CodeVerifier: r.PostForm.Get("code_verifier"), RedirectURI: r.PostForm.Get("redirect_uri"), ClientID: r.PostForm.Get("client_id"),
		RefreshToken: r.PostForm.Get("refresh_token")})
	if err != nil {
		code := http.StatusBadRequest
		name := err.Error()
		switch {
		case errors.Is(err, publicapi.ErrInvalidClient):
			code = http.StatusUnauthorized
		case errors.Is(err, publicapi.ErrInvalidRequest), errors.Is(err, publicapi.ErrInvalidGrant), errors.Is(err, publicapi.ErrInvalidScope), errors.Is(err, publicapi.ErrUnsupported):
		default:
			s.Log.Warn("oauth token", "err", err)
			code, name = http.StatusInternalServerError, "server_error"
		}
		writeJSON(w, code, map[string]string{"error": name})
		return
	}
	writeJSON(w, http.StatusOK, ts)
}

// ---- authentication inside the governance public router ----

func (s *server) publicAuthExtra(ctx context.Context, bearerTok string) (string, governance.APIToken, bool, error) {
	if s.PublicApps == nil || !(strings.HasPrefix(bearerTok, publicapi.PrefixLive) || strings.HasPrefix(bearerTok, publicapi.PrefixSandbox) || strings.HasPrefix(bearerTok, publicapi.PrefixUser)) {
		return "", governance.APIToken{}, false, nil
	}
	p, err := s.PublicApps.Authenticate(ctx, bearerTok)
	if err != nil {
		if errors.Is(err, publicapi.ErrUnauthorized) {
			return "", governance.APIToken{}, true, governance.ErrUnauthorized
		}
		return "", governance.APIToken{}, true, err
	}
	return p.Org, governance.APIToken{ID: p.TokenID, Name: p.App.Name, Scopes: p.Scopes, RPM: p.App.RPM, Ext: p}, true, nil
}

// personRoute lists the routes an app with a department limit may use: they run as a person, whose rights and whose
// departments decide the rest. The organization-wide routes are refused for such an app.
func personRoute(method, path string) bool {
	p := strings.TrimPrefix(path, "/api/public/v1")
	switch {
	case method == http.MethodPost && p == "/chat":
		return true
	case strings.HasPrefix(p, "/files"):
		return true
	case method == http.MethodGet && strings.HasPrefix(p, "/requests/") && strings.HasSuffix(p, "/trace"):
		return true
	}
	return false
}

func (s *server) publicIntercept(w http.ResponseWriter, r *http.Request, org string, t governance.APIToken) bool {
	p, ok := t.Ext.(publicapi.Principal)
	if !ok || s.PublicApps == nil {
		return false
	}
	_ = s.PublicApps.Store.Count(context.WithoutCancel(r.Context()), org, p.App.ID, time.Now(), false)
	if p.App.Kind == publicapi.KindSandbox {
		publicapi.Sandbox(w, r, p.Scopes)
		return true
	}
	if len(p.App.OfficeIDs) > 0 && !personRoute(r.Method, r.URL.Path) {
		codeErr(w, http.StatusForbidden, "department_limited", "Esta aplicación está limitada a departamentos: solo puede usar el chat, los archivos y las trazas actuando por una persona.")
		return true
	}
	return false
}

// ---- routes that run as a person ----

// actingRequest returns the request re-bound to the person the app acts for. ok=false: the answer was written.
func (s *server) actingRequest(w http.ResponseWriter, r *http.Request) (*http.Request, publicapi.Principal, bool) {
	t, _ := governance.TokenFrom(r.Context())
	p, isApp := t.Ext.(publicapi.Principal)
	if !isApp || s.PublicDirectory == nil {
		codeErr(w, http.StatusBadRequest, "acting_user_required", "Esta ruta actúa por una persona: usa una aplicación de la API (clave de servicio con X-On-Behalf-Of o OAuth).")
		return nil, p, false
	}
	m, err := s.PublicApps.ActingUser(r.Context(), p, r.Header.Get("X-On-Behalf-Of"), s.PublicDirectory)
	if err != nil {
		if s.Rec != nil {
			s.Rec.Audit(r.Context(), domain.AuditLog{Actor: "app:" + p.App.ID, Action: "api.on_behalf_refused", Entity: "api_app", EntityID: p.App.ID})
		}
		codeErr(w, http.StatusForbidden, "on_behalf_refused", "Esta aplicación no puede actuar por esa persona.")
		return nil, p, false
	}
	if m.UserID == "" {
		codeErr(w, http.StatusBadRequest, "acting_user_required", "Indica a qué persona representa la llamada con la cabecera X-On-Behalf-Of (el correo de un miembro), o usa OAuth.")
		return nil, p, false
	}
	pr, err := s.personRequest(r.Context(), p.Org, m.UserID)
	if err != nil {
		codeErr(w, http.StatusForbidden, "on_behalf_refused", "Esa persona ya no puede usar la plataforma.")
		return nil, p, false
	}
	if s.Rec != nil {
		s.Rec.Audit(pr.Context(), domain.AuditLog{Actor: m.UserID, Action: "api.acting_as", Entity: "api_app", EntityID: p.App.ID,
			Details: map[string]any{"app": p.App.Name, "mode": map[bool]string{true: "oauth", false: "on_behalf"}[p.UserID != ""], "method": r.Method, "route": strings.TrimPrefix(r.URL.Path, "/api/public/v1")}})
	}
	// keep the route context (URL params) and the request, change who runs it
	return r.WithContext(pr.Context()), p, true
}

// asUser wraps a web handler so it runs as the acting person, with the permission the web route requires.
func (s *server) asUser(perm auth.Permission, h http.HandlerFunc) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		rr, _, ok := s.actingRequest(w, r)
		if !ok {
			return
		}
		if s.AuthEnabled {
			if p, has := auth.PrincipalFrom(rr.Context()); !has || !p.Can(perm) {
				codeErr(w, http.StatusForbidden, "forbidden", "La persona a la que representa la llamada no tiene permiso para esto.")
				return
			}
		}
		h(w, rr)
	}
}

// publicAsUser adds the person-scoped routes to the public API (governance.Handler.PublicExtra).
func (s *server) publicAsUser(r chi.Router, need func(scope string) func(http.Handler) http.Handler) {
	if s.PublicApps == nil {
		return
	}
	r.With(need(publicapi.ScopeChatWrite)).Post("/chat", s.publicChat)
	if s.Drive != nil {
		r.With(need(publicapi.ScopeFilesRead)).Get("/files", s.asUser(auth.PermFilesRead, s.driveList))
		r.With(need(publicapi.ScopeFilesRead)).Get("/files/{id}", s.asUser(auth.PermFilesRead, s.driveFile))
		r.With(need(publicapi.ScopeFilesRead)).Get("/files/{id}/content", s.asUser(auth.PermFilesRead, s.driveContent))
		r.With(need(publicapi.ScopeFilesWrite)).Post("/files", s.asUser(auth.PermFilesWrite, s.driveUploadMany))
	}
	if s.Sessions != nil {
		r.With(need(publicapi.ScopeTracesRead)).Get("/requests/{id}/trace", s.asUser(auth.PermActivityRead, s.getSessionTrace))
	}
}

// publicChat: POST /chat {text, office_id?, wait_seconds?}. The same router as the employee chat, as the acting person.
func (s *server) publicChat(w http.ResponseWriter, r *http.Request) {
	rr, p, ok := s.actingRequest(w, r)
	if !ok {
		return
	}
	var body struct {
		Text        string `json:"text"`
		OfficeID    string `json:"office_id"`
		WaitSeconds int    `json:"wait_seconds"`
	}
	if err := s.decode(w, rr, &body); err != nil {
		s.fail(w, err)
		return
	}
	offices := p.App.OfficeIDs
	anyOffice := len(offices) == 0
	if body.OfficeID != "" {
		if !p.App.OfficeAllowed(body.OfficeID) {
			codeErr(w, http.StatusForbidden, "department_limited", "Esta aplicación no está habilitada para ese departamento.")
			return
		}
		offices, anyOffice = []string{body.OfficeID}, false
	}
	wait := time.Duration(min(max(body.WaitSeconds, 0), 60)) * time.Second
	userID := application.ActorFrom(rr.Context(), "")
	ans, err := entryAsker{s}.Ask(rr.Context(), entryask.Question{Org: p.Org, Channel: "api", UserID: userID, Text: body.Text, OfficeIDs: offices, AnyOffice: anyOffice,
		Key: r.Header.Get("Idempotency-Key"), Wait: wait})
	if err != nil {
		s.fail(w, err)
		return
	}
	out := map[string]any{"status": "accepted", "agent": ans.AgentName, "request_id": ans.RequestID, "sources": ans.Sources, "notes": ans.Notes}
	switch {
	case ans.Code != "":
		out["status"], out["code"] = "refused", ans.Code
	case ans.Answered:
		out["status"], out["answer"] = "answered", ans.Text
	}
	if out["sources"] == nil {
		out["sources"] = []string{}
	}
	writeJSON(w, http.StatusOK, out)
}

var _ = json.Marshal
