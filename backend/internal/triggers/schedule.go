package triggers

import (
	"fmt"
	"strconv"
	"strings"
	"time"
	_ "time/tzdata" // the zone names work on a machine without a zone database
)

// Schedules: a cron-like expression with five fields "minute hour day-of-month month day-of-week", read in the time zone of
// the trigger. Supported: "*", numbers, ranges "a-b", lists "a,b", steps "*/n" and "a-b/n", month and weekday names
// (jan..dec, mon..sun). Day of week is 0-6 with 0 = Sunday (7 is Sunday too). When both day-of-month and day-of-week are
// restricted, a day matches when EITHER does (the classic cron rule).
//
// An occurrence is a wall-clock date and time in the zone ("2026-03-08 02:30"). Its key (Occurrence.Key) is that wall-clock
// text, so every instance of the server computes the same key and the replay cache lets only one of them fire it:
//   - a time that does not exist (the clock jumps forward) fires once, at the first instant after the gap;
//   - a time that happens twice (the clock goes back) fires once, the first time it is reached.

// MinScheduleGapMinutes: schedules cannot fire more often than this (the per-hour limit of the trigger still applies).
const MinScheduleGapMinutes = 5

// Cron is a parsed expression.
type Cron struct {
	min, hour, dom, mon, dow uint64
	domStar, dowStar         bool
	expr                     string
}

// Occurrence is one time a schedule is due.
type Occurrence struct {
	Key string    // "2026-03-08T02:30": the wall-clock time in the zone, unique per occurrence
	At  time.Time // the instant it fires
}

var monthNames = map[string]int{"jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6, "jul": 7, "aug": 8, "sep": 9, "oct": 10, "nov": 11, "dec": 12}
var dayNames = map[string]int{"sun": 0, "mon": 1, "tue": 2, "wed": 3, "thu": 4, "fri": 5, "sat": 6}

func parseField(f string, lo, hi int, names map[string]int) (mask uint64, star bool, err error) {
	if f == "" {
		return 0, false, fmt.Errorf("empty field")
	}
	num := func(s string) (int, error) {
		if v, ok := names[strings.ToLower(s)]; ok {
			return v, nil
		}
		v, err := strconv.Atoi(s)
		if err != nil {
			return 0, fmt.Errorf("%q is not a number", s)
		}
		return v, nil
	}
	for _, part := range strings.Split(f, ",") {
		step := 1
		if i := strings.Index(part, "/"); i >= 0 {
			n, err := strconv.Atoi(part[i+1:])
			if err != nil || n < 1 || n > hi {
				return 0, false, fmt.Errorf("bad step in %q", part)
			}
			step, part = n, part[:i]
		}
		a, b := lo, hi
		switch {
		case part == "*":
			if step == 1 && f == "*" {
				star = true
			}
		case strings.Contains(part, "-"):
			r := strings.SplitN(part, "-", 2)
			var e1, e2 error
			a, e1 = num(r[0])
			b, e2 = num(r[1])
			if e1 != nil || e2 != nil {
				return 0, false, fmt.Errorf("bad range %q", part)
			}
		default:
			v, err := num(part)
			if err != nil {
				return 0, false, err
			}
			a, b = v, v
			if step > 1 { // "5/15" means from 5 to the end
				b = hi
			}
		}
		if lo == 0 && hi == 6 { // day of week: 7 is Sunday too
			if a == 7 {
				a = 0
			}
			if b == 7 && a != 0 {
				b = 6
				mask |= 1
			}
		}
		if a < lo || b > hi || a > b {
			return 0, false, fmt.Errorf("%q is out of range %d-%d", part, lo, hi)
		}
		for v := a; v <= b; v += step {
			mask |= 1 << uint(v)
		}
	}
	return mask, star, nil
}

// ParseCron reads an expression.
func ParseCron(expr string) (Cron, error) {
	expr = strings.TrimSpace(expr)
	f := strings.Fields(expr)
	if len(f) != 5 {
		return Cron{}, fmt.Errorf("expected five fields: minute hour day-of-month month day-of-week")
	}
	var c Cron
	var err error
	c.expr = strings.Join(f, " ")
	if c.min, _, err = parseField(f[0], 0, 59, nil); err != nil {
		return Cron{}, fmt.Errorf("minute: %w", err)
	}
	if c.hour, _, err = parseField(f[1], 0, 23, nil); err != nil {
		return Cron{}, fmt.Errorf("hour: %w", err)
	}
	if c.dom, c.domStar, err = parseField(f[2], 1, 31, nil); err != nil {
		return Cron{}, fmt.Errorf("day of month: %w", err)
	}
	if c.mon, _, err = parseField(f[3], 1, 12, monthNames); err != nil {
		return Cron{}, fmt.Errorf("month: %w", err)
	}
	if c.dow, c.dowStar, err = parseField(f[4], 0, 6, dayNames); err != nil {
		return Cron{}, fmt.Errorf("day of week: %w", err)
	}
	// not more often than every MinScheduleGapMinutes: the smallest gap between two minutes of the set (within the hour)
	// and, when a single minute is set, the hours are at least an hour apart anyway
	prev, first, gap := -1, -1, 60
	for m := 0; m < 60; m++ {
		if c.min&(1<<uint(m)) == 0 {
			continue
		}
		if first < 0 {
			first = m
		}
		if prev >= 0 && m-prev < gap {
			gap = m - prev
		}
		prev = m
	}
	// across the hour: "*/7" fires at :56 and then at :00 of the next hour, 4 minutes later, when two consecutive hours
	// are allowed (23 -> 0 included: the next day may be allowed too)
	if first >= 0 && 60-prev+first < gap {
		for h := 0; h < 24; h++ {
			if c.hour&(1<<uint(h)) != 0 && c.hour&(1<<uint((h+1)%24)) != 0 {
				gap = 60 - prev + first
				break
			}
		}
	}
	if gap < MinScheduleGapMinutes {
		return Cron{}, fmt.Errorf("a schedule cannot fire more often than every %d minutes", MinScheduleGapMinutes)
	}
	return c, nil
}

func (c Cron) String() string { return c.expr }

func (c Cron) dayMatches(t time.Time) bool {
	dom := c.dom&(1<<uint(t.Day())) != 0
	dow := c.dow&(1<<uint(t.Weekday())) != 0
	switch {
	case c.domStar && c.dowStar:
		return true
	case c.domStar:
		return dow
	case c.dowStar:
		return dom
	}
	return dom || dow
}

// Between lists the occurrences due in (after, upTo], in order, at most max of them. The zone decides what "10:00" means.
func (c Cron) Between(loc *time.Location, after, upTo time.Time, max int) []Occurrence {
	var out []Occurrence
	if !upTo.After(after) {
		return out
	}
	// walk the local days that can contain an instant of the window (one day of slack on both sides: zones differ by a day)
	day := time.Date(after.In(loc).Year(), after.In(loc).Month(), after.In(loc).Day(), 0, 0, 0, 0, loc).AddDate(0, 0, -1)
	last := upTo.In(loc).AddDate(0, 0, 1)
	for ; !day.After(last); day = time.Date(day.Year(), day.Month(), day.Day()+1, 0, 0, 0, 0, loc) {
		if c.mon&(1<<uint(day.Month())) == 0 || !c.dayMatches(day) {
			continue
		}
		for h := 0; h < 24; h++ {
			if c.hour&(1<<uint(h)) == 0 {
				continue
			}
			for m := 0; m < 60; m++ {
				if c.min&(1<<uint(m)) == 0 {
					continue
				}
				at := time.Date(day.Year(), day.Month(), day.Day(), h, m, 0, 0, loc)
				if !at.After(after) || at.After(upTo) {
					continue
				}
				if l := at.In(loc); l.Hour() != h || l.Minute() != m { // the clock skipped this time: fire right after the gap
					at = at.Add(time.Hour)
				}
				// the nominal wall-clock time is the key, also when the clock skipped it (at is then the first valid instant)
				key := fmt.Sprintf("%04d-%02d-%02dT%02d:%02d", day.Year(), int(day.Month()), day.Day(), h, m)
				out = append(out, Occurrence{Key: key, At: at.UTC()})
				if len(out) >= max {
					return out
				}
			}
		}
	}
	return out
}

// Next is the first occurrence after a time (zero when none in the next five years).
func (c Cron) Next(loc *time.Location, after time.Time) (Occurrence, bool) {
	for span := 48 * time.Hour; span <= 5*366*24*time.Hour; span *= 4 {
		if o := c.Between(loc, after, after.Add(span), 1); len(o) > 0 {
			return o[0], true
		}
	}
	return Occurrence{}, false
}

// LoadZone reads an IANA time zone name ("America/Mexico_City"). "Local" and "" are refused: a schedule always names its zone.
func LoadZone(name string) (*time.Location, error) {
	name = strings.TrimSpace(name)
	if name == "" || strings.EqualFold(name, "local") || len(name) > 64 {
		return nil, fmt.Errorf("time zone is required")
	}
	return time.LoadLocation(name)
}
