package main

import (
	"context"
	"log/slog"
	"time"

	"aiworkforce/backend/internal/api"
	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/notify"
	"aiworkforce/backend/internal/pilots"
	"aiworkforce/backend/internal/policy"
	"aiworkforce/backend/internal/push"
	"aiworkforce/backend/internal/tenantdata"
)

// wirePilotNotices connects the pilots to what already exists: the notify service (e-mail, Slack and Teams, with its outbox
// and retries), web push, and the organization lifecycle of tenantdata (the deletion that its janitor carries out, which never
// erases an organization under a legal hold). Each piece is optional.
//
//	reminders: the sponsor and the people with the business or finance function (owners hold all);
//	end:       the same people plus the administrators of the customer, who can still download the export.
func wirePilotNotices(log *slog.Logger, deps *api.Deps, nsvc *notify.Service, psvc *push.Service, accounts auth.Store, td *tenantdata.Service) {
	svc := deps.Pilots
	if svc == nil {
		return
	}
	if td != nil {
		svc.Data = pilotData{td}
	}
	// Ending a pilot with deletion needs the name of the company (typed by its owner) and proof that the company is not used
	// beyond the pilot: no paid plan and no department outside the pilot in use (the departments are checked in wirePilots).
	if accounts != nil {
		svc.OrgName = accounts.OrgName
	}
	depts := svc.OtherUse
	svc.OtherUse = func(ctx context.Context, org string, p pilots.Pilot) ([]string, error) {
		var out []string
		if depts != nil {
			r, err := depts(ctx, org, p)
			if err != nil {
				return nil, err
			}
			out = r
		}
		if nsvc == nil || nsvc.Plans == nil {
			return append(out, pilots.BlockUnverified), nil
		}
		if nsvc.Plans.Resolve(ctx, org).Plan != policy.PlanFree {
			out = append(out, pilots.BlockPaidPlan)
		}
		return out, nil
	}
	if nsvc == nil && psvc == nil {
		return
	}
	who := func(ctx context.Context, org string, p pilots.Pilot, admins bool) (emails, users []string) {
		seenU := map[string]bool{}
		add := func(id, email string) {
			if id != "" && !seenU[id] {
				seenU[id] = true
				users = append(users, id)
				if email != "" {
					emails = append(emails, email)
				}
			}
		}
		if accounts == nil {
			return nil, []string{p.SponsorID}
		}
		if u, err := accounts.UserByID(ctx, p.SponsorID); err == nil {
			add(u.ID, u.Email)
		} else {
			add(p.SponsorID, "")
		}
		ms, err := accounts.ListMembers(ctx, org)
		if err != nil {
			log.Warn("pilots: the members could not be read to send the notice", "err", err)
			return emails, users
		}
		for _, m := range ms {
			direction := false
			for _, f := range m.Functions {
				if f == auth.FuncBusiness || f == auth.FuncFinance {
					direction = true
				}
			}
			if (m.Role == auth.RoleOwner || m.Role == auth.RoleAdmin) && (direction || admins) {
				add(m.UserID, m.Email)
			}
		}
		return emails, users
	}
	send := func(ctx context.Context, org string, p pilots.Pilot, n notify.PilotNotice, admins bool) {
		emails, users := who(ctx, org, p, admins)
		locale := "es"
		if nsvc != nil {
			locale = nsvc.NotifyPilot(ctx, org, emails, n)
		}
		if psvc != nil {
			title, _ := notify.PilotText(locale, n)
			psvc.NotifyUsers(ctx, org, push.Message{Type: "pilot.notice", Title: title, URL: "/direccion?tab=pilotos&pilot=" + p.ID}, users)
		}
	}
	svc.Remind = func(ctx context.Context, org string, p pilots.Pilot, _ string, left int) {
		send(ctx, org, p, notify.PilotNotice{Name: p.Name, DaysLeft: left, Date: p.DecisionDate}, false)
	}
	svc.Ended = func(ctx context.Context, org string, p pilots.Pilot, r pilots.DataResult) {
		send(ctx, org, p, notify.PilotNotice{Name: p.Name, End: true, Export: r.Export, Held: r.Held, Scheduled: r.Scheduled, Pending: r.AlreadyPending,
			NoSchedule: !r.Scheduled && !r.Held && !r.AlreadyPending && r.Available, DeleteAt: r.DeleteAt}, true)
	}
}

// pilotData adapts the organization lifecycle (tenantdata.Service) to what the pilots need.
type pilotData struct{ svc *tenantdata.Service }

func (d pilotData) Inspect(ctx context.Context, org string, after time.Duration) (pilots.Inspection, error) {
	in, err := d.svc.Inspect(ctx, org, after)
	return pilots.Inspection{Held: in.Held, Pending: in.Pending, At: in.At}, err
}

func (d pilotData) Schedule(ctx context.Context, org, by string, after time.Duration) (time.Time, error) {
	return d.svc.ScheduleAfter(ctx, org, by, after)
}
