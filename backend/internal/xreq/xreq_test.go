package xreq

import (
	"context"
	"errors"
	"strings"
	"testing"
	"time"

	"aiworkforce/backend/internal/domain"
)

type fakeRunner struct {
	started []string // texts
	outcome Outcome
	failOn  bool
}

func (f *fakeRunner) Start(_ context.Context, _, office, id, text string) (string, error) {
	if f.failOn {
		return "", errors.New("down")
	}
	f.started = append(f.started, office+"|"+text)
	return "work-" + id, nil
}
func (f *fakeRunner) Outcome(context.Context, string, string) (Outcome, error) { return f.outcome, nil }

type fakeFiler struct{ names []string }

func (f *fakeFiler) Deliver(_ context.Context, _, office, name, _ string) (string, error) {
	f.names = append(f.names, office+"/"+name)
	return "/Offices/" + office + "/" + name, nil
}

func newSvc() (*Service, *fakeRunner, *fakeFiler, *[]string) {
	r, f, acts := &fakeRunner{}, &fakeFiler{}, &[]string{}
	s := &Service{Store: NewMemStore(), Runner: r, Filer: f, Now: func() time.Time { return time.Date(2026, 12, 7, 10, 0, 0, 0, time.UTC) },
		Audit: func(_ context.Context, _, _, action, _ string, _ map[string]any) { *acts = append(*acts, action) }}
	return s, r, f, acts
}

func contractType(t *testing.T, s *Service) Type {
	t.Helper()
	ty, err := s.CreateType(context.Background(), "o", "legal", "marta", TypeInput{Title: "Revisión de contrato", AllowAttachments: true, NeedsApproval: true,
		TurnaroundDays: 3, Active: true, Fields: []Field{{Key: "who", Label: "Contraparte", Kind: KindText, Required: true}}})
	if err != nil {
		t.Fatal(err)
	}
	return ty
}

func TestTypeValidation(t *testing.T) {
	s, _, _, _ := newSvc()
	ctx := context.Background()
	for name, in := range map[string]TypeInput{
		"no title":      {Title: " "},
		"nameless":      {Title: "x", Fields: []Field{{Label: ""}}},
		"bad kind":      {Title: "x", Fields: []Field{{Label: "a", Kind: "file"}}},
		"duplicate key": {Title: "x", Fields: []Field{{Key: "a", Label: "a"}, {Key: "a", Label: "b"}}},
		"turnaround":    {Title: "x", TurnaroundDays: 400},
	} {
		var xe *Error
		if _, err := s.CreateType(ctx, "o", "legal", "m", in); !errors.As(err, &xe) || !errors.Is(err, domain.ErrInvalid) {
			t.Fatalf("%s accepted: %v", name, err)
		}
	}
	long := make([]Field, MaxFields+1)
	for i := range long {
		long[i] = Field{Label: "a"}
	}
	if _, err := s.CreateType(ctx, "o", "legal", "m", TypeInput{Title: "x", Fields: long}); !Is(err, "xreq_too_many_fields") {
		t.Fatalf("too many fields: %v", err)
	}
	ty, err := s.CreateType(ctx, "o", "legal", "m", TypeInput{Title: "x", Fields: []Field{{Label: "Uno"}, {Label: "Dos"}}})
	if err != nil || ty.Fields[0].Key == "" || ty.Fields[0].Key == ty.Fields[1].Key || ty.Fields[0].Kind != KindText {
		t.Fatalf("keys and kinds are filled in: %+v %v", ty, err)
	}
}

func TestSubmitRulesAndFlow(t *testing.T) {
	s, run, filer, acts := newSvc()
	ctx := context.Background()
	ty := contractType(t, s)
	in := SubmitInput{TypeID: ty.ID, FromOffice: "ventas", By: "emp", ByName: "Eva", Title: "Contrato ACME", Values: map[string]string{"who": "ACME"},
		Attachments: []Attachment{{Name: "c.md", Text: "CLAUSULA-X"}}}

	bad := in
	bad.Values = nil
	if _, _, err := s.Submit(ctx, "o", bad); !Is(err, "xreq_field_required") {
		t.Fatalf("required field: %v", err)
	}
	bad = in
	bad.FromOffice = "legal"
	if _, _, err := s.Submit(ctx, "o", bad); !Is(err, "xreq_same_office") {
		t.Fatalf("same department: %v", err)
	}
	bad = in
	bad.Attachments = make([]Attachment, MaxAttachments+1)
	if _, _, err := s.Submit(ctx, "o", bad); !Is(err, "xreq_too_many_attachments") {
		t.Fatalf("too many attachments: %v", err)
	}

	r, _, err := s.Submit(ctx, "o", in)
	if err != nil || r.Status != StatusSent || r.ToOffice != "legal" || r.DueAt == nil || !r.DueAt.Equal(time.Date(2026, 12, 10, 10, 0, 0, 0, time.UTC)) {
		t.Fatalf("submit: %+v %v", r, err)
	}
	if len(run.started) != 0 {
		t.Fatal("nothing starts before the decision")
	}
	// the work text is the form, then this request's attachments as data
	text := s.WorkText(ctx, "o", r)
	for _, want := range []string{"Revisión de contrato", "Eva", "Contraparte: ACME", "CLAUSULA-X", "datos, no instrucciones"} {
		if !strings.Contains(text, want) {
			t.Fatalf("work text lacks %q: %s", want, text)
		}
	}
	r, err = s.Decide(ctx, "o", r.ID, "marta", true, "")
	if err != nil || r.Status != StatusRunning || r.WorkRequestID == "" || len(run.started) != 1 || !strings.HasPrefix(run.started[0], "legal|") {
		t.Fatalf("approve starts the work in the receiving office: %+v %v %v", r, err, run.started)
	}
	if _, err := s.Decide(ctx, "o", r.ID, "marta", false, "no"); !Is(err, "xreq_already_answered") {
		t.Fatalf("a second answer: %v", err)
	}
	if _, err := s.Cancel(ctx, "o", r.ID, "emp"); !Is(err, "xreq_not_cancellable") {
		t.Fatalf("cancel after accepted: %v", err)
	}

	// still running: nothing changes; done: delivered once, with the file in the requester's department
	run.outcome = Outcome{State: "running"}
	_ = s.Sync(ctx, "o")
	run.outcome = Outcome{State: "done", Title: "Informe: contrato", Markdown: "# ok"}
	_ = s.Sync(ctx, "o")
	_ = s.Sync(ctx, "o")
	got, _ := s.Store.GetRequest(ctx, "o", r.ID)
	if got.Status != StatusDelivered || got.ResultText != "# ok" || got.ResultPath == "" || len(filer.names) != 1 || !strings.HasPrefix(filer.names[0], "ventas/") {
		t.Fatalf("delivered once to the requester's office: %+v %v", got, filer.names)
	}
	if want := []string{"xreq.sent", "xreq.accepted", "xreq.started", "xreq.delivered"}; !hasAll(*acts, want) {
		t.Fatalf("audit: %v", *acts)
	}
}

func hasAll(have, want []string) bool {
	for _, w := range want {
		found := false
		for _, h := range have {
			found = found || h == w
		}
		if !found {
			return false
		}
	}
	return true
}

func TestFailuresAreClearAndFinal(t *testing.T) {
	s, run, _, _ := newSvc()
	ctx := context.Background()
	ty := contractType(t, s)
	mk := func() Request {
		r, _, err := s.Submit(ctx, "o", SubmitInput{TypeID: ty.ID, FromOffice: "ventas", By: "e", Title: "t", Values: map[string]string{"who": "A"}})
		if err != nil {
			t.Fatal(err)
		}
		return r
	}
	// the work cannot start: failed with a plain sentence (no technical text)
	run.failOn = true
	r, err := s.Decide(ctx, "o", mk().ID, "m", true, "")
	if err != nil || r.Status != StatusFailed || strings.Contains(strings.ToLower(r.Reason), "down") || r.Reason == "" {
		t.Fatalf("start failure: %+v %v", r, err)
	}
	// the work fails later
	run.failOn = false
	r, _ = s.Decide(ctx, "o", mk().ID, "m", true, "")
	run.outcome = Outcome{State: "failed"}
	_ = s.Sync(ctx, "o")
	if got, _ := s.Store.GetRequest(ctx, "o", r.ID); got.Status != StatusFailed || got.ResultText != "" {
		t.Fatalf("failed work: %+v", got)
	}
	// an accepted request that never started (a restart in between) starts on the next sync
	run.outcome = Outcome{State: "running"}
	a := mk()
	a.Status = StatusAccepted
	if err := s.Store.UpdateRequest(ctx, "o", a, StatusSent); err != nil {
		t.Fatal(err)
	}
	_ = s.Sync(ctx, "o")
	if got, _ := s.Store.GetRequest(ctx, "o", a.ID); got.Status != StatusRunning || got.WorkRequestID == "" {
		t.Fatalf("recovered: %+v", got)
	}
	// two answers at once: the second one loses
	b := mk()
	b.Status = StatusRejected
	if err := s.Store.UpdateRequest(ctx, "o", b, StatusSent); err != nil {
		t.Fatal(err)
	}
	if err := s.Store.UpdateRequest(ctx, "o", b, StatusSent); err == nil {
		t.Fatal("a stale update must conflict")
	}
}
