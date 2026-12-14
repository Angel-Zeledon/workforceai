package drive

import (
	"context"
	"io"
	"strings"
	"unicode/utf8"

	"aiworkforce/backend/internal/artifacts"
)

// Anchors of the passages the search returns (chunk hits): a PDF passage already knows its page; a passage of a
// spreadsheet is located in the real workbook (sheet and cells) from the text of the chunk, so that what the agent
// cites is «Ventas, B12:D14» and not a line number of an extraction.

// RefOf is the reference an agent cites for a place of a file: "file:<path>#<fragment>".
func RefOf(path string, a Anchor) string {
	if !a.Valid() {
		return "file:" + path
	}
	return "file:" + path + "#" + a.Fragment()
}

// AnchorOfHit gives the anchor of a passage of a file, ok=false when the format has no places to point to.
// The caller already checked that the agent may read the file.
func (s *Service) AnchorOfHit(ctx context.Context, h ChunkHit) (Anchor, bool) {
	switch {
	case h.Page > 0 && isPDFName(h.Path):
		return Anchor{Kind: AnchorPage, Page: h.Page}, true
	case strings.EqualFold(extOf(h.Path), ".xlsx"):
		return s.sheetAnchorOfHit(ctx, h)
	}
	return Anchor{}, false
}

func (s *Service) sheetAnchorOfHit(ctx context.Context, h ChunkHit) (Anchor, bool) {
	f, err := s.GetFile(ctx, h.FileID)
	if err != nil {
		return Anchor{}, false
	}
	x, _, err := s.FullText(ctx, f, h.Version, 0)
	if err != nil || !x.Extracted {
		return Anchor{}, false
	}
	rs := []rune(x.Text)
	if h.Start < 0 || h.End <= h.Start || h.Start >= len(rs) {
		return Anchor{}, false
	}
	lines := nonEmptyLines(string(rs[h.Start:min(h.End, len(rs))]))
	if len(lines) == 0 {
		return Anchor{}, false
	}
	rc, _, err := s.Open(ctx, f, h.Version)
	if err != nil {
		return Anchor{}, false
	}
	defer rc.Close()
	data, err := io.ReadAll(io.LimitReader(rc, MaxExtractBytes+1))
	if err != nil || int64(len(data)) > MaxExtractBytes {
		return Anchor{}, false
	}
	wb, err := artifacts.ReadWorkbook(data)
	if err != nil {
		return Anchor{}, false
	}
	first, last := lines[0], lines[len(lines)-1]
	for _, ws := range wb.Sheets {
		rows := rowTexts(ws)
		r1 := findRow(rows, first, 0)
		if r1 == 0 {
			continue
		}
		r2 := r1
		if len(lines) > 1 {
			if r := findRow(rows, last, r1); r > 0 {
				r2 = r
			}
		}
		c2 := 1
		for _, c := range ws.Cells {
			if c.Row >= r1 && c.Row <= r2 {
				c2 = max(c2, c.Col)
			}
		}
		rng := "A" + itoa(r1) + ":" + artifacts.ColName(c2) + itoa(r2)
		if r1 == r2 && c2 == 1 {
			rng = "A" + itoa(r1)
		}
		return Anchor{Kind: AnchorSheet, Sheet: ws.Name, Range: rng}, true
	}
	return Anchor{}, false
}

func itoa(n int) string {
	var b [20]byte
	i := len(b)
	for n >= 10 {
		i--
		b[i] = byte('0' + n%10)
		n /= 10
	}
	i--
	b[i] = byte('0' + n)
	return string(b[i:])
}

func nonEmptyLines(s string) []string {
	var out []string
	for _, l := range strings.Split(s, "\n") {
		if t := strings.TrimRight(l, "\t \r"); strings.TrimSpace(t) != "" {
			out = append(out, t)
		}
	}
	return out
}

// rowTexts serializes every row like the text extraction does (cells in column order, tab separated, tabs and
// newlines inside a cell turned into spaces).
func rowTexts(ws *artifacts.WorkSheet) map[int]string {
	rep := strings.NewReplacer("\t", " ", "\n", " ", "\r", " ")
	out := map[int]string{}
	cur, col := 0, 0
	var b strings.Builder
	flush := func() {
		if cur > 0 {
			out[cur] = strings.TrimRight(b.String(), "\t ")
		}
	}
	for _, c := range ws.Cells {
		if c.Row != cur {
			flush()
			cur, col = c.Row, 0
			b.Reset()
		}
		for col < c.Col-1 {
			b.WriteByte('\t')
			col++
		}
		b.WriteString(rep.Replace(c.Text))
		col = c.Col
		if utf8.RuneCountInString(b.String()) > 5000 {
			b.Reset()
		}
	}
	flush()
	return out
}

// findRow finds the first row after `after` whose text is the given line.
func findRow(rows map[int]string, line string, after int) int {
	best := 0
	for r, t := range rows {
		if r >= after && (after == 0 || r >= after) && t == line && (best == 0 || r < best) {
			best = r
		}
	}
	return best
}
