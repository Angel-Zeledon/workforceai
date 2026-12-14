package cases

import (
	"context"
	"strings"
	"testing"
	"time"

	"aiworkforce/backend/internal/sdoc"
)

var mx = time.FixedZone("CST", -6*3600)

type clock struct{ t time.Time }

func (c *clock) now() time.Time { return c.t }

func svc(at time.Time) (*Service, *clock, *[]string) {
	ck := &clock{at.UTC()}
	var notes []string
	s := &Service{Store: sdoc.NewMemStore(), Now: ck.now, Notify: func(_ context.Context, _, _ string, kind string, c Case) { notes = append(notes, kind+":"+c.Number) }}
	return s, ck, &notes
}

func at(y int, m time.Month, d, h, mi int) time.Time { return time.Date(y, m, d, h, mi, 0, 0, mx) }

func TestMexicanHolidaysFor2026(t *testing.T) {
	got := map[string]bool{}
	for _, h := range MXFederalHolidays(2026) {
		got[h.Date] = true
	}
	for _, d := range []string{"2026-01-01", "2026-02-02", "2026-03-16", "2026-05-01", "2026-09-16", "2026-11-16", "2026-12-25"} {
		if !got[d] {
			t.Errorf("missing %s: %v", d, got)
		}
	}
	for _, h := range MXFederalHolidays(2027) {
		if strings.HasSuffix(h.Date, "-10-01") {
			t.Error("1 October is a holiday only the year of the presidential change")
		}
	}
	has := false
	for _, h := range MXFederalHolidays(2030) {
		has = has || h.Date == "2030-10-01"
	}
	if !has {
		t.Error("2030-10-01 must be a holiday")
	}
}

func TestSLAAcrossAHolidayWeekend(t *testing.T) {
	ctx := context.Background()
	s, ck, _ := svc(at(2026, 12, 24, 16, 0)) // Thursday, 2 business hours before closing
	c, err := s.Open(ctx, "o", "servicio", "sys", OpenInput{Customer: "Acme", Subject: "No llega mi pedido", Priority: "high", Message: "Hola"})
	if err != nil {
		t.Fatal(err)
	}
	// 8 business hours: 2 h on Thursday, Friday 25 is Navidad, then the weekend, then 6 h on Monday 28
	want := at(2026, 12, 28, 15, 0)
	if !c.Resolution.Due.Equal(want) {
		t.Fatalf("due %v, want %v", c.Resolution.Due.In(mx), want)
	}
	// first response: 60 business minutes -> Thursday 17:00
	if !c.First.Due.Equal(at(2026, 12, 24, 17, 0)) {
		t.Fatalf("first due %v", c.First.Due.In(mx))
	}
	// the weekend does not breach it
	ck.t = at(2026, 12, 27, 12, 0).UTC()
	al, _ := s.Sweep(ctx, "o", "servicio")
	for _, a := range al {
		if a.Clock == "resolution" && a.Kind == "breach" {
			t.Fatal("a holiday weekend must not breach the resolution clock")
		}
	}
	// Monday 14:00 is one business hour before the due time: a warning (120 min window), once
	ck.t = at(2026, 12, 28, 14, 0).UTC()
	al, _ = s.Sweep(ctx, "o", "servicio")
	again, _ := s.Sweep(ctx, "o", "servicio")
	warn := 0
	for _, a := range al {
		if a.Clock == "resolution" && a.Kind == "warning" {
			warn++
		}
	}
	if warn != 1 || len(again) != 0 {
		t.Fatalf("warn=%d again=%v", warn, again)
	}
	ck.t = at(2026, 12, 28, 15, 1).UTC()
	al, _ = s.Sweep(ctx, "o", "servicio")
	got := false
	for _, a := range al {
		got = got || a.Clock == "resolution" && a.Kind == "breach"
	}
	if !got {
		t.Fatalf("it must breach after the due time: %v", al)
	}
}

func TestPauseWhileWaitingOnCustomerKeepsTheRemainingTime(t *testing.T) {
	ctx := context.Background()
	s, ck, _ := svc(at(2026, 12, 24, 16, 0))
	c, _ := s.Open(ctx, "o", "servicio", "sys", OpenInput{Customer: "Acme", Subject: "x", Priority: "high"})
	ck.t = at(2026, 12, 28, 10, 0).UTC() // 5 business hours left (until 15:00)
	c, _ = s.SetStatus(ctx, "o", "servicio", c.ID, "ana", Pending)
	if !c.Resolution.Paused {
		t.Fatal("waiting on the customer pauses the clock")
	}
	ck.t = at(2027, 1, 20, 10, 0).UTC() // weeks later
	if al, _ := s.Sweep(ctx, "o", "servicio"); hasBreach(al, "resolution") {
		t.Fatalf("a paused case never breaches: %v", al)
	}
	ck.t = at(2026, 12, 30, 11, 0).UTC()
	c, _ = s.SetStatus(ctx, "o", "servicio", c.ID, "ana", Open)
	if !c.Resolution.Due.Equal(at(2026, 12, 30, 16, 0)) {
		t.Fatalf("resume must give back the 5 remaining hours: %v", c.Resolution.Due.In(mx))
	}
}

func hasBreach(al []Alert, clock string) bool {
	for _, a := range al {
		if a.Clock == clock && a.Kind == "breach" {
			return true
		}
	}
	return false
}

func TestEditingTheCalendarDoesNotRewriteRunningCases(t *testing.T) {
	ctx := context.Background()
	s, _, _ := svc(at(2026, 12, 14, 10, 0))
	c, _ := s.Open(ctx, "o", "servicio", "sys", OpenInput{Customer: "A", Subject: "x", Priority: "normal"})
	due := c.Resolution.Due
	cal := DefaultCalendar(2026)
	cal.Holidays = append(cal.Holidays, Holiday{Date: "2026-12-15", Name: "Cierre"})
	if _, err := s.SetCalendar(ctx, "o", "servicio", "ana", cal); err != nil {
		t.Fatal(err)
	}
	again, _ := s.Get(ctx, "o", "servicio", c.ID)
	if !again.Resolution.Due.Equal(due) {
		t.Fatal("running cases keep their due time")
	}
	n, _ := s.Open(ctx, "o", "servicio", "sys", OpenInput{Customer: "A", Subject: "y", Priority: "normal"})
	if !n.Resolution.Due.After(due) {
		t.Fatal("a new case already counts the new holiday")
	}
}

func TestAskingForAPersonHandsOverWithSummaryInAnyWords(t *testing.T) {
	ctx := context.Background()
	s, _, notes := svc(at(2026, 12, 14, 10, 0))
	for i, msg := range []string{"Quiero hablar con una persona", "pásame con un asesor por favor", "necesito un ejecutivo", "I want to talk to someone", "¿Me comunican con el supervisor?"} {
		c, _ := s.Open(ctx, "o", "servicio", "sys", OpenInput{Customer: "Acme", Subject: "Factura", Message: "Mi factura está mal"})
		if c.NeedsPerson {
			t.Fatalf("%d: premature handoff", i)
		}
		c, err := s.Say(ctx, "o", "servicio", c.ID, "cliente", "customer", msg)
		if err != nil || !c.NeedsPerson || c.Handoff == nil || !strings.Contains(c.Handoff.Summary, "Mi factura está mal") {
			t.Fatalf("%q: %+v %v", msg, c.Handoff, err)
		}
		if _, err := s.Say(ctx, "o", "servicio", c.ID, "agente1", "agent", "Claro, con gusto"); err == nil {
			t.Fatalf("%q: the agent must stop answering a case that asked for a person", msg)
		}
	}
	if len(*notes) != 5 {
		t.Fatalf("the team must be told: %v", *notes)
	}
}

func TestEveryAgentReplyOffersAPerson(t *testing.T) {
	ctx := context.Background()
	s, _, _ := svc(at(2026, 12, 14, 10, 0))
	c, _ := s.Open(ctx, "o", "servicio", "sys", OpenInput{Customer: "A", Subject: "x"})
	c, _ = s.Say(ctx, "o", "servicio", c.ID, "agente1", "agent", "Tu pedido sale hoy.")
	last := c.Messages[len(c.Messages)-1].Text
	if !strings.HasSuffix(last, HumanFooter) || c.First.DoneAt == nil {
		t.Fatalf("%q", last)
	}
	if WantsHuman("Quiero saber el estado de mi pedido") {
		t.Fatal("a normal question is not a request for a person")
	}
}

func TestACaseOfAnotherOfficeIsInvisible(t *testing.T) {
	ctx := context.Background()
	s, _, _ := svc(at(2026, 12, 14, 10, 0))
	c, _ := s.Open(ctx, "o", "servicio", "sys", OpenInput{Customer: "A", Subject: "x"})
	if _, err := s.Get(ctx, "o", "ventas", c.ID); err == nil {
		t.Fatal("ventas must not read a case of servicio")
	}
	if _, err := s.Say(ctx, "o", "ventas", c.ID, "x", "person", "hola"); err == nil {
		t.Fatal("nor answer it")
	}
	if _, err := s.SetStatus(ctx, "o", "ventas", c.ID, "x", Solved); err == nil {
		t.Fatal("nor close it")
	}
	if _, err := s.RequestPerson(ctx, "o", "ventas", c.ID, "x", ""); err == nil {
		t.Fatal("nor hand it over")
	}
	if l, _ := s.List(ctx, "o", "ventas", ""); len(l) != 0 {
		t.Fatal("nor list it")
	}
	if l, _ := s.List(ctx, "otra-org", "servicio", ""); len(l) != 0 {
		t.Fatal("another organization neither")
	}
}

func TestContractualSLARaisesPriority(t *testing.T) {
	ctx := context.Background()
	s, _, _ := svc(at(2026, 12, 14, 10, 0))
	p := DefaultPolicy("servicio")
	p.Contractual = map[string]string{"Acme": "urgent"}
	if _, err := s.SetPolicy(ctx, "o", "ana", p); err != nil {
		t.Fatal(err)
	}
	c, _ := s.Open(ctx, "o", "servicio", "sys", OpenInput{Customer: "acme", Subject: "x", Priority: "low"})
	if c.Priority != "urgent" {
		t.Fatalf("priority %s", c.Priority)
	}
	if _, err := s.SetPolicy(ctx, "o", "ana", Policy{OfficeID: "servicio", Targets: map[string]Target{"high": {60, 30}}}); err == nil {
		t.Fatal("a resolution shorter than the first answer is nonsense")
	}
}

func TestDetractorBecomesAFollowUpWithOwnerAndDeadline(t *testing.T) {
	ctx := context.Background()
	s, ck, notes := svc(at(2026, 12, 23, 10, 0)) // Wednesday before Christmas
	c, _ := s.Open(ctx, "o", "servicio", "sys", OpenInput{Customer: "A", Subject: "x"})
	if _, err := s.Ask(ctx, "o", "servicio", c.ID, NPS); err == nil {
		t.Fatal("no survey before the case is solved")
	}
	c, _ = s.Assign(ctx, "o", "servicio", c.ID, "lead", "ana")
	_, _ = s.SetStatus(ctx, "o", "servicio", c.ID, "ana", Solved)
	sv, err := s.Ask(ctx, "o", "servicio", c.ID, NPS)
	if err != nil {
		t.Fatal(err)
	}
	if _, err := s.Answer(ctx, "o", "servicio", sv.ID, 11, "", "lead"); err == nil {
		t.Fatal("NPS goes 0 to 10")
	}
	sv, err = s.Answer(ctx, "o", "servicio", sv.ID, 3, "Pésimo", "lead")
	if err != nil || !sv.Detractor || sv.OwnerID != "ana" || sv.DueAt == nil {
		t.Fatalf("%+v %v", sv, err)
	}
	// two business days from Wednesday 23, skipping Christmas -> Monday 28
	if got := sv.DueAt.In(mx).Format("2006-01-02"); got != "2026-12-28" {
		t.Fatalf("due %s", got)
	}
	if !strings.Contains(strings.Join(*notes, ","), "detractor") {
		t.Fatal("the owner must be told")
	}
	sc, _ := s.Scores(ctx, "o", "servicio")
	if sc.OpenDetractors != 1 || sc.NPS != nil {
		t.Fatalf("one answer shows no percentage: %+v", sc)
	}
	ck.t = at(2026, 12, 29, 10, 0).UTC()
	sc, _ = s.Scores(ctx, "o", "servicio")
	if sc.LateDetractors != 1 {
		t.Fatalf("late: %+v", sc)
	}
	if _, err := s.CloseFollowUp(ctx, "o", "servicio", sv.ID, "ana", ""); err == nil {
		t.Fatal("closing needs a note")
	}
	if _, err := s.CloseFollowUp(ctx, "o", "servicio", sv.ID, "ana", "Llamé y se resolvió"); err != nil {
		t.Fatal(err)
	}
	if d, _ := s.Detractors(ctx, "o", "servicio"); d[0].ClosedAt == nil {
		t.Fatal("closed follow-up")
	}
}
