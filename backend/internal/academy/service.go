package academy

import (
	"context"
	"crypto/rand"
	"encoding/hex"
	"errors"
	"fmt"
	"sort"
	"strings"
	"sync"
	"time"

	"aiworkforce/backend/internal/domain"
)

// Person is a member of the organization, as the academy needs to know them (name on the certificate, Mi equipo).
type Person struct {
	UserID string
	Name   string
	Email  string
}

// Config wires the service.
type Config struct {
	Store   Store
	Catalog *Catalog // nil = the embedded one
	// People lists the members of an organization (nil = nobody is known: certificates carry a generic name).
	People func(ctx context.Context, org string) ([]Person, error)
	Now    func() time.Time
	// Training is the current version of the employee training module (zero = the embedded formacion.json).
	Training TrainingModule
}

// Service is the training centre.
type Service struct {
	cfg Config
	cat *Catalog
	mu  sync.Mutex // serializes starting and closing attempts (one process; the store also enforces it)
}

// New builds the service.
func New(cfg Config) *Service {
	if cfg.Store == nil {
		cfg.Store = NewMemStore()
	}
	if cfg.Now == nil {
		cfg.Now = time.Now
	}
	cat := cfg.Catalog
	if cat == nil {
		cat = Embedded()
	}
	if cfg.Training.Module == "" {
		cfg.Training = EmbeddedTraining()
	}
	return &Service{cfg: cfg, cat: cat}
}

func (s *Service) now() time.Time { return s.cfg.Now().UTC() }

// Catalog returns what the service validates against (Problems lists the banks left out).
func (s *Service) Catalog() *Catalog { return s.cat }

// Certifications is GET /academy/certifications.
func (s *Service) Certifications() []CertInfo {
	out := make([]CertInfo, 0, len(Certs))
	for _, c := range Certs {
		_, ok := s.cat.Bank(c.ID)
		out = append(out, CertInfo{ID: c.ID, Title: c.Title, Level: c.Level, Questions: ExamQuestions, Minutes: ExamMinutes, Pass: PassMark, Available: ok, Retired: c.Retired})
	}
	return out
}

// ---- progress ----

// SetProgress marks or unmarks a unit; an id the catalogue does not know is domain.ErrInvalid.
func (s *Service) SetProgress(ctx context.Context, org, user, unit string, done bool) error {
	if !s.cat.HasUnit(unit) {
		return fmt.Errorf("%w: unknown unit", domain.ErrInvalid)
	}
	return s.cfg.Store.SetProgress(ctx, org, user, unit, done, s.now())
}

// ---- me ----

// CertState is the situation of one person with one certification.
type CertState struct {
	Cert     string     `json:"cert"`
	Status   string     `json:"status"` // none | open | passed | failed
	Code     string     `json:"code,omitempty"`
	IssuedAt *time.Time `json:"issued_at,omitempty"`
	Best     *int       `json:"best,omitempty"`
	RetryAt  *time.Time `json:"retry_at,omitempty"`
	ExamID   string     `json:"exam_id,omitempty"`
}

// Me is GET /academy/me.
type Me struct {
	Progress []string      `json:"progress"`
	Certs    []CertState   `json:"certs"`
	Training TrainingState `json:"training"`
}

// Me returns the progress and the state of every certification of one person. An attempt whose time ran out is
// graded first with what was saved.
func (s *Service) Me(ctx context.Context, org, user string) (Me, error) {
	prog, err := s.cfg.Store.ListProgress(ctx, org, user)
	if err != nil {
		return Me{}, err
	}
	s.mu.Lock()
	exams, err := s.settled(ctx, org, user)
	s.mu.Unlock()
	if err != nil {
		return Me{}, err
	}
	certs, err := s.cfg.Store.ListCertificates(ctx, org, user)
	if err != nil {
		return Me{}, err
	}
	training, err := s.trainingState(ctx, org, user)
	if err != nil {
		return Me{}, err
	}
	now := s.now()
	me := Me{Progress: []string{}, Certs: []CertState{}, Training: training}
	for _, u := range prog {
		if s.cat.HasUnit(u) {
			me.Progress = append(me.Progress, u)
		}
	}
	for _, c := range Certs {
		st := CertState{Cert: c.ID, Status: "none"}
		var last *Exam
		for i := range exams { // newest first
			e := exams[i]
			if e.Cert != c.ID {
				continue
			}
			if e.SubmittedAt == nil {
				st.Status, st.ExamID = "open", e.ID
				continue
			}
			if last == nil {
				last = &exams[i]
			}
			if st.Best == nil || e.Score > *st.Best {
				b := e.Score
				st.Best = &b
			}
		}
		if st.Status != "open" && last != nil {
			st.Status = "failed"
			if r := last.SubmittedAt.Add(RetryAfter); r.After(now) {
				st.RetryAt = &r
			}
		}
		for _, ce := range certs {
			if ce.Cert == c.ID {
				st.Status, st.Code, st.ExamID = "passed", ce.Code, ""
				t := ce.IssuedAt
				st.IssuedAt, st.RetryAt = &t, nil
			}
		}
		me.Certs = append(me.Certs, st)
	}
	return me, nil
}

// ---- exams ----

// QuestionView is a question as the browser sees it: no id, no module, no right answer.
type QuestionView struct {
	Q       string   `json:"q"`
	Options []string `json:"options"`
}

// ExamView is what POST /academy/exams returns.
type ExamView struct {
	ID         string         `json:"id"`
	Cert       string         `json:"cert"`
	StartedAt  time.Time      `json:"started_at"`
	EndsAt     time.Time      `json:"ends_at"`
	ServerTime time.Time      `json:"server_time"`
	Questions  []QuestionView `json:"questions"`
	Answers    []*int         `json:"answers"`
}

func (s *Service) view(e Exam) ExamView {
	v := ExamView{ID: e.ID, Cert: e.Cert, StartedAt: e.StartedAt, EndsAt: e.EndsAt, ServerTime: s.now(),
		Questions: make([]QuestionView, len(e.Items)), Answers: e.Answers}
	for i, it := range e.Items {
		v.Questions[i] = QuestionView{Q: it.Q, Options: it.Options}
	}
	if v.Answers == nil {
		v.Answers = make([]*int, len(e.Items))
	}
	return v
}

func (s *Service) expired(e Exam, now time.Time) bool {
	return e.SubmittedAt == nil && now.After(e.EndsAt.Add(SubmitMargin))
}

// settled lists the attempts of a person (newest first), grading first those whose time ran out. Callers hold s.mu.
func (s *Service) settled(ctx context.Context, org, user string) ([]Exam, error) {
	exams, err := s.cfg.Store.ListExams(ctx, org, user)
	if err != nil {
		return nil, err
	}
	now := s.now()
	for i, e := range exams {
		if s.expired(e, now) {
			done, err := s.finish(ctx, org, e, e.Answers, e.EndsAt)
			if err != nil {
				return nil, err
			}
			exams[i] = done
		}
	}
	return exams, nil
}

// StartExam returns the open attempt of the certification or starts a new one.
func (s *Service) StartExam(ctx context.Context, org, user, certID string) (ExamView, error) {
	if _, ok := CertByID(certID); !ok {
		return ExamView{}, fmt.Errorf("%w: unknown certification", domain.ErrInvalid)
	}
	bank, ok := s.cat.Bank(certID)
	if !ok {
		return ExamView{}, ErrNotAvailable
	}
	s.mu.Lock()
	defer s.mu.Unlock()
	exams, err := s.settled(ctx, org, user)
	if err != nil {
		return ExamView{}, err
	}
	certs, err := s.cfg.Store.ListCertificates(ctx, org, user)
	if err != nil {
		return ExamView{}, err
	}
	for _, c := range certs {
		if c.Cert == certID {
			return ExamView{}, ErrAlreadyPassed
		}
	}
	now := s.now()
	var last *Exam
	for i := range exams {
		e := exams[i]
		if e.Cert != certID {
			continue
		}
		if e.SubmittedAt == nil {
			return s.view(e), nil
		}
		if last == nil {
			last = &exams[i]
		}
	}
	if last != nil && !last.Passed {
		if r := last.SubmittedAt.Add(RetryAfter); r.After(now) {
			return ExamView{}, &TooSoonError{RetryAt: r}
		}
	}
	b := make([]byte, 8)
	_, _ = rand.Read(b)
	e := Exam{ID: "ex_" + hex.EncodeToString(b), UserID: user, Cert: certID, Items: Draw(bank, ExamQuestions),
		StartedAt: now, EndsAt: now.Add(ExamMinutes * time.Minute)}
	e.Answers = make([]*int, len(e.Items))
	if err := s.cfg.Store.CreateExam(ctx, org, e); err != nil {
		return ExamView{}, err
	}
	return s.view(e), nil
}

// checkAnswers validates the answers a person sends: one per question, null or the index of an option shown.
func checkAnswers(items []Item, answers []*int) error {
	if len(answers) != len(items) {
		return fmt.Errorf("%w: expected %d answers", domain.ErrInvalid, len(items))
	}
	for i, a := range answers {
		if a != nil && (*a < 0 || *a >= len(items[i].Options)) {
			return fmt.Errorf("%w: answer %d is not an option", domain.ErrInvalid, i+1)
		}
	}
	return nil
}

// own loads an attempt of the person (another person's is "not found").
func (s *Service) own(ctx context.Context, org, user, id string) (Exam, error) {
	e, err := s.cfg.Store.GetExam(ctx, org, id)
	if err != nil {
		return Exam{}, err
	}
	if e.UserID != user {
		return Exam{}, domain.ErrNotFound
	}
	return e, nil
}

// SaveAnswers keeps the answers marked so far (until ends_at plus the margin).
func (s *Service) SaveAnswers(ctx context.Context, org, user, id string, answers []*int) error {
	e, err := s.own(ctx, org, user, id)
	if err != nil {
		return err
	}
	if e.SubmittedAt != nil || s.expired(e, s.now()) {
		return ErrClosed
	}
	if err := checkAnswers(e.Items, answers); err != nil {
		return err
	}
	ok, err := s.cfg.Store.SaveAnswers(ctx, org, id, answers)
	if err != nil {
		return err
	}
	if !ok {
		return ErrClosed
	}
	return nil
}

// Result is what a submitted attempt answers.
type Result struct {
	Score    int           `json:"score"`
	Total    int           `json:"total"`
	Pass     int           `json:"pass"`
	Passed   bool          `json:"passed"`
	ByModule []ModuleScore `json:"by_module"`
	Code     string        `json:"code,omitempty"`
	RetryAt  *time.Time    `json:"retry_at,omitempty"`
}

// Submit closes an attempt and grades it. answers is nil when the person sends none: what was saved counts. After
// ends_at plus the margin what is sent is ignored and the saved answers are graded. Submitting twice returns the
// same result.
func (s *Service) Submit(ctx context.Context, org, user, id string, answers []*int) (Result, error) {
	s.mu.Lock()
	defer s.mu.Unlock()
	e, err := s.own(ctx, org, user, id)
	if err != nil {
		return Result{}, err
	}
	if e.SubmittedAt == nil {
		now := s.now()
		use, at := e.Answers, e.EndsAt
		if !s.expired(e, now) {
			if answers != nil {
				if err := checkAnswers(e.Items, answers); err != nil {
					return Result{}, err
				}
				use = answers
			}
			at = now
		}
		if e, err = s.finish(ctx, org, e, use, at); err != nil {
			return Result{}, err
		}
	}
	return s.result(ctx, org, e)
}

func (s *Service) result(ctx context.Context, org string, e Exam) (Result, error) {
	score, by := Grade(e.Items, e.Answers)
	r := Result{Score: score, Total: len(e.Items), Pass: PassMark, Passed: e.Passed, ByModule: by}
	if e.Passed {
		certs, err := s.cfg.Store.ListCertificates(ctx, org, e.UserID)
		if err != nil {
			return Result{}, err
		}
		for _, c := range certs {
			if c.ExamID == e.ID {
				r.Code = c.Code
			}
		}
	} else if e.SubmittedAt != nil {
		t := e.SubmittedAt.Add(RetryAfter)
		r.RetryAt = &t
	}
	return r, nil
}

// finish grades an open attempt with the given answers and closes it, issuing the certificate on a pass. When
// somebody else closed it first, the stored attempt is returned.
func (s *Service) finish(ctx context.Context, org string, e Exam, answers []*int, at time.Time) (Exam, error) {
	score, _ := Grade(e.Items, answers)
	at = at.UTC()
	e.Answers = cloneAnswers(answers)
	e.SubmittedAt, e.Score, e.Passed = &at, score, score >= PassMark
	ok, err := s.cfg.Store.FinishExam(ctx, org, e)
	if err != nil {
		return Exam{}, err
	}
	if !ok {
		return s.cfg.Store.GetExam(ctx, org, e.ID)
	}
	if e.Passed {
		if err := s.issue(ctx, org, e, at); err != nil {
			return Exam{}, err
		}
	}
	return e, nil
}

func (s *Service) nameOf(ctx context.Context, org, user string) string {
	if s.cfg.People != nil {
		if ps, err := s.cfg.People(ctx, org); err == nil {
			for _, p := range ps {
				if p.UserID == user {
					if n := strings.TrimSpace(p.Name); n != "" {
						return n
					}
					if i := strings.Index(p.Email, "@"); i > 0 {
						return p.Email[:i]
					}
				}
			}
		}
	}
	return "Participante"
}

func (s *Service) issue(ctx context.Context, org string, e Exam, at time.Time) error {
	c := Certificate{UserID: e.UserID, Cert: e.Cert, FullName: s.nameOf(ctx, org, e.UserID), IssuedAt: at, ExamID: e.ID}
	for try := 0; try < 8; try++ {
		c.Code = NewCode()
		err := s.cfg.Store.AddCertificate(ctx, org, c)
		if err == nil {
			return nil
		}
		if !errors.Is(err, domain.ErrConflict) {
			return err
		}
		// a clash of codes: draw again; a second certificate for the same person and cert: keep the first
		if certs, lerr := s.cfg.Store.ListCertificates(ctx, org, e.UserID); lerr == nil {
			for _, x := range certs {
				if x.Cert == e.Cert {
					return nil
				}
			}
		}
	}
	return errors.New("academy: could not issue a certificate code")
}

// ---- verification ----

// CertView is the public verification of a code: no e-mail and no company.
type CertView struct {
	Code     string    `json:"code"`
	FullName string    `json:"full_name"`
	Cert     string    `json:"cert"`
	Title    string    `json:"title"`
	Level    string    `json:"level"`
	IssuedAt time.Time `json:"issued_at"`
	Valid    bool      `json:"valid"`
}

// Verify looks a code up; domain.ErrNotFound when it does not exist.
func (s *Service) Verify(ctx context.Context, code string) (CertView, error) {
	norm, ok := NormalizeCode(code)
	if !ok {
		return CertView{}, domain.ErrNotFound
	}
	c, err := s.cfg.Store.CertificateByCode(ctx, norm)
	if err != nil {
		return CertView{}, err
	}
	ct, _ := CertByID(c.Cert)
	return CertView{Code: c.Code, FullName: c.FullName, Cert: c.Cert, Title: ct.Title, Level: ct.Level, IssuedAt: c.IssuedAt, Valid: true}, nil
}

// ---- Mi equipo ----

// TeamCert is a certification held by a person of the team.
type TeamCert struct {
	Cert     string    `json:"cert"`
	IssuedAt time.Time `json:"issued_at"`
	Code     string    `json:"code"`
}

// Attempt is the latest attempt of a person.
type Attempt struct {
	Cert   string    `json:"cert"`
	At     time.Time `json:"at"`
	Status string    `json:"status"` // open | passed | failed
	Score  *int      `json:"score,omitempty"`
}

// TeamRow is one person of Mi equipo.
type TeamRow struct {
	UserID      string         `json:"user_id"`
	Name        string         `json:"name"`
	Email       string         `json:"email"`
	Offices     []string       `json:"offices"`
	Progress    map[string]int `json:"progress"`
	Certs       []TeamCert     `json:"certs"`
	LastAttempt *Attempt       `json:"last_attempt"`
	Training    TeamTraining   `json:"training"`
}

// Team builds Mi equipo. scope decides who is listed: it returns the departments of a person and whether they are
// part of what the caller may see.
func (s *Service) Team(ctx context.Context, org string, scope func(userID string) (offices []string, ok bool)) ([]TeamRow, error) {
	if s.cfg.People == nil {
		return []TeamRow{}, nil
	}
	people, err := s.cfg.People(ctx, org)
	if err != nil {
		return nil, err
	}
	prog, err := s.cfg.Store.ListOrgProgress(ctx, org)
	if err != nil {
		return nil, err
	}
	exams, err := s.cfg.Store.ListOrgExams(ctx, org)
	if err != nil {
		return nil, err
	}
	certs, err := s.cfg.Store.ListOrgCertificates(ctx, org)
	if err != nil {
		return nil, err
	}
	records, err := s.cfg.Store.ListOrgTrainingRecords(ctx, org)
	if err != nil {
		return nil, err
	}
	byUser := map[string][]TrainingRecord{}
	for _, r := range records {
		byUser[r.UserID] = append(byUser[r.UserID], r)
	}
	rows := []TeamRow{}
	idx := map[string]int{}
	for _, p := range people {
		offs, ok := scope(p.UserID)
		if !ok {
			continue
		}
		if offs == nil {
			offs = []string{}
		}
		idx[p.UserID] = len(rows)
		pr := map[string]int{}
		for _, c := range Certs {
			pr[c.ID] = 0
		}
		rows = append(rows, TeamRow{UserID: p.UserID, Name: p.Name, Email: p.Email, Offices: offs, Progress: pr, Certs: []TeamCert{}, Training: teamTraining(s.cfg.Training, byUser[p.UserID])})
	}
	for _, p := range prog {
		i, ok := idx[p.UserID]
		if !ok || !s.cat.HasUnit(p.Unit) {
			continue
		}
		rows[i].Progress[strings.SplitN(p.Unit, "/", 2)[0]]++
	}
	for _, c := range certs {
		if i, ok := idx[c.UserID]; ok {
			rows[i].Certs = append(rows[i].Certs, TeamCert{Cert: c.Cert, IssuedAt: c.IssuedAt, Code: c.Code})
		}
	}
	now := s.now()
	for _, e := range exams { // newest first: the first one of each person is the latest
		i, ok := idx[e.UserID]
		if !ok || rows[i].LastAttempt != nil {
			continue
		}
		a := &Attempt{Cert: e.Cert, At: e.StartedAt, Status: "open"}
		if e.SubmittedAt != nil || s.expired(e, now) {
			sc := e.Score
			a.Status, a.Score = "failed", &sc
			if e.Passed {
				a.Status = "passed"
			}
			if e.SubmittedAt == nil { // time ran out and nobody has looked yet: not graded here
				a.Status, a.Score = "failed", nil
			}
		}
		rows[i].LastAttempt = a
	}
	sort.SliceStable(rows, func(i, j int) bool { return strings.ToLower(rows[i].Name) < strings.ToLower(rows[j].Name) })
	return rows, nil
}
