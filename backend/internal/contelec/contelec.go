// Package contelec pre-validates the Mexican «contabilidad electrónica» files before the client sends them to the SAT:
// the catálogo de cuentas (with código agrupador) and the balanza de comprobación, both as XML. It checks structure,
// periods, duplicates, the account hierarchy, the format of the código agrupador, every balance (initial + debits -
// credits = final, by the nature of the account) and that the balanza adds up (debits = credits, debit-nature balances =
// credit-nature balances) in integer cents. It never sends anything.
//
// What is verified: the report (finanzas-y-compras.md, section 1.1 and change 13) verified the deadlines (catalog with
// the first balanza and when it changes; monthly balanza in the first 3 business days of the 2nd month after, 5 for
// individuals; adjusted balanza 20 April / 22 May). It did NOT verify the XML structure: the element and attribute names
// below (Catalogo/Ctas CodAgrup NumCta Desc SubCtaDe Nivel Natur; Balanza/Ctas NumCta SaldoIni Debe Haber SaldoFin;
// Version 1.3, TipoEnvio N|C) are the Anexo 24 structure as known to the author. The official XSD from the SAT is the
// referee: this is a pre-check that catches the usual mistakes, not a certification. The código agrupador is only
// checked against the SAT code list when the caller provides it (Options.ValidCodes); without it only its format is
// checked and the report says so.
package contelec

import (
	"fmt"
	"regexp"
	"strings"
	"time"

	"aiworkforce/backend/internal/fincents"
	"aiworkforce/backend/internal/safexml"
)

// Severity of a finding.
const (
	Error   = "error"
	Warning = "aviso"
)

// Finding is one thing to fix or look at.
type Finding struct {
	Level   string
	Code    string
	Account string // NumCta, when it refers to one
	Message string
}

// Account is one row of the catalog.
type Account struct {
	NumCta, CodAgrup, Desc, SubCtaDe, Natur string
	Nivel                                   int
}

// Catalog is a parsed catálogo de cuentas.
type Catalog struct {
	Version, RFC, Mes, Anio string
	Accounts                map[string]Account
	Order                   []string
}

// Report of one check.
type Report struct {
	Kind     string // catalogo | balanza
	Findings []Finding
	Accounts int
	// Balanza totals, in cents
	SumDebe, SumHaber int64
	Verified          bool // always false: the structure is not verified against the SAT's XSD
	Notice            string
}

// OK is true when there is no error.
func (r Report) OK() bool {
	for _, f := range r.Findings {
		if f.Level == Error {
			return false
		}
	}
	return true
}

// Count of findings of a level.
func (r Report) Count(level string) int {
	n := 0
	for _, f := range r.Findings {
		if f.Level == level {
			n++
		}
	}
	return n
}

// Options of a check.
type Options struct {
	ValidCodes map[string]bool // código agrupador list of the SAT (optional)
	Today      time.Time       // for the period sanity check (default: now)
	MaxAccts   int             // default 200000
}

const notice = "Pre-validación: sigue la estructura de contabilidad electrónica (Anexo 24) como la conoce el sistema; no se verificó contra el XSD oficial del SAT. No envía nada. Revisa con tu asesor antes de enviar."

var (
	rfcRE      = regexp.MustCompile(`^[A-ZÑ&]{3,4}[0-9]{6}[A-Z0-9]{3}$`)
	codAgrupRE = regexp.MustCompile(`^[0-9]{1,3}(\.[0-9]{1,2})?$`)
)

type finder struct{ r *Report }

func (f finder) add(level, code, acct, format string, a ...any) {
	if len(f.r.Findings) >= 2000 {
		return
	}
	f.r.Findings = append(f.r.Findings, Finding{Level: level, Code: code, Account: acct, Message: fmt.Sprintf(format, a...)})
}

func checkHeader(f finder, a map[string]string, today time.Time) {
	v := a["Version"]
	switch {
	case v == "":
		f.add(Error, "version_falta", "", "Falta la versión del archivo.")
	case v != "1.3":
		f.add(Warning, "version", "", "La versión es %s; esta revisión se hizo contra la estructura 1.3. Confirma con tu asesor que sea la vigente.", v)
	}
	rfc := strings.ToUpper(a["RFC"])
	if !rfcRE.MatchString(rfc) {
		f.add(Error, "rfc", "", "El RFC %q no tiene formato de RFC (12 o 13 caracteres).", a["RFC"])
	}
	mes, anio := a["Mes"], a["Anio"]
	if !(len(mes) == 2 && mes >= "01" && mes <= "12") {
		f.add(Error, "mes", "", "El mes %q no es válido: debe ser de dos dígitos, 01 a 12.", mes)
	}
	y := 0
	if len(anio) == 4 && isDigits(anio) {
		y = atoi(anio)
	}
	if y == 0 {
		f.add(Error, "anio", "", "El año %q no es válido (cuatro dígitos).", anio)
	} else {
		if today.IsZero() {
			today = time.Now()
		}
		if y < 2014 || y > today.Year()+1 {
			f.add(Warning, "anio_raro", "", "El año %d es poco probable para este archivo.", y)
		}
	}
}

func isDigits(s string) bool {
	if s == "" {
		return false
	}
	for _, r := range s {
		if r < '0' || r > '9' {
			return false
		}
	}
	return true
}

func atoi(s string) int {
	n := 0
	for _, r := range s {
		n = n*10 + int(r-'0')
	}
	return n
}

// ParseCatalog reads the catalog and returns it with the structural findings.
func ParseCatalog(data []byte, opt Options) (*Catalog, Report) {
	rep := Report{Kind: "catalogo", Notice: notice}
	f := finder{&rep}
	cat := &Catalog{Accounts: map[string]Account{}}
	if opt.MaxAccts == 0 {
		opt.MaxAccts = 200000
	}
	root := ""
	headerSeen := false
	err := safexml.Walk(data, safexml.Limits{MaxBytes: 64 << 20, MaxDepth: 12, MaxTokens: 4_000_000, MaxValue: 2000, MaxAttrs: 16, MaxElement: 1_000_000}, func(e safexml.Event) error {
		if e.Kind != safexml.Start {
			return nil
		}
		if root == "" {
			root = e.Name
			if root != "Catalogo" {
				return fmt.Errorf("root:%s", root)
			}
			cat.Version, cat.RFC, cat.Mes, cat.Anio = e.Attrs["Version"], strings.ToUpper(e.Attrs["RFC"]), e.Attrs["Mes"], e.Attrs["Anio"]
			checkHeader(f, e.Attrs, opt.Today)
			headerSeen = true
			return nil
		}
		if e.Name != "Ctas" {
			return nil
		}
		a := e.Attrs
		acc := Account{NumCta: a["NumCta"], CodAgrup: a["CodAgrup"], Desc: a["Desc"], SubCtaDe: a["SubCtaDe"], Natur: strings.ToUpper(a["Natur"])}
		if n := a["Nivel"]; isDigits(n) && len(n) <= 2 {
			acc.Nivel = atoi(n)
		}
		if len(cat.Accounts) >= opt.MaxAccts {
			return fmt.Errorf("limit")
		}
		if acc.NumCta == "" {
			f.add(Error, "numcta_falta", "", "Hay una cuenta sin NumCta (código de la cuenta) con descripción %q.", acc.Desc)
			return nil
		}
		if _, dup := cat.Accounts[acc.NumCta]; dup {
			f.add(Error, "numcta_repetido", acc.NumCta, "La cuenta %s aparece más de una vez en el catálogo.", acc.NumCta)
			return nil
		}
		cat.Accounts[acc.NumCta] = acc
		cat.Order = append(cat.Order, acc.NumCta)
		return nil
	})
	if err != nil {
		switch {
		case strings.HasPrefix(err.Error(), "root:"):
			f.add(Error, "no_es_catalogo", "", "El archivo no es un catálogo de cuentas: el elemento raíz es %q y se esperaba «Catalogo».", strings.TrimPrefix(err.Error(), "root:"))
		case err.Error() == "limit":
			f.add(Error, "demasiadas_cuentas", "", "El catálogo tiene demasiadas cuentas para revisarlo aquí.")
		default:
			f.add(Error, "xml", "", "El archivo no es un XML válido o es demasiado grande: %s.", xmlWhy(err))
		}
		return cat, rep
	}
	if !headerSeen {
		f.add(Error, "vacio", "", "El archivo está vacío.")
		return cat, rep
	}
	rep.Accounts = len(cat.Accounts)
	if rep.Accounts == 0 {
		f.add(Error, "sin_cuentas", "", "El catálogo no trae ninguna cuenta.")
		return cat, rep
	}
	unknownCodes := 0
	for _, n := range cat.Order {
		a := cat.Accounts[n]
		if len(a.NumCta) > 100 {
			f.add(Error, "numcta_largo", n, "El NumCta %q pasa de 100 caracteres.", clip(n, 30))
		}
		if strings.TrimSpace(a.Desc) == "" {
			f.add(Error, "desc_falta", n, "La cuenta %s no tiene descripción.", n)
		} else if len([]rune(a.Desc)) > 400 {
			f.add(Error, "desc_larga", n, "La descripción de la cuenta %s pasa de 400 caracteres.", n)
		}
		switch {
		case a.CodAgrup == "":
			f.add(Error, "codagrup_falta", n, "La cuenta %s no tiene código agrupador del SAT.", n)
		case !codAgrupRE.MatchString(a.CodAgrup):
			f.add(Error, "codagrup_formato", n, "El código agrupador %q de la cuenta %s no tiene el formato esperado (por ejemplo 102.01).", a.CodAgrup, n)
		case opt.ValidCodes != nil && !opt.ValidCodes[a.CodAgrup]:
			f.add(Error, "codagrup_desconocido", n, "El código agrupador %s de la cuenta %s no está en el catálogo del SAT.", a.CodAgrup, n)
		case opt.ValidCodes == nil:
			unknownCodes++
		}
		if a.Natur != "D" && a.Natur != "A" {
			f.add(Error, "natur", n, "La naturaleza de la cuenta %s debe ser D (deudora) o A (acreedora); trae %q.", n, a.Natur)
		}
		if a.Nivel < 1 {
			f.add(Error, "nivel", n, "La cuenta %s no tiene un nivel válido (1, 2, 3...).", n)
		}
		switch {
		case a.Nivel == 1 && a.SubCtaDe != "":
			f.add(Error, "jerarquia", n, "La cuenta %s es de nivel 1 y no debería ser subcuenta de otra (SubCtaDe %s).", n, a.SubCtaDe)
		case a.Nivel > 1 && a.SubCtaDe == "":
			f.add(Error, "jerarquia", n, "La cuenta %s es de nivel %d pero no dice de cuál es subcuenta (SubCtaDe).", n, a.Nivel)
		case a.SubCtaDe != "":
			p, ok := cat.Accounts[a.SubCtaDe]
			switch {
			case !ok:
				f.add(Error, "jerarquia", n, "La cuenta %s es subcuenta de %s, que no existe en el catálogo.", n, a.SubCtaDe)
			case p.Nivel+1 != a.Nivel:
				f.add(Error, "jerarquia", n, "La cuenta %s es de nivel %d pero su cuenta madre %s es de nivel %d (debería ser %d).", n, a.Nivel, a.SubCtaDe, p.Nivel, a.Nivel-1)
			case p.Natur != "" && a.Natur != "" && p.Natur != a.Natur:
				f.add(Warning, "natur_distinta", n, "La cuenta %s tiene naturaleza %s y su cuenta madre %s tiene %s.", n, a.Natur, a.SubCtaDe, p.Natur)
			}
			if hasCycle(cat, n) {
				f.add(Error, "jerarquia_ciclo", n, "La cuenta %s forma un ciclo con sus cuentas madre.", n)
			}
		}
	}
	if opt.ValidCodes == nil {
		f.add(Warning, "codagrup_sin_lista", "", "Los códigos agrupadores se revisaron solo por formato (%d cuentas): no se comparó con la lista del SAT.", unknownCodes)
	}
	return cat, rep
}

func hasCycle(cat *Catalog, start string) bool {
	cur := start
	for i := 0; i < 30; i++ {
		a, ok := cat.Accounts[cur]
		if !ok || a.SubCtaDe == "" {
			return false
		}
		cur = a.SubCtaDe
		if cur == start {
			return true
		}
	}
	return true
}

// CheckCatalog is ParseCatalog's report only.
func CheckCatalog(data []byte, opt Options) Report {
	_, r := ParseCatalog(data, opt)
	return r
}

func clip(s string, n int) string {
	r := []rune(s)
	if len(r) > n {
		return string(r[:n])
	}
	return s
}

func xmlWhy(err error) string {
	m := err.Error()
	switch {
	case strings.Contains(m, "DOCTYPE"):
		return "trae una declaración DOCTYPE o entidades, que no se aceptan por seguridad"
	case strings.Contains(m, "exceeds"), strings.Contains(m, "too many"), strings.Contains(m, "too deeply"):
		return "es demasiado grande o complejo"
	}
	return "está dañado o incompleto"
}

// money reads a SAT amount: at most two decimals.
func money(s string) (int64, bool, bool) {
	s = strings.TrimSpace(s)
	if s == "" {
		return 0, false, false
	}
	v, ok := fincents.ParseXML(s)
	if !ok {
		return 0, false, false
	}
	if i := strings.IndexByte(s, '.'); i >= 0 && len(s)-i-1 > 2 {
		return v, true, false // too many decimals
	}
	return v, true, true
}

// CheckBalanza validates the balanza; cat (optional but strongly recommended) comes from ParseCatalog.
func CheckBalanza(data []byte, cat *Catalog, opt Options) Report {
	rep := Report{Kind: "balanza", Notice: notice}
	f := finder{&rep}
	type line struct {
		num                   string
		ini, debe, haber, fin int64
		okAll                 bool
	}
	var lines []line
	seen := map[string]bool{}
	root := ""
	if opt.MaxAccts == 0 {
		opt.MaxAccts = 200000
	}
	err := safexml.Walk(data, safexml.Limits{MaxBytes: 64 << 20, MaxDepth: 12, MaxTokens: 4_000_000, MaxValue: 2000, MaxAttrs: 16, MaxElement: 1_000_000}, func(e safexml.Event) error {
		if e.Kind != safexml.Start {
			return nil
		}
		if root == "" {
			root = e.Name
			if root != "Balanza" {
				return fmt.Errorf("root:%s", root)
			}
			checkHeader(f, e.Attrs, opt.Today)
			te := e.Attrs["TipoEnvio"]
			switch te {
			case "N":
			case "C":
				if e.Attrs["FechaModBal"] == "" {
					f.add(Error, "fechamod", "", "El envío es complementario (C) pero falta FechaModBal, la fecha de la última modificación contable.")
				}
			default:
				f.add(Error, "tipoenvio", "", "TipoEnvio debe ser N (normal) o C (complementaria); trae %q.", te)
			}
			if cat != nil {
				if cat.RFC != "" && !strings.EqualFold(cat.RFC, e.Attrs["RFC"]) {
					f.add(Error, "rfc_distinto", "", "El RFC de la balanza (%s) no es el del catálogo (%s).", e.Attrs["RFC"], cat.RFC)
				}
			}
			return nil
		}
		if e.Name != "Ctas" {
			return nil
		}
		if len(lines) >= opt.MaxAccts {
			return fmt.Errorf("limit")
		}
		a := e.Attrs
		l := line{num: a["NumCta"], okAll: true}
		if l.num == "" {
			f.add(Error, "numcta_falta", "", "Hay una línea de la balanza sin NumCta.")
			return nil
		}
		if seen[l.num] {
			f.add(Error, "numcta_repetido", l.num, "La cuenta %s aparece más de una vez en la balanza.", l.num)
			return nil
		}
		seen[l.num] = true
		for _, fld := range []struct {
			name string
			dst  *int64
		}{{"SaldoIni", &l.ini}, {"Debe", &l.debe}, {"Haber", &l.haber}, {"SaldoFin", &l.fin}} {
			v, present, fine := money(a[fld.name])
			switch {
			case !present:
				f.add(Error, "importe_falta", l.num, "La cuenta %s no trae %s o no es un número.", l.num, fld.name)
				l.okAll = false
			case !fine:
				f.add(Error, "importe_decimales", l.num, "%s de la cuenta %s tiene más de dos decimales (%s).", fld.name, l.num, a[fld.name])
				l.okAll = false
			default:
				*fld.dst = v
			}
		}
		if l.okAll && (l.debe < 0 || l.haber < 0) {
			f.add(Error, "importe_negativo", l.num, "Debe y Haber de la cuenta %s no pueden ser negativos.", l.num)
			l.okAll = false
		}
		lines = append(lines, l)
		return nil
	})
	if err != nil {
		switch {
		case strings.HasPrefix(err.Error(), "root:"):
			f.add(Error, "no_es_balanza", "", "El archivo no es una balanza de comprobación: el elemento raíz es %q y se esperaba «Balanza».", strings.TrimPrefix(err.Error(), "root:"))
		case err.Error() == "limit":
			f.add(Error, "demasiadas_cuentas", "", "La balanza tiene demasiadas cuentas para revisarla aquí.")
		default:
			f.add(Error, "xml", "", "El archivo no es un XML válido o es demasiado grande: %s.", xmlWhy(err))
		}
		return rep
	}
	rep.Accounts = len(lines)
	if len(lines) == 0 {
		f.add(Error, "sin_cuentas", "", "La balanza no trae ninguna cuenta.")
		return rep
	}
	if cat == nil {
		f.add(Warning, "sin_catalogo", "", "No se subió el catálogo: no se pudo comprobar que las cuentas existan, su naturaleza ni que debe y haber cuadren por niveles.")
	}
	var iniD, iniA, finD, finA, debeTop, haberTop int64
	for _, l := range lines {
		if !l.okAll {
			continue
		}
		var natur string
		level := 0
		if cat != nil {
			a, ok := cat.Accounts[l.num]
			if !ok {
				f.add(Error, "no_en_catalogo", l.num, "La cuenta %s de la balanza no existe en el catálogo.", l.num)
			} else {
				natur, level = a.Natur, a.Nivel
			}
		}
		okD := l.ini+l.debe-l.haber == l.fin
		okA := l.ini-l.debe+l.haber == l.fin
		switch natur {
		case "D":
			if !okD {
				f.add(Error, "saldo", l.num, "Cuenta %s (deudora): saldo inicial %s + debe %s - haber %s = %s, pero el saldo final dice %s.", l.num, fincents.Format(l.ini), fincents.Format(l.debe), fincents.Format(l.haber), fincents.Format(l.ini+l.debe-l.haber), fincents.Format(l.fin))
			}
		case "A":
			if !okA {
				f.add(Error, "saldo", l.num, "Cuenta %s (acreedora): saldo inicial %s - debe %s + haber %s = %s, pero el saldo final dice %s.", l.num, fincents.Format(l.ini), fincents.Format(l.debe), fincents.Format(l.haber), fincents.Format(l.ini-l.debe+l.haber), fincents.Format(l.fin))
			}
		default:
			if !okD && !okA {
				f.add(Error, "saldo", l.num, "Cuenta %s: el saldo final %s no sale de saldo inicial %s, debe %s y haber %s con ninguna de las dos naturalezas.", l.num, fincents.Format(l.fin), fincents.Format(l.ini), fincents.Format(l.debe), fincents.Format(l.haber))
			}
		}
		if level == 1 {
			debeTop += l.debe
			haberTop += l.haber
			if natur == "D" {
				iniD += l.ini
				finD += l.fin
			} else if natur == "A" {
				iniA += l.ini
				finA += l.fin
			}
		}
	}
	rep.SumDebe, rep.SumHaber = debeTop, haberTop
	if cat != nil {
		hasTop := false
		for _, l := range lines {
			if a, ok := cat.Accounts[l.num]; ok && a.Nivel == 1 {
				hasTop = true
			}
		}
		switch {
		case !hasTop:
			f.add(Warning, "sin_nivel1", "", "La balanza no trae cuentas de nivel 1: no se pudo comprobar que debe y haber cuadren.")
		default:
			if debeTop != haberTop {
				f.add(Error, "descuadre_movimientos", "", "La balanza no cuadra: los cargos de las cuentas de nivel 1 suman %s y los abonos %s (diferencia %s).", fincents.Format(debeTop), fincents.Format(haberTop), fincents.Format(debeTop-haberTop))
			}
			if iniD != iniA {
				f.add(Error, "descuadre_inicial", "", "Los saldos iniciales no cuadran: deudores %s y acreedores %s (diferencia %s).", fincents.Format(iniD), fincents.Format(iniA), fincents.Format(iniD-iniA))
			}
			if finD != finA {
				f.add(Error, "descuadre_final", "", "Los saldos finales no cuadran: deudores %s y acreedores %s (diferencia %s).", fincents.Format(finD), fincents.Format(finA), fincents.Format(finD-finA))
			}
		}
		missing := 0
		for n := range cat.Accounts {
			if !seen[n] {
				missing++
			}
		}
		if missing > 0 {
			f.add(Warning, "cuentas_sin_balanza", "", "%d cuentas del catálogo no aparecen en la balanza (normal si no tuvieron saldo ni movimientos en el mes).", missing)
		}
	}
	return rep
}
