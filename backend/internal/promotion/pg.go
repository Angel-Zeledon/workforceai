package promotion

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgconn"

	"aiworkforce/backend/internal/domain"
)

// OrgTx runs fn in a transaction bound to one organization (RLS). postgres.Store.WithOrgTx has this shape.
type OrgTx interface {
	WithOrgTx(ctx context.Context, orgID string, fn func(tx pgx.Tx) error) error
}

// PgStore is the Store on Postgres (migration 1261). Everything goes through WithOrgTx: Row-Level Security applies.
type PgStore struct{ DB OrgTx }

var _ Store = (*PgStore)(nil)

func (p *PgStore) Pointers(ctx context.Context, org, agentID string) ([]Pointer, error) {
	out := []Pointer{}
	err := p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		rows, err := tx.Query(ctx, `SELECT agent_id, env, version, config_hash, promotion_id, set_by, set_at FROM agent_env_pointers
			WHERE org_id=$1 AND agent_id=$2 ORDER BY env DESC`, org, agentID)
		if err != nil {
			return err
		}
		defer rows.Close()
		for rows.Next() {
			var x Pointer
			if err := rows.Scan(&x.AgentID, &x.Env, &x.Version, &x.ConfigHash, &x.PromotionID, &x.SetBy, &x.SetAt); err != nil {
				return err
			}
			out = append(out, x)
		}
		return rows.Err()
	})
	return out, err
}

func (p *PgStore) PutPointer(ctx context.Context, org string, x Pointer) error {
	return p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		_, err := tx.Exec(ctx, `INSERT INTO agent_env_pointers (org_id, agent_id, env, version, config_hash, promotion_id, set_by, set_at)
			VALUES ($1,$2,$3,$4,$5,$6,$7,$8)
			ON CONFLICT (org_id, agent_id, env) DO UPDATE SET version=EXCLUDED.version, config_hash=EXCLUDED.config_hash,
				promotion_id=EXCLUDED.promotion_id, set_by=EXCLUDED.set_by, set_at=EXCLUDED.set_at`,
			org, x.AgentID, x.Env, x.Version, x.ConfigHash, x.PromotionID, x.SetBy, x.SetAt)
		return err
	})
}

const promoCols = `id, agent_id, office_id, kind, from_env, to_env, version, config_hash, base_version, applied_version, applied_hash, partial, author, status,
	note, requested_by, requested_at, decided_by, decided_at, decision_note, override, override_reason, sole, gate, diff, bindings`

func scanPromo(row pgx.Row) (Promotion, error) {
	var x Promotion
	var gate, diff, binds []byte
	if err := row.Scan(&x.ID, &x.AgentID, &x.OfficeID, &x.Kind, &x.FromEnv, &x.ToEnv, &x.Version, &x.ConfigHash, &x.BaseVersion, &x.AppliedVersion, &x.AppliedHash,
		&x.Partial, &x.Author, &x.Status, &x.Note, &x.RequestedBy, &x.RequestedAt, &x.DecidedBy, &x.DecidedAt, &x.DecisionNote, &x.Override, &x.OverrideReason, &x.Sole,
		&gate, &diff, &binds); err != nil {
		return x, err
	}
	if len(gate) > 0 {
		var g Gate
		if json.Unmarshal(gate, &g) == nil {
			x.Gate = &g
		}
	}
	_ = json.Unmarshal(diff, &x.Diff)
	_ = json.Unmarshal(binds, &x.Bindings)
	if x.Diff == nil {
		x.Diff = []Change{}
	}
	if x.Bindings == nil {
		x.Bindings = []Binding{}
	}
	return x, nil
}

func (p *PgStore) AddPromotion(ctx context.Context, org string, x Promotion) error {
	gate, _ := json.Marshal(x.Gate)
	if x.Gate == nil {
		gate = nil
	}
	diff, _ := json.Marshal(x.Diff)
	binds, _ := json.Marshal(x.Bindings)
	err := p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		_, err := tx.Exec(ctx, `INSERT INTO agent_promotions (org_id, id, agent_id, office_id, kind, from_env, to_env, version, config_hash, base_version, applied_version,
				applied_hash, partial, author, status, note, requested_by, requested_at, decided_by, decided_at, decision_note, override, override_reason, sole, gate, diff, bindings)
			VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13,$14,$15,$16,$17,$18,$19,$20,$21,$22,$23,$24,$25,$26,$27)`,
			org, x.ID, x.AgentID, x.OfficeID, x.Kind, x.FromEnv, x.ToEnv, x.Version, x.ConfigHash, x.BaseVersion, x.AppliedVersion, x.AppliedHash, x.Partial, x.Author,
			x.Status, x.Note, x.RequestedBy, x.RequestedAt, x.DecidedBy, x.DecidedAt, x.DecisionNote, x.Override, x.OverrideReason, x.Sole, gate, diff, binds)
		return err
	})
	var pe *pgconn.PgError
	if errors.As(err, &pe) && pe.Code == "23505" { // the unique index of one pending request per agent
		return fmt.Errorf("%w: this agent already has a request waiting for a decision", domain.ErrConflict)
	}
	return err
}

func (p *PgStore) GetPromotion(ctx context.Context, org, id string) (Promotion, error) {
	var x Promotion
	err := p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		var e error
		x, e = scanPromo(tx.QueryRow(ctx, `SELECT `+promoCols+` FROM agent_promotions WHERE org_id=$1 AND id=$2`, org, id))
		return e
	})
	if errors.Is(err, pgx.ErrNoRows) {
		return Promotion{}, fmt.Errorf("%w: promotion", domain.ErrNotFound)
	}
	return x, err
}

func (p *PgStore) UpdatePromotion(ctx context.Context, org string, x Promotion, from string) error {
	gate, _ := json.Marshal(x.Gate)
	if x.Gate == nil {
		gate = nil
	}
	binds, _ := json.Marshal(x.Bindings)
	return p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		tag, err := tx.Exec(ctx, `UPDATE agent_promotions SET status=$3, applied_version=$4, applied_hash=$5, partial=$6, decided_by=$7, decided_at=$8,
				decision_note=$9, override=$10, override_reason=$11, sole=$12, gate=$13, bindings=$14
			WHERE org_id=$1 AND id=$2 AND status=$15`,
			org, x.ID, x.Status, x.AppliedVersion, x.AppliedHash, x.Partial, x.DecidedBy, x.DecidedAt, x.DecisionNote, x.Override, x.OverrideReason, x.Sole, gate, binds, from)
		if err == nil && tag.RowsAffected() == 0 {
			return fmt.Errorf("%w: the request was already decided", domain.ErrConflict)
		}
		return err
	})
}

func (p *PgStore) ListPromotions(ctx context.Context, org, agentID, status string, limit int) ([]Promotion, error) {
	if limit <= 0 {
		limit = 100
	}
	out := []Promotion{}
	err := p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		rows, err := tx.Query(ctx, `SELECT `+promoCols+` FROM agent_promotions WHERE org_id=$1 AND ($2='' OR agent_id=$2) AND ($3='' OR status=$3)
			ORDER BY requested_at DESC, id DESC LIMIT $4`, org, agentID, status, limit)
		if err != nil {
			return err
		}
		defer rows.Close()
		for rows.Next() {
			x, e := scanPromo(rows)
			if e != nil {
				return e
			}
			out = append(out, x)
		}
		return rows.Err()
	})
	return out, err
}

func (p *PgStore) ListRequirements(ctx context.Context, org string) ([]Requirement, error) {
	out := []Requirement{}
	err := p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		rows, err := tx.Query(ctx, `SELECT id, office_id, set_id, min_score, note, created_by, created_at FROM promotion_requirements WHERE org_id=$1 ORDER BY created_at, id`, org)
		if err != nil {
			return err
		}
		defer rows.Close()
		for rows.Next() {
			var r Requirement
			if err := rows.Scan(&r.ID, &r.OfficeID, &r.SetID, &r.MinScore, &r.Note, &r.CreatedBy, &r.CreatedAt); err != nil {
				return err
			}
			out = append(out, r)
		}
		return rows.Err()
	})
	return out, err
}

func (p *PgStore) GetRequirement(ctx context.Context, org, id string) (Requirement, error) {
	var r Requirement
	err := p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		return tx.QueryRow(ctx, `SELECT id, office_id, set_id, min_score, note, created_by, created_at FROM promotion_requirements WHERE org_id=$1 AND id=$2`, org, id).
			Scan(&r.ID, &r.OfficeID, &r.SetID, &r.MinScore, &r.Note, &r.CreatedBy, &r.CreatedAt)
	})
	if errors.Is(err, pgx.ErrNoRows) {
		return Requirement{}, fmt.Errorf("%w: requirement", domain.ErrNotFound)
	}
	return r, err
}

func (p *PgStore) PutRequirement(ctx context.Context, org string, r Requirement) error {
	return p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		_, err := tx.Exec(ctx, `INSERT INTO promotion_requirements (org_id, id, office_id, set_id, min_score, note, created_by, created_at)
			VALUES ($1,$2,$3,$4,$5,$6,$7,$8)
			ON CONFLICT (org_id, id) DO UPDATE SET min_score=EXCLUDED.min_score, note=EXCLUDED.note`,
			org, r.ID, r.OfficeID, r.SetID, r.MinScore, r.Note, r.CreatedBy, r.CreatedAt)
		return err
	})
}

func (p *PgStore) DeleteRequirement(ctx context.Context, org, id string) error {
	return p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		tag, err := tx.Exec(ctx, `DELETE FROM promotion_requirements WHERE org_id=$1 AND id=$2`, org, id)
		if err == nil && tag.RowsAffected() == 0 {
			return fmt.Errorf("%w: requirement", domain.ErrNotFound)
		}
		return err
	})
}

func (p *PgStore) Bindings(ctx context.Context, org, agentID string) ([]Binding, error) {
	out := []Binding{}
	err := p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		rows, err := tx.Query(ctx, `SELECT agent_id, env, connector, connection_id, set_by, set_at FROM agent_env_bindings WHERE org_id=$1 AND agent_id=$2 ORDER BY env, connector`, org, agentID)
		if err != nil {
			return err
		}
		defer rows.Close()
		for rows.Next() {
			var b Binding
			if err := rows.Scan(&b.AgentID, &b.Env, &b.Connector, &b.ConnectionID, &b.SetBy, &b.SetAt); err != nil {
				return err
			}
			out = append(out, b)
		}
		return rows.Err()
	})
	return out, err
}

func (p *PgStore) PutBinding(ctx context.Context, org string, b Binding) error {
	return p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		_, err := tx.Exec(ctx, `INSERT INTO agent_env_bindings (org_id, agent_id, env, connector, connection_id, set_by, set_at) VALUES ($1,$2,$3,$4,$5,$6,$7)
			ON CONFLICT (org_id, agent_id, env, connector) DO UPDATE SET connection_id=EXCLUDED.connection_id, set_by=EXCLUDED.set_by, set_at=EXCLUDED.set_at`,
			org, b.AgentID, b.Env, b.Connector, b.ConnectionID, b.SetBy, b.SetAt)
		return err
	})
}

func (p *PgStore) DeleteBinding(ctx context.Context, org, agentID, env, connector string) error {
	return p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		tag, err := tx.Exec(ctx, `DELETE FROM agent_env_bindings WHERE org_id=$1 AND agent_id=$2 AND env=$3 AND connector=$4`, org, agentID, env, connector)
		if err == nil && tag.RowsAffected() == 0 {
			return fmt.Errorf("%w: binding", domain.ErrNotFound)
		}
		return err
	})
}
