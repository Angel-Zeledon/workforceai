package desk

import (
	"sort"
	"strings"
	"unicode"

	"aiworkforce/backend/internal/textfold"
)

// What the agent is handed: at most MaxPassages pieces of at most PassageChars each. When every published document fits
// in the budget the agent gets all of them (a small policy needs no ranking), otherwise the pieces that share the most
// words with the question.
const (
	MaxPassages  = 8
	PassageChars = 1400
	budgetChars  = MaxPassages * PassageChars
	maxDocs      = 60
)

type chunk struct {
	doc   string
	text  string
	score int
	order int
}

// Passages picks what the agent may read. Documents are cut at paragraph or sentence boundaries.
func Passages(docs []Doc, question string) []Passage {
	if len(docs) > maxDocs {
		docs = docs[:maxDocs]
	}
	terms := textfold.Terms(question, 24)
	var all []chunk
	total := 0
	for di, d := range docs {
		for ci, c := range split(d.Text, PassageChars) {
			all = append(all, chunk{doc: d.Name, text: c, score: score(c, terms), order: di*10000 + ci})
			total += len([]rune(c))
		}
	}
	if len(all) == 0 {
		return nil
	}
	if total <= budgetChars && len(all) <= MaxPassages {
		return toPassages(all)
	}
	sort.SliceStable(all, func(i, j int) bool { return all[i].score > all[j].score })
	keep := all
	if len(keep) > MaxPassages {
		keep = keep[:MaxPassages]
	}
	if keep[0].score == 0 {
		return nil // nothing of the published documents shares a word with the question
	}
	keep = dropZero(keep)
	sort.SliceStable(keep, func(i, j int) bool { return keep[i].order < keep[j].order }) // documents read in their order
	return toPassages(keep)
}

func dropZero(c []chunk) []chunk {
	out := c[:0:0]
	for _, x := range c {
		if x.score > 0 {
			out = append(out, x)
		}
	}
	return out
}

func toPassages(c []chunk) []Passage {
	out := make([]Passage, 0, len(c))
	for _, x := range c {
		out = append(out, Passage{Doc: x.doc, Text: x.text})
	}
	return out
}

func score(text string, terms []string) int {
	if len(terms) == 0 {
		return 0
	}
	words := map[string]bool{}
	for _, w := range strings.FieldsFunc(textfold.Fold(text), func(r rune) bool { return !(unicode.IsLetter(r) || unicode.IsDigit(r)) }) {
		words[w] = true
		if len(w) > 5 { // a crude stem: «vacaciones» and «vacacion» share their first letters
			words[w[:len(w)-1]] = true
		}
	}
	n := 0
	for _, t := range terms {
		if words[t] || len(t) > 5 && words[t[:len(t)-1]] {
			n++
		}
	}
	return n
}

// split cuts a text into pieces of at most max runes, at paragraph breaks when it can.
func split(text string, max int) []string {
	text = strings.TrimSpace(text)
	if text == "" {
		return nil
	}
	var out []string
	var cur []rune
	flush := func() {
		if s := strings.TrimSpace(string(cur)); s != "" {
			out = append(out, s)
		}
		cur = cur[:0]
	}
	for _, para := range strings.Split(text, "\n") {
		p := []rune(strings.TrimSpace(para))
		if len(p) == 0 {
			continue
		}
		for len(p) > max { // a paragraph longer than a piece
			if len(cur) > 0 {
				flush()
			}
			cut := max
			for i := max; i > max/2; i-- {
				if p[i-1] == '.' || p[i-1] == ' ' {
					cut = i
					break
				}
			}
			cur = append(cur, p[:cut]...)
			flush()
			p = p[cut:]
		}
		if len(cur)+len(p)+1 > max {
			flush()
		}
		if len(cur) > 0 {
			cur = append(cur, '\n')
		}
		cur = append(cur, p...)
	}
	flush()
	return out
}

// sensitive are the subjects a person of the department answers, never the agent: a published policy does not settle
// them and a wrong answer hurts. Spanish, English and Portuguese, compared without accents.
var sensitive = []string{
	"acoso", "hostigamiento", "denuncia", "denunciar", "discriminacion", "despido", "despedir", "despedido",
	"demandar", "me demandan", "embarazo", "embarazada", "enfermedad", "diagnostico", "licencia medica", "incapacidad",
	"mi salario", "mi sueldo", "mi nomina", "mi expediente", "mi evaluacion", "mi contrato", "mi finiquito", "mi liquidacion",
	"harassment", "complaint", "discrimination", "fired", "dismissal", "lawsuit", "pregnan", "medical leave", "disability",
	"my salary", "my pay", "my file", "my review", "my contract", "my severance",
	"assedio", "demissao", "gravidez", "meu salario", "meu contrato",
}

// LooksSensitive reports whether the question is about something a person must answer. The agent is never asked.
func LooksSensitive(question string) bool {
	q := " " + textfold.Fold(question) + " "
	for _, w := range sensitive {
		if strings.Contains(q, w) {
			return true
		}
	}
	return false
}
