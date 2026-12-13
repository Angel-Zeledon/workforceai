package tenantdata

import (
	"context"
	"encoding/json"
	"time"

	"github.com/jackc/pgx/v5"

	"aiworkforce/backend/internal/auth"
)

// ErasureRecord is one line of the record of erasures (counts and the pseudonym, never the person).
type ErasureRecord struct {
	ID          string          `json:"id"`
	Pseudonym   string          `json:"pseudonym"`
	RequestedBy string          `json:"requested_by"`
	At          time.Time       `json:"at"`
	Shredded    bool            `json:"mapping_shredded"`
	Summary     json.RawMessage `json:"summary"`
}

// Erasures lists the erasures of the organization, newest first.
func (s *Service) Erasures(ctx context.Context, orgID string) ([]ErasureRecord, error) {
	out := []ErasureRecord{}
	err := auth.WithOrgTx(ctx, s.App, orgID, func(tx pgx.Tx) error {
		rows, err := tx.Query(ctx, `SELECT id, pseudonym, requested_by, erased_at, shredded_at IS NOT NULL, summary::text
			FROM person_erasures WHERE org_id = $1 ORDER BY erased_at DESC, id DESC LIMIT 500`, orgID)
		if err != nil {
			return err
		}
		defer rows.Close()
		for rows.Next() {
			var e ErasureRecord
			var sum string
			if err := rows.Scan(&e.ID, &e.Pseudonym, &e.RequestedBy, &e.At, &e.Shredded, &sum); err != nil {
				return err
			}
			e.Summary = json.RawMessage(sum)
			out = append(out, e)
		}
		return rows.Err()
	})
	return out, err
}
