// Package cycles is the calendar a department already works by: business days and public holidays per country, the
// cycle of each kind of department (the monthly close, the day-17 tax payments, the payroll cut, the SLA of a complaint),
// the task an agent can do at each moment of it, and the suggestions of the chat that follow from it.
//
// Dates are civil dates (year, month, day) kept as time.Time at 00:00 UTC; nothing here depends on a clock, a zone or
// daylight saving time. The zone only matters when a schedule fires (internal/triggers reads the local date of the
// occurrence in the department's zone and asks this package whether that day is the one).
//
// Legal dates come with their source and the date they were last reviewed, and the ones where the sources disagree carry
// a "confirm with your advisor" note: the calendars are by rule (fixed dates, nth weekday, Easter offsets), not a
// promise about the official gazette of a given year.
package cycles

import (
	"embed"
	"encoding/json"
	"errors"
	"fmt"
	"sort"
	"strings"
	"sync"
	"time"
)

//go:embed data/*.json
var calFiles embed.FS

// CalendarSchema is the schema of data/*.json.
const CalendarSchema = "aiw.business_calendar/1"

// ErrNoCalendar: there is no holiday data for that country (the caller falls back to Mon-Fri and says so).
var ErrNoCalendar = errors.New("cycles: no calendar for that country")

// Day is the civil date of a time, in the zone the time carries (the wall-clock date a person sees).
func Day(t time.Time) time.Time { return time.Date(t.Year(), t.Month(), t.Day(), 0, 0, 0, 0, time.UTC) }

// D builds a civil date.
func D(y int, m time.Month, d int) time.Time { return time.Date(y, m, d, 0, 0, 0, 0, time.UTC) }

// ParseDay reads "2026-12-17".
func ParseDay(s string) (time.Time, error) {
	t, err := time.Parse("2006-01-02", strings.TrimSpace(s))
	if err != nil {
		return time.Time{}, fmt.Errorf("date %q is not YYYY-MM-DD", s)
	}
	return t, nil
}

// Fmt is "2026-12-17".
func Fmt(t time.Time) string { return t.Format("2006-01-02") }

func daysIn(y int, m time.Month) int { return D(y, m+1, 0).Day() }

// easter is Easter Sunday (Meeus/Jones/Butcher, Gregorian).
func easter(y int) time.Time {
	a, b, c := y%19, y/100, y%100
	d, e := b/4, b%4
	f := (b + 8) / 25
	g := (b - f + 1) / 3
	h := (19*a + b - d - g + 15) % 30
	i, k := c/4, c%4
	l := (32 + 2*e + 2*i - h - k) % 7
	m := (a + 11*h + 22*l) / 451
	month := (h + l - 7*m + 114) / 31
	day := (h+l-7*m+114)%31 + 1
	return D(y, time.Month(month), day)
}

// Names of an entry in each language.
type Names map[string]string

// For gives the name in a language, Spanish when it has none.
func (n Names) For(loc string) string {
	if v := n[loc]; v != "" {
		return v
	}
	return n["es"]
}

// HolidayRule says on which date a holiday falls in a year.
type HolidayRule struct {
	ID   string `json:"id"`
	Name Names  `json:"name"`
	// Type: fixed (month, day) | nth_weekday (month, n, weekday; n -1 = last) | easter (offset days from Easter Sunday).
	Type    string `json:"type"`
	Month   int    `json:"month,omitempty"`
	Day     int    `json:"day,omitempty"`
	N       int    `json:"n,omitempty"`
	Weekday int    `json:"weekday,omitempty"` // 0 = Sunday
	Offset  int    `json:"offset,omitempty"`
	// Shift moves the date by law: next_monday | nearest_monday | ar_movable (Tue-Wed back to Monday, Thu-Fri on to Monday) |
	// cl_31oct (the Evangelical Churches day: Tuesday back to Friday, Wednesday on to Friday).
	Shift string `json:"shift,omitempty"`
	// Years limits the rule to those years (empty = every year): the 1 October of the change of federal government in Mexico.
	Years  []int  `json:"years,omitempty"`
	Source string `json:"source,omitempty"`
}

// YearChange adds or removes dates of one year (a bridge holiday decreed for that year).
type YearChange struct {
	Add    []DatedHoliday `json:"add,omitempty"`
	Remove []string       `json:"remove,omitempty"`
}

// DatedHoliday is one holiday on one date.
type DatedHoliday struct {
	Date   string `json:"date"`
	Name   Names  `json:"name"`
	Source string `json:"source,omitempty"`
}

// Source of the data: where it comes from.
type Source struct {
	Label string `json:"label"`
	URL   string `json:"url,omitempty"`
}

// Region is a regional layer over the national calendar (an autonomous community, a state).
type Region struct {
	Name     Names         `json:"name"`
	Holidays []HolidayRule `json:"holidays"`
}

// CalendarFile is the schema of data/<country>.json.
type CalendarFile struct {
	Schema   string   `json:"schema"`
	Country  string   `json:"country"`
	Name     Names    `json:"name"`
	Version  string   `json:"version"`
	Reviewed string   `json:"reviewed"` // YYYY-MM-DD: the last time a person checked it against the sources
	Status   string   `json:"status"`   // baseline | preliminary (not yet checked line by line against the official text)
	Timezone string   `json:"timezone"` // the usual zone of the country (a department may choose another)
	Weekend  []int    `json:"weekend"`  // 0 = Sunday
	Sources  []Source `json:"sources"`
	// Confirm is the standing note: the official text of the year is the one that rules.
	Confirm  Names                 `json:"confirm"`
	Holidays []HolidayRule         `json:"holidays"`
	Regions  map[string]Region     `json:"regions,omitempty"`
	Years    map[string]YearChange `json:"years,omitempty"`
}

// Extra is a holiday a company or a region adds (or removes) on top of the country's: the company day off, a local patron saint.
type Extra struct {
	Date   string `json:"date"`             // YYYY-MM-DD
	Name   string `json:"name,omitempty"`   // empty on a removal
	Remove bool   `json:"remove,omitempty"` // true: that date is a working day although the calendar says holiday
}

// Holiday is one resolved holiday.
type Holiday struct {
	Date   time.Time
	ID     string
	Name   Names
	Origin string // national | region | year | company
	Source string
}

// Calendar answers business-day questions for a country (and region, and company days).
type Calendar struct {
	Country  string
	Region   string
	Name     Names
	Version  string
	Reviewed string
	Status   string
	Timezone string
	Sources  []Source
	Confirm  Names
	// Approximate: there is no data for the country; only weekends count (and the screen says so).
	Approximate bool

	weekend map[time.Weekday]bool
	rules   []tagged
	years   map[int]YearChange
	extra   map[string]Extra
	mu      *sync.Mutex
	byYear  map[int]map[string]Holiday
}

type tagged struct {
	HolidayRule
	origin string
}

var (
	loadMu  sync.Mutex
	loaded  map[string]*CalendarFile
	loadErr error
)

func loadAll() (map[string]*CalendarFile, error) {
	loadMu.Lock()
	defer loadMu.Unlock()
	if loaded != nil || loadErr != nil {
		return loaded, loadErr
	}
	ents, err := calFiles.ReadDir("data")
	if err != nil {
		loadErr = err
		return nil, err
	}
	out := map[string]*CalendarFile{}
	for _, e := range ents {
		raw, err := calFiles.ReadFile("data/" + e.Name())
		if err != nil {
			loadErr = err
			return nil, err
		}
		var f CalendarFile
		if err := json.Unmarshal(raw, &f); err != nil {
			loadErr = fmt.Errorf("%s: %w", e.Name(), err)
			return nil, loadErr
		}
		if err := validateCalendar(f, e.Name()); err != nil {
			loadErr = err
			return nil, err
		}
		out[f.Country] = &f
	}
	loaded = out
	return out, nil
}

func validateCalendar(f CalendarFile, name string) error {
	bad := func(format string, a ...any) error { return fmt.Errorf("%s: "+format, append([]any{name}, a...)...) }
	if f.Schema != CalendarSchema {
		return bad("schema %q", f.Schema)
	}
	if len(f.Country) != 2 || strings.ToUpper(f.Country) != f.Country || name != f.Country+".json" {
		return bad("country %q must be the file name", f.Country)
	}
	if _, err := ParseDay(f.Reviewed); err != nil {
		return bad("reviewed: %v", err)
	}
	if f.Version == "" || len(f.Sources) == 0 || f.Name["es"] == "" || f.Confirm["es"] == "" {
		return bad("version, sources, name and confirm note are required")
	}
	if f.Status != "baseline" && f.Status != "preliminary" {
		return bad("status %q", f.Status)
	}
	if _, err := time.LoadLocation(f.Timezone); err != nil {
		return bad("timezone %q", f.Timezone)
	}
	check := func(h HolidayRule) error {
		if h.ID == "" || h.Name["es"] == "" {
			return bad("holiday without id or Spanish name")
		}
		switch h.Type {
		case "fixed":
			if h.Month < 1 || h.Month > 12 || h.Day < 1 || h.Day > 31 {
				return bad("%s: month/day", h.ID)
			}
		case "nth_weekday":
			if h.Month < 1 || h.Month > 12 || h.N == 0 || h.N > 5 || h.N < -1 || h.Weekday < 0 || h.Weekday > 6 {
				return bad("%s: nth_weekday", h.ID)
			}
		case "easter":
		default:
			return bad("%s: type %q", h.ID, h.Type)
		}
		switch h.Shift {
		case "", "next_monday", "nearest_monday", "ar_movable", "cl_31oct":
		default:
			return bad("%s: shift %q", h.ID, h.Shift)
		}
		return nil
	}
	for _, h := range f.Holidays {
		if err := check(h); err != nil {
			return err
		}
	}
	for k, r := range f.Regions {
		for _, h := range r.Holidays {
			if err := check(h); err != nil {
				return err
			}
		}
		if r.Name["es"] == "" || !strings.HasPrefix(k, f.Country+"-") {
			return bad("region %q", k)
		}
	}
	for y, c := range f.Years {
		for _, a := range c.Add {
			if d, err := ParseDay(a.Date); err != nil || fmt.Sprint(d.Year()) != y {
				return bad("year %s: %q", y, a.Date)
			}
		}
		for _, r := range c.Remove {
			if d, err := ParseDay(r); err != nil || fmt.Sprint(d.Year()) != y {
				return bad("year %s: remove %q", y, r)
			}
		}
	}
	return nil
}

// Countries lists the countries with data (sorted), without their holiday lists.
func Countries() []CalendarFile {
	m, err := loadAll()
	if err != nil {
		return nil
	}
	out := make([]CalendarFile, 0, len(m))
	for _, f := range m {
		c := *f
		c.Holidays, c.Years = nil, nil
		out = append(out, c)
	}
	sort.Slice(out, func(i, j int) bool { return out[i].Country < out[j].Country })
	return out
}

// Load builds the calendar of a country (and region: "ES-MD"). Unknown country: ErrNoCalendar. Unknown region: the
// national calendar (the region is dropped, the caller can see Region == "").
func Load(country, region string) (*Calendar, error) {
	m, err := loadAll()
	if err != nil {
		return nil, err
	}
	country = strings.ToUpper(strings.TrimSpace(country))
	f, ok := m[country]
	if !ok {
		return nil, ErrNoCalendar
	}
	c := &Calendar{Country: country, Name: f.Name, Version: f.Version, Reviewed: f.Reviewed, Status: f.Status, Timezone: f.Timezone,
		Sources: f.Sources, Confirm: f.Confirm, weekend: map[time.Weekday]bool{}, years: map[int]YearChange{}, extra: map[string]Extra{},
		mu: &sync.Mutex{}, byYear: map[int]map[string]Holiday{}}
	for _, w := range f.Weekend {
		c.weekend[time.Weekday(w%7)] = true
	}
	for _, h := range f.Holidays {
		c.rules = append(c.rules, tagged{h, "national"})
	}
	region = strings.ToUpper(strings.TrimSpace(region))
	if r, ok := f.Regions[region]; ok {
		c.Region = region
		for _, h := range r.Holidays {
			c.rules = append(c.rules, tagged{h, "region"})
		}
	}
	for ys, ch := range f.Years {
		var y int
		fmt.Sscan(ys, &y)
		c.years[y] = ch
	}
	return c, nil
}

// Regions lists the regions of a country with data.
func Regions(country string) map[string]Names {
	m, err := loadAll()
	if err != nil {
		return nil
	}
	f, ok := m[strings.ToUpper(strings.TrimSpace(country))]
	if !ok {
		return nil
	}
	out := map[string]Names{}
	for k, r := range f.Regions {
		out[k] = r.Name
	}
	return out
}

// Weekdays is the fallback for a country without data: Monday to Friday, no holidays.
func Weekdays() *Calendar {
	return &Calendar{Name: Names{"es": "Lunes a viernes", "en": "Monday to Friday", "pt": "Segunda a sexta"}, Approximate: true,
		weekend: map[time.Weekday]bool{time.Saturday: true, time.Sunday: true}, years: map[int]YearChange{},
		extra: map[string]Extra{}, mu: &sync.Mutex{}, byYear: map[int]map[string]Holiday{}}
}

// Resolve is Load with the fallback: a country without data (or none chosen) gets Mon-Fri and Approximate = true.
func Resolve(country, region string) *Calendar {
	if strings.TrimSpace(country) == "" {
		return Weekdays()
	}
	c, err := Load(country, region)
	if err != nil {
		w := Weekdays()
		w.Country = strings.ToUpper(strings.TrimSpace(country))
		return w
	}
	return c
}

// WithExtra returns the calendar with the company's own days added (or bridges removed). Bad dates are ignored.
func (c *Calendar) WithExtra(extra []Extra) *Calendar {
	n := *c
	n.mu = &sync.Mutex{}
	n.byYear = map[int]map[string]Holiday{}
	n.extra = map[string]Extra{}
	for k, v := range c.extra {
		n.extra[k] = v
	}
	for _, e := range extra {
		if d, err := ParseDay(e.Date); err == nil {
			n.extra[Fmt(d)] = e
		}
	}
	return &n
}

func (c *Calendar) resolve(h HolidayRule, y int) (time.Time, bool) {
	if len(h.Years) > 0 {
		in := false
		for _, v := range h.Years {
			in = in || v == y
		}
		if !in {
			return time.Time{}, false
		}
	}
	var d time.Time
	switch h.Type {
	case "fixed":
		if h.Day > daysIn(y, time.Month(h.Month)) {
			return time.Time{}, false
		}
		d = D(y, time.Month(h.Month), h.Day)
	case "nth_weekday":
		if h.N == -1 {
			d = D(y, time.Month(h.Month), daysIn(y, time.Month(h.Month)))
			for int(d.Weekday()) != h.Weekday {
				d = d.AddDate(0, 0, -1)
			}
		} else {
			d = D(y, time.Month(h.Month), 1)
			for int(d.Weekday()) != h.Weekday {
				d = d.AddDate(0, 0, 1)
			}
			d = d.AddDate(0, 0, 7*(h.N-1))
			if d.Month() != time.Month(h.Month) {
				return time.Time{}, false
			}
		}
	case "easter":
		d = easter(y).AddDate(0, 0, h.Offset)
	default:
		return time.Time{}, false
	}
	wd := int(d.Weekday())
	switch h.Shift {
	case "next_monday":
		if wd != 1 {
			d = d.AddDate(0, 0, (8-wd)%7)
		}
	case "nearest_monday":
		switch {
		case wd == 0:
			d = d.AddDate(0, 0, 1)
		case wd >= 2 && wd <= 4: // Tue, Wed, Thu: back
			d = d.AddDate(0, 0, -(wd - 1))
		case wd >= 5: // Fri, Sat: on
			d = d.AddDate(0, 0, 8-wd)
		}
	case "ar_movable":
		switch wd {
		case 2, 3:
			d = d.AddDate(0, 0, -(wd - 1))
		case 4, 5:
			d = d.AddDate(0, 0, 8-wd)
		}
	case "cl_31oct":
		switch wd {
		case 2:
			d = d.AddDate(0, 0, -4)
		case 3:
			d = d.AddDate(0, 0, 2)
		}
	}
	return d, true
}

func (c *Calendar) year(y int) map[string]Holiday {
	c.mu.Lock()
	defer c.mu.Unlock()
	if m, ok := c.byYear[y]; ok {
		return m
	}
	m := map[string]Holiday{}
	for _, r := range c.rules {
		if d, ok := c.resolve(r.HolidayRule, y); ok {
			m[Fmt(d)] = Holiday{Date: d, ID: r.ID, Name: r.Name, Origin: r.origin, Source: r.Source}
		}
	}
	if ch, ok := c.years[y]; ok {
		for _, a := range ch.Add {
			if d, err := ParseDay(a.Date); err == nil {
				m[Fmt(d)] = Holiday{Date: d, ID: "year_" + Fmt(d), Name: a.Name, Origin: "year", Source: a.Source}
			}
		}
		for _, r := range ch.Remove {
			delete(m, r)
		}
	}
	for k, e := range c.extra {
		d, _ := ParseDay(k)
		if d.Year() != y {
			continue
		}
		if e.Remove {
			delete(m, k)
		} else {
			m[k] = Holiday{Date: d, ID: "company_" + k, Name: Names{"es": e.Name, "en": e.Name, "pt": e.Name}, Origin: "company"}
		}
	}
	c.byYear[y] = m
	return m
}

// HolidayOn tells which holiday a date is (a Saturday that is also a holiday still answers).
func (c *Calendar) HolidayOn(d time.Time) (Holiday, bool) {
	d = Day(d)
	h, ok := c.year(d.Year())[Fmt(d)]
	return h, ok
}

// Holidays lists the holidays of a year, in order.
func (c *Calendar) Holidays(y int) []Holiday {
	m := c.year(y)
	out := make([]Holiday, 0, len(m))
	for _, h := range m {
		out = append(out, h)
	}
	sort.Slice(out, func(i, j int) bool { return out[i].Date.Before(out[j].Date) })
	return out
}

// IsBusinessDay: not a weekend day and not a holiday.
func (c *Calendar) IsBusinessDay(d time.Time) bool {
	d = Day(d)
	if c.weekend[d.Weekday()] {
		return false
	}
	_, hol := c.HolidayOn(d)
	return !hol
}

// maxScan bounds every loop: no real calendar has a year without business days, a broken one must not hang a request.
const maxScan = 400

// RollForward is the first business day on or after d (a deadline on a non-business day moves on).
func (c *Calendar) RollForward(d time.Time) time.Time {
	d = Day(d)
	for i := 0; i < maxScan && !c.IsBusinessDay(d); i++ {
		d = d.AddDate(0, 0, 1)
	}
	return d
}

// RollBack is the last business day on or before d.
func (c *Calendar) RollBack(d time.Time) time.Time {
	d = Day(d)
	for i := 0; i < maxScan && !c.IsBusinessDay(d); i++ {
		d = d.AddDate(0, 0, -1)
	}
	return d
}

// NextBusinessDay is the first business day strictly after d.
func (c *Calendar) NextBusinessDay(d time.Time) time.Time { return c.AddBusinessDays(d, 1) }

// AddBusinessDays moves n business days (negative = back). The start may be any day: from a Sunday, +1 is Monday (when it
// is a business day), -1 is the Friday before. n == 0 is the start itself.
func (c *Calendar) AddBusinessDays(d time.Time, n int) time.Time {
	d = Day(d)
	step := 1
	if n < 0 {
		step, n = -1, -n
	}
	for ; n > 0; n-- {
		for i := 0; i < maxScan; i++ {
			d = d.AddDate(0, 0, step)
			if c.IsBusinessDay(d) {
				break
			}
		}
	}
	return d
}

// BusinessDaysBetween counts the business days in (from, to] (negative when to is before from).
func (c *Calendar) BusinessDaysBetween(from, to time.Time) int {
	from, to = Day(from), Day(to)
	sign := 1
	if to.Before(from) {
		from, to, sign = to, from, -1
	}
	n := 0
	for d := from.AddDate(0, 0, 1); !d.After(to); d = d.AddDate(0, 0, 1) {
		if c.IsBusinessDay(d) {
			n++
		}
	}
	return n * sign
}

// BusinessDayOfMonth tells which business day of its month d is (1 = the first); 0 when d is not a business day.
func (c *Calendar) BusinessDayOfMonth(d time.Time) int {
	d = Day(d)
	if !c.IsBusinessDay(d) {
		return 0
	}
	n := 0
	for x := D(d.Year(), d.Month(), 1); !x.After(d); x = x.AddDate(0, 0, 1) {
		if c.IsBusinessDay(x) {
			n++
		}
	}
	return n
}

// NthBusinessDay is the n-th business day of a month (n >= 1 from the start; n <= -1 from the end: -1 = the last). A month
// that does not have that many business days answers an error rather than a date of another month.
func (c *Calendar) NthBusinessDay(y int, m time.Month, n int) (time.Time, error) {
	if n == 0 {
		return time.Time{}, errors.New("cycles: business day 0 does not exist")
	}
	var days []time.Time
	for d := 1; d <= daysIn(y, m); d++ {
		if x := D(y, m, d); c.IsBusinessDay(x) {
			days = append(days, x)
		}
	}
	switch {
	case n > 0 && n <= len(days):
		return days[n-1], nil
	case n < 0 && -n <= len(days):
		return days[len(days)+n], nil
	}
	return time.Time{}, fmt.Errorf("cycles: %04d-%02d has %d business days, not %d", y, int(m), len(days), n)
}
