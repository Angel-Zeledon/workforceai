package capkits

import (
	"slices"
	"strings"
	"testing"

	"aiworkforce/backend/internal/connections"
	"aiworkforce/backend/internal/roles"
	"aiworkforce/backend/internal/skills"
)

func TestDataLoads(t *testing.T) {
	if err := LoadError(); err != nil {
		t.Fatal(err)
	}
	if len(Catalog()) < 25 || len(Kits()) < 10 {
		t.Fatalf("catalog %d kits %d", len(Catalog()), len(Kits()))
	}
}

// Every profession of the catalog has a kit, and a kit is complete: workflows with skills that exist, in three languages,
// tools the engine knows, connections that point at a concrete profile.
func TestEveryKitIsComplete(t *testing.T) {
	have := map[string]bool{}
	for _, n := range skills.StarterNames() {
		have[n] = true
	}
	for _, loc := range []string{"es", "en"} {
		ps, err := skills.Starters(loc)
		if err != nil {
			t.Fatal(err)
		}
		if len(ps) != len(have) {
			t.Errorf("%s has %d starters, es has %d: every skill needs both languages", loc, len(ps), len(have))
		}
	}
	for _, p := range roles.Professions() {
		if p.Key == roles.ProfessionOther || p.Key == "education" {
			continue
		}
		if _, ok := KitFor(p.Key); !ok {
			t.Errorf("the profession %s has no capability kit (internal/capkits/data/kits/%s.json)", p.Key, p.Key)
		}
	}
	for _, k := range Kits() {
		k := k
		t.Run(k.Profession, func(t *testing.T) {
			if _, ok := roles.ProfessionOf(k.Profession); !ok && !k.Pending {
				t.Errorf("kit %s is for no profession: mark it pending or add the profession", k.Profession)
			}
			if _, ok := roles.Get(k.PrimaryRole()); !ok && !k.Pending {
				t.Fatalf("primary role %q has no template", k.PrimaryRole())
			}
			if len(k.Workflows) < 6 {
				t.Errorf("%d mandatory workflows, at least 6", len(k.Workflows))
			}
			ids := map[string]bool{}
			for _, w := range k.Workflows {
				if ids[w.ID] {
					t.Errorf("workflow %s repeated", w.ID)
				}
				ids[w.ID] = true
				for _, loc := range Locales {
					if strings.TrimSpace(w.I18n[loc]) == "" {
						t.Errorf("workflow %s lacks its %s name", w.ID, loc)
					}
				}
				if w.Role != "" {
					if _, ok := roles.Get(w.Role); !ok {
						t.Errorf("workflow %s: role %q has no template", w.ID, w.Role)
					}
				}
				if len(w.Skills) == 0 && !w.Platform {
					t.Errorf("workflow %s has no skill and is not a platform feature", w.ID)
				}
				for _, s := range w.Skills {
					if !have[s] {
						t.Errorf("workflow %s: skill %q is not a starter skill", w.ID, s)
					}
				}
			}
			for _, s := range k.ExtraSkills {
				if !have[s] {
					t.Errorf("extra skill %q is not a starter skill", s)
				}
			}
			for _, tool := range k.Tools {
				if !roles.KnownTools[tool] {
					t.Errorf("tool %q is not a known tool", tool)
				}
			}
			// the role templates carry what the kit says: every skill of the kit is a default of its role
			for _, tpl := range roles.All() {
				for _, s := range k.SkillsForRole(tpl.ID) {
					if !slices.Contains(tpl.DefaultSkills, s) {
						t.Errorf("role %s: the kit gives it %q but its default_skills lacks it", tpl.ID, s)
					}
				}
			}
			if tpl, ok := roles.Get(k.PrimaryRole()); ok {
				for _, tool := range k.Tools {
					if !slices.Contains(tpl.Tools, tool) {
						t.Errorf("role %s: the kit lists the tool %q but the template lacks it", tpl.ID, tool)
					}
				}
			}
			// connections: suggested, and each one points at a concrete profile; at least one vendor system
			vendor := 0
			for _, c := range k.Connections {
				e, ok := Get(c.Catalog)
				if !ok {
					t.Errorf("connection %q is not in the catalog", c.Catalog)
					continue
				}
				if !slices.Contains(e.Professions, k.Profession) {
					t.Errorf("connection %q does not list %s among its professions", c.Catalog, k.Profession)
				}
				for _, loc := range Locales {
					if strings.TrimSpace(c.Why[loc]) == "" {
						t.Errorf("connection %q lacks its %s reason", c.Catalog, loc)
					}
				}
				if e.Concrete() {
					vendor++
				}
			}
			if vendor == 0 {
				t.Errorf("no recommended connection with a concrete vendor profile (only the generic MCP, API or database)")
			}
		})
	}
}

func TestEveryCatalogEntryIsHonest(t *testing.T) {
	for _, e := range Catalog() {
		if len(e.Professions) == 0 {
			t.Errorf("%s: benefits no profession", e.ID)
		}
		for _, p := range e.Professions {
			if _, ok := KitFor(p); !ok {
				t.Errorf("%s: profession %q has no kit", e.ID, p)
			}
		}
		for _, loc := range Locales {
			if x := e.I18n[loc]; strings.TrimSpace(x.What) == "" || strings.TrimSpace(x.Data) == "" {
				t.Errorf("%s: lacks its %s words", e.ID, loc)
			}
		}
		switch e.Transport {
		case "mcp", "provider", "integration":
		default:
			t.Errorf("%s: unknown transport %q", e.ID, e.Transport)
		}
		if e.Transport == "provider" && !roles.KnownProviders[e.Provider] {
			t.Errorf("%s: provider %q is not known", e.ID, e.Provider)
		}
		if e.Kind != "generic" && !e.Concrete() {
			t.Errorf("%s: a vendor entry with no profile and no tools", e.ID)
		}
		for _, bad := range CheckCatalogEntry(e) {
			t.Error(bad)
		}
		for _, tool := range e.Tools {
			if e.ToolsFromProfile {
				continue
			}
			for _, loc := range Locales {
				if strings.TrimSpace(tool.Desc[loc]) == "" {
					t.Errorf("%s/%s: lacks its %s description", e.ID, tool.Name, loc)
				}
			}
		}
		// a profile of the catalog is created through the existing machinery
		if e.Transport == "mcp" {
			in, err := BuildCreateInput(e, AddInput{BaseURL: "https://mcp.example.com/mcp", Actor: "admin"})
			if err != nil {
				t.Errorf("%s: %v", e.ID, err)
				continue
			}
			if in.Provider != connections.MCPProvider || in.Source == nil || in.Source.Profile != e.Profile {
				t.Errorf("%s: wrong input %+v", e.ID, in)
			}
			for _, tl := range in.Source.Tools {
				if tl.ReadOnly != (connections.NormalizeClass(classOf(e, tl.Name)) == connections.ClassRead) {
					t.Errorf("%s/%s: read-only flag does not follow the class", e.ID, tl.Name)
				}
			}
		}
	}
}

func classOf(e Entry, name string) string {
	for _, t := range e.Tools {
		if t.Name == name {
			return t.Risk
		}
	}
	return ""
}
