package sanitize

import (
	"unicode"
	"math/big"
	"regexp"
	"strings"
)

var (
	dniRe = regexp.MustCompile(`\b([XYZ]?)(\d{7,8})-?([A-Z])\b`)
)

const dniLetters = "TRWAGMYFPDXBNJZSQVHLCKE"

// DetectPII names the personal or banking data a text carries, validated to avoid false alarms: "iban" (mod 97),
// "dni" (Spanish DNI/NIE with its control letter) and "tax_id" (RFC-style). Empty = none. Used to force a human
// look before such data leaves the company in an outgoing action.
func DetectPII(text string) []string {
	var out []string
	add := func(k string) {
		for _, x := range out {
			if x == k {
				return
			}
		}
		out = append(out, k)
	}
	for _, m := range ibanRe.FindAllString(text, -1) {
		// the pattern may swallow the next word ("... 1332 hoy"): drop trailing chunks until it checks out
		for parts := strings.Fields(m); len(parts) > 0; parts = parts[:len(parts)-1] {
			if validIBAN(strings.Join(parts, "")) {
				add("iban")
				break
			}
		}
	}
	for _, m := range dniRe.FindAllStringSubmatch(strings.ToUpper(text), -1) {
		if validDNI(m[1], m[2], m[3]) {
			add("dni")
			break
		}
	}
	if taxIDRe.MatchString(text) {
		add("tax_id")
	}
	return out
}

func validIBAN(s string) bool {
	s = strings.ReplaceAll(s, " ", "")
	if len(s) < 15 || len(s) > 34 {
		return false
	}
	r := s[4:] + s[:4]
	var b strings.Builder
	for _, c := range r {
		switch {
		case c >= '0' && c <= '9':
			b.WriteRune(c)
		case c >= 'A' && c <= 'Z':
			b.WriteString(big.NewInt(int64(c - 'A' + 10)).String())
		default:
			return false
		}
	}
	n, ok := new(big.Int).SetString(b.String(), 10)
	return ok && new(big.Int).Mod(n, big.NewInt(97)).Int64() == 1
}

func validDNI(prefix, digits, letter string) bool {
	if prefix == "" && len(digits) != 8 || prefix != "" && len(digits) != 7 {
		return false
	}
	num := map[string]string{"": "", "X": "0", "Y": "1", "Z": "2"}[prefix] + digits
	n, ok := new(big.Int).SetString(num, 10)
	if !ok {
		return false
	}
	return string(dniLetters[new(big.Int).Mod(n, big.NewInt(23)).Int64()]) == letter
}

var (
	bracketRe       = regexp.MustCompile(`\[[^\[\]
]{2,60}\]`)
	placeholderWord = regexp.MustCompile(`(?i)\b(nombre|apellidos?|tel[eé]fono|celular|empresa|cargo|puesto|fecha|direcci[oó]n|correo|e-?mail|cliente|firma|opcional|insertar|completar|rellenar|name|phone|company|title|date|address|signature|insert)\b`)
)

// FindPlaceholders lists template gaps left in a text ("[Nombre del Gerente de Ventas]", "[NOMBRE]"): brackets with a
// placeholder word or written in capitals. Ordinary brackets ("[adjunta]", "[ref 2026-11]") are not gaps.
func FindPlaceholders(text string) []string {
	var out []string
	for _, m := range bracketRe.FindAllString(text, -1) {
		inner := strings.TrimSpace(m[1 : len(m)-1])
		letters, upper := 0, 0
		for _, r := range inner {
			if unicode.IsLetter(r) {
				letters++
				if unicode.IsUpper(r) {
					upper++
				}
			}
		}
		if placeholderWord.MatchString(inner) || (letters >= 3 && upper == letters) {
			out = append(out, m)
		}
	}
	return out
}
