package hrlegal

import (
	"context"
	"fmt"
	"regexp"
	"sort"
	"strconv"
	"strings"
	"time"
)

// Calendar of contracts (C-02). The fields are read from the text of the contract with a citation (the sentence they came
// from) and a person confirms each row once. The deadline to give notice is end date - notice period; reminders go to the
// owner and to Legal at 90, 60, 30 and 7 days before it, and the renewal becomes a task.

// Contract is one row of the register.
type Contract struct {
	ID         string   `json:"id"`
	Dept       string   `json:"dept_id"`
	Title      string   `json:"title"`
	Parties    []string `json:"parties"`
	Start      string   `json:"start"` // YYYY-MM-DD
	End        string   `json:"end"`
	TermMonths int      `json:"term_months"`
	NoticeDays int      `json:"notice_days"`
	AutoRenew  bool     `json:"auto_renew"`
	Amount     float64  `json:"amount"`
	Currency   string   `json:"currency"`
	Owner      string   `json:"owner"`
	Source     string   `json:"source"` // drive path of the contract
	// Citations: field -> the sentence it was read from.
	Citations map[string]string `json:"citations"`
	Confirmed bool              `json:"confirmed"`
	ConfirmBy string            `json:"confirmed_by,omitempty"`
	Status    string            `json:"status"` // active | renewing | renewed | ended
	Reminded  []int             `json:"reminded"`
	TaskID    string            `json:"task_id,omitempty"`
	Notes     string            `json:"notes,omitempty"`
	Updated   time.Time         `json:"updated_at"`
}

// NoticeDeadline is the last day to give notice ("" when it cannot be computed).
func (c Contract) NoticeDeadline() string {
	end, err := time.Parse("2006-01-02", c.End)
	if err != nil {
		return ""
	}
	return end.AddDate(0, 0, -c.NoticeDays).Format("2006-01-02")
}

// Task is a piece of work for a person (a renewal, a checklist step).
type Task struct {
	ID     string `json:"id"`
	Dept   string `json:"dept_id"`
	Title  string `json:"title"`
	Body   string `json:"body"`
	Owner  string `json:"owner"`
	Due    string `json:"due"`
	Ref    string `json:"ref"` // contract id, checklist id...
	Kind   string `json:"kind"`
	Done   bool   `json:"done"`
	DoneBy string `json:"done_by,omitempty"`
}

// ---- extraction ----

// Extracted is what was read from a contract text.
type Extracted struct {
	Parties    []string          `json:"parties"`
	Start      string            `json:"start"`
	End        string            `json:"end"`
	TermMonths int               `json:"term_months"`
	NoticeDays int               `json:"notice_days"`
	AutoRenew  bool              `json:"auto_renew"`
	Amount     float64           `json:"amount"`
	Currency   string            `json:"currency"`
	Citations  map[string]string `json:"citations"`
	Missing    []string          `json:"missing"` // fields nobody found: the person fills them in
}

var monthNames = map[string]int{
	"enero": 1, "febrero": 2, "marzo": 3, "abril": 4, "mayo": 5, "junio": 6, "julio": 7, "agosto": 8, "septiembre": 9, "setiembre": 9,
	"octubre": 10, "noviembre": 11, "diciembre": 12,
	"january": 1, "february": 2, "march": 3, "april": 4, "may": 5, "june": 6, "july": 7, "august": 8, "september": 9,
	"october": 10, "november": 11, "december": 12,
}

var (
	reDateES  = regexp.MustCompile(`(?i)\b(\d{1,2})\s+de\s+([a-záéíóú]+)\s+de(?:l)?\s+(\d{4})\b`)
	reDateEN  = regexp.MustCompile(`(?i)\b([a-z]+)\s+(\d{1,2}),?\s+(\d{4})\b`)
	reDateNum = regexp.MustCompile(`\b(\d{1,2})[/.-](\d{1,2})[/.-](\d{4})\b`)
	reDateISO = regexp.MustCompile(`\b(\d{4})-(\d{2})-(\d{2})\b`)
	reNotice  = regexp.MustCompile(`(?i)(?:preaviso|aviso previo|notificar|notificaci[oó]n|notice|notify)[^.;\n]{0,80}?(\d{1,3}|\w+)\s*(d[ií]as|days|meses|months)|(\d{1,3})\s*(d[ií]as|days|meses|months)[^.;\n]{0,40}?(?:de\s+)?(?:antelaci[oó]n|anticipaci[oó]n|preaviso|prior\s+notice|in\s+advance|before\s+the\s+(?:end|expiration))`)
	reTerm    = regexp.MustCompile(`(?i)(?:vigencia|plazo|duraci[oó]n|t[eé]rmino|term)[^.;\n]{0,60}?(\d{1,3}|\w+)\s*(meses|a[nñ]os|months|years)`)
	reAuto    = regexp.MustCompile(`(?i)(renovar[aá]\s+autom[aá]ticamente|renovaci[oó]n\s+(?:autom[aá]tica|t[aá]cita)|pr[oó]rroga\s+(?:autom[aá]tica|t[aá]cita)|prorrogar[aá]\s+(?:autom[aá]ticamente|t[aá]citamente)|automatically\s+renew|auto-?renew|evergreen)`)
	reNoAuto  = regexp.MustCompile(`(?i)(no\s+se\s+renovar[aá]\s+autom[aá]ticamente|sin\s+renovaci[oó]n\s+autom[aá]tica|will\s+not\s+(?:be\s+)?(?:automatically\s+)?renew|shall\s+not\s+automatically\s+renew)`)
	reAmount  = regexp.MustCompile(`(?i)(USD|US\$|MXN|EUR|COP|CLP|PEN|ARS|BRL|\$|€)\s?([0-9][0-9.,]*)|([0-9][0-9.,]*)\s?(USD|MXN|EUR|d[oó]lares|pesos|euros)`)
	reBetween = regexp.MustCompile(`(?i)(?:entre|between)\s+(.{3,120}?)\s+(?:y|and)\s+(.{3,120}?)(?:\s*\(|,|\.|;|\s+(?:en adelante|hereinafter|celebrado|dated))`)
	reStart   = regexp.MustCompile(`(?i)(?:a\s+partir\s+del|con\s+efectos\s+(?:desde|a\s+partir)|fecha\s+de\s+inicio|inicio\s+de\s+vigencia|effective\s+(?:as\s+of|date|from)|commenc\w+\s+on|starting\s+on)`)
	reEnd     = regexp.MustCompile(`(?i)(?:vencer[aá]\s+el|hasta\s+el|fecha\s+de\s+(?:terminaci[oó]n|vencimiento|fin)|terminar[aá]\s+el|expir\w+\s+on|ends?\s+on|until)`)
)

var numWords = map[string]int{"un": 1, "uno": 1, "una": 1, "dos": 2, "tres": 3, "cuatro": 4, "cinco": 5, "seis": 6, "siete": 7, "ocho": 8, "nueve": 9, "diez": 10,
	"quince": 15, "treinta": 30, "sesenta": 60, "noventa": 90, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "ten": 10, "thirty": 30, "sixty": 60, "ninety": 90}

func toInt(s string) int {
	if n, err := strconv.Atoi(s); err == nil {
		return n
	}
	return numWords[strings.ToLower(s)]
}

// parseDates returns every date in the text with its byte offset.
type foundDate struct {
	at   int
	date time.Time
}

func parseDates(text string) []foundDate {
	var out []foundDate
	mk := func(y, m, d int) (time.Time, bool) {
		t := time.Date(y, time.Month(m), d, 0, 0, 0, 0, time.UTC)
		return t, m >= 1 && m <= 12 && d >= 1 && t.Day() == d && y >= 1990 && y <= 2100
	}
	for _, m := range reDateES.FindAllStringSubmatchIndex(text, -1) {
		d, _ := strconv.Atoi(text[m[2]:m[3]])
		y, _ := strconv.Atoi(text[m[6]:m[7]])
		if mo, ok := monthNames[strings.ToLower(text[m[4]:m[5]])]; ok {
			if t, ok := mk(y, mo, d); ok {
				out = append(out, foundDate{m[0], t})
			}
		}
	}
	for _, m := range reDateEN.FindAllStringSubmatchIndex(text, -1) {
		d, _ := strconv.Atoi(text[m[4]:m[5]])
		y, _ := strconv.Atoi(text[m[6]:m[7]])
		if mo, ok := monthNames[strings.ToLower(text[m[2]:m[3]])]; ok {
			if t, ok := mk(y, mo, d); ok {
				out = append(out, foundDate{m[0], t})
			}
		}
	}
	for _, m := range reDateISO.FindAllStringSubmatchIndex(text, -1) {
		y, _ := strconv.Atoi(text[m[2]:m[3]])
		mo, _ := strconv.Atoi(text[m[4]:m[5]])
		d, _ := strconv.Atoi(text[m[6]:m[7]])
		if t, ok := mk(y, mo, d); ok {
			out = append(out, foundDate{m[0], t})
		}
	}
	for _, m := range reDateNum.FindAllStringSubmatchIndex(text, -1) {
		d, _ := strconv.Atoi(text[m[2]:m[3]])
		mo, _ := strconv.Atoi(text[m[4]:m[5]])
		y, _ := strconv.Atoi(text[m[6]:m[7]])
		if t, ok := mk(y, mo, d); ok { // day first (Mexico, Spain); an impossible day-first reading is tried month first
			out = append(out, foundDate{m[0], t})
		} else if t, ok := mk(y, d, mo); ok {
			out = append(out, foundDate{m[0], t})
		}
	}
	sort.Slice(out, func(i, j int) bool { return out[i].at < out[j].at })
	return out
}

func sentenceAround(text string, at int) string {
	start := strings.LastIndexAny(text[:at], ".\n")
	end := strings.IndexAny(text[at:], ".\n")
	if end < 0 {
		end = len(text) - at
	}
	s := strings.TrimSpace(text[start+1 : at+end])
	r := []rune(strings.Join(strings.Fields(s), " "))
	if len(r) > 300 {
		r = r[:300]
	}
	return string(r)
}

// dateNear returns the first date within 90 characters after the position of a cue.
func dateNear(text string, dates []foundDate, cueEnd int) (foundDate, bool) {
	for _, d := range dates {
		if d.at >= cueEnd && d.at-cueEnd <= 90 {
			return d, true
		}
	}
	return foundDate{}, false
}

// ExtractContract reads the key terms of a contract text. It is deterministic: what it cannot find stays empty and is
// listed in Missing, so a person fills it in (it never invents a date).
func ExtractContract(text string) Extracted {
	out := Extracted{Citations: map[string]string{}}
	dates := parseDates(text)
	if m := reStart.FindStringIndex(text); m != nil {
		if d, ok := dateNear(text, dates, m[1]); ok {
			out.Start = d.date.Format("2006-01-02")
			out.Citations["start"] = sentenceAround(text, m[0])
		}
	}
	if m := reEnd.FindStringIndex(text); m != nil {
		if d, ok := dateNear(text, dates, m[1]); ok {
			out.End = d.date.Format("2006-01-02")
			out.Citations["end"] = sentenceAround(text, m[0])
		}
	}
	if m := reTerm.FindStringSubmatchIndex(text); m != nil {
		n := toInt(text[m[2]:m[3]])
		unit := strings.ToLower(text[m[4]:m[5]])
		if n > 0 {
			if unit == "años" || unit == "anos" || unit == "years" {
				n *= 12
			}
			out.TermMonths = n
			out.Citations["term"] = sentenceAround(text, m[0])
		}
	}
	if m := reNotice.FindStringSubmatchIndex(text); m != nil {
		var num, unit string
		if m[2] >= 0 {
			num, unit = text[m[2]:m[3]], text[m[4]:m[5]]
		} else {
			num, unit = text[m[6]:m[7]], text[m[8]:m[9]]
		}
		if n := toInt(num); n > 0 {
			if l := strings.ToLower(unit); strings.HasPrefix(l, "mes") || strings.HasPrefix(l, "month") {
				n *= 30
			}
			out.NoticeDays = n
			out.Citations["notice"] = sentenceAround(text, m[0])
		}
	}
	if m := reNoAuto.FindStringIndex(text); m != nil {
		out.Citations["auto_renew"] = sentenceAround(text, m[0])
	} else if m := reAuto.FindStringIndex(text); m != nil {
		out.AutoRenew = true
		out.Citations["auto_renew"] = sentenceAround(text, m[0])
	}
	if m := reAmount.FindStringSubmatchIndex(text); m != nil {
		var cur, num string
		if m[2] >= 0 {
			cur, num = text[m[2]:m[3]], text[m[4]:m[5]]
		} else {
			num, cur = text[m[6]:m[7]], text[m[8]:m[9]]
		}
		if v, ok := parseAmount(num); ok {
			out.Amount, out.Currency = v, currencyCode(cur)
			out.Citations["amount"] = sentenceAround(text, m[0])
		}
	}
	if m := reBetween.FindStringSubmatchIndex(text); m != nil {
		a, b := cleanParty(text[m[2]:m[3]]), cleanParty(text[m[4]:m[5]])
		if a != "" && b != "" {
			out.Parties = []string{a, b}
			out.Citations["parties"] = sentenceAround(text, m[0])
		}
	}
	if out.End == "" && out.Start != "" && out.TermMonths > 0 {
		if st, err := time.Parse("2006-01-02", out.Start); err == nil {
			out.End = st.AddDate(0, out.TermMonths, 0).Format("2006-01-02")
			out.Citations["end"] = "Calculado: inicio + vigencia (" + out.Citations["term"] + ")"
		}
	}
	for _, f := range []string{"parties", "start", "end", "notice"} {
		if out.Citations[f] == "" {
			out.Missing = append(out.Missing, f)
		}
	}
	if out.Citations["auto_renew"] == "" {
		out.Missing = append(out.Missing, "auto_renew")
	}
	return out
}

func cleanParty(s string) string {
	s = strings.Trim(strings.Join(strings.Fields(s), " "), " ,;:\"“”")
	if r := []rune(s); len(r) > 120 {
		s = string(r[:120])
	}
	return s
}

func currencyCode(c string) string {
	switch strings.ToLower(c) {
	case "$", "usd", "us$", "dólares", "dolares":
		return "USD"
	case "€", "eur", "euros":
		return "EUR"
	case "pesos":
		return "MXN"
	}
	return strings.ToUpper(c)
}

// parseAmount reads 1,250,000.50 and 1.250.000,50.
func parseAmount(s string) (float64, bool) {
	s = strings.TrimRight(s, ".,")
	if s == "" {
		return 0, false
	}
	lastDot, lastComma := strings.LastIndex(s, "."), strings.LastIndex(s, ",")
	switch {
	case lastDot >= 0 && lastComma >= 0:
		if lastDot > lastComma {
			s = strings.ReplaceAll(s, ",", "")
		} else {
			s = strings.ReplaceAll(strings.ReplaceAll(s, ".", ""), ",", ".")
		}
	case lastComma >= 0:
		if len(s)-lastComma-1 == 3 {
			s = strings.ReplaceAll(s, ",", "")
		} else {
			s = strings.ReplaceAll(s, ",", ".")
		}
	case lastDot >= 0 && strings.Count(s, ".") > 1 || lastDot >= 0 && len(s)-lastDot-1 == 3 && lastDot > 0:
		s = strings.ReplaceAll(s, ".", "")
	}
	v, err := strconv.ParseFloat(s, 64)
	return v, err == nil && v > 0
}

// ---- register ----

// ContractInput is what a person confirms or edits.
type ContractInput struct {
	ID         string            `json:"id"`
	Dept       string            `json:"dept_id"`
	Title      string            `json:"title"`
	Parties    []string          `json:"parties"`
	Start      string            `json:"start"`
	End        string            `json:"end"`
	TermMonths int               `json:"term_months"`
	NoticeDays int               `json:"notice_days"`
	AutoRenew  bool              `json:"auto_renew"`
	Amount     float64           `json:"amount"`
	Currency   string            `json:"currency"`
	Owner      string            `json:"owner"`
	Source     string            `json:"source"`
	Citations  map[string]string `json:"citations"`
	Notes      string            `json:"notes"`
	Confirm    bool              `json:"confirm"`
}

func validDate(s string) bool { _, err := time.Parse("2006-01-02", s); return err == nil }

// canSeeContract: the owner, the leaders of the department branch, Legal and direction.
func (s *Service) canSeeContract(a Actor, st Settings, c Contract) bool {
	return s.isLegal(a, st) || c.Owner == a.ID || a.leads(c.Dept)
}

// SaveContract creates or updates a row. The owner of a contract, its department leader or Legal may edit it.
func (s *Service) SaveContract(ctx context.Context, org string, a Actor, in ContractInput) (Contract, error) {
	st, err := s.Settings(ctx, org)
	if err != nil {
		return Contract{}, err
	}
	var c Contract
	if in.ID != "" {
		old, ok, err := load[Contract](ctx, s, org, KindContract, in.ID)
		if err != nil {
			return Contract{}, err
		}
		if !ok || !s.canSeeContract(a, st, old) {
			return Contract{}, notFound()
		}
		c = old
	} else {
		if in.Dept == "" {
			return Contract{}, invalid("el contrato necesita un departamento")
		}
		if !s.isLegal(a, st) && !a.leads(in.Dept) && in.Owner != a.ID {
			return Contract{}, forbidden("Solo el responsable del contrato, el líder del departamento o Legal lo registran.")
		}
		c = Contract{ID: newID("ctr"), Status: "active", Reminded: []int{}}
	}
	if in.Dept != "" && in.ID == "" {
		c.Dept = in.Dept
	}
	if t := strings.TrimSpace(in.Title); t != "" {
		c.Title = t
	}
	if c.Title == "" {
		return Contract{}, invalid("el contrato necesita un título")
	}
	for _, d := range []string{in.Start, in.End} {
		if d != "" && !validDate(d) {
			return Contract{}, invalid("las fechas se escriben año-mes-día, por ejemplo 2027-03-31")
		}
	}
	if in.NoticeDays < 0 || in.NoticeDays > 730 {
		return Contract{}, invalid("el preaviso va de 0 a 730 días")
	}
	c.Parties, c.Start, c.End, c.TermMonths, c.NoticeDays = in.Parties, in.Start, in.End, in.TermMonths, in.NoticeDays
	c.AutoRenew, c.Amount, c.Currency, c.Source, c.Notes = in.AutoRenew, in.Amount, strings.ToUpper(in.Currency), in.Source, in.Notes
	if in.Owner != "" {
		c.Owner = in.Owner
	}
	if in.Citations != nil {
		c.Citations = in.Citations
	}
	if c.Citations == nil {
		c.Citations = map[string]string{}
	}
	if in.Confirm {
		if c.End == "" {
			return Contract{}, invalid("para confirmar el contrato falta la fecha de vencimiento")
		}
		c.Confirmed, c.ConfirmBy = true, a.ID
	}
	c.Reminded = reminded(c, c.Reminded)
	c.Updated = s.now()
	if err := s.put(ctx, org, KindContract, c.ID, c.Dept, "", a.ID, c); err != nil {
		return Contract{}, err
	}
	s.audit(ctx, org, a.ID, "hrlegal.contract.save", "contract", c.ID, map[string]any{"dept": c.Dept, "confirmed": c.Confirmed})
	return c, nil
}

// reminded keeps the thresholds already sent, and resets them when the dates changed enough to start over.
func reminded(c Contract, prev []int) []int {
	if prev == nil {
		return []int{}
	}
	return prev
}

// ContractView is a row with what is computed from it.
type ContractView struct {
	Contract
	NoticeDeadline string `json:"notice_deadline"`
	DaysToNotice   *int   `json:"days_to_notice,omitempty"`
	NoOwner        bool   `json:"no_owner"`
	Urgent         bool   `json:"urgent"` // the notice deadline is within 30 days or already passed
}

// ListContracts returns what the person may see; only (the filter) auto-renewals without owner when asked.
func (s *Service) ListContracts(ctx context.Context, org string, a Actor, onlyNoOwner bool) ([]ContractView, error) {
	st, err := s.Settings(ctx, org)
	if err != nil {
		return nil, err
	}
	all, err := loadAll[Contract](ctx, s, org, KindContract)
	if err != nil {
		return nil, err
	}
	now := s.now()
	out := []ContractView{}
	for _, c := range all {
		if !s.canSeeContract(a, st, c) {
			continue
		}
		v := ContractView{Contract: c, NoticeDeadline: c.NoticeDeadline(), NoOwner: c.Owner == ""}
		if v.NoticeDeadline != "" {
			if d, err := time.Parse("2006-01-02", v.NoticeDeadline); err == nil {
				n := int(d.Sub(now.Truncate(24*time.Hour)).Hours() / 24)
				v.DaysToNotice = &n
				v.Urgent = c.Status == "active" && n <= 30
			}
		}
		if onlyNoOwner && !(v.NoOwner && c.AutoRenew) {
			continue
		}
		out = append(out, v)
	}
	sort.Slice(out, func(i, j int) bool {
		a, b := out[i].NoticeDeadline, out[j].NoticeDeadline
		if a == "" || b == "" {
			return a != "" && b == ""
		}
		return a < b
	})
	return out, nil
}

// Thresholds of the reminders, in days before the notice deadline.
var ReminderDays = []int{90, 60, 30, 7}

// Scan sends the reminders that are due and opens the renewal task: owner and Legal are told once per threshold. A
// contract that nobody confirmed is not reminded (its dates are a guess). It returns how many reminders went out.
func (s *Service) Scan(ctx context.Context, org string) (int, error) {
	n, err := s.scanContracts(ctx, org)
	if err != nil {
		return n, err
	}
	// the notices of PLD and the REPSE registrations ride on the same scan: a deadline is never left to a screen being open
	p, err := s.ScanPLD(ctx, org)
	n += p
	if err != nil {
		return n, err
	}
	r, err := s.ScanRepse(ctx, org)
	return n + r, err
}

func (s *Service) scanContracts(ctx context.Context, org string) (int, error) {
	st, err := s.Settings(ctx, org)
	if err != nil {
		return 0, err
	}
	all, err := loadAll[Contract](ctx, s, org, KindContract)
	if err != nil {
		return 0, err
	}
	today := s.now().Truncate(24 * time.Hour)
	sent := 0
	for _, c := range all {
		if !c.Confirmed || c.Status == "renewed" || c.Status == "ended" {
			continue
		}
		dl, err := time.Parse("2006-01-02", c.NoticeDeadline())
		if err != nil {
			continue
		}
		left := int(dl.Sub(today).Hours() / 24)
		due := 0
		for _, th := range ReminderDays { // the smallest threshold already reached that was not sent
			if left <= th && !containsInt(c.Reminded, th) {
				due = th
			}
		}
		changed := false
		if due > 0 {
			who := uniq(append([]string{c.Owner}, st.LegalContacts...))
			if s.Notify != nil && len(who) > 0 {
				title := fmt.Sprintf("Aviso de vencimiento: %s", c.Title)
				body := fmt.Sprintf("Fecha límite para avisar: %s (faltan %d días).", c.NoticeDeadline(), left)
				if left < 0 {
					body = fmt.Sprintf("La fecha límite para avisar (%s) ya pasó.", c.NoticeDeadline())
				}
				if c.AutoRenew {
					body += " Se renueva sola si nadie avisa a tiempo."
				}
				s.Notify(ctx, org, Notice{To: who, Title: title, Body: body, URL: "/juridico-rrhh?tab=contratos&id=" + c.ID})
			}
			for _, th := range ReminderDays {
				if left <= th && !containsInt(c.Reminded, th) {
					c.Reminded = append(c.Reminded, th)
				}
			}
			sent++
			changed = true
		}
		if left <= 30 && c.TaskID == "" {
			t := Task{ID: newID("tsk"), Dept: c.Dept, Kind: "renewal", Ref: c.ID, Owner: c.Owner, Due: c.NoticeDeadline(),
				Title: "Decidir la renovación: " + c.Title,
				Body:  "Decide si el contrato se renueva, se renegocia o se termina antes de la fecha límite de aviso. La decisión es de una persona."}
			if t.Owner == "" && len(st.LegalContacts) > 0 {
				t.Owner = st.LegalContacts[0]
			}
			if err := s.put(ctx, org, KindTask, t.ID, t.Dept, "", "system", t); err != nil {
				return sent, err
			}
			c.TaskID, c.Status = t.ID, "renewing"
			changed = true
		}
		if changed {
			if err := s.put(ctx, org, KindContract, c.ID, c.Dept, "", "system", c); err != nil {
				return sent, err
			}
			s.audit(ctx, org, "system", "hrlegal.contract.reminder", "contract", c.ID, map[string]any{"days_left": left})
		}
	}
	return sent, nil
}

func containsInt(l []int, v int) bool {
	for _, x := range l {
		if x == v {
			return true
		}
	}
	return false
}

// ListTasks returns the tasks of the person (theirs, or of the departments they lead; Legal sees all renewals).
func (s *Service) ListTasks(ctx context.Context, org string, a Actor) ([]Task, error) {
	st, err := s.Settings(ctx, org)
	if err != nil {
		return nil, err
	}
	all, err := loadAll[Task](ctx, s, org, KindTask)
	if err != nil {
		return nil, err
	}
	out := []Task{}
	for _, t := range all {
		if t.Owner == a.ID || a.leads(t.Dept) || (s.isLegal(a, st) && t.Kind == "renewal") || a.Business {
			out = append(out, t)
		}
	}
	return out, nil
}

// CompleteTask marks a task done; a renewal task also closes the renewal of its contract.
func (s *Service) CompleteTask(ctx context.Context, org string, a Actor, id string, renewed bool) error {
	t, ok, err := load[Task](ctx, s, org, KindTask, id)
	if err != nil {
		return err
	}
	st, _ := s.Settings(ctx, org)
	if !ok || !(t.Owner == a.ID || a.leads(t.Dept) || s.isLegal(a, st)) {
		return notFound()
	}
	t.Done, t.DoneBy = true, a.ID
	if err := s.put(ctx, org, KindTask, t.ID, t.Dept, "", a.ID, t); err != nil {
		return err
	}
	if t.Kind == "offboarding" {
		if l, ok, _ := load[Leaver](ctx, s, org, KindLeaver, t.Ref); ok {
			l.Complet = true
			for i := range l.Items {
				if l.Items[i].TaskID == t.ID {
					l.Items[i].Done = true
				}
				l.Complet = l.Complet && l.Items[i].Done
			}
			if err := s.put(ctx, org, KindLeaver, l.ID, l.Dept, "", a.ID, l); err != nil {
				return err
			}
		}
	}
	if t.Kind == "renewal" {
		if c, ok, _ := load[Contract](ctx, s, org, KindContract, t.Ref); ok {
			c.Status = "ended"
			if renewed {
				c.Status = "renewed"
			}
			if err := s.put(ctx, org, KindContract, c.ID, c.Dept, "", a.ID, c); err != nil {
				return err
			}
		}
	}
	s.audit(ctx, org, a.ID, "hrlegal.task.done", "task", t.ID, map[string]any{"kind": t.Kind, "renewed": renewed})
	return nil
}
