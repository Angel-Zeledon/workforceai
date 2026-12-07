// Package officestest is the contract every offices.Store must honour (memory and Postgres).
package officestest

import (
	"context"
	"errors"
	"testing"
	"time"

	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/offices"
)

// Run checks a store with two organizations (orgA and orgB must exist when the store needs them).
func Run(t *testing.T, st offices.Store, orgA, orgB string) {
	t.Helper()
	ctx := context.Background()
	now := time.Now().UTC().Truncate(time.Microsecond)
	if err := st.PutOffice(ctx, orgA, offices.OfficeRow{DepartmentID: "d1", Visibility: offices.Open, CreatedBy: "u1", CreatedAt: now, UpdatedAt: now}); err != nil {
		t.Fatal(err)
	}
	if err := st.PutOffice(ctx, orgA, offices.OfficeRow{DepartmentID: "d1", Visibility: offices.Private, CreatedAt: now, UpdatedAt: now.Add(time.Second)}); err != nil {
		t.Fatal(err)
	}
	rows, err := st.ListOffices(ctx, orgA)
	if err != nil || len(rows) != 1 || rows[0].Visibility != offices.Private {
		t.Fatalf("offices = %+v %v", rows, err)
	}
	if rows, _ := st.ListOffices(ctx, orgB); len(rows) != 0 {
		t.Fatalf("other org sees offices: %+v", rows)
	}
	for _, u := range []string{"u1", "u2"} {
		if err := st.PutMember(ctx, orgA, offices.MemberRow{OfficeID: "d1", UserID: u, Role: offices.RoleMember, AddedAt: now}); err != nil {
			t.Fatal(err)
		}
	}
	if err := st.PutMember(ctx, orgA, offices.MemberRow{OfficeID: "d1", UserID: "u1", Role: offices.RoleLead, AddedAt: now}); err != nil {
		t.Fatal(err)
	}
	ms, _ := st.ListMembers(ctx, orgA)
	if len(ms) != 2 || ms[0].UserID != "u1" || ms[0].Role != offices.RoleLead {
		t.Fatalf("members = %+v", ms)
	}
	if err := st.DeleteMember(ctx, orgA, "d1", "u9"); !errors.Is(err, domain.ErrNotFound) {
		t.Fatalf("delete missing member: %v", err)
	}
	a := offices.AgentAccess{AgentID: "a1", OwnerKind: offices.OwnerPerson, OwnerID: "u1", HomeOffice: "d1", Visibility: offices.VisPeople,
		Shares: []offices.Share{{UserID: "u2", Level: offices.ShareEdit}}, UpdatedBy: "u1", UpdatedAt: now}
	if err := st.PutAgentAccess(ctx, orgA, a); err != nil {
		t.Fatal(err)
	}
	as, _ := st.ListAgentAccess(ctx, orgA)
	if len(as) != 1 || as[0].HomeOffice != "d1" || len(as[0].Shares) != 1 || as[0].Shares[0].Level != offices.ShareEdit {
		t.Fatalf("access = %+v", as)
	}
	if as, _ := st.ListAgentAccess(ctx, orgB); len(as) != 0 {
		t.Fatal("other org sees agent access")
	}
	if err := st.DeleteAgentAccess(ctx, orgA, "a1"); err != nil {
		t.Fatal(err)
	}
	if as, _ := st.ListAgentAccess(ctx, orgA); len(as) != 0 {
		t.Fatal("access not deleted")
	}
	// who answers for each agent (migration 920): upsert, per organization, deletable, a missing row is not an error
	if err := st.PutResponsible(ctx, orgA, offices.Responsible{AgentID: "a1", UserID: "u1", Lead: true, AssignedBy: "u9", AssignedAt: now}); err != nil {
		t.Fatal(err)
	}
	if err := st.PutResponsible(ctx, orgA, offices.Responsible{AgentID: "a1", UserID: "u2", AssignedBy: "u1", AssignedAt: now}); err != nil {
		t.Fatal(err)
	}
	rs, _ := st.ListResponsible(ctx, orgA)
	if len(rs) != 1 || rs[0].UserID != "u2" || rs[0].Lead || rs[0].AssignedBy != "u1" || !rs[0].AssignedAt.Equal(now) {
		t.Fatalf("responsible = %+v", rs)
	}
	if rs, _ := st.ListResponsible(ctx, orgB); len(rs) != 0 {
		t.Fatal("other org sees the responsible")
	}
	if err := st.DeleteResponsible(ctx, orgA, "a1"); err != nil {
		t.Fatal(err)
	}
	if err := st.DeleteResponsible(ctx, orgA, "a1"); err != nil {
		t.Fatalf("delete of a missing row: %v", err)
	}
	if rs, _ := st.ListResponsible(ctx, orgA); len(rs) != 0 {
		t.Fatal("responsible not deleted")
	}
	ao := offices.AgentOffice{AgentID: "a1", OfficeID: "d1", GrantedBy: "u1", CreatedAt: now}
	if err := st.PutAgentOffice(ctx, orgA, ao); err != nil {
		t.Fatal(err)
	}
	acc := now.Add(time.Minute)
	ao.AcceptedBy, ao.AcceptedAt = "u2", &acc
	if err := st.PutAgentOffice(ctx, orgA, ao); err != nil {
		t.Fatal(err)
	}
	if aos, err := st.ListAgentOffices(ctx, orgA); err != nil || len(aos) != 1 || !aos[0].Accepted() || aos[0].AcceptedAt == nil {
		t.Fatalf("agent offices = %+v %v", aos, err)
	}
	if aos, _ := st.ListAgentOffices(ctx, orgB); len(aos) != 0 {
		t.Fatal("other org sees agent offices")
	}
	for i := 0; i < 2; i++ { // deleting a missing row is not an error
		if err := st.DeleteAgentOffice(ctx, orgA, "a1", "d1"); err != nil {
			t.Fatal(err)
		}
	}
	if aos, _ := st.ListAgentOffices(ctx, orgA); len(aos) != 0 {
		t.Fatal("agent office not deleted")
	}
	n1 := offices.Note{ID: "n1", Scope: offices.ScopeOffice, OwnerRef: "d1", Text: "Usamos la plantilla A", CreatedBy: "u1", CreatedAt: now}
	n2 := offices.Note{ID: "n2", Scope: offices.ScopeCompany, Text: "Usamos la plantilla A", PromotedFrom: "n1", CreatedBy: "u1", CreatedAt: now.Add(time.Second)}
	for _, n := range []offices.Note{n1, n2} {
		if err := st.PutNote(ctx, orgA, n); err != nil {
			t.Fatal(err)
		}
	}
	if ns, _ := st.ListNotes(ctx, orgA, "", ""); len(ns) != 2 || ns[0].ID != "n2" || ns[0].PromotedFrom != "n1" {
		t.Fatalf("notes = %+v", ns)
	}
	if ns, _ := st.ListNotes(ctx, orgA, offices.ScopeOffice, "d1"); len(ns) != 1 {
		t.Fatalf("office notes = %+v", ns)
	}
	if err := st.DeleteNote(ctx, orgA, "n1", "u1"); err != nil {
		t.Fatal(err)
	}
	if err := st.DeleteNote(ctx, orgA, "n1", "u1"); !errors.Is(err, domain.ErrNotFound) {
		t.Fatalf("delete twice: %v", err)
	}
	if ns, _ := st.ListNotes(ctx, orgA, offices.ScopeOffice, ""); len(ns) != 0 {
		t.Fatal("deleted note still listed")
	}
	if ns, _ := st.ListNotes(ctx, orgB, "", ""); len(ns) != 0 {
		t.Fatal("other org sees notes")
	}
	// personal memory (migration 841): agent, correction, the switch and forgetting everything
	p1 := offices.Note{ID: "p1", Scope: offices.ScopePerson, OwnerRef: "u1", Text: "Prefiero respuestas cortas", CreatedBy: "u1", CreatedAt: now, AgentID: "a1"}
	p2 := offices.Note{ID: "p2", Scope: offices.ScopePerson, OwnerRef: "u1", Text: "Firmo como Lic. Uno", CreatedBy: "u1", CreatedAt: now.Add(time.Second)}
	p3 := offices.Note{ID: "p3", Scope: offices.ScopePerson, OwnerRef: "u2", Text: "Otra persona", CreatedBy: "u2", CreatedAt: now}
	for _, n := range []offices.Note{p1, p2, p3} {
		if err := st.PutNote(ctx, orgA, n); err != nil {
			t.Fatal(err)
		}
	}
	if ns, _ := st.ListNotes(ctx, orgA, offices.ScopePerson, "u1"); len(ns) != 2 || ns[1].AgentID != "a1" || ns[0].EditedAt != nil {
		t.Fatalf("personal notes = %+v", ns)
	}
	if err := st.UpdateNote(ctx, orgA, "p1", "Prefiero tres lineas", now.Add(time.Minute)); err != nil {
		t.Fatal(err)
	}
	if ns, _ := st.ListNotes(ctx, orgA, offices.ScopePerson, "u1"); ns[1].Text != "Prefiero tres lineas" || ns[1].EditedAt == nil {
		t.Fatalf("edited = %+v", ns)
	}
	if err := st.UpdateNote(ctx, orgA, "nope", "x", now); !errors.Is(err, domain.ErrNotFound) {
		t.Fatalf("update missing: %v", err)
	}
	if on, err := st.PersonMemoryOn(ctx, orgA, "u1"); err != nil || !on {
		t.Fatalf("default is on: %v %v", on, err)
	}
	if err := st.SetPersonMemory(ctx, orgA, "u1", false); err != nil {
		t.Fatal(err)
	}
	if on, _ := st.PersonMemoryOn(ctx, orgA, "u1"); on {
		t.Fatal("switched off")
	}
	if on, _ := st.PersonMemoryOn(ctx, orgA, "u2"); !on {
		t.Fatal("u2 is not u1")
	}
	if on, _ := st.PersonMemoryOn(ctx, orgB, "u1"); !on {
		t.Fatal("the switch is per organization")
	}
	if err := st.SetPersonMemory(ctx, orgA, "u1", true); err != nil {
		t.Fatal(err)
	}
	if c, err := st.DeletePersonNotes(ctx, orgA, "u1", "u1"); err != nil || c != 2 {
		t.Fatalf("forget all = %d %v", c, err)
	}
	if ns, _ := st.ListNotes(ctx, orgA, offices.ScopePerson, ""); len(ns) != 1 || ns[0].ID != "p3" {
		t.Fatalf("only u1's are forgotten: %+v", ns)
	}
	if err := st.UpdateNote(ctx, orgA, "p1", "x", now); !errors.Is(err, domain.ErrNotFound) {
		t.Fatalf("a deleted note is not edited: %v", err)
	}
	if err := st.DeleteOffice(ctx, orgA, "d1"); err != nil {
		t.Fatal(err)
	}
	if ms, _ := st.ListMembers(ctx, orgA); len(ms) != 0 {
		t.Fatal("members survive their office")
	}
	if err := st.DeleteOffice(ctx, orgA, "d1"); !errors.Is(err, domain.ErrNotFound) {
		t.Fatalf("delete missing office: %v", err)
	}
}
