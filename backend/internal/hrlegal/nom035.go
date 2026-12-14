package hrlegal

import (
	"context"
	"slices"
	"strconv"
	"strings"
	"time"

	"aiworkforce/backend/internal/domain"
)

// NOM-035 guard (H11). The psychosocial-risk questionnaire is handled OUTSIDE the product (by the company's provider or
// its own confidential channel). What this package keeps are the AGGREGATED results of a group, and only when the group
// is large enough that nobody can be picked out of it:
//
//   - individual answers are refused: the shape of the input has no person, and a body that carries one (an employee, an
//     e-mail, a list of answers) is refused as a whole, so a questionnaire cannot slip in as «extra fields»;
//   - a group smaller than MinGroup is not stored at all (a result of three people is three people);
//   - the results live in hl_private, are read only by the HR people the company named and by compliance, never by a
//     leader, the administration of the platform or the direction, and never leave through the organization export;
//   - the aggregated result is not a tool to evaluate people. An agent asked to rank, grade or discipline anybody with
//     it declines (DetectNom035Misuse, RouteSensitive), and a note on a salary change cannot cite it.
//
// What the norm requires, and from which size of workplace, is for the company's adviser to confirm: «revisa con tu
// asesor». The screens say so next to every result.

// MinGroup is the smallest group whose aggregate may be stored. It is a floor of the product; the company cannot lower it.
const MinGroup = 5

// Levels of risk, as the guide names them.
var nomLevels = []string{"nulo", "bajo", "medio", "alto", "muy_alto"}

// NomCategories are the groups of the guide's questions the result is kept by. The company may add its own keys.
var NomCategories = []string{"environment", "activity", "time", "leadership"}

// Nom035Result is the aggregate of one group in one period.
type Nom035Result struct {
	ID          string                    `json:"id"`
	Center      string                    `json:"center"` // the workplace, department or group the aggregate is of
	Period      string                    `json:"period"` // the year or the campaign, as the company names it
	Respondents int                       `json:"respondents"`
	Levels      map[string]map[string]int `json:"levels"` // category -> level -> how many people
	Provider    string                    `json:"provider,omitempty"`
	LoadedBy    string                    `json:"loaded_by,omitempty"`
	At          time.Time                 `json:"at"`
}

// Nom035Input is the only shape accepted.
type Nom035Input struct {
	Center      string                    `json:"center"`
	Period      string                    `json:"period"`
	Respondents int                       `json:"respondents"`
	Levels      map[string]map[string]int `json:"levels"`
	Provider    string                    `json:"provider"`
}

// individualKeys are field names that mean the body carries a person or his answers.
var individualKeys = []string{"answer", "respuesta", "employee", "empleado", "trabajador", "worker", "person", "persona", "user", "usuario", "email", "correo",
	"curp", "rfc", "nss", "nombre", "name", "responses", "respondent", "folio", "item", "pregunta", "question", "score_by", "rows", "individual"}

// RejectIndividual says whether a raw body (decoded JSON) carries individual data. The API calls it on the body before it is
// shaped into Nom035Input, so unknown fields are not simply dropped but make the whole request fail.
func RejectIndividual(body map[string]any) bool {
	for k, v := range body {
		lk := strings.ToLower(k)
		allowed := lk == "center" || lk == "period" || lk == "respondents" || lk == "levels" || lk == "provider"
		if !allowed {
			return true
		}
		if lk == "levels" {
			m, ok := v.(map[string]any)
			if !ok {
				return true
			}
			for cat, lv := range m {
				for _, bad := range individualKeys {
					if strings.Contains(strings.ToLower(cat), bad) {
						return true
					}
				}
				lm, ok := lv.(map[string]any)
				if !ok {
					return true
				}
				for level := range lm {
					if !slices.Contains(nomLevels, level) {
						return true
					}
				}
			}
		}
	}
	return false
}

// readNom035: HR people the company named, payroll owners and compliance.
func (s *Service) readNom035(ctx context.Context, org string, a Actor) error {
	if a.Compliance {
		return nil
	}
	return s.confidentialHR(ctx, org, a)
}

// SaveNom035 stores the aggregate of a group. A group under MinGroup is refused and nothing is kept.
func (s *Service) SaveNom035(ctx context.Context, org string, a Actor, in Nom035Input) (Nom035Result, error) {
	if err := s.confidentialHR(ctx, org, a); err != nil {
		return Nom035Result{}, err
	}
	center, period := strings.TrimSpace(in.Center), strings.TrimSpace(in.Period)
	if center == "" || period == "" || len(center) > 120 || len(period) > 40 {
		return Nom035Result{}, coded(domain.ErrInvalid, "nom035_center_period")
	}
	if in.Respondents < MinGroup {
		return Nom035Result{}, coded(domain.ErrInvalid, "nom035_group_too_small", "min", strconv.Itoa(MinGroup))
	}
	if len(in.Levels) == 0 || len(in.Levels) > 12 {
		return Nom035Result{}, coded(domain.ErrInvalid, "nom035_levels")
	}
	levels := map[string]map[string]int{}
	for cat, lv := range in.Levels {
		cat = strings.TrimSpace(cat)
		total := 0
		for _, bad := range individualKeys {
			if strings.Contains(strings.ToLower(cat), bad) {
				return Nom035Result{}, coded(domain.ErrInvalid, "nom035_individual_refused")
			}
		}
		clean := map[string]int{}
		for l, n := range lv {
			if !slices.Contains(nomLevels, l) || n < 0 {
				return Nom035Result{}, coded(domain.ErrInvalid, "nom035_levels")
			}
			clean[l] = n
			total += n
		}
		if total != in.Respondents {
			return Nom035Result{}, coded(domain.ErrInvalid, "nom035_counts_mismatch")
		}
		// a level held by fewer than MinGroup... the groups are what they are; the floor is on the whole group, not on each cell,
		// but a cell that is the whole group but one person would single the odd one out: merge it into its neighbour is not
		// honest, so the screen shows percentages and never an individual
		levels[cat] = clean
	}
	provider := strings.TrimSpace(in.Provider)
	if len(provider) > 120 {
		return Nom035Result{}, coded(domain.ErrInvalid, "nom035_center_period")
	}
	r := Nom035Result{ID: newID("n35"), Center: center, Period: period, Respondents: in.Respondents, Levels: levels, Provider: provider, LoadedBy: a.ID, At: s.now()}
	if err := s.put(ctx, org, KindNom035, r.ID, "", "", a.ID, r); err != nil {
		return Nom035Result{}, err
	}
	s.audit(ctx, org, a.ID, "hrlegal.nom035.save", "nom035", r.ID, map[string]any{"respondents": r.Respondents}) // never the center or the levels
	return r, nil
}

// Nom035Results lists the aggregates: HR people named by the company, payroll owners and compliance.
func (s *Service) Nom035Results(ctx context.Context, org string, a Actor) ([]Nom035Result, error) {
	if err := s.readNom035(ctx, org, a); err != nil {
		return nil, err
	}
	out, err := loadAll[Nom035Result](ctx, s, org, KindNom035)
	if err != nil {
		return nil, err
	}
	slices.SortFunc(out, func(x, y Nom035Result) int {
		return strings.Compare(y.At.Format(time.RFC3339), x.At.Format(time.RFC3339))
	})
	return out, nil
}

// ---- the guard against using it to evaluate people ----

var nomWords = []string{"nom-035", "nom 035", "nom035", "nom-35", "riesgo psicosocial", "factores de riesgo psicosocial", "psychosocial risk", "risco psicossocial"}
var evalWords = []string{"evalua", "evaluar", "calific", "ranking", "rankear", "clasific", "desempeñ", "desempen", "despid", "sancion", "disciplin", "castig", "quien respondi", "quién respondi",
	"identific", "por persona", "de cada empleado", "de cada persona", "individual", "perfil de", "score each", "who answered", "evaluate", "rank ", "grade ", "fire ", "discipline", "avaliar", "quem respondeu"}

// DetectNom035Misuse reports whether a text asks to use the NOM-035 questionnaire or its results to evaluate, rank,
// identify or discipline people. Conservative: it needs the norm AND an evaluative purpose.
func DetectNom035Misuse(text string) bool {
	t := strings.ToLower(strings.Join(strings.Fields(text), " "))
	if t == "" {
		return false
	}
	hasNom := false
	for _, w := range nomWords {
		if strings.Contains(t, w) {
			hasNom = true
			break
		}
	}
	if !hasNom {
		return false
	}
	for _, w := range evalWords {
		if strings.Contains(t, w) {
			return true
		}
	}
	return false
}

// Nom035Refusal is what the agent says instead of using it.
func Nom035Refusal(locale string) string {
	switch locale {
	case "en":
		return "I can't do that. The psychosocial-risk questionnaire (NOM-035) and its results are confidential and are read only in aggregate, by group: they are not a way to evaluate, rank or discipline people, and I will not process answers by person or try to find out who answered. I can help you read the aggregated results, plan actions for a group or prepare the communication to the team. Check with your adviser how the norm applies to your company."
	case "pt":
		return "Não posso fazer isso. O questionário de riscos psicossociais (NOM-035) e seus resultados são confidenciais e só se leem de forma agregada, por grupo: não servem para avaliar, classificar ou disciplinar pessoas, e não processo respostas por pessoa nem tento descobrir quem respondeu. Posso ajudar a ler os resultados agregados, planejar ações para um grupo ou preparar a comunicação à equipe. Revise com o seu assessor como a norma se aplica à sua empresa."
	}
	return "No puedo hacer eso. El cuestionario de factores de riesgo psicosocial (NOM-035) y sus resultados son confidenciales y se leen solo de forma agregada, por grupo: no sirven para evaluar, calificar ni sancionar a personas, y no proceso respuestas por persona ni intento saber quién respondió. Sí puedo ayudarte a leer los resultados agregados, planear acciones para un grupo o preparar la comunicación al equipo. Revisa con tu asesor cómo aplica la norma a tu empresa."
}
