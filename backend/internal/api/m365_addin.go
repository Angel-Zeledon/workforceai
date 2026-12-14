package api

import (
	"context"
	"encoding/base64"
	"encoding/json"
	"errors"
	"net/http"
	"strings"
	"time"

	"github.com/go-chi/chi/v5"

	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/m365"
)

// The add-ins of Word, Excel, PowerPoint and Outlook (frontend /office-addin/*) talk to the API with the person's Microsoft sign-in:
//
//	Office SSO   the Entra access token the task pane gets from Office (verified against Microsoft's keys: signed, v2, issuer = its own
//	             tenant, audience = the add-in, scope access_as_user). The tenant gives the organization; the verified e-mail gives the
//	             person. Nothing else the caller sends can change either.
//	fallback     the app's own session (the task pane opens our sign-in in an Office dialog and gets our access token).
//
// Every route runs as the person with the same permissions, budgets, DLP and audit as the app. The org given in the query (the manifest
// carries it as a hint) is only checked against the real one: a different one is refused, so a token of one company is of no use on
// another's address.

type addinCtxKey struct{}

// addinWho is who the add-in call is and how it was proven.
type addinWho struct {
	Org    string
	Member m365.Member
	Record m365.Record
	Method string // "sso" | "session"
}

func addinOf(ctx context.Context) addinWho { w, _ := ctx.Value(addinCtxKey{}).(addinWho); return w }

func (s *server) mountAddin(r chi.Router, lim auth.Limiter) {
	r.Route("/m365/addin", func(r chi.Router) {
		r.Use(auth.RateLimit(lim, m365Limit, auth.IPKey("m365-addin", s.TrustedProxies), true))
		r.Use(s.addinAuth)
		r.Get("/me", s.addinMe)
		r.Post("/ask", s.addinAsk)
		r.Get("/turns/{turn}", s.addinTurn)
		if s.Drive != nil { // the same handlers (and checks) as the app's drive, as this person
			read := s.can(auth.PermFilesRead)
			r.With(read).Get("/drive/search", s.driveSearch)
			r.With(read).Get("/drive/files/{id}/text", s.driveText)
			r.With(read).Get("/drive/files/{id}/content", s.driveContent)
		}
	})
}

func addinDenied(w http.ResponseWriter, status int, code, msg string) { codeErr(w, status, code, msg) }

const (
	msgAddinSignIn = "No pudimos comprobar tu inicio de sesión de Microsoft. Cierra el panel y vuelve a abrirlo; si sigue igual, entra desde la app."
	msgAddinOff    = "Microsoft 365 no está conectado para tu empresa. Pide a quien administra la plataforma que lo conecte en Ajustes."
	msgAddinOrg    = "Este complemento es de otra empresa y no puede usarse con tu cuenta. Instala el de tu empresa."
	msgAddinNoUser = "No encontramos tu cuenta de la plataforma con el correo de Microsoft. Entra una vez en la app con ese correo, o pide que te inviten."
)

// addinAuth proves who calls and puts them in the context as the app's own middleware would.
func (s *server) addinAuth(next http.Handler) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		hint := strings.TrimSpace(r.URL.Query().Get("org"))
		authz := r.Header.Get("Authorization")
		if looksEntra(authz) {
			c, err := s.M365.Verifier.AddinToken(r.Context(), authz)
			if err != nil {
				addinDenied(w, http.StatusUnauthorized, "m365_unauthorized", msgAddinSignIn)
				return
			}
			id, err := s.M365.Identify(r.Context(), c.TenantID, c.OID, c.Email, nil)
			switch {
			case errors.Is(err, m365.ErrNotBound):
				addinDenied(w, http.StatusForbidden, "m365_not_connected", msgAddinOff)
			case errors.Is(err, m365.ErrNoAccount), errors.Is(err, m365.ErrNotMember):
				addinDenied(w, http.StatusForbidden, "m365_no_account", msgAddinNoUser)
			case err != nil:
				s.fail(w, err)
			default:
				s.addinGo(w, r, next, addinWho{Org: id.Record.OrgID, Member: id.Member, Record: id.Record, Method: "sso"}, hint)
			}
			return
		}
		if !s.AuthEnabled || s.Auth == nil {
			addinDenied(w, http.StatusUnauthorized, "m365_unauthorized", msgAddinSignIn)
			return
		}
		s.Auth.Authenticator()(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
			p, ok := auth.PrincipalFrom(r.Context())
			if !ok {
				addinDenied(w, http.StatusUnauthorized, "m365_unauthorized", msgAddinSignIn)
				return
			}
			rec, ok, err := s.M365.Store.GetByOrg(r.Context(), p.OrgID)
			if err != nil {
				s.fail(w, err)
				return
			}
			if !ok || !rec.Enabled || !rec.Verified {
				addinDenied(w, http.StatusForbidden, "m365_not_connected", msgAddinOff)
				return
			}
			m, err := s.M365.Directory.Member(r.Context(), p.OrgID, p.UserID)
			if err != nil {
				addinDenied(w, http.StatusForbidden, "m365_no_account", msgAddinNoUser)
				return
			}
			s.addinGo(w, r, next, addinWho{Org: p.OrgID, Member: m, Record: rec, Method: "session"}, hint)
		})).ServeHTTP(w, r)
	})
}

// addinGo applies the org hint and builds the context of the person.
func (s *server) addinGo(w http.ResponseWriter, r *http.Request, next http.Handler, who addinWho, hint string) {
	if hint != "" && hint != who.Org {
		addinDenied(w, http.StatusForbidden, "m365_other_company", msgAddinOrg)
		return
	}
	req, err := s.m365PersonRequest(r.Context(), who.Org, who.Member, "addin")
	if err != nil {
		addinDenied(w, http.StatusForbidden, "m365_no_account", msgAddinNoUser)
		return
	}
	ctx := context.WithValue(req.Context(), addinCtxKey{}, who)
	next.ServeHTTP(w, r.WithContext(ctx))
}

// looksEntra: the bearer is a token issued by Microsoft (decided from its unverified issuer only to pick the way to check it; the
// check itself is complete in either way).
func looksEntra(authz string) bool {
	parts := strings.Split(strings.TrimSpace(strings.TrimPrefix(authz, "Bearer ")), ".")
	if len(parts) != 3 {
		return false
	}
	raw, err := base64.RawURLEncoding.DecodeString(parts[1])
	if err != nil {
		return false
	}
	var c struct {
		Iss string `json:"iss"`
	}
	return json.Unmarshal(raw, &c) == nil && strings.HasPrefix(c.Iss, "https://login.microsoftonline.com/")
}

type addinMeOut struct {
	Name   string `json:"name"`
	Email  string `json:"email"`
	Locale string `json:"locale"`
	Method string `json:"method"`
	Agents []any  `json:"agents"`
	Drive  bool   `json:"drive"`
}

func (s *server) addinMe(w http.ResponseWriter, r *http.Request) {
	who := addinOf(r.Context())
	req, err := s.m365PersonRequest(r.Context(), who.Org, who.Member, "addin")
	if err != nil {
		s.fail(w, err)
		return
	}
	cands, err := s.m365Candidates(req, who.Record.Offices)
	if err != nil {
		s.fail(w, err)
		return
	}
	agents := []any{}
	for _, c := range cands {
		agents = append(agents, map[string]string{"id": c.ID, "name": c.Name, "role": c.Role})
	}
	writeJSON(w, http.StatusOK, addinMeOut{Name: who.Member.Name, Email: who.Member.Email, Locale: who.Record.Locale, Method: who.Method, Agents: agents, Drive: s.Drive != nil})
}

type addinAskOut struct {
	Status     string         `json:"status"` // answered | accepted | no_agent | refused
	TurnID     string         `json:"turn_id,omitempty"`
	Agent      string         `json:"agent,omitempty"`
	AgentName  string         `json:"agent_name,omitempty"`
	Answer     string         `json:"answer,omitempty"`
	Message    string         `json:"message,omitempty"`
	Code       string         `json:"code,omitempty"`       // when refused: why, as a code the pane translates
	Structured map[string]any `json:"structured,omitempty"` // the sheet or the slides, already cleaned
	Sources    []string       `json:"sources"`
	RequestID  string         `json:"request_id,omitempty"`
	TraceURL   string         `json:"trace_url,omitempty"`
}

func (s *server) addinOut(a m365.Answer, format string) addinAskOut {
	out := addinAskOut{Status: a.Status, TurnID: a.TurnID, Agent: a.Agent, AgentName: a.AgentName, Answer: a.Text, Message: a.Message, Code: a.Code, Sources: a.Sources, RequestID: a.RequestID}
	if out.Sources == nil {
		out.Sources = []string{}
	}
	if a.RequestID != "" && s.M365Config.AppURL != "" {
		out.TraceURL = strings.TrimRight(s.M365Config.AppURL, "/") + "/trazas?request=" + a.RequestID
	}
	if a.Status == "answered" {
		if m, ok := extractJSON(a.Text); ok {
			switch format {
			case "sheet":
				out.Structured = cleanSheet(m)
			case "slides":
				out.Structured = cleanSlides(m)
			}
		}
	}
	return out
}

func (s *server) addinAsk(w http.ResponseWriter, r *http.Request) {
	var in addinInput
	if err := s.decode(w, r, &in); err != nil {
		s.fail(w, err)
		return
	}
	prompt, task, err := buildAddinPrompt(in)
	if err != nil {
		s.fail(w, errInvalid(err.Error()))
		return
	}
	who := addinOf(r.Context())
	// The key makes a retried click one message, not two.
	key := strings.TrimSpace(r.Header.Get("Idempotency-Key"))
	ans, err := s.m365Ask(r, who.Member, prompt, in.Host, who.Record.Offices, key, 25*time.Second)
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, s.addinOut(ans, task.format))
}

func (s *server) addinTurn(w http.ResponseWriter, r *http.Request) {
	ans, err := s.m365Poll(r, r.URL.Query().Get("agent"), chi.URLParam(r, "turn"))
	if err != nil {
		if errors.Is(err, domain.ErrInvalid) {
			s.fail(w, errInvalid("agent and turn are required"))
			return
		}
		s.fail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, s.addinOut(ans, r.URL.Query().Get("format")))
}
