package academy_test

import (
	"context"
	"encoding/json"
	"errors"
	"os"
	"path/filepath"
	"regexp"
	"strings"
	"sync"
	"testing"
	"time"

	"aiworkforce/backend/internal/academy"
	"aiworkforce/backend/internal/domain"
)

// ---- helpers ----

type clock struct {
	mu sync.Mutex
	t  time.Time
}

func (c *clock) Now() time.Time { c.mu.Lock(); defer c.mu.Unlock(); return c.t }
func (c *clock) Add(d time.Duration) {
	c.mu.Lock()
	c.t = c.t.Add(d)
	c.mu.Unlock()
}

func sampleUnits(t *testing.T) []string {
	t.Helper()
	raw, err := os.ReadFile("testdata/units.json")
	if err != nil {
		t.Fatal(err)
	}
	var u []string
	if err := json.Unmarshal(raw, &u); err != nil {
		t.Fatal(err)
	}
	return u
}

func sampleCatalog(t *testing.T) *academy.Catalog {
	t.Helper()
	c := academy.LoadDir("testdata", sampleUnits(t), 30)
	for _, p := range c.Problems {
		t.Fatalf("catalog problem: %v", p)
	}
	return c
}

func newSvc(t *testing.T) (*academy.Service, *clock) {
	t.Helper()
	clk := &clock{t: time.Date(2026, 12, 7, 9, 0, 0, 0, time.UTC)}
	svc := academy.New(academy.Config{Store: academy.NewMemStore(), Catalog: sampleCatalog(t), Now: clk.Now,
		People: func(context.Context, string) ([]academy.Person, error) {
			return []academy.Person{{UserID: "u1", Name: "Ana Pérez", Email: "ana@x.com"}}, nil
		}})
	return svc, clk
}

// correctAnswers answers right the first n questions of an exam (what a test taker who knows it would do): the
// test reads the right option out of the store, which the browser never can.
func answersFor(t *testing.T, st academy.Store, id string, right int) []*int {
	t.Helper()
	e, err := st.GetExam(context.Background(), "org", id)
	if err != nil {
		t.Fatal(err)
	}
	out := make([]*int, len(e.Items))
	for i, it := range e.Items {
		v := it.Correct
		if i >= right {
			v = (it.Correct + 1) % len(it.Options)
		}
		out[i] = &v
	}
	return out
}

func newSvcStore(t *testing.T) (*academy.Service, *clock, academy.Store) {
	t.Helper()
	clk := &clock{t: time.Date(2026, 12, 7, 9, 0, 0, 0, time.UTC)}
	st := academy.NewMemStore()
	svc := academy.New(academy.Config{Store: st, Catalog: sampleCatalog(t), Now: clk.Now,
		People: func(context.Context, string) ([]academy.Person, error) {
			return []academy.Person{{UserID: "u1", Name: "Ana Pérez", Email: "ana@x.com"}}, nil
		}})
	return svc, clk, st
}

// ---- codes ----

func TestCodeFormatAndNormalize(t *testing.T) {
	re := regexp.MustCompile(`^WFA-[0-9A-HJKMNP-TV-Z]{4}-[0-9A-HJKMNP-TV-Z]{4}$`)
	seen := map[string]bool{}
	for i := 0; i < 500; i++ {
		c := academy.NewCode()
		if !re.MatchString(c) || seen[c] {
			t.Fatalf("bad or repeated code %q", c)
		}
		seen[c] = true
		if n, ok := academy.NormalizeCode(strings.ToLower(strings.ReplaceAll(c, "-", " "))); !ok || n != c {
			t.Fatalf("normalize(%q) = %q %v", c, n, ok)
		}
	}
	if n, ok := academy.NormalizeCode("wfa-oi1l-0o00"); !ok || n != "WFA-0111-0000" {
		t.Fatalf("Crockford aliases: %q %v", n, ok)
	}
	for _, bad := range []string{"", "WFA-1234", "XYZ-1234-5678", "WFA-12U4-5678", "WFA-1234-5678-9", "'; drop table"} {
		if _, ok := academy.NormalizeCode(bad); ok {
			t.Fatalf("%q must not be a code", bad)
		}
	}
}

// ---- banks ----

func TestParseBankRejectsWhatItShould(t *testing.T) {
	mods := map[string]bool{"a": true}
	q := func(id, mod string, opts ...string) string {
		b, _ := json.Marshal(map[string]any{"id": id, "module": mod, "q": "¿?", "options": opts, "why": "x"})
		return string(b)
	}
	bank := func(cert string, qs ...string) []byte {
		return []byte(`{"cert":"` + cert + `","questions":[` + strings.Join(qs, ",") + `]}`)
	}
	ok := q("q1", "a", "1", "2", "3", "4")
	cases := map[string][]byte{
		"duplicated id":   bank("empleado", ok, q("q1", "a", "1", "2", "3")),
		"two options":     bank("empleado", q("q2", "a", "1", "2")),
		"unknown module":  bank("empleado", q("q2", "zzz", "1", "2", "3")),
		"repeated option": bank("empleado", q("q2", "a", "1", "1", "3")),
		"empty option":    bank("empleado", q("q2", "a", "1", " ", "3")),
		"cert mismatch":   bank("lider", ok),
		"unknown cert":    bank("otra", ok),
		"not json":        []byte("{"),
		"no id":           bank("empleado", q("", "a", "1", "2", "3")),
	}
	for name, raw := range cases {
		cert := "empleado"
		if name == "unknown cert" {
			cert = "otra"
		}
		if _, err := academy.ParseBank(cert, raw, mods); err == nil {
			t.Errorf("%s: accepted", name)
		}
	}
	if _, err := academy.ParseBank("empleado", bank("empleado", ok, q("q2", "a", "1", "2", "3")), mods); err != nil {
		t.Fatalf("a good bank: %v", err)
	}
}

func TestCatalogLeavesOutSmallOrIncompleteBanks(t *testing.T) {
	units := sampleUnits(t)
	raw, _ := os.ReadFile("testdata/empleado.json")
	b, err := academy.ParseBank("empleado", raw, nil)
	if err != nil {
		t.Fatal(err)
	}
	if c := academy.NewCatalog(units, map[string]academy.Bank{"empleado": b}, 30); len(c.Problems) != 0 {
		t.Fatal(c.Problems)
	}
	if c := academy.NewCatalog(units, map[string]academy.Bank{"empleado": b}, 60); len(c.Problems) == 0 {
		t.Fatal("36 questions must not pass a minimum of 60")
	}
	short := academy.Bank{Cert: "empleado", Questions: b.Questions[:20]}
	c := academy.NewCatalog(units, map[string]academy.Bank{"empleado": short}, 10)
	if _, ok := c.Bank("empleado"); ok {
		t.Fatal("a bank under 30 questions cannot serve an exam")
	}
	only := academy.Bank{Cert: "empleado"}
	for _, q := range b.Questions {
		if q.Module == "tu-agente" {
			only.Questions = append(only.Questions, q)
		}
	}
	c = academy.NewCatalog(units, map[string]academy.Bank{"empleado": only}, 5)
	if len(c.Problems) == 0 {
		t.Fatal("a bank that skips modules must be reported")
	}
}

// The banks shipped in the binary must be valid; a missing bank is allowed (the certification then shows as not
// available). Banks written by hand are checked here against units.json.
func TestEmbeddedBanksAreValid(t *testing.T) {
	c := academy.Embedded()
	for _, p := range c.Problems {
		t.Errorf("embedded content: %v", p)
	}
	n := 0
	for _, ct := range academy.Certs {
		if b, ok := c.Bank(ct.ID); ok {
			n++
			t.Logf("%s: %d questions", ct.ID, len(b.Questions))
		}
	}
	if n == 0 {
		t.Log("no question bank is embedded yet (exams/<cert>.json): every certification is reported as not available")
	}
}

func TestUnitsJSONMatchesFrontendContent(t *testing.T) {
	dir := filepath.Join("..", "..", "..", "frontend", "src", "content", "capacitacion")
	if _, err := os.Stat(dir); err != nil {
		t.Skipf("the practice content %s does not exist yet: units.json is not compared (run `go run ./internal/academy/gen` from backend/ when it does)", dir)
	}
	want, err := academy.UnitsFromContent(dir)
	if err != nil {
		t.Fatal(err)
	}
	raw, err := os.ReadFile("units.json")
	if err != nil {
		t.Fatal(err)
	}
	if string(raw) != string(academy.MarshalUnits(want)) {
		t.Fatalf("units.json is out of sync with %s: run `go run ./internal/academy/gen` from backend/ and commit the result", dir)
	}
}

func TestUnitsFromContent(t *testing.T) {
	dir := t.TempDir()
	write := func(name, body string) {
		if err := os.WriteFile(filepath.Join(dir, name), []byte(body), 0o644); err != nil {
			t.Fatal(err)
		}
	}
	write("lider.json", `{"id":"lider","modulos":[{"id":"m1","unidades":[{"id":"u1"},{"id":"u2"}]}]}`)
	write("empleado.json", `{"id":"empleado","modulos":[{"id":"m1","unidades":[{"id":"u1"}]},{"id":"m2","unidades":[{"id":"u1"}]}]}`)
	got, err := academy.UnitsFromContent(dir)
	if err != nil {
		t.Fatal(err)
	}
	if strings.Join(got, ",") != "empleado/m1/u1,empleado/m2/u1,lider/m1/u1,lider/m1/u2" {
		t.Fatalf("units = %v", got)
	}
	write("otra.json", `{"id":"otra","modulos":[]}`)
	if _, err := academy.UnitsFromContent(dir); err == nil {
		t.Fatal("an unknown route must fail")
	}
}

// ---- draw and grade ----

func TestDrawPicksThirtyDistinctAndShufflesOptions(t *testing.T) {
	c := sampleCatalog(t)
	bank, _ := c.Bank("empleado")
	pos := map[int]int{}
	for i := 0; i < 20; i++ {
		items := academy.Draw(bank, academy.ExamQuestions)
		if len(items) != 30 {
			t.Fatalf("drawn %d", len(items))
		}
		ids, mods := map[string]bool{}, map[string]int{}
		for _, it := range items {
			if ids[it.ID] {
				t.Fatalf("repeated question %s", it.ID)
			}
			ids[it.ID] = true
			mods[it.Module]++
			var orig academy.Question
			for _, q := range bank.Questions {
				if q.ID == it.ID {
					orig = q
				}
			}
			if it.Options[it.Correct] != orig.Options[0] || len(it.Options) != len(orig.Options) {
				t.Fatalf("the right option moved wrongly: %+v vs %+v", it, orig)
			}
			pos[it.Correct]++
		}
		if len(mods) != 3 {
			t.Fatalf("an attempt must cover every module: %v", mods)
		}
	}
	if len(pos) < 3 {
		t.Fatalf("the right option is not shuffled: %v", pos)
	}
}

func TestGrade(t *testing.T) {
	items := []academy.Item{{ID: "a", Module: "m1", Options: []string{"x", "y"}, Correct: 1}, {ID: "b", Module: "m2", Options: []string{"x", "y"}, Correct: 0},
		{ID: "c", Module: "m1", Options: []string{"x", "y"}, Correct: 0}}
	one, zero := 1, 0
	score, by := academy.Grade(items, []*int{&one, nil, &zero})
	if score != 2 || len(by) != 2 || by[0] != (academy.ModuleScore{Module: "m1", Right: 2, Total: 2}) || by[1] != (academy.ModuleScore{Module: "m2", Right: 0, Total: 1}) {
		t.Fatalf("score %d by %+v", score, by)
	}
	if s, _ := academy.Grade(items, nil); s != 0 {
		t.Fatal("no answers, no points")
	}
}

// ---- service ----

func TestExamPassIssuesCertificate(t *testing.T) {
	svc, clk, st := newSvcStore(t)
	ctx := context.Background()
	ex, err := svc.StartExam(ctx, "org", "u1", "empleado")
	if err != nil {
		t.Fatal(err)
	}
	if len(ex.Questions) != 30 || len(ex.Answers) != 30 || !ex.EndsAt.Equal(clk.Now().Add(time.Hour)) {
		t.Fatalf("exam: %d questions, ends %v", len(ex.Questions), ex.EndsAt)
	}
	// asking again returns the same open exam
	again, err := svc.StartExam(ctx, "org", "u1", "empleado")
	if err != nil || again.ID != ex.ID {
		t.Fatalf("second start: %+v %v", again, err)
	}
	me, _ := svc.Me(ctx, "org", "u1")
	if me.Certs[0].Status != "open" || me.Certs[0].ExamID != ex.ID {
		t.Fatalf("me: %+v", me.Certs[0])
	}
	// the exam of another person is not theirs
	if _, err := svc.Submit(ctx, "org", "u2", ex.ID, nil); !errors.Is(err, domain.ErrNotFound) {
		t.Fatalf("another person submits: %v", err)
	}
	clk.Add(20 * time.Minute)
	res, err := svc.Submit(ctx, "org", "u1", ex.ID, answersFor(t, st, ex.ID, 24))
	if err != nil {
		t.Fatal(err)
	}
	if !res.Passed || res.Score != 24 || res.Total != 30 || res.Pass != 24 || res.RetryAt != nil || !strings.HasPrefix(res.Code, "WFA-") {
		t.Fatalf("result: %+v", res)
	}
	sum := 0
	for _, m := range res.ByModule {
		sum += m.Right
	}
	if sum != 24 {
		t.Fatalf("by module: %+v", res.ByModule)
	}
	// a second submit is the same result, with the same code
	res2, _ := svc.Submit(ctx, "org", "u1", ex.ID, nil)
	if res2.Code != res.Code || res2.Score != 24 {
		t.Fatalf("resubmit: %+v", res2)
	}
	v, err := svc.Verify(ctx, strings.ToLower(res.Code))
	if err != nil || v.FullName != "Ana Pérez" || v.Cert != "empleado" || v.Level != "fundamentos" || !v.Valid || !v.IssuedAt.Equal(clk.Now()) {
		t.Fatalf("verify: %+v %v", v, err)
	}
	if _, err := svc.StartExam(ctx, "org", "u1", "empleado"); !errors.Is(err, academy.ErrAlreadyPassed) {
		t.Fatalf("start after passing: %v", err)
	}
	me, _ = svc.Me(ctx, "org", "u1")
	if me.Certs[0].Status != "passed" || me.Certs[0].Code != res.Code || me.Certs[0].Best == nil || *me.Certs[0].Best != 24 {
		t.Fatalf("me: %+v", me.Certs[0])
	}
}

func TestExamFailThenRetryAfter24Hours(t *testing.T) {
	svc, clk, st := newSvcStore(t)
	ctx := context.Background()
	ex, _ := svc.StartExam(ctx, "org", "u1", "empleado")
	res, err := svc.Submit(ctx, "org", "u1", ex.ID, answersFor(t, st, ex.ID, 23))
	if err != nil || res.Passed || res.Score != 23 || res.Code != "" || res.RetryAt == nil || !res.RetryAt.Equal(clk.Now().Add(24*time.Hour)) {
		t.Fatalf("fail: %+v %v", res, err)
	}
	clk.Add(23*time.Hour + 59*time.Minute)
	var soon *academy.TooSoonError
	if _, err := svc.StartExam(ctx, "org", "u1", "empleado"); !errors.As(err, &soon) || !soon.RetryAt.Equal(res.RetryAt.UTC()) {
		t.Fatalf("too soon: %v", err)
	}
	me, _ := svc.Me(ctx, "org", "u1")
	if me.Certs[0].Status != "failed" || me.Certs[0].RetryAt == nil {
		t.Fatalf("me: %+v", me.Certs[0])
	}
	clk.Add(2 * time.Minute)
	ex2, err := svc.StartExam(ctx, "org", "u1", "empleado")
	if err != nil || ex2.ID == ex.ID {
		t.Fatalf("retry: %+v %v", ex2, err)
	}
	me, _ = svc.Me(ctx, "org", "u1")
	if me.Certs[0].Status != "open" || me.Certs[0].Best == nil || *me.Certs[0].Best != 23 {
		t.Fatalf("me during the retry: %+v", me.Certs[0])
	}
}

func TestExpiredExamIsGradedWithWhatWasSaved(t *testing.T) {
	svc, clk, st := newSvcStore(t)
	ctx := context.Background()
	ex, _ := svc.StartExam(ctx, "org", "u1", "empleado")
	if err := svc.SaveAnswers(ctx, "org", "u1", ex.ID, answersFor(t, st, ex.ID, 25)); err != nil {
		t.Fatal(err)
	}
	// inside the margin the exam is still open and can be saved to
	clk.Add(time.Hour + 30*time.Second)
	if err := svc.SaveAnswers(ctx, "org", "u1", ex.ID, answersFor(t, st, ex.ID, 26)); err != nil {
		t.Fatalf("save inside the margin: %v", err)
	}
	me, _ := svc.Me(ctx, "org", "u1")
	if me.Certs[0].Status != "open" {
		t.Fatalf("inside the margin: %+v", me.Certs[0])
	}
	// past ends_at + 60 s: nothing more is accepted, and looking at /me grades what was saved (26)
	clk.Add(time.Minute)
	if err := svc.SaveAnswers(ctx, "org", "u1", ex.ID, answersFor(t, st, ex.ID, 30)); !errors.Is(err, academy.ErrClosed) {
		t.Fatalf("save after the margin: %v", err)
	}
	me, _ = svc.Me(ctx, "org", "u1")
	c := me.Certs[0]
	if c.Status != "passed" || c.Code == "" || c.Best == nil || *c.Best != 26 {
		t.Fatalf("an expired exam graded on /me: %+v", c)
	}
	v, _ := svc.Verify(ctx, c.Code)
	if !v.IssuedAt.Equal(time.Date(2026, 12, 7, 10, 0, 0, 0, time.UTC)) {
		t.Fatalf("issued at the end of the exam, not when somebody looked: %v", v.IssuedAt)
	}
}

func TestSubmitAfterTheMarginIgnoresWhatIsSent(t *testing.T) {
	svc, clk, st := newSvcStore(t)
	ctx := context.Background()
	ex, _ := svc.StartExam(ctx, "org", "u1", "empleado")
	_ = svc.SaveAnswers(ctx, "org", "u1", ex.ID, answersFor(t, st, ex.ID, 10))
	clk.Add(time.Hour + 61*time.Second)
	res, err := svc.Submit(ctx, "org", "u1", ex.ID, answersFor(t, st, ex.ID, 30))
	if err != nil || res.Passed || res.Score != 10 {
		t.Fatalf("late submit: %+v %v", res, err)
	}
	// within the margin what is sent counts
	clk.Add(48 * time.Hour)
	ex, _ = svc.StartExam(ctx, "org", "u1", "empleado")
	clk.Add(time.Hour + 59*time.Second)
	res, err = svc.Submit(ctx, "org", "u1", ex.ID, answersFor(t, st, ex.ID, 30))
	if err != nil || !res.Passed || res.Score != 30 {
		t.Fatalf("submit inside the margin: %+v %v", res, err)
	}
}

func TestSaveAnswersValidates(t *testing.T) {
	svc, _, _ := newSvcStore(t)
	ctx := context.Background()
	ex, _ := svc.StartExam(ctx, "org", "u1", "empleado")
	bad := 9
	short := make([]*int, 3)
	long := make([]*int, 30)
	long[4] = &bad
	for name, a := range map[string][]*int{"short": short, "out of range": long} {
		if err := svc.SaveAnswers(ctx, "org", "u1", ex.ID, a); !errors.Is(err, domain.ErrInvalid) {
			t.Errorf("%s: %v", name, err)
		}
	}
	if err := svc.SaveAnswers(ctx, "org", "u2", ex.ID, make([]*int, 30)); !errors.Is(err, domain.ErrNotFound) {
		t.Errorf("another person saves: %v", err)
	}
	if _, err := svc.Submit(ctx, "org", "u1", ex.ID, nil); err != nil {
		t.Fatal(err)
	}
	if err := svc.SaveAnswers(ctx, "org", "u1", ex.ID, make([]*int, 30)); !errors.Is(err, academy.ErrClosed) {
		t.Errorf("save after submit: %v", err)
	}
}

func TestStartExamErrors(t *testing.T) {
	svc, _, _ := newSvcStore(t)
	ctx := context.Background()
	if _, err := svc.StartExam(ctx, "org", "u1", "nada"); !errors.Is(err, domain.ErrInvalid) {
		t.Errorf("unknown cert: %v", err)
	}
	if _, err := svc.StartExam(ctx, "org", "u1", "lider"); !errors.Is(err, academy.ErrNotAvailable) {
		t.Errorf("cert without bank: %v", err)
	}
	infos := svc.Certifications()
	if len(infos) != 3 || !infos[0].Available || infos[1].Available || infos[2].Available || infos[0].Questions != 30 || infos[0].Minutes != 60 || infos[0].Pass != 24 {
		t.Errorf("catalogue: %+v", infos)
	}
}

func TestProgress(t *testing.T) {
	svc, _, _ := newSvcStore(t)
	ctx := context.Background()
	if err := svc.SetProgress(ctx, "org", "u1", "empleado/tu-agente/u1", true); err != nil {
		t.Fatal(err)
	}
	_ = svc.SetProgress(ctx, "org", "u1", "empleado/tu-agente/u1", true) // idempotent
	_ = svc.SetProgress(ctx, "org", "u1", "empleado/primeros-pasos/u2", true)
	if err := svc.SetProgress(ctx, "org", "u1", "empleado/no/existe", true); !errors.Is(err, domain.ErrInvalid) {
		t.Fatalf("unknown unit: %v", err)
	}
	me, _ := svc.Me(ctx, "org", "u1")
	if len(me.Progress) != 2 {
		t.Fatalf("progress %v", me.Progress)
	}
	_ = svc.SetProgress(ctx, "org", "u1", "empleado/tu-agente/u1", false)
	me, _ = svc.Me(ctx, "org", "u1")
	if len(me.Progress) != 1 || me.Progress[0] != "empleado/primeros-pasos/u2" {
		t.Fatalf("progress after unmarking %v", me.Progress)
	}
	if other, _ := svc.Me(ctx, "org", "u9"); len(other.Progress) != 0 {
		t.Fatal("progress leaks between people")
	}
	if other, _ := svc.Me(ctx, "org2", "u1"); len(other.Progress) != 0 {
		t.Fatal("progress leaks between organizations")
	}
}

func TestTeamCSV(t *testing.T) {
	rows := []academy.TeamRow{{UserID: "u1", Name: "=cmd|' /C calc'!A0", Email: "a@x.com", Offices: []string{"Ventas", "Legal"},
		Progress: map[string]int{"empleado": 3, "lider": 1}, Certs: []academy.TeamCert{{Cert: "empleado", IssuedAt: time.Date(2026, 12, 7, 0, 0, 0, 0, time.UTC), Code: "WFA-0000-1111"}}}}
	out := academy.TeamCSV(rows)
	if !strings.HasPrefix(string(out), "\xEF\xBB\xBFNombre,Correo,Departamentos,Unidades empleado,Unidades líder,Unidades dirección,Certificaciones,Último intento\n") {
		t.Fatalf("header: %q", out)
	}
	if !strings.Contains(string(out), "'=cmd") || !strings.Contains(string(out), "Ventas; Legal,3,1,0,\"Usuario certificado de mymlflow Oficinas (2026-12-07, WFA-0000-1111)\"") {
		t.Fatalf("row: %q", out)
	}
}
