package main

import (
	"context"
	"strconv"
	"strings"
	"time"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/bizrec"
	"aiworkforce/backend/internal/connections"
	"aiworkforce/backend/internal/directionops"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/offices"
	"aiworkforce/backend/internal/outcomes"
)

// The data a key result reads, always under the permissions of the person who looks (never a service account):
//
//	outcome    a measure of the agents' work of a department (Ref = metric, Query = department; empty = the whole
//	           company). Read by the owner, the administrators and the people who lead that department (or one above it),
//	           the same rule as the results screen.
//	usage      how much the department's agents did (same rule).
//	connector  one number from a read-only query on a company database connection. Connections are managed by the
//	           administrators, so only they may attach or read it.
type okrSources struct {
	drive   directionops.SourceReader
	store   application.Store
	offices *offices.Service
	conns   *connections.Service
	now     func() time.Time
}

func (o okrSources) clock() time.Time {
	if o.now != nil {
		return o.now()
	}
	return time.Now()
}

// metrics of the outcome source and of the usage source.
var okrOutcomeMetrics = map[string]bool{"unattended_pct": true, "exception_pct": true, "rework_pct": true, "on_time_pct": true, "cycle_median_hours": true, "cases": true, "done": true}
var okrUsageMetrics = map[string]bool{"tasks_done": true, "active_agents": true}

// mayReadOffice: the owner and the administrators read any department; a leader reads their own branch (the department
// and the ones below it); the company as a whole (no department) is the administrators'.
func (o okrSources) mayReadOffice(ctx context.Context, org string, a bizrec.Actor, office string) (*offices.Model, string, bool) {
	if o.offices == nil {
		return nil, "", false
	}
	m, err := o.offices.Model(ctx, org)
	if err != nil || m == nil {
		return nil, "", false
	}
	if office == "" || office == offices.GeneralID {
		return m, offices.GeneralID, a.Admin
	}
	if _, ok := m.Office(office); !ok {
		return m, office, false
	}
	if a.Admin {
		return m, office, true
	}
	for _, x := range m.Offices() {
		if x.ID != offices.GeneralID && m.IsLead(a.ID, x.ID) && (x.ID == office || m.IsAncestor(x.ID, office)) {
			return m, office, true
		}
	}
	return m, office, false
}

func (o okrSources) Can(ctx context.Context, org string, a bizrec.Actor, s directionops.Source) bool {
	switch s.Kind {
	case directionops.SrcOutcome, directionops.SrcUsage:
		if (s.Kind == directionops.SrcOutcome && !okrOutcomeMetrics[s.Ref]) || (s.Kind == directionops.SrcUsage && !okrUsageMetrics[s.Ref]) || o.store == nil {
			return false
		}
		_, _, ok := o.mayReadOffice(ctx, org, a, strings.TrimSpace(s.Query))
		return ok
	case directionops.SrcConnector:
		if !a.Admin || o.conns == nil {
			return false
		}
		c, err := o.conns.Store.GetConnection(ctx, org, s.Ref)
		return err == nil && c.Provider == connections.DatabaseProvider && c.Status == connections.StatusActive
	default:
		if o.drive == nil {
			return false
		}
		return o.drive.Can(ctx, org, a, s)
	}
}

func (o okrSources) Read(ctx context.Context, org string, a bizrec.Actor, s directionops.Source) (float64, error) {
	if !o.Can(ctx, org, a, s) {
		return 0, directionops.ErrNoAccess
	}
	switch s.Kind {
	case directionops.SrcOutcome, directionops.SrcUsage:
		return o.readWork(ctx, org, a, s)
	case directionops.SrcConnector:
		res, err := o.conns.DatabaseQuery(ctx, org, s.Ref, a.ID, s.Query)
		if err != nil || res.Error != nil || len(res.Rows) == 0 || len(res.Rows[0]) == 0 || res.Rows[0][0] == nil {
			return 0, domain.ErrInvalid
		}
		v, err := strconv.ParseFloat(strings.TrimSpace(*res.Rows[0][0]), 64)
		if err != nil {
			return 0, domain.ErrInvalid
		}
		return v, nil
	default:
		return o.drive.Read(ctx, org, a, s)
	}
}

// readWork computes the figure from the finished tasks of the last 30 days of the department and everything under it.
func (o okrSources) readWork(ctx context.Context, org string, a bizrec.Actor, s directionops.Source) (float64, error) {
	m, office, _ := o.mayReadOffice(ctx, org, a, strings.TrimSpace(s.Query))
	tasks, err := o.store.ListTasks(ctx, org, "", "")
	if err != nil {
		return 0, err
	}
	aps, err := o.store.ListApprovals(ctx, org, string(domain.ApprovalRejected))
	if err != nil {
		return 0, err
	}
	rejected := map[string]bool{}
	for _, ap := range aps {
		if ap.Status == domain.ApprovalRejected {
			rejected[ap.TaskID] = true
		}
	}
	inBranch := func(id string) bool {
		if office == offices.GeneralID {
			return true
		}
		return id == office || m.IsAncestor(office, id)
	}
	to := o.clock().UTC()
	from := to.AddDate(0, 0, -outcomes.DefaultWindowDays)
	var outs []outcomes.Outcome
	agents := map[string]bool{}
	for _, t := range tasks {
		if t.FinishedAt == nil || t.FinishedAt.Before(from) || !t.FinishedAt.Before(to.Add(time.Second)) {
			continue
		}
		oid := t.OfficeID
		if oid == "" {
			oid = offices.GeneralID
		}
		if !inBranch(oid) {
			continue
		}
		oc := outcomes.Classify(t, rejected[t.ID])
		if !oc.Counted {
			continue
		}
		outs = append(outs, oc)
		if oc.Done {
			agents[t.AgentID] = true
		}
	}
	ms := outcomes.Measure(outs, nil)
	pv := func(p *float64) (float64, error) {
		if p == nil {
			return 0, domain.ErrInvalid // too few cases to give a percentage: nothing is invented
		}
		return *p, nil
	}
	switch s.Ref {
	case "unattended_pct":
		return pv(ms.UnattendedPct)
	case "exception_pct":
		return pv(ms.ExceptionPct)
	case "rework_pct":
		return pv(ms.ReworkPct)
	case "on_time_pct":
		return pv(ms.OnTimePct)
	case "cycle_median_hours":
		return pv(ms.CycleMedianHours)
	case "cases":
		return float64(ms.Cases), nil
	case "done", "tasks_done":
		return float64(ms.Done), nil
	case "active_agents":
		return float64(len(agents)), nil
	}
	return 0, domain.ErrInvalid
}
