package drive

import (
	"archive/zip"
	"bytes"
	"context"
	"encoding/xml"
	"io"
	"regexp"
	"sort"
	"strconv"
	"strings"
	"unicode"
	"unicode/utf8"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/artifacts"
)

// Exact places inside a file (competitive review 2026-12, item 6): a citation does not say «this file» but «this file,
// version 3, page 7» (PDF, scans), «sheet Ventas, cell B12» (xlsx) or «slide 4» (pptx), and the viewer opens right
// there with the passage highlighted. An anchor travels as a fragment of the file reference an agent cites
// ("file:/Legal/contrato.pdf#p=7", "file:/Finanzas/q3.xlsx#sheet=Ventas!B12", "...pptx#slide=4").
//
// Locate reads the place from the file itself (never from a cache of the agent's words), so a citation to a page that
// does not hold the passage is caught: the caller compares the located text with the quote. Locate does NOT decide who
// may read the file: the caller (the HTTP route, the citation check) already did, and a file out of reach never gets here.

// Anchor kinds.
const (
	AnchorPage  = "page"
	AnchorSheet = "sheet"
	AnchorSlide = "slide"
)

// Anchor is a place inside one version of a file.
type Anchor struct {
	Kind  string `json:"kind"`
	Page  int    `json:"page,omitempty"`  // page: 1-based
	Sheet string `json:"sheet,omitempty"` // sheet: the name of the worksheet
	Range string `json:"range,omitempty"` // sheet: "B12" or "B12:D14"
	Slide int    `json:"slide,omitempty"` // slide: 1-based
}

// Fragment is the compact form that follows "#" in a file reference.
func (a Anchor) Fragment() string {
	switch a.Kind {
	case AnchorPage:
		return "p=" + strconv.Itoa(a.Page)
	case AnchorSheet:
		return "sheet=" + a.Sheet + "!" + a.Range
	case AnchorSlide:
		return "slide=" + strconv.Itoa(a.Slide)
	}
	return ""
}

// Valid says the anchor is well formed (the bounds of a real file are checked by Locate).
func (a Anchor) Valid() bool {
	switch a.Kind {
	case AnchorPage:
		return a.Page >= 1 && a.Page <= 100000
	case AnchorSheet:
		if a.Sheet == "" || len(a.Sheet) > 80 || strings.ContainsFunc(a.Sheet, unicode.IsControl) {
			return false
		}
		_, ok := parseArea(a.Range)
		return ok
	case AnchorSlide:
		return a.Slide >= 1 && a.Slide <= 10000
	}
	return false
}

type area struct{ c1, r1, c2, r2 int }

func parseArea(s string) (area, bool) {
	a, b, two := strings.Cut(strings.ToUpper(strings.TrimSpace(s)), ":")
	c1, r1, ok := artifacts.ParseRef(a)
	if !ok {
		return area{}, false
	}
	c2, r2 := c1, r1
	if two {
		if c2, r2, ok = artifacts.ParseRef(b); !ok {
			return area{}, false
		}
	}
	if c2 < c1 {
		c1, c2 = c2, c1
	}
	if r2 < r1 {
		r1, r2 = r2, r1
	}
	return area{c1, r1, c2, r2}, true
}

// ParseFragment reads "p=7", "page=7", "sheet=Ventas!B12:D14" or "slide=4".
func ParseFragment(frag string) (Anchor, bool) {
	k, v, ok := strings.Cut(strings.TrimSpace(frag), "=")
	if !ok {
		return Anchor{}, false
	}
	v = strings.TrimSpace(v)
	var a Anchor
	switch strings.ToLower(strings.TrimSpace(k)) {
	case "p", "page", "pag", "pagina":
		n, err := strconv.Atoi(v)
		if err != nil {
			return Anchor{}, false
		}
		a = Anchor{Kind: AnchorPage, Page: n}
	case "sheet", "hoja":
		i := strings.LastIndex(v, "!")
		if i <= 0 {
			return Anchor{}, false
		}
		a = Anchor{Kind: AnchorSheet, Sheet: strings.Trim(strings.TrimSpace(v[:i]), "'"), Range: strings.ToUpper(strings.TrimSpace(v[i+1:]))}
	case "slide", "diapositiva":
		n, err := strconv.Atoi(v)
		if err != nil {
			return Anchor{}, false
		}
		a = Anchor{Kind: AnchorSlide, Slide: n}
	default:
		return Anchor{}, false
	}
	return a, a.Valid()
}

// SplitRef splits "<target>#<fragment>"; ok is false when there is no (valid) anchor and the target is the whole ref.
func SplitRef(ref string) (target string, a Anchor, ok bool) {
	i := strings.LastIndex(ref, "#")
	if i < 0 {
		return ref, Anchor{}, false
	}
	a, ok = ParseFragment(ref[i+1:])
	if !ok {
		return ref, Anchor{}, false
	}
	return ref[:i], a, true
}

// ---- the located passage ----

// Span is a stretch of Located.Text, in characters.
type Span struct {
	Start int `json:"start"`
	End   int `json:"end"`
}

// Region is a rectangle on a page, in fractions of the page (0..1).
type Region = application.OCRBox

// LocatedCell is one cell of the window of a sheet.
type LocatedCell struct {
	Ref  string `json:"ref"`
	Text string `json:"text"`
	// In: the cell belongs to the cited range; Hit: it also holds the quote.
	In  bool `json:"in,omitempty"`
	Hit bool `json:"hit,omitempty"`
}

// LocatedRow is one row of the window of a sheet.
type LocatedRow struct {
	Row    int           `json:"row"`
	Header bool          `json:"header,omitempty"`
	Cells  []LocatedCell `json:"cells"`
}

// Located is what the file really holds at an anchor.
type Located struct {
	Found   bool   `json:"found"`
	Kind    string `json:"kind"`
	Version int    `json:"version"`
	// Reason when not found: no_such_page | no_such_sheet | no_such_cell | no_such_slide | not_paged | unreadable
	Reason string `json:"reason,omitempty"`
	Page   int    `json:"page,omitempty"`
	Pages  int    `json:"pages,omitempty"`
	Sheet  string `json:"sheet,omitempty"`
	Range  string `json:"range,omitempty"`
	Slide  int    `json:"slide,omitempty"`
	Slides int    `json:"slides,omitempty"`
	// Text is the text of the page, slide or range (bounded); Highlights mark the quote inside it.
	Text       string `json:"text,omitempty"`
	Highlights []Span `json:"highlights,omitempty"`
	// Regions are the places of the page where the quote was read (a scan read by OCR).
	Regions []Region `json:"regions,omitempty"`
	// FromOCR: the page has no text layer and its text comes from the structured reading of the scan.
	FromOCR bool `json:"from_ocr,omitempty"`
	// Rows is the window of a sheet around the range (with its header row).
	Rows []LocatedRow `json:"rows,omitempty"`
	// Contains: the quote (if any was given) is in the located text.
	Contains bool `json:"contains"`
}

const maxLocatedText = 6000

// Locate reads the place an anchor points to in a version of a file (0 = current) and marks where the quote is.
func (s *Service) Locate(ctx context.Context, f File, version int, a Anchor, quote string) (Located, error) {
	if !a.Valid() {
		return Located{Kind: a.Kind, Reason: "unreadable"}, nil
	}
	rc, v, err := s.Open(ctx, f, version)
	if err != nil {
		return Located{}, err
	}
	defer rc.Close()
	lim := readLimit(f.Name)
	if a.Kind == AnchorSheet || a.Kind == AnchorSlide {
		lim = MaxExtractBytes
	}
	data, err := io.ReadAll(io.LimitReader(rc, lim+1))
	if err != nil {
		return Located{}, err
	}
	if int64(len(data)) > lim {
		return Located{Kind: a.Kind, Version: v.Version, Reason: "unreadable"}, nil
	}
	var out Located
	switch {
	case a.Kind == AnchorPage && isPDFName(f.Name):
		out = s.locatePage(ctx, f, v.Version, data, a)
	case a.Kind == AnchorPage && IsImageName(f.Name) && a.Page == 1:
		out = s.locateOCRPage(ctx, f, v.Version, 1, 1)
	case a.Kind == AnchorSheet && strings.EqualFold(extOf(f.Name), ".xlsx"):
		out = locateSheet(data, a, quote)
	case a.Kind == AnchorSlide && strings.EqualFold(extOf(f.Name), ".pptx"):
		out = locateSlide(data, a)
	default:
		return Located{Kind: a.Kind, Version: v.Version, Reason: "not_paged"}, nil
	}
	out.Kind, out.Version = a.Kind, v.Version
	if out.Found && a.Kind != AnchorSheet {
		out.Highlights = findQuote(out.Text, quote)
		out.Contains = strings.TrimSpace(quote) == "" || len(out.Highlights) > 0
		if len(out.Regions) > 0 && strings.TrimSpace(quote) != "" {
			out.Regions = s.regionsOf(ctx, f, v.Version, a.Page, quote, out.Regions)
		}
	}
	return out, nil
}

// pageBody returns the text of page n of a text with "[page N]" markers (and how many pages it knows of).
func pageBody(text string, n int) (string, int, bool) {
	ms := pageMarker.FindAllStringSubmatchIndex(text, -1)
	maxN := 0
	body, found := "", false
	for i, m := range ms {
		p, err := strconv.Atoi(text[m[2]:m[3]])
		if err != nil {
			continue
		}
		maxN = max(maxN, p)
		if p != n {
			continue
		}
		end := len(text)
		if i+1 < len(ms) {
			end = ms[i+1][0]
		}
		body, found = strings.TrimSpace(text[m[1]:end]), true
	}
	return body, maxN, found
}

func (s *Service) locatePage(ctx context.Context, f File, version int, data []byte, a Anchor) Located {
	x := extractPDF(data, readExtractCap, nil)
	if !x.Extracted {
		return Located{Reason: "unreadable"}
	}
	x = s.withOCR(ctx, f, version, x)
	body, _, found := pageBody(x.Text, a.Page)
	if !found {
		return Located{Reason: "no_such_page", Pages: x.Pages}
	}
	out := Located{Found: true, Page: a.Page, Pages: x.Pages, Text: cutText(body)}
	if strings.HasPrefix(body, "(no text layer") {
		out.Text = ""
	}
	if s.ocr != nil {
		if p, ok, _ := s.ocr.Page(ctx, s.org(ctx), f.ID, version, a.Page); ok && body == strings.TrimSpace(p.Text()) {
			out.FromOCR = true
			for _, l := range p.Lines {
				if l.Box.Valid() {
					out.Regions = append(out.Regions, l.Box)
				}
			}
		}
	}
	return out
}

func (s *Service) locateOCRPage(ctx context.Context, f File, version, page, pages int) Located {
	if s.ocr == nil {
		return Located{Reason: "unreadable"}
	}
	p, ok, err := s.ocr.Page(ctx, s.org(ctx), f.ID, version, page)
	if err != nil || !ok {
		return Located{Reason: "unreadable"}
	}
	out := Located{Found: true, Page: page, Pages: pages, Text: cutText(p.Text()), FromOCR: true}
	for _, l := range p.Lines {
		if l.Box.Valid() {
			out.Regions = append(out.Regions, l.Box)
		}
	}
	return out
}

// regionsOf narrows the regions of a page to the lines and tables that hold the quote (all of them when none does).
func (s *Service) regionsOf(ctx context.Context, f File, version, page int, quote string, all []Region) []Region {
	p, ok, err := s.ocr.Page(ctx, s.org(ctx), f.ID, version, page)
	if err != nil || !ok {
		return all
	}
	var hit []Region
	for _, l := range p.Lines {
		if l.Box.Valid() && len(findQuote(l.Text, quote)) > 0 {
			hit = append(hit, l.Box)
		}
	}
	for _, t := range p.Tables {
		if t.Box.Valid() && len(findQuote(joinRows(t.Rows), quote)) > 0 {
			hit = append(hit, t.Box)
		}
	}
	return hit
}

func joinRows(rows [][]string) string {
	var b strings.Builder
	for _, r := range rows {
		b.WriteString(strings.Join(r, "\t"))
		b.WriteByte('\n')
	}
	return b.String()
}

func cutText(s string) string {
	if utf8.RuneCountInString(s) <= maxLocatedText {
		return s
	}
	return string([]rune(s)[:maxLocatedText])
}

func locateSheet(data []byte, a Anchor, quote string) Located {
	wb, err := artifacts.ReadWorkbook(data)
	if err != nil {
		return Located{Reason: "unreadable"}
	}
	ws := wb.Sheet(a.Sheet)
	if ws == nil {
		return Located{Reason: "no_such_sheet"}
	}
	ar, _ := parseArea(a.Range)
	if ar.r1 > ws.MaxRow || ar.c1 > ws.MaxCol {
		return Located{Reason: "no_such_cell", Sheet: ws.Name}
	}
	in, _ := ws.Range(a.Range)
	out := Located{Found: true, Sheet: ws.Name, Range: strings.ToUpper(a.Range)}
	var texts []string
	hit := map[string]bool{}
	for _, c := range in {
		texts = append(texts, c.Text)
		if strings.TrimSpace(quote) != "" && cellHolds(c.Text, quote) {
			hit[c.Ref] = true
		}
	}
	out.Text = cutText(strings.Join(texts, "\t"))
	out.Contains = strings.TrimSpace(quote) == "" || len(hit) > 0
	// the window: the header row, then the rows of the range with one row of context on each side
	rows := map[int]bool{}
	if ar.r1 > 1 {
		rows[1] = true
	}
	for r := max(ar.r1-1, 1); r <= min(ar.r2+1, ar.r1+30); r++ {
		rows[r] = true
	}
	order := make([]int, 0, len(rows))
	for r := range rows {
		order = append(order, r)
	}
	sort.Ints(order)
	byRow := map[int][]artifacts.Cell{}
	for _, c := range ws.Cells {
		if rows[c.Row] && c.Col <= max(ar.c2+4, 12) {
			byRow[c.Row] = append(byRow[c.Row], c)
		}
	}
	for _, r := range order {
		lr := LocatedRow{Row: r, Header: r == 1 && ar.r1 > 1}
		for _, c := range byRow[r] {
			lc := LocatedCell{Ref: c.Ref, Text: c.Text}
			lc.In = c.Row >= ar.r1 && c.Row <= ar.r2 && c.Col >= ar.c1 && c.Col <= ar.c2
			lc.Hit = hit[c.Ref]
			lr.Cells = append(lr.Cells, lc)
		}
		if len(lr.Cells) > 0 {
			out.Rows = append(out.Rows, lr)
		}
	}
	if len(in) == 0 {
		out.Found, out.Reason = false, "no_such_cell"
	}
	return out
}

// cellHolds says whether a cell holds the quoted passage or figure.
func cellHolds(cell, quote string) bool { return len(findQuote(cell, quote)) > 0 }

var slideName = regexp.MustCompile(`^ppt/slides/slide([0-9]+)\.xml$`)

func locateSlide(data []byte, a Anchor) Located {
	zr, err := zip.NewReader(bytes.NewReader(data), int64(len(data)))
	if err != nil || len(zr.File) > maxDocxEntries {
		return Located{Reason: "unreadable"}
	}
	var total uint64
	type sl struct {
		n int
		f *zip.File
	}
	var slides []sl
	for _, f := range zr.File {
		total += f.UncompressedSize64
		if m := slideName.FindStringSubmatch(f.Name); m != nil {
			n, _ := strconv.Atoi(m[1])
			slides = append(slides, sl{n, f})
		}
	}
	if total > maxDocxTotal || len(slides) == 0 {
		return Located{Reason: "unreadable"}
	}
	sort.Slice(slides, func(i, j int) bool { return slides[i].n < slides[j].n })
	if a.Slide > len(slides) {
		return Located{Reason: "no_such_slide", Slides: len(slides)}
	}
	f := slides[a.Slide-1].f
	if f.UncompressedSize64 > maxDocxPartBytes {
		return Located{Reason: "unreadable"}
	}
	rc, err := f.Open()
	if err != nil {
		return Located{Reason: "unreadable"}
	}
	defer rc.Close()
	d := xml.NewDecoder(io.LimitReader(rc, maxDocxPartBytes+1))
	d.Strict = false
	var b strings.Builder
	inT := false
	for {
		tok, err := d.Token()
		if err != nil {
			break
		}
		switch t := tok.(type) {
		case xml.StartElement:
			if t.Name.Local == "t" {
				inT = true
			}
		case xml.EndElement:
			switch t.Name.Local {
			case "t":
				inT = false
			case "p":
				b.WriteByte('\n')
			}
		case xml.CharData:
			if inT {
				b.Write(t)
			}
		}
		if b.Len() > maxLocatedText*4 {
			break
		}
	}
	return Located{Found: true, Slide: a.Slide, Slides: len(slides), Text: cutText(strings.TrimSpace(b.String()))}
}

// ---- finding the quote ----

// foldRunes lowercases and drops accents-insensitive differences that a model may introduce when quoting; whitespace
// runs become one space. It returns the folded runes and, for each, the index of the rune it came from in the original.
func foldRunes(s string) ([]rune, []int) {
	var out []rune
	var idx []int
	space := true
	i := 0
	for _, r := range s {
		switch {
		case unicode.IsSpace(r) || r == ' ':
			if !space {
				out, idx = append(out, ' '), append(idx, i)
				space = true
			}
		default:
			out, idx = append(out, unicode.ToLower(r)), append(idx, i)
			space = false
		}
		i++
	}
	if n := len(out); n > 0 && out[n-1] == ' ' {
		out, idx = out[:n-1], idx[:n-1]
	}
	return out, idx
}

// findQuote returns where the quote is in text (character offsets of the ORIGINAL text). A quote that is a figure
// ("$50,000", "24%") is found by its value too, whatever the thousands and decimal marks of the page.
func findQuote(text, quote string) []Span {
	quote = strings.TrimSpace(quote)
	if quote == "" || text == "" {
		return nil
	}
	ft, idx := foldRunes(text)
	fq, _ := foldRunes(quote)
	var spans []Span
	if len(fq) > 0 {
		for i := 0; i+len(fq) <= len(ft); i++ {
			if runesEq(ft[i:i+len(fq)], fq) {
				spans = append(spans, Span{Start: idx[i], End: idx[i+len(fq)-1] + 1})
				i += len(fq) - 1
				if len(spans) >= 20 {
					break
				}
			}
		}
	}
	if len(spans) > 0 {
		return spans
	}
	want, ok := quoteNumber(quote)
	if !ok {
		return nil
	}
	for _, m := range numberTok.FindAllStringIndex(text, 200) {
		if n, ok := quoteNumber(text[m[0]:m[1]]); ok && n == want {
			s := utf8.RuneCountInString(text[:m[0]])
			spans = append(spans, Span{Start: s, End: s + utf8.RuneCountInString(text[m[0]:m[1]])})
			if len(spans) >= 20 {
				break
			}
		}
	}
	return spans
}

func runesEq(a, b []rune) bool {
	for i := range a {
		if a[i] != b[i] {
			return false
		}
	}
	return true
}

var numberTok = regexp.MustCompile(`[-−]?\d[\d.,]*\d|[-−]?\d`)

// quoteNumber reads the main number of a text as a value in thousandths (so 1.234,50 and 1,234.50 are the same).
func quoteNumber(s string) (int64, bool) {
	tok := numberTok.FindString(s)
	if tok == "" {
		return 0, false
	}
	neg := strings.HasPrefix(tok, "-") || strings.HasPrefix(tok, "−")
	var digits strings.Builder
	for _, r := range tok {
		if r >= '0' && r <= '9' {
			digits.WriteRune(r)
		}
	}
	lastDot, lastComma := strings.LastIndex(tok, "."), strings.LastIndex(tok, ",")
	dec := -1
	switch {
	case lastDot >= 0 && lastComma >= 0:
		dec = max(lastDot, lastComma)
	case lastDot >= 0 || lastComma >= 0:
		sep, pos := byte('.'), lastDot
		if lastComma >= 0 {
			sep, pos = ',', lastComma
		}
		if strings.Count(tok, string(sep)) == 1 && len(tok)-pos-1 != 3 {
			dec = pos
		}
	}
	frac := 0
	if dec >= 0 {
		for _, r := range tok[dec+1:] {
			if r >= '0' && r <= '9' {
				frac++
			}
		}
	}
	n, err := strconv.ParseInt(digits.String(), 10, 64)
	if err != nil {
		return 0, false
	}
	for ; frac < 3; frac++ { // thousandths
		n *= 10
	}
	for ; frac > 3; frac-- {
		n /= 10
	}
	if neg {
		n = -n
	}
	return n, true
}
