package hrlegal

import (
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/csv"
	"encoding/hex"
	"fmt"
	"math"
	"slices"
	"strings"
	"time"
	"unicode"

	"github.com/xuri/excelize/v2"
	"golang.org/x/text/unicode/norm"

	"aiworkforce/backend/internal/cfdi"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/fincents"
	"aiworkforce/backend/internal/finrules"
)

// Pre-review of the payroll file (C-04). It reads the file of the period (Excel, CSV, or the CFDI de nómina XML of Mexico),
// compares it with the last period and with the rules the company loaded, and returns a sheet of exceptions. It NEVER
// computes payroll (no ISR, no social security), never writes into the file, and never keeps the file: only the exceptions
// and a minimal snapshot (salary and a hash of the bank account) for the next comparison. Everything is stored in
// hl_private and readable only by the payroll owners the company named; not by the department leader, not by TI, not by
// direction, not through the organization export.

// PayRow is one employee of the file.
type PayRow struct {
	ID        string
	Name      string
	Gross     float64
	Deduct    float64
	Net       float64
	Account   string
	HasGross  bool
	HasDeduct bool
	HasNet    bool
	// Position is the job title when the file carries it (column «Puesto», or the CFDI): it lets the review compare the
	// salary with the compensation band of the position.
	Position string
	// UUID and PayMonth come from a CFDI de nómina (folio fiscal and the month it pays); Flags are what the receipt shows.
	UUID     string
	PayMonth string
	Flags    []payFlag
}

type payFlag struct {
	Code, Severity, Message string
	NeedsOther              bool
}

// PayFile is an uploaded file.
type PayFile struct {
	Name string
	Data []byte
}

// MaxPayrollBytes bounds a file.
const MaxPayrollBytes = 20 << 20

func normHeader(s string) string {
	s = norm.NFD.String(strings.ToLower(strings.TrimSpace(s)))
	var b strings.Builder
	for _, r := range s {
		if unicode.IsLetter(r) && !unicode.Is(unicode.Mn, r) || unicode.IsDigit(r) {
			b.WriteRune(r)
		}
	}
	return b.String()
}

var headerAliases = map[string][]string{
	"id":       {"id", "idempleado", "numempleado", "numeroempleado", "noempleado", "empleado", "codigo", "codempleado", "employeeid", "employee", "dni", "nif", "nie", "curp", "rfc", "nss", "matricula"},
	"name":     {"nombre", "nombreempleado", "name", "employeename", "apellidosynombre", "trabajador"},
	"gross":    {"salariobruto", "bruto", "sueldobruto", "totalpercepciones", "percepciones", "gross", "grosspay", "devengado", "totaldevengado", "salario", "sueldo", "salary", "brutototal"},
	"deduct":   {"deducciones", "totaldeducciones", "retenciones", "deductions", "totaldeductions", "descuentos", "totalaDeducir"},
	"net":      {"neto", "salarioneto", "netopagar", "netpay", "net", "liquido", "liquidoapercibir", "totalapagar", "importeneto"},
	"position": {"puesto", "cargo", "position", "jobtitle", "puestodetrabajo", "categoria"},
	"account":  {"clabe", "cuenta", "cuentabancaria", "iban", "account", "bankaccount", "numcuenta", "ccc"},
}

func headerKey(h string) string {
	n := normHeader(h)
	for key, al := range headerAliases {
		for _, a := range al {
			if n == normHeader(a) {
				return key
			}
		}
	}
	return ""
}

func parseMoney(s string) (float64, bool) {
	s = strings.TrimSpace(strings.NewReplacer("$", "", "€", "", " ", "", " ", "").Replace(s))
	if s == "" {
		return 0, false
	}
	neg := strings.HasPrefix(s, "-") || strings.HasPrefix(s, "(")
	s = strings.Trim(s, "-()")
	v, ok := parseAmount(s)
	if !ok {
		if s == "0" || s == "0.00" || s == "0,00" {
			return 0, true
		}
		return 0, false
	}
	if neg {
		v = -v
	}
	return v, true
}

// ParsePayroll reads one file into rows.
func ParsePayroll(f PayFile) ([]PayRow, error) {
	if len(f.Data) == 0 {
		return nil, invalid("el archivo %q está vacío", f.Name)
	}
	if len(f.Data) > MaxPayrollBytes {
		return nil, invalid("el archivo %q es demasiado grande (máximo 20 MB)", f.Name)
	}
	lower := strings.ToLower(f.Name)
	switch {
	case strings.HasSuffix(lower, ".xml"):
		return parseCFDI(f.Data)
	case strings.HasSuffix(lower, ".xlsx") || strings.HasSuffix(lower, ".xlsm"):
		x, err := excelize.OpenReader(bytes.NewReader(f.Data))
		if err != nil {
			return nil, invalid("no pude abrir el archivo de Excel %q: revisa que no tenga contraseña", f.Name)
		}
		defer x.Close()
		sheets := x.GetSheetList()
		if len(sheets) == 0 {
			return nil, invalid("el archivo de Excel no tiene hojas")
		}
		grid, err := x.GetRows(sheets[0])
		if err != nil {
			return nil, invalid("no pude leer la primera hoja del archivo %q", f.Name)
		}
		return rowsFromGrid(grid)
	default:
		r := csv.NewReader(bytes.NewReader(bytes.TrimPrefix(f.Data, []byte("\xef\xbb\xbf"))))
		r.FieldsPerRecord = -1
		r.LazyQuotes = true
		if first, _, ok := bytes.Cut(f.Data, []byte("\n")); ok && bytes.Count(first, []byte(";")) > bytes.Count(first, []byte(",")) {
			r.Comma = ';'
		} else if bytes.Count(first, []byte("\t")) > bytes.Count(first, []byte(",")) {
			r.Comma = '\t'
		}
		grid, err := r.ReadAll()
		if err != nil {
			return nil, invalid("no pude leer el archivo %q como tabla", f.Name)
		}
		return rowsFromGrid(grid)
	}
}

func rowsFromGrid(grid [][]string) ([]PayRow, error) {
	hdr := -1
	var cols map[string]int
	for i, row := range grid { // the header is the first row that names an id and a salary or a net
		if i > 20 {
			break
		}
		m := map[string]int{}
		for j, h := range row {
			if k := headerKey(h); k != "" {
				if _, dup := m[k]; !dup {
					m[k] = j
				}
			}
		}
		if _, ok := m["id"]; ok && (m["gross"] > 0 || m["net"] > 0 || hasKey(m, "gross") || hasKey(m, "net")) {
			hdr, cols = i, m
			break
		}
	}
	if hdr < 0 {
		return nil, invalid("no encontré las columnas del empleado y del salario: la primera fila debe llevar títulos como «Empleado», «Salario bruto», «Deducciones», «Neto» y «CLABE» o «IBAN»")
	}
	get := func(row []string, k string) string {
		if j, ok := cols[k]; ok && j < len(row) {
			return strings.TrimSpace(row[j])
		}
		return ""
	}
	var out []PayRow
	for _, row := range grid[hdr+1:] {
		id := get(row, "id")
		if id == "" || strings.EqualFold(id, "total") || strings.EqualFold(id, "totales") {
			continue
		}
		r := PayRow{ID: strings.ToUpper(id), Name: get(row, "name"), Position: get(row, "position"), Account: strings.ToUpper(strings.ReplaceAll(get(row, "account"), " ", ""))}
		r.Gross, r.HasGross = parseMoney(get(row, "gross"))
		r.Deduct, r.HasDeduct = parseMoney(get(row, "deduct"))
		r.Net, r.HasNet = parseMoney(get(row, "net"))
		out = append(out, r)
	}
	if len(out) == 0 {
		return nil, invalid("el archivo no tiene filas de empleados debajo de los títulos")
	}
	return out, nil
}

func hasKey(m map[string]int, k string) bool { _, ok := m[k]; return ok }

// parseCFDI reads a CFDI de nómina (complemento nomina12): one employee per comprobante. It uses the reader of the
// invoice register (internal/cfdi: no DOCTYPE or entities, bounded size) and keeps what the review checks: the stamp, the
// version, the RFC of the receiver, the period of payment and whether the total explains itself.
func parseCFDI(data []byte) ([]PayRow, error) {
	inv, err := cfdi.Parse("nomina.xml", data)
	if err != nil || inv.Nomina == nil {
		return nil, invalid("el XML no es un CFDI de nómina (falta el complemento de nómina): revisa que sea el comprobante completo")
	}
	n := inv.Nomina
	row := PayRow{Name: inv.ReceptorNombre, Account: n.CuentaBancaria, UUID: inv.UUID, Position: n.Puesto, HasGross: true, HasDeduct: true, HasNet: true}
	row.ID = strings.ToUpper(firstNonEmpty(n.NumEmpleado, n.Curp, inv.ReceptorRFC))
	row.Gross = fincents.Float(n.TotalPercepciones + n.TotalOtrosPagos)
	row.Deduct = fincents.Float(n.TotalDeducciones)
	row.Net = row.Gross - row.Deduct
	// what a payroll receipt must have to count: the stamp, the current version, a receiver RFC with a valid shape, a
	// total that matches its parts and the period it pays. Each is a finding with a code the screen writes.
	if inv.UUID == "" {
		row.Flags = append(row.Flags, payFlag{"cfdi_no_stamp", "alert", "El CFDI de nómina no trae timbre fiscal (UUID): sin timbrado la nómina no es válida ni deducible. Pide el XML timbrado a quien lo emitió y revisa con tu asesor.", false})
	}
	if inv.Version != "" && inv.Version != "4.0" {
		row.Flags = append(row.Flags, payFlag{"cfdi_version", "warning", "El CFDI es de una versión que no es la 4.0: revisa con tu asesor si es válido para este periodo.", false})
	}
	if rfc := finrules.CheckTaxID(context.Background(), nil, "MX", inv.ReceptorRFC); !rfc.Valid {
		row.Flags = append(row.Flags, payFlag{"cfdi_rfc_invalid", "alert", "El RFC del empleado en el CFDI no tiene un formato válido (formato solamente: no se consulta al SAT).", false})
	}
	if inv.Total != 0 || n.TotalPercepciones != 0 {
		if fincents.Abs(inv.Total-(n.TotalPercepciones+n.TotalOtrosPagos-n.TotalDeducciones)) > 1 {
			row.Flags = append(row.Flags, payFlag{"cfdi_total_mismatch", "warning", "El total del comprobante no coincide con percepciones, otros pagos y deducciones del complemento.", false})
		}
	}
	row.PayMonth = firstNonEmpty(monthOf(n.FechaPago), monthOf(n.FechaFinal))
	if inv.UUID != "" {
		row.Flags = append(row.Flags, payFlag{"cfdi_cancel_unverified", "info", "Sin verificar si el CFDI está cancelado: no hay conexión con el SAT.", false})
	}
	return []PayRow{row}, nil
}

func monthOf(day string) string {
	if len(day) >= 7 && day[4] == '-' {
		return day[:7]
	}
	return ""
}

// ---- checks ----

// ValidCLABE checks the 18 digits and the control digit of a Mexican CLABE.
func ValidCLABE(s string) bool {
	if len(s) != 18 {
		return false
	}
	w := []int{3, 7, 1}
	sum := 0
	for i := 0; i < 17; i++ {
		c := s[i]
		if c < '0' || c > '9' {
			return false
		}
		sum += (int(c-'0') * w[i%3]) % 10
	}
	d := (10 - sum%10) % 10
	return s[17] >= '0' && s[17] <= '9' && int(s[17]-'0') == d
}

// ValidIBAN checks the length class and the mod 97 of an IBAN.
func ValidIBAN(s string) bool {
	s = strings.ToUpper(strings.ReplaceAll(s, " ", ""))
	if len(s) < 15 || len(s) > 34 {
		return false
	}
	r := s[4:] + s[:4]
	rem := 0
	for _, c := range r {
		var v int
		switch {
		case c >= '0' && c <= '9':
			v = int(c - '0')
			rem = (rem*10 + v) % 97
		case c >= 'A' && c <= 'Z':
			v = int(c-'A') + 10
			rem = (rem*100 + v) % 97
		default:
			return false
		}
	}
	return rem == 1
}

func accountOK(a string) bool {
	if a == "" {
		return false
	}
	if len(a) == 18 && strings.Trim(a, "0123456789") == "" {
		return ValidCLABE(a)
	}
	if len(a) >= 2 && unicode.IsLetter(rune(a[0])) {
		return ValidIBAN(a)
	}
	return len(a) >= 10 && len(a) <= 20 && strings.Trim(a, "0123456789") == "" // a local account number: only its shape
}

func hashAcct(org, a string) string {
	h := sha256.Sum256([]byte(org + "|" + a))
	return hex.EncodeToString(h[:8])
}

// Finding is one exception.
type Finding struct {
	Code     string `json:"code"`
	Severity string `json:"severity"` // alert | warning | info
	Employee string `json:"employee"`
	Message  string `json:"message"` // Spanish, for the audit and the agents
	// Key and Args let the screens write the finding in the person's language: Key names the wording, Args are the values in it.
	Key  string   `json:"key,omitempty"`
	Args []string `json:"args,omitempty"`
	// NeedsOther: only a person other than the one who ran the review can mark it as checked (segregation of duties).
	NeedsOther bool       `json:"needs_other,omitempty"`
	Resolved   bool       `json:"resolved"`
	ResolvedBy string     `json:"resolved_by,omitempty"`
	Note       string     `json:"note,omitempty"`
	ResolvedAt *time.Time `json:"resolved_at,omitempty"`
}

// Review is the result of one run.
type Review struct {
	ID        string    `json:"id"`
	Period    string    `json:"period"`
	Country   string    `json:"country"`
	Files     []string  `json:"files"`
	RunBy     string    `json:"run_by"`
	At        time.Time `json:"at"`
	Employees int       `json:"employees"`
	Compared  string    `json:"compared_with"` // the previous period, "" when there was none
	Findings  []Finding `json:"findings"`
	Notes     []string  `json:"notes"`
	// NoteCodes mirror Notes one to one ("no_previous", "no_min_wage"): the screens translate the code.
	NoteCodes []string `json:"note_codes,omitempty"`
}

type snapshot struct {
	Period string             `json:"period"`
	Rows   map[string]snapRow `json:"rows"`
}
type snapRow struct {
	Gross float64 `json:"g"`
	Acct  string  `json:"a"`
}

// SalaryChange is the record HR keeps of a change of salary: without it a change in the file is an exception.
type SalaryChange struct {
	ID       string `json:"id"`
	Employee string `json:"employee"`
	Period   string `json:"period"`
	Note     string `json:"note"`
	By       string `json:"by"`
}

func (s *Service) payrollOwner(ctx context.Context, org string, a Actor) error {
	st, err := s.Settings(ctx, org)
	if err != nil {
		return err
	}
	if !slices.Contains(st.PayrollOwners, a.ID) {
		// The same answer as when it does not exist: a leader or an administrator learns nothing about payroll reviews.
		return notFound()
	}
	return nil
}

// RecordSalaryChange keeps the record of a change of salary, so the review does not flag it.
func (s *Service) RecordSalaryChange(ctx context.Context, org string, a Actor, employee, period, note string) (SalaryChange, error) {
	if err := s.payrollOwner(ctx, org, a); err != nil {
		return SalaryChange{}, err
	}
	employee = strings.ToUpper(strings.TrimSpace(employee))
	if employee == "" || period == "" {
		return SalaryChange{}, invalid("indica el empleado y el periodo")
	}
	if DetectNom035Misuse(note) { // the NOM-035 results are never the basis of a salary decision
		return SalaryChange{}, coded(domain.ErrInvalid, "nom035_not_for_evaluation")
	}
	c := SalaryChange{ID: newID("sal"), Employee: employee, Period: period, Note: note, By: a.ID}
	if err := s.put(ctx, org, KindSalaryRec, c.ID, "", "", a.ID, c); err != nil {
		return c, err
	}
	s.audit(ctx, org, a.ID, "hrlegal.payroll.salary_record", "payroll", c.ID, map[string]any{"period": period})
	return c, nil
}

// RunPayroll reads the files, compares and stores the exceptions. Only the payroll owners may run it.
func (s *Service) RunPayroll(ctx context.Context, org string, a Actor, period, country string, files []PayFile) (Review, error) {
	if err := s.payrollOwner(ctx, org, a); err != nil {
		return Review{}, err
	}
	if strings.TrimSpace(period) == "" {
		return Review{}, invalid("indica el periodo del archivo, por ejemplo 2026-12 o 2026-12-Q1")
	}
	if len(files) == 0 {
		return Review{}, invalid("falta el archivo de nómina")
	}
	var rows []PayRow
	names := []string{}
	for _, f := range files {
		r, err := ParsePayroll(f)
		if err != nil {
			return Review{}, err
		}
		rows = append(rows, r...)
		names = append(names, f.Name)
	}
	st, _ := s.Settings(ctx, org)
	country = strings.ToUpper(strings.TrimSpace(country))
	rev := Review{ID: newID("pay"), Period: period, Country: country, Files: names, RunBy: a.ID, At: s.now(), Employees: len(rows), Findings: []Finding{}, Notes: []string{}}

	var prev snapshot
	snaps, _ := loadAll[snapshot](ctx, s, org, KindPayrollSnap)
	for _, sn := range snaps { // the latest one of another period
		if sn.Period != period {
			prev = sn
		}
	}
	if prev.Rows != nil {
		rev.Compared = prev.Period
	} else {
		rev.Notes = append(rev.Notes, "No hay un periodo anterior guardado: esta revisión no compara variaciones.")
		rev.NoteCodes = append(rev.NoteCodes, "no_previous")
	}
	recs, _ := loadAll[SalaryChange](ctx, s, org, KindSalaryRec)
	hasRec := map[string]bool{}
	for _, r := range recs {
		if r.Period == period {
			hasRec[r.Employee] = true
		}
	}
	add := func(code, sev, emp, msg string, other bool, args ...string) {
		rev.Findings = append(rev.Findings, Finding{Code: code, Key: code, Args: args, Severity: sev, Employee: emp, Message: msg, NeedsOther: other})
	}
	seen := map[string]int{}
	acctOwner := map[string]string{}
	uuidOwner := map[string]string{}
	bands := s.bandIndex(ctx, org)
	jump := st.SalaryJumpPct
	if jump <= 0 {
		jump = 15
	}
	var floor *MinWage
	for i := range st.MinWages {
		if strings.EqualFold(st.MinWages[i].Country, country) {
			floor = &st.MinWages[i]
		}
	}
	if floor == nil {
		rev.Notes = append(rev.Notes, "No hay un salario mínimo cargado para este país: no se revisó. Cárgalo en las opciones con su fecha y su fuente.")
		rev.NoteCodes = append(rev.NoteCodes, "no_min_wage")
	}
	cur := snapshot{Period: period, Rows: map[string]snapRow{}}
	for _, r := range rows {
		seen[r.ID]++
		if seen[r.ID] == 2 {
			add("duplicate_employee", "alert", r.ID, "El empleado aparece más de una vez en el archivo.", false)
		}
		for _, f := range r.Flags { // what the CFDI de nómina itself shows (stamp, RFC, total, version)
			add(f.Code, f.Severity, r.ID, f.Message, f.NeedsOther)
		}
		if r.UUID != "" {
			if prevID, dup := uuidOwner[r.UUID]; dup {
				add("cfdi_duplicate_uuid", "alert", r.ID, fmt.Sprintf("El mismo CFDI (folio fiscal) aparece también para el empleado %s: es un comprobante repetido.", prevID), false, prevID)
			}
			uuidOwner[r.UUID] = r.ID
		}
		if r.PayMonth != "" && len(period) >= 7 && period[:7] != r.PayMonth {
			add("cfdi_period_mismatch", "warning", r.ID, fmt.Sprintf("El CFDI paga el mes %s y la revisión es del periodo %s.", r.PayMonth, period), false, r.PayMonth, period)
		}
		if r.Account != "" {
			if other, dup := acctOwner[r.Account]; dup && other != r.ID {
				add("shared_account", "alert", r.ID, fmt.Sprintf("La misma cuenta bancaria la comparten dos empleados (%s y %s).", other, r.ID), true, other, r.ID)
			}
			acctOwner[r.Account] = r.ID
			if !accountOK(r.Account) {
				add("bad_account", "alert", r.ID, "La cuenta bancaria no tiene un formato válido (revisa los dígitos).", false)
			}
		} else {
			add("no_account", "warning", r.ID, "El empleado no tiene cuenta bancaria en el archivo.", false)
		}
		if r.HasGross && r.Gross > 0 && (!r.HasDeduct || r.Deduct == 0) {
			add("no_deductions", "warning", r.ID, "No trae deducciones: confirma que corresponde (impuestos, seguridad social).", false)
		}
		if r.HasGross && r.HasDeduct && r.HasNet && math.Abs(r.Gross-r.Deduct-r.Net) > 1 {
			add("net_mismatch", "warning", r.ID, "El neto del archivo no es el bruto menos las deducciones del propio archivo.", false)
		}
		if floor != nil && r.HasGross && r.Gross > 0 {
			var monthly float64
			if floor.Period == "daily" {
				monthly = floor.Amount * 30.4
			} else {
				monthly = floor.Amount
			}
			if r.Gross < monthly && !strings.Contains(period, "Q") && !strings.Contains(period, "W") { // monthly files only: a fortnight is not comparable
				add("below_minimum", "alert", r.ID, fmt.Sprintf("El bruto está por debajo del mínimo cargado por la empresa (%s, vigente %s).", floorLabel(*floor), floor.AsOf), false, fmt.Sprintf("%.2f", floor.Amount), floor.AsOf)
				if floor.Period == "daily" {
					rev.Findings[len(rev.Findings)-1].Key = "below_minimum_daily"
				}
			}
		}
		if len(bands) > 0 && r.HasGross && r.Gross > 0 && r.Position != "" && !strings.Contains(period, "Q") && !strings.Contains(period, "W") {
			// compensation band of the position (confidential to HR: the finding says «out of band», never the range)
			if b, ok := findBand(bands, r.Position, "", country, ""); ok {
				switch compare(b, r.Gross, "monthly").Status {
				case "below":
					add("below_band", "warning", r.ID, "El salario está por debajo de la banda de compensación de su puesto. Solo RR. HH. ve la banda.", false)
				case "above":
					add("above_band", "warning", r.ID, "El salario está por encima de la banda de compensación de su puesto. Solo RR. HH. ve la banda.", false)
				}
			} else {
				add("band_not_found", "info", r.ID, "No hay una banda de compensación cargada para este puesto.", false)
			}
		}
		if prev.Rows != nil {
			if old, ok := prev.Rows[r.ID]; ok {
				if r.HasGross && old.Gross > 0 && r.Gross != old.Gross {
					pct := (r.Gross - old.Gross) / old.Gross * 100
					switch {
					case !hasRec[r.ID]:
						add("salary_change_no_record", "alert", r.ID, fmt.Sprintf("El salario cambió %.1f%% frente a %s y no hay registro de ese cambio.", pct, prev.Period), false, fmt.Sprintf("%.1f", pct), prev.Period)
					case math.Abs(pct) >= jump:
						add("salary_jump", "warning", r.ID, fmt.Sprintf("El salario cambió %.1f%% frente a %s (tiene registro, pero es un cambio grande).", pct, prev.Period), false, fmt.Sprintf("%.1f", pct), prev.Period)
					}
				}
				if r.Account != "" && old.Acct != "" && hashAcct(org, r.Account) != old.Acct {
					add("bank_change", "alert", r.ID, "Cambió la cuenta bancaria frente al periodo anterior. Otra persona debe confirmarlo con el empleado por un canal distinto (regla de segregación).", true)
				}
			} else {
				add("new_employee", "info", r.ID, "Empleado nuevo respecto del periodo anterior.", false)
			}
		}
		cur.Rows[r.ID] = snapRow{Gross: r.Gross}
		if r.Account != "" {
			sr := cur.Rows[r.ID]
			sr.Acct = hashAcct(org, r.Account)
			cur.Rows[r.ID] = sr
		}
	}
	if prev.Rows != nil {
		for id := range prev.Rows {
			if _, ok := cur.Rows[id]; !ok {
				add("missing_employee", "warning", id, "Estaba en el periodo anterior y no está en este archivo.", false)
			}
		}
	}
	sortFindings(rev.Findings)
	if err := s.put(ctx, org, KindPayrollRun, rev.ID, "", "", a.ID, rev); err != nil {
		return Review{}, err
	}
	// the snapshot of this period replaces any earlier one of the same period
	if err := s.put(ctx, org, KindPayrollSnap, "snap_"+strings.ReplaceAll(period, "/", "_"), "", "", a.ID, cur); err != nil {
		return Review{}, err
	}
	alerts := 0
	for _, f := range rev.Findings {
		if f.Severity == "alert" {
			alerts++
		}
	}
	s.audit(ctx, org, a.ID, "hrlegal.payroll.review", "payroll", rev.ID, map[string]any{"employees": rev.Employees, "findings": len(rev.Findings), "alerts": alerts})
	return rev, nil
}

func floorLabel(m MinWage) string {
	p := "mensual"
	if m.Period == "daily" {
		p = "diario"
	}
	return fmt.Sprintf("%.2f %s", m.Amount, p)
}

func sortFindings(f []Finding) {
	rank := map[string]int{"alert": 0, "warning": 1, "info": 2}
	for i := 1; i < len(f); i++ {
		for j := i; j > 0 && rank[f[j].Severity] < rank[f[j-1].Severity]; j-- {
			f[j], f[j-1] = f[j-1], f[j]
		}
	}
}

// ListReviews returns the reviews, only to the payroll owners.
func (s *Service) ListReviews(ctx context.Context, org string, a Actor) ([]Review, error) {
	if err := s.payrollOwner(ctx, org, a); err != nil {
		return nil, err
	}
	all, err := loadAll[Review](ctx, s, org, KindPayrollRun)
	if err != nil {
		return nil, err
	}
	slices.Reverse(all)
	return all, nil
}

// GetReview returns one review, only to the payroll owners.
func (s *Service) GetReview(ctx context.Context, org string, a Actor, id string) (Review, error) {
	if err := s.payrollOwner(ctx, org, a); err != nil {
		return Review{}, err
	}
	r, ok, err := load[Review](ctx, s, org, KindPayrollRun, id)
	if err != nil {
		return r, err
	}
	if !ok {
		return r, notFound()
	}
	return r, nil
}

// ResolveFinding marks an exception as checked. A bank-account exception needs somebody other than who ran the review.
func (s *Service) ResolveFinding(ctx context.Context, org string, a Actor, reviewID string, idx int, note string) (Review, error) {
	r, err := s.GetReview(ctx, org, a, reviewID)
	if err != nil {
		return r, err
	}
	if idx < 0 || idx >= len(r.Findings) {
		return r, invalid("esa excepción no existe")
	}
	f := &r.Findings[idx]
	if len([]rune(strings.TrimSpace(note))) < 5 {
		return r, invalid("escribe cómo lo confirmaste (al menos 5 letras)")
	}
	if f.NeedsOther && a.ID == r.RunBy {
		return r, forbidden("Este cambio lo confirma otra persona de nómina, distinta de quien subió el archivo.")
	}
	now := s.now()
	f.Resolved, f.ResolvedBy, f.Note, f.ResolvedAt = true, a.ID, note, &now
	if err := s.put(ctx, org, KindPayrollRun, r.ID, "", "", r.RunBy, r); err != nil {
		return r, err
	}
	s.audit(ctx, org, a.ID, "hrlegal.payroll.resolve", "payroll", r.ID, map[string]any{"code": f.Code})
	return r, nil
}
