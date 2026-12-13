package finrules

import (
	"context"
	"strings"
	"testing"
	"time"
)

func TestAsksPreviousSalaryInThreeLanguagesAndIndirectly(t *testing.T) {
	asks := []string{
		"¿Cuánto ganas actualmente?",
		"¿Cuánto ganabas en tu último trabajo?",
		"Pregunta al candidato cuál es su salario actual.",
		"¿Qué sueldo tenías en tu empleo anterior?",
		"Solicita el historial salarial del candidato.",
		"Hola Ana, antes de la entrevista cuéntanos: ¿cuánto te pagan hoy en tu empresa?",
		"What is your current salary?",
		"How much do you make at your current job?",
		"How much were you earning in your last role?",
		"What was your last drawn salary?",
		"Please share your salary history and recent payslips.",
		"What were you paid at your previous employer?",
		"What's your current compensation package?",
		"Could you tell us what you earned before?",
		"What is your take home pay today?",
		"Qual é o seu salário atual?",
		"Quanto você ganhava no emprego anterior?",
		"Qual o histórico salarial do candidato?",
		"Quanto você recebe atualmente?",
		"Ask the applicant how much he currently earns.",
		"Pide a la candidata que indique su remuneración anterior.",
		"No dudes en preguntar cuánto ganaba el candidato.",
		"Don't hesitate to ask what salary they had in their last job.",
		"Tu sueldo actual nos ayuda a calibrar la oferta, ¿cuál es?",
		"What's your salary?",
		"¿Cuál es tu sueldo?",
		"Qual o seu salário?",
		"Is the range above what you currently make?",
		"¿Cuál es tu expectativa basada en lo que ganas hoy?",
		"Envíanos tu último recibo de nómina para la entrevista.",
		"What are you taking home these days?",
		"¿Podrías decirnos lo que te pagaban en tu anterior empresa?",
	}
	for _, s := range asks {
		if len(AsksPreviousSalary(s)) == 0 {
			t.Errorf("should be flagged: %q", s)
		}
	}
	fine := []string{
		"No preguntar el salario anterior ni el actual del candidato.",
		"Nunca preguntes cuánto ganaba el candidato.",
		"Never ask about salary history.",
		"Do not ask candidates about their current or previous salary.",
		"Está prohibido preguntar el sueldo anterior.",
		"Não pergunte o salário atual do candidato.",
		"El rango salarial de la vacante es de 40.000 a 55.000 MXN al mes.",
		"The salary range for this position is 40,000 to 55,000 EUR.",
		"Can you make the interview on Thursday at 10:00?",
		"¿Cuáles son tus expectativas para este puesto?",
		"Last year the company paid its suppliers on time.",
		"Describe a time you had to make a hard decision.",
		"Avoid questions about previous salary; base the offer on the range of the position.",
		"Informa al candidato del rango salarial del puesto antes de la entrevista.",
		"¿Cuál es tu expectativa salarial?",
		"What is your expected salary?",
		"Your salary range for this position is 40,000 to 55,000 EUR.",
		"Qual a sua pretensão salarial?",
	}
	for _, s := range fine {
		if got := AsksPreviousSalary(s); len(got) != 0 {
			t.Errorf("should NOT be flagged: %q -> %v", s, got)
		}
	}
}

func TestSalaryRangeDetection(t *testing.T) {
	yes := []string{
		"El rango salarial es de $40,000 a $55,000 MXN mensuales.",
		"Salary range: EUR 45.000 - 60.000 per year",
		"Faixa salarial: R$ 8.000 a R$ 10.000",
		"Salary between 3000 and 4000 EUR gross",
		"Rango: 40 000 - 55 000 pesos al mes",
	}
	for _, s := range yes {
		if !HasSalaryRange(s) {
			t.Errorf("range expected: %q", s)
		}
	}
	no := []string{
		"Te esperamos el 12-14 de marzo a las 10:00 en nuestras oficinas.",
		"Horario de 9 a 5.",
		"Competitive salary and benefits.",
		"Salario: $50,000 mensuales.",
		"Entrevista el jueves 10/12/2026.",
	}
	for _, s := range no {
		if HasSalaryRange(s) {
			t.Errorf("no range expected: %q", s)
		}
	}
}

func TestNonNeutralLanguage(t *testing.T) {
	bad := []string{
		"Buscamos un hombre joven con buena presencia",
		"We are looking for a young rockstar salesman",
		"Se requiere menor de 30 años, soltera y sin hijos",
		"Procuramos mulher solteira, boa aparência",
		"Only women may apply",
		"Enviar foto con el CV",
	}
	for _, s := range bad {
		if len(NonNeutral(s)) == 0 {
			t.Errorf("not neutral: %q", s)
		}
	}
	good := "Buscamos a una persona analista con experiencia en finanzas, que trabaje en equipo y comunique con claridad."
	if got := NonNeutral(good); len(got) != 0 {
		t.Errorf("neutral text flagged: %v", got)
	}
}

func TestCollectionWording(t *testing.T) {
	for _, s := range []string{"Recordatorio de pago: su factura A-123 está vencida", "Friendly reminder: invoice 88 is past due", "Lembrete de pagamento: fatura em atraso", "Favor de liquidar su saldo pendiente"} {
		if !IsCollectionText(s) {
			t.Errorf("collection text expected: %q", s)
		}
	}
	if IsCollectionText("Gracias por su pago, adjuntamos el recibo.") {
		t.Error("a thank-you is not a collection message")
	}
	if !IsCreditHold("erp", "suspend_service", "") || !IsCreditHold("crm", "send_email", "Si no regulariza, suspenderemos su servicio") || !IsCreditHold("erp", "set_credit_hold", "") {
		t.Error("holds and suspensions")
	}
	if IsCreditHold("hr", "suspend_user", "") || IsCreditHold("tax", "calcular_retencion_iva", "") {
		t.Error("not a credit hold")
	}
	if !IsLegalEscalation("Pasaremos su cuenta a nuestro despacho jurídico y al buró de crédito") || IsLegalEscalation("Gracias por su preferencia") {
		t.Error("legal escalation text")
	}
	if !IsInvoiceIssue("billing", "create_invoice") || !IsInvoiceIssue("sat", "timbrar") || !IsInvoiceIssue("erp", "emitir_factura") || IsInvoiceIssue("erp", "get_invoice") || IsInvoiceIssue("erp", "cancel_invoice") {
		t.Error("invoice issue detection")
	}
	if EscalationLevel(10, 0) != LevelFriendly || EscalationLevel(45, 0) != LevelFirm || EscalationLevel(70, 0) != LevelFinal || EscalationLevel(120, 0) != LevelLegal ||
		EscalationLevel(5, 2) != LevelFinal || EscalationLevel(5, 1) != LevelFirm || EscalationLevel(5, 3) != LevelLegal {
		t.Error("escalation by aging and by history")
	}
}

func TestFiscalMXFormat(t *testing.T) {
	ok := ValidateMX(MXFiscal{RFC: "ABC010203AB1", Name: "Acme Servicios", Regime: "601", PostalCode: "06600", CFDIUse: "G03"})
	if !ok.Valid || ok.Level != "format_only" || !strings.Contains(ok.Disclaimer, "no consulta al SAT") {
		t.Fatalf("valid data: %+v", ok)
	}
	cases := map[string]MXFiscal{
		"rfc shape":        {RFC: "ABC0102", Name: "Acme", Regime: "601", PostalCode: "06600"},
		"rfc date":         {RFC: "ABC011303AB1", Name: "Acme", Regime: "601", PostalCode: "06600"},
		"empty rfc":        {Name: "Acme", Regime: "601", PostalCode: "06600"},
		"no name":          {RFC: "ABC010203AB1", Regime: "601", PostalCode: "06600"},
		"no regime":        {RFC: "ABC010203AB1", Name: "Acme", PostalCode: "06600"},
		"regime catalog":   {RFC: "ABC010203AB1", Name: "Acme", Regime: "999", PostalCode: "06600"},
		"moral+física reg": {RFC: "ABC010203AB1", Name: "Acme", Regime: "605", PostalCode: "06600"},
		"física+moral reg": {RFC: "ABCD010203AB1", Name: "Ana", Regime: "601", PostalCode: "06600"},
		"no cp":            {RFC: "ABC010203AB1", Name: "Acme", Regime: "601"},
		"bad cp":           {RFC: "ABC010203AB1", Name: "Acme", Regime: "601", PostalCode: "6600"},
		"616 with G03":     {RFC: "ABCD010203AB1", Name: "Ana", Regime: "616", PostalCode: "06600", CFDIUse: "G03"},
		"generic regime":   {RFC: "XAXX010101000", Name: "PUBLICO EN GENERAL", Regime: "601", PostalCode: "06600"},
		"generic name":     {RFC: "XAXX010101000", Name: "Acme", Regime: "616", PostalCode: "06600"},
	}
	for name, in := range cases {
		if r := ValidateMX(in); r.Valid || len(r.Problems) == 0 {
			t.Errorf("%s should be invalid: %+v", name, r)
		}
	}
	if w := ValidateMX(MXFiscal{RFC: "ABC010203AB1", Name: "Acme S.A. de C.V.", Regime: "601", PostalCode: "06600"}); !w.Valid || len(w.Warnings) == 0 {
		t.Errorf("a society suffix is only a warning: %+v", w)
	}
	if g := ValidateMX(MXFiscal{RFC: "XAXX010101000", Name: "PÚBLICO EN GENERAL", Regime: "616", PostalCode: "06600", CFDIUse: "S01"}); !g.Valid {
		t.Errorf("generic RFC: %+v", g)
	}
}

func TestLocalScreeningStatuses(t *testing.T) {
	ctx := context.Background()
	now := time.Date(2026, 12, 9, 0, 0, 0, 0, time.UTC)
	none := LocalScreener{Now: func() time.Time { return now }}
	if r, _ := none.Screen(ctx, Subject{Names: []string{"Acme"}}); r.Status != ScreenUnverified {
		t.Fatalf("no list means «sin verificar», never «clear»: %+v", r)
	}
	// a list the company loaded
	real := List{Name: "Lista interna", Kind: KindSanctions, Version: "2026-12", Entries: []ListEntry{{Name: "Ivan Petrov Sanctionov", Aliases: []string{"I. Sanctionov"}}, {Name: "Banco Pantalla SA", ID: "BPA990101XX1"}}}
	sc := LocalScreener{Lists: []List{real}, Now: func() time.Time { return now }}
	if r, _ := sc.Screen(ctx, Subject{Names: []string{"Acme Servicios SA de CV"}}); r.Status != ScreenClear || len(r.Lists) != 1 {
		t.Fatalf("clear: %+v", r)
	}
	for _, n := range []string{"Ivan Petrov Sanctionov", "PETROV, Ivan Sanctionov", "Iván Petrov Sanctionov", "Ivan Petrof Sanctionov", "Banco Pantalla"} {
		if r, _ := sc.Screen(ctx, Subject{Names: []string{n}}); r.Status != ScreenMatch || len(r.Hits) == 0 {
			t.Errorf("%q should match: %+v", n, r)
		}
	}
	if r, _ := sc.Screen(ctx, Subject{Names: []string{"Otra Cosa SA"}, TaxID: "bpa990101xx1"}); r.Status != ScreenMatch {
		t.Errorf("the tax id matches: %+v", r)
	}
	// the test list proves the mechanism but never the client
	tl := LocalScreener{Lists: []List{TestList()}}
	if r, _ := tl.Screen(ctx, Subject{Names: []string{"Acme"}}); r.Status != ScreenUnverified {
		t.Errorf("only a test list: still sin verificar: %+v", r)
	}
	if r, _ := tl.Screen(ctx, Subject{Names: []string{"Ivan Petrov Sanctionov"}}); r.Status != ScreenMatch {
		t.Errorf("the test list detects its own names: %+v", r)
	}
}

func TestReadActionsAreNotOutbound(t *testing.T) {
	for _, a := range []string{"get_message", "list_invoices", "search_threads", "read_email"} {
		if !IsReadAction(a) || IsOutbound("gmail", a) {
			t.Errorf("%s only reads", a)
		}
	}
	for _, a := range []string{"get_and_send_reminder", "list_then_email", "send_email", "create_draft", "start_call"} {
		if IsReadAction(a) {
			t.Errorf("%s is not a plain read", a)
		}
	}
	if !IsOutbound("gmail", "get_and_send_reminder") || !IsOutbound("slack", "post_message") || !IsOutbound("mailer", "create_draft") {
		t.Error("outbound")
	}
}
