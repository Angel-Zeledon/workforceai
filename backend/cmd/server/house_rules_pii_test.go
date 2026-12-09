package main

import "testing"

func TestPIIModeForDefaultsToMasked(t *testing.T) {
	t.Setenv("PII_ALLOW_OFFICES", "")
	t.Setenv("PII_STRICT_OFFICES", "")
	if got := piiModeFor("nomina"); got != "" {
		t.Fatalf("default must be the masked default (empty), got %q", got)
	}
}

func TestPIIModeForOfficeLists(t *testing.T) {
	t.Setenv("PII_ALLOW_OFFICES", "nomina, rrhh")
	t.Setenv("PII_STRICT_OFFICES", "legal,rrhh")
	cases := map[string]string{"nomina": "allow", "rrhh": "strict", "legal": "strict", "ventas": "", "": ""}
	for office, want := range cases {
		if got := piiModeFor(office); got != want {
			t.Fatalf("office %q: want %q, got %q", office, want, got)
		}
	}
}
