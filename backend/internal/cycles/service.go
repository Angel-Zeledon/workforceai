package cycles

import (
	"context"
	"errors"
	"fmt"
	"slices"
	"sort"
	"strings"
	"time"
	"unicode"

	"golang.org/x/text/unicode/norm"

	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/triggers"
)

// Error codes the screen turns into a sentence (never shown as is).
const (
	CodeBadCountry   = "cycles_bad_country"
	CodeBadRegion    = "cycles_bad_region"
	CodeBadZone      = "cycles_bad_zone"
	CodeBadExtra     = "cycles_bad_extra"
	CodeBadProfessn  = "cycles_bad_profession"
	CodeNoEvent      = "cycles_no_event"
	CodeNoTask       = "cycles_no_task"
	CodeNoZone       = "cycles_no_zone"
	CodeBadAgent     = "cycles_bad_agent"
	CodeBadHour      = "cycles_bad_hour"
	CodeNotActive    = "cycles_not_active"
	CodeTooMany      = "cycles_too_many"
	CodeBadOffset    = "cycles_bad_offset"
	CodeBadInstruct  = "cycles_bad_instruction"
	maxExtra         = 60
	maxActivationsPD = 15
)

// Error is a refusal with a stable code; it wraps the domain error that decides the HTTP status.
type Error struct {
	Code string
	Msg  string
	Base error
}

func (e *Error) Error() string { return e.Msg }
func (e *Error) Unwrap() error { return e.Base }

func refuse(code, format string, a ...any) error {
	return &Error{Code: code, Msg: fmt.Sprintf(format, a...), Base: domain.ErrInvalid}
}

// Office is what the cycles need to know of a department.
type Office struct {
	ID       string
	Name     string
	General  bool
	ParentID string
}

// AgentRef is an agent that works for a department.
type AgentRef struct {
	ID   string
	Name string
	Role string
}

// Directory knows the tree of departments and their agents.
type Directory interface {
	Office(ctx context.Context, org, id string) (Office, bool, error)
	// Ancestors lists the offices above, nearest first (General is not one of them: it is the root of everything).
	Ancestors(ctx context.Context, org, id string) ([]string, error)
	// Agents lists the agents that work for the office.
	Agents(ctx context.Context, org, office string) ([]AgentRef, error)
}

// Triggers is the part of internal/triggers the cycles use: a task is a schedule of the department.
type Triggers interface {
	Create(ctx context.Context, org, actor, office string, in triggers.Input) (triggers.Created, error)
	Update(ctx context.Context, org, actor, id string, in triggers.Input) (triggers.View, error)
	Get(ctx context.Context, org, id string) (triggers.View, error)
	Delete(ctx context.Context, org, actor, id string) error
}

// Config wires the service.
type Config struct {
	Store     Store
	Directory Directory
	Triggers  Triggers
	// AgentOK says whether the agent still works for the department (nil = yes).
	AgentOK func(ctx context.Context, org, agentID, office string) bool
	Audit   func(ctx context.Context, org, actor, action, id string, details map[string]any)
	Now     func() time.Time
}

// Service is the cycle calendars.
type Service struct{ cfg Config }

// New builds the service.
func New(cfg Config) *Service {
	if cfg.Now == nil {
		cfg.Now = time.Now
	}
	return &Service{cfg: cfg}
}

func (s *Service) audit(ctx context.Context, org, actor, action, id string, d map[string]any) {
	if s.cfg.Audit != nil {
		s.cfg.Audit(ctx, org, actor, action, id, d)
	}
}

// ---- who is the department ----

// Context is how a department reads its calendar once the branch has been walked.
type Context struct {
	OfficeID string
	Country  string
	Region   string
	// From: the department the country comes from ("" = nobody chose one).
	From       string
	Zone       string // "" = unknown (no country and no zone chosen)
	Profession string
	// ProfessionFrom: setting (somebody chose it) | name (guessed from the name of the department) | parent | general | "".
	ProfessionFrom string
	Calendar       *Calendar
	Extra          []Extra
}

func fold(s string) string {
	var b strings.Builder
	for _, r := range norm.NFD.String(strings.ToLower(s)) {
		if !unicode.Is(unicode.Mn, r) {
			b.WriteRune(r)
		}
	}
	return b.String()
}

// professionWords are the words of a department's name that tell its kind. A word that starts with «=» must be a whole
// word of the name («ti», «it»), so «Distribución» is not read as IT. The order matters: the first kind with a match
// wins, so the specific ones (IT before support, procurement before finance) go first.
var professionWords = []struct {
	prof  string
	words []string
}{
	// the specific departments first: «Tesorería» is not just Finanzas, and «auditoría interna» is not just Legal
	{ProfTreasury, []string{"tesorer", "treasury", "tesouraria"}},
	{ProfComplianceAudit, []string{"auditoria interna", "internal audit", "auditoria", "riesgos", "risk", "riscos", "control interno", "controles internos"}},
	{ProfQualityEHS, []string{"calidad", "quality", "ehs", "seguridad e higiene", "seguridad y salud", "safety", "qualidade", "seguranca"}},
	{ProfHR, []string{"recursos humanos", "rr. hh", "rr hh", "rrhh", "people", "talento", "nomina", "human resources", "gente y cultura", "pessoas", "gestao de pessoas"}},
	{ProfLegal, []string{"legal", "juridic", "cumplimiento", "compliance", "contratos", "conformidade"}},
	{ProfIT, []string{"=ti", "=it", "tecnolog", "informatica", "sistemas", "service desk", "help desk", "mesa de ayuda", "soporte tecnico", "ciberseguridad", "seguridad de la informacion"}},
	{ProfSupport, []string{"atencion", "servicio al cliente", "soporte", "support", "customer", "atendimento", "reclamaciones", "quejas", "postventa"}},
	{ProfProcurement, []string{"compras", "abastecimiento", "adquisiciones", "aprovisionamiento", "procurement", "purchasing", "suprimentos"}},
	{ProfFinance, []string{"finanz", "contab", "tesorer", "financ", "accounting", "fiscal", "impuesto", "cuentas por", "facturacion", "cobranza"}},
	{ProfSales, []string{"ventas", "comercial", "sales", "vendas", "desarrollo de negocio", "business development"}},
	{ProfMarketing, []string{"marketing", "mercadotecnia", "comunicacion", "publicidad", "branding", "growth", "comunicacao"}},
	{ProfOperations, []string{"operaciones", "operations", "operacoes", "logistica", "cadena de suministro", "supply chain", "almacen", "manufactura", "produccion", "planta"}},
	{ProfDirection, []string{"direccion", "management", "gerencia", "direcao", "ejecutiv", "presidencia", "consejo"}},
}

func nameHas(name string, tokens []string, w string) bool {
	if strings.HasPrefix(w, "=") {
		return slices.Contains(tokens, w[1:])
	}
	return strings.Contains(name, w)
}

// InferProfession guesses the kind of department from its name ("" = no cycle: it only gets the generic suggestions).
func InferProfession(name string) string {
	n := fold(name)
	tokens := strings.FieldsFunc(n, func(r rune) bool { return !unicode.IsLetter(r) && !unicode.IsDigit(r) })
	for _, p := range professionWords {
		for _, w := range p.words {
			if nameHas(n, tokens, w) {
				return p.prof
			}
		}
	}
	return ""
}

// Resolve walks the branch (the department, then the ones above) and builds the context of its calendar.
func (s *Service) Resolve(ctx context.Context, org, office string) (Context, error) {
	o, ok, err := s.cfg.Directory.Office(ctx, org, office)
	if err != nil {
		return Context{}, err
	}
	if !ok {
		return Context{}, fmt.Errorf("%w: office", domain.ErrNotFound)
	}
	anc, err := s.cfg.Directory.Ancestors(ctx, org, office)
	if err != nil {
		return Context{}, err
	}
	chain := append([]string{office}, anc...)
	if office != generalID {
		chain = append(chain, generalID) // the company's own settings sit at General
	}
	c := Context{OfficeID: office}
	var extra []Extra
	sets := make([]Settings, 0, len(chain))
	for _, id := range chain {
		st, ok, err := s.cfg.Store.GetSettings(ctx, org, id)
		if err != nil {
			return Context{}, err
		}
		if !ok {
			st = Settings{OfficeID: id}
		}
		sets = append(sets, st)
	}
	for _, st := range sets { // nearest first: the first value wins
		if c.Country == "" && st.Country != "" {
			c.Country, c.Region, c.From = st.Country, st.Region, st.OfficeID
		}
		if c.Zone == "" && st.Timezone != "" {
			c.Zone = st.Timezone
		}
		if c.Profession == "" && st.Profession != "" {
			c.Profession, c.ProfessionFrom = st.Profession, "setting"
		}
	}
	for i := len(sets) - 1; i >= 0; i-- { // the company's days first, the department's last
		extra = append(extra, sets[i].Extra...)
	}
	if c.Profession == "" {
		switch {
		case o.General:
			c.Profession, c.ProfessionFrom = ProfDirection, "general"
		case InferProfession(o.Name) != "":
			c.Profession, c.ProfessionFrom = InferProfession(o.Name), "name"
		default:
			for _, id := range anc {
				if po, ok, _ := s.cfg.Directory.Office(ctx, org, id); ok && InferProfession(po.Name) != "" {
					c.Profession, c.ProfessionFrom = InferProfession(po.Name), "parent"
					break
				}
			}
		}
	}
	cal := Resolve(c.Country, c.Region)
	if len(extra) > 0 {
		cal = cal.WithExtra(extra)
	}
	c.Calendar, c.Extra = cal, extra
	if c.Zone == "" {
		c.Zone = cal.Timezone
	}
	return c, nil
}

const generalID = "general"

// ---- settings ----

// PutSettings saves the country, region, zone, kind and own days of a department.
func (s *Service) PutSettings(ctx context.Context, org, actor string, in Settings) (Settings, error) {
	in.Country = strings.ToUpper(strings.TrimSpace(in.Country))
	in.Region = strings.ToUpper(strings.TrimSpace(in.Region))
	in.Timezone = strings.TrimSpace(in.Timezone)
	in.Profession = strings.TrimSpace(in.Profession)
	if _, ok, err := s.cfg.Directory.Office(ctx, org, in.OfficeID); err != nil {
		return Settings{}, err
	} else if !ok {
		return Settings{}, fmt.Errorf("%w: office", domain.ErrNotFound)
	}
	if in.Country != "" && (len(in.Country) != 2 || in.Country[0] < 'A' || in.Country[0] > 'Z' || in.Country[1] < 'A' || in.Country[1] > 'Z') {
		return Settings{}, refuse(CodeBadCountry, "country must be a two-letter code")
	}
	if in.Region != "" {
		if _, ok := Regions(in.Country)[in.Region]; !ok {
			return Settings{}, refuse(CodeBadRegion, "that region is not in the calendar of the country")
		}
	}
	if in.Timezone != "" {
		if _, err := triggers.LoadZone(in.Timezone); err != nil {
			return Settings{}, refuse(CodeBadZone, "unknown time zone")
		}
	}
	if in.Profession != "" {
		found := false
		for _, p := range Professions() {
			found = found || p == in.Profession
		}
		if !found {
			return Settings{}, refuse(CodeBadProfessn, "no cycle for that kind of department")
		}
	}
	if len(in.Extra) > maxExtra {
		return Settings{}, refuse(CodeBadExtra, "at most %d own days", maxExtra)
	}
	seen := map[string]bool{}
	clean := make([]Extra, 0, len(in.Extra))
	for _, e := range in.Extra {
		d, err := ParseDay(e.Date)
		if err != nil || d.Year() < 2000 || d.Year() > 2100 {
			return Settings{}, refuse(CodeBadExtra, "an own day has a wrong date")
		}
		e.Name = strings.TrimSpace(e.Name)
		if (!e.Remove && e.Name == "") || len([]rune(e.Name)) > 80 || seen[Fmt(d)] {
			return Settings{}, refuse(CodeBadExtra, "an own day needs a name and a date that is not repeated")
		}
		seen[Fmt(d)] = true
		e.Date = Fmt(d)
		clean = append(clean, e)
	}
	sort.Slice(clean, func(i, j int) bool { return clean[i].Date < clean[j].Date })
	in.Extra, in.UpdatedBy, in.UpdatedAt = clean, actor, s.cfg.Now().UTC()
	if err := s.cfg.Store.PutSettings(ctx, org, in); err != nil {
		return Settings{}, err
	}
	s.audit(ctx, org, actor, "cycles.settings_updated", in.OfficeID, map[string]any{"country": in.Country, "region": in.Region, "timezone": in.Timezone, "profession": in.Profession, "extra": len(clean)})
	return in, nil
}

// Settings reads the settings saved for the department itself (not inherited).
func (s *Service) Settings(ctx context.Context, org, office string) (Settings, error) {
	st, ok, err := s.cfg.Store.GetSettings(ctx, org, office)
	if err != nil {
		return Settings{}, err
	}
	if !ok {
		st = Settings{OfficeID: office}
	}
	return st, nil
}

// ---- the calendar of a department ----

// CalendarInfo says where the days come from.
type CalendarInfo struct {
	Country     string   `json:"country"`
	Region      string   `json:"region,omitempty"`
	Name        string   `json:"name"`
	Version     string   `json:"version,omitempty"`
	Reviewed    string   `json:"reviewed,omitempty"`
	Status      string   `json:"status,omitempty"` // baseline | preliminary
	Approximate bool     `json:"approximate"`      // no data for the country: only weekends count
	Confirm     string   `json:"confirm,omitempty"`
	Sources     []Source `json:"sources,omitempty"`
}

// HolidayItem is a holiday coming up.
type HolidayItem struct {
	Date   string `json:"date"`
	Name   string `json:"name"`
	Origin string `json:"origin"`
}

// ActiveTask is the state of a task a leader switched on.
type ActiveTask struct {
	TriggerID    string `json:"trigger_id"`
	Enabled      bool   `json:"enabled"`
	PausedReason string `json:"paused_reason,omitempty"`
	AgentID      string `json:"agent_id"`
	// AgentState: ok | assistant (the department's assistant plans it) | left (the agent no longer works for the
	// department: the next run uses the assistant and the leader should choose another one).
	AgentState  string     `json:"agent_state"`
	Hour        int        `json:"hour"`
	OffsetBDays int        `json:"offset_bdays"`
	Instruction string     `json:"instruction"`
	NextDate    string     `json:"next_date,omitempty"`
	LastFiredAt *time.Time `json:"last_fired_at,omitempty"`
	// Broken: the schedule behind it no longer exists (somebody deleted it from the triggers screen).
	Broken bool `json:"broken,omitempty"`
}

// TaskItem is the suggested work of an event.
type TaskItem struct {
	Text      string      `json:"text"`
	AgentRole string      `json:"agent_role"`
	Audience  string      `json:"audience"`
	Folder    string      `json:"folder,omitempty"`
	Hour      int         `json:"hour"`
	Offset    int         `json:"offset_bdays"`
	Date      string      `json:"date"` // the day it would run for this occurrence
	Active    *ActiveTask `json:"active,omitempty"`
}

// Item is one event of the cycle, in its next occurrence.
type Item struct {
	EventID    string    `json:"event_id"`
	Title      string    `json:"title"`
	Note       string    `json:"note,omitempty"`
	Date       string    `json:"date"`
	Weekday    int       `json:"weekday"`
	DaysUntil  int       `json:"days_until"`
	Cadence    string    `json:"cadence"`
	Legal      bool      `json:"legal"`
	Source     string    `json:"source,omitempty"`
	Reviewed   string    `json:"reviewed,omitempty"`
	Confirm    string    `json:"confirm,omitempty"`
	Adjustable bool      `json:"adjustable,omitempty"`
	Task       *TaskItem `json:"task,omitempty"`
}

// View is the «Calendario» of a department.
type View struct {
	OfficeID       string        `json:"office_id"`
	Today          string        `json:"today"`
	Country        string        `json:"country"`
	Region         string        `json:"region,omitempty"`
	CountryFrom    string        `json:"country_from,omitempty"` // the department the country is inherited from ("" = its own or none)
	Timezone       string        `json:"timezone"`
	Profession     string        `json:"profession"`
	ProfessionFrom string        `json:"profession_from,omitempty"`
	Settings       Settings      `json:"settings"`
	Calendar       CalendarInfo  `json:"calendar"`
	Items          []Item        `json:"items"`
	Holidays       []HolidayItem `json:"holidays"`
	// Orphans: tasks activated for an event that no longer applies (the country or the kind of department changed).
	Orphans []string `json:"orphans"`
	// NeedsCountry: nobody has chosen a country for this branch (the days are Monday to Friday and nothing is scheduled until they do).
	NeedsCountry bool `json:"needs_country"`
}

func (c Context) info(loc string) CalendarInfo {
	cal := c.Calendar
	ci := CalendarInfo{Country: cal.Country, Region: cal.Region, Name: cal.Name.For(loc), Version: cal.Version, Reviewed: cal.Reviewed, Status: cal.Status,
		Approximate: cal.Approximate, Sources: cal.Sources}
	if cal.Confirm != nil {
		ci.Confirm = cal.Confirm.For(loc)
	}
	return ci
}

func (s *Service) zone(c Context) *time.Location {
	if c.Zone != "" {
		if l, err := triggers.LoadZone(c.Zone); err == nil {
			return l
		}
	}
	return time.UTC
}

// Today is the civil date now in the zone of the department.
func (s *Service) Today(c Context) time.Time { return Day(s.cfg.Now().In(s.zone(c))) }

// View builds the calendar of a department for a language.
func (s *Service) View(ctx context.Context, org, office, lang string) (View, error) {
	loc := Loc(lang)
	c, err := s.Resolve(ctx, org, office)
	if err != nil {
		return View{}, err
	}
	own, err := s.Settings(ctx, org, office)
	if err != nil {
		return View{}, err
	}
	today := s.Today(c)
	v := View{OfficeID: office, Today: Fmt(today), Country: c.Country, Region: c.Region, Timezone: c.Zone, Profession: c.Profession,
		ProfessionFrom: c.ProfessionFrom, Settings: own, Calendar: c.info(loc), Items: []Item{}, Holidays: []HolidayItem{}, Orphans: []string{},
		NeedsCountry: c.Country == ""}
	if c.From != office {
		v.CountryFrom = c.From
	}
	acts, err := s.cfg.Store.ListActivations(ctx, org, office)
	if err != nil {
		return View{}, err
	}
	byEvent := map[string]Activation{}
	for _, a := range acts {
		byEvent[a.EventID] = a
	}
	applies := map[string]bool{}
	for _, e := range EventsFor(c.Profession, c.Country) {
		applies[e.ID] = true
		E, ok := e.Rule.Next(c.Calendar, today)
		if !ok {
			continue
		}
		it := Item{EventID: e.ID, Title: e.I18n[loc].Title, Note: e.I18n[loc].Note, Date: Fmt(E), Weekday: int(E.Weekday()),
			DaysUntil: int(E.Sub(today).Hours() / 24), Cadence: e.Cadence, Legal: e.Legal, Source: e.Source, Reviewed: e.Reviewed, Adjustable: e.Adjustable}
		if e.Confirm != nil {
			it.Confirm = e.Confirm.For(loc)
		}
		if e.Task != nil {
			T := nextTaskDate(c.Calendar, e, E, today)
			t := &TaskItem{Text: Render(e.Task.I18n[loc].Text, T, loc), AgentRole: e.Task.AgentRole, Audience: e.Task.Audience, Folder: FolderName(e.Task.Folder, loc),
				Hour: e.Task.Hour, Offset: e.Task.OffsetBDays, Date: Fmt(T)}
			if a, ok := byEvent[e.ID]; ok {
				t.Active = s.activeState(ctx, org, office, a, c, today)
			}
			it.Task = t
		}
		v.Items = append(v.Items, it)
	}
	for id := range byEvent {
		if !applies[id] {
			v.Orphans = append(v.Orphans, id)
		}
	}
	sort.Strings(v.Orphans)
	sort.SliceStable(v.Items, func(i, j int) bool {
		if v.Items[i].Date != v.Items[j].Date {
			return v.Items[i].Date < v.Items[j].Date
		}
		return v.Items[i].EventID < v.Items[j].EventID
	})
	for _, h := range c.Calendar.Holidays(today.Year()) {
		if !h.Date.Before(today) && h.Date.Before(today.AddDate(0, 0, 75)) {
			v.Holidays = append(v.Holidays, HolidayItem{Date: Fmt(h.Date), Name: h.Name.For(loc), Origin: h.Origin})
		}
	}
	for _, h := range c.Calendar.Holidays(today.Year() + 1) {
		if h.Date.Before(today.AddDate(0, 0, 75)) {
			v.Holidays = append(v.Holidays, HolidayItem{Date: Fmt(h.Date), Name: h.Name.For(loc), Origin: h.Origin})
		}
	}
	return v, nil
}

// nextTaskDate is the day the task of an event next runs: the task falls some business days before or after the event,
// so for the coming event that day can already be past (a Monday committee whose task runs the Friday before, seen on
// the Monday itself); then the next run is the one the schedule will really fire, the first on or after today.
func nextTaskDate(cal *Calendar, e EventDef, event, today time.Time) time.Time {
	T := cal.AddBusinessDays(event, e.Task.OffsetBDays)
	if !T.Before(today) {
		return T
	}
	if d, ok := e.TaskRule().Next(cal, today); ok {
		return d
	}
	return T
}

func (s *Service) agentState(ctx context.Context, org, office, agentID string) string {
	switch {
	case agentID == "":
		return "assistant"
	case s.cfg.AgentOK != nil && !s.cfg.AgentOK(ctx, org, agentID, office):
		return "left"
	}
	return "ok"
}

func (s *Service) activeState(ctx context.Context, org, office string, a Activation, c Context, today time.Time) *ActiveTask {
	at := &ActiveTask{TriggerID: a.TriggerID, OffsetBDays: a.Rule.OffsetBDays, Hour: 9}
	if e, ok := EventFor(a.Profession, a.EventID); ok {
		at.OffsetBDays = a.Rule.OffsetBDays - e.Rule.OffsetBDays // the task's own offset from its date, as the editor shows it
	}
	tv, err := s.cfg.Triggers.Get(ctx, org, a.TriggerID)
	if err != nil {
		at.Broken, at.AgentState = true, "assistant"
		return at
	}
	at.Enabled, at.PausedReason, at.AgentID, at.Instruction, at.LastFiredAt = tv.Enabled, tv.PausedReason, tv.AgentID, tv.Instruction, tv.LastFiredAt
	at.AgentState = s.agentState(ctx, org, office, tv.AgentID)
	if h, ok := cronHour(tv.Cron); ok {
		at.Hour = h
	}
	if d, ok := a.Rule.Next(c.Calendar, today); ok {
		at.NextDate = Fmt(d)
	}
	return at
}

func cronHour(expr string) (int, bool) {
	f := strings.Fields(expr)
	if len(f) != 5 {
		return 0, false
	}
	var h int
	if _, err := fmt.Sscanf(f[1], "%d", &h); err != nil || h < 0 || h > 23 {
		return 0, false
	}
	return h, true
}

// ---- tasks ----

// ActivateInput is what a leader chooses when switching a task on: everything is optional.
type ActivateInput struct {
	AgentID     string `json:"agent_id"`
	Hour        *int   `json:"hour"`
	OffsetBDays *int   `json:"offset_bdays"`
	Locale      string `json:"locale"`
}

func footer(loc, folder string, e EventDef) string {
	folder = FolderName(folder, loc)
	var b strings.Builder
	switch loc {
	case "en":
		b.WriteString("\n\nWhere the result goes: in this request, and as a file")
		if folder != "" {
			fmt.Fprintf(&b, " in the «%s» folder of the department", folder)
		}
		b.WriteString(". Do not file, pay or send anything outside the company: leave it ready for the person in charge to review.")
		if e.Legal {
			fmt.Fprintf(&b, " This date comes from a norm (%s); the person in charge confirms it with their advisor.", e.Source)
		}
	case "pt":
		b.WriteString("\n\nOnde fica o resultado: nesta solicitação e como arquivo")
		if folder != "" {
			fmt.Fprintf(&b, " na pasta «%s» do departamento", folder)
		}
		b.WriteString(". Não apresente, pague nem envie nada para fora da empresa: deixe pronto para o responsável revisar.")
		if e.Legal {
			fmt.Fprintf(&b, " Esta data vem de uma norma (%s); o responsável a confirma com seu assessor.", e.Source)
		}
	default:
		b.WriteString("\n\nDónde queda el resultado: en esta solicitud y como archivo")
		if folder != "" {
			fmt.Fprintf(&b, " en la carpeta «%s» del departamento", folder)
		}
		b.WriteString(". No presentes, pagues ni envíes nada fuera de la empresa: déjalo listo para que lo revise la persona responsable.")
		if e.Legal {
			fmt.Fprintf(&b, " Esta fecha viene de una norma (%s); la persona responsable la confirma con su asesor.", e.Source)
		}
	}
	return b.String()
}

func clip(s string, n int) string {
	if r := []rune(s); len(r) > n {
		return string(r[:n])
	}
	return s
}

// Activate switches a cycle task on: a schedule of the department that runs on the day the cycle says (business days and
// holidays of its country), with the right agent, and its result in the department's folder. One click: everything not
// chosen takes the template's value. A task already active is returned as it is.
func (s *Service) Activate(ctx context.Context, org, actor, office, eventID string, in ActivateInput) (Activation, error) {
	c, err := s.Resolve(ctx, org, office)
	if err != nil {
		return Activation{}, err
	}
	e, ok := EventFor(c.Profession, eventID)
	if !ok || !e.AppliesTo(c.Country) {
		return Activation{}, &Error{Code: CodeNoEvent, Msg: "that date is not part of the cycle of this department", Base: domain.ErrNotFound}
	}
	if e.Task == nil {
		return Activation{}, refuse(CodeNoTask, "that date has no task")
	}
	if c.Zone == "" {
		return Activation{}, refuse(CodeNoZone, "choose the country or the time zone of the department first")
	}
	if cur, ok, err := s.cfg.Store.GetActivation(ctx, org, office, eventID); err != nil {
		return Activation{}, err
	} else if ok {
		if _, err := s.cfg.Triggers.Get(ctx, org, cur.TriggerID); err == nil {
			return cur, nil // already on
		}
		_ = s.cfg.Store.DeleteActivation(ctx, org, office, eventID) // its schedule is gone: build it again
	}
	acts, err := s.cfg.Store.ListActivations(ctx, org, office)
	if err != nil {
		return Activation{}, err
	}
	if len(acts) >= maxActivationsPD {
		return Activation{}, &Error{Code: CodeTooMany, Msg: "too many cycle tasks in this department", Base: domain.ErrConflict}
	}
	hour := e.Task.Hour
	if in.Hour != nil {
		if *in.Hour < 0 || *in.Hour > 23 {
			return Activation{}, refuse(CodeBadHour, "the hour is between 0 and 23")
		}
		hour = *in.Hour
	}
	off := e.Task.OffsetBDays
	if in.OffsetBDays != nil {
		off = *in.OffsetBDays
	}
	rule := e.Rule // the event's rule plus the offset chosen for the task (it replaces the template's)
	rule.OffsetBDays += off
	if err := rule.Validate(); err != nil {
		return Activation{}, refuse(CodeBadOffset, "that offset is not allowed")
	}
	loc := Loc(in.Locale)
	agent := strings.TrimSpace(in.AgentID)
	if agent == "" {
		if list, err := s.cfg.Directory.Agents(ctx, org, office); err == nil {
			for _, a := range list {
				if a.Role == e.Task.AgentRole {
					agent = a.ID
					break
				}
			}
		}
	}
	text := e.Task.I18n[loc].Text + footer(loc, e.Task.Folder, e)
	created, err := s.cfg.Triggers.Create(ctx, org, actor, office, triggers.Input{
		Name: clip(e.I18n[loc].Title, triggers.MaxName), Kind: triggers.KindSchedule, Instruction: clip(text, triggers.MaxInstruction),
		AgentID: agent, Cron: fmt.Sprintf("0 %d * * *", hour), Timezone: c.Zone, MaxPerHour: 4,
	})
	if err != nil {
		if errors.Is(err, domain.ErrInvalid) && strings.Contains(err.Error(), "agent_id") {
			return Activation{}, &Error{Code: CodeBadAgent, Msg: "that agent does not work for this department", Base: domain.ErrInvalid}
		}
		return Activation{}, err
	}
	a := Activation{ID: "cyc_" + created.ID, OfficeID: office, EventID: eventID, TriggerID: created.ID, AgentRole: e.Task.AgentRole, Rule: rule,
		Profession: c.Profession, Locale: loc, CreatedBy: actor, CreatedAt: s.cfg.Now().UTC()}
	if err := s.cfg.Store.PutActivation(ctx, org, a); err != nil {
		_ = s.cfg.Triggers.Delete(ctx, org, actor, created.ID) // never leave a schedule nobody knows about
		return Activation{}, err
	}
	s.audit(ctx, org, actor, "cycles.task_activated", a.ID, map[string]any{"office_id": office, "event_id": eventID, "trigger_id": created.ID, "agent_id": agent, "country": c.Country})
	return a, nil
}

// UpdateInput edits a switched-on task; nil leaves a field as it is.
type UpdateInput struct {
	Enabled     *bool   `json:"enabled"`
	AgentID     *string `json:"agent_id"`
	Hour        *int    `json:"hour"`
	OffsetBDays *int    `json:"offset_bdays"`
	Instruction *string `json:"instruction"`
}

// Update changes a switched-on task (pause, resume, another agent, another hour, another offset, another text).
func (s *Service) Update(ctx context.Context, org, actor, office, eventID string, in UpdateInput) (Activation, error) {
	a, ok, err := s.cfg.Store.GetActivation(ctx, org, office, eventID)
	if err != nil {
		return Activation{}, err
	}
	if !ok {
		return Activation{}, &Error{Code: CodeNotActive, Msg: "that task is not switched on", Base: domain.ErrNotFound}
	}
	cur, err := s.cfg.Triggers.Get(ctx, org, a.TriggerID)
	if err != nil {
		return Activation{}, err
	}
	ti := triggers.Input{AgentID: cur.AgentID, Enabled: in.Enabled}
	if in.AgentID != nil {
		ti.AgentID = strings.TrimSpace(*in.AgentID)
	}
	if in.Instruction != nil {
		t := strings.TrimSpace(*in.Instruction)
		if t == "" {
			return Activation{}, refuse(CodeBadInstruct, "the instruction cannot be empty")
		}
		ti.Instruction = clip(t, triggers.MaxInstruction)
	}
	if in.Hour != nil {
		if *in.Hour < 0 || *in.Hour > 23 {
			return Activation{}, refuse(CodeBadHour, "the hour is between 0 and 23")
		}
		ti.Cron = fmt.Sprintf("0 %d * * *", *in.Hour)
	}
	if in.OffsetBDays != nil {
		e, ok := EventFor(a.Profession, eventID)
		if !ok {
			return Activation{}, &Error{Code: CodeNoEvent, Msg: "that date is no longer part of the cycle", Base: domain.ErrNotFound}
		}
		r := e.Rule
		r.OffsetBDays = e.Rule.OffsetBDays + *in.OffsetBDays
		if err := r.Validate(); err != nil {
			return Activation{}, refuse(CodeBadOffset, "that offset is not allowed")
		}
		a.Rule = r
	}
	if _, err := s.cfg.Triggers.Update(ctx, org, actor, a.TriggerID, ti); err != nil {
		if errors.Is(err, domain.ErrInvalid) && strings.Contains(err.Error(), "agent_id") {
			return Activation{}, &Error{Code: CodeBadAgent, Msg: "that agent does not work for this department", Base: domain.ErrInvalid}
		}
		return Activation{}, err
	}
	if in.OffsetBDays != nil {
		if err := s.cfg.Store.PutActivation(ctx, org, a); err != nil {
			return Activation{}, err
		}
	}
	s.audit(ctx, org, actor, "cycles.task_updated", a.ID, map[string]any{"office_id": office, "event_id": eventID, "enabled": in.Enabled})
	return a, nil
}

// Deactivate removes a switched-on task and its schedule.
func (s *Service) Deactivate(ctx context.Context, org, actor, office, eventID string) error {
	a, ok, err := s.cfg.Store.GetActivation(ctx, org, office, eventID)
	if err != nil {
		return err
	}
	if !ok {
		return &Error{Code: CodeNotActive, Msg: "that task is not switched on", Base: domain.ErrNotFound}
	}
	if err := s.cfg.Triggers.Delete(ctx, org, actor, a.TriggerID); err != nil && !errors.Is(err, domain.ErrNotFound) {
		return err
	}
	if err := s.cfg.Store.DeleteActivation(ctx, org, office, eventID); err != nil {
		return err
	}
	s.audit(ctx, org, actor, "cycles.task_removed", a.ID, map[string]any{"office_id": office, "event_id": eventID})
	return nil
}

// ---- the schedule asks: is today the day? ----

// Guard is the triggers.ScheduleGuard of the cycle tasks. A schedule that is not a cycle task passes untouched. For one
// that is: the occurrence fires only when the local date is a day the rule falls on in the calendar of the department
// (holidays of its country included), the instruction is filled with the moment of the cycle, and a task whose agent
// left the department falls back to the department's assistant instead of silently skipping every run.
func (s *Service) Guard(ctx context.Context, org string, t triggers.Trigger, o triggers.Occurrence) (triggers.Trigger, bool) {
	a, ok, err := s.cfg.Store.ActivationByTrigger(ctx, org, t.ID)
	if err != nil {
		return t, false // not recorded: the next pass (the catch-up window is ten minutes) tries again
	}
	if !ok {
		return t, true
	}
	if len(o.Key) < 10 {
		return t, false
	}
	day, err := ParseDay(o.Key[:10]) // the local date of the occurrence in the zone of the trigger: DST does not move it
	if err != nil {
		return t, false
	}
	c, err := s.Resolve(ctx, org, a.OfficeID)
	if err != nil {
		return t, false
	}
	if !a.Rule.Falls(c.Calendar, day) {
		return t, false
	}
	if t.AgentID != "" && s.agentState(ctx, org, t.OfficeID, t.AgentID) == "left" {
		who := t.RequestedBy
		if who == "" {
			who = t.CreatedBy
		}
		if _, err := s.cfg.Triggers.Update(ctx, org, who, t.ID, triggers.Input{AgentID: ""}); err == nil {
			s.audit(ctx, org, "cycles", "cycles.agent_fallback", a.ID, map[string]any{"office_id": t.OfficeID, "event_id": a.EventID, "agent_id": t.AgentID})
		}
		t.AgentID = ""
	}
	t.Instruction = Render(t.Instruction, day, a.Locale)
	return t, true
}
