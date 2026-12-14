package warehouse

import (
	"strings"
	"testing"

	"aiworkforce/backend/internal/connections"
)

func code(err error) string {
	if err == nil {
		return ""
	}
	return connections.Classify(err).Code
}

func TestCheckSQLAccepts(t *testing.T) {
	all := []dialect{dialectSnowflake, dialectBigQuery, dialectDatabricks}
	ok := []string{
		"SELECT 1",
		"select * from t where a = 'x;y' and b = \"c;d\"",
		"WITH a AS (SELECT 1 AS x) SELECT * FROM a;",
		"SELECT 1;;  ",
		"(SELECT 1) UNION ALL (SELECT 2)",
		"SHOW TABLES",
		"DESCRIBE TABLE sales.orders",
		"DESC orders",
		"EXPLAIN SELECT * FROM t",
		"SELECT 'it''s' AS a -- trailing comment",
		"SELECT /* ; drop table t */ 1",
		"SELECT \"update\" FROM t",
		"SELECT truncate(1.234, 1), get(v, 'a') FROM t",
		"SELECT replace(name, 'a', 'b') FROM t",
		"SELECT regexp_replace(a, '\\\\d+', '') FROM t",
	}
	for _, d := range all {
		for _, q := range ok {
			if _, err := checkSQL(d, q); err != nil {
				t.Errorf("dialect %d: %q refused: %s", d, q, code(err))
			}
		}
	}
	if _, err := checkSQL(dialectBigQuery, "SELECT `my-proj.ds.t`.a FROM `my-proj.ds.t`"); err != nil {
		t.Errorf("backticks: %s", code(err))
	}
	if _, err := checkSQL(dialectSnowflake, "SELECT 1 // a comment ; drop table t"); err != nil {
		t.Errorf("snowflake // comment: %s", code(err))
	}
	if _, err := checkSQL(dialectBigQuery, "SELECT 1 # a comment ; drop table t"); err != nil {
		t.Errorf("bigquery # comment: %s", code(err))
	}
}

func TestCheckSQLTrailingSemicolonsAreCut(t *testing.T) {
	got, err := checkSQL(dialectDatabricks, "SELECT 1 ; ;")
	if err != nil || got != "SELECT 1" {
		t.Fatalf("got %q %v", got, err)
	}
}

func TestCheckSQLRefuses(t *testing.T) {
	cases := []struct{ q, want string }{
		{"", CodeSQLEmpty},
		{"  ;  ", CodeSQLEmpty},
		{strings.Repeat("a", MaxSQLChars+1), CodeSQLTooLong},
		{"SELECT 1; SELECT 2", CodeSQLMultiple},
		{"SELECT 1; DROP TABLE t", CodeSQLMultiple},
		{"INSERT INTO t VALUES (1)", CodeSQLNotReadOnly},
		{"UPDATE t SET a = 1", CodeSQLNotReadOnly},
		{"DELETE FROM t", CodeSQLNotReadOnly},
		{"MERGE INTO t USING s ON 1=1 WHEN MATCHED THEN DELETE", CodeSQLNotReadOnly},
		{"CREATE TABLE t AS SELECT 1", CodeSQLNotReadOnly},
		{"DROP TABLE t", CodeSQLNotReadOnly},
		{"TRUNCATE TABLE t", CodeSQLNotReadOnly},
		{"GRANT SELECT ON t TO r", CodeSQLNotReadOnly},
		{"CALL my_proc()", CodeSQLNotReadOnly},
		{"USE ROLE accountadmin", CodeSQLNotReadOnly},
		{"SET x = 1", CodeSQLNotReadOnly},
		{"COPY INTO @s FROM t", CodeSQLNotReadOnly},
		{"EXPLAIN ANALYZE SELECT 1", CodeSQLNotReadOnly},
		{"WITH a AS (SELECT 1) INSERT INTO t SELECT * FROM a", CodeSQLNotReadOnly},
		{"WITH a AS (SELECT 1) DELETE FROM t", CodeSQLNotReadOnly},
		{"EXPLAIN DELETE FROM t", CodeSQLNotReadOnly},
		{"SELECT * INTO t2 FROM t", CodeSQLNotReadOnly},
		{"SELECT system$cancel_all_queries(1)", CodeSQLForbiddenFunc},
		{"SELECT SYSTEM$WAIT(100)", CodeSQLForbiddenFunc},
		{"SELECT * FROM EXTERNAL_QUERY('c', 'select 1')", CodeSQLForbiddenFunc},
		{"SELECT http_request(1)", CodeSQLForbiddenFunc},
		{"SELECT * FROM read_files('s3://b/x')", CodeSQLForbiddenFunc},
		{"SELECT 'unterminated", CodeSQLInvalid},
		{"SELECT 1 /* unterminated", CodeSQLInvalid},
		{"SELECT 1\x00", CodeSQLInvalid},
	}
	for _, d := range []dialect{dialectSnowflake, dialectBigQuery, dialectDatabricks} {
		for _, c := range cases {
			_, err := checkSQL(d, c.q)
			if code(err) != c.want {
				t.Errorf("dialect %d: %q: got %q want %q", d, c.q, code(err), c.want)
			}
		}
	}
}

// A backslash may or may not escape a quote depending on the warehouse: a second statement hidden behind one must
// be seen under both readings.
func TestCheckSQLBackslashCannotHideAStatement(t *testing.T) {
	q := `SELECT 'a\'; DROP TABLE t; --'`
	for _, d := range []dialect{dialectSnowflake, dialectBigQuery, dialectDatabricks} {
		if _, err := checkSQL(d, q); err == nil {
			t.Errorf("dialect %d accepted %q", d, q)
		}
	}
}

// A comment marker of another dialect is not a comment: it must not hide the words after it.
func TestCheckSQLForeignCommentMarkersHideNothing(t *testing.T) {
	if _, err := checkSQL(dialectDatabricks, "SELECT 1 # x\n; DROP TABLE t"); err == nil {
		t.Error("databricks: # is not a comment")
	}
	if _, err := checkSQL(dialectBigQuery, "SELECT 1 // x\n; DROP TABLE t"); err == nil {
		t.Error("bigquery: // is not a comment")
	}
	// the words after an unterminated-looking block comment end are still checked
	if _, err := checkSQL(dialectSnowflake, "SELECT 1 /* /* */ ; DROP TABLE t */"); err == nil {
		t.Error("nested block comments are not trusted")
	}
}
