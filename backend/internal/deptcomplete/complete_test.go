package deptcomplete

import (
	"slices"
	"strings"
	"testing"

	"aiworkforce/backend/internal/approvalprofiles"
	"aiworkforce/backend/internal/cycles"
	"aiworkforce/backend/internal/demodata"
	"aiworkforce/backend/internal/deptpacks"
	"aiworkforce/backend/internal/deptstart"
	"aiworkforce/backend/internal/glossary"
	"aiworkforce/backend/internal/requestlib"
	"aiworkforce/backend/internal/roles"
)

var locales = []string{"es", "en", "pt"}

// kinds are the kinds of department that must be complete: every profession of the catalog but the ones that are not a
// department of a company (training, the generic one). A profession added to roles.Professions() joins this list by
// itself, and fails here until it has everything.
func kinds() []string {
	var out []string
	for _, p := range roles.Professions() {
		if p.Key == roles.ProfessionOther || p.Key == "education" {
			continue
		}
		out = append(out, p.Key)
	}
	return out
}

func TestTheCatalogHasTheDepartmentsOfACompany(t *testing.T) {
	got := kinds()
	for _, want := range []string{"accounting", "direction", "hr", "it_support", "legal", "marketing", "operations", "procurement", "sales", "support"} {
		if !slices.Contains(got, want) {
			t.Errorf("the catalog lost the department kind %q", want)
		}
	}
}

// Every department kind has all of it. The failure says which kind lacks what, so whoever adds a kind knows what is left.
func TestEveryDepartmentKindIsComplete(t *testing.T) {
	for _, k := range kinds() {
		k := k
		t.Run(k, func(t *testing.T) {
			prof, _ := roles.ProfessionOf(k)

			// 1. its specialties (agents) exist as role templates
			if len(prof.Roles) == 0 {
				t.Fatalf("%s has no agent role", k)
			}
			for _, r := range prof.Roles {
				if _, ok := roles.Get(r); !ok {
					t.Errorf("%s: the role %q has no template", k, r)
				}
			}

			// 2. a pack: at least 8 requests as guided forms in 3 languages, and at least 4 suggested tasks
			pack, ok := deptpacks.For(k)
			if !ok {
				t.Fatalf("%s has no department pack (internal/deptpacks/packs/%s.json)", k, k)
			}
			for _, loc := range locales {
				rs, ts := pack.Requests(loc), pack.Tasks(loc)
				if len(rs) < 8 {
					t.Errorf("%s/%s: %d requests, at least 8", k, loc, len(rs))
				}
				if len(ts) < 4 {
					t.Errorf("%s/%s: %d suggested tasks, at least 4", k, loc, len(ts))
				}
				for _, r := range rs {
					blanks := requestlib.Fields(r.Text)
					if len(blanks) == 0 || len(r.Fields) != len(blanks) {
						t.Errorf("%s/%s: %q is not a guided form (%d fields for %d blanks)", k, loc, r.Title, len(r.Fields), len(blanks))
					}
					for _, f := range r.Fields {
						if strings.TrimSpace(f.Label) == "" || strings.TrimSpace(f.Help) == "" {
							t.Errorf("%s/%s: %q field %s lacks its label or help", k, loc, r.Title, f.Name)
						}
					}
					if _, err := requestlib.Clean(requestlib.Input{Title: r.Title, Text: r.Text, Schema: r.Fields}); err != nil {
						t.Errorf("%s/%s: %q: %v", k, loc, r.Title, err)
					}
				}
				for _, tk := range ts {
					if strings.TrimSpace(tk.Title) == "" || strings.TrimSpace(tk.Text) == "" {
						t.Errorf("%s/%s: a suggested task without words", k, loc)
					}
				}
			}

			// 3. a cycle calendar: events with their one-click task, run by an agent of the department
			tpl, ok := cycles.TemplateFor(k)
			if !ok {
				t.Fatalf("%s has no cycle template (internal/cycles/templates/%s.json)", k, k)
			}
			if len(tpl.Events) < 3 {
				t.Errorf("%s: %d cycle events, at least 3", k, len(tpl.Events))
			}
			tasks := 0
			for _, e := range tpl.Events {
				if e.Task == nil {
					continue
				}
				tasks++
				if k != "direction" && !slices.Contains(prof.Roles, e.Task.AgentRole) {
					t.Errorf("%s: %s is done by %q, which is not an agent of the department %v", k, e.ID, e.Task.AgentRole, prof.Roles)
				}
			}
			if tasks != len(tpl.Events) {
				t.Errorf("%s: %d of %d cycle events have no one-click task", k, len(tpl.Events)-tasks, len(tpl.Events))
			}
			// and a department that is named like its kind gets that cycle (the chat's suggestions come from it)
			for _, loc := range locales {
				if got := cycles.InferProfession(prof.TeamName(loc)); got != k {
					t.Errorf("%s/%s: the department %q is read as %q, not as %q (cycles.professionWords)", k, loc, prof.TeamName(loc), got, k)
				}
			}

			// 4. glossary starters for Mexico and Spain
			var mx, es bool
			for _, g := range glossary.StartersFor(k) {
				mx, es = mx || g.Country == "MX", es || g.Country == "ES"
				if g.Count < 5 {
					t.Errorf("%s: the glossary starter %s has %d terms, at least 5", k, g.ID, g.Count)
				}
			}
			if !mx || !es {
				t.Errorf("%s: glossary starters for MX=%v ES=%v (internal/glossary/starters*.go)", k, mx, es)
			}

			// 5. first week, practice data and success criteria
			if !slices.Contains(deptstart.Professions(), k) {
				t.Fatalf("%s has no first week or success criteria (internal/deptstart/data)", k)
			}
			for _, loc := range locales {
				plan, _ := deptstart.PlanFor(k, loc)
				if len(plan.Wins) != deptstart.WinsPerDepartment {
					t.Errorf("%s/%s: %d first-week steps, want %d", k, loc, len(plan.Wins), deptstart.WinsPerDepartment)
				}
				if len(deptstart.CriteriaFor(k, loc)) == 0 {
					t.Errorf("%s/%s: no success criteria", k, loc)
				}
			}
			if !demodata.HasDepartment(k) {
				t.Errorf("%s has no practice data (internal/demodata)", k)
			}

			// 6. an approval chain that mirrors how the department approves
			ap, ok := approvalprofiles.For(k)
			if !ok {
				t.Fatalf("%s has no approval profile (internal/approvalprofiles/profiles/%s.json)", k, k)
			}
			if len(ap.Steps) < 3 {
				t.Errorf("%s: an approval chain of %d steps", k, len(ap.Steps))
			}
		})
	}
}

// The cycle is what the chat offers: on a day with an event the department gets its one-click suggestion, in each language.
func TestEveryCycleSuggestionIsReadyToSend(t *testing.T) {
	for _, k := range cycles.Professions() {
		tpl, _ := cycles.TemplateFor(k)
		for _, e := range tpl.Events {
			if e.Task == nil {
				continue
			}
			for _, loc := range locales {
				for _, txt := range []string{e.Task.I18n[loc].Text, e.Task.I18n[loc].Suggestion} {
					if strings.Contains(cycles.Render(txt, cycles.D(2026, 12, 2), loc), "{{") {
						t.Errorf("%s/%s/%s: a placeholder left unfilled", k, e.ID, loc)
					}
				}
			}
		}
	}
}

// The approval chain of a department points at approvers the policy engine knows and never asks for less supervision
// than the company has by default.
func TestApprovalProfilesOnlyAddSupervision(t *testing.T) {
	for _, k := range approvalprofiles.Keys() {
		p, _ := approvalprofiles.For(k)
		if !p.Defaults.NothingLeaves && k != "operations" {
			t.Errorf("%s: a department that sends things outside must ask for approval", k)
		}
		if roles.AutonomyRank(p.Defaults.DefaultLevel) > roles.AutonomyRank("approve_each") {
			t.Errorf("%s: starts its agents above «approve each»", k)
		}
	}
}
