package cycles

import "testing"

// The task of an event is never shown on a day that has already passed: on Monday 14 Dec 2026 the committee of that
// very day has its task on the Friday before (the 11th); the run that will really happen is the next one.
func TestTaskNeverShowsADayInThePast(t *testing.T) {
	r := newRig(t)
	r.settings(t, "general", "ES", "")
	r.clk.set("2026-12-14T10:00:00Z")
	for _, lang := range []string{"es", "en", "pt"} {
		v, err := r.svc.View(r.ctx, "o1", "general", lang)
		if err != nil {
			t.Fatal(err)
		}
		n := 0
		for _, it := range v.Items {
			if it.Task == nil {
				continue
			}
			n++
			if it.Task.Date < "2026-12-14" {
				t.Errorf("%s: the task of %s is shown on %s, in the past", lang, it.EventID, it.Task.Date)
			}
			if lang != "es" && it.Task.Folder == "Dirección" {
				t.Errorf("%s: the folder keeps its Spanish name", lang)
			}
		}
		if n == 0 {
			t.Fatal("no task in the calendar")
		}
	}
	v, _ := r.svc.View(r.ctx, "o1", "general", "en")
	for _, it := range v.Items {
		if it.Task == nil {
			continue
		}
		if it.EventID == "dir.presupuesto_aprobacion" && it.Task.Date < "2027-01-01" {
			t.Errorf("the budget approval of 15 Dec: its task already passed, the next one is next year: %s", it.Task.Date)
		}
		if it.EventID == "dir.comite_semanal" && it.Task.Date != "2026-12-18" {
			t.Errorf("the weekly committee task runs the Friday before the next Monday: %s", it.Task.Date)
		}
	}
}

func TestEveryTemplateFolderHasAName(t *testing.T) {
	for _, p := range Professions() {
		for _, e := range EventsFor(p, "") {
			if e.Task == nil || e.Task.Folder == "" {
				continue
			}
			if _, ok := folderNames[e.Task.Folder]; !ok {
				t.Errorf("%s: folder %q has no English and Portuguese name", e.ID, e.Task.Folder)
			}
		}
	}
}
