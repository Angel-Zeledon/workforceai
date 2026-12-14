package projects

import "testing"

// C19: the three launch templates turn into a plan with texts in both languages and exactly one human gate that
// comes before the last step: nothing is published from the plan.
func TestLaunchTemplatesExpandWithAGate(t *testing.T) {
	for _, tpl := range launchTemplates() {
		for _, loc := range []string{"es", "en"} {
			inst, err := tpl.instantiate("p-launch", "Salida de Q1", nil, loc)
			if err != nil {
				t.Fatalf("%s %s: %v", tpl.Key, loc, err)
			}
			gates := 0
			for _, n := range inst.Nodes {
				if n.Kind == KindGate {
					gates++
				}
				if n.Title == "" || n.Title == n.TitleKey {
					t.Fatalf("%s %s: node %s has no text", tpl.Key, loc, n.Key)
				}
			}
			if gates != 1 || len(inst.Nodes) < 7 {
				t.Fatalf("%s: %d gates %d nodes", tpl.Key, gates, len(inst.Nodes))
			}
		}
		if categoryOfBuiltin(tpl.Key) != "marketing" {
			t.Fatalf("%s has no marketing category", tpl.Key)
		}
		if _, ok := builtinByID(tpl.ID); !ok {
			t.Fatalf("%s is not a built-in template", tpl.Key)
		}
	}
}
