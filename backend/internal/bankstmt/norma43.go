package bankstmt

import (
	"fmt"
	"strings"
	"unicode/utf8"

	"aiworkforce/backend/internal/fincents"
)

// ParseN43 reads Norma 43 / Cuaderno 43 (AEB): 80-column records. Verified in the report: fixed 80-byte records and up
// to five complementary concept records. The positions used here (11 header, 22 movement, 23 complementary concept,
// 33 account end, 88 file end) follow the AEB layout as known to the author and have not been checked against the
// official document in this round: each statement carries a warning when a control total (33) does not match, and a
// short or long record is reported, never guessed.
//
// Debit/credit key: 1 = debe (money out, negative), 2 = haber (money in, positive).
func ParseN43(data []byte) ([]Statement, error) {
	raw := strings.Split(strings.ReplaceAll(text(data), "\r\n", "\n"), "\n")
	var out []Statement
	var cur *Statement
	var last *Entry
	var cntD, cntH int
	var totD, totH int64
	for i, ln := range raw {
		ln = strings.TrimRight(ln, "\r")
		if strings.TrimSpace(ln) == "" {
			continue
		}
		n := utf8.RuneCountInString(ln)
		rs := []rune(ln)
		if n < 80 {
			rs = append(rs, []rune(strings.Repeat(" ", 80-n))...)
			if n < 76 {
				if cur != nil {
					cur.Warnings = append(cur.Warnings, fmt.Sprintf("Línea %d: registro de %d posiciones (debe tener 80); se leyó con relleno.", i+1, n))
				}
			}
		} else if n > 80 {
			if cur != nil {
				cur.Warnings = append(cur.Warnings, fmt.Sprintf("Línea %d: registro de %d posiciones (debe tener 80); se ignoró lo que sobra.", i+1, n))
			}
			rs = rs[:80]
		}
		f := func(from, to int) string { return string(rs[from:to]) }
		switch f(0, 2) {
		case "11":
			out = append(out, Statement{Format: FormatN43})
			cur, last = &out[len(out)-1], nil
			cntD, cntH, totD, totH = 0, 0, 0, 0
			cur.Account = strings.TrimSpace(f(2, 6)) + "-" + strings.TrimSpace(f(6, 10)) + "-" + strings.TrimSpace(f(10, 20))
			cur.OpeningDate, _ = isoFromYYMMDD(f(20, 26))
			cur.ClosingDate, _ = isoFromYYMMDD(f(26, 32))
			if v, ok := n43Amount(f(32, 33), f(33, 47)); ok {
				cur.Opening = i64(v)
			} else {
				cur.Warnings = append(cur.Warnings, fmt.Sprintf("Línea %d: saldo inicial ilegible.", i+1))
			}
			cur.Currency = n43Currency(f(47, 50))
		case "22":
			if cur == nil {
				return nil, fmt.Errorf("%w: línea %d: movimiento antes de la cabecera de cuenta", ErrUnknownFormat, i+1)
			}
			v, ok := n43Amount(f(27, 28), f(28, 42))
			if !ok {
				cur.Warnings = append(cur.Warnings, fmt.Sprintf("Línea %d: movimiento con importe o clave ilegible; no se tomó.", i+1))
				last = nil
				continue
			}
			date, dok := isoFromYYMMDD(f(10, 16))
			val, _ := isoFromYYMMDD(f(16, 22))
			if !dok {
				cur.Warnings = append(cur.Warnings, fmt.Sprintf("Línea %d: fecha de operación inválida; no se tomó.", i+1))
				last = nil
				continue
			}
			if len(cur.Entries) >= MaxEntries {
				continue
			}
			ref := strings.TrimSpace(f(52, 64))
			if ref == "" || strings.Trim(ref, "0") == "" {
				ref = strings.TrimSpace(f(42, 52))
				if strings.Trim(ref, "0") == "" {
					ref = ""
				}
			}
			ref2 := strings.TrimSpace(f(64, 80))
			desc := "concepto " + f(22, 24) + "/" + f(24, 27)
			cur.Entries = append(cur.Entries, Entry{Date: date, ValueDate: val, Amount: v, Reference: ref, Description: desc, Counterparty: "", Source: fmt.Sprintf("línea %d", i+1)})
			last = &cur.Entries[len(cur.Entries)-1]
			if ref2 != "" {
				last.Description += " " + ref2
			}
			if v < 0 {
				cntD++
				totD -= v
			} else {
				cntH++
				totH += v
			}
		case "23":
			if last != nil {
				t := strings.TrimSpace(f(4, 42) + " " + f(42, 80))
				if t != "" {
					if strings.HasPrefix(last.Description, "concepto ") {
						last.Description = ""
					}
					last.Description = collapse(last.Description + " " + t)
				}
			}
		case "24":
			// currency equivalence: informative only
		case "33":
			if cur == nil {
				continue
			}
			nD, nDok := atoiSafe(f(20, 25))
			tD, tDok := fincents.ParseXML(centsText(f(25, 39)))
			nH, nHok := atoiSafe(f(39, 44))
			tH, tHok := fincents.ParseXML(centsText(f(44, 58)))
			if v, ok := n43Amount(f(58, 59), f(59, 73)); ok {
				cur.Closing = i64(v)
			} else {
				cur.Warnings = append(cur.Warnings, fmt.Sprintf("Línea %d: saldo final ilegible.", i+1))
			}
			if nDok && tDok && (nD != cntD || tD != totD) {
				cur.Warnings = append(cur.Warnings, fmt.Sprintf("El control de debe del archivo (%d apuntes, %s) no coincide con lo leído (%d, %s).", nD, fincents.Format(tD), cntD, fincents.Format(totD)))
			}
			if nHok && tHok && (nH != cntH || tH != totH) {
				cur.Warnings = append(cur.Warnings, fmt.Sprintf("El control de haber del archivo (%d apuntes, %s) no coincide con lo leído (%d, %s).", nH, fincents.Format(tH), cntH, fincents.Format(totH)))
			}
			last = nil
		case "88":
		default:
			if cur != nil {
				cur.Warnings = append(cur.Warnings, fmt.Sprintf("Línea %d: tipo de registro %q desconocido; se ignoró.", i+1, strings.TrimSpace(f(0, 2))))
			}
		}
	}
	if len(out) == 0 {
		return nil, ErrEmpty
	}
	return out, nil
}

// centsText makes "00000000012345" (14 digits, 2 implied decimals) into "123.45".
func centsText(s string) string {
	s = strings.TrimSpace(s)
	if !isDigits(s) || len(s) < 3 {
		return "x"
	}
	return s[:len(s)-2] + "." + s[len(s)-2:]
}

func n43Amount(key, digits string) (int64, bool) {
	v, ok := fincents.ParseXML(centsText(digits))
	if !ok {
		return 0, false
	}
	switch key {
	case "1":
		return -v, true
	case "2":
		return v, true
	}
	return 0, false
}

func atoiSafe(s string) (int, bool) {
	s = strings.TrimSpace(s)
	if !isDigits(s) {
		return 0, false
	}
	return atoi(s), true
}

// n43Currency maps the numeric ISO 4217 code used in the record to letters for the usual currencies.
func n43Currency(code string) string {
	switch strings.TrimSpace(code) {
	case "978":
		return "EUR"
	case "840":
		return "USD"
	case "826":
		return "GBP"
	case "484":
		return "MXN"
	case "":
		return ""
	}
	return "ISO " + strings.TrimSpace(code)
}
