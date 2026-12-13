package governance

import (
	"context"
	"encoding/json"
	"errors"
	"time"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgxpool"
)

// OrgTx runs fn in a transaction bound to one organization (RLS). postgres.Store.WithOrgTx has this shape.
type OrgTx interface {
	WithOrgTx(ctx context.Context, orgID string, fn func(tx pgx.Tx) error) error
}

// AdminStore is the persistence of departments, limits and the spend overview.
type AdminStore interface {
	AgentSpend(ctx context.Context, org string, monthStart time.Time) ([]AgentSpend, error)
	DepartmentLimits(ctx context.Context, org string) (map[string]float64, error)
	SetDepartmentLimit(ctx context.Context, org, department string, usd float64, actor string) error
}

// PgStore implements every store of the package on Postgres (migrations 710 and 711). All access except the
// bearer lookup goes through WithOrgTx, so Row-Level Security applies.
type PgStore struct {
	DB   OrgTx
	Pool *pgxpool.Pool // bearer lookup only
}

var (
	_ TokenStore     = (*PgStore)(nil)
	_ RetentionStore = (*PgStore)(nil)
	_ ReportStore    = (*PgStore)(nil)
	_ AdminStore     = (*PgStore)(nil)
	_ AuditRetention = (*PgStore)(nil)
)

// ---- tokens ----

const tokCols = `id, name, prefix, scopes, created_by, created_at, expires_at, revoked_at, last_used_at`

func scanToken(row pgx.Row, extra ...any) (APIToken, error) {
	var t APIToken
	var sc []byte
	dest := append([]any{&t.ID, &t.Name, &t.Prefix, &sc, &t.CreatedBy, &t.CreatedAt, &t.ExpiresAt, &t.RevokedAt, &t.LastUsedAt}, extra...)
	if err := row.Scan(dest...); err != nil {
		return t, err
	}
	_ = json.Unmarshal(sc, &t.Scopes)
	if t.Scopes == nil {
		t.Scopes = []string{}
	}
	return t, nil
}

func (p *PgStore) Insert(ctx context.Context, org string, t APIToken, hash string) error {
	sc, _ := json.Marshal(t.Scopes)
	return p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		_, err := tx.Exec(ctx, `INSERT INTO api_tokens (org_id, id, name, prefix, token_hash, scopes, created_by, created_at, expires_at)
			VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9)`, org, t.ID, t.Name, t.Prefix, hash, sc, t.CreatedBy, t.CreatedAt, t.ExpiresAt)
		return err
	})
}

func (p *PgStore) List(ctx context.Context, org string) ([]APIToken, error) {
	out := []APIToken{}
	err := p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		rows, err := tx.Query(ctx, `SELECT `+tokCols+` FROM api_tokens WHERE org_id=$1 ORDER BY created_at DESC`, org)
		if err != nil {
			return err
		}
		defer rows.Close()
		for rows.Next() {
			t, err := scanToken(rows)
			if err != nil {
				return err
			}
			out = append(out, t)
		}
		return rows.Err()
	})
	return out, err
}

func (p *PgStore) Revoke(ctx context.Context, org, id string, at time.Time) error {
	return p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		tag, err := tx.Exec(ctx, `UPDATE api_tokens SET revoked_at = COALESCE(revoked_at, $3) WHERE org_id=$1 AND id=$2`, org, id, at)
		if err == nil && tag.RowsAffected() == 0 {
			return ErrNotFound
		}
		return err
	})
}

// Lookup runs in a transaction that only announces the hash: the token_lookup policy then shows that single
// row and nothing else.
func (p *PgStore) Lookup(ctx context.Context, hash string) (string, APIToken, string, error) {
	var org, stored string
	var t APIToken
	tx, err := p.Pool.Begin(ctx)
	if err != nil {
		return "", t, "", err
	}
	defer func() { _ = tx.Rollback(context.WithoutCancel(ctx)) }()
	if _, err := tx.Exec(ctx, `SELECT set_config('app.token_hash', $1, true)`, hash); err != nil {
		return "", t, "", err
	}
	t, err = scanToken(tx.QueryRow(ctx, `SELECT `+tokCols+`, org_id, token_hash FROM api_tokens WHERE token_hash=$1`, hash), &org, &stored)
	if errors.Is(err, pgx.ErrNoRows) {
		return "", t, "", ErrNotFound
	}
	return org, t, stored, err
}

func (p *PgStore) Touch(ctx context.Context, org, id string, at time.Time) error {
	return p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		_, err := tx.Exec(ctx, `UPDATE api_tokens SET last_used_at=$3 WHERE org_id=$1 AND id=$2`, org, id, at)
		return err
	})
}

// ---- retention ----

func (p *PgStore) GetPolicy(ctx context.Context, org string) (RetentionPolicy, error) {
	var pol RetentionPolicy
	err := p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		var res []byte
		err := tx.QueryRow(ctx, `SELECT enabled, chats_days, files_days, audit_days, last_run_at, last_result FROM org_retention WHERE org_id=$1`, org).
			Scan(&pol.Enabled, &pol.ChatsDays, &pol.FilesDays, &pol.AuditDays, &pol.LastRunAt, &res)
		if errors.Is(err, pgx.ErrNoRows) {
			return nil // no row: nothing is ever deleted
		}
		pol.LastResult = res
		return err
	})
	return pol, err
}

func (p *PgStore) PutPolicy(ctx context.Context, org string, pol RetentionPolicy, actor string) error {
	return p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		_, err := tx.Exec(ctx, `INSERT INTO org_retention (org_id, enabled, chats_days, files_days, audit_days, updated_by, updated_at, next_run_at)
			VALUES ($1,$2,$3,$4,$5,$6,now(), now() + interval '1 hour')
			ON CONFLICT (org_id) DO UPDATE SET enabled=EXCLUDED.enabled, chats_days=EXCLUDED.chats_days, files_days=EXCLUDED.files_days,
				audit_days=EXCLUDED.audit_days, updated_by=EXCLUDED.updated_by, updated_at=now(),
				next_run_at = GREATEST(org_retention.next_run_at, now() + interval '1 hour')`,
			org, pol.Enabled, pol.ChatsDays, pol.FilesDays, pol.AuditDays, actor)
		return err
	})
}

func (p *PgStore) ClaimDue(ctx context.Context, org string, now time.Time, every time.Duration) (RetentionPolicy, bool, error) {
	var pol RetentionPolicy
	ok := false
	err := p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		err := tx.QueryRow(ctx, `UPDATE org_retention SET next_run_at = $2::timestamptz + make_interval(secs => $3)
			WHERE org_id=$1 AND enabled AND next_run_at <= $2
			RETURNING enabled, chats_days, files_days, audit_days`, org, now, every.Seconds()).
			Scan(&pol.Enabled, &pol.ChatsDays, &pol.FilesDays, &pol.AuditDays)
		if errors.Is(err, pgx.ErrNoRows) {
			return nil
		}
		ok = err == nil
		return err
	})
	return pol, ok, err
}

// auditDue selects the chained entries of the organization that retention may remove: after the checkpoint, before
// the head (the newest entry always stays) and older than the cutoff. Timestamps strictly increase along the chain,
// so they always form a prefix.
const auditDue = `SELECT seq FROM audit_logs
	WHERE org_id=$1 AND seq IS NOT NULL AND ts < $2
	  AND seq > (SELECT checkpoint_seq FROM audit_chain_heads WHERE org_id=$1)
	  AND seq < (SELECT seq FROM audit_chain_heads WHERE org_id=$1)`

func (p *PgStore) CountAudit(ctx context.Context, org string, cutoff time.Time) (int, error) {
	var n int
	err := p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		return tx.QueryRow(ctx, `SELECT count(*) FROM (`+auditDue+`) d`, org, cutoff).Scan(&n)
	})
	return n, err
}

// PurgeAudit removes the oldest due entries through audit_purge_through (migration 782): the function deletes
// them and records the checkpoint in one transaction, the only way the append-only trail can shrink.
func (p *PgStore) PurgeAudit(ctx context.Context, org string, cutoff time.Time, limit int) (int, error) {
	var n int64
	err := p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		var through *int64
		if err := tx.QueryRow(ctx, `SELECT max(seq) FROM (`+auditDue+` ORDER BY seq LIMIT $3) d`, org, cutoff, limit).Scan(&through); err != nil {
			return err
		}
		if through == nil {
			return nil
		}
		return tx.QueryRow(ctx, `SELECT audit_purge_through($1, $2)`, org, *through).Scan(&n)
	})
	return int(n), err
}

// keepArg is never nil: ANY(NULL) would make NOT(...) null and the row would be skipped for the wrong reason.
// HeldFileSQL is the SQL condition «this file is under a legal hold» (f is the alias of drive_files, k the placeholder of the
// held ids). The retention of documents by type (internal/docretention) uses the same condition as the general retention.
func HeldFileSQL(f, k string) string { return heldFile(f, k) }

// KeepArg is the held ids as an argument that is never NULL.
func KeepArg(keep []string) []string { return keepArg(keep) }

func keepArg(keep []string) []string {
	if keep == nil {
		return []string{}
	}
	return keep
}

// heldMsg is true for a message of the held people, agents and departments, or inside a conversation they own or
// take part in (legal hold). k is the placeholder of the held ids; m is the alias of messages.
func heldMsg(m, k string) string {
	return `(` + m + `.author_id = ANY(` + k + `) OR ` + m + `.owner_id = ANY(` + k + `) OR ` + m + `.from_id = ANY(` + k + `) OR ` + m + `.to_id = ANY(` + k + `)
		OR COALESCE(` + m + `.office_id,'') = ANY(` + k + `)
		OR EXISTS (SELECT 1 FROM conversations hc WHERE hc.org_id=` + m + `.org_id AND hc.id=` + m + `.conversation_id
			AND (hc.owner_id = ANY(` + k + `) OR hc.participants ?| ` + k + `)))`
}

// heldConv is true for a conversation that a held id owns, takes part in or wrote in.
func heldConv(c, k string) string {
	return `(` + c + `.owner_id = ANY(` + k + `) OR ` + c + `.participants ?| ` + k + `
		OR EXISTS (SELECT 1 FROM messages hm WHERE hm.org_id=` + c + `.org_id AND hm.conversation_id=` + c + `.id AND ` + heldMsg("hm", k) + `))`
}

// heldFile is true for a file the held people or agents wrote, or that lives in a held department's office folder.
func heldFile(f, k string) string {
	return `((` + f + `.created_by->>'id') = ANY(` + k + `) OR (` + f + `.updated_by->>'id') = ANY(` + k + `)
		OR ` + f + `.folder_id IN (SELECT d.id FROM drive_folders d JOIN drive_folders r ON r.org_id=d.org_id AND r.root_kind='offices'
			AND r.ref_id = ANY(` + k + `) AND (d.id=r.id OR left(d.path, length(r.path)+1) = r.path || '/') WHERE d.org_id=` + f + `.org_id))`
}

func (p *PgStore) CountChats(ctx context.Context, org string, cutoff time.Time, keep []string) (int, int, error) {
	var m, c int
	err := p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		if err := tx.QueryRow(ctx, `SELECT count(*) FROM messages m WHERE m.org_id=$1 AND m.ts < $2 AND NOT `+heldMsg("m", "$3"), org, cutoff, keepArg(keep)).Scan(&m); err != nil {
			return err
		}
		return tx.QueryRow(ctx, `SELECT count(*) FROM conversations c WHERE c.org_id=$1 AND c.last_message_at < $2
			AND NOT EXISTS (SELECT 1 FROM messages m WHERE m.org_id=c.org_id AND m.conversation_id=c.id AND m.ts >= $2)
			AND NOT `+heldConv("c", "$3"), org, cutoff, keepArg(keep)).Scan(&c)
	})
	return m, c, err
}

func (p *PgStore) CountFiles(ctx context.Context, org string, cutoff time.Time, keep []string) (int, error) {
	var n int
	err := p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		return tx.QueryRow(ctx, `SELECT count(*) FROM drive_files f WHERE f.org_id=$1 AND f.deleted_at IS NULL AND f.updated_at < $2 AND NOT `+heldFile("f", "$3"),
			org, cutoff, keepArg(keep)).Scan(&n)
	})
	return n, err
}

func (p *PgStore) PurgeChats(ctx context.Context, org string, cutoff time.Time, limit int, keep []string) (int, int, error) {
	var m, c int
	err := p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		tag, err := tx.Exec(ctx, `DELETE FROM messages WHERE org_id=$1 AND id IN (
			SELECT m.id FROM messages m WHERE m.org_id=$1 AND m.ts < $2 AND NOT `+heldMsg("m", "$4")+` ORDER BY m.ts LIMIT $3)`, org, cutoff, limit, keepArg(keep))
		if err != nil {
			return err
		}
		m = int(tag.RowsAffected())
		// Only conversations that are themselves old and now empty: a conversation with a recent message stays.
		tag, err = tx.Exec(ctx, `DELETE FROM conversations WHERE org_id=$1 AND id IN (
			SELECT c.id FROM conversations c WHERE c.org_id=$1 AND c.last_message_at < $2
			AND NOT EXISTS (SELECT 1 FROM messages m WHERE m.org_id=c.org_id AND m.conversation_id=c.id)
			AND NOT `+heldConv("c", "$4")+`
			LIMIT $3)`, org, cutoff, limit, keepArg(keep))
		c = int(tag.RowsAffected())
		return err
	})
	return m, c, err
}

func (p *PgStore) TrashFiles(ctx context.Context, org string, cutoff time.Time, limit int, keep []string) (int, error) {
	n := 0
	err := p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		tag, err := tx.Exec(ctx, `UPDATE drive_files SET deleted_at=now(), deleted_by='{"kind":"system","id":"retention"}'::jsonb
			WHERE org_id=$1 AND id IN (
				SELECT f.id FROM drive_files f WHERE f.org_id=$1 AND f.deleted_at IS NULL AND f.updated_at < $2 AND NOT `+heldFile("f", "$4")+`
				ORDER BY f.updated_at LIMIT $3)`, org, cutoff, limit, keepArg(keep))
		n = int(tag.RowsAffected())
		return err
	})
	return n, err
}

func (p *PgStore) SaveResult(ctx context.Context, org string, at time.Time, r PurgeResult) error {
	b, _ := json.Marshal(r)
	return p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		_, err := tx.Exec(ctx, `UPDATE org_retention SET last_run_at=$2, last_result=$3 WHERE org_id=$1`, org, at, b)
		return err
	})
}

// ---- reports ----

// Usage groups the cost ledger. Requests are distinct request ids within each group. Entries of agents that were
// removed are kept (their id is the label); projects join through the request that launched them.
func (p *PgStore) Usage(ctx context.Context, org, by string, from, to time.Time) ([]UsageRow, error) {
	var keyExpr, labelExpr, deptExpr, joins, group string
	switch by {
	case ByAgent:
		keyExpr, labelExpr, deptExpr = `u.agent_id`, `COALESCE(MAX(a.name), u.agent_id)`, `COALESCE(MAX(a.department), '')`
		joins, group = `LEFT JOIN agents a ON a.org_id=u.org_id AND a.id=u.agent_id`, `u.agent_id`
	case ByDepartment:
		keyExpr, labelExpr, deptExpr = `COALESCE(a.department, '')`, `COALESCE(a.department, '')`, `COALESCE(a.department, '')`
		joins, group = `LEFT JOIN agents a ON a.org_id=u.org_id AND a.id=u.agent_id`, `COALESCE(a.department, '')`
	case ByPerson:
		// users is not under RLS: the join is by the ledger's own user ids, inside the organization's rows
		keyExpr, labelExpr, deptExpr = `u.user_id`, `COALESCE(NULLIF(MAX(us.name), ''), NULLIF(MAX(us.email), ''), u.user_id)`, `''`
		joins, group = `LEFT JOIN users us ON us.id = u.user_id AND u.user_id <> ''`, `u.user_id`
	case ByProject:
		keyExpr, labelExpr, deptExpr = `COALESCE(pr.id, '')`, `COALESCE(MAX(COALESCE(pr.data->>'name', pr.data->>'title')), COALESCE(pr.id, ''))`, `''`
		joins, group = `LEFT JOIN projects pr ON pr.org_id=u.org_id AND pr.request_id=u.request_id AND pr.request_id <> ''`, `COALESCE(pr.id, '')`
	default:
		return nil, ErrInvalid
	}
	q := `SELECT ` + keyExpr + `, ` + labelExpr + `, ` + deptExpr + `,
			count(DISTINCT u.request_id), count(*), COALESCE(sum(u.input_tokens),0), COALESCE(sum(u.output_tokens),0), COALESCE(sum(u.cost_usd),0)
		FROM usage_entries u ` + joins + `
		WHERE u.org_id=$1 AND u.ts >= $2 AND u.ts < $3
		GROUP BY ` + group + ` LIMIT 5000`
	out := []UsageRow{}
	err := p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		rows, err := tx.Query(ctx, q, org, from, to)
		if err != nil {
			return err
		}
		defer rows.Close()
		for rows.Next() {
			var r UsageRow
			if err := rows.Scan(&r.Key, &r.Label, &r.Department, &r.Requests, &r.Calls, &r.InputTokens, &r.OutputTokens, &r.CostUSD); err != nil {
				return err
			}
			out = append(out, r)
		}
		return rows.Err()
	})
	return out, err
}

// ---- departments and limits ----

func (p *PgStore) AgentSpend(ctx context.Context, org string, monthStart time.Time) ([]AgentSpend, error) {
	out := []AgentSpend{}
	err := p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		rows, err := tx.Query(ctx, `SELECT a.id, a.name, a.role, COALESCE(a.department,''),
				COALESCE((SELECT sum(u.cost_usd) FROM usage_entries u WHERE u.org_id=a.org_id AND u.agent_id=a.id AND u.ts >= $2),0),
				COALESCE((SELECT c.cap_usd FROM budget_caps c WHERE c.org_id=a.org_id AND c.scope='agent' AND c.scope_id=a.id),0)
			FROM agents a WHERE a.org_id=$1 AND a.state<>'retired' ORDER BY a.name`, org, monthStart)
		if err != nil {
			return err
		}
		defer rows.Close()
		for rows.Next() {
			var a AgentSpend
			if err := rows.Scan(&a.ID, &a.Name, &a.Role, &a.Department, &a.MonthSpendUSD, &a.CapUSD); err != nil {
				return err
			}
			out = append(out, a)
		}
		return rows.Err()
	})
	return out, err
}

func (p *PgStore) DepartmentLimits(ctx context.Context, org string) (map[string]float64, error) {
	out := map[string]float64{}
	err := p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		rows, err := tx.Query(ctx, `SELECT department, monthly_usd FROM department_limits WHERE org_id=$1`, org)
		if err != nil {
			return err
		}
		defer rows.Close()
		for rows.Next() {
			var d string
			var v float64
			if err := rows.Scan(&d, &v); err != nil {
				return err
			}
			out[d] = v
		}
		return rows.Err()
	})
	return out, err
}

func (p *PgStore) SetDepartmentLimit(ctx context.Context, org, department string, usd float64, actor string) error {
	return p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		if usd <= 0 {
			_, err := tx.Exec(ctx, `DELETE FROM department_limits WHERE org_id=$1 AND department=$2`, org, department)
			return err
		}
		_, err := tx.Exec(ctx, `INSERT INTO department_limits (org_id, department, monthly_usd, updated_by, updated_at) VALUES ($1,$2,$3,$4,now())
			ON CONFLICT (org_id, department) DO UPDATE SET monthly_usd=EXCLUDED.monthly_usd, updated_by=EXCLUDED.updated_by, updated_at=now()`,
			org, department, usd, actor)
		return err
	})
}
