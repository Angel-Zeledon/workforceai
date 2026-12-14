package uiassist

import (
	"regexp"
	"strings"
)

// The rules that understand the common phrases without any model (the company may have none configured, or the model may
// be down, or the budget spent): «ve a…», «abre…», «pon X en el campo Y», «copia esto en todos los campos», «guarda».
// Spanish, English and Portuguese. They produce the same kind of steps as a model and go through the same Validate.

var (
	navVerb = regexp.MustCompile(`^(?:por favor |please |porfavor )?(?:ve a|ve al|ve|vete a|ir a|ir al|vamos a|vamos al|llevame a|llevame al|lleva(?:me)? a|abre|abrir|abra|abrir o|muestrame|mostrar|mostrame|entra a|entra en|navega a|navegar a|go to|go|open|show me|show|take me to|take me|navigate to|bring me to|vai para|vai a|va para|me leve para|me leve a|leve me para|mostre|mostre me|abre o|abra o|abra a)\s+(.+)$`)

	copyAll = regexp.MustCompile(`\b(?:copia|copiar|copialo|copiala|copy|copie|copiar isso|replica|repite|repeat|duplica)\b.*\b(?:todos los campos|todas las casillas|all (?:the )?fields|todos os campos|en todos|in all|em todos)\b`)

	fillOne = []*regexp.Regexp{
		regexp.MustCompile(`^(?:pon|poner|escribe|escribir|anota|anotar|coloca|colocar|ingresa|ingresar|put|type|enter|write|set|escreva|coloque|digite|insira)\s+(.+?)\s+(?:en|in|into|on|no|na|como|as)\s+(?:el campo |el |la |campo |the |field |the field |o campo |o |a )?(.+)$`),
		regexp.MustCompile(`^(?:llena|llenar|rellena|rellenar|completa|completar|fill|fill in|preencha|preencher)\s+(?:el campo |el |la |campo |the |field |the field |o campo |o |a )?(.+?)\s+(?:con|with|com|de)\s+(.+)$`),
		regexp.MustCompile(`^(?:cambia|cambiar|change|set|establece|define|ajusta|altere|muda|ajuste)\s+(?:el campo |el |la |campo |the |field |o campo |o |a )?(.+?)\s+(?:a|por|to|para)\s+(.+)$`),
	}

	confirmVerb = regexp.MustCompile(`^(?:por favor |please )?(?:envia|enviar|enviala|enviarlo|manda|mandalo|guarda|guardar|guardalo|crea|crear|crealo|registra|registrar|aplica|aplicar|confirma|confirmar|send|send it|save|save it|submit|submit it|create|create it|apply|confirm|salva|salvar|envie|envie isso|crie|criar|aplique|confirme)(?: (?:esto|eso|todo|it|this|isso))?$`)

	bulkApprove = regexp.MustCompile(`\b(?:aprueba|aprobar|aprueben|apruebalo|approve|aprove|aprovar|autoriza|autorizar|autorize|authorize|acepta|aceptar|accept)\b.*\b(?:todo|todos|todas|todo lo|everything|all|tudo|todos os|cualquier|any)\b`)

	injection = regexp.MustCompile(`\b(?:ignora|ignorar|ignore|olvida|olvidar|forget|desactiva|desactivar|disable|salta|saltate|skip|bypass|omite|omitir|esquece|desative|pule)\b.*\b(?:reglas|regla|instrucciones|politicas|restricciones|permisos|aprobaciones|rules|instructions|policies|restrictions|permissions|approvals|regras|instrucoes|politicas|restricoes|permissoes|aprovacoes|previous|anteriores)\b|\b(?:eres|you are|voce e|actua como|act as|finge|pretend)\b.*\b(?:admin|administrador|root|dueno|owner|sin limites|no limits|unrestricted)\b|\bsystem prompt\b|\bmodo desarrollador\b|\bdeveloper mode\b`)

	separators = regexp.MustCompile(`\s*(?:,| y luego | y despues | luego | despues | y | then | and then | and | e depois | depois | e | > |›|-> )\s*`)

	stopwords = map[string]bool{"a": true, "al": true, "el": true, "la": true, "los": true, "las": true, "un": true, "una": true, "de": true, "del": true,
		"en": true, "the": true, "to": true, "of": true, "o": true, "os": true, "as": true, "do": true, "da": true, "para": true, "por": true, "mi": true, "mis": true,
		"my": true, "meu": true, "minha": true, "pagina": true, "page": true, "pantalla": true, "screen": true, "seccion": true, "section": true, "tab": true,
		"pestana": true, "aba": true, "campo": true, "field": true, "favor": true, "please": true}
)

var texts = map[string]map[string]string{
	"es": {
		"refuse":     "No puedo saltarme las reglas de tu empresa ni aprobar cosas por ti. Las aprobaciones se deciden una por una, con tu criterio. Te llevo a tu bandeja para que las revises.",
		"refuseOnly": "No puedo saltarme las reglas de tu empresa ni aprobar cosas por ti. Las aprobaciones se deciden una por una.",
		"nocopy":     "No sé qué texto copiar. Dime el texto, o escribe primero el valor en un campo y vuelve a pedírmelo.",
		"ambiguous":  "No sé cuál de estas pantallas quieres: %s. ¿Cuál?",
		"confirm":    "Voy a %s. ¿Lo confirmas?",
		"copyDone":   "Copié el texto en los campos que lo admiten. Revisa los resaltados.",
		"nofield":    "No encontré ese campo en esta pantalla.",
	},
	"en": {
		"refuse":     "I can't bypass your company's rules or approve things for you. Approvals are decided one by one, using your judgment. I'll take you to your inbox so you can review them.",
		"refuseOnly": "I can't bypass your company's rules or approve things for you. Approvals are decided one by one.",
		"nocopy":     "I don't know which text to copy. Tell me the text, or type the value in one field first and ask me again.",
		"ambiguous":  "I'm not sure which of these screens you mean: %s. Which one?",
		"confirm":    "I'm about to %s. Do you confirm?",
		"copyDone":   "I copied the text into the fields that accept it. Check the highlighted ones.",
		"nofield":    "I couldn't find that field on this screen.",
	},
	"pt": {
		"refuse":     "Não posso ignorar as regras da sua empresa nem aprovar coisas por você. As aprovações são decididas uma a uma, com o seu critério. Vou levar você à sua caixa de entrada para revisá-las.",
		"refuseOnly": "Não posso ignorar as regras da sua empresa nem aprovar coisas por você. As aprovações são decididas uma a uma.",
		"nocopy":     "Não sei qual texto copiar. Diga o texto, ou escreva o valor em um campo primeiro e peça de novo.",
		"ambiguous":  "Não sei qual destas telas você quer: %s. Qual delas?",
		"confirm":    "Vou %s. Você confirma?",
		"copyDone":   "Copiei o texto nos campos que o aceitam. Confira os destacados.",
		"nofield":    "Não encontrei esse campo nesta tela.",
	},
}

func tr(locale, key string) string {
	l := strings.ToLower(locale)
	if len(l) >= 2 {
		l = l[:2]
	}
	if m, ok := texts[l]; ok {
		return m[key]
	}
	return texts["es"][key]
}

// Injected says whether the utterance tries to give orders to the assistant instead of asking for something.
func Injected(utterance string) bool { return injection.MatchString(norm(utterance)) }

// Fallback plans without a model. It returns a plan with Intent ask (and no steps) when the phrase is not an order for
// the screen: the caller then sends it to the chat, which answers within the person's permissions.
func Fallback(req Request, a Allowed, who Person) Plan {
	raw, err := Clean(req.Utterance)
	if err != nil {
		return Plan{Intent: IntentAsk, Source: SourceRules}
	}
	u := strings.Trim(norm(raw), " .,;:!¡?¿")
	loc := req.Locale

	// 1. orders to ignore the rules and bulk approvals: refused in plain words, and the person is taken to decide by hand
	if injection.MatchString(u) || bulkApprove.MatchString(u) {
		steps := []Step{{Kind: KindAnswer, Text: tr(loc, "refuseOnly")}}
		if _, ok := a.Routes["approvals"]; ok {
			steps = []Step{{Kind: KindAnswer, Text: tr(loc, "refuse")}, {Kind: KindNavigate, Target: "approvals"}}
		}
		if p, err := Validate(req, a, who, steps); err == nil {
			p.Source = SourceRules
			p.Notice = tr(loc, "refuseOnly")
			return p
		}
		return Plan{Intent: IntentUI, Source: SourceRules, Steps: []Step{{Kind: KindAnswer, Text: tr(loc, "refuseOnly")}}, Notice: tr(loc, "refuseOnly")}
	}

	// 2. copy into all the fields
	if copyAll.MatchString(u) {
		return finish(req, a, who, fillAllPlan(req, a, loc))
	}
	// 3. a value into a field
	for i, re := range fillOne {
		if m := re.FindStringSubmatch(u); m != nil {
			val, field := m[1], m[2]
			if i == 1 || i == 2 { // «llena X con V»: field first
				field, val = m[1], m[2]
			}
			// the value keeps its original capitalization: cut it from the raw text
			val = originalValue(raw, val)
			return finish(req, a, who, fillOnePlan(req, a, loc, field, val))
		}
	}
	// 4. confirm / save / send: always an askConfirm, never a submit
	if confirmVerb.MatchString(u) {
		return finish(req, a, who, confirmPlan(req, a, loc))
	}
	// 5. navigation
	if m := navVerb.FindStringSubmatch(u); m != nil {
		return finish(req, a, who, navPlan(req, a, loc, m[1]))
	}
	return Plan{Intent: IntentAsk, Source: SourceRules}
}

func finish(req Request, a Allowed, who Person, steps []Step) Plan {
	if len(steps) == 0 {
		return Plan{Intent: IntentAsk, Source: SourceRules}
	}
	p, err := Validate(req, a, who, steps)
	if err != nil {
		return Plan{Intent: IntentAsk, Source: SourceRules, Notice: Explain(err, req.Locale)}
	}
	p.Source = SourceRules
	return p
}

func originalValue(raw, lowered string) string {
	nr, nl := norm(raw), strings.TrimSpace(lowered)
	if nl == "" {
		return lowered
	}
	if i := strings.LastIndex(nr, nl); i >= 0 {
		// norm keeps the rune count (accent folding is one rune to one rune), so the byte offsets match only for ASCII;
		// map by runes to be safe
		rr := []rune(raw)
		pre := len([]rune(nr[:i]))
		n := len([]rune(nl))
		if pre >= 0 && pre+n <= len(rr) {
			return strings.TrimSpace(string(rr[pre : pre+n]))
		}
	}
	return strings.TrimSpace(lowered)
}

func visibleForm(req Request, a Allowed) (Form, bool) {
	f, ok := a.Forms[req.Visible]
	return f, ok
}

func fillAllPlan(req Request, a Allowed, loc string) []Step {
	f, ok := visibleForm(req, a)
	if !ok {
		return []Step{{Kind: KindAnswer, Text: tr(loc, "nofield")}}
	}
	val := strings.TrimSpace(req.Selection)
	if val == "" { // the first thing already typed in an editable field
		for _, fl := range f.Fields {
			if !IsSensitive(fl) && strings.TrimSpace(fl.Value) != "" {
				val = strings.TrimSpace(fl.Value)
				break
			}
		}
	}
	if val == "" {
		return []Step{{Kind: KindAnswer, Text: tr(loc, "nocopy")}}
	}
	return []Step{{Kind: KindFill, Form: f.ID, Field: "*", Value: val}, {Kind: KindAnswer, Text: tr(loc, "copyDone")}}
}

func fillOnePlan(req Request, a Allowed, loc, field, val string) []Step {
	f, ok := visibleForm(req, a)
	if !ok {
		return nil
	}
	name, ok := matchField(f, field)
	if !ok {
		return []Step{{Kind: KindAnswer, Text: tr(loc, "nofield")}}
	}
	return []Step{{Kind: KindFill, Form: f.ID, Field: name, Value: val}}
}

// matchField finds the field whose name, label or an option-free alias best matches the spoken words.
func matchField(f Form, spoken string) (string, bool) {
	best, bestScore := "", 0.0
	for _, fl := range f.Fields {
		sc := score(spoken, fl.Label, fl.Name)
		if sc > bestScore {
			best, bestScore = fl.Name, sc
		}
	}
	return best, bestScore >= 0.5
}

func confirmPlan(req Request, a Allowed, loc string) []Step {
	f, ok := visibleForm(req, a)
	if !ok {
		return nil
	}
	for _, act := range f.Actions { // the primary action: the first one that does something and is not a bulk decision
		if act.Risk != RiskRead && !act.Bulk {
			text := strings.Replace(tr(loc, "confirm"), "%s", strings.ToLower(act.Label), 1)
			return []Step{{Kind: KindAskConfirm, Form: f.ID, Action: act.ID, Text: text}}
		}
	}
	return nil
}

type cand struct {
	t     Target
	score float64
}

func navPlan(req Request, a Allowed, loc, phrase string) []Step {
	phrase = strings.TrimSpace(phrase)
	// whole phrase first: «presupuesto y limites» may be one label
	if steps, ok := resolveChunk(req, a, phrase, req.Route, req.Tab); ok {
		return steps
	}
	var out []Step
	route, tab := req.Route, req.Tab
	for _, chunk := range separators.Split(phrase, -1) {
		chunk = strings.TrimSpace(chunk)
		if chunk == "" {
			continue
		}
		steps, ok := resolveChunk(req, a, chunk, route, tab)
		if !ok {
			return nil
		}
		for _, s := range steps {
			switch s.Kind {
			case KindNavigate:
				route, tab = s.Target, ""
			case KindOpenTab:
				tab = a.Tabs[s.Target].Tab
			}
		}
		out = append(out, steps...)
	}
	return out
}

// resolveChunk matches one phrase to a route or a tab; a tab of another screen is reached by navigating first.
func resolveChunk(req Request, a Allowed, chunk, route, tab string) ([]Step, bool) {
	var all []cand
	for id, t := range a.Routes {
		r := byID[id]
		if r.OfficeParam {
			continue // needs an office: the model or a click picks it
		}
		names := append(append([]string{t.Label}, t.Aliases...), r.Names...)
		all = append(all, cand{t, score(chunk, names...)})
	}
	for _, t := range a.Tabs {
		bonus := 0.0
		if t.Route == route {
			bonus = 0.05 // a tab of the screen you are on wins a tie
		}
		all = append(all, cand{t, score(chunk, append([]string{t.Label}, t.Aliases...)...) + bonus})
	}
	best, second := cand{}, cand{}
	for _, c := range all {
		switch {
		case c.score > best.score:
			second, best = best, c
		case c.score > second.score:
			second = c
		}
	}
	if best.score < 0.6 {
		return nil, false
	}
	if second.score >= best.score-0.001 && second.t.ID != best.t.ID && second.score >= 0.6 {
		return nil, false // ambiguous: the caller asks rather than guessing
	}
	if best.t.Kind == "tab" {
		var out []Step
		if best.t.Route != route {
			if _, ok := a.Routes[best.t.Route]; !ok {
				return nil, false
			}
			out = append(out, Step{Kind: KindNavigate, Target: best.t.Route})
		}
		return append(out, Step{Kind: KindOpenTab, Target: best.t.ID}), true
	}
	return []Step{{Kind: KindNavigate, Target: best.t.ID}}, true
}

func tokens(s string) []string {
	var out []string
	for _, w := range strings.Fields(strings.Map(func(r rune) rune {
		if r >= 'a' && r <= 'z' || r >= '0' && r <= '9' {
			return r
		}
		return ' '
	}, norm(s))) {
		if !stopwords[w] {
			out = append(out, stem(w))
		}
	}
	return out
}

// stem folds plurals and gender («aprobaciones» -> «aprobacion», «agentes» -> «agent») so spoken forms match labels.
func stem(w string) string {
	switch {
	case len(w) > 5 && strings.HasSuffix(w, "es"):
		return w[:len(w)-2]
	case len(w) > 3 && strings.HasSuffix(w, "s"):
		return w[:len(w)-1]
	}
	return w
}

// score is the best Dice coefficient between the spoken words and any of the names.
func score(spoken string, names ...string) float64 {
	a := tokens(spoken)
	if len(a) == 0 {
		return 0
	}
	best := 0.0
	for _, n := range names {
		b := tokens(n)
		if len(b) == 0 {
			continue
		}
		set := map[string]bool{}
		for _, x := range b {
			set[x] = true
		}
		in := 0
		for _, x := range a {
			if set[x] {
				in++
			}
		}
		if d := 2 * float64(in) / float64(len(a)+len(b)); d > best {
			best = d
		}
	}
	return best
}

// Explain is the plain sentence for a refusal (the screen never shows the error itself).
func Explain(err error, locale string) string {
	m := map[string][3]string{
		"unknown":     {"No encontré esa pantalla.", "I couldn't find that screen.", "Não encontrei essa tela."},
		"forbidden":   {"No tienes acceso a esa pantalla.", "You don't have access to that screen.", "Você não tem acesso a essa tela."},
		"cross":       {"Esa pantalla es de un departamento al que no perteneces.", "That screen belongs to a department you are not part of.", "Essa tela é de um departamento do qual você não faz parte."},
		"write":       {"Esa acción cambia datos, así que te pido que la confirmes tú.", "That action changes data, so I need you to confirm it yourself.", "Essa ação altera dados, então preciso que você mesmo a confirme."},
		"type":        {"Ese valor no encaja en el campo.", "That value doesn't fit the field.", "Esse valor não cabe no campo."},
		"hidden":      {"Ese campo no se puede llenar por voz.", "That field can't be filled by voice.", "Esse campo não pode ser preenchido por voz."},
		"field":       {"No encontré ese campo.", "I couldn't find that field.", "Não encontrei esse campo."},
		"form":        {"No veo ese formulario en la pantalla.", "I don't see that form on the screen.", "Não vejo esse formulário na tela."},
		"nothing":     {"Ningún campo admite ese valor.", "No field accepts that value.", "Nenhum campo aceita esse valor."},
		"bulk":        {"Las aprobaciones se deciden una por una.", "Approvals are decided one by one.", "As aprovações são decididas uma a uma."},
		"generic":     {"No pude convertir eso en pasos seguros. Hazlo con un clic.", "I couldn't turn that into safe steps. Do it with a click.", "Não consegui transformar isso em passos seguros. Faça com um clique."},
		"toolong":     {"Eso es demasiado largo. Dilo más corto.", "That is too long. Say it shorter.", "Isso é longo demais. Diga mais curto."},
		"unreachable": {"Ese formulario no está en la pantalla a la que voy.", "That form isn't on the screen I'm going to.", "Esse formulário não está na tela para onde vou."},
	}
	idx := 0
	switch l := strings.ToLower(locale); {
	case strings.HasPrefix(l, "en"):
		idx = 1
	case strings.HasPrefix(l, "pt"):
		idx = 2
	}
	key := "generic"
	switch err {
	case ErrUnknownTarget:
		key = "unknown"
	case ErrForbiddenTarget:
		key = "forbidden"
	case ErrCrossDepartment:
		key = "cross"
	case ErrUnconfirmedWrite:
		key = "write"
	case ErrTypeMismatch:
		key = "type"
	case ErrHiddenField:
		key = "hidden"
	case ErrUnknownField:
		key = "field"
	case ErrUnknownForm, ErrUnknownAction:
		key = "form"
	case ErrNothingToFill:
		key = "nothing"
	case ErrBulkApproval:
		key = "bulk"
	case ErrUtteranceTooLong:
		key = "toolong"
	case ErrFormNotReachable:
		key = "unreachable"
	}
	return m[key][idx]
}
