package application

import "context"

// UseGate (optional) is the deployment by waves (internal/rollout): it refuses the work asked from a department that is
// not in a started wave. Every way to start work goes through Submit or the chat turn, so the gate lives there and not
// in the HTTP handlers (a direct API call, the assistant, a project or a meeting cannot go around it).
type UseGate interface {
	Check(ctx context.Context, org, person, office string) error
}

// SetUseGate installs the deployment gate (nil removes it).
func (o *Orchestrator) SetUseGate(g UseGate) { o.useGate = g }

// checkUse applies the gate to the person and the office of ctx.
func (o *Orchestrator) checkUse(ctx context.Context) error {
	if o.useGate == nil {
		return nil
	}
	return o.useGate.Check(ctx, o.org(ctx), PersonID(ActorFrom(ctx, "")), RequestOfficeFrom(ctx))
}
