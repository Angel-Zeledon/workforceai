package api

import (
	"context"
	"net/http"
	"net/url"
	"strconv"
	"time"

	"aiworkforce/backend/internal/membership"
	"aiworkforce/backend/internal/needsyou"
)

// memberEndedGraceDays is how long an access that already ended still shows up for its sponsor (to bring it back).
const memberEndedGraceDays = 14

// memberEndingDue says whether the access of a sponsored person is worth a «Te necesitan» item at now: it ends in
// membership.NoticeDays days or less, or it ended within the last memberEndedGraceDays. left is the whole days left
// (0 when it ended).
func memberEndingDue(p membership.Profile, now time.Time) (left int, ended, ok bool) {
	if p.EndsAt == nil {
		return 0, false, false
	}
	if p.Ended(now) {
		return 0, true, !p.EndsAt.Before(now.AddDate(0, 0, -memberEndedGraceDays))
	}
	left = p.DaysLeft(now)
	return left, false, left < membership.NoticeDays
}

// nyMemberEnding: the people the viewer answers for whose access ends soon. Only the sponsor sees it: the item says who
// and how long is left, and points to «Personas a mi cargo» where it is extended.
func (s *server) nyMemberEnding(r *http.Request, v nyViewer) needsyou.Source {
	if s.Membership == nil {
		return needsyou.Source{}
	}
	return needsyou.Source{Kind: needsyou.KindMemberEnding, Collect: func(ctx context.Context, _ bool) ([]needsyou.Item, error) {
		org := s.org(r)
		ps, err := s.Membership.SponsoredBy(ctx, org, v.uid)
		if err != nil {
			return nil, err
		}
		lang := s.orgLocaleCode(ctx)
		now := time.Now().UTC()
		var out []needsyou.Item
		for _, p := range ps {
			left, ended, ok := memberEndingDue(p, now)
			if !ok {
				continue
			}
			urgency := needsyou.UrgencyNormal
			if ended || left <= 2 {
				urgency = needsyou.UrgencyHigh
			}
			out = append(out, needsyou.Item{ID: p.UserID, Title: s.personName(ctx, org, p.UserID), Detail: memberEndingText(lang, left, ended), CreatedAt: *p.EndsAt,
				Target: "/personas?tab=acargo&person=" + url.QueryEscape(p.UserID), Urgency: urgency,
				Params: map[string]string{"days_left": strconv.Itoa(left), "kind": p.Kind, "ended": strconv.FormatBool(ended)}})
		}
		return out, nil
	}}
}

func memberEndingText(lang string, left int, ended bool) string {
	if lang == "pt" {
		switch {
		case ended:
			return "O acesso terminou: prorrogue se a pessoa ainda precisar."
		case left <= 0:
			return "O acesso termina hoje: prorrogue ou deixe terminar."
		case left == 1:
			return "O acesso termina em 1 dia: prorrogue ou deixe terminar."
		}
		return "O acesso termina em " + strconv.Itoa(left) + " dias: prorrogue ou deixe terminar."
	}
	if lang == "en" {
		switch {
		case ended:
			return "Their access ended: extend it if they still need it."
		case left <= 0:
			return "Their access ends today: extend it or let it end."
		case left == 1:
			return "Their access ends in 1 day: extend it or let it end."
		}
		return "Their access ends in " + strconv.Itoa(left) + " days: extend it or let it end."
	}
	switch {
	case ended:
		return "Su acceso terminó: amplíalo si todavía lo necesita."
	case left <= 0:
		return "Su acceso termina hoy: amplíalo o déjalo terminar."
	case left == 1:
		return "Su acceso termina en 1 día: amplíalo o déjalo terminar."
	}
	return "Su acceso termina en " + strconv.Itoa(left) + " días: amplíalo o déjalo terminar."
}
