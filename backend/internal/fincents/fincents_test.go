package fincents

import "testing"

func TestParseXML(t *testing.T) {
	for in, want := range map[string]int64{"0": 0, "1": 100, "1.5": 150, "1234.56": 123456, "0.005": 1, "0.004": 0, "-0.005": -1, "10.995": 1100, ".5": 50, "100.000000": 10000} {
		got, ok := ParseXML(in)
		if !ok || got != want {
			t.Errorf("ParseXML(%q) = %d,%v want %d", in, got, ok, want)
		}
	}
	for _, in := range []string{"", "abc", "1e5", "1.2.3", "--1", "1,5", "99999999999999999999", "."} {
		if _, ok := ParseXML(in); ok {
			t.Errorf("ParseXML(%q) should fail", in)
		}
	}
}

func TestMulRounding(t *testing.T) {
	// 1,000.00 USD at 17.123456 = 17,123.456 -> 17,123.46 MXN
	if got := Mul(100000, 17123456); got != 1712346 {
		t.Errorf("Mul = %d", got)
	}
	if got := Mul(-100000, 17123456); got != -1712346 {
		t.Errorf("Mul neg = %d", got)
	}
	if got := Mul(MaxAbs, 20_000_000); got <= 0 {
		t.Errorf("overflow: %d", got)
	}
}

func TestParseLoose(t *testing.T) {
	cases := []struct {
		in, dec string
		want    int64
		ok      bool
	}{
		{"1,234.56", "", 123456, true}, {"1.234,56", "", 123456, true}, {"1.234,56", ",", 123456, true},
		{"$ 1 234,56", "", 123456, true}, {"(100.00)", "", -10000, true}, {"100.00-", "", -10000, true}, {"-100", "", -10000, true},
		{"12,5", "", 1250, true}, {"1,234", "", 123400, true}, {"1,234", ",", 123, true}, {"1.234.567", "", 123456700, true},
		{"abc", "", 0, false}, {"", "", 0, false}, {"100 D", "", 0, false}, {"1,2,3", ",", 0, false}, {"12.345,678", "", 1234568, true},
	}
	for _, c := range cases {
		got, ok := ParseLoose(c.in, c.dec)
		if ok != c.ok || (ok && got != c.want) {
			t.Errorf("ParseLoose(%q,%q) = %d,%v want %d,%v", c.in, c.dec, got, ok, c.want, c.ok)
		}
	}
}

func TestFormat(t *testing.T) {
	for in, want := range map[int64]string{0: "0.00", 5: "0.05", 123456: "1234.56", -5: "-0.05", -100: "-1.00"} {
		if got := Format(in); got != want {
			t.Errorf("Format(%d) = %s want %s", in, got, want)
		}
	}
}
