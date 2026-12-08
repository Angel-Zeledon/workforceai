package trust

import (
	"math/rand"
	"testing"
	"time"
)

var t0 = time.Date(2026, 10, 1, 12, 0, 0, 0, time.UTC)

// past probation: tracked 20 days ago with plenty of decisions
func base(level, ceiling string, c Counts) Input {
	now := t0.Add(20 * 24 * time.Hour)
	return Input{Level: level, Ceiling: ceiling, Now: now, TrackingSince: t0, LevelSince: t0, ProbationCounts: c, Counts: c}
}

func TestLadder(t *testing.T) {
	if Up(LevelApproveEach) != LevelRules || Up(LevelAutonomous) != "" || Up("bogus") != "" {
		t.Fatal("Up")
	}
	if Down(LevelRules) != LevelApproveEach || Down(LevelSuggest) != "" || Down("bogus") != "" {
		t.Fatal("Down")
	}
	if Rank(LevelSuggest) != 1 || Rank(LevelAutonomous) != 4 || Rank("x") != 0 {
		t.Fatal("Rank")
	}
}

// strong adds what a promotion now needs besides the absence of incidents: an acceptance test of 20 cases (6 of
// them taken from the agent's own work) with 19 right, and 19 coincidences out of 20 shadow tasks.
func strong(in Input) Input {
	in.Test = &EmployeeTest{RunID: "et_1", Score: 95, Passed: 19, Failed: 1, Total: 20, Real: 6, At: in.Now.Add(-time.Hour), Authors: []string{"writer"}}
	in.Shadow = &ShadowEvidence{Target: 20, Done: 20, Agreed: 19}
	return in
}

func TestPromotionNeedsStrongEvidence(t *testing.T) {
	cases := []struct {
		name string
		c    Counts
		q    *Quality
		want string
	}{
		{"clean record", Counts{Approved: 20, TasksDone: 10}, nil, RecPromote},
		{"the approval rate is information, not the trigger", Counts{Approved: 18, Rejected: 2}, nil, RecPromote},
		{"few approvals still promote: they are not the evidence", Counts{Approved: 10}, nil, RecPromote},
		{"one policy denial blocks it", Counts{Approved: 30, PolicyDenials: 1}, nil, RecGatheringEv},
		{"tasks failing", Counts{Approved: 30, TasksDone: 8, TasksFailed: 2}, nil, RecGatheringEv},
		{"few tasks are not judged", Counts{Approved: 30, TasksDone: 1, TasksFailed: 2}, nil, RecPromote},
		{"good quality", Counts{Approved: 20}, &Quality{Score: 88, Trend: "stable"}, RecPromote},
		{"quality under the bar", Counts{Approved: 20}, &Quality{Score: 70, Trend: "up"}, RecGatheringEv},
		{"quality falling", Counts{Approved: 20}, &Quality{Score: 90, Trend: "down"}, RecGatheringEv},
	}
	for _, tc := range cases {
		in := strong(base(LevelApproveEach, LevelAutonomous, tc.c))
		in.Quality = tc.q
		a := Assess(in)
		if a.Recommendation != tc.want {
			t.Errorf("%s: got %s, want %s (criteria %+v)", tc.name, a.Recommendation, tc.want, a.Criteria)
		}
		if tc.want == RecPromote && (a.Target != LevelRules || a.Progress != 1) {
			t.Errorf("%s: target %q progress %v", tc.name, a.Target, a.Progress)
		}
		if tc.want != RecPromote && (a.Target != "" || a.Progress >= 1) {
			t.Errorf("%s: no promotion must have no target and progress < 1: %q %v", tc.name, a.Target, a.Progress)
		}
	}
}

// 95 % approved is no longer enough: a perfect approval record without the acceptance test and shadow mode never
// promotes, and the rate and the number of decisions are shown as information only.
func TestApprovalRateIsInformationOnly(t *testing.T) {
	a := Assess(base(LevelApproveEach, LevelAutonomous, Counts{Approved: 200, TasksDone: 50}))
	if a.Recommendation != RecGatheringEv || a.Target != "" {
		t.Fatalf("approvals alone must not promote: %s", a.Recommendation)
	}
	info := 0
	for _, c := range a.Criteria {
		if c.Info {
			info++
			if c.Key != CritApprovalRate && c.Key != CritDecisions {
				t.Fatalf("unexpected info criterion %s", c.Key)
			}
		}
	}
	if info != 2 {
		t.Fatalf("approval rate and decisions are information: %d", info)
	}
}

// The test counts only from the organization's minimum of cases (never under 20) and with cases from real work.
func TestAcceptanceTestSampleSize(t *testing.T) {
	crit := func(a Assessment, k string) Criterion {
		for _, c := range a.Criteria {
			if c.Key == k {
				return c
			}
		}
		t.Fatalf("criterion %s missing", k)
		return Criterion{}
	}
	in := strong(base(LevelApproveEach, LevelAutonomous, Counts{Approved: 20}))
	in.Test.Total, in.Test.Passed, in.Test.Failed, in.Test.Score = 10, 10, 0, 100
	if a := Assess(in); a.Recommendation != RecGatheringEv || crit(a, CritEmployeeTest).Status != "unmet" || crit(a, CritEmployeeTest).Sample.Of != 10 {
		t.Fatalf("10 perfect cases are not a sample: %s %+v", a.Recommendation, crit(a, CritEmployeeTest))
	}
	in = strong(base(LevelApproveEach, LevelAutonomous, Counts{Approved: 20}))
	in.Test.Real = 0
	if a := Assess(in); a.Recommendation != RecGatheringEv || crit(a, CritRealCases).Status != "unmet" {
		t.Fatalf("a test written only by hand is not enough: %s %+v", a.Recommendation, crit(a, CritRealCases))
	}
	in = strong(base(LevelApproveEach, LevelAutonomous, Counts{Approved: 20}))
	in.Settings = Settings{MinCases: 30}
	if a := Assess(in); a.Recommendation != RecGatheringEv {
		t.Fatalf("an organization may ask for more cases: %s", a.Recommendation)
	}
	in = strong(base(LevelApproveEach, LevelAutonomous, Counts{Approved: 20}))
	if err := (Settings{MinCases: 5, ShadowTasks: 20, HastySeconds: 5}).Validate(); err == nil {
		t.Fatal("the minimum of 20 cases cannot be lowered")
	}
	in = strong(base(LevelApproveEach, LevelAutonomous, Counts{Approved: 20}))
	in.Test.Failed, in.Test.Passed, in.Test.Score = 6, 14, 70
	a := Assess(in)
	if a.Recommendation != RecGatheringEv || crit(a, CritEmployeeTest).Sample.Good != 14 || crit(a, CritEmployeeTest).Sample.Of != 20 {
		t.Fatalf("14 of 20 is not 80 %%: %+v", crit(a, CritEmployeeTest))
	}
}

// Shadow mode: at least the target of tasks, with 90 % of coincidences.
func TestShadowAgreementIsRequired(t *testing.T) {
	for _, tc := range []struct {
		name string
		sh   *ShadowEvidence
		want string
	}{
		{"never run", nil, RecGatheringEv},
		{"too few tasks", &ShadowEvidence{Target: 20, Done: 12, Agreed: 12}, RecGatheringEv},
		{"disagrees too often", &ShadowEvidence{Target: 20, Done: 20, Agreed: 16}, RecGatheringEv},
		{"18 of 20 coincide", &ShadowEvidence{Target: 20, Done: 20, Agreed: 18}, RecPromote},
	} {
		in := strong(base(LevelApproveEach, LevelAutonomous, Counts{Approved: 20}))
		in.Shadow = tc.sh
		if a := Assess(in); a.Recommendation != tc.want {
			t.Errorf("%s: got %s want %s", tc.name, a.Recommendation, tc.want)
		}
	}
}

// After a promotion, a human rejection or a failed case of a new regression run suggests going back down.
func TestDemotionAfterPromotion(t *testing.T) {
	in := base(LevelRules, LevelAutonomous, Counts{Approved: 4, Rejected: 1})
	if a := Assess(in); a.Recommendation == RecDemote {
		t.Fatalf("a rejection before any promotion is not a trigger by itself: %s", a.Recommendation)
	}
	in.Promoted = true
	a := Assess(in)
	if a.Recommendation != RecDemote || a.Target != LevelApproveEach {
		t.Fatalf("rejected after a promotion: %s %q", a.Recommendation, a.Target)
	}
	for _, tr := range a.Triggers {
		if tr.Key == TrigRejectedAfterPromotion && (!tr.Fired || tr.Auto) {
			t.Fatalf("a suggestion, not automatic: %+v", tr)
		}
	}
	in = base(LevelRules, LevelAutonomous, Counts{Approved: 30})
	in.Promoted = true
	in.Test = &EmployeeTest{Score: 95, Passed: 19, Failed: 1, Total: 20, Real: 6, At: in.Now}
	if a := Assess(in); a.Recommendation != RecDemote {
		t.Fatalf("a failed regression case after a promotion: %s", a.Recommendation)
	}
	in.Promoted = false
	if a := Assess(in); a.Recommendation == RecDemote {
		t.Fatalf("without a promotion a failed case is not a demotion: %s", a.Recommendation)
	}
}

func TestHastyApprovalsAreFlaggedNotCounted(t *testing.T) {
	asked := t0
	if !Hasty(asked, asked.Add(3*time.Second), 5*time.Second) || Hasty(asked, asked.Add(5*time.Second), 5*time.Second) || Hasty(asked, asked.Add(time.Second), 0) {
		t.Fatal("hasty is strictly under the threshold, and 0 disables it")
	}
}

func TestProbationAndCooldown(t *testing.T) {
	c := Counts{Approved: 25}
	in := base(LevelApproveEach, LevelAutonomous, c)
	in.Now = t0.Add(5 * 24 * time.Hour) // only 5 days tracked
	if a := Assess(in); a.Recommendation != RecProbation || !a.Probation.Active {
		t.Fatalf("young agent: %+v", a)
	}
	in = base(LevelApproveEach, LevelAutonomous, c)
	in.ProbationCounts = Counts{Approved: 3} // old enough, too few decisions since tracking started
	if a := Assess(in); a.Recommendation != RecProbation {
		t.Fatalf("few decisions: %s", a.Recommendation)
	}
	// probation never stops a demotion
	in.Counts = Counts{Approved: 5, Rejected: 1, HighRiskRejected: 1}
	in.Now = t0.Add(time.Hour)
	if a := Assess(in); a.Recommendation != RecDemoteAuto || a.Target != LevelSuggest {
		t.Fatalf("demotion on probation: %+v", a)
	}
	// declined 2 days ago: cooldown; 8 days ago: suggested again
	in = strong(base(LevelApproveEach, LevelAutonomous, c))
	d := in.Now.Add(-2 * 24 * time.Hour)
	in.LastDeclined = &d
	if a := Assess(in); a.Recommendation != RecCooldown || a.Target != "" {
		t.Fatalf("cooldown: %+v", a)
	}
	d = in.Now.Add(-8 * 24 * time.Hour)
	if a := Assess(in); a.Recommendation != RecPromote {
		t.Fatalf("after cooldown: %s", a.Recommendation)
	}
}

func TestDemotionTriggers(t *testing.T) {
	cases := []struct {
		name string
		c    Counts
		want string
		trig string
	}{
		{"rejected high-risk action", Counts{Approved: 30, Rejected: 1, HighRiskRejected: 1}, RecDemoteAuto, TrigHighRisk},
		{"burst of rejections", Counts{Approved: 30, Rejected: 3, RecentRejected: 3}, RecDemoteAuto, TrigBurst},
		{"policy incident", Counts{Approved: 30, PolicyDenials: 3}, RecDemoteAuto, TrigPolicy},
		{"low approval rate", Counts{Approved: 7, Rejected: 3}, RecDemote, TrigApprovalRate},
		{"failing tasks", Counts{Approved: 5, TasksDone: 3, TasksFailed: 3}, RecDemote, TrigTaskFailure},
		{"two old rejections are no burst", Counts{Approved: 30, Rejected: 2, RecentRejected: 2}, RecGatheringEv, ""},
	}
	for _, tc := range cases {
		a := Assess(base(LevelRules, LevelAutonomous, tc.c))
		if a.Recommendation != tc.want {
			t.Errorf("%s: got %s want %s", tc.name, a.Recommendation, tc.want)
			continue
		}
		if tc.trig != "" {
			if a.Target != LevelApproveEach {
				t.Errorf("%s: one level down, got %q", tc.name, a.Target)
			}
			fired := false
			for _, tr := range a.Triggers {
				fired = fired || (tr.Key == tc.trig && tr.Fired)
			}
			if !fired {
				t.Errorf("%s: trigger %s did not fire: %+v", tc.name, tc.trig, a.Triggers)
			}
		}
	}
	// nothing below suggest
	if a := Assess(base(LevelSuggest, LevelAutonomous, Counts{Rejected: 5, HighRiskRejected: 5})); a.Target != "" || a.Recommendation != RecNone {
		t.Fatalf("bottom: %+v", a)
	}
	// low quality suggests a demotion
	in := base(LevelRules, LevelAutonomous, Counts{Approved: 20})
	in.Quality = &Quality{Score: 40, Trend: "stable"}
	if a := Assess(in); a.Recommendation != RecDemote {
		t.Fatalf("low quality: %s", a.Recommendation)
	}
}

// Invariant: whatever the evidence, a promotion is exactly one level up and never above the ceiling, and a
// demotion is exactly one level down.
func TestNeverExceedsCeilingProperty(t *testing.T) {
	r := rand.New(rand.NewSource(7))
	for i := 0; i < 20000; i++ {
		level := Ladder[r.Intn(4)]
		ceiling := []string{LevelSuggest, LevelApproveEach, LevelRules, LevelAutonomous, "", "bogus"}[r.Intn(6)]
		c := Counts{Approved: r.Intn(60), Rejected: r.Intn(3)}
		if r.Intn(4) == 0 {
			c.HighRiskRejected = r.Intn(2)
		}
		in := base(level, ceiling, c)
		if r.Intn(3) == 0 {
			in.Quality = &Quality{Score: r.Intn(101), Trend: []string{"up", "down", "stable", "unknown"}[r.Intn(4)]}
		}
		a := Assess(in)
		switch a.Recommendation {
		case RecPromote:
			if Rank(a.Target) != Rank(level)+1 || Rank(a.Target) > Rank(ceiling) || Rank(ceiling) == 0 {
				t.Fatalf("promotion %s -> %s with ceiling %q", level, a.Target, ceiling)
			}
		case RecDemote, RecDemoteAuto:
			if Rank(a.Target) != Rank(level)-1 {
				t.Fatalf("demotion %s -> %s", level, a.Target)
			}
		default:
			if a.Target != "" {
				t.Fatalf("%s carries a target %q", a.Recommendation, a.Target)
			}
		}
		if Rank(level) >= Rank(ceiling) && a.Recommendation == RecPromote {
			t.Fatalf("promotion at or above the ceiling: %s/%s", level, ceiling)
		}
	}
}

// The acceptance test is evidence, never a switch: a pass is cited among the promotion criteria, a failure blocks the
// promotion and suggests (never applies) a lower level, and no test means no promotion.
func TestEmployeeTestIsEvidence(t *testing.T) {
	good := Counts{Approved: 20, TasksDone: 10}
	pass := func(score, total int) *EmployeeTest {
		return &EmployeeTest{RunID: "et_1", Score: score, Passed: score * total / 100, Failed: total - score*total/100, Total: total, Real: total / 3, At: t0.Add(19 * 24 * time.Hour)}
	}
	crit := func(a Assessment) Criterion {
		for _, c := range a.Criteria {
			if c.Key == CritEmployeeTest {
				return c
			}
		}
		t.Fatal("employee_test criterion missing")
		return Criterion{}
	}
	in := strong(base(LevelApproveEach, LevelAutonomous, good))
	in.Test = nil
	if a := Assess(in); a.Recommendation != RecGatheringEv || crit(a).Status != "not_available" {
		t.Fatalf("no test, no promotion: %s %+v", a.Recommendation, crit(a))
	}
	in.Test = pass(90, 20)
	if a := Assess(in); a.Recommendation != RecPromote || crit(a).Status != "met" || *crit(a).Value != 90 {
		t.Fatalf("a pass is cited and promotes: %s %+v", a.Recommendation, crit(a))
	}
	in.Test = pass(70, 20)
	a := Assess(in)
	if a.Recommendation != RecGatheringEv || crit(a).Status != "unmet" || a.Target != "" {
		t.Fatalf("a mediocre test holds the promotion back: %s %+v", a.Recommendation, crit(a))
	}
	in.Test = pass(40, 20)
	a = Assess(in)
	if a.Recommendation != RecDemote || a.Target != LevelSuggest {
		t.Fatalf("a failed test suggests one level less: %s %q", a.Recommendation, a.Target)
	}
	for _, tr := range a.Triggers {
		if tr.Key == TrigEmployeeTest && (!tr.Fired || tr.Auto) {
			t.Fatalf("the test trigger is a suggestion, never automatic: %+v", tr)
		}
	}
}

func TestMethodologyIsComplete(t *testing.T) {
	m := Describe()
	if !m.PromotionNeedsHuman || !m.AutoDemotion || len(m.Promotion) != 7 || len(m.Demotion) != 9 || m.MinCases != 20 || m.ShadowTasks != 20 || m.HastySeconds != 5 || m.WindowDays != WindowDays {
		t.Fatalf("methodology: %+v", m)
	}
}
