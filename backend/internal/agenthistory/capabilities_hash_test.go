package agenthistory

import "testing"

// A change of the skills, tools or connections an agent has turned off is a change of its configuration like a change of
// instructions or tools: the fingerprint changes, so the evaluations of the earlier one prove nothing for the new version
// and the mandatory ones must run again before it is promoted (promotion and the eval center compare this fingerprint).
func TestCapabilityChoicesChangeTheFingerprintAndShowInTheDiff(t *testing.T) {
	base := Config{Name: "A", Role: "legal", Tools: []string{"fs"}}
	off := base
	off.CapabilitiesOff = []string{"skill:nda-review"}
	on := off
	on.CapabilitiesOn = []string{"tool:email"}
	if Hash(base) == Hash(off) || Hash(off) == Hash(on) {
		t.Fatal("a capability choice did not change the fingerprint")
	}
	// order does not matter
	a, b := base, base
	a.CapabilitiesOff = []string{"skill:b", "skill:a"}
	b.CapabilitiesOff = []string{"skill:a", "skill:b"}
	if Hash(a) != Hash(b) {
		t.Fatal("the same choices in another order are another configuration")
	}
	got := ChangedFields(base, off)
	if len(got) != 1 || got[0] != "capabilities_off" {
		t.Fatalf("diff: %v", got)
	}
}
