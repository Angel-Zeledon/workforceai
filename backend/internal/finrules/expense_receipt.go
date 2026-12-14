package finrules

import (
	"regexp"
	"strings"
)

// ReceiptReading is what could be read from the text of a receipt photo (the OCR gives the text; this reads the figures).
// It never guesses silently: Doubts lists what the person must confirm.
type ReceiptReading struct {
	Line   ExpenseLine `json:"line"`
	Doubts []string    `json:"doubts,omitempty"`
}

var (
	reUUID   = regexp.MustCompile(`(?i)\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b`)
	reDateA  = regexp.MustCompile(`\b(\d{4})-(\d{2})-(\d{2})\b`)
	reDateB  = regexp.MustCompile(`\b(\d{1,2})[/.-](\d{1,2})[/.-](\d{4})\b`)
	reTotal  = regexp.MustCompile(`(?i)(?:total|importe total|a pagar|total a pagar|amount due|grand total)\D{0,12}([0-9][0-9.,\s]*[0-9])`)
	reAnyAmt = regexp.MustCompile(`\b([0-9]{1,3}(?:[.,\s][0-9]{3})*[.,][0-9]{2})\b`)
)

var categoryWords = []struct {
	cat   string
	words []string
}{
	{"hospedaje", []string{"hotel", "hospedaje", "habitacion", "alojamiento", "posada"}},
	{"transporte", []string{"taxi", "uber", "didi", "gasolina", "combustible", "caseta", "peaje", "vuelo", "boleto", "autobus", "estacionamiento", "parking"}},
	{"comida", []string{"restaurante", "restaurant", "cafe", "cafeteria", "tacos", "comida", "desayuno", "cena", "bar", "menu", "propina", "consumo"}},
}

// ReadReceiptText turns the text of one receipt into an expense line. person is who uploaded it; defaultCurrency the
// currency of the policy's country when the receipt does not say.
func ReadReceiptText(text, person, defaultCurrency string, row int) ReceiptReading {
	rr := ReceiptReading{Line: ExpenseLine{Row: row, Person: person, Receipt: true, Currency: defaultCurrency}}
	f := fold1(text)
	if strings.TrimSpace(f) == "" {
		rr.Doubts = append(rr.Doubts, "No se pudo leer texto en la foto: súbela más clara o captura el gasto a mano.")
		return rr
	}
	if m := reDateA.FindStringSubmatch(text); m != nil {
		rr.Line.Date = m[1] + "-" + m[2] + "-" + m[3]
	} else if m := reDateB.FindStringSubmatch(text); m != nil {
		rr.Line.Date = normDate(m[1] + "/" + m[2] + "/" + m[3])
	} else {
		rr.Doubts = append(rr.Doubts, "No se encontró la fecha del gasto.")
	}
	// the amount: the one next to «total»; otherwise the largest figure with cents (and say so)
	if m := reTotal.FindAllStringSubmatch(text, -1); len(m) > 0 {
		if n, ok := ParseNumber(strings.ReplaceAll(m[len(m)-1][1], " ", "")); ok {
			rr.Line.Amount = n
		}
	}
	if rr.Line.Amount == 0 {
		var best float64
		for _, m := range reAnyAmt.FindAllStringSubmatch(text, -1) {
			if n, ok := ParseNumber(strings.ReplaceAll(m[1], " ", "")); ok && n > best {
				best = n
			}
		}
		rr.Line.Amount = best
		if best > 0 {
			rr.Doubts = append(rr.Doubts, "No encontré la palabra «total»: tomé el importe más grande; confírmalo.")
		} else {
			rr.Doubts = append(rr.Doubts, "No se encontró el importe.")
		}
	}
	for cur, words := range map[string][]string{"USD": {"usd", "us$", "dolares"}, "EUR": {"eur", "€", "euros"}, "MXN": {"mxn", "pesos"}} {
		for _, w := range words {
			if strings.Contains(f, w) {
				rr.Line.Currency = cur
			}
		}
	}
	rr.Line.Category = "otros"
	for _, c := range categoryWords {
		for _, w := range c.words {
			if strings.Contains(" "+f+" ", " "+w) {
				rr.Line.Category = c.cat
				break
			}
		}
		if rr.Line.Category != "otros" {
			break
		}
	}
	if rr.Line.Category == "otros" {
		rr.Doubts = append(rr.Doubts, "No pude saber la categoría del gasto: se tomó como «otros».")
	}
	if reUUID.MatchString(text) || strings.Contains(f, "folio fiscal") || strings.Contains(f, "cfdi") {
		rr.Line.Fiscal = true
	}
	rr.Line.Description = strings.TrimSpace(strings.SplitN(strings.TrimSpace(text), "\n", 2)[0])
	return rr
}
