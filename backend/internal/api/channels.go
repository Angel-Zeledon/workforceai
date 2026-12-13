package api

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"errors"
	"fmt"
	"io"
	"net/http"
	"net/mail"
	"regexp"
	"slices"
	"strings"
	"time"

	"github.com/go-chi/chi/v5"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/channels"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/inboxes"
	"aiworkforce/backend/internal/mailer"
	"aiworkforce/backend/internal/offices"
	"aiworkforce/backend/internal/personquota"
)

// Generic entry points (internal/channels): besides /asistente a company opens
//
//	an API endpoint     POST /channel/ask            Authorization: Bearer epk_...   {text, session?}
//	a department e-mail POST /channel/email/{token}  the webhook of an inbound-parse provider (we run no mail server)
//	an intranet widget  POST /channel/widget/session {key} + Origin  ->  POST /channel/widget/ask  Bearer wgs_...  {text}
//
// and answers are read with GET /channel/turns/{turn} (?session= for the API) or GET /channel/widget/turns/{turn}.
//
// Admin (the platform administration, TI):
//
//	GET /channels   POST /channels {kind, name, office_id, sponsor_id?, allowed_origins?, allowed_senders?, daily_limit?}   DELETE /channels/{id}
//
// Every call runs EXACTLY like the chat of the channel's SPONSOR (a person of the company who answers for it): the same router,
// the same "may this person use this agent" check, the same budgets and quotas, the same audit (actor "channel:<id>"), but
// only with the agents of the channel's department (and the ones under it), never a personal agent, and with a daily limit of
// its own. The visitor, sender or session has a private thread of its own that no other can read. A sponsor who leaves the
// company stops the channel at once.

var (
	channelLimit   = auth.Limit{Max: 300, Window: time.Minute}
	sessionIDRe    = regexp.MustCompile(`^[A-Za-z0-9_-]{1,64}$`)
	channelWaitMax = 25 * time.Second
)

func (s *server) mountChannels(r chi.Router) {
	if s.Channels == nil {
		return
	}
	fn := s.requireFunction(auth.FuncPlatform)
	r.With(fn).Get("/channels", s.channelList)
	r.With(fn).Post("/channels", s.channelCreate)
	r.With(fn).Delete("/channels/{id}", s.channelRevoke)
}

func (s *server) mountChannelsPublic(r chi.Router) {
	if s.Channels == nil {
		return
	}
	lim := s.InboxLimiter
	if lim == nil {
		lim = auth.NewMemoryLimiter()
	}
	r.Group(func(r chi.Router) {
		r.Use(publicInboxHeaders, auth.RateLimit(lim, channelLimit, auth.IPKey("channel", s.TrustedProxies), true))
		r.Post("/channel/ask", s.channelAsk)
		r.Get("/channel/turns/{turn}", s.channelTurn)
		r.Post("/channel/email/{token}", s.channelEmail)
		r.Options("/channel/widget/session", s.widgetPreflight)
		r.Options("/channel/widget/ask", s.widgetPreflight)
		r.Options("/channel/widget/turns/{turn}", s.widgetPreflight)
		r.Post("/channel/widget/session", s.widgetSession)
		r.Post("/channel/widget/ask", s.widgetAsk)
		r.Get("/channel/widget/turns/{turn}", s.widgetTurn)
		r.Get("/channel/widget.js", s.widgetJS)
	})
}

// ---------------------------------------------------------------- admin

type channelOut struct {
	channels.Channel
	Address string `json:"address,omitempty"`
}

func (s *server) channelList(w http.ResponseWriter, r *http.Request) {
	cs, err := s.Channels.List(r.Context(), s.org(r))
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"channels": list(cs), "inbound_domain": s.Channels.InboundDomain, "widget": len(s.Channels.SigningKey) >= 32})
}

func (s *server) channelCreate(w http.ResponseWriter, r *http.Request) {
	var in struct {
		Kind           string   `json:"kind"`
		Name           string   `json:"name"`
		OfficeID       string   `json:"office_id"`
		SponsorID      string   `json:"sponsor_id"`
		AllowedOrigins []string `json:"allowed_origins"`
		AllowedSenders []string `json:"allowed_senders"`
		DailyLimit     int      `json:"daily_limit"`
	}
	if err := s.decode(w, r, &in); err != nil {
		s.fail(w, err)
		return
	}
	org := s.org(r)
	if in.SponsorID == "" {
		in.SponsorID = s.me(r)
	}
	// the sponsor must belong to the company NOW (and the channel acts with what they can do)
	if s.Auth != nil && s.AuthEnabled {
		if _, err := s.Auth.PrincipalOf(r.Context(), org, in.SponsorID); err != nil {
			s.fail(w, errInvalid("the sponsor must be a person of this company"))
			return
		}
	}
	slug := ""
	office := strings.TrimSpace(in.OfficeID)
	if s.Offices != nil {
		m, err := s.Offices.Model(r.Context(), org)
		if err != nil {
			s.fail(w, err)
			return
		}
		if office == "" {
			office = offices.GeneralID
		}
		o, ok := m.Office(office)
		if !ok {
			s.fail(w, notFound("office", office))
			return
		}
		slug = o.Name
	}
	c, sec, err := s.Channels.Create(r.Context(), org, channels.New{Kind: in.Kind, Name: in.Name, OfficeID: office, SponsorID: in.SponsorID,
		AllowedOrigins: in.AllowedOrigins, AllowedSenders: in.AllowedSenders, DailyLimit: in.DailyLimit, CreatedBy: s.actor(r), OfficeSlug: slug})
	if err != nil {
		s.fail(w, err)
		return
	}
	s.auditGuard(r, "channel.created", "entry_channel", c.ID, map[string]any{"kind": c.Kind, "office": c.OfficeID, "sponsor": c.SponsorID, "daily_limit": c.DailyLimit})
	// the secrets are shown now and never again
	writeJSON(w, http.StatusCreated, map[string]any{"channel": c, "secrets": sec, "webhook_path": webhookPath(c, sec)})
}

func webhookPath(c channels.Channel, sec channels.Secrets) string {
	if c.Kind == channels.KindEmail {
		return "/channel/email/" + sec.Token
	}
	return ""
}

func (s *server) channelRevoke(w http.ResponseWriter, r *http.Request) {
	id := chi.URLParam(r, "id")
	if err := s.Channels.Revoke(r.Context(), s.org(r), id); err != nil {
		s.fail(w, err)
		return
	}
	s.auditGuard(r, "channel.revoked", "entry_channel", id, nil)
	writeJSON(w, http.StatusOK, map[string]any{"revoked": true})
}

// ---------------------------------------------------------------- the run

// channelRequest is the request a channel call is made as: the sponsor's principal, the company, and the virtual person that owns
// the private thread. nil + a written answer when the channel cannot act.
func (s *server) channelRequest(w http.ResponseWriter, r *http.Request, c channels.Channel, person string) *http.Request {
	ctx := r.Context()
	prin := auth.Principal{UserID: c.SponsorID, OrgID: c.OrgID}
	if s.Auth != nil && s.AuthEnabled {
		p, err := s.Auth.PrincipalOf(ctx, c.OrgID, c.SponsorID)
		if err != nil {
			codeErr(w, http.StatusForbidden, "channel_sponsor_gone", "Este canal está detenido: la persona responsable ya no está en la empresa. Que un administrador lo cree de nuevo.")
			return nil
		}
		prin = p
	}
	if s.AuthEnabled {
		ctx = auth.WithPrincipal(ctx, prin)
	}
	ctx = application.WithOrg(ctx, c.OrgID)
	ctx = application.WithActor(ctx, person)
	ctx = application.WithActorRole(ctx, string(prin.Role))
	if err := s.ensureSeeded(ctx, c.OrgID); err != nil {
		s.fail(w, err)
		return nil
	}
	return r.WithContext(ctx)
}

// channelCandidates are the agents the sponsor may use that work for the channel's department (or a department under it); never
// a personal agent.
func (s *server) channelCandidates(r *http.Request, c channels.Channel) ([]application.EntryAgent, error) {
	cands, _, err := s.entryCandidates(r)
	if err != nil {
		return nil, err
	}
	if s.Offices == nil {
		return cands, nil
	}
	m, err := s.Offices.Model(r.Context(), c.OrgID)
	if err != nil {
		return nil, err
	}
	office := c.OfficeID
	under := append([]string{office}, m.Descendants(office)...)
	out := cands[:0:0]
	for _, a := range cands {
		ea := m.Agent(a.ID)
		if ea.OwnerKind == offices.OwnerPerson {
			continue
		}
		if office == "" || office == offices.GeneralID || slices.Contains(under, ea.OfficeID) || m.WorksFor(a.ID, office) {
			out = append(out, a)
		}
	}
	return out, nil
}

type channelAnswer struct {
	Status    string `json:"status"` // accepted | answered | no_agent | refused
	TurnID    string `json:"turn_id,omitempty"`
	Agent     string `json:"agent,omitempty"`
	AgentName string `json:"agent_name,omitempty"`
	Answer    string `json:"answer,omitempty"`
	Message   string `json:"message,omitempty"`
}

// channelSend routes and posts one message. wait > 0 waits that long for the answer.
func (s *server) channelSend(w http.ResponseWriter, r *http.Request, c channels.Channel, person, label, text, key string, wait time.Duration) (channelAnswer, *http.Request, bool) {
	text = application.SanitizeChatText(text)
	if strings.TrimSpace(text) == "" {
		s.fail(w, errInvalid("text is required"))
		return channelAnswer{}, nil, false
	}
	rr := s.channelRequest(w, r, c, person)
	if rr == nil {
		return channelAnswer{}, nil, false
	}
	if err := s.Channels.Allow(rr.Context(), c); err != nil {
		codeErr(w, http.StatusTooManyRequests, "channel_limit_reached", "Este canal llegó a su límite de mensajes de hoy. Vuelve a intentarlo mañana o pide que lo amplíen.")
		return channelAnswer{}, nil, false
	}
	if s.PersonQuota != nil && s.AuthEnabled { // the sponsor's monthly quota is the channel's too
		if st, err := s.quotaStatusOf(rr.Context(), c.OrgID, c.SponsorID); err == nil && st.State == personquota.StateOver {
			codeErr(w, http.StatusPaymentRequired, "person_quota_reached", quotaReachedMsg)
			return channelAnswer{}, nil, false
		}
	}
	cands, err := s.channelCandidates(rr, c)
	if err != nil {
		s.fail(w, err)
		return channelAnswer{}, nil, false
	}
	d, err := application.RouteEntry(application.EntryInput{Text: text, Agents: cands})
	if err != nil {
		s.fail(w, err)
		return channelAnswer{}, nil, false
	}
	agent := d.Agent
	if d.Action == "ask" && len(d.Options) > 0 {
		agent = d.Options[0] // nobody to ask here: the best match answers
	}
	if agent == "" || (d.Action != "send" && d.Action != "ask") {
		return channelAnswer{Status: "no_agent", Message: "Ningún agente de este departamento puede atender eso."}, rr, true
	}
	if err := s.checkAgentUse(rr, domain.ChatAgentPrefix+agent); err != nil {
		s.fail(w, err)
		return channelAnswer{}, nil, false
	}
	office, err := s.enterOffice(rr, c.OfficeID)
	if err != nil {
		s.fail(w, err)
		return channelAnswer{}, nil, false
	}
	ctx := application.WithRequestOffice(rr.Context(), office)
	ctx = application.WithActorName(ctx, label)
	rr = rr.WithContext(ctx)
	turn, _, err := s.Orch.PostChatKeyed(ctx, domain.ChatAgentPrefix+agent, text, key)
	if err != nil {
		s.fail(w, err)
		return channelAnswer{}, nil, false
	}
	s.Channels.Touch(ctx, c)
	if s.Rec != nil {
		s.Rec.Audit(ctx, domain.AuditLog{Actor: "channel:" + c.ID, Action: "channel.message", Entity: "entry_channel", EntityID: c.ID,
			Details: map[string]any{"kind": c.Kind, "agent": agent, "sponsor": c.SponsorID, "office": c.OfficeID, "turn": turn.TurnID, "who": person}})
	}
	out := channelAnswer{Status: "accepted", TurnID: turn.TurnID, Agent: agent}
	for _, a := range cands {
		if a.ID == agent {
			out.AgentName = a.Name
		}
	}
	if wait > 0 {
		if ans, ok := s.waitAnswer(rr, agent, turn.TurnID, wait); ok {
			out.Status, out.Answer = "answered", ans
		}
	}
	return out, rr, true
}

// readAnswer is the reply of an agent to a turn of this person's private thread ("" when it is not there yet).
func (s *server) readAnswer(r *http.Request, agent, turn string) (string, bool) {
	msgs, _, err := s.Queries.ChatMessages(r.Context(), domain.ChatAgentPrefix+agent, "", 50)
	if err != nil {
		return "", false
	}
	for i := len(msgs) - 1; i >= 0; i-- {
		m := msgs[i]
		if m.TurnID == turn && m.From == agent && m.Kind == domain.MsgChat && strings.TrimSpace(m.Text) != "" {
			return m.Text, true
		}
	}
	return "", false
}

func (s *server) waitAnswer(r *http.Request, agent, turn string, max time.Duration) (string, bool) {
	deadline := time.Now().Add(max)
	for {
		if t, ok := s.readAnswer(r, agent, turn); ok {
			return t, true
		}
		if time.Now().After(deadline) || r.Context().Err() != nil {
			return "", false
		}
		time.Sleep(400 * time.Millisecond)
	}
}

// ---------------------------------------------------------------- API channel

func bearer(r *http.Request) string {
	h := strings.TrimSpace(r.Header.Get("Authorization"))
	if len(h) > 7 && strings.EqualFold(h[:7], "bearer ") {
		return strings.TrimSpace(h[7:])
	}
	return ""
}

func (s *server) channelUnauthorized(w http.ResponseWriter) {
	w.Header().Set("WWW-Authenticate", `Bearer realm="channel"`)
	codeErr(w, http.StatusUnauthorized, "unauthorized", "Falta la credencial del canal o ya no es válida.")
}

func (s *server) channelAsk(w http.ResponseWriter, r *http.Request) {
	c, err := s.Channels.Authenticate(r.Context(), channels.KindAPI, bearer(r))
	if err != nil {
		s.channelUnauthorized(w)
		return
	}
	var in struct {
		Text    string `json:"text"`
		Session string `json:"session"`
		Wait    bool   `json:"wait"`
	}
	if err := s.decode(w, r, &in); err != nil {
		s.fail(w, err)
		return
	}
	if in.Session == "" {
		in.Session = "default"
	}
	if !sessionIDRe.MatchString(in.Session) {
		s.fail(w, errInvalid("session must be 1-64 letters, digits, - or _"))
		return
	}
	person := channels.Person(c.ID, in.Session)
	wait := time.Duration(0)
	if in.Wait {
		wait = channelWaitMax
	}
	out, _, ok := s.channelSend(w, r, c, person, "Canal: "+c.Name, in.Text, r.Header.Get("Idempotency-Key"), wait)
	if !ok {
		return
	}
	writeJSON(w, http.StatusAccepted, out)
}

func (s *server) channelTurn(w http.ResponseWriter, r *http.Request) {
	c, err := s.Channels.Authenticate(r.Context(), channels.KindAPI, bearer(r))
	if err != nil {
		s.channelUnauthorized(w)
		return
	}
	session := r.URL.Query().Get("session")
	if session == "" {
		session = "default"
	}
	if !sessionIDRe.MatchString(session) {
		s.fail(w, errInvalid("session must be 1-64 letters, digits, - or _"))
		return
	}
	s.channelTurnAnswer(w, r, c, channels.Person(c.ID, session))
}

// channelTurnAnswer reads the answer of a turn of THIS person's thread: the person is part of the key, so another session's turn
// is simply not found.
func (s *server) channelTurnAnswer(w http.ResponseWriter, r *http.Request, c channels.Channel, person string) {
	agent := r.URL.Query().Get("agent")
	if agent == "" || len(agent) > 120 {
		s.fail(w, errInvalid("agent is required"))
		return
	}
	rr := s.channelRequest(w, r, c, person)
	if rr == nil {
		return
	}
	// only agents of the channel's department can be read through it
	cands, err := s.channelCandidates(rr, c)
	if err != nil {
		s.fail(w, err)
		return
	}
	if !slices.ContainsFunc(cands, func(a application.EntryAgent) bool { return a.ID == agent }) {
		s.fail(w, notFound("turn", chi.URLParam(r, "turn")))
		return
	}
	text, ok := s.readAnswer(rr, agent, chi.URLParam(r, "turn"))
	if !ok {
		writeJSON(w, http.StatusOK, map[string]any{"status": "accepted"})
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"status": "answered", "answer": text})
}

// ---------------------------------------------------------------- inbound e-mail

const maxInboundMail = 2 << 20

func (s *server) channelEmail(w http.ResponseWriter, r *http.Request) {
	c, err := s.Channels.Authenticate(r.Context(), channels.KindEmail, chi.URLParam(r, "token"))
	if err != nil {
		s.channelUnauthorized(w)
		return
	}
	r.Body = http.MaxBytesReader(w, r.Body, maxInboundMail)
	raw, err := io.ReadAll(r.Body)
	if err != nil {
		codeErr(w, http.StatusRequestEntityTooLarge, "payload_too_large", "El correo es demasiado grande.")
		return
	}
	m, err := inboxes.ParseEmail("auto", r.Header.Get("Content-Type"), raw)
	if err != nil {
		codeErr(w, http.StatusBadRequest, "bad_payload", "No se pudo leer el correo recibido.")
		return
	}
	refuse := func(reason string) {
		if s.Rec != nil {
			s.Rec.Audit(application.WithOrg(r.Context(), c.OrgID), domain.AuditLog{Actor: "channel:" + c.ID, Action: "channel.email_refused",
				Entity: "entry_channel", EntityID: c.ID, Details: map[string]any{"reason": reason, "sender_domain": domainOf(m.From)}})
		}
		// 200: the provider must not retry a mail we decided not to serve
		writeJSON(w, http.StatusOK, map[string]any{"status": "refused", "reason": reason})
	}
	// 1. the mail must have been sent to THIS channel's secret department address (the webhook token alone is not enough)
	if !s.mailAddressedTo(r.Context(), c, m.To) {
		refuse("not_this_address")
		return
	}
	// 2. a forged sender is refused outright; with a sender list the provider must have PASSED SPF or DKIM
	if m.AuthFailed {
		refuse("authentication_failed")
		return
	}
	if len(c.AllowedSenders) > 0 && (!m.AuthPassed || !channels.SenderAllowed(c.AllowedSenders, m.From)) {
		refuse("sender_not_allowed")
		return
	}
	if m.From == "" {
		refuse("no_sender")
		return
	}
	key := ""
	if m.MessageID != "" {
		sum := sha256.Sum256([]byte(m.MessageID))
		key = "mail:" + hex.EncodeToString(sum[:16])
	}
	text := strings.TrimSpace(m.Subject + "\n\n" + m.Text)
	out, rr, ok := s.channelSend(w, r, c, channels.Person(c.ID, m.From), "Correo de "+m.From, text, key, 0)
	if !ok {
		return
	}
	// the answer goes back by e-mail ONLY to a sender the provider authenticated (never to a forgeable address)
	if out.Status == "accepted" && m.AuthPassed && s.ChannelMailer != nil {
		go s.mailAnswer(rr, c, out, m)
	}
	writeJSON(w, http.StatusAccepted, out)
}

func domainOf(addr string) string {
	if i := strings.LastIndex(addr, "@"); i >= 0 {
		return addr[i+1:]
	}
	return ""
}

// mailAddressedTo says whether one of the recipients is the secret address of this very channel.
func (s *server) mailAddressedTo(ctx context.Context, c channels.Channel, to string) bool {
	addrs, err := mail.ParseAddressList(to)
	var list []string
	if err == nil {
		for _, a := range addrs {
			list = append(list, a.Address)
		}
	} else {
		for _, p := range strings.FieldsFunc(to, func(r rune) bool { return r == ',' || r == ';' }) {
			list = append(list, strings.Trim(strings.TrimSpace(p), "<>"))
		}
	}
	for _, a := range list {
		local, ok := s.Channels.LocalPart(a)
		if !ok {
			continue
		}
		if got, err := s.Channels.AuthenticateAddress(ctx, local); err == nil && got.ID == c.ID && got.OrgID == c.OrgID {
			return true
		}
	}
	return false
}

func (s *server) mailAnswer(rr *http.Request, c channels.Channel, out channelAnswer, m inboxes.Mail) {
	ctx, cancel := context.WithTimeout(context.WithoutCancel(rr.Context()), 3*time.Minute)
	defer cancel()
	rr = rr.WithContext(ctx)
	text, ok := s.waitAnswer(rr, out.Agent, out.TurnID, 3*time.Minute)
	if !ok {
		return
	}
	subj := m.Subject
	if !strings.HasPrefix(strings.ToLower(subj), "re:") {
		subj = "Re: " + subj
	}
	if err := s.ChannelMailer.Send(ctx, mailer.Message{To: m.From, Subject: oneLineSubject(subj), Text: text}); err != nil && s.Log != nil {
		s.Log.Warn("channel e-mail reply failed", "channel", c.ID, "err", err)
	}
}

func oneLineSubject(s string) string {
	s = strings.NewReplacer("\r", " ", "\n", " ").Replace(s)
	if r := []rune(s); len(r) > 200 {
		s = string(r[:200])
	}
	return s
}

// ---------------------------------------------------------------- widget

// widgetCORS answers a browser call of the widget: the origin is echoed only when it is one of the channel's allowed origins.
func widgetCORS(w http.ResponseWriter, origin string) {
	h := w.Header()
	h.Set("Access-Control-Allow-Origin", origin)
	h.Set("Vary", "Origin")
	h.Set("Access-Control-Allow-Headers", "Content-Type, Authorization")
	h.Set("Access-Control-Allow-Methods", "GET,POST,OPTIONS")
}

// widgetPreflight cannot know the channel (a preflight carries no credential), so it allows the method and headers only; the real
// call is where origin, key and session are checked, and where Access-Control-Allow-Origin is granted.
func (s *server) widgetPreflight(w http.ResponseWriter, r *http.Request) {
	if o := r.Header.Get("Origin"); o != "" {
		widgetCORS(w, o)
		w.Header().Set("Access-Control-Max-Age", "600")
	}
	w.WriteHeader(http.StatusNoContent)
}

func (s *server) widgetSession(w http.ResponseWriter, r *http.Request) {
	var in struct {
		Key string `json:"key"`
	}
	if err := s.decode(w, r, &in); err != nil {
		s.fail(w, err)
		return
	}
	origin := r.Header.Get("Origin")
	tok, c, exp, err := s.Channels.OpenSession(r.Context(), in.Key, origin)
	switch {
	case errors.Is(err, channels.ErrOriginNotAllowed):
		codeErr(w, http.StatusForbidden, "origin_not_allowed", "Esta página no está autorizada para usar el asistente.")
		return
	case err != nil:
		s.channelUnauthorized(w)
		return
	}
	widgetCORS(w, origin)
	writeJSON(w, http.StatusOK, map[string]any{"session": tok, "expires_at": exp, "name": c.Name})
}

func (s *server) widgetAuth(w http.ResponseWriter, r *http.Request) (channels.Session, channels.Channel, bool) {
	origin := r.Header.Get("Origin")
	ss, c, err := s.Channels.VerifySession(r.Context(), bearer(r), origin)
	switch {
	case errors.Is(err, channels.ErrOriginNotAllowed):
		codeErr(w, http.StatusForbidden, "origin_not_allowed", "Esta página no está autorizada para usar el asistente.")
		return ss, c, false
	case err != nil:
		s.channelUnauthorized(w)
		return ss, c, false
	}
	widgetCORS(w, origin)
	return ss, c, true
}

func (s *server) widgetAsk(w http.ResponseWriter, r *http.Request) {
	ss, c, ok := s.widgetAuth(w, r)
	if !ok {
		return
	}
	var in struct {
		Text string `json:"text"`
	}
	if err := s.decode(w, r, &in); err != nil {
		s.fail(w, err)
		return
	}
	out, _, ok := s.channelSend(w, r, c, channels.Person(c.ID, ss.Visitor), "Intranet: "+c.Name, in.Text, r.Header.Get("Idempotency-Key"), 0)
	if !ok {
		return
	}
	writeJSON(w, http.StatusAccepted, out)
}

func (s *server) widgetTurn(w http.ResponseWriter, r *http.Request) {
	ss, c, ok := s.widgetAuth(w, r)
	if !ok {
		return
	}
	s.channelTurnAnswer(w, r, c, channels.Person(c.ID, ss.Visitor))
}

func (s *server) widgetJS(w http.ResponseWriter, r *http.Request) {
	w.Header().Set("Content-Type", "application/javascript; charset=utf-8")
	w.Header().Set("Cache-Control", "public, max-age=300")
	_, _ = fmt.Fprint(w, widgetScript)
}

// widgetScript is the whole widget: one script tag, no dependencies. It talks to the same host it was loaded from.
const widgetScript = `(function(){
var s=document.currentScript;if(!s)return;var key=s.getAttribute('data-key');if(!key)return;
var base=s.src.replace(/\/channel\/widget\.js.*$/,'');var es=(s.getAttribute('data-lang')||navigator.language||'es').slice(0,2)!=='en';
var T=es?{title:'Asistente',ph:'Escribe tu pregunta',send:'Enviar',wait:'Un momento…',err:'No pude responder ahora. Inténtalo de nuevo más tarde.',off:'Esta página no está autorizada para usar el asistente.'}:
{title:'Assistant',ph:'Type your question',send:'Send',wait:'One moment…',err:'I could not answer right now. Please try again later.',off:'This page is not allowed to use the assistant.'};
var tok=null,exp=0;
function post(p,b,t){return fetch(base+p,{method:'POST',headers:Object.assign({'Content-Type':'application/json'},t?{Authorization:'Bearer '+t}:{}),body:JSON.stringify(b)})}
function session(){if(tok&&Date.now()<exp-60000)return Promise.resolve(tok);
return post('/channel/widget/session',{key:key}).then(function(r){if(r.status===403)throw new Error('off');if(!r.ok)throw new Error('err');return r.json()}).then(function(j){tok=j.session;exp=Date.parse(j.expires_at);return tok})}
var st=document.createElement('style');st.textContent='.wfai-b{position:fixed;right:20px;bottom:20px;z-index:2147483000;font:14px "IBM Plex Sans",system-ui,sans-serif}.wfai-b button.o{background:#0A66C2;color:#fff;border:0;border-radius:10px;padding:12px 18px;cursor:pointer;font:inherit}.wfai-p{display:none;width:340px;height:460px;background:#fff;border:1px solid #d6dde6;border-radius:10px;box-shadow:0 8px 28px rgba(0,0,0,.15);flex-direction:column;overflow:hidden}.wfai-p h4{margin:0;padding:12px 14px;background:#0A66C2;color:#fff;font:inherit;font-weight:600}.wfai-m{flex:1;overflow:auto;padding:12px;display:flex;flex-direction:column;gap:8px}.wfai-m div{max-width:85%;padding:8px 10px;border-radius:10px;white-space:pre-wrap;word-wrap:break-word}.wfai-u{align-self:flex-end;background:#0A66C2;color:#fff}.wfai-a{align-self:flex-start;background:#eef2f7;color:#1b2430}.wfai-f{display:flex;gap:6px;padding:10px;border-top:1px solid #e3e8ef}.wfai-f input{flex:1;border:1px solid #c7d0dc;border-radius:8px;padding:8px;font:inherit}.wfai-f button{background:#0A66C2;color:#fff;border:0;border-radius:8px;padding:8px 12px;cursor:pointer;font:inherit}';document.head.appendChild(st);
var box=document.createElement('div');box.className='wfai-b';box.innerHTML='<div class="wfai-p"><h4></h4><div class="wfai-m"></div><form class="wfai-f"><input type="text" maxlength="4000"><button type="submit"></button></form></div><button class="o" type="button"></button>';
document.body.appendChild(box);var P=box.querySelector('.wfai-p'),M=box.querySelector('.wfai-m'),F=box.querySelector('form'),I=F.querySelector('input'),O=box.querySelector('button.o');
P.querySelector('h4').textContent=T.title;O.textContent=T.title;I.placeholder=T.ph;F.querySelector('button').textContent=T.send;
O.onclick=function(){P.style.display=P.style.display==='flex'?'none':'flex';if(P.style.display==='flex')I.focus()};
function add(c,t){var d=document.createElement('div');d.className=c;d.textContent=t;M.appendChild(d);M.scrollTop=M.scrollHeight;return d}
function poll(t,turn,agent,node,n){fetch(base+'/channel/widget/turns/'+encodeURIComponent(turn)+'?agent='+encodeURIComponent(agent),{headers:{Authorization:'Bearer '+t}}).then(function(r){return r.json()}).then(function(j){
if(j.status==='answered'){node.textContent=j.answer;M.scrollTop=M.scrollHeight}else if(n>90){node.textContent=T.err}else{setTimeout(function(){poll(t,turn,agent,node,n+1)},1500)}}).catch(function(){node.textContent=T.err})}
F.onsubmit=function(e){e.preventDefault();var q=I.value.trim();if(!q)return;I.value='';add('wfai-u',q);var node=add('wfai-a',T.wait);
session().then(function(t){return post('/channel/widget/ask',{text:q},t).then(function(r){if(!r.ok)throw new Error('err');return r.json()}).then(function(j){
if(j.status==='no_agent'){node.textContent=j.message||T.err}else{poll(t,j.turn_id,j.agent,node,0)}})}).catch(function(x){node.textContent=(x&&x.message==='off')?T.off:T.err})};
})();`
