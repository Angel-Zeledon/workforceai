package cycles

import (
	"fmt"
	"sort"
	"time"
)

// Rule kinds.
const (
	KindBusinessDay = "bday_of_month" // the n-th business day of the month (negative: from the end)
	KindDayOfMonth  = "day_of_month"  // a calendar day ("the 17th"), rolled when it is not a business day
	KindWeekly      = "weekly"        // every week on a weekday (a holiday moves it, see Roll)
	KindDaily       = "daily"         // every business day
	KindAnnual      = "annual"        // one date a year ("30 January")
	// KindNthWeekday is the n-th weekday of the month ("the second Tuesday", "the last Friday"): Day is n (1 to 5, or -1
	// for the last), Weekday the day of the week and Months limits it to some months. A fifth weekday that the month
	// does not have gives no date that month.
	KindNthWeekday = "nth_weekday"
)

// Roll says what happens when the date falls on a weekend or a holiday.
const (
	RollForward = "forward" // the next business day: what a tax deadline does (default of day_of_month and annual)
	RollBack    = "back"    // the previous business day
	RollNone    = "none"    // stays (a meeting that is held on a Saturday)
)

// Rule says on which days an event of a cycle falls. It is data (it lives in the templates and is frozen into an
// activated task) and it needs a calendar to become dates.
type Rule struct {
	Kind string `json:"kind"`
	// Day: the day of the month (day_of_month, annual; day_of_month also counts from the end: -1 = the last day, -2 = the
	// penultimate) or the business day number (bday_of_month; -1 = the last).
	Day int `json:"day,omitempty"`
	// Months limits it to some months (empty = every month): [1,4,7,10] = quarterly. For annual it is the month (one value).
	Months []int `json:"months,omitempty"`
	// Weekday for weekly (0 = Sunday).
	Weekday int `json:"weekday,omitempty"`
	// Every: weekly rules every n weeks (0 or 1 = each week); counted from the Monday of 2024-01-01.
	Every int    `json:"every,omitempty"`
	Roll  string `json:"roll,omitempty"`
	// OffsetBDays moves the result by business days after rolling (negative = before: "2 business days before the 17th").
	OffsetBDays int `json:"offset_bdays,omitempty"`
}

// Validate checks the rule.
func (r Rule) Validate() error {
	for _, m := range r.Months {
		if m < 1 || m > 12 {
			return fmt.Errorf("cycles: month %d", m)
		}
	}
	switch r.Roll {
	case "", RollForward, RollBack, RollNone:
	default:
		return fmt.Errorf("cycles: roll %q", r.Roll)
	}
	if r.OffsetBDays < -60 || r.OffsetBDays > 60 {
		return fmt.Errorf("cycles: offset of %d business days", r.OffsetBDays)
	}
	switch r.Kind {
	case KindBusinessDay:
		if r.Day == 0 || r.Day > 23 || r.Day < -23 {
			return fmt.Errorf("cycles: business day %d", r.Day)
		}
	case KindDaily:
	case KindDayOfMonth:
		if r.Day == 0 || r.Day > 31 || r.Day < -28 {
			return fmt.Errorf("cycles: day %d", r.Day)
		}
	case KindAnnual:
		if r.Day < 1 || r.Day > 31 || len(r.Months) != 1 {
			return fmt.Errorf("cycles: annual needs one month and a day")
		}
	case KindNthWeekday:
		if (r.Day < 1 || r.Day > 5) && r.Day != -1 || r.Weekday < 0 || r.Weekday > 6 {
			return fmt.Errorf("cycles: weekday %d number %d", r.Weekday, r.Day)
		}
	case KindWeekly:
		if r.Weekday < 0 || r.Weekday > 6 || r.Every < 0 || r.Every > 52 {
			return fmt.Errorf("cycles: weekday %d every %d", r.Weekday, r.Every)
		}
	default:
		return fmt.Errorf("cycles: rule kind %q", r.Kind)
	}
	return nil
}

// Shift is the rule moved by n more business days (the task of an event fires some days before it).
func (r Rule) Shift(n int) Rule {
	r.OffsetBDays += n
	return r
}

func (r Rule) inMonth(m time.Month) bool {
	if r.Kind == KindAnnual || len(r.Months) == 0 {
		return true
	}
	for _, x := range r.Months {
		if time.Month(x) == m {
			return true
		}
	}
	return false
}

// anchor is the date of the rule for the month (before the offset), ok=false when this month has none.
func (r Rule) anchor(c *Calendar, y int, m time.Month) (time.Time, bool) {
	switch r.Kind {
	case KindBusinessDay:
		d, err := c.NthBusinessDay(y, m, r.Day)
		return d, err == nil
	case KindNthWeekday:
		var d time.Time
		if r.Day == -1 {
			d = D(y, m, daysIn(y, m))
			for int(d.Weekday()) != r.Weekday {
				d = d.AddDate(0, 0, -1)
			}
		} else {
			d = D(y, m, 1)
			for int(d.Weekday()) != r.Weekday {
				d = d.AddDate(0, 0, 1)
			}
			d = d.AddDate(0, 0, 7*(r.Day-1))
			if d.Month() != m {
				return time.Time{}, false
			}
		}
		switch r.Roll {
		case RollBack:
			d = c.RollBack(d)
		case RollNone:
		default:
			d = c.RollForward(d)
		}
		return d, true
	case KindDayOfMonth, KindAnnual:
		if r.Kind == KindAnnual && time.Month(r.Months[0]) != m {
			return time.Time{}, false
		}
		day := r.Day
		if day < 0 {
			day = daysIn(y, m) + day + 1
		}
		if last := daysIn(y, m); day > last { // 31 in April, 29 in February of a common year: the last day of the month
			day = last
		}
		d := D(y, m, day)
		switch r.Roll {
		case RollBack:
			d = c.RollBack(d)
		case RollNone:
		default:
			d = c.RollForward(d)
		}
		return d, true
	}
	return time.Time{}, false
}

// Dates lists the days the rule falls on within [from, to] (inclusive), in order, at most 400.
func (r Rule) Dates(c *Calendar, from, to time.Time) []time.Time {
	from, to = Day(from), Day(to)
	if r.Validate() != nil || to.Before(from) {
		return nil
	}
	var out []time.Time
	add := func(d time.Time) {
		d = c.AddBusinessDays(d, r.OffsetBDays)
		if !d.Before(from) && !d.After(to) {
			out = append(out, d)
		}
	}
	if r.Kind == KindDaily {
		for d := from.AddDate(0, 0, -2*abs(r.OffsetBDays)-14); !d.After(to.AddDate(0, 0, 2*abs(r.OffsetBDays)+14)); d = d.AddDate(0, 0, 1) {
			if c.IsBusinessDay(d) {
				add(d)
			}
		}
	} else if r.Kind == KindWeekly {
		every := r.Every
		if every < 1 {
			every = 1
		}
		base := D(2024, 1, 1) // a Monday
		// the offset can move a date by a few weeks: look that much outside the window
		pad := 14 + 2*abs(r.OffsetBDays)
		for d := from.AddDate(0, 0, -pad); !d.After(to.AddDate(0, 0, pad)); d = d.AddDate(0, 0, 1) {
			if int(d.Weekday()) != r.Weekday {
				continue
			}
			weeks := int(d.Sub(base).Hours()/24) / 7
			if weeks%every != 0 {
				continue
			}
			x := d
			switch r.Roll {
			case RollBack:
				x = c.RollBack(x)
			case RollForward, "":
				x = c.RollForward(x)
			}
			add(x)
		}
	} else {
		// every month whose anchor, moved by the roll and the offset, can land in the window: one month of slack each side,
		// plus the months a large offset can cross
		slack := 1 + abs(r.OffsetBDays)/20
		start := D(from.Year(), from.Month(), 1).AddDate(0, -slack, 0)
		end := D(to.Year(), to.Month(), 1).AddDate(0, slack, 0)
		for m := start; !m.After(end); m = m.AddDate(0, 1, 0) {
			if !r.inMonth(m.Month()) {
				continue
			}
			if a, ok := r.anchor(c, m.Year(), m.Month()); ok {
				add(a)
			}
		}
	}
	sort.Slice(out, func(i, j int) bool { return out[i].Before(out[j]) })
	uniq := out[:0]
	for i, d := range out {
		if i == 0 || !d.Equal(out[i-1]) {
			uniq = append(uniq, d)
		}
	}
	if len(uniq) > 400 {
		uniq = uniq[:400]
	}
	return uniq
}

// Next is the first date of the rule on or after d (zero, false when none in the next 3 years).
func (r Rule) Next(c *Calendar, d time.Time) (time.Time, bool) {
	d = Day(d)
	for span := 62; span <= 3*366; span *= 3 {
		if l := r.Dates(c, d, d.AddDate(0, 0, span)); len(l) > 0 {
			return l[0], true
		}
	}
	return time.Time{}, false
}

// Falls tells whether the rule falls on the day.
func (r Rule) Falls(c *Calendar, d time.Time) bool {
	d = Day(d)
	return len(r.Dates(c, d, d)) > 0
}

func abs(n int) int {
	if n < 0 {
		return -n
	}
	return n
}
