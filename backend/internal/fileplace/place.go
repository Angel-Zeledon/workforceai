// Package fileplace is the vocabulary of an exact place inside a file: «page 7» of a PDF or a scan, «sheet Ventas,
// cell B12» of a workbook, «slide 4» of a presentation. A citation carries it as a fragment of the file reference
// ("file:/Legal/contrato.pdf#p=7", "file:/Finanzas/q3.xlsx#sheet=Ventas!B12:D14", "...pptx#slide=4"). It is pure:
// no file is read here (internal/drive locates the place, internal/application checks the citation).
package fileplace

import (
	"regexp"
	"strconv"
	"strings"
	"unicode"
)

// Kinds of place.
const (
	Page  = "page"
	Sheet = "sheet"
	Slide = "slide"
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
	case Page:
		return "p=" + strconv.Itoa(a.Page)
	case Sheet:
		return "sheet=" + a.Sheet + "!" + a.Range
	case Slide:
		return "slide=" + strconv.Itoa(a.Slide)
	}
	return ""
}

// Valid says the anchor is well formed (the bounds of a real file are checked when it is located).
func (a Anchor) Valid() bool {
	switch a.Kind {
	case Page:
		return a.Page >= 1 && a.Page <= 100000
	case Sheet:
		if a.Sheet == "" || len(a.Sheet) > 80 || strings.ContainsFunc(a.Sheet, unicode.IsControl) {
			return false
		}
		_, ok := ParseArea(a.Range)
		return ok
	case Slide:
		return a.Slide >= 1 && a.Slide <= 10000
	}
	return false
}

// Area is a rectangle of cells (1-based, inclusive).
type Area struct{ C1, R1, C2, R2 int }

var a1 = regexp.MustCompile(`^([A-Z]{1,3})([1-9][0-9]{0,6})$`)

// ParseCell reads "B12" into column and row (1-based).
func ParseCell(ref string) (col, row int, ok bool) {
	m := a1.FindStringSubmatch(strings.ToUpper(strings.TrimSpace(ref)))
	if m == nil {
		return 0, 0, false
	}
	for _, ch := range m[1] {
		col = col*26 + int(ch-'A') + 1
	}
	row, _ = strconv.Atoi(m[2])
	return col, row, true
}

// ParseArea reads "B12" or "B12:D14".
func ParseArea(s string) (Area, bool) {
	a, b, two := strings.Cut(strings.ToUpper(strings.TrimSpace(s)), ":")
	c1, r1, ok := ParseCell(a)
	if !ok {
		return Area{}, false
	}
	c2, r2 := c1, r1
	if two {
		if c2, r2, ok = ParseCell(b); !ok {
			return Area{}, false
		}
	}
	if c2 < c1 {
		c1, c2 = c2, c1
	}
	if r2 < r1 {
		r1, r2 = r2, r1
	}
	return Area{c1, r1, c2, r2}, true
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
		a = Anchor{Kind: Page, Page: n}
	case "sheet", "hoja":
		i := strings.LastIndex(v, "!")
		if i <= 0 {
			return Anchor{}, false
		}
		a = Anchor{Kind: Sheet, Sheet: strings.Trim(strings.TrimSpace(v[:i]), "'"), Range: strings.ToUpper(strings.TrimSpace(v[i+1:]))}
	case "slide", "diapositiva":
		n, err := strconv.Atoi(v)
		if err != nil {
			return Anchor{}, false
		}
		a = Anchor{Kind: Slide, Slide: n}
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
