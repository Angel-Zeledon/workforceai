package opsit

import (
	"bytes"
	"context"
	"encoding/csv"
	"errors"
	"math"
	"regexp"
	"sort"
	"strconv"
	"strings"
	"time"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/imagenorm"
	"aiworkforce/backend/internal/sanitize"
)

// Photo -> table (changes 1, 10, 14 and 15 of the audit). A person photographs a count sheet, a delivery note or a label;
// a vision model reads it through the platform gateway (budget, data policy, zero retention); what comes back is a DRAFT
// table with the doubtful cells marked. Nothing is used until the person who took the photo reviews it and confirms it.
// The photo itself is never stored: only the table the person confirmed.
//
// The photo of a document that is not from the person's department (a payroll, a medical note, an ID) is refused before
// anything is stored; a photo that does not look like what was asked is kept as a draft with a warning.

// Kinds of capture.
const (
	CapCount       = "count_sheet"
	CapDelivery    = "delivery_note"
	CapLabel       = "label"
	CapMaintenance = "maintenance"
)

// Statuses of a capture.
const (
	CapDraft     = "draft"
	CapConfirmed = "confirmed"
	CapDiscarded = "discarded"
)

// Limits.
const (
	MaxImageBytes = 12 << 20
	MaxCapRows    = 300
	MaxCapCols    = 30
)

// CellFlag marks a cell the person must look at.
type CellFlag struct {
	Row    int    `json:"row"`
	Col    int    `json:"col"`
	Reason string `json:"reason"` // empty | unclear | not_number
}

// Capture is one photo turned into a table (or a maintenance notice).
type Capture struct {
	ID          string       `json:"id"`
	Dept        string       `json:"dept"`
	Kind        string       `json:"kind"`
	By          string       `json:"by"`
	Shift       string       `json:"shift,omitempty"` // day | night | "" (the person says it; it is only used to look for patterns, never about a person)
	Status      string       `json:"status"`
	Header      []string     `json:"header"`
	Rows        [][]string   `json:"rows"`
	Flags       []CellFlag   `json:"flags"`
	Lines       []string     `json:"lines,omitempty"` // the text read, for a label or a notice
	Warnings    []string     `json:"warnings,omitempty"`
	Notice      *MaintNotice `json:"notice,omitempty"`
	Edited      bool         `json:"edited,omitempty"`
	ConfirmedBy string       `json:"confirmed_by,omitempty"`
	ConfirmedAt *time.Time   `json:"confirmed_at,omitempty"`
	CreatedAt   time.Time    `json:"created_at"`
}

// MaintNotice is a maintenance notice draft: what a person reviews before it goes anywhere.
type MaintNotice struct {
	Equipment string   `json:"equipment"`
	Location  string   `json:"location"`
	Symptom   string   `json:"symptom"`
	Priority  string   `json:"priority"` // low | medium | high
	Safety    bool     `json:"safety"`   // the words say a hazard: the draft tells the person to call safety; the platform decides nothing
	Questions []string `json:"questions"`
}

var (
	curpRe    = regexp.MustCompile(`\b[A-Z]{4}\d{6}[HM][A-Z]{5}[0-9A-Z]\d\b`)
	nssRe     = regexp.MustCompile(`(?i)\b(nss|n[uú]mero de seguro social|seguro social)\b[^\n]{0,20}\d{8,11}`)
	cardRe    = regexp.MustCompile(`\b(?:\d[ -]?){15,16}\b`)
	hrWordsRe = regexp.MustCompile(`(?i)\b(n[oó]mina|recibo de n[oó]mina|sueldo|salario|percepciones|deducciones|finiquito|liquidaci[oó]n laboral|incapacidad|diagn[oó]stico|expediente m[eé]dico|historial cl[ií]nico|receta m[eé]dica|contrato individual de trabajo|payroll|payslip|salary|medical record|diagnosis|passport|pasaporte)\b`)
)

// OutOfScope names why a text is the kind of document the work of operations must never keep: personal HR, payroll,
// medical or identity data. "" = nothing found. Supplier tax ids and ordinary delivery data are fine.
func OutOfScope(text string) string {
	switch {
	case curpRe.MatchString(strings.ToUpper(text)):
		return "curp"
	case nssRe.MatchString(text):
		return "nss"
	case hrWordsRe.MatchString(text):
		return "hr_or_medical"
	}
	for _, k := range sanitize.DetectPII(text) {
		if k == "iban" || k == "dni" {
			return k
		}
	}
	if m := cardRe.FindString(text); m != "" && luhn(m) {
		return "card"
	}
	return ""
}

func luhn(s string) bool {
	sum, alt := 0, false
	n := 0
	for i := len(s) - 1; i >= 0; i-- {
		c := s[i]
		if c < '0' || c > '9' {
			continue
		}
		d := int(c - '0')
		if alt {
			if d *= 2; d > 9 {
				d -= 9
			}
		}
		sum += d
		alt = !alt
		n++
	}
	return n >= 15 && sum%10 == 0
}

// ---- reading the photo ----

// CaptureInput is a photo to read.
type CaptureInput struct {
	Dept  string
	Kind  string
	Shift string
	Image []byte
	Name  string
	// Text is what a person dictated or typed (a maintenance notice from voice, no photo).
	Text   string
	Locale string
}

// ErrNoReader is returned when the platform cannot read images now.
var ErrNoReader = errors.New("opsit: no image reader")

// Capture reads a photo (or takes a dictated text for a notice) and stores the DRAFT. The person must belong to the
// department the draft is for.
func (s *Service) Capture(ctx context.Context, org string, a Actor, in CaptureInput) (Capture, error) {
	if !a.member(in.Dept) {
		return Capture{}, forbidden("Solo puedes capturar para el departamento donde trabajas.")
	}
	switch in.Kind {
	case CapCount, CapDelivery, CapLabel, CapMaintenance:
	default:
		return Capture{}, invalid("Elige qué vas a fotografiar: hoja de conteo, remisión, etiqueta o un aviso.")
	}
	c := Capture{ID: newID("cap"), Dept: in.Dept, Kind: in.Kind, By: a.ID, Shift: shiftOf(in.Shift), Status: CapDraft, Header: []string{}, Rows: [][]string{}, Flags: []CellFlag{}, CreatedAt: s.now()}
	var text string
	if len(in.Image) > 0 {
		if len(in.Image) > MaxImageBytes {
			return Capture{}, invalid("La foto es muy grande. Toma otra o acércate menos.")
		}
		pg, err := s.read(ctx, in)
		if err != nil {
			return Capture{}, err
		}
		var all strings.Builder
		for _, l := range pg.Lines {
			all.WriteString(l.Text + "\n")
		}
		for _, t := range pg.Tables {
			for _, r := range t.Rows {
				all.WriteString(strings.Join(r, "\t") + "\n")
			}
		}
		text = all.String()
		if why := OutOfScope(text); why != "" {
			s.audit(ctx, org, a.ID, "opsit.capture_refused", "capture", c.ID, map[string]any{"dept": in.Dept, "why": why})
			return Capture{}, invalid("Esta foto parece un documento de personas (nómina, datos médicos o de identidad), no de operaciones. No se guardó nada. Si lo necesitas, hazlo en RR. HH.")
		}
		c.Header, c.Rows = tableOf(pg)
		for _, l := range pg.Lines {
			if len(c.Lines) < 60 {
				c.Lines = append(c.Lines, clean(l.Text, 300))
			}
		}
	} else {
		text = clean(in.Text, 4000)
		if text == "" {
			return Capture{}, invalid("Toma una foto o dicta el aviso.")
		}
		if why := OutOfScope(text); why != "" {
			return Capture{}, invalid("Ese texto trae datos de personas (nómina, médicos o de identidad). No se guardó nada.")
		}
		c.Lines = nonEmptyLines(text)
	}
	switch in.Kind {
	case CapCount, CapDelivery:
		if len(c.Rows) == 0 {
			c.Warnings = append(c.Warnings, "no_table")
		} else if in.Kind == CapCount && !hasNumericColumn(c.Rows) {
			c.Warnings = append(c.Warnings, "not_a_count_sheet")
		}
		c.Flags = flagsOf(c.Header, c.Rows)
	case CapMaintenance:
		n := DraftNotice(strings.Join(c.Lines, ". "))
		c.Notice = &n
	}
	if err := s.put(ctx, org, KindCapture, c.ID, c.Dept, c.By, a.ID, c); err != nil {
		return Capture{}, err
	}
	s.audit(ctx, org, a.ID, "opsit.capture_drafted", "capture", c.ID, map[string]any{"dept": c.Dept, "kind": c.Kind, "rows": len(c.Rows), "flags": len(c.Flags)})
	return c, nil
}

func shiftOf(s string) string {
	if s == "day" || s == "night" {
		return s
	}
	return ""
}

func nonEmptyLines(t string) []string {
	out := []string{}
	for _, l := range strings.Split(t, "\n") {
		if l = clean(l, 300); l != "" && len(out) < 60 {
			out = append(out, l)
		}
	}
	return out
}

func (s *Service) read(ctx context.Context, in CaptureInput) (application.OCRPage, error) {
	if s.Reader == nil {
		return application.OCRPage{}, ErrNoReader
	}
	n, err := imagenorm.Normalize(in.Image, imagenorm.Options{})
	if err != nil {
		return application.OCRPage{}, invalid("No pude abrir la foto. Usa una foto normal (JPG o PNG) y vuelve a intentar.")
	}
	resp, err := s.Reader.OCR(ctx, application.OCRRequest{Locale: in.Locale, Images: []application.ImagePart{{Name: clean(in.Name, 80), Mime: n.Mime, Data: n.Data, Page: 1, Width: n.Width, Height: n.Height}}})
	if err != nil {
		return application.OCRPage{}, err
	}
	if len(resp.Pages) == 0 {
		return application.OCRPage{}, invalid("No pude leer nada en la foto. Toma otra con más luz y de frente.")
	}
	return resp.Pages[0], nil
}

// tableOf takes the biggest table of the page; with none it reads the lines as columns (tabs, bars, wide gaps).
func tableOf(pg application.OCRPage) (header []string, rows [][]string) {
	var best [][]string
	for _, t := range pg.Tables {
		if len(t.Rows) > len(best) {
			best = t.Rows
		}
	}
	if len(best) < 2 {
		best = nil
		for _, l := range pg.Lines {
			if cols := splitCols(l.Text); len(cols) >= 2 {
				best = append(best, cols)
			}
		}
	}
	if len(best) < 2 {
		return nil, nil
	}
	if len(best) > MaxCapRows+1 {
		best = best[:MaxCapRows+1]
	}
	width := 0
	for _, r := range best {
		width = max(width, len(r))
	}
	width = min(width, MaxCapCols)
	norm := func(r []string) []string {
		out := make([]string, width)
		for i := 0; i < width && i < len(r); i++ {
			out[i] = clean(r[i], 200)
		}
		return out
	}
	header = norm(best[0])
	for _, r := range best[1:] {
		rows = append(rows, norm(r))
	}
	return header, rows
}

var gapRe = regexp.MustCompile(`\t+|\s*\|\s*|\s{2,}|;`)

func splitCols(l string) []string {
	parts := gapRe.Split(strings.TrimSpace(l), -1)
	out := []string{}
	for _, p := range parts {
		if p = strings.TrimSpace(p); p != "" {
			out = append(out, p)
		}
	}
	return out
}

// Num reads a number as written on paper: «1,234.5», «1.234,5», «12,5», «3».
func Num(s string) (float64, bool) {
	s = strings.TrimSpace(strings.ReplaceAll(s, " ", ""))
	if s == "" {
		return 0, false
	}
	neg := strings.HasPrefix(s, "-") || strings.HasPrefix(s, "(") && strings.HasSuffix(s, ")")
	s = strings.Trim(s, "-+()")
	dot, com := strings.LastIndex(s, "."), strings.LastIndex(s, ",")
	switch {
	case dot >= 0 && com >= 0:
		if com > dot {
			s = strings.ReplaceAll(strings.ReplaceAll(s, ".", ""), ",", ".")
		} else {
			s = strings.ReplaceAll(s, ",", "")
		}
	case com >= 0:
		if len(s)-com-1 == 3 && strings.Count(s, ",") >= 1 && com > 0 && len(s) > 4 {
			s = strings.ReplaceAll(s, ",", "")
		} else {
			s = strings.ReplaceAll(s, ",", ".")
		}
	}
	v, err := strconv.ParseFloat(s, 64)
	if err != nil || math.IsNaN(v) || math.IsInf(v, 0) {
		return 0, false
	}
	if neg {
		v = -v
	}
	return v, true
}

func numericCols(rows [][]string) map[int]bool {
	out := map[int]bool{}
	if len(rows) == 0 {
		return out
	}
	for c := 0; c < len(rows[0]); c++ {
		n, num := 0, 0
		for _, r := range rows {
			if c < len(r) && strings.TrimSpace(r[c]) != "" {
				n++
				if _, ok := Num(r[c]); ok {
					num++
				}
			}
		}
		if n >= 2 && float64(num)/float64(n) >= 0.7 {
			out[c] = true
		}
	}
	return out
}

func hasNumericColumn(rows [][]string) bool { return len(numericCols(rows)) > 0 }

// flagsOf marks what a person must look at: empty cells in a row that has others, cells with marks of doubt, and
// non-numbers in a column that is numeric.
func flagsOf(header []string, rows [][]string) []CellFlag {
	flags := []CellFlag{}
	num := numericCols(rows)
	for i, r := range rows {
		filled := 0
		for _, c := range r {
			if strings.TrimSpace(c) != "" {
				filled++
			}
		}
		for j, c := range r {
			v := strings.TrimSpace(c)
			switch {
			case v == "" && filled > 0 && filled < len(r) && j < len(header):
				flags = append(flags, CellFlag{i, j, "empty"})
			case strings.ContainsAny(v, "?¿�") || v == "-" && num[j]:
				flags = append(flags, CellFlag{i, j, "unclear"})
			case v != "" && num[j]:
				if _, ok := Num(v); !ok {
					flags = append(flags, CellFlag{i, j, "not_number"})
				}
			}
		}
	}
	return flags
}

// ---- review and confirmation ----

func (s *Service) capFor(ctx context.Context, org string, a Actor, id string) (Capture, error) {
	c, ok, err := load[Capture](ctx, s, org, KindCapture, id)
	if err != nil {
		return c, err
	}
	if !ok || !(c.By == a.ID || a.manages(c.Dept)) {
		return Capture{}, notFound()
	}
	return c, nil
}

// Captures lists the drafts and confirmed captures: the person's own, or all of the department for its leaders.
func (s *Service) Captures(ctx context.Context, org string, a Actor, dept string) ([]Capture, error) {
	all, err := loadAll[Capture](ctx, s, org, KindCapture)
	if err != nil {
		return nil, err
	}
	out := []Capture{}
	for i := len(all) - 1; i >= 0; i-- {
		c := all[i]
		if (dept == "" || c.Dept == dept) && c.Status != CapDiscarded && (c.By == a.ID || a.manages(c.Dept)) {
			out = append(out, c)
		}
	}
	return out, nil
}

// CaptureGet reads one.
func (s *Service) CaptureGet(ctx context.Context, org string, a Actor, id string) (Capture, error) {
	return s.capFor(ctx, org, a, id)
}

// ConfirmInput is the table as the person leaves it.
type ConfirmInput struct {
	Header []string   `json:"header"`
	Rows   [][]string `json:"rows"`
	// AckFlags: the person looked at the marked cells and they are right as they are.
	AckFlags bool `json:"ack_flags"`
	// AckWarning: the person says this is what they wanted even if it does not look like it.
	AckWarning bool         `json:"ack_warning"`
	Notice     *MaintNotice `json:"notice"`
}

// Confirm is the step that makes a draft usable. Only the person who took the photo confirms their own capture.
func (s *Service) Confirm(ctx context.Context, org string, a Actor, id string, in ConfirmInput) (Capture, error) {
	c, err := s.capFor(ctx, org, a, id)
	if err != nil {
		return c, err
	}
	if c.By != a.ID {
		return c, forbidden("Solo quien tomó la foto confirma lo que leyó.")
	}
	if c.Status != CapDraft {
		return c, invalid("Esto ya no es un borrador.")
	}
	if c.Kind == CapMaintenance {
		if in.Notice == nil || clean(in.Notice.Symptom, 600) == "" {
			return c, invalid("Revisa el aviso y escribe el síntoma antes de confirmar.")
		}
		n := *in.Notice
		n.Equipment, n.Location, n.Symptom = clean(n.Equipment, 120), clean(n.Location, 120), clean(n.Symptom, 600)
		if n.Priority != "low" && n.Priority != "medium" && n.Priority != "high" {
			n.Priority = "medium"
		}
		c.Notice = &n
	} else {
		if len(in.Header) > MaxCapCols || len(in.Rows) > MaxCapRows {
			return c, invalid("La tabla es demasiado grande.")
		}
		hdr := make([]string, len(in.Header))
		for i, h := range in.Header {
			hdr[i] = clean(h, 120)
		}
		rows := make([][]string, 0, len(in.Rows))
		for _, r := range in.Rows {
			if len(r) > MaxCapCols {
				return c, invalid("La tabla es demasiado ancha.")
			}
			nr := make([]string, len(r))
			for i, v := range r {
				nr[i] = clean(v, 200)
			}
			rows = append(rows, nr)
		}
		if len(rows) == 0 {
			return c, invalid("No hay filas que confirmar.")
		}
		if why := OutOfScope(strings.Join(hdr, " ") + " " + flat(rows)); why != "" {
			return c, invalid("La tabla trae datos de personas (nómina, médicos o de identidad). No se confirma.")
		}
		flags := flagsOf(hdr, rows)
		if len(flags) > 0 && !in.AckFlags {
			return c, invalid("Hay %d celda(s) por revisar. Corrígelas, o confirma que están bien así.", len(flags))
		}
		if len(c.Warnings) > 0 && !in.AckWarning {
			return c, invalid("La foto no se parece a lo que pediste. Si es lo correcto, confírmalo expresamente.")
		}
		c.Edited = !sameTable(c.Header, c.Rows, hdr, rows)
		c.Header, c.Rows, c.Flags = hdr, rows, flags
	}
	now := s.now()
	c.Status, c.ConfirmedBy, c.ConfirmedAt = CapConfirmed, a.ID, &now
	if err := s.put(ctx, org, KindCapture, c.ID, c.Dept, c.By, a.ID, c); err != nil {
		return c, err
	}
	s.audit(ctx, org, a.ID, "opsit.capture_confirmed", "capture", c.ID, map[string]any{"dept": c.Dept, "kind": c.Kind, "edited": c.Edited, "rows": len(c.Rows)})
	return c, nil
}

func flat(rows [][]string) string {
	var b strings.Builder
	for _, r := range rows {
		b.WriteString(strings.Join(r, " "))
		b.WriteByte('\n')
	}
	return b.String()
}

func sameTable(h1 []string, r1 [][]string, h2 []string, r2 [][]string) bool {
	if strings.Join(h1, "\x00") != strings.Join(h2, "\x00") || len(r1) != len(r2) {
		return false
	}
	for i := range r1 {
		if strings.Join(r1[i], "\x00") != strings.Join(r2[i], "\x00") {
			return false
		}
	}
	return true
}

// Discard throws a draft away.
func (s *Service) Discard(ctx context.Context, org string, a Actor, id string) error {
	c, err := s.capFor(ctx, org, a, id)
	if err != nil {
		return err
	}
	if c.By != a.ID {
		return forbidden("Solo quien tomó la foto la descarta.")
	}
	if c.Status == CapConfirmed {
		return invalid("Lo confirmado no se descarta.")
	}
	return s.Store.Delete(ctx, org, KindCapture, id)
}

// usable is what the rest of the platform may read of a capture: confirmed ones only.
func usable(c Capture) bool { return c.Status == CapConfirmed }

// ExportCSV gives a confirmed table as CSV (cells that a spreadsheet could read as a formula are neutralised).
func (s *Service) ExportCSV(ctx context.Context, org string, a Actor, id string) ([]byte, error) {
	c, err := s.capFor(ctx, org, a, id)
	if err != nil {
		return nil, err
	}
	if !usable(c) {
		return nil, invalid("Primero confirma la tabla: lo que no está confirmado no se exporta.")
	}
	var buf bytes.Buffer
	w := csv.NewWriter(&buf)
	h := make([]string, len(c.Header))
	for i, v := range c.Header {
		h[i] = csvSafe(v)
	}
	_ = w.Write(h)
	for _, r := range c.Rows {
		row := make([]string, len(r))
		for i, v := range r {
			row[i] = csvSafe(v)
		}
		_ = w.Write(row)
	}
	w.Flush()
	s.audit(ctx, org, a.ID, "opsit.capture_exported", "capture", c.ID, map[string]any{"rows": len(c.Rows)})
	return buf.Bytes(), w.Error()
}

// ---- maintenance notice from voice or photo ----

var (
	equipRe  = regexp.MustCompile(`(?i)\b(bomba|motor|compresor|banda|transportador|montacargas|caldera|extractor|ventilador|v[aá]lvula|tablero|generador|grúa|grua|prensa|torno|molino|horno|chiller|elevador|port[oó]n|pump|motor|conveyor|forklift|boiler|fan|valve|compressor)\s*(?:n[oº°.]*\s*)?([A-Za-z]{0,3}-?\d{1,4}[A-Za-z]?)?`)
	locRe    = regexp.MustCompile(`(?i)\b(?:en|del|de la|in|at)\s+((?:el |la |los |las |the )?(?:almac[eé]n|nave|[aá]rea|l[ií]nea|planta|andén|anden|turno|pasillo|bodega|sala|piso|warehouse|line|area|dock|plant)\s*[A-Za-z0-9-]*)`)
	hazardRe = regexp.MustCompile(`(?i)\b(humo|fuego|incendio|chispa|chispas|descarga|electrocut|fuga de gas|gas|qu[ií]mico|derrame|atrapad|explosi|amoniaco|smoke|fire|spark|gas leak|spill|trapped|explosion)\b`)
	highRe   = regexp.MustCompile(`(?i)\b(paro|parado|detenid|no arranca|no enciende|se detuvo|urgente|l[ií]nea parada|fuga|gotea mucho|stopped|down|won't start|urgent|leak)\b`)
	lowRe    = regexp.MustCompile(`(?i)\b(ruido leve|cosm[eé]tic|cuando puedan|sin prisa|minor|cosmetic|when possible)\b`)
)

// DraftNotice structures a free sentence («la bomba 3 vibra y gotea en el almacén B») into a maintenance notice draft.
// It only organises what was said and asks for what is missing: it never decides that work is safe to do, and a hazard
// word makes the draft tell the person to call safety first.
func DraftNotice(text string) MaintNotice {
	text = clean(text, 1500)
	n := MaintNotice{Priority: "medium", Questions: []string{}}
	if m := equipRe.FindStringSubmatch(text); m != nil {
		n.Equipment = strings.TrimSpace(m[1] + " " + m[2])
	}
	if m := locRe.FindStringSubmatch(text); m != nil {
		n.Location = strings.TrimSpace(m[1])
	}
	n.Symptom = text
	switch {
	case hazardRe.MatchString(text):
		n.Safety, n.Priority = true, "high"
	case highRe.MatchString(text):
		n.Priority = "high"
	case lowRe.MatchString(text):
		n.Priority = "low"
	}
	if n.Equipment == "" {
		n.Questions = append(n.Questions, "equipment")
	}
	if n.Location == "" {
		n.Questions = append(n.Questions, "location")
	}
	if len([]rune(text)) < 25 {
		n.Questions = append(n.Questions, "symptom_detail")
	}
	return n
}

// ---- reconciliation of a count ----

// ReconcileOptions bound what counts as a difference.
type ReconcileOptions struct {
	TolerancePct float64 `json:"tolerance_pct"` // 2 = a difference up to 2 % of the system quantity is fine
	ToleranceAbs float64 `json:"tolerance_abs"`
}

// DiffLine is one row of the reconciliation.
type DiffLine struct {
	Row     int     `json:"row"`
	Item    string  `json:"item"`
	Zone    string  `json:"zone,omitempty"`
	System  float64 `json:"system"`
	Counted float64 `json:"counted"`
	Diff    float64 `json:"diff"`
	Pct     float64 `json:"pct"`
	Outside bool    `json:"outside"`
	Reason  string  `json:"reason,omitempty"` // negative | duplicate | outlier
}

// Reconciliation is the result: it only shows differences. It never adjusts anything.
type Reconciliation struct {
	Lines     []DiffLine `json:"lines"`
	Compared  int        `json:"compared"`
	Outside   int        `json:"outside"`
	Accuracy  float64    `json:"accuracy"` // lines inside the tolerance / lines compared
	Skipped   []string   `json:"skipped,omitempty"`
	Anomalies []string   `json:"anomalies,omitempty"`
	Note      string     `json:"note"` // always: «no se ajustó nada»
}

var (
	itemAl  = []string{"sku", "codigo", "código", "articulo", "artículo", "material", "item", "producto", "descripcion", "descripción", "parte"}
	sysAl   = []string{"sistema", "system", "teorico", "teórico", "libros", "existencia", "stock", "cantidad sistema", "qty sistema", "saldo"}
	countAl = []string{"contado", "conteo", "fisico", "físico", "counted", "real", "cantidad contada", "count", "physical"}
	zoneAl  = []string{"zona", "ubicacion", "ubicación", "location", "area", "área", "pasillo", "rack", "bin"}
)

func findCol(header []string, aliases []string) int {
	for i, h := range header {
		hk := key(h)
		for _, a := range aliases {
			if hk == key(a) || strings.Contains(hk, key(a)) && len(key(a)) >= 4 {
				return i
			}
		}
	}
	return -1
}

// Reconcile compares the system quantity with the counted one on a CONFIRMED count sheet. It never writes inventory.
func Reconcile(header []string, rows [][]string, o ReconcileOptions) (Reconciliation, error) {
	if o.TolerancePct < 0 || o.ToleranceAbs < 0 || o.TolerancePct > 100 {
		return Reconciliation{}, invalid("La tolerancia no es válida.")
	}
	ci, si, ki, zi := findCol(header, itemAl), findCol(header, sysAl), findCol(header, countAl), findCol(header, zoneAl)
	if si < 0 || ki < 0 {
		return Reconciliation{}, invalid("No encuentro las columnas de cantidad en el sistema y cantidad contada. Revisa los encabezados de la tabla.")
	}
	rec := Reconciliation{Lines: []DiffLine{}, Skipped: []string{}, Anomalies: []string{}, Note: "no_adjustment"}
	seen := map[string]int{}
	inside := 0
	for i, r := range rows {
		get := func(c int) string {
			if c >= 0 && c < len(r) {
				return strings.TrimSpace(r[c])
			}
			return ""
		}
		sys, ok1 := Num(get(si))
		cnt, ok2 := Num(get(ki))
		item := get(ci)
		if !ok1 || !ok2 {
			rec.Skipped = append(rec.Skipped, itoa(i+1))
			continue
		}
		l := DiffLine{Row: i + 1, Item: item, Zone: get(zi), System: sys, Counted: cnt, Diff: cnt - sys}
		if sys != 0 {
			l.Pct = math.Abs(l.Diff) / math.Abs(sys) * 100
		} else if l.Diff != 0 {
			l.Pct = 100
		}
		tol := math.Max(o.ToleranceAbs, math.Abs(sys)*o.TolerancePct/100)
		l.Outside = math.Abs(l.Diff) > tol
		if cnt < 0 || sys < 0 {
			l.Reason, l.Outside = "negative", true
		}
		if item != "" {
			if prev, dup := seen[key(item)+"|"+key(l.Zone)]; dup {
				l.Reason, l.Outside = "duplicate", true
				rec.Anomalies = append(rec.Anomalies, "duplicate:"+item+":"+itoa(prev)+","+itoa(i+1))
			}
			seen[key(item)+"|"+key(l.Zone)] = i + 1
		}
		rec.Lines = append(rec.Lines, l)
		rec.Compared++
		if l.Outside {
			rec.Outside++
		} else {
			inside++
		}
	}
	if rec.Compared > 0 {
		rec.Accuracy = float64(inside) / float64(rec.Compared)
	}
	// an outlier: a difference far above the typical one (median of the absolute differences of the lines outside the tolerance)
	var abs []float64
	for _, l := range rec.Lines {
		if l.Outside {
			abs = append(abs, math.Abs(l.Diff))
		}
	}
	if len(abs) >= 4 {
		sort.Float64s(abs)
		med := abs[len(abs)/2]
		for i := range rec.Lines {
			if rec.Lines[i].Outside && med > 0 && math.Abs(rec.Lines[i].Diff) > 5*med && rec.Lines[i].Reason == "" {
				rec.Lines[i].Reason = "outlier"
				rec.Anomalies = append(rec.Anomalies, "outlier:"+rec.Lines[i].Item)
			}
		}
	}
	// a one-sided pattern: every difference outside the tolerance goes the same way (missing or surplus), a sign of a
	// process problem more than of misses
	pos, neg := 0, 0
	for _, l := range rec.Lines {
		if l.Outside && l.Diff > 0 {
			pos++
		} else if l.Outside && l.Diff < 0 {
			neg++
		}
	}
	if pos+neg >= 4 && (pos == 0 || neg == 0) {
		rec.Anomalies = append(rec.Anomalies, "one_sided")
	}
	return rec, nil
}

func itoa(n int) string { return strconv.Itoa(n) }

// ReconcileCapture reconciles a confirmed count sheet. Unconfirmed drafts are refused.
func (s *Service) ReconcileCapture(ctx context.Context, org string, a Actor, id string, o ReconcileOptions) (Reconciliation, error) {
	c, err := s.capFor(ctx, org, a, id)
	if err != nil {
		return Reconciliation{}, err
	}
	if !usable(c) || c.Kind != CapCount {
		return Reconciliation{}, invalid("Solo se concilia una hoja de conteo ya confirmada.")
	}
	rec, err := Reconcile(c.Header, c.Rows, o)
	if err == nil {
		s.audit(ctx, org, a.ID, "opsit.count_reconciled", "capture", c.ID, map[string]any{"compared": rec.Compared, "outside": rec.Outside})
	}
	return rec, err
}

// Pattern is a zone or a shift whose differences stand out across the confirmed counts of a department.
type Pattern struct {
	Kind  string  `json:"kind"` // zone | shift
	Value string  `json:"value"`
	Rate  float64 `json:"rate"` // share of lines outside the tolerance
	Base  float64 `json:"base"` // the same share for the whole department
	Lines int     `json:"lines"`
}

// Patterns looks across the confirmed counts of a department for zones and shifts whose differences are at least twice
// the usual. For the leader: it is about places and moments, never about people.
func (s *Service) Patterns(ctx context.Context, org string, a Actor, dept string, o ReconcileOptions) ([]Pattern, error) {
	if !a.manages(dept) {
		return nil, forbidden("Los patrones de conteo los ve el líder del departamento.")
	}
	all, err := loadAll[Capture](ctx, s, org, KindCapture)
	if err != nil {
		return nil, err
	}
	type tally struct{ n, out int }
	zones, shifts := map[string]*tally{}, map[string]*tally{}
	tot := tally{}
	bump := func(m map[string]*tally, k string, out bool) {
		if k == "" {
			return
		}
		t := m[k]
		if t == nil {
			t = &tally{}
			m[k] = t
		}
		t.n++
		if out {
			t.out++
		}
	}
	for _, c := range all {
		if c.Dept != dept || !usable(c) || c.Kind != CapCount {
			continue
		}
		rec, err := Reconcile(c.Header, c.Rows, o)
		if err != nil {
			continue
		}
		for _, l := range rec.Lines {
			tot.n++
			if l.Outside {
				tot.out++
			}
			bump(zones, key(l.Zone), l.Outside)
			bump(shifts, c.Shift, l.Outside)
		}
	}
	out := []Pattern{}
	if tot.n == 0 {
		return out, nil
	}
	base := float64(tot.out) / float64(tot.n)
	add := func(kind string, m map[string]*tally) {
		for k, t := range m {
			rate := float64(t.out) / float64(t.n)
			if t.n >= 5 && rate >= 0.2 && rate >= 2*base {
				out = append(out, Pattern{Kind: kind, Value: k, Rate: rate, Base: base, Lines: t.n})
			}
		}
	}
	add("zone", zones)
	add("shift", shifts)
	sort.Slice(out, func(i, j int) bool { return out[i].Rate > out[j].Rate })
	return out, nil
}
