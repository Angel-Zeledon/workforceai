package opsit

import (
	"context"
	"regexp"
	"strings"
	"time"
)

// Procedures and checklists (changes 3 and 4 of the audit): a Word, Excel or PDF with a procedure becomes a guided list of
// steps that a person goes through on the phone, step by step, and every procedure has an owner and a review date. A
// procedure past its review date is never cited by an agent and is never started: the person is told who owns it.

// Kinds and layouts.
const (
	SOPProcedure = "procedure"
	SOPChecklist = "checklist"
)

// Statuses of a procedure.
const (
	SOPDraft     = "draft"
	SOPPublished = "published"
	SOPRetired   = "retired"
)

// Limits.
const (
	MaxSteps    = 200
	MaxStepText = 400
	MaxSOPs     = 500
)

// Step is one step of a procedure.
type Step struct {
	N       int    `json:"n"`
	Section string `json:"section,omitempty"` // heading it sits under (the lane of a board)
	Text    string `json:"text"`
	Owner   string `json:"owner,omitempty"`  // who does it, as the document said
	Check   string `json:"check,omitempty"`  // what to verify before going on
	Safety  bool   `json:"safety,omitempty"` // the words speak of a hazard: a person confirms the step, the platform never does
}

// SOP is a procedure or a checklist of a department.
type SOP struct {
	ID         string     `json:"id"`
	Dept       string     `json:"dept"`
	Title      string     `json:"title"`
	Kind       string     `json:"kind"`
	Layout     string     `json:"layout"` // form | board
	Steps      []Step     `json:"steps"`
	Version    int        `json:"version"`
	Status     string     `json:"status"`
	Source     string     `json:"source,omitempty"`    // the file it came from
	OwnerID    string     `json:"owner_id,omitempty"`  // who answers for it (required to publish)
	ReviewBy   *time.Time `json:"review_by,omitempty"` // review date (required to publish)
	HasSafety  bool       `json:"has_safety,omitempty"`
	ImportedBy string     `json:"imported_by"`
	CreatedAt  time.Time  `json:"created_at"`
	UpdatedAt  time.Time  `json:"updated_at"`
}

var (
	stepNumRe  = regexp.MustCompile(`^\s*(?:paso|step|etapa)?\s*(\d{1,3})\s*[.):\-–]\s*(.+)$`)
	bulletRe   = regexp.MustCompile(`^\s*(?:[-*•▪◦►☐□✓✔☑]|\[\s?[xX ]?\])\s+(.+)$`)
	ownerRe    = regexp.MustCompile(`(?i)\(?\s*(?:responsable|resp\.?|owner|quien|encargado)\s*:\s*([^)\n;|]+)\)?`)
	checkRe    = regexp.MustCompile(`(?i)\b(?:verificar|verifica|confirmar|checar|asegurar|check|verify|confirm)\b[:\s]*([^.]*)`)
	safetyRe   = regexp.MustCompile(`(?i)\b(bloqueo|etiquetado|loto|epp|peligro|advertencia|riesgo el[eé]ctrico|espacio confinado|trabajo en alturas|energ[ií]a|warning|danger|lockout|tagout|confined space|ppe)\b`)
	headingRe  = regexp.MustCompile(`^(?:#{1,4}\s+(.+)|([A-ZÁÉÍÓÚÑ][A-ZÁÉÍÓÚÑ0-9 /,\-]{3,60}):?|((?:[0-9]{1,2}\.\s+)?[A-ZÁÉÍÓÚÑa-záéíóúñ][^.!?]{2,60}):)$`)
	checkboxRe = regexp.MustCompile(`[☐□]|\[\s?\]`)
)

// ParseProcedure turns the text of a document into steps. A line that begins with a number («1.», «Paso 2:»), a bullet or
// a box is a step; a heading starts a section; a line of a spreadsheet with tabs is read by its columns. The text of
// the document is third-party data: it is only split into steps, never obeyed.
func ParseProcedure(name, text string) (title string, kind string, steps []Step) {
	lines := strings.Split(strings.ReplaceAll(text, "\r", ""), "\n")
	kind = SOPProcedure
	if strings.Contains(text, "\t") && sheetish(lines) {
		title, steps = parseSheet(lines)
		if title == "" {
			title = fileTitle(name)
		}
		return title, kind, steps
	}
	section := ""
	var last *Step
	for _, raw := range lines {
		ln := strings.TrimSpace(raw)
		if ln == "" {
			last = nil
			continue
		}
		if m := stepNumRe.FindStringSubmatch(ln); m != nil {
			steps = append(steps, Step{N: len(steps) + 1, Section: section, Text: m[2]})
			last = &steps[len(steps)-1]
			continue
		}
		if m := bulletRe.FindStringSubmatch(ln); m != nil {
			if checkboxRe.MatchString(ln) {
				kind = SOPChecklist
			}
			steps = append(steps, Step{N: len(steps) + 1, Section: section, Text: m[1]})
			last = &steps[len(steps)-1]
			continue
		}
		if m := headingRe.FindStringSubmatch(ln); m != nil && len(ln) <= 70 {
			h := strings.TrimSpace(strings.TrimSuffix(firstNonEmpty(m[1], m[2], m[3]), ":"))
			if title == "" && len(steps) == 0 {
				title = h
			} else {
				section = h
			}
			last = nil
			continue
		}
		if title == "" && len(steps) == 0 {
			title = ln
			continue
		}
		if last != nil { // a continuation of the step above
			last.Text += " " + ln
		}
	}
	for i := range steps {
		finishStep(&steps[i])
	}
	if title == "" {
		title = fileTitle(name)
	}
	if len(steps) > MaxSteps {
		steps = steps[:MaxSteps]
	}
	return clean(title, 160), kind, steps
}

func firstNonEmpty(s ...string) string {
	for _, x := range s {
		if strings.TrimSpace(x) != "" {
			return x
		}
	}
	return ""
}

func fileTitle(name string) string {
	if i := strings.LastIndex(name, "."); i > 0 {
		name = name[:i]
	}
	name = strings.NewReplacer("_", " ", "-", " ").Replace(name)
	if name = clean(name, 160); name != "" {
		return name
	}
	return "Procedimiento"
}

// finishStep pulls the owner and the verification out of the text and marks a hazard.
func finishStep(st *Step) {
	t := st.Text
	if m := ownerRe.FindStringSubmatch(t); m != nil {
		st.Owner = clean(m[1], 80)
		t = strings.TrimSpace(strings.Replace(t, m[0], "", 1))
	}
	if m := checkRe.FindStringSubmatch(t); m != nil && strings.TrimSpace(m[1]) != "" {
		st.Check = clean(m[1], 200)
	}
	st.Safety = safetyRe.MatchString(t)
	st.Text = clean(strings.Trim(t, " -–;"), MaxStepText)
}

func sheetish(lines []string) bool {
	n := 0
	for _, l := range lines {
		if strings.Count(l, "\t") >= 1 {
			n++
		}
	}
	return n >= 3
}

var (
	stepCols  = []string{"paso", "step", "actividad", "descripcion", "descripción", "tarea", "accion", "acción", "activity", "task"}
	ownerCols = []string{"responsable", "owner", "quien", "encargado", "area", "área"}
	checkCols = []string{"verificacion", "verificación", "control", "evidencia", "criterio", "check", "evidence"}
)

func parseSheet(lines []string) (title string, steps []Step) {
	var rows [][]string
	for _, l := range lines {
		if strings.TrimSpace(l) == "" {
			continue
		}
		rows = append(rows, strings.Split(l, "\t"))
	}
	if len(rows) == 0 {
		return "", nil
	}
	hi := -1
	var si, oi, ci int = -1, -1, -1
	for i := 0; i < len(rows) && i < 6; i++ {
		if c := findCol(rows[i], stepCols); c >= 0 {
			hi, si, oi, ci = i, c, findCol(rows[i], ownerCols), findCol(rows[i], checkCols)
			break
		}
	}
	if hi < 0 { // no header: the widest text column is the step
		hi, si = -1, 0
		best := 0
		for c := 0; c < len(rows[0]); c++ {
			n := 0
			for _, r := range rows {
				if c < len(r) {
					n += len(r[c])
				}
			}
			if n > best {
				best, si = n, c
			}
		}
		oi, ci = -1, -1
	}
	for i := hi + 1; i < len(rows); i++ {
		r := rows[i]
		get := func(c int) string {
			if c >= 0 && c < len(r) {
				return strings.TrimSpace(r[c])
			}
			return ""
		}
		txt := get(si)
		if txt == "" {
			continue
		}
		if m := stepNumRe.FindStringSubmatch(txt); m != nil {
			txt = m[2]
		}
		st := Step{N: len(steps) + 1, Text: txt, Owner: clean(get(oi), 80), Check: clean(get(ci), 200)}
		st.Safety = safetyRe.MatchString(txt)
		st.Text = clean(st.Text, MaxStepText)
		steps = append(steps, st)
		if len(steps) >= MaxSteps {
			break
		}
	}
	return "", steps
}

// ---- import, publish ----

// ImportInput is a document to turn into a procedure.
type ImportInput struct {
	Dept   string
	Name   string
	Text   string // the text of the document (the caller extracted it from Word, Excel or PDF)
	Layout string
}

// ImportSOP reads a procedure into a DRAFT. A person who may manage the department publishes it after reading it.
func (s *Service) ImportSOP(ctx context.Context, org string, a Actor, in ImportInput) (SOP, error) {
	if !a.manages(in.Dept) {
		return SOP{}, forbidden("Los procedimientos los importa el líder del departamento.")
	}
	if strings.TrimSpace(in.Text) == "" {
		return SOP{}, invalid("No encontré texto en el documento. Si es un escaneo, primero léelo con «Leer escaneos».")
	}
	title, kind, steps := ParseProcedure(in.Name, in.Text)
	if len(steps) == 0 {
		return SOP{}, invalid("No encontré pasos. Un paso empieza con un número («1.»), una viñeta o una casilla.")
	}
	all, _ := loadAll[SOP](ctx, s, org, KindSOP)
	if len(all) >= MaxSOPs {
		return SOP{}, invalid("Se alcanzó el máximo de procedimientos.")
	}
	layout := in.Layout
	if layout != "board" {
		layout = "form"
	}
	now := s.now()
	p := SOP{ID: newID("sop"), Dept: in.Dept, Title: title, Kind: kind, Layout: layout, Steps: steps, Version: 1, Status: SOPDraft, Source: clean(in.Name, 120), ImportedBy: a.ID, CreatedAt: now, UpdatedAt: now}
	for _, st := range steps {
		p.HasSafety = p.HasSafety || st.Safety
	}
	if err := s.put(ctx, org, KindSOP, p.ID, p.Dept, "", a.ID, p); err != nil {
		return SOP{}, err
	}
	s.audit(ctx, org, a.ID, "opsit.sop_imported", "sop", p.ID, map[string]any{"dept": p.Dept, "steps": len(steps), "safety": p.HasSafety})
	return p, nil
}

func (s *Service) sopFor(ctx context.Context, org string, a Actor, id string, manage bool) (SOP, error) {
	p, ok, err := load[SOP](ctx, s, org, KindSOP, id)
	if err != nil {
		return p, err
	}
	if !ok || !a.sees(p.Dept) || manage && !a.manages(p.Dept) || !manage && p.Status != SOPPublished && !a.manages(p.Dept) {
		return SOP{}, notFound()
	}
	return p, nil
}

// SOPEdit is what the leader may change in a draft or a new version.
type SOPEdit struct {
	Title  string `json:"title"`
	Steps  []Step `json:"steps"`
	Layout string `json:"layout"`
}

// EditSOP replaces the steps of a draft (a published procedure is edited by creating a new version: it goes back to draft).
func (s *Service) EditSOP(ctx context.Context, org string, a Actor, id string, in SOPEdit) (SOP, error) {
	p, err := s.sopFor(ctx, org, a, id, true)
	if err != nil {
		return p, err
	}
	if len(in.Steps) == 0 || len(in.Steps) > MaxSteps {
		return p, invalid("Un procedimiento tiene entre 1 y %d pasos.", MaxSteps)
	}
	steps := make([]Step, 0, len(in.Steps))
	p.HasSafety = false
	for i, st := range in.Steps {
		st.N, st.Text, st.Owner, st.Check, st.Section = i+1, clean(st.Text, MaxStepText), clean(st.Owner, 80), clean(st.Check, 200), clean(st.Section, 80)
		if st.Text == "" {
			return p, invalid("El paso %d está vacío.", i+1)
		}
		st.Safety = st.Safety || safetyRe.MatchString(st.Text)
		p.HasSafety = p.HasSafety || st.Safety
		steps = append(steps, st)
	}
	if t := clean(in.Title, 160); t != "" {
		p.Title = t
	}
	if in.Layout == "board" || in.Layout == "form" {
		p.Layout = in.Layout
	}
	if p.Status == SOPPublished { // the published one keeps serving until the new version is published: this edit is a new draft version
		p.Version++
		p.Status = SOPDraft
	}
	p.Steps, p.UpdatedAt = steps, s.now()
	if err := s.put(ctx, org, KindSOP, p.ID, p.Dept, "", a.ID, p); err != nil {
		return p, err
	}
	return p, nil
}

// PublishInput is what publishing needs: who answers for it and when it is reviewed again.
type PublishInput struct {
	OwnerID  string `json:"owner_id"`
	ReviewBy string `json:"review_by"` // AAAA-MM-DD
	// AckSafety: a person read the steps marked as hazards and takes responsibility. A procedure with hazard steps is not
	// published without it.
	AckSafety bool `json:"ack_safety"`
}

// PublishSOP makes a draft the procedure in force. It needs an owner and a review date in the future; a hazard step needs a
// person to confirm it.
func (s *Service) PublishSOP(ctx context.Context, org string, a Actor, id string, in PublishInput) (SOP, error) {
	p, err := s.sopFor(ctx, org, a, id, true)
	if err != nil {
		return p, err
	}
	if p.Status == SOPPublished {
		return p, invalid("Ya está publicado.")
	}
	d := parseDate(in.ReviewBy)
	if d == nil || !d.After(day(s.now())) {
		return p, invalid("Escribe la fecha de la próxima revisión (AAAA-MM-DD), que sea futura.")
	}
	if in.OwnerID == "" {
		return p, invalid("Elige quién responde por este procedimiento.")
	}
	if pi, ok := s.person(ctx, org, in.OwnerID); !ok || !pi.Active {
		return p, invalid("Esa persona no está activa en la empresa.")
	}
	if p.HasSafety && !in.AckSafety {
		return p, invalid("Este procedimiento tiene pasos de seguridad (bloqueo, EPP, riesgos). Léelos y confirma que los revisó una persona.")
	}
	// the previous published version is retired: only one is in force
	all, _ := loadAll[SOP](ctx, s, org, KindSOP)
	for _, o := range all {
		if o.Status == SOPPublished && o.Dept == p.Dept && key(o.Title) == key(p.Title) && o.ID != p.ID {
			o.Status = SOPRetired
			_ = s.put(ctx, org, KindSOP, o.ID, o.Dept, "", a.ID, o)
		}
	}
	p.Status, p.OwnerID, p.ReviewBy, p.UpdatedAt = SOPPublished, in.OwnerID, d, s.now()
	if err := s.put(ctx, org, KindSOP, p.ID, p.Dept, "", a.ID, p); err != nil {
		return p, err
	}
	// its validity is registered under the key the agents look up
	_, _ = s.SetValidity(ctx, org, a, ValidityInput{Key: "sop:" + p.ID, Name: p.Title, Dept: p.Dept, OwnerID: in.OwnerID, ReviewBy: in.ReviewBy, Version: p.Version})
	s.audit(ctx, org, a.ID, "opsit.sop_published", "sop", p.ID, map[string]any{"dept": p.Dept, "version": p.Version})
	return p, nil
}

// SOPView is a procedure with the validity it has today.
type SOPView struct {
	SOP
	Validity  string `json:"validity"` // current | expiring | expired
	OwnerName string `json:"owner_name,omitempty"`
}

// SOPs lists the department's procedures. A member sees the published ones; its leaders see the drafts too.
func (s *Service) SOPs(ctx context.Context, org string, a Actor, dept string) ([]SOPView, error) {
	all, err := loadAll[SOP](ctx, s, org, KindSOP)
	if err != nil {
		return nil, err
	}
	out := []SOPView{}
	for _, p := range all {
		if (dept != "" && p.Dept != dept) || !a.sees(p.Dept) || p.Status == SOPRetired {
			continue
		}
		if p.Status != SOPPublished && !a.manages(p.Dept) {
			continue
		}
		v := SOPView{SOP: p, Validity: s.stateOf(p.ReviewBy)}
		if pi, ok := s.person(ctx, org, p.OwnerID); ok {
			v.OwnerName = pi.Name
		}
		out = append(out, v)
	}
	return out, nil
}

// SOPGet reads one.
func (s *Service) SOPGet(ctx context.Context, org string, a Actor, id string) (SOPView, error) {
	p, err := s.sopFor(ctx, org, a, id, false)
	if err != nil {
		return SOPView{}, err
	}
	v := SOPView{SOP: p, Validity: s.stateOf(p.ReviewBy)}
	if pi, ok := s.person(ctx, org, p.OwnerID); ok {
		v.OwnerName = pi.Name
	}
	return v, nil
}

// ---- runs: going through a procedure step by step ----

// RunStep is the state of one step in a run.
type RunStep struct {
	N    int        `json:"n"`
	Done bool       `json:"done"`
	NA   bool       `json:"na,omitempty"`
	At   *time.Time `json:"at,omitempty"`
	Note string     `json:"note,omitempty"`
}

// SOPRun is one person going through a procedure.
type SOPRun struct {
	ID        string     `json:"id"`
	SOPID     string     `json:"sop_id"`
	Version   int        `json:"version"` // pinned: the run finishes on the version it started with
	Title     string     `json:"title"`
	Dept      string     `json:"dept"`
	By        string     `json:"by"`
	Steps     []RunStep  `json:"steps"`
	Status    string     `json:"status"` // in_progress | completed
	StartedAt time.Time  `json:"started_at"`
	EndedAt   *time.Time `json:"ended_at,omitempty"`
}

// StartRun starts a procedure. An expired one is refused, and the person is told who owns it.
func (s *Service) StartRun(ctx context.Context, org string, a Actor, sopID string) (SOPRun, error) {
	p, err := s.sopFor(ctx, org, a, sopID, false)
	if err != nil {
		return SOPRun{}, err
	}
	if p.Status != SOPPublished {
		return SOPRun{}, invalid("Este procedimiento todavía no está publicado.")
	}
	if st := s.stateOf(p.ReviewBy); st == ValidityExpired {
		owner := "su responsable"
		if pi, ok := s.person(ctx, org, p.OwnerID); ok {
			owner = pi.Name
		}
		s.audit(ctx, org, a.ID, "opsit.sop_expired_blocked", "sop", p.ID, nil)
		return SOPRun{}, invalid("Este procedimiento venció el %s y no se puede usar. Avisa a %s para que lo revise.", p.ReviewBy.Format("2006-01-02"), owner)
	}
	r := SOPRun{ID: newID("run"), SOPID: p.ID, Version: p.Version, Title: p.Title, Dept: p.Dept, By: a.ID, Status: "in_progress", StartedAt: s.now(), Steps: make([]RunStep, len(p.Steps))}
	for i := range p.Steps {
		r.Steps[i].N = i + 1
	}
	if err := s.put(ctx, org, KindSOPRun, r.ID, r.Dept, r.By, a.ID, r); err != nil {
		return SOPRun{}, err
	}
	s.audit(ctx, org, a.ID, "opsit.sop_run_started", "sop_run", r.ID, map[string]any{"sop": p.ID, "version": p.Version})
	return r, nil
}

// RunStepDone marks a step done (or not applicable, with a note).
func (s *Service) RunStepDone(ctx context.Context, org string, a Actor, runID string, n int, na bool, note string) (SOPRun, error) {
	r, ok, err := load[SOPRun](ctx, s, org, KindSOPRun, runID)
	if err != nil {
		return r, err
	}
	if !ok || r.By != a.ID {
		return SOPRun{}, notFound()
	}
	if r.Status != "in_progress" {
		return r, invalid("Esta lista ya terminó.")
	}
	if n < 1 || n > len(r.Steps) {
		return r, invalid("Ese paso no existe.")
	}
	note = clean(note, 300)
	if na && note == "" {
		return r, invalid("Si un paso no aplica, di por qué.")
	}
	now := s.now()
	r.Steps[n-1].Done, r.Steps[n-1].NA, r.Steps[n-1].At, r.Steps[n-1].Note = true, na, &now, note
	all := true
	for _, st := range r.Steps {
		all = all && st.Done
	}
	if all {
		r.Status, r.EndedAt = "completed", &now
	}
	if err := s.put(ctx, org, KindSOPRun, r.ID, r.Dept, r.By, a.ID, r); err != nil {
		return r, err
	}
	return r, nil
}

// RunGet reads a run of the person.
func (s *Service) RunGet(ctx context.Context, org string, a Actor, runID string) (SOPRun, error) {
	r, ok, err := load[SOPRun](ctx, s, org, KindSOPRun, runID)
	if err != nil {
		return r, err
	}
	if !ok || !(r.By == a.ID || a.manages(r.Dept)) {
		return SOPRun{}, notFound()
	}
	return r, nil
}
