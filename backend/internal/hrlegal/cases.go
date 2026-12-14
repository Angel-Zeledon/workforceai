package hrlegal

import (
	"context"
	"fmt"
	"slices"
	"strings"
	"time"

	"aiworkforce/backend/internal/officedoc"
)

// Confidential case (C-06): an internal matter (investigation, litigation) with a closed circle of named people. The
// content is invisible to the department leader, to TI, to direction and to other offices; nobody outside the circle can
// even tell it exists. Every read is logged and the log is visible to the case owner. A case is under legal hold by default
// and only compliance may release it. No agent reads a case: the content never enters memory, search, the drive or a
// trace, and it is excluded from the organization export (hl_private).
//
// It is NOT an intake of whistleblowing reports: the channel is the company's own (sensitive.go).

// Case types.
const (
	CaseInvestigation = "investigation"
	CaseLitigation    = "litigation"
)

// MaxNote bounds one note.
const MaxNote = 20000

// CaseMember is a named person of the circle.
type CaseMember struct {
	ID      string    `json:"id"`
	Role    string    `json:"role"` // owner | member | counsel
	AddedBy string    `json:"added_by"`
	AddedAt time.Time `json:"added_at"`
}

// Case is the record.
type Case struct {
	ID       string       `json:"id"`
	Type     string       `json:"type"`
	Title    string       `json:"title"`
	Reason   string       `json:"reason"`
	Owner    string       `json:"owner"`
	Subject  string       `json:"subject,omitempty"` // person the matter concerns (for the legal hold); never shown outside the circle
	Members  []CaseMember `json:"members"`
	Status   string       `json:"status"` // open | closed
	Hold     bool         `json:"legal_hold"`
	HoldBy   string       `json:"hold_released_by,omitempty"`
	Opened   time.Time    `json:"opened_at"`
	Closed   *time.Time   `json:"closed_at,omitempty"`
	HoldNote string       `json:"hold_note,omitempty"`
}

// CaseNote is one entry of the case file.
type CaseNote struct {
	ID     string    `json:"id"`
	CaseID string    `json:"case_id"`
	By     string    `json:"by"`
	At     time.Time `json:"at"`
	Text   string    `json:"text"`
}

// CaseAccess is one line of the access log.
type CaseAccess struct {
	ID     string    `json:"id"`
	CaseID string    `json:"case_id"`
	Who    string    `json:"who"`
	Action string    `json:"action"`
	At     time.Time `json:"at"`
}

func (c Case) isMember(id string) bool {
	return id != "" && slices.ContainsFunc(c.Members, func(m CaseMember) bool { return m.ID == id })
}

// canOpenCase: compliance and the people the company named (Legal and HR staff). Not every leader, and not TI.
func (s *Service) canOpenCase(a Actor, st Settings) bool {
	return a.Compliance || slices.Contains(st.CaseOpeners, a.ID)
}

func (s *Service) logAccess(ctx context.Context, org, caseID, who, action string) {
	e := CaseAccess{ID: newID("acc"), CaseID: caseID, Who: who, Action: action, At: s.now()}
	_ = s.put(ctx, org, KindCaseAccess, e.ID, "", caseID, who, e)
	s.audit(ctx, org, who, "hrlegal.case."+action, "case", caseID, nil) // metadata: no title, no type
}

// member returns the case when the person belongs to its circle; for anybody else it is as if it did not exist.
func (s *Service) member(ctx context.Context, org string, a Actor, id string) (Case, error) {
	c, ok, err := load[Case](ctx, s, org, KindCase, id)
	if err != nil {
		return c, err
	}
	if !ok || !c.isMember(a.ID) {
		return Case{}, notFound()
	}
	return c, nil
}

// CaseInput opens a case.
type CaseInput struct {
	Type    string   `json:"type"`
	Title   string   `json:"title"`
	Reason  string   `json:"reason"`
	Subject string   `json:"subject"`
	Members []string `json:"members"`
}

// OpenCase opens a case with its circle. The person who opens it is its owner.
func (s *Service) OpenCase(ctx context.Context, org string, a Actor, in CaseInput) (Case, error) {
	st, _ := s.Settings(ctx, org)
	if !s.canOpenCase(a, st) {
		return Case{}, forbidden("Abrir un caso confidencial lo hacen cumplimiento o las personas que la empresa nombró para ello.")
	}
	if in.Type != CaseInvestigation && in.Type != CaseLitigation {
		return Case{}, invalid("el tipo de caso es investigación o litigio; las denuncias van por el canal de la empresa")
	}
	if strings.TrimSpace(in.Title) == "" || len([]rune(strings.TrimSpace(in.Reason))) < 10 {
		return Case{}, invalid("el caso necesita un título y el motivo por escrito (al menos 10 letras)")
	}
	now := s.now()
	c := Case{ID: newID("case"), Type: in.Type, Title: strings.TrimSpace(in.Title), Reason: strings.TrimSpace(in.Reason), Owner: a.ID, Subject: in.Subject,
		Status: "open", Hold: true, Opened: now, Members: []CaseMember{{ID: a.ID, Role: "owner", AddedBy: a.ID, AddedAt: now}}}
	for _, m := range uniq(in.Members) {
		if m != a.ID {
			c.Members = append(c.Members, CaseMember{ID: m, Role: "member", AddedBy: a.ID, AddedAt: now})
		}
	}
	if err := s.put(ctx, org, KindCase, c.ID, "", c.ID, a.ID, c); err != nil {
		return Case{}, err
	}
	if c.Subject != "" && s.Hold != nil { // conservation by default: nothing of the person is deleted while the case is open
		if err := s.Hold(ctx, org, a.ID, c.Subject, "Caso confidencial "+c.ID); err != nil {
			return c, fmt.Errorf("el caso se abrió, pero no se pudo activar la conservación legal: %w", err)
		}
	}
	s.logAccess(ctx, org, c.ID, a.ID, "open")
	return c, nil
}

// MyCases lists the cases the person belongs to. Nobody sees a title of a case that is not theirs.
func (s *Service) MyCases(ctx context.Context, org string, a Actor) ([]Case, error) {
	all, err := loadAll[Case](ctx, s, org, KindCase)
	if err != nil {
		return nil, err
	}
	out := []Case{}
	for _, c := range all {
		if c.isMember(a.ID) {
			out = append(out, c)
		}
	}
	return out, nil
}

// GetCase returns a case to a member and logs the read.
func (s *Service) GetCase(ctx context.Context, org string, a Actor, id string) (Case, error) {
	c, err := s.member(ctx, org, a, id)
	if err != nil {
		return c, err
	}
	s.logAccess(ctx, org, id, a.ID, "view")
	return c, nil
}

// Notes returns the file of the case to a member and logs the read.
func (s *Service) Notes(ctx context.Context, org string, a Actor, id string) ([]CaseNote, error) {
	if _, err := s.member(ctx, org, a, id); err != nil {
		return nil, err
	}
	s.logAccess(ctx, org, id, a.ID, "read_notes")
	return s.notesOf(ctx, org, id)
}

func (s *Service) notesOf(ctx context.Context, org, id string) ([]CaseNote, error) {
	all, err := loadAll[CaseNote](ctx, s, org, KindCaseNote)
	if err != nil {
		return nil, err
	}
	out := []CaseNote{}
	for _, n := range all {
		if n.CaseID == id {
			out = append(out, n)
		}
	}
	return out, nil
}

// AddNote adds an entry to the file. A closed case takes no more entries.
func (s *Service) AddNote(ctx context.Context, org string, a Actor, id, text string) (CaseNote, error) {
	c, err := s.member(ctx, org, a, id)
	if err != nil {
		return CaseNote{}, err
	}
	if c.Status != "open" {
		return CaseNote{}, invalid("el caso está cerrado: no admite más notas")
	}
	text = strings.TrimSpace(text)
	if text == "" || len([]rune(text)) > MaxNote {
		return CaseNote{}, invalid("la nota va de 1 a %d letras", MaxNote)
	}
	n := CaseNote{ID: newID("note"), CaseID: id, By: a.ID, At: s.now(), Text: text}
	if err := s.put(ctx, org, KindCaseNote, n.ID, "", id, a.ID, n); err != nil {
		return n, err
	}
	s.logAccess(ctx, org, id, a.ID, "add_note")
	return n, nil
}

// SetMember adds (or removes) a person of the circle. Only the owner does it, and it is logged.
func (s *Service) SetMember(ctx context.Context, org string, a Actor, id, person string, add bool) (Case, error) {
	c, err := s.member(ctx, org, a, id)
	if err != nil {
		return c, err
	}
	if c.Owner != a.ID {
		return c, forbidden("El círculo del caso lo cambia quien lo abrió.")
	}
	person = strings.TrimSpace(person)
	if person == "" || person == c.Owner && !add {
		return c, invalid("indica una persona del círculo (la titular del caso no se quita)")
	}
	if add && !c.isMember(person) {
		c.Members = append(c.Members, CaseMember{ID: person, Role: "member", AddedBy: a.ID, AddedAt: s.now()})
	} else if !add {
		c.Members = slices.DeleteFunc(c.Members, func(m CaseMember) bool { return m.ID == person })
	}
	if err := s.put(ctx, org, KindCase, c.ID, "", c.ID, a.ID, c); err != nil {
		return c, err
	}
	if add {
		s.logAccess(ctx, org, id, a.ID, "member_added:"+person)
	} else {
		s.logAccess(ctx, org, id, a.ID, "member_removed:"+person)
	}
	return c, nil
}

// CloseCase closes a case; the legal hold stays until compliance releases it.
func (s *Service) CloseCase(ctx context.Context, org string, a Actor, id string) (Case, error) {
	c, err := s.member(ctx, org, a, id)
	if err != nil {
		return c, err
	}
	if c.Owner != a.ID {
		return c, forbidden("El caso lo cierra quien lo abrió.")
	}
	now := s.now()
	c.Status, c.Closed = "closed", &now
	if err := s.put(ctx, org, KindCase, c.ID, "", c.ID, a.ID, c); err != nil {
		return c, err
	}
	s.logAccess(ctx, org, id, a.ID, "close")
	return c, nil
}

// ReleaseHold lifts the legal hold of a closed case. Only compliance, and without reading the case.
func (s *Service) ReleaseHold(ctx context.Context, org string, a Actor, id, note string) error {
	if !a.Compliance {
		return forbidden("La conservación legal de un caso solo la levanta cumplimiento.")
	}
	c, ok, err := load[Case](ctx, s, org, KindCase, id)
	if err != nil {
		return err
	}
	if !ok {
		return notFound()
	}
	if c.Status != "closed" {
		return invalid("el caso sigue abierto: ciérralo antes de levantar la conservación")
	}
	if len([]rune(strings.TrimSpace(note))) < 10 {
		return invalid("escribe el motivo por el que se levanta la conservación (al menos 10 letras)")
	}
	c.Hold, c.HoldBy, c.HoldNote = false, a.ID, note
	if err := s.put(ctx, org, KindCase, c.ID, "", c.ID, a.ID, c); err != nil {
		return err
	}
	s.logAccess(ctx, org, id, a.ID, "hold_released")
	return nil
}

// AccessLog is the log of a case; only its owner reads it.
func (s *Service) AccessLog(ctx context.Context, org string, a Actor, id string) ([]CaseAccess, error) {
	c, err := s.member(ctx, org, a, id)
	if err != nil {
		return nil, err
	}
	if c.Owner != a.ID {
		return nil, forbidden("El registro de accesos lo ve quien abrió el caso.")
	}
	all, err := loadAll[CaseAccess](ctx, s, org, KindCaseAccess)
	if err != nil {
		return nil, err
	}
	out := []CaseAccess{}
	for _, e := range all {
		if e.CaseID == id {
			out = append(out, e)
		}
	}
	return out, nil
}

// ExportCase turns the case into a document. The export goes through the same circle and the same log.
func (s *Service) ExportCase(ctx context.Context, org string, a Actor, id string) (officedoc.Doc, error) {
	c, err := s.member(ctx, org, a, id)
	if err != nil {
		return officedoc.Doc{}, err
	}
	notes, err := s.notesOf(ctx, org, id)
	if err != nil {
		return officedoc.Doc{}, err
	}
	s.logAccess(ctx, org, id, a.ID, "export")
	d := officedoc.Doc{Title: "Expediente: " + c.Title}
	d.Blocks = append(d.Blocks,
		officedoc.Block{Type: "paragraph", Text: fmt.Sprintf("Tipo: %s. Abierto el %s. Estado: %s. Conservación legal: %v.", c.Type, c.Opened.Format("2006-01-02"), c.Status, c.Hold)},
		officedoc.Block{Type: "paragraph", Text: "Motivo: " + c.Reason},
		officedoc.Block{Type: "heading", Level: 2, Text: "Círculo"})
	var ms []string
	for _, m := range c.Members {
		ms = append(ms, m.ID+" ("+m.Role+")")
	}
	d.Blocks = append(d.Blocks, officedoc.Block{Type: "bullets", Items: ms}, officedoc.Block{Type: "heading", Level: 2, Text: "Cronología"})
	for _, n := range notes {
		d.Blocks = append(d.Blocks, officedoc.Block{Type: "paragraph", Text: n.At.Format("2006-01-02 15:04") + " · " + n.By + ": " + n.Text})
	}
	if len(notes) == 0 {
		d.Blocks = append(d.Blocks, officedoc.Block{Type: "paragraph", Text: "Sin notas."})
	}
	return d, nil
}
