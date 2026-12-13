package promotion

import (
	"context"
	"errors"
	"fmt"
	"strings"
	"sync"
	"testing"
	"time"

	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/evalcenter"
)

// fakeVersions is the history of ONE agent: versions with a hash and an author, and a live configuration.
type fakeVersions struct {
	mu     sync.Mutex
	vers   map[int]VersionInfo
	head   int
	live   string // the fingerprint of the live configuration
	author string // who the next edit is attributed to
}

func newVersions() *fakeVersions {
	f := &fakeVersions{vers: map[int]VersionInfo{}}
	f.edit("h1", "ana")
	return f
}

// edit changes the live configuration (a new version, as the history hook would record it).
func (f *fakeVersions) edit(hash, author string) {
	f.mu.Lock()
	defer f.mu.Unlock()
	f.head++
	f.vers[f.head] = VersionInfo{Version: f.head, Hash: hash, Author: author}
	f.live = hash
}

func (f *fakeVersions) Current(_ context.Context, _, _, _ string) (VersionInfo, error) {
	f.mu.Lock()
	defer f.mu.Unlock()
	return f.vers[f.head], nil
}
func (f *fakeVersions) Live(context.Context, string, string) (string, error) {
	f.mu.Lock()
	defer f.mu.Unlock()
	return f.live, nil
}
func (f *fakeVersions) Get(_ context.Context, _, _ string, n int) (VersionInfo, error) {
	f.mu.Lock()
	defer f.mu.Unlock()
	if v, ok := f.vers[n]; ok {
		return v, nil
	}
	return VersionInfo{}, domain.ErrNotFound
}
func (f *fakeVersions) Diff(_ context.Context, _, _ string, from, to int) ([]Change, error) {
	return []Change{{Field: "instructions", From: []byte(fmt.Sprintf(`"v%d"`, from)), To: []byte(fmt.Sprintf(`"v%d"`, to))}}, nil
}

// restore is what the history service does: a NEW version with the target's configuration.
func (f *fakeVersions) restore(_ context.Context, n int) (VersionInfo, bool, error) {
	f.mu.Lock()
	t := f.vers[n]
	f.mu.Unlock()
	f.edit(t.Hash, "system")
	return f.vers[f.head], false, nil
}

type rig struct {
	svc   *Service
	vers  *fakeVersions
	evals *evalcenter.MemStore
	audit []string
}

// the tree: general > ventas > ventas-nacional ; general > legal. The agent lives in ventas-nacional.
var chains = map[string][]string{"general": {"general"}, "ventas": {"ventas", "general"}, "ventas-nacional": {"ventas-nacional", "ventas", "general"}, "legal": {"legal", "general"}}

func newRig() *rig {
	r := &rig{vers: newVersions(), evals: evalcenter.NewMemStore()}
	r.svc = New(Config{Store: NewMemStore(), Evals: r.evals, Versions: r.vers, OrgID: "org",
		Scope: func(_ context.Context, _, id string) (string, []string, error) {
			if id != "bot" {
				return "", nil, domain.ErrNotFound
			}
			return "ventas-nacional", chains["ventas-nacional"], nil
		},
		OfficeChain: func(_ context.Context, _, office string) ([]string, error) {
			if c, ok := chains[office]; ok {
				return c, nil
			}
			return nil, domain.ErrNotFound
		},
		ConnectionOffice: func(_ context.Context, _, id string) (string, error) {
			switch id {
			case "conn-company":
				return "", nil
			case "conn-ventas":
				return "ventas", nil
			case "conn-legal":
				return "legal", nil
			}
			return "", domain.ErrNotFound
		},
		Audit: func(_ context.Context, _, actor, action, _ string, d map[string]any) {
			r.audit = append(r.audit, actor+":"+action)
		}})
	return r
}

var ctx = context.Background()

func (r *rig) set(t *testing.T, id, office string) evalcenter.Set {
	t.Helper()
	s := evalcenter.Set{ID: id, OfficeID: office, Name: "Set " + id, Revision: 1, CreatedAt: time.Now(), Cases: []evalcenter.Case{{ID: "c"}}}
	if err := r.evals.PutSet(ctx, "org", s, 0); err != nil {
		t.Fatal(err)
	}
	return s
}

var runN int

// ran records a finished run of the set on the CURRENT live configuration.
func (r *rig) ran(set string, rev, score int, status string) {
	runN++
	r.vers.mu.Lock()
	h := r.vers.live
	v := r.vers.head
	r.vers.mu.Unlock()
	_ = r.evals.AddRun(ctx, "org", evalcenter.Run{ID: fmt.Sprintf("run%d", runN), SetID: set, SetRevision: rev, AgentID: "bot", Version: v, ConfigHash: h,
		Status: status, Score: score, Total: 4, Passed: 4, FinishedAt: time.Now().Add(time.Duration(runN) * time.Millisecond)})
}

func (r *rig) require(t *testing.T, office, set string, min int) {
	t.Helper()
	if _, err := r.svc.SetRequirement(ctx, "lider", office, set, min, ""); err != nil {
		t.Fatal(err)
	}
}

func (r *rig) toProduction(t *testing.T) Promotion {
	t.Helper()
	if _, err := r.svc.SendToTest(ctx, "ana", "bot", ""); err != nil {
		t.Fatal(err)
	}
	p, err := r.svc.RequestProduction(ctx, "ana", "bot", "listo")
	if err != nil {
		t.Fatal(err)
	}
	return p
}

func dec(actor string) Decider { return Decider{Actor: actor, MayDecide: true} }
func approve(r *rig, p Promotion, who string) (Promotion, error) {
	return r.svc.Approve(ctx, ApproveInput{ID: p.ID, Decider: dec(who)})
}

func TestHappyPathDraftTestProductionWithDiff(t *testing.T) {
	r := newRig()
	p := r.toProduction(t)
	if p.Status != StatusPending || p.Version != 1 || len(p.Diff) != 1 || p.Gate == nil || !p.Gate.Passed {
		t.Fatalf("%+v", p)
	}
	got, err := approve(r, p, "lider")
	if err != nil || got.Status != StatusApplied || got.DecidedBy != "lider" {
		t.Fatalf("%+v %v", got, err)
	}
	st, _ := r.svc.State(ctx, "bot")
	if st.Production == nil || st.Production.Version != 1 || st.Drift || st.Test == nil || st.Pending != nil {
		t.Fatalf("%+v", st)
	}
	r.vers.edit("h2", "ana")
	if st, _ = r.svc.State(ctx, "bot"); !st.Drift || st.Draft.Version != 2 {
		t.Fatalf("drift: %+v", st)
	}
}

func TestProductionNeedsTestAndTheSameVersion(t *testing.T) {
	r := newRig()
	if _, err := r.svc.RequestProduction(ctx, "ana", "bot", ""); CodeOf(err) != "not_in_test" {
		t.Fatalf("%v", err)
	}
	r.svc.SendToTest(ctx, "ana", "bot", "")
	r.vers.edit("h2", "ana") // edited after being sent to test
	if _, err := r.svc.RequestProduction(ctx, "ana", "bot", ""); CodeOf(err) != "changed_since_test" {
		t.Fatalf("%v", err)
	}
	if _, err := r.svc.SendToTest(ctx, "ana", "bot", ""); err != nil {
		t.Fatal(err)
	}
	if _, err := r.svc.SendToTest(ctx, "ana", "bot", ""); CodeOf(err) != "already_in_test" {
		t.Fatalf("%v", err)
	}
}

// The version changes between the request and the approval: what was reviewed is not what is there. The request dies.
func TestVersionChangedBetweenRequestAndApprovalIsRefused(t *testing.T) {
	r := newRig()
	p := r.toProduction(t)
	r.vers.edit("h-sneaky", "ana")
	if _, err := approve(r, p, "lider"); CodeOf(err) != "stale_version" {
		t.Fatalf("%v", err)
	}
	got, _ := r.svc.Get(ctx, p.ID)
	if got.Status != StatusSuperseded {
		t.Fatalf("status %s", got.Status)
	}
	if st, _ := r.svc.State(ctx, "bot"); st.Production != nil {
		t.Fatalf("nothing may reach production: %+v", st.Production)
	}
	// even a second approval attempt of the dead request fails
	if _, err := approve(r, p, "lider"); CodeOf(err) != "not_pending" {
		t.Fatalf("%v", err)
	}
	// the live config is edited but the history lags behind (no new version yet): the live fingerprint still catches it
	r2 := newRig()
	p2 := r2.toProduction(t)
	r2.vers.mu.Lock()
	r2.vers.live = "unrecorded-edit"
	r2.vers.mu.Unlock()
	if _, err := approve(r2, p2, "lider"); CodeOf(err) != "stale_version" {
		t.Fatalf("unrecorded edit: %v", err)
	}
}

func TestNobodyApprovesTheirOwnRequestOrTheirOwnVersion(t *testing.T) {
	r := newRig()
	p := r.toProduction(t) // requested by ana, written by ana
	if _, err := approve(r, p, "ana"); CodeOf(err) != "own_request" {
		t.Fatalf("%v", err)
	}
	// somebody else asks, but the version was written by the approver
	r2 := newRig()
	r2.svc.SendToTest(ctx, "ana", "bot", "")
	p2, _ := r2.svc.RequestProduction(ctx, "beto", "bot", "")
	if _, err := approve(r2, p2, "ana"); CodeOf(err) != "own_change" {
		t.Fatalf("author approving: %v", err)
	}
	// not a decider at all
	if _, err := r2.svc.Approve(ctx, ApproveInput{ID: p2.ID, Decider: Decider{Actor: "carla"}}); CodeOf(err) != "not_approver" {
		t.Fatalf("%v", err)
	}
	// an agent or the system never approves, not even with MayDecide
	for _, who := range []string{"", "system", "agent:bot", "orchestrator"} {
		if _, err := r2.svc.Approve(ctx, ApproveInput{ID: p2.ID, Decider: dec(who)}); CodeOf(err) != "humans_only" {
			t.Fatalf("%q: %v", who, err)
		}
	}
	if _, err := approve(r2, p2, "lider"); err != nil {
		t.Fatal(err)
	}
}

func TestMandatoryEvaluationsBlockWithAPlainExplanation(t *testing.T) {
	r := newRig()
	r.set(t, "s1", "ventas")
	r.require(t, "ventas", "s1", 80)
	p := r.toProduction(t)
	if p.Gate.Passed || p.Gate.Items[0].Status != GateNotRun {
		t.Fatalf("%+v", p.Gate)
	}
	_, err := approve(r, p, "lider")
	g := GateOf(err)
	if CodeOf(err) != "gate_failed" || g == nil || !strings.Contains(err.Error(), "falta evaluar esta versión con «Set s1»") {
		t.Fatalf("%v", err)
	}
	if !errors.Is(err, domain.ErrConflict) {
		t.Fatal("must be a conflict")
	}
	r.ran("s1", 1, 70, evalcenter.RunDone)
	if _, err = approve(r, p, "lider"); !strings.Contains(err.Error(), "sacó 70 y se pide al menos 80") {
		t.Fatalf("%v", err)
	}
	r.ran("s1", 1, 90, evalcenter.RunDone)
	if _, err = approve(r, p, "lider"); err != nil {
		t.Fatalf("a passing run must open the gate: %v", err)
	}
}

// The evidence must be of THIS configuration, of the current revision of the set, complete, and the last one wins.
func TestEvidenceOfAnotherVersionStaleIncompleteOrChangedSetProvesNothing(t *testing.T) {
	r := newRig()
	r.set(t, "s1", "ventas")
	r.require(t, "ventas", "s1", 80)
	r.ran("s1", 1, 100, evalcenter.RunDone) // passes... on h1
	r.vers.edit("h2", "ana")                // ...then the agent changes: that evidence is of another version
	p := r.toProduction(t)
	if p.Gate.Passed || p.Gate.Items[0].Status != GateNotRun {
		t.Fatalf("evidence of an older version counted: %+v", p.Gate)
	}
	r.ran("s1", 1, 100, evalcenter.RunStale)
	if _, err := approve(r, p, "lider"); !strings.Contains(err.Error(), "cambió mientras corría") {
		t.Fatalf("%v", err)
	}
	r.ran("s1", 1, 100, evalcenter.RunIncomplete)
	if _, err := approve(r, p, "lider"); !strings.Contains(err.Error(), "no pudo calificar") {
		t.Fatalf("%v", err)
	}
	r.ran("s1", 1, 100, evalcenter.RunDone)
	// the department makes the set easier (a new revision): the earlier pass says nothing about the new one
	s, _ := r.evals.GetSet(ctx, "org", "s1")
	s.Revision = 2
	_ = r.evals.PutSet(ctx, "org", s, 1)
	if _, err := approve(r, p, "lider"); !strings.Contains(err.Error(), "cambió después de la última evaluación") {
		t.Fatalf("%v", err)
	}
	// a failing run AFTER a passing one decides: a bad result cannot be hidden by an older good one
	r.ran("s1", 2, 100, evalcenter.RunDone)
	r.ran("s1", 2, 40, evalcenter.RunDone)
	if _, err := approve(r, p, "lider"); !strings.Contains(err.Error(), "sacó 40") {
		t.Fatalf("%v", err)
	}
}

// Requirements go down the tree; for the same set the strictest wins; sets add up; a department never loosens the ones above.
func TestRequirementsInheritDownTheTreeStrictestWins(t *testing.T) {
	r := newRig()
	r.set(t, "s1", "general")
	r.set(t, "s2", "ventas")
	r.require(t, "general", "s1", 60)
	r.require(t, "ventas", "s1", 90)          // stricter than the company
	r.require(t, "ventas-nacional", "s1", 50) // looser: must not loosen anything
	r.require(t, "ventas", "s2", 70)
	r.require(t, "legal", "s1", 99) // another branch: does not apply to this agent
	p := r.toProduction(t)
	byID := map[string]GateItem{}
	for _, it := range p.Gate.Items {
		byID[it.SetID] = it
	}
	if len(p.Gate.Items) != 2 || byID["s1"].MinScore != 90 || byID["s2"].MinScore != 70 || len(byID["s1"].RequiredBy) != 3 {
		t.Fatalf("%+v", p.Gate)
	}
	r.ran("s1", 1, 85, evalcenter.RunDone)
	r.ran("s2", 1, 100, evalcenter.RunDone)
	if _, err := approve(r, p, "lider"); CodeOf(err) != "gate_failed" {
		t.Fatalf("85 < 90: %v", err)
	}
	r.ran("s1", 1, 90, evalcenter.RunDone)
	if _, err := approve(r, p, "lider"); err != nil {
		t.Fatal(err)
	}
}

func TestRequirementValidation(t *testing.T) {
	r := newRig()
	r.set(t, "legalset", "legal")
	r.set(t, "child", "ventas-nacional")
	one := evalcenter.Set{ID: "one", OfficeID: "ventas", AgentID: "bot", Name: "x", Revision: 1, Cases: []evalcenter.Case{{ID: "c"}}}
	_ = r.evals.PutSet(ctx, "org", one, 0)
	if _, err := r.svc.SetRequirement(ctx, "lider", "ventas", "legalset", 50, ""); CodeOf(err) != "set_other_office" {
		t.Fatalf("a set of another branch: %v", err)
	}
	if _, err := r.svc.SetRequirement(ctx, "lider", "ventas", "child", 50, ""); CodeOf(err) != "set_other_office" {
		t.Fatalf("a set of a department BELOW cannot be required of the one above: %v", err)
	}
	if _, err := r.svc.SetRequirement(ctx, "lider", "ventas", "one", 50, ""); CodeOf(err) != "set_for_one_agent" {
		t.Fatalf("%v", err)
	}
	if _, err := r.svc.SetRequirement(ctx, "lider", "ventas", "nope", 50, ""); !errors.Is(err, domain.ErrNotFound) {
		t.Fatalf("%v", err)
	}
	if _, err := r.svc.SetRequirement(ctx, "lider", "nowhere", "child", 50, ""); !errors.Is(err, domain.ErrNotFound) {
		t.Fatalf("%v", err)
	}
	for _, m := range []int{0, 101, -3} {
		if _, err := r.svc.SetRequirement(ctx, "lider", "ventas-nacional", "child", m, ""); CodeOf(err) != "score_range" {
			t.Fatalf("%d: %v", m, err)
		}
	}
	// the same pair replaces, it does not duplicate
	a, _ := r.svc.SetRequirement(ctx, "lider", "ventas-nacional", "child", 50, "")
	b, _ := r.svc.SetRequirement(ctx, "lider", "ventas-nacional", "child", 80, "")
	if a.ID != b.ID || b.MinScore != 80 {
		t.Fatalf("%+v %+v", a, b)
	}
	if l, _ := r.svc.Requirements(ctx); len(l) != 1 {
		t.Fatalf("%+v", l)
	}
	if !r.svc.SetRequired(ctx, "org", "child") || r.svc.SetRequired(ctx, "org", "legalset") {
		t.Fatal("SetRequired")
	}
	if _, err := r.svc.SetRequirement(ctx, "system", "ventas", "child", 50, ""); CodeOf(err) != "humans_only" {
		t.Fatalf("%v", err)
	}
}

// A requirement whose set was deleted fails closed.
func TestMissingSetBlocksInsteadOfOpening(t *testing.T) {
	r := newRig()
	r.set(t, "s1", "ventas")
	r.require(t, "ventas", "s1", 50)
	_ = r.evals.DeleteSet(ctx, "org", "s1")
	p := r.toProduction(t)
	if p.Gate.Passed || p.Gate.Items[0].Status != GateSetMissing {
		t.Fatalf("%+v", p.Gate)
	}
}

func TestEmergencyOverrideOnlyDirectionWithReasonAndAudit(t *testing.T) {
	r := newRig()
	r.set(t, "s1", "ventas")
	r.require(t, "ventas", "s1", 80)
	p := r.toProduction(t)
	if _, err := r.svc.Approve(ctx, ApproveInput{ID: p.ID, Decider: dec("lider"), Override: true, Reason: "es urgente por el cliente grande"}); CodeOf(err) != "override_not_allowed" {
		t.Fatalf("a leader cannot override: %v", err)
	}
	d := Decider{Actor: "dir", MayDecide: true, Direction: true}
	if _, err := r.svc.Approve(ctx, ApproveInput{ID: p.ID, Decider: d, Override: true, Reason: "urgente"}); CodeOf(err) != "override_reason_required" {
		t.Fatalf("%v", err)
	}
	// the override does not skip the other checks: the agent changed, the request dies
	r.vers.edit("h2", "ana")
	if _, err := r.svc.Approve(ctx, ApproveInput{ID: p.ID, Decider: d, Override: true, Reason: "es urgente por el cliente grande"}); CodeOf(err) != "stale_version" {
		t.Fatalf("%v", err)
	}
	// nor the separation: the direction does not approve what they asked for
	r.svc.SendToTest(ctx, "dir", "bot", "")
	p2, _ := r.svc.RequestProduction(ctx, "dir", "bot", "")
	if _, err := r.svc.Approve(ctx, ApproveInput{ID: p2.ID, Decider: d, Override: true, Reason: "es urgente por el cliente grande"}); CodeOf(err) != "own_request" {
		t.Fatalf("%v", err)
	}
	r.svc.Cancel(ctx, d, p2.ID)
	p3, _ := r.svc.RequestProduction(ctx, "beto", "bot", "")
	got, err := r.svc.Approve(ctx, ApproveInput{ID: p3.ID, Decider: d, Override: true, Reason: "es urgente por el cliente grande"})
	if err != nil || !got.Override || got.OverrideReason == "" || got.Gate == nil || got.Gate.Passed {
		t.Fatalf("%+v %v", got, err)
	}
	var audited bool
	for _, a := range r.audit {
		audited = audited || a == "dir:promotion.override"
	}
	if !audited {
		t.Fatalf("audit: %v", r.audit)
	}
}

func TestRejectAndCancel(t *testing.T) {
	r := newRig()
	p := r.toProduction(t)
	if _, err := r.svc.Reject(ctx, dec("lider"), p.ID, " "); CodeOf(err) != "note_required" {
		t.Fatalf("%v", err)
	}
	if _, err := r.svc.Reject(ctx, Decider{Actor: "carla"}, p.ID, "no"); CodeOf(err) != "not_approver" {
		t.Fatalf("%v", err)
	}
	if _, err := r.svc.RequestProduction(ctx, "ana", "bot", ""); CodeOf(err) != "already_pending" {
		t.Fatalf("%v", err)
	}
	if _, err := r.svc.Cancel(ctx, Decider{Actor: "carla"}, p.ID); CodeOf(err) != "not_yours" {
		t.Fatalf("%v", err)
	}
	if _, err := r.svc.Reject(ctx, dec("lider"), p.ID, "faltan pruebas"); err != nil {
		t.Fatal(err)
	}
	if _, err := approve(r, p, "lider"); CodeOf(err) != "not_pending" {
		t.Fatalf("%v", err)
	}
	p2, err := r.svc.RequestProduction(ctx, "ana", "bot", "")
	if err != nil {
		t.Fatal(err)
	}
	if c, err := r.svc.Cancel(ctx, Decider{Actor: "ana"}, p2.ID); err != nil || c.Status != StatusCancelled {
		t.Fatalf("%+v %v", c, err)
	}
}

// Rollback: to a version production held; it passes the gate with TODAY's requirements; a now-mandatory evaluation that the
// old version never took blocks it, and only the direction overrides.
func TestRollbackGateUsesTodaysRequirements(t *testing.T) {
	r := newRig()
	p1 := r.toProduction(t) // v1 -> production
	if _, err := approve(r, p1, "lider"); err != nil {
		t.Fatal(err)
	}
	r.vers.edit("h2", "ana")
	r.svc.SendToTest(ctx, "ana", "bot", "")
	p2, _ := r.svc.RequestProduction(ctx, "ana", "bot", "")
	if _, err := approve(r, p2, "lider"); err != nil {
		t.Fatal(err)
	}
	if ts, _ := r.svc.RollbackTargets(ctx, "bot"); len(ts) != 1 || ts[0] != 1 {
		t.Fatalf("targets: %v", ts)
	}
	if _, err := r.svc.RequestRollback(ctx, "ana", "bot", 2, ""); CodeOf(err) != "not_a_rollback_target" {
		t.Fatalf("the current version is no target: %v", err)
	}
	if _, err := r.svc.RequestRollback(ctx, "ana", "bot", 7, ""); CodeOf(err) != "not_a_rollback_target" {
		t.Fatalf("a version production never held: %v", err)
	}
	// a requirement that did not exist when v1 went to production
	r.set(t, "s1", "ventas")
	r.require(t, "ventas", "s1", 80)
	rb, err := r.svc.RequestRollback(ctx, "ana", "bot", 1, "falla en producción")
	if err != nil || rb.Kind != KindRollback || rb.BaseVersion != 2 || rb.Gate.Passed {
		t.Fatalf("%+v %v", rb, err)
	}
	in := ApproveInput{ID: rb.ID, Decider: dec("lider"), Restore: r.vers.restore}
	if _, err := r.svc.Approve(ctx, in); CodeOf(err) != "gate_failed" {
		t.Fatalf("rollback to a version that no longer passes: %v", err)
	}
	if st, _ := r.svc.State(ctx, "bot"); st.Production.Version != 2 || st.Draft.Version != 2 {
		t.Fatalf("a refused rollback must not touch anything: %+v", st)
	}
	// the direction overrides: the restore runs and production holds the NEW version that equals v1
	in.Decider = Decider{Actor: "dir", MayDecide: true, Direction: true}
	in.Override, in.Reason = true, "incidente: el agente promete descuentos que no existen"
	got, err := r.svc.Approve(ctx, in)
	if err != nil || got.AppliedVersion != 3 || got.AppliedHash != "h1" || !got.Override {
		t.Fatalf("%+v %v", got, err)
	}
	st, _ := r.svc.State(ctx, "bot")
	if st.Production.Version != 3 || st.Production.ConfigHash != "h1" || st.Test.Version != 3 || st.Drift {
		t.Fatalf("%+v", st)
	}
	// the restored configuration is the evaluated one: evaluate it and a normal rollback needs no override
	if ts, _ := r.svc.RollbackTargets(ctx, "bot"); len(ts) != 2 {
		t.Fatalf("targets after rollback: %v", ts)
	}
}

func TestRollbackNeedsRestoreAndSeparationOfDuties(t *testing.T) {
	r := newRig()
	p1 := r.toProduction(t)
	approve(r, p1, "lider")
	r.vers.edit("h2", "ana")
	r.svc.SendToTest(ctx, "ana", "bot", "")
	p2, _ := r.svc.RequestProduction(ctx, "ana", "bot", "")
	approve(r, p2, "lider")
	rb, _ := r.svc.RequestRollback(ctx, "beto", "bot", 1, "")
	if _, err := r.svc.Approve(ctx, ApproveInput{ID: rb.ID, Decider: dec("beto"), Restore: r.vers.restore}); CodeOf(err) != "own_request" {
		t.Fatalf("%v", err)
	}
	if _, err := r.svc.Approve(ctx, ApproveInput{ID: rb.ID, Decider: dec("lider")}); CodeOf(err) != "alm_unavailable" {
		t.Fatalf("no restore: %v", err)
	}
	// a rollback whose restore fails stays pending and changes nothing
	boom := errors.New("boom")
	if _, err := r.svc.Approve(ctx, ApproveInput{ID: rb.ID, Decider: dec("lider"), Restore: func(context.Context, int) (VersionInfo, bool, error) { return VersionInfo{}, false, boom }}); !errors.Is(err, boom) {
		t.Fatalf("%v", err)
	}
	if got, _ := r.svc.Get(ctx, rb.ID); got.Status != StatusPending {
		t.Fatalf("%+v", got)
	}
	if c, err := r.svc.Cancel(ctx, dec("lider"), rb.ID); err != nil || c.Status != StatusCancelled {
		t.Fatalf("%+v %v", c, err)
	}
}

func TestBindingsPerEnvironment(t *testing.T) {
	r := newRig()
	if _, err := r.svc.SetBinding(ctx, "ana", "bot", EnvTest, "erp", "conn-ventas"); err != nil {
		t.Fatal(err)
	}
	if _, err := r.svc.SetBinding(ctx, "ana", "bot", EnvProduction, "erp", "conn-company"); err != nil {
		t.Fatal(err)
	}
	if _, err := r.svc.SetBinding(ctx, "ana", "bot", EnvProduction, "erp", "conn-legal"); CodeOf(err) != "connection_other_office" {
		t.Fatalf("a connection of another branch: %v", err)
	}
	if _, err := r.svc.SetBinding(ctx, "ana", "bot", EnvProduction, "erp", "ghost"); !errors.Is(err, domain.ErrNotFound) {
		t.Fatalf("%v", err)
	}
	if _, err := r.svc.SetBinding(ctx, "ana", "bot", "draft", "erp", "conn-company"); CodeOf(err) != "bad_env" {
		t.Fatalf("%v", err)
	}
	if id, ok := r.svc.Resolve(ctx, "org", "bot", EnvTest, "erp"); !ok || id != "conn-ventas" {
		t.Fatalf("%v %v", id, ok)
	}
	if id, _ := r.svc.Resolve(ctx, "org", "bot", EnvProduction, "erp"); id != "conn-company" {
		t.Fatal(id)
	}
	if _, ok := r.svc.Resolve(ctx, "org", "bot", EnvProduction, "crm"); ok {
		t.Fatal("unbound connector")
	}
	// the same connection in both environments is flagged
	r.svc.SetBinding(ctx, "ana", "bot", EnvTest, "erp", "conn-company")
	st, _ := r.svc.State(ctx, "bot")
	if len(st.SharedConnections) != 1 || st.SharedConnections[0] != "erp" || len(st.Bindings) != 2 {
		t.Fatalf("%+v", st)
	}
	// the promotion records the production bindings it was decided with
	p := r.toProduction(t)
	if len(p.Bindings) != 1 || p.Bindings[0].ConnectionID != "conn-company" {
		t.Fatalf("%+v", p.Bindings)
	}
	if err := r.svc.RemoveBinding(ctx, "ana", "bot", EnvTest, "erp"); err != nil {
		t.Fatal(err)
	}
	if err := r.svc.RemoveBinding(ctx, "ana", "bot", EnvTest, "erp"); !errors.Is(err, domain.ErrNotFound) {
		t.Fatalf("%v", err)
	}
}

func TestMachinesCannotRequest(t *testing.T) {
	r := newRig()
	for _, who := range []string{"", "system", "agent:bot", "scheduler"} {
		if _, err := r.svc.SendToTest(ctx, who, "bot", ""); CodeOf(err) != "humans_only" {
			t.Fatalf("%q: %v", who, err)
		}
		if _, err := r.svc.RequestProduction(ctx, who, "bot", ""); CodeOf(err) != "humans_only" {
			t.Fatalf("%q: %v", who, err)
		}
	}
	if _, err := r.svc.SendToTest(ctx, "ana", "ghost", ""); !errors.Is(err, domain.ErrNotFound) {
		t.Fatalf("%v", err)
	}
}

func (f *fakeVersions) Last(context.Context, string, string) (VersionInfo, bool, error) {
	f.mu.Lock()
	defer f.mu.Unlock()
	v, ok := f.vers[f.head]
	return v, ok, nil
}

// When the direction has only one person, they approve their own request with a written reason and the record is marked.
func TestSoleApproverApprovesOwnRequestWithReasonAndMark(t *testing.T) {
	r := newRig()
	p := r.toProduction(t) // ana asked and wrote it
	sole := Decider{Actor: "ana", MayDecide: true, Direction: true, SoleApprover: true}
	if _, err := r.svc.Approve(ctx, ApproveInput{ID: p.ID, Decider: sole}); CodeOf(err) != "sole_reason_required" {
		t.Fatalf("without a reason: %v", err)
	}
	if _, err := r.svc.Approve(ctx, ApproveInput{ID: p.ID, Decider: sole, Reason: "corto"}); CodeOf(err) != "sole_reason_required" {
		t.Fatalf("short reason: %v", err)
	}
	// a leader who is not the direction never gets the exception, even if flagged
	if _, err := r.svc.Approve(ctx, ApproveInput{ID: p.ID, Decider: Decider{Actor: "ana", MayDecide: true, SoleApprover: true}, Reason: "no queda nadie mas para aprobar"}); CodeOf(err) != "own_request" {
		t.Fatalf("not direction: %v", err)
	}
	got, err := r.svc.Approve(ctx, ApproveInput{ID: p.ID, Decider: sole, Reason: "soy la unica persona de la direccion"})
	if err != nil || !got.Sole || got.Status != StatusApplied || got.DecisionNote != "soy la unica persona de la direccion" {
		t.Fatalf("sole approval: %+v %v", got, err)
	}
	// with somebody else available the normal rule applies
	r2 := newRig()
	p2 := r2.toProduction(t)
	if _, err := r2.svc.Approve(ctx, ApproveInput{ID: p2.ID, Decider: Decider{Actor: "ana", MayDecide: true, Direction: true}, Reason: "no deberia poder aprobar"}); CodeOf(err) != "own_request" {
		t.Fatalf("%v", err)
	}
	// an ordinary approval by someone else is not marked
	r3 := newRig()
	p3 := r3.toProduction(t)
	if got, err := approve(r3, p3, "beto"); err != nil || got.Sole {
		t.Fatalf("%+v %v", got, err)
	}
}
