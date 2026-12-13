package docretention

import (
	"context"
	"errors"
	"fmt"
	"strings"
	"sync"
	"testing"
	"time"

	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/legalhold"
)

var ctx = context.Background()

const day = 24 * time.Hour

var t0 = time.Date(2026, 12, 9, 12, 0, 0, 0, time.UTC)

type auditRec struct {
	mu   sync.Mutex
	rows []string
}

func (a *auditRec) write(_ context.Context, _, actor, action, id string, _ map[string]any) {
	a.mu.Lock()
	defer a.mu.Unlock()
	a.rows = append(a.rows, actor+"|"+action+"|"+id)
}

func (a *auditRec) count(action string) int {
	a.mu.Lock()
	defer a.mu.Unlock()
	n := 0
	for _, r := range a.rows {
		if strings.Contains(r, "|"+action+"|") {
			n++
		}
	}
	return n
}

type env struct {
	svc   *Service
	st    *MemStore
	files *MemFiles
	au    *auditRec
	holds *legalhold.Service
	inv   DocType // invoice: from creation
	cv    DocType
	ctr   DocType // contract: from an event
}

// Departments: ventas > ventas-mx, legal. folders: f-ventas (ventas), f-ventas-mx (ventas-mx, below it), f-legal (legal), f-none (no department).
func newEnv(t *testing.T) *env {
	t.Helper()
	st := NewMemStore()
	mf := NewMemFiles(st)
	au := &auditRec{}
	lh := &legalhold.Service{Store: legalhold.NewMemoryStore(), Expand: legalhold.StaticExpander{"ventas": {"ana"}}}
	n := 0
	svc := &Service{Store: st, Files: mf, Holds: lh, Audit: au.write, Now: func() time.Time { return t0 },
		NewID: func() string { n++; return fmt.Sprintf("%04d", n) }, Tree: MemTree{"ventas": "", "ventas-mx": "ventas", "legal": ""}}
	for _, f := range [][3]string{{"f-ventas", "", "ventas"}, {"f-ventas-mx", "f-ventas", "ventas-mx"}, {"f-legal", "", "legal"}, {"f-none", "", ""}, {"f-sub", "f-legal", ""}} {
		mf.AddFolder("org1", f[0], f[1], f[2])
		mf.AddFolder("org2", f[0], f[1], f[2])
	}
	e := &env{svc: svc, st: st, files: mf, au: au, holds: lh}
	var err error
	if e.inv, err = svc.CreateType(ctx, "org1", "cumplimiento", TypeInput{Name: "Factura", Keywords: []string{"factura"}}); err != nil {
		t.Fatal(err)
	}
	if e.cv, err = svc.CreateType(ctx, "org1", "cumplimiento", TypeInput{Name: "CV", Keywords: []string{"cv", "curriculum"}}); err != nil {
		t.Fatal(err)
	}
	if e.ctr, err = svc.CreateType(ctx, "org1", "cumplimiento", TypeInput{Name: "Contrato", StartEvent: StartEvent}); err != nil {
		t.Fatal(err)
	}
	return e
}

func (e *env) file(org, id, folder, author string, age time.Duration, tags ...string) {
	e.files.AddFile(org, MemFile{File: File{ID: id, Name: id + ".pdf", FolderPath: "/" + folder, Tags: tags, CreatedAt: t0.Add(-age), UpdatedAt: t0.Add(-age)}, FolderID: folder, Author: author})
}

func (e *env) policy(t *testing.T, office string, typ DocType, retain, max int) {
	t.Helper()
	if _, err := e.svc.SetPolicy(ctx, "org1", "cumplimiento", Policy{OfficeID: office, TypeID: typ.ID, RetainDays: retain, MaxDays: max}); err != nil {
		t.Fatalf("policy %s/%s: %v", office, typ.Name, err)
	}
}

func (e *env) classify(t *testing.T, id string, typ DocType, ev *time.Time) {
	t.Helper()
	if _, err := e.svc.Classify(ctx, "org1", "ana", id, typ.ID, ev); err != nil {
		t.Fatalf("classify %s: %v", id, err)
	}
}

func (e *env) gone(org, id string) bool { return e.files.Get(org, id).Deleted }

// ---- the rule ----

func TestEffectiveLongestRetainShortestMaxConflict(t *testing.T) {
	pol := func(r, m int) Policy { return Policy{RetainDays: r, MaxDays: m} }
	for name, c := range map[string]struct {
		chain []string
		pols  map[string]Policy
		want  Rule
	}{
		"only the company":                     {[]string{"", "ventas"}, map[string]Policy{"": pol(3650, 0)}, Rule{RetainDays: 3650, DeleteAfterDays: 3650}},
		"a child can lengthen":                 {[]string{"", "ventas", "mx"}, map[string]Policy{"": pol(3650, 0), "mx": pol(5000, 0)}, Rule{RetainDays: 5000, DeleteAfterDays: 5000}},
		"a child cannot shorten":               {[]string{"", "ventas", "mx"}, map[string]Policy{"": pol(3650, 0), "mx": pol(100, 0)}, Rule{RetainDays: 3650, DeleteAfterDays: 3650}},
		"the shortest max wins":                {[]string{"", "rh"}, map[string]Policy{"": pol(0, 1000), "rh": pol(0, 730)}, Rule{MaxDays: 730, DeleteAfterDays: 730}},
		"a child cannot lengthen max":          {[]string{"", "rh"}, map[string]Policy{"": pol(0, 730), "rh": pol(0, 2000)}, Rule{MaxDays: 730, DeleteAfterDays: 730}},
		"max above retain deletes at max":      {[]string{"", "x"}, map[string]Policy{"": pol(365, 1000)}, Rule{RetainDays: 365, MaxDays: 1000, DeleteAfterDays: 1000}},
		"retain longer than max is a conflict": {[]string{"", "legal"}, map[string]Policy{"": pol(0, 730), "legal": pol(3650, 0)}, Rule{RetainDays: 3650, MaxDays: 730, Conflict: true}},
		"nothing":                              {[]string{"", "x"}, map[string]Policy{}, Rule{}},
		"another branch is not in the chain":   {[]string{"", "legal"}, map[string]Policy{"ventas": pol(9999, 0)}, Rule{}},
	} {
		got := Effective(c.chain, c.pols)
		got.From = nil
		if got.RetainDays != c.want.RetainDays || got.MaxDays != c.want.MaxDays || got.DeleteAfterDays != c.want.DeleteAfterDays || got.Conflict != c.want.Conflict {
			t.Errorf("%s: got %+v want %+v", name, got, c.want)
		}
	}
}

func TestPolicyValidation(t *testing.T) {
	e := newEnv(t)
	bad := map[string]Policy{
		"negative":     {TypeID: e.inv.ID, RetainDays: -1},
		"too long":     {TypeID: e.inv.ID, RetainDays: MaxDays + 1},
		"max < retain": {TypeID: e.inv.ID, RetainDays: 3650, MaxDays: 100},
		"empty":        {TypeID: e.inv.ID},
		"unknown type": {TypeID: "dt_nope", RetainDays: 10},
		"unknown dept": {TypeID: e.inv.ID, RetainDays: 10, OfficeID: "ghost"},
	}
	for name, p := range bad {
		if _, err := e.svc.SetPolicy(ctx, "org1", "x", p); !errors.Is(err, domain.ErrInvalid) {
			t.Errorf("%s: %v", name, err)
		}
	}
	if _, err := e.svc.CreateType(ctx, "org1", "x", TypeInput{Name: "factura"}); !errors.Is(err, domain.ErrInvalid) {
		t.Errorf("duplicate name: %v", err)
	}
	if _, err := e.svc.CreateType(ctx, "org1", "x", TypeInput{Name: "X", StartEvent: "whenever"}); !errors.Is(err, domain.ErrInvalid) {
		t.Errorf("bad start event: %v", err)
	}
	// the General office is the whole company
	if p, err := e.svc.SetPolicy(ctx, "org1", "x", Policy{OfficeID: "general", TypeID: e.inv.ID, RetainDays: 10}); err != nil || p.OfficeID != "" {
		t.Errorf("general = company: %+v %v", p, err)
	}
}

// ---- the janitor ----

func TestJanitorDeletesOnlyWhatIsOverAndClassified(t *testing.T) {
	e := newEnv(t)
	e.policy(t, "", e.inv, 3650, 0)
	e.file("org1", "old-inv", "f-ventas", "luis", 4000*day)
	e.file("org1", "new-inv", "f-ventas", "luis", 100*day)
	e.file("org1", "old-unclassified", "f-ventas", "luis", 9000*day)
	e.file("org1", "factura-old-by-name.pdf", "f-ventas", "luis", 9000*day) // looks like an invoice but nobody said so
	e.classify(t, "old-inv", e.inv, nil)
	e.classify(t, "new-inv", e.inv, nil)
	res, err := e.svc.Run(ctx, "org1", "janitor")
	if err != nil || res.Trashed != 1 {
		t.Fatalf("run = %+v %v", res, err)
	}
	if !e.gone("org1", "old-inv") || e.gone("org1", "new-inv") || e.gone("org1", "old-unclassified") || e.gone("org1", "factura-old-by-name.pdf") {
		t.Fatal("only the classified file that is over may go; a guess from the name never deletes")
	}
	sug, _ := e.svc.Suggestions(ctx, "org1", 10)
	found := false
	for _, s := range sug {
		found = found || (s.FileID == "factura-old-by-name.pdf" && s.TypeID == e.inv.ID)
	}
	if !found {
		t.Fatalf("the name should be suggested: %+v", sug)
	}
	// audit and log of the deletion
	if e.au.count("doc_retention.deleted") != 1 {
		t.Fatalf("audit: %v", e.au.rows)
	}
	log, _ := e.svc.Log(ctx, "org1", 10)
	if len(log) != 1 || log[0].FileID != "old-inv" || log[0].TypeName != "Factura" || log[0].Rule.RetainDays != 3650 || log[0].By != "janitor" || log[0].Source != SourceExplicit {
		t.Fatalf("log: %+v", log)
	}
	// a second run has nothing to do
	if res, _ := e.svc.Run(ctx, "org1", "janitor"); res.Trashed != 0 {
		t.Fatalf("second run: %+v", res)
	}
}

func TestPreviewTouchesNothingAndCountsEverything(t *testing.T) {
	e := newEnv(t)
	e.policy(t, "", e.inv, 365, 0)
	e.file("org1", "a", "f-ventas", "luis", 400*day)
	e.file("org1", "b", "f-ventas", "luis", 10*day)
	e.file("org1", "c", "f-legal", "luis", 400*day)
	e.file("org1", "d", "f-legal", "luis", 400*day)
	for _, id := range []string{"a", "b", "c", "d"} {
		e.classify(t, id, e.inv, nil)
	}
	p, err := e.svc.Preview(ctx, "org1")
	if err != nil {
		t.Fatal(err)
	}
	if p.Counts[StateDue] != 3 || p.Counts[StateNotDue] != 1 || len(p.Samples) != 3 || p.ByType[e.inv.ID][StateDue] != 3 {
		t.Fatalf("preview: %+v", p)
	}
	for _, id := range []string{"a", "b", "c", "d"} {
		if e.gone("org1", id) {
			t.Fatal("a preview must not delete")
		}
	}
	if len(e.st.logs["org1"]) != 0 || e.au.count("doc_retention.deleted") != 0 {
		t.Fatal("a preview leaves no deletion record")
	}
}

func TestClassificationPrecedenceExplicitThenTagThenFolder(t *testing.T) {
	e := newEnv(t)
	e.policy(t, "", e.inv, 100, 0)
	e.policy(t, "", e.cv, 1000, 0)
	// a folder rule makes everything below an invoice
	if err := e.svc.SetFolderRule(ctx, "org1", "cumplimiento", "f-ventas", e.inv.ID); err != nil {
		t.Fatal(err)
	}
	e.file("org1", "by-folder", "f-ventas-mx", "luis", 500*day)              // subfolder inherits the rule: invoice, over
	e.file("org1", "by-tag", "f-ventas", "luis", 500*day, TagPrefix+e.cv.ID) // the tag beats the folder: CV, kept 1000 days
	e.file("org1", "explicit", "f-ventas", "luis", 500*day, TagPrefix+e.cv.ID)
	e.classify(t, "explicit", e.inv, nil) // the explicit choice beats the tag: invoice, over
	e.file("org1", "tag-of-unknown-type", "f-none", "luis", 5000*day, TagPrefix+"dt_ghost")
	res, err := e.svc.Run(ctx, "org1", "janitor")
	if err != nil || res.Trashed != 2 {
		t.Fatalf("run: %+v %v", res, err)
	}
	if !e.gone("org1", "by-folder") || !e.gone("org1", "explicit") || e.gone("org1", "by-tag") || e.gone("org1", "tag-of-unknown-type") {
		t.Fatal("precedence broken")
	}
	// removing the explicit class falls back to the tag
	e.file("org1", "explicit2", "f-ventas", "luis", 500*day, TagPrefix+e.cv.ID)
	e.classify(t, "explicit2", e.inv, nil)
	if err := e.svc.Unclassify(ctx, "org1", "x", "explicit2"); err != nil {
		t.Fatal(err)
	}
	if res, _ := e.svc.Run(ctx, "org1", "janitor"); res.Trashed != 0 || e.gone("org1", "explicit2") {
		t.Fatalf("after unclassify the CV tag rules (1000 days): %+v", res)
	}
	// an archived type stops classifying (nothing is deleted under it)
	archived := true
	if _, err := e.svc.UpdateType(ctx, "org1", "x", e.inv.ID, nil, nil, nil, &archived); err != nil {
		t.Fatal(err)
	}
	e.file("org1", "late", "f-ventas-mx", "luis", 900*day)
	if res, _ := e.svc.Run(ctx, "org1", "janitor"); res.Trashed != 0 || e.gone("org1", "late") {
		t.Fatalf("archived type deletes nothing: %+v", res)
	}
}

func TestEventTypeWaitsForItsDate(t *testing.T) {
	e := newEnv(t)
	e.policy(t, "", e.ctr, 5*365, 0) // contracts: five years after they end
	e.file("org1", "ctr-open", "f-legal", "luis", 9000*day)
	e.file("org1", "ctr-ended-long-ago", "f-legal", "luis", 9000*day)
	e.file("org1", "ctr-ended-recently", "f-legal", "luis", 9000*day)
	e.file("org1", "ctr-by-tag", "f-legal", "luis", 9000*day, TagPrefix+e.ctr.ID)
	long, recent := t0.AddDate(-6, 0, 0), t0.AddDate(-1, 0, 0)
	if _, err := e.svc.Classify(ctx, "org1", "x", "ctr-open", e.ctr.ID, nil); !errors.Is(err, domain.ErrInvalid) {
		t.Fatalf("an event type needs its date: %v", err)
	}
	e.classify(t, "ctr-ended-long-ago", e.ctr, &long)
	e.classify(t, "ctr-ended-recently", e.ctr, &recent)
	p, _ := e.svc.Preview(ctx, "org1")
	if p.Counts[StateDue] != 1 || p.Counts[StateNotDue] != 1 || p.Counts[StateWaiting] != 1 {
		t.Fatalf("plan: %+v", p.Counts)
	}
	res, _ := e.svc.Run(ctx, "org1", "janitor")
	if res.Trashed != 1 || !e.gone("org1", "ctr-ended-long-ago") || e.gone("org1", "ctr-by-tag") || e.gone("org1", "ctr-open") {
		t.Fatalf("only the contract whose end is old enough goes: %+v", res)
	}
}

func TestModifiedStartMovesWithEdits(t *testing.T) {
	e := newEnv(t)
	mod, _ := e.svc.CreateType(ctx, "org1", "x", TypeInput{Name: "Expediente", StartEvent: StartModified})
	e.policy(t, "", mod, 100, 0)
	e.file("org1", "recently-edited", "f-ventas", "luis", 500*day)
	e.files.Touch("org1", "recently-edited", t0.Add(-10*day))
	e.file("org1", "untouched", "f-ventas", "luis", 500*day)
	e.classify(t, "recently-edited", mod, nil)
	e.classify(t, "untouched", mod, nil)
	res, _ := e.svc.Run(ctx, "org1", "janitor")
	if res.Trashed != 1 || e.gone("org1", "recently-edited") || !e.gone("org1", "untouched") {
		t.Fatalf("run: %+v", res)
	}
}

// ---- across departments ----

func TestPoliciesNeverCrossDepartmentsAndComeDownTheTree(t *testing.T) {
	e := newEnv(t)
	e.policy(t, "ventas", e.inv, 100, 0) // only the branch of ventas
	e.file("org1", "ventas-file", "f-ventas", "luis", 500*day)
	e.file("org1", "ventas-mx-file", "f-ventas-mx", "luis", 500*day)
	e.file("org1", "legal-file", "f-legal", "luis", 5000*day)
	e.file("org1", "legal-sub-file", "f-sub", "luis", 5000*day)
	e.file("org1", "no-dept", "f-none", "luis", 5000*day)
	for _, id := range []string{"ventas-file", "ventas-mx-file", "legal-file", "legal-sub-file", "no-dept"} {
		e.classify(t, id, e.inv, nil)
	}
	res, _ := e.svc.Run(ctx, "org1", "janitor")
	if res.Trashed != 2 || !e.gone("org1", "ventas-file") || !e.gone("org1", "ventas-mx-file") {
		t.Fatalf("the branch of ventas goes: %+v", res)
	}
	for _, id := range []string{"legal-file", "legal-sub-file", "no-dept"} {
		if e.gone("org1", id) {
			t.Fatalf("%s belongs to another branch and must be untouched", id)
		}
	}
	// a child that asks for less cannot shorten what the parent requires
	e2 := newEnv(t)
	e2.policy(t, "", e2.inv, 3650, 0)
	e2.policy(t, "ventas-mx", e2.inv, 30, 0)
	e2.file("org1", "mx", "f-ventas-mx", "luis", 1000*day)
	e2.classify(t, "mx", e2.inv, nil)
	if res, _ := e2.svc.Run(ctx, "org1", "janitor"); res.Trashed != 0 {
		t.Fatalf("a department cannot shorten the company's period: %+v", res)
	}
	// ... but it can lengthen it
	e2.policy(t, "ventas-mx", e2.inv, 9000, 0)
	e2.file("org1", "mx2", "f-ventas-mx", "luis", 4000*day)
	e2.file("org1", "ventas2", "f-ventas", "luis", 4000*day)
	e2.classify(t, "mx2", e2.inv, nil)
	e2.classify(t, "ventas2", e2.inv, nil)
	if res, _ := e2.svc.Run(ctx, "org1", "janitor"); res.Trashed != 1 || !e2.gone("org1", "ventas2") || e2.gone("org1", "mx2") {
		t.Fatalf("lengthened for the child only: %+v", res)
	}
}

func TestConflictKeepsTheFileAndIsReported(t *testing.T) {
	e := newEnv(t)
	e.policy(t, "", e.cv, 0, 730)       // privacy: CVs at most two years
	e.policy(t, "legal", e.cv, 3650, 0) // legal needs ten years
	e.file("org1", "cv-legal", "f-legal", "luis", 2000*day)
	e.file("org1", "cv-ventas", "f-ventas", "luis", 2000*day)
	e.classify(t, "cv-legal", e.cv, nil)
	e.classify(t, "cv-ventas", e.cv, nil)
	p, _ := e.svc.Preview(ctx, "org1")
	if p.Counts[StateConflict] != 1 || p.Counts[StateDue] != 1 {
		t.Fatalf("plan: %+v", p.Counts)
	}
	res, _ := e.svc.Run(ctx, "org1", "janitor")
	if res.Trashed != 1 || res.Conflicts != 1 || e.gone("org1", "cv-legal") || !e.gone("org1", "cv-ventas") {
		t.Fatalf("the contradiction keeps the file: %+v", res)
	}
}

// ---- legal hold ----

func TestLegalHoldAlwaysWins(t *testing.T) {
	e := newEnv(t)
	e.policy(t, "", e.inv, 100, 0)
	e.file("org1", "ana-file", "f-legal", "ana", 500*day)      // written by a held person
	e.file("org1", "ventas-file", "f-ventas", "luis", 500*day) // in a held department
	e.file("org1", "luis-legal", "f-legal", "luis", 500*day)   // free
	for _, id := range []string{"ana-file", "ventas-file", "luis-legal"} {
		e.classify(t, id, e.inv, nil)
	}
	if _, err := e.holds.Open(ctx, "org1", "legal", legalhold.OpenInput{Scope: legalhold.ScopeDepartment, Target: "ventas", Reason: "litigio con proveedor"}); err != nil {
		t.Fatal(err)
	}
	p, _ := e.svc.Preview(ctx, "org1")
	if p.Counts[StateHeld] != 2 || p.Counts[StateDue] != 1 {
		t.Fatalf("preview must show the held ones: %+v", p.Counts)
	}
	res, _ := e.svc.Run(ctx, "org1", "janitor")
	if res.Trashed != 1 || e.gone("org1", "ana-file") || e.gone("org1", "ventas-file") || !e.gone("org1", "luis-legal") || !res.OnHold {
		t.Fatalf("held files must stay: %+v", res)
	}
}

func TestLegalHoldOnTheWholeCompanyStopsEverything(t *testing.T) {
	e := newEnv(t)
	e.policy(t, "", e.inv, 100, 0)
	e.file("org1", "x", "f-legal", "luis", 500*day)
	e.classify(t, "x", e.inv, nil)
	if _, err := e.holds.Open(ctx, "org1", "legal", legalhold.OpenInput{Scope: legalhold.ScopeOrg, Reason: "auditoría externa"}); err != nil {
		t.Fatal(err)
	}
	res, err := e.svc.Run(ctx, "org1", "janitor")
	if err != nil || res.Trashed != 0 || e.gone("org1", "x") {
		t.Fatalf("a hold on the company deletes nothing: %+v %v", res, err)
	}
	p, _ := e.svc.Preview(ctx, "org1")
	if p.Counts[StateHeld] != 1 || p.Counts[StateDue] != 0 {
		t.Fatalf("preview: %+v", p.Counts)
	}
}

type brokenHolds struct{}

func (brokenHolds) Insert(context.Context, string, legalhold.Hold) error { return nil }
func (brokenHolds) List(context.Context, string, bool) ([]legalhold.Hold, error) {
	return nil, errors.New("database down")
}
func (brokenHolds) Close(context.Context, string, string, string, string, time.Time) error {
	return nil
}

func TestUnreadableHoldsDeleteNothing(t *testing.T) {
	e := newEnv(t)
	e.policy(t, "", e.inv, 100, 0)
	e.file("org1", "x", "f-legal", "luis", 500*day)
	e.classify(t, "x", e.inv, nil)
	e.svc.Holds = &legalhold.Service{Store: brokenHolds{}}
	if _, err := e.svc.Run(ctx, "org1", "janitor"); err == nil || e.gone("org1", "x") {
		t.Fatalf("fail closed: %v", err)
	}
	if _, err := e.svc.Preview(ctx, "org1"); err == nil {
		t.Fatal("a preview that cannot read the holds must not pretend")
	}
}

// racingFiles opens a hold right after the plan read the files (before the deletion), and edits a file.
type racingFiles struct {
	inner Files
	after func()
	once  sync.Once
}

func (r *racingFiles) Files(c context.Context, org, after string, limit int, keep []string) ([]File, error) {
	out, err := r.inner.Files(c, org, after, limit, keep)
	if len(out) < limit { // the last page: the plan is complete
		r.once.Do(r.after)
	}
	return out, err
}

func (r *racingFiles) FolderExists(c context.Context, org, id string) (bool, error) {
	return r.inner.FolderExists(c, org, id)
}

func (r *racingFiles) FileExists(c context.Context, org, id string) (bool, error) {
	return r.inner.FileExists(c, org, id)
}

func (r *racingFiles) Trash(c context.Context, org string, items []TrashItem, keep []string) ([]string, error) {
	return r.inner.Trash(c, org, items, keep)
}

func TestHoldOpenedAfterThePlanStillStopsTheDeletion(t *testing.T) {
	e := newEnv(t)
	e.policy(t, "", e.inv, 100, 0)
	e.file("org1", "a", "f-legal", "ana", 500*day)
	e.file("org1", "b", "f-legal", "luis", 500*day)
	e.classify(t, "a", e.inv, nil)
	e.classify(t, "b", e.inv, nil)
	e.svc.Files = &racingFiles{inner: e.files, after: func() {
		if _, err := e.holds.Open(ctx, "org1", "legal", legalhold.OpenInput{Scope: legalhold.ScopePerson, Target: "ana", Reason: "investigación interna"}); err != nil {
			t.Error(err)
		}
	}}
	res, err := e.svc.Run(ctx, "org1", "janitor")
	if err != nil || e.gone("org1", "a") || !e.gone("org1", "b") || res.Trashed != 1 {
		t.Fatalf("the hold is judged again at the moment of deleting: %+v %v", res, err)
	}
}

func TestAFileEditedAfterThePlanIsLeftAlone(t *testing.T) {
	e := newEnv(t)
	mod, _ := e.svc.CreateType(ctx, "org1", "x", TypeInput{Name: "Expediente", StartEvent: StartModified})
	e.policy(t, "", mod, 100, 0)
	e.file("org1", "a", "f-legal", "luis", 500*day)
	e.file("org1", "b", "f-legal", "luis", 500*day)
	e.classify(t, "a", mod, nil)
	e.classify(t, "b", mod, nil)
	e.svc.Files = &racingFiles{inner: e.files, after: func() { e.files.Touch("org1", "a", t0) }}
	res, _ := e.svc.Run(ctx, "org1", "janitor")
	if res.Trashed != 1 || e.gone("org1", "a") || !e.gone("org1", "b") {
		t.Fatalf("an edit between the plan and the deletion saves the file: %+v", res)
	}
}

// ---- organizations and the schedule ----

func TestAnotherOrganizationIsNeverTouched(t *testing.T) {
	e := newEnv(t)
	e.policy(t, "", e.inv, 100, 0)
	e.file("org1", "mine", "f-legal", "luis", 500*day)
	e.file("org2", "theirs", "f-legal", "luis", 500*day)
	e.classify(t, "mine", e.inv, nil)
	if _, err := e.svc.Classify(ctx, "org2", "x", "theirs", e.inv.ID, nil); err == nil {
		t.Fatal("a type of org1 must not classify files of org2")
	}
	if _, err := e.svc.Classify(ctx, "org1", "x", "theirs", e.inv.ID, nil); !errors.Is(err, domain.ErrNotFound) {
		t.Fatalf("a file of org2 is not visible from org1: %v", err)
	}
	e.svc.Run(ctx, "org1", "janitor")
	e.svc.Run(ctx, "org2", "janitor")
	if !e.gone("org1", "mine") || e.gone("org2", "theirs") {
		t.Fatal("isolation between organizations")
	}
}

func TestTickRunsOnlyEnabledOrganizationsAndOncePerPeriod(t *testing.T) {
	e := newEnv(t)
	e.policy(t, "", e.inv, 100, 0)
	e.file("org1", "x", "f-legal", "luis", 500*day)
	e.classify(t, "x", e.inv, nil)
	e.svc.OrgIDs = func(context.Context) ([]string, error) { return []string{"org1", "demo"}, nil }
	e.svc.Protected = map[string]bool{"demo": true}
	e.svc.Tick(ctx)
	if e.gone("org1", "x") {
		t.Fatal("the janitor is off by default")
	}
	if _, err := e.svc.SetEnabled(ctx, "org1", "cumplimiento", true); err != nil {
		t.Fatal(err)
	}
	e.svc.Tick(ctx)
	if !e.gone("org1", "x") {
		t.Fatal("enabled: it must run")
	}
	e.file("org1", "y", "f-legal", "luis", 500*day)
	e.classify(t, "y", e.inv, nil)
	e.svc.Tick(ctx)
	if e.gone("org1", "y") {
		t.Fatal("once per period")
	}
	st, _ := e.svc.Settings(ctx, "org1")
	if !st.Enabled || st.LastResult == nil || st.LastResult.Trashed != 1 {
		t.Fatalf("settings: %+v", st)
	}
	if _, err := e.svc.Run(ctx, "demo", "x"); !errors.Is(err, domain.ErrInvalid) {
		t.Fatalf("the demo organization is protected: %v", err)
	}
	e.svc.Protected["org1"] = true
	if _, err := e.svc.Run(ctx, "org1", "x"); !errors.Is(err, domain.ErrInvalid) {
		t.Fatalf("a protected organization is never purged: %v", err)
	}
}

func TestRunIsCappedPerBatch(t *testing.T) {
	e := newEnv(t)
	e.svc.Batch = 3
	e.policy(t, "", e.inv, 100, 0)
	for i := 0; i < 7; i++ {
		id := fmt.Sprintf("f%d", i)
		e.file("org1", id, "f-legal", "luis", 500*day)
		e.classify(t, id, e.inv, nil)
	}
	res, _ := e.svc.Run(ctx, "org1", "janitor")
	if res.Trashed != 3 || !res.Capped {
		t.Fatalf("batch: %+v", res)
	}
}
