package bankstmt

import (
	"fmt"
	"strings"

	"aiworkforce/backend/internal/fincents"
	"aiworkforce/backend/internal/safexml"
)

// ParseCAMT053 reads ISO 20022 camt.053 (BkToCstmrStmt/Stmt). Amounts take the sign of CdtDbtInd (CRDT +, DBIT -),
// flipped when the entry is a reversal (RvslInd true). Entries not booked (Sts other than BOOK, when given) are skipped
// with a warning. The parser refuses DOCTYPE and entities (internal/safexml).
func ParseCAMT053(data []byte) ([]Statement, error) {
	var out []Statement
	var st *Statement
	type bal struct {
		kind, ind, date string
		amt             int64
		ok              bool
	}
	var b *bal
	var en *Entry
	var entInd, entSts, entCcy string
	var entAmt int64
	var entAmtOK, entRev bool
	var rmt []string
	var cdtr, dbtr string
	n := 0
	err := safexml.Walk(data, safexml.Limits{MaxBytes: MaxBytes, MaxDepth: 40, MaxTokens: 5_000_000, MaxValue: 20_000, MaxAttrs: 32, MaxElement: 2_000_000}, func(e safexml.Event) error {
		switch e.Kind {
		case safexml.Start:
			switch e.Name {
			case "Stmt", "Rpt":
				out = append(out, Statement{Format: FormatCAMT053})
				st = &out[len(out)-1]
			case "Bal":
				b = &bal{}
			case "Ntry":
				n++
				en = &Entry{Source: fmt.Sprintf("movimiento %d", n)}
				entInd, entSts, entCcy, entAmt, entAmtOK, entRev, rmt, cdtr, dbtr = "", "", "", 0, false, false, nil, "", ""
			case "Amt":
				if st == nil {
					return nil
				}
				c := e.Attrs["Ccy"]
				if b != nil && e.Parent() == "Bal" {
					if st.Currency == "" {
						st.Currency = c
					}
				}
				if en != nil && e.Parent() == "Ntry" {
					entCcy = c
				}
			}
		case safexml.End:
			switch e.Name {
			case "Bal":
				if b != nil && st != nil && b.ok {
					v := b.amt
					if b.ind == "DBIT" {
						v = -v
					}
					switch b.kind {
					case "OPBD", "PRCD":
						if st.Opening == nil {
							st.Opening, st.OpeningDate = i64(v), b.date
						}
					case "CLBD", "CLAV":
						if st.Closing == nil || b.kind == "CLBD" {
							st.Closing, st.ClosingDate = i64(v), b.date
						}
					}
				}
				b = nil
			case "Ntry":
				if en != nil && st != nil {
					switch {
					case !entAmtOK || (entInd != "CRDT" && entInd != "DBIT"):
						st.Warnings = append(st.Warnings, fmt.Sprintf("%s: sin importe o sin indicador de abono/cargo; no se tomó.", en.Source))
					case entSts != "" && entSts != "BOOK":
						st.Warnings = append(st.Warnings, fmt.Sprintf("%s: está en estado %s (no contabilizado); no se tomó.", en.Source, entSts))
					case len(st.Entries) >= MaxEntries:
					default:
						v := entAmt
						if entInd == "DBIT" {
							v = -v
						}
						if entRev {
							v = -v
						}
						en.Amount = v
						if en.Description == "" {
							en.Description = collapse(strings.Join(rmt, " "))
						}
						if entInd == "DBIT" && !entRev || entInd == "CRDT" && entRev {
							en.Counterparty = cdtr
						} else {
							en.Counterparty = dbtr
						}
						if en.Date == "" {
							en.Date = en.ValueDate
						}
						if st.Currency != "" && entCcy != "" && entCcy != st.Currency {
							st.Warnings = append(st.Warnings, fmt.Sprintf("%s: moneda %s distinta de la de la cuenta (%s).", en.Source, entCcy, st.Currency))
						}
						st.Entries = append(st.Entries, *en)
					}
				}
				en = nil
			}
		case safexml.Text:
			if st == nil {
				return nil
			}
			name := e.Path[len(e.Path)-1]
			parent := ""
			if len(e.Path) > 1 {
				parent = e.Path[len(e.Path)-2]
			}
			has := func(a ...string) bool { return pathEnds(e.Path, a...) }
			switch {
			case b != nil:
				switch {
				case name == "Cd" && has("CdOrPrtry", "Cd") && b.kind == "":
					b.kind = e.Text
				case name == "Amt" && parent == "Bal":
					if v, ok := fincents.ParseXML(e.Text); ok {
						b.amt, b.ok = v, true
					}
				case name == "CdtDbtInd" && parent == "Bal":
					b.ind = e.Text
				case name == "Dt" && parent == "Dt":
					b.date = dateOnly(e.Text)
				case name == "DtTm" && parent == "Dt" && b.date == "":
					b.date = dateOnly(e.Text)
				}
			case en != nil:
				switch {
				case name == "Amt" && parent == "Ntry":
					if v, ok := fincents.ParseXML(e.Text); ok {
						entAmt, entAmtOK = v, true
					}
				case name == "CdtDbtInd" && parent == "Ntry":
					entInd = e.Text
				case name == "RvslInd":
					entRev = strings.EqualFold(e.Text, "true") || e.Text == "1"
				case name == "Sts" && parent == "Ntry", name == "Cd" && has("Sts", "Cd") && !e.In("NtryDtls"):
					entSts = e.Text
				case (name == "Dt" || name == "DtTm") && has("BookgDt", name):
					if en.Date == "" || name == "Dt" {
						en.Date = dateOnly(e.Text)
					}
				case (name == "Dt" || name == "DtTm") && has("ValDt", name):
					if en.ValueDate == "" || name == "Dt" {
						en.ValueDate = dateOnly(e.Text)
					}
				case name == "EndToEndId" && e.Text != "NOTPROVIDED":
					if en.Reference == "" {
						en.Reference = e.Text
					}
				case name == "AcctSvcrRef" && en.Reference == "":
					en.Reference = e.Text
				case name == "Ustrd" || name == "Ref" && has("Strd", "CdtrRefInf", "Ref"):
					rmt = append(rmt, e.Text)
				case name == "AddtlNtryInf" && en.Description == "":
					en.Description = collapse(e.Text)
				case name == "Nm" && e.In("RltdPties") && e.In("Cdtr") && cdtr == "":
					cdtr = e.Text
				case name == "Nm" && e.In("RltdPties") && e.In("Dbtr") && dbtr == "":
					dbtr = e.Text
				}
			default:
				switch {
				case name == "IBAN" && has("Acct", "Id", "IBAN") && st.Account == "":
					st.Account = e.Text
				case name == "Id" && has("Othr", "Id") && e.In("Acct") && st.Account == "":
					st.Account = e.Text
				case name == "Ccy" && parent == "Acct":
					st.Currency = e.Text
				}
			}
		}
		return nil
	})
	if err != nil {
		return nil, fmt.Errorf("camt.053: %w", err)
	}
	if len(out) == 0 {
		return nil, ErrEmpty
	}
	return out, nil
}

func dateOnly(s string) string {
	if len(s) >= 10 && s[4] == '-' && s[7] == '-' {
		return s[:10]
	}
	return s
}

// pathEnds reports whether the open elements end with these names, in order and adjacent.
func pathEnds(path []string, names ...string) bool {
	if len(names) > len(path) {
		return false
	}
	off := len(path) - len(names)
	for i, n := range names {
		if path[off+i] != n {
			return false
		}
	}
	return true
}
