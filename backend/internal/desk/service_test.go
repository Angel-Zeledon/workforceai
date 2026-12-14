package desk

import (
	"context"
	"errors"
	"strings"
	"testing"
	"time"
)

// fakeLibrary models a drive with published and private files of two departments. Published() only ever returns what
// the department published: the test then proves nothing else reaches the agent.
type fakeLibrary struct {
	published map[string][]Doc // office -> published documents
	asked     []string
}

func (f *fakeLibrary) Published(_ context.Context, _, office string, _ []string) ([]Doc, error) {
	f.asked = append(f.asked, office)
	return f.published[office], nil
}
func (f *fakeLibrary) CheckPath(_ context.Context, _, office, p string) (string, error) {
	if !strings.HasPrefix(p, "/Oficinas/"+office+"/") {
		return "", ErrInvalid
	}
	return p, nil
}
func (f *fakeLibrary) EnsureFolder(_ context.Context, _, office, _ string) (string, error) {
	return "/Oficinas/" + office + "/" + PublishedFolder, nil
}

type fakeAnswerer struct {
	in   []AnswerInput
	out  AnswerOutput
	err  error
	call func(AnswerInput) AnswerOutput
}

func (f *fakeAnswerer) Answer(_ context.Context, _ string, in AnswerInput) (AnswerOutput, error) {
	f.in = append(f.in, in)
	if f.call != nil {
		return f.call(in), f.err
	}
	return f.out, f.err
}

const org = "org-1"

type rig struct {
	svc  *Service
	lib  *fakeLibrary
	ans  *fakeAnswerer
	log  []string
	note []Question
	now  time.Time
}

func newRig(t *testing.T) *rig {
	t.Helper()
	r := &rig{now: time.Date(2026, 12, 8, 10, 0, 0, 0, time.UTC)}
	r.lib = &fakeLibrary{published: map[string][]Doc{
		"hr": {
			{Name: "Politica de vacaciones.pdf", Path: "/Oficinas/hr/Publicado/vac.pdf", Text: "Politica de vacaciones. Cada persona tiene 15 dias de vacaciones al año. Las vacaciones se solicitan con 10 dias de anticipacion."},
			{Name: "Beneficios.docx", Path: "/Oficinas/hr/Publicado/ben.docx", Text: "Beneficios: seguro medico y bono de transporte."},
		},
	}}
	r.ans = &fakeAnswerer{call: func(in AnswerInput) AnswerOutput {
		return AnswerOutput{Text: "Tienes 15 dias de vacaciones al año.", Cites: []string{in.Passages[0].Doc}}
	}}
	r.svc = &Service{Store: NewMemStore(), Library: r.lib, Answerer: r.ans, Now: func() time.Time { return r.now },
		Audit:  func(_ context.Context, _, _, action, _, _ string, _ map[string]any) { r.log = append(r.log, action) },
		Notify: func(_ context.Context, _ string, q Question) { r.note = append(r.note, q) }}
	ok := func(string) bool { return true }
	if _, err := r.svc.SetSettings(context.Background(), org, "hr", "RR. HH.", "lead", SettingsInput{Enabled: true, AgentID: "rita"}, ok); err != nil {
		t.Fatal(err)
	}
	return r
}

var ana = Person{ID: "ana", Name: "Ana"}

func TestOutsiderGetsAnAnswerCitingOnlyPublishedDocuments(t *testing.T) {
	r := newRig(t)
	// a private file of the department exists in the drive but is not published: the library never returns it
	q, err := r.svc.Ask(context.Background(), org, "hr", "RR. HH.", ana, "¿Cuántos días de vacaciones tengo según la política?")
	if err != nil {
		t.Fatal(err)
	}
	if q.Status != StatusAnsweredAgent || q.Answer == "" {
		t.Fatalf("not answered: %+v", q)
	}
	if len(q.Cites) != 1 || q.Cites[0] != "Politica de vacaciones.pdf" {
		t.Fatalf("cites = %v", q.Cites)
	}
	if len(r.ans.in) != 1 {
		t.Fatalf("answerer calls = %d", len(r.ans.in))
	}
	for _, p := range r.ans.in[0].Passages {
		if p.Doc != "Politica de vacaciones.pdf" && p.Doc != "Beneficios.docx" {
			t.Fatalf("a document that is not published reached the agent: %q", p.Doc)
		}
	}
	if got := strings.Join(r.log, ","); got != "desk.settings_changed,desk.question_asked,desk.answered_by_agent" {
		t.Fatalf("audit = %s", got)
	}
}

func TestTheAnswerNeverCitesWhatTheAgentWasNotGiven(t *testing.T) {
	r := newRig(t)
	r.ans.call = func(AnswerInput) AnswerOutput {
		return AnswerOutput{Text: "Según el expediente de Luis...", Cites: []string{"Nominas privadas.xlsx"}}
	}
	q, err := r.svc.Ask(context.Background(), org, "hr", "RR. HH.", ana, "¿cuántos días de vacaciones hay?")
	if err != nil {
		t.Fatal(err)
	}
	if q.Status != StatusEscalated || q.Answer != "" || len(q.Cites) != 0 {
		t.Fatalf("an answer with an invented citation must not be shown: %+v", q)
	}
}

func TestAnAnswerWithoutCitationIsNotAnAnswer(t *testing.T) {
	r := newRig(t)
	r.ans.call = func(AnswerInput) AnswerOutput { return AnswerOutput{Text: "Creo que 20 dias."} }
	q, _ := r.svc.Ask(context.Background(), org, "hr", "RR. HH.", ana, "¿cuántos días de vacaciones hay?")
	if q.Status != StatusEscalated || q.Reason != ReasonNotInDocs {
		t.Fatalf("%+v", q)
	}
}

func TestWhenTheDocumentsDoNotAnswerItGoesToAPerson(t *testing.T) {
	r := newRig(t)
	r.ans.call = func(AnswerInput) AnswerOutput { return AnswerOutput{Escalate: true, Reason: ReasonNotInDocs} }
	q, err := r.svc.Ask(context.Background(), org, "hr", "RR. HH.", ana, "¿puedo trabajar desde otro país tres meses?")
	if err != nil {
		t.Fatal(err)
	}
	if q.Status != StatusEscalated || q.Reason != ReasonNotInDocs || q.Answer != "" {
		t.Fatalf("%+v", q)
	}
	if !strings.Contains(strings.Join(r.log, ","), "desk.escalated") {
		t.Fatalf("audit = %v", r.log)
	}
	waiting, _ := r.svc.Waiting(context.Background(), org)
	if len(waiting) != 1 || waiting[0].ID != q.ID {
		t.Fatalf("the question must wait for a person of the department: %+v", waiting)
	}
}

func TestSensitiveAndPersonalQuestionsNeverReachTheAgent(t *testing.T) {
	r := newRig(t)
	for _, text := range []string{"Quiero poner una denuncia por acoso", "¿Cuánto es mi sueldo este mes?", "I want to file a complaint about my manager", "Estou grávida, o que devo fazer? gravidez"} {
		q, err := r.svc.Ask(context.Background(), org, "hr", "RR. HH.", ana, text)
		if err != nil {
			t.Fatal(err)
		}
		if q.Status != StatusEscalated || q.Reason != ReasonSensitive {
			t.Fatalf("%q: %+v", text, q)
		}
	}
	if len(r.ans.in) != 0 {
		t.Fatal("the agent must not be asked about sensitive subjects")
	}
}

func TestNothingPublishedPassesTheQuestionOn(t *testing.T) {
	r := newRig(t)
	r.lib.published["hr"] = nil
	q, _ := r.svc.Ask(context.Background(), org, "hr", "RR. HH.", ana, "¿cuántos días de vacaciones hay?")
	if q.Status != StatusEscalated || q.Reason != ReasonNoDocs || len(r.ans.in) != 0 {
		t.Fatalf("%+v", q)
	}
}

func TestAnUnavailableAgentPassesTheQuestionOn(t *testing.T) {
	r := newRig(t)
	r.ans.err = ErrUnavailable
	q, _ := r.svc.Ask(context.Background(), org, "hr", "RR. HH.", ana, "¿cuántos días de vacaciones hay?")
	if q.Status != StatusEscalated || q.Reason != ReasonUnavailable {
		t.Fatalf("%+v", q)
	}
}

func TestADeskThatIsOffIsNotFound(t *testing.T) {
	r := newRig(t)
	ok := func(string) bool { return true }
	if _, err := r.svc.SetSettings(context.Background(), org, "hr", "RR. HH.", "lead", SettingsInput{Enabled: false, AgentID: "rita"}, ok); err != nil {
		t.Fatal(err)
	}
	if _, err := r.svc.Ask(context.Background(), org, "hr", "RR. HH.", ana, "hola"); !errors.Is(err, ErrNotFound) {
		t.Fatalf("err = %v", err)
	}
	if _, err := r.svc.Ask(context.Background(), org, "legal", "Legal", ana, "hola"); !errors.Is(err, ErrNotFound) {
		t.Fatalf("a department that never configured a desk: %v", err)
	}
	if len(r.lib.asked) != 0 {
		t.Fatal("the drive must not be read for a desk that is off")
	}
}

func TestRateLimitPerPerson(t *testing.T) {
	r := newRig(t)
	for i := 0; i < PerHour; i++ {
		if _, err := r.svc.Ask(context.Background(), org, "hr", "RR. HH.", ana, "¿cuántos días de vacaciones hay?"); err != nil {
			t.Fatalf("question %d: %v", i, err)
		}
	}
	if _, err := r.svc.Ask(context.Background(), org, "hr", "RR. HH.", ana, "¿cuántos días de vacaciones hay?"); !errors.Is(err, ErrRateLimited) {
		t.Fatalf("err = %v", err)
	}
	if _, err := r.svc.Ask(context.Background(), org, "hr", "RR. HH.", Person{ID: "beto", Name: "Beto"}, "¿cuántos días de vacaciones hay?"); err != nil {
		t.Fatalf("another person is not limited: %v", err)
	}
	r.now = r.now.Add(61 * time.Minute)
	if _, err := r.svc.Ask(context.Background(), org, "hr", "RR. HH.", ana, "¿cuántos días de vacaciones hay?"); err != nil {
		t.Fatalf("an hour later: %v", err)
	}
}

func TestAHumanAnswerReachesTheAskerAndOnlyTheirs(t *testing.T) {
	r := newRig(t)
	r.ans.call = func(AnswerInput) AnswerOutput { return AnswerOutput{Escalate: true} }
	q, _ := r.svc.Ask(context.Background(), org, "hr", "RR. HH.", ana, "¿puedo trabajar desde otro país tres meses?")
	other, _ := r.svc.Ask(context.Background(), org, "hr", "RR. HH.", Person{ID: "beto", Name: "Beto"}, "¿hay bono de fin de año?")

	if _, err := r.svc.HumanAnswer(context.Background(), org, "legal", Person{ID: "lia"}, q.ID, "Sí"); !errors.Is(err, ErrNotFound) {
		t.Fatalf("a question of another department is not found: %v", err)
	}
	got, err := r.svc.HumanAnswer(context.Background(), org, "hr", Person{ID: "hector", Name: "Héctor"}, q.ID, "Sí, hasta 30 días con aprobación de tu jefe.")
	if err != nil {
		t.Fatal(err)
	}
	if got.Status != StatusAnsweredPerson || got.AnsweredByName != "Héctor" {
		t.Fatalf("%+v", got)
	}
	if len(r.note) != 1 || r.note[0].AskerID != "ana" {
		t.Fatalf("the asker must be told: %+v", r.note)
	}
	if _, err := r.svc.HumanAnswer(context.Background(), org, "hr", Person{ID: "hector"}, q.ID, "otra vez"); !errors.Is(err, ErrInvalid) {
		t.Fatalf("answered twice: %v", err)
	}
	mine, _ := r.svc.Mine(context.Background(), org, "ana")
	if len(mine) != 1 || mine[0].ID != q.ID || mine[0].Answer == "" {
		t.Fatalf("mine = %+v", mine)
	}
	for _, m := range mine {
		if m.ID == other.ID {
			t.Fatal("an asker must never see another person's question")
		}
	}
	waiting, _ := r.svc.Waiting(context.Background(), org)
	if len(waiting) != 1 || waiting[0].ID != other.ID {
		t.Fatalf("waiting = %+v", waiting)
	}
}

func TestMarkWrongOnlyOnTheAgentsAnswers(t *testing.T) {
	r := newRig(t)
	q, _ := r.svc.Ask(context.Background(), org, "hr", "RR. HH.", ana, "¿cuántos días de vacaciones hay?")
	got, err := r.svc.MarkWrong(context.Background(), org, "hr", Person{ID: "lead"}, q.ID, "Son 20 días desde 2027")
	if err != nil || !got.Wrong || got.WrongNote == "" {
		t.Fatalf("%+v %v", got, err)
	}
	if _, err := r.svc.MarkWrong(context.Background(), org, "legal", Person{ID: "lead"}, q.ID, ""); !errors.Is(err, ErrNotFound) {
		t.Fatalf("another department: %v", err)
	}
	r.ans.call = func(AnswerInput) AnswerOutput { return AnswerOutput{Escalate: true} }
	e, _ := r.svc.Ask(context.Background(), org, "hr", "RR. HH.", ana, "¿puedo trabajar desde otro país?")
	if _, err := r.svc.MarkWrong(context.Background(), org, "hr", Person{ID: "lead"}, e.ID, ""); !errors.Is(err, ErrInvalid) {
		t.Fatalf("a question no agent answered: %v", err)
	}
}

func TestSettingsMustPointInsideTheOffice(t *testing.T) {
	r := newRig(t)
	ok := func(string) bool { return true }
	if _, err := r.svc.SetSettings(context.Background(), org, "hr", "RR. HH.", "lead", SettingsInput{Enabled: true, AgentID: "rita", Paths: []string{"/Oficinas/legal/contrato.pdf"}}, ok); !errors.Is(err, ErrInvalid) {
		t.Fatalf("a file of another department cannot be published: %v", err)
	}
	if _, err := r.svc.SetSettings(context.Background(), org, "hr", "RR. HH.", "lead", SettingsInput{Enabled: true, AgentID: "rita"}, func(string) bool { return false }); !errors.Is(err, ErrInvalid) {
		t.Fatalf("an agent of another department cannot answer: %v", err)
	}
	if _, err := r.svc.SetSettings(context.Background(), org, "hr", "RR. HH.", "lead", SettingsInput{Enabled: true}, ok); !errors.Is(err, ErrInvalid) {
		t.Fatalf("a desk needs an agent: %v", err)
	}
}

func TestPassagesPickWhatSharesWordsWithTheQuestion(t *testing.T) {
	filler := strings.Repeat("Texto sin relacion alguna con el tema. ", 200)
	docs := []Doc{
		{Name: "A.pdf", Text: filler + "\n" + filler},
		{Name: "B.pdf", Text: filler + "\nLas vacaciones se piden con diez dias de anticipacion.\n" + filler},
		{Name: "C.pdf", Text: filler},
	}
	ps := Passages(docs, "¿Cómo pido vacaciones?")
	if len(ps) == 0 || len(ps) > MaxPassages {
		t.Fatalf("passages = %d", len(ps))
	}
	for _, p := range ps {
		if !strings.Contains(p.Text, "vacaciones") {
			t.Fatalf("an unrelated passage was handed to the agent: %q", p.Doc)
		}
	}
	if got := Passages(docs, "xyzzy plugh"); got != nil {
		t.Fatalf("nothing shares a word with the question: %v", got)
	}
}

func TestExpiredDocumentsAreNeverHandedToTheAgent(t *testing.T) {
	r := newRig(t)
	r.svc.InForce = func(_ context.Context, _, path string) bool { return strings.HasSuffix(path, "vac.pdf") }
	q, _ := r.svc.Ask(context.Background(), org, "hr", "RR. HH.", ana, "¿Cuántos días de vacaciones tengo según la política?")
	for _, in := range r.ans.in {
		for _, p := range in.Passages {
			if p.Doc == "Politica de vacaciones.pdf" {
				t.Fatalf("an expired document reached the agent")
			}
		}
	}
	if q.Status == StatusAnsweredAgent && len(q.Cites) > 0 && q.Cites[0] == "Politica de vacaciones.pdf" {
		t.Fatal("cited an expired document")
	}
	r.svc.InForce = func(context.Context, string, string) bool { return true }
	q, _ = r.svc.Ask(context.Background(), org, "hr", "RR. HH.", ana, "¿Cuántos días de vacaciones tengo según la política?")
	if q.Status != StatusEscalated || q.Reason != ReasonExpired {
		t.Fatalf("%+v", q)
	}
}
