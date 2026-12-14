// Package pricelist is the company's price list (docs/auditoria-negocio/departamentos/ventas-y-servicio.md, C2): an
// Excel or CSV with SKU, unit, price, currency, floor price, validity dates, tiers by volume and the customers or
// segments a price is for. The quoting agent only uses the CURRENT list: every price it quotes cites the list, its
// version and the row; a price that does not exist, has expired or is below the floor is refused, never invented.
//
// A department owns its lists (office id): the sales of one department never read the prices of another.
package pricelist

import (
	"bytes"
	"context"
	"encoding/csv"
	"fmt"
	"io"
	"math"
	"sort"
	"strconv"
	"strings"
	"time"
	"unicode"

	"github.com/google/uuid"
	"github.com/xuri/excelize/v2"
	"golang.org/x/text/runes"
	"golang.org/x/text/transform"
	"golang.org/x/text/unicode/norm"

	"aiworkforce/backend/internal/sdoc"
)

const (
	KindList = "pricelist"
	// MaxRows bounds one list (a price list is a file of a few thousand rows, not a database).
	MaxRows  = 20000
	MaxBytes = 8 << 20
)

// Row is one price of the list.
type Row struct {
	Line        int      `json:"line"` // the row in the file the person uploaded (the header is line 1)
	SKU         string   `json:"sku"`
	Description string   `json:"description"`
	Unit        string   `json:"unit"`
	Price       float64  `json:"price"` // before VAT
	Currency    string   `json:"currency"`
	Floor       float64  `json:"floor,omitempty"` // the lowest price anyone may quote (0 = no floor set)
	Cost        float64  `json:"cost,omitempty"`  // optional: lets the margin be computed
	VATPct      float64  `json:"vat_pct,omitempty"`
	MinQty      float64  `json:"min_qty,omitempty"` // volume tier: this price applies from this quantity
	ValidFrom   string   `json:"valid_from,omitempty"`
	ValidTo     string   `json:"valid_to,omitempty"` // inclusive
	Customers   []string `json:"customers,omitempty"`
	Segments    []string `json:"segments,omitempty"`
}

// Issue is a row of the file that was not imported, with the reason.
type Issue struct {
	Line int    `json:"line"`
	Msg  string `json:"msg"`
}

// List is one imported version of a price list.
type List struct {
	ID         string    `json:"id"`
	OfficeID   string    `json:"office_id"`
	Name       string    `json:"name"`
	Version    int       `json:"version"`
	Source     string    `json:"source"` // file name
	Rows       []Row     `json:"rows,omitempty"`
	RowCount   int       `json:"row_count"`
	Issues     []Issue   `json:"issues,omitempty"`
	Active     bool      `json:"active"` // false once a newer version of the same name is imported
	ImportedBy string    `json:"imported_by"`
	ImportedAt time.Time `json:"imported_at"`
}

// Summary hides the rows (lists and screens do not need 20 000 rows).
func (l List) Summary() List { l.Rows = nil; return l }

// Service holds the rules.
type Service struct {
	Store sdoc.Store
	Now   func() time.Time
	// Zone is the company's time zone ("America/Mexico_City" when empty): "today" is the day there.
	Zone  string
	Audit func(ctx context.Context, org, actor, action, id string, d map[string]any)
}

func (s *Service) now() time.Time {
	if s.Now != nil {
		return s.Now()
	}
	return time.Now()
}

func (s *Service) today() string {
	zone := s.Zone
	if zone == "" {
		zone = "America/Mexico_City"
	}
	loc, err := time.LoadLocation(zone)
	if err != nil {
		loc = time.FixedZone("CST", -6*3600)
	}
	return s.now().In(loc).Format(sdoc.DateLayout)
}

func (s *Service) audit(ctx context.Context, org, actor, action, id string, d map[string]any) {
	if s.Audit != nil {
		s.Audit(ctx, org, actor, action, id, d)
	}
}

// ---- reading the file ----

func norm1(s string) string {
	t := transform.Chain(norm.NFD, runes.Remove(runes.In(unicode.Mn)), norm.NFC)
	out, _, err := transform.String(t, strings.ToLower(s))
	if err != nil {
		out = strings.ToLower(s)
	}
	var b strings.Builder
	for _, r := range out {
		if unicode.IsLetter(r) || unicode.IsDigit(r) {
			b.WriteRune(r)
		}
	}
	return b.String()
}

var headerAliases = map[string]string{
	"sku": "sku", "codigo": "sku", "clave": "sku", "referencia": "sku", "ref": "sku", "partida": "sku", "numerodeparte": "sku", "producto": "sku_or_desc",
	"description": "description", "descripcion": "description", "nombre": "description", "concepto": "description", "articulo": "description",
	"unit": "unit", "unidad": "unit", "um": "unit", "unidaddemedida": "unit",
	"price": "price", "precio": "price", "preciolista": "price", "preciodelista": "price", "listprice": "price", "preciounitario": "price", "importe": "price",
	"currency": "currency", "moneda": "currency", "divisa": "currency",
	"floor": "floor", "piso": "floor", "preciopiso": "floor", "preciominimo": "floor", "minimo": "floor", "floorprice": "floor", "pisodeprecio": "floor",
	"cost": "cost", "costo": "cost",
	"vat": "vat", "iva": "vat", "impuesto": "vat",
	"minqty": "min_qty", "cantidadminima": "min_qty", "desdecantidad": "min_qty", "tramo": "min_qty", "cantidaddesde": "min_qty", "volumen": "min_qty",
	"validfrom": "valid_from", "vigenciadesde": "valid_from", "vigentedesde": "valid_from", "desde": "valid_from", "inicio": "valid_from", "iniciovigencia": "valid_from", "fechainicio": "valid_from",
	"validto": "valid_to", "vigenciahasta": "valid_to", "vigentehasta": "valid_to", "hasta": "valid_to", "fin": "valid_to", "vence": "valid_to", "vencimiento": "valid_to", "finvigencia": "valid_to", "fechafin": "valid_to",
	"customers": "customers", "clientes": "customers", "cliente": "customers",
	"segments": "segments", "segmentos": "segments", "segmento": "segments", "tipodecliente": "segments", "tipocliente": "segments",
}

// ParseNumber reads a number written like 1234.50, 1,234.50, 1.234,50 or $ 1 234,50. A lone separator followed by exactly
// three digits (1.234) is ambiguous (one thousand or one and a bit) and is refused rather than guessed.
func ParseNumber(s string) (float64, error) {
	s = strings.TrimSpace(s)
	for _, p := range []string{"mxn", "usd", "eur", "$", "€"} {
		s = strings.TrimSpace(strings.TrimPrefix(strings.ToLower(s), p))
	}
	s = strings.ReplaceAll(strings.ReplaceAll(s, " ", ""), " ", "")
	s = strings.TrimSuffix(s, "%")
	if s == "" {
		return 0, fmt.Errorf("vacío")
	}
	dots, commas := strings.Count(s, "."), strings.Count(s, ",")
	switch {
	case dots > 0 && commas > 0:
		if strings.LastIndex(s, ",") > strings.LastIndex(s, ".") {
			s = strings.ReplaceAll(strings.ReplaceAll(s, ".", ""), ",", ".")
		} else {
			s = strings.ReplaceAll(s, ",", "")
		}
	case commas > 1:
		s = strings.ReplaceAll(s, ",", "")
	case dots > 1:
		s = strings.ReplaceAll(s, ".", "")
	case commas == 1:
		if len(s)-strings.Index(s, ",")-1 == 3 {
			return 0, fmt.Errorf("el número %q se puede leer de dos maneras; escríbelo sin separador de miles", s)
		}
		s = strings.Replace(s, ",", ".", 1)
	case dots == 1:
		if len(s)-strings.Index(s, ".")-1 == 3 && s[0] != '0' {
			return 0, fmt.Errorf("el número %q se puede leer de dos maneras; escríbelo sin separador de miles", s)
		}
	}
	x, err := strconv.ParseFloat(s, 64)
	if err != nil || math.IsNaN(x) || math.IsInf(x, 0) {
		return 0, fmt.Errorf("número no válido: %q", s)
	}
	return x, nil
}

func splitList(s string) []string {
	var out []string
	for _, p := range strings.FieldsFunc(s, func(r rune) bool { return r == ';' || r == '|' || r == '\n' }) {
		if p = strings.TrimSpace(p); p != "" {
			out = append(out, p)
		}
	}
	return out
}

// ReadTable turns a CSV (comma, semicolon or tab) or an .xlsx into rows of cells.
func ReadTable(name string, data []byte) ([][]string, error) {
	if len(data) == 0 {
		return nil, sdoc.Invalid("pricelist_empty", "El archivo está vacío.")
	}
	if len(data) > MaxBytes {
		return nil, sdoc.Invalid("pricelist_big", "El archivo es demasiado grande; divídelo por línea de producto.")
	}
	if strings.HasSuffix(strings.ToLower(name), ".xlsx") || bytes.HasPrefix(data, []byte("PK")) {
		f, err := excelize.OpenReader(bytes.NewReader(data))
		if err != nil {
			return nil, sdoc.Invalid("pricelist_xlsx", "No pude abrir el Excel. Guárdalo de nuevo como .xlsx o como CSV.")
		}
		defer f.Close()
		sheets := f.GetSheetList()
		if len(sheets) == 0 {
			return nil, sdoc.Invalid("pricelist_empty", "El Excel no tiene hojas.")
		}
		rows, err := f.GetRows(sheets[0])
		if err != nil {
			return nil, sdoc.Invalid("pricelist_xlsx", "No pude leer la primera hoja del Excel.")
		}
		return rows, nil
	}
	text := strings.TrimPrefix(string(data), "\xef\xbb\xbf")
	first := text
	if i := strings.IndexByte(text, '\n'); i >= 0 {
		first = text[:i]
	}
	delim := ','
	if strings.Count(first, ";") > strings.Count(first, ",") {
		delim = ';'
	}
	if strings.Count(first, "\t") > strings.Count(first, string(delim)) {
		delim = '\t'
	}
	r := csv.NewReader(strings.NewReader(text))
	r.Comma, r.FieldsPerRecord, r.LazyQuotes = delim, -1, true
	var out [][]string
	for {
		rec, err := r.Read()
		if err == io.EOF {
			break
		}
		if err != nil {
			return nil, sdoc.Invalid("pricelist_csv", "No pude leer el CSV. Revisa que cada fila tenga las mismas columnas.")
		}
		out = append(out, rec)
	}
	return out, nil
}

// Parse reads the table of a price list: the first non-empty row is the header. Rows with a problem are skipped and
// reported; an error comes back only when nothing can be imported.
func Parse(table [][]string) ([]Row, []Issue, error) {
	hdr := -1
	for i, r := range table {
		for _, c := range r {
			if strings.TrimSpace(c) != "" {
				hdr = i
				break
			}
		}
		if hdr >= 0 {
			break
		}
	}
	if hdr < 0 {
		return nil, nil, sdoc.Invalid("pricelist_empty", "El archivo no tiene filas.")
	}
	col := map[string]int{}
	for i, c := range table[hdr] {
		if k, ok := headerAliases[norm1(c)]; ok {
			if _, dup := col[k]; !dup {
				col[k] = i
			}
		}
	}
	if _, ok := col["sku"]; !ok {
		if i, ok2 := col["sku_or_desc"]; ok2 {
			col["sku"] = i
		}
	}
	if _, ok := col["description"]; !ok {
		if i, ok2 := col["sku_or_desc"]; ok2 && col["sku"] != i {
			col["description"] = i
		}
	}
	if _, ok := col["sku"]; !ok {
		return nil, nil, sdoc.Invalid("pricelist_columns", "Falta la columna del SKU (también puede llamarse «Código» o «Clave»).")
	}
	if _, ok := col["price"]; !ok {
		return nil, nil, sdoc.Invalid("pricelist_columns", "Falta la columna del precio (también puede llamarse «Precio de lista»).")
	}
	cell := func(r []string, k string) string {
		if i, ok := col[k]; ok && i < len(r) {
			return strings.TrimSpace(r[i])
		}
		return ""
	}
	var rows []Row
	var issues []Issue
	for i := hdr + 1; i < len(table); i++ {
		r, line := table[i], i+1
		empty := true
		for _, c := range r {
			if strings.TrimSpace(c) != "" {
				empty = false
			}
		}
		if empty {
			continue
		}
		bad := func(msg string) { issues = append(issues, Issue{Line: line, Msg: msg}) }
		row := Row{Line: line, SKU: cell(r, "sku"), Description: cell(r, "description"), Unit: cell(r, "unit"), Currency: strings.ToUpper(cell(r, "currency"))}
		if row.SKU == "" {
			bad("falta el SKU")
			continue
		}
		p, err := ParseNumber(cell(r, "price"))
		if err != nil || p < 0 {
			if err == nil {
				err = fmt.Errorf("negativo")
			}
			bad("precio no válido: " + err.Error())
			continue
		}
		row.Price = p
		if row.Currency == "" {
			row.Currency = "MXN"
		}
		if len(row.Currency) != 3 {
			bad("moneda no válida (" + row.Currency + ")")
			continue
		}
		skip := false
		for _, f := range []struct {
			key string
			dst *float64
		}{{"floor", &row.Floor}, {"cost", &row.Cost}, {"vat", &row.VATPct}, {"min_qty", &row.MinQty}} {
			if v := cell(r, f.key); v != "" {
				x, err := ParseNumber(v)
				if err != nil || x < 0 {
					bad(f.key + " no válido (" + v + ")")
					skip = true
					break
				}
				*f.dst = x
			}
		}
		if skip {
			continue
		}
		if row.Floor > row.Price {
			bad("el piso es mayor que el precio de lista")
			continue
		}
		var derr error
		var ok bool
		if row.ValidFrom, ok, derr = sdoc.ParseDate(cell(r, "valid_from")); derr != nil {
			bad("vigencia desde: " + derr.Error())
			continue
		} else if !ok {
			row.ValidFrom = ""
		}
		if row.ValidTo, ok, derr = sdoc.ParseDate(cell(r, "valid_to")); derr != nil {
			bad("vigencia hasta: " + derr.Error())
			continue
		} else if !ok {
			row.ValidTo = ""
		}
		if row.ValidFrom != "" && row.ValidTo != "" && row.ValidTo < row.ValidFrom {
			bad("la vigencia termina antes de empezar")
			continue
		}
		row.Customers, row.Segments = splitList(cell(r, "customers")), splitList(cell(r, "segments"))
		rows = append(rows, row)
		if len(rows) > MaxRows {
			return nil, nil, sdoc.Invalid("pricelist_big", "La lista tiene demasiadas filas; divídela por línea de producto.")
		}
	}
	if len(rows) == 0 {
		msg := "No encontré ningún precio utilizable en el archivo."
		if len(issues) > 0 {
			msg += " Primer problema: fila " + strconv.Itoa(issues[0].Line) + ", " + issues[0].Msg + "."
		}
		return nil, issues, sdoc.Invalid("pricelist_no_rows", msg)
	}
	return rows, issues, nil
}

// Import reads the file and stores it as the next version of the list called name in the department. The previous
// version of the same name stops being used at once: two lists with the same name never quote together.
func (s *Service) Import(ctx context.Context, org, office, actor, name, file string, data []byte) (List, error) {
	name = strings.TrimSpace(name)
	if name == "" {
		name = strings.TrimSuffix(file, ".csv")
		name = strings.TrimSuffix(name, ".xlsx")
	}
	if name == "" {
		return List{}, sdoc.Invalid("pricelist_name", "Ponle un nombre a la lista de precios.")
	}
	table, err := ReadTable(file, data)
	if err != nil {
		return List{}, err
	}
	rows, issues, err := Parse(table)
	if err != nil {
		return List{}, err
	}
	all, err := sdoc.ListJSON[List](ctx, s.Store, org, KindList)
	if err != nil {
		return List{}, err
	}
	version := 1
	now := s.now().UTC()
	for _, l := range all {
		if l.OfficeID != office || !strings.EqualFold(l.Name, name) {
			continue
		}
		if l.Version >= version {
			version = l.Version + 1
		}
		if l.Active {
			l.Active = false
			if err := sdoc.PutJSON(ctx, s.Store, org, KindList, l.ID, l.OfficeID, l, now); err != nil {
				return List{}, err
			}
		}
	}
	l := List{ID: uuid.NewString(), OfficeID: office, Name: name, Version: version, Source: file, Rows: rows, RowCount: len(rows), Issues: issues, Active: true, ImportedBy: actor, ImportedAt: now}
	if err := sdoc.PutJSON(ctx, s.Store, org, KindList, l.ID, office, l, now); err != nil {
		return List{}, err
	}
	s.audit(ctx, org, actor, "pricelist.imported", l.ID, map[string]any{"office_id": office, "name": name, "version": version, "rows": len(rows), "skipped": len(issues)})
	return l, nil
}

// Lists returns the lists of a department (rows hidden), newest first.
func (s *Service) Lists(ctx context.Context, org, office string) ([]List, error) {
	all, err := sdoc.ListJSON[List](ctx, s.Store, org, KindList)
	if err != nil {
		return nil, err
	}
	var out []List
	for _, l := range all {
		if l.OfficeID == office {
			out = append(out, l.Summary())
		}
	}
	sort.SliceStable(out, func(i, j int) bool { return out[i].ImportedAt.After(out[j].ImportedAt) })
	return out, nil
}

// ---- quoting ----

// Statuses of a quoted line.
const (
	OK          = "ok"
	NotFound    = "not_found" // the SKU is in no current list
	Expired     = "expired"   // the SKU has prices, none valid today
	NotYet      = "not_yet"   // the only prices start later
	NotForYou   = "not_for_customer"
	BelowFloor  = "below_floor" // the offered price is under the floor
	CurrencyBad = "currency_mismatch"
)

// Line is one line of a quote.
type Line struct {
	SKU      string  `json:"sku"`
	Qty      float64 `json:"qty"`
	Offered  float64 `json:"offered_price,omitempty"` // the price someone wants to quote (0 = quote the list)
	Currency string  `json:"currency,omitempty"`
}

// Customer is who the quote is for.
type Customer struct {
	Name    string
	Segment string
}

// Citation says where a price came from.
type Citation struct {
	ListID   string `json:"list_id"`
	ListName string `json:"list_name"`
	Version  int    `json:"version"`
	Line     int    `json:"line"`
}

func (c Citation) String() string {
	return fmt.Sprintf("%s v%d, fila %d", c.ListName, c.Version, c.Line)
}

// Quoted is the answer for one line.
type Quoted struct {
	Line
	Status  string `json:"status"`
	Message string `json:"message"` // Spanish, for the agents and the audit
	// Args are the values of the sentence for this Status (sku, and the date, currency or amounts it mentions): the screens
	// write it in the person's language.
	Args      []string  `json:"args,omitempty"`
	ListPrice float64   `json:"list_price,omitempty"`
	Price     float64   `json:"price,omitempty"` // the price to use (the offered one when it is allowed, else the list's)
	Floor     float64   `json:"floor,omitempty"`
	DiscPct   float64   `json:"discount_pct"`
	MarginPct *float64  `json:"margin_pct,omitempty"`
	VATPct    float64   `json:"vat_pct,omitempty"`
	Total     float64   `json:"total,omitempty"` // price x qty before VAT
	Cite      *Citation `json:"cite,omitempty"`
}

// Blocked reports whether the line cannot be quoted as asked.
func (q Quoted) Blocked() bool { return q.Status != OK }

func inList(list []string, v string) bool {
	v = strings.ToLower(strings.TrimSpace(v))
	if v == "" {
		return false
	}
	for _, x := range list {
		if strings.ToLower(strings.TrimSpace(x)) == v {
			return true
		}
	}
	return false
}

// Quote prices lines for a customer with the current lists of the department, on the given day ("" = today there).
func (s *Service) Quote(ctx context.Context, org, office string, cust Customer, day string, lines []Line) ([]Quoted, error) {
	all, err := sdoc.ListJSON[List](ctx, s.Store, org, KindList)
	if err != nil {
		return nil, err
	}
	var current []List
	for _, l := range all {
		if l.Active && l.OfficeID == office {
			current = append(current, l)
		}
	}
	if day == "" {
		day = s.today()
	}
	out := make([]Quoted, 0, len(lines))
	for _, ln := range lines {
		out = append(out, quoteLine(current, cust, day, ln))
	}
	return out, nil
}

type cand struct {
	row  Row
	list List
}

func quoteLine(lists []List, cust Customer, day string, ln Line) Quoted {
	q := Quoted{Line: ln}
	sku := strings.ToLower(strings.TrimSpace(ln.SKU))
	if ln.Qty <= 0 {
		q.Qty = 1
	}
	var all, valid, mine []cand
	var future bool
	for _, l := range lists {
		for _, r := range l.Rows {
			if strings.ToLower(r.SKU) != sku {
				continue
			}
			all = append(all, cand{r, l})
			if r.ValidFrom != "" && r.ValidFrom > day {
				future = true
				continue
			}
			if r.ValidTo != "" && r.ValidTo < day {
				continue
			}
			valid = append(valid, cand{r, l})
		}
	}
	switch {
	case len(all) == 0:
		q.Status, q.Message = NotFound, fmt.Sprintf("El SKU %s no está en la lista de precios vigente. No cotices un precio inventado: pídelo a quien mantiene la lista.", ln.SKU)
		q.Args = []string{ln.SKU}
		return q
	case len(valid) == 0 && future:
		q.Status, q.Message = NotYet, fmt.Sprintf("El precio de %s todavía no entra en vigor.", ln.SKU)
		q.Args = []string{ln.SKU}
		return q
	case len(valid) == 0:
		last := ""
		for _, c := range all {
			if c.row.ValidTo > last {
				last = c.row.ValidTo
			}
		}
		q.Status, q.Message = Expired, fmt.Sprintf("El precio de %s venció el %s. No lo cotices; pide la lista actualizada.", ln.SKU, last)
		q.Args = []string{ln.SKU, last}
		return q
	}
	// who it is for: a row restricted to customers or segments only applies to them
	for _, c := range valid {
		r := c.row
		if (len(r.Customers) > 0 || len(r.Segments) > 0) && !inList(r.Customers, cust.Name) && !inList(r.Segments, cust.Segment) {
			continue
		}
		if r.MinQty > 0 && q.Qty < r.MinQty {
			continue
		}
		if ln.Currency != "" && !strings.EqualFold(ln.Currency, r.Currency) {
			continue
		}
		mine = append(mine, c)
	}
	if len(mine) == 0 {
		cur := ""
		for _, c := range valid {
			cur = c.row.Currency
		}
		if ln.Currency != "" && !strings.EqualFold(ln.Currency, cur) {
			q.Status, q.Message = CurrencyBad, fmt.Sprintf("La lista de %s está en %s, no en %s.", ln.SKU, cur, strings.ToUpper(ln.Currency))
			q.Args = []string{ln.SKU, cur, strings.ToUpper(ln.Currency)}
			return q
		}
		q.Status, q.Message = NotForYou, fmt.Sprintf("El precio vigente de %s no aplica a este cliente o a esta cantidad.", ln.SKU)
		q.Args = []string{ln.SKU}
		return q
	}
	// most specific first: customer > segment > general, then the biggest tier reached, then the newest list
	score := func(c cand) (int, float64, int) {
		spec := 0
		switch {
		case inList(c.row.Customers, cust.Name):
			spec = 2
		case inList(c.row.Segments, cust.Segment):
			spec = 1
		}
		return spec, c.row.MinQty, c.list.Version
	}
	sort.SliceStable(mine, func(i, j int) bool {
		a1, a2, a3 := score(mine[i])
		b1, b2, b3 := score(mine[j])
		if a1 != b1 {
			return a1 > b1
		}
		if a2 != b2 {
			return a2 > b2
		}
		return a3 > b3
	})
	c := mine[0]
	q.ListPrice, q.Floor, q.VATPct = c.row.Price, c.row.Floor, c.row.VATPct
	q.Currency = c.row.Currency
	q.Cite = &Citation{ListID: c.list.ID, ListName: c.list.Name, Version: c.list.Version, Line: c.row.Line}
	q.Price = c.row.Price
	if ln.Offered > 0 {
		q.Price = ln.Offered
		if c.row.Floor > 0 && ln.Offered < c.row.Floor {
			q.Status = BelowFloor
			q.Message = fmt.Sprintf("El precio ofrecido (%.2f) está por debajo del piso de %s (%.2f). No se puede cotizar.", ln.Offered, ln.SKU, c.row.Floor)
			q.Args = []string{fmt.Sprintf("%.2f", ln.Offered), ln.SKU, fmt.Sprintf("%.2f", c.row.Floor)}
			return q
		}
	}
	if q.ListPrice > 0 && q.Price < q.ListPrice {
		q.DiscPct = math.Round((q.ListPrice-q.Price)/q.ListPrice*10000) / 100
	}
	if c.row.Cost > 0 && q.Price > 0 {
		m := math.Round((q.Price-c.row.Cost)/q.Price*10000) / 100
		q.MarginPct = &m
	}
	q.Total = math.Round(q.Price*q.Qty*100) / 100
	q.Status, q.Message = OK, "Precio de "+q.Cite.String()+"."
	return q
}
