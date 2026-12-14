package bankstmt

import (
	"bytes"
	"encoding/csv"
	"errors"
	"fmt"
	"sort"
	"strconv"
	"strings"
	"time"
	"unicode"

	"aiworkforce/backend/internal/fincents"
)

// Field names of a column mapping.
const (
	FDate        = "date"
	FValueDate   = "value_date"
	FDescription = "description"
	FReference   = "reference"
	FDebit       = "debit"   // separate column of money out (positive numbers)
	FCredit      = "credit"  // separate column of money in
	FAmount      = "amount"  // one signed column (negative = out), unless InvertSign
	FBalance     = "balance" // running balance after each movement
)

// Mapping tells how the columns of a bank's CSV/Excel file become movements. It is what a person confirms once and what
// is remembered per bank account (see the store in internal/infrastructure/postgres).
type Mapping struct {
	Version    int            `json:"version"`
	Profile    string         `json:"profile,omitempty"`
	HeaderRow  int            `json:"header_row"` // 0-based row of the headers; -1 when the file has none
	Cols       map[string]int `json:"cols"`       // field -> 0-based column
	DateOrder  string         `json:"date_order"` // dmy | mdy | ymd ("" = decide from the data)
	Decimal    string         `json:"decimal"`    // "." | "," | "" (decide from the data)
	InvertSign bool           `json:"invert_sign"`
	// DecimalHint is the usual decimal mark of the bank profile, used only when the data cannot tell (every number looks like 1,234).
	DecimalHint string   `json:"decimal_hint,omitempty"`
	Headers     []string `json:"headers,omitempty"` // headers as seen when it was saved (to notice a changed layout)
}

// Profile is a known bank layout, matched by header names. NONE of the profiles was verified against a real file or a
// public specification in this round (the report found only a positional Banorte layout): Verified is false for all of
// them and every result says so; the Mapping fallback is how a person fixes a wrong guess.
type Profile struct {
	ID        string
	Bank      string
	Country   string
	Verified  bool
	Signature []string // normalized header names that identify it
	Default   struct{ DateOrder, Decimal string }
	Note      string
}

func p(id, bank, country, order, dec string, sig ...string) Profile {
	pr := Profile{ID: id, Bank: bank, Country: country, Verified: false, Signature: sig,
		Note: "Formato sin verificar: se reconoce por el nombre de las columnas; confirma el mapa de columnas antes de usarlo."}
	pr.Default.DateOrder, pr.Default.Decimal = order, dec
	return pr
}

// Profiles lists the known layouts (all unverified).
func Profiles() []Profile {
	return []Profile{
		p("bbva_mx", "BBVA (México)", "MX", "dmy", ".", "fecha", "concepto", "cargo", "abono", "saldo"),
		p("santander_mx", "Santander (México)", "MX", "dmy", ".", "fecha", "descripcion", "cargo", "abono", "saldo"),
		p("banorte_mx", "Banorte (México)", "MX", "dmy", ".", "fecha", "descripcion", "retiros", "depositos", "saldo"),
		p("banamex_mx", "Banamex / Citi (México)", "MX", "dmy", ".", "fecha", "descripcion", "retiros", "depositos", "saldo"),
		p("caixabank_es", "CaixaBank (España)", "ES", "dmy", ",", "fecha", "fecha valor", "movimiento", "mas datos", "importe", "saldo"),
		p("sabadell_es", "Sabadell (España)", "ES", "dmy", ",", "fecha operacion", "fecha valor", "concepto", "importe", "saldo"),
	}
}

var synonyms = map[string][]string{
	FDate:        {"fecha", "fecha operacion", "fecha de operacion", "fecha contable", "fecha movimiento", "fecha mov", "date", "booking date", "posting date", "f operativa"},
	FValueDate:   {"fecha valor", "fecha de valor", "f valor", "value date", "fecha liquidacion"},
	FDescription: {"descripcion", "concepto", "detalle", "movimiento", "descripcion del movimiento", "concepto / referencia", "description", "narrative", "details", "mas datos", "leyenda"},
	FReference:   {"referencia", "ref", "folio", "numero de referencia", "referencia numerica", "clave de rastreo", "reference", "documento", "num documento", "no de referencia"},
	FDebit:       {"cargo", "cargos", "retiro", "retiros", "debito", "debe", "debit", "withdrawals", "salida", "egresos"},
	FCredit:      {"abono", "abonos", "deposito", "depositos", "credito", "haber", "credit", "deposits", "entrada", "ingresos"},
	FAmount:      {"importe", "monto", "cantidad", "amount", "cargo/abono", "cargo abono", "importe (eur)", "importe eur", "importe mxn"},
	FBalance:     {"saldo", "balance", "saldo final", "saldo disponible", "saldo contable", "saldo (eur)"},
}

// NormHeader folds a header: lower case, no accents, no punctuation noise.
func NormHeader(s string) string {
	var b strings.Builder
	for _, r := range strings.ToLower(strings.TrimSpace(s)) {
		switch r {
		case 'á', 'à', 'ä':
			r = 'a'
		case 'é', 'è', 'ë':
			r = 'e'
		case 'í', 'ì', 'ï':
			r = 'i'
		case 'ó', 'ò', 'ö':
			r = 'o'
		case 'ú', 'ù', 'ü':
			r = 'u'
		case 'ñ':
			r = 'n'
		}
		if unicode.IsLetter(r) || unicode.IsDigit(r) || r == '/' || r == '(' || r == ')' {
			b.WriteRune(r)
		} else if b.Len() > 0 {
			b.WriteByte(' ')
		}
	}
	return strings.TrimSpace(b.String())
}

// ReadDelimited reads CSV/TSV text (delimiter chosen from the first lines) into rows of strings.
func ReadDelimited(data []byte) ([][]string, error) {
	if len(data) > MaxBytes {
		return nil, ErrTooLarge
	}
	t := text(data)
	delim := ','
	best := 0
	lines := strings.SplitN(t, "\n", 40)
	for _, d := range []rune{',', ';', '\t', '|'} {
		n := 0
		for _, l := range lines {
			if c := strings.Count(l, string(d)); c > 0 {
				n += c
			}
		}
		if n > best {
			best, delim = n, d
		}
	}
	r := csv.NewReader(bytes.NewReader([]byte(t)))
	r.Comma, r.LazyQuotes, r.FieldsPerRecord, r.TrimLeadingSpace = delim, true, -1, true
	var rows [][]string
	for {
		rec, err := r.Read()
		if err != nil {
			if errors.Is(err, csv.ErrFieldCount) {
				continue
			}
			if err.Error() == "EOF" {
				break
			}
			var pe *csv.ParseError
			if errors.As(err, &pe) {
				continue
			}
			break
		}
		rows = append(rows, rec)
		if len(rows) >= MaxEntries+100 {
			break
		}
	}
	return rows, nil
}

// Guess is the automatic reading of a table of rows.
type Guess struct {
	Mapping     Mapping
	Profile     *Profile
	Confident   bool     // date and an amount (or debit+credit) were found by header
	Headers     []string // the header row as read, for the column-mapping screen
	Preview     [][]string
	Explanation string
}

// ErrNeedsMapping is returned when the columns could not be recognized: the caller shows the mapping screen (Guess has
// the headers and a preview) and the person picks the columns once.
var ErrNeedsMapping = errors.New("bankstmt: the columns could not be recognized; choose them once")

// GuessMapping looks for the header row among the first 60 rows and matches column names to fields.
func GuessMapping(rows [][]string) (Guess, error) {
	var g Guess
	g.Mapping = Mapping{Version: 1, HeaderRow: -1, Cols: map[string]int{}}
	bestRow, bestScore := -1, 0
	var bestCols map[string]int
	for i := 0; i < len(rows) && i < 60; i++ {
		cols, score := matchHeader(rows[i])
		if score > bestScore {
			bestRow, bestScore, bestCols = i, score, cols
		}
	}
	for i := 0; i < len(rows) && i < 8; i++ {
		row := rows[i]
		if len(row) > 12 {
			row = row[:12]
		}
		g.Preview = append(g.Preview, row)
	}
	if bestRow < 0 {
		g.Explanation = "No se reconocieron encabezados de columnas."
		return g, ErrNeedsMapping
	}
	g.Mapping.HeaderRow, g.Mapping.Cols = bestRow, bestCols
	for _, h := range rows[bestRow] {
		g.Headers = append(g.Headers, h)
	}
	g.Mapping.Headers = g.Headers
	_, hasDate := bestCols[FDate]
	_, hasAmt := bestCols[FAmount]
	_, hasDeb := bestCols[FDebit]
	_, hasCre := bestCols[FCredit]
	g.Confident = hasDate && (hasAmt || (hasDeb && hasCre))
	// profile by signature
	norm := map[string]bool{}
	for _, h := range rows[bestRow] {
		norm[NormHeader(h)] = true
	}
	var tied []*Profile
	bp := 0
	profiles := Profiles()
	for i := range profiles {
		pr := &profiles[i]
		hit := 0
		for _, sg := range pr.Signature {
			if norm[sg] {
				hit++
			}
		}
		if hit < len(pr.Signature) {
			continue
		}
		switch {
		case hit > bp:
			bp, tied = hit, []*Profile{pr}
		case hit == bp:
			tied = append(tied, pr)
		}
	}
	if len(tied) == 1 {
		g.Profile = tied[0]
		g.Mapping.Profile = tied[0].ID
		g.Mapping.DecimalHint = tied[0].Default.Decimal
	} else if len(tied) > 1 {
		g.Explanation = "Las columnas encajan con varios bancos (" + tied[0].Bank + ", " + tied[1].Bank + "): elige el tuyo."
		g.Mapping.DecimalHint = tied[0].Default.Decimal
	}
	if !g.Confident {
		g.Explanation = "Se encontraron algunas columnas pero falta la fecha o el importe (o cargo y abono)."
		return g, ErrNeedsMapping
	}
	if g.Profile != nil && g.Explanation == "" {
		g.Explanation = "Parece el formato de " + g.Profile.Bank + " (sin verificar contra un archivo real): confirma las columnas."
	} else if g.Explanation == "" {
		g.Explanation = "Columnas reconocidas por el nombre de sus encabezados."
	}
	return g, nil
}

func matchHeader(row []string) (map[string]int, int) {
	cols := map[string]int{}
	used := map[int]bool{}
	// exact matches first, in a fixed field order so that "fecha valor" is not taken as "fecha"
	order := []string{FValueDate, FDate, FBalance, FDebit, FCredit, FAmount, FReference, FDescription}
	for _, field := range order {
		for ci, h := range row {
			if used[ci] {
				continue
			}
			nh := NormHeader(h)
			if nh == "" {
				continue
			}
			for _, s := range synonyms[field] {
				if nh == s {
					if _, ok := cols[field]; !ok {
						cols[field] = ci
						used[ci] = true
					}
					break
				}
			}
		}
	}
	score := 0
	for range cols {
		score++
	}
	if _, ok := cols[FDate]; !ok {
		score = score / 2
	}
	return cols, score
}

// MonthNumber reads a three-letter month in Spanish or English.
func monthNumber(s string) int {
	s = strings.ToLower(s)
	if len(s) > 3 {
		s = s[:3]
	}
	for i, m := range []string{"ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic"} {
		if s == m {
			return i + 1
		}
	}
	switch s {
	case "jan":
		return 1
	case "apr":
		return 4
	case "aug":
		return 8
	case "dec":
		return 12
	case "set":
		return 9
	}
	return 0
}

// ParseDate reads a bank date: 2026-11-03, 03/11/2026, 3-nov-2026, 03/11/26, 2026-11-03T10:00:00, or an Excel serial
// number. order is "dmy", "mdy" or "ymd" and only matters for all-numeric day/month dates.
func ParseDate(s, order string) (string, bool) {
	s = strings.TrimSpace(s)
	if s == "" {
		return "", false
	}
	if i := strings.IndexAny(s, "T "); i > 0 && len(s) > 10 && (s[i] == 'T' || strings.Contains(s[i:], ":")) {
		s = s[:i]
	}
	if n, err := strconv.Atoi(s); err == nil && n >= 20000 && n <= 80000 { // Excel serial (1900 system)
		return fromExcelSerial(n)
	}
	sep := func(r rune) bool { return r == '/' || r == '-' || r == '.' || r == ' ' }
	parts := strings.FieldsFunc(s, sep)
	if len(parts) == 1 && len(s) == 8 && isDigits(s) { // 20261103 or 03112026
		if order == "ymd" || s[:2] == "20" || s[:2] == "19" {
			parts = []string{s[:4], s[4:6], s[6:]}
			order = "ymd"
		} else {
			parts = []string{s[:2], s[2:4], s[4:]}
		}
	}
	if len(parts) != 3 {
		return "", false
	}
	var y, m, d int
	num := func(x string) (int, bool) {
		if !isDigits(x) {
			return 0, false
		}
		return atoi(x), true
	}
	if mn := monthNumber(parts[1]); mn > 0 && !isDigits(parts[1]) {
		var ok1, ok2 bool
		d, ok1 = num(parts[0])
		y, ok2 = num(parts[2])
		m = mn
		if !ok1 || !ok2 {
			return "", false
		}
	} else {
		a, ok1 := num(parts[0])
		b, ok2 := num(parts[1])
		c, ok3 := num(parts[2])
		if !ok1 || !ok2 || !ok3 {
			return "", false
		}
		switch {
		case len(parts[0]) == 4 || order == "ymd":
			y, m, d = a, b, c
		case order == "mdy":
			m, d, y = a, b, c
		default:
			d, m, y = a, b, c
		}
	}
	if y < 100 {
		if y >= 70 {
			y += 1900
		} else {
			y += 2000
		}
	}
	if y < 1990 || y > 2100 {
		return "", false
	}
	return isoDate(y, m, d)
}

func fromExcelSerial(n int) (string, bool) {
	if n < 61 { // before 1900-03-01 the 1900 system has a phantom leap day: not a bank date
		return "", false
	}
	t := time.Date(1899, 12, 30, 0, 0, 0, 0, time.UTC).AddDate(0, 0, n)
	return isoDate(t.Year(), int(t.Month()), t.Day())
}

func detectDateOrder(rows [][]string, col, from int) string {
	for i := from; i < len(rows) && i < from+400; i++ {
		if col >= len(rows[i]) {
			continue
		}
		parts := strings.FieldsFunc(strings.TrimSpace(rows[i][col]), func(r rune) bool { return r == '/' || r == '-' || r == '.' })
		if len(parts) != 3 || len(parts[0]) == 4 || !isDigits(parts[0]) || !isDigits(parts[1]) {
			continue
		}
		if atoi(parts[0]) > 12 {
			return "dmy"
		}
		if atoi(parts[1]) > 12 {
			return "mdy"
		}
	}
	return ""
}

func detectDecimal(rows [][]string, cols []int, from int) string {
	for i := from; i < len(rows) && i < from+400; i++ {
		for _, c := range cols {
			if c < 0 || c >= len(rows[i]) {
				continue
			}
			s := strings.TrimSpace(rows[i][c])
			li, lc := strings.LastIndex(s, "."), strings.LastIndex(s, ",")
			switch {
			case li >= 0 && lc >= 0:
				if li > lc {
					return "."
				}
				return ","
			case li >= 0 && len(s)-li-1 != 3 && strings.Count(s, ".") == 1:
				return "."
			case lc >= 0 && len(s)-lc-1 != 3 && strings.Count(s, ",") == 1:
				return ","
			}
		}
	}
	return ""
}

// Parse applies a mapping to rows and returns the statement.
func Parse(rows [][]string, m Mapping) (Statement, error) {
	st := Statement{Format: FormatCSV, BankProfile: m.Profile}
	get := func(row []string, field string) (string, bool) {
		c, ok := m.Cols[field]
		if !ok || c < 0 || c >= len(row) {
			return "", false
		}
		return strings.TrimSpace(row[c]), true
	}
	if _, ok := m.Cols[FDate]; !ok {
		return st, fmt.Errorf("%w: falta la columna de fecha", ErrNeedsMapping)
	}
	_, hasAmt := m.Cols[FAmount]
	_, hasDeb := m.Cols[FDebit]
	_, hasCre := m.Cols[FCredit]
	if !hasAmt && !hasDeb && !hasCre {
		return st, fmt.Errorf("%w: falta la columna de importe (o de cargos y abonos)", ErrNeedsMapping)
	}
	first := m.HeaderRow + 1
	if first < 0 {
		first = 0
	}
	order, dec := m.DateOrder, m.Decimal
	if order == "" {
		order = detectDateOrder(rows, m.Cols[FDate], first)
		if order == "" {
			order = "dmy"
		}
	}
	if dec == "" {
		var cs []int
		for _, f := range []string{FAmount, FDebit, FCredit, FBalance} {
			if c, ok := m.Cols[f]; ok {
				cs = append(cs, c)
			}
		}
		dec = detectDecimal(rows, cs, first)
		if dec == "" {
			dec = m.DecimalHint
		}
	}
	type rec struct {
		e   Entry
		bal int64
		hb  bool
	}
	var recs []rec
	skipped := 0
	for i := first; i < len(rows); i++ {
		row := rows[i]
		if allBlank(row) {
			continue
		}
		ds, _ := get(row, FDate)
		date, ok := ParseDate(ds, order)
		if !ok {
			skipped++ // totals, notes and page headers inside the file
			continue
		}
		var amt int64
		okAmt := false
		if hasAmt {
			s, _ := get(row, FAmount)
			if v, ok := fincents.ParseLoose(s, dec); ok {
				amt, okAmt = v, true
			}
		}
		if hasDeb || hasCre {
			ds2, _ := get(row, FDebit)
			cs2, _ := get(row, FCredit)
			d, dok := fincents.ParseLoose(ds2, dec)
			c, cok := fincents.ParseLoose(cs2, dec)
			if dok || cok {
				okAmt = true
				amt += c - fincents.Abs(d) // a debit column is money out whatever sign it is written with
			}
		}
		if !okAmt {
			skipped++
			continue
		}
		if m.InvertSign {
			amt = -amt
		}
		var e Entry
		e.Date, e.Amount, e.Source = date, amt, fmt.Sprintf("fila %d", i+1)
		if s, ok := get(row, FValueDate); ok {
			e.ValueDate, _ = ParseDate(s, order)
		}
		e.Description, _ = get(row, FDescription)
		e.Description = clip(collapse(e.Description), 500)
		e.Reference, _ = get(row, FReference)
		r := rec{e: e}
		if s, ok := get(row, FBalance); ok {
			if v, ok := fincents.ParseLoose(s, dec); ok {
				r.bal, r.hb = v, true
			}
		}
		recs = append(recs, r)
		if len(recs) >= MaxEntries {
			st.Warnings = append(st.Warnings, "Se cortó en el máximo de movimientos.")
			break
		}
	}
	if len(recs) == 0 {
		return st, ErrEmpty
	}
	if skipped > 0 {
		st.Warnings = append(st.Warnings, fmt.Sprintf("%d filas no eran movimientos (sin fecha o sin importe legible) y se dejaron fuera.", skipped))
	}
	// order and sign check by the running balance, when the file has one
	hasBal := true
	for _, r := range recs {
		if !r.hb {
			hasBal = false
		}
	}
	desc := false
	if hasBal && len(recs) > 1 {
		var asc, dsc, ascInv, dscInv int
		for i := 1; i < len(recs); i++ {
			a, b := recs[i-1], recs[i]
			if b.bal-a.bal == b.e.Amount {
				asc++
			}
			if b.bal-a.bal == -b.e.Amount {
				ascInv++
			}
			if a.bal-b.bal == a.e.Amount {
				dsc++
			}
			if a.bal-b.bal == -a.e.Amount {
				dscInv++
			}
		}
		pairs := len(recs) - 1
		type cand struct {
			n    int
			desc bool
			inv  bool
		}
		cands := []cand{{asc, false, false}, {dsc, true, false}, {ascInv, false, true}, {dscInv, true, true}}
		sort.SliceStable(cands, func(i, j int) bool { return cands[i].n > cands[j].n })
		top := cands[0]
		switch {
		case top.n*10 >= pairs*9:
			desc = top.desc
			if top.inv {
				for i := range recs {
					recs[i].e.Amount = -recs[i].e.Amount
				}
				st.Warnings = append(st.Warnings, "Los saldos del archivo indican que cargos y abonos venían con el signo invertido; se invirtieron para que el saldo cuadre. Confírmalo en el mapa de columnas.")
			}
		default:
			st.Warnings = append(st.Warnings, fmt.Sprintf("Los saldos del archivo no cuadran con los movimientos (%d de %d pares); revisa las columnas y el signo.", top.n, pairs))
			desc = top.desc && top.n > 0
		}
	}
	if desc {
		for i, j := 0, len(recs)-1; i < j; i, j = i+1, j-1 {
			recs[i], recs[j] = recs[j], recs[i]
		}
	}
	for _, r := range recs {
		e := r.e
		if r.hb {
			b := r.bal
			e.Balance = &b
		}
		st.Entries = append(st.Entries, e)
	}
	if hasBal {
		f, l := recs[0], recs[len(recs)-1]
		st.Opening, st.Closing = i64(f.bal-f.e.Amount), i64(l.bal)
		st.OpeningDate, st.ClosingDate = st.Entries[0].Date, st.Entries[len(st.Entries)-1].Date
	}
	st.Verify()
	return st, nil
}

func allBlank(row []string) bool {
	for _, c := range row {
		if strings.TrimSpace(c) != "" {
			return false
		}
	}
	return true
}
