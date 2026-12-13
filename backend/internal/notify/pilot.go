package notify

import (
	"context"
	"fmt"
	"time"

	"aiworkforce/backend/internal/mailer"
)

// PilotNotice is what the pilots tell the people who decide (and, when a pilot ends, the customer's administrators).
type PilotNotice struct {
	Name string
	// Reminder: DaysLeft days to the decision date Date (negative: overdue). End: Handled describes the data.
	End      bool
	DaysLeft int
	Date     string // YYYY-MM-DD
	// End only: what was done with the data.
	Export     bool
	Held       bool
	Scheduled  bool
	Pending    bool // a deletion was already scheduled
	NoSchedule bool // nothing could be scheduled automatically
	DeleteAt   time.Time
}

// PilotText is the subject and the body of a pilot notice in the language of the organization (es, en or pt).
func PilotText(locale string, n PilotNotice) (subject, body string) {
	if n.End {
		var what string
		day := n.DeleteAt.UTC().Format("2006-01-02")
		switch {
		case n.Held:
			what = tr(locale, "pilotHeld")
		case n.Pending:
			what = fmt.Sprintf(tr(locale, "pilotPend"), day)
		case n.Scheduled && n.Export:
			what = fmt.Sprintf(tr(locale, "pilotDel"), day)
		case n.Scheduled:
			what = fmt.Sprintf(tr(locale, "pilotDelNoEx"), day)
		case n.NoSchedule:
			what = tr(locale, "pilotManual")
		default:
			what = tr(locale, "pilotNone")
		}
		return fmt.Sprintf(tr(locale, "pilotEndSubj"), n.Name), fmt.Sprintf(tr(locale, "pilotEndBody"), n.Name, what)
	}
	var when string
	switch {
	case n.DaysLeft < 0:
		when = fmt.Sprintf(tr(locale, "pilotWhenOvr"), -n.DaysLeft)
	case n.DaysLeft == 0:
		when = tr(locale, "pilotWhen0")
	case n.DaysLeft == 1:
		when = tr(locale, "pilotWhen1")
	default:
		when = fmt.Sprintf(tr(locale, "pilotWhenN"), n.DaysLeft)
	}
	return fmt.Sprintf(tr(locale, "pilotSubj"), n.Name, when), fmt.Sprintf(tr(locale, "pilotBody"), n.Name, n.Date)
}

// NotifyPilot e-mails a pilot notice to the given addresses and to the chat channels the organization configured (Slack, Teams),
// through the outbox when there is one (retries). Push goes through the push service (cmd/server/pilots.go), which takes its text
// from PilotText. It returns the language used.
func (s *Service) NotifyPilot(ctx context.Context, org string, to []string, n PilotNotice) string {
	locale := "es"
	if s.Settings == nil {
		return locale
	}
	st, err := s.Settings.GetSettings(ctx, org)
	if err != nil {
		return locale
	}
	if st.Locale != "" {
		locale = st.Locale
	}
	subject, body := PilotText(locale, n)
	m := Message{Locale: locale, Open: s.appURL(), NoticeSubject: subject, Notice: body}
	if m.Open != "" {
		m.Open += "/direccion?tab=pilotos"
	}
	if s.Mail != nil {
		seen := map[string]bool{}
		for _, addr := range to {
			if addr == "" || seen[addr] {
				continue
			}
			seen[addr] = true
			s.sendEmail(ctx, org, addr, mailer.Message{Subject: m.Subject(), Text: m.PlainText(), HTML: m.HTMLBody()})
		}
	}
	s.chat(ctx, org, st, m)
	s.flush(ctx, org)
	return locale
}
