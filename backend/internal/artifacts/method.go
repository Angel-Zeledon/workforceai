package artifacts

import (
	"bytes"
	"context"
	"encoding/json"
	"fmt"
	"regexp"
	"sort"
	"strings"

	"aiworkforce/backend/internal/domain"
)

// The visible method of a spreadsheet (competitive review 2026-12, item 21): every formula cell of the sheet, told in
// plain language («Total = suma de B2:B11»), so a person who does not read formulas can follow how a figure was reached
// and then download the workbook WITH those formulas (GET /artifacts/{id}/export?format=xlsx already writes them, not
// only the values). Nothing is evaluated here: the formulas are the ones the sheet holds, already passed by guardFormula.

// MethodStep is one formula cell, in words.
type MethodStep struct {
	Sheet   string `json:"sheet"`
	Cell    string `json:"cell"`
	Label   string `json:"label,omitempty"`  // what the person calls it: the header of the column or the name at the start of the row
	Formula string `json:"formula"`          // as in the workbook, without "="
	Text    string `json:"text"`             // the plain-language sentence
	Value   any    `json:"value,omitempty"`  // the figure it gives now
	Import  bool   `json:"import,omitempty"` // takes a figure from another artifact (not described cell by cell)
}

// MethodResult is the method of one version of a sheet.
type MethodResult struct {
	ArtifactID string       `json:"artifact_id"`
	Version    int          `json:"version"`
	Title      string       `json:"title"`
	Steps      []MethodStep `json:"steps"`
	// Truncated: the sheet has more formulas than are listed.
	Truncated bool `json:"truncated,omitempty"`
	// Formulas / Values: how many cells hold a formula and how many hold a typed-in figure.
	Formulas int `json:"formulas"`
	Values   int `json:"values"`
}

const maxMethodSteps = 200

var (
	fnWords = map[string]map[string]string{
		"es": {"SUM": "suma de", "AVERAGE": "promedio de", "MIN": "mínimo de", "MAX": "máximo de", "COUNT": "cantidad de números en", "ABS": "valor absoluto de", "ROUND": "redondeo de", "IF": "si se cumple"},
		"en": {"SUM": "sum of", "AVERAGE": "average of", "MIN": "lowest of", "MAX": "highest of", "COUNT": "count of numbers in", "ABS": "absolute value of", "ROUND": "rounding of", "IF": "if it holds"},
		"pt": {"SUM": "soma de", "AVERAGE": "média de", "MIN": "mínimo de", "MAX": "máximo de", "COUNT": "quantidade de números em", "ABS": "valor absoluto de", "ROUND": "arredondamento de", "IF": "se for verdade"},
	}
	importWords = map[string]string{"es": "toma una cifra de otro documento", "en": "takes a figure from another document", "pt": "pega um valor de outro documento"}
	fnCall      = regexp.MustCompile(`(?i)\b(SUM|AVERAGE|MIN|MAX|COUNT|ABS|ROUND|IF)\s*\(`)
	cellRe      = regexp.MustCompile(`^([A-Z]{1,3})([1-9][0-9]{0,6})$`)
)

func methodLocale(l string) string {
	if _, ok := fnWords[l]; ok {
		return l
	}
	return "es"
}

// describeFormula turns a formula into words: functions are named, the rest (cells, ranges, operators) stays as the
// person sees it in the sheet.
func describeFormula(f, locale string) string {
	locale = methodLocale(locale)
	f = strings.TrimSpace(strings.TrimPrefix(f, "="))
	if strings.Contains(strings.ToUpper(f), "AIW_REF") {
		return importWords[locale]
	}
	words := fnWords[locale]
	out := fnCall.ReplaceAllStringFunc(f, func(m string) string {
		name := strings.ToUpper(strings.TrimSpace(strings.TrimSuffix(m, "(")))
		return words[name] + " ("
	})
	out = strings.NewReplacer("*", " × ", "/", " ÷ ", "^", " ^ ").Replace(out)
	out = strings.Join(strings.Fields(out), " ")
	return out
}

// Method describes the formulas of a sheet version. Only sheets have a method; the caller already checked that the
// person may read the artifact (Get applies the same rule as every other read).
func (s *Service) Method(ctx context.Context, id string, version int, locale string) (MethodResult, error) {
	a, err := s.Get(ctx, id, version)
	if err != nil {
		return MethodResult{}, err
	}
	if a.Kind != KindSheet {
		return MethodResult{}, fmt.Errorf("%w: a %s artifact has no formulas", domain.ErrInvalid, a.Kind)
	}
	root := map[string]any{}
	dec := json.NewDecoder(bytes.NewReader(a.Content))
	dec.UseNumber()
	if err := dec.Decode(&root); err != nil {
		return MethodResult{}, fmt.Errorf("%w: unreadable content", domain.ErrInvalid)
	}
	res := MethodResult{ArtifactID: a.ID, Version: a.Version, Title: a.Title, Steps: []MethodStep{}}
	res.Steps, res.Formulas, res.Values, res.Truncated = methodOf(root, locale)
	return res, nil
}

func methodOf(root map[string]any, locale string) (steps []MethodStep, formulas, values int, truncated bool) {
	steps = []MethodStep{}
	for _, sh := range asList(root["sheets"]) {
		sm := asMap(sh)
		name := asStr(sm["name"])
		cells := asMap(sm["cells"])
		keys := make([]string, 0, len(cells))
		for k := range cells {
			if cellKeyRe.MatchString(k) {
				keys = append(keys, k)
			}
		}
		sort.Slice(keys, func(i, j int) bool {
			ci, ri := splitAddr(keys[i])
			cj, rj := splitAddr(keys[j])
			if ri != rj {
				return ri < rj
			}
			return ci < cj
		})
		for _, k := range keys {
			c := asMap(cells[k])
			f := asStr(c["f"])
			if f == "" || guardFormula(f) != nil {
				if v := c["v"]; v != nil {
					values++
				}
				continue
			}
			formulas++
			if len(steps) >= maxMethodSteps {
				truncated = true
				continue
			}
			imp := strings.Contains(strings.ToUpper(f), "AIW_REF")
			steps = append(steps, MethodStep{Sheet: name, Cell: k, Label: labelOf(cells, k), Formula: strings.TrimPrefix(f, "="),
				Text: describeFormula(f, locale), Value: scalar(c["v"]), Import: imp})
		}
	}
	return steps, formulas, values, truncated
}

// labelOf is what a person calls a cell: the text at the start of its row, else the header of its column.
func labelOf(cells map[string]any, key string) string {
	m := cellRe.FindStringSubmatch(key)
	if m == nil {
		return ""
	}
	text := func(k string) string {
		s := strings.TrimSpace(asStr(asMap(cells[k])["v"]))
		if s == "" || len([]rune(s)) > 60 || strings.HasPrefix(s, "=") {
			return ""
		}
		return s
	}
	if m[1] != "A" {
		if s := text("A" + m[2]); s != "" {
			return s
		}
	}
	if m[2] != "1" {
		return text(m[1] + "1")
	}
	return ""
}
