package tenantdata

import (
	"context"
	"encoding/json"
	"fmt"

	"github.com/jackc/pgx/v5"

	"aiworkforce/backend/internal/audit"
	"aiworkforce/backend/internal/domain"
)

// redactAudit pseudonymizes the personal fields of the audit entries about the person and keeps the hash chain valid.
//
// An entry is about the person when she is its actor or its entity, or when her id, e-mail or full name appears in its
// details. Only actor, entity_id and details are rewritten (the database trigger of migration 1330 refuses anything
// else). seq, prev_hash and hash are not touched: the entry after a redacted one still links to the hash the entry had
// when it was written. For every redacted entry the ledger audit_redactions gets, BEFORE the update (the trigger
// requires it), the SHA-256 of the entry as it is after the redaction, so audit.Verify keeps detecting any later edit.
func redactAudit(ctx context.Context, tx pgx.Tx, orgID, erasureID string, p PersonRef, t personTerms, pseudo string, res *ErasureResult) error {
	if err := redactAuditPass(ctx, tx, orgID, erasureID, p, t, pseudo, res, true); err != nil {
		return err
	}
	return redactAuditPass(ctx, tx, orgID, erasureID, p, t, pseudo, res, false)
}

// redactAuditPass walks the entries of the person page by page: the chained ones by seq, the (legacy) ones from before
// the chain existed by id. A keyset, not "whatever still matches", so an entry that could not be cleaned cannot loop.
func redactAuditPass(ctx context.Context, tx pgx.Tx, orgID, erasureID string, p PersonRef, t personTerms, pseudo string, res *ErasureResult, chained bool) error {
	re := t.re()
	pat := t.pg()
	var afterSeq int64
	var afterID string
	for {
		var rows pgx.Rows
		var err error
		if chained {
			rows, err = tx.Query(ctx, `SELECT id, actor, action, entity, entity_id, details, ts, seq, prev_hash, hash, request_id
				FROM audit_logs WHERE org_id = $1 AND `+auditMatch+` AND seq IS NOT NULL AND seq > $4 ORDER BY seq LIMIT 500`,
				orgID, p.ID, pat, afterSeq)
		} else {
			rows, err = tx.Query(ctx, `SELECT id, actor, action, entity, entity_id, details, ts, seq, prev_hash, hash, request_id
				FROM audit_logs WHERE org_id = $1 AND `+auditMatch+` AND seq IS NULL AND id > $4 ORDER BY id LIMIT 500`,
				orgID, p.ID, pat, afterID)
		}
		if err != nil {
			return fmt.Errorf("tenantdata: read audit entries of the person: %w", err)
		}
		type row struct {
			e       domain.AuditLog
			details []byte
			seq     *int64
			prev    *string
			hash    *string
		}
		var batch []row
		for rows.Next() {
			var r row
			if err := rows.Scan(&r.e.ID, &r.e.Actor, &r.e.Action, &r.e.Entity, &r.e.EntityID, &r.details, &r.e.TS, &r.seq, &r.prev, &r.hash, &r.e.RequestID); err != nil {
				rows.Close()
				return err
			}
			batch = append(batch, r)
		}
		rows.Close()
		if err := rows.Err(); err != nil {
			return err
		}
		if len(batch) == 0 {
			return nil
		}
		for _, r := range batch {
			e := r.e
			e.OrgID = orgID
			e.TS = e.TS.UTC()
			if len(r.details) > 0 {
				_ = json.Unmarshal(r.details, &e.Details)
			}
			if r.seq != nil {
				e.Seq = *r.seq
				afterSeq = *r.seq
			}
			afterID = e.ID
			if r.prev != nil {
				e.PrevHash = *r.prev
			}
			if r.hash != nil {
				e.Hash = *r.hash
			}
			red := e
			if red.Actor == p.ID {
				red.Actor = pseudo
			}
			if red.EntityID == p.ID {
				red.EntityID = pseudo
			}
			red.Details = scrubJSON(e.Details, re, pseudo)
			det, err := json.Marshal(audit.NormalizeDetails(red.Details))
			if err != nil {
				return err
			}
			if r.seq != nil {
				// The ledger first: the trigger lets the update through only for an entry that has its row here.
				if _, err := tx.Exec(ctx, `INSERT INTO audit_redactions (org_id, seq, erasure_id, digest) VALUES ($1,$2,$3,$4)`,
					orgID, e.Seq, erasureID, audit.Hash(red)); err != nil {
					return fmt.Errorf("tenantdata: audit redaction ledger: %w", err)
				}
			}
			if _, err := tx.Exec(ctx, `UPDATE audit_logs SET actor = $3, entity_id = $4, details = $5::jsonb WHERE org_id = $1 AND id = $2`,
				orgID, e.ID, red.Actor, red.EntityID, string(det)); err != nil {
				return fmt.Errorf("tenantdata: pseudonymize audit entry: %w", err)
			}
			res.AuditEntries++
		}
		if len(batch) < 500 {
			return nil
		}
	}
}

// scrubJSON replaces every match of re in every string (and key) of a JSON value.
func scrubJSON(v any, re interface{ ReplaceAllString(string, string) string }, to string) any {
	switch x := v.(type) {
	case string:
		return re.ReplaceAllString(x, to)
	case []any:
		out := make([]any, len(x))
		for i := range x {
			out[i] = scrubJSON(x[i], re, to)
		}
		return out
	case map[string]any:
		out := make(map[string]any, len(x))
		for k, val := range x {
			out[re.ReplaceAllString(k, to)] = scrubJSON(val, re, to)
		}
		return out
	default:
		return v
	}
}
