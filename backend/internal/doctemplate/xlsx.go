package doctemplate

import (
	"archive/zip"
	"bytes"
	"encoding/xml"
	"fmt"
	"io"
	"path"
	"regexp"
	"sort"
	"strings"
	"unicode/utf8"

	"github.com/xuri/excelize/v2"
)

// Excel templates. Analysis reads the structure (sheets, hidden and protected ones, merged cells, the header row of
// each table, what kind each column is, its formulas, the row of totals); Fill opens a copy of the template with
// excelize and writes only the cells the confirmed mapping names. Styles, number formats, column widths, merged cells,
// frozen panes and every formula the mapping does not name survive; new rows take the style and the formulas of the
// template's sample row, and the rows of the template are inserted or removed ABOVE its totals row so its SUMs follow.

var (
	reTotalLabel  = regexp.MustCompile(`(?i)^\s*(total(es)?|subtotal(es)?|suma(s)?|gran total|totals?|sum)\b`)
	rePlaceholder = regexp.MustCompile(`\{\{\s*([\p{L}0-9_.\- ]{1,60}?)\s*\}\}`)
)

func openWorkbook(data []byte) (*excelize.File, error) {
	f, err := excelize.OpenReader(bytes.NewReader(data), excelize.Options{UnzipSizeLimit: 200 << 20, UnzipXMLSizeLimit: 64 << 20})
	if err != nil {
		return nil, refuse("No se pudo leer el Excel: el archivo está dañado o protegido con contraseña.")
	}
	return f, nil
}

// sheetParts maps each sheet name to its part inside the package (workbook.xml and its relationships).
func sheetParts(data []byte) map[string]string {
	zr, err := zip.NewReader(bytes.NewReader(data), int64(len(data)))
	if err != nil {
		return nil
	}
	read := func(name string) []byte {
		for _, f := range zr.File {
			if f.Name == name {
				b, _ := readPart(f)
				return b
			}
		}
		return nil
	}
	var wb struct {
		Sheets []struct {
			Name string `xml:"name,attr"`
			RID  string `xml:"id,attr"`
		} `xml:"sheets>sheet"`
	}
	if xml.Unmarshal(read("xl/workbook.xml"), &wb) != nil {
		return nil
	}
	var rels struct {
		R []struct {
			ID     string `xml:"Id,attr"`
			Target string `xml:"Target,attr"`
		} `xml:"Relationship"`
	}
	if xml.Unmarshal(read("xl/_rels/workbook.xml.rels"), &rels) != nil {
		return nil
	}
	target := map[string]string{}
	for _, r := range rels.R {
		t := r.Target
		if strings.HasPrefix(t, "/") {
			t = strings.TrimPrefix(t, "/")
		} else {
			t = path.Join("xl", t)
		}
		target[r.ID] = t
	}
	out := map[string]string{}
	for _, s := range wb.Sheets {
		out[s.Name] = target[s.RID]
	}
	return out
}

// sheetFacts reads from a sheet's XML what excelize does not tell: whether it is protected and how many cells have a formula.
func sheetFacts(data []byte, part string) (protected bool, formulas int) {
	if part == "" {
		return false, 0
	}
	zr, err := zip.NewReader(bytes.NewReader(data), int64(len(data)))
	if err != nil {
		return false, 0
	}
	for _, f := range zr.File {
		if f.Name != part {
			continue
		}
		b, err := readPart(f)
		if err != nil {
			return false, 0
		}
		if i := bytes.Index(b, []byte("<sheetProtection")); i >= 0 {
			end := bytes.IndexByte(b[i:], '>')
			if end > 0 {
				tag := string(b[i : i+end])
				protected = !strings.Contains(tag, `sheet="0"`) && !strings.Contains(tag, `sheet="false"`)
			}
		}
		formulas = bytes.Count(b, []byte("<f>")) + bytes.Count(b, []byte("<f "))
		return protected, formulas
	}
	return false, 0
}

func analyzeXLSX(data []byte) (Analysis, error) {
	f, err := openWorkbook(data)
	if err != nil {
		return Analysis{}, err
	}
	defer f.Close()
	a := Analysis{Format: FormatXLSX}
	parts := sheetParts(data)
	names := f.GetSheetList()
	if len(names) == 0 {
		return Analysis{}, refuse("El Excel no tiene hojas.")
	}
	if len(names) > 40 {
		a.Warnings = append(a.Warnings, fmt.Sprintf("El libro tiene %d hojas; se revisaron las primeras 40.", len(names)))
		names = names[:40]
	}
	defined := map[string]string{} // cell -> defined name, for the single-cell names
	for _, d := range f.GetDefinedName() {
		if d.Scope != "Workbook" && d.Scope != "" || strings.HasPrefix(d.Name, "_") {
			continue
		}
		if sh, cell, ok := splitRef(d.RefersTo); ok {
			defined[sh+"!"+cell] = d.Name
		}
	}
	for _, n := range names {
		si := analyzeSheet(f, data, parts[n], n, defined)
		if si.Hidden {
			a.Warnings = append(a.Warnings, fmt.Sprintf("La hoja «%s» está oculta: no se llena salvo que la confirmes.", n))
		}
		if si.Protected {
			a.Warnings = append(a.Warnings, fmt.Sprintf("La hoja «%s» está protegida: solo se escribe en las celdas desbloqueadas.", n))
		}
		if si.Truncated {
			a.Warnings = append(a.Warnings, fmt.Sprintf("La hoja «%s» es muy grande: se revisó hasta la fila %d.", n, MaxScanRows))
		}
		if len(si.Merged) > 0 {
			a.Warnings = append(a.Warnings, fmt.Sprintf("La hoja «%s» tiene %d celdas combinadas: no se escribe en ellas salvo en su esquina.", n, len(si.Merged)))
		}
		if si.HeaderRow == 0 && !si.Hidden && len(si.Cells) == 0 {
			a.Warnings = append(a.Warnings, fmt.Sprintf("No se encontró una tabla con encabezados en la hoja «%s».", n))
		}
		a.Sheets = append(a.Sheets, si)
	}
	return a, nil
}

// splitRef reads 'Sheet 1'!$B$3 (a single cell).
func splitRef(ref string) (sheet, cell string, ok bool) {
	i := strings.LastIndex(ref, "!")
	if i < 0 {
		return "", "", false
	}
	sheet = strings.Trim(ref[:i], "'")
	cell = strings.ReplaceAll(ref[i+1:], "$", "")
	if _, _, err := excelize.CellNameToCoordinates(cell); err != nil {
		return "", "", false
	}
	return sheet, cell, true
}

type scanRow struct {
	n     int
	cells []string
}

func nonEmpty(cells []string) int {
	c := 0
	for _, s := range cells {
		if strings.TrimSpace(s) != "" {
			c++
		}
	}
	return c
}

func analyzeSheet(f *excelize.File, data []byte, part, name string, defined map[string]string) SheetInfo {
	si := SheetInfo{Name: name}
	if vis, err := f.GetSheetVisible(name); err == nil && !vis {
		si.Hidden = true
	}
	si.Protected, si.Formulas = sheetFacts(data, part)
	if mc, err := f.GetMergeCells(name, true); err == nil {
		for _, m := range mc {
			if len(si.Merged) >= 200 {
				break
			}
			si.Merged = append(si.Merged, m.GetStartAxis()+":"+m.GetEndAxis())
		}
	}
	rows, err := f.Rows(name)
	if err != nil {
		return si
	}
	defer rows.Close()
	var head []scanRow
	var tail []scanRow // the last rows with content, to find a totals row after the table
	var counts []int   // non-empty cells per row (index = row-1)
	r, lastNonEmpty := 0, 0
	for rows.Next() {
		r++
		if r > MaxScanRows {
			si.Truncated = true
			break
		}
		cols, err := rows.Columns()
		if err != nil {
			break
		}
		ne := nonEmpty(cols)
		counts = append(counts, ne)
		if ne > 0 {
			lastNonEmpty = r
			tail = append(tail, scanRow{r, cols})
			if len(tail) > 6 {
				tail = tail[1:]
			}
		}
		if r <= headerScanRows {
			head = append(head, scanRow{r, cols})
		}
	}
	hdr, firstData, lastData := findHeader(head), 0, 0
	if hdr > 0 {
		firstData, lastData = hdr+1, hdr
		for rr := hdr + 1; rr <= len(counts) && counts[rr-1] > 0; rr++ {
			lastData = rr
		}
	}
	si.Rows = lastNonEmpty
	if hdr > 0 {
		si.HeaderRow = hdr
		var headerCells []string
		for _, h := range head {
			if h.n == hdr {
				headerCells = h.cells
			}
		}
		si.FirstDataRow, si.LastDataRow = firstData, lastData
		// a row of totals: the last row of the table, or one just below it after an empty row
		if lastData > firstData && totalRowIn(f, name, lastData, len(headerCells)) {
			si.TotalRow, si.LastDataRow = lastData, lastData-1
		} else {
			for rr := lastData + 1; rr <= lastData+3 && rr <= si.Rows; rr++ {
				if totalRowIn(f, name, rr, len(headerCells)) {
					si.TotalRow = rr
					break
				}
			}
		}
		sample := si.LastDataRow
		if sample < si.FirstDataRow {
			sample = si.FirstDataRow
		}
		for i, h := range headerCells {
			h = strings.TrimSpace(h)
			if h == "" {
				continue
			}
			col, _ := excelize.ColumnNumberToName(i + 1)
			ci := ColumnInfo{Col: col, Header: h}
			ci.Kind, ci.Formula = columnKind(f, name, col, sample, h)
			si.Columns = append(si.Columns, ci)
		}
	}
	// single cells that look like fields: placeholders, defined names, a label with an empty cell next to it
	limit := hdr
	if limit == 0 {
		limit = headerScanRows
	}
	for _, h := range head {
		if h.n >= limit && hdr > 0 {
			break
		}
		for i, v := range h.cells {
			col, _ := excelize.ColumnNumberToName(i + 1)
			cell := fmt.Sprintf("%s%d", col, h.n)
			switch {
			case rePlaceholder.MatchString(v):
				for _, m := range rePlaceholder.FindAllStringSubmatch(v, -1) {
					si.Cells = append(si.Cells, CellGuess{Cell: cell, Label: strings.TrimSpace(v), Source: "placeholder", Field: slug(m[1])})
				}
			case defined[name+"!"+cell] != "":
				si.Cells = append(si.Cells, CellGuess{Cell: cell, Label: defined[name+"!"+cell], Source: "name", Field: slug(defined[name+"!"+cell])})
			case strings.TrimSpace(v) != "" && utf8.RuneCountInString(v) <= 40 && (i+1 >= len(h.cells) || strings.TrimSpace(h.cells[i+1]) == "") && strings.HasSuffix(strings.TrimSpace(v), ":"):
				next, _ := excelize.CoordinatesToCellName(i+2, h.n)
				si.Cells = append(si.Cells, CellGuess{Cell: next, Label: strings.TrimSuffix(strings.TrimSpace(v), ":"), Source: "label", Field: slug(strings.TrimSuffix(v, ":"))})
			}
			if len(si.Cells) >= 40 {
				break
			}
		}
	}
	return si
}

func firstText(cells []string) string {
	for _, c := range cells {
		if strings.TrimSpace(c) != "" {
			return c
		}
	}
	return ""
}

// findHeader picks the header row: the first of the first rows with at least two cells that are almost all text and
// a non-empty row under it.
func findHeader(head []scanRow) int {
	for i, h := range head {
		ne := nonEmpty(h.cells)
		if ne < 2 {
			continue
		}
		text := 0
		for _, c := range h.cells {
			if c = strings.TrimSpace(c); c != "" {
				if _, num := parseNumber(c); !num {
					text++
				}
			}
		}
		if text*10 < ne*8 {
			continue
		}
		if strings.HasSuffix(strings.TrimSpace(firstText(h.cells)), ":") && ne <= 2 {
			continue // «Cliente: ____» is a field, not a header
		}
		if i+1 < len(head) && nonEmpty(head[i+1].cells) > 0 {
			return h.n
		}
		if i+1 >= len(head) { // the last scanned row
			return h.n
		}
	}
	return 0
}

func totalRowIn(f *excelize.File, sheet string, row, ncols int) bool {
	for c := 1; c <= ncols+1; c++ {
		cell, _ := excelize.CoordinatesToCellName(c, row)
		v, _ := f.GetCellValue(sheet, cell)
		if reTotalLabel.MatchString(v) {
			return true
		}
		if fm, _ := f.GetCellFormula(sheet, cell); strings.HasPrefix(strings.ToUpper(strings.TrimPrefix(fm, "=")), "SUM(") || strings.HasPrefix(strings.ToUpper(fm), "SUBTOTAL(") {
			return true
		}
	}
	return false
}

var reNumHdr = regexp.MustCompile(`(?i)\b(importe|monto|total|precio|saldo|cantidad|costo|valor|subtotal|iva|cargo|abono|amount|price|qty)\b`)
var reDateHdr = regexp.MustCompile(`(?i)\b(fecha|date|vencimiento|f\.)\b`)
var rePctHdr = regexp.MustCompile(`(?i)(%|porcentaje|tasa|percent)`)

func columnKind(f *excelize.File, sheet, col string, row int, header string) (kind, formula string) {
	cell := fmt.Sprintf("%s%d", col, row)
	if fm, _ := f.GetCellFormula(sheet, cell); fm != "" {
		return "formula", "=" + strings.TrimPrefix(fm, "=")
	}
	if sid, err := f.GetCellStyle(sheet, cell); err == nil && sid != 0 {
		if st, err := f.GetStyle(sid); err == nil && st != nil {
			custom := ""
			if st.CustomNumFmt != nil {
				custom = strings.ToLower(*st.CustomNumFmt)
			}
			switch {
			case st.NumFmt == 9 || st.NumFmt == 10 || strings.Contains(custom, "%"):
				return "percent", ""
			case st.NumFmt >= 14 && st.NumFmt <= 22 || st.NumFmt >= 45 && st.NumFmt <= 47 || strings.ContainsAny(custom, "y") && strings.ContainsAny(custom, "md"):
				return "date", ""
			case st.NumFmt >= 5 && st.NumFmt <= 8 || st.NumFmt >= 41 && st.NumFmt <= 44 || strings.ContainsAny(custom, "$€£"):
				return "currency", ""
			case st.NumFmt == 1 || st.NumFmt == 2 || st.NumFmt == 3 || st.NumFmt == 4 || custom != "":
				return "number", ""
			}
		}
	}
	if v, _ := f.GetCellValue(sheet, cell); strings.TrimSpace(v) != "" {
		if _, ok := parseNumber(v); ok {
			return "number", ""
		}
		if _, ok := parseDate(v); ok {
			return "date", ""
		}
		return "text", ""
	}
	switch { // an empty sample row: guess from the header
	case rePctHdr.MatchString(header):
		return "percent", ""
	case reDateHdr.MatchString(header):
		return "date", ""
	case reNumHdr.MatchString(header):
		return "number", ""
	}
	return "text", ""
}

func suggestXLSX(a Analysis) Mapping {
	var m Mapping
	usedTables := map[string]bool{}
	fieldUsed := map[string]bool{}
	for _, s := range a.Sheets {
		if s.Hidden {
			continue
		}
		if s.HeaderRow > 0 && len(s.Columns) > 0 {
			t := slug(s.Name)
			if t == "" {
				t = "tabla"
			}
			for i := 2; usedTables[t]; i++ {
				t = fmt.Sprintf("%s_%d", slug(s.Name), i)
			}
			usedTables[t] = true
			sm := SheetMap{Sheet: s.Name, HeaderRow: s.HeaderRow, FirstDataRow: s.FirstDataRow, LastDataRow: s.LastDataRow, TotalRow: s.TotalRow, Table: t}
			local := map[string]bool{}
			for _, c := range s.Columns {
				cm := ColMap{Col: c.Col, Header: c.Header, Type: c.Kind}
				if c.Kind == "formula" {
					cm.Type = "number"
				} else {
					cm.Field = slug(c.Header)
					for i := 2; cm.Field == "" || local[cm.Field]; i++ {
						cm.Field = fmt.Sprintf("%s_%d", slug(c.Header), i)
						if slug(c.Header) == "" {
							cm.Field = fmt.Sprintf("columna_%s", strings.ToLower(c.Col))
							break
						}
					}
					local[cm.Field] = true
				}
				sm.Columns = append(sm.Columns, cm)
			}
			m.Sheets = append(m.Sheets, sm)
		}
		for _, g := range s.Cells {
			if g.Field == "" || fieldUsed[g.Field] {
				continue
			}
			fieldUsed[g.Field] = true
			m.Cells = append(m.Cells, CellMap{Sheet: s.Name, Cell: g.Cell, Field: g.Field, Type: "text"})
		}
	}
	return m
}

// ---- fill ----

type xlsxFill struct {
	f      *excelize.File
	rep    *Report
	in     FillInput
	cells  int
	merged map[string][]string // sheet -> ranges
	prot   map[string]bool
	hidden map[string]bool
}

func fillXLSX(data []byte, m Mapping, in FillInput) ([]byte, Report, error) {
	var rep Report
	if len(m.Sheets) == 0 && len(m.Cells) == 0 {
		return nil, rep, refuse("La plantilla todavía no tiene columnas ni celdas confirmadas. Confírmalas en «Mi departamento» antes de usarla.")
	}
	f, err := openWorkbook(data)
	if err != nil {
		return nil, rep, err
	}
	defer f.Close()
	parts := sheetParts(data)
	x := &xlsxFill{f: f, rep: &rep, in: in, merged: map[string][]string{}, prot: map[string]bool{}, hidden: map[string]bool{}}
	have := map[string]bool{}
	for _, n := range f.GetSheetList() {
		have[n] = true
		if vis, err := f.GetSheetVisible(n); err == nil && !vis {
			x.hidden[n] = true
		}
		x.prot[n], _ = sheetFacts(data, parts[n])
		if mc, err := f.GetMergeCells(n, true); err == nil {
			for _, c := range mc {
				x.merged[n] = append(x.merged[n], c.GetStartAxis()+":"+c.GetEndAxis())
			}
		}
	}
	// the fields the agent sent that no cell or column uses
	known := map[string]bool{}
	for _, c := range m.Cells {
		known[c.Field] = true
	}
	for _, s := range m.Sheets {
		if !have[s.Sheet] {
			rep.add(LevelError, "sheet_missing", "sheet_missing", s.Sheet, "La hoja «%s» ya no existe en la plantilla. Vuelve a confirmar las columnas de la plantilla.", s.Sheet)
			continue
		}
		x.fillTable(s)
	}
	for _, c := range m.Cells {
		if !have[c.Sheet] {
			rep.add(LevelError, "sheet_missing", "sheet_missing2", c.Sheet, "La hoja «%s» ya no existe en la plantilla.", c.Sheet)
			continue
		}
		x.fillCell(c)
	}
	for k := range in.Values {
		if !known[k] {
			rep.add(LevelWarn, "field_unused", "field_unused2", k, "El dato «%s» no corresponde a ninguna celda de la plantilla y no se usó.", k)
		}
	}
	tables := map[string]bool{}
	for _, s := range m.Sheets {
		tables[s.Table] = true
	}
	for k := range in.Tables {
		if !tables[k] {
			rep.add(LevelWarn, "table_unused", "table_unused", k, "La tabla «%s» no existe en la plantilla y no se usó.", k)
		}
	}
	if rep.Errors() > 0 {
		return nil, rep, nil
	}
	yes := true
	_ = f.SetCalcProps(&excelize.CalcPropsOptions{FullCalcOnLoad: &yes}) // the cached results of the formulas are stale
	var buf bytes.Buffer
	if err := f.Write(&buf); err != nil {
		return nil, rep, refuse("No se pudo guardar el Excel.")
	}
	out, err := dropStrFormulaTypes(buf.Bytes())
	if err != nil {
		return nil, rep, refuse("No se pudo guardar el Excel.")
	}
	return out, rep, nil
}

// dropStrFormulaTypes removes the t="str" excelize writes on a formula cell with a cached number (same as officedoc).
func dropStrFormulaTypes(in []byte) ([]byte, error) {
	zr, err := zip.NewReader(bytes.NewReader(in), int64(len(in)))
	if err != nil {
		return nil, err
	}
	var out bytes.Buffer
	zw := zip.NewWriter(&out)
	for _, zf := range zr.File {
		rc, err := zf.Open()
		if err != nil {
			return nil, err
		}
		b, err := io.ReadAll(rc)
		rc.Close()
		if err != nil {
			return nil, err
		}
		if strings.HasPrefix(zf.Name, "xl/worksheets/") {
			b = bytes.ReplaceAll(b, []byte(`t="str"><f>`), []byte(`><f>`))
		}
		w, err := zw.Create(zf.Name)
		if err != nil {
			return nil, err
		}
		if _, err := w.Write(b); err != nil {
			return nil, err
		}
	}
	if err := zw.Close(); err != nil {
		return nil, err
	}
	return out.Bytes(), nil
}

func (x *xlsxFill) inMerged(sheet, cell string) (bool, bool) { // (inside a merged range, is its corner)
	col, row, err := excelize.CellNameToCoordinates(cell)
	if err != nil {
		return false, false
	}
	for _, r := range x.merged[sheet] {
		p := strings.SplitN(r, ":", 2)
		if len(p) != 2 {
			continue
		}
		c1, r1, e1 := excelize.CellNameToCoordinates(p[0])
		c2, r2, e2 := excelize.CellNameToCoordinates(p[1])
		if e1 != nil || e2 != nil {
			continue
		}
		if col >= c1 && col <= c2 && row >= r1 && row <= r2 {
			return true, col == c1 && row == r1
		}
	}
	return false, false
}

func (x *xlsxFill) locked(sheet, cell string) bool {
	if !x.prot[sheet] {
		return false
	}
	sid, err := x.f.GetCellStyle(sheet, cell)
	if err != nil || sid == 0 {
		return true
	}
	st, err := x.f.GetStyle(sid)
	if err != nil || st == nil || st.Protection == nil {
		return true
	}
	return st.Protection.Locked
}

// put writes one value with the type of its column. It returns false when nothing was written.
func (x *xlsxFill) put(sheet, cell, typ string, v any, where string) bool {
	if x.cells++; x.cells > MaxFillCells {
		x.rep.add(LevelError, "too_many_cells", "too_many_cells", where, "Son demasiados datos para una sola entrega (más de %d celdas).", MaxFillCells)
		return false
	}
	if in, corner := x.inMerged(sheet, cell); in && !corner {
		x.rep.add(LevelError, "merged_cell", "merged_cell", where, "La celda %s de «%s» está combinada con otras: no se puede escribir ahí. Cambia la plantilla o confirma otra celda.", cell, sheet)
		return false
	}
	if x.locked(sheet, cell) {
		x.rep.add(LevelError, "protected_cell", "protected_cell", where, "La celda %s de «%s» está protegida en la plantilla: desbloquéala en Excel o confirma otra celda.", cell, sheet)
		return false
	}
	switch typ {
	case "number", "currency", "percent":
		n, ok := parseNumber(v)
		if !ok {
			x.rep.add(LevelError, "not_a_number", "not_a_number3", where, "«%s» en %s no es un número y la columna es numérica.", textOf(v), where)
			return false
		}
		if err := x.f.SetCellFloat(sheet, cell, n, -1, 64); err != nil {
			x.rep.add(LevelError, "write_failed", "write_failed", where, "No se pudo escribir en %s.", where)
			return false
		}
	case "date":
		t, ok := parseDate(v)
		if !ok {
			x.rep.add(LevelError, "not_a_date", "not_a_date2", where, "«%s» en %s no es una fecha reconocible (usa 2026-12-31 o 31/12/2026).", textOf(v), where)
			return false
		}
		if err := x.f.SetCellValue(sheet, cell, t); err != nil {
			x.rep.add(LevelError, "write_failed", "write_failed", where, "No se pudo escribir en %s.", where)
			return false
		}
	default:
		if n, isNum := v.(float64); isNum { // a number into a text column stays a number
			_ = x.f.SetCellFloat(sheet, cell, n, -1, 64)
			return true
		}
		s, protected := sanitizeText(textOf(v))
		if protected {
			x.rep.add(LevelWarn, "formula_guard", "formula_guard", where, "El valor de %s empezaba con un carácter que Excel toma como fórmula (= + - @): se guardó como texto.", where)
		}
		if err := x.f.SetCellStr(sheet, cell, s); err != nil {
			x.rep.add(LevelError, "write_failed", "write_failed", where, "No se pudo escribir en %s.", where)
			return false
		}
	}
	return true
}

func empty(v any) bool {
	if v == nil {
		return true
	}
	if s, ok := v.(string); ok {
		return strings.TrimSpace(s) == ""
	}
	return false
}

func (x *xlsxFill) fillCell(c CellMap) {
	v, ok := x.in.Values[c.Field]
	where := fmt.Sprintf("%s!%s", c.Sheet, c.Cell)
	if !ok || empty(v) {
		if c.Required {
			x.rep.add(LevelError, "required_missing", "required_missing3", where, "Falta el dato «%s» (celda %s de «%s»).", c.Field, c.Cell, c.Sheet)
		}
		return
	}
	if x.hidden[c.Sheet] {
		x.rep.add(LevelInfo, "hidden_sheet", "hidden_sheet", c.Sheet, "Se escribió en la hoja oculta «%s», como lo confirmó la plantilla.", c.Sheet)
	}
	cur, _ := x.f.GetCellValue(c.Sheet, c.Cell)
	if fm, _ := x.f.GetCellFormula(c.Sheet, c.Cell); fm != "" {
		if !c.Overwrite {
			x.rep.add(LevelWarn, "formula_kept", "formula_kept", where, "La celda %s de «%s» tiene una fórmula de la plantilla (%s): no se reemplazó con el dato «%s».", c.Cell, c.Sheet, fm, c.Field)
			return
		}
		x.rep.add(LevelWarn, "formula_replaced", "formula_replaced", where, "Fórmula reemplazada en %s de «%s» (era %s), como lo confirmó la plantilla.", c.Cell, c.Sheet, fm)
		_ = x.f.SetCellFormula(c.Sheet, c.Cell, "")
	}
	if tag := "{{" + c.Field + "}}"; strings.Contains(strings.ReplaceAll(cur, " ", ""), tag) || rePlaceholder.MatchString(cur) { // a text with {{field}} in it
		s, protected := sanitizeText(textOf(v))
		if protected {
			x.rep.add(LevelWarn, "formula_guard", "formula_guard2", where, "El valor de %s empezaba con un carácter que Excel toma como fórmula: se guardó como texto.", where)
		}
		repl := rePlaceholder.ReplaceAllStringFunc(cur, func(m string) string {
			if slug(rePlaceholder.FindStringSubmatch(m)[1]) == c.Field {
				return s
			}
			return m
		})
		if err := x.f.SetCellStr(c.Sheet, c.Cell, repl); err != nil {
			x.rep.add(LevelError, "write_failed", "write_failed", where, "No se pudo escribir en %s.", where)
		}
		return
	}
	x.put(c.Sheet, c.Cell, c.Type, v, where)
}

var reRef = regexp.MustCompile(`(\$?)([A-Z]{1,3})(\$?)(\d{1,7})`)

// shiftFormula moves the relative rows of a formula by delta rows (what Excel does when a row is filled down). A
// reference with $ before the row stays; names like LOG10( and text between quotes are left alone.
func shiftFormula(fm string, delta int) string {
	if delta == 0 {
		return fm
	}
	var b strings.Builder
	last := 0
	for _, l := range reRef.FindAllStringSubmatchIndex(fm, -1) {
		start, end := l[0], l[1]
		if start > 0 {
			p := fm[start-1]
			if p == '_' || p == '.' || (p >= 'A' && p <= 'Z') || (p >= 'a' && p <= 'z') || (p >= '0' && p <= '9') {
				continue
			}
		}
		if end < len(fm) && (fm[end] == '(' || fm[end] == '_' || (fm[end] >= 'A' && fm[end] <= 'Z') || (fm[end] >= 'a' && fm[end] <= 'z')) {
			continue
		}
		if strings.Count(fm[:start], `"`)%2 == 1 {
			continue
		}
		if l[7] > l[6] { // $ before the row: it does not move
			continue
		}
		row := 0
		fmt.Sscanf(fm[l[8]:l[9]], "%d", &row)
		nr := row + delta
		if nr < 1 {
			nr = 1
		}
		b.WriteString(fm[last:l[8]])
		fmt.Fprintf(&b, "%d", nr)
		last = l[9]
	}
	b.WriteString(fm[last:])
	return b.String()
}

func normHeader(s string) string { return strings.ToLower(strings.Join(strings.Fields(s), " ")) }

func (x *xlsxFill) fillTable(s SheetMap) {
	f, rep := x.f, x.rep
	rows, given := x.in.Tables[s.Table]
	where := s.Sheet
	required := false
	for _, c := range s.Columns {
		if c.Required && c.Field != "" {
			required = true
		}
	}
	// the table must still be the one the person confirmed
	for _, c := range s.Columns {
		cur, _ := f.GetCellValue(s.Sheet, fmt.Sprintf("%s%d", c.Col, s.HeaderRow))
		if normHeader(cur) != normHeader(c.Header) {
			rep.add(LevelError, "header_changed", "header_changed", where, "La fila de encabezados de «%s» cambió: en la columna %s esperaba «%s» y hay «%s». Vuelve a confirmar las columnas de la plantilla.", s.Sheet, c.Col, c.Header, cur)
			return
		}
	}
	if !given || len(rows) == 0 {
		if required {
			rep.add(LevelError, "table_empty", "table_empty3", where, "La tabla «%s» no recibió filas, y la plantilla tiene columnas obligatorias.", s.Table)
		} else {
			rep.add(LevelWarn, "table_empty", "table_empty4", where, "La tabla «%s» no recibió filas: se conservan las filas de ejemplo de la plantilla.", s.Table)
		}
		return
	}
	if len(rows) > MaxFillRows {
		rep.add(LevelError, "too_many_rows", "too_many_rows2", where, "La tabla «%s» trae %d filas; el máximo por entrega es %d.", s.Table, len(rows), MaxFillRows)
		return
	}
	if x.hidden[s.Sheet] {
		rep.add(LevelInfo, "hidden_sheet", "hidden_sheet", where, "Se escribió en la hoja oculta «%s», como lo confirmó la plantilla.", s.Sheet)
	}
	first, last := s.FirstDataRow, s.LastDataRow
	if first < 1 {
		first = s.HeaderRow + 1
	}
	if last < first {
		last = first
	}
	sample := last
	nTemplate := last - first + 1
	n := len(rows)
	maxCol := 1
	for _, c := range s.Columns {
		if cn, _, err := excelize.CellNameToCoordinates(c.Col + "1"); err == nil && cn > maxCol {
			maxCol = cn
		}
	}
	// the sample row: formulas and styles every new row takes
	sampleFormula := map[string]string{}
	sampleStyle := map[int]int{}
	for c := 1; c <= maxCol; c++ {
		name, _ := excelize.ColumnNumberToName(c)
		cell := fmt.Sprintf("%s%d", name, sample)
		if fm, _ := f.GetCellFormula(s.Sheet, cell); fm != "" {
			sampleFormula[name] = fm
		}
		if sid, err := f.GetCellStyle(s.Sheet, cell); err == nil && sid != 0 {
			sampleStyle[c] = sid
		}
	}
	// the example rows of the template are replaced; the rows added go above the totals so its SUMs grow
	delta := n - nTemplate
	newFrom := last + 1
	switch {
	case delta > 0 && s.TotalRow > 0:
		if err := f.InsertRows(s.Sheet, last, delta); err != nil {
			rep.add(LevelError, "write_failed", "write_failed2", where, "No se pudo agregar filas a «%s».", s.Sheet)
			return
		}
		newFrom = last // the blank rows are where the sample row was; the sample row moved down
		x.shiftMerged(s.Sheet, last, delta)
	case delta < 0:
		for r := last; r >= first+n; r-- {
			if s.TotalRow > 0 {
				_ = f.RemoveRow(s.Sheet, r)
				x.shiftMerged(s.Sheet, r, -1)
			} else {
				for c := 1; c <= maxCol; c++ {
					cn, _ := excelize.ColumnNumberToName(c)
					_ = f.SetCellValue(s.Sheet, fmt.Sprintf("%s%d", cn, r), nil)
					_ = f.SetCellFormula(s.Sheet, fmt.Sprintf("%s%d", cn, r), "")
				}
			}
		}
	}
	if nTemplate > 0 && first <= last && n > 0 {
		rep.add(LevelInfo, "example_rows", "example_rows", where, "Se reemplazaron las filas de ejemplo de «%s» por %d fila(s) de datos.", s.Sheet, n)
	}
	reported := map[string]bool{}
	missing := map[string]int{}
	for i, row := range rows {
		r := first + i
		isNew := r >= newFrom && delta > 0
		if isNew || r > last && s.TotalRow == 0 {
			for c := 1; c <= maxCol; c++ { // the look of the sample row
				cn, _ := excelize.ColumnNumberToName(c)
				if sid, ok := sampleStyle[c]; ok {
					_ = f.SetCellStyle(s.Sheet, fmt.Sprintf("%s%d", cn, r), fmt.Sprintf("%s%d", cn, r), sid)
				}
				if fm, ok := sampleFormula[cn]; ok && !mapped(s, cn) {
					_ = f.SetCellFormula(s.Sheet, fmt.Sprintf("%s%d", cn, r), shiftFormula(fm, r-sample))
				}
			}
		}
		for _, c := range s.Columns {
			if c.Field == "" {
				continue
			}
			cell := fmt.Sprintf("%s%d", c.Col, r)
			v, ok := row[c.Field]
			if !ok || empty(v) {
				if c.Required {
					missing[c.Header]++
					if missing[c.Header] <= 3 {
						rep.add(LevelError, "required_missing", "required_missing4", fmt.Sprintf("%s!%s", s.Sheet, cell), "Columna «%s» sin dato en la fila %d de «%s».", c.Header, i+1, s.Sheet)
					}
				} else if i < nTemplate && first+i <= last { // an example value must not stay in a row we replaced
					_ = f.SetCellValue(s.Sheet, cell, nil)
				}
				continue
			}
			if fm := sampleFormula[c.Col]; fm != "" && (i == 0 || isNew || r <= last) {
				if !c.Overwrite {
					if !reported[c.Col] {
						reported[c.Col] = true
						rep.add(LevelWarn, "formula_kept", "formula_kept2", fmt.Sprintf("%s!%s", s.Sheet, c.Col), "La columna «%s» de «%s» tiene una fórmula de la plantilla (%s): no se reemplazó con datos.", c.Header, s.Sheet, "="+strings.TrimPrefix(fm, "="))
					}
					continue
				}
				if !reported[c.Col] {
					reported[c.Col] = true
					rep.add(LevelWarn, "formula_replaced", "formula_replaced2", fmt.Sprintf("%s!%s", s.Sheet, c.Col), "Fórmula reemplazada en la columna «%s» de «%s» (era =%s), como lo confirmó la plantilla.", c.Header, s.Sheet, strings.TrimPrefix(fm, "="))
				}
				_ = f.SetCellFormula(s.Sheet, cell, "")
			}
			x.put(s.Sheet, cell, c.Type, v, fmt.Sprintf("%s!%s", s.Sheet, cell))
			if rep.Errors() > 50 {
				return
			}
		}
	}
	for h, k := range missing {
		if k > 3 {
			rep.add(LevelError, "required_missing", "required_missing5", s.Sheet, "Columna «%s» sin dato en %d filas más.", h, k-3)
		}
	}
}

func mapped(s SheetMap, col string) bool {
	for _, c := range s.Columns {
		if c.Col == col && c.Field != "" {
			return true
		}
	}
	return false
}

// shiftMerged keeps the merged ranges below an inserted (delta > 0) or removed (delta < 0) row in step.
func (x *xlsxFill) shiftMerged(sheet string, row, delta int) {
	var out []string
	for _, r := range x.merged[sheet] {
		p := strings.SplitN(r, ":", 2)
		if len(p) != 2 {
			continue
		}
		c1, r1, _ := excelize.CellNameToCoordinates(p[0])
		c2, r2, _ := excelize.CellNameToCoordinates(p[1])
		if r1 >= row {
			r1 += delta
			r2 += delta
		}
		a, _ := excelize.CoordinatesToCellName(c1, r1)
		b, _ := excelize.CoordinatesToCellName(c2, r2)
		out = append(out, a+":"+b)
	}
	x.merged[sheet] = out
}

// sortedKeys is used by the tests and the docx part.
func sortedKeys(m map[string]bool) []string {
	out := make([]string, 0, len(m))
	for k := range m {
		out = append(out, k)
	}
	sort.Strings(out)
	return out
}

func excelizeCell(cell string) (int, int, error) { return excelize.CellNameToCoordinates(cell) }
