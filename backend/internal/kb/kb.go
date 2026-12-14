// Package kb is the knowledge base of customer service built from what the team already answered (ventas-y-servicio.md,
// C7): a ticket export (Zendesk, Freshdesk, ServiceNow, CSV or JSON) or a list of macros is grouped into PROPOSED
// articles, each citing the tickets it came from. Nothing is used by an agent until the department leader approves it;
// an approved article has a review date and, once past it, stops being used until someone reviews it again. Answers
// cite the article. When no article answers a question it goes to a queue of «questions I could not answer», which is
// where the next article comes from.
package kb

import (
	"context"
	"fmt"
	"regexp"
	"sort"
	"strings"
	"time"
	"unicode"

	"github.com/google/uuid"
	"golang.org/x/text/runes"
	"golang.org/x/text/transform"
	"golang.org/x/text/unicode/norm"

	"aiworkforce/backend/internal/sdoc"
	"aiworkforce/backend/internal/tickets"
)

const (
	KindArticle = "kb_article"
	KindMiss    = "kb_miss"
	// ReviewDays is how long an approved article is used before it must be reviewed again.
	ReviewDays = 180
	MinCluster = 2
)

// Article statuses.
const (
	Proposed  = "proposed"
	Published = "published"
	Rejected  = "rejected"
)

// Article is one answer of the base.
type Article struct {
	ID         string     `json:"id"`
	Code       string     `json:"code"` // KB-0001, what an answer cites
	OfficeID   string     `json:"office_id"`
	Title      string     `json:"title"`
	Question   string     `json:"question"`
	Answer     string     `json:"answer"`
	Sources    []string   `json:"sources"` // ids of the tickets or macros it came from
	Count      int        `json:"count"`   // how many tickets looked like this
	Origin     string     `json:"origin"`  // tickets | macro | miss | person
	Status     string     `json:"status"`
	ProposedAt time.Time  `json:"proposed_at"`
	DecidedBy  string     `json:"decided_by,omitempty"`
	DecidedAt  *time.Time `json:"decided_at,omitempty"`
	ReviewBy   string     `json:"review_by,omitempty"` // day after which it is not used until reviewed
}

// Service holds the rules.
type Service struct {
	Store sdoc.Store
	Now   func() time.Time
	Audit func(ctx context.Context, org, actor, action, id string, d map[string]any)
}

func (s *Service) now() time.Time {
	if s.Now != nil {
		return s.Now().UTC()
	}
	return time.Now().UTC()
}

func (s *Service) audit(ctx context.Context, org, actor, action, id string, d map[string]any) {
	if s.Audit != nil {
		s.Audit(ctx, org, actor, action, id, d)
	}
}

func fold(s string) string {
	t := transform.Chain(norm.NFD, runes.Remove(runes.In(unicode.Mn)), norm.NFC)
	out, _, _ := transform.String(t, strings.ToLower(s))
	return out
}

var stop = map[string]bool{}

func init() {
	for _, w := range strings.Fields(`de la el en y a los las un una unos unas por para con sin que se mi su sus al del lo le es son no si me te nos mas muy como
		pero ya hay ser esta este esto estoy tengo quiero necesito favor hola gracias buen buenos dias tardes the and to of is my i it for a in on re fw rv`) {
		stop[w] = true
	}
}

func tokens(s string) map[string]bool {
	out := map[string]bool{}
	for _, w := range strings.FieldsFunc(fold(s), func(r rune) bool { return !unicode.IsLetter(r) && !unicode.IsDigit(r) }) {
		if len(w) < 3 || stop[w] {
			continue
		}
		if len(w) > 6 { // a crude stem so «facturas» and «factura», «cancelar» and «cancelación» meet
			w = w[:6]
		}
		out[w] = true
	}
	return out
}

func jaccard(a, b map[string]bool) float64 {
	if len(a) == 0 || len(b) == 0 {
		return 0
	}
	in := 0
	for k := range a {
		if b[k] {
			in++
		}
	}
	return float64(in) / float64(len(a)+len(b)-in)
}

var (
	emailRe = regexp.MustCompile(`[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}`)
	phoneRe = regexp.MustCompile(`\+?\d[\d\s().\-]{7,}\d`)
)

// Scrub removes e-mail addresses and phone numbers: an article is for everyone, a ticket is for one person.
func Scrub(s string) string {
	s = emailRe.ReplaceAllString(s, "[correo]")
	return phoneRe.ReplaceAllString(s, "[teléfono]")
}

type cluster struct {
	rows []tickets.Row
	bag  map[string]bool
}

// Propose groups the solved tickets that carry an answer and stores one proposed article per group of MinCluster or more
// (and a macro per article when origin is "macro"). Existing articles are not duplicated: a group whose question looks
// like a published or proposed article is skipped. Returns the new proposals.
func (s *Service) Propose(ctx context.Context, org, office, actor string, rows []tickets.Row) ([]Article, error) {
	existing, err := s.all(ctx, org, office)
	if err != nil {
		return nil, err
	}
	var cs []*cluster
	for _, r := range rows {
		if !r.Resolved() || strings.TrimSpace(r.Resolution) == "" {
			continue
		}
		bag := tokens(r.Subject + " " + r.Category)
		if len(bag) == 0 {
			continue
		}
		placed := false
		for _, c := range cs {
			if jaccard(c.bag, bag) >= 0.5 {
				c.rows = append(c.rows, r)
				for k := range bag {
					c.bag[k] = c.bag[k] || false
				}
				placed = true
				break
			}
		}
		if !placed {
			cs = append(cs, &cluster{rows: []tickets.Row{r}, bag: bag})
		}
	}
	sort.SliceStable(cs, func(i, j int) bool { return len(cs[i].rows) > len(cs[j].rows) })
	now := s.now()
	next := len(existing)
	var out []Article
	for _, c := range cs {
		if len(c.rows) < MinCluster {
			continue
		}
		dup := false
		for _, e := range existing {
			if jaccard(c.bag, tokens(e.Question)) >= 0.6 {
				dup = true
				break
			}
		}
		if dup {
			continue
		}
		best := medoid(c.rows)
		next++
		a := Article{ID: uuid.NewString(), Code: fmt.Sprintf("KB-%04d", next), OfficeID: office, Title: trunc(best.Subject, 100), Question: best.Subject,
			Answer: Scrub(best.Resolution), Count: len(c.rows), Origin: "tickets", Status: Proposed, ProposedAt: now}
		for _, r := range c.rows {
			a.Sources = append(a.Sources, r.ExternalID)
		}
		if err := sdoc.PutJSON(ctx, s.Store, org, KindArticle, a.ID, office, a, now); err != nil {
			return out, err
		}
		out = append(out, a)
	}
	s.audit(ctx, org, actor, "kb.proposed", office, map[string]any{"tickets": len(rows), "articles": len(out)})
	return out, nil
}

// ProposeMacros turns macros (title + text, as exported by the help desk) into proposed articles, one each.
func (s *Service) ProposeMacros(ctx context.Context, org, office, actor string, rows []tickets.Row) ([]Article, error) {
	existing, err := s.all(ctx, org, office)
	if err != nil {
		return nil, err
	}
	now := s.now()
	next := len(existing)
	var out []Article
	for _, r := range rows {
		text := strings.TrimSpace(r.Body)
		if text == "" {
			text = strings.TrimSpace(r.Resolution)
		}
		if r.Subject == "" || text == "" {
			continue
		}
		next++
		a := Article{ID: uuid.NewString(), Code: fmt.Sprintf("KB-%04d", next), OfficeID: office, Title: trunc(r.Subject, 100), Question: r.Subject,
			Answer: Scrub(text), Sources: []string{"macro:" + r.ExternalID}, Count: 1, Origin: "macro", Status: Proposed, ProposedAt: now}
		if err := sdoc.PutJSON(ctx, s.Store, org, KindArticle, a.ID, office, a, now); err != nil {
			return out, err
		}
		out = append(out, a)
	}
	s.audit(ctx, org, actor, "kb.macros_proposed", office, map[string]any{"articles": len(out)})
	return out, nil
}

func medoid(rows []tickets.Row) tickets.Row {
	best, bs := rows[0], -1.0
	for i, a := range rows {
		sum := 0.0
		for j, b := range rows {
			if i != j {
				sum += jaccard(tokens(a.Resolution), tokens(b.Resolution))
			}
		}
		if sum > bs {
			best, bs = a, sum
		}
	}
	return best
}

func trunc(s string, n int) string {
	r := []rune(strings.TrimSpace(s))
	if len(r) > n {
		return string(r[:n])
	}
	return string(r)
}

func (s *Service) all(ctx context.Context, org, office string) ([]Article, error) {
	all, err := sdoc.ListJSON[Article](ctx, s.Store, org, KindArticle)
	if err != nil {
		return nil, err
	}
	var out []Article
	for _, a := range all {
		if a.OfficeID == office {
			out = append(out, a)
		}
	}
	return out, nil
}

// List returns the articles of a department with the status ("" = all).
func (s *Service) List(ctx context.Context, org, office, status string) ([]Article, error) {
	all, err := s.all(ctx, org, office)
	if err != nil {
		return nil, err
	}
	var out []Article
	for _, a := range all {
		if status == "" || a.Status == status {
			out = append(out, a)
		}
	}
	return out, nil
}

// Decide publishes or rejects a proposal (the leader of the department; the API checks who). The leader may correct the
// wording first.
func (s *Service) Decide(ctx context.Context, org, office, id, actor string, approve bool, title, answer string) (Article, error) {
	a, err := sdoc.GetJSON[Article](ctx, s.Store, org, KindArticle, id)
	if err != nil || a.OfficeID != office {
		return Article{}, sdoc.NotFound("Ese artículo")
	}
	if a.Status != Proposed && !(a.Status == Published && !approve) {
		return a, sdoc.Conflict("kb_decided", "Este artículo ya se decidió.")
	}
	now := s.now()
	if t := strings.TrimSpace(title); t != "" {
		a.Title = trunc(t, 120)
	}
	if t := strings.TrimSpace(answer); t != "" {
		a.Answer = Scrub(t)
	}
	a.DecidedBy, a.DecidedAt = actor, &now
	if approve {
		a.Status = Published
		a.ReviewBy = now.AddDate(0, 0, ReviewDays).Format(sdoc.DateLayout)
	} else {
		a.Status = Rejected
	}
	s.audit(ctx, org, actor, "kb."+a.Status, a.ID, map[string]any{"code": a.Code})
	return a, sdoc.PutJSON(ctx, s.Store, org, KindArticle, a.ID, office, a, now)
}

// Review extends the review date of a published article after someone checked it.
func (s *Service) Review(ctx context.Context, org, office, id, actor string) (Article, error) {
	a, err := sdoc.GetJSON[Article](ctx, s.Store, org, KindArticle, id)
	if err != nil || a.OfficeID != office || a.Status != Published {
		return Article{}, sdoc.NotFound("Ese artículo")
	}
	now := s.now()
	a.ReviewBy = now.AddDate(0, 0, ReviewDays).Format(sdoc.DateLayout)
	s.audit(ctx, org, actor, "kb.reviewed", a.ID, nil)
	return a, sdoc.PutJSON(ctx, s.Store, org, KindArticle, a.ID, office, a, now)
}

// Hit is an article that answers a question, with what an answer must cite.
type Hit struct {
	Article Article `json:"article"`
	Score   float64 `json:"score"`
	Cite    string  `json:"cite"`
}

// Find returns the PUBLISHED, in-date articles of the department that answer the question, best first. Proposed,
// rejected and overdue articles are never returned. When nothing answers, the question is queued for a new article.
func (s *Service) Find(ctx context.Context, org, office, question string, limit int) ([]Hit, error) {
	all, err := s.all(ctx, org, office)
	if err != nil {
		return nil, err
	}
	today := s.now().Format(sdoc.DateLayout)
	q := tokens(question)
	var hits []Hit
	for _, a := range all {
		if a.Status != Published || a.ReviewBy != "" && a.ReviewBy < today {
			continue
		}
		sc := jaccard(q, tokens(a.Question+" "+a.Title))
		if sc2 := jaccard(q, tokens(a.Answer)) * 0.5; sc2 > sc {
			sc = sc2
		}
		if sc >= 0.25 {
			hits = append(hits, Hit{Article: a, Score: sc, Cite: fmt.Sprintf("%s · %s", a.Code, a.Title)})
		}
	}
	sort.SliceStable(hits, func(i, j int) bool { return hits[i].Score > hits[j].Score })
	if limit > 0 && len(hits) > limit {
		hits = hits[:limit]
	}
	if len(hits) == 0 && strings.TrimSpace(question) != "" {
		_ = s.recordMiss(ctx, org, office, question)
	}
	return hits, nil
}

// Miss is a question nobody could answer.
type Miss struct {
	ID       string    `json:"id"`
	OfficeID string    `json:"office_id"`
	Question string    `json:"question"`
	Times    int       `json:"times"`
	LastAt   time.Time `json:"last_at"`
}

func (s *Service) recordMiss(ctx context.Context, org, office, q string) error {
	q = Scrub(trunc(q, 300))
	all, _ := sdoc.ListJSON[Miss](ctx, s.Store, org, KindMiss)
	bag := tokens(q)
	now := s.now()
	for _, m := range all {
		if m.OfficeID == office && jaccard(bag, tokens(m.Question)) >= 0.6 {
			m.Times++
			m.LastAt = now
			return sdoc.PutJSON(ctx, s.Store, org, KindMiss, m.ID, office, m, now)
		}
	}
	m := Miss{ID: uuid.NewString(), OfficeID: office, Question: q, Times: 1, LastAt: now}
	return sdoc.PutJSON(ctx, s.Store, org, KindMiss, m.ID, office, m, now)
}

// Misses is the queue of questions without an answer, most asked first.
func (s *Service) Misses(ctx context.Context, org, office string) ([]Miss, error) {
	all, err := sdoc.ListJSON[Miss](ctx, s.Store, org, KindMiss)
	if err != nil {
		return nil, err
	}
	var out []Miss
	for _, m := range all {
		if m.OfficeID == office {
			out = append(out, m)
		}
	}
	sort.SliceStable(out, func(i, j int) bool { return out[i].Times > out[j].Times })
	return out, nil
}

// Write drafts an article by hand (or from a miss) as a proposal.
func (s *Service) Write(ctx context.Context, org, office, actor, question, answer string) (Article, error) {
	if strings.TrimSpace(question) == "" || strings.TrimSpace(answer) == "" {
		return Article{}, sdoc.Invalid("kb_empty", "Un artículo necesita la pregunta y la respuesta.")
	}
	all, _ := s.all(ctx, org, office)
	now := s.now()
	a := Article{ID: uuid.NewString(), Code: fmt.Sprintf("KB-%04d", len(all)+1), OfficeID: office, Title: trunc(question, 100), Question: trunc(question, 300),
		Answer: Scrub(answer), Count: 1, Origin: "person", Sources: []string{"person:" + actor}, Status: Proposed, ProposedAt: now}
	return a, sdoc.PutJSON(ctx, s.Store, org, KindArticle, a.ID, office, a, now)
}
