package tenantdata

import (
	"fmt"
	"os"
	"path/filepath"
	"regexp"
	"sort"
	"strings"
	"testing"
)

// TestPersonColumnClassification: the guard that makes a new column that references a person fail until somebody
// decides what an erasure does with it.
func TestPersonColumnClassification(t *testing.T) {
	s := NewSchema(map[string][]Column{
		"organizations": cols("id", "org_id", "name"),
		"users":         cols("id", "email"),
		"notes":         cols("org_id", "id", "created_by", "reviewed_user", "body"),
		"chat_reads":    cols("org_id", "key", "user_id"),
		"approvals":     cols("org_id", "id", "approver_ref", "requested_by"),
		"jsonb_doc":     cols("org_id", "id", "created_by:jsonb", "author:jsonb"),
		"reports":       cols("org_id", "id", "owner_email", "title"),
	}, []FK{
		{Child: "chat_reads", Parent: "organizations", ChildCols: []string{"org_id"}, ParentCols: []string{"id"}},
	})
	got := s.UnclassifiedPersonColumns()
	want := []string{"notes.reviewed_user", "reports.owner_email"}
	if strings.Join(got, ",") != strings.Join(want, ",") {
		t.Fatalf("unclassified person columns = %v, want %v", got, want)
	}
	if PersonColumnClass("notes", Column{Name: "created_by", Type: "text"}) != PersonStateAuto {
		t.Error("created_by must be an automatic attribution")
	}
	if PersonColumnClass("chat_reads", Column{Name: "user_id", Type: "text"}) != PersonStateOwned {
		t.Error("chat_reads.user_id must be owned by the person")
	}
	if PersonColumnClass("approvals", Column{Name: "approver_ref", Type: "text"}) != PersonStateAttrib {
		t.Error("approvals.approver_ref must be de-attributed")
	}
	if PersonColumnClass("agent_credentials", Column{Name: "subject", Type: "text"}) != PersonStateNotPerson {
		t.Error("agent_credentials.subject is not a person")
	}
}

// TestPersonScopeSQL: owned tables select their rows by the rule; a table that hangs from an owned table through a
// foreign key is selected through its parent, so a new child table is erased with the person automatically.
func TestPersonScopeSQL(t *testing.T) {
	s := NewSchema(map[string][]Column{
		"organizations":  cols("id", "org_id", "name"),
		"conversations":  cols("org_id", "id", "owner_id"),
		"cv_attachments": cols("conv_org", "conv_id", "file"), // no org_id: hangs from conversations
		"agents":         cols("org_id", "id"),
	}, []FK{
		{Child: "conversations", Parent: "organizations", ChildCols: []string{"org_id"}, ParentCols: []string{"id"}},
		{Child: "agents", Parent: "organizations", ChildCols: []string{"org_id"}, ParentCols: []string{"id"}},
		{Child: "cv_attachments", Parent: "conversations", ChildCols: []string{"conv_org", "conv_id"}, ParentCols: []string{"org_id", "id"}},
	})
	if p, ok := s.PersonOwnedScope("conversations", "t"); !ok || p != "(t.owner_id = $1)" {
		t.Fatalf("conversations scope = %q %v", p, ok)
	}
	p, ok := s.PersonOwnedScope("cv_attachments", "t")
	if !ok || !strings.Contains(p, `FROM "conversations" p0_0 WHERE p0_0."org_id" = t."conv_org" AND p0_0."id" = t."conv_id" AND (p0_0.owner_id = $1)`) {
		t.Fatalf("child scope = %q %v", p, ok)
	}
	if _, ok := s.PersonOwnedScope("agents", "t"); ok {
		t.Fatal("agents have nothing to do with a person")
	}
	order, err := s.PersonDeleteOrder()
	if err != nil {
		t.Fatal(err)
	}
	var names []string
	for _, o := range order {
		names = append(names, o.Name)
	}
	if strings.Join(names, ",") != "cv_attachments,conversations" {
		t.Fatalf("delete order = %v: children first", names)
	}
}

// TestPersonTerms: what identifies the person in free text, and what does not.
func TestPersonTerms(t *testing.T) {
	p := PersonRef{ID: "u-123", Name: "Elena Ramírez Soto", Email: "Elena.R@Acme.test"}
	re := termsOf(p).re()
	for in, want := range map[string]string{
		"Ask Elena Ramírez Soto about it":  "Ask ERASED about it",
		"mail ELENA.R@acme.test now":       "mail ERASED now",
		"owner u-123 approved":             "owner ERASED approved",
		"Elena is a different Elena":       "Elena is a different Elena", // a first name alone is not enough to be sure
		"Elena Ramírez Sotomayor is other": "Elena Ramírez Sotomayor is other",
	} {
		if got := re.ReplaceAllString(in, "ERASED"); got != want {
			t.Errorf("%q -> %q, want %q", in, got, want)
		}
	}
	if termsOf(PersonRef{ID: "x", Name: "Ana"}).name != "" {
		t.Error("a short single name must not be searched in free text")
	}
	if got := scrubJSON(map[string]any{"a": []any{"x Elena.R@acme.test y", float64(3)}, "u-123": "k"}, re, "P"); fmt.Sprint(got) != "map[P:k a:[x P y 3]]" {
		t.Errorf("scrubJSON = %v", got)
	}
}

// TestPseudonymIsKeyedAndStable: the same person under the same key always gets the same pseudonym (the audit entries of
// one erasure agree), and a different key (another erasure, or a destroyed one) gives an unrelated one.
func TestPseudonymIsKeyedAndStable(t *testing.T) {
	k1, k2 := make([]byte, 32), make([]byte, 32)
	k2[0] = 1
	a, b, c := pseudonymOf(k1, "u-1"), pseudonymOf(k1, "u-1"), pseudonymOf(k2, "u-1")
	if a != b || a == c || pseudonymOf(k1, "u-2") == a {
		t.Fatalf("pseudonyms: %s %s %s", a, b, c)
	}
	if !regexp.MustCompile(`^erased-[0-9a-f]{16}$`).MatchString(a) {
		t.Fatalf("pseudonym format: %s", a)
	}
	sealed, err := sealSubject(k1, "u-1")
	if err != nil || len(sealed) < 30 || strings.Contains(string(sealed), "u-1") {
		t.Fatalf("sealed subject: %v %q", err, sealed)
	}
}

// TestMigrationsGuardPerson is the database-free half of TestPGGuardPersonColumns: every column the migrations create
// on organization data that looks like a reference to a person is classified (PersonOwned, PersonAttribs, automatic
// attribution or NotPersonColumns), and every REFERENCES users from organization data has a PersonOwned rule.
func TestMigrationsGuardPerson(t *testing.T) {
	files, err := filepath.Glob("../infrastructure/postgres/migrations/*.sql")
	if err != nil || len(files) == 0 {
		t.Fatalf("migrations not found: %v", err)
	}
	sort.Strings(files)
	createRe := regexp.MustCompile(`(?is)CREATE TABLE IF NOT EXISTS\s+(\w+)\s*\((.*?)\n\);`)
	colRe := regexp.MustCompile(`(?im)^\s+(\w+)\s+(TEXT\[\]|TEXT|JSONB|VARCHAR\(\d+\))\b`)
	alterRe := regexp.MustCompile(`(?i)ALTER TABLE\s+(\w+)\s+ADD COLUMN IF NOT EXISTS\s+(\w+)\s+(TEXT\[\]|TEXT|JSONB)\b`)
	alterOrg := regexp.MustCompile(`(?i)ALTER TABLE\s+(\w+)\s+ADD COLUMN IF NOT EXISTS\s+org_id\b`)
	refRe := regexp.MustCompile(`(?i)REFERENCES\s+(\w+)`)
	orgCol := regexp.MustCompile(`(?im)^\s*org_id\s+TEXT`)
	type colDef struct{ table, name, typ string }
	var defs []colDef
	hasOrg := map[string]bool{}
	refs := map[string][]string{}
	var order []string
	for _, f := range files {
		b, err := os.ReadFile(f)
		if err != nil {
			t.Fatal(err)
		}
		sql := strings.ReplaceAll(string(b), "\r\n", "\n")
		for _, m := range createRe.FindAllStringSubmatch(sql, -1) {
			n := strings.ToLower(m[1])
			order = append(order, n)
			if orgCol.MatchString(m[2]) {
				hasOrg[n] = true
			}
			for _, r := range refRe.FindAllStringSubmatch(m[2], -1) {
				refs[n] = append(refs[n], strings.ToLower(r[1]))
			}
			for _, c := range colRe.FindAllStringSubmatch(m[2], -1) {
				defs = append(defs, colDef{n, strings.ToLower(c[1]), strings.ToLower(c[2])})
			}
		}
		for _, m := range alterOrg.FindAllStringSubmatch(sql, -1) {
			hasOrg[strings.ToLower(m[1])] = true
		}
		for _, m := range alterRe.FindAllStringSubmatch(sql, -1) {
			defs = append(defs, colDef{strings.ToLower(m[1]), strings.ToLower(m[2]), strings.ToLower(m[3])})
		}
	}
	// organization data: org_id, or a foreign key to organization data (a child), transitively; users hang on their own
	scoped := map[string]bool{}
	for n := range hasOrg {
		scoped[n] = true
	}
	for changed := true; changed; {
		changed = false
		for _, n := range order {
			if scoped[n] || n == AccountTable || GlobalTables[n] != "" {
				continue
			}
			for _, r := range refs[n] {
				if scoped[r] {
					scoped[n], changed = true, true
				}
			}
		}
	}
	if len(defs) < 500 {
		t.Fatalf("parsed only %d text columns from the migrations: the parser is broken", len(defs))
	}
	seen := map[string]bool{}
	for _, d := range defs {
		if !scoped[d.table] || GlobalTables[d.table] != "" || seen[d.table+"."+d.name] {
			continue
		}
		seen[d.table+"."+d.name] = true
		typ := d.typ
		if strings.HasPrefix(typ, "varchar") {
			typ = "character varying"
		}
		if !personType(typ) || !personCandidate.MatchString(d.name) {
			continue
		}
		if d.table == AccountTable || PersonColumnClass(d.table, Column{Name: d.name, Type: typ}) != PersonUnclassified {
			continue
		}
		// a user-account table (hangs from users only) is deleted with the account
		t.Errorf("%s.%s looks like a reference to a person and is classified nowhere: add it to tenantdata.PersonOwned (the row is theirs), "+
			"PersonAttribs (the record stays, de-attributed) or NotPersonColumns (with the reason) so that the erasure of one person covers it", d.table, d.name)
	}
	for _, n := range order {
		if !scoped[n] {
			continue
		}
		for _, r := range refs[n] {
			if r != AccountTable {
				continue
			}
			if _, ok := PersonOwned[n]; !ok {
				t.Errorf("table %s references users and has no PersonOwned rule: its rows must go with the person", n)
			}
		}
	}
}
