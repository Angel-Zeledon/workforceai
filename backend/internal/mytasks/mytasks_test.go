package mytasks

import (
	"context"
	"errors"
	"strings"
	"sync"
	"testing"
	"time"

	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/triggers"
)

func TestParseSchedule(t *testing.T) {
	cases := []struct {
		in, cron, instr string
		ok              bool
	}{
		{"cada lunes a las 9 mándame el resumen de ventas de la semana", "0 9 * * 1", "mándame el resumen de ventas de la semana", true},
		{"Todos los días a las 8:30 envíame las noticias del sector", "30 8 * * *", "envíame las noticias del sector", true},
		{"de lunes a viernes a las 7 de la mañana dame la agenda", "0 7 * * 1-5", "dame la agenda", true},
		{"every Friday at 4pm send me the weekly report", "0 16 * * 5", "send me the weekly report", true},
		{"o dia 5 de cada mês às 10 gere o fechamento", "0 10 5 * *", "gere o fechamento", true},
		{"cada mes el día 1 a las 6 prepara el cierre", "0 6 1 * *", "prepara el cierre", true},
		{"cada lunes y miércoles a las 9 revisa pendientes", "0 9 * * 1,3", "revisa pendientes", true},
		{"resume el contrato de Acme", "", "", false},
		{"a las 25 cada lunes haz algo", "", "", false},
		{"el lunes me reuní con ventas", "", "", false},
	}
	for _, c := range cases {
		p, ok := ParseSchedule(c.in, "America/Mexico_City")
		if ok != c.ok {
			t.Fatalf("%q: ok=%v want %v (%+v)", c.in, ok, c.ok, p)
		}
		if !ok {
			continue
		}
		if p.Cron != c.cron {
			t.Errorf("%q: cron %q want %q", c.in, p.Cron, c.cron)
		}
		if p.Instruction != c.instr {
			t.Errorf("%q: instruction %q want %q", c.in, p.Instruction, c.instr)
		}
	}
}

// ---- service ----

type people struct {
	mu   sync.Mutex
	in   map[string]bool // "user|office"
	gone map[string]bool
}

func (p *people) Active(_ context.Context, _, user, office string) bool {
	p.mu.Lock()
	defer p.mu.Unlock()
	return p.in[user+"|"+office] && !p.gone[user]
}

type reqs struct {
	mu   sync.Mutex
	made []triggers.TriggeredRequest
}

func (r *reqs) SubmitTriggered(_ context.Context, _ string, q triggers.TriggeredRequest) (string, error) {
	r.mu.Lock()
	defer r.mu.Unlock()
	r.made = append(r.made, q)
	return "req_1", nil
}
func (r *reqs) AgentWorksFor(_ context.Context, _, agent, office string) (bool, error) {
	return agent == "ventas" && office == "ventas", nil
}

type clock struct{ t time.Time }

func (c *clock) now() time.Time { return c.t }

func setup(t *testing.T) (*Service, *people, *reqs, *clock, *triggers.Service) {
	t.Helper()
	ppl := &people{in: map[string]bool{"ana|ventas": true, "beto|ventas": true, "carla|legal": true}, gone: map[string]bool{}}
	rq := &reqs{}
	clk := &clock{t: time.Date(2026, 12, 6, 12, 0, 0, 0, time.UTC)} // a Sunday
	tr := triggers.New(triggers.Config{Store: triggers.NewMemStore(), Requests: rq, Team: rq, Now: clk.now,
		RequesterActive: func(ctx context.Context, org, user, office string) bool { return ppl.Active(ctx, org, user, office) }})
	svc := New(Config{Store: NewMemStore(), Firer: tr, People: ppl, Agents: rq, Now: clk.now,
		FolderWritable: func(_ context.Context, _, user, p string) bool {
			return user == "ana" && strings.HasPrefix(p, "/ventas/")
		}})
	return svc, ppl, rq, clk, tr
}

func input() Input {
	return Input{Title: "Resumen de ventas", Instruction: "Mándame el resumen de ventas de la semana", Cron: "0 9 * * 1", Timezone: "America/Mexico_City", OfficeID: "ventas"}
}

func TestRunsAsTheOwnerAndOnlyOncePerOccurrence(t *testing.T) {
	svc, _, rq, clk, _ := setup(t)
	ctx := context.Background()
	task, err := svc.Create(ctx, "o", "ana", input())
	if err != nil {
		t.Fatal(err)
	}
	if task.NextAt == nil {
		t.Fatal("next occurrence missing")
	}
	// Monday 2026-12-07 09:00 in Mexico City (UTC-6) = 15:00 UTC
	clk.t = time.Date(2026, 12, 7, 15, 1, 0, 0, time.UTC)
	if n := svc.FireDue(ctx, "o"); n != 1 {
		t.Fatalf("started %d", n)
	}
	if n := svc.FireDue(ctx, "o"); n != 0 {
		t.Fatalf("the same occurrence fired twice: %d", n)
	}
	if len(rq.made) != 1 || rq.made[0].Requester != "ana" || rq.made[0].OfficeID != "ventas" {
		t.Fatalf("not submitted as the owner: %+v", rq.made)
	}
	if !strings.Contains(rq.made[0].Text, "chat") {
		t.Fatalf("destination missing: %s", rq.made[0].Text)
	}
}

func TestScheduleDoesNotOutliveALeaver(t *testing.T) {
	svc, ppl, rq, clk, _ := setup(t)
	ctx := context.Background()
	task, _ := svc.Create(ctx, "o", "ana", input())
	ppl.gone["ana"] = true // she left the company
	clk.t = time.Date(2026, 12, 7, 15, 1, 0, 0, time.UTC)
	if n := svc.FireDue(ctx, "o"); n != 0 {
		t.Fatalf("a leaver's task ran %d times", n)
	}
	if len(rq.made) != 0 {
		t.Fatal("a request was made for a leaver")
	}
	got, _ := svc.Get(ctx, "o", task.ID)
	if got.Enabled || got.PausedReason != PausedOwnerGone {
		t.Fatalf("not stopped: %+v", got)
	}
	// even if she is "back", the stopped task is not hers to resume without a new one
	ppl.gone["ana"] = false
	if _, err := svc.SetEnabled(ctx, "o", "ana", false, task.ID, true); !errors.Is(err, domain.ErrForbidden) {
		t.Fatalf("resume of a stopped task: %v", err)
	}
	if _, err := svc.Update(ctx, "o", "ana", task.ID, input()); !errors.Is(err, domain.ErrForbidden) {
		t.Fatalf("edit of a stopped task: %v", err)
	}
}

func TestTriggerLevelGuardStopsEvenIfTheTaskPassIsSkipped(t *testing.T) {
	// the generic hook of the triggers service refuses a requester who left, whoever calls Fire
	svc, ppl, rq, _, tr := setup(t)
	ctx := context.Background()
	task, _ := svc.Create(ctx, "o", "ana", input())
	ppl.gone["ana"] = true
	out := tr.Fire(ctx, "o", Triggerize(task), triggers.Event{Type: "schedule.tick", IdemKey: "x", Origin: triggers.Origin{Kind: "external"}})
	if out.Started || out.Reason != triggers.SkipRequesterLeft || len(rq.made) != 0 {
		t.Fatalf("%+v", out)
	}
}

func TestOwnershipSharingAndLeaders(t *testing.T) {
	svc, _, _, _, _ := setup(t)
	ctx := context.Background()
	task, _ := svc.Create(ctx, "o", "ana", input())

	if _, err := svc.Update(ctx, "o", "beto", task.ID, input()); !errors.Is(err, domain.ErrForbidden) {
		t.Fatalf("a teammate edited: %v", err)
	}
	if _, err := svc.Share(ctx, "o", "ana", task.ID, []string{"beto"}); err != nil {
		t.Fatal(err)
	}
	if _, err := svc.Share(ctx, "o", "ana", task.ID, []string{"carla"}); err == nil {
		t.Fatal("shared with a person of another department")
	}
	if _, err := svc.Share(ctx, "o", "beto", task.ID, []string{"ana"}); !errors.Is(err, domain.ErrForbidden) {
		t.Fatal("a viewer re-shared")
	}
	// a leader pauses but never resumes or edits
	if _, err := svc.SetEnabled(ctx, "o", "jefa", true, task.ID, false); err != nil {
		t.Fatal(err)
	}
	if _, err := svc.SetEnabled(ctx, "o", "jefa", true, task.ID, true); !errors.Is(err, domain.ErrForbidden) {
		t.Fatal("a leader resumed somebody else's task")
	}
	got, _ := svc.Get(ctx, "o", task.ID)
	if got.PausedReason != PausedByLeader {
		t.Fatal(got.PausedReason)
	}
	if _, err := svc.SetEnabled(ctx, "o", "ana", false, task.ID, true); err != nil {
		t.Fatal(err)
	}
	if err := svc.Delete(ctx, "o", "beto", false, task.ID); !errors.Is(err, domain.ErrForbidden) {
		t.Fatal("a teammate deleted")
	}
	if err := svc.Delete(ctx, "o", "jefa", true, task.ID); err != nil {
		t.Fatal(err)
	}
}

func TestValidation(t *testing.T) {
	svc, _, _, _, _ := setup(t)
	ctx := context.Background()
	bad := input()
	bad.Cron = "* * * * *" // every minute
	if _, err := svc.Create(ctx, "o", "ana", bad); err == nil {
		t.Fatal("a task every minute")
	}
	bad = input()
	bad.OfficeID = "legal" // she is not in Legal
	if _, err := svc.Create(ctx, "o", "ana", bad); !errors.Is(err, domain.ErrForbidden) {
		t.Fatalf("task in a department she is not in: %v", err)
	}
	bad = input()
	bad.AgentID = "legal-bot"
	if _, err := svc.Create(ctx, "o", "ana", bad); err == nil {
		t.Fatal("an agent of another department")
	}
	bad = input()
	bad.Destination = &Destination{Kind: DestinationFiles, Folder: "/legal/secreto"}
	if _, err := svc.Create(ctx, "o", "ana", bad); err == nil {
		t.Fatal("a destination folder she cannot write")
	}
	ok := input()
	ok.Destination = &Destination{Kind: DestinationFiles, Folder: "/ventas/informes"}
	if _, err := svc.Create(ctx, "o", "ana", ok); err != nil {
		t.Fatal(err)
	}
	bad = input()
	bad.Timezone = "local"
	if _, err := svc.Create(ctx, "o", "ana", bad); err == nil {
		t.Fatal("no zone")
	}
	for i := 0; i < MaxPerPerson; i++ {
		_, _ = svc.Create(ctx, "o", "ana", input())
	}
	if _, err := svc.Create(ctx, "o", "ana", input()); err == nil {
		t.Fatal("no cap per person")
	}
}

func TestMissedOccurrencesAreNotRunLate(t *testing.T) {
	svc, _, rq, clk, _ := setup(t)
	ctx := context.Background()
	_, _ = svc.Create(ctx, "o", "ana", input())
	clk.t = time.Date(2026, 12, 7, 20, 0, 0, 0, time.UTC) // five hours after the 09:00 occurrence
	if n := svc.FireDue(ctx, "o"); n != 0 || len(rq.made) != 0 {
		t.Fatalf("ran an old occurrence: %d", n)
	}
}
