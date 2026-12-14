package slo

import (
	"context"
	"time"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/domain"
)

// TracesSince is the optional capability of the stores that keep the thought audit (both of ours do): the runtime calls
// since a moment, newest first. It gives the reason a task failed.
type TracesSince interface {
	TracesSince(ctx context.Context, org string, since time.Time, limit int) ([]application.Trace, error)
}

// StoreSource reads the tasks and approvals the platform already keeps.
type StoreSource struct {
	Store  application.Store
	Traces TracesSince // nil: failed tasks are counted without a category ("other")
}

var _ Source = StoreSource{}

// Samples returns the tasks that ended since a moment and the approvals that were decided since then.
func (s StoreSource) Samples(ctx context.Context, org string, since time.Time) ([]Sample, []Wait, error) {
	tasks, err := s.Store.ListTasks(ctx, org, "", "")
	if err != nil {
		return nil, nil, err
	}
	practice, err := application.PracticeIDs(ctx, s.Store, org) // practice work never counts toward an objective
	if err != nil {
		return nil, nil, err
	}
	kept := tasks[:0:0]
	for _, t := range tasks {
		if !practice[t.RequestID] {
			kept = append(kept, t)
		}
	}
	tasks = kept
	failure := map[string]string{} // task -> the text of its last failed call
	if s.Traces != nil {
		trs, err := s.Traces.TracesSince(ctx, org, since, 5000)
		if err != nil {
			return nil, nil, err
		}
		for i := len(trs) - 1; i >= 0; i-- { // oldest first: the last one wins
			if trs[i].Status == "error" || trs[i].Error != "" {
				failure[trs[i].TaskID] = trs[i].Error
			}
		}
	}
	office := map[string]string{}
	agentOf := map[string]string{}
	var out []Sample
	for _, t := range tasks {
		office[t.ID], agentOf[t.ID] = t.OfficeID, t.AgentID
		if t.Status != domain.TaskDone && t.Status != domain.TaskFailed {
			continue
		}
		at, started := t.CreatedAt, t.CreatedAt
		if t.FinishedAt != nil {
			at = *t.FinishedAt
		}
		if t.StartedAt != nil {
			started = *t.StartedAt
		}
		if at.Before(since) {
			continue
		}
		x := Sample{AgentID: t.AgentID, OfficeID: t.OfficeID, At: at, OK: t.Status == domain.TaskDone, LatencyMS: max(at.Sub(started).Milliseconds(), 0), CostUSD: t.CostUSD}
		if !x.OK {
			x.ErrorKind = Categorize(failure[t.ID])
		}
		out = append(out, x)
	}
	aps, err := s.Store.ListApprovals(ctx, org, "")
	if err != nil {
		return nil, nil, err
	}
	var waits []Wait
	for _, a := range aps {
		if a.ResolvedAt == nil || a.ResolvedAt.Before(since) {
			continue
		}
		agent := a.AgentID
		if agent == "" {
			agent = agentOf[a.TaskID]
		}
		waits = append(waits, Wait{AgentID: agent, OfficeID: office[a.TaskID], At: *a.ResolvedAt, WaitMS: max(a.ResolvedAt.Sub(a.CreatedAt).Milliseconds(), 0)})
	}
	return out, waits, nil
}
