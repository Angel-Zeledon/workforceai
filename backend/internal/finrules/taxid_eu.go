package finrules

import (
	"context"
	"regexp"
	"sort"
	"strings"
)

// Spanish tax identifiers (NIF of persons, NIE of foreigners, CIF of entities) and EU VAT numbers for VIES (F5 of the
// completeness audit). Like ValidateMX this checks the SHAPE and the control character: it does not ask the AEAT or
// VIES whether the number exists or who holds it. The answer says so («sin verificar») until the company connects a
// VIESChecker. Nothing here opens a network connection.

// TaxIDLevel and TaxIDDisclaimerCode: shown next to every answer.
const (
	TaxIDLevelFormat     = "format_only"
	TaxIDLevelVIES       = "vies"
	TaxIDDisclaimerCode  = "taxid_format_only"
	TaxIDStatusUnchecked = "sin_verificar"
)

// Kinds of Spanish identifier.
const (
	ESKindNIF = "nif" // DNI of a Spanish person (8 digits + letter), or K/L/M special NIF
	ESKindNIE = "nie" // X/Y/Z + 7 digits + letter
	ESKindCIF = "cif" // entity: letter + 7 digits + control
)

const dniLetters = "TRWAGMYFPDXBNJZSQVHLCKE"

// TaxIDResult is the answer of a tax-id validation. Problems are codes (taxid_*), never sentences.
type TaxIDResult struct {
	Country    string   `json:"country"`
	Number     string   `json:"number"` // normalised: upper case, no spaces or separators, no country prefix
	Kind       string   `json:"kind,omitempty"`
	Valid      bool     `json:"valid"`
	Level      string   `json:"level"`  // format_only | vies
	Status     string   `json:"status"` // sin_verificar | verified | not_found
	Problems   []string `json:"problems,omitempty"`
	Disclaimer string   `json:"disclaimer"`
	// Name and Address come back only from a VIES check; they are shown to compare with the supplier's file.
	Name    string `json:"name,omitempty"`
	Address string `json:"address,omitempty"`
}

var sepRe = regexp.MustCompile(`[\s.\-_/]`)

// NormalizeTaxID upper-cases and strips spaces and separators.
func NormalizeTaxID(s string) string {
	return strings.ToUpper(sepRe.ReplaceAllString(strings.TrimSpace(s), ""))
}

var (
	nifRe  = regexp.MustCompile(`^(\d{8})([A-Z])$`)
	nieRe  = regexp.MustCompile(`^([XYZ])(\d{7})([A-Z])$`)
	nifKLM = regexp.MustCompile(`^([KLM])(\d{7})([A-Z])$`)
	cifRe  = regexp.MustCompile(`^([ABCDEFGHJNPQRSUVW])(\d{7})([0-9A-J])$`)
)

func dniLetter(n int) byte { return dniLetters[n%23] }

func atoiDigits(s string) int {
	n := 0
	for _, r := range s {
		n = n*10 + int(r-'0')
	}
	return n
}

// ValidateES checks a Spanish NIF, NIE or CIF (with or without the «ES» prefix).
func ValidateES(raw string) TaxIDResult {
	id := NormalizeTaxID(raw)
	id = strings.TrimPrefix(id, "ES")
	r := TaxIDResult{Country: "ES", Number: id, Level: TaxIDLevelFormat, Status: TaxIDStatusUnchecked, Disclaimer: TaxIDDisclaimerCode}
	bad := func(code string) TaxIDResult {
		r.Valid = false
		r.Problems = append(r.Problems, code)
		return r
	}
	switch {
	case id == "":
		return bad("taxid_empty")
	case nifRe.MatchString(id):
		m := nifRe.FindStringSubmatch(id)
		r.Kind = ESKindNIF
		if dniLetter(atoiDigits(m[1])) != m[2][0] {
			return bad("taxid_check_char")
		}
	case nieRe.MatchString(id):
		m := nieRe.FindStringSubmatch(id)
		r.Kind = ESKindNIE
		n := atoiDigits(m[2]) + int(strings.IndexByte("XYZ", m[1][0]))*10_000_000
		if dniLetter(n) != m[3][0] {
			return bad("taxid_check_char")
		}
	case nifKLM.MatchString(id):
		m := nifKLM.FindStringSubmatch(id)
		r.Kind = ESKindNIF
		if dniLetter(atoiDigits(m[2])) != m[3][0] {
			return bad("taxid_check_char")
		}
	case cifRe.MatchString(id):
		m := cifRe.FindStringSubmatch(id)
		r.Kind = ESKindCIF
		digits := m[2]
		sumEven, sumOdd := 0, 0
		for i := 0; i < 7; i++ {
			d := int(digits[i] - '0')
			if i%2 == 0 { // 1st, 3rd, 5th, 7th digit: doubled, digits of the product added
				d *= 2
				sumOdd += d/10 + d%10
			} else {
				sumEven += d
			}
		}
		ctrl := (10 - (sumEven+sumOdd)%10) % 10
		digit, letter := byte('0'+ctrl), "JABCDEFGHI"[ctrl]
		got := m[3][0]
		switch strings.ContainsRune("PQRSNW", rune(m[1][0])) { // entities of the State, foreign, religious: letter
		case true:
			if got != letter {
				return bad("taxid_check_char")
			}
		default:
			if strings.ContainsRune("ABEH", rune(m[1][0])) { // companies and communities: digit
				if got != digit {
					return bad("taxid_check_char")
				}
			} else if got != digit && got != letter {
				return bad("taxid_check_char")
			}
		}
	default:
		return bad("taxid_shape")
	}
	r.Valid = true
	return r
}

// vatShape is the public shape of the VAT number of each member state (without the country prefix). ES is checked
// with ValidateES; the others only by shape, which is all that can be known without VIES.
var vatShape = map[string]*regexp.Regexp{
	"AT": regexp.MustCompile(`^U\d{8}$`),
	"BE": regexp.MustCompile(`^[01]\d{9}$`),
	"BG": regexp.MustCompile(`^\d{9,10}$`),
	"HR": regexp.MustCompile(`^\d{11}$`),
	"CY": regexp.MustCompile(`^\d{8}[A-Z]$`),
	"CZ": regexp.MustCompile(`^\d{8,10}$`),
	"DE": regexp.MustCompile(`^\d{9}$`),
	"DK": regexp.MustCompile(`^\d{8}$`),
	"EE": regexp.MustCompile(`^\d{9}$`),
	"EL": regexp.MustCompile(`^\d{9}$`),
	"FI": regexp.MustCompile(`^\d{8}$`),
	"FR": regexp.MustCompile(`^[0-9A-Z]{2}\d{9}$`),
	"HU": regexp.MustCompile(`^\d{8}$`),
	"IE": regexp.MustCompile(`^(\d{7}[A-Z]{1,2}|\d[A-Z+*]\d{5}[A-Z])$`),
	"IT": regexp.MustCompile(`^\d{11}$`),
	"LT": regexp.MustCompile(`^(\d{9}|\d{12})$`),
	"LU": regexp.MustCompile(`^\d{8}$`),
	"LV": regexp.MustCompile(`^\d{11}$`),
	"MT": regexp.MustCompile(`^\d{8}$`),
	"NL": regexp.MustCompile(`^\d{9}B\d{2}$`),
	"PL": regexp.MustCompile(`^\d{10}$`),
	"PT": regexp.MustCompile(`^\d{9}$`),
	"RO": regexp.MustCompile(`^\d{2,10}$`),
	"SE": regexp.MustCompile(`^\d{12}$`),
	"SI": regexp.MustCompile(`^\d{8}$`),
	"SK": regexp.MustCompile(`^\d{10}$`),
}

// VIESCountries lists the country codes whose VAT numbers have a shape rule here (plus ES).
func VIESCountries() []string {
	out := []string{"ES"}
	for k := range vatShape {
		out = append(out, k)
	}
	sort.Strings(out)
	return out
}

// VIESResult is what a VIES connector answers.
type VIESResult struct {
	Valid   bool
	Name    string
	Address string
}

// VIESChecker asks the VIES service (or the company's own mirror of it). It is OPTIONAL: nothing in the product opens
// that connection by itself. An error means «could not check», which is not «invalid».
type VIESChecker interface {
	Check(ctx context.Context, country, number string) (VIESResult, error)
}

// ValidateVAT checks the shape of an EU VAT number and, only when the company connected a VIESChecker, asks it. The
// country is taken from the prefix of the number or from `country` (ISO code; Greece is «EL» in VIES, «GR» is accepted).
func ValidateVAT(ctx context.Context, vies VIESChecker, country, raw string) TaxIDResult {
	id := NormalizeTaxID(raw)
	cc := strings.ToUpper(strings.TrimSpace(country))
	if len(id) >= 2 && regexp.MustCompile(`^[A-Z]{2}`).MatchString(id) {
		if p := id[:2]; vatShape[p] != nil || p == "ES" {
			if cc == "" || cc == p || (cc == "GR" && p == "EL") {
				cc, id = p, id[2:]
			}
		}
	}
	if cc == "GR" {
		cc = "EL"
	}
	r := TaxIDResult{Country: cc, Number: id, Level: TaxIDLevelFormat, Status: TaxIDStatusUnchecked, Disclaimer: TaxIDDisclaimerCode}
	if id == "" {
		r.Problems = []string{"taxid_empty"}
		return r
	}
	if cc == "ES" {
		es := ValidateES(id)
		r.Kind, r.Valid, r.Problems = es.Kind, es.Valid, es.Problems
	} else if re, ok := vatShape[cc]; ok {
		r.Valid = re.MatchString(id)
		if !r.Valid {
			r.Problems = []string{"taxid_shape"}
		}
	} else {
		r.Problems = []string{"taxid_country_unsupported"}
		return r
	}
	if !r.Valid || vies == nil {
		return r // a number with a wrong shape is not sent anywhere; without a connector the answer stays «sin verificar»
	}
	res, err := vies.Check(ctx, cc, id)
	if err != nil {
		r.Problems = append(r.Problems, "taxid_vies_unavailable") // could not check: still «sin verificar»
		return r
	}
	r.Level = TaxIDLevelVIES
	if res.Valid {
		r.Status, r.Name, r.Address = "verified", res.Name, res.Address
	} else {
		r.Status, r.Valid = "not_found", false
		r.Problems = append(r.Problems, "taxid_vies_not_found")
	}
	return r
}

// CheckTaxID validates the tax id of a supplier or client by its country at FORMAT level: the RFC of Mexico, the
// NIF/NIE/CIF of Spain and the VAT number of the other member states. A country without a rule answers «sin verificar»
// and no problem: the company can still keep the number, it only cannot be checked here.
func CheckTaxID(ctx context.Context, vies VIESChecker, country, raw string) TaxIDResult {
	cc := strings.ToUpper(strings.TrimSpace(country))
	id := NormalizeTaxID(raw)
	if cc == "MX" {
		r := TaxIDResult{Country: "MX", Number: id, Level: TaxIDLevelFormat, Status: TaxIDStatusUnchecked, Disclaimer: "mx_format_only"}
		res := ValidateMX(MXFiscal{RFC: id, Name: "x", Regime: "601", PostalCode: "00001"})
		for _, c := range res.ProblemCodes {
			if strings.HasPrefix(c, "rfc_") {
				r.Problems = append(r.Problems, c)
			}
		}
		r.Valid = len(r.Problems) == 0
		return r
	}
	if cc == "ES" || cc == "GR" || vatShape[cc] != nil || (len(id) > 2 && (vatShape[id[:2]] != nil || id[:2] == "ES")) {
		return ValidateVAT(ctx, vies, cc, raw)
	}
	return TaxIDResult{Country: cc, Number: id, Level: TaxIDLevelFormat, Status: TaxIDStatusUnchecked, Disclaimer: TaxIDDisclaimerCode}
}
