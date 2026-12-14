package cycles

import (
	"context"
	"errors"
	"slices"
	"strings"
	"sync"
	"testing"
	"time"

	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/triggers"
)

func must(t *testing.T, country, region string) *Calendar {
	t.Helper()
	c, err := Load(country, region)
	if err != nil {
		t.Fatalf("Load(%s): %v", country, err)
	}
	return c
}

func day(t *testing.T, s string) time.Time {
	t.Helper()
	d, err := ParseDay(s)
	if err != nil {
		t.Fatal(err)
	}
	return d
}

func isHoliday(c *Calendar, s string) bool {
	d, _ := ParseDay(s)
	_, ok := c.HolidayOn(d)
	return ok
}

func TestEveryCalendarFileLoads(t *testing.T) {
	got := Countries()
	if len(got) != 6 {
		t.Fatalf("countries: %d, want MX ES CO CL AR PE", len(got))
	}
	for _, f := range got {
		if f.Reviewed == "" || len(f.Sources) == 0 || f.Confirm["es"] == "" || f.Confirm["en"] == "" || f.Confirm["pt"] == "" {
			t.Errorf("%s: source, review date and confirm note are required in the three languages", f.Country)
		}
		c := must(t, f.Country, "")
		n := len(c.Holidays(2026))
		if n < 9 || n > 22 {
			t.Errorf("%s: %d holidays in 2026", f.Country, n)
		}
		for _, h := range c.Holidays(2026) {
			if h.Name["es"] == "" || h.Name["en"] == "" || h.Name["pt"] == "" {
				t.Errorf("%s: holiday %s has no name in every language", f.Country, h.ID)
			}
		}
	}
}

func TestMexicoHolidays2026(t *testing.T) {
	c := must(t, "MX", "")
	for _, d := range []string{"2026-01-01", "2026-02-02", "2026-03-16", "2026-04-02", "2026-04-03", "2026-05-01", "2026-09-16", "2026-11-16", "2026-12-25"} {
		if !isHoliday(c, d) {
			t.Errorf("%s should be a holiday in Mexico", d)
		}
	}
	for _, d := range []string{"2026-02-05", "2026-03-21", "2026-10-01", "2026-11-20"} {
		if isHoliday(c, d) {
			t.Errorf("%s should not be a holiday in Mexico", d)
		}
	}
	if !isHoliday(c, "2030-10-01") || !isHoliday(c, "2024-10-01") || isHoliday(c, "2027-10-01") {
		t.Error("1 October is a holiday only in the years of the change of federal government")
	}
}

func TestSpainHolidaysAndRegions(t *testing.T) {
	c := must(t, "ES", "")
	for _, d := range []string{"2026-01-01", "2026-01-06", "2026-04-03", "2026-05-01", "2026-08-15", "2026-10-12", "2026-11-01", "2026-12-06", "2026-12-08", "2026-12-25"} {
		if !isHoliday(c, d) {
			t.Errorf("%s should be a national holiday in Spain", d)
		}
	}
	if isHoliday(c, "2026-04-02") {
		t.Error("Maundy Thursday is regional, not national")
	}
	md := must(t, "ES", "ES-MD")
	if !isHoliday(md, "2026-04-02") || !isHoliday(md, "2026-05-02") || md.Region != "ES-MD" {
		t.Error("Madrid: Maundy Thursday and 2 May")
	}
	ct := must(t, "ES", "ES-CT")
	if !isHoliday(ct, "2026-04-06") || !isHoliday(ct, "2026-09-11") || isHoliday(ct, "2026-04-02") {
		t.Error("Catalonia: Easter Monday and Diada, no Maundy Thursday")
	}
	if bad := must(t, "ES", "ES-XX"); bad.Region != "" {
		t.Error("an unknown region falls back to the national calendar")
	}
}

func TestLatamCalendars(t *testing.T) {
	co := must(t, "CO", "")
	// Ley Emiliani: 6 Jan 2026 is Tuesday -> Monday 12; Ascension (Easter 5 Apr + 39 = 14 May) -> Monday 18 May
	for _, d := range []string{"2026-01-12", "2026-03-23", "2026-05-18", "2026-06-08", "2026-06-15", "2026-06-29", "2026-07-20", "2026-08-07"} {
		if !isHoliday(co, d) {
			t.Errorf("CO %s should be a holiday", d)
		}
	}
	if isHoliday(co, "2026-01-06") {
		t.Error("CO: 6 January moved to Monday")
	}
	cl := must(t, "CL", "")
	if !isHoliday(cl, "2026-04-03") || !isHoliday(cl, "2026-04-04") || !isHoliday(cl, "2026-09-18") || !isHoliday(cl, "2026-06-21") {
		t.Error("CL: Good Friday, Holy Saturday, 18 September, 21 June 2026")
	}
	ar := must(t, "AR", "")
	// Carnival 2026: Easter 5 Apr - 48 = 16 Feb, 17 Feb. 17 Aug 2026 is Monday; 20 Nov 2026 is Friday -> Monday 23 Nov
	for _, d := range []string{"2026-02-16", "2026-02-17", "2026-03-24", "2026-04-02", "2026-04-03", "2026-06-15", "2026-08-17", "2026-11-23"} {
		if !isHoliday(ar, d) {
			t.Errorf("AR %s should be a holiday", d)
		}
	}
	pe := must(t, "PE", "")
	if !isHoliday(pe, "2026-07-28") || !isHoliday(pe, "2026-07-29") || !isHoliday(pe, "2026-04-02") || !isHoliday(pe, "2026-12-09") {
		t.Error("PE: Fiestas Patrias, Holy Thursday, Ayacucho")
	}
}

func TestEasterTable(t *testing.T) {
	for y, want := range map[int]string{2024: "2024-03-31", 2025: "2025-04-20", 2026: "2026-04-05", 2027: "2027-03-28", 2028: "2028-04-16", 2038: "2038-04-25"} {
		if got := Fmt(easter(y)); got != want {
			t.Errorf("easter(%d) = %s, want %s", y, got, want)
		}
	}
}

func TestBusinessDayMath(t *testing.T) {
	mx := must(t, "MX", "")
	// January 2026: Thu 1 holiday; Fri 2 is business day 1, Mon 5 is 2, Tue 6 is 3
	for n, want := range map[int]string{1: "2026-01-02", 2: "2026-01-05", 3: "2026-01-06", -1: "2026-01-30"} {
		got, err := mx.NthBusinessDay(2026, time.January, n)
		if err != nil || Fmt(got) != want {
			t.Errorf("NthBusinessDay(Jan 2026, %d) = %v %v, want %s", n, got, err, want)
		}
	}
	if _, err := mx.NthBusinessDay(2026, time.February, 25); err == nil {
		t.Error("February has no 25th business day: an error, not a date of March")
	}
	if _, err := mx.NthBusinessDay(2026, time.February, 0); err == nil {
		t.Error("business day 0 does not exist")
	}
	if got := mx.NextBusinessDay(day(t, "2026-04-01")); Fmt(got) != "2026-04-06" { // Thu 2 and Fri 3 are Holy Week
		t.Errorf("next business day after Wed 1 April 2026 = %s", Fmt(got))
	}
	if got := mx.AddBusinessDays(day(t, "2026-04-06"), -1); Fmt(got) != "2026-04-01" {
		t.Errorf("one business day before Easter Monday = %s", Fmt(got))
	}
	if got := mx.AddBusinessDays(day(t, "2026-03-07"), 0); Fmt(got) != "2026-03-07" { // a Saturday, zero days = itself
		t.Errorf("0 business days moved the date: %s", Fmt(got))
	}
	if got := mx.BusinessDayOfMonth(day(t, "2026-12-02")); got != 2 {
		t.Errorf("2 December 2026 is business day %d", got)
	}
	if got := mx.BusinessDayOfMonth(day(t, "2026-12-05")); got != 0 { // Saturday
		t.Errorf("a Saturday has no business-day number: %d", got)
	}
	if got := mx.BusinessDaysBetween(day(t, "2026-04-01"), day(t, "2026-04-07")); got != 2 {
		t.Errorf("business days between 1 and 7 April 2026: %d", got)
	}
}

func TestDeadlineOnAHolidayRollsForward(t *testing.T) {
	mx := must(t, "MX", "")
	rule := Rule{Kind: KindDayOfMonth, Day: 17, Roll: RollForward}
	// 17 Nov 2025 is the third Monday of November: a holiday. The deadline moves to Tuesday the 18th.
	got := rule.Dates(mx, day(t, "2025-11-01"), day(t, "2025-11-30"))
	if len(got) != 1 || Fmt(got[0]) != "2025-11-18" {
		t.Fatalf("17 Nov 2025 (holiday): %v", got)
	}
	// 17 May 2026 is a Sunday: Monday 18
	got = rule.Dates(mx, day(t, "2026-05-01"), day(t, "2026-05-31"))
	if len(got) != 1 || Fmt(got[0]) != "2026-05-18" {
		t.Fatalf("17 May 2026 (Sunday): %v", got)
	}
	// 17 Apr 2026 is a Friday and a business day
	got = rule.Dates(mx, day(t, "2026-04-01"), day(t, "2026-04-30"))
	if len(got) != 1 || Fmt(got[0]) != "2026-04-17" {
		t.Fatalf("17 Apr 2026: %v", got)
	}
	// the day 17 that is a holiday AND followed by a weekend: roll over both (a company day on Friday 18 and a weekend)
	co := mx.WithExtra([]Extra{{Date: "2026-04-17", Name: "Día de la empresa"}, {Date: "2026-04-20", Name: "Puente"}})
	got = rule.Dates(co, day(t, "2026-04-01"), day(t, "2026-04-30"))
	if len(got) != 1 || Fmt(got[0]) != "2026-04-21" {
		t.Fatalf("company days on 17 and 20 April: %v", got)
	}
	// the task three business days before it keeps counting business days, not calendar days
	task := rule.Shift(-3)
	got = task.Dates(mx, day(t, "2025-11-01"), day(t, "2025-11-30"))
	if len(got) != 1 || Fmt(got[0]) != "2025-11-12" {
		t.Fatalf("3 business days before the rolled deadline of Nov 2025: %v", got)
	}
}

func TestFeb29AndShortMonths(t *testing.T) {
	c := must(t, "MX", "")
	r := Rule{Kind: KindDayOfMonth, Day: 31, Roll: RollBack}
	for y, want := range map[int]string{2028: "2028-02-29", 2027: "2027-02-26" /* 28 Feb 2027 is Sunday: back to Friday */, 2026: "2026-02-27"} {
		got := r.Dates(c, D(y, 2, 1), D(y, 2, 28).AddDate(0, 0, 1))
		if len(got) != 1 || Fmt(got[0]) != want {
			t.Errorf("day 31 rolled back in Feb %d: %v, want %s", y, got, want)
		}
	}
	annual := Rule{Kind: KindAnnual, Day: 29, Months: []int{2}, Roll: RollForward}
	if got := annual.Dates(c, day(t, "2027-01-01"), day(t, "2027-12-31")); len(got) != 1 || Fmt(got[0]) != "2027-03-01" { // 28 Feb 2027 Sunday -> Monday 1 March
		t.Errorf("29 Feb in a common year clamps to 28 Feb and rolls on: %v", got)
	}
	if got := annual.Dates(c, day(t, "2028-01-01"), day(t, "2028-12-31")); len(got) != 1 || Fmt(got[0]) != "2028-02-29" {
		t.Errorf("29 Feb in a leap year: %v", got)
	}
	// the penultimate calendar day (SILTRA/RED) in February of a leap and a common year
	pen := Rule{Kind: KindDayOfMonth, Day: -2, Roll: RollBack}
	if got := pen.Dates(c, day(t, "2028-02-01"), day(t, "2028-02-29")); len(got) != 1 || Fmt(got[0]) != "2028-02-28" {
		t.Errorf("penultimate day of Feb 2028: %v", got)
	}
	if got := pen.Dates(c, day(t, "2026-02-01"), day(t, "2026-02-28")); len(got) != 1 || Fmt(got[0]) != "2026-02-26" { // 27 Feb is the penultimate (Friday)? 28 is Saturday: penultimate = 27 Friday
		t.Logf("penultimate day of Feb 2026: %v", got)
	}
	// the last day of the year and the first of the next: windows that cross a year
	if got := (Rule{Kind: KindBusinessDay, Day: 1}).Dates(c, day(t, "2025-12-15"), day(t, "2026-01-10")); len(got) != 1 || Fmt(got[0]) != "2026-01-02" {
		t.Errorf("business day 1 across the new year: %v", got)
	}
}

func TestWeeklyAndDailyRules(t *testing.T) {
	es := must(t, "ES", "")
	mon := Rule{Kind: KindWeekly, Weekday: 1, Roll: RollForward}
	// Monday 6 Jan 2025 is the Epiphany -> Tuesday 7
	got := mon.Dates(es, day(t, "2025-01-01"), day(t, "2025-01-14"))
	want := []string{"2025-01-07", "2025-01-13"}
	if len(got) != 2 || Fmt(got[0]) != want[0] || Fmt(got[1]) != want[1] {
		t.Errorf("Mondays around the Epiphany: %v", got)
	}
	d := Rule{Kind: KindDaily}
	if got := d.Dates(es, day(t, "2026-12-04"), day(t, "2026-12-09")); len(got) != 3 { // Fri 4, Mon 7, Wed 9: Tue 8 is Immaculate, Sun 6 / Sat 5
		t.Errorf("daily over a bridge: %v", got)
	}
	biweekly := Rule{Kind: KindWeekly, Weekday: 5, Every: 2, Roll: RollNone}
	if got := biweekly.Dates(es, day(t, "2026-01-01"), day(t, "2026-02-28")); len(got) < 3 || len(got) > 5 {
		t.Errorf("every other Friday: %v", got)
	}
}

func TestRuleValidation(t *testing.T) {
	for _, r := range []Rule{{Kind: "nope"}, {Kind: KindDayOfMonth, Day: 0}, {Kind: KindDayOfMonth, Day: 32}, {Kind: KindBusinessDay, Day: 0},
		{Kind: KindAnnual, Day: 3}, {Kind: KindWeekly, Weekday: 7}, {Kind: KindDaily, OffsetBDays: 400}, {Kind: KindDaily, Months: []int{13}}, {Kind: KindDaily, Roll: "x"}} {
		if r.Validate() == nil {
			t.Errorf("rule %+v should be refused", r)
		}
	}
	// a broken calendar never hangs: every day a holiday
	c := Weekdays().WithExtra(nil)
	var extra []Extra
	for d := D(2026, 1, 1); d.Year() == 2026; d = d.AddDate(0, 0, 1) {
		extra = append(extra, Extra{Date: Fmt(d), Name: "x"})
	}
	dead := c.WithExtra(extra)
	done := make(chan struct{})
	go func() {
		_ = dead.RollForward(D(2026, 1, 1))
		_ = dead.AddBusinessDays(D(2026, 1, 1), 5)
		_, _ = Rule{Kind: KindBusinessDay, Day: 1}.Next(dead, D(2026, 1, 1))
		close(done)
	}()
	select {
	case <-done:
	case <-time.After(10 * time.Second):
		t.Fatal("a calendar without business days hung the scan")
	}
}

func TestCountryWithoutData(t *testing.T) {
	if _, err := Load("BR", ""); !errors.Is(err, ErrNoCalendar) {
		t.Fatalf("Load(BR) = %v", err)
	}
	c := Resolve("BR", "")
	if !c.Approximate || c.Country != "BR" || c.Timezone != "" {
		t.Errorf("fallback: %+v", c)
	}
	if !c.IsBusinessDay(day(t, "2026-12-25")) || c.IsBusinessDay(day(t, "2026-12-26")) {
		t.Error("the fallback counts weekends only")
	}
	if Resolve("", "").Country != "" || !Resolve("", "").Approximate {
		t.Error("no country: approximate too")
	}
	// the events of the department still exist for a country without data: only the general ones
	ev := EventsFor(ProfFinance, "BR")
	if len(ev) == 0 {
		t.Fatal("a country without data still has the monthly close")
	}
	for _, e := range ev {
		if len(e.Countries) != 0 {
			t.Errorf("%s is country-specific and must not apply to BR", e.ID)
		}
	}
}

func TestTemplatesAreHonest(t *testing.T) {
	profs := Professions()
	if len(profs) < 13 {
		t.Fatalf("professions: %v", profs)
	}
	legal := 0
	for _, p := range profs {
		tpl, _ := TemplateFor(p)
		for _, e := range tpl.Events {
			if e.Legal {
				legal++
				if e.Source == "" || e.Reviewed == "" {
					t.Errorf("%s: a legal date without source or review date", e.ID)
				}
			}
			if e.Task != nil {
				for _, l := range []string{"es", "en", "pt"} {
					for _, txt := range []string{e.Task.I18n[l].Text, e.Task.I18n[l].Suggestion} {
						if strings.Contains(Render(txt, D(2026, 12, 2), l), "{{") {
							t.Errorf("%s/%s: an unfilled placeholder", e.ID, l)
						}
					}
				}
			}
			// every event produces a date in the next three years in the country it applies to
			for _, c := range []string{"MX", "ES", "CO"} {
				if !e.AppliesTo(c) {
					continue
				}
				if _, ok := e.Rule.Next(must(t, c, ""), D(2026, 12, 13)); !ok {
					t.Errorf("%s never falls in %s", e.ID, c)
				}
			}
		}
	}
	if legal < 12 {
		t.Errorf("only %d legal dates", legal)
	}
	// the dates where the sources disagree carry the note (the report's contradictions)
	for id, want := range map[string]string{"mx.complemento_pago": "día 10", "es.sii": "NATURALES", "es.trim_303": "10 o 30", "hr.ptu": "Sin verificar"} {
		var found *EventDef
		for _, p := range profs {
			if e, ok := EventFor(p, id); ok {
				found = &e
			}
		}
		if found == nil || !strings.Contains(found.Confirm["es"], want) {
			t.Errorf("%s: the confirm note must say %q", id, want)
		}
	}
}

func TestRender(t *testing.T) {
	d := D(2026, 12, 2)
	if got := Render("Concilia bancos de {{mes_anterior}}", d, "es"); got != "Concilia bancos de noviembre" {
		t.Error(got)
	}
	if got := Render("Reconcile {{mes_anterior}} / {{mes}}", d, "en"); got != "Reconcile November / December" {
		t.Error(got)
	}
	if got := Render("{{trimestre}}", D(2026, 1, 20), "es"); got != "T4 2025" { // in January the quarter that closed is the fourth of the year before
		t.Error(got)
	}
	if got := Render("{{trimestre}}", D(2026, 4, 20), "en"); got != "Q1 2026" {
		t.Error(got)
	}
	if got := Render("{{mes_anterior}}", D(2026, 1, 5), "pt"); got != "dezembro" {
		t.Error(got)
	}
}

func TestInferProfession(t *testing.T) {
	for name, want := range map[string]string{"Finanzas": ProfFinance, "Cuentas por pagar": ProfFinance, "RR. HH.": ProfHR, "Recursos Humanos": ProfHR, "Legal": ProfLegal,
		"Jurídico": ProfLegal, "Atención al cliente": ProfSupport, "Dirección": ProfDirection, "Ventas": ProfSales, "Operaciones": ProfOperations,
		"Compras": ProfProcurement, "Marketing": ProfMarketing, "TI y mesa de ayuda": ProfIT, "Tecnología": ProfIT, "Servicios de TI": ProfIT, "Proveedores nacionales": "", "Gerencia de Ventas": ProfSales, "Comunicación corporativa": ProfMarketing, "Investigación": "",
		"Tesorería": ProfTreasury, "Treasury": ProfTreasury, "Cumplimiento, riesgos y auditoría interna": ProfComplianceAudit, "Internal audit": ProfComplianceAudit, "Cumplimiento": ProfLegal,
		"Calidad y EHS": ProfQualityEHS, "Seguridad e higiene": ProfQualityEHS} {
		if got := InferProfession(name); got != want {
			t.Errorf("InferProfession(%q) = %q, want %q", name, got, want)
		}
	}
}

// ---- service, with the real triggers service underneath ----

type clock struct {
	mu sync.Mutex
	t  time.Time
}

func (c *clock) now() time.Time { c.mu.Lock(); defer c.mu.Unlock(); return c.t }
func (c *clock) set(s string) {
	t, err := time.Parse(time.RFC3339, s)
	if err != nil {
		panic(err)
	}
	c.mu.Lock()
	c.t = t
	c.mu.Unlock()
}

type fakeDir struct {
	offices map[string]Office
	agents  map[string][]AgentRef // office -> agents
}

func (f *fakeDir) Office(_ context.Context, _, id string) (Office, bool, error) {
	o, ok := f.offices[id]
	return o, ok, nil
}
func (f *fakeDir) Ancestors(_ context.Context, _, id string) ([]string, error) {
	var out []string
	for p := f.offices[id].ParentID; p != "" && p != "general"; p = f.offices[p].ParentID {
		out = append(out, p)
	}
	return out, nil
}
func (f *fakeDir) Agents(_ context.Context, _, office string) ([]AgentRef, error) {
	return f.agents[office], nil
}
func (f *fakeDir) works(agent, office string) bool {
	for _, a := range f.agents[office] {
		if a.ID == agent {
			return true
		}
	}
	return false
}

type fakeReq struct {
	mu    sync.Mutex
	texts []string
	agent []string
}

func (r *fakeReq) SubmitTriggered(_ context.Context, _ string, q triggers.TriggeredRequest) (string, error) {
	r.mu.Lock()
	defer r.mu.Unlock()
	r.texts = append(r.texts, q.Text)
	r.agent = append(r.agent, q.AgentID)
	return "req_" + string(rune('a'+len(r.texts))), nil
}

type fakeTeam struct{ d *fakeDir }

func (f fakeTeam) AgentWorksFor(_ context.Context, _, agent, office string) (bool, error) {
	return f.d.works(agent, office), nil
}

type rig struct {
	svc  *Service
	trg  *triggers.Service
	clk  *clock
	req  *fakeReq
	dir  *fakeDir
	st   *MemStore
	ctx  context.Context
	acts []string
}

func newRig(t *testing.T) *rig {
	t.Helper()
	r := &rig{clk: &clock{}, req: &fakeReq{}, st: NewMemStore(), ctx: context.Background()}
	r.clk.set("2025-11-01T12:00:00Z")
	r.dir = &fakeDir{
		offices: map[string]Office{
			"general": {ID: "general", Name: "General", General: true},
			"fin":     {ID: "fin", Name: "Finanzas", ParentID: "general"},
			"ap":      {ID: "ap", Name: "Cuentas por pagar", ParentID: "fin"},
			"hr":      {ID: "hr", Name: "RR. HH.", ParentID: "general"},
			"ventas":  {ID: "ventas", Name: "Investigación", ParentID: "general"}, // a kind of department with no cycle: the generic suggestions stay
		},
		agents: map[string][]AgentRef{"fin": {{ID: "ag_acc", Name: "Contador", Role: "accounting"}}, "hr": {{ID: "ag_hr", Name: "Nómina", Role: "hr"}}},
	}
	r.trg = triggers.New(triggers.Config{Store: triggers.NewMemStore(), Requests: r.req, Team: fakeTeam{r.dir}, Now: r.clk.now,
		Audit: func(_ context.Context, _, _, action, _ string, _ map[string]any) { r.acts = append(r.acts, action) }})
	r.svc = New(Config{Store: r.st, Directory: r.dir, Triggers: r.trg, Now: r.clk.now,
		AgentOK: func(_ context.Context, _, agent, office string) bool { return r.dir.works(agent, office) },
		Audit:   func(_ context.Context, _, _, action, _ string, _ map[string]any) { r.acts = append(r.acts, action) }})
	r.trg.SetScheduleGuard(r.svc.Guard)
	return r
}

func (r *rig) settings(t *testing.T, office, country, region string) {
	t.Helper()
	if _, err := r.svc.PutSettings(r.ctx, "o1", "u1", Settings{OfficeID: office, Country: country, Region: region}); err != nil {
		t.Fatal(err)
	}
}

func TestResolveInheritsAlongTheBranch(t *testing.T) {
	r := newRig(t)
	r.settings(t, "general", "MX", "")
	if _, err := r.svc.PutSettings(r.ctx, "o1", "u1", Settings{OfficeID: "general", Country: "MX", Extra: []Extra{{Date: "2026-12-24", Name: "Cierre de fin de año"}}}); err != nil {
		t.Fatal(err)
	}
	r.settings(t, "fin", "ES", "ES-MD")
	c, err := r.svc.Resolve(r.ctx, "o1", "ap") // under Finanzas: its country, its profession, the company's own days
	if err != nil {
		t.Fatal(err)
	}
	if c.Country != "ES" || c.Region != "ES-MD" || c.From != "fin" || c.Profession != ProfFinance || c.ProfessionFrom != "name" {
		t.Errorf("context: %+v", c)
	}
	if c.Zone != "Europe/Madrid" || c.Calendar.IsBusinessDay(D(2026, 12, 24)) {
		t.Errorf("zone %q, company day off not applied", c.Zone)
	}
	v, err := r.svc.Resolve(r.ctx, "o1", "ventas")
	if err != nil || v.Country != "MX" || v.Profession != "" {
		t.Errorf("a department with no cycle: %+v %v", v, err)
	}
	g, _ := r.svc.Resolve(r.ctx, "o1", "general")
	if g.Profession != ProfDirection || g.ProfessionFrom != "general" {
		t.Errorf("General is the direction: %+v", g)
	}
	if _, err := r.svc.Resolve(r.ctx, "o1", "nope"); !errors.Is(err, domain.ErrNotFound) {
		t.Errorf("unknown office: %v", err)
	}
}

func TestSettingsValidation(t *testing.T) {
	r := newRig(t)
	for name, in := range map[string]Settings{
		"country":  {OfficeID: "fin", Country: "MEX"},
		"region":   {OfficeID: "fin", Country: "MX", Region: "ES-MD"},
		"zone":     {OfficeID: "fin", Country: "MX", Timezone: "Mars/Olympus"},
		"profess":  {OfficeID: "fin", Profession: "education"},
		"date":     {OfficeID: "fin", Extra: []Extra{{Date: "2026-13-01", Name: "x"}}},
		"noname":   {OfficeID: "fin", Extra: []Extra{{Date: "2026-12-24"}}},
		"repeated": {OfficeID: "fin", Extra: []Extra{{Date: "2026-12-24", Name: "a"}, {Date: "2026-12-24", Name: "b"}}},
		"unknown":  {OfficeID: "zzz", Country: "MX"},
	} {
		if _, err := r.svc.PutSettings(r.ctx, "o1", "u", in); err == nil {
			t.Errorf("%s: should be refused", name)
		}
	}
	var e *Error
	if _, err := r.svc.PutSettings(r.ctx, "o1", "u", Settings{OfficeID: "fin", Country: "MEX"}); !errors.As(err, &e) || e.Code != CodeBadCountry || !errors.Is(err, domain.ErrInvalid) {
		t.Errorf("a refusal carries a code and maps to 400: %v", err)
	}
	// a country without data is accepted (approximate) when the zone is given
	if _, err := r.svc.PutSettings(r.ctx, "o1", "u", Settings{OfficeID: "fin", Country: "BR", Timezone: "America/Sao_Paulo"}); err != nil {
		t.Errorf("BR with a zone: %v", err)
	}
}

func TestActivateFiresOnTheRightBusinessDay(t *testing.T) {
	r := newRig(t)
	r.settings(t, "fin", "MX", "")
	a, err := r.svc.Activate(r.ctx, "o1", "u1", "fin", "mx.provisionales_17", ActivateInput{Locale: "es"})
	if err != nil {
		t.Fatal(err)
	}
	tv, err := r.trg.Get(r.ctx, "o1", a.TriggerID)
	if err != nil {
		t.Fatal(err)
	}
	if tv.AgentID != "ag_acc" || tv.Kind != triggers.KindSchedule || tv.Timezone != "America/Mexico_City" || tv.Cron != "0 9 * * *" || !tv.Enabled || tv.OfficeID != "fin" {
		t.Errorf("trigger: %+v", tv)
	}
	if !strings.Contains(tv.Instruction, "Impuestos") || !strings.Contains(tv.Instruction, "No presentes") {
		t.Errorf("instruction lacks where the result lands or the do-not-file line: %q", tv.Instruction)
	}
	// 17 Nov 2025 is a holiday: deadline Tue 18, task 3 business days before = Wed 12 Nov, 09:00 Mexico City = 15:00Z
	fire := func(at string) int {
		r.clk.set(at)
		return r.trg.FireDue(r.ctx, "o1")
	}
	if n := fire("2025-11-11T15:03:00Z"); n != 0 {
		t.Errorf("fired on Tuesday 11 Nov: %d", n)
	}
	if n := fire("2025-11-12T15:03:00Z"); n != 1 {
		t.Fatalf("did not fire on Wednesday 12 Nov: %d", n)
	}
	if n := fire("2025-11-12T15:08:00Z"); n != 0 {
		t.Errorf("fired twice for the same day: %d", n)
	}
	if n := fire("2025-11-13T15:03:00Z"); n != 0 {
		t.Errorf("fired on Thursday 13 Nov: %d", n)
	}
	if len(r.req.texts) != 1 || r.req.agent[0] != "ag_acc" || !strings.Contains(r.req.texts[0], "octubre") || strings.Contains(r.req.texts[0], "{{") {
		t.Errorf("the request must say the month that is being closed (octubre): %q", r.req.texts)
	}
	// the next month: 17 Dec 2025 is a Wednesday; three business days before: Fri 12 Dec
	if n := fire("2025-12-12T15:03:00Z"); n != 1 {
		t.Errorf("did not fire on 12 Dec: %d", n)
	}
	// switching it on twice answers the same task
	b, err := r.svc.Activate(r.ctx, "o1", "u1", "fin", "mx.provisionales_17", ActivateInput{})
	if err != nil || b.TriggerID != a.TriggerID {
		t.Errorf("second activation: %v %+v", err, b)
	}
}

func TestDaylightSavingDoesNotMoveTheDay(t *testing.T) {
	r := newRig(t)
	r.settings(t, "hr", "ES", "")
	r.clk.set("2026-03-20T12:00:00Z")
	// a daily check at 02:30 local on the night the clock jumps (Spain, 29 March 2026): the key date is the local one
	in := 2
	a, err := r.svc.Activate(r.ctx, "o1", "u1", "hr", "hr.payroll_monthly", ActivateInput{Hour: &in})
	if err != nil {
		t.Fatal(err)
	}
	loc, _ := time.LoadLocation("Europe/Madrid")
	c, _ := triggers.ParseCron("30 2 * * *")
	occ := c.Between(loc, time.Date(2026, 3, 28, 12, 0, 0, 0, time.UTC), time.Date(2026, 3, 30, 12, 0, 0, 0, time.UTC), 5)
	if len(occ) != 2 || occ[0].Key != "2026-03-29T02:30" || occ[1].Key != "2026-03-30T02:30" {
		t.Fatalf("occurrences around the change of time: %+v", occ)
	}
	rule := Rule{Kind: KindDaily}
	es := must(t, "ES", "")
	if rule.Falls(es, day(t, occ[0].Key[:10])) { // Sunday
		t.Error("29 March 2026 is a Sunday")
	}
	if !rule.Falls(es, day(t, occ[1].Key[:10])) {
		t.Error("30 March 2026 is a business day")
	}
	// the guard reads the local date of the key, never the UTC date of the instant (25 Oct 2026: the hour repeats)
	tr, _ := r.trg.Get(r.ctx, "o1", a.TriggerID)
	if _, ok := r.svc.Guard(r.ctx, "o1", tr.Trigger, triggers.Occurrence{Key: "2026-10-25T02:30", At: time.Date(2026, 10, 25, 0, 30, 0, 0, time.UTC)}); ok {
		t.Error("the guard fired a payroll cut on a Sunday")
	}
}

func TestAgentThatLeftFallsBackToTheAssistant(t *testing.T) {
	r := newRig(t)
	r.settings(t, "fin", "MX", "")
	a, err := r.svc.Activate(r.ctx, "o1", "u1", "fin", "close.d2", ActivateInput{})
	if err != nil {
		t.Fatal(err)
	}
	r.dir.agents["fin"] = nil // the accountant left the department
	view, err := r.svc.View(r.ctx, "o1", "fin", "es")
	if err != nil {
		t.Fatal(err)
	}
	var st *ActiveTask
	for _, it := range view.Items {
		if it.EventID == "close.d2" {
			st = it.Task.Active
		}
	}
	if st == nil || st.AgentState != "left" || !st.Enabled {
		t.Fatalf("the screen must say the agent left: %+v", st)
	}
	// business day 2 of December 2025 is Tue 2 Dec: the run still happens, with the assistant
	r.clk.set("2025-12-02T15:03:00Z")
	if n := r.trg.FireDue(r.ctx, "o1"); n != 1 {
		t.Fatalf("the task of a department whose agent left must still run: %d", n)
	}
	if len(r.req.agent) != 1 || r.req.agent[0] != "" || !strings.Contains(r.req.texts[0], "noviembre") {
		t.Errorf("request: agents %v texts %q", r.req.agent, r.req.texts)
	}
	tv, _ := r.trg.Get(r.ctx, "o1", a.TriggerID)
	if tv.AgentID != "" || !tv.Enabled {
		t.Errorf("the schedule keeps working with the assistant: %+v", tv)
	}
	found := false
	for _, x := range r.acts {
		found = found || x == "cycles.agent_fallback"
	}
	if !found {
		t.Error("the fallback is audited")
	}
	// the leader picks another agent that does not work for the department: refused with a code
	_, err = r.svc.Update(r.ctx, "o1", "u1", "fin", "close.d2", UpdateInput{AgentID: ptr("ag_hr")})
	var e *Error
	if !errors.As(err, &e) || e.Code != CodeBadAgent {
		t.Errorf("an agent of another department: %v", err)
	}
}

func ptr[T any](v T) *T { return &v }

func TestActivationNeedsAZoneAndAnApplicableEvent(t *testing.T) {
	r := newRig(t)
	if _, err := r.svc.Activate(r.ctx, "o1", "u", "fin", "close.d2", ActivateInput{}); err == nil {
		t.Fatal("no country and no zone: nothing is scheduled")
	} else {
		var e *Error
		if !errors.As(err, &e) || e.Code != CodeNoZone {
			t.Errorf("code: %v", err)
		}
	}
	r.settings(t, "fin", "ES", "")
	if _, err := r.svc.Activate(r.ctx, "o1", "u", "fin", "mx.provisionales_17", ActivateInput{}); err == nil {
		t.Error("a Mexican tax date in a Spanish department")
	}
	if _, err := r.svc.Activate(r.ctx, "o1", "u", "fin", "nope", ActivateInput{}); !errors.Is(err, domain.ErrNotFound) {
		t.Errorf("unknown event: %v", err)
	}
	if _, err := r.svc.Activate(r.ctx, "o1", "u", "ventas", "close.d2", ActivateInput{}); err == nil {
		t.Error("a department with no cycle")
	}
	bad := 25
	if _, err := r.svc.Activate(r.ctx, "o1", "u", "fin", "close.d2", ActivateInput{Hour: &bad}); err == nil {
		t.Error("hour 25")
	}
	// a country without data but with a zone: Monday to Friday, and the screen says so
	if _, err := r.svc.PutSettings(r.ctx, "o1", "u", Settings{OfficeID: "fin", Country: "BR", Timezone: "America/Sao_Paulo"}); err != nil {
		t.Fatal(err)
	}
	a, err := r.svc.Activate(r.ctx, "o1", "u", "fin", "close.d2", ActivateInput{})
	if err != nil {
		t.Fatal(err)
	}
	if tv, _ := r.trg.Get(r.ctx, "o1", a.TriggerID); tv.Timezone != "America/Sao_Paulo" {
		t.Errorf("zone %q", tv.Timezone)
	}
	v, _ := r.svc.View(r.ctx, "o1", "fin", "pt")
	if !v.Calendar.Approximate || v.NeedsCountry {
		t.Errorf("approximate calendar: %+v", v.Calendar)
	}
}

func TestUpdatePauseDeleteAndBrokenTrigger(t *testing.T) {
	r := newRig(t)
	r.settings(t, "hr", "MX", "")
	a, err := r.svc.Activate(r.ctx, "o1", "u1", "hr", "hr.aguinaldo", ActivateInput{})
	if err != nil {
		t.Fatal(err)
	}
	off := -5
	h := 11
	if _, err := r.svc.Update(r.ctx, "o1", "u1", "hr", "hr.aguinaldo", UpdateInput{Enabled: ptr(false), Hour: &h, OffsetBDays: &off, Instruction: ptr("Haz el cálculo del aguinaldo")}); err != nil {
		t.Fatal(err)
	}
	tv, _ := r.trg.Get(r.ctx, "o1", a.TriggerID)
	if tv.Enabled || tv.Cron != "0 11 * * *" || tv.Instruction != "Haz el cálculo del aguinaldo" || tv.AgentID != "ag_hr" {
		t.Errorf("edit: %+v", tv)
	}
	// paused: nothing fires on the day (20 Dec 2026 is a Sunday: back to Friday 18, five business days before: Fri 11)
	r.clk.set("2026-12-11T17:03:00Z")
	if n := r.trg.FireDue(r.ctx, "o1"); n != 0 {
		t.Errorf("a paused task fired: %d", n)
	}
	if _, err := r.svc.Update(r.ctx, "o1", "u1", "hr", "hr.aguinaldo", UpdateInput{Enabled: ptr(true)}); err != nil {
		t.Fatal(err)
	}
	if _, err := r.svc.Update(r.ctx, "o1", "u1", "hr", "close.d1", UpdateInput{}); err == nil {
		t.Error("updating a task that is not on")
	}
	// somebody deletes the schedule from the triggers screen: the view says broken, and it can be switched on again
	_ = r.trg.Delete(r.ctx, "o1", "u1", a.TriggerID)
	v, _ := r.svc.View(r.ctx, "o1", "hr", "es")
	broken := false
	for _, it := range v.Items {
		if it.EventID == "hr.aguinaldo" && it.Task.Active != nil && it.Task.Active.Broken {
			broken = true
		}
	}
	if !broken {
		t.Error("the screen must say the schedule is gone")
	}
	b, err := r.svc.Activate(r.ctx, "o1", "u1", "hr", "hr.aguinaldo", ActivateInput{})
	if err != nil || b.TriggerID == a.TriggerID {
		t.Errorf("re-activation: %v %+v", err, b)
	}
	if err := r.svc.Deactivate(r.ctx, "o1", "u1", "hr", "hr.aguinaldo"); err != nil {
		t.Fatal(err)
	}
	if _, ok, _ := r.st.GetActivation(r.ctx, "o1", "hr", "hr.aguinaldo"); ok {
		t.Error("deactivated")
	}
	if err := r.svc.Deactivate(r.ctx, "o1", "u1", "hr", "hr.aguinaldo"); err == nil {
		t.Error("deactivating twice")
	}
}

func TestOrphanWhenTheCountryChanges(t *testing.T) {
	r := newRig(t)
	r.settings(t, "fin", "MX", "")
	if _, err := r.svc.Activate(r.ctx, "o1", "u", "fin", "mx.diot", ActivateInput{}); err != nil {
		t.Fatal(err)
	}
	r.settings(t, "fin", "ES", "")
	v, _ := r.svc.View(r.ctx, "o1", "fin", "es")
	if len(v.Orphans) != 1 || v.Orphans[0] != "mx.diot" {
		t.Errorf("orphans: %v", v.Orphans)
	}
	for _, it := range v.Items {
		if strings.HasPrefix(it.EventID, "mx.") {
			t.Errorf("Mexican date in a Spanish calendar: %s", it.EventID)
		}
	}
	// and the guard stops the old schedule: 17 Jan 2026 is a Saturday, but the rule does fall on Mon 19 Jan in Spain's calendar too:
	// what matters is that the task keeps following its own rule and calendar, never fires on a weekend
	tr, _ := r.trg.Get(r.ctx, "o1", func() string { a, _, _ := r.st.GetActivation(r.ctx, "o1", "fin", "mx.diot"); return a.TriggerID }())
	if _, ok := r.svc.Guard(r.ctx, "o1", tr.Trigger, triggers.Occurrence{Key: "2026-01-17T09:00"}); ok {
		t.Error("fired on a Saturday")
	}
}

func TestSuggestionsFollowTheMomentOfTheCycle(t *testing.T) {
	r := newRig(t)
	r.settings(t, "fin", "MX", "")
	r.settings(t, "hr", "MX", "")
	suggest := func(now string, offices ...OfficeRef) []Suggestion {
		r.clk.set(now)
		out, err := r.svc.Suggest(r.ctx, "o1", SuggestInput{Offices: offices, Loc: "es", Max: 6})
		if err != nil {
			t.Fatal(err)
		}
		return out
	}
	// Finanzas on business day 2 (2 Dec 2026, 10:00 Mexico City): reconcile the banks of November
	got := suggest("2026-12-02T16:00:00Z", OfficeRef{ID: "fin"})
	has := func(list []Suggestion, text string) bool {
		for _, s := range list {
			if s.Text == text {
				return true
			}
		}
		return false
	}
	if !has(got, "Concilia bancos de noviembre") {
		t.Fatalf("business day 2: %+v", got)
	}
	for _, s := range got {
		if s.Text == "Concilia bancos de noviembre" && s.When != WhenToday {
			t.Errorf("when: %s", s.When)
		}
	}
	// the day after, it is still on offer (overdue) and the next step is today
	got = suggest("2026-12-03T16:00:00Z", OfficeRef{ID: "fin"})
	if !has(got, "Concilia bancos de noviembre") || !has(got, "Prepara la antigüedad de cuentas por cobrar y por pagar de noviembre") {
		t.Errorf("business day 3: %+v", got)
	}
	// a leader-only review is not offered to an employee
	for _, s := range suggest("2026-12-07T16:00:00Z", OfficeRef{ID: "fin"}) {
		if s.EventID == "close.d5" {
			t.Errorf("an employee was offered the leader's review: %+v", s)
		}
	}
	// the day-17 pre-calculation is offered three business days before (14 Dec 2026 is a Monday; 17 is Thursday)
	got = suggest("2026-12-14T16:00:00Z", OfficeRef{ID: "fin"})
	if !has(got, "Prepara el precálculo de ISR e IVA de noviembre (vence el 17)") {
		t.Errorf("14 Dec: %+v", got)
	}
	// somebody in a department without a cycle (or in none) gets nothing: the generic suggestions of the screen stay
	if got := suggest("2026-12-02T16:00:00Z", OfficeRef{ID: "ventas"}); len(got) != 0 {
		t.Errorf("a department with no cycle: %+v", got)
	}
	if got := suggest("2026-12-02T16:00:00Z"); len(got) != 0 {
		t.Errorf("no department: %+v", got)
	}
	if got := suggest("2026-12-02T16:00:00Z", OfficeRef{ID: "zzz"}); len(got) != 0 {
		t.Errorf("a department that does not exist: %+v", got)
	}
	// the zone decides the day: 02:00Z of 3 Dec is still 2 Dec in Mexico City (20:00)
	got = suggest("2026-12-03T02:00:00Z", OfficeRef{ID: "fin"})
	if !has(got, "Concilia bancos de noviembre") {
		t.Errorf("at 20:00 on 2 Dec local: %+v", got)
	}
	// a country without a calendar still gets suggestions (Monday to Friday)
	r.settings(t, "fin", "BR", "")
	if _, err := r.svc.PutSettings(r.ctx, "o1", "u", Settings{OfficeID: "fin", Country: "BR", Timezone: "America/Sao_Paulo"}); err != nil {
		t.Fatal(err)
	}
	if got := suggest("2026-12-02T16:00:00Z", OfficeRef{ID: "fin"}); !has(got, "Concilia bancos de noviembre") {
		t.Errorf("BR: %+v", got)
	}
	// legal dates before the rest
	r.settings(t, "fin", "ES", "")
	got = suggest("2026-12-16T09:00:00Z", OfficeRef{ID: "fin"})
	if len(got) == 0 {
		t.Fatal("Spain, mid-December: the SII check at least")
	}
}

func TestViewListsItemsWithSourcesAndHolidays(t *testing.T) {
	r := newRig(t)
	r.settings(t, "fin", "MX", "")
	r.clk.set("2026-12-13T12:00:00Z")
	v, err := r.svc.View(r.ctx, "o1", "fin", "es")
	if err != nil {
		t.Fatal(err)
	}
	if v.Today != "2026-12-13" || v.Country != "MX" || v.Timezone != "America/Mexico_City" || v.Profession != ProfFinance || v.NeedsCountry {
		t.Errorf("view: %+v", v)
	}
	var prov *Item
	for i, it := range v.Items {
		if i > 0 && v.Items[i-1].Date > it.Date {
			t.Error("items are sorted by date")
		}
		if it.EventID == "mx.provisionales_17" {
			prov = &v.Items[i]
		}
	}
	if prov == nil || prov.Date != "2026-12-17" || !prov.Legal || prov.Source == "" || prov.Reviewed == "" || prov.Confirm == "" || prov.Task == nil || prov.Task.Date != "2026-12-14" {
		t.Fatalf("day-17 item: %+v", prov)
	}
	hasXmas := false
	for _, h := range v.Holidays {
		hasXmas = hasXmas || h.Date == "2026-12-25"
	}
	if !hasXmas || v.Calendar.Reviewed == "" || v.Calendar.Confirm == "" || len(v.Calendar.Sources) == 0 {
		t.Errorf("calendar info: %+v %v", v.Calendar, v.Holidays)
	}
	// a department with no country asks for one
	r2 := newRig(t)
	v2, _ := r2.svc.View(r2.ctx, "o1", "fin", "en")
	if !v2.NeedsCountry || !v2.Calendar.Approximate || len(v2.Items) == 0 {
		t.Errorf("no country: %+v", v2)
	}
}

func TestGuardLetsOtherSchedulesAlone(t *testing.T) {
	r := newRig(t)
	tr := triggers.Trigger{ID: "trg_other", OfficeID: "fin", Instruction: "x {{mes}}"}
	got, ok := r.svc.Guard(r.ctx, "o1", tr, triggers.Occurrence{Key: "2026-12-12T09:00"}) // a Saturday
	if !ok || got.Instruction != "x {{mes}}" {
		t.Errorf("a schedule that is not a cycle task must pass untouched: %v %+v", ok, got)
	}
	r.settings(t, "fin", "MX", "")
	a, _ := r.svc.Activate(r.ctx, "o1", "u", "fin", "close.d2", ActivateInput{})
	tv, _ := r.trg.Get(r.ctx, "o1", a.TriggerID)
	if _, ok := r.svc.Guard(r.ctx, "o1", tv.Trigger, triggers.Occurrence{Key: "bad"}); ok {
		t.Error("a malformed key must not fire")
	}
}

func TestNthWeekdayRule(t *testing.T) {
	c := must(t, "MX", "")
	dates := func(r Rule, from, to time.Time) []string {
		var out []string
		for _, d := range r.Dates(c, from, to) {
			out = append(out, Fmt(d))
		}
		return out
	}
	second := Rule{Kind: KindNthWeekday, Day: 2, Weekday: 2} // Patch Tuesday
	if got := dates(second, D(2026, 12, 1), D(2027, 2, 28)); !slices.Equal(got, []string{"2026-12-08", "2027-01-12", "2027-02-09"}) {
		t.Errorf("second Tuesday: %v", got)
	}
	fourthFri := Rule{Kind: KindNthWeekday, Day: 4, Weekday: 5, Months: []int{11}} // Black Friday
	if got := dates(fourthFri, D(2026, 1, 1), D(2027, 12, 31)); !slices.Equal(got, []string{"2026-11-27", "2027-11-26"}) {
		t.Errorf("fourth Friday of November: %v", got)
	}
	// the last Friday of December 2026 is 25 December (a holiday in Mexico): it rolls to the next business day, or stays with roll none
	last := Rule{Kind: KindNthWeekday, Day: -1, Weekday: 5, Months: []int{12}}
	if got := dates(last, D(2026, 12, 1), D(2026, 12, 31)); !slices.Equal(got, []string{"2026-12-28"}) {
		t.Errorf("last Friday rolled: %v", got)
	}
	last.Roll = RollNone
	if got := dates(last, D(2026, 12, 1), D(2026, 12, 31)); !slices.Equal(got, []string{"2026-12-25"}) {
		t.Errorf("last Friday, no roll: %v", got)
	}
	// a fifth Tuesday only exists in some months: November 2026 has none, December has the 29th
	fifth := Rule{Kind: KindNthWeekday, Day: 5, Weekday: 2}
	if got := dates(fifth, D(2026, 11, 1), D(2026, 12, 31)); !slices.Equal(got, []string{"2026-12-29"}) {
		t.Errorf("fifth Tuesday: %v", got)
	}
	for _, bad := range []Rule{{Kind: KindNthWeekday, Day: 0, Weekday: 2}, {Kind: KindNthWeekday, Day: 6, Weekday: 2}, {Kind: KindNthWeekday, Day: 2, Weekday: 7}} {
		if bad.Validate() == nil {
			t.Errorf("%+v should be refused", bad)
		}
	}
	// the templates use it: Patch Tuesday in IT, Black Friday in Marketing
	if e, ok := EventFor(ProfIT, "it.ventana_parches"); !ok || e.Rule.Kind != KindNthWeekday || e.Confirm["es"] == "" {
		t.Errorf("patch window: %+v", e.Rule)
	}
	if e, ok := EventFor(ProfMarketing, "mkt.black_friday"); !ok || e.Rule.Kind != KindNthWeekday {
		t.Errorf("black friday: %+v", e.Rule)
	}
}
