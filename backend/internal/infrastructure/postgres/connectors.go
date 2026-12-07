package postgres

import (
	"context"
	"errors"
	"time"

	"github.com/jackc/pgx/v5"

	"aiworkforce/backend/internal/connectors"
)

// ConnectorStore implements connectors.Store on Postgres (migration 987). Every call but ByHash runs through WithOrgTx,
// so Row-Level Security applies; ByHash announces only the hash of the token it was given (connector_lookup policy), so
// it can see that single row and nothing else while the organization is still unknown.
type ConnectorStore struct{ S *Store }

var _ connectors.Store = (*ConnectorStore)(nil)

const connectorCols = `id, name, status, enrol_hash, enrol_expires_at, cred_hash, next_cred_hash, cred_hint, version, platform,
	created_by, created_at, enrolled_at, last_seen_at, rotated_at, revoked_at, revoked_by`

func scanConnector(r scanner) (connectors.Connector, error) {
	var c connectors.Connector
	err := r.Scan(&c.ID, &c.Name, &c.Status, &c.EnrolHash, &c.EnrolExpiresAt, &c.CredHash, &c.NextCredHash, &c.CredHint, &c.Version, &c.Platform,
		&c.CreatedBy, &c.CreatedAt, &c.EnrolledAt, &c.LastSeenAt, &c.RotatedAt, &c.RevokedAt, &c.RevokedBy)
	return c, err
}

func (p *ConnectorStore) Create(ctx context.Context, c connectors.Connector) error {
	err := p.S.exec(ctx, c.OrgID, `INSERT INTO network_connectors (org_id, `+connectorCols+`)
		VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13,$14,$15,$16,$17,$18)`,
		c.OrgID, c.ID, c.Name, c.Status, c.EnrolHash, c.EnrolExpiresAt, c.CredHash, c.NextCredHash, c.CredHint, c.Version, c.Platform,
		c.CreatedBy, c.CreatedAt, c.EnrolledAt, c.LastSeenAt, c.RotatedAt, c.RevokedAt, c.RevokedBy)
	if isUniqueViolation(err) {
		return connectors.ErrConflict
	}
	return err
}

func (p *ConnectorStore) Get(ctx context.Context, org, id string) (connectors.Connector, error) {
	var c connectors.Connector
	err := p.S.WithOrgTx(ctx, org, func(tx pgx.Tx) (err error) {
		c, err = scanConnector(tx.QueryRow(ctx, `SELECT `+connectorCols+` FROM network_connectors WHERE org_id=$1 AND id=$2`, org, id))
		return err
	})
	if errors.Is(err, pgx.ErrNoRows) {
		return connectors.Connector{}, connectors.ErrNotFound
	}
	c.OrgID = org
	return c, err
}

func (p *ConnectorStore) List(ctx context.Context, org string) ([]connectors.Connector, error) {
	var out []connectors.Connector
	err := p.S.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		rows, err := tx.Query(ctx, `SELECT `+connectorCols+` FROM network_connectors WHERE org_id=$1 ORDER BY created_at, id`, org)
		if err != nil {
			return err
		}
		defer rows.Close()
		for rows.Next() {
			c, err := scanConnector(rows)
			if err != nil {
				return err
			}
			c.OrgID = org
			out = append(out, c)
		}
		return rows.Err()
	})
	return out, err
}

func (p *ConnectorStore) Update(ctx context.Context, c connectors.Connector) error {
	tag, err := p.S.execTag(ctx, c.OrgID, `UPDATE network_connectors SET name=$3, status=$4, enrol_hash=$5, enrol_expires_at=$6, cred_hash=$7,
		next_cred_hash=$8, cred_hint=$9, version=$10, platform=$11, enrolled_at=$12, last_seen_at=$13, rotated_at=$14, revoked_at=$15, revoked_by=$16
		WHERE org_id=$1 AND id=$2`,
		c.OrgID, c.ID, c.Name, c.Status, c.EnrolHash, c.EnrolExpiresAt, c.CredHash, c.NextCredHash, c.CredHint, c.Version, c.Platform,
		c.EnrolledAt, c.LastSeenAt, c.RotatedAt, c.RevokedAt, c.RevokedBy)
	if err != nil {
		return err
	}
	if tag.RowsAffected() == 0 {
		return connectors.ErrNotFound
	}
	return nil
}

func (p *ConnectorStore) ByHash(ctx context.Context, hash string) (connectors.Connector, error) {
	if hash == "" {
		return connectors.Connector{}, connectors.ErrNotFound
	}
	var c connectors.Connector
	err := pgx.BeginFunc(ctx, p.S.pool, func(tx pgx.Tx) error {
		if _, err := tx.Exec(ctx, `SELECT set_config('app.connector_hash', $1, true)`, hash); err != nil {
			return err
		}
		var org string
		var err error
		c, err = scanConnector(&orgScanner{row: tx.QueryRow(ctx, `SELECT org_id, `+connectorCols+` FROM network_connectors
			WHERE enrol_hash=$1 OR cred_hash=$1 OR next_cred_hash=$1`, hash), org: &org})
		c.OrgID = org
		return err
	})
	if errors.Is(err, pgx.ErrNoRows) {
		return connectors.Connector{}, connectors.ErrNotFound
	}
	return c, err
}

// Enrol only succeeds while the stored enrolment hash is still the one the caller read: two programs using the same
// token at the same moment cannot both win (the UPDATE is conditional).
func (p *ConnectorStore) Enrol(ctx context.Context, c connectors.Connector, expectHash string) error {
	if expectHash == "" {
		return connectors.ErrNotFound
	}
	tag, err := p.S.execTag(ctx, c.OrgID, `UPDATE network_connectors SET status=$4, enrol_hash=$5, enrol_expires_at=$6, cred_hash=$7,
		next_cred_hash=$8, cred_hint=$9, version=$10, platform=$11, enrolled_at=$12, last_seen_at=$13
		WHERE org_id=$1 AND id=$2 AND enrol_hash=$3 AND status='pending'`,
		c.OrgID, c.ID, expectHash, c.Status, c.EnrolHash, c.EnrolExpiresAt, c.CredHash, c.NextCredHash, c.CredHint, c.Version, c.Platform,
		c.EnrolledAt, c.LastSeenAt)
	if err != nil {
		return err
	}
	if tag.RowsAffected() == 0 {
		return connectors.ErrNotFound
	}
	return nil
}

func (p *ConnectorStore) Touch(ctx context.Context, org, id string, at time.Time, version, platform string) error {
	_, err := p.S.execTag(ctx, org, `UPDATE network_connectors SET last_seen_at=$3,
		version = CASE WHEN $4 <> '' THEN $4 ELSE version END, platform = CASE WHEN $5 <> '' THEN $5 ELSE platform END
		WHERE org_id=$1 AND id=$2`, org, id, at, version, platform)
	return err
}
