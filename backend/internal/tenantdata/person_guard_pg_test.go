package tenantdata_test

import (
	"context"
	"testing"

	"aiworkforce/backend/internal/tenantdata"
)

// TestPGGuardPersonColumns: on the fully migrated schema every column that looks like a reference to a person is
// classified for the export and erasure of one person (owned, de-attributed, automatic attribution or not a person),
// every foreign key to users from organization data has a rule, the rules name columns that exist, and the deletion
// order has no cycle.
func TestPGGuardPersonColumns(t *testing.T) {
	e := setup(t)
	sc, err := tenantdata.Discover(context.Background(), e.owner)
	must(t, err)
	if u := sc.UnclassifiedPersonColumns(); len(u) != 0 {
		t.Errorf("columns that look like a reference to a person and are classified nowhere: %v\n"+
			"decide for each: tenantdata.PersonOwned (the row is theirs: deleted), PersonAttribs (the record stays, the person is replaced by the pseudonym) or NotPersonColumns (with the reason)", u)
	}
	if s := sc.StalePersonRules(); len(s) != 0 {
		t.Errorf("person rules naming a table or column that does not exist: %v", s)
	}
	if s := sc.StaleMentionColumns(); len(s) != 0 {
		t.Errorf("mention columns that do not exist: %v", s)
	}
	if f := sc.UsersReferencedByFK(); len(f) != 0 {
		t.Errorf("organization tables with a foreign key to users and no PersonOwned rule: %v", f)
	}
	order, err := sc.PersonDeleteOrder()
	must(t, err)
	if len(order) < 20 {
		t.Fatalf("only %d tables are deleted for a person", len(order))
	}
	for _, st := range order {
		if st.Name == tenantdata.OrgTable || st.Name == "audit_logs" {
			t.Errorf("%s must never be deleted for a person", st.Name)
		}
	}
	if len(sc.PersonAttribSteps()) < 100 {
		t.Errorf("only %d attribution steps: the automatic *_by columns are not found", len(sc.PersonAttribSteps()))
	}
	var names []string
	for _, st := range order {
		names = append(names, st.Name)
	}
	t.Logf("deleted for a person: %d tables %v; de-attributed: %d columns", len(order), names, len(sc.PersonAttribSteps()))
}
