package hrlegal

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"fmt"
	"slices"
	"sort"
	"strings"
	"time"

	"aiworkforce/backend/internal/officedoc"
)

// Transparency pack for the works council, the union and the DPO (C-03): Spanish ET art. 64.4.d (the council is told the
// parameters, rules and instructions of the algorithms that affect working conditions) and AI Act art. 26(7) (the deployer
// informs workers' representatives before putting a high-risk system to work). It is written from what the platform
// already knows; it is orientation, not legal advice («revisa con tu asesor»).

// AgentFacts is what the platform knows about an agent.
type AgentFacts struct {
	ID          string   `json:"id"`
	Name        string   `json:"name"`
	Role        string   `json:"role"`
	Dept        string   `json:"dept_id"`
	DeptName    string   `json:"dept_name"`
	Description string   `json:"description"`
	Autonomy    string   `json:"autonomy"`
	Purpose     string   `json:"purpose"`   // the ficha
	Data        []string `json:"data"`      // data categories of the ficha
	Actions     []string `json:"actions"`   // outside actions
	Systems     []string `json:"systems"`   // connected systems
	Rules       []string `json:"rules"`     // house rules and limits that apply, in plain language
	Providers   []string `json:"providers"` // model providers that receive the text
	PIIMode     string   `json:"pii_mode"`
	ChatRead    string   `json:"chat_read"` // who may read the chats, in a sentence
	Retention   string   `json:"retention"`
	Transfers   string   `json:"transfers"`
	Changes     []string `json:"changes"` // recent changes of the agent, most recent last
	// DecidesAboutPeople: the ficha declares «decisiones sobre personas» (a person signs every decision).
	DecidesAboutPeople bool `json:"decides_about_people"`
}

// AffectsEmployment: the agent touches employees' data or decides about people, or it is an HR agent.
func (f AgentFacts) AffectsEmployment() bool {
	return f.DecidesAboutPeople || slices.Contains(f.Data, "personal_employees") || slices.Contains(f.Data, "people_decisions") ||
		strings.EqualFold(f.Role, "hr")
}

// Fingerprint changes when anything the pack says changes.
func (f AgentFacts) Fingerprint() string {
	h := sha256.New()
	d := f
	d.Changes = nil // the history grows without changing the parameters
	sort.Strings(d.Data)
	sort.Strings(d.Actions)
	fmt.Fprintf(h, "%v", d)
	return hex.EncodeToString(h.Sum(nil))[:16]
}

// FactsSource reads the facts of the agents of an organization.
type FactsSource interface {
	Facts(ctx context.Context, org, agentID string) (AgentFacts, bool, error)
	AllFacts(ctx context.Context, org string) ([]AgentFacts, error)
}

// Pack is one version of the document of an agent.
type Pack struct {
	ID          string        `json:"id"`
	AgentID     string        `json:"agent_id"`
	Version     int           `json:"version"`
	Fingerprint string        `json:"fingerprint"`
	GeneratedAt time.Time     `json:"generated_at"`
	GeneratedBy string        `json:"generated_by"`
	Sections    []PackSection `json:"sections"`
	Facts       AgentFacts    `json:"facts"`
	SignedBy    string        `json:"signed_by,omitempty"` // Legal's signature
	SignedAt    *time.Time    `json:"signed_at,omitempty"`
}

// PackSection is one apartado of the document.
type PackSection struct {
	Title string   `json:"title"`
	Text  string   `json:"text"`
	Items []string `json:"items,omitempty"`
}

// Delivery records that the pack was handed to the representatives or the DPO.
type Delivery struct {
	ID          string    `json:"id"`
	AgentID     string    `json:"agent_id"`
	PackVersion int       `json:"pack_version"`
	Fingerprint string    `json:"fingerprint"`
	To          string    `json:"to"` // comité de empresa | sindicato | DPO | otro
	Date        string    `json:"date"`
	Note        string    `json:"note"`
	By          string    `json:"by"`
	At          time.Time `json:"at"`
}

var dataLabels = map[string]string{
	"personal_employees": "datos personales de empleados", "personal_customers": "datos personales de clientes", "financial": "datos financieros",
	"confidential": "información confidencial", "people_decisions": "decisiones sobre personas", "public": "información pública",
}
var actionLabels = map[string]string{"pay": "pagar", "sign": "firmar", "send": "enviar mensajes o documentos fuera", "change_records": "modificar registros en otros sistemas"}
var autonomyLabels = map[string]string{"suggest": "solo sugiere: una persona hace todo", "approve_each": "pide la aprobación de una persona para cada acción",
	"rules": "actúa dentro de reglas y pide aprobación fuera de ellas", "autonomous": "actúa por sí mismo dentro de sus límites"}

func labels(in []string, m map[string]string) []string {
	out := []string{}
	for _, v := range in {
		if l, ok := m[v]; ok {
			v = l
		}
		out = append(out, v)
	}
	return out
}

func orDash(s string) string {
	if strings.TrimSpace(s) == "" {
		return "Sin información registrada: complétalo antes de entregar."
	}
	return s
}

// BuildPack writes the sections from the facts. Pure: the same facts give the same text.
func BuildPack(f AgentFacts) []PackSection {
	human := "Ninguna decisión sobre una persona la toma el agente solo: el agente prepara una recomendación y una persona la firma con su motivo por escrito. Quien pidió la decisión no puede firmarla, y cada paso queda en el registro de auditoría."
	if !f.DecidesAboutPeople {
		human = "El agente no declara decidir sobre personas. Si una petición pide una decisión sobre una persona (selección, desempeño, disciplina, crédito), la plataforma exige la firma de una persona antes de darla por hecha."
	}
	chat := f.ChatRead
	if chat == "" {
		chat = "Los chats de un empleado son suyos; quién puede leerlos por excepción lo decide la política de la empresa y cada lectura queda registrada."
	}
	return []PackSection{
		{Title: "1. Qué decisiones toca y para qué sirve", Text: orDash(f.Purpose) + "\nAgente: " + f.Name + ". Departamento: " + f.DeptName + ". " + f.Description},
		{Title: "2. Tecnología y proveedor", Text: "El agente funciona con un modelo de lenguaje de un proveedor externo; el texto que recibe depende de su ficha.",
			Items: nonEmpty(f.Providers, "Proveedor del modelo: sin registrar")},
		{Title: "3. Grado de intervención humana", Text: "Autonomía configurada: " + firstNonEmpty(autonomyLabels[f.Autonomy], f.Autonomy, "no registrada") + ".\n" + human},
		{Title: "4. Variables, criterios y reglas (en lenguaje llano)", Text: "El agente no puntúa a personas con una fórmula propia: sigue las instrucciones de su puesto y las reglas de la casa que se listan.",
			Items: nonEmpty(f.Rules, "Sin reglas de casa registradas para este agente")},
		{Title: "5. Datos que ve", Text: "Categorías de datos declaradas en su ficha. Tratamiento de identificadores: " + firstNonEmpty(f.PIIMode, "el configurado por la empresa") + ".",
			Items: nonEmpty(labels(f.Data, dataLabels), "Sin categorías declaradas")},
		{Title: "6. Sistemas a los que llega y acciones hacia fuera", Text: "Solo las conexiones que la empresa concedió a este agente.",
			Items: append(nonEmpty(f.Systems, "Ninguna conexión"), labels(f.Actions, actionLabels)...)},
		{Title: "7. Quién puede leer los chats", Text: chat},
		{Title: "8. Cómo se corrige o se apela", Text: "Toda decisión asistida se puede rechazar o corregir por la persona que la firma; la persona afectada puede pedir a RR. HH. la revisión humana y ejercer sus derechos (acceso, rectificación, oposición) por el canal de privacidad de la empresa."},
		{Title: "9. Registros y auditoría", Text: "La plataforma guarda un registro de auditoría encadenado (quién pidió qué, qué hizo el agente, quién aprobó). Conservación: " + firstNonEmpty(f.Retention, "la política de la empresa") + "."},
		{Title: "10. Historial de cambios", Text: "Cambios de parámetros, datos o conexiones del agente desde su alta. Cuando cambien, vuelve a entregar este documento.",
			Items: nonEmpty(f.Changes, "Sin cambios registrados")},
		{Title: "Nota", Text: "Este documento es orientación generada desde la configuración real del agente; no es asesoría jurídica. Revisa con tu asesor su suficiencia para el art. 64.4.d del Estatuto de los Trabajadores y el art. 26(7) del Reglamento de IA."},
	}
}

func nonEmpty(in []string, fallback string) []string {
	if len(in) == 0 {
		return []string{fallback}
	}
	return in
}

func firstNonEmpty(v ...string) string {
	for _, s := range v {
		if strings.TrimSpace(s) != "" {
			return s
		}
	}
	return ""
}

// canPack: Legal, compliance, DPOs, direction and the leader of the agent's department.
func (s *Service) canPack(a Actor, st Settings, dept string) bool {
	return s.isLegal(a, st) || slices.Contains(st.DPOs, a.ID) || a.leads(dept)
}

// GeneratePack writes a new version of the pack of an agent (a new version only when something changed).
func (s *Service) GeneratePack(ctx context.Context, org string, a Actor, agentID string) (Pack, error) {
	if s.Facts == nil {
		return Pack{}, invalid("no se pudo leer la ficha del agente")
	}
	f, ok, err := s.Facts.Facts(ctx, org, agentID)
	if err != nil {
		return Pack{}, err
	}
	st, _ := s.Settings(ctx, org)
	if !ok || !s.canPack(a, st, f.Dept) {
		return Pack{}, notFound()
	}
	packs, err := s.packsOf(ctx, org, agentID)
	if err != nil {
		return Pack{}, err
	}
	fp := f.Fingerprint()
	if n := len(packs); n > 0 && packs[n-1].Fingerprint == fp {
		return packs[n-1], nil
	}
	p := Pack{ID: newID("pack"), AgentID: agentID, Version: len(packs) + 1, Fingerprint: fp, GeneratedAt: s.now(), GeneratedBy: a.ID, Facts: f, Sections: BuildPack(f)}
	if err := s.put(ctx, org, KindPack, p.ID, f.Dept, "", a.ID, p); err != nil {
		return Pack{}, err
	}
	s.audit(ctx, org, a.ID, "hrlegal.pack.generate", "agent", agentID, map[string]any{"version": p.Version})
	return p, nil
}

func (s *Service) packsOf(ctx context.Context, org, agentID string) ([]Pack, error) {
	all, err := loadAll[Pack](ctx, s, org, KindPack)
	if err != nil {
		return nil, err
	}
	out := []Pack{}
	for _, p := range all {
		if p.AgentID == agentID {
			out = append(out, p)
		}
	}
	sort.Slice(out, func(i, j int) bool { return out[i].Version < out[j].Version })
	return out, nil
}

// SignPack: Legal signs a version.
func (s *Service) SignPack(ctx context.Context, org string, a Actor, packID string) (Pack, error) {
	st, _ := s.Settings(ctx, org)
	p, ok, err := load[Pack](ctx, s, org, KindPack, packID)
	if err != nil {
		return p, err
	}
	if !ok || !s.canPack(a, st, p.Facts.Dept) {
		return Pack{}, notFound()
	}
	if !s.isLegal(a, st) {
		return Pack{}, forbidden("El documento lo firma Legal o cumplimiento.")
	}
	now := s.now()
	p.SignedBy, p.SignedAt = a.ID, &now
	if err := s.put(ctx, org, KindPack, p.ID, p.Facts.Dept, "", a.ID, p); err != nil {
		return p, err
	}
	s.audit(ctx, org, a.ID, "hrlegal.pack.sign", "agent", p.AgentID, map[string]any{"version": p.Version})
	return p, nil
}

// PackStatus says where the pack of an agent stands.
type PackStatus struct {
	AgentID    string    `json:"agent_id"`
	AgentName  string    `json:"agent_name"`
	Dept       string    `json:"dept_id"`
	Affects    bool      `json:"affects_employment"`
	Version    int       `json:"version"`
	Delivered  bool      `json:"delivered"`
	Stale      bool      `json:"stale"` // something changed after the last delivery: deliver again
	LastDelive *Delivery `json:"last_delivery,omitempty"`
	Blocks     bool      `json:"blocks"` // the rollout gate keeps the agent in test
}

// Deliver records that a pack was handed over. The pack must be the current one.
func (s *Service) Deliver(ctx context.Context, org string, a Actor, agentID, to, date, note string) (Delivery, error) {
	st, _ := s.Settings(ctx, org)
	packs, err := s.packsOf(ctx, org, agentID)
	if err != nil {
		return Delivery{}, err
	}
	if len(packs) == 0 {
		return Delivery{}, invalid("primero genera el documento del agente")
	}
	p := packs[len(packs)-1]
	if !s.canPack(a, st, p.Facts.Dept) {
		return Delivery{}, notFound()
	}
	if !validDate(date) || strings.TrimSpace(to) == "" {
		return Delivery{}, invalid("indica a quién se entregó y la fecha (año-mes-día)")
	}
	d := Delivery{ID: newID("dlv"), AgentID: agentID, PackVersion: p.Version, Fingerprint: p.Fingerprint, To: to, Date: date, Note: note, By: a.ID, At: s.now()}
	if err := s.put(ctx, org, KindDelivery, d.ID, p.Facts.Dept, "", a.ID, d); err != nil {
		return d, err
	}
	s.audit(ctx, org, a.ID, "hrlegal.pack.deliver", "agent", agentID, map[string]any{"version": p.Version, "to": to})
	return d, nil
}

func (s *Service) deliveriesOf(ctx context.Context, org, agentID string) ([]Delivery, error) {
	all, err := loadAll[Delivery](ctx, s, org, KindDelivery)
	if err != nil {
		return nil, err
	}
	out := []Delivery{}
	for _, d := range all {
		if d.AgentID == agentID {
			out = append(out, d)
		}
	}
	return out, nil
}

// StatusOf computes the status of one agent against the facts as they are now.
func (s *Service) StatusOf(ctx context.Context, org string, st Settings, f AgentFacts) (PackStatus, error) {
	ps := PackStatus{AgentID: f.ID, AgentName: f.Name, Dept: f.Dept, Affects: f.AffectsEmployment()}
	packs, err := s.packsOf(ctx, org, f.ID)
	if err != nil {
		return ps, err
	}
	if len(packs) > 0 {
		ps.Version = packs[len(packs)-1].Version
	}
	ds, err := s.deliveriesOf(ctx, org, f.ID)
	if err != nil {
		return ps, err
	}
	if n := len(ds); n > 0 {
		last := ds[n-1]
		ps.Delivered, ps.LastDelive = true, &last
		ps.Stale = last.Fingerprint != f.Fingerprint()
	}
	ps.Blocks = st.RequirePack && ps.Affects && !ps.Delivered
	return ps, nil
}

// ListPacks returns the status of every agent that affects employment, for those who may see them.
func (s *Service) ListPacks(ctx context.Context, org string, a Actor) ([]PackStatus, error) {
	if s.Facts == nil {
		return []PackStatus{}, nil
	}
	st, _ := s.Settings(ctx, org)
	all, err := s.Facts.AllFacts(ctx, org)
	if err != nil {
		return nil, err
	}
	out := []PackStatus{}
	for _, f := range all {
		if !f.AffectsEmployment() || !s.canPack(a, st, f.Dept) {
			continue
		}
		ps, err := s.StatusOf(ctx, org, st, f)
		if err != nil {
			return nil, err
		}
		out = append(out, ps)
	}
	return out, nil
}

// PackBlocks is the rollout gate: true while an agent that affects employment has no delivered pack (and the company asked
// for the gate). It fails open: an unreadable store never stops the company's work.
func (s *Service) PackBlocks(ctx context.Context, org, agentID string) bool {
	if s == nil || s.Facts == nil {
		return false
	}
	st, err := s.Settings(ctx, org)
	if err != nil || !st.RequirePack {
		return false
	}
	f, ok, err := s.Facts.Facts(ctx, org, agentID)
	if err != nil || !ok {
		return false
	}
	ps, err := s.StatusOf(ctx, org, st, f)
	return err == nil && ps.Blocks
}

// LatestPack returns the current pack of an agent for download.
func (s *Service) LatestPack(ctx context.Context, org string, a Actor, agentID string) (Pack, error) {
	packs, err := s.packsOf(ctx, org, agentID)
	if err != nil || len(packs) == 0 {
		return Pack{}, notFound()
	}
	st, _ := s.Settings(ctx, org)
	p := packs[len(packs)-1]
	if !s.canPack(a, st, p.Facts.Dept) {
		return Pack{}, notFound()
	}
	return p, nil
}

// PackDoc turns a pack into a document model (Word, PDF or Markdown through officedoc).
func PackDoc(p Pack) officedoc.Doc {
	d := officedoc.Doc{Title: fmt.Sprintf("Información al comité, sindicato y DPO: %s (versión %d)", p.Facts.Name, p.Version)}
	d.Blocks = append(d.Blocks, officedoc.Block{Type: "paragraph", Text: "Generado el " + p.GeneratedAt.Format("2006-01-02") + " desde la configuración del agente. Huella de la versión: " + p.Fingerprint + "."})
	for _, sec := range p.Sections {
		d.Blocks = append(d.Blocks, officedoc.Block{Type: "heading", Level: 2, Text: sec.Title})
		if sec.Text != "" {
			d.Blocks = append(d.Blocks, officedoc.Block{Type: "paragraph", Text: sec.Text})
		}
		if len(sec.Items) > 0 {
			d.Blocks = append(d.Blocks, officedoc.Block{Type: "bullets", Items: sec.Items})
		}
	}
	if p.SignedAt != nil {
		d.Blocks = append(d.Blocks, officedoc.Block{Type: "paragraph", Text: "Firmado por Legal el " + p.SignedAt.Format("2006-01-02") + "."})
	}
	return d
}
