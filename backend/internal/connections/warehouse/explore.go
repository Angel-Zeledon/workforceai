package warehouse

import (
	"context"
	"time"

	"aiworkforce/backend/internal/connections"
)

// Admin screens (Settings > Connections > View tables / test query): the same two operations the agents get, with
// the shapes of the database source (connections.DBSchema, connections.DBResult), under exactly the same rules and
// caps. Warehouse providers satisfy connections.WarehouseExplorer.

var _ connections.WarehouseExplorer = (*Provider)(nil)

// ExploreSchema lists the tables and columns the credential may read, optionally narrowed to one schema (dataset)
// and/or one table.
func (p *Provider) ExploreSchema(ctx context.Context, h connections.Handle, f connections.SchemaFilter) (connections.DBSchema, error) {
	if h.Mode == connections.ModeSimulated {
		return connections.DBSchema{Tables: []connections.DBTable{
			{Schema: "public", Name: "customers", Kind: "table", RowsEstimate: -1, Columns: []connections.DBColumn{{Name: "id", Type: "integer"}, {Name: "name", Type: "text"}, {Name: "city", Type: "text"}}},
			{Schema: "public", Name: "orders", Kind: "table", RowsEstimate: -1, Columns: []connections.DBColumn{{Name: "id", Type: "integer"}, {Name: "customer_id", Type: "integer"}, {Name: "total", Type: "numeric"}}},
		}}, nil
	}
	var res result
	err := p.withBackend(ctx, h, func(b backend) error {
		q, err := b.schemaSQL(f.Schema, f.Table)
		if err != nil {
			return err
		}
		cctx, cancel := context.WithTimeout(ctx, p.Limits.StatementTimeout)
		defer cancel()
		r, err := b.run(cctx, q)
		res = r
		return err
	})
	res, msg, err := p.finish(res, err)
	if err != nil {
		return connections.DBSchema{}, err
	}
	if msg != "" {
		return connections.DBSchema{}, &connections.ProviderError{Code: CodeQueryFailed}
	}
	return structTables(res), nil
}

// ExploreQuery runs one test query by hand. A statement the warehouse refuses comes back inside the result (Error),
// like the database source, so the screen can show the reason without treating it as a failure of the call.
func (p *Provider) ExploreQuery(ctx context.Context, h connections.Handle, sql string) (connections.DBResult, error) {
	start := time.Now()
	res, msg, err := p.Query(ctx, h, sql)
	if err != nil {
		return connections.DBResult{}, err
	}
	out := connections.DBResult{Columns: []connections.DBField{}, Rows: [][]*string{}, ElapsedMS: int(time.Since(start).Milliseconds())}
	if msg != "" {
		out.Error = &connections.DBError{SQLState: CodeQueryFailed, Message: connections.Truncate(msg, 600)}
		return out, nil
	}
	for _, c := range res.Columns {
		out.Columns = append(out.Columns, connections.DBField{Name: c.Name, Type: c.Type})
	}
	out.Rows = append(out.Rows, res.Rows...)
	out.RowCount, out.Truncated, out.TruncatedBy = len(res.Rows), res.Truncated, res.TruncatedBy
	return out, nil
}

// structTables turns the rows (schema, table, column, type) of a metadata statement into tables with columns. A bare
// list of datasets (no table, no column) becomes tables of kind "schema" with no columns.
func structTables(res result) connections.DBSchema {
	cell := func(r []*string, i int) string {
		if i < len(r) && r[i] != nil {
			return *r[i]
		}
		return ""
	}
	out := connections.DBSchema{Tables: []connections.DBTable{}}
	idx := map[string]int{}
	for _, r := range res.Rows {
		sc, tb, col, typ := cell(r, 0), cell(r, 1), cell(r, 2), cell(r, 3)
		key := sc + "." + tb
		i, ok := idx[key]
		if !ok {
			if len(out.Tables) >= MaxTables {
				out.Truncated = true
				continue
			}
			kind := "table"
			if tb == "" {
				kind = "schema"
			}
			out.Tables = append(out.Tables, connections.DBTable{Schema: sc, Name: tb, Kind: kind, RowsEstimate: -1, Columns: []connections.DBColumn{}})
			i = len(out.Tables) - 1
			idx[key] = i
		}
		if col != "" {
			out.Tables[i].Columns = append(out.Tables[i].Columns, connections.DBColumn{Name: col, Type: typ})
		}
	}
	if res.Truncated {
		out.Truncated = true
	}
	return out
}
