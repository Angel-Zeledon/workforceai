package bankstmt

import (
	"fmt"
	"regexp"
	"strings"
)

var tagLine = regexp.MustCompile(`^:(\d{2}[A-Z]?):(.*)$`)

type tagBlock struct {
	tag  string
	body []string // first line after the tag, then continuation lines
	line int
}

// ParseMT940 reads SWIFT MT940 (and the daily MT942 layout, which has no closing balance). Sign rules for :61: C credit +,
// D debit -, RC reversal of a credit -, RD reversal of a debit +.
func ParseMT940(data []byte) ([]Statement, error) {
	lines := strings.Split(strings.ReplaceAll(text(data), "\r\n", "\n"), "\n")
	var blocks []tagBlock
	for i, raw := range lines {
		ln := strings.TrimRight(raw, " \r")
		if ln == "-" || strings.HasPrefix(ln, "{") || strings.HasPrefix(ln, "-}") || ln == "" {
			continue
		}
		if m := tagLine.FindStringSubmatch(ln); m != nil {
			blocks = append(blocks, tagBlock{tag: m[1], body: []string{m[2]}, line: i + 1})
		} else if len(blocks) > 0 {
			b := &blocks[len(blocks)-1]
			b.body = append(b.body, ln)
		}
	}
	var out []Statement
	var cur *Statement
	var lastEntry *Entry
	start := func() {
		out = append(out, Statement{Format: FormatMT940})
		cur = &out[len(out)-1]
		lastEntry = nil
	}
	for _, b := range blocks {
		if b.tag == "20" || cur == nil {
			start()
		}
		first := strings.TrimSpace(b.body[0])
		switch b.tag {
		case "25":
			cur.Account = first
		case "60F", "60M":
			bal, cur2, date, ok := mtBalance(first)
			if !ok {
				cur.Warnings = append(cur.Warnings, fmt.Sprintf("Línea %d: saldo inicial ilegible (%s).", b.line, clip(first, 40)))
				continue
			}
			cur.Opening, cur.Currency, cur.OpeningDate = i64(bal), cur2, date
		case "62F", "62M":
			bal, cur2, date, ok := mtBalance(first)
			if !ok {
				cur.Warnings = append(cur.Warnings, fmt.Sprintf("Línea %d: saldo final ilegible (%s).", b.line, clip(first, 40)))
				continue
			}
			cur.Closing, cur.ClosingDate = i64(bal), date
			if cur.Currency == "" {
				cur.Currency = cur2
			}
		case "61":
			e, ok, why := mtEntry(first, b.body[1:])
			e.Source = fmt.Sprintf("línea %d", b.line)
			if !ok {
				cur.Warnings = append(cur.Warnings, fmt.Sprintf("Línea %d: movimiento ilegible (%s): %s.", b.line, clip(first, 40), why))
				lastEntry = nil
				continue
			}
			if len(cur.Entries) >= MaxEntries {
				cur.Warnings = append(cur.Warnings, "Se cortó en el máximo de movimientos.")
				continue
			}
			cur.Entries = append(cur.Entries, e)
			lastEntry = &cur.Entries[len(cur.Entries)-1]
		case "86":
			if lastEntry != nil && lastEntry.Description == "" {
				d, cp := mtInfo(b.body)
				lastEntry.Description, lastEntry.Counterparty = d, cp
			}
		}
	}
	if len(out) == 0 {
		return nil, ErrEmpty
	}
	return out, nil
}

// mtBalance reads "C260101EUR1234,56".
func mtBalance(s string) (cents int64, cur, date string, ok bool) {
	if len(s) < 11 {
		return
	}
	sign := int64(1)
	switch s[0] {
	case 'C':
	case 'D':
		sign = -1
	default:
		return
	}
	d, dok := isoFromYYMMDD(s[1:7])
	if !dok {
		return
	}
	amt, aok := swiftAmount(s[10:])
	if !aok {
		return
	}
	return sign * amt, s[7:10], d, true
}

// mtEntry reads :61: "YYMMDD[MMDD]C|D|RC|RD[funds]amountN<type>ref[//bank ref]".
func mtEntry(s string, extra []string) (Entry, bool, string) {
	var e Entry
	if len(s) < 11 {
		return e, false, "demasiado corto"
	}
	val, ok := isoFromYYMMDD(s[:6])
	if !ok {
		return e, false, "fecha inválida"
	}
	e.ValueDate, e.Date = val, val
	p := 6
	if len(s) >= p+4 && isDigits(s[p:p+4]) { // entry date MMDD, in the year of the value date (or the next one at year end)
		y := val[:4]
		md := s[p : p+4]
		d, dok := isoFromYYMMDD(y[2:] + md)
		if !dok {
			return e, false, "fecha de registro inválida"
		}
		if d[5:7] == "01" && val[5:7] == "12" { // booked after the new year
			d, dok = isoFromYYMMDD(fmt.Sprintf("%02d%s", (atoi(y[2:])+1)%100, md))
			if !dok {
				return e, false, "fecha de registro inválida"
			}
		} else if d[5:7] == "12" && val[5:7] == "01" { // booked before the new year, valued after
			d, dok = isoFromYYMMDD(fmt.Sprintf("%02d%s", (atoi(y[2:])+99)%100, md))
			if !dok {
				return e, false, "fecha de registro inválida"
			}
		}
		e.Date = d
		p += 4
	}
	sign := int64(1)
	switch {
	case strings.HasPrefix(s[p:], "RC"):
		sign, p = -1, p+2
	case strings.HasPrefix(s[p:], "RD"):
		sign, p = 1, p+2
	case strings.HasPrefix(s[p:], "C"):
		sign, p = 1, p+1
	case strings.HasPrefix(s[p:], "D"):
		sign, p = -1, p+1
	default:
		return e, false, "no indica si es abono o cargo"
	}
	// optional third currency letter (funds code)
	if p < len(s) && s[p] >= 'A' && s[p] <= 'Z' {
		p++
	}
	q := p
	for q < len(s) && (s[q] >= '0' && s[q] <= '9' || s[q] == ',') {
		q++
	}
	amt, aok := swiftAmount(s[p:q])
	if !aok {
		return e, false, "importe inválido"
	}
	e.Amount = sign * amt
	rest := s[q:]
	if len(rest) >= 4 && rest[0] == 'N' {
		rest = rest[4:] // N + 3-letter transaction type
	}
	ref, bankRef, _ := strings.Cut(rest, "//")
	ref = strings.TrimSpace(ref)
	if ref == "NONREF" {
		ref = ""
	}
	e.Reference = ref
	if bankRef = strings.TrimSpace(bankRef); bankRef != "" && e.Reference == "" {
		e.Reference = bankRef
	}
	if len(extra) > 0 {
		e.Description = collapse(strings.Join(extra, " ")) // supplementary details of :61:, replaced by :86: when it exists
	}
	return e, true, ""
}

func atoi(s string) int {
	n := 0
	for _, r := range s {
		n = n*10 + int(r-'0')
	}
	return n
}

var swiftSub = regexp.MustCompile(`\?(\d{2})`)

// mtInfo turns :86: into a description and, for the German "?NN" structure, the counterparty name (?32 and ?33).
func mtInfo(body []string) (desc, counterparty string) {
	joined := strings.Join(body, "")
	if swiftSub.MatchString(joined) {
		parts := swiftSub.Split(joined, -1)
		codes := swiftSub.FindAllStringSubmatch(joined, -1)
		var name, text []string
		for i, c := range codes {
			v := strings.TrimSpace(parts[i+1])
			switch n := c[1]; {
			case n == "32" || n == "33":
				name = append(name, v)
			case n >= "20" && n <= "29" || n == "60" || n == "61" || n == "62" || n == "63":
				text = append(text, v)
			}
		}
		if len(text) == 0 {
			text = []string{strings.TrimSpace(parts[0])}
		}
		return collapse(strings.Join(text, " ")), collapse(strings.Join(name, " "))
	}
	return collapse(strings.Join(body, " ")), ""
}
