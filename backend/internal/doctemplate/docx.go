package doctemplate

import (
	"archive/zip"
	"bytes"
	"fmt"
	"io"
	"regexp"
	"sort"
	"strings"
)

// Word templates. Fields are {{name}} written anywhere (body, headers, footers, footnotes, text boxes, even when Word
// split the text into several runs), content controls (their tag or title is the field name), bookmarks, and table rows
// that repeat ({{items.concept}} in a row: one row per item). Only the text of the fields changes; the styles, the
// numbering, the headers, the images and every other part of the package are copied byte for byte.

var (
	reDocField   = regexp.MustCompile(`\{\{\s*([\p{L}0-9_.\- ]{1,60}?)\s*\}\}`)
	reBookmark   = regexp.MustCompile(`<w:bookmarkStart\b[^>]*?w:id="(\d+)"[^>]*?w:name="([^"]+)"[^>]*?/>|<w:bookmarkStart\b[^>]*?w:name="([^"]+)"[^>]*?w:id="(\d+)"[^>]*?/>`)
	reSdtTag     = regexp.MustCompile(`<w:tag w:val="([^"]*)"`)
	reSdtAlias   = regexp.MustCompile(`<w:alias w:val="([^"]*)"`)
	rePStyle     = regexp.MustCompile(`<w:pStyle w:val="([^"]+)"`)
	reShowingPH  = regexp.MustCompile(`<w:showingPlcHdr(?:\s[^>]*)?/>`)
	reXMLTagText = regexp.MustCompile(`<[^>]*>`)
)

type docxPart struct {
	name string
	b    []byte
}

func readDocx(data []byte) (*zip.Reader, []docxPart, error) {
	zr, err := zip.NewReader(bytes.NewReader(data), int64(len(data)))
	if err != nil {
		return nil, nil, refuse("No se pudo leer el Word: el archivo está dañado.")
	}
	var parts []docxPart
	hasMain := false
	for _, f := range zr.File {
		if f.Name == "word/document.xml" {
			hasMain = true
		}
		if !isTextPart(f.Name) {
			continue
		}
		b, err := readPart(f)
		if err != nil || len(b) > maxPartBytes {
			return nil, nil, refuse("No se pudo leer el Word de forma segura.")
		}
		parts = append(parts, docxPart{f.Name, b})
	}
	if !hasMain {
		return nil, nil, refuse("Este archivo no es un documento de Word (.docx).")
	}
	return zr, parts, nil
}

func isTextPart(name string) bool {
	if !strings.HasPrefix(name, "word/") || !strings.HasSuffix(name, ".xml") {
		return false
	}
	base := name[len("word/"):]
	return base == "document.xml" || base == "footnotes.xml" || base == "endnotes.xml" ||
		(strings.HasPrefix(base, "header") && !strings.Contains(base, "/")) || (strings.HasPrefix(base, "footer") && !strings.Contains(base, "/"))
}

// ---- paragraph scanning ----

type tnode struct {
	start, end int // the whole <w:t ...>...</w:t>
	open       string
	text       []rune
	changed    bool
}

// scanParas returns the paragraphs of an XML part in order, each with its text runs. A paragraph inside a text box is
// its own paragraph (the stack keeps the outer one for the text around it).
func scanParas(x string) [][]*tnode {
	var out [][]*tnode
	var stack [][]*tnode
	i := 0
	for i < len(x) {
		lt := strings.IndexByte(x[i:], '<')
		if lt < 0 {
			break
		}
		i += lt
		switch {
		case strings.HasPrefix(x[i:], "</w:p>"):
			if n := len(stack); n > 0 {
				out = append(out, stack[n-1])
				stack = stack[:n-1]
			}
			i += len("</w:p>")
		case isOpen(x, i, "<w:p"):
			end := strings.IndexByte(x[i:], '>')
			if end < 0 {
				return out
			}
			if x[i+end-1] != '/' {
				stack = append(stack, nil)
			}
			i += end + 1
		case isOpen(x, i, "<w:t"):
			end := strings.IndexByte(x[i:], '>')
			if end < 0 {
				return out
			}
			open := x[i : i+end+1]
			if x[i+end-1] == '/' {
				i += end + 1
				continue
			}
			cl := strings.Index(x[i+end+1:], "</w:t>")
			if cl < 0 {
				return out
			}
			txt := x[i+end+1 : i+end+1+cl]
			node := &tnode{start: i, end: i + end + 1 + cl + len("</w:t>"), open: open, text: []rune(unescape(txt))}
			if n := len(stack); n > 0 {
				stack[n-1] = append(stack[n-1], node)
			}
			i = node.end
		default:
			i++
		}
	}
	return out
}

// isOpen: x[i:] starts with the tag name followed by a space, > or /.
func isOpen(x string, i int, tag string) bool {
	if !strings.HasPrefix(x[i:], tag) || i+len(tag) >= len(x) {
		return false
	}
	c := x[i+len(tag)]
	return c == '>' || c == ' ' || c == '/'
}

func unescape(s string) string {
	if !strings.Contains(s, "&") {
		return s
	}
	return strings.NewReplacer("&lt;", "<", "&gt;", ">", "&quot;", `"`, "&apos;", "'", "&amp;", "&").Replace(s)
}

func escapeText(s string) string {
	s = strings.NewReplacer("&", "&amp;", "<", "&lt;", ">", "&gt;").Replace(s)
	return s
}

func renderT(open string, text []rune) string {
	if !strings.Contains(open, "xml:space") {
		open = strings.Replace(open, "<w:t", `<w:t xml:space="preserve"`, 1)
	}
	t := escapeText(string(text))
	t = strings.ReplaceAll(t, "\n", `</w:t><w:br/><w:t xml:space="preserve">`)
	return open + t + "</w:t>"
}

// applyParas rewrites the changed text runs of x.
func applyParas(x string, paras [][]*tnode) string {
	var all []*tnode
	for _, p := range paras {
		for _, t := range p {
			if t.changed {
				all = append(all, t)
			}
		}
	}
	sort.Slice(all, func(i, j int) bool { return all[i].start > all[j].start })
	for _, t := range all {
		x = x[:t.start] + renderT(t.open, t.text) + x[t.end:]
	}
	return x
}

func paraText(p []*tnode) string {
	var b strings.Builder
	for _, t := range p {
		b.WriteString(string(t.text))
	}
	return b.String()
}

// replaceInPara replaces every {{field}} of one paragraph, using lookup (ok=false leaves the field as it is). It
// returns the names it saw and the ones lookup did not know.
func replaceInPara(p []*tnode, lookup func(name string) (string, bool)) (seen, missing []string) {
	joined := paraText(p)
	if !strings.Contains(joined, "{{") {
		return nil, nil
	}
	runes := []rune(joined)
	// byte offset -> rune offset
	idx := reDocField.FindAllStringSubmatchIndex(joined, -1)
	if len(idx) == 0 {
		return nil, nil
	}
	b2r := make([]int, len(joined)+1)
	ri := 0
	for bi := range joined {
		b2r[bi] = ri
		ri++
	}
	b2r[len(joined)] = ri
	type rep struct {
		s, e int
		v    string
	}
	var reps []rep
	for _, m := range idx {
		name := slug(joined[m[2]:m[3]])
		raw := strings.TrimSpace(joined[m[2]:m[3]])
		seen = append(seen, raw)
		v, ok := lookup(raw)
		if !ok {
			missing = append(missing, raw)
			continue
		}
		reps = append(reps, rep{b2r[m[0]], b2r[m[1]], v})
		_ = name
	}
	_ = runes
	for k := len(reps) - 1; k >= 0; k-- {
		r := reps[k]
		off := 0
		placed := false
		for _, t := range p {
			ts, te := off, off+len(t.text)
			off = te
			if te <= r.s || ts >= r.e {
				continue
			}
			lo, hi := 0, len(t.text)
			if r.s > ts {
				lo = r.s - ts
			}
			if r.e < te {
				hi = r.e - ts
			}
			nt := append([]rune{}, t.text[:lo]...)
			if !placed {
				nt = append(nt, []rune(r.v)...)
				placed = true
			}
			nt = append(nt, t.text[hi:]...)
			t.text, t.changed = nt, true
		}
	}
	return seen, missing
}

// ---- analysis ----

func analyzeDOCX(data []byte) (Analysis, error) {
	zr, parts, err := readDocx(data)
	if err != nil {
		return Analysis{}, err
	}
	info := &DocxInfo{}
	ph, tf, ctl, bm, sty := map[string]bool{}, map[string]bool{}, map[string]bool{}, map[string]bool{}, map[string]bool{}
	a := Analysis{Format: FormatDOCX, Docx: info}
	for _, f := range zr.File {
		switch {
		case strings.HasPrefix(f.Name, "word/header") && strings.HasSuffix(f.Name, ".xml"):
			info.Headers++
		case strings.HasPrefix(f.Name, "word/footer") && strings.HasSuffix(f.Name, ".xml"):
			info.Footers++
		case strings.HasPrefix(f.Name, "word/media/"):
			info.Images++
		}
	}
	for _, p := range parts {
		x := string(p.b)
		if p.name == "word/document.xml" {
			info.Tables = strings.Count(x, "<w:tbl>") + strings.Count(x, "<w:tbl ")
			if strings.Contains(x, "<w:numPr>") {
				info.Numbered = true
			}
			for _, m := range rePStyle.FindAllStringSubmatch(x, -1) {
				sty[m[1]] = true
			}
		}
		for _, para := range scanParas(x) {
			for _, m := range reDocField.FindAllStringSubmatch(paraText(para), -1) {
				name := strings.TrimSpace(m[1])
				if strings.Contains(name, ".") {
					tf[slugDotted(name)] = true
				} else {
					ph[slug(name)] = true
				}
			}
		}
		for _, sdt := range sdtSpans(x) {
			if n := sdtName(x[sdt[0]:sdt[1]]); n != "" {
				ctl[n] = true
			}
		}
		for _, m := range reBookmark.FindAllStringSubmatch(x, -1) {
			n := m[2]
			if n == "" {
				n = m[3]
			}
			if n != "" && !strings.HasPrefix(n, "_") {
				bm[slug(n)] = true
			}
		}
	}
	info.Placeholders, info.TableFields, info.Controls, info.Bookmarks, info.Styles = sortedKeys(ph), sortedKeys(tf), sortedKeys(ctl), sortedKeys(bm), sortedKeys(sty)
	if len(ph)+len(tf)+len(ctl)+len(bm) == 0 {
		a.Warnings = append(a.Warnings, "No se encontraron campos. Marca en tu Word lo que cambia con {{nombre}} (por ejemplo {{cliente}}, {{fecha}}) y súbelo otra vez.")
	}
	if len(ph)+len(tf)+len(ctl)+len(bm) > MaxFields {
		return Analysis{}, refuse("La plantilla tiene más de %d campos: divídela en documentos más pequeños.", MaxFields)
	}
	if info.Headers+info.Footers > 0 {
		a.Warnings = append(a.Warnings, "Los encabezados y pies de página se conservan y también se llenan sus campos {{...}}.")
	}
	return a, nil
}

func slugDotted(s string) string {
	p := strings.SplitN(s, ".", 2)
	if len(p) != 2 {
		return slug(s)
	}
	return slug(p[0]) + "." + slug(p[1])
}

// sdtSpans finds the content controls (innermost ones, never overlapping).
func sdtSpans(x string) [][2]int {
	var out [][2]int
	var stack []int
	i := 0
	for i < len(x) {
		lt := strings.IndexByte(x[i:], '<')
		if lt < 0 {
			break
		}
		i += lt
		switch {
		case strings.HasPrefix(x[i:], "</w:sdt>"):
			if n := len(stack); n > 0 {
				out = append(out, [2]int{stack[n-1], i + len("</w:sdt>")})
				stack = stack[:n-1]
			}
			i += len("</w:sdt>")
		case isOpen(x, i, "<w:sdt"):
			stack = append(stack, i)
			i += 6
		default:
			i++
		}
	}
	sort.Slice(out, func(a, b int) bool { return out[a][0] < out[b][0] })
	return out
}

func sdtName(sdt string) string {
	pr := sdt
	if e := strings.Index(sdt, "</w:sdtPr>"); e > 0 {
		pr = sdt[:e]
	}
	if m := reSdtTag.FindStringSubmatch(pr); m != nil && strings.TrimSpace(m[1]) != "" {
		return slug(unescape(m[1]))
	}
	if m := reSdtAlias.FindStringSubmatch(pr); m != nil && strings.TrimSpace(m[1]) != "" {
		return slug(unescape(m[1]))
	}
	return ""
}

func guessDocType(name string) string {
	n := strings.ToLower(name)
	switch {
	case strings.Contains(n, "fecha") || strings.Contains(n, "date"):
		return "date"
	case strings.Contains(n, "salario") || strings.Contains(n, "sueldo") || strings.Contains(n, "monto") || strings.Contains(n, "importe") || strings.Contains(n, "total") || strings.Contains(n, "precio") || strings.Contains(n, "honorarios"):
		return "money"
	}
	return "text"
}

func suggestDOCX(a Analysis) Mapping {
	var m Mapping
	if a.Docx == nil {
		return m
	}
	for _, n := range a.Docx.Placeholders {
		m.Fields = append(m.Fields, FieldMap{Name: n, Kind: "placeholder", Type: guessDocType(n), Required: true})
	}
	for _, n := range a.Docx.TableFields {
		m.Fields = append(m.Fields, FieldMap{Name: n, Kind: "table", Type: guessDocType(n), Required: true})
	}
	for _, n := range a.Docx.Controls {
		m.Fields = append(m.Fields, FieldMap{Name: n, Kind: "control", Type: guessDocType(n), Required: true})
	}
	for _, n := range a.Docx.Bookmarks {
		m.Fields = append(m.Fields, FieldMap{Name: n, Kind: "bookmark", Type: guessDocType(n), Required: false})
	}
	return m
}

// ---- fill ----

var monthsES = []string{"enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre"}

func formatMoney(f float64) string {
	neg := f < 0
	if neg {
		f = -f
	}
	s := fmt.Sprintf("%.2f", f)
	ip, fp := s[:len(s)-3], s[len(s)-2:]
	var b strings.Builder
	for i, c := range ip {
		if i > 0 && (len(ip)-i)%3 == 0 {
			b.WriteByte(',')
		}
		b.WriteRune(c)
	}
	out := "$" + b.String() + "." + fp
	if neg {
		out = "-" + out
	}
	return out
}

// fieldText renders a value for a Word field by its type.
func fieldText(v any, typ string, rep *Report, name string) string {
	switch typ {
	case "money":
		if n, ok := parseNumber(v); ok {
			return formatMoney(n)
		}
		rep.add(LevelWarn, "not_a_number", "not_a_number", name, "El dato «%s» no es un importe reconocible: se escribió tal como llegó.", name)
	case "number":
		if n, ok := parseNumber(v); ok {
			return textOf(n)
		}
		rep.add(LevelWarn, "not_a_number", "not_a_number2", name, "El dato «%s» no es un número: se escribió tal como llegó.", name)
	case "date":
		if t, ok := parseDate(v); ok {
			return fmt.Sprintf("%d de %s de %d", t.Day(), monthsES[int(t.Month())-1], t.Year())
		}
		rep.add(LevelWarn, "not_a_date", "not_a_date", name, "El dato «%s» no es una fecha reconocible: se escribió tal como llegó.", name)
	}
	s, _ := sanitizeText(textOf(v))
	return s
}

func fillDOCX(data []byte, m Mapping, in FillInput) ([]byte, Report, error) {
	var rep Report
	zr, parts, err := readDocx(data)
	if err != nil {
		return nil, rep, err
	}
	fields := map[string]FieldMap{}
	for _, f := range m.Fields {
		fields[f.Name] = f
	}
	vals := map[string]any{}
	for k, v := range in.Values {
		vals[slug(k)] = v
	}
	tables := map[string][]map[string]any{}
	for k, rows := range in.Tables {
		tables[slug(k)] = rows
	}
	used, usedTables := map[string]bool{}, map[string]bool{}
	missing := map[string]bool{}
	cells := 0
	lookup := func(raw string) (string, bool) {
		name := slug(raw)
		fm, known := fields[name]
		v, ok := vals[name]
		if !ok || empty(v) {
			if known && !fm.Required {
				used[name] = true
				return "", true
			}
			missing[name] = true
			return "", false
		}
		used[name] = true
		typ := "text"
		if known {
			typ = fm.Type
		}
		cells++
		return fieldText(v, typ, &rep, name), true
	}
	out := map[string][]byte{}
	for _, p := range parts {
		x := string(p.b)
		x = fillTableRows(x, tables, fields, usedTables, &rep, &cells)
		paras := scanParas(x)
		for _, para := range paras {
			replaceInPara(para, lookup)
		}
		x = applyParas(x, paras)
		x = fillControls(x, vals, fields, used, missing, &rep)
		x = fillBookmarks(x, vals, fields, used, &rep)
		if cells > MaxFillCells {
			return nil, rep, refuse("Son demasiados datos para una sola entrega.")
		}
		out[p.name] = []byte(x)
	}
	for _, n := range sortedKeys(missing) {
		fm, known := fields[n]
		if known && !fm.Required {
			continue
		}
		rep.add(LevelError, "required_missing", "required_missing", n, "Falta el dato «%s», que la plantilla pide.", n)
	}
	for _, f := range m.Fields {
		if f.Required && f.Kind == "table" {
			t := strings.SplitN(f.Name, ".", 2)[0]
			if !usedTables[t] {
				rep.add(LevelError, "table_empty", "table_empty", t, "La tabla «%s» no recibió filas.", t)
				break
			}
		}
	}
	for k := range vals {
		if !used[k] {
			rep.add(LevelWarn, "field_unused", "field_unused", k, "El dato «%s» no corresponde a ningún campo de la plantilla y no se usó.", k)
		}
	}
	for k := range tables {
		if !usedTables[k] {
			rep.add(LevelWarn, "table_unused", "table_unused", k, "La tabla «%s» no existe en la plantilla y no se usó.", k)
		}
	}
	if rep.Errors() > 0 {
		return nil, rep, nil
	}
	var buf bytes.Buffer
	zw := zip.NewWriter(&buf)
	for _, f := range zr.File {
		w, err := zw.CreateHeader(&zip.FileHeader{Name: f.Name, Method: zip.Deflate, Modified: f.Modified})
		if err != nil {
			return nil, rep, refuse("No se pudo guardar el Word.")
		}
		b, ok := out[f.Name]
		if !ok {
			rc, err := f.Open()
			if err != nil {
				return nil, rep, refuse("No se pudo guardar el Word.")
			}
			b, err = readAllLimited(rc)
			rc.Close()
			if err != nil {
				return nil, rep, refuse("No se pudo guardar el Word.")
			}
		}
		if _, err := w.Write(b); err != nil {
			return nil, rep, refuse("No se pudo guardar el Word.")
		}
	}
	if err := zw.Close(); err != nil {
		return nil, rep, refuse("No se pudo guardar el Word.")
	}
	return buf.Bytes(), rep, nil
}

// trSpans: the innermost table rows of x.
func trSpans(x string) [][2]int {
	var out [][2]int
	var stack []int
	var hasInner []bool
	i := 0
	for i < len(x) {
		lt := strings.IndexByte(x[i:], '<')
		if lt < 0 {
			break
		}
		i += lt
		switch {
		case strings.HasPrefix(x[i:], "</w:tr>"):
			if n := len(stack); n > 0 {
				if !hasInner[n-1] {
					out = append(out, [2]int{stack[n-1], i + len("</w:tr>")})
				}
				stack, hasInner = stack[:n-1], hasInner[:n-1]
				if n > 1 {
					hasInner[n-2] = true
				}
			}
			i += len("</w:tr>")
		case isOpen(x, i, "<w:tr"):
			stack = append(stack, i)
			hasInner = append(hasInner, false)
			i += 5
		default:
			i++
		}
	}
	sort.Slice(out, func(a, b int) bool { return out[a][0] < out[b][0] })
	return out
}

// fillTableRows repeats the table rows that hold {{table.column}} fields: one copy per row of data.
func fillTableRows(x string, tables map[string][]map[string]any, fields map[string]FieldMap, usedTables map[string]bool, rep *Report, cells *int) string {
	spans := trSpans(x)
	for k := len(spans) - 1; k >= 0; k-- {
		row := x[spans[k][0]:spans[k][1]]
		var table string
		for _, para := range scanParas(row) {
			for _, m := range reDocField.FindAllStringSubmatch(paraText(para), -1) {
				if strings.Contains(m[1], ".") {
					table = slug(strings.SplitN(strings.TrimSpace(m[1]), ".", 2)[0])
				}
			}
		}
		if table == "" {
			continue
		}
		data, ok := tables[table]
		usedTables[table] = true
		if !ok || len(data) == 0 {
			rep.add(LevelWarn, "table_empty", "table_empty2", table, "La tabla «%s» no recibió filas: se quitó su renglón de ejemplo.", table)
			x = x[:spans[k][0]] + x[spans[k][1]:]
			continue
		}
		if len(data) > 2000 {
			rep.add(LevelError, "too_many_rows", "too_many_rows", table, "La tabla «%s» trae %d filas; el máximo en un Word es 2000.", table, len(data))
			continue
		}
		var b strings.Builder
		for i, d := range data {
			vals := map[string]any{}
			for kk, v := range d {
				vals[slug(kk)] = v
			}
			paras := scanParas(row)
			for _, para := range paras {
				replaceInPara(para, func(raw string) (string, bool) {
					parts := strings.SplitN(raw, ".", 2)
					if len(parts) != 2 || slug(parts[0]) != table {
						return "", false
					}
					col := slug(parts[1])
					v, ok := vals[col]
					if !ok || empty(v) {
						if fm, known := fields[table+"."+col]; known && !fm.Required {
							return "", true
						}
						rep.add(LevelError, "required_missing", "required_missing2", table, "Falta «%s» en la fila %d de la tabla «%s».", col, i+1, table)
						return "", true
					}
					typ := "text"
					if fm, known := fields[table+"."+col]; known {
						typ = fm.Type
					}
					*cells++
					return fieldText(v, typ, rep, table+"."+col), true
				})
			}
			b.WriteString(applyParas(row, paras))
		}
		x = x[:spans[k][0]] + b.String() + x[spans[k][1]:]
	}
	return x
}

// fillControls writes the value of every content control whose tag or title is a given field.
func fillControls(x string, vals map[string]any, fields map[string]FieldMap, used, missing map[string]bool, rep *Report) string {
	spans := sdtSpans(x)
	for k := len(spans) - 1; k >= 0; k-- {
		sdt := x[spans[k][0]:spans[k][1]]
		name := sdtName(sdt)
		if name == "" {
			continue
		}
		v, ok := vals[name]
		fm, known := fields[name]
		if !ok || empty(v) {
			if known && fm.Required && reShowingPH.MatchString(sdt) {
				missing[name] = true
			}
			continue
		}
		used[name] = true
		txt := fieldText(v, map[bool]string{true: fm.Type, false: "text"}[known], rep, name)
		ce := strings.Index(sdt, "<w:sdtContent")
		if ce < 0 {
			continue
		}
		head, content := sdt[:ce], sdt[ce:]
		head = reShowingPH.ReplaceAllString(head, "")
		paras := scanParas(content)
		var nodes []*tnode
		for _, p := range paras {
			nodes = append(nodes, p...)
		}
		if len(nodes) == 0 { // an empty control: add a run
			run := `<w:r><w:t xml:space="preserve">` + strings.ReplaceAll(escapeText(txt), "\n", `</w:t><w:br/><w:t xml:space="preserve">`) + `</w:t></w:r>`
			if i := strings.Index(content, "</w:p>"); i >= 0 {
				content = content[:i] + run + content[i:]
			} else if i := strings.LastIndex(content, "</w:sdtContent>"); i >= 0 {
				content = content[:i] + run + content[i:]
			}
		} else {
			for i, n := range nodes {
				if i == 0 {
					n.text = []rune(txt)
				} else {
					n.text = nil
				}
				n.changed = true
			}
			content = applyParas(content, paras)
		}
		x = x[:spans[k][0]] + head + content + x[spans[k][1]:]
	}
	return x
}

// fillBookmarks writes the value of a bookmark as the text between its start and its end.
func fillBookmarks(x string, vals map[string]any, fields map[string]FieldMap, used map[string]bool, rep *Report) string {
	type bm struct {
		id, name string
		at, end  int
	}
	var list []bm
	for _, m := range reBookmark.FindAllStringSubmatchIndex(x, -1) {
		var id, name string
		if m[2] >= 0 {
			id, name = x[m[2]:m[3]], x[m[4]:m[5]]
		} else {
			name, id = x[m[6]:m[7]], x[m[8]:m[9]]
		}
		list = append(list, bm{id: id, name: name, at: m[1]})
	}
	for k := len(list) - 1; k >= 0; k-- {
		b := list[k]
		if strings.HasPrefix(b.name, "_") {
			continue
		}
		key := slug(unescape(b.name))
		v, ok := vals[key]
		if !ok || empty(v) {
			continue
		}
		endTag := fmt.Sprintf(`<w:bookmarkEnd w:id="%s"/>`, b.id)
		e := strings.Index(x[b.at:], endTag)
		if e < 0 {
			continue
		}
		seg := x[b.at : b.at+e]
		used[key] = true
		fm, known := fields[key]
		typ := "text"
		if known {
			typ = fm.Type
		}
		txt := fieldText(v, typ, rep, key)
		paras := scanParas("<w:p>" + seg + "</w:p>")
		var nodes []*tnode
		for _, p := range paras {
			nodes = append(nodes, p...)
		}
		var newSeg string
		if len(nodes) == 0 {
			newSeg = seg + `<w:r><w:t xml:space="preserve">` + strings.ReplaceAll(escapeText(txt), "\n", `</w:t><w:br/><w:t xml:space="preserve">`) + `</w:t></w:r>`
		} else {
			for i, n := range nodes {
				if i == 0 {
					n.text = []rune(txt)
				} else {
					n.text = nil
				}
				n.changed = true
			}
			newSeg = applyParas("<w:p>"+seg+"</w:p>", paras)
			newSeg = strings.TrimSuffix(strings.TrimPrefix(newSeg, "<w:p>"), "</w:p>")
		}
		x = x[:b.at] + newSeg + x[b.at+e:]
	}
	return x
}

func readAllLimited(r io.Reader) ([]byte, error) {
	b, err := io.ReadAll(io.LimitReader(r, maxPartBytes+1))
	if err == nil && len(b) > maxPartBytes {
		return nil, fmt.Errorf("part too large")
	}
	return b, err
}

var _ = reXMLTagText
