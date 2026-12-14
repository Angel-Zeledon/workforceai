package main

import (
	"context"
	"log/slog"
	"slices"
	"strings"
	"time"

	"aiworkforce/backend/internal/api"
	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/bizrec"
	"aiworkforce/backend/internal/deptops"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/infrastructure/postgres"
	"aiworkforce/backend/internal/offices"
	"aiworkforce/backend/internal/push"
	"aiworkforce/backend/internal/sanitize"
)

// wireDeptOps builds the Finanzas and Compras records (internal/deptops: month close, FP&A, supplier file, frameworks,
// orders, quotation table, spend) over the same record store as the rest of the departments (bizrec, migration 1500). The
// hourly scan sends the reminders (tasks of the close that are late, supplier documents that expire).
func wireDeptOps(ctx context.Context, log *slog.Logger, deps *api.Deps, pg *postgres.Store, rec *application.Recorder, store application.Store, officesSvc *offices.Service, pushSvc *push.Service, orgCfg *application.OrgConfig) {
	var st bizrec.Store = bizrec.NewMemStore()
	if pg != nil {
		st = &postgres.BizRecStore{S: pg}
	}
	core := bizrec.Core{Store: st,
		Audit: func(c context.Context, org, actor, action, id string, d map[string]any) {
			if rec != nil {
				rec.Audit(application.WithOrg(c, org), domain.AuditLog{Actor: actor, Action: action, Entity: "work_record", EntityID: id, Details: d})
			}
		},
		Accept: func(s string) bool {
			score, _ := sanitize.ScoreInjection(s)
			return score < sanitize.InjectionThreshold
		}}
	if officesSvc != nil {
		core.Guard.Offices = officesSvc.Model
	}
	svc := deptops.New(core)
	if deps.Direction != nil {
		svc.Budget = budgetRows{dir: deps}
	}
	if officesSvc != nil {
		svc.Leads = func(c context.Context, org, office string) []string {
			m, err := officesSvc.Model(c, org)
			if err != nil || m == nil {
				return nil
			}
			var out []string
			if o, ok := m.Office(office); ok {
				out = append(out, o.Leads...)
			}
			for _, u := range m.LeadsAbove(office) {
				if !slices.Contains(out, u) {
					out = append(out, u)
				}
			}
			return out
		}
	}
	// the company-wide supplier file is kept by the leaders of Compras and Finanzas (and the administrators)
	if officesSvc != nil {
		svc.OrgFile = func(c context.Context, org string, a bizrec.Actor) bool {
			m, err := officesSvc.Model(c, org)
			if err != nil || m == nil {
				return false
			}
			for _, o := range m.Offices() {
				n := bizrec.Fold(o.Name)
				for _, w := range []string{"compras", "procurement", "abastecimiento", "purchasing", "suprimentos", "finanzas", "finance", "financas", "contabilidad"} {
					if strings.Contains(n, w) && !o.General && m.IsLead(a.ID, o.ID) {
						return true
					}
				}
			}
			return false
		}
	}
	if pushSvc != nil {
		svc.Notify = func(c context.Context, org string, n deptops.Notice) {
			pushSvc.NotifyUsers(c, org, push.Message{Type: "deptops.notice", Title: noticeTitle(c, orgCfg, org, n.Title, n.Body), URL: n.URL}, n.To)
		}
	}
	deps.DeptOps = svc
	if lister := orgLister(store); lister != nil {
		svc.Orgs = func(c context.Context) []string {
			ids, _ := lister.ListOrgIDs(c)
			return ids
		}
		go func() {
			t := time.NewTicker(time.Hour)
			defer t.Stop()
			for {
				for _, org := range svc.Orgs(ctx) {
					if n, err := svc.ScanClose(ctx, org); err != nil {
						log.Warn("deptops: close reminders failed", "org", org, "err", err)
					} else if n > 0 {
						log.Info("deptops: close reminders sent", "org", org, "n", n)
					}
				}
				if n, err := svc.ScanAll(ctx, func(org, office string) []string { return svc.Leads(ctx, org, office) }); err != nil {
					log.Warn("deptops: supplier document alerts failed", "err", err)
				} else if n > 0 {
					log.Info("deptops: supplier document alerts sent", "n", n)
				}
				select {
				case <-ctx.Done():
					return
				case <-t.C:
				}
			}
		}()
	}
}

// budgetRows reads the budget sheet of a department under the permissions of the person (directionops).
type budgetRows struct{ dir *api.Deps }

func (b budgetRows) Rows(c context.Context, org string, a bizrec.Actor, office string, year int) ([]deptops.BudgetRow, string, bool, error) {
	sh, _, err := b.dir.Direction.Sheet(c, org, a, office, year)
	if err != nil {
		return nil, "", false, err
	}
	if len(sh.Lines) == 0 {
		return nil, sh.Currency, false, nil
	}
	by := map[string]*deptops.BudgetRow{}
	var order []string
	for _, l := range sh.Lines {
		r, ok := by[l.Category]
		if !ok {
			r = &deptops.BudgetRow{Category: l.Category}
			by[l.Category] = r
			order = append(order, l.Category)
		}
		for i, v := range l.Months {
			if v != nil {
				r.Months[i] += *v
			}
		}
	}
	rows := make([]deptops.BudgetRow, 0, len(order))
	for _, c := range order {
		rows = append(rows, *by[c])
	}
	return rows, sh.Currency, true, nil
}
