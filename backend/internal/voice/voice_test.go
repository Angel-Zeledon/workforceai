package voice

import "testing"

func TestDecideRespectsZeroRetentionAndRegion(t *testing.T) {
	open := Policy{}
	if d := Decide("gemini", open, false); !d.Server || !d.Device {
		t.Fatalf("%+v", d)
	}
	zr := Policy{ZeroRetentionRequired: true}
	if d := Decide("gemini", zr, false); d.Server || d.Reason != ReasonZeroRetention || !d.Device {
		t.Fatalf("zero retention mandatory, provider not attested: %+v", d)
	}
	zr.ZDRAttested = []string{"gemini"}
	if d := Decide("gemini", zr, false); !d.Server {
		t.Fatalf("attested provider refused: %+v", d)
	}
	reg := Policy{DataRegions: []string{"mx"}, ProviderRegions: map[string]string{"gemini": "us"}}
	if d := Decide("gemini", reg, false); d.Server || d.Reason != ReasonRegion {
		t.Fatalf("%+v", d)
	}
	reg.ProviderRegions["gemini"] = "mx"
	if d := Decide("gemini", reg, false); !d.Server {
		t.Fatalf("%+v", d)
	}
	reg.ProviderRegions = nil // region not declared = unknown = blocked
	if d := Decide("gemini", reg, false); d.Server {
		t.Fatal("undeclared region accepted")
	}
	if d := Decide("gemini", Policy{Unreadable: true}, false); d.Server || d.Reason != ReasonPolicyUnknown {
		t.Fatalf("%+v", d)
	}
	if d := Decide("", open, false); d.Server || d.Reason != ReasonNoProvider {
		t.Fatalf("%+v", d)
	}
	if d := Decide("gemini", open, true); d.Server || d.Reason != ReasonKillSwitch {
		t.Fatalf("%+v", d)
	}
}

func TestCleanTextBoundsAndStripsControls(t *testing.T) {
	if got := CleanText(" cada lunes\u0007 a las 9 "); got != "cada lunes a las 9" {
		t.Fatalf("%q", got)
	}
	long := make([]rune, MaxTextRunes+50)
	for i := range long {
		long[i] = 'a'
	}
	if n := len([]rune(CleanText(string(long)))); n != MaxTextRunes {
		t.Fatalf("%d", n)
	}
}
