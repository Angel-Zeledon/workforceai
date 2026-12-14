package database

import (
	"strings"

	pgquery "github.com/wasilibs/go-pgquery"
	"google.golang.org/protobuf/reflect/protoreflect"

	"aiworkforce/backend/internal/connections"
)

// The statement is parsed with PostgreSQL's own parser (libpg_query compiled to WebAssembly and run by wazero: pure
// Go, so the server still builds with CGO_ENABLED=0). A word filter can be fooled by spelling (comments, unicode
// escapes, dollar quoting, odd casing); the syntax tree cannot: whatever the text looks like, the tree says what
// the server will run.

// forbiddenFuncs are functions refused by name (any schema): sleeping, reaching another server or the server's
// files, large objects, changing settings or sequences, signalling backends, running SQL given as text (which would
// slip past this check), replication and backups. A user-defined function that writes still fails: the
// transaction is READ ONLY.
var forbiddenFuncs = map[string]bool{
	"set_config": true, "nextval": true, "setval": true, "pg_terminate_backend": true, "pg_cancel_backend": true,
	"pg_reload_conf": true, "pg_rotate_logfile": true, "pg_notify": true, "pg_stat_file": true, "pg_switch_wal": true,
	"pg_switch_xlog": true, "pg_promote": true, "pg_start_backup": true, "pg_stop_backup": true, "loread": true,
	"lowrite": true, "pg_log_backend_memory_contexts": true, "pg_import_system_collations": true, "txid_current": true,
	"pg_current_xact_id": true, "pg_logical_emit_message": true, "pg_export_snapshot": true,
}

var forbiddenFuncPrefixes = []string{"pg_sleep", "dblink", "lo_", "pg_read_", "pg_ls_", "pg_file_", "pg_advisory", "pg_try_advisory",
	"query_to_xml", "table_to_xml", "cursor_to_xml", "database_to_xml", "schema_to_xml", "pg_logical_", "pg_create_", "pg_drop_",
	"pg_replication_", "pg_backup_", "pg_wal_replay_", "pg_stat_reset"}

func forbiddenFunc(name string) bool {
	name = strings.ToLower(name)
	if forbiddenFuncs[name] {
		return true
	}
	for _, p := range forbiddenFuncPrefixes {
		if strings.HasPrefix(name, p) {
			return true
		}
	}
	return false
}

// writingNodes are the tree nodes that change data, lock rows or run other statements: none may appear anywhere in the
// tree (a data-modifying CTE, SELECT INTO or FOR UPDATE included).
var writingNodes = map[protoreflect.Name]bool{
	"InsertStmt": true, "UpdateStmt": true, "DeleteStmt": true, "MergeStmt": true, "LockingClause": true, "IntoClause": true,
	"CallStmt": true, "DoStmt": true, "CopyStmt": true, "ExecuteStmt": true, "PrepareStmt": true, "ExplainStmt": true,
	"VariableSetStmt": true, "TransactionStmt": true, "CreateStmt": true, "CreateTableAsStmt": true, "RefreshMatViewStmt": true,
	"ListenStmt": true, "NotifyStmt": true, "LockStmt": true, "TruncateStmt": true, "DropStmt": true, "AlterTableStmt": true,
	"GrantStmt": true, "VacuumStmt": true, "DeclareCursorStmt": true, "FetchStmt": true, "ClosePortalStmt": true,
}

// checkAST accepts exactly one SELECT statement.
func checkAST(sql string) error {
	res, err := pgquery.Parse(sql)
	if err != nil {
		return &connections.ProviderError{Code: CodeSQLInvalid}
	}
	if len(res.Stmts) == 0 {
		return &connections.ProviderError{Code: CodeSQLEmpty}
	}
	if len(res.Stmts) > 1 {
		return &connections.ProviderError{Code: CodeSQLMultiple}
	}
	top := res.Stmts[0].GetStmt()
	// EXPLAIN of a SELECT shows the plan without running it, so it is a read; EXPLAIN ANALYZE runs the statement, so it is
	// refused like anything that is not a plain read.
	if ex := top.GetExplainStmt(); ex != nil {
		for _, o := range ex.GetOptions() {
			if d := o.GetDefElem(); d != nil && strings.EqualFold(d.GetDefname(), "analyze") {
				return &connections.ProviderError{Code: CodeSQLNotReadOnly}
			}
		}
		top = ex.GetQuery()
	}
	if top == nil || top.GetSelectStmt() == nil {
		return &connections.ProviderError{Code: CodeSQLNotReadOnly}
	}
	code := ""
	var walk func(m protoreflect.Message)
	walk = func(m protoreflect.Message) {
		if code != "" || !m.IsValid() {
			return
		}
		md := m.Descriptor()
		if writingNodes[md.Name()] {
			code = CodeSQLNotReadOnly
			return
		}
		if md.Name() == "FuncCall" {
			if fd := md.Fields().ByName("funcname"); fd != nil {
				l := m.Get(fd).List()
				// the last part is the function (the ones before are its schema): refuse by it, whatever the schema
				if n := l.Len(); n > 0 && forbiddenFunc(funcPart(l.Get(n-1).Message())) {
					code = CodeSQLForbiddenFunc
					return
				}
			}
		}
		m.Range(func(fd protoreflect.FieldDescriptor, v protoreflect.Value) bool {
			switch {
			case fd.IsMap():
			case fd.IsList() && fd.Message() != nil:
				l := v.List()
				for i := 0; i < l.Len() && code == ""; i++ {
					walk(l.Get(i).Message())
				}
			case fd.Message() != nil:
				walk(v.Message())
			}
			return code == ""
		})
	}
	walk(top.ProtoReflect())
	if code != "" {
		return &connections.ProviderError{Code: code}
	}
	return nil
}

// funcPart reads the name out of the "String" node of a function name.
func funcPart(n protoreflect.Message) string {
	// a Node wraps its variant in a oneof: find the String message inside
	var out string
	n.Range(func(fd protoreflect.FieldDescriptor, v protoreflect.Value) bool {
		if fd.Message() != nil && fd.Message().Name() == "String" {
			s := v.Message()
			if sv := s.Descriptor().Fields().ByName("sval"); sv != nil {
				out = s.Get(sv).String()
			}
		}
		return true
	})
	return out
}
