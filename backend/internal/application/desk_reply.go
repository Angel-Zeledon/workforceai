package application

import (
	"context"
	"errors"
	"fmt"
	"strings"

	"aiworkforce/backend/internal/domain"
)

// «Ventanilla» (internal/desk): ONE answer of a department's agent to a person who is not in the department.
//
// It rides the same machinery as a chat reply (the kill switch and the agent pause, the budget reservation, the usage
// ledger, the runtime call POST /v1/chat-reply) but with a context built from nothing except the question and the
// published passages: no history, no memory, no roster, no house rules, no files. The runtime treats the passages as
// the only source and returns the names of the documents it used, or «pass it to a person».

// DeskPassage is a piece of a published document.
type DeskPassage struct {
	Doc  string `json:"doc"`
	Text string `json:"text"`
}

// DeskContext is the Desk field of a ChatReplyRequest.
type DeskContext struct {
	Department string        `json:"department"`
	Passages   []DeskPassage `json:"passages"`
}

// DeskQuestion is what DeskReply needs.
type DeskQuestion struct {
	AgentID    string
	Department string
	Question   string
	Passages   []DeskPassage
}

// DeskAnswer is the agent's result.
type DeskAnswer struct {
	Text     string
	Cites    []string
	Escalate bool
}

// ErrDeskUnavailable: the agent cannot answer now (paused, a limit, no runtime, the runtime failed). The desk passes
// the question to a person.
var ErrDeskUnavailable = errors.New("the desk agent cannot answer now")

// DeskReply asks the agent of a department's desk. Any failure is ErrDeskUnavailable: nothing is ever answered from
// the agent's own head (there is no canned fallback here on purpose).
func (o *Orchestrator) DeskReply(ctx context.Context, q DeskQuestion) (DeskAnswer, error) {
	org := o.org(ctx)
	agents, err := o.store.ListAgents(ctx, org)
	if err != nil {
		return DeskAnswer{}, ErrDeskUnavailable
	}
	var agent domain.Agent
	found := false
	for _, a := range agents {
		if a.ID == q.AgentID {
			agent, found = a, true
			break
		}
	}
	if !found {
		return DeskAnswer{}, fmt.Errorf("%w: agent %q", ErrDeskUnavailable, q.AgentID)
	}
	if v := o.chatAdmit(ctx, agent.ID); !v.Allowed {
		return DeskAnswer{}, ErrDeskUnavailable
	}
	cr, ok := o.rt.(ChatRuntime)
	if !ok {
		return DeskAnswer{}, ErrDeskUnavailable
	}
	style := o.loadStyle(ctx)
	agent = o.pinAgents(ctx, []domain.Agent{agent}, &style)[0]
	req := ChatReplyRequest{
		Agent: chatAgent(agent, style.Locale), Text: truncate(strings.TrimSpace(q.Question), 800),
		Conversation: "desk", Intent: domain.IntentQuestion, Topic: "general", ResponderRole: domain.RolePrimary,
		History: []ChatHistoryItem{}, PriorReplies: []ChatHistoryItem{}, Agents: []RouteAgent{},
		Locale: style.Locale, Tone: style.ToneFor(agent.ID),
		Desk: &DeskContext{Department: q.Department, Passages: q.Passages},
	}
	res, ex := o.chatReserve(ctx, agent.ID, domain.UsageChat, req)
	if ex != nil {
		return DeskAnswer{}, ErrDeskUnavailable
	}
	cctx, cancel := context.WithTimeout(ctx, o.chatTimeout())
	resp, err := cr.ChatReply(cctx, req)
	cancel()
	if err != nil {
		res.Release()
		o.log.Warn("desk reply failed", "agent", agent.ID, "err", err)
		return DeskAnswer{}, ErrDeskUnavailable
	}
	o.chatRecordUsage(ctx, agent.ID, resp.Usage, res)
	return DeskAnswer{Text: strings.TrimSpace(resp.Text), Cites: resp.Cites, Escalate: resp.Escalate}, nil
}
