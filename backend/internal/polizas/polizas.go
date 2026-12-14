// Package polizas writes journal entries (pólizas, asientos) in the import layouts of the systems finance teams use
// (CONTPAQi, Aspel COI, SAP generic BAPI-like CSV, NetSuite journal CSV), so nobody types them twice.
//
// IT NEVER POSTS ANYTHING. It builds a file; a person imports it (or, later, a WRITE connector with approval does it).
// Every entry is validated first: it must balance to the cent, each line is either a debit or a credit, dates are real,
// accounts are present. An entry that does not pass is refused with the reason, never "fixed".
//
// What is verified: the report (finanzas-y-compras.md, change 11) verified that CONTPAQi has an Excel «hoja electrónica»
// for pólizas (type 1 ingreso, 2 egreso, 3 diario) and that users complain about row limits near 2,000 per file (the
// limit itself is NOT verified). The exact column order of CONTPAQi's sheet, of Aspel COI's import, of the SAP interface
// your consultant uses and of NetSuite's CSV import map were NOT verified: all four layouts are therefore documented below
// as «sin verificar» (Output.Verified is false and every file says so) and need a test import in the customer's system.
package polizas

import (
	"bytes"
	"encoding/csv"
	"errors"
	"fmt"
	"sort"
	"strconv"
	"strings"
	"unicode/utf8"

	"aiworkforce/backend/internal/fincents"
	"aiworkforce/backend/internal/officedoc"
)

// Formats.
const (
	FormatContpaqi = "contpaqi"
	FormatAspelCOI = "aspel_coi"
	FormatSAP      = "sap_bapi"
	FormatNetSuite = "netsuite"
)

// Limits.
const (
	MaxEntries          = 50_000
	MaxLinesPerEntry    = 2_000
	ContpaqiRowsPerFile = 2_000 // «avisar y partir el archivo»: a customer-reported limit, not verified
)

// Kinds of póliza.
const (
	KindIngreso = "ingreso"
	KindEgreso  = "egreso"
	KindDiario  = "diario"
)

// Line is one movement. Exactly one of Debit and Credit is positive.
type Line struct {
	Account    string
	Concept    string
	Reference  string
	UUID       string // folio fiscal of the CFDI the line comes from
	CostCenter string
	Debit      int64
	Credit     int64
}

// Entry is one póliza.
type Entry struct {
	Date     string // yyyy-mm-dd
	Kind     string
	Number   string // empty: numbered by the generator
	Concept  string
	Currency string
	Lines    []Line
	Source   string // where the entry comes from (a file and row), kept in the file's comments when the format allows
}

// Options of a generation.
type Options struct {
	Company     string // company code / subsidiary (SAP COMP_CODE, NetSuite Subsidiary)
	DocType     string // SAP DOC_TYPE (default SA)
	StartNumber int    // first number for entries without one (default 1)
	DateFormat  string // NetSuite: "dd/mm/yyyy" (default), "mm/dd/yyyy" or "yyyy-mm-dd"
	Currency    string // default MXN
}

// Issue is a reason an entry cannot be written.
type Issue struct {
	Entry   int // 1-based
	Message string
}

// File is one generated file.
type File struct {
	Name    string
	Data    []byte
	Entries int
	Rows    int
}

// Output of Generate.
type Output struct {
	Format   string
	Files    []File
	Verified bool
	Layout   string   // the documented columns
	Warnings []string // always includes the "sin verificar" notice
	Issues   []Issue
}

// Errors.
var (
	ErrFormat  = errors.New("polizas: unknown format")
	ErrNoEntry = errors.New("polizas: there is nothing to write")
	ErrTooMany = errors.New("polizas: too many entries in one file set")
	ErrInvalid = errors.New("polizas: some entries are not valid; nothing was written")
)

// Layouts documents the columns of each format (shown to the person and written in the warnings).
var Layouts = map[string]string{
	FormatContpaqi: "xlsx · Tipo de póliza (1 ingreso, 2 egreso, 3 diario) · Número · Fecha (dd/mm/aaaa) · Concepto de la póliza · Cuenta · Referencia · Concepto del movimiento · Cargo · Abono · UUID",
	FormatAspelCOI: "csv · TipoPoliza (Ig, Eg, Dr) · NumPoliza · Fecha (dd/mm/aaaa) · Concepto · Cuenta · ConceptoMov · TipoMov (D cargo, H abono) · Importe · Referencia · UUID · Departamento",
	FormatSAP:      "csv · COMP_CODE · DOC_DATE (aaaammdd) · PSTNG_DATE · DOC_TYPE · REF_DOC_NO · HEADER_TXT · CURRENCY · ITEMNO_ACC · GL_ACCOUNT · ITEM_TEXT · AMT_DOCCUR (cargo +, abono -) · COSTCENTER · REF_KEY_1 (UUID)",
	FormatNetSuite: "csv · External ID · Date · Subsidiary · Currency · Memo · Account · Debit · Credit · Line Memo · Department · Class · Location",
}

var kindCode = map[string]map[string]string{
	FormatContpaqi: {KindIngreso: "1", KindEgreso: "2", KindDiario: "3"},
	FormatAspelCOI: {KindIngreso: "Ig", KindEgreso: "Eg", KindDiario: "Dr"},
}

// Validate checks every entry and returns the reasons of the ones that do not pass.
func Validate(entries []Entry) []Issue {
	var out []Issue
	add := func(i int, f string, a ...any) { out = append(out, Issue{Entry: i + 1, Message: fmt.Sprintf(f, a...)}) }
	for i, e := range entries {
		if _, ok := isoOK(e.Date); !ok {
			add(i, "La fecha %q no es una fecha válida (aaaa-mm-dd).", e.Date)
		}
		switch e.Kind {
		case KindIngreso, KindEgreso, KindDiario:
		default:
			add(i, "El tipo de póliza %q no es ingreso, egreso ni diario.", e.Kind)
		}
		if len(e.Lines) < 2 {
			add(i, "La póliza necesita al menos dos movimientos.")
			continue
		}
		if len(e.Lines) > MaxLinesPerEntry {
			add(i, "La póliza tiene más de %d movimientos.", MaxLinesPerEntry)
			continue
		}
		var d, c int64
		for k, l := range e.Lines {
			switch {
			case strings.TrimSpace(l.Account) == "":
				add(i, "El movimiento %d no tiene cuenta.", k+1)
			case l.Debit < 0 || l.Credit < 0:
				add(i, "El movimiento %d tiene un importe negativo: usa cargo o abono, no signo.", k+1)
			case l.Debit > 0 && l.Credit > 0:
				add(i, "El movimiento %d tiene cargo y abono a la vez.", k+1)
			case l.Debit == 0 && l.Credit == 0:
				add(i, "El movimiento %d no tiene importe.", k+1)
			case l.Debit > fincents.MaxAbs || l.Credit > fincents.MaxAbs:
				add(i, "El movimiento %d tiene un importe fuera de rango.", k+1)
			}
			d += l.Debit
			c += l.Credit
		}
		if d != c {
			add(i, "La póliza no cuadra: cargos %s, abonos %s (diferencia %s).", fincents.Format(d), fincents.Format(c), fincents.Format(d-c))
		}
	}
	return out
}

func isoOK(s string) ([3]int, bool) {
	var z [3]int
	if len(s) != 10 || s[4] != '-' || s[7] != '-' {
		return z, false
	}
	y, e1 := strconv.Atoi(s[:4])
	m, e2 := strconv.Atoi(s[5:7])
	d, e3 := strconv.Atoi(s[8:])
	if e1 != nil || e2 != nil || e3 != nil || m < 1 || m > 12 || d < 1 || y < 1990 || y > 2100 {
		return z, false
	}
	dim := [...]int{31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31}[m-1]
	if m == 2 && y%4 == 0 && (y%100 != 0 || y%400 == 0) {
		dim = 29
	}
	if d > dim {
		return z, false
	}
	return [3]int{y, m, d}, true
}

func fmtDate(iso, layout string) string {
	p, _ := isoOK(iso)
	switch layout {
	case "mm/dd/yyyy":
		return fmt.Sprintf("%02d/%02d/%04d", p[1], p[2], p[0])
	case "yyyy-mm-dd":
		return iso
	case "yyyymmdd":
		return fmt.Sprintf("%04d%02d%02d", p[0], p[1], p[2])
	}
	return fmt.Sprintf("%02d/%02d/%04d", p[2], p[1], p[0])
}

// safe makes a text cell safe for a spreadsheet that may open the CSV: a leading = + - @ tab or CR gets an apostrophe.
func safe(s string) string {
	s = strings.Map(func(r rune) rune {
		if r == '\n' || r == '\r' || r == '\t' {
			return ' '
		}
		if r < 0x20 {
			return -1
		}
		return r
	}, s)
	s = strings.TrimSpace(s)
	if s != "" && strings.ContainsRune("=+-@", rune(s[0])) {
		s = "'" + s
	}
	if utf8.RuneCountInString(s) > 250 {
		s = string([]rune(s)[:250])
	}
	return s
}

func number(e Entry, auto int) string {
	if strings.TrimSpace(e.Number) != "" {
		return safe(e.Number)
	}
	return strconv.Itoa(auto)
}

// Generate validates and writes the entries in the chosen format. If any entry is invalid nothing is written and the
// issues are returned with ErrInvalid.
func Generate(format string, entries []Entry, opt Options) (Output, error) {
	out := Output{Format: format, Layout: Layouts[format], Verified: false}
	if _, ok := Layouts[format]; !ok {
		return out, ErrFormat
	}
	if len(entries) == 0 {
		return out, ErrNoEntry
	}
	if len(entries) > MaxEntries {
		return out, ErrTooMany
	}
	if is := Validate(entries); len(is) > 0 {
		out.Issues = is
		return out, ErrInvalid
	}
	if opt.StartNumber <= 0 {
		opt.StartNumber = 1
	}
	if opt.Currency == "" {
		opt.Currency = "MXN"
	}
	out.Warnings = append(out.Warnings, "Formato sin verificar: las columnas siguen la estructura habitual del sistema, pero no se comprobaron contra un archivo real del cliente. Haz una importación de prueba con 2 pólizas antes de la masiva. Revisa con tu asesor.",
		"El archivo no registra nada por sí solo: una persona lo importa en el sistema.")
	switch format {
	case FormatContpaqi:
		return genContpaqi(out, entries, opt)
	case FormatAspelCOI:
		return genAspel(out, entries, opt)
	case FormatSAP:
		return genSAP(out, entries, opt)
	default:
		return genNetSuite(out, entries, opt)
	}
}

func money(c int64) string { return fincents.Format(c) }

func moneyCell(c int64) any {
	if c == 0 {
		return ""
	}
	return fincents.Float(c)
}

func genContpaqi(out Output, entries []Entry, opt Options) (Output, error) {
	var parts [][]Entry
	var cur []Entry
	rows := 0
	for _, e := range entries {
		if rows+len(e.Lines) > ContpaqiRowsPerFile && len(cur) > 0 {
			parts = append(parts, cur)
			cur, rows = nil, 0
		}
		cur = append(cur, e)
		rows += len(e.Lines)
	}
	if len(cur) > 0 {
		parts = append(parts, cur)
	}
	if len(parts) > 1 {
		out.Warnings = append(out.Warnings, fmt.Sprintf("Se partió en %d archivos de hasta %d movimientos (sin partir una póliza), por el límite que reportan usuarios de CONTPAQi (no verificado).", len(parts), ContpaqiRowsPerFile))
	}
	auto := opt.StartNumber
	cols := []officedoc.Column{{Header: "Tipo de póliza", Type: "text"}, {Header: "Número", Type: "text"}, {Header: "Fecha", Type: "text"}, {Header: "Concepto de la póliza", Type: "text"},
		{Header: "Cuenta", Type: "text"}, {Header: "Referencia", Type: "text"}, {Header: "Concepto del movimiento", Type: "text"},
		{Header: "Cargo", Type: "number", Format: "#,##0.00"}, {Header: "Abono", Type: "number", Format: "#,##0.00"}, {Header: "UUID", Type: "text"}}
	for pi, part := range parts {
		var rows [][]any
		for _, e := range part {
			n := number(e, auto)
			if strings.TrimSpace(e.Number) == "" {
				auto++
			}
			for _, l := range e.Lines {
				rows = append(rows, []any{kindCode[FormatContpaqi][e.Kind], n, fmtDate(e.Date, "dd/mm/yyyy"), safe(e.Concept), safe(l.Account), safe(l.Reference), safe(firstNonEmpty(l.Concept, e.Concept)), moneyCell(l.Debit), moneyCell(l.Credit), safe(l.UUID)})
			}
		}
		freeze := true
		data, err := officedoc.Build("xlsx", officedoc.Doc{Title: "Pólizas", Sheets: []officedoc.Sheet{{Name: "Pólizas", Columns: cols, Rows: rows, FreezeHeader: &freeze}}})
		if err != nil {
			return out, err
		}
		name := "polizas-contpaqi.xlsx"
		if len(parts) > 1 {
			name = fmt.Sprintf("polizas-contpaqi-%d-de-%d.xlsx", pi+1, len(parts))
		}
		out.Files = append(out.Files, File{Name: name, Data: data, Entries: len(part), Rows: len(rows)})
	}
	return out, nil
}

func firstNonEmpty(s ...string) string {
	for _, v := range s {
		if strings.TrimSpace(v) != "" {
			return v
		}
	}
	return ""
}

func writeCSV(header []string, rows [][]string) []byte {
	var b bytes.Buffer
	b.WriteString("\xef\xbb\xbf") // BOM: Excel and most importers read UTF-8 with accents
	w := csv.NewWriter(&b)
	w.Write(header)
	w.WriteAll(rows)
	w.Flush()
	return b.Bytes()
}

func genAspel(out Output, entries []Entry, opt Options) (Output, error) {
	header := []string{"TipoPoliza", "NumPoliza", "Fecha", "Concepto", "Cuenta", "ConceptoMov", "TipoMov", "Importe", "Referencia", "UUID", "Departamento"}
	var rows [][]string
	auto := opt.StartNumber
	for _, e := range entries {
		n := number(e, auto)
		if strings.TrimSpace(e.Number) == "" {
			auto++
		}
		for _, l := range e.Lines {
			tm, amt := "D", l.Debit
			if l.Credit > 0 {
				tm, amt = "H", l.Credit
			}
			rows = append(rows, []string{kindCode[FormatAspelCOI][e.Kind], n, fmtDate(e.Date, "dd/mm/yyyy"), safe(e.Concept), safe(l.Account), safe(firstNonEmpty(l.Concept, e.Concept)), tm, money(amt), safe(l.Reference), safe(l.UUID), safe(l.CostCenter)})
		}
	}
	out.Files = []File{{Name: "polizas-aspel-coi.csv", Data: writeCSV(header, rows), Entries: len(entries), Rows: len(rows)}}
	return out, nil
}

func genSAP(out Output, entries []Entry, opt Options) (Output, error) {
	if opt.Company == "" {
		out.Warnings = append(out.Warnings, "Falta la sociedad (COMP_CODE): el archivo sale con la columna vacía; complétala antes de importar.")
	}
	dt := opt.DocType
	if dt == "" {
		dt = "SA"
	}
	header := []string{"COMP_CODE", "DOC_DATE", "PSTNG_DATE", "DOC_TYPE", "REF_DOC_NO", "HEADER_TXT", "CURRENCY", "ITEMNO_ACC", "GL_ACCOUNT", "ITEM_TEXT", "AMT_DOCCUR", "COSTCENTER", "REF_KEY_1"}
	var rows [][]string
	auto := opt.StartNumber
	for _, e := range entries {
		n := number(e, auto)
		if strings.TrimSpace(e.Number) == "" {
			auto++
		}
		cur := firstNonEmpty(e.Currency, opt.Currency)
		for k, l := range e.Lines {
			amt := l.Debit - l.Credit // BAPI: debit positive, credit negative
			rows = append(rows, []string{safe(opt.Company), fmtDate(e.Date, "yyyymmdd"), fmtDate(e.Date, "yyyymmdd"), safe(dt), n, safe(e.Concept), safe(cur),
				fmt.Sprintf("%010d", k+1), safe(l.Account), safe(firstNonEmpty(l.Concept, e.Concept)), money(amt), safe(l.CostCenter), safe(firstNonEmpty(l.UUID, l.Reference))})
		}
	}
	out.Files = []File{{Name: "polizas-sap-bapi.csv", Data: writeCSV(header, rows), Entries: len(entries), Rows: len(rows)}}
	return out, nil
}

func genNetSuite(out Output, entries []Entry, opt Options) (Output, error) {
	if opt.Company == "" {
		out.Warnings = append(out.Warnings, "Falta la subsidiaria: el archivo sale con la columna vacía; complétala antes de importar.")
	}
	df := opt.DateFormat
	if df == "" {
		df = "dd/mm/yyyy"
	}
	out.Warnings = append(out.Warnings, "NetSuite lee las fechas con el formato de la cuenta de quien importa: confirma que sea "+df+".")
	header := []string{"External ID", "Date", "Subsidiary", "Currency", "Memo", "Account", "Debit", "Credit", "Line Memo", "Department", "Class", "Location"}
	var rows [][]string
	auto := opt.StartNumber
	for _, e := range entries {
		n := number(e, auto)
		if strings.TrimSpace(e.Number) == "" {
			auto++
		}
		cur := firstNonEmpty(e.Currency, opt.Currency)
		for _, l := range e.Lines {
			d, c := "", ""
			if l.Debit > 0 {
				d = money(l.Debit)
			} else {
				c = money(l.Credit)
			}
			rows = append(rows, []string{"JE-" + n, fmtDate(e.Date, df), safe(opt.Company), safe(cur), safe(e.Concept), safe(l.Account), d, c, safe(firstNonEmpty(l.Concept, e.Concept)), safe(l.CostCenter), "", ""})
		}
	}
	out.Files = []File{{Name: "polizas-netsuite.csv", Data: writeCSV(header, rows), Entries: len(entries), Rows: len(rows)}}
	return out, nil
}

// SortedFormats lists the formats in a stable order.
func SortedFormats() []string {
	var f []string
	for k := range Layouts {
		f = append(f, k)
	}
	sort.Strings(f)
	return f
}
