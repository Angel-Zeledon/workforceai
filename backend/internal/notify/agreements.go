package notify

import (
	"context"
	"fmt"
	"strings"

	"aiworkforce/backend/internal/mailer"
)

// AgreementNotice is what the owner of agreements from meetings is told: how many are overdue or due soon, and the first
// few by name.
type AgreementNotice struct {
	Overdue, DueSoon int
	Titles           []string // at most a handful
}

// AgreementText is the subject and body of the reminder in the language of the organization (es, en or pt).
func AgreementText(locale string, n AgreementNotice) (subject, body string) {
	list := strings.Join(n.Titles, "; ")
	switch locale {
	case "en":
		return fmt.Sprintf("Agreements waiting on you: %d overdue, %d due soon", n.Overdue, n.DueSoon),
			fmt.Sprintf("From your meetings: %d overdue and %d due in the next days. %s Open «My department» to mark them done or move the date.", n.Overdue, n.DueSoon, list)
	case "pt":
		return fmt.Sprintf("Acordos esperando por você: %d atrasados, %d a vencer", n.Overdue, n.DueSoon),
			fmt.Sprintf("Das suas reuniões: %d atrasados e %d com prazo nos próximos dias. %s Abra «Meu departamento» para concluir ou mudar a data.", n.Overdue, n.DueSoon, list)
	}
	return fmt.Sprintf("Acuerdos que esperan por ti: %d vencidos, %d por vencer", n.Overdue, n.DueSoon),
		fmt.Sprintf("De tus juntas: %d vencidos y %d con fecha en los próximos días. %s Abre «Mi departamento» para marcarlos como hechos o cambiar la fecha.", n.Overdue, n.DueSoon, list)
}

// NotifyAgreements e-mails the reminder through the outbox (retries) and returns the language used. Push is sent by
// the caller with AgreementText.
func (s *Service) NotifyAgreements(ctx context.Context, org string, to []string, n AgreementNotice) string {
	locale := "es"
	if s.Settings == nil {
		return locale
	}
	if st, err := s.Settings.GetSettings(ctx, org); err == nil && st.Locale != "" {
		locale = st.Locale
	}
	subject, body := AgreementText(locale, n)
	m := Message{Locale: locale, Open: s.appURL(), NoticeSubject: subject, Notice: body}
	if m.Open != "" {
		m.Open += "/departamento?tab=work"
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
	s.flush(ctx, org)
	return locale
}
