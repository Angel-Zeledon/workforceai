package cases

import (
	"context"
	"math"
	"sort"
	"time"

	"github.com/google/uuid"

	"aiworkforce/backend/internal/sdoc"
)

// CSAT and NPS closed in a loop (C19): the survey is asked when a case is solved, the answer is recorded, and a detractor
// (NPS 0 to 6, CSAT 1 or 2) becomes a follow-up with an owner and a deadline in business days.

const (
	KindSurvey   = "case_survey"
	DetractorDue = 2 // business days to call a detractor back
)

// Survey kinds.
const (
	CSAT = "csat" // 1..5
	NPS  = "nps"  // 0..10
)

// Survey is one asked (and maybe answered) survey of a case.
type Survey struct {
	ID         string     `json:"id"`
	CaseID     string     `json:"case_id"`
	OfficeID   string     `json:"office_id"`
	Number     string     `json:"number"`
	Kind       string     `json:"kind"`
	Score      *int       `json:"score,omitempty"`
	Comment    string     `json:"comment,omitempty"`
	AskedAt    time.Time  `json:"asked_at"`
	AnsweredAt *time.Time `json:"answered_at,omitempty"`
	Detractor  bool       `json:"detractor"`
	// Follow-up of a detractor.
	OwnerID    string     `json:"owner_id,omitempty"`
	DueAt      *time.Time `json:"due_at,omitempty"`
	ClosedAt   *time.Time `json:"closed_at,omitempty"`
	Note       string     `json:"note,omitempty"`
}

// Ask creates the survey of a solved case (once per kind).
func (s *Service) Ask(ctx context.Context, org, office, caseID, kind string) (Survey, error) {
	c, err := s.Get(ctx, org, office, caseID)
	if err != nil {
		return Survey{}, err
	}
	if c.Status != Solved && c.Status != Closed {
		return Survey{}, sdoc.Conflict("survey_not_solved", "La encuesta se envía cuando el caso está resuelto.")
	}
	if kind != CSAT && kind != NPS {
		return Survey{}, sdoc.Invalid("survey_kind", "La encuesta es CSAT o NPS.")
	}
	all, _ := sdoc.ListJSON[Survey](ctx, s.Store, org, KindSurvey)
	for _, x := range all {
		if x.CaseID == caseID && x.Kind == kind {
			return x, nil
		}
	}
	sv := Survey{ID: uuid.NewString(), CaseID: caseID, OfficeID: office, Number: c.Number, Kind: kind, AskedAt: s.now()}
	return sv, sdoc.PutJSON(ctx, s.Store, org, KindSurvey, sv.ID, office, sv, sv.AskedAt)
}

// Answer records the customer's score. A detractor is assigned to the case owner (or the department's leader when the
// case has none: leaderID) with a deadline of two business days.
func (s *Service) Answer(ctx context.Context, org, office, surveyID string, score int, comment, leaderID string) (Survey, error) {
	sv, err := sdoc.GetJSON[Survey](ctx, s.Store, org, KindSurvey, surveyID)
	if err != nil || sv.OfficeID != office {
		return Survey{}, sdoc.NotFound("Esa encuesta")
	}
	if sv.AnsweredAt != nil {
		return sv, sdoc.Conflict("survey_answered", "Esta encuesta ya se contestó.")
	}
	lo, hi := 1, 5
	if sv.Kind == NPS {
		lo, hi = 0, 10
	}
	if score < lo || score > hi {
		return sv, sdoc.Invalid("survey_score", "La calificación está fuera de rango.")
	}
	now := s.now()
	sv.Score, sv.Comment, sv.AnsweredAt = &score, comment, &now
	sv.Detractor = sv.Kind == NPS && score <= 6 || sv.Kind == CSAT && score <= 2
	if sv.Detractor {
		sv.OwnerID = leaderID
		if c, err := s.Get(ctx, org, office, sv.CaseID); err == nil && c.OwnerID != "" {
			sv.OwnerID = c.OwnerID
		}
		due := s.CalendarOf(ctx, org, office, s.PolicyOf(ctx, org, office).CalendarID).AddBusinessDays(now, DetractorDue)
		sv.DueAt = &due
	}
	if err := sdoc.PutJSON(ctx, s.Store, org, KindSurvey, sv.ID, office, sv, now); err != nil {
		return sv, err
	}
	if sv.Detractor && s.Notify != nil {
		if c, err := s.Get(ctx, org, office, sv.CaseID); err == nil {
			s.Notify(ctx, org, office, "detractor", c)
		}
	}
	return sv, nil
}

// CloseFollowUp records that the detractor was contacted.
func (s *Service) CloseFollowUp(ctx context.Context, org, office, surveyID, actor, note string) (Survey, error) {
	sv, err := sdoc.GetJSON[Survey](ctx, s.Store, org, KindSurvey, surveyID)
	if err != nil || sv.OfficeID != office || !sv.Detractor {
		return Survey{}, sdoc.NotFound("Ese seguimiento")
	}
	if note == "" {
		return sv, sdoc.Invalid("survey_note", "Anota qué se habló con el cliente.")
	}
	now := s.now()
	sv.ClosedAt, sv.Note = &now, note
	s.audit(ctx, org, actor, "case.detractor_closed", sv.CaseID, nil)
	return sv, sdoc.PutJSON(ctx, s.Store, org, KindSurvey, sv.ID, office, sv, now)
}

// Detractors lists the follow-ups of a department, open ones first, then by deadline.
func (s *Service) Detractors(ctx context.Context, org, office string) ([]Survey, error) {
	all, err := sdoc.ListJSON[Survey](ctx, s.Store, org, KindSurvey)
	if err != nil {
		return nil, err
	}
	var out []Survey
	for _, x := range all {
		if x.OfficeID == office && x.Detractor {
			out = append(out, x)
		}
	}
	sort.SliceStable(out, func(i, j int) bool {
		if (out[i].ClosedAt == nil) != (out[j].ClosedAt == nil) {
			return out[i].ClosedAt == nil
		}
		if out[i].DueAt != nil && out[j].DueAt != nil {
			return out[i].DueAt.Before(*out[j].DueAt)
		}
		return false
	})
	return out, nil
}

// Scores are the figures of a department. With fewer than MinAnswers the percentages are not shown (a score of three
// answers is noise).
type Scores struct {
	Answers          int      `json:"answers"`
	CSATAvg          *float64 `json:"csat_avg,omitempty"`
	NPS              *int     `json:"nps,omitempty"`
	OpenDetractors   int      `json:"open_detractors"`
	LateDetractors   int      `json:"late_detractors"`
}

const MinAnswers = 5

func (s *Service) Scores(ctx context.Context, org, office string) (Scores, error) {
	all, err := sdoc.ListJSON[Survey](ctx, s.Store, org, KindSurvey)
	if err != nil {
		return Scores{}, err
	}
	var sc Scores
	var csatSum, csatN, promo, detr, npsN int
	now := s.now()
	for _, x := range all {
		if x.OfficeID != office || x.Score == nil {
			continue
		}
		sc.Answers++
		switch x.Kind {
		case CSAT:
			csatSum += *x.Score
			csatN++
		case NPS:
			npsN++
			if *x.Score >= 9 {
				promo++
			} else if *x.Score <= 6 {
				detr++
			}
		}
		if x.Detractor && x.ClosedAt == nil {
			sc.OpenDetractors++
			if x.DueAt != nil && now.After(*x.DueAt) {
				sc.LateDetractors++
			}
		}
	}
	if csatN >= MinAnswers {
		v := math.Round(float64(csatSum)/float64(csatN)*100) / 100
		sc.CSATAvg = &v
	}
	if npsN >= MinAnswers {
		v := int(math.Round(float64(promo-detr) / float64(npsN) * 100))
		sc.NPS = &v
	}
	return sc, nil
}
