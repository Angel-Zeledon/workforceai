package academy

import (
	"crypto/rand"
	"math/big"
	"sort"
)

// randN returns a uniform number in [0, n).
func randN(n int) int {
	if n <= 1 {
		return 0
	}
	v, err := rand.Int(rand.Reader, big.NewInt(int64(n)))
	if err != nil {
		return 0
	}
	return int(v.Int64())
}

func shuffle[T any](xs []T) {
	for i := len(xs) - 1; i > 0; i-- {
		j := randN(i + 1)
		xs[i], xs[j] = xs[j], xs[i]
	}
}

// Draw picks the n questions of one attempt and shuffles their options. Modules are visited round-robin in a random
// order taking a random unused question of each, so every attempt covers the route instead of clustering in one
// module; the final order is shuffled too. The first option of the bank is the right one: the index of the right one
// in the order shown is stored in Item.Correct.
func Draw(b Bank, n int) []Item {
	pools := map[string][]Question{}
	var order []string
	for _, q := range b.Questions {
		if _, ok := pools[q.Module]; !ok {
			order = append(order, q.Module)
		}
		pools[q.Module] = append(pools[q.Module], q)
	}
	for _, p := range pools {
		shuffle(p)
	}
	shuffle(order)
	var picked []Question
	for len(picked) < n {
		progressed := false
		for _, m := range order {
			if len(picked) >= n {
				break
			}
			if p := pools[m]; len(p) > 0 {
				picked = append(picked, p[len(p)-1])
				pools[m] = p[:len(p)-1]
				progressed = true
			}
		}
		if !progressed {
			break
		}
	}
	shuffle(picked)
	items := make([]Item, 0, len(picked))
	for _, q := range picked {
		perm := make([]int, len(q.Options))
		for i := range perm {
			perm[i] = i
		}
		shuffle(perm)
		it := Item{ID: q.ID, Module: q.Module, Q: q.Q, Options: make([]string, len(perm))}
		for pos, orig := range perm {
			it.Options[pos] = q.Options[orig]
			if orig == 0 {
				it.Correct = pos
			}
		}
		items = append(items, it)
	}
	return items
}

// ModuleScore is the result of one module.
type ModuleScore struct {
	Module string `json:"module"`
	Right  int    `json:"right"`
	Total  int    `json:"total"`
}

// Grade scores answers (index shown, nil = blank) against the items of an attempt.
func Grade(items []Item, answers []*int) (score int, byModule []ModuleScore) {
	acc := map[string]*ModuleScore{}
	for i, it := range items {
		m := acc[it.Module]
		if m == nil {
			m = &ModuleScore{Module: it.Module}
			acc[it.Module] = m
		}
		m.Total++
		if i < len(answers) && answers[i] != nil && *answers[i] == it.Correct {
			m.Right++
			score++
		}
	}
	for _, m := range acc {
		byModule = append(byModule, *m)
	}
	sort.Slice(byModule, func(i, j int) bool { return byModule[i].Module < byModule[j].Module })
	if byModule == nil {
		byModule = []ModuleScore{}
	}
	return score, byModule
}
