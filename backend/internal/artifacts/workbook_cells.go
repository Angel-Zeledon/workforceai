package artifacts

import (
	"archive/zip"
	"bytes"
	"encoding/xml"
	"path"
	"sort"
	"strconv"
	"strings"
)

// Reading the cells of an xlsx WITH their coordinates and sheet names, for citations that must point to a cell
// («Hoja Ventas, celda B12»). Same safety as the statement import: the zip bomb is refused from the headers, every part
// is bounded, formulas are never evaluated (only the cached value counts) and nothing is interpreted. Unlike the
// statement reader this one covers every worksheet, not only the first.

// Bounds of one workbook read.
const (
	maxWorkbookSheets = 30
	maxWorkbookCells  = 200_000
)

// Cell is one cell with a cached value.
type Cell struct {
	Ref  string // "B12"
	Row  int    // 1-based
	Col  int    // 1-based
	Text string // the cached value as text (a number keeps its stored form)
	Num  bool   // the cell holds a number
}

// WorkSheet is one worksheet of a workbook.
type WorkSheet struct {
	Name    string
	Cells   []Cell // in reading order
	MaxRow  int
	MaxCol  int
	byRef   map[string]int
	Partial bool // the sheet was cut at a safety limit
}

// Cell returns the cell at ref ("B12", case-insensitive).
func (s *WorkSheet) Cell(ref string) (Cell, bool) {
	i, ok := s.byRef[strings.ToUpper(strings.TrimSpace(ref))]
	if !ok {
		return Cell{}, false
	}
	return s.Cells[i], true
}

// Workbook is every worksheet of an xlsx.
type Workbook struct {
	Sheets  []*WorkSheet
	Partial bool
}

// Sheet finds a worksheet by name (case-insensitive).
func (w *Workbook) Sheet(name string) *WorkSheet {
	for _, s := range w.Sheets {
		if strings.EqualFold(s.Name, strings.TrimSpace(name)) {
			return s
		}
	}
	return nil
}

// ReadWorkbook reads every worksheet of an xlsx file (cached values only).
func ReadWorkbook(data []byte) (*Workbook, error) {
	if len(data) == 0 || len(data) > MaxStatementBytes || !bytes.HasPrefix(data, zipMagic) {
		return nil, ErrStatementFormat
	}
	zr, err := zip.NewReader(bytes.NewReader(data), int64(len(data)))
	if err != nil {
		return nil, ErrStatementFormat
	}
	files := map[string]*zip.File{}
	var total uint64
	for _, f := range zr.File {
		total += f.UncompressedSize64
		files[f.Name] = f
	}
	if total > 4*maxXLSXPartBytes || len(zr.File) > 2000 {
		return nil, invalid("invalid_xlsx: the workbook is too large")
	}
	var shared []string
	if f := files["xl/sharedStrings.xml"]; f != nil {
		b, err := readPart(f)
		if err != nil {
			return nil, err
		}
		shared = parseSharedStrings(b)
	}
	// sheet names and their parts: workbook.xml (name, r:id) + its rels (id -> target)
	type decl struct{ name, rid string }
	var decls []decl
	if f := files["xl/workbook.xml"]; f != nil {
		b, err := readPart(f)
		if err != nil {
			return nil, err
		}
		d := xml.NewDecoder(bytes.NewReader(b))
		d.Strict = false
		for {
			tok, err := d.Token()
			if err != nil {
				break
			}
			if se, ok := tok.(xml.StartElement); ok && se.Name.Local == "sheet" {
				var x decl
				for _, a := range se.Attr {
					switch a.Name.Local {
					case "name":
						x.name = a.Value
					case "id":
						x.rid = a.Value
					}
				}
				decls = append(decls, x)
			}
		}
	}
	targets := map[string]string{}
	if f := files["xl/_rels/workbook.xml.rels"]; f != nil {
		b, err := readPart(f)
		if err != nil {
			return nil, err
		}
		d := xml.NewDecoder(bytes.NewReader(b))
		d.Strict = false
		for {
			tok, err := d.Token()
			if err != nil {
				break
			}
			if se, ok := tok.(xml.StartElement); ok && se.Name.Local == "Relationship" {
				var id, target string
				for _, a := range se.Attr {
					switch a.Name.Local {
					case "Id":
						id = a.Value
					case "Target":
						target = a.Value
					}
				}
				if id != "" {
					targets[id] = target
				}
			}
		}
	}
	wb := &Workbook{}
	cells := 0
	for i, dc := range decls {
		if i >= maxWorkbookSheets {
			wb.Partial = true
			break
		}
		t := targets[dc.rid]
		part := path.Clean("xl/" + t)
		if strings.HasPrefix(t, "/") {
			part = strings.TrimPrefix(path.Clean(t), "/")
		}
		f := files[part]
		if f == nil {
			continue
		}
		b, err := readPart(f)
		if err != nil {
			return nil, err
		}
		ws := parseWorkSheet(b, shared, &cells)
		ws.Name = dc.name
		if ws.Partial {
			wb.Partial = true
		}
		wb.Sheets = append(wb.Sheets, ws)
	}
	if len(wb.Sheets) == 0 {
		return nil, ErrStatementFormat
	}
	return wb, nil
}

func parseWorkSheet(b []byte, shared []string, budget *int) *WorkSheet {
	ws := &WorkSheet{byRef: map[string]int{}}
	d := xml.NewDecoder(bytes.NewReader(b))
	d.Strict = false
	var (
		inCell, inV, inT bool
		ctype, ref       string
		val              strings.Builder
		rowNo            int
	)
	for {
		tok, err := d.Token()
		if err != nil {
			break
		}
		switch t := tok.(type) {
		case xml.StartElement:
			switch t.Name.Local {
			case "row":
				rowNo++
				for _, a := range t.Attr {
					if a.Name.Local == "r" {
						if n, err := strconv.Atoi(a.Value); err == nil && n > 0 {
							rowNo = n
						}
					}
				}
			case "c":
				inCell, ctype, ref, val = true, "", "", strings.Builder{}
				for _, a := range t.Attr {
					switch a.Name.Local {
					case "t":
						ctype = a.Value
					case "r":
						ref = strings.ToUpper(a.Value)
					}
				}
			case "v":
				inV = inCell
			case "t":
				inT = inCell && ctype == "inlineStr"
			}
		case xml.CharData:
			if inV || inT {
				val.Write(t)
			}
		case xml.EndElement:
			switch t.Name.Local {
			case "v":
				inV = false
			case "t":
				inT = false
			case "c":
				if !inCell {
					break
				}
				inCell = false
				s := val.String()
				num := ctype == "" || ctype == "n"
				if ctype == "s" {
					idx, err := strconv.Atoi(strings.TrimSpace(s))
					if err != nil || idx < 0 || idx >= len(shared) {
						break
					}
					s = shared[idx]
				}
				if strings.TrimSpace(s) == "" || !cellKeyRe.MatchString(ref) {
					break
				}
				if *budget >= maxWorkbookCells || len(ws.Cells) >= maxStatementRows*maxStatementCols {
					ws.Partial = true
					break
				}
				col, row := splitAddr(ref)
				if row > maxStatementRows || col > maxStatementCols {
					ws.Partial = true
					break
				}
				if r := []rune(s); len(r) > maxStatementCell {
					s = string(r[:maxStatementCell])
				}
				*budget++
				ws.byRef[ref] = len(ws.Cells)
				ws.Cells = append(ws.Cells, Cell{Ref: ref, Row: row, Col: col, Text: s, Num: num})
				ws.MaxRow, ws.MaxCol = max(ws.MaxRow, row), max(ws.MaxCol, col)
			}
		}
	}
	sort.SliceStable(ws.Cells, func(i, j int) bool {
		if ws.Cells[i].Row != ws.Cells[j].Row {
			return ws.Cells[i].Row < ws.Cells[j].Row
		}
		return ws.Cells[i].Col < ws.Cells[j].Col
	})
	for i, c := range ws.Cells {
		ws.byRef[c.Ref] = i
	}
	return ws
}

// ColName and ParseRef expose the A1 helpers for citations ("B12" <-> col 2, row 12).
func ColName(c int) string { return colName(c) }

// ParseRef reads an A1 reference; ok is false for anything else.
func ParseRef(ref string) (col, row int, ok bool) {
	ref = strings.ToUpper(strings.TrimSpace(ref))
	if !cellKeyRe.MatchString(ref) {
		return 0, 0, false
	}
	col, row = splitAddr(ref)
	return col, row, true
}

// Range returns the cells of a "A1" or "A1:C5" area, in reading order (bounded to 400 cells).
func (s *WorkSheet) Range(area string) ([]Cell, bool) {
	a, b, two := strings.Cut(strings.ToUpper(strings.TrimSpace(area)), ":")
	c1, r1, ok := ParseRef(a)
	if !ok {
		return nil, false
	}
	c2, r2 := c1, r1
	if two {
		if c2, r2, ok = ParseRef(b); !ok {
			return nil, false
		}
	}
	if c2 < c1 {
		c1, c2 = c2, c1
	}
	if r2 < r1 {
		r1, r2 = r2, r1
	}
	var out []Cell
	for _, c := range s.Cells {
		if c.Row >= r1 && c.Row <= r2 && c.Col >= c1 && c.Col <= c2 {
			out = append(out, c)
			if len(out) >= 400 {
				break
			}
		}
	}
	return out, true
}
