package pricelist

import (
	"context"
	"strings"
	"testing"
	"time"

	"aiworkforce/backend/internal/sdoc"
)

const csvList = `SKU;Descripción;Unidad;Precio de lista;Moneda;Piso;Costo;Vigencia desde;Vigencia hasta;IVA;Cantidad mínima;Clientes;Segmento
A-100;Bomba;pza;1.250,00;MXN;1.000,00;800;01/01/2026;31/12/2026;16;;;
A-100;Bomba volumen;pza;1.100,00;MXN;950;800;01/01/2026;31/12/2026;16;10;;
A-100;Bomba Gobierno;pza;1.150,00;MXN;1000;800;01/01/2026;31/12/2026;16;;;Gobierno
B-200;Válvula;pza;300;MXN;250;;01/01/2025;30/11/2026;16;;;
C-300;Futuro;pza;99;MXN;;;01/02/2027;;16;;;
D-400;Mal piso;pza;100;MXN;200;;;;;;;
E-500;Precio raro;pza;1.234;MXN;;;;;;;;
`

func svc(today string) *Service {
	t, _ := time.Parse(sdoc.DateLayout, today)
	return &Service{Store: sdoc.NewMemStore(), Now: func() time.Time { return t.Add(12 * time.Hour) }}
}

func TestImportReadsSpanishFileAndReportsBadRows(t *testing.T) {
	s := svc("2026-12-13")
	l, err := s.Import(context.Background(), "o", "ventas", "ana", "Lista 2026", "lista.csv", []byte(csvList))
	if err != nil {
		t.Fatal(err)
	}
	if l.RowCount != 5 || len(l.Issues) != 2 {
		t.Fatalf("rows=%d issues=%v", l.RowCount, l.Issues)
	}
	if l.Rows[0].Price != 1250 || l.Rows[0].Floor != 1000 || l.Rows[0].ValidFrom != "2026-01-01" || l.Rows[0].ValidTo != "2026-12-31" {
		t.Fatalf("row 0 %+v", l.Rows[0])
	}
	joined := l.Issues[0].Msg + l.Issues[1].Msg
	if !strings.Contains(joined, "piso") || !strings.Contains(joined, "dos maneras") {
		t.Fatalf("issues should explain the floor and the ambiguous number: %v", l.Issues)
	}
}

func TestQuoteCitesRowAndAppliesTiersAndSegments(t *testing.T) {
	ctx := context.Background()
	s := svc("2026-12-13")
	if _, err := s.Import(ctx, "o", "ventas", "ana", "Lista 2026", "l.csv", []byte(csvList)); err != nil {
		t.Fatal(err)
	}
	q, _ := s.Quote(ctx, "o", "ventas", Customer{Name: "Acme", Segment: ""}, "", []Line{{SKU: "a-100", Qty: 1}, {SKU: "A-100", Qty: 20}})
	if q[0].Status != OK || q[0].Price != 1250 || q[0].Cite == nil || q[0].Cite.Line != 2 || q[0].Cite.Version != 1 {
		t.Fatalf("plain: %+v", q[0])
	}
	if q[1].Price != 1100 || q[1].Cite.Line != 3 {
		t.Fatalf("volume tier: %+v", q[1])
	}
	if q[1].MarginPct == nil || *q[1].MarginPct < 27 || *q[1].MarginPct > 28 {
		t.Fatalf("margin: %+v", q[1].MarginPct)
	}
	g, _ := s.Quote(ctx, "o", "ventas", Customer{Name: "SEP", Segment: "gobierno"}, "", []Line{{SKU: "A-100", Qty: 1}})
	if g[0].Price != 1150 || g[0].Cite.Line != 4 {
		t.Fatalf("segment price: %+v", g[0])
	}
}

func TestExpiredPriceIsRefusedAndNeverInvented(t *testing.T) {
	ctx := context.Background()
	s := svc("2026-12-13")
	_, _ = s.Import(ctx, "o", "ventas", "ana", "Lista 2026", "l.csv", []byte(csvList))
	q, _ := s.Quote(ctx, "o", "ventas", Customer{Name: "Acme"}, "", []Line{{SKU: "B-200", Qty: 1}, {SKU: "ZZZ", Qty: 1}, {SKU: "C-300", Qty: 1}})
	if q[0].Status != Expired || q[0].Price != 0 || !strings.Contains(q[0].Message, "2026-11-30") {
		t.Fatalf("expired: %+v", q[0])
	}
	if q[1].Status != NotFound || q[1].Price != 0 {
		t.Fatalf("unknown: %+v", q[1])
	}
	if q[2].Status != NotYet {
		t.Fatalf("future: %+v", q[2])
	}
	// the screens word the sentence from the status and these values
	if strings.Join(q[0].Args, "|") != "B-200|2026-11-30" || strings.Join(q[1].Args, "|") != "ZZZ" || len(q[2].Args) != 1 {
		t.Fatalf("args: %v %v %v", q[0].Args, q[1].Args, q[2].Args)
	}
	// the last valid day is inclusive; one day later it is gone
	last, _ := s.Quote(ctx, "o", "ventas", Customer{}, "2026-11-30", []Line{{SKU: "B-200"}})
	next, _ := s.Quote(ctx, "o", "ventas", Customer{}, "2026-12-01", []Line{{SKU: "B-200"}})
	if last[0].Status != OK || next[0].Status != Expired {
		t.Fatalf("boundary: %v %v", last[0].Status, next[0].Status)
	}
}

func TestFloorIsEnforced(t *testing.T) {
	ctx := context.Background()
	s := svc("2026-12-13")
	_, _ = s.Import(ctx, "o", "ventas", "ana", "Lista 2026", "l.csv", []byte(csvList))
	q, _ := s.Quote(ctx, "o", "ventas", Customer{Name: "Acme"}, "", []Line{{SKU: "A-100", Qty: 1, Offered: 999}, {SKU: "A-100", Qty: 1, Offered: 1000}})
	if q[0].Status != BelowFloor || !q[0].Blocked() {
		t.Fatalf("below floor must block: %+v", q[0])
	}
	if q[1].Status != OK || q[1].DiscPct != 20 {
		t.Fatalf("at the floor is allowed and states its discount: %+v", q[1])
	}
}

func TestNewVersionReplacesOldAndOfficesAreSeparate(t *testing.T) {
	ctx := context.Background()
	s := svc("2026-12-13")
	_, _ = s.Import(ctx, "o", "ventas", "ana", "Lista", "a.csv", []byte("sku,precio\nX,10\n"))
	l2, _ := s.Import(ctx, "o", "ventas", "ana", "lista", "b.csv", []byte("sku,precio\nX,12\n"))
	if l2.Version != 2 {
		t.Fatalf("version %d", l2.Version)
	}
	q, _ := s.Quote(ctx, "o", "ventas", Customer{}, "", []Line{{SKU: "X"}})
	if q[0].Price != 12 || q[0].Cite.Version != 2 {
		t.Fatalf("only the current version quotes: %+v", q[0])
	}
	other, _ := s.Quote(ctx, "o", "servicio", Customer{}, "", []Line{{SKU: "X"}})
	if other[0].Status != NotFound {
		t.Fatalf("another office must not see the list: %+v", other[0])
	}
	lists, _ := s.Lists(ctx, "o", "servicio")
	if len(lists) != 0 {
		t.Fatalf("lists leaked: %v", lists)
	}
}

func TestImportRejectsFileWithoutPriceColumn(t *testing.T) {
	_, err := svc("2026-12-13").Import(context.Background(), "o", "v", "a", "x", "x.csv", []byte("sku,color\nA,rojo\n"))
	if e, ok := sdoc.AsError(err); !ok || e.Code != "pricelist_columns" {
		t.Fatalf("got %v", err)
	}
}
