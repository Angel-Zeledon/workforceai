package dlp

import (
	"strings"
	"unicode"

	"golang.org/x/text/unicode/norm"
)

// folded is a text brought to a plain form for the detectors, with the position every rune came from, so a finding on
// the plain form can be masked in the original text.
type folded struct {
	r    []rune // plain runes: ASCII where a lookalike was used, invisible characters dropped
	orig []int  // index in the original rune slice of each plain rune
	n    int    // rune count of the original
}

// confusable maps the letters that look like a Latin letter (Cyrillic and Greek ones, the usual way of slipping a
// number past a pattern) to the Latin letter. Digits of every script are mapped by their value in fold.
var confusable = map[rune]rune{
	// Cyrillic
	'а': 'a', 'в': 'b', 'е': 'e', 'ё': 'e', 'к': 'k', 'м': 'm', 'н': 'h', 'о': 'o', 'р': 'p', 'с': 'c', 'т': 't', 'у': 'y', 'х': 'x',
	'і': 'i', 'ї': 'i', 'ј': 'j', 'ѕ': 's', 'ԁ': 'd', 'ԛ': 'q', 'ԝ': 'w', 'ɡ': 'g',
	'А': 'A', 'В': 'B', 'Е': 'E', 'Ё': 'E', 'К': 'K', 'М': 'M', 'Н': 'H', 'О': 'O', 'Р': 'P', 'С': 'C', 'Т': 'T', 'У': 'Y', 'Х': 'X',
	'І': 'I', 'Ј': 'J', 'Ѕ': 'S', 'З': '3', 'Ч': '4',
	// Greek
	'α': 'a', 'β': 'b', 'ε': 'e', 'ι': 'i', 'κ': 'k', 'ν': 'v', 'ο': 'o', 'ρ': 'p', 'τ': 't', 'υ': 'u', 'χ': 'x', 'γ': 'y',
	'Α': 'A', 'Β': 'B', 'Ε': 'E', 'Ζ': 'Z', 'Η': 'H', 'Ι': 'I', 'Κ': 'K', 'Μ': 'M', 'Ν': 'N', 'Ο': 'O', 'Ρ': 'P', 'Τ': 'T', 'Υ': 'Y', 'Χ': 'X',
	// others that read as Latin
	'ı': 'i', 'ſ': 's', 'ℓ': 'l', 'Ⅰ': 'I', 'ⅼ': 'l', '−': '-', '–': '-', '—': '-', '‐': '-', '‑': '-', '‒': '-', '﹣': '-',
}

// digitValue is the value of a decimal digit of any script (Arabic-Indic, Devanagari, fullwidth...), -1 when r is not one.
func digitValue(r rune) int {
	if !unicode.Is(unicode.Nd, r) {
		return -1
	}
	if r >= '0' && r <= '9' {
		return int(r - '0')
	}
	first := r
	for i := 0; i < 60 && unicode.Is(unicode.Nd, first-1); i++ {
		first--
	}
	return int(r-first) % 10
}

// fold makes the plain form of s.
func fold(s string) folded {
	rs := []rune(s)
	f := folded{n: len(rs), r: make([]rune, 0, len(rs)), orig: make([]int, 0, len(rs))}
	for i, r := range rs {
		if r < 0x80 {
			f.r = append(f.r, r)
			f.orig = append(f.orig, i)
			continue
		}
		// zero-width, format and combining characters carry no letter: dropped (they are how a number is split)
		if unicode.In(r, unicode.Cf, unicode.Mn, unicode.Me, unicode.Mc, unicode.Co) || r == 0x00AD {
			continue
		}
		if d := digitValue(r); d >= 0 {
			f.r = append(f.r, rune('0'+d))
			f.orig = append(f.orig, i)
			continue
		}
		if c, ok := confusable[r]; ok {
			f.r = append(f.r, c)
			f.orig = append(f.orig, i)
			continue
		}
		// compatibility forms: fullwidth letters, ligatures, circled and mathematical alphanumerics, superscripts
		for _, x := range norm.NFKC.String(string(r)) {
			if c, ok := confusable[x]; ok {
				x = c
			}
			if unicode.In(x, unicode.Cf, unicode.Mn, unicode.Me) {
				continue
			}
			if d := digitValue(x); d >= 0 && x >= 0x80 {
				x = rune('0' + d)
			}
			f.r = append(f.r, x)
			f.orig = append(f.orig, i)
		}
	}
	return f
}

// span maps a range [a,b) of the plain runes to the range of the original runes it came from.
func (f folded) span(a, b int) (int, int) {
	if a < 0 {
		a = 0
	}
	if b > len(f.r) {
		b = len(f.r)
	}
	if a >= b || len(f.orig) == 0 {
		return 0, 0
	}
	return f.orig[a], f.orig[b-1] + 1
}

func (f folded) String() string { return string(f.r) }

// keyFold is the form keywords are compared in: plain, lower case, no accents.
func keyFold(s string) string {
	f := fold(s)
	var b strings.Builder
	for _, r := range norm.NFD.String(string(f.r)) {
		if unicode.Is(unicode.Mn, r) {
			continue
		}
		b.WriteRune(unicode.ToLower(r))
	}
	return b.String()
}
