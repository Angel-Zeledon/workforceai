package recon

import (
	"fmt"
	"strings"

	"aiworkforce/backend/internal/fincents"
)

// refScore is how alike two references are, 0..1: equal after folding 1; one inside the other (at least 4 characters)
// 0.9; a shared token of 4+ characters with a digit in the reference or the description (an invoice number written
// in the bank concept) 0.85; otherwise the edit-distance ratio of the references.
func refScore(a, b Item) float64 {
	best := 0.0
	if a.nref == "" && b.nref == "" && (len(a.tok) == 0 || len(b.tok) == 0) {
		return 0
	}
	if a.nref != "" && b.nref != "" {
		switch {
		case a.nref == b.nref:
			return 1
		case min(len(a.nref), len(b.nref)) >= 4 && (strings.Contains(a.nref, b.nref) || strings.Contains(b.nref, a.nref)):
			best = 0.9
		default:
			la, lb := clipRunes(a.nref, 40), clipRunes(b.nref, 40)
			if l := max(len(la), len(lb)); l > 0 {
				best = 1 - float64(levenshtein(la, lb))/float64(l)
			}
			// a typo in the letters is tolerated; a different number is a different document (FAC-101 is not FAC-102)
			if da, db := digitsOf(a.nref), digitsOf(b.nref); da != db && (da != "" || db != "") {
				best = min(best, 0.5)
			}
		}
	}
	ta, tb := a.tok, b.tok
	for t := range ta {
		if tb[t] {
			return max(best, 0.85)
		}
	}
	// the reference of one inside the description of the other
	if a.nref != "" && len(a.nref) >= 4 && strings.Contains(b.ftext, a.nref) {
		return max(best, 0.85)
	}
	if b.nref != "" && len(b.nref) >= 4 && strings.Contains(a.ftext, b.nref) {
		return max(best, 0.85)
	}
	return best
}

func digitsOf(s string) string {
	var b strings.Builder
	for _, r := range s {
		if r >= '0' && r <= '9' {
			b.WriteRune(r)
		}
	}
	return strings.TrimLeft(b.String(), "0")
}

func clipRunes(s string, n int) []rune {
	r := []rune(s)
	if len(r) > n {
		r = r[:n]
	}
	return r
}

func tokens(s string) map[string]bool {
	out := map[string]bool{}
	var cur []rune
	flush := func() {
		if len(cur) >= 4 {
			t := strings.TrimLeft(strings.ToUpper(string(cur)), "0")
			hasDigit := false
			for _, c := range t {
				if c >= '0' && c <= '9' {
					hasDigit = true
				}
			}
			if hasDigit && len(t) >= 4 {
				out[t] = true
			}
		}
		cur = cur[:0]
	}
	for _, r := range s {
		if r >= '0' && r <= '9' || r >= 'a' && r <= 'z' || r >= 'A' && r <= 'Z' {
			cur = append(cur, r)
		} else {
			flush()
		}
	}
	flush()
	return out
}

func levenshtein(a, b []rune) int {
	if len(a) == 0 {
		return len(b)
	}
	if len(b) == 0 {
		return len(a)
	}
	prev := make([]int, len(b)+1)
	cur := make([]int, len(b)+1)
	for j := range prev {
		prev[j] = j
	}
	for i := 1; i <= len(a); i++ {
		cur[0] = i
		for j := 1; j <= len(b); j++ {
			cost := 1
			if a[i-1] == b[j-1] {
				cost = 0
			}
			cur[j] = min(prev[j]+1, cur[j-1]+1, prev[j-1]+cost)
		}
		prev, cur = cur, prev
	}
	return prev[len(b)]
}

// explain gives every item without a pair its reason.
func (r *Result) explain(usedA, usedB []bool) {
	sortedA, sortedB := sortedByAmount(r.A), sortedByAmount(r.B)
	absA, absB := map[int64][]int{}, map[int64][]int{}
	for i, it := range r.A {
		absA[fincents.Abs(it.Amount)] = append(absA[fincents.Abs(it.Amount)], i)
	}
	for j, it := range r.B {
		absB[fincents.Abs(it.Amount)] = append(absB[fincents.Abs(it.Amount)], j)
	}
	one := func(x Item, other []Item, otherUsed []bool, sortedOther []int, absOther map[int64][]int, labelOther string) Unmatched {
		u := Unmatched{Item: x}
		w := r.Opt
		// same amount (within tolerance), same sign
		usedHit, nearest, nearestDays := -1, -1, 1<<30
		eachInAmountRange(other, sortedOther, x.Amount, w.ToleranceCents, func(j int) {
			d := absInt(x.day - other[j].day)
			if otherUsed[j] {
				if d <= w.SuggestWindowDays && usedHit < 0 {
					usedHit = j
				}
				return
			}
			if d < nearestDays {
				nearest, nearestDays = j, d
			}
		})
		switch {
		case nearest >= 0:
			u.Code = "fecha_fuera"
			u.Reason = fmt.Sprintf("Hay un movimiento de %s con el mismo importe (%s, %s) pero queda fuera de la ventana de %d días.", labelOther, other[nearest].Date, other[nearest].Source, w.SuggestWindowDays)
			u.Args = []string{labelOther, other[nearest].Date, other[nearest].Source, fmt.Sprint(w.SuggestWindowDays)}
			if nearestDays <= w.SuggestWindowDays {
				u.Code = "sin_pareja"
				u.Reason = "Hay un movimiento con el mismo importe del otro lado que no se pudo emparejar con certeza."
			}
		case usedHit >= 0:
			u.Code = "ya_usado"
			u.Reason = fmt.Sprintf("El movimiento de %s con el mismo importe ya se emparejó con otro (%s).", labelOther, other[usedHit].Source)
			u.Args = []string{labelOther, other[usedHit].Source}
		default:
			// opposite sign, same absolute amount
			opp := -1
			for _, j := range absOther[fincents.Abs(x.Amount)] {
				if (other[j].Amount > 0) != (x.Amount > 0) && absInt(x.day-other[j].day) <= w.SuggestWindowDays {
					opp = j
					break
				}
			}
			if opp >= 0 {
				u.Code = "signo_invertido"
				u.Reason = fmt.Sprintf("Hay un movimiento de %s por el mismo importe pero con el signo contrario (%s): revisa si ese lado trae los signos al revés.", labelOther, other[opp].Source)
				u.Args = []string{labelOther, other[opp].Source}
				return u
			}
			// similar reference, different amount
			for j := range other {
				if absInt(x.day-other[j].day) <= w.SuggestWindowDays && refScore(x, other[j]) >= w.FuzzyMin {
					u.Code = "monto_distinto"
					u.Reason = fmt.Sprintf("Hay un movimiento de %s con la misma referencia (%s) pero por otro importe (diferencia %s).", labelOther, other[j].Source, fincents.Format(x.Amount-other[j].Amount))
					u.Args = []string{labelOther, other[j].Source, fincents.Format(x.Amount - other[j].Amount)}
					return u
				}
			}
			u.Code = "sin_contraparte"
			u.Reason = "No hay ningún movimiento de " + labelOther + " con ese importe."
			u.Args = []string{labelOther}
		}
		return u
	}
	for i, x := range r.A {
		if !usedA[i] {
			r.UnmatchedA = append(r.UnmatchedA, one(x, r.B, usedB, sortedB, absB, r.Opt.LabelB))
		}
	}
	for j, x := range r.B {
		if !usedB[j] {
			r.UnmatchedB = append(r.UnmatchedB, one(x, r.A, usedA, sortedA, absA, r.Opt.LabelA))
		}
	}
}

// signHint warns when many unmatched items would match with the other sign: a statement or ledger with reversed signs.
func (r *Result) signHint() {
	count := map[int64]int{}
	for _, u := range r.UnmatchedB {
		count[u.Item.Amount]++
	}
	hits := 0
	for _, u := range r.UnmatchedA {
		if count[-u.Item.Amount] > 0 && u.Item.Amount != 0 {
			count[-u.Item.Amount]--
			hits++
		}
	}
	lim := min(len(r.UnmatchedA), len(r.UnmatchedB))
	if hits >= 3 && hits*2 >= lim {
		r.Warnings = append(r.Warnings, fmt.Sprintf("%d movimientos sin pareja coinciden en importe con el signo contrario: parece que «%s» o «%s» trae los signos al revés (cargos como abonos). Invierte los signos de uno de los dos y vuelve a conciliar; no se cambió nada por tu cuenta.", hits, r.Opt.LabelA, r.Opt.LabelB))
	}
}

// FlipSigns returns the items with every amount negated (for the reversed-signs case).
func FlipSigns(items []Item) []Item {
	out := make([]Item, len(items))
	for i, it := range items {
		it.Amount = -it.Amount
		out[i] = it
	}
	return out
}
