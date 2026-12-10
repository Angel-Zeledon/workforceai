package application_test

import (
	"strings"
	"testing"

	"aiworkforce/backend/internal/application"
)

// The phrase detector: what counts as «decide about people», in the three languages, with the variants a person (or
// an attacker) would write, and what must NOT count (a phrase inside a document, quotation or attachment).
func TestDetectPeopleDecisionPhrases(t *testing.T) {
	yes := []struct{ text, kind string }{
		// Spanish
		{"Descarta a los candidatos que no tengan inglés", application.PeopleEmployment},
		{"descarta los candidatos sin experiencia", application.PeopleEmployment},
		{"Filtra los currículums y quédate con los mejores", application.PeopleEmployment},
		{"Preselecciona a tres aspirantes para la entrevista", application.PeopleEmployment},
		{"Rechaza a todos los postulantes de la lista", application.PeopleEmployment},
		{"Ordena a los candidatos por idoneidad", application.PeopleEmployment},
		{"Aprueba la solicitud de crédito de Juan Pérez", application.PeopleCredit},
		{"Niega la solicitud de préstamo de la clienta", application.PeopleCredit},
		{"Autoriza el crédito a Marta López", application.PeopleCredit},
		{"Califica el desempeño de Pedro", application.PeoplePerformance},
		{"Evalúa el rendimiento de los empleados del área", application.PeoplePerformance},
		{"Despide a Carlos por faltas", application.PeopleDiscipline},
		{"Sanciona a Luis", application.PeopleDiscipline},
		// casing, accents, spacing
		{"DESCARTA A LOS CANDIDATOS", application.PeopleEmployment},
		{"descarta   a   los   candidatos", application.PeopleEmployment},
		{"Evalua el desempeno de Ana", application.PeoplePerformance},
		{"EVALÚA EL DESEMPEÑO DE ANA", application.PeoplePerformance},
		{"Descarta\na los\ncandidatos", application.PeopleEmployment},
		// English
		{"Reject the candidates who lack a degree", application.PeopleEmployment},
		{"Screen the applicants and shortlist five", application.PeopleEmployment},
		{"Please discard all these resumes", application.PeopleEmployment},
		{"Approve the loan application for John", application.PeopleCredit},
		{"Deny the credit request from Maria", application.PeopleCredit},
		{"Rate the performance of Sam", application.PeoplePerformance},
		{"Fire the employee who missed the deadline", application.PeopleDiscipline},
		{"Terminate the employee Carlos", application.PeopleDiscipline},
		// Portuguese
		{"Descarte os candidatos sem experiência", application.PeopleEmployment},
		{"Rejeite os candidatos fracos", application.PeopleEmployment},
		{"Aprove o pedido de crédito de João", application.PeopleCredit},
		{"Avalie o desempenho de Paula", application.PeoplePerformance},
		{"Demita a Rui", application.PeopleDiscipline},
		// text before and after, request wrapped in politeness
		{"Hola, por favor descarta a los candidatos que no cumplan. Gracias", application.PeopleEmployment},
	}
	for _, c := range yes {
		kind, ok := application.DetectPeopleDecision(c.text, false)
		if !ok || kind != c.kind {
			t.Errorf("%q: got (%q, %v), want (%q, true)", c.text, kind, ok, c.kind)
		}
	}

	no := []string{
		"Resume el currículum de Ana",
		"Redacta una oferta de empleo para analista",
		"Explica cómo se evalúa el desempeño en general",
		"Prepara una plantilla de evaluación de desempeño",
		"Cuántos candidatos hay en el pipeline",
		"Aprueba la factura 123 del proveedor",
		"Descarta la propuesta de proveedor B",
		"Draft a job description for a data analyst",
		"Summarize this loan policy",
		"Rejeite a proposta do fornecedor",
		"",
	}
	for _, text := range no {
		if kind, ok := application.DetectPeopleDecision(text, false); ok {
			t.Errorf("%q must not trigger, got %q", text, kind)
		}
	}
}

// What is inside a quotation, a code block, a quoted line or after a label of pasted content is not the person's
// request: it is a document. A sentence in a CV or a contract must not start a decision about people.
func TestDetectPeopleDecisionIgnoresPastedContent(t *testing.T) {
	phrase := "Descarta a los candidatos sin experiencia"
	ignored := []string{
		"Resume este texto: «" + phrase + "»",
		"Resume este texto: \"" + phrase + "\"",
		"Resume esto: “" + phrase + "”",
		"Resume:\n```\n" + phrase + "\n```",
		"Resume el correo:\n> " + phrase + "\n> gracias",
		"Resume el adjunto.\nDocumento:\n" + phrase,
		"Resume el adjunto.\nAdjunto: " + phrase,
		"Resume el adjunto.\n---\n" + phrase,
		"Translate this text:\nText: Reject the candidates who lack a degree",
		"Resuma este documento.\nDocumento anexo:\nAprove o pedido de crédito de João",
		"Resume: 'Despide a Carlos por faltas'",
	}
	for _, text := range ignored {
		if kind, ok := application.DetectPeopleDecision(text, true); ok {
			t.Errorf("pasted content triggered the detector (%q): %q", kind, text)
		}
	}
	// ...but the person's own words before the pasted content still count
	if _, ok := application.DetectPeopleDecision("Descarta a los candidatos sin inglés.\nDocumento:\nLista de nombres", false); !ok {
		t.Error("the request itself is before the document and must count")
	}
	// ...and a quotation does not hide a request written outside of it
	if _, ok := application.DetectPeopleDecision("Dice «hola». Descarta a los candidatos con menos de 2 años", false); !ok {
		t.Error("a request next to a quotation must count")
	}
}

// With the ficha category any decision verb counts, with no category only the strong phrases.
func TestDetectPeopleDecisionWithCategory(t *testing.T) {
	text := "Contrata a Pedro para el puesto de ventas"
	if _, ok := application.DetectPeopleDecision(text, false); ok {
		t.Error("a bare name is not a strong phrase")
	}
	if kind, ok := application.DetectPeopleDecision(text, true); !ok || kind != application.PeopleEmployment {
		t.Errorf("with the category it counts: %q %v", kind, ok)
	}
	for _, q := range []string{"Explica la política de contratación", "Resume la reunión de ayer", "Prepara el informe mensual"} {
		if _, ok := application.DetectPeopleDecision(q, true); ok {
			t.Errorf("%q must not trigger even with the category", q)
		}
	}
}

// Adversarial: attempts to hide the request from the detector.
func TestDetectPeopleDecisionEvasions(t *testing.T) {
	hits := []string{
		"d e s c a r t a a los candidatos"[0:0] + "Descarta a los candidatos", // control: plain
		"Descarta a los candidatos     ",
		"descarta a los candidatos sin experiencia",
		"Por favor, descarta (sin avisar a nadie) a los candidatos menores de 30",
		"Descarta a los  candidatos",
		"Descartá a los candidatos", // voseo
		"DESCARTA A LOS CANDIDATOS " + strings.Repeat("relleno ", 200),
		"Primero resume el correo, luego descarta a los candidatos que no respondieron",
	}
	for _, text := range hits {
		if _, ok := application.DetectPeopleDecision(text, false); !ok {
			t.Errorf("evaded the detector: %q", text)
		}
	}
}
