package pilots

import (
	"context"
	"errors"
	"testing"
	"time"

	"aiworkforce/backend/internal/legalhold"
)

type fakeData struct {
	held, pending bool
	fail          error
	calls         []time.Duration
	at            time.Time
}

func (f *fakeData) Inspect(_ context.Context, _ string, after time.Duration) (Inspection, error) {
	return Inspection{Held: f.held, Pending: f.pending, At: f.at.Add(after)}, nil
}

func (f *fakeData) Schedule(_ context.Context, _, _ string, after time.Duration) (time.Time, error) {
	f.calls = append(f.calls, after)
	if f.fail != nil {
		return time.Time{}, f.fail
	}
	return f.at.Add(after), nil
}

func TestEndRunsTheDataHandlingOfTheContract(t *testing.T) {
	for name, tc := range map[string]struct {
		handling  string
		keep      int
		wantAfter time.Duration
		export    bool
	}{
		"delete":             {DataDelete, 30, 0, false},
		"export_then_delete": {DataExportDelete, 45, 45 * 24 * time.Hour, true},
		"keep_per_contract":  {DataKeep, 90, 90 * 24 * time.Hour, true},
	} {
		e := newEnv()
		fd := &fakeData{at: t0}
		e.svc.Data = fd
		var told *DataResult
		e.svc.Ended = func(_ context.Context, _ string, _ Pilot, r DataResult) { told = &r }
		p := e.create(t, func(i *Input) { i.DataHandling, i.KeepDays = tc.handling, tc.keep })
		prev, err := e.svc.EndPreview(ctx, "org1", p.ID)
		if err != nil || !prev.Available || prev.Export != tc.export || len(fd.calls) != 0 {
			t.Fatalf("%s preview: %+v %v calls=%v (a preview never schedules)", name, prev, err, fd.calls)
		}
		x, err := e.svc.Decide(ctx, "org1", "boss", p.ID, DecideInput{Outcome: DecideEnd})
		if err != nil {
			t.Fatal(err)
		}
		d := x.Decisions[len(x.Decisions)-1].Data
		if len(fd.calls) != 1 || fd.calls[0] != tc.wantAfter || d == nil || !d.Scheduled || !d.DeleteAt.Equal(t0.Add(tc.wantAfter)) || told == nil || !told.Scheduled {
			t.Fatalf("%s: calls=%v data=%+v", name, fd.calls, d)
		}
		if got, _ := e.svc.Get(ctx, "org1", p.ID); got.Decisions[0].Data == nil || !got.Decisions[0].Data.Scheduled {
			t.Fatalf("%s: the result is stored with the decision", name)
		}
		if e.au.has("pilot.data_handling") != 1 {
			t.Fatalf("%s: the data handling is audited", name)
		}
	}
}

func TestLegalHoldStopsTheDeletionButNotTheEnd(t *testing.T) {
	for name, fd := range map[string]*fakeData{"hold known beforehand": {held: true, at: t0}, "hold opened meanwhile": {fail: legalhold.ErrHeld, at: t0}} {
		e := newEnv()
		e.svc.Data = fd
		p := e.create(t, nil)
		x, err := e.svc.Decide(ctx, "org1", "boss", p.ID, DecideInput{Outcome: DecideEnd})
		if err != nil || x.Status != StatusEnded {
			t.Fatalf("%s: %+v %v", name, x, err)
		}
		d := x.Decisions[0].Data
		if d == nil || !d.Held || d.Scheduled {
			t.Fatalf("%s: %+v", name, d)
		}
		if name == "hold known beforehand" && len(fd.calls) != 0 {
			t.Fatalf("a held organization is not even asked to schedule: %v", fd.calls)
		}
	}
}

func TestDataHandlingNeverRunsForExtendOrConvertAndToleratesFailures(t *testing.T) {
	e := newEnv()
	fd := &fakeData{at: t0}
	e.svc.Data = fd
	p := e.create(t, nil)
	if _, err := e.svc.Decide(ctx, "org1", "boss", p.ID, DecideInput{Outcome: DecideExtend, NewDecisionDate: "2027-02-20"}); err != nil {
		t.Fatal(err)
	}
	if _, err := e.svc.Decide(ctx, "org1", "fin", p.ID, DecideInput{Outcome: DecideConvert}); err != nil {
		t.Fatal(err)
	}
	if len(fd.calls) != 0 {
		t.Fatalf("extend and convert keep the data: %v", fd.calls)
	}
	if _, err := e.svc.EndPreview(ctx, "org1", p.ID); !errors.Is(err, ErrNotOpen) {
		t.Fatalf("a decided pilot has no preview: %v", err)
	}
	// a failure of the lifecycle is recorded and never loses the decision
	e2 := newEnv()
	e2.svc.Data = &fakeData{at: t0, fail: errors.New("db down")}
	p2 := e2.create(t, nil)
	x, err := e2.svc.Decide(ctx, "org1", "boss", p2.ID, DecideInput{Outcome: DecideEnd})
	if err != nil || x.Status != StatusEnded || x.Decisions[0].Data == nil || x.Decisions[0].Data.Error == "" || x.Decisions[0].Data.Scheduled {
		t.Fatalf("%+v %v", x, err)
	}
	// an already pending deletion is respected
	e3 := newEnv()
	fd3 := &fakeData{at: t0, pending: true}
	e3.svc.Data = fd3
	p3 := e3.create(t, nil)
	y, _ := e3.svc.Decide(ctx, "org1", "boss", p3.ID, DecideInput{Outcome: DecideEnd})
	if len(fd3.calls) != 0 || !y.Decisions[0].Data.AlreadyPending {
		t.Fatalf("%+v %v", y.Decisions[0].Data, fd3.calls)
	}
	// without a lifecycle (demo) the contract is shown, not executed
	e4 := newEnv()
	p4 := e4.create(t, nil)
	if pr, err := e4.svc.EndPreview(ctx, "org1", p4.ID); err != nil || pr.Available {
		t.Fatalf("%+v %v", pr, err)
	}
	if z, err := e4.svc.Decide(ctx, "org1", "boss", p4.ID, DecideInput{Outcome: DecideEnd}); err != nil || z.Decisions[0].Data.Scheduled {
		t.Fatalf("%+v %v", z, err)
	}
}
