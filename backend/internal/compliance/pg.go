package compliance

import (
	"context"
	"encoding/json"
	"fmt"
	"strings"
	"time"

	"github.com/jackc/pgx/v5"

	"aiworkforce/backend/internal/legalhold"
)

// PgSource reads the four kinds from Postgres (inside the organization's RLS transaction).
type PgSource struct{ DB legalhold.OrgTx }

var _ Source = (*PgSource)(nil)

// Each kind is a FROM/WHERE with the same parameters: $1 org, $2 from, $3 to, $4 people (NULL = any), $5 departments
// (NULL = any), $6 text (” = any). A count adds $7 the ids left out and $8 the owners whose personal chats may be
// read; a rows query adds $7 the limit, $8 the ids left out and $9 the owners.
const common = `($2::timestamptz IS NULL OR %[1]s >= $2) AND ($3::timestamptz IS NULL OR %[1]s < $3)`

// scoped is a query whose {EX} and {OW} are the parameters of the ids left out and of the owners of the personal chats
// that may be read, and whose {LIMIT} is the limit parameter (rows queries only).
type scoped struct{ count, rows string }

var queries = map[string]scoped{
	KindConversations: {
		count: `SELECT count(*) FROM messages m WHERE m.org_id=$1 AND ` + fmt.Sprintf(common, "m.ts") + messageScope,
		rows: `SELECT m.ts, m.conversation_id, m.from_id, m.to_id, COALESCE(NULLIF(m.author_name,''), m.author_id, ''), m.kind, COALESCE(m.office_id,''), m.text
			FROM messages m WHERE m.org_id=$1 AND ` + fmt.Sprintf(common, "m.ts") + messageScope + ` ORDER BY m.ts, m.id LIMIT {LIMIT}`,
	},
	KindRequests: {
		count: `SELECT count(*) FROM requests r WHERE r.org_id=$1 AND ` + fmt.Sprintf(common, "r.created_at") + requestScope,
		rows: `SELECT r.created_at, r.id, r.status, COALESCE(r.office_id,''), r.cost_usd::text, r.text
			FROM requests r WHERE r.org_id=$1 AND ` + fmt.Sprintf(common, "r.created_at") + requestScope + ` ORDER BY r.created_at, r.id LIMIT {LIMIT}`,
	},
	KindApprovals: {
		count: `SELECT count(*) FROM approvals a WHERE a.org_id=$1 AND ` + fmt.Sprintf(common, "a.created_at") + approvalScope,
		rows: `SELECT a.created_at, a.id, a.agent_id, a.action, a.title, a.details, a.risk, a.status, a.requested_by, a.resolved_at, a.note, a.decisions
			FROM approvals a WHERE a.org_id=$1 AND ` + fmt.Sprintf(common, "a.created_at") + approvalScope + ` ORDER BY a.created_at, a.id LIMIT {LIMIT}`,
	},
	KindAudit: {
		count: `SELECT count(*) FROM audit_logs l WHERE l.org_id=$1 AND ` + fmt.Sprintf(common, "l.ts") + auditScope,
		rows: `SELECT l.ts, l.actor, l.action, l.entity, l.entity_id, COALESCE(l.details::text,'')
			FROM audit_logs l WHERE l.org_id=$1 AND ` + fmt.Sprintf(common, "l.ts") + auditScope + ` ORDER BY l.ts, l.id LIMIT {LIMIT}`,
	},
}

// bind fills the placeholders: a count takes $7 (left out) and $8 (owners); a rows query $7 the limit, $8 and $9.
func bind(q string, rows bool) string {
	ex, ow, lim := "$7", "$8", "$7"
	if rows {
		ex, ow = "$8", "$9"
	}
	return strings.NewReplacer("{EX}", ex, "{OW}", ow, "{LIMIT}", lim).Replace(q)
}

// The person and department filters of each kind, and the text.
const (
	messageScope = ` AND ($4::text[] IS NULL OR (m.author_id = ANY($4) OR m.owner_id = ANY($4) OR m.from_id = ANY($4) OR m.to_id = ANY($4)))
		AND ($5::text[] IS NULL OR (m.author_id = ANY($5) OR m.owner_id = ANY($5) OR m.from_id = ANY($5) OR m.to_id = ANY($5) OR COALESCE(m.office_id,'') = ANY($5)))
		AND ($6 = '' OR position(lower($6) in lower(m.text)) > 0)
		AND NOT (COALESCE(m.office_id,'') = ANY({EX}::text[]) OR m.author_id = ANY({EX}::text[]) OR m.from_id = ANY({EX}::text[]) OR m.to_id = ANY({EX}::text[]))
		AND (COALESCE(m.owner_id,'') = '' OR m.owner_id = ANY({OW}::text[]))`
	requestScope = ` AND ($4::text[] IS NULL OR EXISTS (SELECT 1 FROM messages m WHERE m.org_id=r.org_id AND m.request_id=r.id AND (m.author_id = ANY($4) OR m.owner_id = ANY($4))
			UNION ALL SELECT 1 FROM approvals a WHERE a.org_id=r.org_id AND a.requested_by = ANY($4) AND a.task_id IN (SELECT t.id FROM tasks t WHERE t.org_id=r.org_id AND t.request_id=r.id)))
		AND ($5::text[] IS NULL OR COALESCE(r.office_id,'') = ANY($5) OR EXISTS (SELECT 1 FROM tasks t WHERE t.org_id=r.org_id AND t.request_id=r.id AND t.agent_id = ANY($5)))
		AND ($6 = '' OR position(lower($6) in lower(r.text)) > 0)
		AND NOT (COALESCE(r.office_id,'') = ANY({EX}::text[]) OR EXISTS (SELECT 1 FROM tasks t WHERE t.org_id=r.org_id AND t.request_id=r.id AND t.agent_id = ANY({EX}::text[])))
		AND ({OW}::text[] IS NOT NULL)`
	approvalScope = ` AND ($4::text[] IS NULL OR a.requested_by = ANY($4) OR EXISTS (SELECT 1 FROM unnest($4::text[]) p WHERE position(p in a.decisions::text) > 0))
		AND ($5::text[] IS NULL OR a.agent_id = ANY($5) OR a.requested_by = ANY($5))
		AND ($6 = '' OR position(lower($6) in lower(a.title || ' ' || a.details || ' ' || a.action || ' ' || a.note)) > 0)
		AND NOT (a.agent_id = ANY({EX}::text[]))
		AND ({OW}::text[] IS NOT NULL)`
	auditScope = ` AND ($4::text[] IS NULL OR l.actor = ANY($4) OR l.entity_id = ANY($4))
		AND ($5::text[] IS NULL OR l.actor = ANY($5) OR l.entity_id = ANY($5))
		AND ($6 = '' OR position(lower($6) in lower(l.action || ' ' || l.entity || ' ' || l.entity_id || ' ' || COALESCE(l.details::text,''))) > 0)
		AND NOT (l.entity_id = ANY({EX}::text[]))
		AND ({OW}::text[] IS NOT NULL)`
)

var columns = map[string][]string{
	KindConversations: {"fecha", "conversacion", "de", "para", "autor", "tipo", "oficina", "texto"},
	KindRequests:      {"fecha", "id", "estado", "oficina", "costo_usd", "texto"},
	KindApprovals:     {"fecha", "id", "agente", "accion", "titulo", "detalle", "riesgo", "estado", "solicitado_por", "resuelto", "nota", "decisiones"},
	KindAudit:         {"fecha", "actor", "accion", "entidad", "id_entidad", "detalle"},
}

func arr(v []string) any {
	if len(v) == 0 {
		return nil // NULL: no filter
	}
	return v
}

// strs is never nil: "= ANY(NULL)" is NULL and would drop every row of a NOT (...) filter.
func strs(v []string) []string {
	if v == nil {
		return []string{}
	}
	return v
}

func ts(t time.Time) string { return t.UTC().Format(time.RFC3339) }

func (p *PgSource) Count(ctx context.Context, org string, f Filter) (map[string]int, error) {
	out := map[string]int{}
	err := p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		for _, k := range Kinds {
			var n int
			if err := tx.QueryRow(ctx, bind(queries[k].count, false), org, f.From, f.To, arr(f.PersonIDs), arr(f.DeptIDs), f.Text, strs(f.ExcludeIDs), strs(f.ChatOwners)).Scan(&n); err != nil {
				return err
			}
			out[k] = n
		}
		return nil
	})
	return out, err
}

func (p *PgSource) Rows(ctx context.Context, org string, f Filter, kind string, limit int) (Table, error) {
	q, ok := queries[kind]
	if !ok {
		return Table{}, invalid("unknown kind %q", kind)
	}
	t := Table{Columns: columns[kind], Rows: [][]string{}}
	err := p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		rows, err := tx.Query(ctx, bind(q.rows, true), org, f.From, f.To, arr(f.PersonIDs), arr(f.DeptIDs), f.Text, limit, strs(f.ExcludeIDs), strs(f.ChatOwners))
		if err != nil {
			return err
		}
		defer rows.Close()
		for rows.Next() {
			var r []string
			switch kind {
			case KindConversations:
				var when time.Time
				var conv, from, to, author, k, office, text string
				if err := rows.Scan(&when, &conv, &from, &to, &author, &k, &office, &text); err != nil {
					return err
				}
				r = []string{ts(when), conv, from, to, author, k, office, text}
			case KindRequests:
				var when time.Time
				var id, status, office, cost, text string
				if err := rows.Scan(&when, &id, &status, &office, &cost, &text); err != nil {
					return err
				}
				r = []string{ts(when), id, status, office, cost, text}
			case KindApprovals:
				var when time.Time
				var resolved *time.Time
				var id, agent, action, title, details, risk, status, by, note string
				var dec []byte
				if err := rows.Scan(&when, &id, &agent, &action, &title, &details, &risk, &status, &by, &resolved, &note, &dec); err != nil {
					return err
				}
				res := ""
				if resolved != nil {
					res = ts(*resolved)
				}
				var compact json.RawMessage
				if json.Unmarshal(dec, &compact) != nil {
					compact = nil
				}
				r = []string{ts(when), id, agent, action, title, details, risk, status, by, res, note, string(compact)}
			case KindAudit:
				var when time.Time
				var actor, action, entity, eid, details string
				if err := rows.Scan(&when, &actor, &action, &entity, &eid, &details); err != nil {
					return err
				}
				r = []string{ts(when), actor, action, entity, eid, details}
			}
			t.Rows = append(t.Rows, r)
		}
		return rows.Err()
	})
	return t, err
}

// PrivateOwners implements PrivateOwnerLister: the owners of the personal chats (private threads) the filter matches,
// the personal chats of nobody else counted. At most 500: an owner beyond that is simply not readable.
func (p *PgSource) PrivateOwners(ctx context.Context, org string, f Filter) ([]string, error) {
	out := []string{}
	err := p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		q := strings.NewReplacer("{EX}", "$7", "{OW}", "ARRAY[m.owner_id]").Replace(`SELECT DISTINCT m.owner_id FROM messages m WHERE m.org_id=$1 AND ` +
			fmt.Sprintf(common, "m.ts") + messageScope + ` AND m.owner_id <> '' ORDER BY m.owner_id LIMIT 500`)
		rows, err := tx.Query(ctx, q, org, f.From, f.To, arr(f.PersonIDs), arr(f.DeptIDs), f.Text, strs(f.ExcludeIDs))
		if err != nil {
			return err
		}
		defer rows.Close()
		for rows.Next() {
			var o string
			if err := rows.Scan(&o); err != nil {
				return err
			}
			out = append(out, o)
		}
		return rows.Err()
	})
	return out, err
}

var _ PrivateOwnerLister = (*PgSource)(nil)
