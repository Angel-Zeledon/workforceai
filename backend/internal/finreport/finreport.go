// Package finreport is the bridge between files and the finance engines: it takes the bytes of the files a person (or an
// agent on their behalf) chose, runs the deterministic engines (internal/cfdi, bankstmt, recon, polizas, contelec) and
// returns files plus a short summary whose numbers come from those engines. It does not touch the drive, the network
// or the database, so the same code serves the chat tool, the API and the tests.
package finreport

import (
	"errors"
	"fmt"
	"math"
	"sort"
	"strings"

	"aiworkforce/backend/internal/bankstmt"
	"aiworkforce/backend/internal/cfdi"
	"aiworkforce/backend/internal/contelec"
	"aiworkforce/backend/internal/fincents"
	"aiworkforce/backend/internal/officedoc"
	"aiworkforce/backend/internal/polizas"
	"aiworkforce/backend/internal/recon"
)

// Kinds of report.
const (
	KindCFDIRegister = "cfdi_register"
	KindReconcile    = "reconcile"
	KindPolizas      = "polizas"
	KindContElec     = "contabilidad_electronica"
)

// Kinds lists them.
var Kinds = []string{KindCFDIRegister, KindReconcile, KindPolizas, KindContElec}

// Limits.
const (
	MaxSources     = 200
	MaxSourceBytes = 256 << 20
)

// Source is one input file. Role tells what it is for the kinds that need to tell two files apart
// ("bank" | "ledger" for reconcile, "catalogo" | "balanza" for contabilidad_electronica).
type Source struct {
	Name string
	Role string
	Data []byte
}

// Request of a report.
type Request struct {
	Kind    string
	Sources []Source
	Args    map[string]any
	// Mappings remembered per bank account (role -> mapping), supplied by the caller from its store.
	Mappings map[string]bankstmt.Mapping
}

// OutFile is a file produced.
type OutFile struct {
	Name string
	Data []byte
}

// Output of a report.
type Output struct {
	Files    []OutFile
	Summary  string         // one paragraph for the person: the numbers come from the engines
	Data     map[string]any // the same numbers, structured
	Warnings []string
	// MappingUsed is the column mapping that read each statement (role -> mapping): the caller stores it when the
	// person confirms it, so the next file of that account is read without asking.
	MappingUsed map[string]bankstmt.Mapping
	// Suggested pairs of a reconciliation that wait for a person (the workbook lists them).
	Pending int
	// Recon is the run of a reconciliation (the review screen keeps it and a person confirms its suggestions).
	Recon *recon.Result
}

// NeedsMappingError is returned when a bank file's columns were not recognized: the caller shows the mapping screen.
type NeedsMappingError struct {
	Role  string
	Guess bankstmt.Guess
}

func (e *NeedsMappingError) Error() string {
	return "no se reconocieron las columnas del archivo «" + e.Role + "»: elige cuál es la fecha, el importe (o cargos y abonos) y la descripción"
}

// ErrInvalid is a request that cannot be served, with the reason in Spanish.
var ErrInvalid = errors.New("finreport: invalid request")

func invalid(f string, a ...any) error { return fmt.Errorf("%w: %s", ErrInvalid, fmt.Sprintf(f, a...)) }

// Build runs a report.
func Build(req Request) (Output, error) {
	if len(req.Sources) == 0 {
		return Output{}, invalid("no hay archivos de origen")
	}
	if len(req.Sources) > MaxSources {
		return Output{}, invalid("demasiados archivos (%d); el máximo es %d", len(req.Sources), MaxSources)
	}
	total := 0
	for _, s := range req.Sources {
		total += len(s.Data)
	}
	if total > MaxSourceBytes {
		return Output{}, invalid("los archivos pesan demasiado juntos")
	}
	switch req.Kind {
	case KindCFDIRegister:
		return buildRegister(req)
	case KindReconcile:
		return buildReconcile(req)
	case KindPolizas:
		return buildPolizas(req)
	case KindContElec:
		return buildContElec(req)
	}
	return Output{}, invalid("tipo de reporte desconocido: %q (usa %s)", req.Kind, strings.Join(Kinds, ", "))
}

func argStr(a map[string]any, k string) string {
	s, _ := a[k].(string)
	return strings.TrimSpace(s)
}

func argInt(a map[string]any, k string) int {
	switch v := a[k].(type) {
	case float64:
		return int(v)
	case int:
		return v
	}
	return 0
}

// argCents reads an amount of money written in units ("0.50", 0.5, "1,000.25") into cents.
func argCents(a map[string]any, k string) (int64, bool) {
	switch v := a[k].(type) {
	case float64:
		if math.IsNaN(v) || math.IsInf(v, 0) || math.Abs(v) > 1e11 {
			return 0, false
		}
		return int64(math.Round(v * 100)), true
	case int:
		return int64(v) * 100, true
	case string:
		return fincents.ParseLoose(v, "")
	}
	return 0, false
}

func build(doc officedoc.Doc) ([]byte, error) { return officedoc.Build("xlsx", doc) }

// Render builds a workbook from a document (the review screen exports a stored reconciliation again).
func Render(doc officedoc.Doc) ([]byte, error) { return build(doc) }

func registerFromRequest(req Request) (*cfdi.Register, error) {
	co := cfdi.Company{RFC: argStr(req.Args, "company_rfc"), Nombre: argStr(req.Args, "company_name"), Regimen: argStr(req.Args, "company_regimen"), CP: argStr(req.Args, "company_postal_code")}
	reg := cfdi.NewRegister(cfdi.Options{Company: co, Direction: argStr(req.Args, "direction")})
	for _, s := range req.Sources {
		reg.AddFile(s.Name, s.Data)
	}
	reg.Finalize()
	if len(reg.Rows) == 0 {
		why := "ningún archivo era una factura legible"
		if len(reg.Skipped) > 0 {
			why += ": " + reg.Skipped[0].Source + " — " + reg.Skipped[0].Reason
		}
		return reg, invalid("%s", why)
	}
	return reg, nil
}

func buildRegister(req Request) (Output, error) {
	reg, err := registerFromRequest(req)
	if err != nil {
		return Output{}, err
	}
	data, err := build(reg.Workbook())
	if err != nil {
		return Output{}, err
	}
	counts := reg.FlagCounts()
	dup := 0
	for _, r := range reg.Rows {
		if r.Duplicate {
			dup++
		}
	}
	var codes []string
	for c := range counts {
		codes = append(codes, c)
	}
	sort.Strings(codes)
	flagData := map[string]any{}
	for _, c := range codes {
		flagData[c] = counts[c]
	}
	var totals []map[string]any
	var parts []string
	for _, t := range reg.Totals() {
		totals = append(totals, map[string]any{"currency": t.Moneda, "invoices": t.Facturas, "net_subtotal": fincents.Float(t.Subtotal), "taxes": fincents.Float(t.Traslado), "withheld": fincents.Float(t.Retenido), "total": fincents.Float(t.Total)})
		parts = append(parts, fmt.Sprintf("%s: %d facturas, total %s", t.Moneda, t.Facturas, fincents.Format(t.Total)))
	}
	sum := fmt.Sprintf("%d facturas leídas (%d duplicadas, %d archivos sin leer). %s. Banderas: %s. Sin conexión con el SAT: ninguna se verificó contra cancelaciones.",
		len(reg.Rows), dup, len(reg.Skipped), strings.Join(parts, "; "), flagSummary(counts, codes))
	return Output{Files: []OutFile{{Name: "registro-de-facturas.xlsx", Data: data}}, Summary: sum,
		Data: map[string]any{"invoices": len(reg.Rows), "duplicates": dup, "skipped": len(reg.Skipped), "flags": flagData, "totals": totals}, Warnings: reg.Notes}, nil
}

func flagSummary(counts map[string]int, codes []string) string {
	if len(codes) == 0 {
		return "ninguna"
	}
	var b []string
	for _, c := range codes {
		if c == cfdi.FlagSinVerificar {
			continue
		}
		b = append(b, fmt.Sprintf("%s %d", c, counts[c]))
	}
	if len(b) == 0 {
		return "ninguna aparte de la cancelación sin verificar"
	}
	return strings.Join(b, ", ")
}

// movements reads a bank or ledger file into reconciliation items.
func movements(req Request, s Source, role, prefix string, ledgerDebitIsIn bool) ([]recon.Item, bankstmt.Mapping, []string, string, error) {
	var warns []string
	var sts []bankstmt.Statement
	var used bankstmt.Mapping
	if bankstmt.Detect(s.Data) != "" {
		var err error
		sts, err = bankstmt.ParseStructured(s.Data)
		if err != nil {
			return nil, used, nil, "", invalid("no se pudo leer «%s»: %v", s.Name, err)
		}
	} else {
		rows, err := readRows(s)
		if err != nil {
			return nil, used, nil, "", invalid("no se pudo leer «%s»: %v", s.Name, err)
		}
		m, ok := req.Mappings[role]
		if ok && !headersMatch(rows, m) {
			warns = append(warns, fmt.Sprintf("El archivo «%s» ya no tiene las mismas columnas que la vez que se guardó el mapa; se buscó de nuevo.", s.Name))
			ok = false
		}
		if !ok {
			g, gerr := bankstmt.GuessMapping(rows)
			if gerr != nil {
				return nil, used, nil, "", &NeedsMappingError{Role: role, Guess: g}
			}
			m = g.Mapping
			if g.Profile != nil {
				warns = append(warns, g.Explanation)
			}
		}
		if role == "ledger" && ledgerDebitIsIn {
			if _, d := m.Cols[bankstmt.FDebit]; d {
				if _, c := m.Cols[bankstmt.FCredit]; c {
					m.InvertSign = !m.InvertSign // the ledger of a bank account: cargo = money in
				}
			}
		}
		st, perr := bankstmt.Parse(rows, m)
		if perr != nil {
			if errors.Is(perr, bankstmt.ErrNeedsMapping) {
				g, _ := bankstmt.GuessMapping(rows)
				return nil, used, nil, "", &NeedsMappingError{Role: role, Guess: g}
			}
			return nil, used, nil, "", invalid("no se pudo leer «%s»: %v", s.Name, perr)
		}
		used = m
		sts = []bankstmt.Statement{st}
	}
	var items []recon.Item
	cur := ""
	for _, st := range sts {
		warns = append(warns, prefixAll(s.Name, st.Warnings)...)
		if st.Currency != "" {
			if cur != "" && st.Currency != cur {
				warns = append(warns, fmt.Sprintf("«%s» trae cuentas en monedas distintas (%s y %s): se concilian juntas; revisa que sea lo que quieres.", s.Name, cur, st.Currency))
			}
			cur = st.Currency
		}
		for _, e := range st.Entries {
			items = append(items, recon.Item{ID: fmt.Sprintf("%s%d", prefix, len(items)+1), Source: s.Name + " · " + e.Source, Date: e.Date, Amount: e.Amount, Ref: e.Reference, Text: e.Description, Party: e.Counterparty})
		}
	}
	if len(sts) > 1 {
		warns = append(warns, fmt.Sprintf("«%s» trae %d cuentas: se unieron en una sola lista.", s.Name, len(sts)))
	}
	return items, used, warns, cur, nil
}

func prefixAll(name string, ws []string) []string {
	var out []string
	for _, w := range ws {
		out = append(out, name+": "+w)
	}
	return out
}

func headersMatch(rows [][]string, m bankstmt.Mapping) bool {
	if len(m.Headers) == 0 || m.HeaderRow < 0 || m.HeaderRow >= len(rows) {
		return true
	}
	got := rows[m.HeaderRow]
	for _, c := range m.Cols {
		if c >= len(got) || c >= len(m.Headers) || bankstmt.NormHeader(got[c]) != bankstmt.NormHeader(m.Headers[c]) {
			return false
		}
	}
	return true
}

func buildReconcile(req Request) (Output, error) {
	var bank, ledger *Source
	for i := range req.Sources {
		s := &req.Sources[i]
		switch s.Role {
		case "bank":
			bank = s
		case "ledger":
			ledger = s
		}
	}
	if bank == nil || ledger == nil {
		return Output{}, invalid("faltan archivos: se necesitan uno con rol «bank» (extracto o estado de la contraparte) y otro con rol «ledger» (auxiliar de libros)")
	}
	debitIsIn := true
	if v, ok := req.Args["ledger_debit_is_in"].(bool); ok {
		debitIsIn = v
	}
	a, ma, wa, _, err := movements(req, *bank, "bank", "B", false)
	if err != nil {
		return Output{}, err
	}
	b, mb, wb, _, err := movements(req, *ledger, "ledger", "L", debitIsIn)
	if err != nil {
		return Output{}, err
	}
	opt := recon.Options{DateWindowDays: argInt(req.Args, "date_window_days"), SuggestWindowDays: argInt(req.Args, "suggest_window_days"), GroupMax: argInt(req.Args, "group_max")}
	if c, ok := argCents(req.Args, "tolerance"); ok {
		if c < 0 || c > 100_000 { // up to 1,000.00 in any currency
			return Output{}, invalid("la tolerancia debe estar entre 0 y 1,000.00")
		}
		opt.ToleranceCents = c
	}
	switch argStr(req.Args, "mode") {
	case "proveedor":
		opt.LabelA, opt.LabelB = "Estado del proveedor", "Nuestros libros"
	case "cliente":
		opt.LabelA, opt.LabelB = "Estado del cliente", "Nuestros libros"
	default:
		opt.LabelA, opt.LabelB = "Banco", "Libros"
	}
	if len(a) == 0 {
		return Output{}, invalid("el extracto no trae movimientos")
	}
	if inv, ok := req.Args["invert_ledger"].(bool); ok && inv {
		b = recon.FlipSigns(b)
	}
	res, err := recon.Run(a, b, opt)
	if err != nil {
		return Output{}, invalid("%v", err)
	}
	data, err := build(res.Workbook(recon.Layout{}))
	if err != nil {
		return Output{}, err
	}
	t := res.Totals()
	warns := append(append(wa, wb...), res.Warnings...)
	sum := fmt.Sprintf("%s: %d movimientos; %s: %d. Conciliados %d (%d exactos o por reglas), sugeridos %d por confirmar, sin conciliar %d de %s y %d de %s. Diferencia pendiente de explicar %s. Las parejas sugeridas no cuentan hasta que una persona las confirme.",
		opt.LabelA, t.CountA, opt.LabelB, t.CountB, len(res.Matched), len(res.Matched), len(res.Suggested), t.UnmatchedCountA, opt.LabelA, t.UnmatchedCountB, opt.LabelB, fincents.Format(t.PendingDifference))
	used := map[string]bankstmt.Mapping{}
	if ma.Cols != nil {
		used["bank"] = ma
	}
	if mb.Cols != nil {
		used["ledger"] = mb
	}
	return Output{Files: []OutFile{{Name: "conciliacion.xlsx", Data: data}}, Summary: sum, Warnings: warns, MappingUsed: used, Pending: len(res.Suggested), Recon: &res,
		Data: map[string]any{"matched": len(res.Matched), "suggested": len(res.Suggested), "unmatched_a": t.UnmatchedCountA, "unmatched_b": t.UnmatchedCountB,
			"sum_a": fincents.Float(t.SumA), "sum_b": fincents.Float(t.SumB), "pending_difference": fincents.Float(t.PendingDifference), "parts_add_up": t.Check}}, nil
}

func buildPolizas(req Request) (Output, error) {
	reg, err := registerFromRequest(req)
	if err != nil {
		return Output{}, err
	}
	var acc polizas.Accounts
	if m, ok := req.Args["accounts"].(map[string]any); ok {
		acc = polizas.Accounts{Expense: argStr(m, "expense"), VATCredit: argStr(m, "vat_credit"), Payable: argStr(m, "payable"), Revenue: argStr(m, "revenue"),
			VATDebit: argStr(m, "vat_debit"), Receivable: argStr(m, "receivable"), WithholdingISR: argStr(m, "withholding_isr"), WithholdingVAT: argStr(m, "withholding_vat")}
	}
	entries, skipped, err := polizas.FromRegister(reg, acc)
	if err != nil {
		return Output{}, invalid("%v", err)
	}
	if len(entries) == 0 {
		return Output{}, invalid("ninguna factura generó póliza (%d omitidas)", len(skipped))
	}
	format := argStr(req.Args, "format")
	out, err := polizas.Generate(format, entries, polizas.Options{Company: argStr(req.Args, "company_code"), DocType: argStr(req.Args, "doc_type"), StartNumber: argInt(req.Args, "start_number"), DateFormat: argStr(req.Args, "date_format")})
	if err != nil {
		if errors.Is(err, polizas.ErrInvalid) {
			var m []string
			for _, i := range out.Issues {
				m = append(m, fmt.Sprintf("póliza %d: %s", i.Entry, i.Message))
				if len(m) >= 5 {
					break
				}
			}
			return Output{}, invalid("hay pólizas que no pasan la validación y no se escribió nada: %s", strings.Join(m, " | "))
		}
		return Output{}, invalid("%v", err)
	}
	var files []OutFile
	rows := 0
	for _, f := range out.Files {
		files = append(files, OutFile{Name: f.Name, Data: f.Data})
		rows += f.Rows
	}
	var d, c int64
	for _, e := range entries {
		for _, l := range e.Lines {
			d += l.Debit
			c += l.Credit
		}
	}
	warns := append(append([]string{}, out.Warnings...), skipped...)
	sum := fmt.Sprintf("%d pólizas con %d movimientos en %d archivo(s) (%s); cargos %s = abonos %s. %d facturas omitidas. Formato sin verificar: haz una importación de prueba. Esto no registra nada: una persona importa el archivo.",
		len(entries), rows, len(files), format, fincents.Format(d), fincents.Format(c), len(skipped))
	return Output{Files: files, Summary: sum, Warnings: warns, Data: map[string]any{"entries": len(entries), "rows": rows, "debits": fincents.Float(d), "credits": fincents.Float(c), "skipped": len(skipped), "verified": false, "layout": out.Layout}}, nil
}

func buildContElec(req Request) (Output, error) {
	var catSrc, balSrc *Source
	for i := range req.Sources {
		switch req.Sources[i].Role {
		case "catalogo":
			catSrc = &req.Sources[i]
		case "balanza":
			balSrc = &req.Sources[i]
		}
	}
	if catSrc == nil && balSrc == nil {
		return Output{}, invalid("falta al menos un archivo con rol «catalogo» o «balanza»")
	}
	var codes map[string]bool
	if l, ok := req.Args["valid_codes"].([]any); ok {
		codes = map[string]bool{}
		for _, x := range l {
			if s, ok := x.(string); ok {
				codes[strings.TrimSpace(s)] = true
			}
		}
	}
	opt := contelec.Options{ValidCodes: codes}
	var reports []contelec.Report
	var cat *contelec.Catalog
	if catSrc != nil {
		var r contelec.Report
		cat, r = contelec.ParseCatalog(catSrc.Data, opt)
		reports = append(reports, r)
	}
	if balSrc != nil {
		reports = append(reports, contelec.CheckBalanza(balSrc.Data, cat, opt))
	}
	var rows [][]any
	errs, warns := 0, 0
	for _, r := range reports {
		kind := "Catálogo de cuentas"
		if r.Kind == "balanza" {
			kind = "Balanza de comprobación"
		}
		for _, f := range r.Findings {
			lvl := "Error"
			if f.Level == contelec.Warning {
				lvl = "Aviso"
				warns++
			} else {
				errs++
			}
			rows = append(rows, []any{kind, lvl, f.Account, f.Message})
		}
		if len(r.Findings) == 0 {
			rows = append(rows, []any{kind, "Sin hallazgos", "", fmt.Sprintf("%d cuentas revisadas", r.Accounts)})
		}
	}
	rows = append(rows, []any{"Nota", "", "", reports[0].Notice})
	freeze := true
	data, err := build(officedoc.Doc{Title: "Pre-validación de contabilidad electrónica", Sheets: []officedoc.Sheet{{Name: "Hallazgos",
		Columns: []officedoc.Column{{Header: "Archivo", Type: "text"}, {Header: "Nivel", Type: "text"}, {Header: "Cuenta", Type: "text"}, {Header: "Qué pasa", Type: "text"}}, Rows: rows, FreezeHeader: &freeze}}})
	if err != nil {
		return Output{}, err
	}
	sum := fmt.Sprintf("Pre-validación: %d errores y %d avisos. No se envió nada al SAT. La estructura no se verificó contra el XSD oficial: revisa con tu asesor antes de enviar.", errs, warns)
	d := map[string]any{"errors": errs, "warnings": warns, "ok": errs == 0, "verified": false}
	for _, r := range reports {
		if r.Kind == "balanza" {
			d["sum_debe"], d["sum_haber"] = fincents.Float(r.SumDebe), fincents.Float(r.SumHaber)
		}
	}
	return Output{Files: []OutFile{{Name: "prevalidacion-contabilidad-electronica.xlsx", Data: data}}, Summary: sum, Data: d}, nil
}
