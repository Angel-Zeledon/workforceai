package academy

import (
	"bytes"
	"encoding/csv"
	"strconv"
	"strings"
)

// TeamCSV renders Mi equipo as CSV: UTF-8 with a BOM (so Excel reads the accents), comma separated, headers in
// Spanish. Cells that a spreadsheet could take for a formula are prefixed with an apostrophe.
func TeamCSV(rows []TeamRow) []byte {
	var buf bytes.Buffer
	buf.WriteString("\xEF\xBB\xBF")
	w := csv.NewWriter(&buf)
	_ = w.Write([]string{"Nombre", "Correo", "Departamentos", "Unidades empleado", "Unidades líder", "Unidades dirección", "Certificaciones", "Último intento"})
	state := map[string]string{"open": "en curso", "passed": "aprobado", "failed": "suspendido"}
	for _, r := range rows {
		var certs []string
		for _, c := range r.Certs {
			t := c.Cert
			if ct, ok := CertByID(c.Cert); ok {
				t = ct.Title
			}
			certs = append(certs, t+" ("+c.IssuedAt.Format("2006-01-02")+", "+c.Code+")")
		}
		last := ""
		if a := r.LastAttempt; a != nil {
			t := a.Cert
			if ct, ok := CertByID(a.Cert); ok {
				t = ct.Title
			}
			last = t + ", " + a.At.Format("2006-01-02") + ", " + state[a.Status]
			if a.Score != nil {
				last += ", " + strconv.Itoa(*a.Score) + "/" + strconv.Itoa(ExamQuestions)
			}
		}
		_ = w.Write([]string{safeCell(r.Name), safeCell(r.Email), safeCell(strings.Join(r.Offices, "; ")),
			strconv.Itoa(r.Progress["empleado"]), strconv.Itoa(r.Progress["lider"]), strconv.Itoa(r.Progress["direccion"]),
			safeCell(strings.Join(certs, "; ")), safeCell(last)})
	}
	w.Flush()
	return buf.Bytes()
}

// writeCSV renders rows as UTF-8 with a BOM (Excel reads the accents), comma separated.
func writeCSV(rows [][]string) []byte {
	var buf bytes.Buffer
	buf.WriteString("\xEF\xBB\xBF")
	w := csv.NewWriter(&buf)
	_ = w.WriteAll(rows)
	return buf.Bytes()
}

func safeCell(s string) string {
	if s != "" && strings.ContainsRune("=+-@\t\r", rune(s[0])) {
		return "'" + s
	}
	return s
}
