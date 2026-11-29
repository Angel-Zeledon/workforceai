package application

import (
	"context"
	"fmt"
	"strings"

	"aiworkforce/backend/internal/domain"
)

// RetryFailedTask is the accept action of failed-task suggestions (main.go installs it): the task runs again in its
// own request, with what was blocked behind it (RetryTask), instead of a new request asking why it failed. Same
// rules as a manual retry: people only, refused while the kill switch or a pause stop the agent. A suggestion stored
// before params existed names its task by agent and title (its signal key): the newest failed one of that agent.
func (o *Orchestrator) RetryFailedTask(ctx context.Context, it Initiative) (string, error) {
	id, _ := it.Work()
	if id == "" {
		id = o.lastFailedTask(ctx, it)
	}
	if id == "" {
		return "", fmt.Errorf("%w: the failed task of this suggestion no longer exists", domain.ErrNotFound)
	}
	res, err := o.RetryTask(ctx, id)
	if err != nil {
		return "", err
	}
	return res.Task.RequestID, nil
}

func (o *Orchestrator) lastFailedTask(ctx context.Context, it Initiative) string {
	title, ok := strings.CutPrefix(it.SignalKey, it.AgentID+":")
	if !ok || it.AgentID == "" {
		return ""
	}
	ts, err := o.store.ListTasks(ctx, o.org(ctx), it.AgentID, string(domain.TaskFailed))
	if err != nil {
		return ""
	}
	var best domain.Task
	for _, t := range ts {
		if t.Status == domain.TaskFailed && strings.EqualFold(t.Title, title) && (best.ID == "" || t.CreatedAt.After(best.CreatedAt)) {
			best = t
		}
	}
	return best.ID
}
