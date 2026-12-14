package database

import "testing"

// Attempts to slip a write or a side effect past the check. Every one must be refused, whatever the spelling.
func TestCheckSQLAttacks(t *testing.T) {
	bad := map[string]string{
		"SELECT 1 /* ok */; DELETE FROM t":                      CodeSQLMultiple,
		"SELECT 1 -- x\n; DROP TABLE t":                         CodeSQLMultiple,
		"/**/ DELETE /**/ FROM t":                               CodeSQLNotReadOnly,
		"WITH d AS (DELETE FROM t RETURNING *) SELECT * FROM d": CodeSQLNotReadOnly,
		"WITH r AS (SELECT 1) UPDATE t SET a=1":                 CodeSQLNotReadOnly,
		"SELECT * FROM (SELECT 1) x WHERE a IN (WITH d AS (INSERT INTO t VALUES (1) RETURNING a) SELECT a FROM d)": CodeSQLNotReadOnly,
		"SELECT (SELECT pg_sleep(10))":                                      CodeSQLForbiddenFunc,
		"SELECT * FROM t WHERE a IN (SELECT lo_unlink(1))":                  CodeSQLForbiddenFunc,
		"SELECT pg_catalog.set_config('a','b',false)":                       CodeSQLForbiddenFunc,
		`SELECT U&"pg_sleep"(1)`:                                            CodeSQLForbiddenFunc,
		`SELECT U&"pg\005fsleep"(1)`:                                        CodeSQLForbiddenFunc,
		"SELECT PG_SLEEP(1)":                                                CodeSQLForbiddenFunc,
		"SELECT * FROM generate_series(1,2) g, LATERAL pg_read_file('x') f": CodeSQLForbiddenFunc,
		"SELECT * INTO TEMP x FROM t":                                       CodeSQLNotReadOnly,
		"SELECT * FROM t FOR UPDATE SKIP LOCKED":                            CodeSQLNotReadOnly,
		"SHOW ALL":                                                          CodeSQLNotReadOnly,
		"SELECT 1; SELECT 2":                                                CodeSQLMultiple,
		"CREATE TABLE x AS SELECT 1":                                        CodeSQLNotReadOnly,
		"SELECT 1 UNION SELECT (SELECT nextval('s'))":                       CodeSQLForbiddenFunc,
		"SELECT * FROM t WHERE x = ANY(ARRAY(SELECT dblink_exec('a','b')))": CodeSQLForbiddenFunc,
	}
	for in, want := range bad {
		if _, err := CheckSQL(in); code(err) != want {
			t.Errorf("%q: code %q, want %q", in, code(err), want)
		}
	}
	ok := []string{
		"SELECT 'DELETE FROM t; DROP TABLE x' AS note",
		"SELECT /* DROP TABLE t; */ 1",
		"SELECT \"delete\", \"do\" FROM t",
		"WITH a AS (SELECT 1) , b AS (SELECT * FROM a) SELECT * FROM b",
		"SELECT * FROM t WHERE a = $1 ORDER BY 1 LIMIT 10 OFFSET 5",
		"SELECT count(*) FILTER (WHERE a > 1), sum(b) OVER (PARTITION BY c) FROM t GROUP BY c",
		"SELECT E'\\x44ELETE' AS lit",
	}
	for _, in := range ok {
		if _, err := CheckSQL(in); err != nil {
			t.Errorf("%q refused: %v", in, err)
		}
	}
}

func TestExplainIsAReadButExplainAnalyzeIsNot(t *testing.T) {
	for q, ok := range map[string]bool{
		"EXPLAIN SELECT * FROM customers":                                       true,
		"explain (format json) select 1":                                        true,
		"EXPLAIN ANALYZE SELECT * FROM customers":                               false,
		"EXPLAIN (ANALYZE true) SELECT 1":                                       false,
		"EXPLAIN (analyze) DELETE FROM customers":                               false,
		"EXPLAIN DELETE FROM customers":                                         false,
		"EXPLAIN SELECT pg_sleep(10)":                                           false,
		"EXPLAIN WITH d AS (DELETE FROM customers RETURNING *) SELECT * FROM d": false,
	} {
		if _, err := CheckSQL(q); (err == nil) != ok {
			t.Errorf("%q: err=%v, want ok=%v", q, err, ok)
		}
	}
}
