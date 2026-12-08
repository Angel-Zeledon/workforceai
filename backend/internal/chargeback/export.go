package chargeback

import (
	"bytes"
	"encoding/csv"
	"encoding/json"
	"strconv"
)

// ExportRow is one line of the file the ERP imports.
type ExportRow struct {
	Period     string  `json:"period"`
	CostCentre string  `json:"cost_centre"`
	GLAccount  string  `json:"gl_account"`
	Department string  `json:"department"`
	Amount     float64 `json:"amount"`
	Currency   string  `json:"currency"`
}

// ExportColumns are the columns of the CSV, in order.
var ExportColumns = []string{"period", "cost_centre", "gl_account", "department", "amount", "currency"}

// Rows is one row per department with an amount (the departments of one cost centre stay apart; the ERP adds them up).
func (r Report) Rows() []ExportRow {
	out := []ExportRow{}
	for _, d := range r.Depts {
		if cents(d.Total) == 0 {
			continue
		}
		out = append(out, ExportRow{Period: r.Period, CostCentre: d.Centre, GLAccount: d.GLAccount, Department: d.Name, Amount: d.Total, Currency: r.Currency})
	}
	return out
}

// safeCell stops a spreadsheet from running a formula typed in a department name.
func safeCell(s string) string {
	if s != "" && (s[0] == '=' || s[0] == '+' || s[0] == '-' || s[0] == '@' || s[0] == '\t' || s[0] == '\r') {
		return "'" + s
	}
	return s
}

// CSV is the export for the ERP: a header and one row per department, amounts with a dot and two decimals.
func (r Report) CSV() ([]byte, error) {
	var buf bytes.Buffer
	w := csv.NewWriter(&buf)
	if err := w.Write(ExportColumns); err != nil {
		return nil, err
	}
	for _, x := range r.Rows() {
		if err := w.Write([]string{x.Period, safeCell(x.CostCentre), safeCell(x.GLAccount), safeCell(x.Department),
			strconv.FormatFloat(x.Amount, 'f', 2, 64), x.Currency}); err != nil {
			return nil, err
		}
	}
	w.Flush()
	return buf.Bytes(), w.Error()
}

// JSON is the same rows as a simple JSON document.
func (r Report) JSON() ([]byte, error) {
	doc := struct {
		Period   string      `json:"period"`
		Currency string      `json:"currency"`
		ClosedAt any         `json:"closed_at,omitempty"`
		Total    float64     `json:"total"`
		Rows     []ExportRow `json:"rows"`
	}{Period: r.Period, Currency: r.Currency, Total: r.Total, Rows: r.Rows()}
	if r.ClosedAt != nil {
		doc.ClosedAt = r.ClosedAt
	}
	return json.MarshalIndent(doc, "", "  ")
}
