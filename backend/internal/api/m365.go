package api

import (
	"context"
	"errors"
	"io"
	"net/http"
	"regexp"
	"slices"
	"strings"
	"time"

	"github.com/go-chi/chi/v5"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/m365"
	"aiworkforce/backend/internal/offices"
	"aiworkforce/backend/internal/personquota"
)

// Microsoft 365 (owner decision 2026-12-13; internal/m365): `@mymlflow Office` in Teams and the add-ins of Word, Excel, PowerPoint and
// Outlook. The company's own Microsoft tenant is bound to the organization by an administrator of the platform; every call is
// attributed to the organization of the tenant that signed it and runs as the person Microsoft says it is (matched by verified
// e-mail), with the same router, permissions, budgets, DLP and audit as that person's chat.
//
//	POST /channels/teams/messages        public  Bot Framework endpoint (the JWT of the Bot Framework is verified)
//	GET  /m365/settings                  platform  the binding, the endpoints and what the owner still has to set up
//	PUT  /m365/settings                  platform  bind the tenant / change departments, language, high-risk rule (audited)
//	DELETE /m365/settings                platform  unbind: links and references are removed (audited)
//	POST /m365/verify/start              platform  the sign-in address an Entra administrator of the claimed tenant uses to PROVE it (see proof.go)
//	POST /m365/verify/callback           public  Microsoft posts the administrator's id_token here (form_post); the claim becomes proven
//	GET  /m365/teams-app                 platform  the Teams app package (.zip) of the organization
//	GET  /m365/addin-manifests           platform  the four Office add-in manifests (.zip) of the organization
//	/m365/addin/*                        Entra token (Office SSO) or the app's own session: me, ask, turns, drive (see m365_addin.go)

// M365Config is what the deployment knows about its Microsoft registrations (environment, never the database).
type M365Config struct {
	PublicURL     string // public base of the API (…/api/v1 is added)
	AppURL        string // public address of the app (the task panes live under /office-addin)
	BotAppID      string
	AddinClientID string
}

var tenantGUID = regexp.MustCompile(`^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$`)

var m365Limit = auth.Limit{Max: 1200, Window: time.Minute}

func (s *server) mountM365Public(r chi.Router) {
	if s.M365 == nil {
		return
	}
	lim := s.InboxLimiter
	if lim == nil {
		lim = auth.NewMemoryLimiter()
	}
	r.Group(func(r chi.Router) {
		r.Use(auth.RateLimit(lim, m365Limit, auth.IPKey("m365", s.TrustedProxies), true))
		r.Post("/channels/teams/messages", s.teamsMessages)
		r.Post("/m365/verify/callback", s.m365VerifyCallback)
	})
	s.mountAddin(r, lim)
}

func (s *server) mountM365(r chi.Router) {
	if s.M365 == nil {
		return
	}
	fn := s.requireFunction(auth.FuncPlatform)
	r.With(fn).Get("/m365/settings", s.m365Get)
	r.With(fn).Put("/m365/settings", s.m365Put)
	r.With(fn).Delete("/m365/settings", s.m365Delete)
	r.With(fn).Post("/m365/verify/start", s.m365VerifyStart)
	r.With(fn).Get("/m365/teams-app", s.m365TeamsApp)
	r.With(fn).Get("/m365/addin-manifests", s.m365AddinManifests)
}

// teamsMessages is the endpoint the Bot Framework posts every activity to. It answers at once (Teams waits seconds): the answer of an
// agent is written later to the conversation.
func (s *server) teamsMessages(w http.ResponseWriter, r *http.Request) {
	body, err := io.ReadAll(http.MaxBytesReader(w, r.Body, 256<<10))
	if err != nil {
		w.WriteHeader(http.StatusRequestEntityTooLarge)
		return
	}
	w.WriteHeader(s.M365.HandleActivity(r.Context(), r.Header.Get("Authorization"), body))
}

// ---------------------------------------------------------------- administration

type m365View struct {
	// What the deployment has registered in Microsoft (the owner's part of the setup).
	BotConfigured   bool   `json:"bot_configured"`
	BotAppID        string `json:"bot_app_id,omitempty"`
	AddinConfigured bool   `json:"addin_configured"`
	AddinClientID   string `json:"addin_client_id,omitempty"`
	MessagesURL     string `json:"messages_url"`
	AppURL          string `json:"app_url"`
	// The binding of this organization.
	Bound bool `json:"bound"`
	// Verified: an Entra administrator of the tenant proved it is the company's. Until then the claim is pending and Teams and the
	// add-ins refuse the tenant. ProofAvailable: this deployment can run the sign-in of the proof.
	Verified       bool     `json:"verified"`
	VerifiedBy     string   `json:"verified_by,omitempty"`
	VerifiedAt     string   `json:"verified_at,omitempty"`
	ProofAvailable bool     `json:"proof_available"`
	TenantID       string   `json:"tenant_id"`
	Enabled        bool     `json:"enabled"`
	Offices        []string `json:"offices"`
	Locale         string   `json:"locale"`
	HighRiskInApp  bool     `json:"high_risk_in_app"`
	UpdatedBy      string   `json:"updated_by,omitempty"`
	UpdatedAt      string   `json:"updated_at,omitempty"`
	// Accounts must be on for anybody to be matched.
	AccountsAvailable bool `json:"accounts_available"`
}

func (s *server) m365ViewOf(rec m365.Record, ok bool) m365View {
	c := s.M365Config
	v := m365View{BotConfigured: c.BotAppID != "" && s.M365.Connector != nil && s.M365.Connector.AppSecret != "", BotAppID: c.BotAppID,
		AddinConfigured: c.AddinClientID != "" && c.AppURL != "", AddinClientID: c.AddinClientID,
		MessagesURL: strings.TrimRight(c.PublicURL, "/") + "/api/v1/channels/teams/messages", AppURL: c.AppURL,
		Offices: []string{}, Locale: "es", HighRiskInApp: true, AccountsAvailable: s.M365.Directory != nil,
		ProofAvailable: c.AddinClientID != "" && c.PublicURL != "" && len(s.M365.CardKey) > 0}
	if ok {
		v.Bound, v.TenantID, v.Enabled, v.Offices, v.Locale, v.HighRiskInApp, v.UpdatedBy =
			true, rec.TenantID, rec.Enabled, append([]string{}, rec.Offices...), rec.Locale, rec.HighRiskInApp, rec.UpdatedBy
		v.UpdatedAt = rec.UpdatedAt.Format(time.RFC3339)
		v.Verified, v.VerifiedBy = rec.Verified, rec.VerifiedBy
		if rec.Verified && !rec.VerifiedAt.IsZero() {
			v.VerifiedAt = rec.VerifiedAt.Format(time.RFC3339)
		}
	}
	return v
}

func (s *server) m365Get(w http.ResponseWriter, r *http.Request) {
	rec, ok, err := s.M365.Store.GetByOrg(r.Context(), s.org(r))
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, s.m365ViewOf(rec, ok))
}

type m365Input struct {
	TenantID      *string   `json:"tenant_id"`
	Enabled       *bool     `json:"enabled"`
	Offices       *[]string `json:"offices"`
	Locale        *string   `json:"locale"`
	HighRiskInApp *bool     `json:"high_risk_in_app"`
}

func (s *server) m365Put(w http.ResponseWriter, r *http.Request) {
	var in m365Input
	if err := s.decode(w, r, &in); err != nil {
		s.fail(w, err)
		return
	}
	org := s.org(r)
	rec, ok, err := s.M365.Store.GetByOrg(r.Context(), org)
	if err != nil {
		s.fail(w, err)
		return
	}
	if !ok {
		rec = m365.Record{OrgID: org, Enabled: true, Locale: "es", HighRiskInApp: true, Offices: []string{}}
	}
	if in.TenantID != nil {
		t := strings.ToLower(strings.TrimSpace(*in.TenantID))
		if !tenantGUID.MatchString(t) {
			s.fail(w, errInvalid("the tenant id is the directory (tenant) id of Microsoft Entra: a GUID like 11111111-2222-3333-4444-555555555555"))
			return
		}
		rec.TenantID = t
	}
	if rec.TenantID == "" {
		s.fail(w, errInvalid("the Microsoft tenant id is required"))
		return
	}
	if in.Enabled != nil {
		rec.Enabled = *in.Enabled
	}
	if in.HighRiskInApp != nil {
		rec.HighRiskInApp = *in.HighRiskInApp
	}
	if in.Locale != nil {
		if !slices.Contains([]string{"es", "en", "pt"}, *in.Locale) {
			s.fail(w, errInvalid("locale must be es, en or pt"))
			return
		}
		rec.Locale = *in.Locale
	}
	if in.Offices != nil {
		if len(*in.Offices) > 200 {
			s.fail(w, errInvalid("too many departments"))
			return
		}
		if s.Offices != nil && len(*in.Offices) > 0 {
			m, err := s.Offices.Model(r.Context(), org)
			if err != nil {
				s.fail(w, err)
				return
			}
			for _, id := range *in.Offices {
				if _, ok := m.Office(id); !ok {
					s.fail(w, errInvalid("unknown department"))
					return
				}
			}
		}
		rec.Offices = slices.Compact(slices.Sorted(slices.Values(*in.Offices)))
	}
	rec.UpdatedBy, rec.UpdatedAt = s.actor(r), time.Now().UTC()
	if err := s.M365.Store.Put(r.Context(), rec); err != nil {
		if errors.Is(err, m365.ErrTenantTaken) {
			if s.Rec != nil { // a conflicting claim is refused AND audited
				s.Rec.Audit(r.Context(), domain.AuditLog{Actor: s.actor(r), Action: "m365.claim_refused", Entity: "m365", EntityID: org,
					Details: map[string]any{"tenant": rec.TenantID, "reason": "tenant_proven_by_another_organization"}})
			}
			codeErr(w, http.StatusConflict, "m365_tenant_taken", "Ese directorio de Microsoft ya está conectado a otra empresa. Si es el de tu empresa, escríbenos para revisarlo.")
			return
		}
		s.fail(w, err)
		return
	}
	if s.Rec != nil {
		s.Rec.Audit(r.Context(), domain.AuditLog{Actor: s.actor(r), Action: "m365.settings", Entity: "m365", EntityID: org,
			Details: map[string]any{"tenant": rec.TenantID, "pending_proof": !rec.Verified, "enabled": rec.Enabled, "offices": rec.Offices, "high_risk_in_app": rec.HighRiskInApp}})
	}
	if saved, ok, err := s.M365.Store.GetByOrg(r.Context(), org); err == nil && ok {
		rec = saved
	}
	writeJSON(w, http.StatusOK, s.m365ViewOf(rec, true))
}

func (s *server) m365Delete(w http.ResponseWriter, r *http.Request) {
	org := s.org(r)
	if err := s.M365.Store.Delete(r.Context(), org); err != nil {
		s.fail(w, err)
		return
	}
	if s.Rec != nil {
		s.Rec.Audit(r.Context(), domain.AuditLog{Actor: s.actor(r), Action: "m365.disconnect", Entity: "m365", EntityID: org})
	}
	writeJSON(w, http.StatusOK, map[string]any{"disconnected": true})
}

func (s *server) m365Package(r *http.Request) (m365.PackageConfig, m365.Record, error) {
	org := s.org(r)
	rec, ok, err := s.M365.Store.GetByOrg(r.Context(), org)
	if err != nil {
		return m365.PackageConfig{}, rec, err
	}
	if !ok {
		return m365.PackageConfig{}, rec, errInvalid("bind the Microsoft tenant first")
	}
	if !rec.Verified {
		return m365.PackageConfig{}, rec, errInvalid("an administrator of the Microsoft tenant has to prove it is yours first")
	}
	name := org
	if s.M365.OrgName != nil {
		if n := s.M365.OrgName(r.Context(), org); n != "" {
			name = n
		}
	}
	c := s.M365Config
	return m365.PackageConfig{OrgID: org, OrgName: name, AppURL: c.AppURL, BotAppID: c.BotAppID, AddinClientID: c.AddinClientID, Locale: rec.Locale}, rec, nil
}

func (s *server) m365TeamsApp(w http.ResponseWriter, r *http.Request) {
	pc, _, err := s.m365Package(r)
	if err != nil {
		s.fail(w, err)
		return
	}
	zip, err := m365.TeamsPackage(pc)
	if err != nil {
		s.fail(w, err)
		return
	}
	s.auditDownload(r, "teams-app")
	w.Header().Set("Content-Type", "application/zip")
	w.Header().Set("Content-Disposition", `attachment; filename="mymlflow-office-teams.zip"`)
	_, _ = w.Write(zip)
}

func (s *server) m365AddinManifests(w http.ResponseWriter, r *http.Request) {
	pc, _, err := s.m365Package(r)
	if err != nil {
		s.fail(w, err)
		return
	}
	zip, err := m365.AddinPackage(pc)
	if err != nil {
		s.fail(w, err)
		return
	}
	s.auditDownload(r, "addin-manifests")
	w.Header().Set("Content-Type", "application/zip")
	w.Header().Set("Content-Disposition", `attachment; filename="mymlflow-office-addins.zip"`)
	_, _ = w.Write(zip)
}

func (s *server) auditDownload(r *http.Request, what string) {
	if s.Rec != nil {
		s.Rec.Audit(r.Context(), domain.AuditLog{Actor: s.actor(r), Action: "m365.download", Entity: "m365", EntityID: s.org(r), Details: map[string]any{"what": what}})
	}
}

// ---------------------------------------------------------------- the assistant of a person

// m365Assistant runs a question as a person exactly like their own chat (/asistente) would.
type m365Assistant struct{ s *server }

// m365PersonRequest is the request a Microsoft 365 call is made as: the person's principal as of NOW, their company and their name.
func (s *server) m365PersonRequest(ctx context.Context, org string, who m365.Member, host string) (*http.Request, error) {
	prin := auth.Principal{UserID: who.UserID, OrgID: org, Role: auth.Role(who.Role)}
	if s.Auth != nil && s.AuthEnabled {
		p, err := s.Auth.PrincipalOf(ctx, org, who.UserID)
		if err != nil {
			return nil, domain.ErrForbidden
		}
		prin = p
	}
	if s.AuthEnabled {
		ctx = auth.WithPrincipal(ctx, prin)
	}
	ctx = application.WithOrg(ctx, org)
	ctx = application.WithActor(ctx, who.UserID)
	ctx = application.WithActorRole(ctx, string(prin.Role))
	ctx = application.WithActorName(ctx, who.Name)
	ctx = application.WithChannel(ctx, "m365-"+host)
	if err := s.ensureSeeded(ctx, org); err != nil {
		return nil, err
	}
	s.ensureMember(ctx, org, who.UserID)
	return http.NewRequestWithContext(ctx, http.MethodPost, "/m365", nil)
}

// m365Candidates are the agents the person may use, narrowed to the departments the administrator enabled (empty = all).
func (s *server) m365Candidates(r *http.Request, enabled []string) ([]application.EntryAgent, error) {
	cands, _, err := s.entryCandidates(r)
	if err != nil || len(enabled) == 0 || s.Offices == nil || slices.Contains(enabled, offices.GeneralID) {
		return cands, err
	}
	m, err := s.Offices.Model(r.Context(), s.org(r))
	if err != nil {
		return nil, err
	}
	under := map[string]bool{}
	for _, o := range enabled {
		under[o] = true
		for _, d := range m.Descendants(o) {
			under[d] = true
		}
	}
	out := cands[:0:0]
	for _, a := range cands {
		ea := m.Agent(a.ID)
		if ea.OwnerKind == offices.OwnerPerson {
			continue // a personal agent belongs to no enabled department
		}
		ok := under[ea.OfficeID]
		for _, o := range enabled {
			ok = ok || m.WorksFor(a.ID, o)
		}
		if ok {
			out = append(out, a)
		}
	}
	return out, nil
}

// readReply is the reply of an agent to a turn of this person's private thread.
func (s *server) readReply(r *http.Request, agent, turn string) (domain.Message, bool) {
	msgs, _, err := s.Queries.ChatMessages(r.Context(), domain.ChatAgentPrefix+agent, "", 50)
	if err != nil {
		return domain.Message{}, false
	}
	for i := len(msgs) - 1; i >= 0; i-- {
		m := msgs[i]
		if m.TurnID == turn && m.From == agent && m.Kind == domain.MsgChat && strings.TrimSpace(m.Text) != "" {
			return m, true
		}
	}
	return domain.Message{}, false
}

func answerOf(m domain.Message, name string) m365.Answer {
	a := m365.Answer{Status: "answered", Agent: m.From, AgentName: name, Text: m.Text, TurnID: m.TurnID}
	if m.RequestID != nil {
		a.RequestID = *m.RequestID
	}
	for _, f := range m.Files {
		if f.Name != "" {
			a.Sources = append(a.Sources, f.Name)
		}
	}
	return a
}

// Ask implements m365.Assistant.
func (a m365Assistant) Ask(ctx context.Context, org string, who m365.Member, text, host string, enabled []string, key string, wait time.Duration) (m365.Answer, error) {
	r, err := a.s.m365PersonRequest(ctx, org, who, host)
	if err != nil {
		return m365.Answer{}, err
	}
	return a.s.m365Ask(r, who, text, host, enabled, key, wait)
}

// Poll implements m365.Assistant.
func (a m365Assistant) Poll(ctx context.Context, org string, who m365.Member, agent, turn string) (m365.Answer, error) {
	r, err := a.s.m365PersonRequest(ctx, org, who, "poll")
	if err != nil {
		return m365.Answer{}, err
	}
	return a.s.m365Poll(r, agent, turn)
}

func (s *server) m365Poll(r *http.Request, agent, turn string) (m365.Answer, error) {
	if agent == "" || len(agent) > 120 || turn == "" || len(turn) > 120 {
		return m365.Answer{}, domain.ErrInvalid
	}
	// only an agent the person may use can be read
	if err := s.checkAgentUse(r, domain.ChatAgentPrefix+agent); err != nil {
		return m365.Answer{}, err
	}
	if m, ok := s.readReply(r, agent, turn); ok {
		return answerOf(m, s.agentNameOf(r, agent)), nil
	}
	return m365.Answer{Status: "accepted", TurnID: turn, Agent: agent}, nil
}

func (s *server) agentNameOf(r *http.Request, id string) string {
	if ag, err := s.Store.GetAgent(r.Context(), s.org(r), id); err == nil {
		return ag.Name
	}
	return ""
}

// m365Ask is channelSend for a person: route, check, post, wait.
func (s *server) m365Ask(r *http.Request, who m365.Member, text, host string, enabled []string, key string, wait time.Duration) (m365.Answer, error) {
	ctx := r.Context()
	org := s.org(r)
	text = application.SanitizeChatText(text)
	if strings.TrimSpace(text) == "" {
		return m365.Answer{}, domain.ErrInvalid
	}
	if s.PersonQuota != nil && s.AuthEnabled {
		if st, err := s.quotaStatusOf(ctx, org, who.UserID); err == nil && st.State == personquota.StateOver {
			return m365.Answer{Status: "refused", Message: quotaReachedMsg, Code: "person_quota_reached"}, nil
		}
	}
	cands, err := s.m365Candidates(r, enabled)
	if err != nil {
		return m365.Answer{}, err
	}
	d, err := application.RouteEntry(application.EntryInput{Text: text, Agents: cands})
	if err != nil {
		return m365.Answer{}, err
	}
	agent := d.Agent
	if d.Action == "ask" && len(d.Options) > 0 {
		agent = d.Options[0] // nobody to ask in a bot: the best match answers
	}
	if agent == "" || (d.Action != "send" && d.Action != "ask") {
		return m365.Answer{Status: "no_agent"}, nil
	}
	if err := s.checkAgentUse(r, domain.ChatAgentPrefix+agent); err != nil {
		code := "other"
		switch {
		case errors.Is(err, errAgentRetired):
			code = "agent_retired"
		case errors.Is(err, errAgentNotUsable):
			code = "agent_not_usable"
		}
		return m365.Answer{Status: "refused", Message: err.Error(), Code: code}, nil
	}
	turn, _, err := s.Orch.PostChatKeyed(ctx, domain.ChatAgentPrefix+agent, text, key)
	if err != nil {
		return m365.Answer{}, err
	}
	if s.Rec != nil {
		s.Rec.Audit(ctx, domain.AuditLog{Actor: who.UserID, Action: "m365.message", Entity: "agent", EntityID: agent,
			Details: map[string]any{"host": host, "agent": agent, "turn": turn.TurnID}})
	}
	out := m365.Answer{Status: "accepted", TurnID: turn.TurnID, Agent: agent}
	for _, c := range cands {
		if c.ID == agent {
			out.AgentName = c.Name
		}
	}
	deadline := time.Now().Add(wait)
	for wait > 0 {
		if m, ok := s.readReply(r, agent, turn.TurnID); ok {
			return answerOf(m, out.AgentName), nil
		}
		if time.Now().After(deadline) || ctx.Err() != nil {
			break
		}
		time.Sleep(500 * time.Millisecond)
	}
	return out, nil
}

// ---------------------------------------------------------------- proof of ownership of the tenant

func (s *server) proofRedirectURI() string {
	return strings.TrimRight(s.M365Config.PublicURL, "/") + "/api/v1/m365/verify/callback"
}

// m365VerifyStart answers with the Microsoft sign-in address for the PENDING claim of the organization. The person who follows it has to
// be an administrator of the claimed tenant; nobody else can make the claim proven.
func (s *server) m365VerifyStart(w http.ResponseWriter, r *http.Request) {
	org := s.org(r)
	rec, ok, err := s.M365.Store.GetByOrg(r.Context(), org)
	if err != nil {
		s.fail(w, err)
		return
	}
	if !ok {
		s.fail(w, errInvalid("bind the Microsoft tenant first"))
		return
	}
	if rec.Verified {
		writeJSON(w, http.StatusOK, map[string]any{"verified": true})
		return
	}
	c := s.M365Config
	if c.AddinClientID == "" || c.PublicURL == "" {
		codeErr(w, http.StatusServiceUnavailable, "m365_proof_unavailable", "La comprobación con Microsoft todavía no está registrada en esta plataforma. Escríbenos para activarla.")
		return
	}
	u, err := s.M365.ProofStart(org, s.actor(r), rec.TenantID, c.AddinClientID, s.proofRedirectURI())
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"url": u})
}

// m365VerifyCallback is where Microsoft posts the id_token (form_post). It never shows a token or a code: it audits the outcome and
// sends the browser back to Ajustes with a plain result.
func (s *server) m365VerifyCallback(w http.ResponseWriter, r *http.Request) {
	back := func(result string) {
		http.Redirect(w, r, strings.TrimRight(s.M365Config.AppURL, "/")+"/settings?s=m365&proof="+result, http.StatusSeeOther)
	}
	if r.ParseForm() != nil || r.PostForm.Get("id_token") == "" {
		back("failed")
		return
	}
	state, tok := r.PostForm.Get("state"), r.PostForm.Get("id_token")
	st, adm, err := s.M365.ProofFinish(r.Context(), state, tok, s.M365Config.AddinClientID)
	if err == nil {
		s.auditProof(r, st.Org, st.User, "m365.verified", map[string]any{"tenant": st.Tenant, "by": adm.Name, "oid": adm.OID})
		back("ok")
		return
	}
	result := "failed"
	switch {
	case errors.Is(err, m365.ErrProofAdmin):
		result = "not_admin"
	case errors.Is(err, m365.ErrProofTenant):
		result = "wrong_tenant"
	case errors.Is(err, m365.ErrTenantTaken):
		result = "taken"
	case errors.Is(err, m365.ErrProofState), errors.Is(err, m365.ErrProofReplay), errors.Is(err, m365.ErrExpired):
		result = "expired"
	}
	if st.Org != "" { // a state we signed: the refusal belongs to that organization's audit
		s.auditProof(r, st.Org, st.User, "m365.proof_refused", map[string]any{"tenant": st.Tenant, "reason": result, "claimed_by": adm.OID, "signed_in_tenant": adm.TenantID})
	}
	back(result)
}

func (s *server) auditProof(r *http.Request, org, user, action string, details map[string]any) {
	s.M365.AuditEvent(r.Context(), org, domain.AuditLog{Actor: user, Action: action, Entity: "m365", EntityID: org, Details: details})
}
