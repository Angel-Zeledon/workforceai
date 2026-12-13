package main

import (
	"context"
	"log/slog"

	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/membership"
	"aiworkforce/backend/internal/notify"
	"aiworkforce/backend/internal/push"
)

// wireMemberNotices makes the notices to a sponsor (the access of a person they answer for ends soon or ended; the sponsorship
// was handed to them) reach them where they are: e-mail through the notify service (outbox, retries) and web push, besides the
// audit event the structure wiring already records and the «Te necesitan» item. Each piece is optional.
func wireMemberNotices(log *slog.Logger, mem *membership.Service, accounts auth.Store, nsvc *notify.Service, psvc *push.Service) {
	if mem == nil || accounts == nil || (nsvc == nil && psvc == nil) {
		return
	}
	audited := mem.Hooks.Notify
	mem.Hooks.Notify = func(ctx context.Context, org, to, subject, kind string, n int) {
		if audited != nil {
			audited(ctx, org, to, subject, kind, n)
		}
		name := subject
		if u, err := accounts.UserByID(ctx, subject); err == nil && u.Name != "" {
			name = u.Name
		}
		notice := notify.MemberNotice{Kind: kind, Person: name, Days: n, Approvals: n}
		var email string
		if u, err := accounts.UserByID(ctx, to); err == nil {
			email = u.Email
		} else {
			log.Warn("members: the sponsor could not be read to send the notice", "err", err)
		}
		locale := "es"
		if nsvc != nil {
			locale = nsvc.NotifyMember(ctx, org, []string{email}, notice)
		}
		if psvc != nil {
			title, _ := notify.MemberText(locale, notice)
			psvc.NotifyUsers(ctx, org, push.Message{Type: "member.notice", Title: title, URL: "/personas?tab=acargo&person=" + subject}, []string{to})
		}
	}
}
