// Package bankstmt reads bank statements in the formats finance teams really receive and returns one normalized
// statement: MT940 (SWIFT), CAMT.053 (ISO 20022 XML), Norma 43 / Cuaderno 43 (AEB, 80-column records) and the CSV or
// Excel files that banks' portals give, with a profile per bank and a column mapping the person can fix once and the
// system remembers per bank account.
//
// Convention for every amount: integer cents, POSITIVE = money in (abono, credit), NEGATIVE = money out (cargo, debit).
// Each statement is checked against itself: opening balance + movements = closing balance, and the check result is part
// of the statement (a statement that does not add up is still returned, with a warning, never silently "fixed").
//
// What is verified: the report (docs/auditoria-negocio/departamentos/finanzas-y-compras.md, section 5) verified that
// MT940 and CAMT.053 exist at banks, and that Norma 43 is a sequence of 80-byte records with up to 5 complementary
// concept records. The field positions of Norma 43 and the CAMT/MT940 tags below follow the public standards as known
// to the author and were NOT checked against an official copy in this round; the bank CSV profiles were NOT verified
// (the report found no public layout except a positional Banorte file). They are marked as such, and the column mapping
// fallback exists exactly for that.
package bankstmt

import (
	"errors"
	"fmt"

	"aiworkforce/backend/internal/fincents"
)

// Format names.
const (
	FormatMT940   = "mt940"
	FormatCAMT053 = "camt053"
	FormatN43     = "norma43"
	FormatCSV     = "csv"
)

// Limits.
const (
	MaxEntries = 200_000
	MaxBytes   = 64 << 20
)

// Entry is one movement. Amount is signed (positive = in).
type Entry struct {
	Date         string // yyyy-mm-dd (booking/operation date)
	ValueDate    string // yyyy-mm-dd, may be empty
	Amount       int64
	Reference    string
	Description  string
	Counterparty string
	Source       string // where it came from: "línea 12", "fila 7", "Ntry 3"
	Balance      *int64 // balance after the movement when the file gives it
}

// Statement is one account's statement.
type Statement struct {
	Format      string
	Account     string
	Currency    string
	OpeningDate string
	ClosingDate string
	Opening     *int64
	Closing     *int64
	Entries     []Entry
	Warnings    []string
	// Reconciles is true when opening + sum(entries) == closing; Checked tells whether both balances were present.
	Checked    bool
	Reconciles bool
	// BankProfile is the CSV profile detected, "" for the structured formats; Verified tells whether its layout was
	// verified (never true for CSV profiles in this round).
	BankProfile string
	Verified    bool
}

// Errors.
var (
	ErrUnknownFormat = errors.New("bankstmt: the file is not MT940, CAMT.053, Norma 43, CSV or Excel")
	ErrEmpty         = errors.New("bankstmt: the file has no movements")
	ErrTooLarge      = errors.New("bankstmt: the file is too large")
)

// Sum of the movements, in cents.
func (s *Statement) Sum() int64 {
	var t int64
	for _, e := range s.Entries {
		t += e.Amount
	}
	return t
}

// Credits and debits (positive numbers) of the movements.
func (s *Statement) Credits() (n int, total int64) {
	for _, e := range s.Entries {
		if e.Amount > 0 {
			n++
			total += e.Amount
		}
	}
	return
}

// Debits is the count and the absolute total of the outgoing movements.
func (s *Statement) Debits() (n int, total int64) {
	for _, e := range s.Entries {
		if e.Amount < 0 {
			n++
			total -= e.Amount
		}
	}
	return
}

// Verify fills Checked/Reconciles and adds the warning when the statement does not add up.
func (s *Statement) Verify() {
	if s.Opening == nil || s.Closing == nil {
		s.Checked, s.Reconciles = false, false
		return
	}
	s.Checked = true
	got := *s.Opening + s.Sum()
	s.Reconciles = got == *s.Closing
	if !s.Reconciles {
		s.Warnings = append(s.Warnings, fmt.Sprintf("El extracto no cuadra: saldo inicial %s + movimientos %s = %s, pero el saldo final del archivo es %s (diferencia %s). No se corrigió nada: revisa si falta o sobra un movimiento o si los signos vienen invertidos.",
			fincents.Format(*s.Opening), fincents.Format(s.Sum()), fincents.Format(got), fincents.Format(*s.Closing), fincents.Format(*s.Closing-got)))
	}
}

func i64(v int64) *int64 { return &v }

// Detect names the structured format of data ("" when it is none of them: then it may be CSV or Excel).
func Detect(data []byte) string {
	head := data
	if len(head) > 4096 {
		head = head[:4096]
	}
	t := trimLeftSpace(string(head))
	switch {
	case hasPrefixFold(t, "<?xml"), hasPrefixFold(t, "<document"), hasPrefixFold(t, "<"):
		if containsFold(string(head), "BkToCstmrStmt") || containsFold(string(data[:min(len(data), 65536)]), "BkToCstmrStmt") {
			return FormatCAMT053
		}
		return ""
	case containsLine(t, ":20:") && (containsLine(t, ":25:") || containsLine(t, ":28C:") || containsLine(t, ":60F:") || containsLine(t, ":61:")):
		return FormatMT940
	case looksNorma43(t):
		return FormatN43
	case len(t) > 4 && (t[:4] == "{1:F" || t[:2] == "{1"):
		if containsLine(t, ":20:") || containsFold(t, ":61:") {
			return FormatMT940
		}
	}
	return ""
}

// ParseStructured reads MT940, CAMT.053 or Norma 43 (decided from the content, not from the file name).
func ParseStructured(data []byte) ([]Statement, error) {
	if len(data) > MaxBytes {
		return nil, ErrTooLarge
	}
	var sts []Statement
	var err error
	switch Detect(data) {
	case FormatMT940:
		sts, err = ParseMT940(data)
	case FormatCAMT053:
		sts, err = ParseCAMT053(data)
	case FormatN43:
		sts, err = ParseN43(data)
	default:
		return nil, ErrUnknownFormat
	}
	if err != nil {
		return nil, err
	}
	total := 0
	for i := range sts {
		sts[i].Verify()
		total += len(sts[i].Entries)
	}
	if total == 0 {
		return sts, ErrEmpty
	}
	return sts, nil
}
