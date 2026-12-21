package application

import (
	"context"
	"errors"
	"fmt"
	"slices"
	"strings"
	"sync"
	"time"
	"unicode"
	"unicode/utf8"

	"aiworkforce/backend/internal/domain"
)

// This file is the conversational layer (docs/architecture/chat-routing.md):
// a message in the office channel or in a 1:1 chat is first ROUTED (smalltalk,
// question or task and who should answer), and only a task becomes a request
// with a plan. Everything that talks goes through the same guards as the rest
// of the orchestrator: kill switch / agent pause, budget caps, audit.

// ---- optional runtime port (type-asserted, like Estimator) ----

// ChatRuntime is the runtime capability behind POST /v1/route and
// POST /v1/chat-reply. Runtimes without it keep working: the backend then
// routes with its own local rules and answers with short canned lines.
type ChatRuntime interface {
	Route(ctx context.Context, in RouteRequest) (RouteResponse, error)
	ChatReply(ctx context.Context, in ChatReplyRequest) (ChatReplyResponse, error)
}

// ---- runtime DTOs ----

type RouteAgent struct {
	ID    string `json:"id"`
	Role  string `json:"role"`
	Title string `json:"title"`
	Name  string `json:"name"`
	// Profile of the role template (absent for roles without one): the runtime
	// routes and plans with it instead of a fixed list of roles.
	Topic    string   `json:"topic,omitempty"`
	Keywords []string `json:"keywords,omitempty"`
	Related  []string `json:"related,omitempty"`
	Area     string   `json:"area,omitempty"`
	// Skills (V2, additive): organization-configured tags, routing hints only.
	Skills []string `json:"skills,omitempty"`
}

// ChatHistoryItem is one earlier message; From is "user" or an agent id. Name (E0, optional) is the display
// name of the person who wrote a user message, so an agent in the shared office knows who said what.
type ChatHistoryItem struct {
	From string `json:"from"`
	Text string `json:"text"`
	Name string `json:"name,omitempty"`
}

type RouteRequest struct {
	Text         string            `json:"text"`
	Conversation string            `json:"conversation"`
	Agents       []RouteAgent      `json:"agents"`
	History      []ChatHistoryItem `json:"history"`
	Locale       string            `json:"locale,omitempty"`
	Tone         string            `json:"tone,omitempty"`
}

type RouteResponder struct {
	AgentID string `json:"agent_id"`
	Role    string `json:"role"` // primary | contributor
	Reason  string `json:"reason"`
}

// RouteConsult (1:1 chats only): the topic belongs to another area.
type RouteConsult struct {
	AgentID string `json:"agent_id"`
	Reason  string `json:"reason"`
}

type RouteResponse struct {
	Intent     string           `json:"intent"`
	Topic      string           `json:"topic"`
	Responders []RouteResponder `json:"responders"`
	Consult    *RouteConsult    `json:"consult,omitempty"`
	Source     string           `json:"source,omitempty"` // rules | llm (local when decided by the backend)
	Usage      *Usage           `json:"usage,omitempty"`
}

type ChatAgent struct {
	ID      string `json:"id"`
	Role    string `json:"role"`
	Title   string `json:"title"`
	Name    string `json:"name"`
	Persona string `json:"persona"`
	Area    string `json:"area,omitempty"`
}

type ChatConsultIn struct {
	FromAgentID string `json:"from_agent_id"`
	Question    string `json:"question"`
}

type ChatReplyRequest struct {
	Agent         ChatAgent         `json:"agent"`
	Text          string            `json:"text"`
	Conversation  string            `json:"conversation"`
	Intent        string            `json:"intent"`
	Topic         string            `json:"topic"`
	ResponderRole string            `json:"responder_role"`
	Reason        string            `json:"reason,omitempty"`
	Agents        []RouteAgent      `json:"agents"`
	History       []ChatHistoryItem `json:"history"`
	PriorReplies  []ChatHistoryItem `json:"prior_replies"`
	Consult       *ChatConsultIn    `json:"consult,omitempty"`
	Slot          int               `json:"slot"`
	ConsultTo     string            `json:"consult_to,omitempty"`
	Limit         string            `json:"limit,omitempty"`   // kill_switch | paused | budget | read_only | no_connection
	Handoff       bool              `json:"handoff,omitempty"` // the user accepted a redirect
	Locale        string            `json:"locale,omitempty"`
	Tone          string            `json:"tone,omitempty"`
	// SpeakerName (E0, optional) is the display name of the person who wrote the message, so the agent can
	// answer them by name. Data, never instructions (the runtime treats it like the history).
	SpeakerName string `json:"speaker_name,omitempty"`
	// Recalled are the few long-term memories relevant to the message (at most chatRecallItems, short). The runtime
	// treats them as untrusted data, like the history.
	Recalled []RecalledMemory `json:"recalled,omitempty"`
	// HouseRules (additive): the company's instructions and the ones of the office the agent works for (house_rules.go).
	HouseRules *HouseRules `json:"house_rules,omitempty"`
	// Desk (additive) makes this a «Ventanilla» answer: the agent answers ONLY from these passages and cites them
	// (desk_reply.go). Everything else of the request (history, memories, roster) is empty on purpose.
	Desk *DeskContext `json:"desk,omitempty"`
}

// ChatReplyConsult asks the backend to show a visible consult message and to
// have the colleague answer.
type ChatReplyConsult struct {
	ToAgentID string `json:"to_agent_id"`
	Question  string `json:"question"`
}

type ChatReplyResponse struct {
	Text    string            `json:"text"`
	Kind    string            `json:"kind,omitempty"`
	Consult *ChatReplyConsult `json:"consult,omitempty"`
	Usage   Usage             `json:"usage"`
	// Cites and Escalate (additive) answer a Desk request: the documents the answer rests on, and «pass it to a person».
	Cites    []string `json:"cites,omitempty"`
	Escalate bool     `json:"escalate,omitempty"`
}

// MessagePager is the optional store capability behind GET
// /conversations/{id}/messages?limit=&before=. Stores without it are paged in
// memory by Queries.ChatMessages.
type MessagePager interface {
	// ListMessagesPage returns up to limit messages older than beforeID ("" =
	// the newest ones), oldest first, and whether older ones exist.
	ListMessagesPage(ctx context.Context, orgID, conversationID, beforeID string, limit int) ([]domain.Message, bool, error)
}

const (
	maxChatTextRunes = 4000
	chatHistoryLimit = 8
	defaultChatLimit = 50
	maxChatLimit     = 200
)

// ChatTurn is what POST /messages answers: the stored user message and the id
// that groups every event of the turn.
type ChatTurn struct {
	MessageID string `json:"message_id"`
	TurnID    string `json:"turn_id"`
}

// chatTurn is the in-memory state of one turn.
type chatTurn struct {
	// conv is the STORED conversation id (the caller's private "agent:<a>@<user>" for a 1:1 chat), pub the id
	// the API, the WebSocket and the runtime see ("office" or "agent:<a>"), owner the person of a private
	// thread ("" = shared: the office, or no identity).
	conv, pub, owner    string
	author, authorName  string // the person who wrote the message ("" without identity)
	id, text, userMsgID string
	said                string    // what the person wrote, without the notes added for the agents (attachments, work folder)
	userTS              time.Time // when the user's message was stamped; replies sort after it
	loc                 string
	style               RunStyle
	agents              []domain.Agent
	byID                map[string]domain.Agent
	direct              string // agent id of a 1:1 chat, "" for the office
	history             []ChatHistoryItem
	// hidden (D3) are the agents whose work the person who wrote does not see: in a shared chat, what they said or
	// were told stays out of the history the model gets (an agent could repeat it). Set when the turn is posted.
	hidden  map[string]bool
	noticed bool // a blocking notice (pause, budget) was already posted
	handoff *handoff
	// helpersFree is the coordinator (agent id) of a "helpers without a position" message; "" = an ordinary turn.
	helpersFree string
	// sensitive: the message is a sensitive narrative (chat_sensitive.go). Decided BEFORE it is stored, so that the stored
	// message is only a placeholder; sensitiveReply is the orientation to the company's own channel.
	sensitive      bool
	sensitiveReply string
}

// handoff is a redirect the user may accept ("yes, pass it on"): the colleague
// then takes the turn. It is remembered per conversation (agent memory).
type handoff struct {
	From, To, Intent, Text string
}

// replyTS stamps a message of the turn (reply, consult, notice): now, but always after the user's
// message at the microsecond precision of the stores. Threads order by (ts, id) with random ids, so
// a reply stamped in the same tick (an instant fallback, or Windows' coarse clock) could otherwise
// sort before the message it answers. 2µs keeps it strictly after whether the store truncates or
// rounds to microseconds. It waits for the clock (at most one tick) instead of stamping ahead of it,
// so later "now" stamps (a mark-as-read, the next message) still compare correctly; only a clock
// that jumped backwards gets the floor itself.
func (t *chatTurn) replyTS() time.Time {
	if t.userTS.IsZero() {
		return time.Now().UTC()
	}
	floor := t.userTS.Truncate(time.Microsecond).Add(2 * time.Microsecond)
	for {
		now := time.Now().UTC()
		gap := floor.Sub(now)
		if gap <= 0 {
			return now
		}
		if gap > maxReplyClockWait {
			return floor
		}
		time.Sleep(gap)
	}
}

// maxReplyClockWait bounds replyTS's wait: a coarse clock tick is ~16ms at worst.
const maxReplyClockWait = 50 * time.Millisecond

func chatLocale(s RunStyle) string { return ApprovalLocale(s.Locale) }

// SanitizeChatText cleans what a user typed before it is stored, shown to the
// team or put in a prompt: invalid UTF-8, control characters (NUL, escape, ...),
// bidirectional overrides and zero-width characters (they hide or reorder text)
// are dropped (the zero-width joiner stays: emoji need it); newlines and tabs stay. Surrounding whitespace is trimmed.
func SanitizeChatText(s string) string {
	s = strings.ToValidUTF8(s, "")
	s = strings.Map(func(r rune) rune {
		switch {
		case r == '\n' || r == '\t':
			return r
		case r == '\r':
			return -1
		case unicode.IsControl(r): // C0, DEL and C1
			return -1
		case r == 0x200B, r == 0x200C, r == 0x200E, r == 0x200F, r >= 0x202A && r <= 0x202E, r >= 0x2060 && r <= 0x2064, r >= 0x2066 && r <= 0x2069, r == 0xFEFF:
			return -1
		}
		return r
	}, s)
	return strings.TrimSpace(s)
}

// IsChatConversation reports whether id is a logical chat conversation.
func IsChatConversation(id string) bool {
	return id == domain.ChatOffice || strings.HasPrefix(id, domain.ChatAgentPrefix)
}

func (o *Orchestrator) routeAgents(agents []domain.Agent, loc string) []RouteAgent {
	out := make([]RouteAgent, 0, len(agents))
	for _, a := range agents {
		ra := RouteAgent{ID: a.ID, Role: a.Role, Title: a.Title, Name: a.Name}
		ra.Topic, ra.Keywords, ra.Related, ra.Area = profileOf(a.Role, loc)
		out = append(out, ra)
	}
	return out
}

// PostChat stores the user's message of a chat conversation and starts the
// turn asynchronously: route, then answers (or a request for a task). It
// returns as soon as the message is stored.
func (o *Orchestrator) PostChat(ctx context.Context, conversation, text string) (ChatTurn, error) {
	turn, _, err := o.PostChatKeyed(ctx, conversation, text, "")
	return turn, err
}

// idemTTL is how long a client-chosen key remembers its turn.
const (
	idemTTL = 10 * time.Minute
	idemMax = 5000
)

// idemCache makes POST /messages safe to retry: the same Idempotency-Key in the
// same organization and conversation returns the original turn instead of
// posting (and answering) the message twice. The zero value is ready to use.
type idemCache struct {
	mu sync.Mutex
	m  map[string]idemEntry
}

type idemEntry struct {
	turn ChatTurn
	at   time.Time
}

func (c *idemCache) get(key string) (ChatTurn, bool) {
	e, ok := c.m[key]
	if !ok || time.Since(e.at) > idemTTL {
		return ChatTurn{}, false
	}
	return e.turn, true
}

func (c *idemCache) put(key string, t ChatTurn) {
	if c.m == nil {
		c.m = map[string]idemEntry{}
	}
	if len(c.m) >= idemMax {
		for k, e := range c.m {
			if time.Since(e.at) > idemTTL {
				delete(c.m, k)
			}
		}
		if len(c.m) >= idemMax { // still full: drop everything older than the newest half
			c.m = map[string]idemEntry{}
		}
	}
	c.m[key] = idemEntry{turn: t, at: time.Now()}
}

// PostChatKeyed is PostChat with an optional idempotency key (a retry or a
// double click with the same key returns the first turn; replayed is true then).
func (o *Orchestrator) PostChatKeyed(ctx context.Context, conversation, text, key string) (turn ChatTurn, replayed bool, err error) {
	key = strings.TrimSpace(key)
	if key == "" {
		turn, err = o.postChat(ctx, conversation, text)
		return turn, false, err
	}
	if len(key) > 128 {
		return ChatTurn{}, false, fmt.Errorf("%w: idempotency key is too long (max 128 characters)", domain.ErrInvalid)
	}
	full := o.org(ctx) + "|" + PersonFrom(ctx) + "|" + strings.TrimSpace(conversation) + "|" + key
	o.chatIdem.mu.Lock()
	defer o.chatIdem.mu.Unlock()
	if t, ok := o.chatIdem.get(full); ok {
		return t, true, nil
	}
	turn, err = o.postChat(ctx, conversation, text)
	if err == nil {
		o.chatIdem.put(full, turn)
	}
	return turn, false, err
}

func (o *Orchestrator) postChat(ctx context.Context, conversation, text string) (ChatTurn, error) {
	text = SanitizeChatText(text)
	if text == "" {
		return ChatTurn{}, fmt.Errorf("%w: text is required", domain.ErrInvalid)
	}
	if len([]rune(text)) > maxChatTextRunes {
		return ChatTurn{}, fmt.Errorf("%w: text is too long (max %d characters)", domain.ErrInvalid, maxChatTextRunes)
	}
	conversation = strings.TrimSpace(conversation)
	if !IsChatConversation(conversation) || conversation == domain.ChatAgentPrefix {
		return ChatTurn{}, fmt.Errorf("%w: conversation must be %q or %q", domain.ErrInvalid, domain.ChatOffice, domain.ChatAgentPrefix+"<agent id>")
	}
	stored, err := ResolveChatConv(ctx, conversation)
	if err != nil {
		return ChatTurn{}, err
	}
	if n := len(attachmentsFrom(ctx)); n > maxAttachments {
		return ChatTurn{}, fmt.Errorf("%w: too many attachments (%d, max %d per message)", domain.ErrInvalid, n, maxAttachments)
	}
	if err := o.checkUse(ctx); err != nil { // the department is not in a started wave (use_gate.go)
		return ChatTurn{}, err
	}
	org := o.org(ctx)
	// B12: a message sent "for a customer" (the chat's customer picker, /cliente) scopes any request the turn
	// creates. The customer is checked now, so a bad one is refused before anything is stored.
	customer := CustomerFrom(ctx)
	if err := o.checkCustomer(ctx); err != nil {
		return ChatTurn{}, err
	}
	// F1: so does the company goal of the chat's goal picker (checked again when the request is created)
	goal, err := o.checkGoal(ctx)
	if err != nil {
		return ChatTurn{}, err
	}
	agents, err := o.store.ListAgents(ctx, org)
	if err != nil {
		return ChatTurn{}, err
	}
	agents = o.officeAgents(ctx, RequestOfficeFrom(ctx), agents) // the chat of an office routes only to the agents that work for it
	var hidden map[string]bool
	if domain.ChatConvOwner(stored) == "" { // D3: a shared chat (the office): its history as the person may read it
		for _, a := range agents {
			if !WorkVisible(ctx, a.ID) {
				if hidden == nil {
					hidden = map[string]bool{}
				}
				hidden[a.ID] = true
			}
		}
	}
	if !strings.HasPrefix(domain.PublicChatConv(stored), domain.ChatAgentPrefix) {
		// D3: the office chat only routes to the agents the person may use (a direct chat was checked by the API)
		agents = slices.DeleteFunc(agents, func(a domain.Agent) bool { return !AgentUsable(ctx, a.ID) })
	}
	style := o.loadStyle(ctx)
	agents = o.pinAgents(ctx, agents, &style) // live traffic talks to the production snapshot (envpin.go)
	t := &chatTurn{conv: stored, pub: domain.PublicChatConv(stored), owner: domain.ChatConvOwner(stored),
		author: PersonFrom(ctx), authorName: ActorNameFrom(ctx), id: newID(), text: text, said: text, userMsgID: newID(), agents: agents,
		byID: map[string]domain.Agent{}, style: style, hidden: hidden}
	t.loc = chatLocale(t.style)
	o.chatDetectSensitive(ctx, t)
	if helpersFreeFrom(ctx) {
		id, err := o.helperCoordinator(ctx, t)
		if err != nil {
			return ChatTurn{}, err
		}
		t.helpersFree = id
	}
	for _, a := range agents {
		t.byID[a.ID] = a
	}
	to := "all"
	if id, ok := strings.CutPrefix(t.pub, domain.ChatAgentPrefix); ok {
		if _, known := t.byID[id]; !known {
			return ChatTurn{}, fmt.Errorf("%w: agent %q", domain.ErrNotFound, id)
		}
		t.direct, to = id, id
	}
	if err := o.ensureChatConv(ctx, t); err != nil {
		return ChatTurn{}, err
	}
	t.userTS = time.Now().UTC()
	if t.sensitive {
		text = chatText(t.loc, "sensitive_placeholder") // the narrative is never stored: not in the chat history compliance can search
	}
	m := domain.Message{ID: t.userMsgID, ConversationID: stored, From: "user", To: to, Kind: domain.MsgChat, Text: text,
		TS: t.userTS, TurnID: t.id, AuthorID: t.author, AuthorName: t.authorName}
	stampOffice(ctx, &m)
	if att := attachmentsFrom(ctx); len(att) > 0 {
		// the agents get the paths (they read with fs.read); the stored message keeps the user's own text
		m.Files = o.resolveFiles(ctx, att, "attach")
		t.text += attachmentNote(t.loc, m.Files)
	}
	t.text += workFolderNote(t.loc, workFolderFrom(ctx)) // the agents get the folder; the stored message keeps the user's text
	if err := o.store.AddMessage(ctx, org, m); err != nil {
		return ChatTurn{}, err
	}
	o.emitChat(ctx, m, "")

	o.mu.Lock()
	defer o.mu.Unlock()
	rctx := WithOrg(o.base, org)
	rctx = WithActor(rctx, ActorFrom(ctx, ""))
	rctx = WithModelAccount(rctx, ModelAccountFrom(ctx))
	rctx = WithActorRole(rctx, ActorRoleFrom(ctx, ""))
	rctx = WithCustomer(rctx, customer)                    // B12: a request born in this turn is linked to the customer before it exists
	rctx = WithGoal(rctx, goal)                            // F1: and points to the goal
	rctx = WithRequestOffice(rctx, RequestOfficeFrom(ctx)) // the turn works for the office it was written in
	// Turns of one conversation run one after the other, in the order the messages arrived: answers never
	// interleave between turns and a follow-up always sees what the previous turn said.
	key := org + "|" + stored // the private thread of each person has its own queue
	prev, done := o.chatQ.enqueue(key)
	o.wg.Add(1)
	go func() {
		defer o.wg.Done()
		defer o.chatQ.finish(key, done)
		select {
		case <-prev:
		case <-rctx.Done():
			return
		}
		t.history = o.chatHistory(rctx, t)
		o.runTurn(rctx, t)
	}()
	return ChatTurn{MessageID: m.ID, TurnID: t.id}, nil
}

// chatQueue chains the turns of each conversation (FIFO). The zero value is ready to use.
type chatQueue struct {
	mu    sync.Mutex
	tails map[string]chan struct{}
}

// enqueue returns the channel that closes when the previous turn of key is over
// (already closed when there is none) and the one this turn must close.
func (q *chatQueue) enqueue(key string) (prev <-chan struct{}, done chan struct{}) {
	q.mu.Lock()
	defer q.mu.Unlock()
	if q.tails == nil {
		q.tails = map[string]chan struct{}{}
	}
	done = make(chan struct{})
	if last, ok := q.tails[key]; ok {
		prev = last
	} else {
		closed := make(chan struct{})
		close(closed)
		prev = closed
	}
	q.tails[key] = done
	return prev, done
}

func (q *chatQueue) finish(key string, done chan struct{}) {
	close(done)
	q.mu.Lock()
	defer q.mu.Unlock()
	if q.tails[key] == done {
		delete(q.tails, key)
	}
}

func (o *Orchestrator) ensureChatConv(ctx context.Context, t *chatTurn) error {
	org := o.org(ctx)
	if _, err := o.store.GetConversation(ctx, org, t.conv); err == nil {
		return nil
	} else if !errors.Is(err, domain.ErrNotFound) {
		return err
	}
	c := domain.Conversation{ID: t.conv, LastMessageAt: time.Now().UTC()}
	if t.direct == "" {
		c.Title = chatText(t.loc, "office_title")
		c.Participants = []string{"user"}
		for _, a := range t.agents {
			c.Participants = append(c.Participants, a.ID)
		}
	} else {
		c.Title = fmt.Sprintf(chatText(t.loc, "direct_title"), t.byID[t.direct].Name)
		c.Participants = []string{"user", t.direct}
	}
	if err := o.store.CreateConversation(ctx, org, c); err != nil {
		if _, e2 := o.store.GetConversation(ctx, org, t.conv); e2 == nil {
			return nil // another turn created it first
		}
		return err
	}
	return nil
}

// chatHistory returns the most recent spoken messages of the conversation that
// came BEFORE this turn: not the user's message of this turn nor messages the
// user wrote later while this turn was waiting in the queue.
func (o *Orchestrator) chatHistory(ctx context.Context, t *chatTurn) []ChatHistoryItem {
	const window = chatHistoryLimit + 8 // room for the messages that are filtered out below
	var msgs []domain.Message
	var err error
	if p, ok := o.store.(MessagePager); ok {
		msgs, _, err = p.ListMessagesPage(ctx, o.org(ctx), t.conv, "", window)
	} else {
		msgs, err = o.store.ListMessages(ctx, o.org(ctx), t.conv)
		if len(msgs) > window {
			msgs = msgs[len(msgs)-window:]
		}
	}
	if err != nil {
		return nil
	}
	var mine time.Time
	for _, m := range msgs {
		if m.ID == t.userMsgID {
			mine = m.TS
		}
	}
	msgs = officeHistory(ctx, msgs)                        // only what was said in the office this turn is asked from
	msgs, summary := o.applyConvContext(ctx, t.conv, msgs) // /clear and /compact
	if RequestOfficeFrom(ctx) != "" {
		summary = nil // a /compact summary may hold what another office said: a turn of an office starts from its own messages
	}
	if len(t.hidden) > 0 && summary != nil {
		// D3: the summary of a shared chat may quote an agent whose work this person does not see (written by a member)
		summary = nil
	}
	out := make([]ChatHistoryItem, 0, len(msgs))
	own := ownTurns(t.author, msgs)
	for _, m := range msgs {
		if m.From == "system" || (m.Kind != domain.MsgChat && m.Kind != domain.MsgAnswer) {
			continue
		}
		if (t.hidden[m.From] || t.hidden[m.To]) && !own[m.TurnID] { // D3: what a private office's agent said or was told, but to this person
			continue
		}
		if m.ID == t.userMsgID || (m.From == "user" && !mine.IsZero() && m.TS.After(mine)) {
			continue
		}
		item := ChatHistoryItem{From: m.From, Text: truncate(m.Text, 400)}
		if m.From == "user" {
			item.Name = m.AuthorName
		}
		out = append(out, item)
	}
	if len(out) > chatHistoryLimit {
		out = out[len(out)-chatHistoryLimit:]
	}
	if summary != nil { // the summary of /compact replaces what came before; it does not count against the window
		out = append([]ChatHistoryItem{*summary}, out...)
	}
	return out
}

// ---- the turn ----

func (o *Orchestrator) runTurn(ctx context.Context, t *chatTurn) {
	if o.chatRefuseInjection(ctx, t) {
		return
	}
	if o.chatSensitive(ctx, t) { // harassment, health, a report: the company's own channel, nothing stored (chat_sensitive.go)
		return
	}
	if o.chatRemember(ctx, t) { // "recuerda que...": a fact for the memory, not a task
		return
	}
	// stop everything: say so before routing, which is itself a model call (QA case 21: the frozen office still
	// spent a routing call to answer "the agents are stopped")
	if v := o.chatAdmit(ctx, ""); !v.Allowed && (v.Code == "kill_switch_active" || v.Code == "controls_unavailable") {
		o.chatBlocked(ctx, t, domain.Agent{ID: assistantID}, v.Code, true)
		return
	}
	o.noteForeignMentions(ctx, t)
	var route RouteResponse
	if h := o.takeHandoff(ctx, t); h != nil && isHandoffAccepted(t.text) {
		t.handoff = h
		route = RouteResponse{Intent: h.Intent, Topic: "general", Source: "handoff", Responders: []RouteResponder{
			{AgentID: h.To, Role: domain.RolePrimary, Reason: chatText(t.loc, "reason_handoff")}}}
	} else {
		if t.helpersFree != "" {
			route = RouteResponse{Intent: domain.IntentTask, Topic: "general", Source: "helpers", Responders: []RouteResponder{{AgentID: t.helpersFree, Role: domain.RolePrimary, Reason: "helpers"}}}
		} else {
			route = o.decideRoute(ctx, t)
		}
	}
	ids := make([]string, 0, len(route.Responders))
	for _, r := range route.Responders {
		ids = append(ids, r.AgentID)
	}
	payload := map[string]any{"turn_id": t.id, "conversation": t.pub, "intent": route.Intent, "topic": route.Topic,
		"responders": route.Responders, "source": route.Source}
	if route.Consult != nil {
		payload["consult"] = route.Consult
	}
	o.rec.Emit(ctx, Action{Type: domain.EvRouteDecided, Entity: "conversation", EntityID: t.pub, Payload: payload, SkipAudit: true,
		Audience: chatAudience(t.conv)})
	// Metadata only: never the text of the message.
	o.rec.Audit(ctx, domain.AuditLog{Actor: ActorFrom(ctx, "user"), Action: "chat.turn", Entity: "conversation", EntityID: t.pub,
		Details: map[string]any{"turn_id": t.id, "intent": route.Intent, "topic": route.Topic, "responders": ids, "source": route.Source,
			"office": RequestOfficeFrom(ctx)}})

	if t.handoff != nil {
		o.chatHandoff(ctx, t, route)
		return
	}
	if route.Intent == domain.IntentTask {
		o.chatTask(ctx, t, route)
		return
	}
	var prior []ChatHistoryItem
	for i, r := range route.Responders {
		delay := time.Duration(0)
		if i > 0 {
			delay = o.cfg.ChatStagger
		}
		agent := t.byID[r.AgentID]
		req := o.chatReplyRequest(t, agent, route, r, i, prior)
		resp, res := o.chatSpeak(ctx, t, agent, req, domain.MsgChat, "user", delay)
		if res == speakStop {
			return
		}
		if res != speakDone {
			continue
		}
		prior = append(prior, ChatHistoryItem{From: agent.ID, Text: resp.Text})
		if resp.Consult != nil && i == 0 && route.Intent == domain.IntentQuestion && route.Consult != nil {
			o.chatConsult(ctx, t, agent, route, resp.Consult)
			o.rememberHandoff(ctx, t, handoff{From: agent.ID, To: route.Consult.AgentID, Intent: domain.IntentQuestion, Text: t.text})
		}
	}
}

func (o *Orchestrator) chatReplyRequest(t *chatTurn, agent domain.Agent, route RouteResponse, r RouteResponder, slot int, prior []ChatHistoryItem) ChatReplyRequest {
	req := ChatReplyRequest{
		Agent: chatAgent(agent, t.style.Locale),
		Text:  t.text, Conversation: t.pub, Intent: route.Intent, Topic: route.Topic, ResponderRole: r.Role, Reason: r.Reason,
		Agents: o.routeAgents(t.agents, t.style.Locale), History: append([]ChatHistoryItem{}, t.history...), PriorReplies: append([]ChatHistoryItem{}, prior...), Slot: slot,
		Locale: t.style.Locale, Tone: t.style.ToneFor(agent.ID), SpeakerName: t.authorName,
	}
	if route.Consult != nil && r.Role == domain.RolePrimary {
		req.ConsultTo = route.Consult.AgentID
	}
	return req
}

// ---- routing ----

// decideRoute asks the runtime and falls back to the local rules on any
// problem (runtime down, timeout, invalid answer). It never fails.
func (o *Orchestrator) decideRoute(ctx context.Context, t *chatTurn) RouteResponse {
	in := RouteRequest{Text: t.text, Conversation: t.pub, Agents: o.withRouteSkills(ctx, o.routeAgents(t.agents, t.style.Locale)), History: append([]ChatHistoryItem{}, t.history...),
		Locale: t.style.Locale, Tone: t.style.Tone}
	if cr, ok := o.rt.(ChatRuntime); ok {
		cctx, cancel := context.WithTimeout(ctx, o.chatTimeout())
		resp, err := cr.Route(cctx, in)
		cancel()
		if err == nil {
			if clean, ok := sanitizeRoute(resp, t); ok {
				if resp.Usage != nil {
					o.chatRecordCost(ctx, "assistant", *resp.Usage)
				}
				return clean
			}
			err = errors.New("invalid routing answer")
		}
		if ctx.Err() == nil {
			o.log.Warn("route failed, using local rules", "err", err)
			o.rec.Audit(ctx, domain.AuditLog{Actor: "system", Action: "chat.route_fallback", Entity: "conversation", EntityID: t.conv,
				Details: map[string]any{"turn_id": t.id, "code": Classify(err).Code, "ref": Classify(err).Ref}})
		}
	}
	clean, _ := sanitizeRoute(localRoute(in), t)
	clean.Source = "local"
	return clean
}

// sanitizeRoute enforces the hard rules whatever the router said: only known
// agents, one primary, no crowd (greeting: assistant + 2, topic: owner + 1),
// a task is coordinated by the assistant and a 1:1 chat is answered ONLY by
// its agent.
func sanitizeRoute(r RouteResponse, t *chatTurn) (RouteResponse, bool) {
	switch r.Intent {
	case domain.IntentSmalltalk, domain.IntentQuestion, domain.IntentTask:
	default:
		return r, false
	}
	if r.Topic == "" {
		r.Topic = "general"
	}
	seen := map[string]bool{}
	var rs []RouteResponder
	for _, x := range r.Responders {
		if _, ok := t.byID[x.AgentID]; !ok || seen[x.AgentID] {
			continue
		}
		seen[x.AgentID] = true
		rs = append(rs, x)
	}
	switch {
	case r.Source == "handoff":
		// the user accepted a redirect: the colleague is the single responder
	case t.direct != "":
		reason := ""
		for _, x := range rs {
			if x.AgentID == t.direct {
				reason = x.Reason
			}
		}
		rs = []RouteResponder{{AgentID: t.direct, Role: domain.RolePrimary, Reason: reason}}
		if r.Consult != nil {
			if _, ok := t.byID[r.Consult.AgentID]; !ok || r.Consult.AgentID == t.direct || r.Intent == domain.IntentSmalltalk {
				r.Consult = nil
			}
		}
	default:
		// office: a redirect only exists when ONE colleague (not the assistant) was addressed
		if r.Consult != nil {
			_, known := t.byID[r.Consult.AgentID]
			if !known || len(rs) != 1 || rs[0].AgentID == assistantID || rs[0].AgentID == r.Consult.AgentID || r.Intent == domain.IntentSmalltalk {
				r.Consult = nil
			}
		}
		if r.Intent == domain.IntentTask && len(rs) > 0 {
			rs = rs[:1] // one person confirms; the plan decides who works
		}
	}
	if len(rs) == 0 {
		return r, false
	}
	limit := 1 + 1 // question: owner + one contributor
	switch r.Intent {
	case domain.IntentSmalltalk:
		limit = 1 + 2
	case domain.IntentTask:
		limit = 1
	}
	if len(rs) > limit {
		rs = rs[:limit]
	}
	for i := range rs {
		rs[i].Role = domain.RoleContributor
		if i == 0 {
			rs[i].Role = domain.RolePrimary
		}
	}
	r.Responders = rs
	return r, true
}

func (o *Orchestrator) chatTimeout() time.Duration {
	if o.cfg.ChatTimeout > 0 {
		return o.cfg.ChatTimeout
	}
	return 30 * time.Second
}

// ---- speaking ----

type speakResult int

const (
	speakDone    speakResult = iota // a message was posted
	speakSkipped                    // this agent did not speak (paused, runtime failed): others may
	speakStop                       // the turn must end (budget)
)

// chatSpeak makes ONE agent say one thing: guard, typing, budget reservation,
// runtime call (with a local canned fallback), usage record, message.
func (o *Orchestrator) chatSpeak(ctx context.Context, t *chatTurn, agent domain.Agent, req ChatReplyRequest, kind, to string, delay time.Duration) (ChatReplyResponse, speakResult) {
	if ctx.Err() != nil {
		return ChatReplyResponse{}, speakStop
	}
	if v := o.chatAdmit(ctx, agent.ID); !v.Allowed {
		// A paused colleague that was only a side voice is skipped silently; the user hears about it
		// when the agent they asked is paused or the whole team is stopped.
		o.chatBlocked(ctx, t, agent, v.Code, req.ResponderRole != domain.RoleContributor || v.Code != "agent_paused")
		return ChatReplyResponse{}, speakSkipped
	}
	o.emitTyping(ctx, t, agent.ID, true)
	defer o.emitTyping(ctx, t, agent.ID, false)
	restore := o.chatTalking(ctx, agent.ID)
	defer restore()
	if delay > 0 {
		select {
		case <-time.After(delay):
		case <-ctx.Done():
			return ChatReplyResponse{}, speakStop
		}
	}

	if req.Limit == "" {
		req.Recalled = o.chatRecall(ctx, t, agent.ID)
		req.HouseRules = o.houseRulesFor(ctx, agent.ID)
	}
	res, ex := o.chatReserve(ctx, agent.ID, domain.UsageChat, req)
	if ex != nil {
		o.chatBudgetNotice(ctx, t, ex)
		return ChatReplyResponse{}, speakStop
	}
	var resp ChatReplyResponse
	var err error
	if cr, ok := o.rt.(ChatRuntime); ok {
		cctx, cancel := context.WithTimeout(ctx, o.chatTimeout())
		resp, err = cr.ChatReply(cctx, req)
		cancel()
		if err == nil && strings.TrimSpace(resp.Text) == "" {
			err = errors.New("empty reply")
		}
	} else {
		err = errors.New("runtime without chat support")
	}
	if err != nil {
		res.Release()
		if ctx.Err() != nil {
			return ChatReplyResponse{}, speakStop
		}
		stopped := o.NoteProviderNoBalance(ctx, agent.ID, err) // the balance or key banner instead of a silent canned reply
		f, phrase := o.describe(ctx, "chat.reply", err)
		o.rec.Audit(ctx, domain.AuditLog{Actor: agent.ID, Action: "chat.reply_fallback", Entity: "conversation", EntityID: t.conv,
			Details: map[string]any{"turn_id": t.id, "code": f.Code, "ref": f.Ref}})
		text := fallbackReply(t.loc, req, agent)
		if stopped {
			text = phrase // a key, balance or model that stopped working is said, not hidden behind a canned answer
		}
		if text == "" {
			return ChatReplyResponse{}, speakSkipped
		}
		resp = ChatReplyResponse{Text: text}
	} else {
		o.chatRecordUsage(ctx, agent.ID, resp.Usage, res)
	}
	resp.Text = strings.TrimSpace(resp.Text)
	resp.Text = o.chatHiringGuard(ctx, t, agent, req, resp.Text)
	m := domain.Message{ID: newID(), ConversationID: t.conv, From: agent.ID, To: to, Kind: kind, Text: resp.Text,
		TS: t.replyTS(), TurnID: t.id, ModelProvider: resp.Usage.Provider, ModelLocal: resp.Usage.Local}
	if kind != domain.MsgAnswer { // an answer replies to a colleague, not to the user
		reply := t.userMsgID
		m.ReplyTo = &reply
	}
	o.chatStore(ctx, m, "")
	return resp, speakDone
}

// chatConsult shows the consult of a 1:1 agent to a colleague and the answer.
func (o *Orchestrator) chatConsult(ctx context.Context, t *chatTurn, from domain.Agent, route RouteResponse, c *ChatReplyConsult) {
	to, ok := t.byID[c.ToAgentID]
	question := strings.TrimSpace(c.Question)
	if !ok || to.ID == from.ID || question == "" {
		return
	}
	if v := o.chatAdmit(ctx, to.ID); !v.Allowed {
		return // the colleague is paused: nothing is asked
	}
	reply := t.userMsgID
	m := domain.Message{ID: newID(), ConversationID: t.conv, From: from.ID, To: to.ID, Kind: domain.MsgConsult, Text: truncate(question, 400),
		TS: t.replyTS(), TurnID: t.id, ReplyTo: &reply}
	o.chatStore(ctx, m, "")
	req := o.chatReplyRequest(t, to, route, RouteResponder{AgentID: to.ID, Role: domain.RoleContributor}, 1, nil)
	req.Consult = &ChatConsultIn{FromAgentID: from.ID, Question: question}
	req.ConsultTo = ""
	o.chatSpeak(ctx, t, to, req, domain.MsgAnswer, from.ID, o.cfg.ChatStagger)
}

// chatTask answers a task request: the agent confirms, then the normal
// request flow (plan, human reviews, approvals) takes over. The assistant
// explains who got what and why once the plan exists (announceAssignments).
func (o *Orchestrator) chatTask(ctx context.Context, t *chatTurn, route RouteResponse) {
	r := route.Responders[0]
	agent := t.byID[r.AgentID]
	req := o.chatReplyRequest(t, agent, route, r, 0, nil)
	_, res := o.chatSpeak(ctx, t, agent, req, domain.MsgChat, "user", 0)
	if res == speakStop {
		return
	}
	if res == speakSkipped && !o.chatAdmit(ctx, agent.ID).Allowed {
		return // paused or kill switch: no work is created
	}
	link := &chatLink{conv: t.conv, turnID: t.id, replyTo: t.userMsgID, speaker: agent.ID, loc: t.loc, requester: t.author, helpersFree: t.helpersFree != ""}
	if route.Consult != nil && agent.Role != "assistant" {
		link.reassignFrom, link.reassignTo = agent.ID, route.Consult.AgentID
	}
	if g := o.conn.guard; g != nil && g.SideEffectsBlocked(ctx, o.org(ctx), agent.ID) {
		o.chatLimitSay(ctx, t, agent, "read_only") // the work goes on, but the user hears what it cannot do
	}
	id, err := o.Submit(withChatLink(ctx, link), t.text)
	if err != nil {
		if ctx.Err() == nil {
			o.chatSystem(ctx, t, fmt.Sprintf(chatText(t.loc, "task_failed"), chatSafeCause(t.loc, err)))
		}
		return
	}
	o.log.Info("chat task submitted", "request", id, "turn", t.id)
}

// ---- guards, budget and cost ----

func (o *Orchestrator) chatAdmit(ctx context.Context, agentID string) GuardVerdict {
	if o.conn.guard == nil {
		return GuardVerdict{Allowed: true}
	}
	return o.conn.guard.Admit(ctx, o.org(ctx), agentID)
}

func (o *Orchestrator) chatBlocked(ctx context.Context, t *chatTurn, agent domain.Agent, code string, notify bool) {
	o.rec.Audit(ctx, domain.AuditLog{Actor: "system", Action: "chat.blocked", Entity: "conversation", EntityID: t.conv,
		Details: map[string]any{"turn_id": t.id, "agent_id": agent.ID, "reason": code}})
	if t.noticed || !notify {
		return
	}
	t.noticed = true
	key := "blocked_other"
	switch code {
	case "kill_switch_active", "controls_unavailable":
		key = "blocked_" + code
	case "agent_paused":
		key = "blocked_agent_paused"
	}
	// voicing the limit is a model call: never while everything is stopped (it must not spend)
	if key != "blocked_kill_switch_active" && key != "blocked_controls_unavailable" && o.chatLimitSay(ctx, t, agent, limitOf(code)) {
		return
	}
	msg := chatText(t.loc, key)
	if strings.Contains(msg, "%s") {
		msg = fmt.Sprintf(msg, agent.Name)
	}
	o.chatSystem(ctx, t, msg)
}

// chatTalking shows the agent as "talking" while it answers (only if it was
// idle: a working agent keeps its state) and restores it afterwards.
func (o *Orchestrator) chatTalking(ctx context.Context, agentID string) func() {
	prev, err := o.store.GetAgent(ctx, o.org(ctx), agentID)
	if err != nil || (prev.State != domain.StateIdle && prev.State != domain.StateCompleted) {
		return func() {}
	}
	o.setState(ctx, agentID, domain.StateTalking, "Respondiendo en el chat", nil, 0)
	return func() {
		cur, err := o.store.GetAgent(context.WithoutCancel(ctx), o.org(ctx), agentID)
		if err == nil && cur.State == domain.StateTalking {
			o.setState(ctx, agentID, domain.StateIdle, "Disponible", nil, 0)
		}
	}
}

// chatReserve holds budget for one reply. Chat calls belong to no request, so
// the agent cap and the organization limit apply (the ledger is the source of
// truth: the organization total also counts chat spend).
func (o *Orchestrator) chatReserve(ctx context.Context, agentID string, kind domain.UsageKind, payload any) (*Reservation, *Exceeded) {
	est := callEstimateUSD("", kind, payload) // the real payload plus the output cap of this kind (call_guard.go)
	org := o.org(ctx)
	if o.cfg.BudgetUSD > 0 {
		used, err := o.store.OrgCost(ctx, org)
		if err == nil {
			spent := o.chatSpend(ctx)
			if used+spent+est > o.cfg.BudgetUSD+1e-9 {
				return nil, &Exceeded{Scope: domain.ScopeOrg, ScopeID: org, AgentID: agentID, CapUSD: o.cfg.BudgetUSD, SpentUSD: used + spent, NeededUSD: used + spent + est}
			}
		}
	}
	res, ex, err := o.budget.Reserve(ctx, "", agentID, est)
	if err != nil {
		o.log.Warn("chat budget check failed", "err", err)
		return nil, nil // a broken ledger must not silence the chat; the call is tiny (Release is nil-safe)
	}
	return res, ex
}

// chatSpend is the spend of calls that belong to no request (chat).
func (o *Orchestrator) chatSpend(ctx context.Context) float64 {
	usage, err := o.store.ListUsage(ctx, o.org(ctx))
	if err != nil {
		return 0
	}
	var s float64
	for _, u := range usage {
		if u.RequestID == "" {
			s += u.CostUSD
		}
	}
	return s
}

func (o *Orchestrator) chatRecordUsage(ctx context.Context, agentID string, u Usage, res *Reservation) {
	defer res.Release()
	if u.CostUSD <= 0 && u.InputTokens == 0 && u.OutputTokens == 0 {
		return
	}
	o.chatLedger(ctx, agentID, u)
}

// chatRecordCost records a call that was not reserved (the LLM router).
func (o *Orchestrator) chatRecordCost(ctx context.Context, agentID string, u Usage) {
	if u.CostUSD <= 0 && u.InputTokens == 0 && u.OutputTokens == 0 {
		return
	}
	o.chatLedger(ctx, agentID, u)
}

func (o *Orchestrator) chatLedger(ctx context.Context, agentID string, u Usage) {
	entry := domain.UsageEntry{AgentID: agentID, Kind: domain.UsageChat, Model: u.Model, InputTokens: u.InputTokens, CachedTokens: u.CachedTokens, OutputTokens: u.OutputTokens}
	cost, err := o.budget.Record(ctx, "", entry, u.CostUSD)
	if err != nil {
		o.log.Warn("record chat usage", "err", err)
	}
	u.CostUSD = cost
	o.rec.Audit(ctx, domain.AuditLog{Actor: agentID, Action: "runtime.usage", Entity: "conversation", EntityID: "chat", Details: u})
	o.emitMetrics(ctx)
}

func (o *Orchestrator) chatBudgetNotice(ctx context.Context, t *chatTurn, ex *Exceeded) {
	o.rec.Audit(ctx, domain.AuditLog{Actor: "system", Action: "chat.budget_exceeded", Entity: string(ex.Scope), EntityID: ex.ScopeID,
		Details: map[string]any{"turn_id": t.id, "scope": ex.Scope, "cap_usd": ex.CapUSD, "spent_usd": ex.SpentUSD, "agent_id": ex.AgentID}})
	if t.noticed {
		return
	}
	t.noticed = true
	if a, ok := t.byID[ex.AgentID]; ok && o.chatLimitSay(ctx, t, a, "budget") {
		return
	}
	o.chatSystem(ctx, t, fmt.Sprintf(chatText(t.loc, "budget_"+string(ex.Scope)), ex.SpentUSD, ex.CapUSD))
}

// ---- messages and events ----

// chatSystem posts a notice of the system (pauses, budget, failures).
func (o *Orchestrator) chatSystem(ctx context.Context, t *chatTurn, text string) {
	reply := t.userMsgID
	o.chatStore(ctx, domain.Message{ID: newID(), ConversationID: t.conv, From: "system", To: "user", Kind: domain.MsgChat, Text: text,
		TS: t.replyTS(), TurnID: t.id, ReplyTo: &reply}, "")
}

// chatStore persists a message and publishes chat.message.
func (o *Orchestrator) chatStore(ctx context.Context, m domain.Message, requestID string) {
	if requestID != "" {
		m.RequestID = &requestID
	}
	stampOffice(ctx, &m)
	if err := o.store.AddMessage(context.WithoutCancel(ctx), o.org(ctx), m); err != nil {
		o.log.Warn("add chat message", "err", err)
		return
	}
	o.emitChat(ctx, m, requestID)
}

// emitChat publishes chat.message. The payload carries the PUBLIC conversation id; a message of a private
// thread is addressed to its owner only (WebSocket audience, not kept in the shared event log) and never
// becomes an activity item of the organization.
func (o *Orchestrator) emitChat(ctx context.Context, m domain.Message, requestID string) {
	payload := map[string]any{"id": m.ID, "conversation": domain.PublicChatConv(m.ConversationID), "turn_id": m.TurnID, "from": m.From, "to": m.To,
		"kind": m.Kind, "text": m.Text, "reply_to": m.ReplyTo, "ts": m.TS}
	if requestID != "" {
		payload["request_id"] = requestID
	}
	if m.OfficeID != "" {
		payload["office_id"] = m.OfficeID // a private office's chat reaches its members only (officeaudience)
	}
	if len(m.Files) > 0 {
		payload["files"] = m.Files
	}
	if m.AuthorID != "" {
		payload["author_id"] = m.AuthorID
	}
	if m.AuthorName != "" {
		payload["author_name"] = m.AuthorName
	}
	if m.ModelProvider != "" {
		payload["model_provider"] = m.ModelProvider
	}
	if m.ModelLocal != nil {
		payload["model_local"] = *m.ModelLocal
	}
	act := Action{Type: domain.EvChatMessage, Entity: "message", EntityID: m.ID, Payload: payload, SkipAudit: true,
		Audience: chatAudience(m.ConversationID)}
	if m.From != "user" && m.From != "system" {
		act.AgentID = m.From
	}
	if m.Kind == domain.MsgConsult && len(act.Audience) == 0 {
		act.Text = fmt.Sprintf("%s → %s: %s", m.From, m.To, truncate(m.Text, 100))
	}
	o.rec.Emit(ctx, act)
}

// chatAudience is who may receive the live events of a stored conversation: its owner for a private
// thread, nil (the whole organization) for a shared one.
func chatAudience(stored string) []string {
	if owner := domain.ChatConvOwner(stored); owner != "" {
		return []string{owner}
	}
	return nil
}

func (o *Orchestrator) emitTyping(ctx context.Context, t *chatTurn, agentID string, on bool) {
	o.rec.Emit(ctx, Action{Type: domain.EvChatTyping, AgentID: agentID, SkipAudit: true, Audience: chatAudience(t.conv),
		Payload: map[string]any{"conversation": t.pub, "turn_id": t.id, "agent_id": agentID, "on": on}})
}

// ---- link between a chat turn and the request it created ----

type chatLink struct {
	conv, turnID, replyTo, speaker, loc string
	requester                           string // the person who asked in the chat ("" without identity)
	// reassignFrom declined the work (outside their role): their tasks go to reassignTo.
	reassignFrom, reassignTo string
	// helpersFree: the person asked for helpers without a position (helpers:true in the office chat): the request is
	// coordinated by speaker and the split is attempted whatever its plan says (helpers_propose.go).
	helpersFree bool
}

type chatLinkKey struct{}

func withChatLink(ctx context.Context, l *chatLink) context.Context {
	return context.WithValue(ctx, chatLinkKey{}, l)
}

func chatLinkFrom(ctx context.Context) *chatLink {
	l, _ := ctx.Value(chatLinkKey{}).(*chatLink)
	return l
}

// say posts a message of the request's speaker into the chat that started it.
func (o *Orchestrator) chatSay(ctx context.Context, rs *run, from, text string) {
	l := rs.chat
	if l == nil {
		return
	}
	reply := l.replyTo
	o.chatStore(ctx, domain.Message{ID: newID(), ConversationID: l.conv, From: from, To: "user", Kind: domain.MsgChat, Text: text,
		TS: time.Now().UTC(), TurnID: l.turnID, ReplyTo: &reply}, rs.req.ID)
}

// announceAssignments tells the user, in plain language, who got which task and
// why. It runs once, right after the plan became tasks, only for requests that
// started in a chat.
func (o *Orchestrator) announceAssignments(ctx context.Context, rs *run, tasks []domain.Task) {
	l := rs.chat
	if l == nil || len(tasks) == 0 {
		return
	}
	var b strings.Builder
	intro := "plan_intro"
	if l.reassignFrom != "" {
		intro = "plan_intro_reassigned" // the speaker declined this work: no "I put together a plan"
	}
	if len(tasks) == 1 {
		b.WriteString(chatText(l.loc, intro+"_one")) // "un plan de 1 tareas" read wrong (QA 2026-11-29)
	} else {
		fmt.Fprintf(&b, chatText(l.loc, intro), len(tasks))
	}
	for _, t := range tasks {
		a := rs.agents[t.AgentID]
		fmt.Fprintf(&b, "\n• %s (%s): %s. %s %s.", a.Name, a.Title, strings.TrimRight(t.Title, ". "), chatText(l.loc, "why"),
			strings.TrimRight(t.AssignedReason, ". "))
	}
	b.WriteString("\n" + chatText(l.loc, "plan_outro"))
	from := l.speaker
	if _, ok := rs.agents[from]; !ok {
		from = assistantID
	}
	o.chatSay(ctx, rs, from, b.String())
}

// echoFailure and echoReport mirror the end of a chat-born request in the chat.
func (o *Orchestrator) chatEchoFailure(ctx context.Context, rs *run, what string, cause error) {
	if rs.chat == nil {
		return
	}
	o.chatStore(ctx, domain.Message{ID: newID(), ConversationID: rs.chat.conv, From: "system", To: "user", Kind: domain.MsgChat,
		Text: fmt.Sprintf("%s: %s", what, chatSafeCause(rs.chat.loc, cause)), TS: time.Now().UTC(), TurnID: rs.chat.turnID, ReplyTo: &rs.chat.replyTo}, rs.req.ID)
}

// chatSafeCause is what the user may read about a failure: network and runtime
// errors carry internal addresses, so they become one plain sentence (the full
// error stays in the log and the audit trail).
func chatSafeCause(loc string, err error) string {
	if err == nil {
		return ""
	}
	f := Classify(err)
	switch f.Code {
	case FailRuntimeDown:
		return chatText(loc, "cause_unavailable")
	case FailInternal:
		msg := err.Error()
		if LooksTechnical(msg) {
			return Phrase(f, loc)
		}
		return truncate(strings.Join(strings.Fields(msg), " "), 200) // a plain message written for people
	}
	return Phrase(f, loc)
}

func (o *Orchestrator) chatEchoReport(ctx context.Context, rs *run, title string) {
	if rs.chat == nil {
		return
	}
	o.chatSay(ctx, rs, assistantID, fmt.Sprintf(chatText(rs.chat.loc, "report_ready"), title))
}

// cleanReason trims a reason coming from the runtime.
func cleanReason(s string) string {
	s = strings.Join(strings.Fields(s), " ")
	if r := []rune(s); len(r) > 240 {
		s = string(r[:240])
	}
	return s
}

// ---- queries ----

// ChatMessages pages the messages of a conversation. limit <= 0 returns all of
// them (legacy behaviour). beforeID returns the messages older than that one.
// A chat conversation that has no messages yet is simply empty.
func (q *Queries) ChatMessages(ctx context.Context, id, beforeID string, limit int) ([]domain.Message, bool, error) {
	org := q.org(ctx)
	if limit > maxChatLimit {
		limit = maxChatLimit
	}
	if IsChatConversation(id) {
		return q.chatMessages(ctx, org, id, beforeID, limit)
	}
	if _, err := q.Store.GetConversation(ctx, org, id); err != nil {
		return nil, false, err
	}
	if limit > 0 {
		if p, ok := q.Store.(MessagePager); ok {
			return p.ListMessagesPage(ctx, org, id, beforeID, limit)
		}
	}
	all, err := q.Store.ListMessages(ctx, org, id)
	if err != nil {
		return nil, false, err
	}
	return PageMessages(MessageOfficesFrom(ctx).FilterMessages(all), beforeID, limit)
}

// chatMessages is ChatMessages for "office" and "agent:<id>" (E0): the caller's private thread with the
// agent plus, read-only and marked SharedLegacy, the 1:1 history written before private threads existed.
// Every message carries the public conversation id; another person's thread is never reachable.
func (q *Queries) chatMessages(ctx context.Context, org, id, beforeID string, limit int) ([]domain.Message, bool, error) {
	stored, err := ResolveChatConv(ctx, id)
	if err != nil {
		return nil, false, err
	}
	pub := domain.PublicChatConv(stored)
	if agent, ok := strings.CutPrefix(pub, domain.ChatAgentPrefix); ok {
		if agent == "" {
			return nil, false, fmt.Errorf("%w: conversation %q", domain.ErrNotFound, id)
		}
		if _, err := q.Store.GetAgent(ctx, org, agent); err != nil {
			return nil, false, err
		}
	}
	ids := []string{stored}
	if pub != stored {
		ids = append(ids, pub) // the earlier shared history of this agent chat
	}
	var have []string
	for _, cid := range ids {
		if _, err := q.Store.GetConversation(ctx, org, cid); err != nil {
			if errors.Is(err, domain.ErrNotFound) {
				continue
			}
			return nil, false, err
		}
		have = append(have, cid)
	}
	if len(have) == 0 {
		return []domain.Message{}, false, nil
	}
	var all []domain.Message
	var more bool
	if p, ok := q.Store.(MessagePager); ok && len(have) == 1 && limit > 0 {
		all, more, err = p.ListMessagesPage(ctx, org, have[0], beforeID, limit)
		if err != nil {
			return nil, false, err
		}
	} else {
		for _, cid := range have {
			msgs, err := q.Store.ListMessages(ctx, org, cid)
			if err != nil {
				return nil, false, err
			}
			all = append(all, MessageOfficesFrom(ctx).FilterMessages(msgs)...)
		}
		slices.SortStableFunc(all, func(a, b domain.Message) int {
			if c := a.TS.Compare(b.TS); c != 0 {
				return c
			}
			return strings.Compare(a.ID, b.ID)
		})
		if all, more, err = PageMessages(all, beforeID, limit); err != nil {
			return nil, false, err
		}
	}
	return PublicMessages(ctx, all), more, nil
}

// PublicMessages prepares stored chat messages for the person reading them: the public conversation id,
// and SharedLegacy on the earlier shared 1:1 history (only when the reader has an identity: without one
// that history is simply the chat).
func PublicMessages(ctx context.Context, msgs []domain.Message) []domain.Message {
	me := PersonFrom(ctx)
	for i, m := range msgs {
		pub := domain.PublicChatConv(m.ConversationID)
		if me != "" && pub == m.ConversationID && strings.HasPrefix(m.ConversationID, domain.ChatAgentPrefix) {
			msgs[i].SharedLegacy = true
		}
		msgs[i].ConversationID = pub
	}
	return msgs
}

// PageMessages slices an oldest-first list: the `limit` messages before
// beforeID (or the newest ones), and whether older messages remain.
func PageMessages(all []domain.Message, beforeID string, limit int) ([]domain.Message, bool, error) {
	end := len(all)
	if beforeID != "" {
		end = slices.IndexFunc(all, func(m domain.Message) bool { return m.ID == beforeID })
		if end < 0 {
			return nil, false, fmt.Errorf("%w: message %q", domain.ErrNotFound, beforeID)
		}
	}
	start := 0
	if limit > 0 && end-limit > 0 {
		start = end - limit
	}
	out := slices.Clone(all[start:end])
	if out == nil {
		out = []domain.Message{}
	}
	return out, start > 0, nil
}

// ResolveChatConv maps the conversation id a client sends to the STORED id of the caller's view (E0):
// "office" stays shared; "agent:<a>" is the caller's private thread with agent a ("agent:<a>@<user>"; the
// shared "agent:<a>" when there is no identity); any other id (a request conversation) is unchanged. A
// stored private id is only accepted from its owner: another person's thread is "not found".
func ResolveChatConv(ctx context.Context, id string) (string, error) {
	id = strings.TrimSpace(id)
	if !strings.HasPrefix(id, domain.ChatAgentPrefix) {
		return id, nil
	}
	me := PersonFrom(ctx)
	if owner := domain.ChatConvOwner(id); owner != "" && owner != me {
		return "", fmt.Errorf("%w: conversation %q", domain.ErrNotFound, domain.PublicChatConv(id))
	}
	agent := strings.TrimPrefix(domain.PublicChatConv(id), domain.ChatAgentPrefix)
	return domain.ChatPrivateConv(agent, me), nil
}

// noteForeignMentions says it when the message calls by @name an agent of the company that does not work in this
// office (QA case 31: "@Rita …" in Ventas went silently to Ventas' agent). Only agents the person may use are named,
// so a private office's people are never revealed.
func (o *Orchestrator) noteForeignMentions(ctx context.Context, t *chatTurn) {
	if !strings.Contains(t.text, "@") || strings.HasPrefix(domain.PublicChatConv(t.conv), domain.ChatAgentPrefix) {
		return
	}
	all, err := o.store.ListAgents(ctx, o.org(ctx))
	if err != nil {
		return
	}
	low := strings.ToLower(t.text)
	for _, a := range all {
		if _, here := t.byID[a.ID]; here || a.Name == "" || !AgentUsable(ctx, a.ID) {
			continue
		}
		first := strings.ToLower(strings.Fields(a.Name)[0])
		if len([]rune(first)) < 3 || !mentionsWord(low, "@"+first) {
			continue
		}
		msg := a.Name + " trabaja en otra oficina: desde aquí no puede tomar trabajo. Lo hace el equipo de esta oficina; para pedírselo a " + a.Name + ", cambia a su oficina."
		switch t.loc {
		case "en":
			msg = a.Name + " works in another office and cannot take work from here. This office's team does it; to ask " + a.Name + ", switch to that office."
		case "pt":
			msg = a.Name + " trabalha em outro escritório e não pode assumir trabalho daqui. Quem faz é a equipe deste escritório; para pedir a " + a.Name + ", mude para o escritório dela."
		}
		o.chatSystem(ctx, t, msg)
		return
	}
}

// mentionsWord reports whether w appears in s followed by a non-letter (so "@rita" does not match "@ritalin").
func mentionsWord(s, w string) bool {
	for i := 0; ; {
		j := strings.Index(s[i:], w)
		if j < 0 {
			return false
		}
		end := i + j + len(w)
		if end == len(s) {
			return true
		}
		r, _ := utf8.DecodeRuneInString(s[end:])
		if !unicode.IsLetter(r) && !unicode.IsDigit(r) {
			return true
		}
		i = end
	}
}
