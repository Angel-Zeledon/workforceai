package notify

import (
	"context"
	"strings"
	"sync"
	"testing"
	"time"

	"aiworkforce/backend/internal/mailer"
)

type pilotMail struct {
	mu   sync.Mutex
	sent []mailer.Message
}

func (p *pilotMail) Send(_ context.Context, m mailer.Message) error {
	p.mu.Lock()
	defer p.mu.Unlock()
	p.sent = append(p.sent, m)
	return nil
}

func TestPilotTextsExistInThreeLanguages(t *testing.T) {
	for _, loc := range []string{"es", "en", "pt"} {
		for _, k := range []string{"pilotSubj", "pilotWhen0", "pilotWhenN", "pilotWhen1", "pilotWhenOvr", "pilotBody", "pilotEndSubj", "pilotEndBody", "pilotDel", "pilotDelNoEx", "pilotHeld", "pilotPend", "pilotManual", "pilotNone"} {
			if v := text[loc][k]; v == "" {
				t.Errorf("%s: missing %s", loc, k)
			}
		}
	}
	// each language says it in its own words
	a, _ := PilotText("es", PilotNotice{Name: "Cotizaciones", DaysLeft: 7, Date: "2027-01-20"})
	b, _ := PilotText("en", PilotNotice{Name: "Cotizaciones", DaysLeft: 7, Date: "2027-01-20"})
	c, _ := PilotText("pt", PilotNotice{Name: "Cotizaciones", DaysLeft: 7, Date: "2027-01-20"})
	if !strings.Contains(a, "en 7 días") || !strings.Contains(b, "in 7 days") || !strings.Contains(c, "em 7 dias") {
		t.Fatalf("%q %q %q", a, b, c)
	}
	for days, want := range map[int]string{0: "hoy", 1: "mañana", -3: "vencida hace 3 días"} {
		if s, _ := PilotText("es", PilotNotice{Name: "X", DaysLeft: days}); !strings.Contains(s, want) {
			t.Errorf("%d days: %q", days, s)
		}
	}
}

func TestPilotEndTextsSayWhatHappensToTheData(t *testing.T) {
	at := time.Date(2027, 2, 15, 0, 0, 0, 0, time.UTC)
	cases := map[string]PilotNotice{
		"2027-02-15":  {End: true, Name: "P", Scheduled: true, Export: true, DeleteAt: at},
		"legal":       {End: true, Name: "P", Held: true},
		"programado":  {End: true, Name: "P", Pending: true, DeleteAt: at},
		"administrad": {End: true, Name: "P", NoSchedule: true},
		"ningún":      {End: true, Name: "P"},
	}
	for want, n := range cases {
		_, body := PilotText("es", n)
		if !strings.Contains(body, want) {
			t.Errorf("%q not in %q", want, body)
		}
	}
	if _, body := PilotText("en", PilotNotice{End: true, Name: "P", Scheduled: true, Export: true, DeleteAt: at}); !strings.Contains(body, "download the full export") {
		t.Fatalf("export is mentioned: %q", body)
	}
	if _, body := PilotText("en", PilotNotice{End: true, Name: "P", Scheduled: true, DeleteAt: at}); strings.Contains(body, "download") {
		t.Fatalf("no export promised when the contract has none: %q", body)
	}
}

func TestNotifyPilotEmailsEachAddressOnceInTheLanguageOfTheOrganization(t *testing.T) {
	set := NewMemSettings()
	st := DefaultSettings("org1")
	st.Locale = "pt"
	_ = set.PutSettings(context.Background(), st)
	mail := &pilotMail{}
	s := &Service{Settings: set, Mail: mail, AppURL: "https://app.example"}
	loc := s.NotifyPilot(context.Background(), "org1", []string{"a@x.com", "b@x.com", "a@x.com", ""}, PilotNotice{Name: "Cotações", DaysLeft: 3, Date: "2027-01-20"})
	if loc != "pt" || len(mail.sent) != 2 {
		t.Fatalf("locale %s, sent %d", loc, len(mail.sent))
	}
	if !strings.Contains(mail.sent[0].Subject, "em 3 dias") || !strings.Contains(mail.sent[0].Text, "https://app.example/direccion?tab=pilotos") {
		t.Fatalf("%+v", mail.sent[0])
	}
	// no mailer: nothing breaks
	if (&Service{Settings: set}).NotifyPilot(context.Background(), "org1", []string{"a@x.com"}, PilotNotice{Name: "P"}) != "pt" {
		t.Fatal("locale without mailer")
	}
}
