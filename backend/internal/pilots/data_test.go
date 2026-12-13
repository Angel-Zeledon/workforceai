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

const orgName = "Acme Corporación"

// dataEnv is a company that can be erased: the lifecycle, its name and no other use.
func dataEnv(fd *fakeData) *env {
	e := newEnv()
	e.svc.Data = fd
	e.svc.OrgName = func(context.Context, string) (string, error) { return orgName, nil }
	e.svc.OtherUse = func(context.Context, string, Pilot) ([]string, error) { return nil, nil }
	return e
}

// endAsOwner ends the pilot the way the owner does: typing the name of the company.
func endAsOwner() DecideInput {
	return DecideInput{Outcome: DecideEnd, ByOwner: true, ConfirmName: orgName}
}

func TestTheDefaultNeverDeletes(t *testing.T) {
	fd := &fakeData{at: t0}
	e := dataEnv(fd)
	p := e.create(t, nil) // no data handling chosen
	if p.DataHandling != DataKeep || p.Deletes() {
		t.Fatalf("the default is to keep: %+v", p)
	}
	// even an administrator who is not the owner and types nothing can end it: nothing would be deleted
	x, err := e.svc.Decide(ctx, "org1", "admin", p.ID, DecideInput{Outcome: DecideEnd})
	if err != nil || x.Status != StatusEnded || len(fd.calls) != 0 || x.Decisions[0].Data == nil || x.Decisions[0].Data.Scheduled || x.Decisions[0].Data.Deletes {
		t.Fatalf("%+v %v calls=%v", x, err, fd.calls)
	}
	// and keep_per_contract is a keep whatever KeepDays says
	e2 := dataEnv(&fakeData{at: t0})
	p2 := e2.create(t, func(i *Input) { i.DataHandling, i.KeepDays = DataKeep, 90 })
	if _, err := e2.svc.Decide(ctx, "org1", "boss", p2.ID, DecideInput{Outcome: DecideEnd}); err != nil {
		t.Fatal(err)
	}
	if len(e2.svc.Data.(*fakeData).calls) != 0 {
		t.Fatal("keep_per_contract deletes nothing")
	}
}

func TestEndRunsTheDeleteOptionsOfTheContract(t *testing.T) {
	for name, tc := range map[string]struct {
		handling  string
		keep      int
		wantAfter time.Duration
		export    bool
	}{
		"delete":             {DataDelete, 30, 0, false},
		"export_then_delete": {DataExportDelete, 45, 45 * 24 * time.Hour, true},
	} {
		fd := &fakeData{at: t0}
		e := dataEnv(fd)
		var told *DataResult
		e.svc.Ended = func(_ context.Context, _ string, _ Pilot, r DataResult) { told = &r }
		p := e.create(t, func(i *Input) { i.DataHandling, i.KeepDays = tc.handling, tc.keep })
		prev, err := e.svc.EndPreview(ctx, "org1", p.ID)
		if err != nil || !prev.Available || !prev.Deletes || prev.Export != tc.export || len(prev.Blockers) != 0 || len(fd.calls) != 0 {
			t.Fatalf("%s preview: %+v %v calls=%v (a preview never schedules)", name, prev, err, fd.calls)
		}
		x, err := e.svc.Decide(ctx, "org1", "owner", p.ID, endAsOwner())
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

func TestOnlyTheOwnerWhoTypesTheNameCanEndWithDeletion(t *testing.T) {
	for _, handling := range []string{DataDelete, DataExportDelete} {
		fd := &fakeData{at: t0}
		e := dataEnv(fd)
		p := e.create(t, func(i *Input) { i.DataHandling = handling })
		for name, in := range map[string]DecideInput{
			"an administrator, even with the right name": {Outcome: DecideEnd, ByOwner: false, ConfirmName: orgName},
			"the owner without typing the name":          {Outcome: DecideEnd, ByOwner: true},
			"the owner with another name":                {Outcome: DecideEnd, ByOwner: true, ConfirmName: "Otra Empresa"},
			"the owner with the name in lower case":      {Outcome: DecideEnd, ByOwner: true, ConfirmName: "acme corporación"},
		} {
			_, err := e.svc.Decide(ctx, "org1", "someone", p.ID, in)
			want := ErrNameMismatch
			if !in.ByOwner {
				want = ErrOwnerOnly
			}
			if !errors.Is(err, want) {
				t.Errorf("%s (%s): %v, want %v", name, handling, err, want)
			}
		}
		got, _ := e.svc.Get(ctx, "org1", p.ID)
		if !got.Open() || len(got.Decisions) != 0 || len(fd.calls) != 0 {
			t.Fatalf("%s: a refused end changes nothing: %+v calls=%v", handling, got, fd.calls)
		}
		// the owner who types the name can
		if _, err := e.svc.Decide(ctx, "org1", "owner", p.ID, DecideInput{Outcome: DecideEnd, ByOwner: true, ConfirmName: "  " + orgName + " "}); err != nil {
			t.Fatalf("%s: %v", handling, err)
		}
	}
	// without a way to know the name the deletion is refused, never assumed
	e := dataEnv(&fakeData{at: t0})
	e.svc.OrgName = nil
	p := e.create(t, func(i *Input) { i.DataHandling = DataDelete })
	if _, err := e.svc.Decide(ctx, "org1", "owner", p.ID, DecideInput{Outcome: DecideEnd, ByOwner: true, ConfirmName: ""}); !errors.Is(err, ErrNameMismatch) {
		t.Fatalf("no name known: %v", err)
	}
}

func TestACompanyInUseBeyondThePilotIsNeverDeleted(t *testing.T) {
	cases := map[string]struct {
		prep func(e *env)
		want string
	}{
		"a paid plan or departments in use": {func(e *env) {
			e.svc.OtherUse = func(context.Context, string, Pilot) ([]string, error) {
				return []string{BlockPaidPlan, BlockDepartments}, nil
			}
		}, BlockPaidPlan},
		"it could not be checked": {func(e *env) {
			e.svc.OtherUse = func(context.Context, string, Pilot) ([]string, error) { return nil, errors.New("db down") }
		}, BlockUnverified},
		"no way to check": {func(e *env) { e.svc.OtherUse = nil }, BlockUnverified},
		"a converted pilot": {func(e *env) {
			q := e.create(t0test(t), nil)
			if _, err := e.svc.Decide(ctx, "org1", "fin", q.ID, DecideInput{Outcome: DecideConvert}); err != nil {
				panic(err)
			}
		}, BlockConverted},
		"another open pilot": {func(e *env) { e.create(t0test(t), nil) }, BlockOtherPilot},
	}
	for name, tc := range cases {
		fd := &fakeData{at: t0}
		e := dataEnv(fd)
		p := e.create(t, func(i *Input) { i.DataHandling = DataDelete })
		tc.prep(e)
		prev, err := e.svc.EndPreview(ctx, "org1", p.ID)
		if err != nil || len(prev.Blockers) == 0 {
			t.Fatalf("%s: the preview shows the reasons: %+v %v", name, prev, err)
		}
		_, err = e.svc.Decide(ctx, "org1", "owner", p.ID, endAsOwner())
		var be *BlockedError
		if !errors.As(err, &be) || !errors.Is(err, ErrConflict) {
			t.Fatalf("%s: %v", name, err)
		}
		found := false
		for _, r := range be.Reasons {
			found = found || r == tc.want
		}
		if !found {
			t.Fatalf("%s: reasons %v lack %s", name, be.Reasons, tc.want)
		}
		if got, _ := e.svc.Get(ctx, "org1", p.ID); !got.Open() || len(fd.calls) != 0 {
			t.Fatalf("%s: nothing changed: %+v calls=%v", name, got, fd.calls)
		}
	}
	// the same company can still END a pilot that keeps its data: only the deletion is blocked
	e := dataEnv(&fakeData{at: t0})
	e.svc.OtherUse = func(context.Context, string, Pilot) ([]string, error) { return []string{BlockPaidPlan}, nil }
	p := e.create(t, nil)
	if _, err := e.svc.Decide(ctx, "org1", "admin", p.ID, DecideInput{Outcome: DecideEnd}); err != nil {
		t.Fatalf("ending with keep is always possible: %v", err)
	}
}

// t0test lets a table of cases create pilots on the env they are given.
func t0test(t *testing.T) *testing.T { return t }

func TestLegalHoldStopsTheDeletionButNotTheEnd(t *testing.T) {
	for name, fd := range map[string]*fakeData{"hold known beforehand": {held: true, at: t0}, "hold opened meanwhile": {fail: legalhold.ErrHeld, at: t0}} {
		e := dataEnv(fd)
		p := e.create(t, func(i *Input) { i.DataHandling = DataExportDelete })
		x, err := e.svc.Decide(ctx, "org1", "owner", p.ID, endAsOwner())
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
	fd := &fakeData{at: t0}
	e := dataEnv(fd)
	p := e.create(t, func(i *Input) { i.DataHandling = DataDelete })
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
	e2 := dataEnv(&fakeData{at: t0, fail: errors.New("db down")})
	p2 := e2.create(t, func(i *Input) { i.DataHandling = DataDelete })
	x, err := e2.svc.Decide(ctx, "org1", "owner", p2.ID, endAsOwner())
	if err != nil || x.Status != StatusEnded || x.Decisions[0].Data == nil || x.Decisions[0].Data.Error == "" || x.Decisions[0].Data.Scheduled {
		t.Fatalf("%+v %v", x, err)
	}
	// an already pending deletion is respected
	fd3 := &fakeData{at: t0, pending: true}
	e3 := dataEnv(fd3)
	p3 := e3.create(t, func(i *Input) { i.DataHandling = DataDelete })
	y, err := e3.svc.Decide(ctx, "org1", "owner", p3.ID, endAsOwner())
	if err != nil || len(fd3.calls) != 0 || !y.Decisions[0].Data.AlreadyPending {
		t.Fatalf("%+v %v %v", y.Decisions, err, fd3.calls)
	}
	// without a lifecycle (demo) the contract is shown, not executed, and nothing needs confirming
	e4 := newEnv()
	p4 := e4.create(t, func(i *Input) { i.DataHandling = DataDelete })
	if pr, err := e4.svc.EndPreview(ctx, "org1", p4.ID); err != nil || pr.Available {
		t.Fatalf("%+v %v", pr, err)
	}
	if z, err := e4.svc.Decide(ctx, "org1", "boss", p4.ID, DecideInput{Outcome: DecideEnd}); err != nil || z.Decisions[0].Data.Scheduled {
		t.Fatalf("%+v %v", z, err)
	}
}
