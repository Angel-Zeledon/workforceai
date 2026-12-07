package offices

import (
	"context"
	"errors"
	"strings"
	"testing"

	"aiworkforce/backend/internal/domain"
)

// The switch "that my agents remember things about me": off = nothing new is stored and nothing is recalled.
func TestPersonMemorySwitch(t *testing.T) {
	f := newFix(t)
	ctx := context.Background()
	f.note(t, marta, ScopePerson, "", "Prefiero respuestas cortas")
	recall := func(person string) int {
		return len(f.svc.RecallNotes(ctx, org, "a-valeria", person, "revisar contrato de alquiler", 5))
	}
	if recall("u-marta") != 1 {
		t.Fatal("on: the preference is recalled")
	}
	if err := f.svc.SetPersonMemory(ctx, org, marta, false); err != nil {
		t.Fatal(err)
	}
	if f.svc.PersonMemoryOn(ctx, org, "u-marta") || !f.svc.PersonMemoryOn(ctx, org, "u-luis") {
		t.Fatal("the switch belongs to marta only")
	}
	if recall("u-marta") != 0 {
		t.Fatal("off: the existing memory is not used")
	}
	if _, err := f.svc.AddNote(ctx, org, marta, ScopePerson, "", "Otra cosa que recordar"); !errors.Is(err, ErrMemoryOff) || !errors.Is(err, domain.ErrConflict) {
		t.Fatalf("off: nothing new is stored: %v", err)
	}
	if l, _ := f.svc.Notes(ctx, org, marta, ScopePerson, ""); len(l.Notes) != 1 {
		t.Fatalf("off: the person still reads (and can delete) what is stored: %+v", l.Notes)
	}
	if err := f.svc.SetPersonMemory(ctx, org, marta, true); err != nil {
		t.Fatal(err)
	}
	if recall("u-marta") != 1 {
		t.Fatal("on again: recalled")
	}
}

func TestPersonNoteEditClearAndAudit(t *testing.T) {
	f := newFix(t)
	ctx := context.Background()
	n := f.note(t, marta, ScopePerson, "", "Prefiero respuestas cortas")
	f.note(t, luis, ScopePerson, "", "Firmo como Lic. Luis")
	if _, err := f.svc.EditNote(ctx, org, luis, n.ID, "x lo cambio yo"); !errors.Is(err, domain.ErrNotFound) {
		t.Fatalf("somebody else's note does not exist: %v", err)
	}
	e, err := f.svc.EditNote(ctx, org, marta, n.ID, "Prefiero respuestas en tres lineas")
	if err != nil || e.EditedAt == nil || !strings.Contains(e.Text, "tres") {
		t.Fatalf("edit = %+v %v", e, err)
	}
	if _, err := f.svc.EditNote(ctx, org, marta, n.ID, "   "); !errors.Is(err, domain.ErrInvalid) {
		t.Fatalf("empty edit: %v", err)
	}
	c, err := f.svc.ClearPersonNotes(ctx, org, marta)
	if err != nil || c != 1 {
		t.Fatalf("clear = %d %v", c, err)
	}
	if l, _ := f.svc.Notes(ctx, org, luis, ScopePerson, ""); len(l.Notes) != 1 {
		t.Fatal("forgetting marta's memory must not touch luis's")
	}
	if !contains(f.audits, "memory.person_cleared") {
		t.Fatalf("audits = %v", f.audits)
	}
	n2 := f.note(t, marta, ScopePerson, "", "Otra preferencia mia")
	if err := f.svc.DeleteNote(ctx, org, marta, n2.ID); err != nil || !contains(f.audits, "memory.person_note_deleted") {
		t.Fatalf("delete audited: %v %v", err, f.audits)
	}
}

// The read-only "what your department knows": own offices and the company, never a private office of others.
func TestSharedMemoryFollowsMembership(t *testing.T) {
	f := newFix(t)
	ctx := context.Background()
	f.enable(t, "d-legal", Private)
	f.note(t, luis, ScopeOffice, "d-legal", "Los contratos usan la plantilla de la socia")
	f.note(t, admin, ScopeCompany, "", "El horario es de 9 a 6")
	if s, err := f.svc.Shared(ctx, org, luis); err != nil || len(s) != 2 || s[0].OfficeName == "" {
		t.Fatalf("luis = %+v %v", s, err)
	}
	s, err := f.svc.Shared(ctx, org, marta)
	if err != nil || len(s) != 1 || s[0].Scope != ScopeCompany {
		t.Fatalf("marta must only read the company's: %+v %v", s, err)
	}
	if got, _ := f.svc.Shared(ctx, org, admin); len(got) != 1 {
		t.Fatalf("an admin who is not a member does not read the private office here: %+v", got)
	}
}
