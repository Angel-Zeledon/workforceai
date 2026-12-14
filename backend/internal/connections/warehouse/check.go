package warehouse

import (
	"strings"

	"aiworkforce/backend/internal/connections"
)

// Stable codes of a refused statement. They are the same strings the PostgreSQL database source uses, so the UI,
// the gateway and the agents treat them alike.
const (
	CodeSQLEmpty         = "sql_empty"
	CodeSQLTooLong       = "sql_too_long"
	CodeSQLInvalid       = "sql_invalid"
	CodeSQLMultiple      = "sql_multiple_statements"
	CodeSQLNotReadOnly   = "sql_not_read_only"
	CodeSQLForbiddenFunc = "sql_forbidden_function"
	CodeSQLTimeout       = "sql_timeout"
)

// MaxSQLChars bounds the text of one statement.
const MaxSQLChars = 20000

// LIMIT OF THIS CHECK (read before trusting it). The PostgreSQL source validates with a lexer that follows
// PostgreSQL's rules exactly. The three cloud warehouses speak three different SQL dialects (Snowflake, GoogleSQL,
// Spark SQL) and the repository has no parser for any of them, so this check is deliberately CONSERVATIVE and
// LEXICAL, not a parser:
//
//   - exactly one statement (a ';' anywhere but at the very end is refused);
//   - the first word must be SELECT, WITH, SHOW, DESCRIBE/DESC, EXPLAIN or VALUES (EXPLAIN ANALYZE is refused);
//   - every write or session word (INSERT, UPDATE, DELETE, MERGE, CREATE, DROP, ALTER, TRUNCATE, GRANT, COPY, CALL,
//     SET, USE, INTO, ...) is refused anywhere outside literals, quoted identifiers and comments, so it cannot hide
//     inside WITH ... or EXPLAIN ...;
//   - functions that reach outside the warehouse (SYSTEM$..., EXTERNAL_QUERY, HTTP_REQUEST, REFLECT, READ_FILES...)
//     are refused by name.
//
// Because each dialect escapes quotes differently (backslash or not), the statement is scanned twice, once taking
// the backslash as an escape and once not; it is accepted only if BOTH readings pass, so a literal can never hide a
// second statement whichever reading the warehouse uses. Comment markers are dialect specific ("//" only for
// Snowflake, "#" only for BigQuery) and block comments never nest: whatever the check reads as code that the server
// reads as a comment is checked too (stricter), never the other way round. It can therefore refuse some valid
// queries (a column called INTO or UPDATE must be quoted), but it is not a proof of read-only: the hard lock is
// the warehouse itself. Give every connection a read-only role (Snowflake), a read-only OAuth scope (BigQuery:
// this provider asks only for bigquery.readonly) or a token without write privileges (Databricks). The result is
// capped on rows, bytes and time on our side whatever the warehouse does.

type dialect int

const (
	dialectSnowflake dialect = iota
	dialectBigQuery
	dialectDatabricks
)

var firstWords = map[string]bool{"select": true, "with": true, "show": true, "describe": true, "desc": true, "explain": true, "values": true}

var forbiddenWords = map[string]bool{
	"insert": true, "update": true, "delete": true, "merge": true, "create": true, "alter": true, "drop": true,
	"truncate": true, "grant": true, "revoke": true, "copy": true, "call": true, "execute": true, "exec": true,
	"set": true, "unset": true, "use": true, "begin": true, "commit": true, "rollback": true, "declare": true,
	"into": true, "analyze": true, "analyse": true, "undrop": true, "get": true, "put": true,
}

// words that are also scalar functions: allowed only when called like a function, name(
var functionForms = map[string]bool{"truncate": true, "get": true, "set": false}

var forbiddenFuncs = map[string]bool{
	"external_query": true, "external_object_transform": true, "http_request": true, "reflect": true, "try_reflect": true,
	"java_method": true, "ai_query": true, "generate_text": true, "generate_embedding": true, "get_presigned_url": true,
	"get_stage_location": true, "build_stage_file_url": true, "build_scoped_file_url": true,
}

var forbiddenFuncPrefixes = []string{"system$", "read_", "cloud_files", "pg_sleep"}

func forbiddenFunc(name string) bool {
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

type token struct {
	kind byte // 'w' word or number, 'p' one punctuation character, 's' literal or quoted identifier
	text string
	pos  int
}

func isWordChar(c byte) bool {
	return c == '_' || c == '$' || c >= 0x80 || (c >= '0' && c <= '9') || (c|0x20 >= 'a' && c|0x20 <= 'z')
}

// scan tokenizes q. backslash says whether a backslash escapes the next character inside a literal.
func scan(d dialect, q string, backslash bool) ([]token, error) {
	bad := &connections.ProviderError{Code: CodeSQLInvalid}
	var out []token
	for i := 0; i < len(q); {
		c := q[i]
		switch {
		case c == ' ' || c == '\t' || c == '\n' || c == '\r' || c == '\f' || c == '\v':
			i++
		case c == '-' && i+1 < len(q) && q[i+1] == '-',
			c == '/' && i+1 < len(q) && q[i+1] == '/' && d == dialectSnowflake,
			c == '#' && d == dialectBigQuery:
			for i < len(q) && q[i] != '\n' {
				i++
			}
		case c == '/' && i+1 < len(q) && q[i+1] == '*':
			end := strings.Index(q[i+2:], "*/")
			if end < 0 {
				return nil, bad
			}
			i += 2 + end + 2
		case c == '\'' || c == '"' || c == '`':
			j := i + 1
			closed := false
			for j < len(q) {
				if backslash && q[j] == '\\' {
					j += 2
					continue
				}
				if q[j] == c {
					if j+1 < len(q) && q[j+1] == c {
						j += 2
						continue
					}
					closed = true
					j++
					break
				}
				j++
			}
			if !closed {
				return nil, bad
			}
			out = append(out, token{'s', "", i})
			i = j
		case isWordChar(c):
			j := i
			for j < len(q) && isWordChar(q[j]) {
				j++
			}
			out = append(out, token{'w', strings.ToLower(q[i:j]), i})
			i = j
		default:
			out = append(out, token{'p', string(c), i})
			i++
		}
	}
	return out, nil
}

// vet applies the word rules to the tokens of ONE statement (trailing semicolons already removed).
func vet(toks []token) error {
	first := ""
	for _, t := range toks {
		if t.kind == 'p' && t.text == "(" {
			continue
		}
		if t.kind == 'w' {
			first = t.text
		}
		break
	}
	if !firstWords[first] {
		return &connections.ProviderError{Code: CodeSQLNotReadOnly}
	}
	for i, t := range toks {
		if t.kind == 'p' && t.text == ";" {
			return &connections.ProviderError{Code: CodeSQLMultiple}
		}
		if t.kind != 'w' {
			continue
		}
		call := i+1 < len(toks) && toks[i+1].kind == 'p' && toks[i+1].text == "("
		if forbiddenWords[t.text] && !(call && functionForms[t.text]) {
			return &connections.ProviderError{Code: CodeSQLNotReadOnly}
		}
		if (call || strings.HasPrefix(t.text, "system$")) && forbiddenFunc(t.text) {
			return &connections.ProviderError{Code: CodeSQLForbiddenFunc}
		}
	}
	return nil
}

// checkSQL accepts ONE read statement of the dialect and returns it without its trailing semicolons.
func checkSQL(d dialect, q string) (string, error) {
	if strings.TrimSpace(q) == "" {
		return "", &connections.ProviderError{Code: CodeSQLEmpty}
	}
	if len(q) > MaxSQLChars {
		return "", &connections.ProviderError{Code: CodeSQLTooLong}
	}
	if strings.IndexByte(q, 0) >= 0 {
		return "", &connections.ProviderError{Code: CodeSQLInvalid}
	}
	cut := -1
	for _, bs := range []bool{true, false} {
		toks, err := scan(d, q, bs)
		if err != nil {
			return "", err
		}
		end := len(toks)
		for end > 0 && toks[end-1].kind == 'p' && toks[end-1].text == ";" {
			end--
		}
		if end == 0 {
			return "", &connections.ProviderError{Code: CodeSQLEmpty}
		}
		c := len(q)
		if end < len(toks) {
			c = toks[end].pos
		}
		if cut >= 0 && cut != c {
			return "", &connections.ProviderError{Code: CodeSQLInvalid} // the two readings disagree on where the statement ends
		}
		cut = c
		if err := vet(toks[:end]); err != nil {
			return "", err
		}
	}
	return strings.TrimSpace(q[:cut]), nil
}
