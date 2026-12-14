package consumer

import (
	"context"
	"strings"
	"testing"
	"time"

	"aiworkforce/backend/internal/cases"
	"aiworkforce/backend/internal/sdoc"
)

func svc(now time.Time) *Service {
	return &Service{Store: sdoc.NewMemStore(), Now: func() time.Time { return now },
		Cal: func(context.Context, string, string) cases.Calendar { return cases.DefaultCalendar(2026, 2027) }}
}

func TestComputedDateSkipsHolidaysAndIsUnverified(t *testing.T) {
	ctx := context.Background()
	s := svc(time.Date(2026, 12, 21, 12, 0, 0, 0, time.UTC))
	// notified Monday 21 Dec; 5 business days: 22, 23, 24, (25 holiday), 28, 29 -> Tuesday 29 Dec
	c, err := s.Register(ctx, "o", "servicio", "ana", RegisterInput{File: "PFC-1", Customer: "Luis", Claim: "Producto defectuoso", NotifiedOn: "21/12/2026", ReportDays: 5, Hearing: "15/01/2027"})
	if err != nil {
		t.Fatal(err)
	}
	var report, hearing *FatalDate
	for i := range c.Dates {
		switch c.Dates[i].Label {
		case "Informe":
			report = &c.Dates[i]
		case "Audiencia":
			hearing = &c.Dates[i]
		}
	}
	if report == nil || report.Date != "2026-12-29" || !report.Computed || report.Verified || !strings.Contains(report.Note, "Legal") {
		t.Fatalf("report date: %+v", report)
	}
	if hearing == nil || hearing.Date != "2027-01-15" || !hearing.Verified {
		t.Fatalf("hearing: %+v", hearing)
	}
	al, _ := s.Upcoming(ctx, "o", "servicio", 30)
	if len(al) != 2 || al[0].Label != "Informe" || !al[0].Unverified || al[0].DaysLeft != 8 {
		t.Fatalf("%+v", al)
	}
	c, err = s.VerifyDate(ctx, "o", "servicio", c.ID, "legal1", "Informe", "30/12/2026")
	if err != nil || c.Dates[1].Date != "2026-12-30" && c.Dates[0].Date != "2026-12-30" {
		t.Fatalf("%v %+v", err, c.Dates)
	}
}

func TestNothingGoesOutWithoutLegalAndFinance(t *testing.T) {
	ctx := context.Background()
	s := svc(time.Date(2026, 12, 21, 12, 0, 0, 0, time.UTC))
	c, _ := s.Register(ctx, "o", "servicio", "ana", RegisterInput{File: "PFC-2", Customer: "Luis", NotifiedOn: "2026-12-21"})
	c, _ = s.LogContact(ctx, "o", "servicio", c.ID, "ana", "teléfono", "Llamé al consumidor, acepta conciliar")
	c, _ = s.DraftReportFor(ctx, "o", "servicio", c.ID, "ana")
	if !strings.Contains(c.Report, "BORRADOR") || !strings.Contains(c.Report, "acepta conciliar") {
		t.Fatal(c.Report)
	}
	c, _ = s.Propose(ctx, "o", "servicio", c.ID, "ana", 1500, "mxn", "Reposición y reembolso parcial")
	if _, err := s.MarkSent(ctx, "o", "servicio", c.ID, "ana"); err == nil {
		t.Fatal("must not send without approvals")
	}
	if _, err := s.Approve(ctx, "o", "servicio", c.ID, "ana", "legal"); err == nil {
		t.Fatal("the drafter does not approve")
	}
	if _, err := s.Approve(ctx, "o", "servicio", c.ID, "leg", "legal"); err != nil {
		t.Fatal(err)
	}
	if _, err := s.MarkSent(ctx, "o", "servicio", c.ID, "ana"); err == nil {
		t.Fatal("money needs Finance too")
	}
	if _, err := s.Approve(ctx, "o", "servicio", c.ID, "leg", "finance"); err == nil {
		t.Fatal("legal and finance must be two people")
	}
	if _, err := s.Approve(ctx, "o", "servicio", c.ID, "fin", "finance"); err != nil {
		t.Fatal(err)
	}
	c, err := s.MarkSent(ctx, "o", "servicio", c.ID, "ana")
	if err != nil || c.Status != Sent {
		t.Fatalf("%v %v", c.Status, err)
	}
}

func TestOtherOfficeCannotTouchTheFile(t *testing.T) {
	ctx := context.Background()
	s := svc(time.Now())
	c, _ := s.Register(ctx, "o", "servicio", "ana", RegisterInput{File: "PFC-3", Customer: "Luis", NotifiedOn: "2026-12-21"})
	if _, err := s.LogContact(ctx, "o", "ventas", c.ID, "x", "mail", "hola"); err == nil {
		t.Fatal("another department must not read or write it")
	}
	if l, _ := s.List(ctx, "o", "ventas"); len(l) != 0 {
		t.Fatal("listed")
	}
}
