package opsit

import (
	"context"
	"sort"
	"time"
)

// Success metrics per area (change 19 and section E of the audit), for the leader of the department. They are about the
// work and the department, never about a person: there is no breakdown by individual, and an employee never sees them. The
// first time an area is measured the result is kept as the baseline (week 0), and every later reading shows it next to it.

// Metric is one number.
type Metric struct {
	Key      string  `json:"key"`
	Value    float64 `json:"value"`
	Unit     string  `json:"unit"` // count | pct | minutes | hours | money
	Baseline float64 `json:"baseline"`
	// Good says which way is better: up | down | "" (neutral).
	Good string `json:"good,omitempty"`
}

// MetricsView is the panel of one area.
type MetricsView struct {
	Area     string    `json:"area"` // ops | it
	Dept     string    `json:"dept"`
	Days     int       `json:"days"`
	Items    []Metric  `json:"items"`
	Baseline time.Time `json:"baseline_at"`
}

func median(v []float64) float64 {
	if len(v) == 0 {
		return 0
	}
	sort.Float64s(v)
	return v[len(v)/2]
}

func pct(n, d int) float64 {
	if d == 0 {
		return 0
	}
	return float64(n) / float64(d) * 100
}

// OpsMetrics measures the work of an Operations department over the last `days` days.
func (s *Service) OpsMetrics(ctx context.Context, org string, a Actor, dept string, days int) (MetricsView, error) {
	if !a.manages(dept) {
		return MetricsView{}, forbidden("Las métricas del área las ve su líder.")
	}
	if days <= 0 || days > 365 {
		days = 30
	}
	since := s.now().AddDate(0, 0, -days)
	caps, err := loadAll[Capture](ctx, s, org, KindCapture)
	if err != nil {
		return MetricsView{}, err
	}
	var total, confirmed, edited, flagged, cells, notices, noticesOK int
	var mins []float64
	var accSum float64
	var accN int
	users := map[string]bool{}
	since28 := s.now().AddDate(0, 0, -28)
	for _, c := range caps {
		if c.Dept != dept {
			continue
		}
		if c.CreatedAt.After(since28) {
			users[c.By] = true
		}
		if c.CreatedAt.Before(since) {
			continue
		}
		total++
		if c.Status != CapConfirmed {
			continue
		}
		confirmed++
		if c.Edited {
			edited++
		}
		if c.ConfirmedAt != nil {
			mins = append(mins, c.ConfirmedAt.Sub(c.CreatedAt).Minutes())
		}
		switch c.Kind {
		case CapMaintenance:
			notices++
			if !c.Edited {
				noticesOK++
			}
		case CapCount:
			cells += len(c.Rows) * max(len(c.Header), 1)
			flagged += len(c.Flags)
			if rec, err := Reconcile(c.Header, c.Rows, ReconcileOptions{TolerancePct: 2}); err == nil && rec.Compared > 0 {
				accSum += rec.Accuracy
				accN++
			}
		}
	}
	runs, _ := loadAll[SOPRun](ctx, s, org, KindSOPRun)
	runsDone, runsAll := 0, 0
	for _, r := range runs {
		if r.Dept != dept {
			continue
		}
		if r.StartedAt.After(since28) {
			users[r.By] = true
		}
		if r.StartedAt.After(since) {
			runsAll++
			if r.Status == "completed" {
				runsDone++
			}
		}
	}
	sops, _ := loadAll[SOP](ctx, s, org, KindSOP)
	expired := 0
	for _, p := range sops {
		if p.Dept == dept && p.Status == SOPPublished && s.stateOf(p.ReviewBy) == ValidityExpired {
			expired++
		}
	}
	members := 0
	if s.People != nil {
		members = len(s.People.Members(ctx, org, dept))
	}
	items := []Metric{
		{Key: "capture_minutes", Value: median(mins), Unit: "minutes", Good: "down"},
		{Key: "captures_confirmed", Value: float64(confirmed), Unit: "count", Good: "up"},
		{Key: "captures_edited_pct", Value: pct(edited, confirmed), Unit: "pct", Good: "down"},
		{Key: "count_accuracy_pct", Value: func() float64 {
			if accN == 0 {
				return 0
			}
			return accSum / float64(accN) * 100
		}(), Unit: "pct", Good: "up"},
		{Key: "count_flagged_cells_pct", Value: pct(flagged, cells), Unit: "pct", Good: "down"},
		{Key: "notices_accepted_pct", Value: pct(noticesOK, notices), Unit: "pct", Good: "up"},
		{Key: "sop_runs_completed_pct", Value: pct(runsDone, runsAll), Unit: "pct", Good: "up"},
		{Key: "sop_expired", Value: float64(expired), Unit: "count", Good: "down"},
		{Key: "active_users_28d_pct", Value: pct(len(users), members), Unit: "pct", Good: "up"},
	}
	return s.withBaseline(ctx, org, MetricsView{Area: "ops", Dept: dept, Days: days, Items: items}), nil
}

// ITMetrics measures IT over the last `days` days.
func (s *Service) ITMetrics(ctx context.Context, org string, a Actor, days int) (MetricsView, error) {
	if !s.isIT(ctx, org, a) && !a.Business {
		return MetricsView{}, forbidden("Las métricas de TI las ve TI o la dirección.")
	}
	if days <= 0 || days > 365 {
		days = 30
	}
	now := s.now()
	since := now.AddDate(0, 0, -days)
	st, _ := s.DeskSettings(ctx, org)
	tks, err := loadAll[Ticket](ctx, s, org, KindTicket)
	if err != nil {
		return MetricsView{}, err
	}
	var n, replied, repliedOK, resolved, resolvedOK, handed int
	var res []float64
	for _, t := range tks {
		if t.CreatedAt.Before(since) {
			continue
		}
		n++
		c := Clock(t, st, now)
		if t.FirstReplyAt != nil {
			replied++
			if !c.RespondBreached {
				repliedOK++
			}
		}
		if t.ResolvedAt != nil {
			resolved++
			if !c.ResolveBreached {
				resolvedOK++
			}
			res = append(res, t.ResolvedAt.Sub(t.CreatedAt).Hours())
		}
		if t.ITSMRef != "" {
			handed++
		}
	}
	reqs, _ := loadAll[AccessRequest](ctx, s, org, KindAccessReq)
	var joinH []float64
	leavers, leaversOnTime, leaversLate := 0, 0, 0
	for _, r := range reqs {
		if r.CreatedAt.Before(since) {
			continue
		}
		switch r.Kind {
		case AccessLeaver:
			leavers++
			if r.CompletedAt != nil && r.DueAt != nil && !r.CompletedAt.After(*r.DueAt) {
				leaversOnTime++
			}
			if r.CompletedAt == nil && r.DueAt != nil && now.After(*r.DueAt) {
				leaversLate++
			}
		case AccessJoiner:
			if r.CompletedAt != nil {
				joinH = append(joinH, r.CompletedAt.Sub(r.CreatedAt).Hours())
			}
		}
	}
	rfcs, _ := loadAll[RFC](ctx, s, org, KindRFC)
	rfcN, rfcFailed := 0, 0
	for _, r := range rfcs {
		if r.CreatedAt.After(since) && r.Status != RFCDraft {
			rfcN++
			if r.Status == RFCFailed {
				rfcFailed++
			}
		}
	}
	ghosts, _ := s.GhostAccess(ctx, org, Actor{Platform: true})
	items := []Metric{
		{Key: "tickets", Value: float64(n), Unit: "count"},
		{Key: "tickets_first_reply_in_sla_pct", Value: pct(repliedOK, replied), Unit: "pct", Good: "up"},
		{Key: "tickets_resolved_in_sla_pct", Value: pct(resolvedOK, resolved), Unit: "pct", Good: "up"},
		{Key: "ticket_resolve_hours", Value: median(res), Unit: "hours", Good: "down"},
		{Key: "tickets_handed_to_itsm", Value: float64(handed), Unit: "count"},
		{Key: "joiner_access_hours", Value: median(joinH), Unit: "hours", Good: "down"},
		{Key: "leavers_same_day_pct", Value: pct(leaversOnTime, leavers), Unit: "pct", Good: "up"},
		{Key: "leavers_overdue", Value: float64(leaversLate), Unit: "count", Good: "down"},
		{Key: "ghost_people", Value: float64(len(ghosts)), Unit: "count", Good: "down"},
		{Key: "rfc_failed_pct", Value: pct(rfcFailed, rfcN), Unit: "pct", Good: "down"},
	}
	if inv, err := s.Inventory(ctx, org, Actor{Platform: true}); err == nil {
		wasted := 0.0
		for _, v := range inv.WastedByCurrent {
			wasted += v
		}
		items = append(items, Metric{Key: "licenses_unused_value", Value: wasted, Unit: "money", Good: "down"},
			Metric{Key: "assets_without_owner", Value: float64(len(inv.NoOwner)), Unit: "count", Good: "down"})
	}
	return s.withBaseline(ctx, org, MetricsView{Area: "it", Days: days, Items: items}), nil
}

type baseline struct {
	At     time.Time          `json:"at"`
	Values map[string]float64 `json:"values"`
}

// withBaseline keeps the first reading of an area as its week 0 and puts it next to the later ones.
func (s *Service) withBaseline(ctx context.Context, org string, v MetricsView) MetricsView {
	id := "baseline:" + v.Area + ":" + v.Dept
	b, ok, _ := load[baseline](ctx, s, org, KindStamp, id)
	if !ok {
		b = baseline{At: s.now(), Values: map[string]float64{}}
		for _, m := range v.Items {
			b.Values[m.Key] = m.Value
		}
		_ = s.put(ctx, org, KindStamp, id, v.Dept, "", "system", b)
	}
	for i := range v.Items {
		v.Items[i].Baseline = b.Values[v.Items[i].Key]
	}
	v.Baseline = b.At
	return v
}
