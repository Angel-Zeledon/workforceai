package api

import (
	"errors"
	"net/http"
	"time"

	"github.com/go-chi/chi/v5"

	"aiworkforce/backend/internal/agentid"
	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/extagents"
	"aiworkforce/backend/internal/governance"
)

// The identity of the agents (internal/agentid). Every agent, ours and the external ones, has an identity card (who answers
// for it, its department, purpose, version, what it may do) and signs every call to the company's own systems with a
// short-lived credential. The company's own MCP or API verifies it with the public keys (JWKS) or asks us through the
// public API (introspection), which also says whether the agent still works.
//
//	GET  /agents/{id}/identity                    the card (+ the credentials of the last day for who manages the agent)
//	POST /agents/{id}/identity/revoke             {reason} every credential issued so far stops working now
//	GET  /external-agents/{id}/identity           the same for an external agent
//	POST /external-agents/{id}/identity/revoke
//	POST /agent-identity/keys/rotate              {compromised} (TI) a new signing key; compromised kills the old key at once
//	GET  /.well-known/agent-jwks/{org}            the public keys of the company (public, nothing secret)
//	POST /api/public/v1/agent-identity/introspect {token, audience, consume} (token with agents:read)
//
// Who may see a card is who may see the agent; who may revoke is who manages its department, or TI. The server decides.

func (s *server) mountAgentIdentity(r chi.Router) {
	if s.AgentID == nil {
		return
	}
	read := s.can(auth.PermAgentsRead)
	r.With(read).Get("/agents/{id}/identity", s.agentIdentity)
	r.With(read).Post("/agents/{id}/identity/revoke", s.agentIdentityRevoke)
	if s.ExtAgents != nil {
		r.With(read).Get("/external-agents/{id}/identity", s.extIdentity)
		r.With(read).Post("/external-agents/{id}/identity/revoke", s.extIdentityRevoke)
	}
	r.With(s.requireFunction(auth.FuncPlatform)).Post("/agent-identity/keys/rotate", s.agentIdentityRotate)
}

// mountAgentJWKS serves the public keys of an organization outside the session group: whoever verifies a credential
// needs no account. Only public keys, only existing ones; it never creates a key.
func (s *server) mountAgentJWKS(r chi.Router) {
	if s.AgentID == nil {
		return
	}
	r.Get("/.well-known/agent-jwks/{org}", func(w http.ResponseWriter, req *http.Request) {
		set, err := s.AgentID.JWKS(req.Context(), chi.URLParam(req, "org"))
		if err != nil {
			codeErr(w, http.StatusServiceUnavailable, "unavailable", "identity service unavailable")
			return
		}
		w.Header().Set("Cache-Control", "public, max-age=60")
		writeJSON(w, http.StatusOK, set)
	})
}

func (s *server) identityFail(w http.ResponseWriter, err error) {
	switch {
	case errors.Is(err, agentid.ErrNotFound), errors.Is(err, domain.ErrNotFound), errors.Is(err, extagents.ErrNotFound):
		codeErr(w, http.StatusNotFound, "not_found", "not found")
	case errors.Is(err, agentid.ErrInvalid):
		codeErr(w, http.StatusBadRequest, "invalid", "invalid request")
	case errors.Is(err, agentid.ErrUnavailable):
		codeErr(w, http.StatusServiceUnavailable, "unavailable", "identity service unavailable")
	default:
		s.fail(w, err)
	}
}

type identityOut struct {
	Card      agentid.Card         `json:"card"`
	CanRevoke bool                 `json:"can_revoke"`
	Recent    []identityCredential `json:"recent"`
}

type identityCredential struct {
	IssuedAt   time.Time  `json:"issued_at"`
	ExpiresAt  time.Time  `json:"expires_at"`
	Audience   string     `json:"audience"`
	OnBehalfOf string     `json:"on_behalf_of,omitempty"`
	UsedAt     *time.Time `json:"used_at,omitempty"`
}

func (s *server) isPlatform(r *http.Request) bool {
	if !s.AuthEnabled {
		return true
	}
	p, ok := auth.PrincipalFrom(r.Context())
	return ok && p.HasFunction(auth.FuncPlatform)
}

// identityOf answers the card of an agent to a viewer who may manage it (manage) or only see it.
func (s *server) identityOf(w http.ResponseWriter, r *http.Request, kind, id string, manage bool) {
	card, err := s.AgentID.Card(r.Context(), s.org(r), kind, id)
	if err != nil {
		s.identityFail(w, err)
		return
	}
	out := identityOut{Card: card, CanRevoke: manage, Recent: []identityCredential{}}
	if manage { // who asked for what, for whom: only for who manages the agent
		if recs, err := s.AgentID.Recent(r.Context(), s.org(r), kind, id, 20); err == nil {
			for _, x := range recs {
				c := identityCredential{IssuedAt: x.IssuedAt, ExpiresAt: x.ExpiresAt, Audience: x.Audience, OnBehalfOf: x.OnBehalfOf}
				if !x.UsedAt.IsZero() {
					t := x.UsedAt
					c.UsedAt = &t
				}
				out.Recent = append(out.Recent, c)
			}
		}
	}
	writeJSON(w, http.StatusOK, out)
}

// internalAgentAccess answers whether the viewer sees the agent as structure and whether they manage it.
func (s *server) internalAgentAccess(w http.ResponseWriter, r *http.Request, id string) (see, manage, ok bool) {
	if _, err := s.Store.GetAgent(r.Context(), s.org(r), id); err != nil {
		s.identityFail(w, err)
		return false, false, false
	}
	m, v, err := s.agentModel(r)
	if err != nil {
		s.fail(w, err)
		return false, false, false
	}
	manage = s.isPlatform(r)
	if m == nil { // nothing is restricted: everybody sees the card, TI (or the owner) manages
		return true, manage, true
	}
	if !m.CanSeeAgent(v, id) {
		s.identityFail(w, agentid.ErrNotFound)
		return false, false, false
	}
	return true, manage || m.CanAdministerAgent(v, id), true
}

func (s *server) agentIdentity(w http.ResponseWriter, r *http.Request) {
	id := chi.URLParam(r, "id")
	_, manage, ok := s.internalAgentAccess(w, r, id)
	if !ok {
		return
	}
	s.identityOf(w, r, agentid.KindInternal, id, manage)
}

type revokeBody struct {
	Reason string `json:"reason"`
}

func (s *server) agentIdentityRevoke(w http.ResponseWriter, r *http.Request) {
	id := chi.URLParam(r, "id")
	var in revokeBody
	if err := s.decodeOptional(w, r, &in); err != nil {
		s.fail(w, err)
		return
	}
	_, manage, ok := s.internalAgentAccess(w, r, id)
	if !ok {
		return
	}
	if !manage {
		codeErr(w, http.StatusForbidden, "forbidden", "only the leader of the department or the platform administration can revoke its credentials")
		return
	}
	card, err := s.AgentID.Revoke(r.Context(), s.org(r), agentid.KindInternal, id, s.actor(r), in.Reason)
	if err != nil {
		s.identityFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, identityOut{Card: card, CanRevoke: true, Recent: []identityCredential{}})
}

func (s *server) extIdentity(w http.ResponseWriter, r *http.Request) {
	m, v, a, ok := s.extAgent(w, r)
	if !ok {
		return
	}
	s.identityOf(w, r, agentid.KindExternal, a.ID, s.isPlatform(r) || extManage(m, v, a.OfficeID))
}

func (s *server) extIdentityRevoke(w http.ResponseWriter, r *http.Request) {
	var in revokeBody
	if err := s.decodeOptional(w, r, &in); err != nil {
		s.fail(w, err)
		return
	}
	m, v, a, ok := s.extAgent(w, r)
	if !ok {
		return
	}
	if !s.isPlatform(r) && !extManage(m, v, a.OfficeID) {
		codeErr(w, http.StatusForbidden, "forbidden", "only the leader of the department or the platform administration can revoke its credentials")
		return
	}
	card, err := s.AgentID.Revoke(r.Context(), s.org(r), agentid.KindExternal, a.ID, s.actor(r), in.Reason)
	if err != nil {
		s.identityFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, identityOut{Card: card, CanRevoke: true, Recent: []identityCredential{}})
}

func (s *server) agentIdentityRotate(w http.ResponseWriter, r *http.Request) {
	var in struct {
		Compromised bool `json:"compromised"`
	}
	if err := s.decodeOptional(w, r, &in); err != nil {
		s.fail(w, err)
		return
	}
	k, err := s.AgentID.Rotate(r.Context(), s.org(r), s.actor(r), in.Compromised)
	if err != nil {
		s.identityFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, k)
}

// ---- the introspection of the public API ----

type introspectIn struct {
	Token    string `json:"token"`
	Audience string `json:"audience"`
	Consume  bool   `json:"consume"`
}

// introspectReason is the only thing a failed check says: enough for the receiver to decide, nothing about the internals.
func introspectReason(err error) string {
	switch {
	case errors.Is(err, agentid.ErrExpired):
		return "expired"
	case errors.Is(err, agentid.ErrRevoked):
		return "revoked"
	case errors.Is(err, agentid.ErrInactive):
		return "inactive"
	case errors.Is(err, agentid.ErrAudience):
		return "audience"
	case errors.Is(err, agentid.ErrReplay):
		return "replay"
	}
	return "invalid"
}

func (s *server) publicIntrospect(w http.ResponseWriter, r *http.Request) {
	var in introspectIn
	if err := s.decode(w, r, &in); err != nil {
		s.fail(w, err)
		return
	}
	org := s.org(r) // the organization of the API token, never anything the caller sends
	cl, err := s.AgentID.Verify(r.Context(), org, in.Token, agentid.VerifyOptions{Audience: in.Audience, Consume: in.Consume})
	if err != nil {
		if !agentid.IsRejection(err) {
			s.fail(w, err)
			return
		}
		reason := introspectReason(err)
		if (reason == "revoked" || reason == "inactive" || reason == "replay") && s.Rec != nil {
			if t, ok := governance.TokenFrom(r.Context()); ok {
				s.auditPublic(r, "agent_identity.rejected", "agent", "", map[string]any{"reason": reason, "token_id": t.ID})
			}
		}
		writeJSON(w, http.StatusOK, map[string]any{"active": false, "reason": reason})
		return
	}
	kind, agent := splitSubject(cl.Sub)
	writeJSON(w, http.StatusOK, map[string]any{"active": true, "sub": cl.Sub, "kind": kind, "agent_id": agent, "name": cl.Name, "org": cl.Org,
		"department": cl.Dept, "department_name": cl.DeptName, "owner": cl.Owner, "version": cl.Ver, "on_behalf_of": cl.OnBehalfOf, "audience": cl.Aud,
		"permissions": cl.Perms, "jti": cl.JTI, "exp": cl.Exp, "iat": cl.Iat})
}

func splitSubject(sub string) (kind, id string) {
	for i := range sub {
		if sub[i] == ':' {
			return sub[:i], sub[i+1:]
		}
	}
	return "", sub
}

func (s *server) auditPublic(r *http.Request, action, entity, id string, d map[string]any) {
	if s.Rec == nil {
		return
	}
	s.Rec.Audit(r.Context(), domain.AuditLog{Actor: application.ActorFrom(r.Context(), "api"), Action: action, Entity: entity, EntityID: id, Details: d})
}
