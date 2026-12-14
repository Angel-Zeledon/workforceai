package main

import (
	"context"
	"log/slog"
	"time"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/directionops"
	"aiworkforce/backend/internal/legalhold"
	"aiworkforce/backend/internal/notify"
	"aiworkforce/backend/internal/push"
	"aiworkforce/backend/internal/triggers"
)

// agreementsSchedule is when the owners of agreements are reminded: weekdays at 08:00 UTC. It is read with the cron of
// the triggers (internal/triggers/schedule.go), so the same rules apply (not more often than every five minutes).
const agreementsSchedule = "0 8 * * 1-5"

// bizJobs are the two scheduled jobs of Marketing and Dirección: the reminders of agreements from meetings and the
// erasure of the board-pack drafts nobody released.
type bizJobs struct {
	log     *slog.Logger
	dir     *directionops.Service
	orgs    application.OrgLister
	accts   auth.Store
	nsvc    *notify.Service
	psvc    *push.Service
	holds   *legalhold.Service
	now     func() time.Time
	pushURL string
}

func (j *bizJobs) clock() time.Time {
	if j.now != nil {
		return j.now().UTC()
	}
	return time.Now().UTC()
}

func (j *bizJobs) orgIDs(ctx context.Context) []string {
	var ids []string
	if j.orgs != nil {
		var err error
		if ids, err = j.orgs.ListOrgIDs(ctx); err != nil {
			j.log.Warn("bizwork jobs: list organizations", "err", err)
		}
	}
	return ids
}

// remind tells each owner of open agreements that are overdue or due in the next three days, by e-mail and push. An
// agreement without a person behind it (a name typed in the minutes) cannot be told: it stays on the board of the
// department with «sin responsable». It returns how many people were told.
func (j *bizJobs) remind(ctx context.Context, org string) int {
	rs, err := j.dir.DueForJob(ctx, org, 3)
	if err != nil {
		j.log.Warn("agreement reminders", "err", err)
		return 0
	}
	told := 0
	for _, r := range rs {
		if r.OwnerID == "" || len(r.Overdue)+len(r.DueSoon) == 0 {
			continue
		}
		n := notify.AgreementNotice{Overdue: len(r.Overdue), DueSoon: len(r.DueSoon)}
		for _, a := range append(append([]directionops.Agreement{}, r.Overdue...), r.DueSoon...) {
			if len(n.Titles) < 3 {
				n.Titles = append(n.Titles, "«"+a.Text+"»")
			}
		}
		var email string
		if j.accts != nil {
			if u, err := j.accts.UserByID(ctx, r.OwnerID); err == nil {
				email = u.Email
			}
		}
		locale := "es"
		if j.nsvc != nil {
			locale = j.nsvc.NotifyAgreements(ctx, org, []string{email}, n)
		}
		if j.psvc != nil {
			title, _ := notify.AgreementText(locale, n)
			j.psvc.NotifyUsers(ctx, org, push.Message{Type: "agreement.reminder", Title: title, URL: "/departamento?tab=work"}, []string{r.OwnerID})
		}
		told++
	}
	return told
}

// purge erases the content of the expired board-pack drafts of the organization, except the ones under a legal hold
// (a hold on the whole company, or on the secretary or a member named).
func (j *bizJobs) purge(ctx context.Context, org string) int {
	n, err := j.dir.PurgeDrafts(ctx, org, func(p directionops.BoardPack) bool {
		if j.holds == nil {
			return false
		}
		ids := append([]string{p.Secretary}, p.Members...)
		return j.holds.Covers(ctx, org, ids...) // fails closed: if the holds cannot be read, nothing is erased
	})
	if err != nil {
		j.log.Warn("board pack purge", "err", err)
	}
	return n
}

// start runs the jobs until ctx ends: every ten minutes it looks whether the reminder time passed since the last look, and
// once an hour it purges the drafts.
func (j *bizJobs) start(ctx context.Context) {
	if j.dir == nil {
		return
	}
	cron, err := triggers.ParseCron(agreementsSchedule)
	if err != nil {
		j.log.Error("agreement reminders: schedule", "err", err)
		return
	}
	go func() {
		last, lastPurge := j.clock(), time.Time{}
		t := time.NewTicker(10 * time.Minute)
		defer t.Stop()
		for {
			select {
			case <-ctx.Done():
				return
			case <-t.C:
			}
			now := j.clock()
			due := len(cron.Between(time.UTC, last, now, 1)) > 0
			last = now
			hourly := now.Sub(lastPurge) >= time.Hour
			if hourly {
				lastPurge = now
			}
			if !due && !hourly {
				continue
			}
			for _, org := range j.orgIDs(ctx) {
				if due {
					if n := j.remind(ctx, org); n > 0 {
						j.log.Info("agreement reminders", "org", org, "people", n)
					}
				}
				if hourly {
					if n := j.purge(ctx, org); n > 0 {
						j.log.Info("board pack drafts erased", "org", org, "count", n)
					}
				}
			}
		}
	}()
}
