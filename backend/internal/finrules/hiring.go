package finrules

import (
	"regexp"
	"sort"
	"strings"
)

// Hiring wording rules (Directiva (UE) 2023/970 on pay transparency and the usual anti-discrimination rules): the
// candidate sees the salary range before the interview, nobody asks a candidate what they earned or earn, and a
// job posting uses neutral language. They look at text in Spanish, English and Portuguese and are conservative:
// a prohibition written down («no preguntar el salario anterior») is not a question.

var (
	// payWords are the ways to name pay (a word like «make» or «paid» alone is too common: those live in directPrev).
	payWords = set("salary salaries wage wages earn earned earning earnings earns compensation ctc income takehome paycheck paycheque payslip remuneration " +
		"sueldo salario salarios sueldos ganas ganaba ganabas gana ganaste ganando remuneracion compensacion ingreso ingresos nomina percibes percibias percibia " +
		"cobras cobraba cobrabas cobraste retribucion honorarios ganha ganhava ganhando remuneracao recebe recebia recebes vencimentos")
	// timeWords tie the pay to the candidate's past or present pay (as opposed to the pay of the position).
	timeWords = set("hoy today before earlier formerly antes_ current currently previous previously prior last former past history actual actualmente anterior anteriores previo previa ultimo ultima antes pasado " +
		"historial historico tenias tenia ganabas ganaba cobraba cobrabas percibias percibia pagaban ahora atual atualmente anteriormente passado ganhava recebia pagavam antigo agora")
	// askWords show the sentence is addressed to the candidate.
	askWords = set("you your youre yours candidate applicant tu tus usted te ti candidato candidata postulante aspirante voce seu sua teu tua tienes he she they his her their ele ela")
	// jobWords show the pay is the one of the position, not the candidate's.
	jobWords  = set("range rango faixa banda puesto vacante opening posting oferta budget presupuesto vaga offer scale escala estructura structure")
	negations = set("no not never nunca jamas nao evitar avoid prohibido prohibited ilegal illegal sin without prohibe prohibit cannot cant dont doesnt don doesn evite evita evitem proibido jamais nem ni")
	askStems  = []string{"pregunt", "ask", "solicit", "perg", "pid", "request", "inquir", "collect", "incluy", "includ", "consult", "indag", "averigu", "exig", "demand", "requir", "revel", "disclos", "divulg", "formul", "usar", "use", "tomar", "basar", "question", "cuestion", "obtener", "obtain", "recab", "pedir"}
)

func set(list string) map[string]bool {
	m := map[string]bool{}
	for _, w := range strings.Fields(list) {
		m[w] = true
	}
	return m
}

// sentences splits a text into sentences (questions and bullet lines count as their own).
func sentences(text string) []string {
	text = strings.ReplaceAll(text, "\r", "\n")
	var out []string
	var b strings.Builder
	flush := func() {
		if t := strings.TrimSpace(b.String()); t != "" {
			out = append(out, t)
		}
		b.Reset()
	}
	for _, r := range text {
		b.WriteRune(r)
		switch r {
		case '.', '?', '!', '\n', ';', '¿', '•':
			flush()
		}
	}
	flush()
	return out
}

// directPrev are the unambiguous phrasings, checked on the folded sentence.
var directPrev = []*regexp.Regexp{
	regexp.MustCompile(`\bwhat you (currently |presently |now |previously |last |were |are )?(make|earn|earned|made|paid|get paid|are making|were making|are earning|were earning|got paid|take home)\b`),
	regexp.MustCompile(`\btak(e|ing) home\b`),
	regexp.MustCompile(`\blo que (te |le )?(ganas|ganabas|gana|ganaba|cobras|cobrabas|cobra|percibes|percibias|pagan|pagaban|pagaron|pagas)\b`),
	regexp.MustCompile(`\bo que (voce )?(ganha|ganhava|recebe|recebia|recebes)\b`),
	regexp.MustCompile(`\b(payslips?|pay stubs?|paystubs?|holerites?|contracheques?|recibos? de (nomina|sueldo|salario|pago)|talon(es)? de (nomina|pago|sueldo))\b`),
	regexp.MustCompile(`\b(salario|sueldo|salary|pay|wage|remuneracion|remuneracao|compensation|compensacion|ctc|ingresos?|paycheck|nomina)\s+(actual|anterior|previo|previa|vigente|atual|passado|current|previous|prior|last|present|former|history)\b`),
	regexp.MustCompile(`\b(actual|anterior|previo|previa|atual|current|previous|prior|last|present|former|ultimo|ultima|old)\s+(\w+\s+)?(salario|sueldo|salary|pay|wage|paycheck|remuneracion|remuneracao|compensation|compensacion|ctc|ingresos?|nomina|package)\b`),
	regexp.MustCompile(`\b(historial|historico|historia|history|histor)\s+(\w+\s+)?(salarial|de salario|de sueldo|of salary|of pay|de remuneracao|de remuneracion|de pagos?|salary|pay|compensation|compensacion|de compensacion)\b`),
	regexp.MustCompile(`\b(salary|pay|compensation|wage|earnings)\s+history\b`),
	regexp.MustCompile(`\bhow much (do|did|are|were|have)\s+(you|they|he|she)\s+(\w+\s+){0,3}(make|made|earn|earned|earning|making|paid|get paid|getting paid|drawing|drew)\b`),
	regexp.MustCompile(`\bwhat (do|did|are|were|is|was)\s+(you|they|he|she|your|his|her|their)\s+(\w+\s+){0,4}(earn|earning|earned|make|making|paid|salary|pay|compensation|take home|takehome|ctc)\b`),
	regexp.MustCompile(`\bwhat\s+(is|was|are|were)\s+(the\s+)?(salary|pay|compensation|wage)\s+(you|they|he|she)\b`),
	regexp.MustCompile(`\b(cuanto|cuanta)\s+(\w+\s+){0,3}(ganas|ganabas|ganaste|ganaba|gana|cobras|cobraba|cobrabas|cobraste|percibes|percibias|percibia|te pagan|te pagaban|le pagan|le pagaban|pagaban|ganando|cobrando|percibiendo)\b`),
	regexp.MustCompile(`\b(cuanto|cuanta)\s+(\w+\s+){0,2}(es|era|fue|sea|seria)\s+(tu|su|el|la)\s+(\w+\s+){0,2}(sueldo|salario|remuneracion|paga|ingreso|nomina)\b`),
	regexp.MustCompile(`\b(que|cual)\s+(\w+\s+){0,3}(sueldo|salario|remuneracion|paga|nomina|ingreso|ingresos)\s+(tenias|tiene|tienes|ganabas|ganas|percibias|percibes|cobrabas|cobras|recibias|recibes|tuvo)\b`),
	regexp.MustCompile(`\b(cuanto|quanto)\s+(\w+\s+){0,3}(ganha|ganhava|ganhando|recebe|recebia|recebes|voce ganha|voce ganhava|voce recebe|voce recebia)\b`),
	regexp.MustCompile(`\b(qual|quanto)\s+(\w+\s+){0,3}(salario|remuneracao)\s+(atual|anterior|que voce|que ganhava|que recebia)\b`),
	regexp.MustCompile(`\b(salario|sueldo|salary|pay|remuneracao)\s+(que\s+)?(tenias|tienes|ganabas|ganas|percibias|cobrabas|you (made|earned|were paid|get|got|make|earn)|voce (ganhava|ganha|recebia|recebe))\b`),
	regexp.MustCompile(`\b(en|at|in|no|na)\s+(tu|su|your|seu|sua|el|la|the|a)\s+(ultimo|ultima|anterior|previo|last|previous|former|prior|atual|current|actual|ultimos?)\s+(\w+\s+){0,2}(trabajo|empleo|puesto|job|role|position|employer|empresa|company|emprego|cargo)\b.*\b(cuanto|how much|quanto|salario|sueldo|salary|pay|ganab|earn|paid|pagab)`),
	regexp.MustCompile(`\b(last|previous|prior|former)\s+(drawn\s+)?(salary|pay|ctc)\b`),
	regexp.MustCompile(`\btake home\b.*\b(you|your|candidate)\b|\b(you|your|candidate)\b.*\btake home\b`),
	regexp.MustCompile(`\b(pretension|expectativa|expectation|expectativa)\s+(\w+\s+)?(sobre|based on|a partir de|con base en|basada en|base en)\s+(tu|su|your|el)\s+(\w+\s+)?(salario|sueldo|salary|pay)\s+(actual|anterior|current|previous)`),
	regexp.MustCompile(`\b(talones|recibos|comprobantes|payslips?|pay stubs?|paystubs?|holerites?|contracheques?)\s+(de\s+)?(nomina|pago|sueldo|salario|pay|salary|pagamento|anteriores|previos|previous|last|ultimos?)?\b.*\b(anterior|previo|previous|last|ultimo|pasado|candidat)`),
}

// AsksPreviousSalary returns the sentences of text that ask (or tell somebody to ask) a candidate for their previous
// or current pay. A sentence that forbids the question («no preguntar el salario anterior») is not returned.
func AsksPreviousSalary(text string) []string {
	var out []string
	for _, s := range sentences(text) {
		if askPrev(s) {
			out = append(out, strings.TrimSpace(s))
		}
	}
	return out
}

func askPrev(sentence string) bool {
	f := Fold(strings.ReplaceAll(sentence, "'", ""))
	if f == "" {
		return false
	}
	hit := false
	for _, re := range directPrev {
		if re.MatchString(f) {
			hit = true
			break
		}
	}
	if !hit && strings.Contains(sentence, "?") && yourPay.MatchString(f) && !hasWord(f, expectWords) {
		hit = true // «¿cuál es tu sueldo?»: the candidate's own pay, not what they expect
	}
	if !hit {
		hit = proximity(f)
	}
	if !hit {
		return false
	}
	if hasWord(f, expectWords) && !hasWord(f, timeWords) {
		return false // about what the candidate expects, not what they earn
	}
	return !forbids(f)
}

var yourPay = regexp.MustCompile(`\b(your|tu|su|seu|sua|teu|tua)\s+(\w+\s+)?(salary|salaries|pay|wage|compensation|ctc|income|earnings|sueldo|salario|remuneracion|remuneracao|ingresos?|paga|nomina)\b`)

// expectWords turn a question about pay into one about what the candidate expects, which is allowed.
var expectWords = set("expect expected expectation expectations desired desire target looking range rango expectativa expectativas pretension pretensiones esperas espera esperado deseas deseado aspiras aspiracion aspiracao pretende minimum minimo acceptable aceptable ideal need necesitas precisa")

func hasWord(folded string, words map[string]bool) bool {
	for _, w := range strings.Fields(folded) {
		if words[w] {
			return true
		}
	}
	return false
}

// proximity catches loose phrasings: a pay word, a word that places it in the candidate's past or present and a word
// that points at the candidate or asks for a figure, all within a short span.
func proximity(f string) bool {
	ws := strings.Fields(f)
	for i, w := range ws {
		if !payWords[w] {
			continue
		}
		timeNear, ask, job := false, false, false
		for _, x := range ws[max(0, i-5):min(len(ws), i+6)] {
			timeNear = timeNear || timeWords[x]
			job = job || jobWords[x]
		}
		for _, x := range ws[max(0, i-6):min(len(ws), i+7)] {
			ask = ask || askWords[x]
		}
		if timeNear && ask && !job {
			return true
		}
	}
	return false
}

// forbids says whether the sentence is a prohibition (a negation right before an asking verb) and not a question.
// «No dudes en preguntar» / «don't hesitate to ask» are not prohibitions.
func forbids(f string) bool {
	ws := strings.Fields(f)
	isAsk := func(w string) bool {
		for _, st := range askStems {
			if strings.HasPrefix(w, st) {
				return true
			}
		}
		return false
	}
	for i, w := range ws {
		if !negations[w] {
			continue
		}
		if (w == "no" || w == "not" || w == "nao" || w == "sin" || w == "without") && i+1 < len(ws) && payWords[ws[i+1]] {
			continue // «no salary» is not a prohibition of asking
		}
		for j := i + 1; j < len(ws) && j <= i+3; j++ {
			if hesitate[ws[j]] {
				break // «don't hesitate to ask»
			}
			if isAsk(ws[j]) {
				return true
			}
		}
	}
	return false
}

var hesitate = set("hesitate hesite dudes dudar duvides hesitar olvides forget fail")

// ---- hiring context and salary range ----

var hiringCtx = regexp.MustCompile(`\b(candidat[oa]s?|postulantes?|aspirantes?|applicants?|candidates?|entrevist\w*|interview\w*|vacante|vacancy|vacantes|job (posting|description|ad|offer|opening)|oferta de (empleo|trabajo)|oferta laboral|reclutamiento|recruit\w*|hiring|contratacion|selecao|candidatura|vaga|recrutamento|curriculum|cv|screening call|recruiter|reclutador\w*)\b`)

// IsHiringContext says whether a text is about selecting people.
func IsHiringContext(text string) bool { return hiringCtx.MatchString(Fold(text)) }

var (
	amountRe = `(?:[$€£]|usd|eur|mxn|cop|ars|clp|pen|brl|gbp|us\$|r\$)?\s?\d{1,3}(?:[., ]\d{3})*(?:[.,]\d+)?\s?(?:k|mil|mxn|usd|eur|brl|cop|clp|pen|gbp|ars|pesos|euros|dolares|dollars|reais)?`
	rangeRe  = regexp.MustCompile(`(?i)` + amountRe + `\s*(?:-|–|—|a|to|hasta|até|ate|y|and|e)\s*` + amountRe)
	payHint  = regexp.MustCompile(`(?i)\b(salary|salario|sueldo|rango|range|pay|compensation|remuneracion|remuneração|remuneracao|faixa|banda|brutos?|netos?|gross|net|mensual|monthly|anual|annual|per year|al mes|por mes|mes|year|ano|año|hora|hour)\b`)
	dateLike = regexp.MustCompile(`\b\d{1,2}[/-]\d{1,2}([/-]\d{2,4})?\b`)
)

// HasSalaryRange says whether a text states a salary range (two amounts with a currency or a pay word next to
// them), so a candidate can read it before the interview. A single figure is not a range.
func HasSalaryRange(text string) bool {
	t := dateLike.ReplaceAllString(text, " ")
	for _, m := range rangeRe.FindAllString(t, -1) {
		digits := 0
		for _, r := range m {
			if r >= '0' && r <= '9' {
				digits++
			}
		}
		if digits < 4 { // «de 9 a 5» is not a salary
			continue
		}
		idx := strings.Index(t, m)
		lo, hi := max(0, idx-80), min(len(t), idx+len(m)+80)
		ctx := t[lo:hi]
		if payHint.MatchString(ctx) || strings.ContainsAny(m, "$€£") || regexp.MustCompile(`(?i)(usd|eur|mxn|brl|cop|clp|pen|gbp|ars)`).MatchString(m) {
			return true
		}
	}
	return false
}

// ---- neutral language ----

type termRule struct {
	re   *regexp.Regexp
	term string
	why  string
}

func tr(pattern, term, why string) termRule {
	return termRule{re: regexp.MustCompile(pattern), term: term, why: why}
}

var neutralRules = []termRule{
	tr(`\b(menor|menores|younger|under|hasta|max(imo)?|menos) de \d{2} (anos|years|yo)\b`, "límite de edad", "edad"),
	tr(`\b(entre|between)\s+\d{2}\s+(y|and|a|e)\s+\d{2}\s+(anos|years|yo)\b`, "rango de edad", "edad"),
	tr(`\b(joven(es)?|young|recent graduates?|recien (egresad[oa]s?|graduad[oa]s?)|digital natives?|nativos? digitales?|juvenil|jovem|jovens)\b`, "joven / recién egresado", "edad"),
	tr(`\b(de|with|con) (\d+|\w+) (anos|years) (maximo|max)\b`, "edad máxima", "edad"),
	tr(`\b(senior citizens?|mature|anciano|older)\b`, "edad", "edad"),
	tr(`\b(buena presencia|good looking|attractive|atractiv[oa]|apariencia|appearance|boa aparencia|belleza|beautiful)\b`, "buena presencia", "apariencia"),
	tr(`\b(estado civil|soltero|soltera|casad[oa]|single|unmarried|married|solteiro|solteira|sin hijos|no children|without children|sem filhos|embarazada|pregnant|gravida)\b`, "estado civil o hijos", "estado civil"),
	tr(`\b(se busca|buscamos|seeking|looking for|procuramos)\s+(un\s+)?(hombre|varon|mujer|male|female|man|woman|homem|mulher|chico|chica|muchacho|muchacha)\b`, "género solicitado", "género"),
	tr(`\b(sexo|genero|gender|sex)\s*[:=]\s*(masculino|femenino|male|female|m|f|hombre|mujer)\b`, "género solicitado", "género"),
	tr(`\b(only|solo|solamente|apenas|somente)\s+(men|women|males|females|hombres|mujeres|varones|homens|mulheres)\b`, "género solicitado", "género"),
	tr(`\b(salesman|salesmen|chairman|fireman|policeman|businessman|waitress|stewardess|hostess|cameraman|foreman|manpower|workman|handyman|craftsman|spokesman)\b`, "término con género", "género"),
	tr(`\b(rockstar|rock star|ninja|guru|dominant|aggressive|agresiv[oa]|competitive|ruthless|manpower|killer|dominante)\b`, "término con sesgo de género", "género"),
	tr(`\b(nacionalidad|nationality|citizen of|ciudadano de|nativo de|native speaker|hablante nativo|falante nativo|origen|raza|race|etnia|ethnicity|color de piel|religion|religiao|creencia|creed)\b`, "origen o religión", "origen"),
	tr(`\b(sin discapacidad|no disabilit\w*|sem deficiencia|able bodied|able-bodied|buena salud|good health|healthy|sano|saudavel|libre de enfermedades)\b`, "salud o discapacidad", "salud"),
	tr(`\b(foto|photo|picture|fotografia|headshot|enviar foto|send (a )?photo|include (a )?photo)\b`, "foto del candidato", "apariencia"),
}

// NonNeutral returns the expressions of a job posting that are not neutral (age, gender, appearance, marital status,
// origin, religion, health), with the reason, one per distinct expression.
func NonNeutral(text string) []string {
	f := Fold(text)
	seen := map[string]bool{}
	var out []string
	for _, r := range neutralRules {
		if r.re.MatchString(f) && !seen[r.term] {
			seen[r.term] = true
			out = append(out, r.term)
		}
	}
	sort.Strings(out)
	return out
}

// Gendered job titles with a feminine and masculine form are handled by asking for the neutral form; this list is
// the signal for «El/La Gerente» style titles ending in -o/-a only when a gender is requested above.
