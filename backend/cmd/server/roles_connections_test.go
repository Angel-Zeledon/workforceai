package main

import (
	"testing"

	"aiworkforce/backend/internal/connections"
	"aiworkforce/backend/internal/integrations"
	"aiworkforce/backend/internal/roles"
)

// Every connection a role template recommends exists, with those capabilities, and it is a generic one: version 1 has
// no vendor-specific integrations (Gmail, Calendar, Drive, LinkedIn, Slack, GitHub), so no role recommends one.
func TestRecommendedConnectionsMatchTheManifests(t *testing.T) {
	ms, err := connections.LoadManifests()
	if err != nil {
		t.Fatal(err)
	}
	for id := range roles.KnownProviders {
		if _, ok := ms[id]; !ok {
			t.Fatalf("roles.KnownProviders lists %q but there is no manifest", id)
		}
		if !integrations.IsGeneric(id) {
			t.Fatalf("roles.KnownProviders lists the vendor provider %q: v1 only recommends generic connections", id)
		}
	}
	for _, tp := range roles.All() {
		for _, rc := range tp.RecommendedConnections {
			if !integrations.IsGeneric(rc.Provider) {
				t.Fatalf("%s recommends the vendor provider %q", tp.ID, rc.Provider)
			}
			m, ok := ms[rc.Provider]
			if !ok {
				t.Fatalf("%s recommends unknown provider %q", tp.ID, rc.Provider)
			}
			for _, c := range rc.Capabilities {
				mc, ok := m.Capabilities[c]
				if !ok {
					t.Fatalf("%s recommends %s.%s, which the manifest does not offer", tp.ID, rc.Provider, c)
				}
				if mc.Class != "read" {
					t.Fatalf("%s recommends %s.%s: a role only recommends read capabilities", tp.ID, rc.Provider, c)
				}
			}
		}
	}
	for _, v := range integrations.Vendors {
		if roles.KnownProviders[v] {
			t.Fatalf("vendor provider %q must not be recommendable", v)
		}
	}
}
