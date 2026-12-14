package deptstart

import (
	"context"
	"slices"
	"strings"
	"testing"
	"time"

	"aiworkforce/backend/internal/demodata"
	"aiworkforce/backend/internal/deptpacks"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/requestlib"
)

var ctx = context.Background()

// Every department type that has a pack has a first week, a practice set with files for each of its five steps, and criteria.
func TestEveryPackedDepartmentHasWeekOnePracticeAndCriteria(t *testing.T) {
	if got, want := Professions(), deptpacks.Keys(); !slices.Equal(got, want) {
		t.Fatalf("first weeks %v, packs %v", got, want)
	}
	if got := demodata.DepartmentProfessions(); !slices.Equal(got, Professions()) {
		t.Fatalf("practice sets %v", got)
	}
	for _, prof := range Professions() {
		set, err := demodata.GenerateDepartment(prof, demodata.Params{})
		if err != nil {
			t.Fatal(err)
		}
		for _, loc := range Locales {
			p, ok := PlanFor(prof, loc)
			if !ok || len(p.Wins) != WinsPerDepartment || p.Lesson == "" {
				t.Fatalf("%s/%s: %+v", prof, loc, p)
			}
			for _, w := range p.Wins {
				n := 0
				for _, f := range set.Files {
					if f.Input == w.N {
						n++
					}
				}
				if n == 0 || !ValidWin(prof, w.ID) || !strings.HasPrefix(w.Academy, "empleado/") {
					t.Fatalf("%s/%s step %s: %d files, academy %q", prof, loc, w.N, n, w.Academy)
				}
			}
			if c := CriteriaFor(prof, loc); len(c) < 3 {
				t.Fatalf("%s/%s: %d criteria", prof, loc, len(c))
			}
		}
	}
	// the three requested examples
	for prof, want := range map[string]string{"accounting": "close_days", "support": "first_response", "hr": "time_to_hire"} {
		if _, ok := CriterionByID(prof, want); !ok {
			t.Fatalf("%s lacks %s", prof, want)
		}
	}
	if ValidWin("accounting", "hr.1") || ValidWin("accounting", "accounting.6") || ValidWin("nope", "nope.1") {
		t.Fatal("a win of another department or out of range must not be valid")
	}
}

func TestPracticeRequestsNeverCount(t *testing.T) {
	w := Win{Title: "Facturas", Out: "Una ficha"}
	for _, loc := range Locales {
		prompt := PracticePrompt(loc, w, []string{"ejemplo_a.csv"})
		if !IsPracticeText(prompt) || !IsPracticeText("  "+prompt) {
			t.Fatalf("%s: the prompt must carry the tag", loc)
		}
	}
	if IsPracticeText("Revisa las facturas [Práctica]") || IsPracticeText("") {
		t.Fatal("only a text that STARTS with the tag is practice")
	}
	reqs := []domain.Request{{ID: "r1", Text: "[Práctica] algo"}, {ID: "r2", Text: "real"}}
	tasks := []domain.Task{{ID: "t1", RequestID: "r1"}, {ID: "t2", RequestID: "r2"}, {ID: "t3", RequestID: "r1"}}
	got := WithoutPractice(tasks, PracticeRequests(reqs))
	if len(got) != 1 || got[0].ID != "t2" {
		t.Fatalf("%+v", got)
	}
}

func TestChampionBoardSuggestions(t *testing.T) {
	now := time.Date(2026, 12, 13, 0, 0, 0, 0, time.UTC)
	old, recent := now.AddDate(0, 0, -120), now.AddDate(0, 0, -10)
	mk := func(id, office, status string, uses int, at time.Time) requestlib.Item {
		return requestlib.Item{ID: id, OfficeID: office, Status: status, Uses: uses, CreatedAt: at, UpdatedAt: at}
	}
	items := []requestlib.Item{
		mk("stale", "rrhh", requestlib.Published, 0, old),
		mk("used", "rrhh", requestlib.Published, 5, old),
		mk("fresh", "rrhh", requestlib.Published, 0, recent),
		mk("other-dept", "ventas", requestlib.Published, 0, old), // another department: never suggested to this champion
		mk("archived", "rrhh", requestlib.Archived, 0, old),
		mk("prop", "rrhh", requestlib.Proposed, 0, recent),
		mk("top2", "rrhh", requestlib.Published, 9, recent),
	}
	if got := RetirementCandidates(items, "rrhh", now); len(got) != 1 || got[0].ID != "stale" {
		t.Fatalf("retire = %+v", got)
	}
	if got := TopRequests(items, "rrhh", 5); len(got) != 2 || got[0].ID != "top2" {
		t.Fatalf("top = %+v", got)
	}
	if got := Proposals(items, "rrhh"); len(got) != 1 || got[0].ID != "prop" {
		t.Fatalf("proposals = %+v", got)
	}
}

func TestStatusOf(t *testing.T) {
	v := func(f float64) *float64 { return &f }
	if StatusOf("lte", 6, v(5)) != StatusMet || StatusOf("lte", 6, v(7)) != StatusNotMet || StatusOf("gte", 70, v(70)) != StatusMet || StatusOf("gte", 1, nil) != StatusNoData {
		t.Fatal("status")
	}
}

// The store never lets a department read another one's progress, champions or overrides, nor another organization's.
func TestMemStoreIsScopedByOrganizationAndDepartment(t *testing.T) {
	s := NewMemStore()
	at := time.Now()
	_ = s.SetDone(ctx, "o1", "rrhh", "u1", "hr.1", true, at)
	_ = s.SetDone(ctx, "o1", "ventas", "u2", "sales.1", true, at)
	_ = s.SetDone(ctx, "o2", "rrhh", "u3", "hr.1", true, at)
	if d, _ := s.DoneOf(ctx, "o1", "rrhh"); len(d) != 1 || d[0].User != "u1" {
		t.Fatalf("%+v", d)
	}
	_ = s.SetChampion(ctx, "o1", "rrhh", "u1", "boss", true, at)
	_ = s.SetChampion(ctx, "o2", "ventas", "u1", "boss", true, at)
	if offs, _ := s.ChampionOffices(ctx, "o1", "u1"); !slices.Equal(offs, []string{"rrhh"}) {
		t.Fatalf("a champion of o1 only leads o1's department: %v", offs)
	}
	if c, _ := s.Champions(ctx, "o1", "ventas"); len(c) != 0 {
		t.Fatalf("%+v", c)
	}
	_ = s.SetChampion(ctx, "o1", "rrhh", "u1", "boss", false, at)
	if offs, _ := s.ChampionOffices(ctx, "o1", "u1"); len(offs) != 0 {
		t.Fatal("champion not removed")
	}
	_ = s.SetProfession(ctx, "o1", "rrhh", "hr", "x", at)
	if p, _ := s.Professions(ctx, "o2"); len(p) != 0 {
		t.Fatal("professions leaked across organizations")
	}
}
