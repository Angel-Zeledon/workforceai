package mytasks

import (
	"fmt"
	"regexp"
	"strconv"
	"strings"
	"unicode"

	"golang.org/x/text/runes"
	"golang.org/x/text/transform"
	"golang.org/x/text/unicode/norm"

	"aiworkforce/backend/internal/triggers"
)

// When is a schedule in the terms a person uses; the screen words it in the person's language, the server keeps the cron.
type When struct {
	Kind     string `json:"kind"`               // hourly | daily | weekdays | weekly | monthly
	Weekdays []int  `json:"weekdays,omitempty"` // 0 = Sunday (weekly)
	Day      int    `json:"day,omitempty"`      // 1-28 (monthly)
	Hour     int    `json:"hour"`
	Minute   int    `json:"minute"`
}

// Cron is the five-field expression of the schedule.
func (w When) Cron() string {
	switch w.Kind {
	case "hourly":
		return fmt.Sprintf("%d * * * *", w.Minute)
	case "weekdays":
		return fmt.Sprintf("%d %d * * 1-5", w.Minute, w.Hour)
	case "weekly":
		ds := make([]string, 0, len(w.Weekdays))
		for _, d := range w.Weekdays {
			ds = append(ds, strconv.Itoa(d))
		}
		return fmt.Sprintf("%d %d * * %s", w.Minute, w.Hour, strings.Join(ds, ","))
	case "monthly":
		return fmt.Sprintf("%d %d %d * *", w.Minute, w.Hour, w.Day)
	}
	return fmt.Sprintf("%d %d * * *", w.Minute, w.Hour)
}

// Proposal is what the assistant shows as a card before anything is saved.
type Proposal struct {
	Title       string `json:"title"`
	Instruction string `json:"instruction"`
	When        When   `json:"when"`
	Cron        string `json:"cron"`
	Timezone    string `json:"timezone"`
}

var fold = transform.Chain(norm.NFD, runes.Remove(runes.In(unicode.Mn)), norm.NFC)

// plain lower-cases and removes accents. It never changes the number of words, only letters.
func plain(s string) string {
	out, _, err := transform.String(fold, strings.ToLower(s))
	if err != nil {
		return strings.ToLower(s)
	}
	return out
}

var weekdayWords = []struct {
	words []string
	n     int
}{
	{[]string{"domingo", "sunday"}, 0}, {[]string{"lunes", "monday", "segunda-feira", "segunda"}, 1},
	{[]string{"martes", "tuesday", "terca-feira", "terca"}, 2}, {[]string{"miercoles", "wednesday", "quarta-feira", "quarta"}, 3},
	{[]string{"jueves", "thursday", "quinta-feira", "quinta"}, 4}, {[]string{"viernes", "friday", "sexta-feira", "sexta"}, 5},
	{[]string{"sabado", "saturday"}, 6},
}

var (
	reHour = regexp.MustCompile(`(?:a las?|a la|at|as|às|às)\s+(\d{1,2})(?:[:.h](\d{2}))?(?:\s*(am|pm|a\.m\.|p\.m\.|hrs?|horas|h)\b)?(?:\s+de la\s+(manana|tarde|noche)|\s+da\s+(manha|tarde|noite)|\s+in the\s+(morning|afternoon|evening))?`)
	reDay  = regexp.MustCompile(`(?:el\s+)?dia\s+(\d{1,2})\s+de cada mes|(?:cada mes|every month|todo mes|todos os meses|mensualmente|mensual|monthly)\s+(?:el\s+|on the\s+|no\s+)?(?:dia\s+|day\s+)?(\d{1,2})|(?:on the\s+)?(\d{1,2})(?:st|nd|rd|th)\s+of (?:every|each) month`)
)

var weeklyPhrases = []string{"cada ", "todos los ", "todas las ", "every ", "toda ", "todas ", "los ", "weekly", "semanal", "todo "}

// ParseSchedule reads a request like «cada lunes a las 9 mándame el resumen de ventas» (Spanish, English or Portuguese)
// and proposes the schedule and the task text. ok=false when the sentence does not ask for something recurring.
func ParseSchedule(text, tz string) (Proposal, bool) {
	orig := strings.TrimSpace(text)
	low := plain(orig)
	var w When
	var cut []string // phrases removed from the instruction

	hasTime := false
	if m := reHour.FindStringSubmatch(low); m != nil {
		h, _ := strconv.Atoi(m[1])
		min := 0
		if m[2] != "" {
			min, _ = strconv.Atoi(m[2])
		}
		ampm, part := m[3], m[4]+m[5]+m[6]
		if (ampm == "pm" || ampm == "p.m." || part == "tarde" || part == "noche" || part == "noite" || part == "afternoon" || part == "evening") && h < 12 {
			h += 12
		}
		if (ampm == "am" || ampm == "a.m.") && h == 12 {
			h = 0
		}
		if h > 23 || min > 59 {
			return Proposal{}, false
		}
		w.Hour, w.Minute, hasTime = h, min, true
		cut = append(cut, m[0])
	}
	if !hasTime {
		w.Hour = 9
	}

	switch {
	case containsAny(low, "cada hora", "every hour", "toda hora", "a cada hora", "hourly"):
		w.Kind, w.Hour = "hourly", 0
		cut = append(cut, "cada hora", "every hour", "toda hora", "a cada hora", "hourly")
	case containsAny(low, "de lunes a viernes", "entre semana", "dias habiles", "dias laborables", "weekdays", "every weekday", "monday to friday", "segunda a sexta", "dias uteis", "cada dia habil", "cada dia laborable"):
		w.Kind = "weekdays"
		cut = append(cut, "todos los dias habiles", "todos los dias laborables", "de lunes a viernes", "entre semana", "dias habiles", "dias laborables", "every weekday", "weekdays", "monday to friday", "segunda a sexta", "dias uteis", "cada dia habil", "cada dia laborable")
	case dayOfMonth(low) > 0:
		w.Kind, w.Day = "monthly", dayOfMonth(low)
		if loc := reDay.FindString(low); loc != "" {
			cut = append(cut, loc)
		}
	case containsAny(low, "primer dia del mes", "first day of the month", "first of the month", "primeiro dia do mes"):
		w.Kind, w.Day = "monthly", 1
		cut = append(cut, "el primer dia del mes", "primer dia del mes", "first day of the month", "first of the month", "primeiro dia do mes")
	case containsAny(low, "todos los dias", "cada dia", "diariamente", "diario", "diaria", "daily", "every day", "todos os dias", "cada manana", "every morning", "todas las mananas", "todas as manhas"):
		w.Kind = "daily"
		cut = append(cut, "todos los dias", "cada dia", "diariamente", "diario", "diaria", "daily", "every day", "todos os dias", "cada manana", "every morning", "todas las mananas", "todas as manhas")
	default:
		days := weeklyDays(low)
		if len(days) == 0 || !containsAny(low, weeklyPhrases...) {
			return Proposal{}, false
		}
		w.Kind, w.Weekdays = "weekly", days
	}
	cr := w.Cron()
	if _, err := triggers.ParseCron(cr); err != nil {
		return Proposal{}, false
	}
	instr := stripPhrases(orig, low, cut)
	if instr == "" {
		instr = orig
	}
	title := instr
	if rs := []rune(title); len(rs) > 60 {
		title = string(rs[:60]) + "…"
	}
	return Proposal{Title: title, Instruction: instr, When: w, Cron: cr, Timezone: tz}, true
}

func containsAny(s string, subs ...string) bool {
	for _, x := range subs {
		if strings.Contains(s, x) {
			return true
		}
	}
	return false
}

func dayOfMonth(low string) int {
	m := reDay.FindStringSubmatch(low)
	if m == nil {
		return 0
	}
	for _, g := range m[1:] {
		if g != "" {
			if n, _ := strconv.Atoi(g); n >= 1 && n <= 28 {
				return n
			}
		}
	}
	return 0
}

func weeklyDays(low string) []int {
	var out []int
	for _, d := range weekdayWords {
		for _, w := range d.words {
			if regexp.MustCompile(`\b` + regexp.QuoteMeta(w) + `s?\b`).MatchString(low) {
				out = append(out, d.n)
				break
			}
		}
	}
	return out
}

var connectors = map[string]bool{"cada": true, "todos": true, "todas": true, "los": true, "las": true, "every": true, "toda": true, "todo": true,
	"a": true, "at": true, "el": true, "on": true, "de": true, "y": true, "and": true, "e": true, "da": true, "do": true, "o": true}

// stripPhrases removes the schedule words from the original text, word by word (the folded text has the same words).
func stripPhrases(orig, low string, cut []string) string {
	words, lowWords := strings.Fields(orig), strings.Fields(low)
	if len(words) != len(lowWords) {
		return orig
	}
	drop := make([]bool, len(words))
	phrases := append([]string{}, cut...)
	for _, d := range weekdayWords {
		for _, w := range d.words {
			phrases = append(phrases, w, w+"s")
		}
	}
	norm := func(s string) string { return strings.Trim(s, ",.;:¡!¿?()") }
	for _, p := range phrases {
		pw := strings.Fields(p)
		for i := 0; len(pw) > 0 && i+len(pw) <= len(lowWords); i++ {
			ok := true
			for j := range pw {
				if norm(lowWords[i+j]) != norm(pw[j]) {
					ok = false
					break
				}
			}
			if ok {
				for j := range pw {
					drop[i+j] = true
				}
			}
		}
	}
	var kept []string
	for i, wd := range words {
		if !drop[i] {
			kept = append(kept, wd)
		}
	}
	for len(kept) > 0 && connectors[strings.ToLower(norm(kept[0]))] {
		kept = kept[1:]
	}
	for len(kept) > 0 && connectors[strings.ToLower(norm(kept[len(kept)-1]))] {
		kept = kept[:len(kept)-1]
	}
	return strings.TrimSpace(strings.Trim(strings.Join(kept, " "), ",.;: "))
}
