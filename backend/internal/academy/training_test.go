package academy_test

import (
	"context"
	"errors"
	"os"
	"strings"
	"testing"
	"time"

	"aiworkforce/backend/internal/academy"
	"aiworkforce/backend/internal/domain"
)

// svcAt builds a service whose current training module is `version` (the sample catalogue has 9 employee units),
// over a shared store so a "release" of a new version can be simulated with a second service.
func svcAt(t *testing.T, st academy.Store, clk *clock, version int) *academy.Service {
	t.Helper()
	return academy.New(academy.Config{Store: st, Catalog: sampleCatalog(t), Now: clk.Now,
		Training: academy.TrainingModule{Module: "empleado", Version: version, Title: "Formación", Minutes: 19},
		People: func(context.Context, string) ([]academy.Person, error) {
			return []academy.Person{{UserID: "u1", Name: "Ana Pérez", Email: "ana@x.com"}, {UserID: "u2", Name: "Luis", Email: "luis@x.com"}}, nil
		}})
}

func markAll(t *testing.T, svc *academy.Service, user string) {
	t.Helper()
	for _, u := range sampleUnits(t) {
		if strings.HasPrefix(u, "empleado/") {
			if err := svc.SetProgress(context.Background(), "org", user, u, true); err != nil {
				t.Fatal(err)
			}
		}
	}
}

func TestTrainingNeedsEveryUnitThenIsRecordedOnce(t *testing.T) {
	ctx := context.Background()
	clk := &clock{t: time.Date(2026, 12, 7, 9, 0, 0, 0, time.UTC)}
	svc := svcAt(t, academy.NewMemStore(), clk, 1)

	me, _ := svc.Me(ctx, "org", "u1")
	if me.Training.Status != academy.TrainingNone || me.Training.Version != 1 {
		t.Fatalf("before: %+v", me.Training)
	}
	_ = svc.SetProgress(ctx, "org", "u1", "empleado/tu-agente/u1", true)
	if _, _, _, err := svc.CompleteTraining(ctx, "org", "u1"); !errors.Is(err, academy.ErrTrainingIncomplete) {
		t.Fatalf("with units missing: %v", err)
	}
	markAll(t, svc, "u1")
	st, rec, created, err := svc.CompleteTraining(ctx, "org", "u1")
	if err != nil || !created || st.Status != academy.TrainingCompleted || st.CompletedAt == nil || !st.CompletedAt.Equal(clk.Now()) ||
		rec.Version != 1 || rec.FromVersion != 0 || rec.UserID != "u1" || rec.Module != "empleado" {
		t.Fatalf("complete: %+v %+v %v %v", st, rec, created, err)
	}
	// again, later: nothing changes (same date, no new record)
	clk.Add(48 * time.Hour)
	st2, _, created, err := svc.CompleteTraining(ctx, "org", "u1")
	if err != nil || created || !st2.CompletedAt.Equal(*st.CompletedAt) {
		t.Fatalf("second call: %+v %v %v", st2, created, err)
	}
	// it belongs to the person: nobody else is completed
	if other, _ := svc.Me(ctx, "org", "u2"); other.Training.Status != academy.TrainingNone {
		t.Fatalf("leak between people: %+v", other.Training)
	}
	if other, _ := svc.Me(ctx, "org2", "u1"); other.Training.Status != academy.TrainingNone {
		t.Fatalf("leak between organizations: %+v", other.Training)
	}
}

func TestNewVersionAsksToReviewOnlyTheChanges(t *testing.T) {
	ctx := context.Background()
	clk := &clock{t: time.Date(2026, 12, 7, 9, 0, 0, 0, time.UTC)}
	st := academy.NewMemStore()
	v1 := svcAt(t, st, clk, 1)
	markAll(t, v1, "u1")
	if _, _, _, err := v1.CompleteTraining(ctx, "org", "u1"); err != nil {
		t.Fatal(err)
	}

	clk.Add(30 * 24 * time.Hour)
	v2 := svcAt(t, st, clk, 2) // the module changed materially
	me, _ := v2.Me(ctx, "org", "u1")
	if me.Training.Status != academy.TrainingReview || me.Training.ReviewFrom != 1 || me.Training.Version != 2 || me.Training.CompletedAt != nil {
		t.Fatalf("after the new version: %+v", me.Training)
	}
	// somebody who never studied is not helped by the review: all the units are still asked
	if _, _, _, err := v2.CompleteTraining(ctx, "org", "u2"); !errors.Is(err, academy.ErrTrainingIncomplete) {
		t.Fatalf("u2: %v", err)
	}
	// u1 reviews the changes: no unit is asked again, and the old record stays
	for _, u := range sampleUnits(t) { // even a unit that was unmarked does not matter
		if strings.HasPrefix(u, "empleado/") {
			_ = v2.SetProgress(ctx, "org", "u1", u, false)
		}
	}
	got, rec, created, err := v2.CompleteTraining(ctx, "org", "u1")
	if err != nil || !created || got.Status != academy.TrainingCompleted || rec.Version != 2 || rec.FromVersion != 1 || !got.CompletedAt.Equal(clk.Now()) {
		t.Fatalf("review: %+v %+v %v %v", got, rec, created, err)
	}
	recs, _ := st.ListTrainingRecords(ctx, "org", "u1")
	if len(recs) != 2 || recs[0].Version != 1 || recs[1].Version != 2 {
		t.Fatalf("history of records: %+v", recs)
	}
	// the version 1 service still sees the person as completed (a record of a newer version satisfies an older one)
	if me1, _ := v1.Me(ctx, "org", "u1"); me1.Training.Status != academy.TrainingCompleted {
		t.Fatalf("v1 view: %+v", me1.Training)
	}
}

func TestEmployeeExamIsRetiredButCertificatesStayVerifiable(t *testing.T) {
	ctx := context.Background()
	// production catalogue: the employee bank is not loaded, so nobody can sit it
	prod := academy.New(academy.Config{Store: academy.NewMemStore()})
	if _, err := prod.StartExam(ctx, "org", "u1", "empleado"); !errors.Is(err, academy.ErrNotAvailable) {
		t.Fatalf("the employee exam must be gone: %v", err)
	}
	var emp *academy.CertInfo
	for _, c := range prod.Certifications() {
		if c.ID == "empleado" {
			c := c
			emp = &c
		}
	}
	if emp == nil || emp.Available || !emp.Retired {
		t.Fatalf("catalogue entry: %+v", emp)
	}
	if _, err := os.Stat("exams/empleado.json"); err == nil {
		t.Fatal("the employee bank must not be shipped")
	}
	// a certificate issued before still verifies, with the title of the old certification
	st := academy.NewMemStore()
	issued := time.Date(2026, 12, 1, 10, 0, 0, 0, time.UTC)
	if err := st.AddCertificate(ctx, "org", academy.Certificate{Code: "WFA-2345-6789", UserID: "u1", Cert: "empleado", FullName: "Ana Pérez", IssuedAt: issued, ExamID: "ex_old"}); err != nil {
		t.Fatal(err)
	}
	svc := academy.New(academy.Config{Store: st})
	v, err := svc.Verify(ctx, "wfa 2345 6789")
	if err != nil || !v.Valid || v.Cert != "empleado" || v.Title != "Usuario certificado de mymlflow Oficinas" || !v.IssuedAt.Equal(issued) {
		t.Fatalf("verify: %+v %v", v, err)
	}
	me, _ := svc.Me(ctx, "org", "u1")
	if me.Certs[0].Cert != "empleado" || me.Certs[0].Status != "passed" || me.Certs[0].Code != "WFA-2345-6789" {
		t.Fatalf("the old certificate shows in /me: %+v", me.Certs[0])
	}
	// the leader and direction exams are untouched
	if _, ok := academy.CertByID("lider"); !ok || academy.Certs[1].Retired || academy.Certs[2].Retired {
		t.Fatal("only the employee certification is retired")
	}
}

func TestTeamTrainingAndCSVByDepartment(t *testing.T) {
	ctx := context.Background()
	clk := &clock{t: time.Date(2026, 12, 7, 9, 0, 0, 0, time.UTC)}
	st := academy.NewMemStore()
	svc := svcAt(t, st, clk, 2)
	// u1 completed version 1 (to review), u2 completed version 2
	_ = st.AddTrainingRecord(ctx, "org", academy.TrainingRecord{UserID: "u1", Module: "empleado", Version: 1, CompletedAt: time.Date(2026, 11, 20, 8, 0, 0, 0, time.UTC)})
	markAll(t, svc, "u2")
	if _, _, _, err := svc.CompleteTraining(ctx, "org", "u2"); err != nil {
		t.Fatal(err)
	}
	_ = st.AddCertificate(ctx, "org", academy.Certificate{Code: "WFA-2345-6789", UserID: "u1", Cert: "empleado", FullName: "Ana", IssuedAt: time.Date(2026, 11, 1, 0, 0, 0, 0, time.UTC), ExamID: "e"})

	rows, err := svc.Team(ctx, "org", func(u string) ([]string, bool) {
		if u == "u1" {
			return []string{"Ventas", "Legal"}, true
		}
		return nil, true // in no department: General
	})
	if err != nil || len(rows) != 2 {
		t.Fatalf("team: %+v %v", rows, err)
	}
	byName := map[string]academy.TeamRow{}
	for _, r := range rows {
		byName[r.Name] = r
	}
	if a := byName["Ana Pérez"].Training; a.Status != academy.TrainingReview || a.Version != 1 || a.CompletedAt == nil {
		t.Fatalf("ana: %+v", a)
	}
	if l := byName["Luis"].Training; l.Status != academy.TrainingCompleted || l.Version != 2 || !l.CompletedAt.Equal(clk.Now()) {
		t.Fatalf("luis: %+v", l)
	}

	out := string(academy.TrainingCSV(rows, svc.Training()))
	lines := strings.Split(strings.TrimRight(out, "\n"), "\n")
	if !strings.HasPrefix(out, "\xEF\xBB\xBFDepartamento,Nombre,Correo,Módulo,Versión vigente,Estado,Versión completada,Fecha de la constancia,Certificado anterior de usuario\n") {
		t.Fatalf("header: %q", out)
	}
	// one row per person and department, sorted by department then name: General, Legal, Ventas
	if len(lines) != 4 {
		t.Fatalf("rows: %q", out)
	}
	want := []string{
		"General,Luis,luis@x.com,empleado,2,Formación completada,2,2026-12-07,",
		"Legal,Ana Pérez,ana@x.com,empleado,2,Falta revisar los cambios,1,2026-11-20,WFA-2345-6789 (2026-11-01)",
		"Ventas,Ana Pérez,ana@x.com,empleado,2,Falta revisar los cambios,1,2026-11-20,WFA-2345-6789 (2026-11-01)",
	}
	for i, w := range want {
		if lines[i+1] != w {
			t.Errorf("line %d = %q, want %q", i+1, lines[i+1], w)
		}
	}
	// a name that a spreadsheet could take for a formula is neutralized
	inj := academy.TrainingCSV([]academy.TeamRow{{Name: "=1+1", Email: "x@x.com", Offices: []string{"Ventas"}}}, svc.Training())
	if !strings.Contains(string(inj), "Ventas,'=1+1,") {
		t.Fatalf("formula not neutralized: %q", inj)
	}
}

func TestMemStoreTrainingRecordsAreUniquePerVersion(t *testing.T) {
	ctx := context.Background()
	st := academy.NewMemStore()
	r := academy.TrainingRecord{UserID: "u1", Module: "empleado", Version: 1, CompletedAt: time.Now()}
	if err := st.AddTrainingRecord(ctx, "org", r); err != nil {
		t.Fatal(err)
	}
	if err := st.AddTrainingRecord(ctx, "org", r); !errors.Is(err, domain.ErrConflict) {
		t.Fatalf("a second record of the same version: %v", err)
	}
}

func TestParseTrainingAndGeneratedFile(t *testing.T) {
	if _, err := academy.ParseTraining([]byte(`{"module":"x","version":1}`)); err == nil {
		t.Fatal("unknown route")
	}
	if _, err := academy.ParseTraining([]byte(`{"module":"empleado","version":0}`)); err == nil {
		t.Fatal("version 0")
	}
	// formacion.json is generated from the content of the frontend (go run ./internal/academy/gen) and must match it
	want, err := academy.TrainingFromContent("../../../frontend/src/content/capacitacion")
	if err != nil {
		t.Fatal(err)
	}
	if got := academy.EmbeddedTraining(); got != want {
		t.Fatalf("formacion.json is stale (run `go run ./internal/academy/gen` from backend/): embedded %+v, content %+v", got, want)
	}
	if want.Minutes < 15 || want.Minutes > 20 {
		t.Fatalf("the employee module must take 15 to 20 minutes, content says %d", want.Minutes)
	}
}
