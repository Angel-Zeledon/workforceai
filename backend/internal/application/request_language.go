package application

import (
	"strings"
	"unicode"
)

var (
	enWords = wordSet("the a an and to of for in on with is are be this that you your please write create make send what how can could would should who just their our we it i need needs want my from by at as or if have has do not will review check")
	ptWords = wordSet("o a os as um uma e de do da dos das para por em no na nos nas com é são que por favor escreva crie faça envie manda mande qual como pode você vocês seu sua seus suas nosso nossa ao se me meu minha meus minhas preciso quero tenho mas mais há muito já revisar revise não uma pro pra")
	esWords = wordSet("el la los las un una y de del para por en con es son que por favor escribe crea haz envía envia qué cómo como puedes quién su sus nuestro nuestra al lo se me mi mis necesito quiero tengo pero más hay muy ya revisar revisa")
)

func wordSet(s string) map[string]bool {
	m := map[string]bool{}
	for _, w := range strings.Fields(s) {
		m[w] = true
	}
	return m
}

// requestLanguage tells whether a request is clearly written in English, Spanish or Portuguese ("" when unsure): enough words and
// one language clearly ahead. QA 2026-11-30: "Write a short thank-you note..." came back in Spanish because the
// organization works in Spanish.
func requestLanguage(text string) string {
	words := strings.FieldsFunc(strings.ToLower(text), func(r rune) bool { return !unicode.IsLetter(r) })
	if len(words) < 5 {
		return ""
	}
	en, es, pt, ptOnly := 0, 0, 0, 0
	for _, w := range words {
		if enWords[w] {
			en++
		}
		if esWords[w] {
			es++
		}
		if ptWords[w] {
			pt++
			if !esWords[w] && !enWords[w] {
				ptOnly++
			}
		}
	}
	// The rest of the words Portuguese and Spanish share ("de", "para", "com"...) say little: Portuguese needs words of its
	// own ("você", "não", "preciso", "faça") and Spanish needs its own too (the lists below keep them apart).
	switch {
	case en >= 3 && en >= 2*es+2 && en >= 2*ptOnly+2:
		return "en"
	case ptOnly >= 3 && ptOnly >= es && ptOnly >= en:
		return "pt"
	case es >= 3 && es >= 2*en+2 && es > ptOnly:
		return "es"
	}
	return ""
}

// withRequestLanguage makes a request whose language clearly differs from the organization's work in that language
// (plan, tasks and report); everything else stays as configured.
func withRequestLanguage(st RunStyle, text string) RunStyle {
	org := ApprovalLocale(st.Locale)
	if lang := requestLanguage(text); lang != "" && lang != org {
		st.Locale = lang
	}
	return st
}
