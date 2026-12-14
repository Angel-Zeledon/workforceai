package main

import (
	"context"
	"log/slog"
	"time"

	"aiworkforce/backend/internal/api"
	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/deptstart"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/infrastructure/postgres"
	"aiworkforce/backend/internal/offices"
	"aiworkforce/backend/internal/outcomes"
	"aiworkforce/backend/internal/pilots"
)

// wirePilots builds the bounded pilots (internal/pilots, migration 1242): the people named must belong to the company (the
// model of the offices is per organization), the criteria are measured with the results of the work and the usage ledger that
// already exist, and the reminders before the decision date run every few hours.
func wirePilots(ctx context.Context, log *slog.Logger, pg *postgres.Store, store application.Store, rec *application.Recorder, officesSvc *offices.Service,
	lister application.OrgLister, deps *api.Deps) {
	if officesSvc == nil {
		return
	}
	var st pilots.Store = pilots.NewMemStore()
	if pg != nil {
		st = &pilots.PgStore{DB: pg}
	}
	svc := &pilots.Service{Store: st, People: pilotPeople{officesSvc}, Tree: pilotTree{officesSvc}, Metrics: pilotMetrics{store: store, offices: officesSvc}, Logger: log,
		Audit: func(c context.Context, org, actor, action, id string, d map[string]any) {
			rec.Audit(application.WithOrg(c, org), domain.AuditLog{Actor: actor, Action: action, Entity: "pilot", EntityID: id, Details: d})
		}}
	svc.OtherUse = pilotDepartmentsInUse(store, svc.Tree)
	if lister != nil {
		svc.OrgIDs = lister.ListOrgIDs
		svc.Start(ctx, 0)
	}
	deps.Pilots = svc
	// department start (migration 1460): the first week, practice mode, success criteria and champions. The criteria are measured
	// with the same adapter as the pilots, which never counts practice work.
	var ds deptstart.Store = deptstart.NewMemStore()
	if pg != nil {
		ds = &deptstart.PgStore{DB: pg}
	}
	deps.DeptStart = ds
	deps.DeptMetrics = svc.Metrics
}

type pilotPeople struct{ svc *offices.Service }

func (p pilotPeople) Member(ctx context.Context, org, user string) (string, bool) {
	m, err := p.svc.Model(ctx, org)
	if err != nil {
		return "", false
	}
	x, ok := m.Person(user)
	if !ok {
		return "", false
	}
	if x.Name == "" {
		return user, true
	}
	return x.Name, true
}

type pilotTree struct{ svc *offices.Service }

func (t pilotTree) Exists(ctx context.Context, org, office string) bool {
	if office == offices.GeneralID {
		return true
	}
	m, err := t.svc.Model(ctx, org)
	if err != nil {
		return false
	}
	_, ok := m.Office(office)
	return ok
}

// Scope: the departments and everything below them; General is the whole company.
func (t pilotTree) Scope(ctx context.Context, org string, in []string) (map[string]bool, error) {
	m, err := t.svc.Model(ctx, org)
	if err != nil {
		return nil, err
	}
	out := map[string]bool{}
	for _, o := range in {
		if o == offices.GeneralID {
			out[offices.GeneralID], out[""] = true, true
			for _, of := range m.Offices() {
				out[of.ID] = true
			}
			continue
		}
		out[o] = true
		for _, d := range m.Descendants(o) {
			out[d] = true
		}
	}
	return out, nil
}

type pilotMetrics struct {
	store   application.Store
	offices *offices.Service
}

func inScope(scope map[string]bool, office string) bool {
	if office == "" {
		office = offices.GeneralID
	}
	return scope[office]
}

// Tasks measures the finished work of the departments of the pilot with the same reading as the results panel.
func (p pilotMetrics) Tasks(ctx context.Context, org string, scope map[string]bool, from, to time.Time) (outcomes.Measures, error) {
	tasks, err := p.store.ListTasks(ctx, org, "", "")
	if err != nil {
		return outcomes.Measures{}, err
	}
	reqs, err := p.store.ListRequests(ctx, org)
	if err != nil {
		return outcomes.Measures{}, err // not knowing which work is practice must not turn into a flattering figure
	}
	tasks = deptstart.WithoutPractice(tasks, deptstart.PracticeRequests(reqs))
	aps, err := p.store.ListApprovals(ctx, org, string(domain.ApprovalRejected))
	if err != nil {
		return outcomes.Measures{}, err
	}
	rejected := map[string]bool{}
	for _, ap := range aps {
		if ap.Status == domain.ApprovalRejected {
			rejected[ap.TaskID] = true
		}
	}
	var outs []outcomes.Outcome
	for _, t := range tasks {
		if t.FinishedAt == nil || t.FinishedAt.Before(from) || !t.FinishedAt.Before(to) || !inScope(scope, t.OfficeID) {
			continue
		}
		if o := outcomes.Classify(t, rejected[t.ID]); o.Counted {
			outs = append(outs, o)
		}
	}
	return outcomes.Measure(outs, nil), nil
}

// Usage adds the AI spent in the departments of the pilot and tells which of the named people used it.
func (p pilotMetrics) Usage(ctx context.Context, org string, scope map[string]bool, named []string, from, to time.Time) (pilots.Usage, error) {
	entries, err := p.store.ListUsage(ctx, org)
	if err != nil {
		return pilots.Usage{}, err
	}
	reqs, err := p.store.ListRequests(ctx, org)
	if err != nil {
		return pilots.Usage{}, err
	}
	practice := deptstart.PracticeRequests(reqs)
	want := map[string]bool{}
	for _, n := range named {
		want[n] = true
	}
	u := pilots.Usage{People: map[string]bool{}}
	for _, e := range entries {
		if e.TS.Before(from) || !e.TS.Before(to) || !inScope(scope, e.OfficeID) || practice[e.RequestID] {
			continue
		}
		u.SpendUSD += e.CostUSD
		if e.UserID != "" && want[e.UserID] {
			u.People[e.UserID] = true
		}
	}
	return u, nil
}

// pilotDepartmentsInUse says whether anything outside the departments of the pilot was used in the last 30 days (usage of the
// AI): then the company is in use beyond the pilot and its data must not be deleted when the pilot ends.
func pilotDepartmentsInUse(store application.Store, tree pilots.Tree) func(ctx context.Context, org string, p pilots.Pilot) ([]string, error) {
	return func(ctx context.Context, org string, p pilots.Pilot) ([]string, error) {
		scope, err := tree.Scope(ctx, org, p.Offices)
		if err != nil {
			return nil, err
		}
		entries, err := store.ListUsage(ctx, org)
		if err != nil {
			return nil, err
		}
		cutoff := time.Now().AddDate(0, 0, -30)
		for _, e := range entries {
			if e.TS.After(cutoff) && !inScope(scope, e.OfficeID) {
				return []string{pilots.BlockDepartments}, nil
			}
		}
		return nil, nil
	}
}
