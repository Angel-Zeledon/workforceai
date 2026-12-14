package main

import (
	"context"
	"log/slog"
	"strings"
	"time"

	"aiworkforce/backend/internal/api"
	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/directory"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/infrastructure/postgres"
	"aiworkforce/backend/internal/offices"
	"aiworkforce/backend/internal/opsit"
	"aiworkforce/backend/internal/push"
)

// opsValidity wraps the passage search of the drive so the agents never cite a document past its review date. The drive
// is wired before the service exists: drive.go sets Inner, wireOpsIT sets V.
var opsValidity = &opsit.ValiditySearcher{}

// wireOpsIT builds the work of Operations and IT (internal/opsit, migration 1540) and connects it to what exists: the
// offices (who is who, the manager), the directory (joiner and mover open the access request; the leaver flow closes
// what the ledger says the person holds), the orchestrator's OCR (photos become drafts through the company's data
// policy, budget and zero retention), the desk (expired documents are never handed to the agent), the agents' passage
// search (same) and push (reminders). The hourly scan warns of SLAs and expired procedures.
func wireOpsIT(ctx context.Context, log *slog.Logger, pg *postgres.Store, store application.Store, rec *application.Recorder, deps *api.Deps,
	orch *application.Orchestrator, officesSvc *offices.Service, authStore auth.Store, pushSvc *push.Service) {
	if officesSvc == nil {
		return
	}
	var st opsit.Store = opsit.NewMem()
	if pg != nil {
		st = &opsit.PG{DB: pg}
	}
	svc := &opsit.Service{Store: st, People: opsPeople{off: officesSvc, auth: authStore, dir: deps.Directory},
		Audit: func(c context.Context, org, actor, action, entity, id string, d map[string]any) {
			rec.Audit(application.WithOrg(c, org), domain.AuditLog{Actor: actor, Action: action, Entity: entity, EntityID: id, Details: d})
		}}
	if orch != nil {
		svc.Reader = orch
	}
	if pushSvc != nil {
		svc.Notify = func(c context.Context, org string, n opsit.Notice) {
			title := n.Title
			if n.Body != "" {
				title += ": " + n.Body
			}
			pushSvc.NotifyUsers(c, org, push.Message{Type: "opsit.notice", Title: title, URL: n.URL}, n.To)
		}
	}
	if deps.Gateway != nil && deps.Conns != nil {
		svc.ITSM = itsmGateway{gw: deps.Gateway, conns: deps.Conns} // a confirmed hand-off creates the ticket through the gateway
	}
	deps.OpsIT = svc
	opsValidity.V = svc
	if orch != nil {
		// the evidence chain too: a figure that cites a procedure past its review date has no source (and the person is told why)
		orch.SetDocValidity(func(c context.Context, org, path string) bool {
			s, ok := svc.Lookup(c, org, path)
			return ok && s.State == opsit.ValidityExpired
		})
	}
	if deps.Desk != nil {
		deps.Desk.InForce = func(c context.Context, org, path string) bool {
			s, ok := svc.Lookup(c, org, path)
			return ok && s.State == opsit.ValidityExpired
		}
	}
	if dir := deps.Directory; dir != nil {
		prev := dir.OnLeave
		dir.OnLeave = func(c context.Context, org, actor, user string, res directory.LeaveResult) {
			if prev != nil {
				prev(c, org, actor, user, res)
			}
			if _, err := svc.OpenLeaver(c, org, actor, user, res.Agents, res.Credentials); err != nil {
				log.Warn("opsit: the leaver access request could not be opened", "err", err)
			}
		}
		dir.OnMove = func(c context.Context, org, actor, user, from, to string) {
			if _, err := svc.OnJoin(c, org, actor, user, "", from); err != nil {
				log.Warn("opsit: the joiner access request could not be opened", "err", err)
			}
		}
	}
	if lister := orgLister(store); lister != nil {
		go func() {
			t := time.NewTicker(time.Hour)
			defer t.Stop()
			for {
				if ids, err := lister.ListOrgIDs(ctx); err == nil {
					for _, org := range ids {
						if _, err := svc.Sweep(ctx, org); err != nil {
							log.Warn("opsit: the SLA scan failed", "org", org, "err", err)
						}
						if _, err := svc.SweepValidity(ctx, org); err != nil {
							log.Warn("opsit: the validity scan failed", "org", org, "err", err)
						}
					}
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

// opsPeople answers who is who from the offices and the directory.
type opsPeople struct {
	off  *offices.Service
	auth auth.Store
	dir  *directory.Service
}

func (p opsPeople) info(ctx context.Context, org, id string) (opsit.PersonInfo, bool) {
	m, err := p.off.Model(ctx, org)
	if err != nil {
		return opsit.PersonInfo{}, false
	}
	pi := opsit.PersonInfo{ID: id}
	if per, ok := m.Person(id); ok {
		pi.Name, pi.Active = per.Name, true
		if os := m.MemberOfficesOf(id); len(os) > 0 {
			pi.Dept = os[0]
			if o, ok := m.Office(os[0]); ok {
				pi.DeptName = o.Name
			}
		}
	} else if p.auth != nil {
		// the account exists but is no longer a member: somebody who left (never granted anything)
		ms, _ := p.auth.ListMembers(ctx, org)
		found := false
		for _, mm := range ms {
			if mm.UserID == id {
				pi.Name, found = mm.Name, true
			}
		}
		if !found {
			return opsit.PersonInfo{}, false
		}
	} else {
		return opsit.PersonInfo{}, false
	}
	if pi.Name == "" {
		pi.Name = id
	}
	if p.dir != nil {
		if dp, ok, _ := p.dir.Store.GetPerson(ctx, org, id); ok {
			pi.ManagerID = dp.ManagerUserID
		}
	}
	return pi, true
}

func (p opsPeople) Person(ctx context.Context, org, id string) (opsit.PersonInfo, bool) {
	return p.info(ctx, org, id)
}

func (p opsPeople) ManagersOf(ctx context.Context, org, id string) []string {
	pi, ok := p.info(ctx, org, id)
	if !ok {
		return nil
	}
	if pi.ManagerID != "" {
		return []string{pi.ManagerID}
	}
	// no manager from the directory: the leaders of the person's department
	m, err := p.off.Model(ctx, org)
	if err != nil || pi.Dept == "" {
		return nil
	}
	if o, ok := m.Office(pi.Dept); ok {
		out := []string{}
		for _, l := range o.Leads {
			if l != id {
				out = append(out, l)
			}
		}
		return out
	}
	return nil
}

func (p opsPeople) Find(ctx context.Context, org, text string) (opsit.PersonInfo, bool) {
	text = strings.TrimSpace(text)
	if text == "" || p.auth == nil {
		return opsit.PersonInfo{}, false
	}
	ms, err := p.auth.ListMembers(ctx, org)
	if err != nil {
		return opsit.PersonInfo{}, false
	}
	for _, mm := range ms {
		if strings.EqualFold(mm.Email, text) || mm.UserID == text {
			return p.info(ctx, org, mm.UserID)
		}
	}
	return opsit.PersonInfo{}, false
}

func (p opsPeople) Members(ctx context.Context, org, dept string) []string {
	m, err := p.off.Model(ctx, org)
	if err != nil {
		return nil
	}
	if o, ok := m.Office(dept); ok {
		return append([]string(nil), o.Members...)
	}
	return nil
}
