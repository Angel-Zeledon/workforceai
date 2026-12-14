package m365

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"log/slog"
	"net/http"
	"regexp"
	"slices"
	"strings"
	"time"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/policy"
)

// Member is a platform user of the organization with the role they hold NOW.
type Member struct {
	UserID string
	Email  string
	Name   string
	Role   string
}

// Directory resolves platform users. Both return ErrNotFound when the person is not (or no longer) a member of org, or the
// account cannot act (for example an expired trial).
type Directory interface {
	Member(ctx context.Context, org, userID string) (Member, error)
	// MemberByVerifiedEmail finds the member whose e-mail is this one AND was verified on the platform.
	MemberByVerifiedEmail(ctx context.Context, org, email string) (Member, error)
}

// Answer is the result of a question put to the assistant.
type Answer struct {
	Status    string // answered | accepted | no_agent | refused
	TurnID    string
	Agent     string
	AgentName string
	Text      string
	Message   string // when refused: what to tell the person (already worded, Spanish: Teams answers with it)
	Code      string // when refused: why, as a code ("person_quota_reached", "agent_retired", "agent_not_usable", "other"): the add-in words it itself
	RequestID string // the request of a task turn: the trace
	Sources   []string
}

// Assistant is the router of /asistente run as a person. internal/api implements it: the same routing, "may this person use
// this agent", budgets, quotas, DLP and audit as that person's own chat, restricted to the departments allowed.
type Assistant interface {
	// Ask posts text as who and waits up to wait for the answer. offices (departments enabled for Microsoft 365) limits the
	// agents considered; empty = all of them. host says where it comes from ("teams", "word", ...) for the audit.
	Ask(ctx context.Context, org string, who Member, text, host string, offices []string, key string, wait time.Duration) (Answer, error)
	// Poll reads the answer of a turn that was accepted earlier ("" Status = not there yet).
	Poll(ctx context.Context, org string, who Member, agent, turn string) (Answer, error)
}

// Approvals is what Teams needs from the approvals of the app. Decide applies exactly the rules of POST /approvals/{id}/decision
// for that member.
type Approvals interface {
	Get(ctx context.Context, org, id string) (domain.Approval, error)
	Pending(ctx context.Context, org string) ([]domain.Approval, error)
	Decide(ctx context.Context, org, id, decision, note string, by Member) (domain.Approval, error)
	Policy() application.ApproverPolicy
}

// Outcomes of a card press (audited).
const (
	OutApproved  = "approved"
	OutRejected  = "rejected"
	OutPartial   = "partial"
	OutBadSig    = "bad_signature"
	OutReplay    = "replay"
	OutUnknown   = "unknown_user"
	OutNotMember = "not_member"
	OutForbidden = "forbidden"
	OutSelf      = "self_approval"
	OutRole      = "role_too_low"
	OutAlready   = "already_approved_by_you"
	OutNotPend   = "not_pending"
	OutKill      = "kill_switch"
	OutReadOnly  = "read_only"
	OutNeedsApp  = "needs_app"
	OutNotFound  = "not_found"
	OutFailed    = "failed"
)

// Service is the Microsoft 365 entry of one deployment.
type Service struct {
	Store     Store
	Verifier  *Verifier
	Connector *Connector
	Directory Directory
	Assistant Assistant
	Approvals Approvals
	// CardKey signs the buttons of approval cards.
	CardKey []byte
	// Controls returns the kill-switch level ("" / "none" = off) and whether the organization is in read-only mode.
	Controls func(ctx context.Context, org string) (kill string, readOnly bool)
	// AgentName turns an agent id into a name.
	AgentName func(ctx context.Context, org, id string) string
	Audit     func(ctx context.Context, org string, e domain.AuditLog)
	// OrgName gives the display name of an organization (the name of its Teams app).
	OrgName func(ctx context.Context, org string) string
	// AppURL is where the app lives (links of the cards).
	AppURL string
	Log    *slog.Logger
	Now    func() time.Time
	// Go runs background work (default: a goroutine). Tests run it inline.
	Go func(func())
	// AnswerWait is how long the bot waits for an agent before giving up (default 4 minutes).
	AnswerWait time.Duration
}

func (s *Service) now() time.Time {
	if s.Now != nil {
		return s.Now().UTC()
	}
	return time.Now().UTC()
}

func (s *Service) log() *slog.Logger {
	if s.Log != nil {
		return s.Log
	}
	return slog.Default()
}

func (s *Service) spawn(fn func()) {
	run := func() {
		defer func() {
			if r := recover(); r != nil {
				s.log().Error("m365: panic", "panic", r)
			}
		}()
		fn()
	}
	if s.Go != nil {
		s.Go(run)
		return
	}
	go run()
}

// AuditEvent writes an audit entry of an organization from outside the package (the public callback of the proof has no session).
func (s *Service) AuditEvent(ctx context.Context, org string, e domain.AuditLog) {
	s.audit(ctx, org, e)
}

func (s *Service) audit(ctx context.Context, org string, e domain.AuditLog) {
	if s.Audit != nil {
		s.Audit(ctx, org, e)
	}
}

// ---- identity ----

// Identity is who a Microsoft caller is on the platform.
type Identity struct {
	Record Record
	Member Member
	Method string // "link" | "email"
}

// Errors of identification (the API words them).
var (
	ErrNotBound  = errors.New("m365: the tenant is not bound to an organization, or Microsoft 365 is off")
	ErrNoAccount = errors.New("m365: no platform account for that Microsoft user")
	ErrNotMember = errors.New("m365: the account cannot act")
)

// Identify maps a Microsoft caller (the tenant that signed the call, the Entra object id and, when known, the e-mail Microsoft
// asserts) to the platform person. The tenant decides the organization; nothing else can.
func (s *Service) Identify(ctx context.Context, tenant, oid, email string, roster func(ctx context.Context) (string, error)) (Identity, error) {
	tenant, oid = strings.ToLower(strings.TrimSpace(tenant)), strings.ToLower(strings.TrimSpace(oid))
	if tenant == "" || oid == "" {
		return Identity{}, ErrNotBound
	}
	rec, ok, err := s.Store.ByTenant(ctx, tenant)
	if err != nil {
		return Identity{}, err
	}
	if !ok || !rec.Enabled || !rec.Verified || !strings.EqualFold(rec.TenantID, tenant) {
		return Identity{}, ErrNotBound
	}
	if s.Directory == nil {
		return Identity{}, ErrNoAccount // accounts off: nobody can be mapped
	}
	if uid, ok, err := s.Store.GetLink(ctx, rec.OrgID, tenant, oid); err != nil {
		return Identity{}, err
	} else if ok {
		m, err := s.Directory.Member(ctx, rec.OrgID, uid)
		if err != nil {
			if errors.Is(err, ErrNotFound) {
				return Identity{Record: rec}, ErrNotMember
			}
			return Identity{}, err
		}
		return Identity{Record: rec, Member: m, Method: "link"}, nil
	}
	if email == "" && roster != nil {
		if email, err = roster(ctx); err != nil {
			return Identity{Record: rec}, fmt.Errorf("%w: %v", ErrNoAccount, err)
		}
	}
	email = strings.ToLower(strings.TrimSpace(email))
	if email == "" || !strings.Contains(email, "@") {
		return Identity{Record: rec}, ErrNoAccount
	}
	m, err := s.Directory.MemberByVerifiedEmail(ctx, rec.OrgID, email)
	if err != nil {
		if errors.Is(err, ErrNotFound) {
			return Identity{Record: rec, Member: Member{Email: email}}, ErrNoAccount
		}
		return Identity{}, err
	}
	if err := s.Store.PutLink(ctx, rec.OrgID, tenant, oid, m.UserID); err != nil {
		return Identity{}, err
	}
	return Identity{Record: rec, Member: m, Method: "email"}, nil
}

// ---- Teams ----

// Activity is the part of a Bot Framework activity this bot reads.
type Activity struct {
	Type       string         `json:"type"`
	ID         string         `json:"id"`
	ServiceURL string         `json:"serviceUrl"`
	Text       string         `json:"text"`
	ReplyToID  string         `json:"replyToId"`
	Value      map[string]any `json:"value"`
	Locale     string         `json:"locale"`
	From       struct {
		ID          string `json:"id"`
		Name        string `json:"name"`
		AADObjectID string `json:"aadObjectId"`
	} `json:"from"`
	Recipient struct {
		ID string `json:"id"`
	} `json:"recipient"`
	Conversation struct {
		ID               string `json:"id"`
		ConversationType string `json:"conversationType"`
		TenantID         string `json:"tenantId"`
	} `json:"conversation"`
	ChannelData struct {
		Tenant struct {
			ID string `json:"id"`
		} `json:"tenant"`
	} `json:"channelData"`
	MembersAdded []struct {
		ID string `json:"id"`
	} `json:"membersAdded"`
}

var atTag = regexp.MustCompile(`(?is)<at>.*?</at>`)

// CleanText removes the mention of the bot and the markup Teams adds.
func CleanText(s string) string {
	s = atTag.ReplaceAllString(s, " ")
	s = strings.NewReplacer("&nbsp;", " ", "&amp;", "&", "&lt;", "<", "&gt;", ">", "&quot;", `"`).Replace(s)
	return strings.TrimSpace(strings.Join(strings.Fields(s), " "))
}

func (a Activity) tenant() string {
	t, c := strings.ToLower(a.ChannelData.Tenant.ID), strings.ToLower(a.Conversation.TenantID)
	if t != "" && c != "" && t != c {
		return "" // two different tenants in one activity: nothing can be trusted
	}
	return firstNonEmpty(t, c)
}

func (a Activity) personal() bool {
	return strings.EqualFold(a.Conversation.ConversationType, "personal")
}

// HandleActivity processes one POST of the Bot Framework. It returns the HTTP status to answer; every reply to the person goes
// out through the connector.
func (s *Service) HandleActivity(ctx context.Context, authorization string, body []byte) int {
	var a Activity
	if err := json.Unmarshal(body, &a); err != nil || a.ServiceURL == "" || a.Conversation.ID == "" {
		return http.StatusBadRequest
	}
	if s.Verifier == nil || s.Verifier.BotToken(ctx, authorization, a.ServiceURL) != nil {
		return http.StatusUnauthorized
	}
	if _, err := s.Connector.CheckServiceURL(a.ServiceURL); err != nil {
		return http.StatusBadRequest
	}
	tenant := a.tenant()
	if tenant == "" {
		return http.StatusForbidden
	}
	reply := func(act map[string]any) {
		c, cancel := context.WithTimeout(context.WithoutCancel(ctx), 20*time.Second)
		defer cancel()
		if _, err := s.Connector.Send(c, a.ServiceURL, a.Conversation.ID, "", act); err != nil {
			s.log().Warn("m365: reply", "err", err)
		}
	}
	switch a.Type {
	case "message", "conversationUpdate":
	default:
		return http.StatusOK
	}
	if a.Type == "conversationUpdate" {
		for _, m := range a.MembersAdded {
			if m.ID == a.Recipient.ID && a.personal() { // the bot was just installed for this person
				rec, ok, _ := s.Store.ByTenant(ctx, tenant)
				loc := "es"
				if ok {
					loc = rec.Locale
				}
				reply(Plain(tr(loc, "help")))
			}
		}
		return http.StatusOK
	}
	id, err := s.Identify(ctx, tenant, a.From.AADObjectID, "", func(c context.Context) (string, error) {
		r, err := s.Connector.Member(c, a.ServiceURL, a.Conversation.ID, a.From.ID)
		if err != nil {
			return "", err
		}
		return firstNonEmpty(r.Email, r.UPN), nil
	})
	loc := firstNonEmpty(id.Record.Locale, "es")
	switch {
	case errors.Is(err, ErrNotBound):
		reply(Plain(tr("es", "notConnected")))
		return http.StatusOK
	case errors.Is(err, ErrNoAccount):
		reply(Plain(fmt.Sprintf(tr(loc, "noAccount"), firstNonEmpty(id.Member.Email, "—"))))
		return http.StatusOK
	case errors.Is(err, ErrNotMember):
		reply(Plain(tr(loc, "notMember")))
		return http.StatusOK
	case err != nil:
		s.log().Warn("m365: identify", "err", err)
		reply(Plain(tr(loc, "failed")))
		return http.StatusOK
	}
	org := id.Record.OrgID
	// a retried delivery of the same activity is answered once
	if a.ID != "" {
		if first, err := s.Store.Claim(ctx, org, "act:"+a.ID); err == nil && !first {
			return http.StatusOK
		}
	}
	if a.personal() { // where to write to this person later (approval cards)
		_ = s.Store.PutRef(ctx, Ref{OrgID: org, UserID: id.Member.UserID, Conversation: a.Conversation.ID, ServiceURL: a.ServiceURL})
	}
	if a.Value != nil && fmt.Sprint(a.Value["m365"]) == "decide" {
		s.press(ctx, a, id, reply)
		return http.StatusOK
	}
	txt := CleanText(a.Text)
	switch strings.ToLower(strings.TrimRight(txt, " ?!.")) {
	case "", "ayuda", "help", "ajuda":
		reply(Plain(tr(loc, "help")))
		return http.StatusOK
	case "pendientes", "pending", "pendentes":
		s.listPending(ctx, a, id, reply)
		return http.StatusOK
	}
	reply(map[string]any{"type": "typing"})
	s.spawn(func() { s.ask(ctx, a, id, txt, reply) })
	return http.StatusOK
}

func (s *Service) ask(ctx context.Context, a Activity, id Identity, txt string, reply func(map[string]any)) {
	loc, org := firstNonEmpty(id.Record.Locale, "es"), id.Record.OrgID
	wait := s.AnswerWait
	if wait <= 0 {
		wait = 4 * time.Minute
	}
	c, cancel := context.WithTimeout(context.WithoutCancel(ctx), wait+30*time.Second)
	defer cancel()
	ans, err := s.Assistant.Ask(c, org, id.Member, txt, "teams", id.Record.Offices, a.ID, wait)
	if err != nil {
		s.log().Warn("m365: ask", "org", org, "err", err)
		reply(Plain(tr(loc, "failed")))
		return
	}
	switch ans.Status {
	case "answered":
		reply(AnswerCard(loc, AnswerView{Agent: firstNonEmpty(ans.AgentName, ans.Agent), Text: ans.Text, Sources: ans.Sources,
			TraceURL: s.traceURL(ans.RequestID), OpenURL: s.AppURL + "/asistente", Group: !a.personal()}))
	case "no_agent":
		reply(Plain(tr(loc, "noAgent")))
	case "refused":
		reply(Plain(firstNonEmpty(ans.Message, tr(loc, "failed"))))
	default:
		reply(Plain(tr(loc, "working")))
	}
}

func (s *Service) traceURL(request string) string {
	if request == "" || s.AppURL == "" {
		return ""
	}
	return s.AppURL + "/trazas?request=" + request
}

func (s *Service) openURL(approval string) string {
	if s.AppURL == "" {
		return ""
	}
	return s.AppURL + "/approvals?id=" + approval
}

// ---- approvals ----

func (s *Service) agentOf(ctx context.Context, org string, ap domain.Approval) string {
	if s.AgentName != nil {
		if n := s.AgentName(ctx, org, ap.AgentID); n != "" {
			return n
		}
	}
	return ap.AgentID
}

func canDecide(role string) bool { return auth.Role(role).Has(auth.PermApprovalsDecide) }

func needsApp(rec Record, ap domain.Approval) bool {
	if strings.Contains(strings.ToLower(ap.Action), "code.run") || strings.EqualFold(ap.Tool, application.CodeToolName) {
		return true
	}
	if !rec.HighRiskInApp {
		return false
	}
	switch strings.ToLower(strings.TrimSpace(ap.Risk)) {
	case "high", "critical":
		return true
	}
	return false
}

func (s *Service) sees(ctx context.Context, org, userID string, ap domain.Approval) bool {
	p := s.Approvals.Policy()
	if p == nil {
		return true
	}
	return p.Sees(ctx, org, userID, ap)
}

func (s *Service) responsible(ctx context.Context, org, userID string, ap domain.Approval) bool {
	p := s.Approvals.Policy()
	if p == nil || userID == "" {
		return false
	}
	return slices.Contains(p.Approvers(ctx, org, ap), userID)
}

func (s *Service) listPending(ctx context.Context, a Activity, id Identity, reply func(map[string]any)) {
	loc, org := firstNonEmpty(id.Record.Locale, "es"), id.Record.OrgID
	if !a.personal() {
		reply(Plain(tr(loc, "privateOnly")))
		return
	}
	aps, err := s.Approvals.Pending(ctx, org)
	if err != nil {
		reply(Plain(tr(loc, "failed")))
		return
	}
	n := 0
	for _, ap := range aps {
		if n >= 5 || !s.sees(ctx, org, id.Member.UserID, ap) {
			continue
		}
		if !canDecide(id.Member.Role) && !s.responsible(ctx, org, id.Member.UserID, ap) {
			continue
		}
		if n == 0 {
			reply(Plain(tr(loc, "pendingHead")))
		}
		n++
		reply(ApprovalCard(loc, org, s.CardKey, s.now(), ApprovalView{Approval: ap, Agent: s.agentOf(ctx, org, ap), OpenURL: s.openURL(ap.ID), NeedsApp: needsApp(id.Record, ap)}))
	}
	if n == 0 {
		reply(Plain(tr(loc, "pendingNone")))
	}
}

// press applies one press of Aprobar / Rechazar. Every path ends in an audited outcome.
func (s *Service) press(ctx context.Context, a Activity, id Identity, reply func(map[string]any)) {
	loc, org := firstNonEmpty(id.Record.Locale, "es"), id.Record.OrgID
	verb, _ := a.Value["v"].(string)
	approvalID, _ := a.Value["a"].(string)
	sig, _ := a.Value["s"].(string)
	reason, _ := a.Value["reason"].(string)
	reason = oneLine(reason, 300)
	outcome := OutFailed
	var closed *domain.Approval
	defer func() {
		s.audit(ctx, org, domain.AuditLog{Actor: id.Member.UserID, Action: "channel.teams.decision", Entity: "approval", EntityID: approvalID,
			Details: map[string]any{"channel": "teams", "decision": verb, "outcome": outcome, "identity": id.Method}})
	}()
	say := func(key string, args ...any) {
		t := tr(loc, key)
		if len(args) > 0 {
			t = fmt.Sprintf(t, args...)
		}
		reply(Plain(t))
	}
	if !CheckCardSig(s.CardKey, org, approvalID, verb, parseExp(a.Value["e"]), sig, s.now()) {
		outcome = OutBadSig // forged, edited, made for another organization or expired
		say("rExpired")
		return
	}
	if first, err := s.Store.Claim(ctx, org, "dec:"+a.ID); err == nil && !first {
		outcome = OutReplay
		return
	}
	ap, err := s.Approvals.Get(ctx, org, approvalID)
	hidden := err != nil || !s.sees(ctx, org, id.Member.UserID, ap)
	if !canDecide(id.Member.Role) && (hidden || !s.responsible(ctx, org, id.Member.UserID, ap)) {
		outcome = OutForbidden
		say("rForbidden")
		return
	}
	if hidden {
		outcome = OutNotFound
		say("rNotFound")
		return
	}
	if ap.Status != domain.ApprovalPending {
		outcome = OutNotPend
		s.closeCard(ctx, a, loc, org, ap, id, tr(loc, "stClosed"))
		return
	}
	if verb == "approve" {
		if s.Controls != nil {
			if kill, ro := s.Controls(ctx, org); kill != "" && kill != "none" {
				outcome = OutKill
				say("rKill")
				return
			} else if ro {
				outcome = OutReadOnly
				say("rReadOnly")
				return
			}
		}
		if needsApp(id.Record, ap) {
			outcome = OutNeedsApp
			say("needsApp")
			return
		}
	}
	note := "decided from Teams"
	if reason != "" {
		note += ": " + reason
	}
	out, err := s.Approvals.Decide(ctx, org, approvalID, verb, note, id.Member)
	if err != nil {
		switch {
		case errors.Is(err, domain.ErrForbidden):
			switch {
			case policy.RoleRank(id.Member.Role) < policy.RoleRank(ap.RequiredRole):
				outcome = OutRole
				say("rRole")
			case ap.NoSelfApproval && ap.RequestedBy != "" && ap.RequestedBy == id.Member.UserID:
				outcome = OutSelf
				say("rSelf")
			default:
				outcome = OutForbidden
				say("rForbidden")
			}
		case errors.Is(err, domain.ErrConflict):
			for _, d := range ap.Decisions {
				if d.By == id.Member.UserID {
					outcome = OutAlready
					say("rAlready")
					return
				}
			}
			outcome = OutNotPend
			if cur, gerr := s.Approvals.Get(ctx, org, approvalID); gerr == nil {
				s.closeCard(ctx, a, loc, org, cur, id, tr(loc, "stClosed"))
			}
		default:
			s.log().Warn("m365: decide", "org", org, "approval", approvalID, "err", err)
			say("failed")
		}
		return
	}
	closed = &out
	var status string
	switch out.Status {
	case domain.ApprovalApproved:
		outcome, status = OutApproved, fmt.Sprintf(tr(loc, "stApproved"), id.Member.Name)
	case domain.ApprovalRejected:
		outcome, status = OutRejected, fmt.Sprintf(tr(loc, "stRejected"), id.Member.Name)
	default:
		outcome, status = OutPartial, fmt.Sprintf(tr(loc, "stPartial"), len(out.Decisions), max(out.RequiredApprovals, 1))
	}
	_ = closed
	s.closeCard(ctx, a, loc, org, out, id, status)
}

// closeCard replaces the card that was pressed by the closed one (no buttons), or writes it when it cannot be replaced.
func (s *Service) closeCard(ctx context.Context, a Activity, loc, org string, ap domain.Approval, id Identity, status string) {
	cc := ApprovalCard(loc, org, s.CardKey, s.now(), ApprovalView{Approval: ap, Agent: s.agentOf(ctx, org, ap), OpenURL: s.openURL(ap.ID), Status: status})
	c, cancel := context.WithTimeout(context.WithoutCancel(ctx), 20*time.Second)
	defer cancel()
	if a.ReplyToID != "" {
		if err := s.Connector.Update(c, a.ServiceURL, a.Conversation.ID, a.ReplyToID, cc); err == nil {
			return
		}
	}
	_, _ = s.Connector.Send(c, a.ServiceURL, a.Conversation.ID, "", cc)
}

// NotifyApproval writes the approval, as a card with buttons, to the people who decide it and have talked to the bot (a
// conversation to write into). Only people who may see and decide it, never the person who asked when the rule forbids it.
func (s *Service) NotifyApproval(ctx context.Context, org string, ap domain.Approval) {
	rec, ok, err := s.Store.GetByOrg(ctx, org)
	if err != nil || !ok || !rec.Enabled || !rec.Verified || s.Approvals == nil || s.Directory == nil {
		return
	}
	p := s.Approvals.Policy()
	if p == nil {
		return // without the office rule nobody can be told apart: the e-mail and the app carry it
	}
	for _, uid := range p.Approvers(ctx, org, ap) {
		if ap.NoSelfApproval && uid == ap.RequestedBy {
			continue
		}
		ref, ok, err := s.Store.GetRef(ctx, org, uid)
		if err != nil || !ok {
			continue
		}
		m, err := s.Directory.Member(ctx, org, uid)
		if err != nil || !p.Sees(ctx, org, uid, ap) {
			continue
		}
		card := ApprovalCard(rec.Locale, org, s.CardKey, s.now(), ApprovalView{Approval: ap, Agent: s.agentOf(ctx, org, ap), OpenURL: s.openURL(ap.ID), NeedsApp: needsApp(rec, ap)})
		c, cancel := context.WithTimeout(context.WithoutCancel(ctx), 20*time.Second)
		if _, err := s.Connector.Send(c, ref.ServiceURL, ref.Conversation, "", card); err != nil {
			s.log().Warn("m365: notify approval", "org", org, "user", m.UserID, "err", err)
		}
		cancel()
	}
}
