// Package finrules holds the pure rules behind the controls of collections, client onboarding and hiring
// (auditoría de negocio 2026-12-09, tabla 2): fiscal format checks, sanctions/PEP matching against lists the company
// configures, collection wording and hiring wording. Nothing here talks to the network: a real list or a real tax
// authority is always behind an interface the company connects, and without one the answer is «sin verificar».
package finrules

import (
	"regexp"
	"strings"
	"unicode"

	"golang.org/x/text/runes"
	"golang.org/x/text/transform"
	"golang.org/x/text/unicode/norm"
)

// MXDisclaimer is shown next to every fiscal validation: it checks the shape of the data, nothing else.
const MXDisclaimer = "Validación de formato: no consulta al SAT ni confirma que el RFC exista ni que coincida con la constancia de situación fiscal."

// FiscalLevel says what a fiscal validation covers. There is only one level today.
const FiscalLevel = "format_only"

// MXFiscal is the fiscal data of the receiver of a CFDI 4.0.
type MXFiscal struct {
	RFC        string
	Name       string
	Regime     string // clave del régimen fiscal (c_RegimenFiscal), p. ej. 601
	PostalCode string // código postal del domicilio fiscal
	CFDIUse    string // optional, c_UsoCFDI (G03, S01…)
}

// FiscalResult is the answer of a format validation: Problems stop the invoice, Warnings do not.
type FiscalResult struct {
	Level      string `json:"level"`
	Valid      bool   `json:"valid"`
	PersonType string `json:"person_type,omitempty"` // moral | fisica | generico
	// Problems, Warnings and Disclaimer are the plain Spanish sentences (kept for agents, approvals and the audit);
	// the screens get Public(), which carries only the codes (ProblemCodes, WarningCodes, DisclaimerCode) so they can
	// write them in the language of the person.
	Problems       []string `json:"problems,omitempty"`
	Warnings       []string `json:"warnings,omitempty"`
	Disclaimer     string   `json:"disclaimer,omitempty"`
	ProblemCodes   []string `json:"problem_codes,omitempty"`
	WarningCodes   []string `json:"warning_codes,omitempty"`
	DisclaimerCode string   `json:"disclaimer_code,omitempty"`
}

var (
	rfcMoral  = regexp.MustCompile(`^[A-ZÑ&]{3}(\d{2})(\d{2})(\d{2})[A-Z0-9]{3}$`)
	rfcFisica = regexp.MustCompile(`^[A-ZÑ&]{4}(\d{2})(\d{2})(\d{2})[A-Z0-9]{3}$`)
	cpRe      = regexp.MustCompile(`^\d{5}$`)
	useRe     = regexp.MustCompile(`^(G0[1-3]|I0[1-8]|D(0[1-9]|10)|S01|CP01|CN01)$`)
)

// c_RegimenFiscal of CFDI 4.0, by who may use it.
var (
	regimeMoral = map[string]bool{"601": true, "603": true, "620": true, "622": true, "623": true, "624": true}
	regimeFis   = map[string]bool{"605": true, "606": true, "607": true, "608": true, "611": true, "612": true, "614": true, "615": true, "616": true, "621": true, "625": true}
	regimeBoth  = map[string]bool{"610": true, "626": true}
)

// societySuffix are the company types CFDI 4.0 asks to leave out of the receiver's name («sin régimen de capital»).
var societySuffix = regexp.MustCompile(`(?i)(\bS\.?\s?A\.?(\s?P\.?\s?I\.?)?(\s+de\s+C\.?\s?V\.?)?(\s+B)?\s*$|\bS\.?\s?de\s?R\.?\s?L\.?(\s+de\s+C\.?\s?V\.?)?\s*$|\bS\.?\s?A\.?\s?S\.?\s*$)`)

func validDate(yy, mm, dd string) bool {
	m, d := atoi(mm), atoi(dd)
	if m < 1 || m > 12 || d < 1 {
		return false
	}
	days := [...]int{31, 29, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31}[m-1]
	if m == 2 && d == 29 {
		return atoi(yy)%4 == 0 // two-digit year: the century is unknown, so only the 4-year rule is checked
	}
	if m == 2 {
		days = 28
	}
	return d <= days
}

func atoi(s string) int {
	n := 0
	for _, r := range s {
		n = n*10 + int(r-'0')
	}
	return n
}

// ValidateMX checks the fiscal data of a Mexican receiver at FORMAT level (it never queries the SAT): RFC shape and
// date, name present, regime in the catalog and compatible with the kind of person, postal code of five digits and
// the use of the CFDI compatible with the regime. Whoever uses it must show MXDisclaimer.
func ValidateMX(in MXFiscal) FiscalResult {
	res := FiscalResult{Level: FiscalLevel, Disclaimer: MXDisclaimer, DisclaimerCode: "mx_format_only"}
	bad := func(code, s string) {
		res.Problems = append(res.Problems, s)
		res.ProblemCodes = append(res.ProblemCodes, code)
	}
	rfc := strings.ToUpper(strings.ReplaceAll(strings.TrimSpace(in.RFC), " ", ""))
	name := strings.TrimSpace(in.Name)
	regime := strings.TrimSpace(in.Regime)
	cp := strings.TrimSpace(in.PostalCode)

	switch {
	case rfc == "":
		bad("rfc_missing", "Falta el RFC.")
	case rfc == "XAXX010101000" || rfc == "XEXX010101000":
		res.PersonType = "generico"
	default:
		const dateMsg = "El RFC tiene una fecha que no existe: revisa los seis números después de las letras."
		if m := rfcMoral.FindStringSubmatch(rfc); m != nil && len(rfc) == 12 {
			res.PersonType = "moral"
			if !validDate(m[1], m[2], m[3]) {
				bad("rfc_date", dateMsg)
			}
		} else if m := rfcFisica.FindStringSubmatch(rfc); m != nil && len(rfc) == 13 {
			res.PersonType = "fisica"
			if !validDate(m[1], m[2], m[3]) {
				bad("rfc_date", dateMsg)
			}
		} else {
			bad("rfc_format", "El RFC no tiene el formato correcto: 12 caracteres para una empresa y 13 para una persona.")
		}
	}

	if len([]rune(name)) < 2 {
		bad("name_missing", "Falta el nombre o razón social tal como aparece en la constancia de situación fiscal.")
	} else if societySuffix.MatchString(name) {
		res.WarningCodes = append(res.WarningCodes, "name_society")
		res.Warnings = append(res.Warnings, "En CFDI 4.0 el nombre del receptor va sin el régimen societario (S.A. de C.V., S. de R.L., S.A.S.…): usa el nombre exacto de la constancia.")
	}

	switch {
	case regime == "":
		bad("regime_missing", "Falta el régimen fiscal del cliente.")
	case !regimeMoral[regime] && !regimeFis[regime] && !regimeBoth[regime]:
		bad("regime_unknown", "El régimen fiscal no es una clave válida del catálogo del SAT.")
	default:
		switch {
		case res.PersonType == "moral" && regimeFis[regime]:
			bad("regime_not_moral", "El régimen fiscal corresponde a una persona física, pero el RFC es de una empresa.")
		case res.PersonType == "fisica" && regimeMoral[regime]:
			bad("regime_not_fisica", "El régimen fiscal corresponde a una empresa, pero el RFC es de una persona física.")
		case res.PersonType == "generico" && regime != "616":
			bad("regime_generic", "Un RFC genérico (público en general o extranjero) lleva el régimen 616, sin obligaciones fiscales.")
		}
	}

	if cp == "" {
		bad("postal_missing", "Falta el código postal del domicilio fiscal.")
	} else if !cpRe.MatchString(cp) || cp == "00000" {
		bad("postal_format", "El código postal del domicilio fiscal debe tener cinco números.")
	}

	if rfc == "XAXX010101000" && Fold(name) != "publico en general" {
		bad("name_generic", "Con el RFC genérico nacional el nombre es «PUBLICO EN GENERAL».")
	}

	if use := strings.ToUpper(strings.TrimSpace(in.CFDIUse)); use != "" {
		switch {
		case !useRe.MatchString(use):
			bad("use_unknown", "El uso del CFDI no es una clave válida del catálogo del SAT.")
		case regime == "616" && use != "S01":
			bad("use_616", "Con el régimen 616 el único uso del CFDI posible es S01, sin efectos fiscales.")
		}
	}
	res.Valid = len(res.Problems) == 0
	return res
}

// Fold lowercases, strips accents and collapses punctuation and spaces, so two spellings of one text compare equal.
func Fold(s string) string {
	t, _, err := transform.String(transform.Chain(norm.NFD, runes.Remove(runes.In(unicode.Mn)), norm.NFC), strings.ToLower(s))
	if err != nil {
		t = strings.ToLower(s)
	}
	var b strings.Builder
	space := true
	for _, r := range t {
		if unicode.IsLetter(r) || unicode.IsDigit(r) {
			b.WriteRune(r)
			space = false
		} else if !space {
			b.WriteByte(' ')
			space = true
		}
	}
	return strings.TrimSpace(b.String())
}

// Public is the result as the screens receive it: codes only, no Spanish sentences.
func (r FiscalResult) Public() FiscalResult {
	r.Problems, r.Warnings, r.Disclaimer = nil, nil, ""
	return r
}
