package contelec

import (
	"fmt"
	"strings"
	"testing"
)

const catOK = `<?xml version="1.0" encoding="UTF-8"?>
<catalogocuentas:Catalogo xmlns:catalogocuentas="http://www.sat.gob.mx/esquemas/ContabilidadE/1_3/CatalogoCuentas" Version="1.3" RFC="AAA010101AAA" Mes="11" Anio="2026">
<catalogocuentas:Ctas CodAgrup="100" NumCta="1000" Desc="Activo" Nivel="1" Natur="D"/>
<catalogocuentas:Ctas CodAgrup="102.01" NumCta="1020" Desc="Bancos nacionales" SubCtaDe="1000" Nivel="2" Natur="D"/>
<catalogocuentas:Ctas CodAgrup="200" NumCta="2000" Desc="Pasivo" Nivel="1" Natur="A"/>
<catalogocuentas:Ctas CodAgrup="201.01" NumCta="2010" Desc="Proveedores" SubCtaDe="2000" Nivel="2" Natur="A"/>
<catalogocuentas:Ctas CodAgrup="301" NumCta="3000" Desc="Capital" Nivel="1" Natur="A"/>
</catalogocuentas:Catalogo>`

func balanza(extra string, tipo string) string {
	return `<?xml version="1.0"?><BCE:Balanza xmlns:BCE="http://www.sat.gob.mx/esquemas/ContabilidadE/1_3/BalanzaComprobacion" Version="1.3" RFC="AAA010101AAA" Mes="11" Anio="2026" TipoEnvio="` + tipo + `">` + extra + `</BCE:Balanza>`
}

func ctas(num string, ini, debe, haber, fin string) string {
	return fmt.Sprintf(`<BCE:Ctas NumCta="%s" SaldoIni="%s" Debe="%s" Haber="%s" SaldoFin="%s"/>`, num, ini, debe, haber, fin)
}

func codes(r Report) string {
	var c []string
	for _, f := range r.Findings {
		c = append(c, f.Code)
	}
	return strings.Join(c, ",")
}

func TestCatalogOK(t *testing.T) {
	cat, r := ParseCatalog([]byte(catOK), Options{})
	if !r.OK() || r.Accounts != 5 || r.Verified {
		t.Fatalf("%+v", r.Findings)
	}
	if cat.RFC != "AAA010101AAA" || cat.Accounts["1020"].SubCtaDe != "1000" {
		t.Fatal("parse")
	}
	// without the SAT list only the format is checked, and the report says it
	if !strings.Contains(codes(r), "codagrup_sin_lista") {
		t.Fatalf("no notice: %s", codes(r))
	}
	// with the list: an unknown code is an error
	_, r2 := ParseCatalog([]byte(catOK), Options{ValidCodes: map[string]bool{"100": true, "102.01": true, "200": true, "201.01": true}})
	if r2.OK() || !strings.Contains(codes(r2), "codagrup_desconocido") {
		t.Fatalf("%s", codes(r2))
	}
}

func TestCatalogErrors(t *testing.T) {
	bad := `<Catalogo Version="1.2" RFC="XX" Mes="13" Anio="26">
<Ctas CodAgrup="abc" NumCta="1" Desc="a" Nivel="1" Natur="X"/>
<Ctas CodAgrup="100" NumCta="1" Desc="dup" Nivel="1" Natur="D"/>
<Ctas CodAgrup="100" NumCta="2" Desc="" Nivel="2" SubCtaDe="99" Natur="D"/>
<Ctas CodAgrup="100" NumCta="3" Desc="n3" Nivel="3" SubCtaDe="1" Natur="D"/>
<Ctas NumCta="4" Desc="sin codigo" Nivel="1" Natur="D"/>
<Ctas CodAgrup="100" NumCta="5" Desc="n1 con madre" Nivel="1" SubCtaDe="1" Natur="D"/>
</Catalogo>`
	r := CheckCatalog([]byte(bad), Options{})
	for _, want := range []string{"version", "rfc", "mes", "anio", "codagrup_formato", "natur", "numcta_repetido", "desc_falta", "jerarquia", "codagrup_falta"} {
		if !strings.Contains(codes(r), want) {
			t.Errorf("missing %s in %s", want, codes(r))
		}
	}
	if r.OK() {
		t.Fatal("must not be OK")
	}
}

func TestCatalogCycleAndNotACatalog(t *testing.T) {
	cyc := `<Catalogo Version="1.3" RFC="AAA010101AAA" Mes="01" Anio="2026"><Ctas CodAgrup="100" NumCta="A" Desc="a" Nivel="2" SubCtaDe="B" Natur="D"/><Ctas CodAgrup="100" NumCta="B" Desc="b" Nivel="2" SubCtaDe="A" Natur="D"/></Catalogo>`
	if r := CheckCatalog([]byte(cyc), Options{}); !strings.Contains(codes(r), "jerarquia_ciclo") {
		t.Fatalf("%s", codes(r))
	}
	if r := CheckCatalog([]byte(`<html/>`), Options{}); r.OK() || !strings.Contains(codes(r), "no_es_catalogo") {
		t.Fatal("html accepted")
	}
	if r := CheckCatalog([]byte(`<Catalogo Version="1.3" RFC="AAA010101AAA" Mes="01" Anio="2026"/>`), Options{}); r.OK() {
		t.Fatal("empty catalog accepted")
	}
}

func TestBalanzaBalancedFixture(t *testing.T) {
	cat, _ := ParseCatalog([]byte(catOK), Options{})
	// debe 50 = haber 50 : Activo +50 -0 ; Pasivo +0 -(-)... build: activo debe 50 haber 0; pasivo debe 0 haber 50
	x := balanza(ctas("1000", "100.00", "50.00", "0.00", "150.00")+ctas("2000", "60.00", "0.00", "50.00", "110.00")+ctas("3000", "40.00", "0.00", "0.00", "40.00"), "N")
	r := CheckBalanza([]byte(x), cat, Options{})
	if !r.OK() || r.SumDebe != 5000 || r.SumHaber != 5000 {
		t.Fatalf("%+v %d %d", r.Findings, r.SumDebe, r.SumHaber)
	}
}

func TestBalanzaErrors(t *testing.T) {
	cat, _ := ParseCatalog([]byte(catOK), Options{})
	x := balanza(
		ctas("1000", "100.00", "50.00", "0.00", "151.00")+ // final does not follow
			ctas("2000", "60.00", "0.00", "50.00", "110.00")+
			ctas("2000", "60.00", "0.00", "50.00", "110.00")+ // repeated
			ctas("9999", "1.00", "0.00", "0.00", "1.00")+ // not in the catalog
			ctas("3000", "40.001", "0.00", "0.00", "40.00")+ // 3 decimals
			`<BCE:Ctas NumCta="3001" SaldoIni="x" Debe="0" Haber="0" SaldoFin="0"/>`+
			ctas("1020", "0.00", "-5.00", "0.00", "-5.00"), "X")
	r := CheckBalanza([]byte(x), cat, Options{})
	for _, want := range []string{"tipoenvio", "saldo", "numcta_repetido", "no_en_catalogo", "importe_decimales", "importe_falta", "importe_negativo"} {
		if !strings.Contains(codes(r), want) {
			t.Errorf("missing %s in %s", want, codes(r))
		}
	}
	if r.OK() {
		t.Fatal("must not be OK")
	}
	// an unbalanced balanza at level 1: debe != haber
	y := balanza(ctas("1000", "100.00", "50.00", "0.00", "150.00")+ctas("2000", "100.00", "0.00", "0.00", "100.00")+ctas("3000", "0.00", "0.00", "0.00", "0.00"), "N")
	r2 := CheckBalanza([]byte(y), cat, Options{})
	if !strings.Contains(codes(r2), "descuadre_movimientos") || !strings.Contains(codes(r2), "descuadre_final") {
		t.Fatalf("%s", codes(r2))
	}
	// complementary without date
	r3 := CheckBalanza([]byte(balanza(ctas("1000", "0", "0", "0", "0"), "C")), cat, Options{})
	if !strings.Contains(codes(r3), "fechamod") {
		t.Fatalf("%s", codes(r3))
	}
	// without catalog: warned, and the arithmetic still checked
	r4 := CheckBalanza([]byte(balanza(ctas("1000", "100.00", "50.00", "0.00", "999.00"), "N")), nil, Options{})
	if !strings.Contains(codes(r4), "sin_catalogo") || !strings.Contains(codes(r4), "saldo") {
		t.Fatalf("%s", codes(r4))
	}
	// another RFC than the catalog's
	other := strings.Replace(balanza(ctas("1000", "0", "0", "0", "0"), "N"), `RFC="AAA010101AAA"`, `RFC="BBB020202BBB"`, 1)
	if r5 := CheckBalanza([]byte(other), cat, Options{}); !strings.Contains(codes(r5), "rfc_distinto") {
		t.Fatalf("%s", codes(r5))
	}
}

func TestAttacks(t *testing.T) {
	xxe := `<?xml version="1.0"?><!DOCTYPE b [<!ENTITY x SYSTEM "file:///etc/passwd">]><Balanza Version="1.3" RFC="AAA010101AAA" Mes="01" Anio="2026" TipoEnvio="N"><Ctas NumCta="&x;"/></Balanza>`
	r := CheckBalanza([]byte(xxe), nil, Options{})
	if r.OK() || !strings.Contains(r.Findings[0].Message, "DOCTYPE") {
		t.Fatalf("%+v", r.Findings)
	}
	r = CheckCatalog([]byte(strings.Replace(xxe, "Balanza", "Catalogo", -1)), Options{})
	if r.OK() {
		t.Fatal("XXE catalog accepted")
	}
	var sb strings.Builder
	sb.WriteString(`<Balanza Version="1.3" RFC="AAA010101AAA" Mes="01" Anio="2026" TipoEnvio="N">`)
	for i := 0; i < 50000; i++ {
		sb.WriteString(ctas(fmt.Sprintf("%d", i), "1.00", "0.00", "0.00", "1.00"))
	}
	sb.WriteString(`</Balanza>`)
	if r := CheckBalanza([]byte(sb.String()), nil, Options{}); r.Accounts != 50000 {
		t.Fatalf("accounts %d", r.Accounts)
	}
	for _, in := range []string{"", "<", "\x00", "<Balanza>"} {
		if r := CheckBalanza([]byte(in), nil, Options{}); r.OK() {
			t.Errorf("accepted %q", in)
		}
	}
}
