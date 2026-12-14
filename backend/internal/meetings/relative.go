package meetings

import (
	"regexp"
	"strings"
	"time"
)

// Relative due dates (C10): «para el viernes», «mañana», «en 3 días», «next Monday», «até sexta». The extractor only
// understood YYYY-MM-DD; an agreement written as people speak lost its date. The reference day is the day of the
// meeting, so «el viernes» of a Monday meeting is that same week's Friday.

var weekdays = map[string]time.Weekday{
	"lunes": time.Monday, "martes": time.Tuesday, "miercoles": time.Wednesday, "jueves": time.Thursday, "viernes": time.Friday, "sabado": time.Saturday, "domingo": time.Sunday,
	"monday": time.Monday, "tuesday": time.Tuesday, "wednesday": time.Wednesday, "thursday": time.Thursday, "friday": time.Friday, "saturday": time.Saturday, "sunday": time.Sunday,
	"segunda": time.Monday, "terca": time.Tuesday, "quarta": time.Wednesday, "quinta": time.Thursday, "sexta": time.Friday,
}

var numberWords = map[string]int{"un": 1, "una": 1, "uno": 1, "one": 1, "um": 1, "dos": 2, "two": 2, "tres": 3, "three": 3, "cuatro": 4, "four": 4, "cinco": 5, "five": 5, "seis": 6, "six": 6, "siete": 7, "seven": 7, "diez": 10, "ten": 10, "quince": 15}

var (
	reInN       = regexp.MustCompile(`\b(?:en|in|dentro de|daqui a)\s+(\d{1,3}|[a-z]+)\s+(dias?|days?|semanas?|weeks?|meses|mes|months?)\b`)
	reWeekday   = regexp.MustCompile(`\b(?:(proximo|proxima|next|este|esta|this|el|para el|by|before|antes del|hasta el|ate|ate a|na|no)\s+)?(lunes|martes|miercoles|jueves|viernes|sabado|domingo|monday|tuesday|wednesday|thursday|friday|saturday|sunday|segunda|terca|quarta|quinta|sexta)\b`)
	reNextWeek  = regexp.MustCompile(`\b(?:la semana (?:proxima|que viene|siguiente)|proxima semana|next week|semana que vem|proxima semana)\b`)
	reEndWeek   = regexp.MustCompile(`\b(?:fin de semana|end of (?:the )?week|eow|final da semana|esta semana|this week|esta semana)\b`)
	reEndMonth  = regexp.MustCompile(`\b(?:fin de mes|fin del mes|end of (?:the )?month|eom|final do mes|este mes|this month)\b`)
	reTomorrow  = regexp.MustCompile(`\b(?:pasado manana|day after tomorrow|depois de amanha)\b`)
	reTomorrow1 = regexp.MustCompile(`\b(?:manana|tomorrow|amanha)\b`)
	reToday     = regexp.MustCompile(`\b(?:hoy|today|hoje)\b`)
)

func addMonths(t time.Time, n int) time.Time {
	y, m := t.Year(), int(t.Month())-1+n
	y, m = y+m/12, m%12+1
	last := time.Date(y, time.Month(m)+1, 0, 0, 0, 0, 0, time.UTC).Day()
	d := t.Day()
	if d > last {
		d = last
	}
	return time.Date(y, time.Month(m), d, 0, 0, 0, 0, time.UTC)
}

func weekMonday(d time.Time) time.Time { return d.AddDate(0, 0, -((int(d.Weekday()) + 6) % 7)) }

// nextWeekday is the nearest weekday strictly after ref: «el viernes» said on a Friday is next Friday.
func nextWeekday(ref time.Time, wd time.Weekday) time.Time {
	d := time.Date(ref.Year(), ref.Month(), ref.Day(), 0, 0, 0, 0, time.UTC)
	diff := (int(wd) - int(d.Weekday()) + 7) % 7
	if diff == 0 {
		diff = 7
	}
	return d.AddDate(0, 0, diff)
}

// ResolveRelativeDue turns the first relative date in text into YYYY-MM-DD, counting from ref. ok=false when the text
// has none. A date already written as YYYY-MM-DD is not touched (the caller keeps it).
func ResolveRelativeDue(text string, ref time.Time) (string, bool) {
	f := Fold(text)
	d0 := time.Date(ref.Year(), ref.Month(), ref.Day(), 0, 0, 0, 0, time.UTC)
	out := func(t time.Time) (string, bool) { return t.Format("2006-01-02"), true }
	if m := reInN.FindStringSubmatch(f); m != nil {
		n, ok := numberWords[m[1]]
		if !ok {
			n = atoiSafe(m[1])
		}
		if n > 0 {
			switch {
			case strings.HasPrefix(m[2], "dia") || strings.HasPrefix(m[2], "day"):
				return out(d0.AddDate(0, 0, n))
			case strings.HasPrefix(m[2], "sem") || strings.HasPrefix(m[2], "week"):
				return out(d0.AddDate(0, 0, 7*n))
			default:
				return out(addMonths(d0, n))
			}
		}
	}
	if reTomorrow.MatchString(f) {
		return out(d0.AddDate(0, 0, 2))
	}
	if reTomorrow1.MatchString(f) {
		return out(d0.AddDate(0, 0, 1))
	}
	if reToday.MatchString(f) {
		return out(d0)
	}
	if m := reWeekday.FindStringSubmatch(f); m != nil {
		if wd, ok := weekdays[m[2]]; ok {
			return out(nextWeekday(d0, wd))
		}
	}
	if reNextWeek.MatchString(f) {
		return out(weekMonday(d0).AddDate(0, 0, 11)) // the Friday of next week
	}
	if reEndWeek.MatchString(f) {
		return out(weekMonday(d0).AddDate(0, 0, 4)) // the Friday of this week
	}
	if reEndMonth.MatchString(f) {
		return out(time.Date(d0.Year(), d0.Month()+1, 0, 0, 0, 0, 0, time.UTC))
	}
	return "", false
}

func atoiSafe(s string) int {
	n := 0
	for _, r := range s {
		if r < '0' || r > '9' {
			return 0
		}
		n = n*10 + int(r-'0')
	}
	return n
}

// ExtractMinutesAt is ExtractMinutes with the relative dates resolved against the day of the meeting: an action with
// no YYYY-MM-DD date whose text says «para el viernes» gets that Friday. The text of the action is left as written.
func ExtractMinutesAt(text string, ref time.Time) Extracted {
	ex := ExtractMinutes(text)
	return ResolveRelativeDates(ex, ref)
}

// ResolveRelativeDates fills Due of the actions that have none and say a relative date.
func ResolveRelativeDates(ex Extracted, ref time.Time) Extracted {
	out := ex
	out.Actions = append([]ActionItem(nil), ex.Actions...)
	for i, a := range out.Actions {
		if a.Due != "" {
			continue
		}
		if d, ok := ResolveRelativeDue(a.Text, ref); ok {
			out.Actions[i].Due = d
		}
	}
	return out
}
