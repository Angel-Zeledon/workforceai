package xreq

import (
	"context"
	"encoding/json"
	"errors"

	"github.com/jackc/pgx/v5"
)

// OrgTx runs fn in a transaction bound to one organization (RLS). postgres.Store.WithOrgTx has this shape.
type OrgTx interface {
	WithOrgTx(ctx context.Context, orgID string, fn func(tx pgx.Tx) error) error
}

// PgStore is the Store on Postgres (migration 978). Everything goes through WithOrgTx: Row-Level Security applies.
type PgStore struct{ DB OrgTx }

var _ Store = (*PgStore)(nil)

const typeCols = `id, office_id, title, description, fields, allow_attachments, needs_approval, turnaround_days, active, created_by, created_at, updated_at`

func scanType(row pgx.Row) (Type, error) {
	var t Type
	var fields []byte
	if err := row.Scan(&t.ID, &t.OfficeID, &t.Title, &t.Description, &fields, &t.AllowAttachments, &t.NeedsApproval,
		&t.TurnaroundDays, &t.Active, &t.CreatedBy, &t.CreatedAt, &t.UpdatedAt); err != nil {
		return Type{}, err
	}
	t.Fields = []Field{}
	if err := json.Unmarshal(fields, &t.Fields); err != nil {
		return Type{}, err
	}
	return t, nil
}

func (p *PgStore) CreateType(ctx context.Context, org string, t Type) error {
	fields, _ := json.Marshal(nonNilFields(t.Fields))
	return p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		_, err := tx.Exec(ctx, `INSERT INTO xreq_types (id, org_id, office_id, title, description, fields, allow_attachments, needs_approval,
			turnaround_days, active, created_by, created_at, updated_at) VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13)`,
			t.ID, org, t.OfficeID, t.Title, t.Description, fields, t.AllowAttachments, t.NeedsApproval, t.TurnaroundDays, t.Active,
			t.CreatedBy, t.CreatedAt, t.UpdatedAt)
		return err
	})
}

func (p *PgStore) UpdateType(ctx context.Context, org string, t Type) error {
	fields, _ := json.Marshal(nonNilFields(t.Fields))
	return p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		tag, err := tx.Exec(ctx, `UPDATE xreq_types SET title=$3, description=$4, fields=$5, allow_attachments=$6, needs_approval=$7,
			turnaround_days=$8, active=$9, updated_at=$10 WHERE org_id=$1 AND id=$2`,
			org, t.ID, t.Title, t.Description, fields, t.AllowAttachments, t.NeedsApproval, t.TurnaroundDays, t.Active, t.UpdatedAt)
		if err == nil && tag.RowsAffected() == 0 {
			return notFound("Ese tipo de pedido")
		}
		return err
	})
}

func (p *PgStore) GetType(ctx context.Context, org, id string) (Type, error) {
	var t Type
	err := p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		var e error
		t, e = scanType(tx.QueryRow(ctx, `SELECT `+typeCols+` FROM xreq_types WHERE org_id=$1 AND id=$2`, org, id))
		return e
	})
	if errors.Is(err, pgx.ErrNoRows) {
		return Type{}, notFound("Ese tipo de pedido")
	}
	return t, err
}

func (p *PgStore) ListTypes(ctx context.Context, org string) ([]Type, error) {
	out := []Type{}
	err := p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		rows, err := tx.Query(ctx, `SELECT `+typeCols+` FROM xreq_types WHERE org_id=$1 ORDER BY created_at, id`, org)
		if err != nil {
			return err
		}
		defer rows.Close()
		for rows.Next() {
			t, e := scanType(rows)
			if e != nil {
				return e
			}
			out = append(out, t)
		}
		return rows.Err()
	})
	return out, err
}

const reqCols = `id, type_id, type_title, from_office, to_office, requested_by, requested_by_name, title, answers, attachments,
	needs_approval, status, reason, decided_by, decided_at, work_request_id, result_text, result_path, due_at, created_at, updated_at, delivered_at`

func scanReq(row pgx.Row) (Request, error) {
	var r Request
	var answers, atts []byte
	if err := row.Scan(&r.ID, &r.TypeID, &r.TypeTitle, &r.FromOffice, &r.ToOffice, &r.RequestedBy, &r.RequestedByName, &r.Title,
		&answers, &atts, &r.NeedsApproval, &r.Status, &r.Reason, &r.DecidedBy, &r.DecidedAt, &r.WorkRequestID, &r.ResultText,
		&r.ResultPath, &r.DueAt, &r.CreatedAt, &r.UpdatedAt, &r.DeliveredAt); err != nil {
		return Request{}, err
	}
	r.Answers, r.Attachments = []Answer{}, []Attachment{}
	if err := json.Unmarshal(answers, &r.Answers); err != nil {
		return Request{}, err
	}
	if err := json.Unmarshal(atts, &r.Attachments); err != nil {
		return Request{}, err
	}
	return r, nil
}

func nonNilFields(f []Field) []Field {
	if f == nil {
		return []Field{}
	}
	return f
}

// attachmentsJSON keeps the text of the attachments (Request.Attachments hides nothing: the API decides what to show).
func attachmentsJSON(a []Attachment) []byte {
	if a == nil {
		a = []Attachment{}
	}
	b, _ := json.Marshal(a)
	return b
}

func answersJSON(a []Answer) []byte {
	if a == nil {
		a = []Answer{}
	}
	b, _ := json.Marshal(a)
	return b
}

func (p *PgStore) CreateRequest(ctx context.Context, org string, r Request) error {
	return p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		_, err := tx.Exec(ctx, `INSERT INTO xreq_requests (id, org_id, type_id, type_title, from_office, to_office, requested_by,
			requested_by_name, title, answers, attachments, needs_approval, status, due_at, created_at, updated_at)
			VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13,$14,$15,$16)`,
			r.ID, org, r.TypeID, r.TypeTitle, r.FromOffice, r.ToOffice, r.RequestedBy, r.RequestedByName, r.Title,
			answersJSON(r.Answers), attachmentsJSON(r.Attachments), r.NeedsApproval, r.Status, r.DueAt, r.CreatedAt, r.UpdatedAt)
		return err
	})
}

func (p *PgStore) GetRequest(ctx context.Context, org, id string) (Request, error) {
	var r Request
	err := p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		var e error
		r, e = scanReq(tx.QueryRow(ctx, `SELECT `+reqCols+` FROM xreq_requests WHERE org_id=$1 AND id=$2`, org, id))
		return e
	})
	if errors.Is(err, pgx.ErrNoRows) {
		return Request{}, notFound("Ese pedido")
	}
	return r, err
}

func (p *PgStore) ListRequests(ctx context.Context, org string) ([]Request, error) {
	out := []Request{}
	err := p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		rows, err := tx.Query(ctx, `SELECT `+reqCols+` FROM xreq_requests WHERE org_id=$1 ORDER BY created_at, id`, org)
		if err != nil {
			return err
		}
		defer rows.Close()
		for rows.Next() {
			r, e := scanReq(rows)
			if e != nil {
				return e
			}
			out = append(out, r)
		}
		return rows.Err()
	})
	return out, err
}

func (p *PgStore) UpdateRequest(ctx context.Context, org string, r Request, from string) error {
	return p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		tag, err := tx.Exec(ctx, `UPDATE xreq_requests SET status=$4, reason=$5, decided_by=$6, decided_at=$7, work_request_id=$8,
			result_text=$9, result_path=$10, updated_at=$11, delivered_at=$12 WHERE org_id=$1 AND id=$2 AND status=$3`,
			org, r.ID, from, r.Status, r.Reason, r.DecidedBy, r.DecidedAt, r.WorkRequestID, r.ResultText, r.ResultPath, r.UpdatedAt, r.DeliveredAt)
		if err != nil {
			return err
		}
		if tag.RowsAffected() == 0 {
			return conflict("xreq_changed", "Este pedido cambió mientras lo mirabas; vuelve a abrirlo.")
		}
		return nil
	})
}
