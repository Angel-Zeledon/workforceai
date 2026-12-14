package cases

import (
	"fmt"
	"time"
)

// Calendar is when a service team works: opening hours per weekday, in a time zone, minus the holidays. SLA clocks and
// the legal deadlines of a complaint run on it (a clock that ran on the weekend would breach a case nobody could answer).
//
// It is a small local calendar; when the company-wide business-day calendars of the cycles module land, the same
// shape (hours per weekday + holidays) maps onto them.
type Calendar struct {
	ID       string             `json:"id"`
	Name     string             `json:"name"`
	Zone     string             `json:"zone"`  // "America/Mexico_City"
	Hours    map[int][2]string  `json:"hours"` // weekday (0 = Sunday) -> ["09:00","18:00"]; a missing day is closed
	Holidays []Holiday          `json:"holidays"`
}

// Holiday is a day the team does not work.
type Holiday struct {
	Date string `json:"date"` // 2026-12-25
	Name string `json:"name"`
}

// DefaultCalendar is Monday to Friday, 9:00 to 18:00 in Mexico City, with the federal holidays of the given years. Each
// company adds its state, bridge and company holidays: the list that comes by default is a start, not the law (revisa
// con RR. HH. y Legal).
func DefaultCalendar(years ...int) Calendar {
	h := map[int][2]string{}
	for d := 1; d <= 5; d++ {
		h[d] = [2]string{"09:00", "18:00"}
	}
	c := Calendar{ID: "default", Name: "Lunes a viernes 9:00 a 18:00", Zone: "America/Mexico_City", Hours: h}
	for _, y := range years {
		c.Holidays = append(c.Holidays, MXFederalHolidays(y)...)
	}
	return c
}

func nthWeekday(year int, month time.Month, wd time.Weekday, n int) time.Time {
	t := time.Date(year, month, 1, 0, 0, 0, 0, time.UTC)
	for t.Weekday() != wd {
		t = t.AddDate(0, 0, 1)
	}
	return t.AddDate(0, 0, 7*(n-1))
}

// MXFederalHolidays are the mandatory days off of the Federal Labor Law (art. 74) for a year: 1 January, first Monday
// of February, third Monday of March, 1 May, 16 September, third Monday of November, 1 October every six years after
// the presidential transmission (2024, 2030...) and 25 December. The company confirms the list with Legal and adds its own.
func MXFederalHolidays(year int) []Holiday {
	d := func(t time.Time, n string) Holiday { return Holiday{Date: t.Format("2006-01-02"), Name: n} }
	hs := []Holiday{
		d(time.Date(year, 1, 1, 0, 0, 0, 0, time.UTC), "Año Nuevo"),
		d(nthWeekday(year, time.February, time.Monday, 1), "Día de la Constitución"),
		d(nthWeekday(year, time.March, time.Monday, 3), "Natalicio de Benito Juárez"),
		d(time.Date(year, 5, 1, 0, 0, 0, 0, time.UTC), "Día del Trabajo"),
		d(time.Date(year, 9, 16, 0, 0, 0, 0, time.UTC), "Independencia"),
		d(nthWeekday(year, time.November, time.Monday, 3), "Revolución Mexicana"),
		d(time.Date(year, 12, 25, 0, 0, 0, 0, time.UTC), "Navidad"),
	}
	if year >= 2024 && (year-2024)%6 == 0 {
		hs = append(hs, d(time.Date(year, 10, 1, 0, 0, 0, 0, time.UTC), "Transmisión del Poder Ejecutivo"))
	}
	return hs
}

func (c Calendar) loc() *time.Location {
	if l, err := time.LoadLocation(c.Zone); err == nil && c.Zone != "" {
		return l
	}
	return time.FixedZone("CST", -6*3600)
}

func (c Calendar) holiday(day string) bool {
	for _, h := range c.Holidays {
		if h.Date == day {
			return true
		}
	}
	return false
}

// Validate checks the calendar a leader typed.
func (c Calendar) Validate() error {
	if c.Zone != "" {
		if _, err := time.LoadLocation(c.Zone); err != nil {
			return fmt.Errorf("zona horaria desconocida: %s", c.Zone)
		}
	}
	any := false
	for wd, h := range c.Hours {
		if wd < 0 || wd > 6 {
			return fmt.Errorf("día de la semana no válido")
		}
		o, e1 := time.Parse("15:04", h[0])
		cl, e2 := time.Parse("15:04", h[1])
		if e1 != nil || e2 != nil || !cl.After(o) {
			return fmt.Errorf("el horario del día %d no es válido (usa 09:00 a 18:00)", wd)
		}
		any = true
	}
	if !any {
		return fmt.Errorf("el calendario no tiene ningún día abierto")
	}
	for _, h := range c.Holidays {
		if _, err := time.Parse("2006-01-02", h.Date); err != nil {
			return fmt.Errorf("fecha de festivo no válida: %s", h.Date)
		}
	}
	return nil
}

// interval of working time of one local day.
func (c Calendar) windowOf(day time.Time) (start, end time.Time, ok bool) {
	loc := c.loc()
	y, m, d := day.In(loc).Date()
	if c.holiday(fmt.Sprintf("%04d-%02d-%02d", y, int(m), d)) {
		return
	}
	h, has := c.Hours[int(day.In(loc).Weekday())]
	if !has {
		return
	}
	o, _ := time.Parse("15:04", h[0])
	cl, _ := time.Parse("15:04", h[1])
	start = time.Date(y, m, d, o.Hour(), o.Minute(), 0, 0, loc)
	end = time.Date(y, m, d, cl.Hour(), cl.Minute(), 0, 0, loc)
	return start, end, true
}

// AddBusiness is the instant d of working time after from.
func (c Calendar) AddBusiness(from time.Time, d time.Duration) time.Time {
	loc := c.loc()
	t := from.In(loc)
	day := time.Date(t.Year(), t.Month(), t.Day(), 12, 0, 0, 0, loc)
	for guard := 0; guard < 4000; guard++ {
		if s, e, ok := c.windowOf(day); ok && t.Before(e) {
			if t.Before(s) {
				t = s
			}
			if left := e.Sub(t); d <= left {
				return t.Add(d)
			} else {
				d -= left
			}
		}
		day = day.AddDate(0, 0, 1)
		t = time.Date(day.Year(), day.Month(), day.Day(), 0, 0, 0, 0, loc)
	}
	return t
}

// Elapsed is the working time between from and to (zero when to is not after from).
func (c Calendar) Elapsed(from, to time.Time) time.Duration {
	if !to.After(from) {
		return 0
	}
	loc := c.loc()
	f, e := from.In(loc), to.In(loc)
	var total time.Duration
	day := time.Date(f.Year(), f.Month(), f.Day(), 12, 0, 0, 0, loc)
	for guard := 0; guard < 4000 && !day.After(e.AddDate(0, 0, 1)); guard++ {
		if s, en, ok := c.windowOf(day); ok {
			a, b := s, en
			if f.After(a) {
				a = f
			}
			if e.Before(b) {
				b = e
			}
			if b.After(a) {
				total += b.Sub(a)
			}
		}
		day = day.AddDate(0, 0, 1)
	}
	return total
}

// AddBusinessDays is the day (at the same clock time as from, moved to opening if closed) n working days after from; the
// legal and renewal deadlines count days, not hours.
func (c Calendar) AddBusinessDays(from time.Time, n int) time.Time {
	loc := c.loc()
	t := from.In(loc)
	for n > 0 {
		t = t.AddDate(0, 0, 1)
		if _, _, ok := c.windowOf(t); ok {
			n--
		}
	}
	return t
}
