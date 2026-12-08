package academy

import (
	"context"
	"sort"
	"strconv"
	"strings"
	"sync"
	"time"

	"aiworkforce/backend/internal/domain"
)

// Store keeps the progress, the attempts and the certificates (tables of migration 840).
type Store interface {
	// ListProgress returns the completed unit ids of one person.
	ListProgress(ctx context.Context, org, user string) ([]string, error)
	// ListOrgProgress returns every completed unit of the organization.
	ListOrgProgress(ctx context.Context, org string) ([]ProgressRow, error)
	// SetProgress marks (done) or unmarks a unit.
	SetProgress(ctx context.Context, org, user, unit string, done bool, at time.Time) error

	// CreateExam stores a new attempt; domain.ErrConflict when the person already has an open one for the cert.
	CreateExam(ctx context.Context, org string, e Exam) error
	GetExam(ctx context.Context, org, id string) (Exam, error)
	// SaveAnswers replaces the saved answers of an attempt that is not submitted yet (false when it is).
	SaveAnswers(ctx context.Context, org, id string, answers []*int) (bool, error)
	// FinishExam closes an attempt with its answers and result, once (false when it was already closed).
	FinishExam(ctx context.Context, org string, e Exam) (bool, error)
	// ListExams returns the attempts of one person, newest first.
	ListExams(ctx context.Context, org, user string) ([]Exam, error)
	// ListOrgExams returns every attempt of the organization, newest first (items left empty).
	ListOrgExams(ctx context.Context, org string) ([]Exam, error)

	// AddCertificate stores a certificate; domain.ErrConflict when the code or the (person, cert) pair exists.
	AddCertificate(ctx context.Context, org string, c Certificate) error
	ListCertificates(ctx context.Context, org, user string) ([]Certificate, error)
	ListOrgCertificates(ctx context.Context, org string) ([]Certificate, error)
	// AddTrainingRecord stores the completion record of a version; domain.ErrConflict when that person already has it.
	AddTrainingRecord(ctx context.Context, org string, r TrainingRecord) error
	ListTrainingRecords(ctx context.Context, org, user string) ([]TrainingRecord, error)
	ListOrgTrainingRecords(ctx context.Context, org string) ([]TrainingRecord, error)

	// CertificateByCode looks a code up across organizations (the public verification).
	CertificateByCode(ctx context.Context, code string) (Certificate, error)
}

// MemStore is the in-memory Store (tests, and installations without Postgres).
type MemStore struct {
	mu    sync.Mutex
	prog  map[string]ProgressRow    // org|user|unit
	exams map[string]Exam           // org|id
	certs map[string]orgCert        // code
	train map[string]TrainingRecord // org|user|module|version
}

type orgCert struct {
	org string
	c   Certificate
}

// NewMemStore builds an empty store.
func NewMemStore() *MemStore {
	return &MemStore{prog: map[string]ProgressRow{}, exams: map[string]Exam{}, certs: map[string]orgCert{}, train: map[string]TrainingRecord{}}
}

var _ Store = (*MemStore)(nil)

func cloneExam(e Exam) Exam {
	e.Items = append([]Item(nil), e.Items...)
	e.Answers = cloneAnswers(e.Answers)
	if e.SubmittedAt != nil {
		t := *e.SubmittedAt
		e.SubmittedAt = &t
	}
	return e
}

func cloneAnswers(a []*int) []*int {
	out := make([]*int, len(a))
	for i, p := range a {
		if p != nil {
			v := *p
			out[i] = &v
		}
	}
	return out
}

func (m *MemStore) ListProgress(_ context.Context, org, user string) ([]string, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	out := []string{}
	for k, r := range m.prog {
		if strings.HasPrefix(k, org+"|") && r.UserID == user {
			out = append(out, r.Unit)
		}
	}
	sort.Strings(out)
	return out, nil
}

func (m *MemStore) key(parts ...string) string { return strings.Join(parts, "|") }

func (m *MemStore) ListOrgProgress(_ context.Context, org string) ([]ProgressRow, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	out := []ProgressRow{}
	for k, r := range m.prog {
		if strings.HasPrefix(k, org+"|") {
			out = append(out, r)
		}
	}
	return out, nil
}

func (m *MemStore) SetProgress(_ context.Context, org, user, unit string, done bool, at time.Time) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	k := m.key(org, user, unit)
	if !done {
		delete(m.prog, k)
		return nil
	}
	if _, ok := m.prog[k]; !ok {
		m.prog[k] = ProgressRow{UserID: user, Unit: unit, DoneAt: at}
	}
	return nil
}

func (m *MemStore) CreateExam(_ context.Context, org string, e Exam) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	for k, x := range m.exams {
		if strings.HasPrefix(k, org+"|") && x.UserID == e.UserID && x.Cert == e.Cert && x.SubmittedAt == nil {
			return domain.ErrConflict
		}
	}
	m.exams[m.key(org, e.ID)] = cloneExam(e)
	return nil
}

func (m *MemStore) GetExam(_ context.Context, org, id string) (Exam, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	e, ok := m.exams[m.key(org, id)]
	if !ok {
		return Exam{}, domain.ErrNotFound
	}
	return cloneExam(e), nil
}

func (m *MemStore) SaveAnswers(_ context.Context, org, id string, answers []*int) (bool, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	e, ok := m.exams[m.key(org, id)]
	if !ok {
		return false, domain.ErrNotFound
	}
	if e.SubmittedAt != nil {
		return false, nil
	}
	e.Answers = cloneAnswers(answers)
	m.exams[m.key(org, id)] = e
	return true, nil
}

func (m *MemStore) FinishExam(_ context.Context, org string, e Exam) (bool, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	cur, ok := m.exams[m.key(org, e.ID)]
	if !ok {
		return false, domain.ErrNotFound
	}
	if cur.SubmittedAt != nil {
		return false, nil
	}
	m.exams[m.key(org, e.ID)] = cloneExam(e)
	return true, nil
}

func (m *MemStore) listExams(org string, keep func(Exam) bool) []Exam {
	out := []Exam{}
	for k, e := range m.exams {
		if strings.HasPrefix(k, org+"|") && keep(e) {
			out = append(out, cloneExam(e))
		}
	}
	sort.Slice(out, func(i, j int) bool {
		if !out[i].StartedAt.Equal(out[j].StartedAt) {
			return out[i].StartedAt.After(out[j].StartedAt)
		}
		return out[i].ID > out[j].ID
	})
	return out
}

func (m *MemStore) ListExams(_ context.Context, org, user string) ([]Exam, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	return m.listExams(org, func(e Exam) bool { return e.UserID == user }), nil
}

func (m *MemStore) ListOrgExams(_ context.Context, org string) ([]Exam, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	out := m.listExams(org, func(Exam) bool { return true })
	for i := range out {
		out[i].Items = nil
	}
	return out, nil
}

func (m *MemStore) AddCertificate(_ context.Context, org string, c Certificate) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	if _, ok := m.certs[c.Code]; ok {
		return domain.ErrConflict
	}
	for _, x := range m.certs {
		if x.org == org && x.c.UserID == c.UserID && x.c.Cert == c.Cert {
			return domain.ErrConflict
		}
	}
	m.certs[c.Code] = orgCert{org: org, c: c}
	return nil
}

func (m *MemStore) certificates(org string, keep func(Certificate) bool) []Certificate {
	out := []Certificate{}
	for _, x := range m.certs {
		if x.org == org && keep(x.c) {
			out = append(out, x.c)
		}
	}
	sort.Slice(out, func(i, j int) bool { return out[i].IssuedAt.Before(out[j].IssuedAt) })
	return out
}

func (m *MemStore) ListCertificates(_ context.Context, org, user string) ([]Certificate, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	return m.certificates(org, func(c Certificate) bool { return c.UserID == user }), nil
}

func (m *MemStore) ListOrgCertificates(_ context.Context, org string) ([]Certificate, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	return m.certificates(org, func(Certificate) bool { return true }), nil
}

func (m *MemStore) CertificateByCode(_ context.Context, code string) (Certificate, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	x, ok := m.certs[code]
	if !ok {
		return Certificate{}, domain.ErrNotFound
	}
	return x.c, nil
}

func (m *MemStore) AddTrainingRecord(_ context.Context, org string, r TrainingRecord) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	k := m.key(org, r.UserID, r.Module, strconv.Itoa(r.Version))
	if _, ok := m.train[k]; ok {
		return domain.ErrConflict
	}
	m.train[k] = r
	return nil
}

func (m *MemStore) trainingRecords(org string, keep func(TrainingRecord) bool) []TrainingRecord {
	out := []TrainingRecord{}
	for k, r := range m.train {
		if strings.HasPrefix(k, org+"|") && keep(r) {
			out = append(out, r)
		}
	}
	sort.Slice(out, func(i, j int) bool {
		if out[i].UserID != out[j].UserID {
			return out[i].UserID < out[j].UserID
		}
		return out[i].Version < out[j].Version
	})
	return out
}

func (m *MemStore) ListTrainingRecords(_ context.Context, org, user string) ([]TrainingRecord, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	return m.trainingRecords(org, func(r TrainingRecord) bool { return r.UserID == user }), nil
}

func (m *MemStore) ListOrgTrainingRecords(_ context.Context, org string) ([]TrainingRecord, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	return m.trainingRecords(org, func(TrainingRecord) bool { return true }), nil
}
