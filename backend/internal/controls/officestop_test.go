package controls

import (
	"context"
	"errors"
	"testing"
)

// A tree: general > fin > ap > ap-nat ; general > ventas.
type fakeTree struct{ agents map[string]string }

var chains = map[string][]string{
	"general": {"general"},
	"fin":     {"fin", "general"},
	"ap":      {"ap", "fin", "general"},
	"ap-nat":  {"ap-nat", "ap", "fin", "general"},
	"ventas":  {"ventas", "general"},
}

func (f fakeTree) AgentOffice(_ context.Context, _, agent string) string { return f.agents[agent] }
func (f fakeTree) Chain(_ context.Context, _, o string) []string         { return chains[o] }
func (f fakeTree) Exists(_ context.Context, _, o string) bool            { _, ok := chains[o]; return ok }

func officeSvc() (*Service, *MemStore) {
	st := NewMemStore()
	s := New(st, nil, nil)
	s.Offices = fakeTree{agents: map[string]string{"a-fin": "fin", "a-nat": "ap-nat", "a-ventas": "ventas", "a-gen": "general"}}
	return s, st
}

func TestStoppedOfficeStopsItsBranchOnly(t *testing.T) {
	s, _ := officeSvc()
	ctx := context.Background()
	for _, a := range []string{"a-fin", "a-nat", "a-ventas", "a-gen"} {
		if v := s.Admit(ctx, "o", a); !v.Allowed {
			t.Fatalf("%s must run before any stop: %+v", a, v)
		}
	}
	if _, err := s.StopOffice(ctx, "o", "ap", "revisión de proveedores", "lider"); err != nil {
		t.Fatal(err)
	}
	// the department and the ones below it stop, the ones above and beside it do not
	if v := s.Admit(ctx, "o", "a-nat"); v.Allowed || v.Code != CodeOfficeStopped {
		t.Errorf("a subdepartment must stop: %+v", v)
	}
	for _, a := range []string{"a-fin", "a-ventas", "a-gen"} {
		if v := s.Admit(ctx, "o", a); !v.Allowed {
			t.Errorf("%s must keep running: %+v", a, v)
		}
	}
	// the tool check (the gateway) and the read-only question see it too, with or without side effects
	for _, side := range []bool{false, true} {
		if v := s.CheckTool(ctx, "o", "a-nat", "email", "send", side); v.Allowed || v.Code != CodeOfficeStopped {
			t.Errorf("a tool call of a stopped department (side=%v): %+v", side, v)
		}
	}
	// stopping a department above stops everything under it, and resuming the lower one does not lift it
	if _, err := s.StopOffice(ctx, "o", "fin", "incidente", "dir"); err != nil {
		t.Fatal(err)
	}
	if err := s.ResumeOffice(ctx, "o", "ap", "ya", "lider"); err != nil {
		t.Fatal(err)
	}
	if v := s.Admit(ctx, "o", "a-nat"); v.Allowed {
		t.Error("the stop of the department above must keep holding")
	}
	if err := s.ResumeOffice(ctx, "o", "fin", "ok", "dir"); err != nil {
		t.Fatal(err)
	}
	if v := s.Admit(ctx, "o", "a-nat"); !v.Allowed {
		t.Errorf("everything resumed: %+v", v)
	}
}

func TestStoppingGeneralStopsEveryone(t *testing.T) {
	s, _ := officeSvc()
	ctx := context.Background()
	if _, err := s.StopOffice(ctx, "o", "general", "auditoría", "dir"); err != nil {
		t.Fatal(err)
	}
	for _, a := range []string{"a-fin", "a-nat", "a-ventas", "a-gen"} {
		if v := s.Admit(ctx, "o", a); v.Allowed {
			t.Errorf("%s runs with the whole company stopped", a)
		}
	}
}

// What is asked FROM a stopped department does not run either, whichever agent answers (the assistant, a trigger).
func TestRequestFromAStoppedOfficeIsRefused(t *testing.T) {
	s, _ := officeSvc()
	type key struct{}
	s.ContextOffice = func(ctx context.Context) string { o, _ := ctx.Value(key{}).(string); return o }
	if _, err := s.StopOffice(context.Background(), "o", "ap", "x", "l"); err != nil {
		t.Fatal(err)
	}
	ctx := context.WithValue(context.Background(), key{}, "ap-nat")
	if v := s.Admit(ctx, "o", "a-ventas"); v.Allowed || v.Code != CodeOfficeStopped {
		t.Errorf("an agent of another department asked from a stopped one: %+v", v)
	}
	if v := s.Check(ctx, "o", "", false); v.Allowed {
		t.Errorf("a call without an agent from a stopped department: %+v", v)
	}
	if v := s.Admit(context.WithValue(context.Background(), key{}, "ventas"), "o", "a-ventas"); !v.Allowed {
		t.Errorf("a request from another department: %+v", v)
	}
}

func TestOfficeStopRules(t *testing.T) {
	s, st := officeSvc()
	ctx := context.Background()
	if _, err := s.StopOffice(ctx, "o", "ap", "  ", "l"); !errors.Is(err, ErrNoReason) {
		t.Errorf("a reason is required: %v", err)
	}
	if _, err := s.StopOffice(ctx, "o", "nope", "x", "l"); !errors.Is(err, ErrInvalid) {
		t.Errorf("an unknown department: %v", err)
	}
	// fails closed: if the stops cannot be read, nothing runs
	if _, err := s.StopOffice(ctx, "o", "ap", "x", "l"); err != nil {
		t.Fatal(err)
	}
	s.forgetStops("o")
	st.Fail = errors.New("db down")
	if v := s.Admit(ctx, "o", "a-ventas"); v.Allowed {
		t.Error("an unreadable store must deny")
	}
	st.Fail = nil
	// audited
	var audited []string
	s.Audit = func(_ context.Context, _, _, action, _, _ string, _ map[string]any) {
		audited = append(audited, action)
	}
	_, _ = s.StopOffice(ctx, "o", "ventas", "y", "l")
	_ = s.ResumeOffice(ctx, "o", "ventas", "z", "l")
	if len(audited) != 2 || audited[0] != "control.office_stop" || audited[1] != "control.office_resume" {
		t.Errorf("audit: %v", audited)
	}
}
