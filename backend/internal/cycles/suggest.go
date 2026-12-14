package cycles

import (
	"context"
	"sort"
	"time"
)

// When a suggestion is due, relative to today in the department's zone.
const (
	WhenOverdue = "overdue" // it was due in the last two business days
	WhenToday   = "today"
	WhenSoon    = "soon" // due on the next business day
)

// OfficeRef is a department of the person and whether they lead it.
type OfficeRef struct {
	ID   string
	Lead bool
}

// SuggestInput says who asks: their departments, their language and how many suggestions fit.
type SuggestInput struct {
	Offices []OfficeRef
	Loc     string
	Max     int
}

// Suggestion is one line the chat offers: the work of the moment of the cycle, in the person's words.
type Suggestion struct {
	Text     string `json:"text"`
	EventID  string `json:"event_id"`
	OfficeID string `json:"office_id"`
	When     string `json:"when"`
	Date     string `json:"date"`
	Legal    bool   `json:"legal"`
}

// Suggest lists what a person is likely to need now: the tasks of their departments' cycles whose day is today, was one
// of the last two business days or is the next one. A leader also gets the reviews, reports and decisions of the
// department; an employee only the work. Legal dates first, then by how close; the endless daily checks last.
func (s *Service) Suggest(ctx context.Context, org string, in SuggestInput) ([]Suggestion, error) {
	if in.Max <= 0 || in.Max > 8 {
		in.Max = 4
	}
	loc := Loc(in.Loc)
	type scored struct {
		Suggestion
		rank int
	}
	var all []scored
	seen := map[string]bool{}
	for _, ref := range in.Offices {
		c, err := s.Resolve(ctx, org, ref.ID)
		if err != nil || c.Profession == "" {
			continue // a department the person lost, or one without a cycle: the generic suggestions stay
		}
		today := s.Today(c)
		cal := c.Calendar
		from, to := cal.AddBusinessDays(today, -2), cal.AddBusinessDays(today, 1)
		if from.After(today) { // today is a non-business day: still look back from it
			from = today.AddDate(0, 0, -2)
		}
		for _, e := range EventsFor(c.Profession, c.Country) {
			if e.Task == nil || (e.Task.Audience == AudienceLeader && !ref.Lead) {
				continue
			}
			for _, d := range e.TaskRule().Dates(cal, from, to) {
				key := ref.ID + "|" + e.ID
				if seen[key] {
					continue
				}
				when := WhenSoon
				switch {
				case d.Before(today):
					when = WhenOverdue
				case d.Equal(today):
					when = WhenToday
				}
				rank := map[string]int{WhenToday: 0, WhenOverdue: 2, WhenSoon: 3}[when]
				if e.Legal {
					rank--
				}
				if e.Cadence == "daily" {
					rank += 10
				}
				seen[key] = true
				all = append(all, scored{Suggestion{Text: Render(e.Task.I18n[loc].Suggestion, d, loc), EventID: e.ID, OfficeID: ref.ID, When: when,
					Date: Fmt(d), Legal: e.Legal}, rank})
			}
		}
	}
	sort.SliceStable(all, func(i, j int) bool {
		if all[i].rank != all[j].rank {
			return all[i].rank < all[j].rank
		}
		return all[i].Date > all[j].Date
	})
	out := make([]Suggestion, 0, in.Max)
	texts := map[string]bool{}
	for _, a := range all {
		if len(out) >= in.Max {
			break
		}
		if texts[a.Text] {
			continue
		}
		texts[a.Text] = true
		out = append(out, a.Suggestion)
	}
	return out, nil
}

// Moment is the business day of the month, for screens that show «día hábil 2» next to the date.
func (s *Service) Moment(ctx context.Context, org, office string) (day time.Time, bday int, err error) {
	c, err := s.Resolve(ctx, org, office)
	if err != nil {
		return time.Time{}, 0, err
	}
	day = s.Today(c)
	return day, c.Calendar.BusinessDayOfMonth(day), nil
}
