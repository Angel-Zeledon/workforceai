package finrules

import (
	"context"
	"sort"
	"strings"
	"time"
)

// Sanctions and PEP screening of a new client. There is NO live list here: the company loads the lists it is bound
// to (OFAC, EU, UN, local, PEP) or connects its own provider behind Screener. Without lists the status is
// ScreenUnverified, shown as «sin verificar»: it is never read as «sin coincidencias».

// Screening statuses.
const (
	ScreenUnverified = "unverified"          // no list was available: nothing was checked
	ScreenClear      = "clear"               // checked against at least one list, no coincidence
	ScreenMatch      = "potential_match"     // a coincidence: a person from compliance must decide
	ScreenCleared    = "cleared"             // a person reviewed the coincidence and cleared it
	ScreenBlocked    = "blocked"             // a person confirmed the coincidence
	ScreenAccepted   = "accepted_unverified" // a person accepted, in writing, to work without a list
)

// List kinds.
const (
	KindSanctions = "sanctions"
	KindPEP       = "pep"
)

// ListEntry is one name of a list (a person or an entity) with its known aliases.
type ListEntry struct {
	Name    string   `json:"name"`
	Aliases []string `json:"aliases,omitempty"`
	ID      string   `json:"id,omitempty"` // tax or registry number, when the list has it
	Country string   `json:"country,omitempty"`
}

// List is a list the company loaded, with the version that makes the result reproducible.
type List struct {
	Name     string      `json:"name"` // «OFAC SDN», «Lista interna»…
	Kind     string      `json:"kind"` // sanctions | pep
	Version  string      `json:"version"`
	LoadedAt time.Time   `json:"loaded_at"`
	Test     bool        `json:"test,omitempty"` // a fake list for demos and tests: its answer never counts as a real check
	Entries  []ListEntry `json:"entries"`
}

// Subject is who is screened: the client, its beneficial owners and representatives.
type Subject struct {
	Names []string
	TaxID string
}

// Hit is a coincidence with a list entry.
type Hit struct {
	List    string  `json:"list"`
	Kind    string  `json:"kind"`
	Entry   string  `json:"entry"`
	Matched string  `json:"matched"` // the name of the subject that matched
	Score   float64 `json:"score"`
}

// ListInfo says which lists a result came from.
type ListInfo struct {
	Name    string `json:"name"`
	Kind    string `json:"kind"`
	Version string `json:"version"`
	Test    bool   `json:"test,omitempty"`
}

// Result is the answer of a screening.
type Result struct {
	Status string     `json:"status"`
	Lists  []ListInfo `json:"lists,omitempty"`
	Hits   []Hit      `json:"hits,omitempty"`
	At     time.Time  `json:"at"`
	// Source names who answered: «listas de la empresa» or the connector of the company.
	Source string `json:"source"`
}

// Screener is what answers a screening. The company's own connector implements it; LocalScreener serves the lists
// the company loaded.
type Screener interface {
	Screen(ctx context.Context, s Subject) (Result, error)
}

// MatchThreshold is the similarity from which two names count as a coincidence.
const MatchThreshold = 0.86

// LocalScreener checks a subject against the lists the company loaded.
type LocalScreener struct {
	Lists []List
	Now   func() time.Time
}

// Screen implements Screener. With no list (or only test lists) the status is unverified: a test list proves the
// mechanism, never the client.
func (l LocalScreener) Screen(_ context.Context, s Subject) (Result, error) {
	now := time.Now().UTC()
	if l.Now != nil {
		now = l.Now()
	}
	res := Result{At: now, Source: "listas de la empresa"}
	real := 0
	for _, ls := range l.Lists {
		res.Lists = append(res.Lists, ListInfo{Name: ls.Name, Kind: ls.Kind, Version: ls.Version, Test: ls.Test})
		if !ls.Test {
			real++
		}
		for _, e := range ls.Entries {
			for _, n := range s.Names {
				if sc := bestScore(n, e); sc >= MatchThreshold {
					res.Hits = append(res.Hits, Hit{List: ls.Name, Kind: ls.Kind, Entry: e.Name, Matched: n, Score: sc})
				}
			}
			if s.TaxID != "" && e.ID != "" && Fold(s.TaxID) == Fold(e.ID) {
				res.Hits = append(res.Hits, Hit{List: ls.Name, Kind: ls.Kind, Entry: e.Name, Matched: s.TaxID, Score: 1})
			}
		}
	}
	sort.SliceStable(res.Hits, func(i, j int) bool { return res.Hits[i].Score > res.Hits[j].Score })
	switch {
	case len(res.Hits) > 0:
		res.Status = ScreenMatch
	case real == 0:
		res.Status = ScreenUnverified
	default:
		res.Status = ScreenClear
	}
	return res, nil
}

func bestScore(name string, e ListEntry) float64 {
	best := nameScore(name, e.Name)
	for _, a := range e.Aliases {
		if s := nameScore(name, a); s > best {
			best = s
		}
	}
	return best
}

// nameScore compares two names ignoring case, accents, punctuation, the order of the words and legal suffixes. A
// name that contains every word of the other counts as a full coincidence (a person listed with two surnames and
// written with one).
func nameScore(a, b string) float64 {
	ta, tb := nameTokens(a), nameTokens(b)
	if len(ta) == 0 || len(tb) == 0 {
		return 0
	}
	if len(ta) >= 2 && len(tb) >= 2 && (subset(ta, tb) || subset(tb, ta)) {
		return 1
	}
	ja, jb := strings.Join(sortedCopy(ta), " "), strings.Join(sortedCopy(tb), " ")
	return similarity(ja, jb)
}

var nameNoise = map[string]bool{"sa": true, "de": true, "cv": true, "sas": true, "srl": true, "ltda": true, "inc": true, "llc": true, "ltd": true,
	"corp": true, "co": true, "gmbh": true, "sl": true, "spa": true, "sac": true, "the": true, "y": true, "and": true, "del": true, "la": true, "el": true,
	"da": true, "do": true, "dos": true, "e": true, "van": true, "von": true}

func nameTokens(s string) []string {
	var out []string
	for _, w := range strings.Fields(Fold(strings.ReplaceAll(s, ".", ""))) {
		if !nameNoise[w] {
			out = append(out, w)
		}
	}
	return out
}

func sortedCopy(in []string) []string {
	out := append([]string(nil), in...)
	sort.Strings(out)
	return out
}

func subset(small, big []string) bool {
	set := map[string]bool{}
	for _, w := range big {
		set[w] = true
	}
	for _, w := range small {
		if !set[w] {
			return false
		}
	}
	return true
}

// similarity is 1 - levenshtein/len, in [0,1].
func similarity(a, b string) float64 {
	if a == b {
		return 1
	}
	ra, rb := []rune(a), []rune(b)
	n := max(len(ra), len(rb))
	if n == 0 {
		return 1
	}
	prev := make([]int, len(rb)+1)
	cur := make([]int, len(rb)+1)
	for j := range prev {
		prev[j] = j
	}
	for i := 1; i <= len(ra); i++ {
		cur[0] = i
		for j := 1; j <= len(rb); j++ {
			c := 1
			if ra[i-1] == rb[j-1] {
				c = 0
			}
			cur[j] = min(prev[j]+1, cur[j-1]+1, prev[j-1]+c)
		}
		prev, cur = cur, prev
	}
	return 1 - float64(prev[len(rb)])/float64(n)
}

// TestList is a fake list for demos and tests, clearly marked: its entries are invented and its answer never
// counts as a real check (a result that only used it is «sin verificar»).
func TestList() List {
	return List{Name: "Lista de prueba (ficticia)", Kind: KindSanctions, Version: "test-1", LoadedAt: time.Date(2026, 1, 1, 0, 0, 0, 0, time.UTC), Test: true,
		Entries: []ListEntry{
			{Name: "Ivan Petrov Sanctionov", Aliases: []string{"Ivan P. Sanctionov"}},
			{Name: "Corporacion Ficticia Sancionada SA de CV", ID: "CFS010101AB1"},
		}}
}
