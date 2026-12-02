package application

import (
	"context"
	"errors"
	"regexp"
	"strings"
	"time"
	"unicode"

	"aiworkforce/backend/internal/domain"
)

// "Remember this" in the chat: a person who writes "recuerda que nuestro cliente principal es X" is giving the
// company a fact, not a task. It is stored as a long-term note (MemorySource.RememberChatNote), the agent
// confirms, and no request is created.

// rememberTrigger matches the explicit ways of asking to remember, at the start of the message. The fact is what
// follows the trigger, after the connectors ("que", "esto:", "that"...).
var rememberTrigger = regexp.MustCompile(`(?is)^\s*(?:(?:por favor|please|oye|hey|ok|vale)[\s,]+)*` +
	`(?:recuerda|ten en cuenta|acu[eé]rdate|no olvides|apunta|anota|remember|keep in mind|don'?t forget|please remember)` +
	`(?:\s+(?:esto|lo siguiente|this|the following))?(?:\s+para\s+(?:el\s+futuro|siempre|despu[eé]s))?(?:\s+for\s+(?:the\s+future|later))?` +
	`\s*(?::|,|-|\s)\s*` +
	`(?:(?:de|que|that|to)\s+){0,2}(.+)$`)

const maxRememberRunes = 280

// parseRemember returns the fact of a "remember" message, "" when the message is not one.
func parseRemember(text string) string {
	m := rememberTrigger.FindStringSubmatch(text)
	if m == nil {
		return ""
	}
	fact := strings.TrimSpace(strings.Join(strings.Fields(m[1]), " "))
	fact = strings.TrimLeftFunc(fact, func(r rune) bool { return unicode.IsPunct(r) && r != '¿' && r != '¡' })
	fact = strings.TrimSpace(fact)
	if len([]rune(fact)) < 8 || strings.ContainsAny(fact, "?¿") { // a question is a question, not a fact
		return ""
	}
	if r := []rune(fact); len(r) > maxRememberRunes {
		fact = strings.TrimSpace(string(r[:maxRememberRunes]))
	}
	return fact
}

// chatRemember handles a "remember" message. It reports true when the turn is over (stored, or refused with a
// reason), false when the message is an ordinary one.
func (o *Orchestrator) chatRemember(ctx context.Context, t *chatTurn) bool {
	if o.memSrc == nil || t.helpersFree != "" {
		return false
	}
	fact := parseRemember(t.said)
	if fact == "" {
		return false
	}
	var listener domain.Agent // the agent that listened keeps the note (the Memory tab lists it under that agent)
	if t.direct != "" {
		listener = t.byID[t.direct]
	} else {
		listener = o.officeListener(ctx, t)
	}
	saved, err := o.memSrc.RememberChatNote(ctx, o.org(ctx), listener.ID, fact)
	switch {
	case errors.Is(err, ErrNoteUnsafe):
		o.rec.Audit(ctx, domain.AuditLog{Actor: ActorFrom(ctx, "user"), Action: "memory.note_refused", Entity: "conversation", EntityID: t.pub,
			Details: map[string]any{"turn_id": t.id}}) // metadata only: never the text
		o.chatRememberSay(ctx, t, listener, chatText(t.loc, "remember_refused"))
	case err != nil:
		o.log.Warn("chat remember", "err", err)
		o.chatRememberSay(ctx, t, listener, chatText(t.loc, "remember_failed"))
	default:
		o.chatRememberSay(ctx, t, listener, strings.Replace(chatText(t.loc, "remember_done"), "{fact}", strings.TrimRight(saved, ".;, "), 1))
	}
	return true
}

// chatRememberSay posts the confirmation as the listening agent (a system notice when the office has none).
func (o *Orchestrator) chatRememberSay(ctx context.Context, t *chatTurn, listener domain.Agent, text string) {
	if listener.ID == "" {
		o.chatSystem(ctx, t, text)
		return
	}
	reply := t.userMsgID
	o.chatStore(ctx, domain.Message{ID: newID(), ConversationID: t.conv, From: listener.ID, To: "user", Kind: domain.MsgChat, Text: text,
		TS: t.replyTS(), TurnID: t.id, ReplyTo: &reply}, "")
}

const (
	chatRecallItems = 4
	chatRecallChars = 240
)

// chatRecall returns the few memories relevant to the message, for the agent that is about to answer. It uses the
// same recall as the tasks (the agent's office, sealed for a person outside a private office) and leaves out drive
// files: the chat prompt stays small and takes no foreign text.
func (o *Orchestrator) chatRecall(ctx context.Context, t *chatTurn, agentID string) []RecalledMemory {
	if o.memSrc == nil || agentID == "" {
		return nil
	}
	text := t.said
	if text == "" {
		text = t.text
	}
	if r := []rune(text); len(r) > recallTextChars {
		text = string(r[:recallTextChars])
	}
	rctx, cancel := context.WithTimeout(ctx, 3*time.Second)
	defer cancel()
	var out []RecalledMemory
	for _, m := range o.memSrc.Recall(rctx, o.org(ctx), MemoryRecall{AgentID: agentID, Text: text}) {
		if m.foreign() {
			continue
		}
		if r := []rune(m.Snippet); len(r) > chatRecallChars {
			m.Snippet = string(r[:chatRecallChars]) + "…"
		}
		out = append(out, m)
		if len(out) >= chatRecallItems {
			break
		}
	}
	return out
}

// officeListener is the agent that keeps a note said in an office chat: one whose base office is that office, else
// the assistant, else the first agent. Never a personal agent that only visits (QA case 33: in RRHH QA the owner's
// personal lawyer of General answered "Anotado" and kept the office's note).
func (o *Orchestrator) officeListener(ctx context.Context, t *chatTurn) domain.Agent {
	if len(t.agents) == 0 {
		return domain.Agent{}
	}
	if office := RequestOfficeFrom(ctx); office != "" && o.officeScope != nil {
		for _, a := range t.agents {
			if a.ID == assistantID {
				continue
			}
			if _, base, err := o.officeScope.Effective(ctx, o.org(ctx), a.ID); err == nil && base == office {
				return a
			}
		}
	}
	for _, a := range t.agents {
		if a.ID == assistantID {
			return a
		}
	}
	return t.agents[0]
}
