package finreport

import (
	"archive/zip"
	"bytes"
	"io"
	"strings"

	"aiworkforce/backend/internal/bankstmt"
	"aiworkforce/backend/internal/safexml"
)

// readRows turns a CSV/TSV or xlsx file into rows of text for the column mapper. xlsx is read from its first sheet with
// the shared strings; no formula is evaluated (only the cached value is read) and the zip is bounded.
func readRows(s Source) ([][]string, error) {
	if len(s.Data) >= 4 && bytes.Equal(s.Data[:4], []byte("PK\x03\x04")) {
		return readXLSXRows(s.Data)
	}
	return bankstmt.ReadDelimited(s.Data)
}

const maxPart = 64 << 20

func readXLSXRows(data []byte) ([][]string, error) {
	zr, err := zip.NewReader(bytes.NewReader(data), int64(len(data)))
	if err != nil {
		return nil, err
	}
	var shared []string
	var sheet []byte
	files := map[string]*zip.File{}
	for _, f := range zr.File {
		files[f.Name] = f
	}
	read := func(name string) ([]byte, error) {
		f := files[name]
		if f == nil {
			return nil, nil
		}
		if f.UncompressedSize64 > maxPart || (f.CompressedSize64 > 0 && f.UncompressedSize64/f.CompressedSize64 > 1000) {
			return nil, io.ErrUnexpectedEOF
		}
		rc, err := f.Open()
		if err != nil {
			return nil, err
		}
		defer rc.Close()
		b, err := io.ReadAll(io.LimitReader(rc, maxPart+1))
		if err != nil || len(b) > maxPart {
			return nil, io.ErrUnexpectedEOF
		}
		return b, nil
	}
	if b, err := read("xl/sharedStrings.xml"); err == nil && b != nil {
		shared = parseShared(b)
	}
	for i := 1; i <= 20 && sheet == nil; i++ {
		if b, err := read("xl/worksheets/sheet" + itoa(i) + ".xml"); err != nil {
			return nil, err
		} else if b != nil {
			sheet = b
		}
	}
	if sheet == nil {
		return nil, io.ErrUnexpectedEOF
	}
	return parseSheet(sheet, shared)
}

func itoa(i int) string {
	if i < 10 {
		return string(rune('0' + i))
	}
	return string(rune('0'+i/10)) + string(rune('0'+i%10))
}

func parseShared(b []byte) []string {
	var out []string
	var cur strings.Builder
	in := false
	_ = safexml.Walk(b, safexml.Limits{MaxBytes: maxPart, MaxDepth: 12, MaxTokens: 8_000_000, MaxValue: 100_000, MaxAttrs: 16, MaxElement: 4_000_000}, func(e safexml.Event) error {
		switch e.Kind {
		case safexml.Start:
			if e.Name == "si" {
				cur.Reset()
				in = true
			}
		case safexml.Text:
			if in && e.Path[len(e.Path)-1] == "t" {
				cur.WriteString(e.Text)
			}
		case safexml.End:
			if e.Name == "si" {
				out = append(out, cur.String())
				in = false
			}
		}
		return nil
	})
	return out
}

func colIndex(ref string) int {
	n := 0
	for _, r := range ref {
		if r >= 'A' && r <= 'Z' {
			n = n*26 + int(r-'A'+1)
		} else {
			break
		}
	}
	return n - 1
}

func parseSheet(b []byte, shared []string) ([][]string, error) {
	var rows [][]string
	var row []string
	var typ, ref string
	var val strings.Builder
	var inline strings.Builder
	err := safexml.Walk(b, safexml.Limits{MaxBytes: maxPart, MaxDepth: 12, MaxTokens: 20_000_000, MaxValue: 100_000, MaxAttrs: 16, MaxElement: 10_000_000}, func(e safexml.Event) error {
		switch e.Kind {
		case safexml.Start:
			switch e.Name {
			case "row":
				row = row[:0:0]
			case "c":
				typ, ref = e.Attrs["t"], e.Attrs["r"]
				val.Reset()
				inline.Reset()
			}
		case safexml.Text:
			switch e.Path[len(e.Path)-1] {
			case "v":
				val.WriteString(e.Text)
			case "t":
				if e.In("is") {
					inline.WriteString(e.Text)
				}
			}
		case safexml.End:
			switch e.Name {
			case "c":
				ci := colIndex(ref)
				if ci < 0 || ci > 200 {
					return nil
				}
				for len(row) <= ci {
					row = append(row, "")
				}
				v := val.String()
				switch typ {
				case "s":
					if i := atoi(v); i >= 0 && i < len(shared) {
						v = shared[i]
					}
				case "inlineStr":
					v = inline.String()
				}
				row[ci] = v
			case "row":
				rows = append(rows, append([]string(nil), row...))
				if len(rows) > bankstmt.MaxEntries+100 {
					return io.ErrShortBuffer
				}
			}
		}
		return nil
	})
	if err != nil && err != io.ErrShortBuffer {
		return nil, err
	}
	return rows, nil
}

func atoi(s string) int {
	n := 0
	for _, r := range s {
		if r < '0' || r > '9' {
			return -1
		}
		n = n*10 + int(r-'0')
	}
	return n
}
