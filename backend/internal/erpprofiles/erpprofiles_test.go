package erpprofiles

import (
	"testing"

	"aiworkforce/backend/internal/policy"
)

func TestTokensSplitEveryNamingStyle(t *testing.T) {
	for in, want := range map[string]string{
		"PostJournalEntry":     "post_journal_entry",
		"post-journal.entry":   "post_journal_entry",
		"ns_runCustomSuiteQL":  "ns_run_custom_suite_ql",
		"API_JOURNALENTRY_SRV": "api_journalentry_srv",
		"createVendorPayment":  "create_vendor_payment",
	} {
		if got := Normalize(in); got != want {
			t.Errorf("Normalize(%q) = %q, want %q", in, got, want)
		}
	}
}

func TestEveryProfileIsWellFormed(t *testing.T) {
	ids := map[string]bool{}
	for _, p := range List() {
		if p.ID == "" || p.Name == "" || ids[p.ID] {
			t.Fatalf("bad or repeated profile %+v", p)
		}
		ids[p.ID] = true
		if len(p.Fields) == 0 || len(p.Events) == 0 {
			t.Errorf("%s: no field hints or events", p.ID)
		}
		for _, tl := range p.Tools {
			if tl.Kind != Read && tl.Kind != Write {
				t.Errorf("%s/%s: kind %q", p.ID, tl.ID, tl.Kind)
			}
			if tl.Critical && (tl.Kind != Write || tl.Duty == "") {
				t.Errorf("%s/%s: a sensitive tool must be a write with a duty", p.ID, tl.ID)
			}
			// the alias and the verb reading must agree: an alias that reads as a write is not a read
			for _, a := range tl.Aliases {
				r := Classify(p.ID, a, "")
				if r.Kind != tl.Kind {
					t.Errorf("%s: alias %q is declared %s but classifies as %s (%s)", p.ID, a, tl.Kind, r.Kind, r.Reason)
				}
			}
		}
	}
	for _, id := range []string{"sap_s4hana", "oracle_netsuite", "microsoft_dynamics365", "odoo"} {
		if !ids[id] {
			t.Errorf("missing profile %s", id)
		}
	}
}

// The segregation-of-duties ledger reads the remote tool name of an mcp.act call: every sensitive write of a profile
// must land on the duty the profile declares.
func TestSensitiveWritesReachTheSoDMatrix(t *testing.T) {
	for _, p := range List() {
		for _, tl := range p.Tools {
			if !tl.Critical {
				continue
			}
			for _, a := range tl.Aliases {
				c := policy.Classify("mcp", "act", map[string]any{"tool": a, "arguments": map[string]any{"supplier": "acme"}})
				if string(c.Duty) != tl.Duty {
					t.Errorf("%s: %q is a %q in the profile but the matrix reads it as %q", p.ID, a, tl.Duty, c.Duty)
				}
			}
		}
	}
}

func TestAWriteIsNeverARead(t *testing.T) {
	cases := []struct {
		name, desc string
		want       string
	}{
		{"get_vendor", "Reads one vendor", Read},
		{"list_journal_entries", "", Read},
		{"get_and_post_journal_entry", "", Write},                // the name says it posts
		{"lookup", "Posts a journal entry to the ledger", Write}, // the description opens with a writing verb
		{"lookup", "Searches the ledger", Read},
		{"mystery_tool", "", Unknown},
		{"PostJournalEntry", "", Write},
		{"get_vendor", "Creates a vendor when it does not exist", Write},
	}
	for _, c := range cases {
		for _, p := range List() {
			if r := Classify(p.ID, c.name, c.desc); r.Kind != c.want && !(c.want == Read && c.name == "lookup" && r.Kind == Unknown) {
				t.Errorf("%s: %q (%q) = %s, want %s", p.ID, c.name, c.desc, r.Kind, c.want)
			}
		}
	}
	// "run" usually writes; only a name the profile vetted by alias reads
	if r := Classify("oracle_netsuite", "ns_runCustomSuiteQL", ""); r.Kind != Read {
		t.Errorf("a vetted alias reads: %+v", r)
	}
	if r := Classify("odoo", "run_saved_search", ""); r.Kind == Read {
		t.Errorf("the same words under another profile are not vetted: %+v", r)
	}
	// an unknown tool and a tool of an unknown profile fail closed: not a read
	if ok, _ := CanBeReadOnly("odoo", "mystery_tool", ""); ok {
		t.Fatal("an unknown tool must not be markable as read-only")
	}
	if ok, _ := CanBeReadOnly("odoo", "create_record", "Reads a record"); ok {
		t.Fatal("a create is not a read, whatever the description says")
	}
}

func TestCompareReportsConflictsAndMissing(t *testing.T) {
	rep, ok := Compare("sap_s4hana", []LiveTool{
		{Name: "get_business_partner", ReadOnly: true},
		{Name: "post_journal_entry", ReadOnly: true}, // mislabeled
		{Name: "create_purchase_order"},
	})
	if !ok || len(rep.Lines) != 3 {
		t.Fatalf("report %+v", rep)
	}
	if rep.Lines[0].Conflict || !rep.Lines[0].SuggestReadOnly {
		t.Errorf("a real read must be clean: %+v", rep.Lines[0])
	}
	if !rep.Lines[1].Conflict || rep.Lines[1].SuggestReadOnly || !rep.Lines[1].Critical || rep.Lines[1].Duty != DutyJournalPrepare {
		t.Errorf("a posting marked read-only is a conflict and a sensitive write: %+v", rep.Lines[1])
	}
	if len(rep.Missing) == 0 {
		t.Error("tools the server does not expose should be listed as missing")
	}
	if _, ok := Compare("nope", nil); ok {
		t.Error("unknown profile")
	}
}
