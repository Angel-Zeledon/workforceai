package notify

import (
	"context"
	"fmt"

	"aiworkforce/backend/internal/mailer"
)

// MemberNotice is what a sponsor is told about a person they answer for (internal/membership): the access ends soon
// ("ending", Days left), it ended ("ended", Approvals that changed hands) or the sponsorship was handed to them because the
// previous sponsor left ("sponsor_assigned").
type MemberNotice struct {
	Kind      string
	Person    string // the name of the person
	Days      int
	Approvals int
}

// MemberText is the subject and the body of a member notice in the language of the organization (es, en or pt).
func MemberText(locale string, n MemberNotice) (subject, body string) {
	switch locale {
	case "en":
		switch n.Kind {
		case "ended":
			return fmt.Sprintf("The access of %s ended", n.Person), fmt.Sprintf("The access of %s ended. %d approvals that waited on them went to whoever the rules name. You can bring the access back from People in your care.", n.Person, n.Approvals)
		case "sponsor_assigned":
			return fmt.Sprintf("You now answer for %s", n.Person), fmt.Sprintf("The person who answered for %s left the company, so you, as leader of their department, answer for them now. Check their access end date in People in your care.", n.Person)
		}
		return fmt.Sprintf("The access of %s ends in %d days", n.Person, n.Days), fmt.Sprintf("The access of %s ends in %d days. Extend it from People in your care if they still need it, or let it end.", n.Person, n.Days)
	case "pt":
		switch n.Kind {
		case "ended":
			return fmt.Sprintf("O acesso de %s terminou", n.Person), fmt.Sprintf("O acesso de %s terminou. %d aprovações que dependiam da pessoa passaram para quem as regras indicam. Você pode devolver o acesso em Pessoas sob minha responsabilidade.", n.Person, n.Approvals)
		case "sponsor_assigned":
			return fmt.Sprintf("Agora você responde por %s", n.Person), fmt.Sprintf("Quem respondia por %s saiu da empresa; como responsável do departamento, agora você responde por essa pessoa. Confira a data de término do acesso em Pessoas sob minha responsabilidade.", n.Person)
		}
		return fmt.Sprintf("O acesso de %s termina em %d dias", n.Person, n.Days), fmt.Sprintf("O acesso de %s termina em %d dias. Amplie em Pessoas sob minha responsabilidade se ainda precisar, ou deixe terminar.", n.Person, n.Days)
	}
	switch n.Kind {
	case "ended":
		return fmt.Sprintf("Terminó el acceso de %s", n.Person), fmt.Sprintf("Terminó el acceso de %s. %d aprobaciones que esperaban a esa persona pasaron a quien indican las reglas. Puedes devolver el acceso desde Personas a mi cargo.", n.Person, n.Approvals)
	case "sponsor_assigned":
		return fmt.Sprintf("Ahora respondes por %s", n.Person), fmt.Sprintf("Quien respondía por %s salió de la empresa, así que tú, como responsable de su departamento, respondes por esa persona. Revisa la fecha de fin de su acceso en Personas a mi cargo.", n.Person)
	}
	return fmt.Sprintf("El acceso de %s termina en %d días", n.Person, n.Days), fmt.Sprintf("El acceso de %s termina en %d días. Amplíalo desde Personas a mi cargo si todavía lo necesita, o déjalo terminar.", n.Person, n.Days)
}

// NotifyMember e-mails a member notice to the sponsor through the outbox when there is one (retries). Push goes through the push
// service (cmd/server/member_notices.go), which takes its text from MemberText. It returns the language used.
func (s *Service) NotifyMember(ctx context.Context, org string, to []string, n MemberNotice) string {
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
	subject, body := MemberText(locale, n)
	m := Message{Locale: locale, Open: s.appURL(), NoticeSubject: subject, Notice: body}
	if m.Open != "" {
		m.Open += "/personas?tab=acargo"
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
