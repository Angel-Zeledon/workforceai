package dlp

import (
	"math/big"
	"regexp"
	"strings"
	"unicode"
)

// Detector ids (what a rule lists). They mirror agent-runtime/app/pii.py (IBAN, CLABE, CURP, RFC, DNI/NIE, NSS) with the
// same validations (checksums, real dates, context words) so a rule does not shout at every long number, plus the
// bank card (Luhn), the e-mail address, credentials and the department's own reserved words.
const (
	DetIBAN     = "iban"
	DetCLABE    = "clabe"
	DetCard     = "card"
	DetCURP     = "curp"
	DetRFC      = "rfc"
	DetDNI      = "dni"
	DetNSS      = "nss"
	DetEmail    = "email"
	DetSecret   = "secret"
	DetKeywords = "keywords"
)

// Detectors is the closed list, in the order a screen shows it.
var Detectors = []string{DetIBAN, DetCLABE, DetCard, DetCURP, DetRFC, DetDNI, DetNSS, DetEmail, DetSecret, DetKeywords}

// ValidDetector reports whether id is one of them.
func ValidDetector(id string) bool {
	for _, d := range Detectors {
		if d == id {
			return true
		}
	}
	return false
}

// Label is the plain Spanish name used in explanations and in the marker that replaces a masked value.
func Label(det string) string {
	switch det {
	case DetIBAN:
		return "IBAN"
	case DetCLABE:
		return "CLABE"
	case DetCard:
		return "tarjeta bancaria"
	case DetCURP:
		return "CURP"
	case DetRFC:
		return "RFC"
	case DetDNI:
		return "DNI o NIE"
	case DetNSS:
		return "número de seguridad social"
	case DetEmail:
		return "correo electrónico"
	case DetSecret:
		return "clave o contraseña"
	case DetKeywords:
		return "palabra reservada"
	}
	return det
}

// hit is a finding in the plain runes of a text.
type hit struct {
	det  string
	a, b int
}

var (
	sep         = `[ \t\-]`
	sepW        = `[ \t\-]{0,3}` // "4111 - 1111 - 1111": up to three separator characters between two digits
	ibanRe      = regexp.MustCompile(`(?i)(?:^|[^A-Za-z0-9])([A-Za-z]{2}\d{2}(?:` + sep + `?[A-Za-z0-9]{4}){2,7}(?:` + sep + `?[A-Za-z0-9]{1,3})?)`)
	clabeRe     = regexp.MustCompile(`(?:^|[^A-Za-z0-9])(\d(?:` + sepW + `\d){17})(?:[^A-Za-z0-9]|$)`)
	cardRe      = regexp.MustCompile(`(?:^|[^A-Za-z0-9])(\d(?:` + sepW + `\d){12,18})(?:[^A-Za-z0-9]|$)`)
	curpStates  = `AS|BC|BS|CC|CL|CM|CS|CH|DF|DG|GT|GR|HG|JC|MC|MN|MS|NT|NL|OC|PL|QT|QR|SP|SL|SR|TC|TS|TL|VZ|YN|ZS|NE`
	curpRe      = regexp.MustCompile(`(?i)(?:^|[^A-Za-z0-9])([A-Z]{4}\d{6}[HMX](?:` + curpStates + `)[B-DF-HJ-NP-TV-Z]{3}[A-Z0-9]\d)(?:[^A-Za-z0-9]|$)`)
	rfcRe       = regexp.MustCompile(`(?i)(?:^|[^A-Za-z0-9])([A-ZÑ&]{3,4}\d{6}[A-Z0-9]{3})(?:[^A-Za-z0-9]|$)`)
	dniRe       = regexp.MustCompile(`(?i)(?:^|[^A-Za-z0-9])(\d{8}[ \-]?[A-Za-z])(?:[^A-Za-z0-9]|$)`)
	nieRe       = regexp.MustCompile(`(?i)(?:^|[^A-Za-z0-9])([XYZ][ \-]?\d{7}[ \-]?[A-Za-z])(?:[^A-Za-z0-9]|$)`)
	ctxGap      = `[ \t]*(?:(?:es|is|fue|was)\b)?[ \t]*[:=#.\-]*[ \t]*(?:n[uú]m(?:ero)?\.?|no\.?|n[°º])?[ \t]*[:=#.\-]*[ \t]*`
	nssRe       = regexp.MustCompile(`(?i)(?:\bnss\b|\bimss\b|n[uú]mero de seguridad social|seguro social|social security(?: number)?|\bssn\b|afiliaci[oó]n)` + ctxGap + `(\d(?:[ \-]?\d){10})(?:[^A-Za-z0-9]|$)`)
	emailLoose  = regexp.MustCompile(`[A-Za-z0-9%+\-]+(?:[ \t]*\.[ \t]*[A-Za-z0-9%+\-]+)*[ \t]*@[ \t]*[A-Za-z0-9\-]+(?:[ \t]*\.[ \t]*[A-Za-z0-9\-]+)*[ \t]*\.[ \t]*[A-Za-z]{2,}`)
	emailRe     = regexp.MustCompile(`[A-Za-z0-9._%+\-]+@[A-Za-z0-9\-]+(?:\.[A-Za-z0-9\-]+)*\.[A-Za-z]{2,}`)
	emailAtRe   = regexp.MustCompile(`(?i)[A-Za-z0-9._%+\-]+[ \t]*[\(\[\{][ \t]*(?:at|arroba)[ \t]*[\)\]\}][ \t]*[A-Za-z0-9\-]+(?:[ \t]*[\(\[\{]?[ \t]*(?:dot|punto)[ \t]*[\)\]\}]?[ \t]*[A-Za-z0-9\-]+)+`)
	ibanLen     = map[string]int{"ES": 24, "DE": 22, "FR": 27, "IT": 27, "PT": 25, "GB": 22, "NL": 18, "BE": 16, "CH": 21, "AT": 20, "IE": 22, "LU": 20, "PL": 28, "SE": 24, "NO": 15, "DK": 18, "FI": 18, "GR": 27, "CZ": 24, "RO": 24, "HU": 28, "SK": 24, "BR": 29, "CR": 22, "DO": 28, "GT": 28, "SV": 28, "AE": 23, "SA": 24, "TR": 26}
	dniLetters  = "TRWAGMYFPDXBNJZSQVHLCKE"
	nonAlnumRun = regexp.MustCompile(`[^A-Za-z0-9]+`)
)

// byteRunes maps a byte offset of s to its rune offset.
func byteRunes(s string) []int {
	m := make([]int, len(s)+1)
	n := 0
	for i := range s {
		m[i] = n
		n++
	}
	m[len(s)] = n
	// continuation bytes point to the rune they belong to
	for i := len(s) - 1; i >= 0; i-- {
		if m[i] == 0 && i > 0 && (s[i]&0xC0) == 0x80 {
			m[i] = m[i+1]
		}
	}
	return m
}

func alnum(s string) string {
	var b strings.Builder
	for _, r := range s {
		if (r >= '0' && r <= '9') || (r >= 'A' && r <= 'Z') || (r >= 'a' && r <= 'z') {
			b.WriteRune(unicode.ToUpper(r))
		}
	}
	return b.String()
}

func digitsOf(s string) string {
	var b strings.Builder
	for _, r := range s {
		if r >= '0' && r <= '9' {
			b.WriteRune(r)
		}
	}
	return b.String()
}

func ibanOK(v string) bool {
	v = alnum(v)
	if len(v) < 15 || len(v) > 34 || !(v[0] >= 'A' && v[0] <= 'Z' && v[1] >= 'A' && v[1] <= 'Z') || !(v[2] >= '0' && v[2] <= '9' && v[3] >= '0' && v[3] <= '9') {
		return false
	}
	if want, ok := ibanLen[v[:2]]; ok && len(v) != want {
		return false
	}
	r := v[4:] + v[:4]
	var b strings.Builder
	for _, c := range r {
		switch {
		case c >= '0' && c <= '9':
			b.WriteRune(c)
		case c >= 'A' && c <= 'Z':
			b.WriteString(new(big.Int).SetInt64(int64(c - 'A' + 10)).String())
		default:
			return false
		}
	}
	n, ok := new(big.Int).SetString(b.String(), 10)
	return ok && new(big.Int).Mod(n, big.NewInt(97)).Int64() == 1
}

func clabeOK(raw string) bool {
	d := digitsOf(raw)
	if len(d) != 18 || d[:3] == "000" {
		return false
	}
	w := [3]int{3, 7, 1}
	t := 0
	for i := 0; i < 17; i++ {
		t += (int(d[i]-'0') * w[i%3]) % 10
	}
	return (10-t%10)%10 == int(d[17]-'0')
}

func luhnOK(d string) bool {
	sum, alt := 0, false
	for i := len(d) - 1; i >= 0; i-- {
		n := int(d[i] - '0')
		if alt {
			n *= 2
			if n > 9 {
				n -= 9
			}
		}
		sum += n
		alt = !alt
	}
	return sum%10 == 0
}

// cardOK: Luhn plus the leading digits of the networks in use (a random long number passes Luhn one time in ten).
func cardOK(raw string) bool {
	d := digitsOf(raw)
	if len(d) < 13 || len(d) > 19 || !luhnOK(d) {
		return false
	}
	switch d[0] {
	case '3', '4', '5', '6':
		return true
	case '2': // Mastercard 2221-2720
		return len(d) == 16
	}
	return false
}

func validDate(yy, mm, dd string) bool {
	m, d := atoi(mm), atoi(dd)
	if m < 1 || m > 12 || d < 1 {
		return false
	}
	days := [...]int{0, 31, 29, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31}
	return d <= days[m]
}

func atoi(s string) int {
	n := 0
	for _, r := range s {
		if r < '0' || r > '9' {
			return -1
		}
		n = n*10 + int(r-'0')
	}
	return n
}

func curpOK(raw string) bool {
	v := strings.ToUpper(raw)
	return len(v) == 18 && validDate(v[4:6], v[6:8], v[8:10])
}

func rfcOK(raw string) bool {
	v := strings.ToUpper(alnum(raw))
	head := 3
	if len(v) == 13 {
		head = 4
	}
	if len(v) != head+9 {
		return false
	}
	for _, r := range v[:head] {
		if r < 'A' || r > 'Z' {
			return false
		}
	}
	return validDate(v[head:head+2], v[head+2:head+4], v[head+4:head+6])
}

func dniOK(raw string) bool {
	v := alnum(raw)
	return len(v) == 9 && atoi(v[:8]) >= 0 && dniLetters[atoi(v[:8])%23] == v[8]
}

func nieOK(raw string) bool {
	v := alnum(raw)
	if len(v) != 9 || (v[0] != 'X' && v[0] != 'Y' && v[0] != 'Z') || atoi(v[1:8]) < 0 {
		return false
	}
	n := strings.IndexByte("XYZ", v[0])*10000000 + atoi(v[1:8])
	return dniLetters[n%23] == v[8]
}

func nssOK(raw string) bool {
	d := digitsOf(raw)
	if len(d) != 11 {
		return false
	}
	t := 0
	for i := 0; i < 10; i++ {
		n := int(d[i]-'0') * (1 + i%2)
		if n > 9 {
			n -= 9
		}
		t += n
	}
	return (10-t%10)%10 == int(d[10]-'0')
}

// group runs a regex whose group 1 is the value and reports the values `ok` accepts, with their rune range.
func group(re *regexp.Regexp, s string, br []int, det string, ok func(string) bool, afterSepDigit bool) []hit {
	var out []hit
	for _, m := range re.FindAllStringSubmatchIndex(s, -1) {
		a, b := m[2], m[3]
		if a < 0 || !ok(s[a:b]) {
			continue
		}
		if afterSepDigit && sepThenDigit(s, a, b) {
			continue // the number is part of a longer one written in groups
		}
		out = append(out, hit{det, br[a], br[b]})
	}
	return out
}

// sepThenDigit: the match is glued to another digit through one separator (before or after).
func sepThenDigit(s string, a, b int) bool {
	if a >= 2 && (s[a-1] == ' ' || s[a-1] == '-' || s[a-1] == '\t') && s[a-2] >= '0' && s[a-2] <= '9' {
		return true
	}
	if b+1 < len(s) && (s[b] == ' ' || s[b] == '-' || s[b] == '\t') && s[b+1] >= '0' && s[b+1] <= '9' {
		return true
	}
	return false
}

// direct finds the identifiers written the usual way (groups of digits, spaces or hyphens).
func direct(plain string, want map[string]bool) []hit {
	br := byteRunes(plain)
	var out []hit
	if want[DetIBAN] {
		for _, m := range ibanRe.FindAllStringSubmatchIndex(plain, -1) {
			a, span := m[2], plain[m[2]:m[3]]
			// the pattern may swallow the next word: the longest prefix that IS a valid IBAN wins
			for end := len(span); end >= 15; end-- {
				if ibanOK(span[:end]) {
					for end > 0 && !isAlnumRune(rune(span[end-1])) {
						end-- // never take the space that follows
					}
					out = append(out, hit{DetIBAN, br[a], br[a+end]})
					break
				}
			}
		}
	}
	if want[DetCLABE] {
		out = append(out, group(clabeRe, plain, br, DetCLABE, clabeOK, true)...)
	}
	if want[DetCard] {
		out = append(out, group(cardRe, plain, br, DetCard, cardOK, true)...)
	}
	if want[DetCURP] {
		out = append(out, group(curpRe, plain, br, DetCURP, curpOK, false)...)
	}
	if want[DetRFC] {
		out = append(out, group(rfcRe, plain, br, DetRFC, rfcOK, false)...)
	}
	if want[DetDNI] {
		out = append(out, group(dniRe, plain, br, DetDNI, dniOK, false)...)
		out = append(out, group(nieRe, plain, br, DetDNI, nieOK, false)...)
	}
	if want[DetNSS] {
		out = append(out, group(nssRe, plain, br, DetNSS, nssOK, true)...)
	}
	if want[DetEmail] {
		for _, m := range emailRe.FindAllStringIndex(plain, -1) {
			out = append(out, hit{DetEmail, br[m[0]], br[m[1]]})
		}
		for _, m := range emailLoose.FindAllStringIndex(plain, -1) {
			out = append(out, hit{DetEmail, br[m[0]], br[m[1]]})
		}
		for _, m := range emailAtRe.FindAllStringIndex(plain, -1) {
			out = append(out, hit{DetEmail, br[m[0]], br[m[1]]})
		}
	}
	return out
}

// token is a run of letters and digits of the plain text.
type token struct{ a, b int } // rune range

func tokens(r []rune) []token {
	var out []token
	i := 0
	for i < len(r) {
		if isAlnumRune(r[i]) {
			j := i
			for j < len(r) && isAlnumRune(r[j]) {
				j++
			}
			out = append(out, token{i, j})
			i = j
			continue
		}
		i++
	}
	return out
}

func isAlnumRune(r rune) bool {
	return (r >= '0' && r <= '9') || (r >= 'A' && r <= 'Z') || (r >= 'a' && r <= 'z')
}

// loose finds the identifiers somebody spread out to slip past the patterns: one character per word ("E S 9 1 ..."),
// dots, slashes or any other separator between every group. It looks at runs of short tokens only (a long word ends the
// run), joins them, and applies the same validations with the run as the boundary. A run is at least four tokens of up
// to four characters (normal grouping is caught by direct) and a single-character run of eight or more is also tried for
// the identifiers that have no checksum (RFC).
func loose(plain string, want map[string]bool) []hit {
	r := []rune(plain)
	toks := tokens(r)
	var out []hit
	for i := 0; i < len(toks); {
		if toks[i].b-toks[i].a > 4 {
			i++
			continue
		}
		j := i
		for j < len(toks) && toks[j].b-toks[j].a <= 4 && (j == i || gapOK(r, toks[j-1].b, toks[j].a)) {
			j++
		}
		if j-i >= 4 {
			out = append(out, looseRun(r, toks[i:j], want)...)
		}
		i = max(j, i+1)
	}
	return out
}

// gapOK: only separators (no letters or digits) between two tokens, and not a whole line break or a long gap.
func gapOK(r []rune, a, b int) bool {
	if b-a > 3 {
		return false
	}
	for _, c := range r[a:b] {
		if c == '\n' || c == '\r' {
			return false
		}
	}
	return true
}

func looseRun(r []rune, run []token, want map[string]bool) []hit {
	var joined []rune
	var owner []int // token index of each joined rune
	for k, t := range run {
		for _, c := range r[t.a:t.b] {
			joined = append(joined, unicode.ToUpper(c))
			owner = append(owner, k)
		}
	}
	js := string(joined)
	rng := func(a, b int) (int, int) { return run[owner[a]].a, run[owner[b-1]].b }
	var out []hit
	add := func(det string, a, b int) {
		x, y := rng(a, b)
		out = append(out, hit{det, x, y})
	}
	// every window must start and end on a token edge, otherwise "pay to ES91..." drags the words in front of it
	edge := make([]bool, len(joined)+1)
	for k := range run {
		for p := 0; p < len(owner); p++ {
			if owner[p] == k {
				edge[p] = true
				break
			}
		}
	}
	edge[len(joined)] = true
	if want[DetIBAN] {
		for a := 0; a+15 <= len(js); a++ {
			if !edge[a] || !(js[a] >= 'A' && js[a] <= 'Z') {
				continue
			}
			for l := min(34, len(js)-a); l >= 15; l-- {
				if edge[a+l] && ibanOK(js[a:a+l]) {
					add(DetIBAN, a, a+l)
					break
				}
			}
		}
	}
	if want[DetCLABE] || want[DetCard] {
		// a window of digits that starts and ends on a token edge and was spread over six tokens or more (normal grouping
		// is the business of direct)
		tokensIn := func(a, b int) int {
			n := 0
			for p := a; p < b; p++ {
				if edge[p] {
					n++
				}
			}
			return n
		}
		for a := 0; a < len(js); a++ {
			if !edge[a] || js[a] < '0' || js[a] > '9' {
				continue
			}
			for _, l := range []int{18, 19, 16, 15, 14, 13} {
				b := a + l
				if b > len(js) || !edge[b] || tokensIn(a, b) < 6 || strings.Trim(js[a:b], "0123456789") != "" {
					continue
				}
				if l == 18 && want[DetCLABE] && clabeOK(js[a:b]) {
					add(DetCLABE, a, b)
				} else if want[DetCard] && cardOK(js[a:b]) {
					add(DetCard, a, b)
				}
			}
		}
	}
	if want[DetCURP] {
		for a := 0; a+18 <= len(js); a++ {
			if edge[a] && edge[a+18] && curpRe.MatchString(" "+js[a:a+18]+" ") && curpOK(js[a:a+18]) {
				add(DetCURP, a, a+18)
			}
		}
	}
	// the identifiers with no checksum are accepted only when the whole run is one character per token
	single := len(run) >= 8
	for _, t := range run {
		if t.b-t.a != 1 {
			single = false
		}
	}
	if single {
		if want[DetRFC] && rfcRe.MatchString(" "+js+" ") && rfcOK(js) {
			add(DetRFC, 0, len(js))
		}
		if want[DetDNI] && (dniOK(js) || nieOK(js)) {
			add(DetDNI, 0, len(js))
		}
	}
	return out
}
