package status

import (
	"context"
	"errors"
	"time"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgxpool"
)

// PG stores incidents in status_incidents (migration 1440). The table is platform-wide and holds only published text.
type PG struct{ Pool *pgxpool.Pool }

const cols = `id, title, body, impact, state, components, started_at, updated_at, resolved_at`

func scan(r pgx.Row) (Incident, error) {
	var in Incident
	err := r.Scan(&in.ID, &in.Title, &in.Body, &in.Impact, &in.State, &in.Components, &in.StartedAt, &in.UpdatedAt, &in.ResolvedAt)
	if in.Components == nil {
		in.Components = []string{}
	}
	return in, err
}

func (p *PG) Create(ctx context.Context, in Incident) error {
	_, err := p.Pool.Exec(ctx, `INSERT INTO status_incidents (id, title, body, impact, state, components, started_at, updated_at) VALUES ($1,$2,$3,$4,$5,$6,$7,$7)`,
		in.ID, in.Title, in.Body, in.Impact, in.State, in.Components, in.StartedAt)
	return err
}

func (p *PG) Update(ctx context.Context, id, state, body string, at time.Time) (Incident, error) {
	in, err := scan(p.Pool.QueryRow(ctx, `UPDATE status_incidents SET state = $2, body = CASE WHEN $3 = '' THEN body ELSE $3 END, updated_at = $4,
		resolved_at = CASE WHEN $2 = 'resolved' THEN $4::timestamptz ELSE NULL END WHERE id = $1 RETURNING `+cols, id, state, body, at))
	if errors.Is(err, pgx.ErrNoRows) {
		return Incident{}, ErrNotFound
	}
	return in, err
}

func (p *PG) List(ctx context.Context, since time.Time, limit int) ([]Incident, error) {
	rows, err := p.Pool.Query(ctx, `SELECT `+cols+` FROM status_incidents WHERE state <> 'resolved' OR started_at >= $1 ORDER BY started_at DESC LIMIT $2`, since, limit)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	var out []Incident
	for rows.Next() {
		in, err := scan(rows)
		if err != nil {
			return nil, err
		}
		out = append(out, in)
	}
	return out, rows.Err()
}
