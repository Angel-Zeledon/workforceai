package deptpacks

import (
	"slices"
	"strings"
	"testing"

	"aiworkforce/backend/internal/requestlib"
	"aiworkforce/backend/internal/roles"
	"aiworkforce/backend/internal/skills"
)

// The standard departments of a company each have a pack (education and the generic department do not).
var standard = []string{"accounting", "compliance_audit", "direction", "hr", "it_support", "legal", "marketing", "operations", "procurement", "quality_ehs", "sales", "support", "treasury"}

func TestEveryStandardDepartmentHasAPack(t *testing.T) {
	if got := Keys(); !slices.Equal(got, standard) {
		t.Fatalf("packs = %v, want %v", got, standard)
	}
	for _, k := range []string{"education", "other", "nope"} {
		if _, ok := For(k); ok {
			t.Fatalf("%s must not have a pack", k)
		}
	}
}

func TestPacksAreCompleteInEveryLanguage(t *testing.T) {
	for _, k := range standard {
		p, _ := For(k)
		prof, _ := roles.ProfessionOf(k)
		if got := p.Agents(); len(got) == 0 || !slices.Equal(got, prof.Roles) {
			t.Fatalf("%s: agents %v", k, got)
		}
		for _, loc := range Locales {
			rs, ts := p.Requests(loc), p.Tasks(loc)
			if len(rs) < MinRequests || len(rs) > MaxRequests || len(ts) < 3 || len(ts) > 5 {
				t.Fatalf("%s/%s: %d requests, %d tasks", k, loc, len(rs), len(ts))
			}
			// the department has its own folder tree, not the generic Documents/Policies one
			if f := p.Folders(loc); len(f) < 4 || slices.Equal(f, []string{"Documentos", "Políticas"}) {
				t.Fatalf("%s/%s: folders %v", k, loc, f)
			}
			for _, r := range rs {
				if _, err := requestlib.Clean(requestlib.Input{Title: r.Title, Text: r.Text}); err != nil {
					t.Fatalf("%s/%s: %q: %v", k, loc, r.Title, err)
				}
				if len(requestlib.Fields(r.Text)) == 0 {
					t.Fatalf("%s/%s: %q has no blanks to fill", k, loc, r.Title)
				}
			}
		}
		// a different text per language, not the Spanish one copied
		es, en, pt := p.Requests("es")[0], p.Requests("en")[0], p.Requests("pt")[0]
		if es.Text == en.Text || es.Text == pt.Text || en.Text == pt.Text {
			t.Fatalf("%s: the first request is not translated", k)
		}
	}
}

// Every request is a guided form: one typed field per blank, with label and help in each language, and no field of a
// type the form cannot check (the blanks are never left as free text where a better type exists).
func TestEveryRequestIsAGuidedForm(t *testing.T) {
	for _, k := range Keys() {
		p, _ := For(k)
		kinds := map[string]bool{}
		for _, loc := range Locales {
			for _, r := range p.Requests(loc) {
				if len(r.Fields) != len(requestlib.Fields(r.Text)) {
					t.Fatalf("%s/%s: %q has %d fields for %d blanks", k, loc, r.Title, len(r.Fields), len(requestlib.Fields(r.Text)))
				}
				for _, f := range r.Fields {
					if f.Label == "" || f.Help == "" || f.Label == f.Name {
						t.Fatalf("%s/%s: %q field %s has no words", k, loc, r.Title, f.Name)
					}
					kinds[f.Type] = true
				}
				// the same schema the library validates when a leader saves it
				if _, err := requestlib.Clean(requestlib.Input{Title: r.Title, Text: r.Text, Schema: r.Fields}); err != nil {
					t.Fatalf("%s/%s: %q: %v", k, loc, r.Title, err)
				}
			}
		}
		if !kinds[requestlib.FieldFile] || len(kinds) < 3 {
			t.Fatalf("%s: the forms only use %v: a form with files and other types, not only text", k, kinds)
		}
	}
}

// Every specialty of a department brings default skills, and they are the ones the department actually needs.
func TestPackSkillsCoverWhatTheDepartmentNeeds(t *testing.T) {
	must := map[string][]string{
		"hr":          {"candidate-screening", "onboarding-checklist", "hr-policy-draft", "interview-questions"},
		"legal":       {"nda-review", "service-contract-review", "compliance-checklist"},
		"accounting":  {"bank-reconciliation", "expense-report-review", "month-end-close"},
		"sales":       {"b2b-proposal", "follow-up-sequence", "lead-qualification", "quote-builder"},
		"operations":  {"supplier-evaluation", "purchase-order-draft", "vendor-comparison"},
		"procurement": {"vendor-comparison", "purchase-order-draft", "supplier-evaluation", "rfq-request"},
		"support":     {"support-reply", "escalation-summary", "complaint-handling", "faq-builder"},
		"marketing":   {"brand-voice-guide", "marketing-campaign-plan", "social-media-post"},
		"it_support":  {"it-access-request-review", "change-request", "knowledge-base-article"},
	}
	for k, want := range must {
		p, _ := For(k)
		got := p.DefaultSkills()
		for _, role := range p.Agents() {
			have := got[role]
			if len(have) == 0 || len(have) > skills.MaxRunSkills {
				t.Fatalf("%s/%s: %d default skills (an agent sees at most %d per run)", k, role, len(have), skills.MaxRunSkills)
			}
			if len(slices.Compact(slices.Sorted(slices.Values(have)))) != len(have) {
				t.Fatalf("%s/%s: repeated skills %v", k, role, have)
			}
			for _, w := range want {
				if role == k || (k == "operations" && role == "operations") {
					if !slices.Contains(have, w) {
						t.Fatalf("%s/%s lacks the skill %s: %v", k, role, w, have)
					}
				}
			}
		}
	}
}

// No pack names a vendor product: version 1 only has generic imports and the company's own connections.
func TestPacksNameNoVendor(t *testing.T) {
	for _, k := range Keys() {
		p, _ := For(k)
		for _, loc := range Locales {
			var all strings.Builder
			for _, r := range p.Requests(loc) {
				all.WriteString(r.Title + " " + r.Text + " ")
			}
			for _, tk := range p.Tasks(loc) {
				all.WriteString(tk.Title + " " + tk.Text + " ")
			}
			low := strings.ToLower(all.String())
			for _, v := range []string{"gmail", "slack", "linkedin", "salesforce", "hubspot", "outlook", "google ", "excel", "sap ", "zendesk", "jira"} {
				if strings.Contains(low, v) {
					t.Fatalf("%s/%s mentions the vendor %q", k, loc, v)
				}
			}
		}
	}
}

func TestTasksNoteListsTheSuggestionsInThePersonsLanguage(t *testing.T) {
	p, _ := For("support")
	name, body := p.TasksNote("es")
	if name != "Tareas sugeridas.md" || !strings.Contains(body, "nada se programa solo") || !strings.Contains(body, "cada semana") {
		t.Fatalf("%q %q", name, body)
	}
	name, body = p.TasksNote("en-US")
	if name != "Suggested tasks.md" || !strings.Contains(body, "every week") {
		t.Fatalf("%q %q", name, body)
	}
	if n, _ := p.TasksNote("pt-BR"); n != "Tarefas sugeridas.md" {
		t.Fatal(n)
	}
}
