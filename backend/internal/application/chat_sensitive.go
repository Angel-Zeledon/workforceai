package application

import "context"

// SensitiveGuard (internal/hrlegal, owner decision 2026-12-13): when a person writes about harassment, violence,
// discrimination, health or a report of wrongdoing, the turn stops BEFORE routing: no agent, no model, no task and no
// memory see the text; the person gets an orientation to the COMPANY's own confidential channel. The platform is not the
// whistleblowing channel and never records or investigates a report.
type SensitiveGuard interface {
	// Route answers (reply, true) when the text is a sensitive narrative. office is where it was written ("" = the single
	// entry), person the user id (to find their country).
	Route(ctx context.Context, org, office, person, locale, text string) (string, bool)
}

// SetSensitiveGuard installs the guard (nil removes it).
func (o *Orchestrator) SetSensitiveGuard(g SensitiveGuard) { o.sensitive = g }

// chatDetectSensitive decides, when the message is posted and BEFORE it is stored, whether it is a sensitive narrative. If so
// the stored message is only a placeholder and the text is dropped from the turn (nothing downstream can see it); only the
// category is audited by the guard, never the text.
func (o *Orchestrator) chatDetectSensitive(ctx context.Context, t *chatTurn) {
	if o.sensitive == nil {
		return
	}
	reply, hit := o.sensitive.Route(ctx, o.org(ctx), RequestOfficeFrom(ctx), PersonID(ActorFrom(ctx, "")), t.loc, t.text)
	if !hit {
		return
	}
	t.sensitive, t.sensitiveReply = true, reply
	t.text, t.said = "", ""
}

// chatSensitive stops the turn with the orientation to the company's own channel: no agent, no router, no task, no memory.
func (o *Orchestrator) chatSensitive(ctx context.Context, t *chatTurn) bool {
	if !t.sensitive {
		return false
	}
	o.chatSystem(ctx, t, t.sensitiveReply)
	return true
}
