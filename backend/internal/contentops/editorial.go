package contentops

import (
	"context"
	"fmt"
	"strings"
	"time"

	"aiworkforce/backend/internal/bizrec"
)

// Editorial states (C5): a piece walks idea → borrador → revisión → aprobado → publicado. «retirado» is the way out of
// a published one.
const (
	StIdea      = "idea"
	StDraft     = "borrador"
	StReview    = "revision"
	StApproved  = "aprobado"
	StPublished = "publicado"
	StWithdrawn = "retirado"
)

var nextStates = map[string][]string{
	StIdea:      {StDraft},
	StDraft:     {StReview, StIdea},
	StReview:    {StApproved, StDraft},
	StApproved:  {StPublished, StReview, StDraft},
	StPublished: {StWithdrawn},
	StWithdrawn: {StDraft},
}

// Recurrence repeats a piece («cada lunes», «el día 25»).
type Recurrence struct {
	Every    string `json:"every"`    // weekly | monthly
	Interval int    `json:"interval"` // every N weeks / months (default 1)
	Until    string `json:"until,omitempty"`
}

// Approval is the OK of one person for the state the piece was in.
type Approval struct {
	By   string    `json:"by"`
	At   time.Time `json:"at"`
	Note string    `json:"note,omitempty"`
}

// Item is one piece of the editorial calendar.
type Item struct {
	ID           string      `json:"id"`
	OfficeID     string      `json:"office_id,omitempty"`
	Title        string      `json:"title"`
	Channel      string      `json:"channel"`
	Owner        string      `json:"owner,omitempty"`
	Status       string      `json:"status"`
	PublishAt    string      `json:"publish_at,omitempty"` // YYYY-MM-DD
	Market       string      `json:"market,omitempty"`
	Campaign     string      `json:"campaign,omitempty"`
	Body         string      `json:"body,omitempty"`
	Recurrence   *Recurrence `json:"recurrence,omitempty"`
	Approvals    []Approval  `json:"approvals,omitempty"`
	ConfirmDates bool        `json:"confirm_dates,omitempty"` // a market date loaded by the system: «confirma fechas»
	Source       string      `json:"source,omitempty"`        // "" | market
	Embargo      bool        `json:"embargo"`
	EmbargoUntil *time.Time  `json:"embargo_until,omitempty"`
	AIGenerated  bool        `json:"ai_generated,omitempty"`
	CreatedBy    string      `json:"created_by"`
	CreatedAt    time.Time   `json:"created_at"`
	UpdatedAt    time.Time   `json:"updated_at"`
}

// MarketDate is a date of the commercial calendar of a country. Dates are published by the organizers each year:
// every one is loaded as «confirma fechas» and the person confirms it.
type MarketDate struct {
	Key   string `json:"key"`
	Name  string `json:"name"`
	Start string `json:"start"`
	End   string `json:"end"`
	Note  string `json:"note"`
}

func nthWeekday(year int, month time.Month, wd time.Weekday, n int) time.Time {
	d := time.Date(year, month, 1, 0, 0, 0, 0, time.UTC)
	for d.Weekday() != wd {
		d = d.AddDate(0, 0, 1)
	}
	return d.AddDate(0, 0, 7*(n-1))
}

func lastWeekday(year int, month time.Month, wd time.Weekday) time.Time {
	d := time.Date(year, month+1, 1, 0, 0, 0, 0, time.UTC).AddDate(0, 0, -1)
	for d.Weekday() != wd {
		d = d.AddDate(0, 0, -1)
	}
	return d
}

func day(t time.Time) string { return t.Format("2006-01-02") }

// MarketDates returns the commercial dates of a country for a year (MX, ES). The dates are estimates from the
// pattern of the previous editions; the organizers announce the real ones, so every item says «confirma fechas».
func MarketDates(country string, year int) []MarketDate {
	blackFriday := nthWeekday(year, time.November, time.Thursday, 4).AddDate(0, 0, 1)
	bf := MarketDate{Key: "black_friday", Name: "Black Friday", Start: day(blackFriday), End: day(blackFriday.AddDate(0, 0, 3)), Note: "Viernes siguiente al cuarto jueves de noviembre; muchas marcas lo extienden hasta el Cyber Monday."}
	cyber := MarketDate{Key: "cyber_monday", Name: "Cyber Monday", Start: day(blackFriday.AddDate(0, 0, 3)), End: day(blackFriday.AddDate(0, 0, 3)), Note: "Lunes siguiente al Black Friday."}
	switch strings.ToUpper(country) {
	case "MX":
		hs := lastWeekday(year, time.May, time.Monday)
		revolution := nthWeekday(year, time.November, time.Monday, 3)
		return []MarketDate{
			{Key: "hot_sale", Name: "Hot Sale", Start: day(hs), End: day(hs.AddDate(0, 0, 8)), Note: "Lo organiza la AMVO; confirma las fechas en hotsale.com.mx. La edición 2026 fue del 25 de mayo al 2 de junio."},
			{Key: "buen_fin", Name: "El Buen Fin", Start: day(revolution.AddDate(0, 0, -3)), End: day(revolution.AddDate(0, 0, 1)), Note: "Fin de semana largo de noviembre; confirma las fechas en elbuenfin.org. En 2026 fue del 13 al 17 de noviembre (viernes a martes)."},
			bf, cyber,
		}
	case "ES":
		return []MarketDate{
			{Key: "rebajas_invierno", Name: "Rebajas de invierno", Start: fmt.Sprintf("%d-01-07", year), End: fmt.Sprintf("%d-02-28", year), Note: "Empiezan tras Reyes; cada comunidad autónoma regula sus fechas: confirma en la tuya."},
			{Key: "rebajas_verano", Name: "Rebajas de verano", Start: fmt.Sprintf("%d-07-01", year), End: fmt.Sprintf("%d-08-31", year), Note: "Empiezan el 1 de julio; cada comunidad autónoma regula sus fechas: confirma en la tuya."},
			bf, cyber,
		}
	}
	return nil
}

// Occurrences lists the dates a recurring item falls on between from and to (inclusive, YYYY-MM-DD). The key of an
// occurrence is "<item id>|<date>": a job that creates the tasks of a day uses it so it never fires twice.
func Occurrences(it Item, from, to time.Time) []string {
	if it.PublishAt == "" || it.Recurrence == nil {
		if it.PublishAt != "" && day(from) <= it.PublishAt && it.PublishAt <= day(to) {
			return []string{it.PublishAt}
		}
		return nil
	}
	start, err := time.Parse("2006-01-02", it.PublishAt)
	if err != nil {
		return nil
	}
	n := it.Recurrence.Interval
	if n < 1 {
		n = 1
	}
	var until time.Time
	if it.Recurrence.Until != "" {
		until, _ = time.Parse("2006-01-02", it.Recurrence.Until)
	}
	var out []string
	for i := 0; i < 1000; i++ {
		var d time.Time
		switch it.Recurrence.Every {
		case "weekly":
			d = start.AddDate(0, 0, 7*n*i)
		case "monthly":
			y, m := start.Year(), int(start.Month())-1+n*i
			y, m = y+m/12, m%12+1
			last := time.Date(y, time.Month(m)+1, 0, 0, 0, 0, 0, time.UTC).Day()
			dd := start.Day()
			if dd > last {
				dd = last // «el 31» in a short month falls on its last day
			}
			d = time.Date(y, time.Month(m), dd, 0, 0, 0, 0, time.UTC)
		default:
			return nil
		}
		if d.After(to) || !until.IsZero() && d.After(until) {
			break
		}
		if !d.Before(from) {
			out = append(out, day(d))
		}
	}
	return out
}

// ItemInput creates or edits a piece.
type ItemInput struct {
	OfficeID     string      `json:"office_id"`
	Title        string      `json:"title"`
	Channel      string      `json:"channel"`
	Owner        string      `json:"owner"`
	PublishAt    string      `json:"publish_at"`
	Market       string      `json:"market"`
	Campaign     string      `json:"campaign"`
	Body         *string     `json:"body"`
	Recurrence   *Recurrence `json:"recurrence"`
	Embargo      bool        `json:"embargo"`
	EmbargoUntil string      `json:"embargo_until"` // YYYY-MM-DD or RFC3339
	AIGenerated  bool        `json:"ai_generated"`
}

func itemOf(r bizrec.Record) Item {
	var it Item
	_ = r.Decode(&it)
	it.ID, it.OfficeID, it.Status, it.CreatedBy, it.CreatedAt, it.UpdatedAt = r.ID, r.OfficeID, r.Status, r.CreatedBy, r.CreatedAt, r.UpdatedAt
	it.Embargo, it.EmbargoUntil = r.Embargo, r.EmbargoUntil
	return it
}

func (s *Service) putItem(ctx context.Context, org string, it Item) error {
	r := bizrec.Record{ID: it.ID, Kind: bizrec.KindEditorial, OfficeID: it.OfficeID, Status: it.Status, Embargo: it.Embargo, EmbargoUntil: it.EmbargoUntil,
		CreatedBy: it.CreatedBy, CreatedAt: it.CreatedAt, UpdatedAt: it.UpdatedAt}
	if err := r.Encode(it); err != nil {
		return err
	}
	return s.Store.Put(ctx, org, r)
}

func parseWhen(s string) (*time.Time, error) {
	s = strings.TrimSpace(s)
	if s == "" {
		return nil, nil
	}
	for _, layout := range []string{time.RFC3339, "2006-01-02"} {
		if t, err := time.Parse(layout, s); err == nil {
			t = t.UTC()
			return &t, nil
		}
	}
	return nil, bizrec.Invalid("dates are YYYY-MM-DD")
}

func (s *Service) fill(it *Item, in ItemInput) error {
	var err error
	if it.Title, err = s.Clean("title", in.Title, 160, true); err != nil {
		return err
	}
	if it.Channel, err = s.Clean("channel", in.Channel, 40, true); err != nil {
		return err
	}
	it.Channel = strings.ToLower(it.Channel)
	if it.Owner, err = s.Clean("owner", in.Owner, 80, false); err != nil {
		return err
	}
	if it.Campaign, err = s.Clean("campaign", in.Campaign, 120, false); err != nil {
		return err
	}
	if !validDay(in.PublishAt) {
		return bizrec.Invalid("dates are YYYY-MM-DD")
	}
	it.PublishAt, it.Market = in.PublishAt, strings.ToUpper(strings.TrimSpace(in.Market))
	if in.Body != nil {
		if it.Body, err = s.Clean("body", *in.Body, 30000, false); err != nil {
			return err
		}
	}
	if in.Recurrence != nil {
		r := *in.Recurrence
		if r.Every != "weekly" && r.Every != "monthly" {
			return bizrec.Invalid("a recurrence is weekly or monthly")
		}
		if r.Interval < 1 {
			r.Interval = 1
		}
		if r.Interval > 52 || !validDay(r.Until) {
			return bizrec.Invalid("the recurrence is not valid")
		}
		if it.PublishAt == "" {
			return bizrec.Invalid("a recurring piece needs a first date")
		}
		it.Recurrence = &r
	} else {
		it.Recurrence = nil
	}
	it.Embargo = in.Embargo
	if it.EmbargoUntil, err = parseWhen(in.EmbargoUntil); err != nil {
		return err
	}
	if it.EmbargoUntil != nil {
		it.Embargo = true
	}
	it.AIGenerated = in.AIGenerated
	return nil
}

// CreateItem adds a piece to the calendar of an office; it starts as an idea.
func (s *Service) CreateItem(ctx context.Context, org string, a bizrec.Actor, in ItemInput) (Item, error) {
	v := s.View(ctx, org)
	if !v.Member(a, in.OfficeID) {
		return Item{}, bizrec.Forbidden("you add pieces to the calendar of your own office")
	}
	it := Item{OfficeID: in.OfficeID, Status: StIdea}
	if err := s.fill(&it, in); err != nil {
		return Item{}, err
	}
	now := s.Clock()
	it.ID, it.CreatedBy, it.CreatedAt, it.UpdatedAt = bizrec.NewID(), a.ID, now, now
	if it.Owner == "" {
		it.Owner = a.ID
	}
	if err := s.putItem(ctx, org, it); err != nil {
		return Item{}, err
	}
	s.Log(ctx, org, a, "editorial.created", it.ID, map[string]any{"channel": it.Channel, "embargo": it.Embargo})
	return it, nil
}

// UpdateItem edits a piece. A piece in review or approved that changes goes back to borrador: what was approved was
// other words.
func (s *Service) UpdateItem(ctx context.Context, org string, a bizrec.Actor, id string, in ItemInput) (Item, error) {
	r, v, err := s.Load(ctx, org, a, bizrec.KindEditorial, id)
	if err != nil {
		return Item{}, err
	}
	it := itemOf(r)
	if !v.Member(a, it.OfficeID) {
		return Item{}, bizrec.Forbidden("you cannot edit this piece")
	}
	if it.Status == StPublished {
		return Item{}, bizrec.Invalid("a published piece is not edited: withdraw it first")
	}
	oldBody := it.Body
	in.OfficeID = it.OfficeID
	if err := s.fill(&it, in); err != nil {
		return Item{}, err
	}
	if (it.Status == StReview || it.Status == StApproved) && it.Body != oldBody {
		it.Status, it.Approvals = StDraft, nil
	}
	it.UpdatedAt = s.Clock()
	if err := s.putItem(ctx, org, it); err != nil {
		return Item{}, err
	}
	s.Log(ctx, org, a, "editorial.updated", it.ID, nil)
	return it, nil
}

// Move changes the state of a piece. The rules (C5): only the next steps exist; approving takes a leader of the
// office other than the author (and, if the piece makes claims, none unsupported); publishing takes an approved piece
// with that approval, and never while an embargo is in force.
func (s *Service) Move(ctx context.Context, org string, a bizrec.Actor, id, to, note string) (Item, error) {
	r, v, err := s.Load(ctx, org, a, bizrec.KindEditorial, id)
	if err != nil {
		return Item{}, err
	}
	it := itemOf(r)
	if !v.Member(a, it.OfficeID) {
		return Item{}, bizrec.Forbidden("you cannot move this piece")
	}
	if !containsFold(nextStates[it.Status], to) {
		return Item{}, bizrec.Invalid(fmt.Sprintf("a piece in «%s» cannot go to «%s»", it.Status, to))
	}
	now := s.Clock()
	switch to {
	case StApproved:
		if !v.Lead(a, it.OfficeID) {
			return Item{}, bizrec.Forbidden("a piece is approved by the leader of the office")
		}
		if a.ID == it.CreatedBy && !a.Open {
			return Item{}, bizrec.Forbidden("a piece is not approved by its author: another leader approves it")
		}
		if blocked, err := s.blockedClaims(ctx, org, a, it); err != nil {
			return Item{}, err
		} else if blocked > 0 {
			return Item{}, bizrec.Invalid(fmt.Sprintf("the piece has %d claims without support: review it before approving", blocked))
		}
		it.Approvals = append(it.Approvals, Approval{By: a.ID, At: now, Note: strings.TrimSpace(note)})
	case StPublished:
		if len(it.Approvals) == 0 {
			return Item{}, bizrec.Invalid("a piece is published after an approval")
		}
		if it.Embargoed(now) {
			return Item{}, bizrec.Invalid("the piece is under embargo: lift the embargo before publishing")
		}
	case StReview, StDraft, StIdea:
		if it.Status == StApproved {
			it.Approvals = nil // an approval is for one version
		}
	}
	it.Status, it.UpdatedAt = to, now
	if err := s.putItem(ctx, org, it); err != nil {
		return Item{}, err
	}
	s.Log(ctx, org, a, "editorial.moved", it.ID, map[string]any{"to": to})
	return it, nil
}

// Embargoed reports whether the piece is under embargo at a time.
func (it Item) Embargoed(now time.Time) bool {
	return it.Embargo && (it.EmbargoUntil == nil || now.Before(*it.EmbargoUntil))
}

func (s *Service) blockedClaims(ctx context.Context, org string, a bizrec.Actor, it Item) (int, error) {
	if strings.TrimSpace(it.Body) == "" {
		return 0, nil
	}
	res, err := s.Check(ctx, org, a, CheckInput{Text: it.Body, OfficeID: it.OfficeID, Market: it.Market})
	return res.Blocking, err
}

// LiftEmbargo ends the embargo of a piece (the leader of its office).
func (s *Service) LiftEmbargo(ctx context.Context, org string, a bizrec.Actor, id string) (Item, error) {
	r, v, err := s.Load(ctx, org, a, bizrec.KindEditorial, id)
	if err != nil {
		return Item{}, err
	}
	it := itemOf(r)
	if !v.Lead(a, it.OfficeID) {
		return Item{}, bizrec.Forbidden("the embargo is lifted by the leader of the office")
	}
	it.Embargo, it.EmbargoUntil, it.UpdatedAt = false, nil, s.Clock()
	if err := s.putItem(ctx, org, it); err != nil {
		return Item{}, err
	}
	s.Log(ctx, org, a, "editorial.embargo_lifted", it.ID, nil)
	return it, nil
}

// Calendar lists the pieces of the offices the actor belongs to in a range, recurring ones expanded. Embargoed
// pieces appear only for the members of their office (the rule of the records).
type CalendarEntry struct {
	Item Item   `json:"item"`
	Date string `json:"date"`
	Key  string `json:"key"` // occurrence key: "<id>|<date>"
}

func (s *Service) Calendar(ctx context.Context, org string, a bizrec.Actor, office string, from, to time.Time) ([]CalendarEntry, error) {
	rs, _, err := s.ListVisible(ctx, org, a, bizrec.KindEditorial)
	if err != nil {
		return nil, err
	}
	out := []CalendarEntry{}
	for _, r := range rs {
		if office != "" && r.OfficeID != office {
			continue
		}
		it := itemOf(r)
		for _, d := range Occurrences(it, from, to) {
			out = append(out, CalendarEntry{Item: it, Date: d, Key: it.ID + "|" + d})
		}
	}
	sortEntries(out)
	return out, nil
}

func sortEntries(l []CalendarEntry) {
	for i := 1; i < len(l); i++ {
		for j := i; j > 0 && l[j].Date < l[j-1].Date; j-- {
			l[j], l[j-1] = l[j-1], l[j]
		}
	}
}

// SearchItems finds pieces by words in the title, campaign or body. It returns only what the actor may read: an
// embargoed piece is not found by anybody outside the office until the embargo ends.
func (s *Service) SearchItems(ctx context.Context, org string, a bizrec.Actor, q string) ([]Item, error) {
	q = strings.TrimSpace(q)
	if q == "" {
		return nil, bizrec.Invalid("write what to look for")
	}
	rs, _, err := s.ListVisible(ctx, org, a, bizrec.KindEditorial)
	if err != nil {
		return nil, err
	}
	fq := bizrec.Fold(q)
	out := []Item{}
	for _, r := range rs {
		it := itemOf(r)
		if strings.Contains(bizrec.Fold(it.Title+" "+it.Campaign+" "+it.Body), fq) {
			out = append(out, it)
		}
	}
	return out, nil
}

// PreloadMarketDates creates, in the calendar of an office, the commercial dates of a country for a year as ideas
// marked «confirma fechas». It is idempotent: a date already loaded is not loaded twice.
func (s *Service) PreloadMarketDates(ctx context.Context, org string, a bizrec.Actor, office, country string, year int) ([]Item, error) {
	v := s.View(ctx, org)
	if !v.Member(a, office) {
		return nil, bizrec.Forbidden("you load dates into the calendar of your own office")
	}
	dates := MarketDates(country, year)
	if len(dates) == 0 {
		return nil, bizrec.Invalid("there are no commercial dates loaded for that country yet: add yours by hand")
	}
	if year < 2000 || year > 2100 {
		return nil, bizrec.Invalid("year is not valid")
	}
	rs, err := s.Store.List(ctx, org, bizrec.KindEditorial)
	if err != nil {
		return nil, err
	}
	have := map[string]bool{}
	for _, r := range rs {
		if r.OfficeID == office {
			it := itemOf(r)
			if it.Source == "market" {
				have[it.Market+"|"+it.Title] = true
			}
		}
	}
	var made []Item
	now := s.Clock()
	for _, d := range dates {
		title := fmt.Sprintf("%s %d", d.Name, year)
		if have[strings.ToUpper(country)+"|"+title] {
			continue
		}
		it := Item{ID: bizrec.NewID(), OfficeID: office, Title: title, Channel: "campana", Owner: a.ID, Status: StIdea, PublishAt: d.Start, Market: strings.ToUpper(country),
			Campaign: d.Name, Body: "", ConfirmDates: true, Source: "market", CreatedBy: a.ID, CreatedAt: now, UpdatedAt: now}
		it.Body = "" // the note travels apart, in the audit, not as content to publish
		if err := s.putItem(ctx, org, it); err != nil {
			return nil, err
		}
		made = append(made, it)
	}
	s.Log(ctx, org, a, "editorial.market_dates", "", map[string]any{"country": country, "year": year, "created": len(made)})
	return made, nil
}

// ConfirmDates clears the «confirma fechas» mark once a person checked the dates (and set the real ones).
func (s *Service) ConfirmDates(ctx context.Context, org string, a bizrec.Actor, id, publishAt string) (Item, error) {
	r, v, err := s.Load(ctx, org, a, bizrec.KindEditorial, id)
	if err != nil {
		return Item{}, err
	}
	it := itemOf(r)
	if !v.Member(a, it.OfficeID) {
		return Item{}, bizrec.Forbidden("you cannot edit this piece")
	}
	if publishAt != "" {
		if !validDay(publishAt) {
			return Item{}, bizrec.Invalid("dates are YYYY-MM-DD")
		}
		it.PublishAt = publishAt
	}
	it.ConfirmDates, it.UpdatedAt = false, s.Clock()
	if err := s.putItem(ctx, org, it); err != nil {
		return Item{}, err
	}
	s.Log(ctx, org, a, "editorial.dates_confirmed", it.ID, nil)
	return it, nil
}
