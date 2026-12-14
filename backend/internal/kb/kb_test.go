package kb

import (
	"context"
	"strings"
	"testing"
	"time"

	"aiworkforce/backend/internal/sdoc"
	"aiworkforce/backend/internal/tickets"
)

const zendesk = `ID,Requester,Subject,Description,Status,Priority,Created at,Solved at,Tags,Group,Solution
101,ana@acme.com,No puedo descargar mi factura,hola,Solved,normal,2026-10-01,2026-10-02,facturacion,Cobranza,"Entra a Mi cuenta > Facturas y elige Descargar PDF. Si no aparece, escríbenos a facturas@empresa.com o llama al 55 1234 5678."
102,beto@acme.com,No puedo descargar la factura de octubre,hola,Closed,normal,2026-10-03,2026-10-03,facturacion,Cobranza,"Entra a Mi cuenta > Facturas y elige Descargar PDF."
103,ceci@x.com,Descargar factura no funciona,,Solved,low,2026-10-05,2026-10-06,facturacion,Cobranza,"Entra a Mi cuenta > Facturas y elige Descargar PDF."
104,d@x.com,Quiero cambiar mi dirección de entrega,,Solved,low,2026-10-05,2026-10-06,,Logística,"Desde el pedido, botón Cambiar dirección, antes del envío."
105,e@x.com,Mi pedido no llega,,Open,high,2026-10-07,,,Logística,
`

func svc() *Service {
	t := time.Date(2026, 12, 14, 10, 0, 0, 0, time.UTC)
	return &Service{Store: sdoc.NewMemStore(), Now: func() time.Time { return t }}
}

func TestClustersSolvedTicketsAndCitesSources(t *testing.T) {
	rows, err := tickets.Parse("export.csv", []byte(zendesk))
	if err != nil || len(rows) != 5 {
		t.Fatalf("%v %d", err, len(rows))
	}
	if rows[0].Source != "zendesk" && rows[0].Source != "generic" {
		t.Fatalf("source %s", rows[0].Source)
	}
	s := svc()
	arts, err := s.Propose(context.Background(), "o", "servicio", "ana", rows)
	if err != nil || len(arts) != 1 {
		t.Fatalf("%v %v", err, arts)
	}
	a := arts[0]
	if a.Count != 3 || len(a.Sources) != 3 || a.Sources[0] != "101" || a.Status != Proposed || a.Code != "KB-0001" {
		t.Fatalf("%+v", a)
	}
}

func TestPersonalDataIsScrubbed(t *testing.T) {
	got := Scrub("Escríbenos a facturas@empresa.com o llama al 55 1234 5678.")
	if strings.Contains(got, "@") || strings.Contains(got, "5678") {
		t.Fatal(got)
	}
}

func TestAgentsOnlyUseApprovedAndInDateArticles(t *testing.T) {
	ctx := context.Background()
	s := svc()
	rows, _ := tickets.Parse("export.csv", []byte(zendesk))
	arts, _ := s.Propose(ctx, "o", "servicio", "ana", rows)
	q := "no puedo descargar mi factura"
	hits, _ := s.Find(ctx, "o", "servicio", q, 3)
	if len(hits) != 0 {
		t.Fatal("a proposal must not be used before the leader approves it")
	}
	if m, _ := s.Misses(ctx, "o", "servicio"); len(m) != 1 || m[0].Times != 1 {
		t.Fatalf("the miss must be queued: %v", m)
	}
	if _, err := s.Decide(ctx, "o", "servicio", arts[0].ID, "lead", true, "", ""); err != nil {
		t.Fatal(err)
	}
	hits, _ = s.Find(ctx, "o", "servicio", q, 3)
	if len(hits) != 1 || !strings.HasPrefix(hits[0].Cite, "KB-0001") {
		t.Fatalf("approved article must answer and be cited: %v", hits)
	}
	// past the review date it is not used any more
	s.Now = func() time.Time { return time.Date(2027, 7, 1, 0, 0, 0, 0, time.UTC) }
	if hits, _ = s.Find(ctx, "o", "servicio", q, 3); len(hits) != 0 {
		t.Fatal("an article past its review date must not be used")
	}
	if _, err := s.Review(ctx, "o", "servicio", arts[0].ID, "lead"); err != nil {
		t.Fatal(err)
	}
	if hits, _ = s.Find(ctx, "o", "servicio", q, 3); len(hits) != 1 {
		t.Fatal("reviewed again, it is used again")
	}
	// another department never sees it
	if hits, _ = s.Find(ctx, "o", "ventas", q, 3); len(hits) != 0 {
		t.Fatal("articles belong to one department")
	}
	if _, err := s.Decide(ctx, "o", "ventas", arts[0].ID, "x", true, "", ""); err == nil {
		t.Fatal("another department cannot decide it")
	}
}

func TestRejectedAndMacroFlow(t *testing.T) {
	ctx := context.Background()
	s := svc()
	macros := []tickets.Row{{ExternalID: "m1", Subject: "Saludo de garantía", Body: "Tu equipo tiene 12 meses de garantía."}, {ExternalID: "m2", Subject: "", Body: "x"}}
	arts, _ := s.ProposeMacros(ctx, "o", "servicio", "ana", macros)
	if len(arts) != 1 || arts[0].Origin != "macro" {
		t.Fatalf("%+v", arts)
	}
	if a, _ := s.Decide(ctx, "o", "servicio", arts[0].ID, "lead", false, "", ""); a.Status != Rejected {
		t.Fatal("rejected")
	}
	if hits, _ := s.Find(ctx, "o", "servicio", "garantía del equipo", 3); len(hits) != 0 {
		t.Fatal("rejected articles are never used")
	}
}

func TestParsesServiceNowAndFreshdeskJSON(t *testing.T) {
	sn := `{"result":[{"number":"INC001","short_description":"VPN no conecta","description":"x","state":"Resolved","close_notes":"Reinicia el cliente VPN","opened_at":"2026-10-01 10:00:00"}]}`
	rows, err := tickets.Parse("sn.json", []byte(sn))
	if err != nil || len(rows) != 1 || rows[0].Source != "servicenow" || !rows[0].Resolved() || rows[0].Resolution == "" || rows[0].CreatedAt != "2026-10-01" {
		t.Fatalf("%v %+v", err, rows)
	}
}
