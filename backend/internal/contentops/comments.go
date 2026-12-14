package contentops

import (
	"strings"

	"aiworkforce/backend/internal/bizrec"
)

// Comment categories and escalations (C18).
const (
	CatComplaint = "queja"
	CatQuestion  = "duda"
	CatPraise    = "elogio"
	CatLegal     = "riesgo_legal"
	CatCrisis    = "crisis"
	CatSpam      = "spam"
	CatOther     = "otro"

	EscLegal     = "legal"
	EscSpokesman = "vocero"
	EscNone      = ""
)

// CommentVerdict is the classification of one comment or mention.
type CommentVerdict struct {
	Text     string   `json:"text"`
	Category string   `json:"category"`
	Escalate string   `json:"escalate,omitempty"` // legal | vocero
	Reasons  []string `json:"reasons,omitempty"`  // the words that decided it
	Reply    bool     `json:"may_reply"`          // a suggested reply may be drafted (never for legal/crisis)
}

var (
	legalWords     = []string{"demanda", "demandar", "abogado", "profeco", "denuncia", "denunciar", "fraude", "estafa", "publicidad enganosa", "falsa publicidad", "datos personales", "privacidad", "me hackearon", "filtraron", "amenaza", "chantaje", "lawsuit", "sue ", "lawyer", "scam", "fraud", "false advertising", "data breach", "gdpr", "arco", "incumplimiento", "plagio", "derechos de autor", "copyright"}
	crisisWords    = []string{"boicot", "boycott", "viral", "periodista", "prensa", "medios de comunicacion", "entrevista", "intoxic", "envenen", "murio", "fallecio", "hospital", "lesion", "retiren", "recall", "racista", "discriminacion", "acoso", "abuso", "explotacion", "trabajo infantil", "escandalo", "journalist", "press", "poisoned", "died", "injured", "racist", "harassment"}
	spokesWords    = []string{"periodista", "prensa", "medios", "entrevista", "declaracion", "postura oficial", "comunicado", "journalist", "press", "interview", "statement"}
	complaintWords = []string{"queja", "reclamo", "mal servicio", "pesimo", "terrible", "horrible", "nunca llego", "no funciona", "no me responden", "decepcion", "devuelvan", "reembolso", "cobro", "me cobraron", "estafaron", "worst", "refund", "not working", "disappointed", "never arrived"}
	praiseWords    = []string{"gracias", "excelente", "felicidades", "me encanta", "recomiendo", "gran servicio", "increible", "thank", "great", "love it", "recommend", "amazing"}
	spamWords      = []string{"gana dinero", "click aqui", "sigueme", "promocion exclusiva", "bitcoin", "crypto", "casino", "http://bit.ly", "dm para", "work from home"}
)

// ClassifyComment sorts one comment: legal risk and crisis are escalated and never answered automatically.
func ClassifyComment(text string) CommentVerdict {
	f := " " + bizrec.Fold(text) + " "
	v := CommentVerdict{Text: strings.TrimSpace(text), Category: CatOther}
	hits := func(words []string) []string {
		var h []string
		for _, w := range words {
			if strings.Contains(f, w) {
				h = append(h, strings.TrimSpace(w))
			}
		}
		return h
	}
	switch {
	case len(hits(legalWords)) > 0:
		v.Category, v.Escalate, v.Reasons = CatLegal, EscLegal, hits(legalWords)
	case len(hits(crisisWords)) > 0:
		v.Category, v.Escalate, v.Reasons = CatCrisis, EscSpokesman, hits(crisisWords)
	case len(hits(spamWords)) > 0:
		v.Category, v.Reasons = CatSpam, hits(spamWords)
	case len(hits(complaintWords)) > 0:
		v.Category, v.Reasons = CatComplaint, hits(complaintWords)
	case len(hits(praiseWords)) > 0:
		v.Category, v.Reasons = CatPraise, hits(praiseWords)
	case strings.Contains(text, "?") || strings.Contains(f, " como ") || strings.Contains(f, " cuando ") || strings.Contains(f, " donde ") || strings.Contains(f, " how "):
		v.Category = CatQuestion
	}
	if v.Category == CatLegal && len(hits(spokesWords)) > 0 {
		v.Escalate = EscLegal // the press asking about a legal matter: Legal first, then the spokesperson
	}
	v.Reply = v.Escalate == EscNone && v.Category != CatSpam
	return v
}

// CommentsReport is the classification of a batch with the escalations first.
type CommentsReport struct {
	Verdicts    []CommentVerdict `json:"verdicts"`
	Counts      map[string]int   `json:"counts"`
	ToLegal     int              `json:"to_legal"`
	ToSpokesman int              `json:"to_spokesperson"`
}

// ClassifyComments classifies up to MaxComments comments, one per line (blank lines are skipped).
func ClassifyComments(texts []string) CommentsReport {
	rep := CommentsReport{Verdicts: []CommentVerdict{}, Counts: map[string]int{}}
	for _, t := range texts {
		if strings.TrimSpace(t) == "" {
			continue
		}
		if len(rep.Verdicts) >= MaxComments {
			break
		}
		v := ClassifyComment(t)
		rep.Counts[v.Category]++
		switch v.Escalate {
		case EscLegal:
			rep.ToLegal++
		case EscSpokesman:
			rep.ToSpokesman++
		}
		rep.Verdicts = append(rep.Verdicts, v)
	}
	// escalations first
	var esc, rest []CommentVerdict
	for _, v := range rep.Verdicts {
		if v.Escalate != EscNone {
			esc = append(esc, v)
		} else {
			rest = append(rest, v)
		}
	}
	rep.Verdicts = append(esc, rest...)
	return rep
}

// MaxComments bounds one batch.
const MaxComments = 200
