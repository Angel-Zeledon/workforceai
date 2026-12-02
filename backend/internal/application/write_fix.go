package application

import (
	"context"
	"fmt"
	"strings"

	"aiworkforce/backend/internal/domain"
)

// A file the agent asked to save and that failed (QA 2026-12-01: a cash-flow xlsx was refused and the task still
// finished "done" without it, the report silent about it). The agent gets ONE round with the error to correct the
// document; only file writes of that answer are executed. If it fails again, the result says so plainly.

type failedWrite struct {
	tool, action, path, reason string
}

// isFileWrite: a drive write whose failure the agent can correct (wrong document shape, bad formula, bad path).
func isFileWrite(tr ToolRequest) bool {
	if tr.Tool != "fs" {
		return false
	}
	switch tr.Action {
	case "write", "write_document", "edit":
		return true
	}
	return false
}

func (rs *run) noteFailedWrite(taskID string, tr ToolRequest, reason string) {
	path, _ := tr.Args["path"].(string)
	prev, _ := rs.failedWrites.Load(taskID)
	list, _ := prev.([]failedWrite)
	rs.failedWrites.Store(taskID, append(list, failedWrite{tool: tr.Tool, action: tr.Action, path: path, reason: truncate(reason, 400)}))
}

func (rs *run) takeFailedWrites(taskID string) []failedWrite {
	v, ok := rs.failedWrites.LoadAndDelete(taskID)
	if !ok {
		return nil
	}
	list, _ := v.([]failedWrite)
	return list
}

// fixFailedWrites gives the agent one round to correct the files that failed to save; what still fails is written
// into the task's result.
func (o *Orchestrator) fixFailedWrites(ctx context.Context, rs *run, t *domain.Task, agent domain.Agent, in RunTaskRequest) Outcome {
	failed := rs.takeFailedWrites(t.ID)
	if len(failed) == 0 || ctx.Err() != nil {
		return OutcomeDone
	}
	var lines []string
	for _, f := range failed {
		lines = append(lines, fmt.Sprintf("- %s.%s %s: %s", f.tool, f.action, f.path, f.reason))
	}
	in2 := in
	in2.Task.Description = strings.TrimSpace(in.Task.Description + "\n\nINTENTO ANTERIOR: estas acciones para guardar archivos FALLARON:\n" +
		strings.Join(lines, "\n") + "\nCorrige el documento segun el motivo y vuelve a pedir SOLO esas acciones; tu resultado ya quedo registrado.")
	if o.admitTask(ctx, rs, *t) {
		if res, err := o.reserveOrPause(ctx, rs, agent.ID, t.ID, domain.UsageRunTask); err == nil {
			var next RunTaskResponse
			err = o.call(ctx, "run-task", func(c context.Context) (err error) {
				next, err = o.rtRunTask(c, rs, "write-fix", in2)
				return err
			})
			if err != nil {
				res.Release()
			} else {
				o.recordUsage(ctx, rs, t.ID, agent.ID, domain.UsageRunTask, next.Usage, next.ToolRequests, res)
				var writes []ToolRequest
				for _, tr := range next.ToolRequests {
					if isFileWrite(tr) {
						writes = append(writes, tr)
					}
				}
				if len(writes) > 0 {
					if out := o.handleTools(ctx, rs, t, agent, writes); out != OutcomeDone {
						return out
					}
				}
			}
		}
	}
	// what still failed is visible in the result (and so in the report): never a silent missing file
	for _, f := range rs.takeFailedWrites(t.ID) {
		if t.Output != nil {
			t.Output.Findings = append(t.Output.Findings, fmt.Sprintf("No se pudo guardar el archivo %s: %s", f.path, f.reason))
		}
	}
	return OutcomeDone
}
