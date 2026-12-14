package api

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"io"
	"net/http"
	"net/url"
	"slices"
	"strings"
	"time"

	"github.com/go-chi/chi/v5"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/dlp"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/entryask"
	"aiworkforce/backend/internal/mcpserver"
	"aiworkforce/backend/internal/offices"
	"aiworkforce/backend/internal/publicapi"
)

// The first-party MCP server (internal/mcpserver, docs/architecture/mcp-server.md).
//
//	POST /mcp  (alias /api/public/mcp)   MCP Streamable HTTP: JSON-RPC 2.0, one message or a batch per POST
//	GET  /.well-known/oauth-protected-resource[/mcp], /.well-known/oauth-authorization-server   discovery for OAuth clients
//
// Authentication is the one of the public API: an OAuth access token (authorization code + PKCE) of a person, or the key
// of a service app with X-On-Behalf-Of. The call ALWAYS runs as that person. The tools run through the real router of the
// web app (mcpBackend.Do), with the person's principal bound to the request: every middleware and handler decides as it
// does for the web app.
//
// Administration (platform function):
//
//	GET  /mcp-settings                                   endpoint, tools with their switches, apps that hold MCP scopes
//	PUT  /mcp-settings/tools/{tool}                      {enabled}: the company's switch for a tool
//	PUT  /mcp-settings/offices/{id}/tools/{tool}         {enabled:false} turns it off for a department; true goes back to inherit

// mcpTrustKey marks a request that this process itself built to run a tool as a person. Only code in this package can
// set it: a client cannot put values in a request context.
type mcpTrustKey struct{}

func mcpTrusted(ctx context.Context) (auth.Principal, bool) {
	p, ok := ctx.Value(mcpTrustKey{}).(auth.Principal)
	return p, ok
}

func (s *server) mcpPaths() []string { return []string{"/mcp", "/api/public/mcp"} }

func (s *server) mountMCPPublic(r chi.Router) {
	if s.PublicApps == nil {
		return
	}
	for _, p := range s.mcpPaths() {
		r.Post(p, s.mcpPost)
		r.Get(p, s.mcpNotAllowed)
		r.Delete(p, s.mcpNotAllowed)
	}
	for _, p := range []string{"/.well-known/oauth-protected-resource", "/.well-known/oauth-protected-resource/mcp", "/.well-known/oauth-protected-resource/api/public/mcp"} {
		r.Get(p, s.mcpProtectedResource)
	}
	for _, p := range []string{"/.well-known/oauth-authorization-server", "/.well-known/oauth-authorization-server/mcp"} {
		r.Get(p, s.mcpAuthServer)
	}
}

func (s *server) mountMCPAdmin(r chi.Router) {
	if s.PublicApps == nil || s.mcp == nil {
		return
	}
	platform := s.requireFunction(auth.FuncPlatform)
	r.With(platform).Get("/mcp-settings", s.mcpSettings)
	r.With(platform).Put("/mcp-settings/tools/{tool}", s.mcpPutCompany)
	r.With(s.can(auth.PermAgentsRead)).Put("/mcp-settings/offices/{id}/tools/{tool}", s.mcpPutOffice)
}

func (s *server) mcpBase(r *http.Request) string {
	if b := strings.TrimSuffix(strings.TrimRight(strings.TrimSpace(s.InboxBaseURL), "/"), "/api/v1"); b != "" && strings.HasPrefix(b, "http") {
		return b // the public base the deployment is configured with
	}
	scheme := "http"
	if r.TLS != nil || strings.EqualFold(r.Header.Get("X-Forwarded-Proto"), "https") {
		scheme = "https"
	}
	return scheme + "://" + r.Host
}

func (s *server) mcpNotAllowed(w http.ResponseWriter, r *http.Request) {
	w.Header().Set("Allow", "POST")
	codeErr(w, http.StatusMethodNotAllowed, "method_not_allowed", "Este servidor MCP responde a peticiones POST.")
}

func (s *server) mcpUnauthorized(w http.ResponseWriter, r *http.Request, msg string) {
	w.Header().Set("WWW-Authenticate", `Bearer realm="aiworkforce", resource_metadata="`+s.mcpBase(r)+`/.well-known/oauth-protected-resource/mcp"`)
	codeErr(w, http.StatusUnauthorized, "unauthorized", msg)
}

func (s *server) mcpProtectedResource(w http.ResponseWriter, r *http.Request) {
	b := s.mcpBase(r)
	writeJSON(w, http.StatusOK, map[string]any{"resource": b + "/mcp", "authorization_servers": []string{b},
		"scopes_supported": []string{publicapi.ScopeMCPRead, publicapi.ScopeMCPDraft, publicapi.ScopeMCPWrite}, "bearer_methods_supported": []string{"header"},
		"resource_name": "mymlflow Office"})
}

func (s *server) mcpAuthServer(w http.ResponseWriter, r *http.Request) {
	b := s.mcpBase(r)
	writeJSON(w, http.StatusOK, map[string]any{"issuer": b, "authorization_endpoint": b + "/oauth/consent", "token_endpoint": b + "/api/public/oauth/token",
		"response_types_supported": []string{"code"}, "grant_types_supported": []string{"authorization_code", "refresh_token"},
		"code_challenge_methods_supported": []string{"S256"}, "token_endpoint_auth_methods_supported": []string{"none"},
		"scopes_supported": []string{publicapi.ScopeMCPRead, publicapi.ScopeMCPDraft, publicapi.ScopeMCPWrite}})
}

func bearerOf(r *http.Request) string {
	h := r.Header.Get("Authorization")
	if len(h) > 7 && strings.EqualFold(h[:7], "bearer ") {
		return strings.TrimSpace(h[7:])
	}
	return ""
}

func (s *server) mcpPost(w http.ResponseWriter, r *http.Request) {
	tok := bearerOf(r)
	if tok == "" {
		s.mcpUnauthorized(w, r, "Conecta la aplicación con tu cuenta para usar este servidor.")
		return
	}
	p, err := s.PublicApps.Authenticate(r.Context(), tok)
	if err != nil {
		if errors.Is(err, publicapi.ErrUnauthorized) {
			s.mcpUnauthorized(w, r, "La conexión venció o fue revocada. Vuelve a conectar la aplicación.")
			return
		}
		s.fail(w, err)
		return
	}
	if p.App.Kind != publicapi.KindLive {
		codeErr(w, http.StatusForbidden, "sandbox", "Las claves de prueba no pueden usar el servidor MCP.")
		return
	}
	if !slices.ContainsFunc(p.Scopes, func(x string) bool { return strings.HasPrefix(x, "mcp:") }) {
		codeErr(w, http.StatusForbidden, "scope", "Esta aplicación no tiene permisos de MCP. Pide a quien administra la plataforma que se los dé.")
		return
	}
	_ = s.PublicApps.Store.Count(context.WithoutCancel(r.Context()), p.Org, p.App.ID, time.Now(), false)
	if s.PublicDirectory == nil {
		codeErr(w, http.StatusServiceUnavailable, "unavailable", "El directorio de personas no está disponible.")
		return
	}
	mem, err := s.PublicApps.ActingUser(r.Context(), p, r.Header.Get("X-On-Behalf-Of"), s.PublicDirectory)
	if err != nil {
		if s.Rec != nil {
			s.Rec.Audit(application.WithOrg(r.Context(), p.Org), domain.AuditLog{Actor: "app:" + p.App.ID, Action: "mcp.on_behalf_refused", Entity: "api_app", EntityID: p.App.ID, Details: map[string]any{"via": "mcp"}})
		}
		codeErr(w, http.StatusForbidden, "on_behalf_refused", "Esta aplicación no puede actuar por esa persona.")
		return
	}
	if mem.UserID == "" {
		codeErr(w, http.StatusBadRequest, "acting_user_required", "Indica a qué persona representa la conexión: usa OAuth, o X-On-Behalf-Of con el correo de un miembro.")
		return
	}
	a, err := s.mcpActor(r.Context(), p, mem.UserID)
	if err != nil {
		codeErr(w, http.StatusForbidden, "on_behalf_refused", "Esa persona ya no puede usar la plataforma.")
		return
	}
	body, err := io.ReadAll(http.MaxBytesReader(w, r.Body, 1<<20))
	if err != nil {
		codeErr(w, http.StatusRequestEntityTooLarge, "too_large", "La petición es demasiado grande.")
		return
	}
	status, out := s.mcp.Handle(r.Context(), a, body)
	if len(out) == 0 {
		w.WriteHeader(status)
		return
	}
	w.Header().Set("Cache-Control", "no-store")
	accept := r.Header.Get("Accept")
	if strings.Contains(accept, "text/event-stream") && !strings.Contains(accept, "application/json") {
		w.Header().Set("Content-Type", "text/event-stream")
		w.WriteHeader(status)
		_, _ = w.Write([]byte("event: message\ndata: "))
		_, _ = w.Write(out)
		_, _ = w.Write([]byte("\n\n"))
		return
	}
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(status)
	_, _ = w.Write(out)
}

// mcpActor builds who the call runs as: the person, with the role and functions they hold NOW.
func (s *server) mcpActor(ctx context.Context, p publicapi.Principal, userID string) (mcpserver.Actor, error) {
	a, err := s.mcpPerson(ctx, p.Org, userID)
	if err != nil {
		return mcpserver.Actor{}, err
	}
	a.AppID, a.AppName, a.TokenID, a.Scopes, a.AppOffices, a.RPM = p.App.ID, p.App.Name, p.TokenID, p.Scopes, p.App.OfficeIDs, p.App.RPM
	return a, nil
}

// mcpPerson is the person as the MCP server needs them (role, functions, departments today), without any app: a call
// from an app adds the app's scopes (mcpActor); a decision on screen keeps what the app had when it called.
func (s *server) mcpPerson(ctx context.Context, org, userID string) (mcpserver.Actor, error) {
	pr, err := s.personRequest(ctx, org, userID)
	if err != nil {
		return mcpserver.Actor{}, err
	}
	a := mcpserver.Actor{Org: org, UserID: userID}
	if s.AuthEnabled {
		prin, _ := auth.PrincipalFrom(pr.Context())
		a.Can = func(perm string) bool { return prin.Can(auth.Permission(perm)) }
		a.HasFunction = func(fn string) bool { return prin.HasFunction(auth.Function(fn)) }
	} else {
		a.Can = func(string) bool { return true }
		a.HasFunction = func(string) bool { return true }
	}
	if s.Offices != nil {
		if m, err := s.Offices.Model(ctx, org); err == nil {
			a.Offices = m.OfficesOf(userID)
			for _, o := range a.Offices {
				if o != offices.GeneralID && m.IsLead(userID, o) {
					a.Lead = true
				}
			}
		}
	}
	return a, nil
}

// ---- the backend of the MCP server ----

type mcpBackend struct{ s *server }

type memResponse struct {
	h      http.Header
	status int
	buf    bytes.Buffer
}

const mcpMaxResponse = 4 << 20

func (m *memResponse) Header() http.Header { return m.h }
func (m *memResponse) WriteHeader(c int) {
	if m.status == 0 {
		m.status = c
	}
}
func (m *memResponse) Write(b []byte) (int, error) {
	if m.status == 0 {
		m.status = http.StatusOK
	}
	if m.buf.Len() < mcpMaxResponse {
		m.buf.Write(b)
	}
	return len(b), nil
}

func (b mcpBackend) Do(ctx context.Context, a mcpserver.Actor, method, path string, q url.Values, body []byte, ctype string) (mcpserver.Reply, error) {
	s := b.s
	pr, err := s.personRequest(ctx, a.Org, a.UserID)
	if err != nil {
		return mcpserver.Reply{Status: http.StatusForbidden, Body: []byte(`{"error":"Esa persona ya no puede usar la plataforma."}`)}, nil
	}
	rctx := pr.Context()
	prin, _ := auth.PrincipalFrom(rctx)
	rctx = context.WithValue(rctx, mcpTrustKey{}, prin)
	// the outer request ("POST /mcp") carries chi's routing state: a fresh one makes the router route THIS call
	rctx = context.WithValue(rctx, chi.RouteCtxKey, (*chi.Context)(nil))
	u := "/api/v1" + path
	if len(q) > 0 {
		u += "?" + q.Encode()
	}
	req, err := http.NewRequestWithContext(rctx, method, u, bytes.NewReader(body))
	if err != nil {
		return mcpserver.Reply{}, err
	}
	if ctype != "" {
		req.Header.Set("Content-Type", ctype)
	}
	req.Header.Set("User-Agent", "aiworkforce-mcp")
	req.RemoteAddr = "127.0.0.1:0"
	req.ContentLength = int64(len(body))
	rec := &memResponse{h: http.Header{}}
	s.mcpRouter.ServeHTTP(rec, req)
	if rec.status == 0 {
		rec.status = http.StatusOK
	}
	return mcpserver.Reply{Status: rec.status, Body: rec.buf.Bytes()}, nil
}

func (b mcpBackend) Audit(ctx context.Context, a mcpserver.Actor, action, entity, entityID string, details map[string]any) {
	if b.s.Rec == nil {
		return
	}
	ctx = application.WithActor(application.WithOrg(ctx, a.Org), a.UserID)
	b.s.Rec.Audit(ctx, domain.AuditLog{Actor: a.UserID, Action: action, Entity: entity, EntityID: entityID, Details: details})
}

func (b mcpBackend) Chain(ctx context.Context, a mcpserver.Actor, office string) []string {
	out := []string{office}
	if b.s.Offices != nil {
		if m, err := b.s.Offices.Model(ctx, a.Org); err == nil {
			out = append(out, m.Ancestors(office)...)
		}
	}
	return out
}

// Output applies the data-protection rules of the person's departments (and of the company) to what leaves.
func (b mcpBackend) Output(ctx context.Context, a mcpserver.Actor, v any) (any, string, error) {
	s := b.s
	if s.DLP == nil {
		return v, "", nil
	}
	offs := append([]string{offices.GeneralID}, a.Offices...)
	seen := map[string]bool{}
	rules := []dlp.Rule{}
	for _, o := range offs {
		if seen[o] {
			continue
		}
		seen[o] = true
		view, err := s.DLP.ForOffice(ctx, a.Org, o)
		if err != nil {
			return nil, "", err
		}
		for _, r := range append(append([]dlp.Rule{}, view.Own...), view.Inherited...) {
			if !slices.ContainsFunc(rules, func(x dlp.Rule) bool { return x.ID == r.ID }) {
				rules = append(rules, r)
			}
		}
	}
	pol := dlp.Compile(rules, dlp.DirOut)
	if pol.Empty() {
		return v, "", nil
	}
	out, res := dlp.Apply(pol, v)
	switch {
	case res.Blocked || res.Exhausted:
		return nil, "blocked", nil
	case res.Masked:
		return out, "masked", nil
	}
	return v, "", nil
}

func (b mcpBackend) Native(ctx context.Context, a mcpserver.Actor, name string, args map[string]any) (any, int, error) {
	s := b.s
	if name != "ask_workforce" {
		return nil, http.StatusNotFound, nil
	}
	text, _ := args["text"].(string)
	office, _ := args["office_id"].(string)
	wait := 0
	if f, ok := args["wait_seconds"].(float64); ok {
		wait = min(max(int(f), 0), 60)
	}
	offs, anyOffice := a.AppOffices, len(a.AppOffices) == 0
	if office != "" {
		offs, anyOffice = []string{office}, false
	}
	ans, err := entryAsker{s}.Ask(ctx, entryask.Question{Org: a.Org, Channel: "mcp", UserID: a.UserID, Text: text, OfficeIDs: offs, AnyOffice: anyOffice,
		Wait: time.Duration(wait) * time.Second})
	if err != nil {
		if errors.Is(err, domain.ErrInvalid) {
			return map[string]any{"error": "Escribe lo que necesitas."}, http.StatusBadRequest, nil
		}
		return nil, 0, err
	}
	out := map[string]any{"status": "accepted", "agent": ans.AgentName, "request_id": ans.RequestID, "sources": ans.Sources, "notes": ans.Notes}
	switch {
	case ans.Code != "":
		out["status"], out["message"] = "refused", mcpRefusal(ans.Code)
	case ans.Answered:
		out["status"], out["answer"] = "answered", ans.Text
	default:
		out["message"] = "El agente sigue trabajando. Consulta el estado con get_request y el id de la solicitud."
	}
	if out["sources"] == nil {
		out["sources"] = []string{}
	}
	return out, http.StatusOK, nil
}

func mcpRefusal(code string) string {
	switch code {
	case entryask.CodeNoAgent:
		return "Ninguno de los agentes que la persona puede usar cubre esta petición."
	case entryask.CodeNoRight:
		return "La persona no tiene derecho a usar ese agente."
	case entryask.CodeLimit:
		return "Se alcanzó el cupo o el presupuesto de la persona o su departamento."
	case entryask.CodeDLP:
		return "La petición contiene datos que la empresa no deja salir."
	case entryask.CodePaused:
		return "Los agentes están en pausa por una parada de la empresa o del departamento."
	}
	return "No se pudo atender la petición ahora. Inténtalo de nuevo."
}

// ---- administration ----

type mcpToolRow struct {
	mcpserver.ToolSpec
	DefaultOn  bool     `json:"default_on"`
	CompanyOn  bool     `json:"company_on"`
	OfficesOff []string `json:"offices_off"`
}

func (s *server) mcpSettings(w http.ResponseWriter, r *http.Request) {
	org := s.org(r)
	rules, err := s.mcp.Rules.List(r.Context(), org)
	if err != nil {
		s.fail(w, err)
		return
	}
	rs := mcpserver.NewRuleset(rules)
	rows := []mcpToolRow{}
	for _, t := range mcpserver.All() {
		rows = append(rows, mcpToolRow{ToolSpec: t, DefaultOn: t.Risk != mcpserver.RiskDestructive, CompanyOn: rs.CompanyOn(t.Name), OfficesOff: rs.OfficesOff(t.Name)})
	}
	apps, err := s.PublicApps.Store.List(r.Context(), org)
	if err != nil {
		s.fail(w, err)
		return
	}
	mine := []publicapi.App{}
	for _, a := range apps {
		if a.Active() && slices.ContainsFunc(a.Scopes, func(x string) bool { return strings.HasPrefix(x, "mcp:") }) {
			mine = append(mine, a)
		}
	}
	base := s.mcpBase(r)
	writeJSON(w, http.StatusOK, map[string]any{"endpoint": base + "/mcp", "base_url": base, "authorize_url": base + "/oauth/consent", "token_url": base + "/api/public/oauth/token",
		"metadata_url": base + "/.well-known/oauth-protected-resource/mcp", "scopes": []string{publicapi.ScopeMCPRead, publicapi.ScopeMCPDraft, publicapi.ScopeMCPWrite},
		"tools": rows, "apps": mine})
}

func (s *server) mcpValidTool(w http.ResponseWriter, tool string) bool {
	if _, ok := mcpserver.Lookup(tool); !ok {
		codeErr(w, http.StatusNotFound, "not_found", "Esa herramienta no existe.")
		return false
	}
	return true
}

func (s *server) mcpPutCompany(w http.ResponseWriter, r *http.Request) {
	tool := chi.URLParam(r, "tool")
	if !s.mcpValidTool(w, tool) {
		return
	}
	var body struct {
		Enabled bool `json:"enabled"`
	}
	if err := s.decode(w, r, &body); err != nil {
		s.fail(w, err)
		return
	}
	rule := mcpserver.Rule{Scope: mcpserver.ScopeCompany, Tool: tool, Enabled: body.Enabled, UpdatedBy: s.actor(r), UpdatedAt: time.Now().UTC()}
	if err := s.mcp.Rules.Put(r.Context(), s.org(r), rule); err != nil {
		s.fail(w, err)
		return
	}
	if s.Rec != nil {
		s.Rec.Audit(r.Context(), domain.AuditLog{Actor: s.actor(r), Action: "mcp.tool_switch", Entity: "mcp_tool", EntityID: tool, Details: map[string]any{"scope": "company", "enabled": body.Enabled}})
	}
	writeJSON(w, http.StatusOK, map[string]any{"tool": tool, "enabled": body.Enabled})
}

// mcpPutOffice: a department turns a tool off for its people (the strictest wins), or goes back to inherit. Direction
// and who manages the department may do it.
func (s *server) mcpPutOffice(w http.ResponseWriter, r *http.Request) {
	tool, office := chi.URLParam(r, "tool"), chi.URLParam(r, "id")
	if !s.mcpValidTool(w, tool) {
		return
	}
	if s.Offices == nil {
		codeErr(w, http.StatusNotFound, "not_found", "No encontré ese departamento.")
		return
	}
	m, err := s.Offices.Model(r.Context(), s.org(r))
	if err != nil {
		s.fail(w, err)
		return
	}
	if _, ok := m.Office(office); !ok || !m.CanAdminister(s.viewer(r), office) {
		codeErr(w, http.StatusForbidden, "forbidden", "Solo quien administra el departamento, o la dirección, puede cambiar esto.")
		return
	}
	var body struct {
		Enabled bool `json:"enabled"`
	}
	if err := s.decode(w, r, &body); err != nil {
		s.fail(w, err)
		return
	}
	if body.Enabled { // a department cannot turn on what the company did not: it only goes back to inherit
		err = s.mcp.Rules.Delete(r.Context(), s.org(r), mcpserver.ScopeOffice, office, tool)
	} else {
		err = s.mcp.Rules.Put(r.Context(), s.org(r), mcpserver.Rule{Scope: mcpserver.ScopeOffice, ScopeID: office, Tool: tool, Enabled: false, UpdatedBy: s.actor(r), UpdatedAt: time.Now().UTC()})
	}
	if err != nil {
		s.fail(w, err)
		return
	}
	if s.Rec != nil {
		s.Rec.Audit(r.Context(), domain.AuditLog{Actor: s.actor(r), Action: "mcp.tool_switch", Entity: "mcp_tool", EntityID: tool, Details: map[string]any{"scope": "office", "office_id": office, "enabled": body.Enabled}})
	}
	writeJSON(w, http.StatusOK, map[string]any{"tool": tool, "office_id": office, "off": !body.Enabled})
}

var _ = json.Marshal
