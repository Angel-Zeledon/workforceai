package application

import (
	"context"
	"regexp"
	"strconv"
	"strings"

	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/fileplace"
)

// Exact places and review signals of the evidence chain (competitive review 2026-12, items 6 and 20).
//
// A citation to a file may name the place inside it ("file:/Legal/contrato.pdf#p=7"). The backend never takes that on
// trust: it reads the place from the version of the file the task really read and checks that the cited figure is
// there. A page that does not hold the passage, a sheet that does not exist, a cell of a file the task never saw: all
// of them end «not verified» and clickable for nobody. The same reading feeds the signals the person sees next to the
// deliverable: every figure is «con fuente», «calculado» (with its formula) or «sin fuente — revísalo».

// FileLocation is what a file really holds at a place.
type FileLocation struct {
	Found   bool
	Reason  string // no_such_page | no_such_sheet | no_such_cell | no_such_slide | not_paged | unreadable
	Text    string // the text of the page, the cells of the range or the slide (bounded)
	FromOCR bool   // the page is a scan read by OCR
}

// FileLocator reads a place inside a file version for the citation check. The file is always one the task read
// (the check starts from what the task saw), so the permission of the agent has already been applied.
type FileLocator interface {
	LocateInFile(ctx context.Context, org, fileID string, version int, a fileplace.Anchor) (FileLocation, error)
}

// SetFileLocator installs the reader of places (nil: a citation with a place can only be verified up to the file).
func (o *Orchestrator) SetFileLocator(l FileLocator) { o.citeLoc = l }

// SetDocValidity installs the check of the validity of documents (Operations and IT: a procedure or policy past its review
// date, or replaced). A citation to such a document is never verified: it ends «not verified» with ReasonExpired. nil: every
// document counts as in force.
func (o *Orchestrator) SetDocValidity(expired func(ctx context.Context, org, path string) bool) {
	o.docExpired = expired
}

// place checks the cited place of a file: it must exist and hold the figure. It fills the place into src.
func (v citationCheck) place(src *domain.CitationSource, fileID string, version int, a fileplace.Anchor, value string) (checked bool, reason string) {
	if v.o.citeLoc == nil {
		return false, "" // the file was read; the place cannot be checked here, so it is not claimed
	}
	loc, err := v.o.citeLoc.LocateInFile(v.ctx, v.o.org(v.ctx), fileID, version, a)
	if err != nil || (!loc.Found && loc.Reason == "unreadable") {
		return false, "" // cannot read it now: the file-level verification stands, without the place
	}
	if !loc.Found {
		return false, ReasonNoSuchPlace
	}
	if !(containsFigure(loc.Text, value) || containsText(loc.Text, value)) {
		return false, ReasonLocationMismatch
	}
	switch a.Kind {
	case fileplace.Page:
		src.Page = a.Page
	case fileplace.Sheet:
		src.Sheet, src.Range = a.Sheet, a.Range
	case fileplace.Slide:
		src.Slide = a.Slide
	}
	src.FromOCR = loc.FromOCR
	return true, ""
}

// containsText: the value, as text, appears in the located text (case and spacing aside).
func containsText(text, value string) bool {
	fold := func(s string) string { return strings.ToLower(strings.Join(strings.Fields(s), " ")) }
	v := fold(value)
	return len(v) >= 3 && strings.Contains(fold(text), v)
}

// ---- method ----

const (
	maxMethodSteps = 12
	maxMethodText  = 240
)

// cleanMethod bounds what the runtime declared as the steps of an analysis: plain one-line texts, at most 12, no
// control characters. The steps are shown as declared by the agent (the UI says so); they are never executed.
func cleanMethod(in []string) []string {
	var out []string
	for _, s := range in {
		s = oneLine(s, maxMethodText)
		if s == "" {
			continue
		}
		out = append(out, s)
		if len(out) >= maxMethodSteps {
			break
		}
	}
	return out
}

// ---- signals ----

var (
	currencyNear = regexp.MustCompile(`(?i)(?:[$€£¥]\s*\d|\d\s*(?:usd|eur|mxn|cop|pen|ars|clp|brl|gbp|pesos|dolares|dólares|euros|reales|soles)\b)`)
	figureToken  = regexp.MustCompile(`(?:[$€£¥]\s?)?[-−]?\d[\d.,]*\d%?|(?:[$€£¥]\s?)?[-−]?\d%?`)
)

// significant says whether a number written in a text is a figure a person would check: an amount, a percentage, a
// large count or a decimal; not a year, a list marker, a day of the month or a small count.
func significant(tok string, n figure, surrounding string) bool {
	t := strings.TrimSpace(tok)
	if strings.ContainsAny(t, "%$€£¥") {
		return true
	}
	if n.pct {
		return true
	}
	abs := n.n
	if abs < 0 {
		abs = -abs
	}
	digits := strings.Map(func(r rune) rune {
		if r >= '0' && r <= '9' {
			return r
		}
		return -1
	}, t)
	if len(digits) == 4 && !strings.ContainsAny(t, ".,") && abs >= 1900 && abs <= 2100 {
		return false // a year
	}
	if strings.ContainsAny(t, ".,") && abs != float64(int64(abs)) {
		return true // a decimal
	}
	if currencyNear.MatchString(surrounding) {
		return abs >= 10
	}
	return abs >= 100
}

type figureSpot struct {
	tok, value, label, where string
	n                        figure
}

// figuresOf lists the figures written in the deliverable, where they are, deduplicated by value.
func figuresOf(o domain.StructuredOutput) []figureSpot {
	var out []figureSpot
	seen := map[string]bool{}
	scan := func(text, where, label string) {
		for _, loc := range figureToken.FindAllStringIndex(text, 40) {
			tok := strings.TrimSpace(text[loc[0]:loc[1]])
			if r := []rune(text[:loc[0]]); len(r) > 0 && (isLetterOrDigit(r[len(r)-1])) {
				continue // "Q3", "ISO9001", "A4": part of a word
			}
			digitsOnly := strings.Trim(tok, "$€£¥ %-−")
			f, ok := parseNumber(digitsOnly)
			if !ok {
				continue
			}
			f.pct = strings.HasSuffix(tok, "%")
			ctx := text[max(loc[0]-12, 0):min(loc[1]+14, len(text))]
			if !significant(tok, f, ctx) {
				continue
			}
			key := strconv.FormatFloat(f.n, 'f', -1, 64)
			if f.pct {
				key += "%"
			}
			if seen[key] {
				continue
			}
			seen[key] = true
			out = append(out, figureSpot{tok: tok, value: tok, label: label, where: where, n: f})
			if len(out) >= 60 {
				return
			}
		}
	}
	scan(o.Summary, "summary", "")
	for _, s := range o.Findings {
		scan(s, "finding", "")
	}
	for _, s := range o.Recommendations {
		scan(s, "recommendation", "")
	}
	keys := make([]string, 0, len(o.Metrics))
	for k := range o.Metrics {
		keys = append(keys, k)
	}
	sortStrings(keys)
	for _, k := range keys {
		switch x := o.Metrics[k].(type) {
		case float64:
			scan(strconv.FormatFloat(x, 'f', -1, 64), "metric", k)
		case int:
			scan(strconv.Itoa(x), "metric", k)
		case string:
			scan(x, "metric", k)
		}
	}
	return out
}

func isLetterOrDigit(r rune) bool {
	return r >= '0' && r <= '9' || r >= 'a' && r <= 'z' || r >= 'A' && r <= 'Z' || r >= 0xC0 && r != 0xD7 && r != 0xF7
}

func sortStrings(s []string) {
	for i := 1; i < len(s); i++ {
		for j := i; j > 0 && s[j] < s[j-1]; j-- {
			s[j], s[j-1] = s[j-1], s[j]
		}
	}
}

// buildSignals marks every figure of the output: «sourced» when a verified citation names it, «calculated» when the
// citation is arithmetic the backend redid, «unsupported» otherwise (a citation that failed keeps its reason). The
// figures that were cited but are not in the text (the agent cited a figure it did not write) are listed too, so a
// failed citation never disappears from view.
func buildSignals(o domain.StructuredOutput) *domain.ReviewSignals {
	spots := figuresOf(o)
	cites := o.Citations
	used := make([]bool, len(cites))
	sig := &domain.ReviewSignals{Items: []domain.Signal{}}
	add := func(s domain.Signal) {
		sig.Items = append(sig.Items, s)
		switch s.Status {
		case domain.SignalSourced:
			sig.Sourced++
		case domain.SignalCalculated:
			sig.Calculated++
		default:
			sig.Unsupported++
		}
	}
	for _, sp := range spots {
		best := -1
		for i, c := range cites {
			if !containsFigure(sp.value, c.Value) && !sameFigure(sp.value, c.Value) {
				continue
			}
			if best < 0 || c.Status == domain.CitationVerified && cites[best].Status != domain.CitationVerified {
				best = i
			}
		}
		s := domain.Signal{Value: sp.value, Label: sp.label, Where: sp.where, Status: domain.SignalUnsupported}
		if best >= 0 {
			used[best] = true
			c := cites[best]
			if s.Label == "" {
				s.Label = c.Label
			}
			switch {
			case c.Status == domain.CitationVerified && c.Kind == CiteCalc:
				s.Status = domain.SignalCalculated
				s.Method = strings.TrimPrefix(c.Ref, "calc:")
				s.Source = c.Source
			case c.Status == domain.CitationVerified:
				s.Status, s.Source = domain.SignalSourced, c.Source
			default:
				s.Reason = c.Reason
			}
		}
		add(s)
	}
	for i, c := range cites {
		if used[i] || c.Value == "" {
			continue
		}
		s := domain.Signal{Value: c.Value, Label: c.Label, Where: "citation", Status: domain.SignalUnsupported, Reason: c.Reason}
		switch {
		case c.Status == domain.CitationVerified && c.Kind == CiteCalc:
			s.Status, s.Method, s.Source, s.Reason = domain.SignalCalculated, strings.TrimPrefix(c.Ref, "calc:"), c.Source, ""
		case c.Status == domain.CitationVerified:
			s.Status, s.Source, s.Reason = domain.SignalSourced, c.Source, ""
		}
		add(s)
	}
	if len(sig.Items) == 0 {
		return nil
	}
	sig.Banner = sig.Unsupported > 0
	if len(sig.Items) > 60 {
		sig.Items = sig.Items[:60]
	}
	return sig
}
