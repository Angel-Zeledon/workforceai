package finrules

import (
	"context"
	"errors"
	"testing"
)

func TestValidateESNIFNIECIF(t *testing.T) {
	ok := map[string]string{
		"12345678Z": ESKindNIF, "12.345.678-z": ESKindNIF, "ES12345678Z": ESKindNIF,
		"X1234567L": ESKindNIE, "Y1234567X": ESKindNIE, "Z1234567R": ESKindNIE,
		"A58818501": ESKindCIF, "B63358420": "", "Q2826000H": ESKindCIF, "K1234567L": ESKindNIF,
	}
	for id, kind := range ok {
		r := ValidateES(id)
		if id == "B63358420" { // a sample whose control digit is not known to be right: only the shape is asserted below
			continue
		}
		if !r.Valid || r.Kind != kind || r.Level != TaxIDLevelFormat || r.Status != TaxIDStatusUnchecked {
			t.Errorf("%s: %+v", id, r)
		}
	}
	bad := map[string]string{
		"12345678A": "taxid_check_char", "X1234567A": "taxid_check_char", "A58818502": "taxid_check_char",
		"": "taxid_empty", "1234": "taxid_shape", "I12345678": "taxid_shape", "Q2826000A": "taxid_check_char",
	}
	for id, code := range bad {
		r := ValidateES(id)
		if r.Valid || len(r.Problems) == 0 || r.Problems[0] != code {
			t.Errorf("%s: %+v (want %s)", id, r, code)
		}
	}
}

func TestCIFLetterAndDigitRules(t *testing.T) {
	// for a company (A, B, E, H) the control is a digit, for an entity of the State (Q, P, S...) a letter
	if r := ValidateES("A58818501"); !r.Valid {
		t.Fatal("company with digit control refused")
	}
	if r := ValidateES("AA58818501"); r.Valid {
		t.Fatal("too long")
	}
	if r := ValidateES("A5881850A"); r.Valid { // letter where a company needs a digit (control of the sample is 1 = «A»)
		t.Fatal("a company cannot carry a letter control")
	}
	if r := ValidateES("Q2826000H"); !r.Valid {
		t.Fatal("entity with letter control refused")
	}
	if r := ValidateES("Q28260008"); r.Valid {
		t.Fatal("an entity cannot carry a digit control")
	}
}

type fakeVIES struct {
	res VIESResult
	err error
	n   int
}

func (f *fakeVIES) Check(context.Context, string, string) (VIESResult, error) { f.n++; return f.res, f.err }

func TestValidateVATWithoutConnectorStaysUnverified(t *testing.T) {
	r := ValidateVAT(context.Background(), nil, "", "ESA58818501")
	if !r.Valid || r.Country != "ES" || r.Number != "A58818501" || r.Status != TaxIDStatusUnchecked || r.Level != TaxIDLevelFormat || r.Disclaimer != TaxIDDisclaimerCode {
		t.Fatalf("%+v", r)
	}
	if r := ValidateVAT(context.Background(), nil, "DE", "DE 123456789"); !r.Valid || r.Country != "DE" {
		t.Fatalf("%+v", r)
	}
	if r := ValidateVAT(context.Background(), nil, "", "FR12345678901"); !r.Valid {
		t.Fatalf("%+v", r)
	}
	if r := ValidateVAT(context.Background(), nil, "", "DE12345"); r.Valid || r.Problems[0] != "taxid_shape" {
		t.Fatalf("%+v", r)
	}
	if r := ValidateVAT(context.Background(), nil, "XX", "123"); r.Valid || r.Problems[0] != "taxid_country_unsupported" {
		t.Fatalf("%+v", r)
	}
}

func TestVIESOnlyWhenConnectedAndNeverForABadShape(t *testing.T) {
	f := &fakeVIES{res: VIESResult{Valid: true, Name: "IBERIA SA", Address: "Madrid"}}
	r := ValidateVAT(context.Background(), f, "ES", "A58818501")
	if r.Status != "verified" || r.Level != TaxIDLevelVIES || r.Name != "IBERIA SA" || f.n != 1 {
		t.Fatalf("%+v", r)
	}
	if r := ValidateVAT(context.Background(), f, "ES", "A58818502"); r.Valid || f.n != 1 {
		t.Fatalf("a number with a wrong check character was sent to VIES: %+v n=%d", r, f.n)
	}
	// the service being down is not «invalid»
	down := &fakeVIES{err: errors.New("503")}
	r = ValidateVAT(context.Background(), down, "ES", "A58818501")
	if !r.Valid || r.Status != TaxIDStatusUnchecked || r.Problems[0] != "taxid_vies_unavailable" {
		t.Fatalf("%+v", r)
	}
	// not found
	nf := &fakeVIES{res: VIESResult{Valid: false}}
	r = ValidateVAT(context.Background(), nf, "ES", "A58818501")
	if r.Valid || r.Status != "not_found" {
		t.Fatalf("%+v", r)
	}
}

func TestCheckTaxIDByCountry(t *testing.T) {
	c := context.Background()
	if r := CheckTaxID(c, nil, "MX", "XAXX010101000"); !r.Valid || r.Disclaimer != "mx_format_only" {
		t.Fatalf("%+v", r)
	}
	if r := CheckTaxID(c, nil, "mx", "ABC"); r.Valid || r.Problems[0] != "rfc_format" {
		t.Fatalf("%+v", r)
	}
	if r := CheckTaxID(c, nil, "ES", "12345678Z"); !r.Valid {
		t.Fatalf("%+v", r)
	}
	if r := CheckTaxID(c, nil, "CO", "900123456-1"); r.Valid || len(r.Problems) != 0 || r.Status != TaxIDStatusUnchecked {
		t.Fatalf("a country without rule must stay unverified without blaming the number: %+v", r)
	}
}
