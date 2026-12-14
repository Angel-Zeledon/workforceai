// Package fincents does money arithmetic for the finance readers (CFDI, bank statements, reconciliation, journal
// entries) in integer cents. Nothing here uses float64 to add up: a number that reaches a spreadsheet was summed in integers.
package fincents

import (
	"strconv"
	"strings"
)

// MaxAbs bounds an amount (about 90 billion units) so sums of thousands of rows cannot overflow int64.
const MaxAbs = int64(9_000_000_000_000)

// ParseXML reads an amount written the XML way: optional sign, digits, optional ".digits" (any number of decimals).
// The result is in cents, rounded half away from zero (the usual rule for a fiscal amount). ok is false for anything else.
func ParseXML(s string) (int64, bool) {
	s = strings.TrimSpace(s)
	if s == "" {
		return 0, false
	}
	neg := false
	switch s[0] {
	case '-':
		neg, s = true, s[1:]
	case '+':
		s = s[1:]
	}
	ip, fp, _ := strings.Cut(s, ".")
	if ip == "" && fp == "" {
		return 0, false
	}
	if len(ip) > 13 || len(fp) > 12 {
		return 0, false
	}
	for _, r := range ip + fp {
		if r < '0' || r > '9' {
			return 0, false
		}
	}
	for len(fp) < 2 {
		fp += "0"
	}
	whole := int64(0)
	if ip != "" {
		w, err := strconv.ParseInt(ip, 10, 64)
		if err != nil {
			return 0, false
		}
		whole = w
	}
	c := whole*100 + int64(fp[0]-'0')*10 + int64(fp[1]-'0')
	if len(fp) > 2 && fp[2] >= '5' { // half away from zero on the absolute value
		c++
	}
	if c > MaxAbs {
		return 0, false
	}
	if neg {
		c = -c
	}
	return c, true
}

// ParseMicro reads an exchange rate or unit price with up to 6 decimals, as millionths (1.234567 -> 1234567).
func ParseMicro(s string) (int64, bool) {
	s = strings.TrimSpace(s)
	if s == "" || s[0] == '-' {
		return 0, false
	}
	ip, fp, _ := strings.Cut(strings.TrimPrefix(s, "+"), ".")
	if len(ip) > 9 || len(fp) > 12 || (ip == "" && fp == "") {
		return 0, false
	}
	for _, r := range ip + fp {
		if r < '0' || r > '9' {
			return 0, false
		}
	}
	for len(fp) < 6 {
		fp += "0"
	}
	whole := int64(0)
	if ip != "" {
		w, _ := strconv.ParseInt(ip, 10, 64)
		whole = w
	}
	frac, _ := strconv.ParseInt(fp[:6], 10, 64)
	m := whole*1_000_000 + frac
	if len(fp) > 6 && fp[6] >= '5' {
		m++
	}
	return m, true
}

// Mul multiplies cents by a rate in millionths and rounds half away from zero (foreign amount -> local amount).
func Mul(cents, rateMicro int64) int64 {
	neg := (cents < 0) != (rateMicro < 0)
	a, b := Abs(cents), Abs(rateMicro)
	// a*b can reach 9e12*1e15: split a to stay inside int64.
	hi, lo := a/1_000_000, a%1_000_000
	r := hi*b + (lo*b+500_000)/1_000_000
	if neg {
		return -r
	}
	return r
}

// Abs is the absolute value.
func Abs(x int64) int64 {
	if x < 0 {
		return -x
	}
	return x
}

// ParseLoose reads an amount as a person or a bank writes it: "1,234.56", "1.234,56", "$ 1 234,56", "(100.00)", "100.00-",
// "-100", "12,5". decimal is "." or "," when the layout is known; "" guesses from the last separator (a lone "1,234" is
// read as 1234, because a group of exactly three digits is the likelier reading). Result in cents, half away from zero.
func ParseLoose(s, decimal string) (int64, bool) {
	t := strings.TrimSpace(s)
	if t == "" {
		return 0, false
	}
	neg := false
	if strings.HasPrefix(t, "(") && strings.HasSuffix(t, ")") {
		neg, t = true, t[1:len(t)-1]
	}
	if strings.HasSuffix(t, "-") {
		neg, t = true, t[:len(t)-1]
	}
	if strings.HasPrefix(t, "-") {
		neg, t = !neg, t[1:]
	} else if strings.HasPrefix(t, "+") {
		t = t[1:]
	}
	var b strings.Builder
	for _, r := range t {
		switch {
		case r >= '0' && r <= '9', r == '.', r == ',':
			b.WriteRune(r)
		case r == ' ', r == ' ', r == '\'', r == '$', r == '€', r == '£', r == '’':
		default:
			return 0, false
		}
	}
	t = b.String()
	if t == "" {
		return 0, false
	}
	dec := decimal
	if dec == "" {
		li, lc := strings.LastIndex(t, "."), strings.LastIndex(t, ",")
		switch {
		case li >= 0 && lc >= 0:
			if li > lc {
				dec = "."
			} else {
				dec = ","
			}
		case li >= 0 || lc >= 0:
			sep, idx := ".", li
			if lc >= 0 {
				sep, idx = ",", lc
			}
			if strings.Count(t, sep) > 1 || len(t)-idx-1 == 3 {
				dec = "" // only grouping
			} else {
				dec = sep
			}
		}
	}
	group := "."
	if dec == "." {
		group = ","
	}
	if dec == "" {
		t = strings.NewReplacer(".", "", ",", "").Replace(t)
	} else {
		t = strings.ReplaceAll(t, group, "")
		if strings.Count(t, dec) > 1 {
			return 0, false
		}
		t = strings.Replace(t, dec, ".", 1)
	}
	c, ok := ParseXML(t)
	if !ok {
		return 0, false
	}
	if neg {
		c = -c
	}
	return c, true
}

// Format writes cents as "1234.56" (no grouping, "." decimal), the neutral form for import files.
func Format(c int64) string {
	sign := ""
	if c < 0 {
		sign, c = "-", -c
	}
	f := c % 100
	fs := strconv.FormatInt(f, 10)
	if f < 10 {
		fs = "0" + fs
	}
	return sign + strconv.FormatInt(c/100, 10) + "." + fs
}

// Float is the value for a spreadsheet cell. Cents up to MaxAbs are exact in a float64 (< 2^53) and the cell is
// shown with two decimals, so the displayed amount is exactly the integer sum.
func Float(c int64) float64 { return float64(c) / 100 }
