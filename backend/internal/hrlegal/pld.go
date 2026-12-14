package hrlegal

import (
	"context"
	"math"
	"slices"
	"sort"
	"strings"
	"time"

	"aiworkforce/backend/internal/domain"
)

// PLD / AML notices (L7): the operations of the month that may have to be reported, the notice prepared from them, the
// deadline watched and the filing recorded. In Mexico that is the notice of vulnerable activities of the LFPIORPI; in
// Spain the Ley 10/2010 on prevention of money laundering. WHAT is reportable, FROM WHAT AMOUNT and BY WHEN is law that
// changes, and this package does not state it: the company's lawyer loads the rules (activity, threshold in UMA, the
// day of the month the notice is due, the source) and confirms them. The starter list below only names the activities
// as codes, WITHOUT amounts, and every rule starts «sin confirmar»: «revisa con tu asesor».
//
// What the package does decide, in code, is the part that must never be silent:
//   - an operation is classified against the confirmed rule and the UMA value the company loaded (reportable), against
//     an unconfirmed one (candidate: treated as reportable for the deadline, so that a missing confirmation never hides a
//     notice), or against none (no_rule: shown, so somebody loads the rule);
//   - a notice for each (activity, month) with reportable or candidate operations is created by the daily scan, so
//     nobody has to remember to open it;
//   - the notice is prepared by one person, marked ready by ANOTHER, and filed with the acknowledgement reference of the
//     authority; filing without a reference is refused;
//   - the deadline is watched: reminders 7, 3 and 1 day before and the same day, and from the day after it passes the
//     notice is «missed» and the people responsible are told every day until it is filed. A missed notice is never
//     closed by the system.

// Kinds (hl_docs).
const (
	KindPLDRules  = "pld_rules"
	KindPLDOp     = "pld_op"
	KindPLDNotice = "pld_notice"
	KindRepse     = "repse_check"
)

// Notice states.
const (
	NoticeDraft  = "draft"
	NoticeReady  = "ready"
	NoticeFiled  = "filed"
	NoticeMissed = "missed"
)

// PLDRule is the company's rule for one activity in one country.
type PLDRule struct {
	Country      string  `json:"country"`
	Activity     string  `json:"activity"`      // a code; the screen writes its name
	ThresholdUMA float64 `json:"threshold_uma"` // amount from which the operation is reportable, in UMA; 0 = not loaded
	DeadlineDay  int     `json:"deadline_day"`  // the day of the following month the notice is due; 0 = the person sets the date
	Source       string  `json:"source"`        // the provision the lawyer took it from
	Confirmed    bool    `json:"confirmed"`
	ConfirmedBy  string  `json:"confirmed_by,omitempty"`
	ConfirmedAt  string  `json:"confirmed_at,omitempty"`
}

// PLDSettings are the rules, the UMA value and who is told.
type PLDSettings struct {
	UMAValue    float64   `json:"uma_value"` // value of one UMA, as of UMAAsOf
	UMACurrency string    `json:"uma_currency"`
	UMAAsOf     string    `json:"uma_as_of"`
	UMASource   string    `json:"uma_source"`
	Rules       []PLDRule `json:"rules"`
	Owners      []string  `json:"owners"` // told about reminders and missed notices (besides the legal contacts)
}

// StarterPLDActivities names the activities as codes (the screens write the names). They carry NO threshold and NO
// deadline: those are loaded and confirmed by the company's lawyer.
var StarterPLDActivities = map[string][]string{
	"MX": {"real_estate", "vehicles", "jewelry_metals", "art_antiques", "donations", "gaming", "credit_cards_services", "armoring", "professional_services", "other"},
	"ES": {"systematic_communication", "suspicion_communication", "other"},
}

// DefaultPLDDeadlineDay is the day of the following month the Mexican notice is due, as the calendar of obligations of
// the product has it (cycles legal.mx_avisos). It is a starting value, unconfirmed like the rest.
const DefaultPLDDeadlineDay = 17

// PLDOp is one operation that may be reportable.
type PLDOp struct {
	ID       string  `json:"id"`
	Country  string  `json:"country"`
	Activity string  `json:"activity"`
	Date     string  `json:"date"`
	Client   string  `json:"client"` // who the operation is with, as the company records it
	Amount   float64 `json:"amount"`
	Currency string  `json:"currency"`
	Note     string  `json:"note,omitempty"`
	NoticeID string  `json:"notice_id,omitempty"`
	By       string  `json:"by"`
	// filled when reading
	Class string `json:"class,omitempty"` // reportable | candidate | below | no_rule
}

// PLDNotice is the notice of one activity for one month.
type PLDNotice struct {
	ID          string   `json:"id"`
	Country     string   `json:"country"`
	Activity    string   `json:"activity"`
	Month       string   `json:"month"` // YYYY-MM of the operations
	Due         string   `json:"due"`
	Status      string   `json:"status"`
	OpIDs       []string `json:"op_ids"`
	Unconfirmed bool     `json:"unconfirmed,omitempty"` // built on a rule nobody confirmed
	PreparedBy  string   `json:"prepared_by,omitempty"`
	ReadyBy     string   `json:"ready_by,omitempty"`
	FiledBy     string   `json:"filed_by,omitempty"`
	FiledOn     string   `json:"filed_on,omitempty"`
	Receipt     string   `json:"receipt,omitempty"` // acknowledgement reference of the authority
	Reminded    []int    `json:"reminded,omitempty"`
	LastMissed  string   `json:"last_missed,omitempty"` // the last day a «missed» reminder went out
	// filled when reading
	DaysLeft int  `json:"days_left"`
	Overdue  bool `json:"overdue,omitempty"`
}

func (s *Service) pldActor(ctx context.Context, org string, a Actor) error {
	st, err := s.Settings(ctx, org)
	if err != nil {
		return err
	}
	if !s.isLegal(a, st) {
		return notFound()
	}
	return nil
}

func (s *Service) pldSettings(ctx context.Context, org string) (PLDSettings, error) {
	v, _, err := load[PLDSettings](ctx, s, org, KindPLDRules, "main")
	if v.Rules == nil {
		v.Rules = []PLDRule{}
	}
	return v, err
}

// PLDSettings returns the rules; with none loaded, the starter list of activities (unconfirmed, without amounts).
func (s *Service) PLDSettings(ctx context.Context, org string, a Actor) (PLDSettings, error) {
	if err := s.pldActor(ctx, org, a); err != nil {
		return PLDSettings{}, err
	}
	return s.pldSettings(ctx, org)
}

// PutPLDSettings stores the rules. Confirming a rule needs its threshold or its deadline and the provision it comes from,
// and is the person's act: ConfirmedBy is set here from who asks, never from the body.
func (s *Service) PutPLDSettings(ctx context.Context, org string, a Actor, in PLDSettings) (PLDSettings, error) {
	if err := s.pldActor(ctx, org, a); err != nil {
		return PLDSettings{}, err
	}
	old, err := s.pldSettings(ctx, org)
	if err != nil {
		return PLDSettings{}, err
	}
	if in.UMAValue < 0 || math.IsNaN(in.UMAValue) {
		return PLDSettings{}, coded(domain.ErrInvalid, "pld_uma")
	}
	if in.UMAValue > 0 {
		if _, e := time.Parse("2006-01-02", in.UMAAsOf); e != nil || strings.TrimSpace(in.UMASource) == "" {
			return PLDSettings{}, coded(domain.ErrInvalid, "pld_uma") // a value without its date and source is a guess
		}
		in.UMACurrency = strings.ToUpper(strings.TrimSpace(in.UMACurrency))
		if len(in.UMACurrency) != 3 {
			return PLDSettings{}, coded(domain.ErrInvalid, "pld_uma")
		}
	}
	prev := map[string]PLDRule{}
	for _, r := range old.Rules {
		prev[r.Country+"|"+r.Activity] = r
	}
	now := s.now().Format("2006-01-02")
	seen := map[string]bool{}
	rules := []PLDRule{}
	for _, r := range in.Rules {
		r.Country, r.Activity, r.Source = strings.ToUpper(strings.TrimSpace(r.Country)), strings.TrimSpace(r.Activity), strings.TrimSpace(r.Source)
		key := r.Country + "|" + r.Activity
		if len(r.Country) != 2 || r.Activity == "" || seen[key] || r.ThresholdUMA < 0 || r.DeadlineDay < 0 || r.DeadlineDay > 28 {
			return PLDSettings{}, coded(domain.ErrInvalid, "pld_rule")
		}
		seen[key] = true
		p := prev[key]
		if r.Confirmed {
			if r.Source == "" || r.ThresholdUMA <= 0 {
				return PLDSettings{}, coded(domain.ErrInvalid, "pld_confirm_needs_source")
			}
			if p.Confirmed && p.ThresholdUMA == r.ThresholdUMA && p.DeadlineDay == r.DeadlineDay && p.Source == r.Source {
				r.ConfirmedBy, r.ConfirmedAt = p.ConfirmedBy, p.ConfirmedAt // unchanged: the confirmation stays with who made it
			} else {
				r.ConfirmedBy, r.ConfirmedAt = a.ID, now // a change is confirmed again, by the person who changed it
			}
		} else {
			r.ConfirmedBy, r.ConfirmedAt = "", ""
		}
		rules = append(rules, r)
	}
	in.Rules, in.Owners = rules, uniq(in.Owners)
	if err := s.put(ctx, org, KindPLDRules, "main", "", "", a.ID, in); err != nil {
		return PLDSettings{}, err
	}
	s.audit(ctx, org, a.ID, "hrlegal.pld.rules", "pld", "main", map[string]any{"rules": len(rules)})
	return in, nil
}

func ruleFor(st PLDSettings, country, activity string) (PLDRule, bool) {
	for _, r := range st.Rules {
		if r.Country == country && r.Activity == activity {
			return r, true
		}
	}
	return PLDRule{}, false
}

// classify says what an operation is against the rules.
func classify(st PLDSettings, op PLDOp) string {
	r, ok := ruleFor(st, op.Country, op.Activity)
	if !ok || r.ThresholdUMA <= 0 || st.UMAValue <= 0 {
		return "no_rule"
	}
	if st.UMACurrency != "" && !strings.EqualFold(op.Currency, st.UMACurrency) {
		return "currency" // the operation is in another currency than the UMA: a person converts it first
	}
	if op.Amount >= r.ThresholdUMA*st.UMAValue {
		if r.Confirmed {
			return "reportable"
		}
		return "candidate"
	}
	return "below"
}

// PLDOpInput records an operation.
type PLDOpInput struct {
	Country  string  `json:"country"`
	Activity string  `json:"activity"`
	Date     string  `json:"date"`
	Client   string  `json:"client"`
	Amount   float64 `json:"amount"`
	Currency string  `json:"currency"`
	Note     string  `json:"note"`
}

// RecordPLDOp records an operation of a vulnerable activity. Legal contacts, compliance and the direction.
func (s *Service) RecordPLDOp(ctx context.Context, org string, a Actor, in PLDOpInput) (PLDOp, error) {
	if err := s.pldActor(ctx, org, a); err != nil {
		return PLDOp{}, err
	}
	d, e := time.Parse("2006-01-02", in.Date)
	op := PLDOp{ID: newID("pop"), Country: strings.ToUpper(strings.TrimSpace(in.Country)), Activity: strings.TrimSpace(in.Activity), Date: in.Date,
		Client: strings.TrimSpace(in.Client), Amount: in.Amount, Currency: strings.ToUpper(strings.TrimSpace(in.Currency)), Note: strings.TrimSpace(in.Note), By: a.ID}
	if e != nil || len(op.Country) != 2 || op.Activity == "" || op.Client == "" || op.Amount <= 0 || math.IsNaN(op.Amount) || len(op.Currency) != 3 || len(op.Client) > 200 || len(op.Note) > 500 {
		return PLDOp{}, coded(domain.ErrInvalid, "pld_op")
	}
	if d.After(s.now().AddDate(0, 0, 1)) {
		return PLDOp{}, coded(domain.ErrInvalid, "pld_op_future")
	}
	if err := s.put(ctx, org, KindPLDOp, op.ID, "", "", a.ID, op); err != nil {
		return PLDOp{}, err
	}
	s.audit(ctx, org, a.ID, "hrlegal.pld.op", "pld", op.ID, map[string]any{"activity": op.Activity, "country": op.Country}) // never the client or the amount
	st, _ := s.pldSettings(ctx, org)
	op.Class = classify(st, op)
	return op, nil
}

// PLDOps lists the operations of a month with their classification.
func (s *Service) PLDOps(ctx context.Context, org string, a Actor, month string) ([]PLDOp, error) {
	if err := s.pldActor(ctx, org, a); err != nil {
		return nil, err
	}
	all, err := loadAll[PLDOp](ctx, s, org, KindPLDOp)
	if err != nil {
		return nil, err
	}
	st, _ := s.pldSettings(ctx, org)
	out := []PLDOp{}
	for _, o := range all {
		if month == "" || strings.HasPrefix(o.Date, month) {
			o.Class = classify(st, o)
			out = append(out, o)
		}
	}
	sort.Slice(out, func(i, j int) bool { return out[i].Date > out[j].Date })
	return out, nil
}

func dueFor(st PLDSettings, country, activity, month string) string {
	r, ok := ruleFor(st, country, activity)
	day := 0
	switch {
	case ok && r.DeadlineDay > 0:
		day = r.DeadlineDay
	case country == "MX":
		day = DefaultPLDDeadlineDay
	}
	if day == 0 {
		return ""
	}
	m, err := time.Parse("2006-01", month)
	if err != nil {
		return ""
	}
	return time.Date(m.Year(), m.Month()+1, day, 0, 0, 0, 0, time.UTC).Format("2006-01-02")
}

func (s *Service) noticeView(n PLDNotice) PLDNotice {
	if d, err := time.Parse("2006-01-02", n.Due); err == nil {
		today := s.now().Truncate(24 * time.Hour)
		n.DaysLeft = int(d.Sub(today).Hours() / 24)
		n.Overdue = n.Status != NoticeFiled && n.DaysLeft < 0
	}
	return n
}

// PrepareNotice builds (or refreshes, while it is a draft) the notice of one activity for one month from the operations
// that are reportable or candidates. The due date comes from the rule; when the rule has none, the person gives it.
func (s *Service) PrepareNotice(ctx context.Context, org string, a Actor, country, activity, month, due string) (PLDNotice, error) {
	if err := s.pldActor(ctx, org, a); err != nil {
		return PLDNotice{}, err
	}
	return s.prepare(ctx, org, a.ID, strings.ToUpper(strings.TrimSpace(country)), strings.TrimSpace(activity), month, due)
}

func (s *Service) prepare(ctx context.Context, org, by, country, activity, month, due string) (PLDNotice, error) {
	if _, err := time.Parse("2006-01", month); err != nil || len(country) != 2 || activity == "" {
		return PLDNotice{}, coded(domain.ErrInvalid, "pld_notice")
	}
	st, err := s.pldSettings(ctx, org)
	if err != nil {
		return PLDNotice{}, err
	}
	ops, err := loadAll[PLDOp](ctx, s, org, KindPLDOp)
	if err != nil {
		return PLDNotice{}, err
	}
	id := "pn_" + strings.ToLower(country) + "_" + activity + "_" + month
	n, found, err := load[PLDNotice](ctx, s, org, KindPLDNotice, id)
	if err != nil {
		return PLDNotice{}, err
	}
	if found && n.Status != NoticeDraft && n.Status != NoticeMissed {
		return s.noticeView(n), nil // ready or filed: no longer rebuilt
	}
	var picked []string
	unconfirmed := false
	for _, o := range ops {
		if o.Country != country || o.Activity != activity || !strings.HasPrefix(o.Date, month) {
			continue
		}
		switch classify(st, o) {
		case "reportable":
			picked = append(picked, o.ID)
		case "candidate":
			picked = append(picked, o.ID)
			unconfirmed = true
		}
	}
	if len(picked) == 0 {
		return PLDNotice{}, coded(domain.ErrConflict, "pld_nothing_reportable")
	}
	sort.Strings(picked)
	d := dueFor(st, country, activity, month)
	if d == "" {
		if _, e := time.Parse("2006-01-02", due); e != nil {
			return PLDNotice{}, coded(domain.ErrInvalid, "pld_due_required")
		}
		d = due
	}
	if !found {
		n = PLDNotice{ID: id, Country: country, Activity: activity, Month: month, Status: NoticeDraft, PreparedBy: by}
	}
	n.Due, n.OpIDs, n.Unconfirmed = d, picked, unconfirmed
	if err := s.put(ctx, org, KindPLDNotice, n.ID, "", "", by, n); err != nil {
		return PLDNotice{}, err
	}
	for _, o := range ops {
		if slices.Contains(picked, o.ID) && o.NoticeID != n.ID {
			o.NoticeID = n.ID
			_ = s.put(ctx, org, KindPLDOp, o.ID, "", "", by, o)
		}
	}
	s.audit(ctx, org, by, "hrlegal.pld.notice.prepare", "pld", n.ID, map[string]any{"ops": len(picked), "unconfirmed": unconfirmed})
	return s.noticeView(n), nil
}

// PLDNotices lists the notices, the ones that need action first.
func (s *Service) PLDNotices(ctx context.Context, org string, a Actor) ([]PLDNotice, error) {
	if err := s.pldActor(ctx, org, a); err != nil {
		return nil, err
	}
	all, err := loadAll[PLDNotice](ctx, s, org, KindPLDNotice)
	if err != nil {
		return nil, err
	}
	out := make([]PLDNotice, 0, len(all))
	for _, n := range all {
		out = append(out, s.noticeView(n))
	}
	sort.Slice(out, func(i, j int) bool {
		fi, fj := out[i].Status == NoticeFiled, out[j].Status == NoticeFiled
		if fi != fj {
			return !fi
		}
		return out[i].Due < out[j].Due
	})
	return out, nil
}

// MarkNoticeReady says the notice was reviewed: a person other than who prepared it.
func (s *Service) MarkNoticeReady(ctx context.Context, org string, a Actor, id string) (PLDNotice, error) {
	if err := s.pldActor(ctx, org, a); err != nil {
		return PLDNotice{}, err
	}
	n, ok, err := load[PLDNotice](ctx, s, org, KindPLDNotice, id)
	if err != nil || !ok {
		return PLDNotice{}, notFound()
	}
	if n.Status == NoticeFiled || n.Status == NoticeReady {
		return PLDNotice{}, coded(domain.ErrConflict, "pld_state")
	}
	if a.ID == n.PreparedBy {
		return PLDNotice{}, coded(domain.ErrForbidden, "pld_reviewer_must_differ")
	}
	n.Status, n.ReadyBy = NoticeReady, a.ID
	if err := s.put(ctx, org, KindPLDNotice, n.ID, "", "", a.ID, n); err != nil {
		return PLDNotice{}, err
	}
	s.audit(ctx, org, a.ID, "hrlegal.pld.notice.ready", "pld", n.ID, nil)
	return s.noticeView(n), nil
}

// FileNotice records that the notice was filed with the authority. The acknowledgement reference is required: without it
// nothing says it was filed. A notice filed late is recorded as it is; it is not hidden.
func (s *Service) FileNotice(ctx context.Context, org string, a Actor, id, receipt, filedOn string) (PLDNotice, error) {
	if err := s.pldActor(ctx, org, a); err != nil {
		return PLDNotice{}, err
	}
	n, ok, err := load[PLDNotice](ctx, s, org, KindPLDNotice, id)
	if err != nil || !ok {
		return PLDNotice{}, notFound()
	}
	if n.Status == NoticeFiled {
		return PLDNotice{}, coded(domain.ErrConflict, "pld_state")
	}
	if n.ReadyBy == "" {
		return PLDNotice{}, coded(domain.ErrConflict, "pld_not_ready")
	}
	receipt = strings.TrimSpace(receipt)
	if receipt == "" || len(receipt) > 120 {
		return PLDNotice{}, coded(domain.ErrInvalid, "pld_receipt_required")
	}
	if _, e := time.Parse("2006-01-02", filedOn); e != nil {
		return PLDNotice{}, coded(domain.ErrInvalid, "pld_notice")
	}
	n.Status, n.Receipt, n.FiledOn, n.FiledBy = NoticeFiled, receipt, filedOn, a.ID
	if err := s.put(ctx, org, KindPLDNotice, n.ID, "", "", a.ID, n); err != nil {
		return PLDNotice{}, err
	}
	s.audit(ctx, org, a.ID, "hrlegal.pld.notice.filed", "pld", n.ID, map[string]any{"late": filedOn > n.Due})
	return s.noticeView(n), nil
}

// pldReminderDays are the days before the deadline at which the people responsible are told once.
var pldReminderDays = []int{7, 3, 1, 0}

// ScanPLD opens the notices that must exist, sends the reminders and flags the missed ones. It runs with the hourly scan.
// It returns how many messages went out.
func (s *Service) ScanPLD(ctx context.Context, org string) (int, error) {
	st, err := s.pldSettings(ctx, org)
	if err != nil {
		return 0, err
	}
	set, _ := s.Settings(ctx, org)
	who := uniq(append(slices.Clone(st.Owners), set.LegalContacts...))
	ops, err := loadAll[PLDOp](ctx, s, org, KindPLDOp)
	if err != nil {
		return 0, err
	}
	// a notice must exist for every (activity, month) with something reportable or a candidate: nobody has to remember
	type key struct{ c, a, m string }
	need := map[key]bool{}
	for _, o := range ops {
		if c := classify(st, o); (c == "reportable" || c == "candidate") && len(o.Date) >= 7 {
			need[key{o.Country, o.Activity, o.Date[:7]}] = true
		}
	}
	for k := range need {
		id := "pn_" + strings.ToLower(k.c) + "_" + k.a + "_" + k.m
		if _, found, _ := load[PLDNotice](ctx, s, org, KindPLDNotice, id); !found {
			if _, err := s.prepare(ctx, org, "system", k.c, k.a, k.m, ""); err != nil {
				continue // a notice with no deadline rule needs a person to give the date: the screen lists those
			}
		}
	}
	notices, err := loadAll[PLDNotice](ctx, s, org, KindPLDNotice)
	if err != nil {
		return 0, err
	}
	today := s.now().Truncate(24 * time.Hour)
	todayS := today.Format("2006-01-02")
	sent := 0
	for _, n := range notices {
		if n.Status == NoticeFiled {
			continue
		}
		d, e := time.Parse("2006-01-02", n.Due)
		if e != nil {
			continue
		}
		left := int(d.Sub(today).Hours() / 24)
		changed := false
		if left < 0 {
			if n.Status != NoticeMissed {
				n.Status, changed = NoticeMissed, true
			}
			if n.LastMissed != todayS { // every day until it is filed
				n.LastMissed, changed = todayS, true
				if s.Notify != nil && len(who) > 0 {
					s.Notify(ctx, org, Notice{To: who, Title: "Aviso PLD vencido: " + n.Activity + " " + n.Month, Body: "pld_missed|" + n.Due, URL: "/departamento?tab=work"})
					sent++
				}
			}
		} else {
			// every threshold already reached is marked, and ONE message goes out for them all
			fresh := false
			for _, th := range pldReminderDays {
				if left <= th && !slices.Contains(n.Reminded, th) {
					n.Reminded = append(n.Reminded, th)
					fresh, changed = true, true
				}
			}
			if fresh && s.Notify != nil && len(who) > 0 {
				s.Notify(ctx, org, Notice{To: who, Title: "Aviso PLD por vencer: " + n.Activity + " " + n.Month, Body: "pld_due|" + n.Due, URL: "/departamento?tab=work"})
				sent++
			}
		}
		if changed {
			if err := s.put(ctx, org, KindPLDNotice, n.ID, "", "", "system", n); err != nil {
				return sent, err
			}
			s.audit(ctx, org, "system", "hrlegal.pld.notice.scan", "pld", n.ID, map[string]any{"days_left": left})
		}
	}
	return sent, nil
}
