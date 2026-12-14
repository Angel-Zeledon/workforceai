package bankstmt

import (
	"fmt"
	"strings"
	"unicode/utf8"

	"aiworkforce/backend/internal/fincents"
	"aiworkforce/backend/internal/safexml"
)

func trimLeftSpace(s string) string {
	return strings.TrimPrefix(strings.TrimLeft(strings.TrimPrefix(s, "\xef\xbb\xbf"), " \t\r\n"), "\xef\xbb\xbf")
}

func hasPrefixFold(s, p string) bool {
	return len(s) >= len(p) && strings.EqualFold(s[:len(p)], p)
}

func containsFold(s, sub string) bool {
	return strings.Contains(strings.ToLower(s), strings.ToLower(sub))
}

// containsLine reports whether a line of s starts with tag.
func containsLine(s, tag string) bool {
	if strings.HasPrefix(s, tag) {
		return true
	}
	return strings.Contains(s, "\n"+tag)
}

// looksNorma43 is true for text whose first non-empty line is an 80-column record of type 11.
func looksNorma43(s string) bool {
	for _, ln := range strings.Split(s, "\n") {
		ln = strings.TrimRight(ln, "\r")
		if strings.TrimSpace(ln) == "" {
			continue
		}
		n := utf8.RuneCountInString(ln)
		return strings.HasPrefix(ln, "11") && n >= 76 && n <= 82 && isDigits(ln[2:20])
	}
	return false
}

func isDigits(s string) bool {
	if s == "" {
		return false
	}
	for _, r := range s {
		if r < '0' || r > '9' {
			return false
		}
	}
	return true
}

// text returns the file as UTF-8: banks still send ISO-8859-1.
func text(data []byte) string {
	if len(data) >= 3 && data[0] == 0xef && data[1] == 0xbb && data[2] == 0xbf {
		data = data[3:]
	}
	if utf8.Valid(data) {
		return string(data)
	}
	return safexml.Latin1ToUTF8(data)
}

// yymmdd -> yyyy-mm-dd. Two-digit years 00-69 are 20xx, 70-99 are 19xx (documented pivot). ok is false for an
// impossible calendar date.
func isoFromYYMMDD(s string) (string, bool) {
	if len(s) != 6 || !isDigits(s) {
		return "", false
	}
	yy := int(s[0]-'0')*10 + int(s[1]-'0')
	y := 2000 + yy
	if yy >= 70 {
		y = 1900 + yy
	}
	return isoDate(y, int(s[2]-'0')*10+int(s[3]-'0'), int(s[4]-'0')*10+int(s[5]-'0'))
}

func isoDate(y, m, d int) (string, bool) {
	if m < 1 || m > 12 || d < 1 {
		return "", false
	}
	dim := [...]int{31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31}[m-1]
	if m == 2 && (y%4 == 0 && (y%100 != 0 || y%400 == 0)) {
		dim = 29
	}
	if d > dim {
		return "", false
	}
	return fmt.Sprintf("%04d-%02d-%02d", y, m, d), true
}

// swiftAmount reads "1234,56" (comma decimal, no grouping).
func swiftAmount(s string) (int64, bool) {
	if strings.Count(s, ",") > 1 || s == "" {
		return 0, false
	}
	return fincents.ParseXML(strings.Replace(s, ",", ".", 1))
}

func collapse(s string) string { return strings.Join(strings.Fields(s), " ") }

func clip(s string, n int) string {
	if len(s) <= n {
		return s
	}
	s = s[:n]
	for !utf8.ValidString(s) {
		s = s[:len(s)-1]
	}
	return s
}
