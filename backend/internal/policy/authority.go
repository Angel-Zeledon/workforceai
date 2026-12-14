package policy

import (
	"fmt"
	"math"
	"sort"
	"strings"
)

// The authority matrix the way companies keep it (audit «Aprobaciones y control», point 1): a sheet of rows
//
//	type of commitment × amount band × department × approver (a role or a person) × currency
//
// imported from Excel or CSV, validated (gaps, overlaps, unknown roles or departments) with a preview, and then
// used by the approvals: for a commitment of a type, an amount, a currency and a department it names who approves,
// explained in plain words («¿Quién aprobaría esto?»).
//
// Rules that make it hard to dodge:
//   - the departments form a tree: a row for «Finanzas» applies to every department below it; when several rows apply
//     the STRICTEST approver of each level wins;
//   - a row has a Level (1 = first approval, 2 = also this one...): several levels are a chain, not alternatives;
//   - what is compared is the SUM of the related commitments inside the window (the same supplier or the same
//     purchase, the same type), so cutting one purchase into small ones lands in the band of the whole;
//   - an amount in a currency without a row is converted with the company's rates, rounded UP to the cent; without a
//     rate it is not guessed: it goes to the top of the matrix;
//   - what the sheet does not cover (a gap, a department without rows) never means «nobody»: it goes up to the
//     direction, and says so.

// AuthorityRow is one line of the sheet.
type AuthorityRow struct {
	Commitment string   `json:"commitment"`            // canonical key (purchase, payment, contract, expense...) or "*"
	CommitText string   `json:"commit_text,omitempty"` // as the sheet wrote it
	Dept       string   `json:"dept,omitempty"`        // department id ("" = every department)
	DeptText   string   `json:"dept_text,omitempty"`   // as the sheet wrote it
	Currency   string   `json:"currency"`              // ISO code
	Min        float64  `json:"min"`                   // the band starts here (inclusive)
	Max        float64  `json:"max"`                   // and ends here (inclusive); ignored when Unlimited
	Unlimited  bool     `json:"unlimited,omitempty"`   // no upper limit
	Level      int      `json:"level"`                 // 1 = first approval; a higher level is an additional approval
	Approver   Approver `json:"approver"`
	Label      string   `json:"label,omitempty"`  // the approver as the sheet wrote it (shown in the explanation)
	Source     int      `json:"source,omitempty"` // the row number in the sheet (1-based, including the header)
}

// AuthorityMatrix is the imported matrix, stored with the rules.
type AuthorityMatrix struct {
	Rows []AuthorityRow `json:"rows"`
	// Rates convert a currency into the organization's: units of the organization currency per 1 unit.
	Rates map[string]float64 `json:"rates,omitempty"`
	// SplitWindowDays is the window inside which related commitments are added up (0 = 30 days).
	SplitWindowDays int    `json:"split_window_days,omitempty"`
	ImportedBy      string `json:"imported_by,omitempty"`
	ImportedAt      string `json:"imported_at,omitempty"`
}

// MaxAuthorityRows bounds a matrix.
const MaxAuthorityRows = 5000

// Window is the window of the sum of related commitments, in days.
func (m *AuthorityMatrix) Window() int {
	if m == nil || m.SplitWindowDays <= 0 {
		return 30
	}
	return m.SplitWindowDays
}

// IsZero reports whether there is no matrix.
func (m *AuthorityMatrix) IsZero() bool { return m == nil || len(m.Rows) == 0 }

// IssueSeverity tells whether an issue blocks the import.
type IssueSeverity string

const (
	IssueError   IssueSeverity = "error"
	IssueWarning IssueSeverity = "warning"
)

// AuthorityIssue is something the validation found, written for the person who keeps the sheet.
type AuthorityIssue struct {
	Severity IssueSeverity `json:"severity"`
	Code     string        `json:"code"`
	Row      int           `json:"row,omitempty"` // row of the sheet, when it is about one
	// Args are the values the sentence of the code needs (row numbers, amounts, what the sheet wrote): the screens
	// write the sentence in the language of the person from Code and Args. Text is the Spanish sentence for logs and
	// tests; it is never sent to a screen.
	Args map[string]string `json:"args,omitempty"`
	Text string            `json:"-"`
}

// AuthorityLookup resolves what the sheet names. A nil function resolves nothing.
type AuthorityLookup struct {
	// Dept finds a department by its name or its path («Finanzas > Cuentas por pagar»); ok=false when unknown.
	Dept func(text string) (id string, ok bool)
	// Person finds a person (by e-mail or name) or a position (by title) and returns who approves.
	Person func(text string) (Approver, bool)
}

// Commitment kinds of the matrix. A sheet may name them in many ways; every spelling maps to one of these.
const (
	AuthPurchase  = "purchase"
	AuthPayment   = "payment"
	AuthContract  = "contract"
	AuthExpense   = "expense"
	AuthHire      = "hire"
	AuthSupplier  = "supplier"
	AuthException = "match_exception"
	AuthAny       = "*"
)

var commitWords = map[string][]string{
	AuthPurchase:  {"compra", "compras", "orden de compra", "pedido", "oc", "po", "purchase", "purchase order", "adquisicion", "adquisiciones", "requisicion"},
	AuthPayment:   {"pago", "pagos", "payment", "desembolso", "transferencia", "payments"},
	AuthContract:  {"contrato", "contratos", "contract", "convenio", "acuerdo", "contratacion de servicios"},
	AuthExpense:   {"gasto", "gastos", "viatico", "viaticos", "expense", "expenses", "reembolso", "reembolsos"},
	AuthHire:      {"contratacion", "contratacion de personal", "alta de personal", "hire", "hiring", "nomina", "oferta"},
	AuthSupplier:  {"alta de proveedor", "proveedor", "proveedores", "supplier", "vendor"},
	AuthException: {"excepcion", "excepcion de cotejo", "factura bloqueada", "excepcion de factura", "match exception"},
	AuthAny:       {"*", "todos", "todo", "cualquiera", "cualquier tipo", "all", "any", "general"},
}

// CommitmentKind maps the text of a sheet to a commitment kind ("" = unknown).
func CommitmentKind(text string) string {
	t := strings.TrimSpace(strings.ToLower(NormalizeKey(text)))
	if t == "" {
		return AuthAny // an empty cell means every type
	}
	for k, ws := range commitWords {
		for _, w := range ws {
			if t == w {
				return k
			}
		}
	}
	return ""
}

// CommitmentOfCall reads the kind of commitment a tool call is (what the approvals ask about).
func CommitmentOfCall(tool, action string, args map[string]any) string {
	c := Classify(tool, action, args)
	switch c.Duty {
	case DutyPayment:
		return AuthPayment
	case DutyRequisition, DutyPOApprove:
		return AuthPurchase
	case DutyInvoiceRegister, DutyMatchOverride:
		return AuthPayment
	case DutyExpenseRecord:
		return AuthExpense
	case DutySupplierMaster:
		return AuthSupplier
	}
	f := analyze(args)
	switch {
	case f.hasCommitment(CommitmentContract):
		return AuthContract
	case f.hasCommitment(CommitmentPayment):
		return AuthPayment
	}
	return ""
}

// genericApprovers are the roles every company names without a directory behind them.
var genericApprovers = []struct {
	words []string
	a     Approver
}{
	{[]string{"direccion", "direccion general", "ceo", "cfo", "director general", "director financiero", "consejo", "comite", "comite directivo", "board", "management", "presidente", "owner", "direction", "vp", "vicepresidente", "vicepresidencia"}, Approver{Kind: ApproverDirection}},
	{[]string{"responsable del presupuesto", "dueno del presupuesto", "dueno de presupuesto", "budget owner", "responsable de presupuesto", "controller", "gerente de presupuesto", "centro de costo", "responsable de centro de costo"}, Approver{Kind: ApproverBudgetOwner}},
	{[]string{"lider del departamento", "jefe del departamento", "jefe de departamento", "gerente del departamento", "gerente", "jefe", "lider", "jefe inmediato", "dept lead", "department head", "head of department", "manager", "supervisor", "coordinador"}, Approver{Kind: ApproverDeptLead}},
	{[]string{"director de area", "director del area", "director", "lider del departamento superior", "jefe del jefe", "parent lead", "subdirector", "director de departamento", "gerente regional", "jefe superior"}, Approver{Kind: ApproverParentLead}},
}

// Approver resolves the text of an approver cell: a generic role, a person or a position of the directory.
func (l AuthorityLookup) approver(text string) (Approver, bool) {
	t := strings.TrimSpace(NormalizeKey(strings.ReplaceAll(text, ".", "")))
	if t == "" {
		return Approver{}, false
	}
	if l.Person != nil {
		if a, ok := l.Person(text); ok {
			return a, true
		}
	}
	for _, g := range genericApprovers {
		for _, w := range g.words {
			if t == w {
				return g.a, true
			}
		}
	}
	return Approver{}, false
}

// approverName is how an approver is shown in an explanation.
func approverName(a Approver, label string) string {
	if strings.TrimSpace(label) != "" {
		return label
	}
	switch a.Kind {
	case ApproverDirection:
		return "la dirección"
	case ApproverBudgetOwner:
		return "el responsable del presupuesto"
	case ApproverDeptLead:
		return "el líder del departamento"
	case ApproverParentLead:
		return "el líder del departamento superior"
	case ApproverPerson:
		return "una persona designada"
	case ApproverPosition:
		return "quien ocupa el puesto designado"
	}
	return "un aprobador"
}

var authHeaders = map[string][]string{
	"commitment": {"tipo", "tipo de compromiso", "compromiso", "tipo de gasto", "tipo de operacion", "concepto", "commitment", "type", "commitment type", "tipo de aprobacion"},
	"dept":       {"departamento", "area", "dept", "department", "centro de costo", "unidad", "unidad de negocio", "subdepartamento", "oficina"},
	"min":        {"desde", "monto desde", "monto minimo", "minimo", "mayor a", "mayor que", "from", "min", "de", "limite inferior", "rango desde", "monto inicial"},
	"max":        {"hasta", "monto hasta", "monto maximo", "maximo", "to", "max", "limite", "limite superior", "rango hasta", "monto final", "a"},
	"currency":   {"moneda", "currency", "divisa"},
	"approver":   {"aprobador", "rol", "approver", "autoriza", "autorizador", "cargo", "puesto", "quien aprueba", "nivel de autoridad", "firma", "persona", "responsable"},
	"level":      {"nivel", "level", "orden", "paso", "etapa"},
}

func authHeaderKey(h string) string {
	t := strings.TrimSpace(NormalizeKey(strings.NewReplacer("_", " ", ":", "").Replace(h)))
	for k, ws := range authHeaders {
		for _, w := range ws {
			if t == w {
				return k
			}
		}
	}
	return ""
}

func parseAuthAmount(s string) (v float64, unlimited bool, ok bool) {
	t := strings.TrimSpace(NormalizeKey(s))
	if t == "" {
		return 0, false, false
	}
	switch t {
	case "sin limite", "ilimitado", "sin tope", "en adelante", "y mas", "infinito", "unlimited", "no limit", "mas", "cualquier monto", "mas de", "+":
		return 0, true, true
	}
	if strings.ContainsAny(s, "∞") || strings.HasSuffix(t, "en adelante") || strings.HasSuffix(t, "y mas") || strings.HasSuffix(t, "o mas") {
		if f, ok2 := ParseAmount(strings.TrimSpace(strings.NewReplacer("en adelante", "", "y más", "", "y mas", "", "o más", "", "o mas", "", "∞", "", "+", "").Replace(s))); ok2 {
			return f, true, true
		}
		return 0, true, true
	}
	f, ok2 := ParseAmount(s)
	if !ok2 {
		return 0, false, false
	}
	return f, false, true
}

// ParseAuthorityTable reads the rows of a sheet (header included) into a matrix and validates it. The matrix is
// usable only when no issue is an error; the preview shows everything either way.
func ParseAuthorityTable(rows [][]string, orgCurrency string, lk AuthorityLookup) (AuthorityMatrix, []AuthorityIssue) {
	var m AuthorityMatrix
	var issues []AuthorityIssue
	bad := func(sev IssueSeverity, code string, row int, args map[string]string, f string, a ...any) {
		issues = append(issues, AuthorityIssue{Severity: sev, Code: code, Row: row, Args: args, Text: fmt.Sprintf(f, a...)})
	}
	hdr, cols := -1, map[string]int{}
	for i := 0; i < len(rows) && i < 10; i++ {
		c := map[string]int{}
		for j, cell := range rows[i] {
			if k := authHeaderKey(cell); k != "" {
				if _, dup := c[k]; !dup {
					c[k] = j
				}
			}
		}
		_, hasMin := c["min"]
		_, hasMax := c["max"]
		_, hasAp := c["approver"]
		if hasAp && (hasMin || hasMax) {
			hdr, cols = i, c
			break
		}
	}
	if hdr < 0 {
		bad(IssueError, "no_header", 0, nil, "No encontré las columnas de la matriz: se necesitan al menos el monto («desde» y «hasta») y el aprobador. Usa los nombres que ya tiene tu hoja, por ejemplo «Tipo», «Departamento», «Desde», «Hasta», «Moneda» y «Aprobador».")
		return m, issues
	}
	get := func(row []string, k string) string {
		if j, ok := cols[k]; ok && j < len(row) {
			return strings.TrimSpace(row[j])
		}
		return ""
	}
	org := NormalizeCurrency(orgCurrency)
	for i := hdr + 1; i < len(rows); i++ {
		row := rows[i]
		n := i + 1
		empty := true
		for _, c := range row {
			if strings.TrimSpace(c) != "" {
				empty = false
			}
		}
		if empty {
			continue
		}
		if len(m.Rows) >= MaxAuthorityRows {
			bad(IssueError, "too_many", n, map[string]string{"max": fmt.Sprint(MaxAuthorityRows)}, "La matriz tiene demasiadas filas (máximo %d).", MaxAuthorityRows)
			break
		}
		r := AuthorityRow{Source: n, Level: 1}
		r.CommitText = get(row, "commitment")
		r.Commitment = CommitmentKind(r.CommitText)
		if r.Commitment == "" {
			bad(IssueError, "unknown_commitment", n, map[string]string{"value": r.CommitText}, "Fila %d: no reconozco el tipo de compromiso «%s». Usa compra, pago, contrato, gasto, contratación o «todos».", n, r.CommitText)
		}
		r.DeptText = get(row, "dept")
		switch t := NormalizeKey(r.DeptText); t {
		case "", "todos", "todas", "todo", "*", "all", "general", "toda la empresa", "empresa":
			r.Dept = ""
		default:
			if lk.Dept == nil {
				bad(IssueError, "unknown_dept", n, map[string]string{"value": r.DeptText}, "Fila %d: no puedo comprobar el departamento «%s».", n, r.DeptText)
			} else if id, ok := lk.Dept(r.DeptText); ok {
				r.Dept = id
			} else {
				bad(IssueError, "unknown_dept", n, map[string]string{"value": r.DeptText}, "Fila %d: el departamento «%s» no existe en el organigrama. Escríbelo como aparece (por ejemplo «Finanzas > Cuentas por pagar») o créalo antes.", n, r.DeptText)
			}
		}
		if c := get(row, "currency"); c != "" {
			if cur := NormalizeCurrency(c); validCurrency(cur) && len(strings.TrimSpace(c)) == 3 {
				r.Currency = cur
			} else {
				bad(IssueError, "bad_currency", n, map[string]string{"value": c}, "Fila %d: la moneda «%s» no es un código de tres letras como MXN o USD.", n, c)
			}
		} else {
			r.Currency = org
		}
		mn, mnUnl, okMin := parseAuthAmount(get(row, "min"))
		if _, has := cols["min"]; !has || get(row, "min") == "" {
			mn, okMin = 0, true
		}
		mx, mxUnl, okMax := parseAuthAmount(get(row, "max"))
		switch {
		case !okMin || mnUnl:
			bad(IssueError, "bad_amount", n, map[string]string{"which": "min", "value": get(row, "min")}, "Fila %d: no entiendo el monto «desde» («%s»).", n, get(row, "min"))
		case !okMax && get(row, "max") != "":
			bad(IssueError, "bad_amount", n, map[string]string{"which": "max", "value": get(row, "max")}, "Fila %d: no entiendo el monto «hasta» («%s»).", n, get(row, "max"))
		case get(row, "max") == "":
			r.Unlimited = true // an empty «hasta» is «en adelante»
		case mxUnl:
			r.Unlimited = true
		default:
			r.Max = mx
		}
		r.Min = mn
		if mn < 0 || (!r.Unlimited && r.Max < 0) {
			bad(IssueError, "negative", n, nil, "Fila %d: los montos no pueden ser negativos.", n)
		}
		if !r.Unlimited && r.Max < r.Min {
			bad(IssueError, "min_gt_max", n, map[string]string{"min": fmtAmt(r.Min), "max": fmtAmt(r.Max)}, "Fila %d: el monto «hasta» (%s) es menor que el «desde» (%s).", n, fmtAmt(r.Max), fmtAmt(r.Min))
		}
		if lv := get(row, "level"); lv != "" {
			if f, ok := ParseAmount(lv); ok && f >= 1 && f <= 9 && f == math.Trunc(f) {
				r.Level = int(f)
			} else {
				bad(IssueError, "bad_level", n, map[string]string{"value": lv}, "Fila %d: el nivel «%s» debe ser un número del 1 al 9.", n, lv)
			}
		}
		r.Label = get(row, "approver")
		if a, ok := lk.approver(r.Label); ok {
			r.Approver = a
		} else {
			bad(IssueError, "unknown_approver", n, map[string]string{"value": r.Label}, "Fila %d: no conozco al aprobador «%s». Debe ser un cargo conocido (dirección, líder del departamento, responsable del presupuesto), una persona de la empresa o un puesto del organigrama.", n, r.Label)
		}
		m.Rows = append(m.Rows, r)
	}
	if len(m.Rows) == 0 && len(issues) == 0 {
		bad(IssueError, "empty", 0, nil, "La hoja no trae filas debajo del encabezado.")
	}
	issues = append(issues, validateAuthorityRows(m.Rows)...)
	sort.SliceStable(issues, func(i, j int) bool {
		if issues[i].Severity != issues[j].Severity {
			return issues[i].Severity == IssueError
		}
		return issues[i].Row < issues[j].Row
	})
	return m, issues
}

func fmtAmt(f float64) string { return fmt.Sprintf("%.2f", f) }

// HasErrors reports whether any issue stops the import.
func HasErrors(issues []AuthorityIssue) bool {
	for _, i := range issues {
		if i.Severity == IssueError {
			return true
		}
	}
	return false
}

// ValidateAuthority checks a stored or edited matrix.
func (m *AuthorityMatrix) Validate() error {
	if m == nil {
		return nil
	}
	if len(m.Rows) > MaxAuthorityRows {
		return fmt.Errorf("governance: authority matrix has too many rows")
	}
	if m.SplitWindowDays < 0 || m.SplitWindowDays > 365 {
		return fmt.Errorf("governance: authority split_window_days must be between 0 and 365")
	}
	for c, r := range m.Rates {
		if !validCurrency(c) || r <= 0 || math.IsNaN(r) || math.IsInf(r, 0) {
			return fmt.Errorf("governance: authority rate for %q must be a positive number", c)
		}
	}
	for _, r := range m.Rows {
		if !validCurrency(r.Currency) || r.Min < 0 || (!r.Unlimited && r.Max < r.Min) || r.Level < 1 || r.Level > 9 {
			return fmt.Errorf("governance: authority row %d is not valid", r.Source)
		}
		if err := validApprover("", r.Approver); err != nil {
			return fmt.Errorf("governance: authority row %d: %w", r.Source, err)
		}
	}
	if HasErrors(validateAuthorityRows(m.Rows)) {
		return fmt.Errorf("governance: authority matrix has gaps or overlaps")
	}
	return nil
}

type groupKey struct {
	commit, dept, cur string
	level             int
}

// validateAuthorityRows finds the gaps and the overlaps. Rows of one group (the same type, department, currency and
// level) must tile the amounts without holes or overlaps; two different groups may overlap (the strictest wins).
func validateAuthorityRows(rows []AuthorityRow) []AuthorityIssue {
	var out []AuthorityIssue
	groups := map[groupKey][]AuthorityRow{}
	for _, r := range rows {
		if r.Commitment == "" {
			continue
		}
		k := groupKey{r.Commitment, r.Dept, r.Currency, r.Level}
		groups[k] = append(groups[k], r)
	}
	keys := make([]groupKey, 0, len(groups))
	for k := range groups {
		keys = append(keys, k)
	}
	sort.Slice(keys, func(i, j int) bool {
		a, b := keys[i], keys[j]
		return a.commit+"|"+a.dept+"|"+a.cur+fmt.Sprint(a.level) < b.commit+"|"+b.dept+"|"+b.cur+fmt.Sprint(b.level)
	})
	const cent = 0.01
	for _, k := range keys {
		g := groups[k]
		sort.SliceStable(g, func(i, j int) bool { return g[i].Min < g[j].Min })
		label := g[0].CommitText
		if label == "" {
			label = "todos los tipos"
		}
		where := g[0].DeptText
		if where == "" {
			where = "todos los departamentos"
		}
		ctx := fmt.Sprintf("«%s» en %s (%s)", label, where, k.cur)
		base := map[string]string{"kind": g[0].CommitText, "dept": g[0].DeptText, "currency": k.cur}
		with := func(kv ...string) map[string]string {
			m := map[string]string{}
			for k, v := range base {
				m[k] = v
			}
			for i := 0; i+1 < len(kv); i += 2 {
				m[kv[i]] = kv[i+1]
			}
			return m
		}
		if g[0].Min > cent && k.level == 1 {
			out = append(out, AuthorityIssue{Severity: IssueWarning, Code: "gap_from_zero", Row: g[0].Source, Args: with("to", fmtAmt(g[0].Min)),
				Text: fmt.Sprintf("%s: de 0 a %s no hay aprobador en la matriz; esos montos los aprueba el líder del departamento por defecto.", ctx, fmtAmt(g[0].Min))})
		}
		for i := 1; i < len(g); i++ {
			prev, cur := g[i-1], g[i]
			switch {
			case prev.Unlimited:
				out = append(out, AuthorityIssue{Severity: IssueError, Code: "overlap", Row: cur.Source, Args: with("other", fmt.Sprint(prev.Source), "unlimited", "1", "min", fmtAmt(cur.Min)),
					Text: fmt.Sprintf("%s: la fila %d no tiene límite superior y la fila %d empieza en %s: se traslapan.", ctx, prev.Source, cur.Source, fmtAmt(cur.Min))})
			case cur.Min < prev.Max-1e-9:
				out = append(out, AuthorityIssue{Severity: IssueError, Code: "overlap", Row: cur.Source, Args: with("other", fmt.Sprint(prev.Source), "max", fmtAmt(prev.Max), "min", fmtAmt(cur.Min)),
					Text: fmt.Sprintf("%s: las filas %d (hasta %s) y %d (desde %s) se traslapan: un mismo monto tendría dos aprobadores distintos.", ctx, prev.Source, fmtAmt(prev.Max), cur.Source, fmtAmt(cur.Min))})
			case math.Abs(cur.Min-prev.Max) <= 1e-9:
				if cur.Approver != prev.Approver {
					out = append(out, AuthorityIssue{Severity: IssueWarning, Code: "shared_edge", Row: cur.Source, Args: with("other", fmt.Sprint(prev.Source), "edge", fmtAmt(cur.Min)),
						Text: fmt.Sprintf("%s: %s es el límite de la fila %d y el inicio de la fila %d. Un monto justo en ese límite lo aprueba el aprobador de la banda superior.", ctx, fmtAmt(cur.Min), prev.Source, cur.Source)})
				}
			case cur.Min-prev.Max > cent+1e-9:
				out = append(out, AuthorityIssue{Severity: IssueError, Code: "gap", Row: cur.Source, Args: with("other", fmt.Sprint(prev.Source), "from", fmtAmt(prev.Max), "to", fmtAmt(cur.Min)),
					Text: fmt.Sprintf("%s: entre %s (fin de la fila %d) y %s (inicio de la fila %d) no hay aprobador: faltan esos montos.", ctx, fmtAmt(prev.Max), prev.Source, fmtAmt(cur.Min), cur.Source)})
			}
		}
		last := g[len(g)-1]
		if !last.Unlimited && k.level == 1 {
			out = append(out, AuthorityIssue{Severity: IssueWarning, Code: "no_top", Row: last.Source, Args: with("max", fmtAmt(last.Max)),
				Text: fmt.Sprintf("%s: por encima de %s no hay fila; esos montos suben a la dirección.", ctx, fmtAmt(last.Max))})
		}
	}
	// the exact same row twice
	seen := map[string]int{}
	for _, r := range rows {
		key := fmt.Sprint(r.Commitment, "|", r.Dept, "|", r.Currency, "|", r.Level, "|", r.Min, "|", r.Max, "|", r.Unlimited, "|", r.Approver)
		if first, ok := seen[key]; ok {
			out = append(out, AuthorityIssue{Severity: IssueWarning, Code: "duplicate", Row: r.Source, Args: map[string]string{"other": fmt.Sprint(first)}, Text: fmt.Sprintf("La fila %d repite la fila %d.", r.Source, first)})
		} else {
			seen[key] = r.Source
		}
	}
	return out
}

// AuthorityQuery is a commitment to be approved.
type AuthorityQuery struct {
	Commitment string   // a kind (CommitmentKind / CommitmentOfCall); "" = unknown, read as the strictest
	Amount     float64  // of this commitment
	Prior      float64  // already committed in the same window with the same supplier or purchase (same currency)
	Currency   string   // "" = the organization's
	DeptPath   []string // department ids from the root down to the one that commits
}

// ChainStep is one approval of the chain.
type ChainStep struct {
	Level    int      `json:"level"`
	Approver Approver `json:"approver"`
	// Label is how the approver is shown in sentences written by the server (logs, the reason of an approval); the
	// screens do not use it: they write the role from Approver.Kind and show Sheet when the sheet named somebody.
	Label string `json:"-"`
	Sheet string `json:"sheet,omitempty"` // the approver as the sheet wrote it (a name, an e-mail, a title)
	Row   int    `json:"row,omitempty"`   // row of the sheet that says it (0 = a default)
	// The band that decided this level (the screens write «de X a Y, aprueba Z»).
	Min       float64 `json:"min"`
	Max       float64 `json:"max"`
	Unlimited bool    `json:"unlimited,omitempty"`
	Currency  string  `json:"currency,omitempty"`
	Dept      string  `json:"dept,omitempty"`
	Why       string  `json:"-"`
}

// AuthorityChain is the answer to «¿Quién aprobaría esto?».
type AuthorityChain struct {
	Steps       []ChainStep `json:"steps"`
	Explanation []string    `json:"-"` // plain sentences in Spanish, for logs and the reason of an approval; the screens use the fields below
	// Reason says why the direction decides when no row does (Fallback): no_matrix, bad_amount, no_rows, no_band or
	// no_rate (with ReasonArgs). Empty when the matrix named the approvers.
	Reason     string            `json:"reason,omitempty"`
	ReasonArgs map[string]string `json:"reason_args,omitempty"`
	// What was compared: this commitment (Amount), the related ones of the window (Prior), in Currency.
	Amount   float64 `json:"amount"`
	Prior    float64 `json:"prior,omitempty"`
	Currency string  `json:"currency"`
	Window   int     `json:"window_days,omitempty"`
	// Fallback is true when no row of the matrix covers the commitment: the direction decides.
	Fallback bool `json:"fallback"`
	// Compared is the amount the bands were compared with (this commitment plus the related ones), in the currency of
	// the row that decided.
	Compared float64 `json:"compared"`
}

// Resolve says who approves a commitment. orgCurrency is the organization's.
func (m *AuthorityMatrix) Resolve(q AuthorityQuery, orgCurrency string) AuthorityChain {
	org := NormalizeCurrency(orgCurrency)
	cur := org
	if strings.TrimSpace(q.Currency) != "" {
		cur = NormalizeCurrency(q.Currency)
	}
	out := AuthorityChain{Amount: q.Amount, Prior: math.Max(q.Prior, 0), Currency: cur}
	top := func(code string, args map[string]string, why string) AuthorityChain {
		out.Fallback = true
		out.Reason, out.ReasonArgs = code, args
		out.Steps = []ChainStep{{Level: 1, Approver: Approver{Kind: ApproverDirection}, Label: "la dirección", Why: why}}
		out.Explanation = append(out.Explanation, why)
		return out
	}
	if m.IsZero() {
		return top("no_matrix", nil, "La empresa no cargó una matriz de autoridad: decide la dirección.")
	}
	if q.Amount < 0 || math.IsNaN(q.Amount) || math.IsInf(q.Amount, 0) {
		return top("bad_amount", nil, "El monto no se pudo leer: por prudencia decide la dirección.")
	}
	if m != nil {
		out.Window = m.Window()
	}
	commit := q.Commitment
	total := q.Amount + math.Max(q.Prior, 0)
	words := total
	if q.Prior > 0 {
		out.Explanation = append(out.Explanation, fmt.Sprintf("Se compara %s (este compromiso, %s, más %s ya comprometidos con lo mismo en los últimos %d días): cortar una compra en partes no cambia la banda.",
			money(total, cur), money(q.Amount, cur), money(q.Prior, cur), m.Window()))
	}

	// the rows that apply: the type, the department (this one or any above it)
	var cand []AuthorityRow
	for _, r := range m.Rows {
		if r.Commitment != AuthAny && commit != "" && r.Commitment != commit {
			continue
		}
		if r.Commitment != AuthAny && commit == "" {
			continue // a commitment of an unknown type only meets the rows for every type
		}
		if r.Dept != "" && !containsStr(q.DeptPath, r.Dept) {
			continue
		}
		cand = append(cand, r)
	}
	if len(cand) == 0 {
		return top("no_rows", nil, "Ninguna fila de la matriz cubre este tipo de compromiso en este departamento: decide la dirección.")
	}

	// rows in the currency of the commitment decide when there are any; the rows of another currency are only the
	// same bands written in another unit
	var same []AuthorityRow
	for _, r := range cand {
		if r.Currency == cur {
			same = append(same, r)
		}
	}
	if len(same) > 0 {
		cand = same
	} else {
		var inOrg []AuthorityRow // the rate of the organization's own currency is the one that is always known
		for _, r := range cand {
			if r.Currency == org {
				inOrg = append(inOrg, r)
			}
		}
		if len(inOrg) > 0 {
			cand = inOrg
		}
	}
	type pick struct {
		step ChainStep
		rank int
	}
	byLevel := map[int]pick{}
	for _, r := range cand {
		amt := total
		if r.Currency != cur {
			conv, ok := m.convert(total, cur, r.Currency, org)
			if !ok {
				return top("no_rate", map[string]string{"currency": cur, "matrix": r.Currency}, fmt.Sprintf("El compromiso es en %s y la matriz está en %s sin un tipo de cambio cargado para compararlos: no se adivina, decide la dirección.", cur, r.Currency))
			}
			amt = conv
			words = conv
		}
		amt = math.Ceil(amt*100-1e-9) / 100 // amounts are compared in whole cents, rounded up
		if amt+1e-9 < r.Min || (!r.Unlimited && amt > r.Max+1e-9) {
			continue
		}
		// a shared edge goes to the higher band
		if !r.Unlimited && math.Abs(amt-r.Max) <= 1e-9 && hasBandStartingAt(cand, r, r.Max) {
			continue
		}
		st := ChainStep{Level: r.Level, Approver: r.Approver, Label: approverName(r.Approver, r.Label), Sheet: strings.TrimSpace(r.Label), Row: r.Source, Min: r.Min, Max: r.Max,
			Unlimited: r.Unlimited, Currency: r.Currency, Dept: r.DeptText, Why: bandWhy(r, r.Currency)}
		if old, ok := byLevel[r.Level]; !ok || r.Approver.Rank() > old.rank {
			byLevel[r.Level] = pick{st, r.Approver.Rank()}
		}
	}
	if len(byLevel) == 0 {
		return top("no_band", map[string]string{"total": fmtGrouped(total), "currency": cur}, fmt.Sprintf("El monto %s no cae en ninguna banda de la matriz para este tipo y departamento: decide la dirección.", money(total, cur)))
	}
	levels := make([]int, 0, len(byLevel))
	for l := range byLevel {
		levels = append(levels, l)
	}
	sort.Ints(levels)
	for _, l := range levels {
		out.Steps = append(out.Steps, byLevel[l].step)
		out.Explanation = append(out.Explanation, byLevel[l].step.Why)
	}
	out.Compared = r2c(words)
	out.Explanation = append([]string{fmt.Sprintf("Compromiso de %s.", money(q.Amount, cur))}, out.Explanation...)
	if len(out.Steps) > 1 {
		out.Explanation = append(out.Explanation, fmt.Sprintf("Son %d aprobaciones, en orden.", len(out.Steps)))
	}
	return out
}

func hasBandStartingAt(rows []AuthorityRow, from AuthorityRow, at float64) bool {
	for _, r := range rows {
		if r.Source != from.Source && r.Commitment == from.Commitment && r.Dept == from.Dept && r.Currency == from.Currency && r.Level == from.Level && math.Abs(r.Min-at) <= 1e-9 {
			return true
		}
	}
	return false
}

func containsStr(ss []string, s string) bool {
	for _, x := range ss {
		if x == s {
			return true
		}
	}
	return false
}

func r2c(x float64) float64 { return math.Round(x*100) / 100 }

func money(x float64, cur string) string { return fmt.Sprintf("%s %s", fmtGrouped(x), cur) }

func fmtGrouped(x float64) string {
	s := fmt.Sprintf("%.2f", x)
	i := strings.IndexByte(s, '.')
	ip, fp := s[:i], s[i:]
	var b strings.Builder
	for k, c := range ip {
		if k > 0 && (len(ip)-k)%3 == 0 && c != '-' && ip[k-1] != '-' {
			b.WriteByte(',')
		}
		b.WriteRune(c)
	}
	if fp == ".00" {
		fp = ""
	}
	return b.String() + fp
}

func bandWhy(r AuthorityRow, cur string) string {
	band := fmt.Sprintf("de %s a %s", fmtGrouped(r.Min), fmtGrouped(r.Max))
	if r.Unlimited {
		band = fmt.Sprintf("de %s en adelante", fmtGrouped(r.Min))
	}
	who := approverName(r.Approver, r.Label)
	scope := ""
	if r.DeptText != "" {
		scope = " en " + r.DeptText
	}
	level := ""
	if r.Level > 1 {
		level = fmt.Sprintf(" (aprobación %d)", r.Level)
	}
	return fmt.Sprintf("Banda %s %s%s: aprueba %s%s (fila %d de la matriz).", band, r.Currency, scope, who, level, r.Source)
}

// convert changes an amount from one currency to another through the organization's currency; the result is rounded
// UP to the cent (an edge case never lands in a lower band because of rounding). ok=false without a rate.
func (m *AuthorityMatrix) convert(x float64, from, to, org string) (float64, bool) {
	if from == to {
		return x, true
	}
	rate := func(c string) (float64, bool) {
		if c == org {
			return 1, true
		}
		r, ok := m.Rates[c]
		return r, ok && r > 0
	}
	rf, ok1 := rate(from)
	rt, ok2 := rate(to)
	if !ok1 || !ok2 {
		return 0, false
	}
	return math.Ceil(x*rf/rt*100-1e-9) / 100, true
}

// CurrencyOf is the currency a call declares for its amount ("" = none).
func CurrencyOf(args map[string]any) string { return analyze(args).currency }

// CommitmentSubjects are what a commitment is about (the supplier, its bank account or tax id, the order): two
// commitments that share one are related, and their amounts are added up against the bands.
func CommitmentSubjects(args map[string]any) []string {
	s := scanSubjects(args)
	return append(append([]string{}, s.pos...), s.suppliers...)
}

// ConvertTo converts an amount between two currencies through the organization's (rounded up to the cent).
func (m *AuthorityMatrix) ConvertTo(x float64, from, to, org string) (float64, bool) {
	if m == nil {
		return x, from == to
	}
	return m.convert(x, NormalizeCurrency(from), NormalizeCurrency(to), NormalizeCurrency(org))
}
