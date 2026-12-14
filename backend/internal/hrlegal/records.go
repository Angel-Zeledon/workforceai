package hrlegal

import (
	"context"
	"fmt"
	"slices"
	"sort"
	"strings"
	"time"

	"aiworkforce/backend/internal/officedoc"
)

// Records of processing and DPIA per agent (C-11), rights requests (C-18), training calendar (C-17) and the offboarding
// checklist (C-10). Everything here is orientation for the DPO and HR: «revisa con tu asesor» the legal basis and the
// deadlines of each country.

func (s *Service) isDPO(a Actor, st Settings) bool {
	return s.isLegal(a, st) || slices.Contains(st.DPOs, a.ID)
}

// ---- records of processing ----

// Processing is one activity of the register, generated from an agent.
type Processing struct {
	AgentID     string     `json:"agent_id"`
	Name        string     `json:"name"`
	Dept        string     `json:"dept_id"`
	DeptName    string     `json:"dept_name"`
	Purpose     string     `json:"purpose"`
	Subjects    []string   `json:"subjects"`   // whose data
	Categories  []string   `json:"categories"` // data categories
	Recipients  []string   `json:"recipients"` // model providers and connected systems
	Retention   string     `json:"retention"`
	Transfers   string     `json:"transfers"`
	LegalBasis  string     `json:"legal_basis"` // typed by the DPO
	Fingerprint string     `json:"fingerprint"`
	Version     int        `json:"version"`
	SignedBy    string     `json:"signed_by,omitempty"`
	SignedAt    *time.Time `json:"signed_at,omitempty"`
	Stale       bool       `json:"stale"` // the agent changed after the signature
}

func processingOf(f AgentFacts) Processing {
	p := Processing{AgentID: f.ID, Name: f.Name, Dept: f.Dept, DeptName: f.DeptName, Purpose: f.Purpose, Retention: f.Retention, Transfers: f.Transfers,
		Fingerprint: f.Fingerprint(), Subjects: []string{}, Categories: labels(f.Data, dataLabels), Recipients: append(append([]string{}, f.Providers...), f.Systems...)}
	if slices.Contains(f.Data, "personal_employees") || slices.Contains(f.Data, "people_decisions") {
		p.Subjects = append(p.Subjects, "empleados y candidatos")
	}
	if slices.Contains(f.Data, "personal_customers") {
		p.Subjects = append(p.Subjects, "clientes y contactos")
	}
	if len(p.Subjects) == 0 {
		p.Subjects = []string{"sin datos personales declarados"}
	}
	return p
}

// RefreshRecords regenerates the register from the agents: a changed agent gets a new version and loses its signature.
func (s *Service) RefreshRecords(ctx context.Context, org string, a Actor) ([]Processing, error) {
	st, _ := s.Settings(ctx, org)
	if !s.isDPO(a, st) {
		return nil, forbidden("El registro de tratamientos lo mantienen Legal, cumplimiento o el DPO.")
	}
	if s.Facts == nil {
		return []Processing{}, nil
	}
	facts, err := s.Facts.AllFacts(ctx, org)
	if err != nil {
		return nil, err
	}
	out := []Processing{}
	for _, f := range facts {
		p := processingOf(f)
		old, ok, _ := load[Processing](ctx, s, org, KindProcessing, f.ID)
		switch {
		case !ok:
			p.Version = 1
		case old.Fingerprint == p.Fingerprint:
			p = old
		default:
			p.Version, p.LegalBasis = old.Version+1, old.LegalBasis
		}
		if ok && old.Fingerprint != p.Fingerprint {
			p.SignedBy, p.SignedAt = "", nil
		}
		if err := s.put(ctx, org, KindProcessing, f.ID, f.Dept, "", a.ID, p); err != nil {
			return nil, err
		}
		out = append(out, p)
	}
	sort.Slice(out, func(i, j int) bool { return out[i].Name < out[j].Name })
	return out, nil
}

// Records lists the register to the DPO.
func (s *Service) Records(ctx context.Context, org string, a Actor) ([]Processing, error) {
	st, _ := s.Settings(ctx, org)
	if !s.isDPO(a, st) {
		return nil, forbidden("El registro de tratamientos lo ve Legal, cumplimiento o el DPO.")
	}
	return loadAll[Processing](ctx, s, org, KindProcessing)
}

// SignRecord sets the legal basis and the DPO's signature of one activity.
func (s *Service) SignRecord(ctx context.Context, org string, a Actor, agentID, legalBasis string) (Processing, error) {
	st, _ := s.Settings(ctx, org)
	if !s.isDPO(a, st) {
		return Processing{}, forbidden("Solo el DPO, Legal o cumplimiento firman el registro.")
	}
	p, ok, err := load[Processing](ctx, s, org, KindProcessing, agentID)
	if err != nil || !ok {
		return p, notFound()
	}
	if strings.TrimSpace(legalBasis) == "" {
		return p, invalid("escribe la base jurídica del tratamiento (por ejemplo, ejecución del contrato o interés legítimo)")
	}
	now := s.now()
	p.LegalBasis, p.SignedBy, p.SignedAt = strings.TrimSpace(legalBasis), a.ID, &now
	if err := s.put(ctx, org, KindProcessing, agentID, p.Dept, "", a.ID, p); err != nil {
		return p, err
	}
	s.audit(ctx, org, a.ID, "hrlegal.ropa.sign", "agent", agentID, map[string]any{"version": p.Version})
	return p, nil
}

// RecordsDoc is the register as a spreadsheet (for the supervisory authority and the DPO).
func RecordsDoc(ps []Processing) officedoc.Doc {
	sh := officedoc.Sheet{Name: "Registro de tratamientos", Columns: []officedoc.Column{{Header: "Agente"}, {Header: "Departamento"}, {Header: "Finalidad"},
		{Header: "Personas afectadas"}, {Header: "Categorías de datos"}, {Header: "Destinatarios"}, {Header: "Conservación"}, {Header: "Transferencias"},
		{Header: "Base jurídica"}, {Header: "Versión"}, {Header: "Firma del DPO"}}}
	for _, p := range ps {
		sig := "Pendiente"
		if p.SignedAt != nil {
			sig = p.SignedBy + " " + p.SignedAt.Format("2006-01-02")
		}
		sh.Rows = append(sh.Rows, []any{p.Name, p.DeptName, p.Purpose, strings.Join(p.Subjects, "; "), strings.Join(p.Categories, "; "), strings.Join(p.Recipients, "; "),
			firstNonEmpty(p.Retention, "Política de la empresa"), firstNonEmpty(p.Transfers, "Sin registrar: revisar con el proveedor del modelo"), firstNonEmpty(p.LegalBasis, "Pendiente"), p.Version, sig})
	}
	if len(sh.Rows) == 0 {
		sh.Rows = [][]any{{"", "", "", "", "", "", "", "", "", "", ""}}
	}
	return officedoc.Doc{Title: "Registro de actividades de tratamiento", Sheets: []officedoc.Sheet{sh}}
}

// DPIA is the data protection impact assessment of one agent.
type DPIA struct {
	AgentID  string     `json:"agent_id"`
	Required bool       `json:"required"`
	Why      []string   `json:"why"`
	Risks    []string   `json:"risks"`
	Measures []string   `json:"measures"`
	Opinion  string     `json:"opinion"`
	SignedBy string     `json:"signed_by,omitempty"`
	SignedAt *time.Time `json:"signed_at,omitempty"`
	Version  int        `json:"version"`
	Pack     int        `json:"pack_version"` // the version of the transparency pack it links to
}

// DraftDPIA writes the first draft from the facts; the DPO edits and signs it.
func (s *Service) DraftDPIA(ctx context.Context, org string, a Actor, agentID string) (DPIA, error) {
	st, _ := s.Settings(ctx, org)
	if !s.isDPO(a, st) {
		return DPIA{}, forbidden("La evaluación de impacto la preparan Legal, cumplimiento o el DPO.")
	}
	if s.Facts == nil {
		return DPIA{}, invalid("no se pudo leer la ficha del agente")
	}
	f, ok, err := s.Facts.Facts(ctx, org, agentID)
	if err != nil || !ok {
		return DPIA{}, notFound()
	}
	d := DPIA{AgentID: agentID, Version: 1, Risks: []string{}, Measures: []string{}}
	if old, ok, _ := load[DPIA](ctx, s, org, KindDPIA, agentID); ok {
		d = old
		d.Version++
		d.SignedBy, d.SignedAt = "", nil
	}
	d.Why = []string{}
	if f.DecidesAboutPeople {
		d.Why = append(d.Why, "Toma parte en decisiones sobre personas (evaluación sistemática, RGPD art. 35(3)(a); sistema de alto riesgo del anexo III del Reglamento de IA).")
	}
	if slices.Contains(f.Data, "personal_employees") {
		d.Why = append(d.Why, "Trata datos de empleados, que están en una relación de desequilibrio con el empleador.")
	}
	if slices.Contains(f.Data, "financial") && slices.Contains(f.Data, "personal_customers") {
		d.Why = append(d.Why, "Combina datos personales de clientes con datos financieros.")
	}
	d.Required = len(d.Why) > 0
	d.Risks = nonEmpty(d.Risks, "Revisa: errores del modelo en datos de personas; acceso indebido; conservación excesiva; envío al proveedor del modelo.")
	d.Measures = nonEmpty(d.Measures, "La plataforma ya aplica: firma humana en decisiones sobre personas, enmascarado de identificadores, auditoría encadenada, conservación legal, lectura de chats registrada.")
	if packs, _ := s.packsOf(ctx, org, agentID); len(packs) > 0 {
		d.Pack = packs[len(packs)-1].Version
	}
	if err := s.put(ctx, org, KindDPIA, agentID, f.Dept, "", a.ID, d); err != nil {
		return d, err
	}
	return d, nil
}

// SignDPIA records the DPO's opinion and signature.
func (s *Service) SignDPIA(ctx context.Context, org string, a Actor, agentID string, risks, measures []string, opinion string) (DPIA, error) {
	st, _ := s.Settings(ctx, org)
	if !s.isDPO(a, st) {
		return DPIA{}, forbidden("Solo el DPO, Legal o cumplimiento firman la evaluación.")
	}
	d, ok, err := load[DPIA](ctx, s, org, KindDPIA, agentID)
	if err != nil || !ok {
		return d, notFound()
	}
	if len([]rune(strings.TrimSpace(opinion))) < 10 {
		return d, invalid("escribe el dictamen del DPO (al menos 10 letras)")
	}
	now := s.now()
	d.Risks, d.Measures, d.Opinion, d.SignedBy, d.SignedAt = uniq(risks), uniq(measures), opinion, a.ID, &now
	if err := s.put(ctx, org, KindDPIA, agentID, "", "", a.ID, d); err != nil {
		return d, err
	}
	s.audit(ctx, org, a.ID, "hrlegal.dpia.sign", "agent", agentID, nil)
	return d, nil
}

// GetDPIA returns the assessment to the DPO.
func (s *Service) GetDPIA(ctx context.Context, org string, a Actor, agentID string) (DPIA, error) {
	st, _ := s.Settings(ctx, org)
	if !s.isDPO(a, st) {
		return DPIA{}, forbidden("La evaluación de impacto la ve Legal, cumplimiento o el DPO.")
	}
	d, ok, err := load[DPIA](ctx, s, org, KindDPIA, agentID)
	if err != nil || !ok {
		return d, notFound()
	}
	return d, nil
}

// ---- rights requests (ARCO / DSAR) ----

// Right kinds.
var rightKinds = map[string]string{"access": "acceso", "rectification": "rectificación", "erasure": "cancelación o supresión", "objection": "oposición",
	"portability": "portabilidad", "restriction": "limitación"}

// RightsRequest is one request of a person about their data.
type RightsRequest struct {
	ID         string     `json:"id"`
	Kind       string     `json:"kind"`
	Subject    string     `json:"subject"` // the person's id when they are in the company
	Name       string     `json:"name"`
	Contact    string     `json:"contact"`
	Country    string     `json:"country"`
	Detail     string     `json:"detail"`
	Received   string     `json:"received"`
	Due        string     `json:"due"`
	Status     string     `json:"status"` // received | verified | in_progress | resolved | denied
	Verified   bool       `json:"verified"`
	Note       string     `json:"note,omitempty"`
	ResolvedBy string     `json:"resolved_by,omitempty"`
	Links      []string   `json:"links"` // where the existing per-person export and erasure are
	ResolvedAt *time.Time `json:"resolved_at,omitempty"`
}

// DueDate is received + the deadline of the country. Orientation: «revisa con tu asesor» (MX: 20 business days to answer,
// ES/EU: one month; default 30 days).
func DueDate(received time.Time, country string) time.Time {
	if strings.EqualFold(country, "MX") {
		d, n := received, 0
		for n < 20 {
			d = d.AddDate(0, 0, 1)
			if d.Weekday() != time.Saturday && d.Weekday() != time.Sunday {
				n++
			}
		}
		return d
	}
	return received.AddDate(0, 1, 0)
}

// FileRights takes a request. Anybody in the company files their own (subject = themselves); Legal files for others.
func (s *Service) FileRights(ctx context.Context, org string, a Actor, in RightsRequest) (RightsRequest, error) {
	st, _ := s.Settings(ctx, org)
	if _, ok := rightKinds[in.Kind]; !ok {
		return RightsRequest{}, invalid("el derecho es acceso, rectificación, cancelación, oposición, portabilidad o limitación")
	}
	if !s.isLegal(a, st) && !slices.Contains(st.DPOs, a.ID) {
		in.Subject, in.Name = a.ID, firstNonEmpty(in.Name, a.ID) // a person only files for themselves
	}
	if in.Subject == "" && strings.TrimSpace(in.Name) == "" {
		return RightsRequest{}, invalid("indica de quién son los datos")
	}
	now := s.now()
	r := RightsRequest{ID: newID("dsr"), Kind: in.Kind, Subject: in.Subject, Name: in.Name, Contact: in.Contact, Country: strings.ToUpper(in.Country), Detail: in.Detail,
		Received: now.Format("2006-01-02"), Due: DueDate(now, in.Country).Format("2006-01-02"), Status: "received", Links: []string{}}
	if r.Subject != "" {
		switch r.Kind {
		case "access", "portability":
			r.Links = append(r.Links, "/compliance/people/"+r.Subject+"/export")
		case "erasure":
			r.Links = append(r.Links, "/compliance/people/"+r.Subject+"/erasure", "/compliance/people/"+r.Subject+"/export")
		}
	}
	if err := s.put(ctx, org, KindRights, r.ID, "", "", a.ID, r); err != nil {
		return r, err
	}
	s.audit(ctx, org, a.ID, "hrlegal.rights.file", "rights_request", r.ID, map[string]any{"kind": r.Kind, "due": r.Due})
	if s.Notify != nil && len(st.DPOs)+len(st.LegalContacts) > 0 {
		s.Notify(ctx, org, Notice{To: uniq(append(append([]string{}, st.DPOs...), st.LegalContacts...)), Title: "Nueva solicitud de derechos de datos",
			Body: fmt.Sprintf("Tipo: %s. Plazo orientativo: %s (revisa con tu asesor).", rightKinds[r.Kind], r.Due), URL: "/juridico-rrhh?tab=derechos"})
	}
	return r, nil
}

// ListRights: Legal and the DPO see all; a person sees their own.
func (s *Service) ListRights(ctx context.Context, org string, a Actor) ([]RightsRequest, error) {
	st, _ := s.Settings(ctx, org)
	all, err := loadAll[RightsRequest](ctx, s, org, KindRights)
	if err != nil {
		return nil, err
	}
	out := []RightsRequest{}
	for _, r := range all {
		if s.isDPO(a, st) || r.Subject == a.ID {
			out = append(out, r)
		}
	}
	return out, nil
}

// UpdateRights moves a request along. Resolving needs a note; denying needs the reason.
func (s *Service) UpdateRights(ctx context.Context, org string, a Actor, id, status, note string, verified bool) (RightsRequest, error) {
	st, _ := s.Settings(ctx, org)
	if !s.isDPO(a, st) {
		return RightsRequest{}, forbidden("Las solicitudes de derechos las atiende Legal, cumplimiento o el DPO.")
	}
	r, ok, err := load[RightsRequest](ctx, s, org, KindRights, id)
	if err != nil || !ok {
		return r, notFound()
	}
	if !slices.Contains([]string{"received", "verified", "in_progress", "resolved", "denied"}, status) {
		return r, invalid("estado desconocido")
	}
	if (status == "resolved" || status == "denied") && len([]rune(strings.TrimSpace(note))) < 10 {
		return r, invalid("escribe cómo se atendió o por qué se negó (al menos 10 letras)")
	}
	if status == "resolved" && !(verified || r.Verified) {
		return r, invalid("antes de resolver, verifica la identidad de quien pide")
	}
	r.Status, r.Note, r.Verified = status, note, r.Verified || verified
	if status == "resolved" || status == "denied" {
		now := s.now()
		r.ResolvedBy, r.ResolvedAt = a.ID, &now
	}
	if err := s.put(ctx, org, KindRights, r.ID, "", "", a.ID, r); err != nil {
		return r, err
	}
	s.audit(ctx, org, a.ID, "hrlegal.rights.update", "rights_request", r.ID, map[string]any{"status": status})
	return r, nil
}

// ---- training ----

// Course is a training the company requires.
type Course struct {
	ID         string   `json:"id"`
	Name       string   `json:"name"` // NOM-035, PLD, RGPD, seguridad...
	Depts      []string `json:"depts"`
	EveryMonth int      `json:"every_months"`
	Reminded   string   `json:"last_reminded,omitempty"`
}

// Cert is the constancia of a person.
type Cert struct {
	ID     string `json:"id"`
	Course string `json:"course"`
	Person string `json:"person"`
	Date   string `json:"date"`
	File   string `json:"file,omitempty"`
	By     string `json:"by"`
}

// TrainingRow is the state of one person in one course. It never grades anybody.
type TrainingRow struct {
	Course string `json:"course"`
	Person string `json:"person"`
	Last   string `json:"last"`
	Next   string `json:"next_due"`
	State  string `json:"state"` // current | soon | overdue | never
}

// Roster lists the people of departments (the wiring gives the real one).
type Roster func(ctx context.Context, org string, depts []string) []string

// SaveCourse stores a course. HR leaders, Legal and direction.
func (s *Service) SaveCourse(ctx context.Context, org string, a Actor, c Course) (Course, error) {
	st, _ := s.Settings(ctx, org)
	if !s.isLegal(a, st) && len(a.Led) == 0 {
		return c, forbidden("El calendario de formación lo mantienen RR. HH. y Legal.")
	}
	if strings.TrimSpace(c.Name) == "" || c.EveryMonth < 1 || c.EveryMonth > 120 {
		return c, invalid("indica el nombre del curso y cada cuántos meses se repite (1 a 120)")
	}
	if c.ID == "" {
		c.ID = newID("crs")
	}
	if err := s.put(ctx, org, KindTraining, c.ID, "", "", a.ID, c); err != nil {
		return c, err
	}
	return c, nil
}

// AddCert records a constancia. A person records their own; HR and Legal record anybody's.
func (s *Service) AddCert(ctx context.Context, org string, a Actor, courseID, person, date, file string) (Cert, error) {
	st, _ := s.Settings(ctx, org)
	if person == "" {
		person = a.ID
	}
	if person != a.ID && !s.isLegal(a, st) && len(a.Led) == 0 {
		return Cert{}, forbidden("Solo RR. HH. o Legal registran la constancia de otra persona.")
	}
	if _, ok, _ := load[Course](ctx, s, org, KindTraining, courseID); !ok {
		return Cert{}, notFound()
	}
	if !validDate(date) {
		return Cert{}, invalid("la fecha se escribe año-mes-día")
	}
	c := Cert{ID: newID("cert"), Course: courseID, Person: person, Date: date, File: file, By: a.ID}
	return c, s.put(ctx, org, KindCert, c.ID, "", "", a.ID, c)
}

// TrainingStatus computes who is current, soon due or overdue. A person sees their own rows; leaders those of their branch's
// people only through the roster of their departments.
func (s *Service) TrainingStatus(ctx context.Context, org string, a Actor, roster Roster) ([]TrainingRow, error) {
	st, _ := s.Settings(ctx, org)
	courses, err := loadAll[Course](ctx, s, org, KindTraining)
	if err != nil {
		return nil, err
	}
	certs, err := loadAll[Cert](ctx, s, org, KindCert)
	if err != nil {
		return nil, err
	}
	last := map[string]string{}
	for _, c := range certs {
		if k := c.Course + "|" + c.Person; c.Date > last[k] {
			last[k] = c.Date
		}
	}
	today := s.now().Truncate(24 * time.Hour)
	out := []TrainingRow{}
	for _, c := range courses {
		var people []string
		if roster != nil {
			people = roster(ctx, org, c.Depts)
		}
		if len(people) == 0 {
			people = []string{a.ID}
		}
		for _, p := range people {
			if !(p == a.ID || s.isLegal(a, st) || anyLed(a, c.Depts)) {
				continue
			}
			r := TrainingRow{Course: c.Name, Person: p, Last: last[c.ID+"|"+p], State: "never"}
			if r.Last != "" {
				if d, err := time.Parse("2006-01-02", r.Last); err == nil {
					next := d.AddDate(0, c.EveryMonth, 0)
					r.Next = next.Format("2006-01-02")
					switch left := int(next.Sub(today).Hours() / 24); {
					case left < 0:
						r.State = "overdue"
					case left <= 30:
						r.State = "soon"
					default:
						r.State = "current"
					}
				}
			}
			out = append(out, r)
		}
	}
	return out, nil
}

func anyLed(a Actor, depts []string) bool {
	for _, d := range depts {
		if a.leads(d) {
			return true
		}
	}
	return false
}

// ---- offboarding ----

// LeaverItem is one step of the checklist.
type LeaverItem struct {
	Key    string `json:"key"`
	Title  string `json:"title"`
	Done   bool   `json:"done"`
	Auto   bool   `json:"auto"` // the platform did it (accesses)
	TaskID string `json:"task_id,omitempty"`
	Advice string `json:"advice,omitempty"`
}

// Leaver is the offboarding checklist of one departure.
type Leaver struct {
	ID      string       `json:"id"`
	Person  string       `json:"person"`
	Dept    string       `json:"dept_id"`
	Opened  time.Time    `json:"opened_at"`
	Items   []LeaverItem `json:"items"`
	Handed  string       `json:"leadership_handed_to,omitempty"`
	Complet bool         `json:"complete"`
}

// OpenLeaver creates the checklist when the directory reports a leaver. accessesClosed says the platform already took the
// accesses (directory.Leave did it). Tasks go to the leaders of the department and the payroll owner for the settlement.
func (s *Service) OpenLeaver(ctx context.Context, org, actor, person, dept, handedTo string, accessesClosed bool) (Leaver, error) {
	st, _ := s.Settings(ctx, org)
	l := Leaver{ID: newID("lvr"), Person: person, Dept: dept, Opened: s.now(), Handed: handedTo}
	items := []LeaverItem{
		{Key: "access", Title: "Cerrar accesos, credenciales y tokens", Done: accessesClosed, Auto: accessesClosed},
		{Key: "equipment", Title: "Recuperar equipo y llaves"},
		{Key: "handover", Title: "Traspasar el trabajo pendiente y los archivos", Advice: "Lo que la persona tenía asignado queda sin responsable: nombra uno."},
		{Key: "settlement", Title: "Finiquito o liquidación: verificar el cálculo con nómina",
			Advice: "Revisa con tu asesor el cálculo y el plazo de pago según el país; la plataforma no calcula el finiquito."},
		{Key: "payroll", Title: "Baja en nómina y seguridad social"},
		{Key: "comms", Title: "Comunicar la salida a clientes y equipos"},
	}
	for i := range items {
		it := &items[i]
		if it.Done {
			continue
		}
		t := Task{ID: newID("tsk"), Dept: dept, Kind: "offboarding", Ref: l.ID, Title: it.Title + " (salida de " + person + ")", Body: it.Advice}
		if it.Key == "settlement" || it.Key == "payroll" {
			if len(st.PayrollOwners) > 0 {
				t.Owner = st.PayrollOwners[0]
			}
		}
		if err := s.put(ctx, org, KindTask, t.ID, dept, "", actor, t); err != nil {
			return l, err
		}
		it.TaskID = t.ID
	}
	l.Items = items
	if err := s.put(ctx, org, KindLeaver, l.ID, dept, "", actor, l); err != nil {
		return l, err
	}
	s.audit(ctx, org, actor, "hrlegal.leaver.open", "leaver", l.ID, map[string]any{"items": len(items)})
	return l, nil
}

// ListLeavers returns the checklists of the departments the person leads (and HR direction).
func (s *Service) ListLeavers(ctx context.Context, org string, a Actor) ([]Leaver, error) {
	st, _ := s.Settings(ctx, org)
	all, err := loadAll[Leaver](ctx, s, org, KindLeaver)
	if err != nil {
		return nil, err
	}
	out := []Leaver{}
	for _, l := range all {
		if s.isLegal(a, st) || a.leads(l.Dept) {
			out = append(out, l)
		}
	}
	return out, nil
}
