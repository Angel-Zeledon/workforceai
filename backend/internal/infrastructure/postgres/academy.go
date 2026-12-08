package postgres

import (
	"context"
	"errors"
	"time"

	"github.com/jackc/pgx/v5"

	"aiworkforce/backend/internal/academy"
	"aiworkforce/backend/internal/domain"
)

// AcademyStore implements academy.Store on Postgres (migration 840). Every call runs through WithOrgTx, so Row-Level
// Security applies; the only cross-tenant read is CertificateByCode (the public verification).
type AcademyStore struct{ S *Store }

var _ academy.Store = (*AcademyStore)(nil)

func (d *AcademyStore) ListProgress(ctx context.Context, org, user string) ([]string, error) {
	return many(ctx, d.S, org, func(r scanner) (string, error) { var u string; return u, r.Scan(&u) },
		`SELECT unit_id FROM academy_progress WHERE org_id=$1 AND user_id=$2 ORDER BY unit_id`, org, user)
}

func (d *AcademyStore) ListOrgProgress(ctx context.Context, org string) ([]academy.ProgressRow, error) {
	return many(ctx, d.S, org, func(r scanner) (academy.ProgressRow, error) {
		var p academy.ProgressRow
		return p, r.Scan(&p.UserID, &p.Unit, &p.DoneAt)
	}, `SELECT user_id, unit_id, done_at FROM academy_progress WHERE org_id=$1`, org)
}

func (d *AcademyStore) SetProgress(ctx context.Context, org, user, unit string, done bool, at time.Time) error {
	if !done {
		return d.S.exec(ctx, org, `DELETE FROM academy_progress WHERE org_id=$1 AND user_id=$2 AND unit_id=$3`, org, user, unit)
	}
	return d.S.exec(ctx, org, `INSERT INTO academy_progress (org_id, user_id, unit_id, done_at) VALUES ($1,$2,$3,$4)
		ON CONFLICT (org_id, user_id, unit_id) DO NOTHING`, org, user, unit, at)
}

const acExamCols = `id, user_id, cert, items, answers, started_at, ends_at, submitted_at, score, passed`

func scanAcExam(r scanner) (academy.Exam, error) {
	var e academy.Exam
	var items, answers []byte
	if err := r.Scan(&e.ID, &e.UserID, &e.Cert, &items, &answers, &e.StartedAt, &e.EndsAt, &e.SubmittedAt, &e.Score, &e.Passed); err != nil {
		return e, err
	}
	unmarshal(items, &e.Items)
	unmarshal(answers, &e.Answers)
	if e.Items == nil {
		e.Items = []academy.Item{}
	}
	if e.Answers == nil {
		e.Answers = make([]*int, len(e.Items))
	}
	return e, nil
}

func (d *AcademyStore) CreateExam(ctx context.Context, org string, e academy.Exam) error {
	err := d.S.exec(ctx, org, `INSERT INTO academy_exams (id, org_id, user_id, cert, items, answers, started_at, ends_at)
		VALUES ($1,$2,$3,$4,$5,$6,$7,$8)`, e.ID, org, e.UserID, e.Cert, jb(e.Items), jb(e.Answers), e.StartedAt, e.EndsAt)
	if isUnique(err) {
		return domain.ErrConflict
	}
	return err
}

func (d *AcademyStore) GetExam(ctx context.Context, org, id string) (academy.Exam, error) {
	e, err := one(ctx, d.S, org, scanAcExam, `SELECT `+acExamCols+` FROM academy_exams WHERE org_id=$1 AND id=$2`, org, id)
	return e, mapErr(err)
}

func (d *AcademyStore) SaveAnswers(ctx context.Context, org, id string, answers []*int) (bool, error) {
	tag, err := d.S.execTag(ctx, org, `UPDATE academy_exams SET answers=$3 WHERE org_id=$1 AND id=$2 AND submitted_at IS NULL`, org, id, jb(answers))
	if err != nil {
		return false, err
	}
	if tag.RowsAffected() == 0 {
		if _, err := d.GetExam(ctx, org, id); err != nil {
			return false, err
		}
		return false, nil
	}
	return true, nil
}

func (d *AcademyStore) FinishExam(ctx context.Context, org string, e academy.Exam) (bool, error) {
	tag, err := d.S.execTag(ctx, org, `UPDATE academy_exams SET answers=$3, submitted_at=$4, score=$5, passed=$6
		WHERE org_id=$1 AND id=$2 AND submitted_at IS NULL`, org, e.ID, jb(e.Answers), e.SubmittedAt, e.Score, e.Passed)
	if err != nil {
		return false, err
	}
	if tag.RowsAffected() == 0 {
		if _, err := d.GetExam(ctx, org, e.ID); err != nil {
			return false, err
		}
		return false, nil
	}
	return true, nil
}

func (d *AcademyStore) ListExams(ctx context.Context, org, user string) ([]academy.Exam, error) {
	return many(ctx, d.S, org, scanAcExam, `SELECT `+acExamCols+` FROM academy_exams WHERE org_id=$1 AND user_id=$2 ORDER BY started_at DESC, id DESC`, org, user)
}

func (d *AcademyStore) ListOrgExams(ctx context.Context, org string) ([]academy.Exam, error) {
	return many(ctx, d.S, org, func(r scanner) (academy.Exam, error) {
		var e academy.Exam
		err := r.Scan(&e.ID, &e.UserID, &e.Cert, &e.StartedAt, &e.EndsAt, &e.SubmittedAt, &e.Score, &e.Passed)
		return e, err
	}, `SELECT id, user_id, cert, started_at, ends_at, submitted_at, score, passed FROM academy_exams WHERE org_id=$1 ORDER BY started_at DESC, id DESC`, org)
}

const acCertCols = `code, user_id, cert, full_name, issued_at, exam_id`

func scanAcCert(r scanner) (academy.Certificate, error) {
	var c academy.Certificate
	err := r.Scan(&c.Code, &c.UserID, &c.Cert, &c.FullName, &c.IssuedAt, &c.ExamID)
	return c, err
}

func (d *AcademyStore) AddCertificate(ctx context.Context, org string, c academy.Certificate) error {
	err := d.S.exec(ctx, org, `INSERT INTO academy_certificates (code, org_id, user_id, cert, full_name, issued_at, exam_id)
		VALUES ($1,$2,$3,$4,$5,$6,$7)`, c.Code, org, c.UserID, c.Cert, c.FullName, c.IssuedAt, c.ExamID)
	if isUnique(err) {
		return domain.ErrConflict
	}
	return err
}

func (d *AcademyStore) ListCertificates(ctx context.Context, org, user string) ([]academy.Certificate, error) {
	return many(ctx, d.S, org, scanAcCert, `SELECT `+acCertCols+` FROM academy_certificates WHERE org_id=$1 AND user_id=$2 ORDER BY issued_at`, org, user)
}

func (d *AcademyStore) ListOrgCertificates(ctx context.Context, org string) ([]academy.Certificate, error) {
	return many(ctx, d.S, org, scanAcCert, `SELECT `+acCertCols+` FROM academy_certificates WHERE org_id=$1 ORDER BY issued_at`, org)
}

// CertificateByCode reads one certificate by its exact code in a transaction that carries no organization: the
// public_verify policy of migration 840 lets that single row through and nothing else.
func (d *AcademyStore) CertificateByCode(ctx context.Context, code string) (academy.Certificate, error) {
	var c academy.Certificate
	tx, err := d.S.pool.Begin(ctx)
	if err != nil {
		return c, err
	}
	defer func() { _ = tx.Rollback(context.WithoutCancel(ctx)) }()
	if _, err := tx.Exec(ctx, `SELECT set_config('app.org_id', '', true), set_config('app.academy_verify', $1, true)`, code); err != nil {
		return c, err
	}
	c, err = scanAcCert(tx.QueryRow(ctx, `SELECT `+acCertCols+` FROM academy_certificates WHERE code=$1`, code))
	if errors.Is(err, pgx.ErrNoRows) {
		return academy.Certificate{}, domain.ErrNotFound
	}
	return c, err
}

func (d *AcademyStore) AddTrainingRecord(ctx context.Context, org string, r academy.TrainingRecord) error {
	err := d.S.exec(ctx, org, `INSERT INTO academy_training_records (org_id, user_id, module, version, from_version, completed_at)
		VALUES ($1,$2,$3,$4,$5,$6)`, org, r.UserID, r.Module, r.Version, r.FromVersion, r.CompletedAt)
	if isUnique(err) {
		return domain.ErrConflict
	}
	return err
}

func scanAcTraining(r scanner) (academy.TrainingRecord, error) {
	var t academy.TrainingRecord
	return t, r.Scan(&t.UserID, &t.Module, &t.Version, &t.FromVersion, &t.CompletedAt)
}

func (d *AcademyStore) ListTrainingRecords(ctx context.Context, org, user string) ([]academy.TrainingRecord, error) {
	return many(ctx, d.S, org, scanAcTraining, `SELECT user_id, module, version, from_version, completed_at FROM academy_training_records
		WHERE org_id=$1 AND user_id=$2 ORDER BY version`, org, user)
}

func (d *AcademyStore) ListOrgTrainingRecords(ctx context.Context, org string) ([]academy.TrainingRecord, error) {
	return many(ctx, d.S, org, scanAcTraining, `SELECT user_id, module, version, from_version, completed_at FROM academy_training_records
		WHERE org_id=$1 ORDER BY user_id, version`, org)
}
