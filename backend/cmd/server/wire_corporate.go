package main

import (
	"context"
	"encoding/json"
	"slices"
	"strings"
	"time"

	"aiworkforce/backend/internal/api"
	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/approvalsla"
	"aiworkforce/backend/internal/contract"
	"aiworkforce/backend/internal/deptstart"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/governance"
	"aiworkforce/backend/internal/infrastructure/postgres"
	"aiworkforce/backend/internal/offices"
	"aiworkforce/backend/internal/procurement"
	"aiworkforce/backend/internal/rollout"
)

// wireCorporate mounts the corporate features (migrations 1320-1329): the deployment by waves, the invoices and annual
// budgets, the approval SLAs. Without the offices model there is no department to plan, so nothing is mounted.
func wireCorporate(deps *api.Deps, pg *postgres.Store, store application.Store, rec *application.Recorder, orch *application.Orchestrator,
	officesSvc *offices.Service, auditSvc *application.AuditService) {
	if officesSvc == nil {
		return
	}
	corp := &api.CorporateDeps{}
	audit := func(ctx context.Context, org, action, id string, d map[string]any) {
		if rec != nil {
			rec.Audit(application.WithOrg(ctx, org), domain.AuditLog{Actor: application.ActorFrom(ctx, "system"), Action: action, Entity: "rollout", EntityID: id, Details: d})
		}
	}
	tree := &rollout.OfficesTree{Svc: officesSvc}
	rs := &rollout.Service{Tree: tree, Audit: audit}
	if pg != nil {
		rs.Store = &rollout.PG{DB: pg}
	} else {
		rs.Store = rollout.NewMem()
	}
	rs.Metrics = &rolloutMetrics{offices: officesSvc, store: store, audit: auditSvc, deps: deps}
	corp.Rollout = rs
	if orch != nil {
		orch.SetUseGate(rs) // every chat turn and every request passes the gate (application/use_gate.go)
	}
	ps := &procurement.Service{Contracts: deps.Contracts, Tree: tree, Audit: func(ctx context.Context, org, action, entity, id string, d map[string]any) {
		if rec != nil {
			rec.Audit(application.WithOrg(ctx, org), domain.AuditLog{Actor: application.ActorFrom(ctx, "system"), Action: action, Entity: entity, EntityID: id, Details: d})
		}
	}}
	if pg != nil {
		ps.Store = &procurement.PG{DB: pg}
	} else {
		ps.Store = procurement.NewMem()
	}
	corp.Procurement = ps
	sla := &approvalsla.Service{Tree: tree, Audit: func(ctx context.Context, org, action, id string, d map[string]any) {
		if rec != nil {
			rec.Audit(application.WithOrg(ctx, org), domain.AuditLog{Actor: application.ActorFrom(ctx, "system"), Action: action, Entity: "approval_sla", EntityID: id, Details: d})
		}
	}}
	if pg != nil {
		sla.Store = &approvalsla.PG{DB: pg}
	} else {
		sla.Store = approvalsla.NewMem()
	}
	corp.ApprovalSLA = sla
	if orch != nil { // the plazo of an approval is the strictest of its department, the ones above it and the organization
		orch.SetApprovalSLA(func(ctx context.Context, org string, ap domain.Approval) (int, int) {
			dept := ""
			if m := tree.Model(ctx, org); m != nil && ap.AgentID != "" {
				dept = m.Agent(ap.AgentID).OfficeID
			}
			return sla.Effective(ctx, org, dept)
		})
	}
	if orch != nil && deps.Contracts != nil {
		bindAnnualBudget(orch, ps, deps.Contracts, officesSvc)
	}
	deps.Corporate = corp
}

// bindAnnualBudget makes the month of the approved annual budget the monthly limit of each department in the budget
// guard: the limit in force is the strictest of the one set by hand and the plan's. What happens at the limit stays
// with the cap's own mode (warn, ask for the overrun, stop). A month of 0 in an approved plan is a limit of one cent,
// not «no limit».
func bindAnnualBudget(orch *application.Orchestrator, ps *procurement.Service, cs contract.Store, officesSvc *offices.Service) {
	b := orch.Budget()
	prev := b.DepartmentLimitsFor
	dir := governance.OfficeDirectory{Svc: officesSvc}
	b.DepartmentLimitsFor = func(ctx context.Context, org string) map[string]float64 {
		var base map[string]float64
		if prev != nil {
			base = prev(ctx, org)
		}
		limits, _, ok := ps.MonthLimits(ctx, org, time.Now())
		if !ok {
			return base
		}
		c, has, err := cs.GetContract(ctx, org)
		if err != nil || !has || c.RatePerCostUSD <= 0 {
			return base // without the contract's rate the plan cannot be turned into the model's cost
		}
		ds, err := dir.Departments(ctx, org)
		if err != nil {
			return base
		}
		out := map[string]float64{}
		for k, v := range base {
			out[k] = v
		}
		for _, d := range ds {
			cents, in := limits[d.ID]
			if !in {
				continue
			}
			usd := max(float64(cents)/100/c.RatePerCostUSD, 0.01/c.RatePerCostUSD)
			if cur, set := out[d.Key()]; !set || cur <= 0 || usd < cur {
				out[d.Key()] = usd
			}
		}
		return out
	}
}

// rolloutMetrics measures a wave from the data the product already keeps: the audit trail (who used which office), the
// approvals (how many were rejected), the denied tool uses (incidents) and the consumption (cost, in the contract's
// currency).
type rolloutMetrics struct {
	offices *offices.Service
	store   application.Store
	audit   *application.AuditService
	deps    *api.Deps
}

const rolloutAuditPages = 100

func (m *rolloutMetrics) Measure(ctx context.Context, org string, depts []string, from, to time.Time) (rollout.DeptMetrics, error) {
	var out rollout.DeptMetrics
	model, err := m.offices.Model(ctx, org)
	if err != nil {
		return out, err
	}
	// a department's work includes the branch below it
	in := map[string]bool{}
	for _, d := range depts {
		in[d] = true
		for _, c := range model.Descendants(d) {
			in[c] = true
		}
	}
	people := map[string]bool{}
	for _, d := range slices.Sorted(mapKeys(in)) {
		for _, o := range model.Offices() {
			if o.ID == d {
				for _, p := range o.Members {
					people[p] = true
				}
			}
		}
	}
	out.People = len(people)
	practice := map[string]bool{}
	if reqs, err := m.store.ListRequests(application.WithOrg(ctx, org), org); err == nil {
		practice = deptstart.PracticeRequests(reqs) // practice must not make a wave look adopted
	}
	agentIn := func(id string) bool { return in[model.Agent(id).OfficeID] }
	active := map[string]bool{}
	if m.audit != nil {
		for _, action := range []string{"chat.turn", "request.created", "tool.denied"} {
			cursor := ""
			for page := 0; page < rolloutAuditPages; page++ {
				res, err := m.audit.Query(ctx, domain.AuditQuery{Action: action, From: &from, To: &to, Limit: domain.MaxAuditPage, Cursor: cursor})
				if err != nil {
					return out, err
				}
				for _, e := range res.Items {
					if action == "request.created" && practice[e.RequestID] {
						continue
					}
					switch action {
					case "tool.denied": // the actor is the agent
						if agentIn(e.Actor) {
							out.Incidents++
						}
					default:
						var det struct {
							Office string `json:"office"`
						}
						if raw, err := json.Marshal(e.Details); err == nil {
							_ = json.Unmarshal(raw, &det)
						}
						d := det.Office
						if people[e.Actor] && (in[d] || d == "" || d == offices.GeneralID) {
							active[e.Actor] = true
							if action == "request.created" {
								out.Requests++
							}
						}
					}
				}
				if res.NextCursor == "" {
					break
				}
				cursor = res.NextCursor
			}
		}
	}
	out.ActivePeople = len(active)
	if aps, err := m.store.ListApprovals(application.WithOrg(ctx, org), org, ""); err == nil {
		for _, ap := range aps {
			if ap.CreatedAt.Before(from) || !ap.CreatedAt.Before(to) || ap.Status == domain.ApprovalPending || !agentIn(ap.AgentID) {
				continue
			}
			if ap.Note == application.ApprovalExpiredNote { // nobody answered: not a judgement of the agent's work
				continue
			}
			out.ApprovalsDecided++
			if ap.Status == domain.ApprovalRejected {
				out.Rejected++
			}
		}
	}
	if m.deps != nil && m.deps.Chargeback != nil && m.deps.Chargeback.Src != nil {
		if uses, err := m.deps.Chargeback.Src.Usage(ctx, org, from, to); err == nil {
			var usd float64
			for _, u := range uses {
				if practice[u.RequestID] {
					continue
				}
				off := u.OfficeID
				if off == "" {
					off = model.Agent(u.AgentID).OfficeID
				}
				if in[off] {
					usd += u.CostUSD
				}
			}
			out.Cost = usd * m.rate(ctx, org)
		}
	}
	return out, nil
}

// rate is the contract currency per 1 USD of cost (1 without a contract).
func (m *rolloutMetrics) rate(ctx context.Context, org string) float64 {
	if m.deps != nil && m.deps.Contracts != nil {
		if c, ok, err := m.deps.Contracts.GetContract(ctx, org); err == nil && ok && c.RatePerCostUSD > 0 {
			return c.RatePerCostUSD
		}
	}
	return 1
}

func mapKeys(m map[string]bool) func(yield func(string) bool) {
	return func(yield func(string) bool) {
		for k := range m {
			if !yield(k) {
				return
			}
		}
	}
}

var _ = strings.TrimSpace
