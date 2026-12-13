package slo

import (
	"fmt"
	"io"
	"sort"
	"strings"
)

// label escapes a label value as the Prometheus text format asks (backslash, double quote and new line).
func label(v string) string {
	v = strings.ReplaceAll(v, `\`, `\\`)
	v = strings.ReplaceAll(v, `"`, `\"`)
	v = strings.ReplaceAll(v, "\n", `\n`)
	v = strings.ReplaceAll(v, "\r", ``)
	return v
}

// WriteMetrics writes a report in the Prometheus text exposition format (version 0.0.4). Names and ids are the
// organization's own: the report never holds anything of another one.
func WriteMetrics(w io.Writer, rep Report) {
	type metric struct{ name, help, typ string }
	ms := []metric{
		{"wfai_tasks", "Tasks that ended in the window.", "gauge"},
		{"wfai_tasks_failed", "Tasks that failed in the window.", "gauge"},
		{"wfai_task_success_ratio", "Share of the tasks that ended well (0 to 1).", "gauge"},
		{"wfai_task_duration_seconds", "Duration of a task, by quantile.", "gauge"},
		{"wfai_task_cost_usd", "Average cost of a task in USD.", "gauge"},
		{"wfai_task_errors", "Failed tasks by error category.", "gauge"},
		{"wfai_approval_wait_seconds", "Time an approval waited for a person, by quantile.", "gauge"},
		{"wfai_slo_target_ratio", "The success objective of the entity (0 to 1).", "gauge"},
		{"wfai_slo_error_budget_consumed_ratio", "Share of the error budget already spent (1 or more: the objective is missed).", "gauge"},
		{"wfai_slo_burn_rate_24h", "Speed the error budget burned in the last day (1 = the allowed pace).", "gauge"},
		{"wfai_slo_alerts_open", "Open SLO alerts.", "gauge"},
	}
	lines := map[string][]string{}
	add := func(name string, lbl string, v float64) {
		lines[name] = append(lines[name], fmt.Sprintf("%s{%s} %s", name, lbl, num(v)))
	}
	rows := append(append([]Row{rep.Org}, rep.Departments...), rep.Agents...)
	for _, r := range rows {
		base := fmt.Sprintf(`scope="%s",id="%s",name="%s"`, r.Scope, label(r.ID), label(r.Name))
		add("wfai_tasks", base, float64(r.Tasks))
		add("wfai_tasks_failed", base, float64(r.Failed))
		if r.Tasks > 0 {
			add("wfai_task_success_ratio", base, r.SuccessRate)
			add("wfai_task_cost_usd", base, r.CostPerTask)
			add("wfai_task_duration_seconds", base+`,quantile="0.5"`, float64(r.P50MS)/1000)
			add("wfai_task_duration_seconds", base+`,quantile="0.95"`, float64(r.P95MS)/1000)
		}
		cats := make([]string, 0, len(r.Errors))
		for c := range r.Errors {
			cats = append(cats, c)
		}
		sort.Strings(cats)
		for _, c := range cats {
			add("wfai_task_errors", base+fmt.Sprintf(`,category="%s"`, label(c)), float64(r.Errors[c]))
		}
		if r.Approvals > 0 {
			add("wfai_approval_wait_seconds", base+`,quantile="0.5"`, float64(r.WaitP50MS)/1000)
			add("wfai_approval_wait_seconds", base+`,quantile="0.95"`, float64(r.WaitP95MS)/1000)
		}
		if r.Target != nil {
			add("wfai_slo_target_ratio", base, r.Target.SuccessPct/100)
			if r.Status != StatusNoData {
				add("wfai_slo_error_budget_consumed_ratio", base, r.Consumed)
				add("wfai_slo_burn_rate_24h", base, r.Burn24h)
			}
		}
	}
	open := 0
	for _, a := range rep.Alerts {
		if a.State == "open" {
			open++
		}
	}
	add("wfai_slo_alerts_open", `scope="org"`, float64(open))
	for _, m := range ms {
		if len(lines[m.name]) == 0 {
			continue
		}
		fmt.Fprintf(w, "# HELP %s %s\n# TYPE %s %s\n", m.name, m.help, m.name, m.typ)
		for _, l := range lines[m.name] {
			fmt.Fprintln(w, l)
		}
	}
}

func num(v float64) string {
	return strings.TrimRight(strings.TrimRight(fmt.Sprintf("%.6f", v), "0"), ".")
}
